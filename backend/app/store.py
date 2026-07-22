from __future__ import annotations

import json
import csv
import copy
import hashlib
import os
import re
import shutil
import socket
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote, urlparse

from . import seed
from .algorithm_catalog import AlgorithmManifestError, get_algorithm_catalog
from .algorithm_services import build_algorithm_services
from .algorithm_sdk import AlgorithmDataUnavailable
from .computer import build_runner_registry, execute_runner, initial_job_result, started_job_result
from .config import SCENE_ROADNET_OPTIONS
from .control_runtime_log_writer import ControlRuntimeLogWriter
from .control_evaluation import ControlEvaluationManager
from .database import DatabaseConnection, PlatformDatabase
from .database_schema import POSTGRES_SCHEMA_SQL, SQLITE_TELEMETRY_SCHEMA_SQL
from .control import LIVE_SIGNAL_REPLAY, STATION_PRIORITY_CONTROL_ALGO_KEY, resolve_control_task_runtime, signal_status
from .devices import get_signal_controller
from .perception_engine import PerceptionEngine
from .realtime_bus import HybridRealtimeBus, RealtimeCommandRuntimeProxy, SceneFanoutHub, ShardedLatestFrameWorker
from .scene_execution import SceneExecutionRepository
from .roadnet_asset import build_uploaded_roadnet_asset
from .section_priority import (
    SECTION_PRIORITY_CONTROL_ALGO_KEY,
    is_section_priority_control_task,
    section_priority_algorithm_entry,
)
from .section_priority_runtime_adapter import SectionPriorityRuntimeManager
from .section_cycle_metrics import (
    SectionCycleMetricTracker,
    aggregate_baseline_cycles,
    build_section_metric_config,
    compare_control_cycle,
)
from .sensor import (
    build_sensor_result_view,
    infer_device_capabilities,
    normalize_runtime_devices,
    normalize_sensor_task_binding,
    resolve_sensor_task_runtime,
    sensor_scene_runtime_devices,
)
from .sumo_perception import (
    SUMO_SENSOR_ALGORITHMS,
    _candidate_paths,
    _read_dispatch_plan,
    _repo_root,
    _resolve_output_dir,
    build_sumo_control_context,
    build_sumo_perception_result,
    has_sumo_perception,
    is_sumo_data_source_name,
    is_sumo_perception_algorithm,
    sumo_algorithm_by_key,
    sumo_perception_config,
)
from .sumo_runtime_stream import SumoRuntimeManager
from .station_priority_runtime_adapter import StationPriorityRuntimeManager


WORKSPACE_VERSION = 1
SUMO_BUS_ID_PATTERN = re.compile(r"\b(?:v\d+_target_bus_\d+|target_bus_\d+|sumo_bus_\d+|bus[_-]\d+)\b", re.IGNORECASE)
SUMO_PERCEPTION_FRESHNESS_MS = 5000
SUMO_PERCEPTION_WAITING_MS = 15000
SUMO_PERCEPTION_FAILED_MS = 30000
PERCEPTION_HISTORY_RETENTION_MS = int(os.getenv("CLAWTLC_PERCEPTION_RETENTION_HOURS", "24") or 24) * 3_600_000
PERCEPTION_MAINTENANCE_INTERVAL_MS = int(
    os.getenv("CLAWTLC_PERCEPTION_MAINTENANCE_INTERVAL_S", "3600") or 3600
) * 1000
CONTROL_DIAGNOSTIC_MAINTENANCE_INTERVAL_MS = int(
    os.getenv("CONTROL_DIAGNOSTIC_MAINTENANCE_INTERVAL_S", "3600") or 3600
) * 1000
ORDINARY_VEHICLE_HISTORY_SAMPLE_S = max(
    1,
    int(os.getenv("CLAWTLC_ORDINARY_VEHICLE_SAMPLE_S", "5") or 5),
)
SUMO_CONTROL_UPSTREAM_EDGES = {"102", "110", "241", "231"}
STATION_PRIORITY_PLAYBACK_TIME_COMPENSATION_S = 2.0
STATION_PRIORITY_PLAYBACK_STEP_S = 1.0
STATION_PRIORITY_PLAYBACK_SPEED = 1.0
SUMO_OBU_DEVICES_CONFIG_PATH = "感知预测模块/配置与接口/current_sumo_obu_devices.json"
CONTROL_REQUIRED_PERCEPTIONS: Tuple[Tuple[str, str], ...] = (
    ("对象感知", "sumo-object-perception"),
    ("事件感知", "sumo-event-perception"),
    ("状态感知", "sumo-state-perception"),
)
CONTROL_RUNTIME_ID_OFFSET = 1_000_000_000


def control_runtime_storage_id(task_id: int) -> int:
    return CONTROL_RUNTIME_ID_OFFSET + int(task_id)


def control_runtime_key(task_id: int) -> str:
    return "control:%s" % int(task_id)


def now_ms() -> int:
    return int(time.time() * 1000)


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def json_loads(value: Any, fallback: Any = None) -> Any:
    if value in (None, ""):
        return fallback
    if isinstance(value, (dict, list, int, float, bool)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return fallback


def safe_id(value: str) -> str:
    text = "".join(ch if ch.isalnum() else "-" for ch in value.strip().lower())
    while "--" in text:
        text = text.replace("--", "-")
    return text.strip("-") or "item"


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class PlatformStore:
    def __init__(
        self,
        db_path: Path,
        static_root: Path,
        upload_root: Path,
        database_url: str = "",
    ) -> None:
        self.db_path = db_path
        self.static_root = static_root
        self.upload_root = upload_root
        self.repo_root = _repo_root(static_root)
        self.database = PlatformDatabase(
            db_path,
            database_url or os.getenv("CLAWTLC_DATABASE_URL", ""),
        )
        self.database_backend = self.database.backend
        self.process_role = os.getenv("CLAWTLC_PROCESS_ROLE", "monolith").strip().lower() or "monolith"
        self._storage_metrics_lock = threading.RLock()
        self._storage_status_cache_lock = threading.RLock()
        self._storage_status_cache: Dict[str, Any] = {}
        self._storage_status_cache_at = 0.0
        self._workspace_cache_lock = threading.RLock()
        self._workspace_cache: Dict[str, Any] = {}
        self._workspace_cache_at = 0.0
        self._storage_metrics: Dict[str, Any] = {
            "lastPersistAt": None,
            "lastMaintenanceAt": None,
            "lastMaintenanceError": "",
            "latestVehiclesWritten": 0,
            "historyVehiclesWritten": 0,
            "laneRowsWritten": 0,
            "signalRowsWritten": 0,
            "eventRowsWritten": 0,
        }
        self._last_control_maintenance_at = 0
        self._cycle_accumulators: Dict[str, Dict[str, Any]] = {}
        self._section_cycle_trackers: Dict[str, SectionCycleMetricTracker] = {}
        self._section_metric_configs: Dict[int, Dict[str, Any]] = {}
        self._station_priority_reference_cache: Optional[Dict[str, Any]] = None
        self._sumo_cycle_lock = threading.RLock()
        self._sumo_station_presence: Dict[str, set[str]] = {}
        self._sumo_control_zone_presence: Dict[str, set[str]] = {}
        self._latest_sumo_station_events: Dict[int, List[Dict[str, Any]]] = {}
        self._control_stream_cache_lock = threading.RLock()
        self._control_stream_cache: Dict[int, Dict[str, Any]] = {}
        self._control_task_locks_guard = threading.RLock()
        self._control_task_locks: Dict[int, threading.RLock] = {}
        self._runtime_checkpoint_at: Dict[int, int] = {}
        self._pending_experiment_context: Dict[int, Dict[str, Any]] = {}
        self._realtime_owner_id = "%s-%s" % (socket.gethostname(), os.getpid())
        self._realtime_lease_at: Dict[int, float] = {}
        self._scene_execution_epoch: Dict[int, Dict[str, Any]] = {}
        self.realtime_bus = HybridRealtimeBus()
        self.scene_fanout = SceneFanoutHub(self.realtime_bus)
        self.perception_engine = PerceptionEngine(static_root)
        worker_count = max(1, int(os.getenv("CLAWTLC_SCENE_PIPELINE_WORKERS", "2") or 2))
        self.persistence_worker = ShardedLatestFrameWorker(
            self._persist_live_sumo_frame, worker_count, "sumo-persistence"
        )
        self.control_tick_worker = ShardedLatestFrameWorker(
            self._process_live_sumo_control_frame, worker_count, "sumo-control"
        )
        self.sumo_runtime = SumoRuntimeManager(
            repo_root=self.repo_root,
            upload_root=upload_root,
            on_persist=(
                self._publish_persist_frame
                if self.process_role == "scene-runner"
                else self.persistence_worker.submit
            ),
            on_publish=self._publish_live_sumo_frame,
            on_control_tick=self.control_tick_worker.submit,
            external_subscriber_count=self.scene_fanout.client_count,
            on_status=self._update_live_sumo_status,
            on_cycle=self._rollover_live_sumo_cycle,
        )
        command_runtime = RealtimeCommandRuntimeProxy(self.sumo_runtime, self.realtime_bus)
        self.station_priority_runtime = StationPriorityRuntimeManager(command_runtime)
        self.section_priority_runtime = SectionPriorityRuntimeManager(command_runtime)
        self.algorithm_catalog = get_algorithm_catalog()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.upload_root.mkdir(parents=True, exist_ok=True)
        if self.process_role in {"api", "monolith"}:
            self.init_schema()
        self.scene_executions = SceneExecutionRepository(self.connect)
        self.control_runtime_logs = ControlRuntimeLogWriter(
            self.connect,
            json_dumps,
            ensure_diagnostic_partition=self.database.ensure_control_diagnostic_partition,
        )
        self.control_evaluations = ControlEvaluationManager(
            self.connect,
            json_dumps,
            json_loads,
            now_ms,
            self.database.ensure_control_checkpoint_partition,
        )
        if self.process_role == "monolith" or os.getenv("CLAWTLC_RECOVER_INTERRUPTED_RUNTIME", "").strip().lower() in {"1", "true", "yes", "on"}:
            self.recover_interrupted_runtime()
        if self.process_role in {"api", "monolith"}:
            self.seed_if_empty()
            self.audit_task_scene_bindings()
            self.sync_algorithm_catalog()
            self.ensure_sumo_scene_roadnets()

    def connect(self) -> DatabaseConnection:
        return self.database.connect()

    def storage_status(self) -> Dict[str, Any]:
        with self._storage_status_cache_lock:
            now = time.monotonic()
            if self._storage_status_cache and now - self._storage_status_cache_at < 1.0:
                return self._storage_status_cache
            status = self._build_storage_status()
            self._storage_status_cache = status
            self._storage_status_cache_at = now
            return status

    def _build_storage_status(self) -> Dict[str, Any]:
        database = self.database.health()
        with self._storage_metrics_lock:
            metrics = dict(self._storage_metrics)
        maintenance: Dict[str, Any] = {}
        control_maintenance: Dict[str, Any] = {}
        try:
            with self.connect() as conn:
                row = conn.execute(
                    "SELECT * FROM storage_maintenance WHERE key = 'perception-retention'"
                ).fetchone()
                control_row = conn.execute(
                    "SELECT * FROM storage_maintenance WHERE key = 'control-diagnostics-retention'"
                ).fetchone()
            if row:
                maintenance = {
                    "status": row["status"],
                    "lastRunAt": row["last_run_at"],
                    "updatedAt": row["updated_at"],
                    "detail": json_loads(row["detail_json"], {}),
                }
            if control_row:
                control_maintenance = {
                    "status": control_row["status"],
                    "lastRunAt": control_row["last_run_at"],
                    "updatedAt": control_row["updated_at"],
                    "detail": json_loads(control_row["detail_json"], {}),
                }
        except Exception as exc:
            maintenance = {"status": "error", "error": str(exc)}
            control_maintenance = {"status": "error", "error": str(exc)}
        control_logs = self.control_runtime_logs.status()
        control_logs.update(self._control_storage_sizes())
        projected_bytes = int(control_logs.get("projectedPayloadBytesPerDay") or 0)
        control_logs["projectedBytesPerDay"] = projected_bytes
        control_logs["growthAlert"] = bool(control_logs.get("projectionReady")) and projected_bytes > 500 * 1024 * 1024
        control_logs["maintenance"] = control_maintenance
        disk_root = Path(os.getenv("CLAWTLC_DATA_PATH", "/data" if Path("/data").exists() else str(self.db_path.parent)))
        try:
            usage = shutil.disk_usage(disk_root)
            used_pct = round((usage.used / max(1, usage.total)) * 100, 2)
            control_logs["disk"] = {
                "path": str(disk_root),
                "totalBytes": usage.total,
                "usedBytes": usage.used,
                "freeBytes": usage.free,
                "usedPercent": used_pct,
                "warning": used_pct >= 70,
                "critical": used_pct >= 80,
            }
        except OSError as exc:
            control_logs["disk"] = {"path": str(disk_root), "error": str(exc)}
        return {
            "database": database,
            "retentionHours": round(PERCEPTION_HISTORY_RETENTION_MS / 3_600_000),
            "ordinaryVehicleSampleSeconds": ORDINARY_VEHICLE_HISTORY_SAMPLE_S,
            "ingest": metrics,
            "maintenance": maintenance,
            "controlLogs": control_logs,
            "realtime": {
                **self.realtime_bus.status(),
                "fanout": self.scene_fanout.status(),
                "persistence": self.persistence_worker.status(),
                "controlConsumer": self.control_tick_worker.status(),
            },
            "sceneExecutions": self.scene_execution_status(),
        }

    def scene_execution_status(self) -> Dict[str, Any]:
        if not hasattr(self, "scene_executions"):
            return {"active": [], "queued": []}
        active = []
        queued = []
        for execution in self.scene_executions.active():
            payload = execution.as_dict()
            liveness = self.realtime_bus.latest_liveness(execution.scene_id)
            frame_at = int(liveness.get("frameTimestamp") or 0)
            payload["realtimeFrameAgeMs"] = max(0, now_ms() - frame_at) if frame_at else None
            payload["persistedFrameAgeMs"] = max(0, now_ms() - int(execution.updated_at or 0)) if execution.first_frame_persisted_at else None
            active.append(payload)
        for execution in self.scene_executions.queued():
            queued.append(execution.as_dict(self.scene_executions.queue_position(execution)))
        return {"active": active, "queued": queued}

    def _control_storage_sizes(self) -> Dict[str, Any]:
        if self.database_backend != "postgresql":
            return {"auditBytes": None, "diagnosticBytes": None}
        try:
            with self.connect() as conn:
                row = conn.execute(
                    """
                    SELECT pg_total_relation_size('control_runtime_logs') AS audit_bytes,
                           COALESCE((
                               SELECT SUM(pg_total_relation_size(inhrelid))
                               FROM pg_inherits
                               WHERE inhparent = 'control_runtime_diagnostics'::regclass
                           ), 0) AS diagnostic_bytes
                    """
                ).fetchone()
            return {
                "auditBytes": int(row["audit_bytes"] or 0),
                "diagnosticBytes": int(row["diagnostic_bytes"] or 0),
            }
        except Exception as exc:
            return {"auditBytes": None, "diagnosticBytes": None, "sizeError": str(exc)}

    def init_schema(self) -> None:
        if self.database_backend == "postgresql":
            with self.connect() as conn:
                conn.executescript(POSTGRES_SCHEMA_SQL)
                conn.execute(
                    """
                    INSERT INTO metadata(key, value) VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    ("schema_version", "2"),
                )
            return
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS scenes (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    roadnet_id TEXT NOT NULL,
                    roadnet_format TEXT NOT NULL,
                    roadnet_fmt TEXT NOT NULL,
                    roadnet_source_type TEXT NOT NULL,
                    roadnet_file_name TEXT,
                    data_mode TEXT NOT NULL,
                    scene_type TEXT NOT NULL DEFAULT 'intersection',
                    description TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'ready',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    semantic_objects_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS roadnet_assets (
                    roadnet_id TEXT PRIMARY KEY,
                    asset_json TEXT NOT NULL,
                    upload_meta_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY,
                    scene_id INTEGER NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
                    type TEXT NOT NULL,
                    name TEXT NOT NULL,
                    vendor TEXT NOT NULL,
                    proto TEXT NOT NULL,
                    endpoint TEXT,
                    data_config TEXT,
                    status TEXT,
                    capabilities_json TEXT NOT NULL DEFAULT '[]',
                    role TEXT,
                    point_ids_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS data_sources (
                    id TEXT PRIMARY KEY,
                    scene_id INTEGER NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    endpoint TEXT,
                    status TEXT NOT NULL,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS spatial_bindings (
                    id TEXT PRIMARY KEY,
                    scene_id INTEGER NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
                    target_type TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    roadnet_element_type TEXT NOT NULL,
                    roadnet_element_id TEXT,
                    label TEXT,
                    position_json TEXT NOT NULL DEFAULT '{}',
                    coverage_area_json TEXT NOT NULL DEFAULT '{}',
                    transform_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sensor_tasks (
                    id INTEGER PRIMARY KEY,
                    type_name TEXT NOT NULL,
                    algo_name TEXT NOT NULL,
                    algo_key TEXT NOT NULL,
                    status TEXT NOT NULL,
                    scene_id INTEGER,
                    scene_name TEXT,
                    parameter_summary TEXT,
                    data_summary TEXT,
                    binding_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS control_tasks (
                    id INTEGER PRIMARY KEY,
                    type_name TEXT NOT NULL,
                    algo_name TEXT NOT NULL,
                    algo_key TEXT NOT NULL,
                    status TEXT NOT NULL,
                    scene_id INTEGER,
                    scene_name TEXT,
                    parameter_summary TEXT,
                    data_summary TEXT,
                    binding_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS algorithms (
                    key TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    input TEXT NOT NULL,
                    output TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    status TEXT NOT NULL,
                    implementation TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    version TEXT NOT NULL DEFAULT '',
                    runner_mode TEXT NOT NULL DEFAULT '',
                    manifest_json TEXT NOT NULL DEFAULT '{}',
                    health_json TEXT NOT NULL DEFAULT '{}',
                    source TEXT NOT NULL DEFAULT 'legacy',
                    enabled INTEGER NOT NULL DEFAULT 0,
                    last_seen_at TEXT
                );
                CREATE TABLE IF NOT EXISTS task_runtime (
                    task_id INTEGER PRIMARY KEY,
                    status TEXT NOT NULL,
                    started_at INTEGER,
                    updated_at INTEGER,
                    stopped_at INTEGER,
                    cursor INTEGER NOT NULL DEFAULT -1,
                    source TEXT NOT NULL,
                    error TEXT,
                    latest_frame_json TEXT,
                    runtime_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS control_commands (
                    command_id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL,
                    type TEXT NOT NULL,
                    target_phase INTEGER NOT NULL,
                    requested_seconds INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    ack_json TEXT NOT NULL DEFAULT '{}',
                    signal_json TEXT NOT NULL DEFAULT '{}',
                    audit_json TEXT NOT NULL DEFAULT '[]',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS computer_jobs (
                    job_id TEXT PRIMARY KEY,
                    runner_key TEXT NOT NULL,
                    algorithm_key TEXT NOT NULL,
                    status TEXT NOT NULL,
                    params_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT NOT NULL DEFAULT '{}',
                    trace_json TEXT NOT NULL DEFAULT '[]',
                    message TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    stopped_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS result_records (
                    result_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    scene_id INTEGER,
                    task_id INTEGER,
                    job_id TEXT,
                    status TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    artifact_url TEXT NOT NULL DEFAULT '',
                    artifact_path TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    expires_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS perception_stream_runs (
                    run_id TEXT PRIMARY KEY,
                    scene_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    task_ids_json TEXT NOT NULL DEFAULT '[]',
                    started_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    stopped_at INTEGER,
                    sim_time_s REAL NOT NULL DEFAULT 0,
                    source TEXT NOT NULL DEFAULT 'sumo-perception',
                    error TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS scene_execution_sessions (
                    execution_id TEXT PRIMARY KEY,
                    scene_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    requested_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    speed_rate REAL NOT NULL DEFAULT 2,
                    token_cost REAL NOT NULL DEFAULT 1,
                    owner_id TEXT NOT NULL DEFAULT '',
                    runner_slot INTEGER,
                    execution_epoch INTEGER NOT NULL DEFAULT 0,
                    run_id TEXT NOT NULL DEFAULT '',
                    message TEXT NOT NULL DEFAULT '',
                    first_frame_persisted_at INTEGER,
                    last_persisted_sequence INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_scene_execution_sessions_status
                ON scene_execution_sessions(status, requested_at);
                CREATE INDEX IF NOT EXISTS idx_scene_execution_sessions_scene
                ON scene_execution_sessions(scene_id, updated_at DESC);
                CREATE TABLE IF NOT EXISTS perceived_object_state (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    scene_id INTEGER NOT NULL,
                    task_id INTEGER,
                    sim_time_s REAL NOT NULL,
                    object_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(run_id, sim_time_s, object_id)
                );
                CREATE TABLE IF NOT EXISTS perceived_motion_state (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    scene_id INTEGER NOT NULL,
                    task_id INTEGER,
                    sim_time_s REAL NOT NULL,
                    object_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(run_id, sim_time_s, object_id)
                );
                CREATE TABLE IF NOT EXISTS perceived_lane_state (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    scene_id INTEGER NOT NULL,
                    task_id INTEGER,
                    sim_time_s REAL NOT NULL,
                    lane_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(run_id, sim_time_s, lane_id)
                );
                CREATE TABLE IF NOT EXISTS perceived_event (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    scene_id INTEGER NOT NULL,
                    task_id INTEGER,
                    sim_time_s REAL NOT NULL,
                    event_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(run_id, sim_time_s, event_id)
                );
                CREATE TABLE IF NOT EXISTS perceived_signal_state (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    scene_id INTEGER NOT NULL,
                    task_id INTEGER,
                    sim_time_s REAL NOT NULL,
                    signal_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(run_id, sim_time_s, signal_id)
                );
                CREATE TABLE IF NOT EXISTS control_runtime_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    task_id INTEGER NOT NULL,
                    scene_id INTEGER,
                    kind TEXT NOT NULL,
                    sim_time_s REAL NOT NULL,
                    entity_id TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(run_id, kind, sim_time_s, entity_id)
                );
                """
            )
            conn.executescript(SQLITE_TELEMETRY_SCHEMA_SQL)
            self._ensure_column(conn, "scenes", "scene_type", "TEXT NOT NULL DEFAULT 'intersection'")
            self._ensure_column(conn, "scenes", "description", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "scenes", "status", "TEXT NOT NULL DEFAULT 'ready'")
            self._ensure_column(conn, "scenes", "tags_json", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column(conn, "scenes", "semantic_objects_json", "TEXT NOT NULL DEFAULT '{}'")
            self._ensure_column(conn, "algorithms", "version", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "algorithms", "runner_mode", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "algorithms", "manifest_json", "TEXT NOT NULL DEFAULT '{}'")
            self._ensure_column(conn, "algorithms", "health_json", "TEXT NOT NULL DEFAULT '{}'")
            self._ensure_column(conn, "algorithms", "source", "TEXT NOT NULL DEFAULT 'legacy'")
            self._ensure_column(conn, "algorithms", "enabled", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "algorithms", "last_seen_at", "TEXT")
            self._ensure_column(conn, "task_runtime", "runtime_json", "TEXT NOT NULL DEFAULT '{}'")
            conn.execute(
                "UPDATE control_tasks SET type_name = '节点保障' WHERE type_name IN ('站点保障', 'site-priority')"
            )
            self._ensure_indexes(conn)

    def _ensure_indexes(self, conn: DatabaseConnection) -> None:
        conn.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_perception_stream_scene_status ON perception_stream_runs(scene_id, status, updated_at);
            CREATE INDEX IF NOT EXISTS idx_perceived_object_run_time ON perceived_object_state(run_id, sim_time_s);
            CREATE INDEX IF NOT EXISTS idx_perceived_motion_run_time ON perceived_motion_state(run_id, sim_time_s);
            CREATE INDEX IF NOT EXISTS idx_perceived_lane_run_time ON perceived_lane_state(run_id, sim_time_s);
            CREATE INDEX IF NOT EXISTS idx_perceived_event_run_time ON perceived_event(run_id, sim_time_s);
            CREATE INDEX IF NOT EXISTS idx_perceived_signal_run_time ON perceived_signal_state(run_id, sim_time_s);
            CREATE INDEX IF NOT EXISTS idx_control_runtime_logs_task_time ON control_runtime_logs(task_id, run_id, sim_time_s);
            CREATE INDEX IF NOT EXISTS idx_control_runtime_diagnostics_task_time ON control_runtime_diagnostics(task_id, run_id, kind, sim_time_s DESC);
            CREATE INDEX IF NOT EXISTS idx_control_runtime_diagnostics_created ON control_runtime_diagnostics(created_at);
            """
        )

    def _ensure_column(self, conn: DatabaseConnection, table: str, column: str, definition: str) -> None:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(%s)" % table).fetchall()}
        if column not in columns:
            conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, definition))

    def seed_if_empty(self) -> None:
        with self.connect() as conn:
            count = conn.execute("SELECT COUNT(*) AS count FROM scenes").fetchone()["count"]
            if count:
                return
            for algorithm in seed.ALGORITHMS:
                self._insert_algorithm(conn, algorithm)
            for scene in seed.SCENES:
                self._insert_scene(conn, scene)
            for task in seed.SENSOR_TASKS:
                self._insert_task(conn, "sensor_tasks", task)
            for task in seed.CONTROL_TASKS:
                self._insert_task(conn, "control_tasks", task)
            conn.execute(
                """
                INSERT INTO metadata(key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                ("seeded_at", now_iso()),
            )

    def sync_algorithm_catalog(self) -> Dict[str, Any]:
        report = self.algorithm_catalog.rescan()
        manifests = self.algorithm_catalog.list()
        active_keys = {str(item.get("key") or "") for item in manifests}
        now = now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE algorithms
                SET enabled = 0, status = 'retired'
                WHERE source != 'manifest' OR key NOT IN (%s)
                """
                % (",".join("?" for _key in active_keys) if active_keys else "''"),
                tuple(sorted(active_keys)),
            )
            for manifest in manifests:
                self._insert_algorithm(conn, manifest)
            conn.execute(
                """
                INSERT INTO metadata(key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                ("algorithm_catalog_last_scan", json_dumps({**report, "scannedAt": now})),
            )
        return report

    def recover_interrupted_runtime(self) -> None:
        now = now_ms()
        message = "服务重启，运行流已停止。"
        self.control_evaluations.recover_interrupted_runs()
        for task in self.list_control_tasks():
            if str(task.get("status") or "") != "running":
                continue
            self._finalize_control_run(task, self.get_control_runtime(int(task.get("id") or 0)), "interrupted")
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE perception_stream_runs
                SET status = 'stopped', stopped_at = ?, updated_at = ?, error = ?
                WHERE status = 'running'
                """,
                (now, now, message),
            )
            conn.execute(
                "UPDATE sensor_tasks SET status = 'ready', updated_at = ? WHERE status IN ('running', 'queued')",
                (now_iso(),),
            )
            conn.execute(
                "UPDATE control_tasks SET status = 'ready', updated_at = ? WHERE status IN ('running', 'queued')",
                (now_iso(),),
            )
            conn.execute(
                """
                UPDATE task_runtime
                SET status = 'ready', stopped_at = ?, updated_at = ?, error = ?
                WHERE status IN ('running', 'queued')
                """,
                (now, now, message),
            )
            conn.execute(
                """
                UPDATE scene_execution_sessions
                SET status = 'stopped', updated_at = ?, message = ?
                WHERE status IN ('queued', 'starting', 'running', 'cycle-transition', 'stopping')
                """,
                (now, message),
            )

    def workspace(self) -> Dict[str, Any]:
        with self._workspace_cache_lock:
            now = time.monotonic()
            if self._workspace_cache and now - self._workspace_cache_at < 1.0:
                return self._workspace_cache
            workspace = self._build_workspace()
            self._workspace_cache = workspace
            self._workspace_cache_at = now
            return workspace

    def _build_workspace(self) -> Dict[str, Any]:
        scenes = self._filter_workspace_scenes(self.list_scenes())
        scene_ids = {scene.get("id") for scene in scenes}
        return {
            "version": WORKSPACE_VERSION,
            "savedAt": now_iso(),
            "scenes": scenes,
            "senseTasks": self._filter_workspace_tasks(self.list_sensor_tasks(), scene_ids),
            "controlTasks": self._filter_workspace_tasks(self.list_control_tasks(), scene_ids),
            "roadnetAssets": self.imported_roadnet_assets(),
            "roadnetUploads": self.roadnet_uploads(),
        }

    def object_hub(self, scene_id: Optional[int] = None) -> Dict[str, Any]:
        scenes = [self.get_scene(scene_id)] if scene_id is not None else self.list_scenes()
        scenes = [scene for scene in scenes if scene]
        sensor_tasks = self.list_sensor_tasks()
        control_tasks = self.list_control_tasks()
        algorithms = self.list_algorithms()
        jobs = self.list_computer_jobs("", 200)
        commands = self.list_control_commands("", 200)
        results = self.list_result_records(scene_id=scene_id, limit=200)
        return {
            "version": "object-hub.v1",
            "generatedAt": now_iso(),
            "entities": {
                "Scene": [self._typed_scene(scene) for scene in scenes],
                "DataSource": [
                    self._typed_data_source(scene, source)
                    for scene in scenes
                    for source in scene.get("dataSources") or []
                    if not ((source.get("config") or {}).get("hidden"))
                ],
                "Device": [
                    self._typed_device(scene, device)
                    for scene in scenes
                    for device in scene.get("devices") or []
                ],
                "AdapterInstance": [self._typed_adapter_instance(scene) for scene in scenes],
                "SensorInstance": [
                    self._typed_task_instance("SensorInstance", task)
                    for task in sensor_tasks
                    if scene_id is None or task.get("sceneId") == scene_id
                ],
                "ControllerInstance": [
                    self._typed_task_instance("ControllerInstance", task)
                    for task in control_tasks
                    if scene_id is None or task.get("sceneId") == scene_id
                ],
                "ComputeResource": [self._typed_compute_resource(resource) for resource in self.computer_resources()],
                "Algorithm": [self._typed_algorithm(algorithm) for algorithm in algorithms],
                "RunnerJob": [self._typed_runner_job(job) for job in jobs if scene_id is None or (job.get("params") or {}).get("sceneId") == scene_id],
                "ResultRecord": [self._typed_result_record(record) for record in results],
                "Command": [self._typed_command(command) for command in commands if scene_id is None or self._command_scene_id(command) == scene_id],
                "AckRecord": [self._typed_ack_record(command) for command in commands if scene_id is None or self._command_scene_id(command) == scene_id],
            },
        }

    def _filter_workspace_scenes(self, scenes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        removed_roadnet_ids = {"uav-platform-flow", "shuiyangjiang"}
        return [scene for scene in scenes if scene.get("roadnetId") not in removed_roadnet_ids]

    def _filter_workspace_tasks(self, tasks: List[Dict[str, Any]], scene_ids: set[Any]) -> List[Dict[str, Any]]:
        def is_removed(task: Dict[str, Any]) -> bool:
            scene_name = str(task.get("sceneName") or "")
            data_summary = str(task.get("dataSummary") or "")
            return (
                task.get("algoKey") == "uav-low-altitude-detect"
                or "水阳江" in scene_name
                or "无人机低空感知场景" in scene_name
                or "无人机低空感知" in data_summary
            )

        return [
            task
            for task in tasks
            if not is_removed(task)
            and (task.get("sceneId") in (None, "") or task.get("sceneId") in scene_ids)
        ]

    def bootstrap_workspace(self, workspace: Dict[str, Any]) -> Dict[str, Any]:
        if self.list_scenes():
            return self.workspace()
        with self.connect() as conn:
            for scene in workspace.get("scenes") or []:
                self._insert_scene(conn, scene)
            for task in workspace.get("senseTasks") or []:
                self._insert_task(conn, "sensor_tasks", task)
            for task in workspace.get("controlTasks") or []:
                self._insert_task(conn, "control_tasks", task)
        return self.workspace()

    def list_scenes(self) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM scenes ORDER BY id").fetchall()
            return [self._scene_from_row(conn, row) for row in rows]

    def get_scene(self, scene_id: int) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM scenes WHERE id = ?", (scene_id,)).fetchone()
            return self._scene_from_row(conn, row) if row else None

    def create_scene(self, scene: Dict[str, Any]) -> Dict[str, Any]:
        scene = self._normalize_scene_for_write(scene)
        with self.connect() as conn:
            if not scene.get("id"):
                scene["id"] = self.next_id(conn, "scenes")
            self._insert_scene(conn, scene)
        created = self.get_scene(int(scene["id"])) or scene
        created = self.ensure_sumo_scene_roadnet(created)
        return self.ensure_sumo_scene_obu_devices(created)

    def create_imported_scene(
        self,
        scene: Dict[str, Any],
        asset: Dict[str, Any],
        file_storage: Any,
    ) -> Dict[str, Any]:
        roadnet_id = str(scene.get("roadnetId") or "").strip() or "roadnet-%s" % now_ms()
        scene["roadnetId"] = roadnet_id
        scene["roadnetFormat"] = scene.get("roadnetFormat") or self._roadnet_format_from_filename(getattr(file_storage, "filename", ""))
        scene["roadnetSourceType"] = "imported"
        file_name = getattr(file_storage, "filename", "") or scene.get("roadnetFileName") or "roadnet.dat"
        safe_name = safe_id(Path(file_name).stem) + Path(file_name).suffix
        roadnet_dir = self.upload_root / roadnet_id
        roadnet_dir.mkdir(parents=True, exist_ok=True)
        saved_path = roadnet_dir / safe_name
        file_storage.save(str(saved_path))
        scene["roadnetFileName"] = file_name
        source_roadnet_format = str(scene.get("roadnetFormat") or "")
        scene = self._normalize_scene_for_write(scene)
        if not asset:
            map_presentation = ((scene.get("semanticObjects") or {}).get("mapPresentation") or {})
            asset = build_uploaded_roadnet_asset(
                saved_path,
                roadnet_id,
                str(scene.get("name") or roadnet_id),
                source_roadnet_format or str(scene.get("roadnetFormat") or ""),
                coordinate_mode=str(map_presentation.get("coordinateMode") or "auto"),
                source_crs=str(map_presentation.get("sourceCrs") or ""),
            )
        if source_roadnet_format == "sumo" or saved_path.name.endswith(".net.xml"):
            from .sumo_adapter import SUMO_CONVERTED_ROADNET_FORMAT, SUMO_CONVERTED_ROADNET_LABEL

            scene["roadnetFormat"] = SUMO_CONVERTED_ROADNET_FORMAT
            scene["roadnetFmt"] = SUMO_CONVERTED_ROADNET_LABEL
        created = self.create_scene(scene)
        self.save_roadnet_asset(
            roadnet_id,
            asset,
            {
                "fileName": file_name,
                "savedPath": str(saved_path),
                "uploadedAt": now_iso(),
                "format": scene.get("roadnetFormat"),
                "sourceFormat": source_roadnet_format or scene.get("roadnetFormat"),
            },
        )
        return created

    def ensure_sumo_scene_roadnets(self) -> None:
        try:
            scenes = self.list_scenes()
        except Exception:
            return
        for scene in scenes:
            try:
                updated = self.ensure_sumo_scene_roadnet(scene)
                self.ensure_sumo_scene_obu_devices(updated)
            except Exception:
                continue

    def ensure_sumo_scene_roadnet(self, scene: Dict[str, Any]) -> Dict[str, Any]:
        config = self._scene_sumo_roadnet_config(scene)
        if not config:
            return scene

        try:
            from .sumo_adapter import (
                SUMO_CONVERTED_ROADNET_FORMAT,
                SUMO_CONVERTED_ROADNET_LABEL,
                build_roadnet_asset,
            )
            from .sumo_perception import _candidate_paths, _resolve_sumo_net_path
        except Exception:
            return scene

        sumocfg_path = next((path for path in _candidate_paths(config.get("sumocfgPath"), self.static_root) if path.is_file()), None)
        net_path = _resolve_sumo_net_path(config, self.static_root, {})
        if not net_path or not net_path.is_file():
            return scene

        current_roadnet_id = str(scene.get("roadnetId") or "").strip()
        current_asset = self.get_roadnet_asset(current_roadnet_id) if current_roadnet_id else None
        already_converted = (
            isinstance(current_asset, dict)
            and current_asset.get("sourceKind") == "sumo-converted-geojson"
            and scene.get("roadnetFormat") == SUMO_CONVERTED_ROADNET_FORMAT
            and scene.get("roadnetSourceType") == "imported"
        )
        if already_converted:
            return scene

        source_is_builtin = scene.get("roadnetSourceType") == "builtin"
        source_is_sumo = scene.get("roadnetFormat") == "sumo"
        if current_asset and not source_is_builtin and not source_is_sumo:
            return scene

        roadnet_id = current_roadnet_id
        if source_is_builtin or not roadnet_id:
            roadnet_id = "sumo-scene-%s-%s" % (scene.get("id") or now_ms(), safe_id(net_path.stem))

        asset = build_roadnet_asset(
            net_path,
            roadnet_id,
            str(scene.get("name") or roadnet_id),
            sumocfg_path=sumocfg_path,
        )
        self.save_roadnet_asset(
            roadnet_id,
            asset,
            {
                "fileName": net_path.name,
                "savedPath": str(net_path),
                "uploadedAt": now_iso(),
                "format": SUMO_CONVERTED_ROADNET_FORMAT,
                "sourceFormat": "sumo",
                "sumocfgPath": str(sumocfg_path) if sumocfg_path else "",
                "autoConverted": True,
            },
        )

        tags = [str(tag) for tag in (scene.get("tags") or [])]
        for tag in ["sumo", "sumo-converted"]:
            if tag not in tags:
                tags.append(tag)
        return self.update_scene(
            int(scene["id"]),
            {
                **scene,
                "roadnetId": roadnet_id,
                "roadnetFormat": SUMO_CONVERTED_ROADNET_FORMAT,
                "roadnetFmt": SUMO_CONVERTED_ROADNET_LABEL,
                "roadnetSourceType": "imported",
                "roadnetFileName": net_path.name,
                "tags": tags,
            },
        )

    def ensure_sumo_scene_obu_devices(self, scene: Dict[str, Any]) -> Dict[str, Any]:
        if not scene or not scene.get("id") or not self._should_auto_add_sumo_obu_devices(scene):
            return scene
        bus_ids = self._sumo_scene_bus_ids(scene)
        if not bus_ids:
            return scene

        devices = [dict(device or {}) for device in (scene.get("devices") or [])]
        existing_vehicle_ids: set[str] = set()
        used_device_ids = {str(device.get("id") or "") for device in devices if str(device.get("id") or "")}
        for device in devices:
            existing_vehicle_ids.update(self._sumo_obu_vehicle_ids_from_device(device))

        missing_bus_ids = [bus_id for bus_id in bus_ids if bus_id not in existing_vehicle_ids]
        if not missing_bus_ids:
            return scene

        next_devices = list(devices)
        for bus_id in missing_bus_ids:
            device_id_base = "obu-%s" % safe_id(bus_id)
            device_id = device_id_base
            suffix = 2
            while device_id in used_device_ids:
                device_id = "%s-%s" % (device_id_base, suffix)
                suffix += 1
            used_device_ids.add(device_id)
            next_devices.append(
                {
                    "id": device_id,
                    "type": "OBU",
                    "name": "%s OBU" % bus_id,
                    "vendor": "SUMO",
                    "proto": "OBU",
                    "endpoint": bus_id,
                    "dataConfig": "SUMO车辆ID=%s；仿真输出回放" % bus_id,
                    "status": "已连接",
                    "role": "SUMO 车辆 OBU",
                    "capabilities": ["vehicle_probe", "data_replay"],
                }
            )
        return self.update_scene(int(scene["id"]), {**scene, "devices": next_devices})

    def _should_auto_add_sumo_obu_devices(self, scene: Dict[str, Any]) -> bool:
        semantic = scene.get("semanticObjects") if isinstance(scene.get("semanticObjects"), dict) else {}
        environment = semantic.get("environment") if isinstance(semantic.get("environment"), dict) else {}
        environment_type = str(environment.get("type") or semantic.get("environmentType") or scene.get("environmentType") or "").strip()
        if environment_type == "real":
            return False
        tags = {str(tag).lower() for tag in (scene.get("tags") or [])}
        return has_sumo_perception(scene) or "sumo" in tags or str(scene.get("roadnetFormat") or "").lower() == "sumo"

    def _sumo_scene_bus_ids(self, scene: Dict[str, Any]) -> List[str]:
        config = sumo_perception_config(scene)
        bus_ids: set[str] = set()
        self._collect_sumo_bus_ids_from_obu_config(config, bus_ids)
        if bus_ids:
            return sorted(bus_ids, key=self._vehicle_id_sort_key)

        for row in _read_dispatch_plan(config, self.static_root) if config else []:
            if not isinstance(row, dict):
                continue
            for key in ["vehicle_id", "vehicleId", "bus_id", "busId", "id"]:
                self._add_sumo_bus_id(bus_ids, row.get(key), allow_raw=True)
            self._collect_sumo_bus_ids_from_text(json_dumps(row), bus_ids)
        if bus_ids:
            self._ensure_sumo_obu_devices_config(config, bus_ids)
            return sorted(bus_ids, key=self._vehicle_id_sort_key)

        output_dir = _resolve_output_dir(config, self.static_root) if config else None
        if output_dir:
            self._collect_sumo_bus_ids_from_vehicle_csv(output_dir / "vehicle_prediction_log.csv", bus_ids)
            if not bus_ids:
                self._collect_sumo_bus_ids_from_runtime(output_dir / "runtime_events.jsonl", bus_ids)
        if bus_ids:
            self._ensure_sumo_obu_devices_config(config, bus_ids)
        return sorted(bus_ids, key=self._vehicle_id_sort_key)

    def _collect_sumo_bus_ids_from_obu_config(self, config: Dict[str, Any], bus_ids: set[str]) -> None:
        for path in self._sumo_obu_devices_config_paths(config):
            if not path.is_file():
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            self._collect_sumo_bus_ids_from_obu_payload(payload, bus_ids)
            if bus_ids:
                return

    def _sumo_obu_devices_config_paths(self, config: Dict[str, Any]) -> List[Path]:
        values = [
            config.get("obuDevicesPath") if isinstance(config, dict) else None,
            config.get("obuVehicleIdsPath") if isinstance(config, dict) else None,
            SUMO_OBU_DEVICES_CONFIG_PATH,
        ]
        seen: set[str] = set()
        paths: List[Path] = []
        for value in values:
            for path in _candidate_paths(value, self.static_root):
                key = str(path)
                if key in seen:
                    continue
                seen.add(key)
                paths.append(path)
        return paths

    def _collect_sumo_bus_ids_from_obu_payload(self, payload: Any, bus_ids: set[str]) -> None:
        if isinstance(payload, str):
            self._add_sumo_bus_id(bus_ids, payload, allow_raw=True)
            return
        if isinstance(payload, list):
            for item in payload:
                self._collect_sumo_bus_ids_from_obu_payload(item, bus_ids)
            return
        if not isinstance(payload, dict):
            return

        for key in ["vehicleId", "vehicle_id", "busId", "bus_id", "id", "endpoint"]:
            self._add_sumo_bus_id(bus_ids, payload.get(key), allow_raw=True)
        for key in ["vehicleIds", "vehicle_ids", "busIds", "bus_ids", "obuDevices", "devices", "vehicles", "items"]:
            value = payload.get(key)
            if value is not None:
                self._collect_sumo_bus_ids_from_obu_payload(value, bus_ids)

    def _ensure_sumo_obu_devices_config(self, config: Dict[str, Any], bus_ids: set[str]) -> None:
        paths = self._sumo_obu_devices_config_paths(config)
        if any(path.is_file() for path in paths):
            return
        path = paths[0] if paths else (_repo_root(self.static_root) / SUMO_OBU_DEVICES_CONFIG_PATH)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            vehicle_ids = sorted(bus_ids, key=self._vehicle_id_sort_key)
            payload = {
                "version": 1,
                "source": "auto-generated from SUMO dispatch plan",
                "vehicleIds": vehicle_ids,
                "obuDevices": [
                    {
                        "vehicleId": bus_id,
                        "deviceId": "obu-%s" % safe_id(bus_id),
                        "name": "%s OBU" % bus_id,
                        "endpoint": bus_id,
                    }
                    for bus_id in vehicle_ids
                ],
            }
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            return

    def _collect_sumo_bus_ids_from_runtime(self, path: Path, bus_ids: set[str]) -> None:
        if not path.is_file():
            return
        try:
            with path.open("r", encoding="utf-8", errors="ignore") as handle:
                for index, line in enumerate(handle):
                    self._collect_sumo_bus_ids_from_text(line, bus_ids)
                    if index > 500000:
                        break
        except OSError:
            return

    def _collect_sumo_bus_ids_from_vehicle_csv(self, path: Path, bus_ids: set[str]) -> None:
        if not path.is_file():
            return
        for encoding in ["utf-8-sig", "utf-8", "gbk"]:
            try:
                with path.open("r", encoding=encoding, errors="ignore", newline="") as handle:
                    reader = csv.DictReader(handle)
                    for index, row in enumerate(reader):
                        for key in ["vehicle_id", "vehicleId", "bus_id", "busId", "id"]:
                            self._add_sumo_bus_id(bus_ids, row.get(key), allow_raw=True)
                        if index > 500000:
                            break
                return
            except (OSError, csv.Error, UnicodeError):
                continue

    def _sumo_obu_vehicle_ids_from_device(self, device: Dict[str, Any]) -> set[str]:
        ids: set[str] = set()
        fields = [
            device.get("endpoint"),
            device.get("name"),
            device.get("id"),
            device.get("dataConfig"),
        ]
        for value in fields:
            self._add_sumo_bus_id(ids, value, allow_raw=str(device.get("type") or "").upper() == "OBU")
        return ids

    def _add_sumo_bus_id(self, bus_ids: set[str], value: Any, allow_raw: bool = False) -> None:
        text = str(value or "").strip()
        if not text:
            return
        self._collect_sumo_bus_ids_from_text(text, bus_ids)
        if allow_raw and "bus" in text.lower() and len(text) <= 80:
            bus_ids.add(text)

    def _collect_sumo_bus_ids_from_text(self, text: str, bus_ids: set[str]) -> None:
        for match in SUMO_BUS_ID_PATTERN.findall(str(text or "")):
            bus_ids.add(match)

    def _vehicle_id_sort_key(self, vehicle_id: str) -> Tuple[str, int, str]:
        text = str(vehicle_id or "")
        match = re.search(r"(\d+)$", text)
        return (re.sub(r"\d+$", "", text), int(match.group(1)) if match else -1, text)

    def _scene_sumo_roadnet_config(self, scene: Dict[str, Any]) -> Dict[str, Any]:
        semantic = scene.get("semanticObjects") if isinstance(scene.get("semanticObjects"), dict) else {}
        perception = semantic.get("perceptionSumo") if isinstance(semantic.get("perceptionSumo"), dict) else {}
        if perception and str(perception.get("sumocfgPath") or "").strip():
            return perception

        sumo_context = semantic.get("sumo") if isinstance(semantic.get("sumo"), dict) else {}
        traci = sumo_context.get("traciContract") if isinstance(sumo_context.get("traciContract"), dict) else {}
        sumocfg_path = str(traci.get("sumocfgPath") or "").strip()
        if sumocfg_path:
            return {"enabled": True, "sumocfgPath": sumocfg_path}
        return {}

    def update_scene(self, scene_id: int, patch: Dict[str, Any]) -> Dict[str, Any]:
        current = self.get_scene(scene_id)
        if not current:
            raise ValueError("场景不存在。")
        merged = {**current, **patch, "id": scene_id}
        with self.connect() as conn:
            self._insert_scene(conn, merged, replace=True)
        return self.get_scene(scene_id) or merged

    def _normalize_scene_for_write(self, scene: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(scene or {})
        roadnet_id = str(normalized.get("roadnetId") or normalized.get("roadnet_id") or normalized.get("builtinRoadnetId") or "").strip()
        roadnet_option = next((item for item in SCENE_ROADNET_OPTIONS if item.get("key") == roadnet_id), None)
        scene_id = normalized.get("id")

        normalized["name"] = str(normalized.get("name") or "").strip() or ("场景 %s" % scene_id if scene_id else "未命名场景")
        normalized["roadnetId"] = roadnet_id or str(normalized.get("roadnetId") or "roadnet-%s" % (scene_id or now_ms()))
        normalized["roadnetFormat"] = normalized.get("roadnetFormat") or (roadnet_option or {}).get("format") or "geojson"
        normalized["roadnetFmt"] = normalized.get("roadnetFmt") or (roadnet_option or {}).get("formatLabel") or self._roadnet_format_label(str(normalized["roadnetFormat"]))
        normalized["roadnetSourceType"] = normalized.get("roadnetSourceType") or (roadnet_option or {}).get("sourceType") or "builtin"
        normalized["roadnetFileName"] = normalized.get("roadnetFileName")
        normalized["dataMode"] = normalized.get("dataMode") or "在线感知"
        normalized["devices"] = self._normalize_scene_devices_for_write(normalized.get("devices") or [])
        normalized["dataSources"] = self._normalize_scene_data_sources_for_write(normalized)
        normalized["spatialBindings"] = list(normalized.get("spatialBindings") or [])
        normalized["semanticObjects"] = normalized.get("semanticObjects") or {}
        return normalized

    def _roadnet_format_from_filename(self, filename: str) -> str:
        suffix = Path(filename or "").suffix.lower()
        if suffix in {".net.xml", ".xml"}:
            return "sumo"
        if suffix == ".json":
            return "opennet"
        return "geojson"

    def _roadnet_format_label(self, roadnet_format: str) -> str:
        labels = {
            "geojson": "GeoJSON 路网",
            "sumo": "场景文件路网",
            "opennet": "OpenNet 路网",
        }
        return labels.get(roadnet_format, "路网文件")

    def _normalize_scene_devices_for_write(self, devices: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        used: set[str] = set()
        normalized = []
        for index, device in enumerate(devices):
            item = dict(device or {})
            candidate = str(item.get("id") or item.get("endpoint") or item.get("name") or "device-%s" % (index + 1))
            base = safe_id(candidate)
            device_id = base
            suffix = 2
            while device_id in used:
                device_id = "%s-%s" % (base, suffix)
                suffix += 1
            used.add(device_id)
            item["id"] = device_id
            normalized.append(item)
        return normalized

    def _normalize_scene_data_sources_for_write(self, scene: Dict[str, Any]) -> List[Dict[str, Any]]:
        sources = list(scene.get("dataSources") or [])
        draft = scene.get("dataSourceDraft") if isinstance(scene.get("dataSourceDraft"), dict) else {}
        if sources or not draft:
            return [self._normalize_data_source_for_write(source) for source in sources]

        name = str(draft.get("name") or "").strip()
        endpoint = str(draft.get("endpoint") or "").strip()
        if not name and not endpoint:
            return []
        return [
            self._normalize_data_source_for_write(
                {
                "id": "%s-source-%s" % (scene.get("id") or now_ms(), safe_id(name or "data")),
                "sceneId": scene.get("id"),
                "name": name or "场景数据源",
                "sourceType": draft.get("sourceType") or "online",
                "endpoint": endpoint,
                "config": {
                    "mode": scene.get("dataMode") or "",
                },
                }
            )
        ]

    def _normalize_data_source_for_write(self, source: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(source or {})
        endpoint = str(item.get("endpoint") or "").strip()
        status = str(item.get("status") or "").strip()
        if status not in {"error", "disabled"}:
            status = "ready" if endpoint else "pending"
        item["name"] = str(item.get("name") or "数据源").strip() or "数据源"
        item["sourceType"] = item.get("sourceType") or "online"
        item["endpoint"] = endpoint
        item["status"] = status
        item["config"] = item.get("config") if isinstance(item.get("config"), dict) else {}
        return item

    def delete_scene(self, scene_id: int) -> None:
        with self.connect() as conn:
            row = conn.execute("SELECT roadnet_id FROM scenes WHERE id = ?", (scene_id,)).fetchone()
            if not row:
                raise ValueError("场景不存在。")
            sensor_task_ids = [
                int(item["id"])
                for item in conn.execute("SELECT id FROM sensor_tasks WHERE scene_id = ?", (scene_id,)).fetchall()
            ]
            control_task_ids = [
                int(item["id"])
                for item in conn.execute("SELECT id FROM control_tasks WHERE scene_id = ?", (scene_id,)).fetchall()
            ]
            task_ids = sensor_task_ids + control_task_ids
            if task_ids:
                placeholders = ",".join("?" for _ in task_ids)
                conn.execute("DELETE FROM task_runtime WHERE task_id IN (%s)" % placeholders, task_ids)
                conn.execute("DELETE FROM result_records WHERE task_id IN (%s)" % placeholders, task_ids)
            conn.execute("DELETE FROM result_records WHERE scene_id = ?", (scene_id,))
            conn.execute("DELETE FROM scenes WHERE id = ?", (scene_id,))
            conn.execute("DELETE FROM sensor_tasks WHERE scene_id = ?", (scene_id,))
            conn.execute("DELETE FROM control_tasks WHERE scene_id = ?", (scene_id,))
            roadnet_id = row["roadnet_id"]
            rest = conn.execute("SELECT COUNT(*) AS count FROM scenes WHERE roadnet_id = ?", (roadnet_id,)).fetchone()["count"]
            if not rest:
                asset_row = conn.execute(
                    "SELECT upload_meta_json FROM roadnet_assets WHERE roadnet_id = ?",
                    (roadnet_id,),
                ).fetchone()
                upload_meta = json_loads(asset_row["upload_meta_json"], {}) if asset_row else {}
                conn.execute("DELETE FROM roadnet_assets WHERE roadnet_id = ?", (roadnet_id,))
                upload_dir = self.upload_root / roadnet_id
                if upload_dir.exists():
                    shutil.rmtree(str(upload_dir), ignore_errors=True)
                package_root = Path(str((upload_meta or {}).get("packageRoot") or ""))
                if package_root.exists() and _is_relative_to(package_root.resolve(), self.upload_root.resolve()):
                    shutil.rmtree(str(package_root), ignore_errors=True)

    def add_device(self, scene_id: int, device: Dict[str, Any]) -> Dict[str, Any]:
        if not self.get_scene(scene_id):
            raise ValueError("场景不存在。")
        device_id = str(device.get("id") or device.get("endpoint") or device.get("name") or "").strip()
        device["id"] = self.unique_device_id(scene_id, device_id)
        with self.connect() as conn:
            self._insert_device(conn, scene_id, device)
        scene = self.get_scene(scene_id)
        return next((item for item in scene["devices"] if item.get("id") == device["id"]), device) if scene else device

    def update_device(self, scene_id: int, device_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        scene = self.get_scene(scene_id)
        if not scene:
            raise ValueError("场景不存在。")
        current = next((item for item in scene["devices"] if str(item.get("id")) == device_id), None)
        if not current:
            raise ValueError("设备不存在。")
        merged = {**current, **patch, "id": device_id}
        with self.connect() as conn:
            self._insert_device(conn, scene_id, merged, replace=True)
        scene = self.get_scene(scene_id)
        return next((item for item in scene["devices"] if item.get("id") == device_id), merged) if scene else merged

    def normalize_device_draft(self, device: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(device, dict):
            raise ValueError("设备草稿无效。")
        normalized = dict(device)
        normalized["type"] = str(normalized.get("type") or "设备").strip() or "设备"
        normalized["name"] = str(normalized.get("name") or "未命名设备").strip() or "未命名设备"
        normalized["vendor"] = str(normalized.get("vendor") or "-").strip() or "-"
        normalized["proto"] = str(normalized.get("proto") or "-").strip() or "-"
        normalized["endpoint"] = str(normalized.get("endpoint") or "").strip()
        normalized["dataConfig"] = str(normalized.get("dataConfig") or "").strip()
        normalized["status"] = str(normalized.get("status") or "").strip() or "待连接"
        normalized["capabilities"] = infer_device_capabilities(normalized)
        return normalized

    def check_device_draft(self, device: Dict[str, Any]) -> Dict[str, Any]:
        device = self.normalize_device_draft(device)
        result = check_endpoint(str(device.get("endpoint") or ""), str(device.get("proto") or ""))
        checked = {**device, "status": result.get("status") or "异常"}
        return {"device": checked, "check": result}

    def check_scene_device(self, scene_id: int, device_id: str) -> Dict[str, Any]:
        scene = self.get_scene(scene_id)
        if not scene:
            raise ValueError("场景不存在。")
        current = next((item for item in scene["devices"] if str(item.get("id")) == device_id), None)
        if not current:
            raise ValueError("设备不存在。")
        result = check_endpoint(str(current.get("endpoint") or ""), str(current.get("proto") or ""))
        device = self.update_device(scene_id, device_id, {**current, "status": result.get("status") or "异常"})
        return {"device": device, "check": result}

    def delete_device(self, scene_id: int, device_id: str) -> None:
        with self.connect() as conn:
            result = conn.execute("DELETE FROM devices WHERE scene_id = ? AND id = ?", (scene_id, device_id))
            if result.rowcount <= 0:
                raise ValueError("设备不存在。")

    def add_data_source(self, scene_id: int, source: Dict[str, Any]) -> Dict[str, Any]:
        if not self.get_scene(scene_id):
            raise ValueError("场景不存在。")
        source = self._normalize_data_source_for_write(source)
        source["id"] = self.unique_data_source_id(scene_id, str(source.get("id") or source.get("name") or "data"))
        with self.connect() as conn:
            self._insert_data_source(conn, scene_id, source)
        return self.get_data_source(scene_id, source["id"]) or source

    def update_data_source(self, scene_id: int, source_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        current = self.get_data_source(scene_id, source_id)
        if not current:
            raise ValueError("数据源不存在。")
        merged = self._normalize_data_source_for_write({**current, **patch, "id": source_id, "sceneId": scene_id})
        with self.connect() as conn:
            self._insert_data_source(conn, scene_id, merged)
        return self.get_data_source(scene_id, source_id) or merged

    def delete_data_source(self, scene_id: int, source_id: str) -> None:
        with self.connect() as conn:
            result = conn.execute("DELETE FROM data_sources WHERE scene_id = ? AND id = ?", (scene_id, source_id))
            if result.rowcount <= 0:
                raise ValueError("数据源不存在。")

    def get_data_source(self, scene_id: int, source_id: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM data_sources WHERE scene_id = ? AND id = ?",
                (scene_id, source_id),
            ).fetchone()
            return self._data_source_from_row(row) if row else None

    def list_spatial_bindings(self, scene_id: int) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM spatial_bindings WHERE scene_id = ? ORDER BY created_at, id",
                (scene_id,),
            ).fetchall()
            return [self._spatial_binding_from_row(row) for row in rows]

    def add_spatial_binding(self, scene_id: int, binding: Dict[str, Any]) -> Dict[str, Any]:
        scene = self.get_scene(scene_id)
        if not scene:
            raise ValueError("场景不存在。")
        from .scene_map import validate_spatial_binding

        binding = validate_spatial_binding(scene, self.get_roadnet_asset(str(scene.get("roadnetId") or "")), binding)
        binding["id"] = self.unique_spatial_binding_id(scene_id, str(binding.get("id") or binding.get("label") or "binding"))
        with self.connect() as conn:
            self._insert_spatial_binding(conn, scene_id, binding)
        return self.get_spatial_binding(scene_id, binding["id"]) or binding

    def update_spatial_binding(self, scene_id: int, binding_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        current = self.get_spatial_binding(scene_id, binding_id)
        if not current:
            raise ValueError("空间绑定不存在。")
        merged = {**current, **patch, "id": binding_id, "sceneId": scene_id}
        scene = self.get_scene(scene_id)
        if not scene:
            raise ValueError("场景不存在。")
        from .scene_map import validate_spatial_binding

        merged = validate_spatial_binding(scene, self.get_roadnet_asset(str(scene.get("roadnetId") or "")), merged)
        with self.connect() as conn:
            self._insert_spatial_binding(conn, scene_id, merged)
        return self.get_spatial_binding(scene_id, binding_id) or merged

    def delete_spatial_binding(self, scene_id: int, binding_id: str) -> None:
        with self.connect() as conn:
            result = conn.execute("DELETE FROM spatial_bindings WHERE scene_id = ? AND id = ?", (scene_id, binding_id))
            if result.rowcount <= 0:
                raise ValueError("空间绑定不存在。")

    def get_spatial_binding(self, scene_id: int, binding_id: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM spatial_bindings WHERE scene_id = ? AND id = ?",
                (scene_id, binding_id),
            ).fetchone()
            return self._spatial_binding_from_row(row) if row else None

    def list_sensor_tasks(self, scene_id: Optional[int] = None) -> List[Dict[str, Any]]:
        return self._list_tasks("sensor_tasks", scene_id)

    def list_control_tasks(self, scene_id: Optional[int] = None) -> List[Dict[str, Any]]:
        return self._list_tasks("control_tasks", scene_id)

    def get_sensor_task(self, task_id: int) -> Optional[Dict[str, Any]]:
        return self._get_task("sensor_tasks", task_id)

    def get_control_task(self, task_id: int) -> Optional[Dict[str, Any]]:
        return self._get_task("control_tasks", task_id)

    def create_sensor_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure_algorithm_task_registration("sense", task)
        task = self._normalize_sensor_task_for_write(task)
        with self.connect() as conn:
            if not task.get("id"):
                task["id"] = self.next_id(conn, "sensor_tasks")
            self._insert_task(conn, "sensor_tasks", task)
        return self.get_sensor_task(int(task["id"])) or task

    def update_sensor_task(self, task_id: int, patch: Dict[str, Any]) -> Dict[str, Any]:
        current = self.get_sensor_task(task_id)
        if not current:
            raise ValueError("感知任务不存在。")
        merged = {**current, **patch, "id": task_id}
        merged = self._normalize_sensor_task_for_write(merged)
        self._ensure_task_scene_rebind_allowed("sense", current, merged)
        with self.connect() as conn:
            self._insert_task(conn, "sensor_tasks", merged, replace=True)
        return self.get_sensor_task(task_id) or merged

    def delete_sensor_task(self, task_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM task_runtime WHERE task_id = ?", (task_id,))
            result = conn.execute("DELETE FROM sensor_tasks WHERE id = ?", (task_id,))
            if result.rowcount <= 0:
                raise ValueError("感知任务不存在。")

    def create_control_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure_algorithm_task_registration("control", task)
        task = self._normalize_control_task_for_write(task)
        with self.connect() as conn:
            if not task.get("id"):
                task["id"] = self.next_id(conn, "control_tasks")
            self._insert_task(conn, "control_tasks", task)
        return self._get_task("control_tasks", int(task["id"])) or task

    def update_control_task(self, task_id: int, patch: Dict[str, Any]) -> Dict[str, Any]:
        current = self._get_task("control_tasks", task_id)
        if not current:
            raise ValueError("控制任务不存在。")
        merged = {**current, **patch, "id": task_id}
        merged = self._normalize_control_task_for_write(merged)
        self._ensure_task_scene_rebind_allowed("control", current, merged)
        with self.connect() as conn:
            self._insert_task(conn, "control_tasks", merged, replace=True)
        return self._get_task("control_tasks", task_id) or merged

    def _normalize_sensor_task_for_write(self, task: Dict[str, Any]) -> Dict[str, Any]:
        normalized, scene = self._normalize_task_for_write("sense", task)
        normalized["dataSummary"] = self._task_data_summary("sense", normalized, scene)
        normalized["binding"] = normalize_sensor_task_binding(normalized, scene)
        normalized["dataSummary"] = self._task_data_summary("sense", normalized, scene)
        return normalized

    def _normalize_control_task_for_write(self, task: Dict[str, Any]) -> Dict[str, Any]:
        task = dict(task or {})
        if str(task.get("typeName") or task.get("type_name") or "").strip() in {"站点保障", "site-priority"}:
            task["typeName"] = "节点保障"
        normalized, scene = self._normalize_task_for_write("control", task)
        normalized["dataSummary"] = self._task_data_summary("control", normalized, scene)
        return normalized

    def _normalize_task_for_write(self, kind: str, task: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
        normalized = dict(task or {})
        type_name = str(normalized.get("typeName") or normalized.get("type_name") or "").strip()
        if not type_name:
            raise ValueError("任务类型不能为空。")

        binding = normalized.get("binding") if isinstance(normalized.get("binding"), dict) else {}
        explicit_scene_id = normalized.get("sceneId", normalized.get("scene_id"))
        binding_scene_id = binding.get("sceneId")
        if explicit_scene_id not in (None, "") and binding_scene_id not in (None, ""):
            try:
                if int(explicit_scene_id) != int(binding_scene_id):
                    raise ValueError("任务场景与绑定场景不一致。")
            except (TypeError, ValueError) as exc:
                if isinstance(exc, ValueError) and str(exc) == "任务场景与绑定场景不一致。":
                    raise
                raise ValueError("绑定场景无效。") from exc
        scene_id = explicit_scene_id if explicit_scene_id not in (None, "") else binding_scene_id
        scene = None
        if scene_id not in (None, ""):
            try:
                scene_id = int(scene_id)
            except (TypeError, ValueError):
                raise ValueError("绑定场景无效。")
            scene = self.get_scene(scene_id)
            if not scene:
                raise ValueError("绑定场景不存在。")
        else:
            raise ValueError("任务必须绑定场景。")

        algo_key = str(normalized.get("algoKey") or normalized.get("algo_key") or "").strip()
        algorithm = self._find_algorithm(algo_key, kind)
        param_preset = str(
            normalized.get("paramPreset")
            or normalized.get("parameterPreset")
            or binding.get("parameterPreset")
            or ""
        ).strip()
        parameter_values = normalized.get("parameterValues")
        if not isinstance(parameter_values, dict):
            parameter_values = binding.get("parameterValues") if isinstance(binding.get("parameterValues"), dict) else {}
        data_source = str(normalized.get("dataSource") or binding.get("dataSource") or "").strip()
        if not data_source:
            data_source = self._summary_head(normalized.get("dataSummary") or normalized.get("data_summary") or "")

        normalized["typeName"] = type_name
        normalized["algoKey"] = algo_key
        normalized["algoName"] = algorithm.get("name") if algorithm else (normalized.get("algoName") or "未选择")
        normalized["status"] = normalized.get("status") or "ready"
        normalized["sceneId"] = scene_id
        normalized["sceneName"] = scene.get("name") if scene else "未绑定场景"
        normalized["parameterSummary"] = self._task_parameter_summary(kind, param_preset, normalized.get("parameterSummary"), parameter_values)

        if kind == "sense":
            next_binding = dict(binding)
            next_binding["sceneId"] = scene_id
            next_binding["dataSource"] = data_source
            next_binding["parameterPreset"] = param_preset
            next_binding["parameterValues"] = self._normalize_parameter_values(parameter_values)
            if "deviceIds" in normalized:
                next_binding["deviceIds"] = normalized.get("deviceIds") or []
            if normalized.get("focusPointId") is not None:
                next_binding["focusPointId"] = normalized.get("focusPointId")
            normalized["binding"] = next_binding
        else:
            next_binding = dict(binding)
            next_binding["sceneId"] = scene_id
            next_binding["parameterPreset"] = param_preset
            next_binding["parameterValues"] = self._normalize_parameter_values(parameter_values)
            for key in ["controlTargetId", "controlTargetType", "signalDeviceId", "spatialBindingId"]:
                value = str(normalized.get(key) or binding.get(key) or "").strip()
                if value:
                    next_binding[key] = value
            normalized["binding"] = next_binding
            if data_source:
                normalized["dataSource"] = data_source
        self._validate_task_scene_resources(kind, normalized, scene)
        return normalized, scene

    def _validate_task_scene_resources(self, kind: str, task: Dict[str, Any], scene: Optional[Dict[str, Any]]) -> None:
        if not scene:
            raise ValueError("任务必须绑定有效场景。")
        binding = task.get("binding") if isinstance(task.get("binding"), dict) else {}
        scene_device_ids = {
            str(value)
            for device in scene.get("devices") or []
            for value in (device.get("id"), device.get("name"), device.get("endpoint"))
            if value not in (None, "")
        }
        if has_sumo_perception(scene):
            scene_device_ids.add("sumo-traci-perception")
        scene_binding_ids = {
            str(value)
            for item in scene.get("spatialBindings") or []
            for value in (item.get("id"), item.get("targetId"))
            if value not in (None, "")
        }
        requested_data_source = str(
            task.get("dataSource")
            or binding.get("dataSourceId")
            or binding.get("dataSource")
            or ""
        ).strip()
        scene_data_source_ids = {
            str(value)
            for source in scene.get("dataSources") or []
            for value in (source.get("id"), source.get("name"), source.get("endpoint"))
            if value not in (None, "")
        }
        if requested_data_source and requested_data_source not in scene_data_source_ids:
            for other_scene in self.list_scenes():
                if other_scene.get("id") == scene.get("id"):
                    continue
                foreign_source_ids = {
                    str(value)
                    for source in other_scene.get("dataSources") or []
                    for value in (source.get("id"), source.get("name"), source.get("endpoint"))
                    if value not in (None, "")
                }
                if requested_data_source in foreign_source_ids:
                    raise ValueError("感知数据源不属于绑定场景。")
        if kind == "sense":
            selected = [str(value) for value in binding.get("deviceIds") or [] if value not in (None, "")]
            foreign = [value for value in selected if value not in scene_device_ids]
            if foreign:
                raise ValueError("感知设备不属于绑定场景：%s。" % "、".join(foreign))
            return
        target_id = str(binding.get("controlTargetId") or binding.get("signalDeviceId") or "").strip()
        spatial_binding_id = str(binding.get("spatialBindingId") or "").strip()
        if spatial_binding_id and spatial_binding_id not in scene_binding_ids:
            raise ValueError("控制空间绑定不属于当前场景。")
        if target_id and target_id not in scene_device_ids and target_id not in scene_binding_ids:
            # Algorithm-defined logical targets are allowed unless that identifier belongs to another scene.
            for other_scene in self.list_scenes():
                if other_scene.get("id") == scene.get("id"):
                    continue
                foreign_ids = {
                    str(value)
                    for device in other_scene.get("devices") or []
                    for value in (device.get("id"), device.get("name"), device.get("endpoint"))
                    if value not in (None, "")
                }
                foreign_ids.update(
                    str(value)
                    for item in other_scene.get("spatialBindings") or []
                    for value in (item.get("id"), item.get("targetId"))
                    if value not in (None, "")
                )
                if target_id in foreign_ids:
                    raise ValueError("控制目标不属于绑定场景。")

    def _ensure_task_scene_rebind_allowed(
        self,
        kind: str,
        current: Dict[str, Any],
        updated: Dict[str, Any],
    ) -> None:
        if current.get("sceneId") == updated.get("sceneId"):
            return
        if str(current.get("status") or "ready") != "ready" or self._task_has_runtime_history(kind, int(current.get("id") or 0)):
            raise ValueError("已有运行历史的任务不能更换场景，请在目标场景新建任务。")

    def _task_has_runtime_history(self, kind: str, task_id: int) -> bool:
        if task_id <= 0:
            return False
        with self.connect() as conn:
            runtime_task_id = control_runtime_storage_id(task_id) if kind == "control" else task_id
            if conn.execute("SELECT 1 FROM task_runtime WHERE task_id = ? LIMIT 1", (runtime_task_id,)).fetchone():
                return True
            if conn.execute("SELECT 1 FROM result_records WHERE task_id = ? LIMIT 1", (task_id,)).fetchone():
                return True
            if kind == "control":
                return bool(conn.execute("SELECT 1 FROM control_runtime_logs WHERE task_id = ? LIMIT 1", (task_id,)).fetchone())
            for table in ("perceived_object_state", "perceived_motion_state", "perceived_lane_state", "perceived_event", "perceived_signal_state"):
                if conn.execute("SELECT 1 FROM %s WHERE task_id = ? LIMIT 1" % table, (task_id,)).fetchone():
                    return True
        return False

    def audit_task_scene_bindings(self) -> None:
        scenes = {int(scene["id"]): scene for scene in self.list_scenes() if scene.get("id") is not None}
        with self.connect() as conn:
            for table in ("sensor_tasks", "control_tasks"):
                rows = conn.execute("SELECT id, scene_id, scene_name, binding_json FROM %s" % table).fetchall()
                for row in rows:
                    binding = json_loads(row["binding_json"], {})
                    raw_scene_id = row["scene_id"] if row["scene_id"] not in (None, "") else binding.get("sceneId")
                    try:
                        scene_id = int(raw_scene_id)
                    except (TypeError, ValueError):
                        scene_id = 0
                    scene = scenes.get(scene_id)
                    if scene:
                        binding["sceneId"] = scene_id
                        conn.execute(
                            "UPDATE %s SET scene_id = ?, scene_name = ?, binding_json = ? WHERE id = ?" % table,
                            (scene_id, scene.get("name") or "", json_dumps(binding), int(row["id"])),
                        )
                    else:
                        conn.execute(
                            "UPDATE %s SET status = 'error', scene_name = '绑定异常' WHERE id = ?" % table,
                            (int(row["id"]),),
                        )

    def _find_algorithm(self, key: str, domain: str) -> Optional[Dict[str, Any]]:
        if not key:
            return None
        algorithm = next(
            (
                item
                for item in self.list_algorithms()
                if item.get("key") == key and item.get("domain") == domain
            ),
            None,
        )
        if algorithm:
            return algorithm
        if domain == "sense" and is_sumo_perception_algorithm(key):
            return sumo_algorithm_by_key(key)
        return None

    def _ensure_algorithm_task_registration(self, domain: str, task: Dict[str, Any]) -> None:
        key = str((task or {}).get("algoKey") or (task or {}).get("algo_key") or "").strip()
        manifest = self.algorithm_catalog.get(key)
        if not manifest or manifest.get("domain") != domain:
            raise ValueError("算法未在后端 Catalog 注册或领域不匹配。")
        if manifest.get("status") != "available":
            raise ValueError("算法后端健康检查未通过：%s" % ((manifest.get("health") or {}).get("message") or key))
        type_name = str((task or {}).get("typeName") or (task or {}).get("type_name") or "").strip()
        if type_name in {"站点保障", "site-priority"}:
            type_name = "节点保障"
        supported_types = {
            str(value)
            for item in manifest.get("taskTypes") or []
            for value in (item.get("value"), item.get("label"))
            if value
        }
        if supported_types and type_name not in supported_types:
            raise ValueError("当前算法不支持任务类型「%s」。" % type_name)

    def _algorithm_plugin_context(self, key: str, **payload: Any) -> Dict[str, Any]:
        manifest = self.algorithm_catalog.get(str(key or ""))
        if not manifest:
            raise ValueError("算法未在后端 Catalog 注册：%s" % key)
        task = payload.get("task") if isinstance(payload.get("task"), dict) else {}
        scene = payload.get("scene") if isinstance(payload.get("scene"), dict) else {}
        runtime = payload.get("runtime") if isinstance(payload.get("runtime"), dict) else {}
        frame = payload.get("frame") if isinstance(payload.get("frame"), dict) else {}
        job = payload.get("job") if isinstance(payload.get("job"), dict) else {}
        context = {
            **payload,
            "manifest": manifest,
            "services": build_algorithm_services(
                self,
                manifest,
                task=task,
                scene=scene,
                runtime=runtime,
                frame=frame,
                job=job,
            ),
        }
        if bool((manifest.get("runner") or {}).get("legacyStoreAccess")):
            context["store"] = self
        return context

    def _normalize_parameter_values(self, values: Dict[str, Any]) -> Dict[str, float]:
        normalized: Dict[str, float] = {}
        for key, value in (values or {}).items():
            try:
                normalized[str(key)] = round(float(value), 4)
            except (TypeError, ValueError):
                continue
        return normalized

    def _task_parameter_summary(self, kind: str, preset: str, fallback: Any = "", values: Optional[Dict[str, Any]] = None) -> str:
        label = preset or str(fallback or "").split("·", 1)[0].strip() or "标准阈值"
        suffix = "采样 1s" if kind == "sense" else "执行等待"
        if kind == "sense" and isinstance(values, dict) and values:
            normalized = self._normalize_parameter_values(values)
            sample = normalized.get("sampleInterval")
            window = normalized.get("resultWindow")
            confidence = normalized.get("confidence")
            parts = []
            if sample:
                parts.append("采样 %ss" % self._format_number(sample))
            if window:
                parts.append("窗口 %ss" % self._format_number(window))
            if confidence is not None:
                parts.append("阈值 %s" % self._format_number(confidence))
            if parts:
                return "%s · %s" % (label, " · ".join(parts))
        if kind == "control" and isinstance(values, dict) and values:
            normalized = self._normalize_parameter_values(values)
            green = normalized.get("greenExtensionSeconds") or normalized.get("requestedSeconds")
            on_min = normalized.get("onTimeMinS")
            on_max = normalized.get("onTimeMaxS")
            late_min = normalized.get("lateSpeedMinKph")
            late_max = normalized.get("lateSpeedMaxKph")
            parts = []
            if green:
                parts.append("绿延 %ss" % self._format_number(green))
            if on_min and on_max:
                parts.append("准点 %s-%ss" % (self._format_number(on_min), self._format_number(on_max)))
            if late_min and late_max:
                parts.append("晚到速度 %s-%skm/h" % (self._format_number(late_min), self._format_number(late_max)))
            if parts:
                return "%s · %s" % (label, " · ".join(parts))
        return "%s · %s" % (label, suffix)

    def _format_number(self, value: float) -> str:
        return str(int(value)) if float(value).is_integer() else ("%.4f" % value).rstrip("0").rstrip(".")

    def _summary_head(self, value: Any) -> str:
        return str(value or "").split("·", 1)[0].strip()

    def _task_data_summary(self, kind: str, task: Dict[str, Any], scene: Optional[Dict[str, Any]]) -> str:
        binding = task.get("binding") if isinstance(task.get("binding"), dict) else {}
        data_source = str(task.get("dataSource") or binding.get("dataSource") or "").strip()
        if kind == "sense":
            source = data_source or "路侧摄像头流"
            return "%s · %s" % (source, self._selected_device_summary(scene, binding.get("deviceIds") or []))
        source = data_source or "流量数据"
        mode = scene.get("dataMode") if scene else "离线数据"
        control_target = self._control_target_summary(scene, binding)
        return "%s · %s" % (control_target or source, mode or "离线数据")

    def _control_target_summary(self, scene: Optional[Dict[str, Any]], binding: Dict[str, Any]) -> str:
        if not scene:
            return ""
        target_id = str(binding.get("controlTargetId") or binding.get("signalDeviceId") or binding.get("spatialBindingId") or "").strip()
        if not target_id:
            return "控制对象自动匹配"
        spatial_binding = next(
            (
                item
                for item in scene.get("spatialBindings") or []
                if str(item.get("id") or "") == target_id
                or str(item.get("targetId") or "") == target_id
                or str(item.get("label") or "") == target_id
            ),
            None,
        )
        if spatial_binding:
            return str(spatial_binding.get("label") or spatial_binding.get("targetId") or target_id)
        device = next(
            (
                item
                for item in normalize_runtime_devices(scene.get("devices") or [])
                if target_id
                in {
                    str(item.get("id") or ""),
                    str(item.get("endpoint") or ""),
                    str(item.get("name") or ""),
                }
            ),
            None,
        )
        return str((device or {}).get("name") or target_id)

    def _selected_device_summary(self, scene: Optional[Dict[str, Any]], device_ids: List[Any]) -> str:
        if not scene:
            return "设备自动匹配"
        selected_ids = {str(item) for item in device_ids or [] if str(item)}
        if not selected_ids:
            return "设备自动匹配"
        devices = [
            device
            for device in sensor_scene_runtime_devices(scene)
            if str(device.get("id")) in selected_ids or str(device.get("name")) in selected_ids
        ]
        if not devices:
            return "设备未匹配"
        return "、".join(str(device.get("name") or device.get("id")) for device in devices)

    def delete_control_task(self, task_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM task_runtime WHERE task_id = ?", (control_runtime_storage_id(task_id),))
            result = conn.execute("DELETE FROM control_tasks WHERE id = ?", (task_id,))
            if result.rowcount <= 0:
                raise ValueError("控制任务不存在。")

    def list_algorithms(self, include_retired: bool = False) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            where = "" if include_retired else " WHERE enabled = 1"
            rows = conn.execute(
                """
                SELECT key, name, domain, input, output, metric, status, implementation,
                       version, runner_mode, manifest_json, health_json, source, enabled, last_seen_at
                FROM algorithms%s ORDER BY domain, key
                """ % where
            ).fetchall()
            return [self._algorithm_from_row(row) for row in rows]

    def register_algorithm(self, algorithm: Dict[str, Any]) -> Dict[str, Any]:
        key = str((algorithm or {}).get("key") or "").strip()
        if not key or not self.algorithm_catalog.get(key):
            raise ValueError("运行时不允许注册任意实现；请部署可信算法包后执行 rescan。")
        item = self.algorithm_catalog.validate(key)
        self.sync_algorithm_catalog()
        return self.get_algorithm(key) or item

    def update_algorithm(self, key: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        if not self.algorithm_catalog.get(key):
            raise ValueError("算法不存在。")
        if patch and any(item not in {"enabled"} for item in patch):
            raise ValueError("算法描述由 manifest 管理，不能通过 API 修改。")
        return self.get_algorithm(key) or self.algorithm_catalog.get(key) or {}

    def get_algorithm(self, key: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT key, name, domain, input, output, metric, status, implementation,
                       version, runner_mode, manifest_json, health_json, source, enabled, last_seen_at
                FROM algorithms WHERE key = ?
                """,
                (key,),
            ).fetchone()
            return self._algorithm_from_row(row) if row else None

    def algorithm_manifest(self, key: str) -> Dict[str, Any]:
        manifest = self.algorithm_catalog.get(key)
        if not manifest:
            raise ValueError("算法不存在。")
        return manifest

    def algorithm_manifest_schema(self) -> Dict[str, Any]:
        try:
            return self.algorithm_catalog.schema_document()
        except AlgorithmManifestError as exc:
            raise ValueError(str(exc)) from exc

    def validate_algorithm(self, key: str) -> Dict[str, Any]:
        try:
            manifest = self.algorithm_catalog.validate(key)
        except AlgorithmManifestError as exc:
            raise ValueError(str(exc)) from exc
        self.sync_algorithm_catalog()
        return manifest

    def rescan_algorithms(self) -> Dict[str, Any]:
        return self.sync_algorithm_catalog()

    def _normalize_algorithm_for_write(self, algorithm: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(algorithm or {})
        key = safe_id(str(item.get("key") or item.get("name") or "").strip())
        if not key:
            raise ValueError("算法 key 不能为空。")
        domain = str(item.get("domain") or "").strip() or "sense"
        if domain not in {"sense", "control"}:
            raise ValueError("算法 domain 必须是 sense 或 control。")
        return {
            "key": key,
            "name": str(item.get("name") or key).strip(),
            "domain": domain,
            "input": str(item.get("input") or "").strip(),
            "output": str(item.get("output") or "").strip(),
            "metric": str(item.get("metric") or "").strip(),
            "status": str(item.get("status") or "registered").strip(),
            "implementation": str(item.get("implementation") or "not_connected").strip(),
        }

    def computer_resources(self) -> List[Dict[str, Any]]:
        algorithms = self.list_algorithms()
        connected = [item for item in algorithms if item.get("status") == "available"]
        return [
            {
                "id": "algorithm-registry",
                "name": "算法注册表",
                "type": "registry",
                "status": "online",
                "capacity": len(algorithms),
                "used": len(algorithms),
                "detail": "Algorithm Catalog · %s 个算法" % len(algorithms),
            },
            {
                "id": "result-provider",
                "name": "结果回放服务",
                "type": "provider",
                "status": "online" if connected else "idle",
                "capacity": len(connected),
                "used": len(connected),
                "detail": "%s 个算法已接入结果提供器" % len(connected),
            },
        ]

    def list_runners(self) -> List[Dict[str, Any]]:
        return build_runner_registry(self.list_algorithms())

    def create_computer_job(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        algorithm_key = str(payload.get("algorithmKey") or payload.get("algoKey") or payload.get("runnerKey") or "").strip()
        algorithm = self.get_algorithm(algorithm_key) if algorithm_key else None
        if not algorithm:
            raise ValueError("算法不存在。")
        runner_mode = str(algorithm.get("runnerMode") or "")
        if str(algorithm.get("status") or "") != "available":
            raise ValueError("算法后端当前不可用。")
        if runner_mode != "batch":
            raise ValueError("持续算法必须通过感知或控制任务启动，不能创建通用 Computer Job。")
        implementation = str(algorithm.get("implementation") or "")
        status = "queued"
        now = now_ms()
        job_id = "job-%s" % now
        params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
        if isinstance(payload.get("input"), dict):
            params = {**params, "input": payload.get("input")}
        job = {
            "id": job_id,
            "jobId": job_id,
            "runnerKey": algorithm_key,
            "algorithmKey": algorithm_key,
            "status": status,
            "algorithm": algorithm,
            "params": params,
            "result": initial_job_result(algorithm, status),
            "trace": [
                {
                    "time": now,
                    "actor": "computer-runtime",
                    "action": "create-job",
                    "detail": "runner=%s implementation=%s" % (algorithm_key, implementation),
                }
            ],
            "message": "算法任务已登记，等待执行器调度。" if status == "queued" else "算法服务未接入。",
            "createdAt": now,
            "updatedAt": now,
        }
        with self.connect() as conn:
            self._insert_computer_job(conn, job)
        return self.get_computer_job(job["jobId"]) or job

    def list_computer_jobs(self, status: str = "", limit: int = 50) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(int(limit or 50), 200))
        with self.connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM computer_jobs WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, safe_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM computer_jobs ORDER BY created_at DESC LIMIT ?",
                    (safe_limit,),
                ).fetchall()
        return [self._computer_job_from_row(row) for row in rows]

    def get_computer_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM computer_jobs WHERE job_id = ?", (job_id,)).fetchone()
        return self._computer_job_from_row(row) if row else None

    def get_computer_job_result(self, job_id: str) -> Dict[str, Any]:
        job = self.get_computer_job(job_id)
        if not job:
            raise ValueError("计算任务不存在。")
        return {
            "job": job,
            "result": job.get("result") or {},
        }

    def run_computer_job(self, job_id: str) -> Dict[str, Any]:
        job = self.get_computer_job(job_id)
        if not job:
            raise ValueError("计算任务不存在。")
        if job.get("status") in {"failed", "rejected"}:
            raise ValueError(job.get("message") or "计算任务不可执行。")
        if job.get("status") in {"succeeded", "done", "cancelled", "timeout"}:
            return job

        algorithm = job.get("algorithm") or self.get_algorithm(str(job.get("algorithmKey") or "")) or {}
        if str(algorithm.get("implementation") or "not_connected") == "not_connected":
            job = self._update_computer_job(
                job,
                "failed",
                "算法服务未接入。",
                initial_job_result(algorithm, "failed"),
                "reject-job",
            )
            return job

        running = self._update_computer_job(
            job,
            "running",
            "Computer runner 正在执行。",
            started_job_result(),
            "start-job",
        )
        result = self._execute_computer_runner(running, algorithm)
        return self._update_computer_job(
            running,
            "succeeded" if result.get("ok") else "failed",
            result.get("summary") or ("执行完成。" if result.get("ok") else "执行失败。"),
            result,
            "finish-job" if result.get("ok") else "fail-job",
            stopped_at=now_ms(),
        )

    def tick_computer_job(self, job_id: str) -> Dict[str, Any]:
        job = self.get_computer_job(job_id)
        if not job:
            raise ValueError("计算任务不存在。")
        status = str(job.get("status") or "")
        if status in {"succeeded", "done", "failed", "rejected", "cancelled", "timeout"}:
            return job

        algorithm = job.get("algorithm") or self.get_algorithm(str(job.get("algorithmKey") or "")) or {}
        if str(algorithm.get("implementation") or "not_connected") == "not_connected":
            return self._update_computer_job(
                job,
                "failed",
                "算法服务未接入。",
                initial_job_result(algorithm, "failed"),
                "reject-job",
            )

        if status == "queued":
            return self._update_computer_job(
                job,
                "running",
                "Computer runner 已领取任务，等待执行完成。",
                started_job_result(),
                "claim-job",
            )

        if status == "running":
            result = self._execute_computer_runner(job, algorithm)
            return self._update_computer_job(
                job,
                "succeeded" if result.get("ok") else "failed",
                result.get("summary") or ("执行完成。" if result.get("ok") else "执行失败。"),
                result,
                "finish-job" if result.get("ok") else "fail-job",
                stopped_at=now_ms(),
            )

        return self._update_computer_job(
            job,
            "running",
            "Computer runner 已恢复未知状态任务。",
            started_job_result(),
            "recover-job",
        )

    def tick_computer_jobs(self, limit: int = 10) -> Dict[str, Any]:
        safe_limit = max(1, min(int(limit or 10), 50))
        candidates = [
            job
            for job in self.list_computer_jobs("", safe_limit * 2)
            if job.get("status") in {"queued", "running"}
        ][:safe_limit]
        advanced = [self.tick_computer_job(str(job.get("jobId") or "")) for job in candidates]
        return {
            "advanced": advanced,
            "count": len(advanced),
        }

    def cancel_computer_job(self, job_id: str, reason: str = "") -> Dict[str, Any]:
        job = self.get_computer_job(job_id)
        if not job:
            raise ValueError("计算任务不存在。")
        if job.get("status") in {"succeeded", "done", "failed", "cancelled", "timeout", "rejected"}:
            return job
        return self._update_computer_job(
            job,
            "cancelled",
            reason or "Computer job 已取消。",
            {**(job.get("result") or {}), "ok": False, "summary": reason or "Computer job 已取消。"},
            "cancel-job",
            stopped_at=now_ms(),
        )

    def timeout_computer_job(self, job_id: str, reason: str = "") -> Dict[str, Any]:
        job = self.get_computer_job(job_id)
        if not job:
            raise ValueError("计算任务不存在。")
        if job.get("status") in {"succeeded", "done", "failed", "cancelled", "timeout", "rejected"}:
            return job
        return self._update_computer_job(
            job,
            "timeout",
            reason or "Computer job 执行超时。",
            {**(job.get("result") or {}), "ok": False, "summary": reason or "Computer job 执行超时。"},
            "timeout-job",
            stopped_at=now_ms(),
        )

    def _execute_computer_runner(self, job: Dict[str, Any], algorithm: Dict[str, Any]) -> Dict[str, Any]:
        plugin = self.algorithm_catalog.plugin(str(algorithm.get("key") or ""))
        if str(algorithm.get("runnerMode") or "") == "batch" and plugin is not None:
            try:
                result = plugin.start(
                    self._algorithm_plugin_context(
                        str(algorithm.get("key") or ""),
                        job=job,
                        algorithm=algorithm,
                    )
                )
            except Exception as exc:
                return {"ok": False, "summary": "批处理插件执行失败：%s" % exc, "artifacts": []}
            if isinstance(result, dict):
                return result
            return {"ok": False, "summary": "批处理插件返回了无效结果。", "artifacts": []}
        return execute_runner(job, algorithm)

    def _is_perception_runner_job(self, job: Dict[str, Any], algorithm: Dict[str, Any]) -> bool:
        implementation = str(algorithm.get("implementation") or "")
        params = job.get("params") if isinstance(job.get("params"), dict) else {}
        return (
            str(algorithm.get("domain") or "") == "sense"
            and implementation == "result_provider"
            and str(params.get("source") or "") == "sensor-runtime"
        )

    def _result_record_id(self, kind: str, task_id: Any, job_id: Any = "") -> str:
        suffix = str(job_id or "latest").replace("/", "-")
        return "%s-task-%s-%s" % (kind, task_id or "unknown", suffix)

    def _execute_perception_runner(self, job: Dict[str, Any], algorithm: Dict[str, Any]) -> Dict[str, Any]:
        params = job.get("params") if isinstance(job.get("params"), dict) else {}
        task_id = params.get("taskId")
        try:
            task_id_int = int(task_id)
        except (TypeError, ValueError):
            return {"ok": False, "summary": "Perception runner 缺少有效 taskId。", "artifacts": []}

        task = self.get_sensor_task(task_id_int)
        if not task:
            return {"ok": False, "summary": "感知任务不存在。", "artifacts": []}
        scene = self.get_scene(int(task["sceneId"])) if task.get("sceneId") else None
        started = self.perception_engine.start_task(task, scene)
        if not started.get("ok"):
            return {"ok": False, "summary": str(started.get("error") or "Perception runner 启动失败。"), "artifacts": []}
        snapshot = self.perception_engine.task_status(task)
        progress = {
            "current": int(snapshot.get("frames") or 0),
            "total": int(snapshot.get("totalFrames") or 0) or 1,
        }
        result_url = "/results/scene_%s/task_%s/result.json" % (task.get("sceneId") or "default", task_id_int)
        result_path = self.static_root / result_url.lstrip("/").replace("/", "\\")
        record = self.upsert_result_record(
            {
                "resultId": self._result_record_id("perception", task_id_int, job.get("jobId")),
                "kind": "perception",
                "sceneId": task.get("sceneId"),
                "taskId": task_id_int,
                "jobId": job.get("jobId") or "",
                "status": snapshot.get("status") or "running",
                "summary": "感知结果由 Perception Runner 写入 ResultStore。",
                "artifactUrl": result_url,
                "artifactPath": str(result_path),
                "metadata": {
                    "algorithmKey": algorithm.get("key"),
                    "runner": "perception_engine",
                    "progress": progress,
                    "cleanupPolicy": "static-result-cache",
                },
            }
        )
        return {
            "ok": True,
            "summary": "Perception runner 已提交任务，结果由 ResultStore 落盘。",
            "artifacts": [
                {
                    "type": "result-store",
                    "name": "result.json",
                    "description": "感知结果将写入 %s。" % result_url,
                    "url": result_url,
                }
            ],
            "progress": progress,
            "runner": {
                "key": job.get("runnerKey"),
                "name": algorithm.get("name"),
                "implementation": "perception_engine",
            },
            "resultStore": {
                "resultId": record.get("resultId"),
                "sceneId": task.get("sceneId"),
                "taskId": task_id_int,
                "jobId": job.get("jobId") or "",
                "status": snapshot.get("status") or "running",
                "artifactUrl": result_url,
            },
        }

    def _update_computer_job(
        self,
        job: Dict[str, Any],
        status: str,
        message: str,
        result: Dict[str, Any],
        action: str,
        stopped_at: Optional[int] = None,
    ) -> Dict[str, Any]:
        now = now_ms()
        trace = list(job.get("trace") or [])
        trace.append(
            {
                "time": now,
                "actor": "computer-runtime",
                "action": action,
                "detail": message,
            }
        )
        next_job = {
            **job,
            "status": status,
            "message": message,
            "result": result,
            "trace": trace,
            "updatedAt": now,
            "stoppedAt": stopped_at if stopped_at is not None else job.get("stoppedAt"),
        }
        with self.connect() as conn:
            self._insert_computer_job(conn, next_job)
        return self.get_computer_job(str(job.get("jobId") or "")) or next_job

    def _insert_computer_job(self, conn: sqlite3.Connection, job: Dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT OR REPLACE INTO computer_jobs(
                job_id, runner_key, algorithm_key, status, params_json, result_json,
                trace_json, message, created_at, updated_at, stopped_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM computer_jobs WHERE job_id = ?), ?), ?, ?)
            """,
            (
                job["jobId"],
                job.get("runnerKey") or job.get("algorithmKey") or "",
                job.get("algorithmKey") or "",
                job.get("status") or "queued",
                json_dumps(job.get("params") or {}),
                json_dumps(job.get("result") or {}),
                json_dumps(job.get("trace") or []),
                job.get("message") or "",
                job["jobId"],
                job.get("createdAt") or now_ms(),
                job.get("updatedAt") or now_ms(),
                job.get("stoppedAt"),
            ),
        )

    def _computer_job_from_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        algorithm = self.get_algorithm(row["algorithm_key"]) or {}
        return {
            "id": row["job_id"],
            "jobId": row["job_id"],
            "runnerKey": row["runner_key"],
            "algorithmKey": row["algorithm_key"],
            "status": row["status"],
            "algorithm": algorithm,
            "params": json_loads(row["params_json"], {}),
            "result": json_loads(row["result_json"], {}),
            "trace": json_loads(row["trace_json"], []),
            "message": row["message"] or "",
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "stoppedAt": row["stopped_at"],
        }

    def infer_algorithm(self, key: str, payload: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        algorithm = next((item for item in self.list_algorithms() if item["key"] == key), None)
        if not algorithm:
            return False, {"error": "算法不存在。"}
        if algorithm.get("runnerMode") != "batch":
            return False, {"error": "持续算法不支持 infer，请创建对应感知或控制任务。", "algorithm": algorithm}
        return False, {"error": "该批处理插件未提供 infer 接口。", "algorithm": algorithm}

    def start_sensor_task(self, task_id: int, focus_point_id: Optional[str] = None) -> Dict[str, Any]:
        task = self.get_sensor_task(task_id)
        if not task:
            raise ValueError("感知任务不存在。")
        self._ensure_algorithm_task_registration("sense", task)
        scene = self.get_scene(int(task["sceneId"])) if task.get("sceneId") else None
        binding = resolve_sensor_task_runtime(task, scene, focus_point_id)
        if not binding["runnable"]:
            runtime = self.get_runtime(task_id)
            runtime.update(
                {
                    "status": "ready",
                    "updatedAt": now_ms(),
                    "source": "sensor-runtime",
                    "error": binding["issue"] or "感知任务无法运行。",
                }
            )
            self._save_runtime(runtime)
            raise ValueError(runtime["error"])
        if self.process_role == "api" and self._is_sumo_sensor_task(task, scene):
            return self._queue_sumo_sensor_task(task_id, task, scene, binding)
        manifest = self.algorithm_catalog.get(str(task.get("algoKey") or ""))
        plugin = self.algorithm_catalog.plugin(str(task.get("algoKey") or ""))
        if manifest and manifest.get("runnerMode") == "sensor-stream" and plugin is not None:
            if not bool((manifest.get("runner") or {}).get("legacyStoreAccess")):
                return self._start_mode_sensor_plugin(task, scene or {}, binding, manifest, plugin)
            return plugin.start(
                self._algorithm_plugin_context(
                    str(task.get("algoKey") or ""),
                    task=task,
                    scene=scene or {},
                    binding=binding,
                    runtime=self.get_control_runtime(task_id),
                )
            )
        task = self.update_sensor_task(task_id, {"status": "running"})
        computer_job = self._run_computer_job_for_sensor_task(task, binding)
        if computer_job.get("status") not in {"succeeded", "done", "queued", "running"}:
            self.update_sensor_task(task_id, {"status": "ready"})
            result = computer_job.get("result") if isinstance(computer_job.get("result"), dict) else {}
            raise ValueError(str(computer_job.get("message") or result.get("summary") or "Computer runner 调度失败。"))
        snapshot = self.perception_engine.task_status(task)
        runtime = {
            "taskId": task_id,
            "status": "running",
            "startedAt": int(float(snapshot.get("startedAt") or time.time()) * 1000) if snapshot.get("startedAt") else now_ms(),
            "updatedAt": now_ms(),
            "stoppedAt": None,
            "cursor": int(snapshot.get("cursor") or 0),
            "latestFrame": snapshot.get("latestFrame"),
            "source": "computer-runtime",
            "error": "",
            "binding": binding,
            "computerJob": self._computer_job_summary(computer_job),
        }
        self._save_runtime(runtime)
        return runtime

    def _is_sumo_sensor_task(self, task: Dict[str, Any], scene: Optional[Dict[str, Any]]) -> bool:
        if not has_sumo_perception(scene):
            return False
        binding = task.get("binding") if isinstance(task.get("binding"), dict) else {}
        requested = str(task.get("dataSource") or binding.get("dataSource") or "").strip()
        return (
            not requested
            or is_sumo_data_source_name(requested)
            or requested in {"场景文件", "场景文件数据"}
            or is_sumo_perception_algorithm(task.get("algoKey"))
        )

    def _queue_sumo_sensor_task(
        self,
        task_id: int,
        task: Dict[str, Any],
        scene: Optional[Dict[str, Any]],
        binding: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not scene:
            raise ValueError("SUMO 感知任务未绑定场景。")
        execution = self.scene_executions.request(int(scene.get("id") or 0))
        self.update_sensor_task(task_id, {"status": "queued"})
        runtime = self.get_runtime(task_id)
        runtime.update(
            {
                "taskId": task_id,
                "status": "queued",
                "updatedAt": now_ms(),
                "stoppedAt": None,
                "source": "scene-scheduler",
                "error": "",
                "binding": binding,
                "streamStatus": "queued",
                "executionId": execution.execution_id,
                "queuePosition": self.scene_executions.queue_position(execution),
                "runMessage": execution.message,
            }
        )
        self._save_runtime(runtime)
        self.realtime_bus.publish_execution(execution.as_dict(self.scene_executions.queue_position(execution)))
        return runtime

    def _active_sumo_perception_stream(self, scene_id: int) -> Dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM perception_stream_runs
                WHERE scene_id = ? AND status = 'running'
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (scene_id,),
            ).fetchone()
        return self._perception_stream_from_row(row) if row else {}

    def _perception_stream_from_row(self, row: Optional[sqlite3.Row]) -> Dict[str, Any]:
        if not row:
            return {}
        return {
            "runId": row["run_id"],
            "sceneId": row["scene_id"],
            "status": row["status"],
            "taskIds": json_loads(row["task_ids_json"], []),
            "startedAt": row["started_at"],
            "updatedAt": row["updated_at"],
            "stoppedAt": row["stopped_at"],
            "simTimeS": row["sim_time_s"],
            "source": row["source"],
            "error": row["error"],
        }

    def _ensure_sumo_perception_stream(self, scene: Dict[str, Any], task_id: int) -> Dict[str, Any]:
        scene_id = int(scene.get("id") or 0)
        if not scene_id:
            raise ValueError("SUMO 感知任务未绑定场景。")
        now = now_ms()
        stream = self._active_sumo_perception_stream(scene_id)
        task_ids = [int(item) for item in stream.get("taskIds") or [] if str(item).isdigit()]
        if task_id not in task_ids:
            task_ids.append(task_id)
        if stream:
            run_id = str(stream.get("runId") or "")
            started_at = int(stream.get("startedAt") or now)
        else:
            run_id = "sumo-scene-%s-%s" % (scene_id, now)
            started_at = now
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO perception_stream_runs(
                    run_id, scene_id, status, task_ids_json, started_at, updated_at, stopped_at, sim_time_s, source, error
                ) VALUES (?, ?, 'running', ?, ?, ?, NULL, COALESCE((SELECT sim_time_s FROM perception_stream_runs WHERE run_id = ?), 0), 'sumo-perception', '')
                """,
                (run_id, scene_id, json_dumps(sorted(task_ids)), started_at, now, run_id),
            )
        try:
            self.sumo_runtime.ensure(scene, run_id)
        except Exception as exc:
            self._update_live_sumo_status(scene_id, run_id, "error", str(exc))
            raise ValueError(str(exc)) from exc
        return self._active_sumo_perception_stream(scene_id)

    def _running_sumo_sensor_tasks_for_scene(self, scene: Dict[str, Any]) -> List[Dict[str, Any]]:
        scene_id = str(scene.get("id") or "")
        tasks = []
        for task in self.list_sensor_tasks():
            if str(task.get("sceneId") or "") != scene_id:
                continue
            if str(task.get("status") or "") != "running":
                continue
            if self._is_sumo_sensor_task(task, scene):
                tasks.append(task)
        return tasks

    def _refresh_sumo_perception_stream(
        self,
        scene: Dict[str, Any],
        stream: Dict[str, Any],
        trigger_task: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        run_id = str(stream.get("runId") or "")
        if not run_id:
            return stream
        scene_id = int(scene.get("id") or 0)
        live_frame = self.sumo_runtime.latest(scene_id)
        if live_frame and str(live_frame.get("runId") or "") == run_id:
            return self._active_sumo_perception_stream(scene_id)
        now = now_ms()
        started_at = int(stream.get("startedAt") or now)
        playback_context = {
            "playbackStartedAt": started_at,
            "startedAt": started_at,
            "playbackStepS": 1.0,
            "playbackSpeed": STATION_PRIORITY_PLAYBACK_SPEED,
            "perceptionRunId": run_id,
        }
        running_tasks = self._running_sumo_sensor_tasks_for_scene(scene)
        if trigger_task and not any(str(item.get("id")) == str(trigger_task.get("id")) for item in running_tasks):
            running_tasks.append(trigger_task)

        task_by_key = {str(item.get("algoKey") or ""): item for item in running_tasks if item.get("algoKey")}
        frames_by_key: Dict[str, Dict[str, Any]] = {}
        sim_time = float(stream.get("simTimeS") or 0)
        for key, type_name in (
            ("sumo-object-perception", "对象感知"),
            ("sumo-event-perception", "事件感知"),
            ("sumo-state-perception", "状态感知"),
        ):
            source_task = task_by_key.get(key) or {
                "id": int((trigger_task or {}).get("id") or 0),
                "sceneId": scene_id,
                "sceneName": scene.get("name") or "",
                "typeName": type_name,
                "algoKey": key,
                "algoName": (sumo_algorithm_by_key(key) or {}).get("name") or type_name,
                "status": "running",
                "binding": {},
            }
            binding = resolve_sensor_task_runtime(source_task, scene, None)
            payload = build_sumo_perception_result(source_task, scene, binding, self.static_root, playback_context)
            frame = payload.get("latestFrame") if isinstance(payload.get("latestFrame"), dict) else {}
            if not frame:
                continue
            frame_summary = frame.get("summary") if isinstance(frame.get("summary"), dict) else {}
            parsed_sim = self._optional_float(frame_summary.get("simTimeS"))
            if parsed_sim is not None:
                sim_time = parsed_sim
            frames_by_key[key] = frame

        self._save_sumo_perception_rows(run_id, scene_id, frames_by_key, sim_time, now)
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE perception_stream_runs
                SET updated_at = ?, sim_time_s = ?, error = ''
                WHERE run_id = ?
                """,
                (now, sim_time, run_id),
            )
        for task in running_tasks:
            key = str(task.get("algoKey") or "")
            frame = frames_by_key.get(key)
            if not frame:
                continue
            runtime = self.get_runtime(int(task.get("id") or 0))
            runtime.update(
                {
                    "taskId": task.get("id"),
                    "status": "running",
                    "startedAt": runtime.get("startedAt") or started_at,
                    "playbackStartedAt": started_at,
                    "updatedAt": now,
                    "stoppedAt": None,
                    "cursor": int(sim_time),
                    "latestFrame": frame,
                    "source": "sumo-perception",
                    "error": "",
                    "binding": resolve_sensor_task_runtime(task, scene, None),
                    "perceptionRunId": run_id,
                    "streamStatus": "running",
                    "simTimeS": sim_time,
                }
            )
            self._save_runtime(runtime)
        return self._active_sumo_perception_stream(scene_id)

    def _save_sumo_perception_rows(
        self,
        run_id: str,
        scene_id: int,
        frames_by_key: Dict[str, Dict[str, Any]],
        sim_time: float,
        now: int,
    ) -> None:
        object_frame = frames_by_key.get("sumo-object-perception") or {}
        event_frame = frames_by_key.get("sumo-event-perception") or {}
        state_frame = frames_by_key.get("sumo-state-perception") or {}
        objects = self._frame_layer_items(object_frame, "objects")
        events = self._frame_layer_items(event_frame, "events")
        states = self._frame_layer_items(state_frame, "states")
        if not events and objects:
            events = [
                {
                    "id": "observe-%s-%s" % (item.get("id") or index, int(sim_time or 0)),
                    "eventKind": "observe",
                    "eventType": "vehicle_observed",
                    "busId": item.get("id") or item.get("vehicleId") or "",
                    "stationName": "SUMO感知流",
                    "simTimeS": float(sim_time or 0),
                    "message": "SUMO 持续感知车辆观测事件",
                }
                for index, item in enumerate(objects[:3])
            ]
        signal_state = self._station_signal_state_for_sim_time(sim_time)
        with self.connect() as conn:
            for item in objects:
                object_id = str(item.get("id") or item.get("vehicleId") or "")
                if not object_id:
                    continue
                self._upsert_perceived_row(conn, "perceived_object_state", "object_id", run_id, scene_id, self._frame_task_id(object_frame), sim_time, object_id, item, now)
                self._upsert_perceived_row(conn, "perceived_motion_state", "object_id", run_id, scene_id, self._frame_task_id(object_frame), sim_time, object_id, item, now)
            for item in states:
                lane_id = str(item.get("laneId") or item.get("id") or item.get("label") or "")
                if lane_id:
                    self._upsert_perceived_row(conn, "perceived_lane_state", "lane_id", run_id, scene_id, self._frame_task_id(state_frame), sim_time, lane_id, item, now)
            for index, item in enumerate(events):
                event_id = str(item.get("id") or item.get("eventId") or "%s-%s-%s" % (item.get("busId") or "event", item.get("eventKind") or "", index))
                self._upsert_perceived_row(conn, "perceived_event", "event_id", run_id, scene_id, self._frame_task_id(event_frame), sim_time, event_id, item, now)
            self._upsert_perceived_row(conn, "perceived_signal_state", "signal_id", run_id, scene_id, None, sim_time, "J9", signal_state, now)

    def _frame_layer_items(self, frame: Dict[str, Any], layer_type: str) -> List[Dict[str, Any]]:
        layers = frame.get("layers") if isinstance(frame.get("layers"), list) else []
        for layer in layers:
            if layer.get("type") == layer_type:
                return [dict(item) for item in (layer.get("items") or []) if isinstance(item, dict)]
        return []

    def _frame_task_id(self, frame: Dict[str, Any]) -> Optional[int]:
        task_id = frame.get("taskId")
        try:
            return int(task_id)
        except (TypeError, ValueError):
            return None

    def _station_signal_state_for_sim_time(self, sim_time: float) -> Dict[str, Any]:
        cycle_s = 163.0
        phase_time = float(sim_time or 0) % cycle_s
        if phase_time < 65:
            phase = 0
            phase_name = "phase_0"
            remaining = 65.0 - phase_time
            signal_supply_state = "priority_green_available"
        elif phase_time < 68:
            phase = 1
            phase_name = "phase_1"
            remaining = 68.0 - phase_time
            signal_supply_state = "yellow_no_request"
        else:
            phase = 3 if phase_time < 130 else 6
            phase_name = "phase_%s" % phase
            remaining = max(0.0, cycle_s - phase_time)
            signal_supply_state = "not_priority_phase"
        return {
            "signal_id": "J9",
            "sim_time_s": float(sim_time or 0),
            "sumo_phase_id": phase_name,
            "phase_index": phase,
            "priority_movement": "east_right_turn_simulated_by_A_east_straight",
            "green_countdown_no_request_s": 12.0,
            "remaining_green_s": remaining,
            "offset_transition_active": False,
            "same_cycle_priority_used": False,
            "feedback_extension_s": 0.0,
            "time_to_next_priority_green_s": 0.0 if phase == 0 else remaining,
            "signal_supply_state": signal_supply_state,
        }

    def _upsert_perceived_row(
        self,
        conn: sqlite3.Connection,
        table: str,
        id_column: str,
        run_id: str,
        scene_id: int,
        task_id: Optional[int],
        sim_time: float,
        entity_id: str,
        payload: Dict[str, Any],
        now: int,
    ) -> None:
        if self.database_backend == "postgresql" and table in {
            "perceived_lane_state",
            "perceived_event",
            "perceived_signal_state",
        }:
            self.database.ensure_perception_history_partitions(now)
            conflict = "%s, created_at" % id_column
            update_clause = "DO NOTHING"
        else:
            conflict = id_column
            update_clause = """
                DO UPDATE SET
                    task_id = excluded.task_id,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
            """
        conn.execute(
            """
            INSERT INTO %s(run_id, scene_id, task_id, sim_time_s, %s, payload_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id, sim_time_s, %s) %s
            """ % (table, id_column, conflict, update_clause),
            (run_id, scene_id, task_id, float(sim_time or 0), entity_id, json_dumps(payload), now, now),
        )

    def _fresh_sumo_perception_stream(self, scene_id: int) -> Dict[str, Any]:
        stream = self._active_sumo_perception_stream(scene_id)
        if not stream:
            return {}
        liveness = self.realtime_bus.latest_liveness(scene_id)
        same_run = str(liveness.get("runId") or "") == str(stream.get("runId") or "")
        frame_at = int(liveness.get("frameTimestamp") or 0)
        if not same_run or now_ms() - frame_at > SUMO_PERCEPTION_FRESHNESS_MS:
            return {}
        execution = self.scene_executions.active_for_scene(scene_id) if hasattr(self, "scene_executions") else None
        if execution and str(execution.run_id or "") == str(stream.get("runId") or "") and not execution.first_frame_persisted_at:
            return {}
        return stream

    def _sumo_stream_has_snapshot(self, run_id: str) -> bool:
        if not run_id:
            return False
        with self.connect() as conn:
            if conn.execute(
                "SELECT 1 FROM vehicle_latest_state WHERE run_id = ? LIMIT 1",
                (run_id,),
            ).fetchone():
                return True
            for table in (
                "perceived_object_state",
                "perceived_motion_state",
                "perceived_lane_state",
                "perceived_signal_state",
            ):
                if conn.execute(
                    "SELECT 1 FROM %s WHERE run_id = ? LIMIT 1" % table,
                    (run_id,),
                ).fetchone():
                    return True
        return False

    def _control_perception_health(self, scene_id: int) -> Dict[str, Any]:
        now = now_ms()
        tasks = [task for task in self.list_sensor_tasks() if str(task.get("sceneId") or "") == str(scene_id)]
        missing = []
        for label, algo_key in CONTROL_REQUIRED_PERCEPTIONS:
            candidates = [
                task
                for task in tasks
                if str(task.get("algoKey") or "") == algo_key or label in str(task.get("typeName") or "")
            ]
            if not candidates or not any(self._sensor_task_is_running(task) for task in candidates):
                missing.append(label)
        stream = self._active_sumo_perception_stream(scene_id)
        if missing:
            return {
                "status": "failed",
                "ageMs": None,
                "lastFrameAt": int(stream.get("updatedAt") or 0) if stream else None,
                "message": "必要感知任务已停止：%s" % "、".join(missing),
            }
        if not stream:
            return {
                "status": "failed",
                "ageMs": None,
                "lastFrameAt": None,
                "message": "SUMO 感知流已停止。",
            }
        liveness = self.realtime_bus.latest_liveness(scene_id)
        realtime_matches = str(liveness.get("runId") or "") == str(stream.get("runId") or "")
        updated_at = int(liveness.get("frameTimestamp") or 0) if realtime_matches else 0
        age_ms = max(0, now - updated_at) if updated_at else SUMO_PERCEPTION_FAILED_MS + 1
        if not realtime_matches and not self._sumo_stream_has_snapshot(str(stream.get("runId") or "")):
            execution = self.scene_executions.active_for_scene(scene_id) if hasattr(self, "scene_executions") else None
            execution_active = bool(execution and str(execution.status or "") in {
                "queued", "starting", "running", "cycle-transition"
            })
            # A cycle writes its new perception run before the new TraCI
            # process has published a frame.  The API process can observe that
            # handoff before Redis has received the new liveness record.  Keep
            # the control session paused while an active runner owns the scene;
            # the runner's explicit stopped/error state remains the authority
            # for a terminal control failure.
            if execution_active:
                status = "waiting" if age_ms <= SUMO_PERCEPTION_WAITING_MS else "degraded"
                message = "下一轮感知首帧准备中，控制已保持。" if status == "waiting" else "下一轮感知首帧仍在准备，控制暂停等待恢复。"
            else:
                status = "failed"
                message = "SUMO 感知流未恢复，场景执行器已停止。"
        elif age_ms <= SUMO_PERCEPTION_FRESHNESS_MS:
            status = "healthy"
            message = "持续感知正常。"
        elif age_ms <= SUMO_PERCEPTION_WAITING_MS:
            status = "waiting"
            message = "感知短暂延迟，控制已保持。"
        elif age_ms <= SUMO_PERCEPTION_FAILED_MS:
            status = "degraded"
            message = "感知延迟超过 15 秒，控制暂停等待恢复。"
        else:
            status = "failed"
            message = "感知超过 30 秒未更新，控制任务已停止。"
        return {
            "status": status,
            "ageMs": age_ms,
            "lastFrameAt": updated_at or None,
            "message": message,
        }

    @staticmethod
    def _recoverable_cycle_wait_error(runtime: Dict[str, Any]) -> bool:
        message = "%s %s" % (runtime.get("error") or "", runtime.get("runMessage") or "")
        return "SUMO 新周期" in message and "首帧" in message

    def recover_cycle_waiting_control_task(self, task: Dict[str, Any]) -> bool:
        """Requeue only controls failed by the former cycle-handoff heuristic."""
        if str(task.get("status") or "") != "error":
            return False
        runtime = self.get_control_runtime(int(task.get("id") or 0))
        if not self._recoverable_cycle_wait_error(runtime):
            return False
        now = now_ms()
        self.update_control_task(int(task.get("id") or 0), {"status": "queued"})
        runtime.update(
            {
                "status": "queued",
                "updatedAt": now,
                "stoppedAt": None,
                "error": "",
                "runStatus": "waiting",
                "runMessage": "新的 SUMO cycle 已恢复，正在重新挂载控制任务。",
                "waitingSince": now,
            }
        )
        self._save_runtime(runtime)
        return True

    def _apply_control_perception_health(
        self,
        task: Dict[str, Any],
        runtime: Dict[str, Any],
        *,
        persist: bool = False,
        fail_task: bool = False,
    ) -> Dict[str, Any]:
        health = self._control_perception_health(int(task.get("sceneId") or 0))
        health_status = str(health.get("status") or "failed")
        previous_health = str(runtime.get("perceptionHealth") or "")
        next_runtime = dict(runtime)
        next_runtime.update(
            {
                "perceptionHealth": health_status,
                "perceptionAgeMs": health.get("ageMs"),
                "lastPerceptionFrameAt": health.get("lastFrameAt"),
            }
        )
        if health_status == "healthy":
            next_runtime.update(
                {
                    "waitingSince": None,
                    "runStatus": "running",
                    "runMessage": "",
                    "error": "",
                }
            )
        else:
            waiting_since = runtime.get("waitingSince")
            if not waiting_since or previous_health == "healthy":
                waiting_since = now_ms()
            next_runtime.update(
                {
                    "waitingSince": waiting_since,
                    "runStatus": health_status,
                    "runMessage": health.get("message") or "",
                }
            )
        if health_status == "failed" and fail_task:
            self.update_control_task(int(task.get("id") or 0), {"status": "error"})
            self._finalize_control_run(task, runtime, "error")
            self.station_priority_runtime.stop(str(runtime.get("controlRunId") or ""))
            self.section_priority_runtime.stop(str(runtime.get("controlRunId") or ""))
            next_runtime.update(
                {
                    "status": "error",
                    "updatedAt": now_ms(),
                    "stoppedAt": now_ms(),
                    "error": health.get("message") or "持续感知已中断。",
                }
            )
            persist = True
        if persist:
            self._save_runtime(next_runtime)
        return next_runtime

    def _detach_sumo_perception_stream_task(self, scene: Dict[str, Any], task_id: int) -> None:
        scene_id = int(scene.get("id") or 0)
        stream = self._active_sumo_perception_stream(scene_id)
        if not stream:
            return
        task_ids = [int(item) for item in stream.get("taskIds") or [] if str(item).isdigit() and int(item) != task_id]
        now = now_ms()
        with self.connect() as conn:
            if task_ids:
                conn.execute(
                    "UPDATE perception_stream_runs SET task_ids_json = ?, updated_at = ? WHERE run_id = ?",
                    (json_dumps(sorted(task_ids)), now, stream.get("runId")),
                )
            else:
                conn.execute(
                    """
                    UPDATE perception_stream_runs
                    SET status = 'stopped', task_ids_json = '[]', updated_at = ?, stopped_at = ?
                    WHERE run_id = ?
                    """,
                    (now, now, stream.get("runId")),
                )
                self.sumo_runtime.stop(scene_id)

    def _publish_live_sumo_frame(self, frame: Dict[str, Any]) -> None:
        scene_id = int(frame.get("sceneId") or 0)
        if not scene_id:
            return
        now = time.monotonic()
        cached_execution = self._scene_execution_epoch.get(scene_id) or {}
        if now - float(cached_execution.get("checkedAt") or 0) >= 3.0:
            execution = self.scene_executions.active_for_scene(scene_id)
            cached_execution = {
                "runId": str((execution.run_id if execution else "") or ""),
                "epoch": int((execution.execution_epoch if execution else 0) or 0),
                "checkedAt": now,
            }
            self._scene_execution_epoch[scene_id] = cached_execution
        if str(cached_execution.get("runId") or "") == str(frame.get("runId") or ""):
            frame["executionEpoch"] = cached_execution.get("epoch") or 0
        last_lease = float(self._realtime_lease_at.get(scene_id) or 0.0)
        if now - last_lease >= 3.0:
            if not self.realtime_bus.acquire_scene_lease(scene_id, self._realtime_owner_id, ttl_s=10):
                raise RuntimeError("场景 %s 检测到重复的 SUMO owner。" % scene_id)
            self._realtime_lease_at[scene_id] = now
        self.realtime_bus.publish_frame(frame)

    def _publish_persist_frame(self, frame: Dict[str, Any]) -> None:
        """Send runner frames to a stable persister shard without blocking TraCI.

        Redis is the normal transport.  During a Redis outage the runner keeps
        a local latest-frame fallback so that a single-process deployment stays
        correct even though cross-process durability is temporarily unavailable.
        """
        scene_id = int(frame.get("sceneId") or 0)
        shard_count = max(1, int(os.getenv("CLAWTLC_PERSIST_SHARDS", "4") or 4))
        if scene_id and self.realtime_bus.submit_persistence_frame(frame, scene_id % shard_count):
            return
        self.persistence_worker.submit(frame)

    def _process_live_sumo_control_frame(self, frame: Dict[str, Any]) -> None:
        run_id = str(frame.get("runId") or "")
        scene_id = int(frame.get("sceneId") or 0)
        if not run_id or not scene_id:
            return
        if self.process_role == "scene-runner":
            execution = self.scene_executions.active_for_scene(scene_id)
            if not execution or str(execution.run_id or "") != run_id:
                return
            if int(frame.get("executionEpoch") or 0) not in {0, int(execution.execution_epoch or 0)}:
                return
        latest = self.realtime_bus.latest_local_frame(scene_id)
        if latest and str(latest.get("runId") or "") != run_id:
            return
        if latest and float(latest.get("simTimeS") or 0) - float(frame.get("simTimeS") or 0) > 2.0:
            return
        self.realtime_bus.publish_control_tick(frame)
        scene = self.get_scene(scene_id) or {}
        self._resume_pending_control_experiment(scene_id)
        for task in self.list_control_tasks(scene_id):
            if str(task.get("status") or "") != "running":
                continue
            try:
                runtime = self.get_control_runtime(int(task.get("id") or 0))
                if self._is_section_priority_control_task(task, scene) and str(
                    runtime.get("sectionCycleMode") or "control"
                ) == "baseline":
                    self._update_section_calibration_runtime(task, runtime, frame)
                    continue
                self._tick_control_plugin(task, scene, runtime, frame)
            except Exception as exc:
                message = "控制任务消费 SUMO 实时帧失败：%s" % exc
                self.update_control_task(int(task.get("id") or 0), {"status": "error"})
                runtime = self.get_control_runtime(int(task.get("id") or 0))
                self._finalize_control_run(task, runtime, "error")
                self._stop_control_plugin(task, runtime)
                runtime.update(
                    {
                        "status": "error",
                        "updatedAt": int(frame.get("timestamp") or now_ms()),
                        "error": message,
                        "runStatus": "error",
                        "runMessage": message,
                    }
                )
                self._save_runtime(runtime)

    def _persist_live_sumo_frame(self, frame: Dict[str, Any]) -> None:
        run_id = str(frame.get("runId") or "")
        scene_id = int(frame.get("sceneId") or 0)
        if not run_id or not scene_id:
            return
        stream = self._active_sumo_perception_stream(scene_id)
        if str(stream.get("runId") or "") != run_id:
            return
        sim_time = float(frame.get("simTimeS") or 0)
        timestamp = int(frame.get("timestamp") or now_ms())
        vehicles = [dict(item) for item in frame.get("vehicles") or [] if isinstance(item, dict)]
        signals = [dict(item) for item in frame.get("signals") or [] if isinstance(item, dict)]
        lane_stats = [dict(item) for item in frame.get("laneStats") or [] if isinstance(item, dict)]
        station_events = self._live_sumo_station_events(run_id, scene_id, vehicles, sim_time)
        control_events = self._transition_live_sumo_control_events(run_id, vehicles, sim_time)
        events = station_events + control_events
        if station_events:
            self._latest_sumo_station_events[scene_id] = [dict(item) for item in station_events]
        if sim_time <= 1.01:
            events.append(
                {
                    "id": "stream-start-%s" % run_id,
                    "eventKind": "stream",
                    "eventType": "perception_stream_started",
                    "stationName": "SUMO持续感知流",
                    "simTimeS": sim_time,
                    "message": "SUMO TraCI 持续感知流已产生首帧。",
                    "visibility": "internal",
                }
            )
        running_tasks = self._running_sumo_sensor_tasks_for_scene(self.get_scene(scene_id) or {})
        task_by_key = {str(item.get("algoKey") or ""): item for item in running_tasks}
        object_task_id = int((task_by_key.get("sumo-object-perception") or {}).get("id") or 0) or None
        state_task_id = int((task_by_key.get("sumo-state-perception") or {}).get("id") or 0) or None
        event_task_id = int((task_by_key.get("sumo-event-perception") or {}).get("id") or 0) or None
        latest_rows: List[Tuple[Any, ...]] = []
        history_rows: List[Tuple[Any, ...]] = []
        ordinary_history_tick = int(sim_time) % ORDINARY_VEHICLE_HISTORY_SAMPLE_S == 0
        for item in vehicles:
            object_id = str(item.get("vehicleId") or item.get("id") or "")
            if not object_id:
                continue
            target_bus = bool(item.get("targetBus")) or bool(SUMO_BUS_ID_PATTERN.search(object_id))
            payload = json_dumps(item)
            latest_rows.append(
                (scene_id, object_id, run_id, object_task_id, sim_time, target_bus, payload, timestamp)
            )
            if target_bus or ordinary_history_tick:
                history_rows.append(
                    (run_id, scene_id, object_task_id, sim_time, object_id, target_bus, payload, timestamp)
                )
        self.database.ensure_vehicle_history_partition(timestamp)
        self.database.ensure_perception_history_partitions(timestamp)
        with self.connect() as conn:
            if latest_rows:
                conn.executemany(
                    """
                    INSERT INTO vehicle_latest_state(
                        scene_id, object_id, run_id, task_id, sim_time_s,
                        target_bus, payload_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(scene_id, object_id) DO UPDATE SET
                        run_id = excluded.run_id,
                        task_id = excluded.task_id,
                        sim_time_s = excluded.sim_time_s,
                        target_bus = excluded.target_bus,
                        payload_json = excluded.payload_json,
                        updated_at = excluded.updated_at
                    """,
                    latest_rows,
                )
            if history_rows:
                if self.database_backend == "postgresql":
                    history_sql = """
                        INSERT INTO vehicle_state_history(
                            run_id, scene_id, task_id, sim_time_s, object_id,
                            target_bus, payload_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(run_id, sim_time_s, object_id, created_at) DO NOTHING
                    """
                else:
                    history_sql = """
                        INSERT INTO vehicle_state_history(
                            run_id, scene_id, task_id, sim_time_s, object_id,
                            target_bus, payload_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(run_id, sim_time_s, object_id) DO UPDATE SET
                            task_id = excluded.task_id,
                            target_bus = excluded.target_bus,
                            payload_json = excluded.payload_json,
                            created_at = excluded.created_at
                    """
                conn.executemany(history_sql, history_rows)
            for item in lane_stats:
                lane_id = str(item.get("laneId") or item.get("segment") or item.get("id") or "")
                if lane_id:
                    self._upsert_perceived_row(conn, "perceived_lane_state", "lane_id", run_id, scene_id, state_task_id, sim_time, lane_id, item, timestamp)
            for item in events:
                event_id = str(item.get("id") or "")
                self._upsert_perceived_row(conn, "perceived_event", "event_id", run_id, scene_id, event_task_id, sim_time, event_id, item, timestamp)
            for item in signals:
                signal_id = str(item.get("tlLogicId") or item.get("junctionId") or "")
                if signal_id:
                    self._upsert_perceived_row(conn, "perceived_signal_state", "signal_id", run_id, scene_id, None, sim_time, signal_id, item, timestamp)
            conn.execute(
                "UPDATE perception_stream_runs SET updated_at = ?, sim_time_s = ?, error = '' WHERE run_id = ?",
                (timestamp, sim_time, run_id),
            )
        if hasattr(self, "scene_executions"):
            execution = self.scene_executions.active_for_scene(scene_id)
            if execution and str(execution.run_id or "") == run_id:
                self.scene_executions.update(
                    execution.execution_id,
                    "running",
                    message="SUMO 感知流运行中。",
                    first_frame_persisted=True,
                    last_persisted_sequence=int(frame.get("sequence") or 0),
                )
        self._maintain_perception_storage(timestamp)
        self._maintain_control_storage(timestamp)
        self._update_cycle_accumulator(run_id, scene_id, vehicles, lane_stats, signals, events, sim_time, timestamp)
        self._update_section_cycle_tracker(run_id, scene_id, vehicles, sim_time, timestamp)
        with self._storage_metrics_lock:
            self._storage_metrics.update(
                {
                    "lastPersistAt": timestamp,
                    "latestVehiclesWritten": len(latest_rows),
                    "historyVehiclesWritten": len(history_rows),
                    "laneRowsWritten": len(lane_stats),
                    "signalRowsWritten": len(signals),
                    "eventRowsWritten": len(events),
                }
            )
        target_buses = [
            item
            for item in vehicles
            if bool(item.get("targetBus")) or bool(SUMO_BUS_ID_PATTERN.search(str(item.get("vehicleId") or item.get("id") or "")))
        ]
        layers_by_key = {
            "sumo-object-perception": [{"type": "objects", "items": target_buses}],
            "sumo-event-perception": [{"type": "events", "items": station_events}],
            "sumo-state-perception": [{"type": "states", "items": lane_stats}],
        }
        for task in running_tasks:
            task_id = int(task.get("id") or 0)
            runtime = self.get_runtime(task_id)
            previous = runtime.get("latestFrame") if isinstance(runtime.get("latestFrame"), dict) else {}
            latest = {
                "taskId": task_id,
                "sceneId": scene_id,
                "index": int(frame.get("sequence") or 0),
                "frameId": frame.get("eventId") or "",
                "timestamp": timestamp,
                "status": "running",
                "media": previous.get("media") if isinstance(previous.get("media"), dict) else {},
                "layers": layers_by_key.get(str(task.get("algoKey") or ""), []),
                "summary": {
                    "source": "sumo-traci-live",
                    "simTimeS": sim_time,
                    "streamStatus": "running",
                    "vehicleCount": len(vehicles),
                    "targetBusCount": len(target_buses),
                    "signalCount": len(signals),
                    "message": "SUMO TraCI 实时帧：%s 辆车，%s 个信号路口。" % (len(vehicles), len(signals)),
                },
            }
            runtime.update(
                {
                    "status": "running",
                    "updatedAt": timestamp,
                    "cursor": int(frame.get("sequence") or 0),
                    "latestFrame": latest,
                    "source": "sumo-traci-live",
                    "error": "",
                    "perceptionRunId": run_id,
                    "streamStatus": "running",
                    "simTimeS": sim_time,
                }
            )
            self._save_runtime(runtime, checkpoint=False)

    def _tick_control_plugin(
        self,
        task: Dict[str, Any],
        scene: Dict[str, Any],
        runtime: Dict[str, Any],
        frame: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        task_id = int(task.get("id") or runtime.get("taskId") or 0)
        with self._control_task_lock(task_id):
            current_task = self.get_control_task(task_id)
            current_runtime = self.get_control_runtime(task_id)
            if not current_task or not self._control_task_is_running(current_task, current_runtime):
                return current_runtime
            expected_run_id = str(runtime.get("controlRunId") or "")
            current_run_id = str(current_runtime.get("controlRunId") or "")
            if expected_run_id and current_run_id and expected_run_id != current_run_id:
                return current_runtime
            task = current_task
            runtime = current_runtime
            key = str(task.get("algoKey") or "")
            plugin = self.algorithm_catalog.plugin(key)
            if plugin is None:
                raise RuntimeError("控制算法插件未加载：%s" % key)
            callback = None
            if self._is_station_priority_control_task(task, scene):
                callback = lambda: self._tick_station_priority_control_task(task, scene, runtime, frame)
            elif self._is_section_priority_control_task(task, scene):
                callback = lambda: self._tick_section_priority_control_task(task, scene, runtime, frame)
            result = plugin.tick(
                self._algorithm_plugin_context(
                    key,
                    task=task,
                    scene=scene,
                    runtime=runtime,
                    frame=frame or {},
                    tick=callback,
                )
            )
            if isinstance(result, dict):
                next_runtime = {
                    **runtime,
                    **result,
                    "taskId": task_id,
                    "updatedAt": now_ms(),
                }
                for key_name in ("controlRunId", "perceptionRunId"):
                    if runtime.get(key_name):
                        next_runtime[key_name] = runtime.get(key_name)
                self._save_runtime(next_runtime, checkpoint=frame is None)
                return next_runtime
            return runtime

    def _control_task_lock(self, task_id: int) -> threading.RLock:
        with self._control_task_locks_guard:
            lock = self._control_task_locks.get(task_id)
            if lock is None:
                lock = threading.RLock()
                self._control_task_locks[task_id] = lock
            return lock

    def _stop_control_plugin(self, task: Dict[str, Any], runtime: Dict[str, Any]) -> Dict[str, Any]:
        key = str(task.get("algoKey") or "")
        plugin = self.algorithm_catalog.plugin(key)

        def stop_builtin_runtime() -> Dict[str, Any]:
            control_run_id = str(runtime.get("controlRunId") or "")
            self.station_priority_runtime.stop(control_run_id)
            self.section_priority_runtime.stop(control_run_id)
            return {}

        if plugin is None:
            return stop_builtin_runtime()
        result = plugin.stop(
            self._algorithm_plugin_context(
                key,
                task=task,
                scene=self.get_scene(int(task.get("sceneId") or 0)) or {},
                runtime=runtime,
                stop=stop_builtin_runtime,
            )
        )
        return result if isinstance(result, dict) else {}

    def _finalize_control_run(self, task: Dict[str, Any], runtime: Dict[str, Any], status: str) -> Dict[str, Any]:
        run_id = str(runtime.get("controlRunId") or "")
        if not run_id:
            return {}
        latest_frame = runtime.get("latestFrame") if isinstance(runtime.get("latestFrame"), dict) else {}
        frame_summary = latest_frame.get("summary") if isinstance(latest_frame.get("summary"), dict) else {}
        summary = frame_summary.get("stationControl") or frame_summary.get("sectionControl") or {}
        evaluation_metrics = self.control_evaluations.finalize_run(
            run_id,
            status,
            float(runtime.get("currentSimTimeS") or runtime.get("simTimeS") or latest_frame.get("simTimeS") or 0.0),
            summary if isinstance(summary, dict) else {},
        )
        self.control_runtime_logs.finalize_run(
            run_id,
            int(task.get("id") or runtime.get("taskId") or 0),
            int(task.get("sceneId")) if task.get("sceneId") not in (None, "") else None,
            status=status,
            sim_time_s=float(runtime.get("currentSimTimeS") or runtime.get("simTimeS") or latest_frame.get("simTimeS") or 0.0),
            summary=summary if isinstance(summary, dict) else {},
        )
        return evaluation_metrics

    def _control_evaluation_fingerprint(self, scene: Dict[str, Any]) -> str:
        try:
            return str(self._section_metric_config(int(scene.get("id") or 0)).get("fingerprint") or "")
        except Exception:
            semantic = scene.get("semanticObjects") if isinstance(scene.get("semanticObjects"), dict) else {}
            payload = {
                "sceneId": scene.get("id"),
                "roadnetId": scene.get("roadnetId"),
                "sumo": semantic.get("sumo") or semantic.get("perceptionSumo") or {},
            }
            return hashlib.sha256(json_dumps(payload).encode("utf-8")).hexdigest()

    def _start_control_evaluation(
        self,
        task: Dict[str, Any],
        scene: Dict[str, Any],
        runtime: Dict[str, Any],
        expected_bus_ids: Iterable[str],
    ) -> None:
        run_id = str(runtime.get("controlRunId") or "")
        if not run_id:
            return
        binding = runtime.get("binding") if isinstance(runtime.get("binding"), dict) else resolve_control_task_runtime(task, scene)
        parameters = self._station_priority_parameter_values(task, binding)
        experiment_parameters = runtime.get("experimentParameterValues")
        if isinstance(experiment_parameters, dict):
            parameters.update(experiment_parameters)
        task_binding = task.get("binding") if isinstance(task.get("binding"), dict) else {}
        manifest = self.algorithm_catalog.get(str(task.get("algoKey") or "")) or {}
        self.control_evaluations.start_run(
            run_id=run_id,
            task=task,
            manifest=manifest,
            parameter_values=parameters,
            parameter_preset=str(runtime.get("experimentParameterPreset") or task_binding.get("parameterPreset") or ""),
            fingerprint=self._control_evaluation_fingerprint(scene),
            expected_bus_ids=expected_bus_ids,
            experiment_id=str(runtime.get("experimentId") or ""),
            variant_id=str(runtime.get("experimentVariantId") or ""),
        )

    @staticmethod
    def _section_baseline_profile_id(scene_id: int) -> str:
        return "section-baseline-scene-%s" % int(scene_id)

    @staticmethod
    def _section_baseline_request_id(task_id: int) -> str:
        return "section-baseline-calibration-task-%s" % int(task_id)

    def _section_metric_config(self, scene_id: int, refresh: bool = False) -> Dict[str, Any]:
        scene_id = int(scene_id)
        if not refresh and scene_id in self._section_metric_configs:
            return dict(self._section_metric_configs[scene_id])
        scene = self.get_scene(scene_id)
        if not scene:
            raise ValueError("区段保障任务绑定场景不存在。")
        config = build_section_metric_config(scene, self.repo_root)
        self._section_metric_configs[scene_id] = dict(config)
        return config

    def _section_baseline_profile(self, scene_id: int, config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        config = config or self._section_metric_config(scene_id)
        record = self.get_result_record(self._section_baseline_profile_id(scene_id)) or {}
        metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
        if not record:
            return {"status": "missing", "fingerprint": config.get("fingerprint") or ""}
        if str(metadata.get("fingerprint") or "") != str(config.get("fingerprint") or ""):
            return {
                **metadata,
                "status": "stale",
                "fingerprint": config.get("fingerprint") or "",
                "previousFingerprint": metadata.get("fingerprint") or "",
                "record": record,
            }
        return {**metadata, "status": str(record.get("status") or "completed"), "record": record}

    def _section_baseline_request(self, task_id: int) -> Dict[str, Any]:
        record = self.get_result_record(self._section_baseline_request_id(task_id)) or {}
        metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
        return {**metadata, "record": record, "status": str(record.get("status") or "")} if record else {}

    def section_baseline_status(self, task_id: int, *, refresh_config: bool = True) -> Dict[str, Any]:
        task = self.get_control_task(task_id)
        if not task:
            raise ValueError("控制任务不存在。")
        scene = self.get_scene(int(task.get("sceneId") or 0))
        if not scene or not self._is_section_priority_control_task(task, scene):
            raise ValueError("仅区段保障控制任务支持实测基线。")
        config = self._section_metric_config(int(scene["id"]), refresh=refresh_config)
        profile = self._section_baseline_profile(int(scene["id"]), config)
        request = self._section_baseline_request(task_id)
        calibration_status = ""
        if request and str(request.get("fingerprint") or "") == str(config.get("fingerprint") or ""):
            request_status = str(request.get("status") or "")
            calibration_status = request_status
            if request_status in {"pending", "calibrating"}:
                status = request_status
            elif request_status == "invalid" and str(profile.get("status") or "") != "completed":
                status = "invalid"
            else:
                status = str(profile.get("status") or "missing")
        else:
            request = {}
            status = str(profile.get("status") or "missing")
        return {
            "taskId": int(task_id),
            "sceneId": int(scene["id"]),
            "status": status,
            "calibrationStatus": calibration_status,
            "source": "live-no-control" if profile.get("status") == "completed" else "",
            "fingerprint": config.get("fingerprint") or "",
            "metricVersion": config.get("metricVersion") or "",
            "segmentLabel": config.get("segmentLabel") or "J11-J12",
            "averageSpeedKph": profile.get("averageSpeedKph"),
            "sampleCount": int(profile.get("sampleCount") or 0),
            "cycleCount": int(profile.get("cycleCount") or 0),
            "calibratedAt": profile.get("calibratedAt"),
            "vehicleResults": profile.get("vehicleResults") or [],
            "requestedCycles": int(request.get("requestedCycles") or 0),
            "completedCycles": int(request.get("completedCycles") or 0),
            "message": request.get("message") or profile.get("message") or "",
        }

    def request_section_baseline_calibration(
        self,
        task_id: int,
        cycle_count: int = 1,
        *,
        automatic: bool = False,
    ) -> Dict[str, Any]:
        task = self.get_control_task(task_id)
        if not task:
            raise ValueError("控制任务不存在。")
        scene = self.get_scene(int(task.get("sceneId") or 0))
        if not scene or not self._is_section_priority_control_task(task, scene):
            raise ValueError("仅区段保障控制任务支持实测基线校准。")
        if int(cycle_count) not in {1, 3}:
            raise ValueError("基线校准仅支持 1 轮或 3 轮。")
        runtime = self.get_control_runtime(task_id)
        if not self._control_task_is_running(task, runtime):
            raise ValueError("请先启动区段保障控制任务，再安排下一轮基线校准。")
        current = self._section_baseline_request(task_id)
        if str(current.get("status") or "") == "calibrating":
            return self.section_baseline_status(task_id)
        config = self._section_metric_config(int(scene["id"]), refresh=True)
        record = self.upsert_result_record(
            {
                "resultId": self._section_baseline_request_id(task_id),
                "kind": "section-baseline-calibration",
                "sceneId": int(scene["id"]),
                "taskId": int(task_id),
                "status": "pending",
                "summary": "区段实测基线已安排在下一轮完整 SUMO cycle。",
                "metadata": {
                    "fingerprint": config.get("fingerprint") or "",
                    "metricVersion": config.get("metricVersion") or "",
                    "requestedCycles": int(cycle_count),
                    "completedCycles": 0,
                    "cycleRunIds": [],
                    "automatic": bool(automatic),
                    "requestedAt": now_ms(),
                    "message": "等待当前 cycle 完成，下一轮将关闭区段控制并校准基线。",
                },
            }
        )
        runtime["baselineStatus"] = "pending"
        runtime["runMessage"] = "实测基线已排队，将在下一轮 SUMO 开始校准。"
        self._save_runtime(runtime)
        return self.section_baseline_status(task_id)

    def _ensure_section_baseline_request(self, task: Dict[str, Any]) -> Dict[str, Any]:
        status = self.section_baseline_status(int(task.get("id") or 0))
        if status.get("status") in {"missing", "stale", "invalid"}:
            return self.request_section_baseline_calibration(int(task.get("id") or 0), 1, automatic=True)
        return status

    def _running_section_task_for_scene(self, scene_id: int) -> Optional[Dict[str, Any]]:
        scene = self.get_scene(scene_id)
        for task in self.list_control_tasks(scene_id):
            if str(task.get("status") or "") == "running" and self._is_section_priority_control_task(task, scene):
                return task
        return None

    def _update_section_cycle_tracker(
        self,
        run_id: str,
        scene_id: int,
        vehicles: List[Dict[str, Any]],
        sim_time_s: float,
        timestamp: int,
    ) -> None:
        task = self._running_section_task_for_scene(scene_id)
        if not task:
            return
        runtime = self.get_control_runtime(int(task.get("id") or 0))
        mode = str(runtime.get("sectionCycleMode") or "control")
        tracker = self._section_cycle_trackers.get(run_id)
        if tracker is None:
            tracker = SectionCycleMetricTracker(
                run_id=run_id,
                scene_id=scene_id,
                task_id=int(task.get("id") or 0),
                mode=mode,
                config=self._section_metric_config(scene_id),
                started_at=timestamp,
            )
            self._section_cycle_trackers[run_id] = tracker
        tracker.update(vehicles, sim_time_s)

    def _latest_section_control_cycle(self, task_id: int, fingerprint: str) -> Dict[str, Any]:
        for record in self.list_result_records(task_id=task_id, kind="section-control-cycle", limit=20):
            metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
            if record.get("status") == "completed" and str(metadata.get("fingerprint") or "") == fingerprint:
                return {"record": record, **metadata}
        return {}

    def _finalize_section_cycle(
        self,
        scene_id: int,
        run_id: str,
        reason: str,
        stopped_at: int,
    ) -> Dict[str, Any]:
        tracker = self._section_cycle_trackers.pop(run_id, None)
        if not tracker:
            return {}
        cycle = tracker.finalize(reason, stopped_at)
        kind = "section-baseline-cycle" if tracker.mode == "baseline" else "section-control-cycle"
        result_id = "%s:%s" % (kind, run_id)
        if tracker.mode == "baseline":
            request = self._section_baseline_request(tracker.task_id)
            request_status = str(request.get("status") or "")
            if request_status != "calibrating":
                return cycle
            self.upsert_result_record(
                {
                    "resultId": result_id,
                    "kind": kind,
                    "sceneId": scene_id,
                    "taskId": tracker.task_id,
                    "status": cycle["status"],
                    "summary": "J11-J12 无控制基线 cycle：%s" % cycle["status"],
                    "metadata": cycle,
                }
            )
            if cycle["status"] != "completed":
                self.upsert_result_record(
                    {
                        "resultId": self._section_baseline_request_id(tracker.task_id),
                        "kind": "section-baseline-calibration",
                        "sceneId": scene_id,
                        "taskId": tracker.task_id,
                        "status": "invalid",
                        "summary": "基线校准轮不完整，未覆盖已有基线。",
                        "metadata": {
                            **request,
                            "status": None,
                            "record": None,
                            "message": "目标公交未全部完成，基线校准无效。",
                            "invalidRunId": run_id,
                        },
                    }
                )
                return cycle
            cycle_run_ids = [str(item) for item in request.get("cycleRunIds") or []]
            if run_id not in cycle_run_ids:
                cycle_run_ids.append(run_id)
            completed_cycles = len(cycle_run_ids)
            requested_cycles = max(1, int(request.get("requestedCycles") or 1))
            if completed_cycles < requested_cycles:
                self.upsert_result_record(
                    {
                        "resultId": self._section_baseline_request_id(tracker.task_id),
                        "kind": "section-baseline-calibration",
                        "sceneId": scene_id,
                        "taskId": tracker.task_id,
                        "status": "calibrating",
                        "summary": "区段实测基线校准中。",
                        "metadata": {
                            **request,
                            "status": None,
                            "record": None,
                            "cycleRunIds": cycle_run_ids,
                            "completedCycles": completed_cycles,
                            "message": "已完成 %s/%s 个无控制 cycle。" % (completed_cycles, requested_cycles),
                        },
                    }
                )
                return cycle
            baseline_cycles = []
            for cycle_run_id in cycle_run_ids:
                record = self.get_result_record("section-baseline-cycle:%s" % cycle_run_id) or {}
                metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
                if record.get("status") == "completed":
                    baseline_cycles.append(metadata)
            aggregate = aggregate_baseline_cycles(baseline_cycles)
            profile_metadata = {
                **aggregate,
                "fingerprint": cycle.get("fingerprint") or "",
                "metricVersion": cycle.get("metricVersion") or "",
                "calibratedAt": stopped_at,
                "cycleRunIds": cycle_run_ids,
                "message": "基线来自 %s 个完整无控制 SUMO cycle。" % len(baseline_cycles),
            }
            self.upsert_result_record(
                {
                    "resultId": self._section_baseline_profile_id(scene_id),
                    "kind": "section-baseline",
                    "sceneId": scene_id,
                    "taskId": tracker.task_id,
                    "status": "completed",
                    "summary": "J11-J12 实测基线 %.3f km/h" % float(aggregate.get("averageSpeedKph") or 0.0),
                    "metadata": profile_metadata,
                }
            )
            self.upsert_result_record(
                {
                    "resultId": self._section_baseline_request_id(tracker.task_id),
                    "kind": "section-baseline-calibration",
                    "sceneId": scene_id,
                    "taskId": tracker.task_id,
                    "status": "completed",
                    "summary": "区段实测基线校准完成。",
                    "metadata": {**request, **profile_metadata, "status": None, "record": None, "completedCycles": completed_cycles},
                }
            )
            return cycle
        profile = self._section_baseline_profile(scene_id, dict(tracker.config))
        comparison = compare_control_cycle(cycle, profile) if profile.get("status") == "completed" else {}
        expected = int(cycle.get("expectedBusCount") or 0)
        paired = int(comparison.get("pairedSampleCount") or 0)
        valid = cycle.get("status") == "completed" and expected > 0 and paired == expected
        cycle = {**cycle, **comparison, "status": "completed" if valid else "invalid"}
        self.upsert_result_record(
            {
                "resultId": result_id,
                "kind": kind,
                "sceneId": scene_id,
                "taskId": tracker.task_id,
                "status": cycle["status"],
                "summary": "J11-J12 控制 cycle：%s" % cycle["status"],
                "metadata": cycle,
            }
        )
        return cycle

    def _next_section_cycle_mode(self, task: Dict[str, Any], next_run_id: str) -> str:
        request = self._section_baseline_request(int(task.get("id") or 0))
        if str(request.get("status") or "") not in {"pending", "calibrating"}:
            return "control"
        self.upsert_result_record(
            {
                "resultId": self._section_baseline_request_id(int(task.get("id") or 0)),
                "kind": "section-baseline-calibration",
                "sceneId": int(task.get("sceneId") or 0),
                "taskId": int(task.get("id") or 0),
                "status": "calibrating",
                "summary": "区段实测基线校准中。",
                "metadata": {
                    **request,
                    "status": None,
                    "record": None,
                    "currentRunId": next_run_id,
                    "message": "当前 cycle 不下发区段控制命令，仅采集 J11-J12 基线。",
                },
            }
        )
        return "baseline"

    def _decorate_section_summary(
        self,
        task: Dict[str, Any],
        runtime: Dict[str, Any],
        summary: Dict[str, Any],
    ) -> Dict[str, Any]:
        scene_id = int(task.get("sceneId") or 0)
        config = self._section_metric_config(scene_id)
        baseline = self.section_baseline_status(int(task.get("id") or 0), refresh_config=False)
        tracker = self._section_cycle_trackers.get(str(runtime.get("perceptionRunId") or ""))
        progress = tracker.progress() if tracker else {"expectedBusCount": 0, "completedBusCount": 0}
        last_cycle = self._latest_section_control_cycle(int(task.get("id") or 0), str(config.get("fingerprint") or ""))
        last_cycle_view = {key: value for key, value in last_cycle.items() if key != "record"}
        metrics = summary.get("metrics") if isinstance(summary.get("metrics"), dict) else {}
        cycle_mode = str(runtime.get("sectionCycleMode") or "control")
        metrics.update(
            {
                "baselineStatus": baseline.get("status") or "missing",
                "baselineCalibrationStatus": baseline.get("calibrationStatus") or "",
                "baselineSource": baseline.get("source") or "",
                "baselineCalibratedAt": baseline.get("calibratedAt"),
                "baselineCycleCount": int(baseline.get("cycleCount") or 0),
                "baselineRequestedCycles": int(baseline.get("requestedCycles") or 0),
                "baselineCompletedCycles": int(baseline.get("completedCycles") or 0),
                "baselineMessage": baseline.get("message") or "",
                "baselineAvgKph": float(baseline.get("averageSpeedKph") or 0.0),
                "baselineCompleted": int(baseline.get("sampleCount") or 0),
                "priorityAvgKph": float(last_cycle_view.get("controlAverageSpeedKph") or 0.0),
                "improvementPct": float(last_cycle_view.get("improvementPct") or 0.0),
                "priorityCompleted": int(progress.get("completedBusCount") or 0),
                "expectedBusCount": int(progress.get("expectedBusCount") or 0),
                "completedBusCount": int(progress.get("completedBusCount") or 0),
                "cycleResultStatus": "calibrating" if cycle_mode == "baseline" else "calculating",
                "lastCompletedCycle": last_cycle_view or None,
            }
        )
        summary["metrics"] = metrics
        summary["completedCycleVehicles"] = last_cycle_view.get("vehicleResults") or []
        summary["runStatus"] = "calibrating-baseline" if cycle_mode == "baseline" else summary.get("runStatus") or "running"
        return summary

    def _update_section_calibration_runtime(
        self,
        task: Dict[str, Any],
        runtime: Dict[str, Any],
        frame: Dict[str, Any],
    ) -> Dict[str, Any]:
        lane_rows = [dict(row) for row in frame.get("laneStats") or [] if isinstance(row, dict)]
        segment_rows = [row for row in lane_rows if str(row.get("segment") or "") == "J11-J12"]
        metric_rows = segment_rows or [
            row for row in lane_rows if str(row.get("laneId") or "").split("_", 1)[0] in {"255", "201", "117"}
        ]
        vehicle_count = sum(int(row.get("vehicleCount") or 0) for row in metric_rows)
        weighted_speed = sum(
            int(row.get("vehicleCount") or 0) * float(row.get("averageSpeedKph") or 0.0) for row in metric_rows
        )
        summary = {
            "taskId": task.get("id"),
            "sceneId": task.get("sceneId"),
            "currentSimTimeS": float(frame.get("simTimeS") or 0.0),
            "simTimeS": float(frame.get("simTimeS") or 0.0),
            "source": "platform-section-baseline-calibration",
            "sourceLabel": "平台持续感知 · J11-J12 无控制基线校准",
            "scope": "J11-J12 实测区段（255 -> 117）",
            "strategy": "无控制基线",
            "runStatus": "calibrating-baseline",
            "commands": [],
            "effects": [],
            "allCommands": [],
            "allEffects": [],
            "currentVehicleSpeeds": [],
            "currentLaneSpeeds": lane_rows,
            "metrics": {
                "segment": "J11_to_J12",
                "segmentLabel": "J11-J12",
                "approach": "J12 approach",
                "selectedStrategy": "无控制基线",
                "fixedExtensionS": 0,
                "currentAverageSpeedKph": round(weighted_speed / vehicle_count, 3) if vehicle_count else 0.0,
                "currentVehicleCount": vehicle_count,
                "currentQueueVehicleCount": sum(int(row.get("queueVehicleCount", row.get("queueCount", 0)) or 0) for row in metric_rows),
                "currentStoppedVehicleCount": sum(int(row.get("stoppedVehicleCount", row.get("stoppedCount", 0)) or 0) for row in metric_rows),
            },
        }
        summary = self._decorate_section_summary(task, runtime, summary)
        timestamp = int(frame.get("timestamp") or now_ms())
        runtime.update(
            {
                "status": "running",
                "updatedAt": timestamp,
                "cursor": int(frame.get("sequence") or 0),
                "latestFrame": {"timestamp": timestamp, "simTimeS": frame.get("simTimeS") or 0, "summary": {"sectionControl": summary}},
                "source": "section-baseline-calibration",
                "error": "",
                "controlCommand": {},
                "currentSimTimeS": float(frame.get("simTimeS") or 0.0),
                "runStatus": "calibrating-baseline",
                "runMessage": "当前 SUMO cycle 正在采集无控制基线，不下发控制命令。",
            }
        )
        self._save_runtime(runtime, checkpoint=frame is None)
        return runtime

    def _rollover_live_sumo_cycle(
        self,
        scene_id: int,
        run_id: str,
        next_run_id: str,
        reason: str,
        sim_time_s: float,
    ) -> bool:
        with self._sumo_cycle_lock:
            stream = self._active_sumo_perception_stream(scene_id)
            if str(stream.get("runId") or "") != str(run_id) or str(stream.get("status") or "") != "running":
                return False
            scene = self.get_scene(scene_id)
            if not scene:
                return False
            running_tasks = self._running_sumo_sensor_tasks_for_scene(scene)
            if not running_tasks:
                return False
            now = now_ms()
            task_ids = sorted(int(task.get("id") or 0) for task in running_tasks if task.get("id"))
            self._finalize_section_cycle(scene_id, run_id, reason, now)
            running_control_tasks = [
                task
                for task in self.list_control_tasks(scene_id)
                if str(task.get("status") or "") == "running"
            ]
            next_section_modes = {
                int(task.get("id") or 0): self._next_section_cycle_mode(task, next_run_id)
                for task in running_control_tasks
                if self._is_section_priority_control_task(task, scene)
            }
            message = (
                "目标公交已全部完成，自动开始下一轮 SUMO。"
                if reason == "target-buses-completed"
                else "SUMO 达到 %.0fs 周期上限，自动开始下一轮。" % sim_time_s
            )
            with self.connect() as conn:
                conn.execute(
                    """
                    UPDATE perception_stream_runs
                    SET status = 'cycled', updated_at = ?, stopped_at = ?, sim_time_s = ?, error = ''
                    WHERE run_id = ? AND status = 'running'
                    """,
                    (now, now, float(sim_time_s), run_id),
                )
                conn.execute(
                    """
                    INSERT INTO perception_stream_runs(
                        run_id, scene_id, status, task_ids_json, started_at, updated_at,
                        stopped_at, sim_time_s, source, error
                    ) VALUES (?, ?, 'running', ?, ?, ?, NULL, 0, 'sumo-perception-cycle', '')
                    """,
                    (next_run_id, scene_id, json_dumps(task_ids), now, now),
                )
                self._save_perception_run_summary(
                    conn,
                    run_id,
                    scene_id,
                    reason,
                    sim_time_s,
                    now,
                )
                for table in (
                    "perceived_object_state",
                    "perceived_motion_state",
                    "perceived_lane_state",
                    "perceived_event",
                    "perceived_signal_state",
                ):
                    conn.execute("DELETE FROM %s WHERE run_id = ?" % table, (run_id,))
            self._sumo_station_presence.pop(run_id, None)
            self._sumo_control_zone_presence.pop(run_id, None)
            self._latest_sumo_station_events.pop(scene_id, None)
            for task in running_tasks:
                runtime = self.get_runtime(int(task.get("id") or 0))
                runtime.update(
                    {
                        "status": "running",
                        "updatedAt": now,
                        "stoppedAt": None,
                        "cursor": 0,
                        "latestFrame": {
                            "taskId": task.get("id"),
                            "sceneId": scene_id,
                            "timestamp": now,
                            "status": "running",
                            "layers": [],
                            "summary": {
                                "source": "sumo-traci-live",
                                "simTimeS": 0,
                                "streamStatus": "running",
                                "message": message,
                            },
                        },
                        "source": "sumo-traci-live",
                        "error": "",
                        "perceptionRunId": next_run_id,
                        "streamStatus": "running",
                        "simTimeS": 0,
                    }
                )
                self._save_runtime(runtime)
            for task in running_control_tasks:
                runtime = self.get_control_runtime(int(task.get("id") or 0))
                old_control_run_id = str(runtime.get("controlRunId") or "")
                evaluation_metrics = self._finalize_control_run(task, runtime, "cycle-completed")
                experiment_context = self._prepare_experiment_next_cycle(task, runtime, evaluation_metrics)
                self.station_priority_runtime.stop(old_control_run_id)
                self.section_priority_runtime.stop(old_control_run_id)
                if experiment_context.get("done"):
                    self.update_control_task(int(task.get("id") or 0), {"status": "ready"})
                    runtime.update(
                        {
                            "status": "ready",
                            "updatedAt": now,
                            "stoppedAt": now,
                            "controlRunId": "",
                            "runStatus": "completed",
                            "runMessage": "参数实验已完成，持续感知保持运行。",
                            "experimentId": experiment_context.get("experimentId") or "",
                            "experimentVariantId": "",
                            "experimentParameterValues": {},
                        }
                    )
                    self._save_runtime(runtime)
                    continue
                is_section = self._is_section_priority_control_task(task, scene)
                next_mode = next_section_modes.get(int(task.get("id") or 0), "control")
                next_message = (
                    "下一轮正在采集 J11-J12 无控制实测基线，不下发区段控制命令。"
                    if is_section and next_mode == "baseline"
                    else message
                )
                control_key = "sectionControl" if is_section else "stationControl"
                latest_frame = dict(runtime.get("latestFrame") or {})
                summary = dict(latest_frame.get("summary") or {})
                control_summary = dict(summary.get(control_key) or {})
                control_summary.update(
                    {
                        "runStatus": "calibrating-baseline" if is_section and next_mode == "baseline" else "waiting",
                        "perceptionRunId": next_run_id,
                        "message": next_message,
                    }
                )
                summary[control_key] = control_summary
                latest_frame["summary"] = summary
                runtime.update(
                    {
                        "status": "running",
                        "updatedAt": now,
                        "stoppedAt": None,
                        "cursor": 0,
                        "latestFrame": latest_frame,
                        "error": "",
                        "controlRunId": "",
                        "perceptionRunId": next_run_id,
                        "currentSimTimeS": 0,
                        "perceptionHealth": "waiting",
                        "perceptionAgeMs": 0,
                        "lastPerceptionFrameAt": now,
                        "waitingSince": now,
                        "runStatus": "calibrating-baseline" if is_section and next_mode == "baseline" else "waiting",
                        "runMessage": next_message,
                        "sectionCycleMode": next_mode if is_section else runtime.get("sectionCycleMode"),
                        "baselineStatus": "calibrating" if is_section and next_mode == "baseline" else runtime.get("baselineStatus"),
                        **experiment_context,
                    }
                )
                self._save_runtime(runtime)
            return True

    def _maintain_perception_storage(
        self,
        timestamp: int,
    ) -> None:
        with self._storage_metrics_lock:
            last_run = int(self._storage_metrics.get("lastMaintenanceAt") or 0)
        if timestamp - last_run < PERCEPTION_MAINTENANCE_INTERVAL_MS:
            return
        cutoff = timestamp - PERCEPTION_HISTORY_RETENTION_MS
        status = "succeeded"
        detail: Dict[str, Any] = {"cutoff": cutoff, "droppedPartitions": []}
        try:
            if self.database_backend == "postgresql":
                detail["droppedPartitions"] = self.database.drop_vehicle_history_before(cutoff)
            else:
                with self.connect() as conn:
                    conn.execute("DELETE FROM vehicle_state_history WHERE created_at < ?", (cutoff,))
                    for table in (
                        "perceived_object_state",
                        "perceived_motion_state",
                        "perceived_lane_state",
                        "perceived_event",
                        "perceived_signal_state",
                    ):
                        conn.execute("DELETE FROM %s WHERE created_at < ?" % table, (cutoff,))
        except Exception as exc:
            status = "error"
            detail["error"] = str(exc)
        with self.connect() as conn:
            if self.database_backend == "postgresql":
                for table in ("perceived_object_state", "perceived_motion_state"):
                    conn.execute("DELETE FROM %s WHERE created_at < ?" % table, (cutoff,))
            conn.execute(
                """
                INSERT INTO storage_maintenance(key, last_run_at, status, detail_json, updated_at)
                VALUES ('perception-retention', ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    last_run_at = excluded.last_run_at,
                    status = excluded.status,
                    detail_json = excluded.detail_json,
                    updated_at = excluded.updated_at
                """,
                (timestamp, status, json_dumps(detail), timestamp),
            )
        with self._storage_metrics_lock:
            self._storage_metrics["lastMaintenanceAt"] = timestamp
            self._storage_metrics["lastMaintenanceError"] = detail.get("error") or ""

    def _maintain_control_storage(self, timestamp: int) -> None:
        if timestamp - self._last_control_maintenance_at < CONTROL_DIAGNOSTIC_MAINTENANCE_INTERVAL_MS:
            return
        self._last_control_maintenance_at = timestamp
        cutoff = self.control_runtime_logs.diagnostic_cutoff_ms(timestamp)
        status = "succeeded"
        detail: Dict[str, Any] = {
            "cutoff": cutoff,
            "retentionHours": self.control_runtime_logs.policy.diagnostics_retention_hours,
            "droppedPartitions": [],
            "deletedRows": 0,
            "checkpointSamplesDeleted": 0,
            "checkpointPartitions": [],
            "consecutiveFailures": 0,
            "alert": False,
        }
        try:
            if self.database_backend == "postgresql":
                detail["droppedPartitions"] = self.database.drop_history_partitions_before(
                    cutoff,
                    ("control_runtime_diagnostics",),
                )
                detail["checkpointPartitions"] = self.database.drop_history_partitions_before(
                    timestamp - 30 * 24 * 60 * 60 * 1000,
                    ("control_checkpoint_samples",),
                )
            else:
                with self.connect() as conn:
                    deleted = conn.execute(
                        """
                        DELETE FROM control_runtime_diagnostics
                        WHERE id IN (
                            SELECT id FROM control_runtime_diagnostics
                            WHERE created_at < ?
                            ORDER BY id ASC
                            LIMIT 5000
                        )
                        """,
                        (cutoff,),
                    )
                    detail["deletedRows"] = deleted.rowcount
            if self.database_backend != "postgresql":
                detail["checkpointSamplesDeleted"] = self.control_evaluations.cleanup_samples()
        except Exception as exc:
            status = "error"
            detail["error"] = str(exc)
        with self.connect() as conn:
            previous = conn.execute(
                "SELECT detail_json FROM storage_maintenance WHERE key = 'control-diagnostics-retention'"
            ).fetchone()
            previous_detail = json_loads(previous["detail_json"], {}) if previous else {}
            if status == "error":
                detail["consecutiveFailures"] = int(previous_detail.get("consecutiveFailures") or 0) + 1
                detail["alert"] = detail["consecutiveFailures"] >= 2
            conn.execute(
                """
                INSERT INTO storage_maintenance(key, last_run_at, status, detail_json, updated_at)
                VALUES ('control-diagnostics-retention', ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    last_run_at = excluded.last_run_at,
                    status = excluded.status,
                    detail_json = excluded.detail_json,
                    updated_at = excluded.updated_at
                """,
                (timestamp, status, json_dumps(detail), timestamp),
            )

    def _update_cycle_accumulator(
        self,
        run_id: str,
        scene_id: int,
        vehicles: List[Dict[str, Any]],
        lane_stats: List[Dict[str, Any]],
        signals: List[Dict[str, Any]],
        events: List[Dict[str, Any]],
        sim_time_s: float,
        timestamp: int,
    ) -> None:
        accumulator = self._cycle_accumulators.setdefault(
            run_id,
            {
                "sceneId": scene_id,
                "startedAt": timestamp,
                "vehicleIds": set(),
                "targetBusIds": set(),
                "speedTotalKph": 0.0,
                "speedSamples": 0,
                "stoppedSamples": 0,
                "laneSamples": 0,
                "signalSamples": 0,
                "eventCount": 0,
            },
        )
        for vehicle in vehicles:
            vehicle_id = str(vehicle.get("vehicleId") or vehicle.get("id") or "")
            if not vehicle_id:
                continue
            accumulator["vehicleIds"].add(vehicle_id)
            if bool(vehicle.get("targetBus")) or bool(SUMO_BUS_ID_PATTERN.search(vehicle_id)):
                accumulator["targetBusIds"].add(vehicle_id)
            speed = float(vehicle.get("speedKph") or float(vehicle.get("speedMps") or 0) * 3.6)
            accumulator["speedTotalKph"] += speed
            accumulator["speedSamples"] += 1
            if speed < 1.0:
                accumulator["stoppedSamples"] += 1
        accumulator["laneSamples"] += len(lane_stats)
        accumulator["signalSamples"] += len(signals)
        accumulator["eventCount"] += len(events)
        accumulator["simTimeS"] = float(sim_time_s)
        accumulator["updatedAt"] = timestamp

    def _save_perception_run_summary(
        self,
        conn: DatabaseConnection,
        run_id: str,
        scene_id: int,
        reason: str,
        sim_time_s: float,
        stopped_at: int,
    ) -> None:
        accumulator = self._cycle_accumulators.pop(run_id, {})
        speed_samples = int(accumulator.get("speedSamples") or 0)
        summary = {
            "vehicleCount": len(accumulator.get("vehicleIds") or []),
            "targetBusCount": len(accumulator.get("targetBusIds") or []),
            "averageSpeedKph": round(float(accumulator.get("speedTotalKph") or 0) / speed_samples, 3)
            if speed_samples
            else 0,
            "stoppedSampleCount": int(accumulator.get("stoppedSamples") or 0),
            "laneSampleCount": int(accumulator.get("laneSamples") or 0),
            "signalSampleCount": int(accumulator.get("signalSamples") or 0),
            "eventCount": int(accumulator.get("eventCount") or 0),
        }
        started_at = int(accumulator.get("startedAt") or stopped_at)
        conn.execute(
            """
            INSERT INTO perception_run_summaries(
                run_id, scene_id, status, reason, started_at, stopped_at,
                sim_time_s, summary_json, created_at, updated_at
            ) VALUES (?, ?, 'completed', ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                status = excluded.status,
                reason = excluded.reason,
                stopped_at = excluded.stopped_at,
                sim_time_s = excluded.sim_time_s,
                summary_json = excluded.summary_json,
                updated_at = excluded.updated_at
            """,
            (
                run_id,
                scene_id,
                reason,
                started_at,
                stopped_at,
                float(sim_time_s),
                json_dumps(summary),
                stopped_at,
                stopped_at,
            ),
        )
    def _live_sumo_control_events(self, vehicles: List[Dict[str, Any]], sim_time: float) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        for vehicle in vehicles:
            vehicle_id = str(vehicle.get("vehicleId") or vehicle.get("id") or "").strip()
            edge_id = str(vehicle.get("edgeId") or "").strip()
            is_target_bus = bool(vehicle.get("targetBus")) or bool(SUMO_BUS_ID_PATTERN.search(vehicle_id))
            if not vehicle_id or not is_target_bus or edge_id not in SUMO_CONTROL_UPSTREAM_EDGES:
                continue
            events.append(
                {
                    "id": "j9-upstream-enter-%s-%s" % (vehicle_id, int(sim_time)),
                    "eventKind": "enter",
                    "eventType": "station_enter",
                    "busId": vehicle_id,
                    "stationId": "j9_upstream",
                    "stationName": "J9上游虚拟站",
                    "edgeId": edge_id,
                    "laneId": vehicle.get("laneId") or "",
                    "simTimeS": sim_time,
                    "message": "目标公交进入 J9 上游控制区",
                    "visibility": "internal",
                }
            )
        return events

    def _transition_live_sumo_control_events(
        self,
        run_id: str,
        vehicles: List[Dict[str, Any]],
        sim_time: float,
    ) -> List[Dict[str, Any]]:
        candidates = self._live_sumo_control_events(vehicles, sim_time)
        current = {str(item.get("busId") or "") for item in candidates if item.get("busId")}
        previous = self._sumo_control_zone_presence.get(run_id, set())
        by_bus = {str(item.get("busId") or ""): item for item in candidates}
        events = [by_bus[bus_id] for bus_id in sorted(current - previous)]
        for bus_id in sorted(previous - current):
            events.append(
                {
                    "id": "j9-upstream-leave-%s-%s" % (bus_id, int(sim_time * 10)),
                    "eventKind": "leave",
                    "eventType": "station_leave",
                    "busId": bus_id,
                    "stationId": "j9_upstream",
                    "stationName": "J9上游虚拟站",
                    "simTimeS": sim_time,
                    "message": "目标公交离开 J9 上游控制区",
                    "visibility": "internal",
                }
            )
        self._sumo_control_zone_presence[run_id] = current
        return events

    def _live_sumo_station_events(
        self,
        run_id: str,
        scene_id: int,
        vehicles: List[Dict[str, Any]],
        sim_time: float,
    ) -> List[Dict[str, Any]]:
        stations = [
            dict(item)
            for item in (self.get_sumo_runtime_map_config(scene_id).get("stations") or [])
            if isinstance(item, dict) and item.get("stationId") and item.get("laneId")
        ]
        current: set[str] = set()
        vehicle_by_key: Dict[str, Dict[str, Any]] = {}
        station_by_key: Dict[str, Dict[str, Any]] = {}
        for vehicle in vehicles:
            vehicle_id = str(vehicle.get("vehicleId") or vehicle.get("id") or "").strip()
            if not vehicle_id or not (bool(vehicle.get("targetBus")) or bool(SUMO_BUS_ID_PATTERN.search(vehicle_id))):
                continue
            lane_id = str(vehicle.get("laneId") or "")
            try:
                lane_position_m = float(vehicle.get("lanePositionM") or 0)
            except (TypeError, ValueError):
                continue
            for station in stations:
                if lane_id != str(station.get("laneId") or ""):
                    continue
                start_pos = float(station.get("startPosM") or 0) - 5.0
                end_pos = float(station.get("endPosM") or start_pos) + 5.0
                if start_pos <= lane_position_m <= end_pos:
                    key = "%s|%s" % (vehicle_id, station.get("stationId"))
                    current.add(key)
                    vehicle_by_key[key] = vehicle
                    station_by_key[key] = station
        previous = self._sumo_station_presence.get(run_id, set())
        events: List[Dict[str, Any]] = []
        for event_kind, keys in (("enter", current - previous), ("leave", previous - current)):
            for key in sorted(keys):
                vehicle_id, station_id = key.split("|", 1)
                station = station_by_key.get(key) or next(
                    (item for item in stations if str(item.get("stationId") or "") == station_id),
                    {},
                )
                vehicle = vehicle_by_key.get(key) or {}
                arriving = event_kind == "enter"
                events.append(
                    {
                        "id": "station-%s-%s-%s-%s" % (
                            "arrival" if arriving else "departure",
                            safe_id(run_id),
                            safe_id(vehicle_id),
                            safe_id(station_id),
                        ),
                        "eventKind": event_kind,
                        "eventType": "station_arrival" if arriving else "station_departure",
                        "fieldLabel": "到站" if arriving else "离站",
                        "label": "公交到达虚拟站" if arriving else "公交离开虚拟站",
                        "busId": vehicle_id,
                        "stationId": station_id,
                        "stationName": station.get("name") or station_id,
                        "edgeId": vehicle.get("edgeId") or "",
                        "laneId": station.get("laneId") or vehicle.get("laneId") or "",
                        "simTimeS": sim_time,
                        "message": "%s%s%s" % (
                            vehicle_id,
                            "到达" if arriving else "离开",
                            station.get("name") or station_id,
                        ),
                        "visibility": "public",
                    }
                )
        self._sumo_station_presence[run_id] = current
        return events

    def _update_live_sumo_status(self, scene_id: int, run_id: str, status: str, message: str) -> None:
        now = now_ms()
        stopped_at = now if status in {"done", "error", "stopped"} else None
        failed_control_task_ids: List[int] = []
        with self.connect() as conn:
            conn.execute(
                "UPDATE perception_stream_runs SET status = ?, updated_at = ?, stopped_at = ?, error = ? WHERE run_id = ?",
                (status, now, stopped_at, message if status == "error" else "", run_id),
            )
            if status in {"done", "error"}:
                conn.execute(
                    "UPDATE sensor_tasks SET status = ?, updated_at = ? WHERE scene_id = ? AND status = 'running'",
                    (status, now_iso(), scene_id),
                )
            if status == "error":
                failed_control_task_ids = [
                    int(row["id"])
                    for row in conn.execute(
                        "SELECT id FROM control_tasks WHERE scene_id = ? AND status = 'running'",
                        (scene_id,),
                    ).fetchall()
                ]
                conn.execute(
                    "UPDATE control_tasks SET status = 'error', updated_at = ? WHERE scene_id = ? AND status = 'running'",
                    (now_iso(), scene_id),
                )
        for task_id in failed_control_task_ids:
            runtime = self.get_control_runtime(task_id)
            runtime.update(
                {
                    "status": "error",
                    "updatedAt": now,
                    "stoppedAt": now,
                    "error": message or "SUMO TraCI 实时流异常中止。",
                    "runStatus": "error",
                    "runMessage": message or "SUMO TraCI 实时流异常中止。",
                }
            )
            self._save_runtime(runtime)
        if status in {"done", "error", "stopped"}:
            self._finalize_section_cycle(scene_id, run_id, status, now)
            self.station_priority_runtime.stop_scene(scene_id)
            self.section_priority_runtime.stop_scene(scene_id)

    def get_sumo_runtime_map_config(self, scene_id: int) -> Dict[str, Any]:
        scene = self.get_scene(scene_id)
        if not scene or not has_sumo_perception(scene):
            return {}
        try:
            return self.sumo_runtime.map_config(scene)
        except Exception:
            return {}

    def subscribe_sumo_runtime(self, scene_id: int):
        return self.scene_fanout.subscribe(scene_id)

    def latest_sumo_runtime_frame(self, scene_id: int) -> Dict[str, Any]:
        return self.realtime_bus.latest_frame(scene_id) or self.sumo_runtime.latest(scene_id)

    def sumo_runtime_settings(self, scene_id: int) -> Dict[str, Any]:
        return self.sumo_runtime.runtime_settings(scene_id)

    def update_sumo_runtime_settings(self, scene_id: int, speed_rate: Any) -> Dict[str, Any]:
        return self.sumo_runtime.set_speed_rate(scene_id, speed_rate)

    def latest_sumo_station_events(self, scene_id: int, sim_time_s: float) -> List[Dict[str, Any]]:
        return [
            dict(item)
            for item in self._latest_sumo_station_events.get(int(scene_id), [])
            if float(sim_time_s or 0) - float(item.get("simTimeS") or 0) <= 5.0
        ]

    @staticmethod
    def _control_stream_summary(runtime: Dict[str, Any]) -> Dict[str, Any]:
        latest = runtime.get("latestFrame") if isinstance(runtime.get("latestFrame"), dict) else {}
        summary = latest.get("summary") if isinstance(latest.get("summary"), dict) else {}
        control = summary.get("sectionControl") or summary.get("stationControl") or {}
        return dict(control) if isinstance(control, dict) else {}

    def latest_control_stream_summary(self, task_id: int) -> Dict[str, Any]:
        """Return the latest control overlay without querying PostgreSQL per SSE frame."""
        task_id = int(task_id or 0)
        if not task_id:
            return {}
        with self._control_stream_cache_lock:
            cached = self._control_stream_cache.get(task_id)
        if cached is not None:
            return copy.deepcopy(cached)
        runtime = self.get_control_runtime(task_id)
        summary = self._control_stream_summary(runtime)
        with self._control_stream_cache_lock:
            self._control_stream_cache[task_id] = copy.deepcopy(summary)
        return summary

    def _perceived_payloads_at_time(
        self,
        table: str,
        run_id: str,
        sim_time: float,
        *,
        target_only: bool = False,
    ) -> List[Dict[str, Any]]:
        canonical_vehicle = table in {"perceived_object_state", "perceived_motion_state"}
        source_table = "vehicle_state_history" if canonical_vehicle else table
        order_column = "object_id" if canonical_vehicle else "id"
        target_filter = " AND target_bus = ?" if canonical_vehicle and target_only else ""
        query_params: List[Any] = [run_id]
        if target_filter:
            query_params.append(True)
        query_params.extend([run_id, float(sim_time or 0)])
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT payload_json FROM %s
                WHERE run_id = ?%s AND sim_time_s = (
                    SELECT MAX(sim_time_s) FROM %s WHERE run_id = ? AND sim_time_s <= ?
                )
                ORDER BY %s
                """ % (source_table, target_filter, source_table, order_column),
                tuple(query_params),
            ).fetchall()
            if canonical_vehicle and not rows:
                rows = conn.execute(
                    """
                    SELECT payload_json FROM %s
                    WHERE run_id = ? AND sim_time_s = (
                        SELECT MAX(sim_time_s) FROM %s WHERE run_id = ? AND sim_time_s <= ?
                    )
                    ORDER BY id
                    """ % (table, table),
                    (run_id, run_id, float(sim_time or 0)),
                ).fetchall()
        payloads = [json_loads(row["payload_json"], {}) for row in rows]
        if canonical_vehicle and target_only:
            payloads = [
                item
                for item in payloads
                if bool(item.get("targetBus"))
                or bool(SUMO_BUS_ID_PATTERN.search(str(item.get("vehicleId") or item.get("id") or "")))
            ]
        return payloads

    def _perceived_event_payloads_until(self, run_id: str, sim_time: float, window_s: float = 240.0) -> List[Dict[str, Any]]:
        lower = max(0.0, float(sim_time or 0) - window_s)
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT payload_json FROM (
                    SELECT id, sim_time_s, payload_json FROM perceived_event
                    WHERE run_id = ? AND sim_time_s BETWEEN ? AND ?
                      AND (
                          payload_json LIKE '%"eventKind"%:%"enter"%'
                          OR payload_json LIKE '%"eventKind"%:%"leave"%'
                      )
                    ORDER BY sim_time_s DESC, id DESC
                    LIMIT 1000
                )
                ORDER BY sim_time_s, id
                """,
                (run_id, lower, float(sim_time or 0)),
            ).fetchall()
        return [json_loads(row["payload_json"], {}) for row in rows]

    def _public_perceived_event_payloads(self, run_id: str, sim_time: float, limit: int = 100) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT payload_json FROM perceived_event
                WHERE run_id = ? AND sim_time_s <= ?
                ORDER BY sim_time_s DESC, id DESC
                LIMIT 1000
                """,
                (run_id, float(sim_time or 0)),
            ).fetchall()
        events = [
            json_loads(row["payload_json"], {})
            for row in rows
        ]
        return [
            item
            for item in events
            if str(item.get("visibility") or "") == "public"
            and str(item.get("eventType") or "") in {"station_arrival", "station_departure"}
        ][: max(1, int(limit))]

    def _sumo_control_context_from_perception_stream(
        self,
        scene: Dict[str, Any],
        stream: Dict[str, Any],
        frame: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        run_id = str(stream.get("runId") or "")
        sim_time = float(stream.get("simTimeS") or 0)
        if not run_id:
            return {}
        if frame:
            sim_time = float(frame.get("simTimeS") or sim_time)
            run_id = str(frame.get("runId") or run_id)
            vehicles = [dict(item) for item in frame.get("vehicles") or [] if isinstance(item, dict) and bool(item.get("targetBus"))]
            states = [dict(item) for item in frame.get("laneStats") or [] if isinstance(item, dict)]
            events = [dict(item) for item in frame.get("events") or [] if isinstance(item, dict)]
            signals = [dict(item) for item in frame.get("signals") or [] if isinstance(item, dict)]
        else:
            vehicles = self._perceived_payloads_at_time(
                "perceived_object_state",
                run_id,
                sim_time,
                target_only=True,
            )
            states = self._perceived_payloads_at_time("perceived_lane_state", run_id, sim_time)
            events = self._perceived_event_payloads_until(run_id, sim_time)
            signals = self._perceived_payloads_at_time("perceived_signal_state", run_id, sim_time)
        return {
            "source": "platform-perception",
            "label": "平台持续感知",
            "simTimeS": sim_time,
            "timeRange": None,
            "vehicles": vehicles,
            "events": events,
            "eventTimeline": events,
            "states": states,
            "signals": signals,
            "perceptionRunId": run_id,
            "controlRunId": "",
            "playbackStartedAt": stream.get("startedAt"),
            "playbackTimeCompensationS": STATION_PRIORITY_PLAYBACK_TIME_COMPENSATION_S,
            "playbackSpeed": STATION_PRIORITY_PLAYBACK_SPEED,
            "playbackStepS": STATION_PRIORITY_PLAYBACK_STEP_S,
        }

    def _start_sumo_sensor_task(
        self,
        task_id: int,
        task: Dict[str, Any],
        scene: Optional[Dict[str, Any]],
        binding: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not scene:
            raise ValueError("SUMO 感知任务未绑定场景。")
        started_at = now_ms()
        running_task = self.update_sensor_task(task_id, {"status": "running"})
        try:
            stream = self._ensure_sumo_perception_stream(scene, task_id)
        except Exception:
            self.update_sensor_task(task_id, {"status": "ready"})
            raise
        stream = self._refresh_sumo_perception_stream(scene, stream, running_task)
        runtime = self.get_runtime(task_id)
        latest_frame = runtime.get("latestFrame") if isinstance(runtime.get("latestFrame"), dict) else None
        runtime = {
            "taskId": task_id,
            "status": "running",
            "startedAt": started_at,
            "playbackStartedAt": stream.get("startedAt") or started_at,
            "playbackReloadedAt": started_at,
            "updatedAt": now_ms(),
            "stoppedAt": None,
            "cursor": int(stream.get("simTimeS") or 0),
            "latestFrame": latest_frame,
            "source": "sumo-perception",
            "error": "",
            "binding": binding,
            "detectionSummary": (latest_frame or {}).get("summary") if latest_frame else {},
            "totalFrames": 1 if latest_frame else 0,
            "perceptionRunId": stream.get("runId"),
            "streamStatus": stream.get("status") or "running",
            "simTimeS": stream.get("simTimeS"),
        }
        self._save_runtime(runtime)
        result_url = "/results/scene_%s/task_%s/result.json" % (running_task.get("sceneId") or "default", task_id)
        self.upsert_result_record(
            {
                "resultId": self._result_record_id("perception", task_id, "sumo-perception"),
                "kind": "perception",
                "sceneId": running_task.get("sceneId"),
                "taskId": task_id,
                "jobId": "sumo-perception",
                "status": "running",
                "summary": build_sensor_result_view(running_task, runtime, latest_frame, binding).get("summary") or "",
                "artifactUrl": result_url,
                "artifactPath": str(self.static_root / result_url.lstrip("/").replace("/", "\\")),
                "metadata": {
                    "source": "sumo-perception",
                    "perceptionRunId": stream.get("runId"),
                    "detectionSummary": runtime.get("detectionSummary"),
                    "totalFrames": runtime.get("totalFrames"),
                },
            }
        )
        return runtime

    def _run_computer_job_for_sensor_task(self, task: Dict[str, Any], binding: Dict[str, Any]) -> Dict[str, Any]:
        try:
            job = self.create_computer_job(
                {
                    "algorithmKey": task.get("algoKey") or "",
                    "params": {
                        "taskId": task.get("id"),
                        "sceneId": task.get("sceneId"),
                        "source": "sensor-runtime",
                        "binding": {
                            "dataSource": (task.get("binding") or {}).get("dataSource") if isinstance(task.get("binding"), dict) else "",
                            "deviceIds": (task.get("binding") or {}).get("deviceIds") if isinstance(task.get("binding"), dict) else [],
                            "focusPointId": binding.get("focusPointId"),
                        },
                    },
                }
            )
            return self.run_computer_job(str(job.get("jobId") or ""))
        except ValueError as exc:
            now = now_ms()
            return {
                "jobId": "",
                "algorithmKey": task.get("algoKey") or "",
                "status": "failed",
                "message": str(exc),
                "result": {"ok": False, "summary": str(exc), "artifacts": []},
                "trace": [
                    {
                        "time": now,
                        "actor": "sensor-runtime",
                        "action": "run-computer-job",
                        "detail": str(exc),
                    }
                ],
                "createdAt": now,
                "updatedAt": now,
            }

    def _attach_computer_job_to_frame(self, frame: Optional[Dict[str, Any]], job: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not frame or not job:
            return frame
        next_frame = dict(frame)
        summary = dict(next_frame.get("summary") or {})
        result = job.get("result") if isinstance(job.get("result"), dict) else {}
        summary["source"] = "computer-runtime"
        summary["computerJobId"] = job.get("jobId") or ""
        summary["computerJobStatus"] = job.get("status") or ""
        summary["computerJobMessage"] = job.get("message") or result.get("summary") or ""
        if result.get("summary"):
            summary["message"] = result.get("summary")
        next_frame["summary"] = summary
        return next_frame

    def _computer_job_summary(self, job: Dict[str, Any]) -> Dict[str, Any]:
        result = job.get("result") if isinstance(job.get("result"), dict) else {}
        return {
            "jobId": job.get("jobId") or "",
            "algorithmKey": job.get("algorithmKey") or "",
            "status": job.get("status") or "",
            "message": job.get("message") or result.get("summary") or "",
            "ok": result.get("ok"),
        }

    def stop_sensor_task(self, task_id: int) -> Dict[str, Any]:
        task = self.get_sensor_task(task_id)
        if not task:
            raise ValueError("感知任务不存在。")
        scene = self.get_scene(int(task["sceneId"])) if task.get("sceneId") else None
        plugin = self.algorithm_catalog.plugin(str(task.get("algoKey") or ""))

        def stop_runtime() -> Dict[str, Any]:
            if scene and self._is_sumo_sensor_task(task, scene):
                self._detach_sumo_perception_stream_task(scene, task_id)
            self.perception_engine.stop_task(task_id)
            return {}

        if plugin is not None:
            plugin.stop(
                self._algorithm_plugin_context(
                    str(task.get("algoKey") or ""),
                    task=task,
                    scene=scene or {},
                    runtime=self.get_control_runtime(task_id),
                    stop=stop_runtime,
                )
            )
        else:
            stop_runtime()
        self.update_sensor_task(task_id, {"status": "ready"})
        runtime = self.get_runtime(task_id)
        runtime.update(
            {
                "status": "ready",
                "updatedAt": now_ms(),
                "stoppedAt": now_ms(),
                "streamStatus": "stopped" if scene and self._is_sumo_sensor_task(task, scene) else runtime.get("streamStatus"),
            }
        )
        self._save_runtime(runtime)
        return runtime

    def start_control_task(self, task_id: int, *, experiment_resume: bool = False) -> Dict[str, Any]:
        if self.process_role == "api":
            return self._queue_control_task_start(task_id)
        with self._control_task_lock(task_id):
            return self._start_control_task_locked(task_id, experiment_resume=experiment_resume)

    def _queue_control_task_start(self, task_id: int) -> Dict[str, Any]:
        task = self.get_control_task(task_id)
        if not task:
            raise ValueError("控制任务不存在。")
        issue = self.control_task_start_issue(task)
        if issue:
            raise ValueError(issue)
        self.update_control_task(task_id, {"status": "queued"})
        runtime = self.get_control_runtime(task_id)
        runtime.update(
            {
                "taskId": task_id,
                "status": "queued",
                "updatedAt": now_ms(),
                "source": "scene-scheduler",
                "error": "",
                "runStatus": "queued",
                "runMessage": "等待场景 runner 启动控制会话。",
            }
        )
        self._save_runtime(runtime)
        return runtime

    def _start_control_task_locked(self, task_id: int, *, experiment_resume: bool = False) -> Dict[str, Any]:
        task = self.get_control_task(task_id)
        if not task:
            raise ValueError("控制任务不存在。")
        active_experiment = self._active_control_experiment(int(task.get("sceneId") or 0))
        if active_experiment and not experiment_resume:
            raise ValueError("当前场景正在执行参数实验，实验完成或取消前不能手动启动控制任务。")
        self._ensure_algorithm_task_registration("control", task)
        scene = self.get_scene(int(task["sceneId"])) if task.get("sceneId") else None
        binding = resolve_control_task_runtime(task, scene)
        if not binding["runnable"]:
            runtime = self._save_control_task_start_error(task_id, binding["issue"] or "控制任务无法运行。")
            raise ValueError(runtime["error"])
        try:
            self._ensure_no_other_running_control_task(task)
            self._ensure_control_perception_prerequisites(task, scene)
            self._ensure_manifest_data_requirements(task, scene or {})
        except ValueError as exc:
            runtime = self._save_control_task_start_error(task_id, str(exc))
            raise ValueError(runtime["error"])
        task = self.update_control_task(task_id, {"status": "running"})
        manifest = self.algorithm_catalog.get(str(task.get("algoKey") or ""))
        plugin = self.algorithm_catalog.plugin(str(task.get("algoKey") or ""))
        if manifest and manifest.get("runnerMode") == "control-stream" and plugin is not None:
            if not bool((manifest.get("runner") or {}).get("legacyStoreAccess")):
                return self._start_mode_control_plugin(task, scene or {}, binding, manifest, plugin)
            return plugin.start(
                self._algorithm_plugin_context(
                    str(task.get("algoKey") or ""),
                    task=task,
                    scene=scene or {},
                    binding=binding,
                    runtime=self.get_control_runtime(task_id),
                )
            )
        computer_job = self._run_computer_job_for_control_task(task, binding)
        control_command = self._create_control_command_for_control_task(task, binding, computer_job)
        signal_frame = self._attach_computer_job_to_frame(binding.get("signal"), computer_job)
        signal_frame = self._attach_control_command_to_frame(signal_frame, control_command)
        computer_error = "" if computer_job.get("status") in {"succeeded", "done", "queued", "running"} else (computer_job.get("message") or "Computer job 执行失败。")
        runtime = {
            "taskId": task_id,
            "runtimeKind": "control",
            "status": "running" if not computer_error else "ready",
            "startedAt": now_ms(),
            "updatedAt": now_ms(),
            "stoppedAt": now_ms() if computer_error else None,
            "cursor": -1,
            "latestFrame": signal_frame,
            "source": "computer-runtime" if computer_job else "controller-runtime",
            "error": computer_error,
            "binding": binding,
            "computerJob": self._computer_job_summary(computer_job),
            "controlCommand": self._control_command_summary(control_command),
        }
        self._save_runtime(runtime)
        return runtime

    def list_control_task_runs(self, task_id: int) -> List[Dict[str, Any]]:
        if not self.get_control_task(task_id):
            raise ValueError("控制任务不存在。")
        return self.control_evaluations.list_task_runs(task_id)

    def control_run_analytics(self, run_id: str) -> Dict[str, Any]:
        return self.control_evaluations.analytics(run_id)

    def control_run_eta_impact(
        self,
        run_id: str,
        bus_id: str,
        checkpoint_key: str = "downstream_arrival",
        since_sim_time_s: Optional[float] = None,
    ) -> Dict[str, Any]:
        return self.control_evaluations.eta_impact(
            run_id,
            bus_id,
            checkpoint_key,
            since_sim_time_s,
        )

    def control_comparison_view(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        run_ids = payload.get("runIds") if isinstance(payload.get("runIds"), list) else []
        reference_run_id = str(payload.get("referenceRunId") or "")
        return self.control_evaluations.comparison(run_ids, reference_run_id)

    def _active_control_experiment(self, scene_id: int) -> Dict[str, Any]:
        if not scene_id:
            return {}
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM control_experiments
                WHERE scene_id = ? AND status IN ('pending', 'running')
                ORDER BY created_at LIMIT 1
                """,
                (int(scene_id),),
            ).fetchone()
        return self._control_experiment_from_row(row) if row else {}

    def create_control_experiment(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        base_task_id = int(payload.get("baseTaskId") or 0)
        base_task = self.get_control_task(base_task_id)
        if not base_task:
            raise ValueError("参数实验基准任务不存在。")
        scene_id = int(base_task.get("sceneId") or 0)
        if self._active_control_experiment(scene_id):
            raise ValueError("当前场景已有未完成的参数实验。")
        variants = payload.get("variants") if isinstance(payload.get("variants"), list) else []
        if not 2 <= len(variants) <= 4:
            raise ValueError("参数实验必须包含 2-4 个参数组。")
        cycles = int(payload.get("cyclesPerVariant") or 1)
        if cycles not in {1, 3}:
            raise ValueError("每个参数组仅支持 1 轮或 3 轮完整 cycle。")
        algorithm_key = str(base_task.get("algoKey") or "")
        manifest = self.algorithm_catalog.get(algorithm_key) or {}
        evaluation = manifest.get("evaluation") if isinstance(manifest.get("evaluation"), dict) else {}
        if not evaluation:
            raise ValueError("该控制算法未声明参数评价契约。")
        running = [task for task in self.list_control_tasks(scene_id) if str(task.get("status") or "") == "running"]
        if running and int(running[0].get("id") or 0) != base_task_id:
            raise ValueError("当前场景已有其他运行中的控制任务，请先停止后再创建实验。")
        now = now_ms()
        experiment_id = "control-exp-%s-%s" % (base_task_id, now)
        parameter_fields = {
            str(item.get("key") or ""): item
            for item in manifest.get("parameterFields") or []
            if isinstance(item, dict) and item.get("key")
        }
        allowed_fields = set(parameter_fields)
        prepared: List[Dict[str, Any]] = []
        for index, item in enumerate(variants):
            if not isinstance(item, dict):
                raise ValueError("参数组格式无效。")
            source_task_id = int(item.get("sourceTaskId") or base_task_id)
            source_task = self.get_control_task(source_task_id)
            if not source_task or int(source_task.get("sceneId") or 0) != scene_id or str(source_task.get("algoKey") or "") != algorithm_key:
                raise ValueError("参数组引用的任务必须与基准任务属于同一场景和算法。")
            source_binding = source_task.get("binding") if isinstance(source_task.get("binding"), dict) else {}
            values = dict(source_binding.get("parameterValues") or {})
            overrides = item.get("parameterValues") if isinstance(item.get("parameterValues"), dict) else {}
            unknown = sorted(set(overrides) - allowed_fields)
            if unknown:
                raise ValueError("参数组包含算法未声明字段：%s。" % "、".join(unknown))
            for key, value in overrides.items():
                field = parameter_fields[key]
                try:
                    numeric_value = float(value)
                except (TypeError, ValueError):
                    raise ValueError("参数“%s”必须是数值。" % str(field.get("label") or key))
                minimum = field.get("min")
                maximum = field.get("max")
                if minimum is not None and numeric_value < float(minimum):
                    raise ValueError("参数“%s”不能小于 %s。" % (str(field.get("label") or key), minimum))
                if maximum is not None and numeric_value > float(maximum):
                    raise ValueError("参数“%s”不能大于 %s。" % (str(field.get("label") or key), maximum))
                overrides[key] = numeric_value
            values.update(overrides)
            prepared.append({
                "variantId": str(item.get("variantId") or "%s-v%s" % (experiment_id, index + 1)),
                "order": index,
                "label": str(item.get("label") or "参数组 %s" % (index + 1)),
                "sourceTaskId": source_task_id,
                "parameterValues": values,
                "parameterPreset": str(item.get("parameterPreset") or source_binding.get("parameterPreset") or ""),
            })
        reference = str(payload.get("referenceVariantId") or prepared[0]["variantId"])
        if reference not in {item["variantId"] for item in prepared}:
            raise ValueError("参考参数组不在实验参数组中。")
        if not running:
            # The current cycle is a warm-up run. Experiment variants begin at the next natural cycle.
            self.start_control_task(base_task_id)
        scene = self.get_scene(scene_id) or {}
        fingerprint = self._control_evaluation_fingerprint(scene)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO control_experiments(
                    experiment_id, name, scene_id, algorithm_key, algorithm_version,
                    base_task_id, reference_variant_id, cycles_per_variant, status,
                    current_variant_index, current_cycle_index, retry_count,
                    sumo_fingerprint, checkpoint_version, message, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, 0, 0, ?, ?, ?, ?, ?)
                """,
                (
                    experiment_id, str(payload.get("name") or "参数实验 %s" % now), scene_id,
                    algorithm_key, str(manifest.get("version") or ""), base_task_id, reference,
                    cycles, fingerprint, str(evaluation.get("checkpointVersion") or ""),
                    "等待下一轮自然 cycle 开始。", now, now,
                ),
            )
            conn.executemany(
                """
                INSERT INTO control_experiment_variants(
                    variant_id, experiment_id, variant_order, label, source_task_id,
                    parameter_json, parameter_preset, status, completed_cycles,
                    invalid_cycles, run_ids_json, metrics_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 0, 0, ?, ?, ?, ?)
                """,
                [(
                    item["variantId"], experiment_id, item["order"], item["label"], item["sourceTaskId"],
                    json_dumps(item["parameterValues"]), item["parameterPreset"], json_dumps([]), json_dumps({}), now, now,
                ) for item in prepared],
            )
        return self.get_control_experiment(experiment_id)

    def get_control_experiment(self, experiment_id: str) -> Dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM control_experiments WHERE experiment_id = ?", (experiment_id,)).fetchone()
            if not row:
                raise ValueError("参数实验不存在。")
            variants = conn.execute(
                "SELECT * FROM control_experiment_variants WHERE experiment_id = ? ORDER BY variant_order",
                (experiment_id,),
            ).fetchall()
        result = self._control_experiment_from_row(row)
        result["variants"] = [self._control_experiment_variant_from_row(item) for item in variants]
        return result

    def list_control_experiments(self, scene_id: int, algorithm_key: str = "") -> List[Dict[str, Any]]:
        with self.connect() as conn:
            if algorithm_key:
                rows = conn.execute(
                    "SELECT * FROM control_experiments WHERE scene_id = ? AND algorithm_key = ? ORDER BY created_at DESC",
                    (int(scene_id), algorithm_key),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM control_experiments WHERE scene_id = ? ORDER BY created_at DESC",
                    (int(scene_id),),
                ).fetchall()
        return [self.get_control_experiment(str(row["experiment_id"])) for row in rows]

    def cancel_control_experiment(self, experiment_id: str) -> Dict[str, Any]:
        experiment = self.get_control_experiment(experiment_id)
        if experiment.get("status") in {"completed", "cancelled"}:
            return experiment
        now = now_ms()
        with self.connect() as conn:
            conn.execute(
                "UPDATE control_experiments SET status = 'cancelled', message = ?, completed_at = ?, updated_at = ? WHERE experiment_id = ?",
                ("实验已取消，持续感知保持运行。", now, now, experiment_id),
            )
        task = self.get_control_task(int(experiment.get("baseTaskId") or 0))
        if task and str(task.get("status") or "") == "running":
            self.stop_control_task(int(task.get("id") or 0))
        return self.get_control_experiment(experiment_id)

    def _control_experiment_from_row(self, row: Any) -> Dict[str, Any]:
        return {
            "experimentId": row["experiment_id"], "name": row["name"], "sceneId": int(row["scene_id"]),
            "algorithmKey": row["algorithm_key"], "algorithmVersion": row["algorithm_version"],
            "baseTaskId": int(row["base_task_id"]), "referenceVariantId": row["reference_variant_id"],
            "cyclesPerVariant": int(row["cycles_per_variant"]), "status": row["status"],
            "currentVariantIndex": int(row["current_variant_index"]), "currentCycleIndex": int(row["current_cycle_index"]),
            "retryCount": int(row["retry_count"]), "sumoFingerprint": row["sumo_fingerprint"],
            "checkpointVersion": row["checkpoint_version"], "message": row["message"],
            "createdAt": int(row["created_at"]), "updatedAt": int(row["updated_at"]), "completedAt": row["completed_at"],
        }

    def _control_experiment_variant_from_row(self, row: Any) -> Dict[str, Any]:
        return {
            "variantId": row["variant_id"], "experimentId": row["experiment_id"], "order": int(row["variant_order"]),
            "label": row["label"], "sourceTaskId": row["source_task_id"],
            "parameterValues": json_loads(row["parameter_json"], {}), "parameterPreset": row["parameter_preset"],
            "status": row["status"], "completedCycles": int(row["completed_cycles"]),
            "invalidCycles": int(row["invalid_cycles"]), "runIds": json_loads(row["run_ids_json"], []),
            "metrics": json_loads(row["metrics_json"], {}), "updatedAt": int(row["updated_at"]),
        }

    def _aggregate_experiment_variant_metrics(self, run_ids: List[str]) -> Dict[str, Any]:
        checkpoint_values: Dict[str, Dict[str, List[float]]] = {}
        for run_id in run_ids:
            try:
                run = self.control_evaluations.analytics(run_id)["run"]
            except ValueError:
                continue
            for checkpoint in (run.get("metrics") or {}).get("checkpoints") or []:
                key = str(checkpoint.get("checkpointKey") or "")
                bucket = checkpoint_values.setdefault(key, {"maeS": [], "p90AbsErrorS": [], "biasS": [], "finalErrorS": [], "coverage": []})
                for field in bucket:
                    value = checkpoint.get(field)
                    if value is not None:
                        bucket[field].append(float(value))
        return {
            "checkpoints": [
                {
                    "checkpointKey": key,
                    **{field: sum(values) / len(values) if values else None for field, values in fields.items()},
                }
                for key, fields in checkpoint_values.items()
            ],
            "completedCycleCount": len(run_ids),
        }

    def _prepare_experiment_next_cycle(
        self,
        task: Dict[str, Any],
        runtime: Dict[str, Any],
        evaluation_metrics: Dict[str, Any],
    ) -> Dict[str, Any]:
        experiment = self._active_control_experiment(int(task.get("sceneId") or 0))
        if not experiment or int(experiment.get("baseTaskId") or 0) != int(task.get("id") or 0):
            return {}
        experiment_id = str(experiment["experimentId"])
        current_variant_id = str(runtime.get("experimentVariantId") or "")
        now = now_ms()
        with self.connect() as conn:
            if current_variant_id:
                variant_row = conn.execute(
                    "SELECT * FROM control_experiment_variants WHERE variant_id = ? AND experiment_id = ?",
                    (current_variant_id, experiment_id),
                ).fetchone()
                if variant_row:
                    variant = self._control_experiment_variant_from_row(variant_row)
                    complete = str(evaluation_metrics.get("cycleResultStatus") or "") == "complete"
                    run_ids = list(variant.get("runIds") or [])
                    if complete:
                        run_id = str(runtime.get("controlRunId") or "")
                        if run_id and run_id not in run_ids:
                            run_ids.append(run_id)
                        completed = int(variant.get("completedCycles") or 0) + 1
                        status = "completed" if completed >= int(experiment.get("cyclesPerVariant") or 1) else "pending"
                        conn.execute(
                            """
                            UPDATE control_experiment_variants SET completed_cycles = ?, run_ids_json = ?,
                                metrics_json = ?, status = ?, updated_at = ? WHERE variant_id = ?
                            """,
                            (completed, json_dumps(run_ids), json_dumps(self._aggregate_experiment_variant_metrics(run_ids)), status, now, current_variant_id),
                        )
                        conn.execute(
                            "UPDATE control_experiments SET retry_count = 0, current_cycle_index = ?, updated_at = ? WHERE experiment_id = ?",
                            (completed, now, experiment_id),
                        )
                    elif int(experiment.get("retryCount") or 0) < 1:
                        conn.execute(
                            "UPDATE control_experiments SET retry_count = 1, message = ?, updated_at = ? WHERE experiment_id = ?",
                            ("当前 cycle 无效，将在下一轮重试一次。", now, experiment_id),
                        )
                        conn.execute(
                            "UPDATE control_experiment_variants SET status = 'pending', invalid_cycles = invalid_cycles + 1, updated_at = ? WHERE variant_id = ?",
                            (now, current_variant_id),
                        )
                    else:
                        conn.execute(
                            "UPDATE control_experiment_variants SET status = 'invalid', invalid_cycles = invalid_cycles + 1, updated_at = ? WHERE variant_id = ?",
                            (now, current_variant_id),
                        )
                        conn.execute(
                            "UPDATE control_experiments SET retry_count = 0, message = ?, updated_at = ? WHERE experiment_id = ?",
                            ("参数组连续两轮无效，已继续下一组。", now, experiment_id),
                        )
            next_row = conn.execute(
                """
                SELECT * FROM control_experiment_variants
                WHERE experiment_id = ? AND status IN ('pending', 'running')
                ORDER BY variant_order LIMIT 1
                """,
                (experiment_id,),
            ).fetchone()
            if not next_row:
                conn.execute(
                    "UPDATE control_experiments SET status = 'completed', message = ?, completed_at = ?, updated_at = ? WHERE experiment_id = ?",
                    ("参数实验已完成。", now, now, experiment_id),
                )
                return {"done": True, "experimentId": experiment_id}
            variant = self._control_experiment_variant_from_row(next_row)
            conn.execute(
                "UPDATE control_experiment_variants SET status = 'running', updated_at = ? WHERE variant_id = ?",
                (now, variant["variantId"]),
            )
            conn.execute(
                """
                UPDATE control_experiments SET status = 'running', current_variant_index = ?,
                    current_cycle_index = ?, message = ?, updated_at = ? WHERE experiment_id = ?
                """,
                (
                    int(variant["order"]), int(variant["completedCycles"]) + 1,
                    "正在运行 %s，第 %s/%s 轮。" % (variant["label"], int(variant["completedCycles"]) + 1, experiment["cyclesPerVariant"]),
                    now, experiment_id,
                ),
            )
        return {
            "done": False,
            "experimentId": experiment_id,
            "experimentVariantId": variant["variantId"],
            "experimentVariantLabel": variant["label"],
            "experimentParameterValues": variant["parameterValues"],
            "experimentParameterPreset": variant["parameterPreset"],
        }

    def _resume_pending_control_experiment(self, scene_id: int) -> None:
        experiment = self._active_control_experiment(scene_id)
        if not experiment:
            return
        task_id = int(experiment.get("baseTaskId") or 0)
        task = self.get_control_task(task_id)
        if not task or str(task.get("status") or "") == "running":
            return
        if any(str(item.get("status") or "") == "running" for item in self.list_control_tasks(scene_id)):
            return
        context = self._prepare_experiment_next_cycle(task, {}, {})
        if not context or context.get("done"):
            return
        self._pending_experiment_context[task_id] = context
        try:
            self.start_control_task(task_id, experiment_resume=True)
        except ValueError:
            # The next fresh frame retries; no experiment state is lost.
            self._pending_experiment_context.pop(task_id, None)

    def control_task_start_issue(self, task: Dict[str, Any]) -> str:
        try:
            self._ensure_algorithm_task_registration("control", task)
        except ValueError as exc:
            return str(exc)
        scene = self.get_scene(int(task["sceneId"])) if task.get("sceneId") else None
        binding = resolve_control_task_runtime(task, scene)
        if not binding["runnable"]:
            return str(binding.get("issue") or "控制任务无法运行。")
        try:
            self._ensure_control_perception_prerequisites(task, scene)
            self._ensure_manifest_data_requirements(task, scene or {})
        except ValueError as exc:
            return str(exc)
        return ""

    def _save_control_task_start_error(self, task_id: int, message: str) -> Dict[str, Any]:
        runtime = self.get_control_runtime(task_id)
        runtime.update(
            {
                "status": "ready",
                "updatedAt": now_ms(),
                "source": "controller-runtime",
                "error": message or "控制任务无法运行。",
            }
        )
        self._save_runtime(runtime)
        return runtime

    def _ensure_no_other_running_control_task(self, task: Dict[str, Any]) -> None:
        scene_id = task.get("sceneId")
        if scene_id in (None, ""):
            return
        current_id = str(task.get("id") or "")
        for item in self.list_control_tasks():
            if str(item.get("sceneId") or "") != str(scene_id):
                continue
            if current_id and str(item.get("id") or "") == current_id:
                continue
            runtime = self.get_control_runtime(int(item.get("id")))
            if self._control_task_is_running(item, runtime) or str(item.get("status") or "") == "running" or str(runtime.get("status") or "") == "running":
                raise ValueError(
                    "同一场景同一时间只能运行一个控制任务；当前正在运行「%s」，请先停止后再启动新的控制任务。"
                    % (item.get("typeName") or item.get("algoName") or item.get("id"))
                )

    def _ensure_control_perception_prerequisites(self, task: Dict[str, Any], scene: Optional[Dict[str, Any]]) -> None:
        manifest = self.algorithm_catalog.get(str(task.get("algoKey") or "")) or {}
        requires_perception_stream = any(
            str(item.get("source") or "") == "perception-stream" and bool(item.get("required"))
            for item in manifest.get("dataRequirements") or []
            if isinstance(item, dict)
        )
        if not requires_perception_stream:
            return
        if not scene or not task.get("sceneId"):
            raise ValueError("控制任务启动前需要先选择对应场景。")
        required_contracts = {
            str(item.get("contract") or "")
            for item in manifest.get("dataRequirements") or []
            if isinstance(item, dict)
            and str(item.get("source") or "") == "perception-stream"
            and bool(item.get("required"))
        }
        issues = self._control_perception_prerequisite_issues(int(task["sceneId"]), required_contracts)
        if issues:
            raise ValueError(
                "控制任务启动前需要先启动该场景的对象感知、事件感知、状态感知任务。未就绪：%s。"
                % "、".join(issues)
            )

    def _control_perception_prerequisite_issues(
        self,
        scene_id: int,
        required_contracts: Optional[set] = None,
    ) -> List[str]:
        tasks = [task for task in self.list_sensor_tasks() if str(task.get("sceneId") or "") == str(scene_id)]
        issues: List[str] = []
        contract_tasks = {
            "perception.object-state/v1": ("对象感知", "sumo-object-perception"),
            "perception.motion-state/v1": ("对象感知", "sumo-object-perception"),
            "perception.event/v1": ("事件感知", "sumo-event-perception"),
            "perception.lane-state/v1": ("状态感知", "sumo-state-perception"),
            "perception.signal-state/v1": ("状态感知", "sumo-state-perception"),
        }
        required_pairs = []
        for contract in sorted(required_contracts or contract_tasks.keys()):
            pair = contract_tasks.get(contract)
            if pair and pair not in required_pairs:
                required_pairs.append(pair)
        for label, algo_key in required_pairs:
            candidates = [
                task
                for task in tasks
                if str(task.get("algoKey") or "") == algo_key or label in str(task.get("typeName") or "")
            ]
            if not candidates:
                issues.append("%s任务不存在" % label)
                continue
            if not any(self._sensor_task_is_running(task) for task in candidates):
                issues.append("%s未持续运行" % label)
        stream = self._fresh_sumo_perception_stream(scene_id)
        if not stream:
            issues.append("SUMO感知流无新鲜数据")
        elif not self._sumo_stream_has_snapshot(str(stream.get("runId") or "")):
            issues.append("SUMO感知流尚无有效帧")
        return issues

    def _ensure_manifest_data_requirements(self, task: Dict[str, Any], scene: Dict[str, Any]) -> None:
        manifest = self.algorithm_catalog.get(str(task.get("algoKey") or "")) or {}
        requirements = [
            dict(item)
            for item in manifest.get("dataRequirements") or []
            if isinstance(item, dict) and bool(item.get("required"))
        ]
        if not requirements:
            return
        scene_id = int(scene.get("id") or task.get("sceneId") or 0)
        stream = self._fresh_sumo_perception_stream(scene_id) if scene_id else {}
        frame = self.sumo_runtime.latest(scene_id) if scene_id else {}
        runtime = {
            "taskId": int(task.get("id") or 0),
            "perceptionRunId": str((stream or {}).get("runId") or frame.get("runId") or ""),
            "currentSimTimeS": frame.get("simTimeS") or (stream or {}).get("simTimeS") or 0,
        }
        services = build_algorithm_services(
            self,
            manifest,
            task=task,
            scene=scene,
            runtime=runtime,
            frame=frame,
        )
        for requirement in requirements:
            contract = str(requirement.get("contract") or "")
            try:
                services.data.read(contract)
            except (AlgorithmDataUnavailable, PermissionError, ValueError) as exc:
                raise ValueError(
                    "算法输入未就绪：%s（%s）"
                    % (requirement.get("label") or contract, exc)
                ) from exc

    def _start_mode_sensor_plugin(
        self,
        task: Dict[str, Any],
        scene: Dict[str, Any],
        binding: Dict[str, Any],
        manifest: Dict[str, Any],
        plugin: Any,
    ) -> Dict[str, Any]:
        task_id = int(task.get("id") or 0)
        now = now_ms()
        task = self.update_sensor_task(task_id, {"status": "running"})
        runtime = {
            "taskId": task_id,
            "runtimeKind": "control",
            "status": "running",
            "startedAt": now,
            "updatedAt": now,
            "stoppedAt": None,
            "cursor": -1,
            "source": "algorithm-plugin",
            "error": "",
            "perceptionRunId": "sensor-plugin-%s-%s" % (task_id, now),
            "binding": binding,
        }
        self._save_runtime(runtime)
        try:
            result = plugin.start(
                self._algorithm_plugin_context(
                    str(manifest.get("key") or ""),
                    task=task,
                    scene=scene,
                    binding=binding,
                    runtime=runtime,
                )
            )
            if isinstance(result, dict):
                runtime.update(result)
            runtime.update({"taskId": task_id, "status": "running", "updatedAt": now_ms()})
            self._save_runtime(runtime)
            return runtime
        except Exception as exc:
            self.update_sensor_task(task_id, {"status": "ready"})
            runtime.update(
                {
                    "status": "ready",
                    "updatedAt": now_ms(),
                    "stoppedAt": now_ms(),
                    "error": "感知算法插件启动失败：%s" % exc,
                }
            )
            self._save_runtime(runtime)
            raise ValueError(runtime["error"]) from exc

    def _start_mode_control_plugin(
        self,
        task: Dict[str, Any],
        scene: Dict[str, Any],
        binding: Dict[str, Any],
        manifest: Dict[str, Any],
        plugin: Any,
    ) -> Dict[str, Any]:
        task_id = int(task.get("id") or 0)
        now = now_ms()
        stream = self._fresh_sumo_perception_stream(int(scene.get("id") or 0))
        frame = self.sumo_runtime.latest(int(scene.get("id") or 0))
        runtime = {
            "taskId": task_id,
            "status": "running",
            "startedAt": now,
            "updatedAt": now,
            "stoppedAt": None,
            "cursor": -1,
            "source": "algorithm-plugin",
            "error": "",
            "runStatus": "running",
            "controlRunId": "control-plugin-%s-%s" % (task_id, now),
            "perceptionRunId": str((stream or {}).get("runId") or frame.get("runId") or ""),
            "currentSimTimeS": frame.get("simTimeS") or (stream or {}).get("simTimeS") or 0,
            "binding": binding,
        }
        self._save_runtime(runtime)
        try:
            result = plugin.start(
                self._algorithm_plugin_context(
                    str(manifest.get("key") or ""),
                    task=task,
                    scene=scene,
                    binding=binding,
                    runtime=runtime,
                    frame=frame,
                )
            )
            if isinstance(result, dict):
                runtime.update(result)
            runtime.update(
                {
                    "taskId": task_id,
                    "status": "running",
                    "updatedAt": now_ms(),
                    "controlRunId": runtime.get("controlRunId") or "control-plugin-%s-%s" % (task_id, now),
                    "perceptionRunId": runtime.get("perceptionRunId") or str((stream or {}).get("runId") or ""),
                }
            )
            self._save_runtime(runtime)
            return runtime
        except Exception as exc:
            self.update_control_task(task_id, {"status": "ready"})
            runtime.update(
                {
                    "status": "ready",
                    "updatedAt": now_ms(),
                    "stoppedAt": now_ms(),
                    "runStatus": "error",
                    "error": "控制算法插件启动失败：%s" % exc,
                }
            )
            self._save_runtime(runtime)
            raise ValueError(runtime["error"]) from exc

    def _sensor_task_has_started(self, task: Dict[str, Any]) -> bool:
        status = str(task.get("status") or "").lower()
        if status in {"running", "done"}:
            return True
        task_id = task.get("id")
        if task_id in (None, ""):
            return False
        runtime = self.get_runtime(int(task_id))
        return str(runtime.get("status") or "").lower() in {"running", "done"}

    def _sensor_task_is_running(self, task: Dict[str, Any]) -> bool:
        status = str(task.get("status") or "").lower()
        if status == "running":
            return True
        task_id = task.get("id")
        if task_id in (None, ""):
            return False
        runtime = self.get_runtime(int(task_id))
        return str(runtime.get("status") or "").lower() == "running"

    def _is_station_priority_control_task(self, task: Dict[str, Any], scene: Optional[Dict[str, Any]]) -> bool:
        algorithm_key = str(task.get("algoKey") or "").strip()
        if algorithm_key:
            return algorithm_key == STATION_PRIORITY_CONTROL_ALGO_KEY
        task_text = " ".join([str(task.get("algoName") or ""), str(task.get("typeName") or "")])
        if "进出站保障" in task_text:
            return True
        if "区段保障" in task_text:
            return False
        return "进出站保障" in str((scene or {}).get("name") or "")

    def _is_section_priority_control_task(self, task: Dict[str, Any], scene: Optional[Dict[str, Any]]) -> bool:
        return is_section_priority_control_task(task, scene)

    def _start_section_priority_control_task(
        self,
        task: Dict[str, Any],
        scene: Optional[Dict[str, Any]],
        binding: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not scene:
            raise ValueError("区段保障控制任务未绑定场景。")
        now = now_ms()
        stream = self._fresh_sumo_perception_stream(int(scene.get("id") or 0))
        if not stream:
            raise ValueError("区段保障控制启动前需要持续运行的 SUMO 感知流。")
        stream = self._refresh_sumo_perception_stream(scene, stream)
        control_run_id = "section-control-%s-%s" % (task.get("id"), now)
        experiment_context = self._pending_experiment_context.pop(int(task.get("id") or 0), {})
        baseline_profile = self._section_baseline_profile(int(scene.get("id") or 0))
        runtime = {
            "taskId": task.get("id"),
            "runtimeKind": "control",
            "status": "running",
            "startedAt": now,
            "updatedAt": now,
            "stoppedAt": None,
            "cursor": int(stream.get("simTimeS") or 0),
            "latestFrame": {
                "timestamp": now,
                "simTimeS": stream.get("simTimeS") or 0,
                "summary": {"sectionControl": {}},
            },
            "source": "section-priority-live-algorithm",
            "error": "",
            "binding": binding,
            "controlCommand": {},
            "controlRunId": control_run_id,
            "perceptionRunId": stream.get("runId"),
            "currentSimTimeS": float(stream.get("simTimeS") or 0),
            "runStatus": "running",
            "sectionCycleMode": "control",
            "baselineStatus": baseline_profile.get("status") or "missing",
            **experiment_context,
        }
        parameter_values = self._runtime_control_parameter_values(task, binding, runtime)
        try:
            self.section_priority_runtime.start(
                int(scene.get("id") or 0),
                int(task.get("id") or 0),
                control_run_id,
                parameter_values,
                {},
            )
            self._start_control_evaluation(
                task,
                scene,
                runtime,
                self._section_metric_config(int(scene.get("id") or 0)).get("expectedVehicleIds") or [],
            )
            self._save_runtime(runtime)
            baseline_status = self._ensure_section_baseline_request(task)
            runtime["baselineStatus"] = baseline_status.get("status") or runtime.get("baselineStatus")
            self._save_runtime(runtime)
            return self._tick_section_priority_control_task(task, scene, runtime)
        except Exception as exc:
            self.section_priority_runtime.stop(control_run_id)
            self.update_control_task(int(task.get("id") or 0), {"status": "ready"})
            runtime.update(
                {
                    "status": "ready",
                    "updatedAt": now_ms(),
                    "stoppedAt": now_ms(),
                    "runStatus": "error",
                    "error": "区段保障实时算法启动失败：%s" % exc,
                }
            )
            self._save_runtime(runtime)
            raise

    def _tick_section_priority_control_task(
        self,
        task: Dict[str, Any],
        scene: Dict[str, Any],
        runtime: Dict[str, Any],
        frame: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        stream = self._active_sumo_perception_stream(int(scene.get("id") or 0))
        if frame and str(frame.get("runId") or ""):
            stream = {
                **stream,
                "runId": str(frame.get("runId") or ""),
                "sceneId": int(frame.get("sceneId") or scene.get("id") or 0),
                "status": "running",
                "simTimeS": float(frame.get("simTimeS") or 0),
                "updatedAt": int(frame.get("timestamp") or now_ms()),
            }
        if not stream:
            raise RuntimeError("区段保障实时算法缺少运行中的感知流。")
        if frame:
            runtime.update({"perceptionHealth": "healthy", "perceptionAgeMs": 0, "lastPerceptionFrameAt": int(frame.get("timestamp") or now_ms()), "waitingSince": None, "runStatus": "running", "runMessage": "", "error": ""})
        else:
            runtime = self._apply_control_perception_health(task, runtime, persist=True, fail_task=True)
        if runtime.get("perceptionHealth") != "healthy":
            return runtime
        control_run_id = str(runtime.get("controlRunId") or "")
        if (
            str(runtime.get("perceptionRunId") or "") != str(stream.get("runId") or "")
            or not control_run_id
            or not self.section_priority_runtime.has(control_run_id)
        ):
            self.section_priority_runtime.stop(control_run_id)
            control_run_id = "section-control-%s-%s" % (task.get("id"), now_ms())
            binding = runtime.get("binding") if isinstance(runtime.get("binding"), dict) else resolve_control_task_runtime(task, scene)
            self.section_priority_runtime.start(
                int(scene.get("id") or 0),
                int(task.get("id") or 0),
                control_run_id,
                self._runtime_control_parameter_values(task, binding, runtime),
                {},
            )
            runtime.update(
                {
                    "controlRunId": control_run_id,
                    "perceptionRunId": stream.get("runId"),
                    "playbackStartedAt": stream.get("startedAt") or now_ms(),
                }
            )
            self._start_control_evaluation(
                task,
                scene,
                runtime,
                self._section_metric_config(int(scene.get("id") or 0)).get("expectedVehicleIds") or [],
            )
        snapshot = self._station_priority_sqlite_snapshot(stream, control_run_id, frame)
        result = self.section_priority_runtime.tick(control_run_id, snapshot)
        self.control_evaluations.sample_section(
            control_run_id,
            snapshot,
            self._section_metric_config(int(scene.get("id") or 0)),
        )
        self.control_runtime_logs.write(
            control_run_id,
            int(task.get("id") or 0),
            int(task.get("sceneId")) if task.get("sceneId") not in (None, "") else None,
            result.get("logRows") or {},
        )
        summary = dict(result.get("summary") or {})
        summary["perceptionRunId"] = stream.get("runId")
        summary["controlRunId"] = control_run_id
        runtime["perceptionRunId"] = stream.get("runId")
        summary = self._decorate_section_summary(task, runtime, summary)
        primary = self._mirror_section_algorithm_signal_commands(task, runtime.get("binding") or {}, result.get("commands") or [])
        current_sim_time = float(snapshot.get("simTimeS") or 0.0)
        latest_frame = {
            "timestamp": now_ms(),
            "simTimeS": current_sim_time,
            "summary": {"sectionControl": summary},
        }
        if primary:
            latest_frame = self._attach_control_command_to_frame(latest_frame, primary)
        runtime.update(
            {
                "status": "running",
                "updatedAt": now_ms(),
                "cursor": int(current_sim_time),
                "latestFrame": latest_frame,
                "source": "section-priority-live-algorithm",
                "error": "",
                "controlCommand": self._control_command_summary(primary),
                "perceptionRunId": stream.get("runId"),
                "currentSimTimeS": current_sim_time,
                "runStatus": "running",
            }
        )
        self._save_runtime(runtime, checkpoint=frame is None)
        return runtime

    def _mirror_section_algorithm_signal_commands(
        self,
        task: Dict[str, Any],
        binding: Dict[str, Any],
        commands: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        target = binding.get("controlTarget") if isinstance(binding.get("controlTarget"), dict) else {}
        latest: Dict[str, Any] = {}
        for row in commands:
            if str(row.get("kind") or "") != "green-extension":
                continue
            command_id = "section-live-%s" % safe_id(str(row.get("commandId") or ""))
            existing = self.get_control_command(command_id)
            if existing:
                latest = existing
                continue
            ack = row.get("platformAck") if isinstance(row.get("platformAck"), dict) else {}
            latest = self.create_control_command(
                {
                    "commandId": command_id,
                    "deviceId": str(target.get("deviceId") or target.get("targetId") or "sumo-traci"),
                    "type": "green-extension",
                    "targetPhase": int(ack.get("targetPhase") or 0),
                    "requestedSeconds": int(float(row.get("requestedSeconds") or 0)),
                    "status": str(row.get("executionStatus") or "accepted"),
                    "ack": ack,
                    "signal": self.sumo_runtime.signal_status(int(task.get("sceneId") or 0), "J12"),
                    "audit": [
                        {
                            "time": now_ms(),
                            "actor": "section-priority-original-adapter",
                            "action": "green-extension",
                            "detail": row.get("sourceDecisionId") or row.get("commandId") or "",
                        }
                    ],
                }
            )
        return latest

    def rerun_section_priority_control_task(self, task_id: int) -> Dict[str, Any]:
        task = self.get_control_task(task_id)
        if not task:
            raise ValueError("控制任务不存在。")
        scene = self.get_scene(int(task["sceneId"])) if task.get("sceneId") else None
        if not self._is_section_priority_control_task(task, scene):
            raise ValueError("仅区段保障控制任务支持重跑。")
        runtime = self.get_control_runtime(task_id)
        if not scene or not self._control_task_is_running(task, runtime):
            raise ValueError("区段保障持续模式需要先启动任务；运行中重置会创建新的 controlRunId。")
        self.section_priority_runtime.stop(str(runtime.get("controlRunId") or ""))
        binding = runtime.get("binding") if isinstance(runtime.get("binding"), dict) else resolve_control_task_runtime(task, scene)
        restarted = self._start_section_priority_control_task(task, scene, binding)
        return {
            "rerun": {
                "status": "succeeded",
                "message": "区段保障算法会话已基于当前持续感知流重新初始化，未启动第二个 SUMO。",
                "controlRunId": restarted.get("controlRunId"),
                "perceptionRunId": restarted.get("perceptionRunId"),
            },
            "runtime": restarted,
        }

    def _start_station_priority_control_task(
        self,
        task: Dict[str, Any],
        scene: Optional[Dict[str, Any]],
        binding: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not scene:
            raise ValueError("进出站保障控制任务未绑定场景。")
        now = now_ms()
        stream = self._fresh_sumo_perception_stream(int(scene.get("id") or 0))
        if not stream:
            raise ValueError("进出站保障控制启动前需要持续运行的 SUMO 感知流。")
        stream = self._refresh_sumo_perception_stream(scene, stream)
        control_run_id = "station-control-%s-%s" % (task.get("id"), now)
        context = self._sumo_control_context_from_perception_stream(scene, stream)
        context["controlRunId"] = control_run_id
        current_sim_time = float(context.get("simTimeS") or 0)
        experiment_context = self._pending_experiment_context.pop(int(task.get("id") or 0), {})
        latest_frame = self._station_priority_control_frame(
            task,
            binding,
            context,
            [],
            [],
            {},
            all_commands=[],
            all_effects=[],
            control_cases=[],
            classification_groups=self._station_priority_classification_groups([]),
            all_control_cases=[],
        )
        runtime = {
            "taskId": task.get("id"),
            "runtimeKind": "control",
            "status": "running",
            "startedAt": now,
            "updatedAt": now,
            "stoppedAt": None,
            "cursor": int(context.get("simTimeS") or 0),
            "latestFrame": latest_frame,
            "source": "station-priority-live-algorithm",
            "error": "",
            "binding": binding,
            "controlCommand": {},
            "controlRunId": control_run_id,
            "perceptionRunId": stream.get("runId"),
            "currentSimTimeS": current_sim_time,
            "signalSupplyState": self._station_signal_supply_state(context),
            "runStatus": "running",
            "playbackStartedAt": stream.get("startedAt") or now,
            **experiment_context,
        }
        try:
            self.station_priority_runtime.start(
                int(scene.get("id") or 0),
                int(task.get("id") or 0),
                control_run_id,
                str(stream.get("runId") or ""),
                self._runtime_control_parameter_values(task, binding, runtime),
            )
            self._start_control_evaluation(
                task,
                scene,
                runtime,
                self.station_priority_runtime.target_bus_ids(control_run_id),
            )
            self._save_runtime(runtime)
            return self._tick_station_priority_control_task(task, scene, runtime)
        except Exception as exc:
            self.station_priority_runtime.stop(control_run_id)
            self.update_control_task(int(task.get("id") or 0), {"status": "ready"})
            runtime.update(
                {
                    "status": "ready",
                    "updatedAt": now_ms(),
                    "stoppedAt": now_ms(),
                    "runStatus": "error",
                    "error": "进出站保障实时算法启动失败：%s" % exc,
                }
            )
            self._save_runtime(runtime)
            raise

    def get_control_runtime_for_view(self, task: Dict[str, Any]) -> Dict[str, Any]:
        runtime = self.get_control_runtime(int(task.get("id") or 0))
        scene = self.get_scene(int(task.get("sceneId") or 0)) if task.get("sceneId") else None
        if (
            str(task.get("status") or "") == "running"
            and (
                self._is_station_priority_control_task(task, scene)
                or self._is_section_priority_control_task(task, scene)
            )
        ):
            runtime = self._apply_control_perception_health(task, runtime, fail_task=True)
        plugin = self.algorithm_catalog.plugin(str(task.get("algoKey") or ""))
        if plugin is not None:
            snapshot = plugin.snapshot(
                self._algorithm_plugin_context(
                    str(task.get("algoKey") or ""),
                    task=task,
                    scene=scene or {},
                    runtime=runtime,
                    snapshot=lambda: runtime,
                )
            )
            if isinstance(snapshot, dict):
                runtime = snapshot
        return runtime

    def control_pipeline_for_view(self, task: Dict[str, Any], runtime: Dict[str, Any]) -> Dict[str, Any]:
        run_id = str(runtime.get("controlRunId") or "")
        task_id = int(task.get("id") or 0)
        scene_id = int(task.get("sceneId") or 0)
        pipeline = {
            "sceneId": scene_id or None,
            "taskId": task_id or None,
            "controlRunId": run_id,
            "candidates": [],
            "decisions": [],
            "commands": [],
            "executions": [],
            "feedback": [],
            "signalSupply": [],
            "stageLimit": 120,
            "truncated": {},
        }
        if not run_id or not task_id or not scene_id:
            return pipeline
        kind_keys = {
            "candidate": "candidates",
            "decision": "decisions",
            "command": "commands",
            "execution": "executions",
            "feedback": "feedback",
            "signal_supply": "signalSupply",
            "lane_command": "commands",
            "signal_command": "commands",
            "section_execution": "executions",
            "effect": "feedback",
        }
        with self.connect() as conn:
            rows = conn.execute(
                """
                WITH combined AS (
                    SELECT id, kind, sim_time_s, entity_id, payload_json, 'audit' AS storage_tier
                    FROM control_runtime_logs
                    WHERE run_id = ? AND task_id = ? AND scene_id = ?
                      AND kind IN (
                          'candidate', 'decision', 'command', 'execution', 'feedback', 'signal_supply',
                          'lane_command', 'signal_command', 'section_execution', 'effect'
                      )
                    UNION ALL
                    SELECT id, kind, sim_time_s, entity_id, payload_json, 'diagnostic' AS storage_tier
                    FROM control_runtime_diagnostics
                    WHERE run_id = ? AND task_id = ? AND scene_id = ?
                      AND kind IN ('candidate', 'decision', 'command')
                ), ranked AS (
                    SELECT id, kind, sim_time_s, entity_id, payload_json, storage_tier,
                           ROW_NUMBER() OVER (
                               PARTITION BY storage_tier, kind
                               ORDER BY sim_time_s DESC,
                                        id DESC
                           ) AS kind_rank
                    FROM combined
                )
                SELECT id, kind, sim_time_s, entity_id, payload_json, storage_tier, kind_rank
                FROM ranked
                WHERE kind_rank <= 121
                ORDER BY sim_time_s ASC, id ASC
                """,
                (run_id, task_id, scene_id, run_id, task_id, scene_id),
            ).fetchall()
        for row in rows:
            kind = str(row["kind"] or "")
            key = kind_keys.get(kind)
            if not key:
                continue
            if int(row["kind_rank"] or 0) > 120:
                pipeline["truncated"][key] = True
                continue
            payload = json_loads(row["payload_json"], {})
            if not isinstance(payload, dict):
                payload = {}
            payloads: List[Tuple[str, Dict[str, Any]]] = []
            if payload.get("diagnosticHeartbeat") and isinstance(payload.get("rows"), list):
                for heartbeat_row in payload["rows"]:
                    if not isinstance(heartbeat_row, dict) or not isinstance(heartbeat_row.get("payload"), dict):
                        continue
                    payloads.append((str(heartbeat_row.get("entityId") or ""), dict(heartbeat_row["payload"])))
            else:
                payloads.append((str(row["entity_id"] or ""), payload))
            for payload_index, (entity_id, item_payload) in enumerate(payloads):
                normalized = self._localize_control_pipeline_row(kind, item_payload)
                base_log_id = int(row["id"])
                display_log_id = base_log_id * 1000 + payload_index if len(payloads) > 1 else base_log_id
                normalized.update(
                    {
                        "logId": -display_log_id if str(row["storage_tier"] or "") == "diagnostic" else display_log_id,
                        "storageTier": str(row["storage_tier"] or "audit"),
                        "sceneId": scene_id,
                        "taskId": task_id,
                        "controlRunId": run_id,
                        "simTimeS": float(
                            item_payload.get("sim_time_s", item_payload.get("timestamp", row["sim_time_s"] or 0.0))
                            or 0.0
                        ),
                        "entityId": entity_id,
                    }
                )
                pipeline[key].append(normalized)
        for key in kind_keys.values():
            audit_items = [item for item in pipeline[key] if item.get("storageTier") == "audit"]
            diagnostic_items = [item for item in pipeline[key] if item.get("storageTier") == "diagnostic"]
            if len(audit_items) > 120 or len(diagnostic_items) > 120:
                pipeline["truncated"][key] = True
            pipeline[key] = sorted(
                audit_items[-120:] + diagnostic_items[-120:],
                key=lambda item: (float(item.get("simTimeS") or 0.0), int(item.get("logId") or 0)),
            )
        return pipeline

    @staticmethod
    def _localize_control_pipeline_row(kind: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        row = dict(payload)
        action = str(
            row.get("candidate_action")
            or row.get("selected_action")
            or row.get("chosen_action")
            or row.get("control_action")
            or row.get("command_type")
            or row.get("event_type")
            or ""
        )
        action_labels = {
            "MONITOR_ONLY": "仅监测",
            "monitor_only": "仅监测",
            "HOLD_AT_STOP": "驻站等待",
            "hold": "驻站等待",
            "early_hold": "驻站等待",
            "HOLD_COMMAND": "驻站等待",
            "SPEED_GUIDANCE": "速度引导",
            "SPEED_GUIDANCE_COMMAND": "速度引导",
            "LOW_SPEED_GUIDANCE": "低速引导",
            "early_low_speed_guidance": "低速引导",
            "late_speed_only": "辅助提速",
            "late_speed_guidance_only": "辅助提速",
            "SIGNAL_PRIORITY_REQUEST": "绿灯延长",
            "late_signal_speed": "绿延加速度引导",
            "signal_request_plus_speed_guidance": "绿延加速度引导",
            "signal_request_only": "绿灯延长",
            "signal_only": "绿灯延长",
            "PRIORITY_EXTENSION": "优先绿延",
            "COMPENSATION": "相位补偿",
            "RECOVERY": "配时恢复",
        }
        status = str(row.get("execution_status") or row.get("status") or row.get("signal_supply_state") or "")
        status_labels = {
            "pending": "待执行",
            "accepted": "已接受",
            "accepted_pending": "已接受，等待生效",
            "applied": "已执行",
            "done": "已完成",
            "assumed_accepted": "已执行",
            "rejected": "已拒绝",
            "failed": "执行失败",
            "stub_not_sent": "现场设备协议未接入",
            "NORMAL": "正常供给",
            "PRIORITY_CYCLE": "优先绿延中",
            "COMPENSATION_CYCLE": "相位补偿中",
            "RECOVERY": "配时恢复中",
        }
        classification = str(row.get("classification") or row.get("predicted_status") or "")
        classification_labels = {
            "early": "早到公交",
            "predicted_early": "早到公交",
            "on_time": "准点公交",
            "predicted_on_time": "准点公交",
            "late": "晚到公交",
            "predicted_late": "晚到公交",
        }
        reason = str(
            row.get("decision_reason")
            or row.get("reason")
            or row.get("reject_reason")
            or row.get("rejected_reason")
            or row.get("request_reason")
            or ""
        )
        reason_labels = {
            "eligible_fixed_green_extension_request": "满足固定绿延请求条件",
            "terminal_stage_no_control": "车辆已进入终端阶段，不再控制",
            "vehicle_stage_locked": "本车辆阶段已执行过控制",
            "retry_cooldown": "控制重试冷却中",
            "memory_locked_or_frozen": "本轮控制状态已锁定",
            "early_no_feasible_candidate": "偏早公交暂无可行控制候选",
            "predicted_on_time_monitor": "预测准点，仅持续监测",
            "late_no_feasible_candidate": "偏晚公交暂无可行控制候选",
            "status_not_available": "准点状态暂不可用",
            "pair_not_predicted_early": "当前公交对并非偏早",
            "pair_not_predicted_late": "当前公交对并非偏晚",
            "headway_not_available": "车头时距暂不可用",
            "signal_or_green_end_missing": "缺少实时信号或绿灯结束时刻",
            "signal_or_eta_missing": "缺少实时信号或车辆预计到达时刻",
            "protocol_check_failed": "绿延协议条件未全部满足",
            "same_cycle_priority_already_used": "本信号周期已使用过公交优先",
            "green_countdown_active": "已进入绿灯禁发倒计时",
            "not_target_priority_phase": "当前不是目标优先相位",
            "phase_locked": "当前信号相位已锁定",
            "duty_control_active": "信号供给处于补偿控制",
            "offset_transition_active": "信号供给处于恢复过渡",
            "fixed_A_green_extension_executed": "A 相位固定绿延已执行",
            "recover_extension_by_A_B_C_green_3_3_2": "正在按 3秒+3秒+2秒补偿恢复",
            "recovery_debt_cleared_priority_reenabled": "补偿完成，公交优先已恢复",
            "field_obu_protocol_not_connected": "现场 OBU 协议尚未接入",
            "field_signal_protocol_not_connected": "现场信号机协议尚未接入",
            "traci_execution_failed": "TraCI 执行失败",
        }
        reason_label = "；".join(reason_labels.get(item, item) for item in reason.split(";") if item)
        feasible = row.get("candidate_feasible")
        issue_command = bool(row.get("issue_command") or row.get("control_action_issued"))
        if kind == "candidate":
            stage_label = "候选可行" if feasible is True else "滚动评估，未下发"
        elif kind == "decision":
            stage_label = "已选中并生成命令" if issue_command else "算法决策，仅监测"
        elif kind == "command":
            stage_label = "仅监测，不计入控制指令" if action.upper() == "MONITOR_ONLY" else "控制命令已生成"
        elif kind == "execution":
            stage_label = status_labels.get(status, "执行器已处理" if status else "等待执行器处理")
        elif kind == "feedback":
            accepted = row.get("accepted_flag", row.get("accepted"))
            stage_label = "执行反馈已接受" if accepted is True else "执行反馈已拒绝" if accepted is False else "等待执行反馈"
        else:
            stage_label = status_labels.get(status, "信号供给记录")
        row.update(
            {
                "actionType": action,
                "actionLabel": action_labels.get(action, action or "无控制动作"),
                "statusCode": status,
                "statusLabel": status_labels.get(status, status or stage_label),
                "classificationLabel": classification_labels.get(classification, classification or "未分类"),
                "stageLabel": stage_label,
                "reasonCode": reason,
                "reasonLabel": reason_label,
                "sourceDecisionId": str(row.get("source_decision_id") or row.get("decision_id") or ""),
                "commandId": str(row.get("command_id") or ""),
                "pairId": str(row.get("pair_id") or ""),
                "busId": str(row.get("bus_id") or row.get("vehicle_id") or row.get("rear_bus_id") or ""),
            }
        )
        compact_keys = (
            "actionType",
            "actionLabel",
            "statusCode",
            "statusLabel",
            "classificationLabel",
            "stageLabel",
            "reasonCode",
            "reasonLabel",
            "sourceDecisionId",
            "commandId",
            "pairId",
            "busId",
            "candidate_feasible",
            "issue_command",
            "requested_extension_s",
            "executed_extension_s",
            "actual_speed_mps",
            "target_speed_mps",
            "actual_duration_s",
            "duration_s",
        )
        return {key: row.get(key) for key in compact_keys if row.get(key) not in (None, "")}

    def _station_priority_sqlite_snapshot(
        self,
        stream: Dict[str, Any],
        control_run_id: str,
        frame: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        run_id = str(stream.get("runId") or "")
        sim_time = float(stream.get("simTimeS") or 0.0)
        if frame:
            return {
                "simTimeS": float(frame.get("simTimeS") or sim_time),
                "perceptionRunId": str(frame.get("runId") or run_id),
                "controlRunId": control_run_id,
                "vehicles": [
                    dict(item)
                    for item in frame.get("vehicles") or []
                    if isinstance(item, dict) and bool(item.get("targetBus"))
                ],
                "lanes": [dict(item) for item in frame.get("laneStats") or [] if isinstance(item, dict)],
                "signals": [dict(item) for item in frame.get("signals") or [] if isinstance(item, dict)],
            }
        return {
            "simTimeS": sim_time,
            "perceptionRunId": run_id,
            "controlRunId": control_run_id,
            "vehicles": self._perceived_payloads_at_time(
                "perceived_motion_state",
                run_id,
                sim_time,
                target_only=True,
            ),
            "lanes": self._perceived_payloads_at_time("perceived_lane_state", run_id, sim_time),
            "signals": self._perceived_payloads_at_time("perceived_signal_state", run_id, sim_time),
        }

    def _station_priority_algorithm_cases(
        self,
        task: Dict[str, Any],
        binding: Dict[str, Any],
        result: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        target = binding.get("controlTarget") if isinstance(binding.get("controlTarget"), dict) else {}
        device_label = str(target.get("label") or target.get("deviceId") or "SUMO/信号控制接口")
        parameter_values = self._station_priority_parameter_values(task, binding)
        rows: List[Dict[str, Any]] = []
        for decision in result.get("decisions") or []:
            status = self._station_priority_status_from_prediction(str(decision.get("predicted_status") or ""))
            if not status:
                continue
            row = self._station_priority_case_from_decision(
                decision,
                status,
                device_label,
                8,
                parameter_values,
            )
            row["source"] = "v3_03-live-algorithm"
            rows.append(row)
        return sorted(rows, key=lambda item: str(item.get("pairId") or ""))

    def _station_priority_algorithm_commands(
        self,
        result: Dict[str, Any],
        cases: List[Dict[str, Any]],
        control_run_id: str,
    ) -> List[Dict[str, Any]]:
        case_by_pair = {str(item.get("pairId") or ""): item for item in cases}
        rows: List[Dict[str, Any]] = []
        for raw in result.get("commands") or []:
            command_type = str(raw.get("command_type") or "")
            if not command_type or command_type == "MONITOR_ONLY":
                continue
            pair_id = str(raw.get("pair_id") or "")
            case = case_by_pair.get(pair_id) or {}
            source_decision_id = str(raw.get("source_decision_id") or raw.get("command_id") or "")
            bus_id = str(raw.get("bus_id") or "")
            trigger = float(raw.get("timestamp") or raw.get("sim_time_s") or 0.0)
            requested = int(float(raw.get("requested_extension_s") or 0))
            duration_s = max(0.0, float(raw.get("duration_s") or 0))
            hold_seconds = int(duration_s) if command_type == "HOLD_COMMAND" else 0
            speed_mps = self._optional_float(raw.get("target_speed_mps"))
            if command_type == "SIGNAL_PRIORITY_REQUEST":
                kind = "green-extension"
                kind_label = "信号绿延"
                command_text = "绿灯延长 +%ss" % requested
                items = [{"label": "绿灯延长", "value": "+%ss" % requested, "tone": "good"}]
                station_name = "J9信号路口"
            elif command_type == "SPEED_GUIDANCE_COMMAND":
                kind = "speed-guidance"
                kind_label = "速度引导"
                speed_kph = round(float(speed_mps or 0) * 3.6, 1)
                command_text = "速度引导 %.1fkm/h" % speed_kph
                items = [{"label": "速度引导", "value": "%.1fkm/h" % speed_kph, "tone": "good"}]
                station_name = "J9上游控制区"
            elif command_type == "HOLD_COMMAND":
                kind = "station-hold"
                kind_label = "驻站保持"
                command_text = "驻站等待 %ss" % hold_seconds
                items = [{"label": "驻站等待", "value": "%ss" % hold_seconds, "tone": "warn"}]
                station_name = "J9上游虚拟站"
            else:
                kind = "command"
                kind_label = "控制命令"
                command_text = str(raw.get("actual_action") or command_type)
                items = [{"label": "控制命令", "value": command_text, "tone": "normal"}]
                station_name = "SUMO/TraCI"
            execution_status = str(raw.get("execution_status") or "pending")
            reject_reason = str(raw.get("reject_reason") or "")
            rows.append(
                {
                    "commandId": "station-live-%s-%s-%s" % (
                        safe_id(control_run_id),
                        safe_id(source_decision_id),
                        safe_id(command_type),
                    ),
                    "caseId": case.get("caseId") or "",
                    "pairId": pair_id,
                    "busId": bus_id,
                    "frontBusId": case.get("frontBusId") or "",
                    "stationName": station_name,
                    "triggerSimTimeS": round(trigger, 1),
                    "triggerTime": "仿真 %.1fs" % trigger,
                    "target": "SUMO/TraCI",
                    "targetPhase": 0,
                    "commandType": command_type,
                    "kind": kind,
                    "kindLabel": kind_label,
                    "classification": case.get("status") or "",
                    "classificationLabel": case.get("statusLabel") or "",
                    "tone": case.get("tone") or "normal",
                    "actionType": case.get("actionType") or "",
                    "command": command_text,
                    "commandItems": items,
                    "requestedSeconds": requested,
                    "holdSeconds": hold_seconds,
                    "durationS": round(duration_s, 1),
                    "targetSpeedMps": speed_mps,
                    "targetSpeedKph": round(float(speed_mps or 0) * 3.6, 1) if speed_mps is not None else None,
                    "signalRequest": command_type == "SIGNAL_PRIORITY_REQUEST",
                    "status": execution_status,
                    "statusLabel": "已执行" if execution_status in {"accepted", "applied", "assumed_accepted"} else "已拒绝" if execution_status == "rejected" else "待执行",
                    "instruction": command_text,
                    "reason": reject_reason or str(raw.get("reason") or ""),
                    "sourceDecisionId": source_decision_id,
                    "executionStatus": execution_status,
                    "rejectReason": reject_reason,
                    "previousNextSwitchSimTimeS": raw.get("previousNextSwitchSimTimeS"),
                    "nextSwitchSimTimeS": raw.get("nextSwitchSimTimeS"),
                    "platformAck": raw.get("platform_ack") or {},
                }
            )
        return sorted(rows, key=lambda item: (float(item.get("triggerSimTimeS") or 0), str(item.get("commandId") or "")))

    def _station_priority_algorithm_effects(
        self,
        result: Dict[str, Any],
        cases: List[Dict[str, Any]],
        commands: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        case_by_pair = {str(item.get("pairId") or ""): item for item in cases}
        command_by_pair = {str(item.get("pairId") or ""): item for item in commands}
        effects: List[Dict[str, Any]] = []
        for record in result.get("pairRecords") or []:
            actual = self._optional_float(record.get("actual_headway_after_control_s"))
            if actual is None:
                continue
            pair_id = str(record.get("pair_id") or "")
            case = case_by_pair.get(pair_id) or {}
            command = command_by_pair.get(pair_id) or {}
            expected = self._optional_float(record.get("expected_headway_after_control_s"))
            recovered = 150.0 <= actual <= 210.0
            prediction_delta = abs(actual - expected) if expected is not None else None
            effects.append(
                {
                    "commandId": command.get("commandId") or "",
                    "caseId": case.get("caseId") or "",
                    "pairId": pair_id,
                    "busId": record.get("rear_bus_id") or case.get("busId") or "",
                    "stationName": "J9进出站走廊",
                    "classification": case.get("status") or "",
                    "classificationLabel": case.get("statusLabel") or "",
                    "commandSummary": command.get("command") or "仅监测",
                    "expectedHeadwayS": expected,
                    "actualHeadwayS": actual,
                    "optimizationSeconds": round(prediction_delta, 1) if prediction_delta is not None else None,
                    "optimizationTime": "偏差 %.1fs" % prediction_delta if prediction_delta is not None else "无预测基准",
                    "effective": recovered,
                    "result": "有效" if recovered else "未恢复",
                    "evidence": "两车均到达下游站，实际时距 %.1fs%s。" % (
                        actual,
                        "，已恢复到150-210s区间" if recovered else "",
                    ),
                }
            )
        return effects

    def _record_station_algorithm_logs(
        self,
        run_id: str,
        task: Dict[str, Any],
        log_rows: Dict[str, List[Dict[str, Any]]],
    ) -> None:
        normalized_rows = {
            kind: [dict(row) for row in rows or []]
            for kind, rows in (log_rows or {}).items()
        }
        decisions_by_tick: Dict[Tuple[float, str], str] = {}
        decisions_by_command: Dict[str, str] = {}
        for command in normalized_rows.get("command") or []:
            decision_id = str(command.get("source_decision_id") or "")
            if not decision_id:
                continue
            tick_key = (
                float(command.get("sim_time_s", command.get("timestamp", 0.0)) or 0.0),
                str(command.get("pair_id") or ""),
            )
            decisions_by_tick.setdefault(tick_key, decision_id)
            command_id = str(command.get("command_id") or "")
            if command_id:
                decisions_by_command[command_id] = decision_id
        for kind in ("candidate", "decision"):
            for row in normalized_rows.get(kind) or []:
                tick_key = (
                    float(row.get("sim_time_s", row.get("timestamp", 0.0)) or 0.0),
                    str(row.get("pair_id") or ""),
                )
                if decisions_by_tick.get(tick_key):
                    row.setdefault("source_decision_id", decisions_by_tick[tick_key])
        for row in normalized_rows.get("feedback") or []:
            command_id = str(row.get("command_id") or "")
            if decisions_by_command.get(command_id):
                row.setdefault("source_decision_id", decisions_by_command[command_id])
        self.control_runtime_logs.write(
            run_id,
            int(task.get("id") or 0),
            int(task.get("sceneId")) if task.get("sceneId") not in (None, "") else None,
            normalized_rows,
        )

    def _mirror_station_algorithm_signal_commands(
        self,
        task: Dict[str, Any],
        binding: Dict[str, Any],
        control_run_id: str,
        log_rows: Dict[str, List[Dict[str, Any]]],
    ) -> List[Dict[str, Any]]:
        target = binding.get("controlTarget") if isinstance(binding.get("controlTarget"), dict) else {}
        command_lookup = {
            (str(row.get("source_decision_id") or ""), str(row.get("command_type") or "")): row
            for row in log_rows.get("command") or []
        }
        mirrored = []
        for execution in log_rows.get("execution") or []:
            if str(execution.get("command_type") or "") != "SIGNAL_PRIORITY_REQUEST":
                continue
            source_decision_id = str(execution.get("source_decision_id") or "")
            raw = command_lookup.get((source_decision_id, "SIGNAL_PRIORITY_REQUEST")) or {}
            command_id = "station-live-%s-%s-signal" % (safe_id(control_run_id), safe_id(source_decision_id))
            existing = self.get_control_command(command_id)
            if existing:
                mirrored.append(existing)
                continue
            ack = execution.get("platform_ack") if isinstance(execution.get("platform_ack"), dict) else {}
            record = self.create_control_command(
                {
                    "commandId": command_id,
                    "deviceId": str(target.get("deviceId") or target.get("targetId") or "sumo-traci"),
                    "type": "green-extension",
                    "targetPhase": 0,
                    "requestedSeconds": int(float(raw.get("requested_extension_s") or 0)),
                    "status": str(execution.get("execution_status") or "rejected"),
                    "ack": ack or {
                        "state": execution.get("execution_status") or "rejected",
                        "message": execution.get("reject_reason") or execution.get("actual_action") or "",
                    },
                    "signal": self.sumo_runtime.signal_status(int(task.get("sceneId") or 0), "J9"),
                    "audit": [
                        {
                            "time": now_ms(),
                            "actor": "station-priority-v3_03",
                            "action": "SIGNAL_PRIORITY_REQUEST",
                            "detail": source_decision_id,
                        }
                    ],
                }
            )
            mirrored.append(record)
        return mirrored

    def _tick_station_priority_control_task(
        self,
        task: Dict[str, Any],
        scene: Dict[str, Any],
        runtime: Dict[str, Any],
        frame: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        stream = self._active_sumo_perception_stream(int(scene.get("id") or 0))
        if frame and str(frame.get("runId") or ""):
            stream = {
                **stream,
                "runId": str(frame.get("runId") or ""),
                "sceneId": int(frame.get("sceneId") or scene.get("id") or 0),
                "status": "running",
                "simTimeS": float(frame.get("simTimeS") or 0),
                "updatedAt": int(frame.get("timestamp") or now_ms()),
            }
        if not stream:
            raise RuntimeError("进出站保障实时算法缺少运行中的感知流。")
        if frame:
            runtime.update({"perceptionHealth": "healthy", "perceptionAgeMs": 0, "lastPerceptionFrameAt": int(frame.get("timestamp") or now_ms()), "waitingSince": None, "runStatus": "running", "runMessage": "", "error": ""})
        else:
            runtime = self._apply_control_perception_health(task, runtime, persist=True, fail_task=True)
        if runtime.get("perceptionHealth") != "healthy":
            return runtime
        expected_perception_run_id = str(runtime.get("perceptionRunId") or "")
        control_run_id = str(runtime.get("controlRunId") or "")
        if (
            expected_perception_run_id != str(stream.get("runId") or "")
            or not control_run_id
            or not self.station_priority_runtime.has(control_run_id)
        ):
            self.station_priority_runtime.stop(control_run_id)
            control_run_id = "station-control-%s-%s" % (task.get("id"), now_ms())
            self.station_priority_runtime.start(
                int(scene.get("id") or 0),
                int(task.get("id") or 0),
                control_run_id,
                str(stream.get("runId") or ""),
                self._runtime_control_parameter_values(
                    task,
                    runtime.get("binding") if isinstance(runtime.get("binding"), dict) else resolve_control_task_runtime(task, scene),
                    runtime,
                ),
            )
            runtime.update(
                {
                    "controlRunId": control_run_id,
                    "perceptionRunId": stream.get("runId"),
                    "playbackStartedAt": stream.get("startedAt") or now_ms(),
                }
            )
            self._start_control_evaluation(
                task,
                scene,
                runtime,
                self.station_priority_runtime.target_bus_ids(control_run_id),
            )
        snapshot = self._station_priority_sqlite_snapshot(stream, control_run_id, frame)
        result = self.station_priority_runtime.tick(control_run_id, snapshot)
        self.control_evaluations.sample_station(control_run_id, result)
        self._record_station_algorithm_logs(control_run_id, task, result.get("logRows") or {})
        binding = runtime.get("binding") if isinstance(runtime.get("binding"), dict) else resolve_control_task_runtime(task, scene)
        cases = self._station_priority_algorithm_cases(task, binding, result)
        all_case_result = {**result, "decisions": result.get("allDecisions") or result.get("decisions") or []}
        all_cases = self._station_priority_algorithm_cases(task, binding, all_case_result)
        commands = self._station_priority_algorithm_commands(result, all_cases, control_run_id)
        effects = self._station_priority_algorithm_effects(result, all_cases, commands)
        context = self._sumo_control_context_from_perception_stream(scene, stream, frame)
        context.update(
            {
                "source": "platform-perception-live-algorithm",
                "label": "平台持续感知 · v3_03实时控制",
                "controlRunId": control_run_id,
                "perceptionRunId": stream.get("runId"),
            }
        )
        for signal in context.get("signals") or []:
            if isinstance(signal, dict):
                signal["signalSupplyState"] = result.get("signalSupplyState") or ""
        groups = self._station_priority_classification_groups(cases)
        all_groups = self._station_priority_classification_groups(all_cases)
        latest_frame = self._station_priority_control_frame(
            task,
            binding,
            context,
            commands,
            effects,
            {},
            all_commands=commands,
            all_effects=effects,
            control_cases=cases,
            classification_groups=groups,
            all_control_cases=all_cases,
        )
        station_control = ((latest_frame.get("summary") or {}).get("stationControl") or {})
        station_control.update(
            {
                "runStatus": "running",
                "pendingRecoveryS": result.get("pendingRecoveryS") or 0.0,
                "signalSupplyState": result.get("signalSupplyState") or "",
                "allClassificationGroups": all_groups,
            }
        )
        mirrored = self._mirror_station_algorithm_signal_commands(
            task,
            binding,
            control_run_id,
            result.get("logRows") or {},
        )
        primary = mirrored[-1] if mirrored else {}
        if primary:
            latest_frame = self._attach_control_command_to_frame(latest_frame, primary)
        current_sim_time = float(snapshot.get("simTimeS") or 0.0)
        runtime.update(
            {
                "status": "running",
                "updatedAt": now_ms(),
                "cursor": int(current_sim_time),
                "latestFrame": latest_frame,
                "source": "station-priority-live-algorithm",
                "error": "",
                "controlCommand": self._control_command_summary(primary),
                "perceptionRunId": stream.get("runId"),
                "currentSimTimeS": current_sim_time,
                "signalSupplyState": result.get("signalSupplyState") or "",
                "runStatus": "running",
            }
        )
        self._save_runtime(runtime, checkpoint=frame is None)
        if mirrored:
            self._record_station_priority_control_result(task, commands, effects, primary)
        return runtime

    def _refresh_station_priority_control_runtime(
        self,
        task: Dict[str, Any],
        scene: Dict[str, Any],
        runtime: Dict[str, Any],
    ) -> Dict[str, Any]:
        return runtime

    def _station_priority_playback_context(self, runtime: Dict[str, Any]) -> Dict[str, Any]:
        started_at = int(runtime.get("playbackStartedAt") or runtime.get("startedAt") or now_ms())
        return {
            "playbackStartedAt": started_at,
            "startedAt": started_at,
            "playbackTimeCompensationS": STATION_PRIORITY_PLAYBACK_TIME_COMPENSATION_S,
            "playbackStepS": STATION_PRIORITY_PLAYBACK_STEP_S,
            "playbackSpeed": STATION_PRIORITY_PLAYBACK_SPEED,
            "perceptionRunId": runtime.get("perceptionRunId"),
            "controlRunId": runtime.get("controlRunId"),
        }

    def _station_priority_simulation_frame(
        self,
        task: Dict[str, Any],
        scene: Dict[str, Any],
        binding: Dict[str, Any],
        playback_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        try:
            visual_task = {
                **task,
                "typeName": "SUMO 对象感知",
                "displayTitle": str(task.get("typeName") or task.get("algoName") or "控制任务"),
                "algoKey": "sumo-object-perception",
                "algoName": "SUMO 对象感知算法",
            }
            payload = build_sumo_perception_result(visual_task, scene, binding, self.static_root, playback_context or {})
            return payload.get("latestFrame") if isinstance(payload.get("latestFrame"), dict) else {}
        except Exception:
            return {}

    def _station_priority_control_tables(
        self,
        task: Dict[str, Any],
        binding: Dict[str, Any],
        context: Dict[str, Any],
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        events = [dict(item) for item in context.get("events") or [] if isinstance(item, dict)]
        states = [dict(item) for item in context.get("states") or [] if isinstance(item, dict)]
        if not events:
            events = self._fallback_station_priority_events(context)
        target = binding.get("controlTarget") if isinstance(binding.get("controlTarget"), dict) else {}
        device_label = str(target.get("label") or target.get("deviceId") or "SUMO/信号控制接口")
        parameter_values = self._station_priority_parameter_values(task, binding)
        configured_requested_seconds = self._station_priority_requested_seconds(task, binding, parameter_values)
        control_cases = self._station_priority_reference_cases(context, device_label, configured_requested_seconds, parameter_values)
        if not control_cases:
            control_cases = self._station_priority_event_control_cases(
                task,
                events,
                states,
                context,
                device_label,
                configured_requested_seconds,
                parameter_values,
            )
        commands = self._station_priority_command_rows(task, control_cases, states, device_label)
        event_timeline = [dict(item) for item in context.get("eventTimeline") or [] if isinstance(item, dict)]
        effects = self._station_priority_effect_rows(
            commands,
            events,
            states,
            control_cases=control_cases,
            event_timeline=event_timeline or events,
        )
        classification_groups = self._station_priority_classification_groups(control_cases)
        return commands, effects, control_cases, classification_groups

    def _station_priority_reference_cases(
        self,
        context: Dict[str, Any],
        device_label: str,
        requested_seconds: int,
        parameter_values: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        reference = self._station_priority_reference_data()
        if not reference:
            return []
        sim_time = float(context.get("simTimeS") or 0)
        decision_rows = self._station_priority_nearest_decisions(reference, sim_time)
        theory_rows = [
            row
            for row in reference.get("theoryRows") or []
            if abs(float(row.get("firstControlTimeS") or 0) - sim_time) <= 420
        ]
        rows: Dict[str, Dict[str, Any]] = {}
        for row in decision_rows:
            status = self._station_priority_status_from_prediction(str(row.get("predicted_status") or ""))
            if not status:
                continue
            pair_id = str(row.get("pair_id") or "")
            if not pair_id:
                continue
            rows[pair_id] = self._station_priority_case_from_decision(row, status, device_label, requested_seconds, parameter_values)
        for row in theory_rows:
            pair_id = str(row.get("pairId") or "")
            if not pair_id:
                continue
            status = self._station_priority_status_from_action(str(row.get("firstControlAction") or ""))
            if not status:
                continue
            rows[pair_id] = {
                **rows.get(pair_id, {}),
                **self._station_priority_case_from_theory(row, status, device_label, requested_seconds, parameter_values),
            }
        cases = sorted(rows.values(), key=lambda item: (float(item.get("triggerSimTimeS") or 0), str(item.get("pairId") or "")))
        return cases[:24]

    def _station_priority_event_control_cases(
        self,
        task: Dict[str, Any],
        events: List[Dict[str, Any]],
        states: List[Dict[str, Any]],
        context: Dict[str, Any],
        device_label: str,
        requested_seconds: int,
        parameter_values: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        enter_events = [item for item in events if str(item.get("eventKind") or "") == "enter"] or events[:6]
        enter_events = sorted(enter_events, key=lambda item: (str(item.get("stationName") or ""), float(item.get("simTimeS") or 0)))
        previous_by_station: Dict[str, Dict[str, Any]] = {}
        cases: List[Dict[str, Any]] = []
        on_time_min = self._station_priority_param(parameter_values, ("onTimeMinS", "on_time_min_s"), 150.0)
        on_time_max = self._station_priority_param(parameter_values, ("onTimeMaxS", "on_time_max_s"), 210.0)
        for index, event in enumerate(enter_events[:10], start=1):
            bus_id = str(event.get("busId") or "bus_%02d" % index)
            station_name = str(event.get("stationName") or "虚拟站")
            sim_time = float(event.get("simTimeS") or context.get("simTimeS") or 0)
            prev = previous_by_station.get(station_name)
            previous_by_station[station_name] = event
            headway = sim_time - float(prev.get("simTimeS") or sim_time - 180) if prev else 180.0
            status = "early" if headway < on_time_min else ("on_time" if headway <= on_time_max else "late")
            cases.append(
                self._station_priority_case_base(
                    pair_id="pair_%02d" % index,
                    bus_id=bus_id,
                    front_bus_id=str(prev.get("busId") or "") if prev else "",
                    station_name=station_name,
                    sim_time=sim_time,
                    status=status,
                    headway=headway,
                    device_label=device_label,
                    requested_seconds=requested_seconds,
                    parameter_values=parameter_values,
                    action_type=self._station_priority_action_for_status(status),
                    source="SUMO虚拟站事件",
                )
            )
        return cases

    def _station_priority_case_from_decision(
        self,
        row: Dict[str, Any],
        status: str,
        device_label: str,
        requested_seconds: int,
        parameter_values: Dict[str, Any],
    ) -> Dict[str, Any]:
        action_type = str(row.get("chosen_action") or self._station_priority_action_for_status(status))
        sim_time = self._float_or_default(row.get("sim_time_s"), 0.0)
        headway = self._optional_float(row.get("predicted_headway_s"))
        expected = self._optional_float(row.get("expected_headway_after_s"))
        speed = self._optional_float(row.get("speed_mps"))
        return self._station_priority_case_base(
            pair_id=str(row.get("pair_id") or ""),
            bus_id=str(row.get("rear_bus_id") or ""),
            front_bus_id=str(row.get("front_bus_id") or ""),
            station_name="上游虚拟站" if status == "early" else "J9下游虚拟站",
            sim_time=sim_time,
            status=status,
            headway=headway,
            expected_headway=expected,
            speed_mps=speed,
            device_label=device_label,
            requested_seconds=requested_seconds,
            parameter_values=parameter_values,
            action_type=action_type,
            source_decision_id=str(row.get("source_decision_id") or row.get("decision_id") or ""),
            source="controller_decision_log.csv",
            issue_command=str(row.get("issue_command") or "").lower() == "true",
            reason=str(row.get("decision_reason") or ""),
        )

    def _station_priority_case_from_theory(
        self,
        row: Dict[str, Any],
        status: str,
        device_label: str,
        requested_seconds: int,
        parameter_values: Dict[str, Any],
    ) -> Dict[str, Any]:
        action_type = str(row.get("firstControlAction") or self._station_priority_action_for_status(status))
        sim_time = self._float_or_default(row.get("firstControlTimeS"), 0.0)
        headway = self._optional_float(row.get("baselineHeadwayS"))
        expected = self._optional_float(row.get("expectedHeadwayS"))
        actual = self._optional_float(row.get("actualHeadwayS"))
        recovered = str(row.get("recovered") or "").lower() == "true"
        return self._station_priority_case_base(
            pair_id=str(row.get("pairId") or ""),
            bus_id=str(row.get("rearBusId") or ""),
            front_bus_id=str(row.get("frontBusId") or ""),
            station_name="上游虚拟站" if status == "early" else "J9下游虚拟站",
            sim_time=sim_time,
            status=status,
            headway=headway,
            expected_headway=expected,
            actual_headway=actual,
            recovered=recovered,
            device_label=device_label,
            requested_seconds=requested_seconds,
            parameter_values=parameter_values,
            action_type=action_type,
            source="theory_vs_actual.csv",
            issue_command=True,
            reason="first_control_action=%s" % action_type,
        )

    def _station_priority_case_base(
        self,
        pair_id: str,
        bus_id: str,
        front_bus_id: str,
        station_name: str,
        sim_time: float,
        status: str,
        headway: Optional[float],
        device_label: str,
        requested_seconds: int,
        action_type: str,
        source: str,
        source_decision_id: str = "",
        parameter_values: Optional[Dict[str, Any]] = None,
        expected_headway: Optional[float] = None,
        actual_headway: Optional[float] = None,
        speed_mps: Optional[float] = None,
        recovered: Optional[bool] = None,
        issue_command: Optional[bool] = None,
        reason: str = "",
    ) -> Dict[str, Any]:
        status_meta = self._station_priority_status_meta(status)
        action_meta = self._station_priority_action_meta(
            status,
            action_type,
            requested_seconds,
            speed_mps,
            headway,
            expected_headway,
            parameter_values or {},
        )
        effective_issue = bool(issue_command) if issue_command is not None else status != "on_time"
        if status == "on_time":
            effective_issue = False
        return {
            "caseId": "%s-%s-%s" % (safe_id(pair_id or bus_id or "case"), safe_id(action_type or status), int(float(sim_time or 0) * 10)),
            "pairId": pair_id,
            "busId": bus_id,
            "frontBusId": front_bus_id,
            "stationName": station_name,
            "triggerSimTimeS": round(float(sim_time or 0), 1),
            "triggerTime": "仿真 %.1fs" % float(sim_time or 0),
            "status": status,
            "statusLabel": status_meta["label"],
            "tone": status_meta["tone"],
            "predictedStatus": status_meta["predicted"],
            "headwayS": round(headway, 1) if headway is not None else None,
            "headwayText": "%.1fs" % headway if headway is not None else "无预测",
            "expectedHeadwayS": round(expected_headway, 1) if expected_headway is not None else None,
            "expectedHeadwayText": "%.1fs" % expected_headway if expected_headway is not None else "待评估",
            "actualHeadwayS": round(actual_headway, 1) if actual_headway is not None else None,
            "actualHeadwayText": "%.1fs" % actual_headway if actual_headway is not None else "回放中",
            "recovered": bool(recovered) if recovered is not None else (expected_headway is not None and 150 <= expected_headway <= 210),
            "actionType": action_type,
            "sourceDecisionId": source_decision_id,
            "actionLabel": action_meta["label"],
            "policy": action_meta["policy"],
            "commandSummary": action_meta["summary"],
            "commandItems": action_meta["items"],
            "instruction": action_meta["instruction"],
            "issueCommand": effective_issue,
            "target": device_label,
            "targetPhase": 0,
            "requestedSeconds": requested_seconds if status == "late" else 0,
            "holdSeconds": action_meta.get("holdSeconds") or 0,
            "targetSpeedMps": action_meta.get("targetSpeedMps"),
            "targetSpeedKph": action_meta.get("targetSpeedKph"),
            "reason": reason or action_meta["reason"],
            "source": source,
        }

    def _station_priority_command_rows(
        self,
        task: Dict[str, Any],
        control_cases: List[Dict[str, Any]],
        states: List[Dict[str, Any]],
        device_label: str,
    ) -> List[Dict[str, Any]]:
        worst_state = self._worst_lane_state(states)
        lane_id = str(worst_state.get("laneId") or "J9_in_1")
        queue_count = int(worst_state.get("queueVehicleCount") or 4)
        rows: List[Dict[str, Any]] = []
        for case in control_cases:
            if not bool(case.get("issueCommand")):
                continue
            status = str(case.get("status") or "")
            bus_id = str(case.get("busId") or "")
            sim_time = float(case.get("triggerSimTimeS") or 0)
            command_id = "station-priority-%s-%s-%s-%s" % (
                task.get("id") or "task",
                safe_id(bus_id or "bus"),
                safe_id(str(case.get("actionType") or status)),
                int(sim_time * 10),
            )
            rows.append(
                {
                    "commandId": command_id,
                    "caseId": case.get("caseId") or "",
                    "pairId": case.get("pairId") or "",
                    "busId": bus_id,
                    "frontBusId": case.get("frontBusId") or "",
                    "stationName": case.get("stationName") or "",
                    "triggerSimTimeS": round(sim_time, 1),
                    "triggerTime": case.get("triggerTime") or "仿真 %.1fs" % sim_time,
                    "target": device_label,
                    "targetPhase": int(case.get("targetPhase")) if case.get("targetPhase") is not None else 0,
                    "phase": lane_id,
                    "classification": status,
                    "classificationLabel": case.get("statusLabel") or "",
                    "tone": case.get("tone") or "normal",
                    "actionType": case.get("actionType") or "",
                    "actionLabel": case.get("actionLabel") or "",
                    "command": case.get("commandSummary") or case.get("actionLabel") or "",
                    "commandItems": case.get("commandItems") or [],
                    "requestedSeconds": int(case.get("requestedSeconds") or 0),
                    "holdSeconds": int(case.get("holdSeconds") or 0),
                    "targetSpeedMps": case.get("targetSpeedMps"),
                    "targetSpeedKph": case.get("targetSpeedKph"),
                    "signalRequest": status == "late",
                    "status": "accepted_pending",
                    "statusLabel": "",
                    "instruction": case.get("instruction") or "",
                    "reason": "%s · %s · 当前%s排队%s辆" % (
                        case.get("headwayText") or "无预测",
                        case.get("reason") or "",
                        lane_id,
                        queue_count,
                    ),
                }
            )
        return rows

    def _station_priority_reference_data(self) -> Dict[str, Any]:
        if self._station_priority_reference_cache is not None:
            return self._station_priority_reference_cache
        runs_root = self._repo_root() / "进出站保障" / "runs"
        if not runs_root.exists():
            self._station_priority_reference_cache = {}
            return {}
        candidates: List[Tuple[int, float, Path]] = []
        for run_dir in runs_root.iterdir():
            if not run_dir.is_dir():
                continue
            theory_path = run_dir / "theory_vs_actual.csv"
            decision_path = run_dir / "controller_decision_log.csv"
            if not theory_path.is_file() or not decision_path.is_file():
                continue
            theory_rows = self._read_station_priority_theory_rows(theory_path)
            control_count = len([row for row in theory_rows if row.get("firstControlAction") and row.get("firstControlAction") != "monitor_only"])
            if control_count <= 0:
                continue
            candidates.append((control_count, theory_path.stat().st_mtime, run_dir))
        if not candidates:
            self._station_priority_reference_cache = {}
            return {}
        _count, _mtime, run_dir = sorted(candidates, key=lambda item: (item[0], item[1]), reverse=True)[0]
        theory_rows = self._read_station_priority_theory_rows(run_dir / "theory_vs_actual.csv")
        decision_by_time = self._read_station_priority_decision_rows(run_dir / "controller_decision_log.csv")
        eta_by_bus = self._read_station_priority_eta_rows(run_dir / "eta_prediction_log.csv")
        self._station_priority_reference_cache = {
            "runDir": str(run_dir),
            "theoryRows": theory_rows,
            "decisionByTime": decision_by_time,
            "decisionTimes": sorted(decision_by_time),
            "etaByBus": eta_by_bus,
        }
        return self._station_priority_reference_cache

    def _repo_root(self) -> Path:
        for path in [self.static_root, *self.static_root.parents]:
            if (path / "backend").exists() and (path / "frontend").exists():
                return path
        return Path.cwd()

    def _read_station_priority_theory_rows(self, path: Path) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        try:
            with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as handle:
                for row in csv.DictReader(handle):
                    first_time = self._optional_float(row.get("first_control_time_s"))
                    if first_time is None:
                        continue
                    rows.append(
                        {
                            "pairId": str(row.get("pair_id") or ""),
                            "frontBusId": str(row.get("front_bus_id") or ""),
                            "rearBusId": str(row.get("rear_bus_id") or ""),
                            "firstControlTimeS": first_time,
                            "firstControlAction": str(row.get("first_control_action") or ""),
                            "baselineHeadwayS": self._optional_float(row.get("baseline_headway_at_decision_s")),
                            "expectedHeadwayS": self._optional_float(row.get("expected_headway_after_control_s")),
                            "actualHeadwayS": self._optional_float(row.get("actual_headway_after_control_s")),
                            "actualStatus": str(row.get("actual_status_after_control") or ""),
                            "recovered": str(row.get("recovered_to_150_210") or "").lower(),
                        }
                    )
        except OSError:
            return []
        return rows

    def _read_station_priority_decision_rows(self, path: Path) -> Dict[float, List[Dict[str, Any]]]:
        rows_by_time: Dict[float, List[Dict[str, Any]]] = {}
        try:
            with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as handle:
                for row in csv.DictReader(handle):
                    sim_time = self._optional_float(row.get("sim_time_s"))
                    if sim_time is None:
                        continue
                    rows_by_time.setdefault(round(sim_time, 1), []).append(row)
        except OSError:
            return {}
        return rows_by_time

    def _read_station_priority_eta_rows(self, path: Path) -> Dict[str, List[Dict[str, float]]]:
        rows_by_bus: Dict[str, List[Dict[str, float]]] = {}
        if not path.is_file():
            return rows_by_bus
        try:
            with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as handle:
                for row in csv.DictReader(handle):
                    bus_id = str(row.get("bus_id") or "").strip()
                    sim_time = self._optional_float(row.get("sim_time_s"))
                    eta = self._optional_float(row.get("eta_j9_downstream_stop_s"))
                    if not bus_id or sim_time is None or eta is None:
                        continue
                    rows_by_bus.setdefault(bus_id, []).append(
                        {
                            "simTimeS": float(sim_time),
                            "etaDownstreamArrivalS": float(eta),
                        }
                    )
        except (OSError, csv.Error):
            return {}
        for rows in rows_by_bus.values():
            rows.sort(key=lambda item: item["simTimeS"])
        return rows_by_bus

    def _station_priority_nearest_decisions(self, reference: Dict[str, Any], sim_time: float) -> List[Dict[str, Any]]:
        times = reference.get("decisionTimes") if isinstance(reference.get("decisionTimes"), list) else []
        if not times:
            return []
        nearest = min(times, key=lambda value: abs(float(value) - float(sim_time or 0)))
        rows = reference.get("decisionByTime", {}).get(nearest) or []
        visible = [
            row
            for row in rows
            if self._station_priority_status_from_prediction(str(row.get("predicted_status") or ""))
        ]
        ranked = sorted(
            visible,
            key=lambda row: (
                0 if str(row.get("issue_command") or "").lower() == "true" else 1,
                {"predicted_late": 0, "predicted_early": 1, "predicted_on_time": 2}.get(str(row.get("predicted_status") or ""), 3),
                str(row.get("pair_id") or ""),
            ),
        )
        return ranked[:12]

    def _station_priority_status_from_prediction(self, value: str) -> str:
        if value == "predicted_early":
            return "early"
        if value == "predicted_on_time":
            return "on_time"
        if value == "predicted_late":
            return "late"
        return ""

    def _station_priority_status_from_action(self, value: str) -> str:
        if value in {"hold", "early_low_speed_guidance"}:
            return "early"
        if value in {"signal_request_plus_speed_guidance", "signal_request_only", "late_speed_guidance_only"}:
            return "late"
        if value == "monitor_only":
            return "on_time"
        return ""

    def _station_priority_action_for_status(self, status: str) -> str:
        if status == "early":
            return "hold"
        if status == "late":
            return "signal_request_plus_speed_guidance"
        return "monitor_only"

    def _station_priority_status_meta(self, status: str) -> Dict[str, str]:
        if status == "early":
            return {"label": "早到公交", "tone": "warn", "predicted": "predicted_early"}
        if status == "late":
            return {"label": "晚到公交", "tone": "good", "predicted": "predicted_late"}
        return {"label": "准点公交", "tone": "normal", "predicted": "predicted_on_time"}

    def _station_priority_action_meta(
        self,
        status: str,
        action_type: str,
        requested_seconds: int,
        speed_mps: Optional[float],
        headway: Optional[float],
        expected_headway: Optional[float],
        parameter_values: Dict[str, Any],
    ) -> Dict[str, Any]:
        on_time_min = self._station_priority_param(parameter_values, ("onTimeMinS", "on_time_min_s"), 150.0)
        on_time_max = self._station_priority_param(parameter_values, ("onTimeMaxS", "on_time_max_s"), 210.0)
        hold_min = self._station_priority_param(parameter_values, ("holdMinExecuteS", "hold_min_execute_s"), 5.0)
        hold_max = self._station_priority_param(parameter_values, ("holdMaxExtraTotalS", "hold_max_extra_total_s"), 60.0)
        early_speed_min_kph = self._station_priority_param(parameter_values, ("earlySpeedMinKph", "early_speed_min_kph"), 15.0)
        early_speed_max_kph = self._station_priority_param(parameter_values, ("earlySpeedMaxKph", "early_speed_max_kph"), 25.0)
        late_speed_min_kph = self._station_priority_param(parameter_values, ("lateSpeedMinKph", "late_speed_min_kph"), 30.0)
        late_speed_max_kph = self._station_priority_param(parameter_values, ("lateSpeedMaxKph", "late_speed_max_kph"), 40.0)
        if status == "early":
            if action_type == "early_low_speed_guidance":
                speed_kph = float(speed_mps) * 3.6 if speed_mps is not None else early_speed_max_kph
                target_speed_kph = round(max(early_speed_min_kph, min(early_speed_max_kph, speed_kph)), 1)
                return {
                    "label": "低速引导",
                    "summary": "低速引导 %.1fkm/h" % target_speed_kph,
                    "policy": "算法策略判断：早到公交采用低速引导拉开时距；是否下发以控制指令栏为准。",
                    "items": [{"label": "低速引导", "value": "%.1fkm/h" % target_speed_kph, "tone": "warn"}],
                    "instruction": "算法建议车辆以 %.1fkm/h 低速引导。" % target_speed_kph,
                    "reason": "原算法选择 early_low_speed_guidance",
                    "targetSpeedMps": round(target_speed_kph / 3.6, 2),
                    "targetSpeedKph": target_speed_kph,
                }
            deficit = max(0.0, on_time_min - float(headway or on_time_min))
            hold_seconds = int(max(hold_min, min(hold_max, round(deficit or 20))))
            return {
                "label": "驻站等待",
                "summary": "驻站等待 %ss" % hold_seconds,
                "policy": "算法策略判断：早到公交采用驻站等待拉开时距；是否下发以控制指令栏为准。",
                "items": [{"label": "驻站等待", "value": "%ss" % hold_seconds, "tone": "warn"}],
                "instruction": "向车载 OBU 下发驻站等待 %ss，待时距恢复到 %.0f-%.0fs 后放行。" % (hold_seconds, on_time_min, on_time_max),
                "reason": "预测时距低于 %.0fs 下限" % on_time_min,
                "holdSeconds": hold_seconds,
            }
        if status == "late":
            speed_kph = float(speed_mps) * 3.6 if speed_mps is not None else late_speed_max_kph
            target_speed_kph = round(max(late_speed_min_kph, min(late_speed_max_kph, speed_kph)), 1)
            target_speed_mps = target_speed_kph / 3.6
            signal_enabled = action_type in {"signal_request_plus_speed_guidance", "signal_request_only"}
            speed_enabled = action_type in {"signal_request_plus_speed_guidance", "late_speed_guidance_only"}
            label = "绿延+速度引导" if signal_enabled and speed_enabled else "绿延" if signal_enabled else "速度引导"
            items = []
            if signal_enabled:
                items.append({"label": "绿灯延长", "value": "+%ss" % requested_seconds, "tone": "good"})
            if speed_enabled:
                items.append({"label": "速度引导", "value": "%.1fkm/h" % target_speed_kph, "tone": "good"})
            return {
                "label": label,
                "summary": " + ".join("%s %s" % (item["label"], item["value"]) for item in items),
                "policy": "算法策略判断：晚到公交优先采用绿延和速度引导，当前策略为%s；是否下发以控制指令栏为准。" % label,
                "items": items,
                "instruction": "算法当前选择%s。" % label,
                "reason": "预测时距超过 %.0fs 上限" % on_time_max,
                "targetSpeedMps": round(target_speed_mps, 2) if speed_enabled else None,
                "targetSpeedKph": target_speed_kph if speed_enabled else None,
            }
        return {
            "label": "不控制",
            "summary": "仅监测",
            "policy": "算法策略判断：准点公交保持监测，不下发控制指令。",
            "items": [{"label": "不控制", "value": "monitor", "tone": "normal"}],
            "instruction": "车辆处于准点区间，系统只记录状态，不发送控制指令。",
            "reason": "预测时距位于 %.0f-%.0fs 准点区间" % (on_time_min, on_time_max),
        }

    def _station_priority_classification_groups(self, control_cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        manifest = self.algorithm_catalog.get("station-priority-control") or {}
        declared = manifest.get("decisionStrategies") if isinstance(manifest.get("decisionStrategies"), list) else []
        specs = [
            (
                str(item.get("classification") or ""),
                str(item.get("label") or item.get("classification") or ""),
                str(item.get("summary") or ""),
                str(item.get("tone") or "normal"),
                item.get("actions") if isinstance(item.get("actions"), list) else [],
            )
            for item in declared
            if isinstance(item, dict) and item.get("classification")
        ] or [
            ("on_time", "准点公交", "保持监测，不下发控制指令", "normal", []),
            ("early", "早到公交", "驻站等待 / 低速引导", "warn", []),
            ("late", "晚到公交", "优先绿延 + 速度引导", "good", []),
        ]
        groups = []
        for key, label, policy, tone, actions in specs:
            rows = [dict(item) for item in control_cases if item.get("status") == key]
            groups.append(
                {
                    "key": key,
                    "label": label,
                    "policy": policy,
                    "tone": tone,
                    "isStrategyOnly": True,
                    "actions": actions,
                    "count": len(rows),
                    "rows": rows[:6],
                }
            )
        return groups

    def _optional_float(self, value: Any) -> Optional[float]:
        if value in (None, ""):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _float_or_default(self, value: Any, default: float) -> float:
        parsed = self._optional_float(value)
        return default if parsed is None else parsed

    def _station_priority_parameter_values(self, task: Dict[str, Any], binding: Dict[str, Any]) -> Dict[str, Any]:
        binding_values = (task.get("binding") or {}).get("parameterValues")
        runtime_values = binding.get("parameterValues")
        parameter_values = {}
        if isinstance(runtime_values, dict):
            parameter_values.update(runtime_values)
        if isinstance(binding_values, dict):
            parameter_values.update(binding_values)
        direct_values = task.get("parameterValues")
        if isinstance(direct_values, dict):
            parameter_values.update(direct_values)
        return parameter_values

    def _runtime_control_parameter_values(
        self,
        task: Dict[str, Any],
        binding: Dict[str, Any],
        runtime: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        values = self._station_priority_parameter_values(task, binding)
        overrides = (runtime or {}).get("experimentParameterValues")
        if isinstance(overrides, dict):
            values.update(overrides)
        return values

    def _station_priority_param(self, values: Dict[str, Any], keys: Tuple[str, ...], default: float) -> float:
        for key in keys:
            value = values.get(key)
            try:
                parsed = float(value)
            except (TypeError, ValueError):
                continue
            if parsed >= 0:
                return parsed
        return default

    def _station_priority_requested_seconds(
        self,
        task: Dict[str, Any],
        binding: Dict[str, Any],
        parameter_values: Optional[Dict[str, Any]] = None,
    ) -> int:
        if parameter_values is None:
            parameter_values = self._station_priority_parameter_values(task, binding)
        for key in ("requestedSeconds", "greenExtensionSeconds", "extensionSeconds", "extendSeconds"):
            value = parameter_values.get(key)
            try:
                seconds = int(float(value))
            except (TypeError, ValueError):
                continue
            if seconds > 0:
                return seconds
        return int(LIVE_SIGNAL_REPLAY["run"].get("requestedSeconds") or 8)

    def _fallback_station_priority_events(self, context: Dict[str, Any]) -> List[Dict[str, Any]]:
        vehicles = [dict(item) for item in context.get("vehicles") or [] if isinstance(item, dict)]
        bus_ids = [
            str(item.get("id") or item.get("vehicleId") or "")
            for item in vehicles
            if str(item.get("id") or item.get("vehicleId") or "").strip()
        ][:3]
        if not bus_ids:
            bus_ids = ["v3_target_bus_07", "v3_target_bus_09"]
        sim_time = float(context.get("simTimeS") or 0)
        stations = [
            ("J9下游虚拟站", "v3_bs_j9_downstream_virtual"),
            ("上游虚拟站", "v3_bs_8_5_j9_upstream_virtual"),
        ]
        events = []
        for index, bus_id in enumerate(bus_ids):
            station_name, station_id = stations[index % len(stations)]
            events.append(
                {
                    "id": "%s-%s-control-fallback" % (bus_id, station_id),
                    "type": "virtual-station-enter",
                    "eventKind": "enter",
                    "fieldLabel": "进入虚拟站时刻",
                    "label": "%s 进入%s" % (bus_id, station_name),
                    "busId": bus_id,
                    "stationId": station_id,
                    "stationName": station_name,
                    "simTimeS": round(sim_time + index * 18.0, 1),
                    "source": context.get("label") or "station-priority-control",
                    "sourceEvent": "fallback-control-trigger",
                    "estimated": True,
                }
            )
        return events

    def _worst_lane_state(self, states: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not states:
            return {"laneId": "J9_in_1", "queueVehicleCount": 4, "queueLengthM": 31.2, "averageSpeedKph": 12.0}
        return max(
            states,
            key=lambda item: (
                int(item.get("queueVehicleCount") or 0),
                float(item.get("queueLengthM") or 0),
            ),
        )

    def _station_priority_effect_rows(
        self,
        commands: List[Dict[str, Any]],
        events: List[Dict[str, Any]],
        states: List[Dict[str, Any]],
        control_cases: Optional[List[Dict[str, Any]]] = None,
        event_timeline: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        worst_state = self._worst_lane_state(states)
        base_queue = int(worst_state.get("queueVehicleCount") or 4)
        base_speed = float(worst_state.get("averageSpeedKph") or 12.0)
        case_by_id = {str(item.get("caseId") or ""): item for item in (control_cases or []) if isinstance(item, dict)}
        downstream_events = event_timeline or events
        rows: List[Dict[str, Any]] = []
        for index, command in enumerate(commands, start=1):
            bus_id = str(command.get("busId") or "")
            station_name = str(command.get("stationName") or "")
            case = case_by_id.get(str(command.get("caseId") or "")) or {}
            classification = str(command.get("classification") or case.get("status") or "")
            enter_time = self._event_time_for_bus(events, bus_id, station_name, "enter")
            leave_time = self._event_time_for_bus(events, bus_id, station_name, "leave", after=enter_time)
            trigger_time = float(command.get("triggerSimTimeS") or 0)
            actual_downstream_arrival = self._downstream_arrival_time_for_bus(downstream_events, bus_id, after=trigger_time - 0.5)
            if actual_downstream_arrival is None:
                continue
            effective_enter_time = float(enter_time if enter_time is not None else trigger_time)
            fallback_duration = int(command.get("holdSeconds") or 0) if classification == "early" else 35
            effective_leave_time = float(leave_time if leave_time is not None else effective_enter_time + max(fallback_duration, 20))
            requested_seconds = int(command.get("requestedSeconds") or 0)
            before_delay = max(10, base_queue * 4 + 14 + index * 2)
            control_strength = requested_seconds or int(command.get("holdSeconds") or 0) or 8
            after_delay = max(3, before_delay - control_strength - max(2, base_queue // 2))
            saved_seconds = max(0, before_delay - after_delay)
            queue_before = max(0, base_queue + index - 1)
            queue_after = max(0, queue_before - max(1, requested_seconds // 8))
            expected_headway = case.get("expectedHeadwayText") or "待评估"
            baseline_headway = case.get("headwayText") or "无预测"
            expected_downstream_arrival = self._expected_downstream_arrival_time(
                command,
                case,
                actual_downstream_arrival,
                saved_seconds,
            )
            optimization_seconds = abs(float(expected_downstream_arrival) - float(actual_downstream_arrival))
            effective = bool(case.get("recovered")) or optimization_seconds > 0.5
            optimization_time = self._station_priority_optimization_time_text(classification, optimization_seconds)
            if classification == "early":
                queue_after = queue_before
                speed_after = "0.0km/h 驻站"
                result_text = "有效" if effective else "未恢复"
                evidence = "车辆已到达J9下游虚拟站，驻站等待%s，预计到达%s，实际到达%s，优化%s。" % (
                    "%ss" % int(command.get("holdSeconds") or 0),
                    self._sim_time_text(expected_downstream_arrival),
                    self._sim_time_text(actual_downstream_arrival),
                    optimization_time,
                )
            elif classification == "late":
                speed_after = "%.1fkm/h 引导" % float(command.get("targetSpeedKph") or max(base_speed + requested_seconds * 0.55, base_speed))
                result_text = "有效" if effective else "未恢复"
                evidence = "车辆已到达J9下游虚拟站，绿延%s并速度引导至%s，预计到达%s，实际到达%s，优化%s。" % (
                    "+%ss" % requested_seconds,
                    speed_after,
                    self._sim_time_text(expected_downstream_arrival),
                    self._sim_time_text(actual_downstream_arrival),
                    optimization_time,
                )
            else:
                speed_after = "%.1fkm/h" % base_speed
                result_text = "仅监测"
                evidence = "车辆已到达J9下游虚拟站，准点车辆未下发控制指令。"
            rows.append(
                {
                    "commandId": command.get("commandId") or "",
                    "caseId": command.get("caseId") or "",
                    "busId": bus_id,
                    "stationName": station_name,
                    "downstreamStationName": "J9下游虚拟站",
                    "classification": classification,
                    "classificationLabel": command.get("classificationLabel") or case.get("statusLabel") or "",
                    "commandSummary": command.get("command") or "",
                    "expectedDownstreamArrivalSimTimeS": round(expected_downstream_arrival, 1),
                    "actualDownstreamArrivalSimTimeS": round(actual_downstream_arrival, 1),
                    "expectedDownstreamArrivalTime": self._sim_time_text(expected_downstream_arrival),
                    "actualDownstreamArrivalTime": self._sim_time_text(actual_downstream_arrival),
                    "optimizationSeconds": round(optimization_seconds, 1),
                    "optimizationTime": optimization_time,
                    "enterSimTimeS": round(effective_enter_time, 1),
                    "leaveSimTimeS": round(effective_leave_time, 1),
                    "enterTime": "仿真 %.1fs" % enter_time if enter_time is not None else command.get("triggerTime"),
                    "leaveTime": "仿真 %.1fs" % leave_time if leave_time is not None else "回放预测 %.1fs" % effective_leave_time,
                    "queueBefore": "%s辆" % queue_before,
                    "queueAfter": "%s辆" % queue_after,
                    "speedBefore": "%.1fkm/h" % base_speed,
                    "speedAfter": speed_after,
                    "delayBefore": "%ss" % before_delay,
                    "delayAfter": "%ss" % after_delay,
                    "savedSeconds": "%ss" % saved_seconds,
                    "effective": effective,
                    "result": result_text,
                    "evidence": evidence,
                }
            )
        return rows

    def _station_priority_visible_command_rows(
        self,
        commands: List[Dict[str, Any]],
        current_sim_time: float,
        visible_control_cases: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        allowed_case_ids = {
            str(item.get("caseId") or "")
            for item in (visible_control_cases or [])
            if isinstance(item, dict) and item.get("caseId")
        }
        allowed_bus_ids = {
            str(item.get("busId") or "")
            for item in (visible_control_cases or [])
            if isinstance(item, dict) and item.get("busId")
        }
        return [
            dict(row)
            for row in commands
            if self._station_priority_row_time(row, "triggerSimTimeS", "triggerTime") <= current_sim_time + 0.5
            and (
                visible_control_cases is None
                or str(row.get("caseId") or "") in allowed_case_ids
                or str(row.get("busId") or "") in allowed_bus_ids
            )
        ]

    def _station_priority_visible_effect_rows(
        self,
        effects: List[Dict[str, Any]],
        visible_commands: List[Dict[str, Any]],
        current_sim_time: float,
    ) -> List[Dict[str, Any]]:
        _ = visible_commands
        rows: List[Dict[str, Any]] = []
        for row in effects:
            effect_time = self._station_priority_row_time(row, "actualDownstreamArrivalSimTimeS", "actualDownstreamArrivalTime")
            if effect_time <= current_sim_time + 0.5:
                rows.append(dict(row))
        return rows

    def _station_priority_visible_classification_rows(
        self,
        control_cases: List[Dict[str, Any]],
        context: Dict[str, Any],
        current_sim_time: float,
    ) -> List[Dict[str, Any]]:
        upstream_arrived_bus_ids = self._station_priority_upstream_arrived_bus_ids(context, current_sim_time)
        rows: List[Dict[str, Any]] = []
        for case in control_cases:
            bus_id = str(case.get("busId") or "")
            trigger_time = self._station_priority_row_time(case, "triggerSimTimeS", "triggerTime")
            if bus_id in upstream_arrived_bus_ids and trigger_time <= current_sim_time + 0.5:
                rows.append(dict(case))
        return sorted(rows, key=lambda row: self._station_priority_row_time(row, "triggerSimTimeS", "triggerTime"))[:6]

    def _station_priority_upstream_arrived_bus_ids(self, context: Dict[str, Any], current_sim_time: float) -> set:
        ids = set()
        for event in context.get("events") or []:
            if not isinstance(event, dict):
                continue
            if str(event.get("eventKind") or "") != "enter":
                continue
            if not self._station_priority_is_upstream_station_event(event):
                continue
            event_time = self._station_priority_row_time(event, "simTimeS", "triggerTime")
            if event_time > current_sim_time + 0.5:
                continue
            bus_id = str(event.get("busId") or "").strip()
            if bus_id:
                ids.add(bus_id)
        return ids

    def _station_priority_is_upstream_station_event(self, event: Dict[str, Any]) -> bool:
        text = " ".join(
            str(event.get(key) or "")
            for key in ("stationName", "stationId", "type", "sourceEvent", "label", "fieldLabel")
        ).lower()
        return "上游" in text or "upstream" in text or "j9_upstream" in text

    def _station_priority_context_vehicle_ids(self, context: Dict[str, Any]) -> set:
        ids = set()
        for vehicle in context.get("vehicles") or []:
            if not isinstance(vehicle, dict):
                continue
            for key in ("id", "vehicleId", "busId"):
                value = str(vehicle.get(key) or "").strip()
                if value:
                    ids.add(value)
        return ids

    def _station_priority_current_event_bus_ids(self, context: Dict[str, Any], current_sim_time: float) -> set:
        ids = set()
        for event in context.get("events") or []:
            if not isinstance(event, dict):
                continue
            event_time = self._station_priority_row_time(event, "simTimeS", "triggerTime")
            if abs(event_time - current_sim_time) > 90.0:
                continue
            bus_id = str(event.get("busId") or "").strip()
            if bus_id:
                ids.add(bus_id)
        return ids

    def _station_priority_row_time(self, row: Dict[str, Any], numeric_key: str, text_key: str) -> float:
        value = row.get(numeric_key)
        try:
            return float(value)
        except (TypeError, ValueError):
            pass
        text = str(row.get(text_key) or "")
        values = "".join(ch if ch.isdigit() or ch == "." else " " for ch in text).split()
        try:
            return float(values[0]) if values else 0.0
        except (TypeError, ValueError):
            return 0.0

    def _sim_time_text(self, value: Any) -> str:
        parsed = self._optional_float(value)
        return "仿真 %.1fs" % parsed if parsed is not None else "-"

    def _station_priority_optimization_time_text(self, classification: str, seconds: float) -> str:
        label = "延后" if classification == "early" else "提前"
        if seconds <= 0.05:
            return "0.0s"
        return "%s %.1fs" % (label, seconds)

    def _downstream_arrival_time_for_bus(
        self,
        events: List[Dict[str, Any]],
        bus_id: str,
        after: Optional[float] = None,
    ) -> Optional[float]:
        candidates = []
        for event in events:
            if str(event.get("busId") or "") != bus_id:
                continue
            if str(event.get("eventKind") or "") != "enter":
                continue
            if not self._station_priority_is_downstream_station_event(event):
                continue
            event_time = self._station_priority_row_time(event, "simTimeS", "triggerTime")
            if after is not None and event_time < after:
                continue
            candidates.append(event_time)
        return min(candidates) if candidates else None

    def _station_priority_is_downstream_station_event(self, event: Dict[str, Any]) -> bool:
        text = " ".join(
            str(event.get(key) or "")
            for key in ("stationName", "stationId", "type", "sourceEvent", "label", "fieldLabel")
        ).lower()
        return "下游" in text or "downstream" in text or "j9_downstream" in text

    def _expected_downstream_arrival_time(
        self,
        command: Dict[str, Any],
        case: Dict[str, Any],
        actual_arrival: float,
        fallback_seconds: float,
    ) -> float:
        bus_id = str(command.get("busId") or "")
        trigger_time = self._station_priority_row_time(command, "triggerSimTimeS", "triggerTime")
        classification = str(command.get("classification") or case.get("status") or "")
        eta = self._eta_downstream_arrival_time(bus_id, trigger_time)
        if eta is not None:
            delta = actual_arrival - eta if classification == "early" else eta - actual_arrival
            if delta > 0.05:
                return float(eta)
        effect_seconds = max(
            float(fallback_seconds or 0),
            float(command.get("requestedSeconds") or 0),
            float(command.get("holdSeconds") or 0),
        )
        if classification == "early":
            return max(0.0, float(actual_arrival) - effect_seconds)
        return float(actual_arrival) + effect_seconds

    def _eta_downstream_arrival_time(self, bus_id: str, trigger_time: float) -> Optional[float]:
        reference = self._station_priority_reference_data()
        eta_by_bus = reference.get("etaByBus") if isinstance(reference.get("etaByBus"), dict) else {}
        rows = eta_by_bus.get(bus_id) if isinstance(eta_by_bus, dict) else None
        if not rows:
            return None
        best = min(
            rows,
            key=lambda item: abs(float(item.get("simTimeS") or 0) - float(trigger_time or 0)),
        )
        return self._optional_float(best.get("etaDownstreamArrivalS"))

    def _event_time_for_bus(
        self,
        events: List[Dict[str, Any]],
        bus_id: str,
        station_name: str,
        kind: str,
        after: Optional[float] = None,
    ) -> Optional[float]:
        candidates = [
            float(item.get("simTimeS") or 0)
            for item in events
            if str(item.get("busId") or "") == bus_id
            and str(item.get("stationName") or "") == station_name
            and str(item.get("eventKind") or "") == kind
            and (after is None or float(item.get("simTimeS") or 0) >= after)
        ]
        return min(candidates) if candidates else None

    def _station_command_record(
        self,
        row: Dict[str, Any],
        task: Dict[str, Any],
        binding: Dict[str, Any],
        created_at: int,
    ) -> Dict[str, Any]:
        target = binding.get("controlTarget") if isinstance(binding.get("controlTarget"), dict) else {}
        device_id = str(target.get("deviceId") or target.get("targetId") or "sumo-traci")
        target_phase = int(row.get("targetPhase")) if row.get("targetPhase") is not None else 0
        return {
            "commandId": row.get("commandId") or "",
            "deviceId": device_id,
            "type": "green-extension",
            "targetPhase": target_phase,
            "requestedSeconds": int(row.get("requestedSeconds") or 0),
            "status": row.get("status") or "accepted_pending",
            "ack": {
                "state": row.get("status") or "accepted_pending",
                "duration": 0,
                "message": row.get("instruction") or "进出站保障控制指令已生成。",
                "receivedAt": created_at,
                "taskId": task.get("id"),
                "sceneId": task.get("sceneId"),
                "tlLogicId": row.get("tlLogicId") or "J9",
                "intent": "进出站保障控制",
                "mode": "bus-priority",
            },
            "signal": binding.get("signal") or signal_status(),
            "audit": [
                {
                    "time": created_at,
                    "actor": "station-priority-control",
                    "action": "green-extension",
                    "detail": row.get("reason") or row.get("instruction") or "",
                }
            ],
        }

    def _execute_station_priority_visible_commands(
        self,
        rows: List[Dict[str, Any]],
        task: Dict[str, Any],
        binding: Dict[str, Any],
        control_run_id: str,
        created_at: int,
    ) -> List[Dict[str, Any]]:
        executed: List[Dict[str, Any]] = []
        run_suffix = safe_id(control_run_id or "control-run")
        for row in rows:
            if not bool(row.get("signalRequest")):
                continue
            record = self._station_command_record(row, task, binding, created_at)
            record["commandId"] = "%s-%s" % (record.get("commandId") or "station-priority", run_suffix)
            existing = self.get_control_command(str(record["commandId"]))
            if existing:
                executed.append(existing)
                continue
            executed.append(self.execute_control_command(self.create_control_command(record)))
        return executed

    def _station_priority_control_frame(
        self,
        task: Dict[str, Any],
        binding: Dict[str, Any],
        context: Dict[str, Any],
        commands: List[Dict[str, Any]],
        effects: List[Dict[str, Any]],
        simulation_frame: Optional[Dict[str, Any]] = None,
        all_commands: Optional[List[Dict[str, Any]]] = None,
        all_effects: Optional[List[Dict[str, Any]]] = None,
        control_cases: Optional[List[Dict[str, Any]]] = None,
        classification_groups: Optional[List[Dict[str, Any]]] = None,
        all_control_cases: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        frame = dict(binding.get("signal") or signal_status())
        simulation_frame = simulation_frame if isinstance(simulation_frame, dict) else {}
        simulation_summary = simulation_frame.get("summary") if isinstance(simulation_frame.get("summary"), dict) else {}
        total_commands = all_commands if isinstance(all_commands, list) else commands
        total_effects = all_effects if isinstance(all_effects, list) else effects
        total_control_cases = all_control_cases if isinstance(all_control_cases, list) else control_cases
        frame["summary"] = {
            "source": "station-priority-control",
            "message": "进出站保障控制当前仿真时刻已加载%s类车辆、%s/%s条指令、%s/%s条效果记录。"
            % (len(control_cases or []), len(commands), len(total_commands), len(effects), len(total_effects)),
            "controlCommandId": commands[0].get("commandId") if commands else "",
            "stationControl": {
                "taskId": task.get("id"),
                "sceneId": task.get("sceneId"),
                "simTimeS": context.get("simTimeS"),
                "currentSimTimeS": context.get("simTimeS"),
                "controlRunId": context.get("controlRunId"),
                "perceptionRunId": context.get("perceptionRunId"),
                "signalSupplyState": self._station_signal_supply_state(context),
                "playbackTimeCompensationS": context.get("playbackTimeCompensationS"),
                "playbackStepS": context.get("playbackStepS"),
                "playbackSpeed": context.get("playbackSpeed"),
                "source": context.get("source") or "",
                "sourceLabel": context.get("label") or "SUMO output",
                "media": simulation_frame.get("media") if isinstance(simulation_frame.get("media"), dict) else {},
                "simulationSummary": simulation_summary,
                "inputEvents": context.get("events") or [],
                "inputStates": context.get("states") or [],
                "inputSignals": context.get("signals") or [],
                "vehicles": context.get("vehicles") or [],
                "classifications": control_cases or [],
                "classificationGroups": classification_groups or [],
                "allClassifications": total_control_cases or [],
                "commands": commands,
                "effects": effects,
                "allCommands": total_commands,
                "allEffects": total_effects,
                "currentClassificationCount": len(control_cases or []),
                "totalClassificationCount": len(total_control_cases or []),
                "currentCommandCount": len(commands),
                "currentEffectCount": len(effects),
                "totalCommandCount": len(total_commands),
                "totalEffectCount": len(total_effects),
            },
        }
        return frame

    def _record_station_priority_control_result(
        self,
        task: Dict[str, Any],
        commands: List[Dict[str, Any]],
        effects: List[Dict[str, Any]],
        command: Dict[str, Any],
    ) -> Dict[str, Any]:
        return self.upsert_result_record(
            {
                "resultId": self._result_record_id("control", task.get("id"), "station-priority-control"),
                "kind": "control",
                "sceneId": task.get("sceneId"),
                "taskId": task.get("id"),
                "jobId": "",
                "status": command.get("status") or ("ready" if commands else "empty"),
                "summary": "进出站保障控制生成%s条指令、%s条效果记录。" % (len(commands), len(effects)),
                "artifactUrl": "",
                "artifactPath": "",
                "metadata": {
                    "commandId": command.get("commandId") or "",
                    "commands": commands,
                    "effects": effects,
                },
            }
        )

    def _station_signal_supply_state(self, context: Dict[str, Any]) -> str:
        signals = context.get("signals") if isinstance(context.get("signals"), list) else []
        if not signals:
            return ""
        signal = signals[0] if isinstance(signals[0], dict) else {}
        return str(signal.get("signal_supply_state") or signal.get("signalSupplyState") or "")

    def _record_station_control_logs(
        self,
        run_id: str,
        task: Dict[str, Any],
        commands: List[Dict[str, Any]],
        effects: List[Dict[str, Any]],
        control_cases: List[Dict[str, Any]],
        current_sim_time: float,
    ) -> None:
        rows: List[Tuple[str, Dict[str, Any]]] = []
        rows.extend(("classification", row) for row in control_cases)
        rows.extend(("command", row) for row in commands)
        rows.extend(("effect", row) for row in effects)
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for kind, row in rows:
            payload = dict(row)
            sim_time = self._station_priority_row_time(payload, "triggerSimTimeS", "triggerTime")
            if kind == "effect":
                sim_time = self._station_priority_row_time(payload, "actualDownstreamArrivalSimTimeS", "actualDownstreamArrivalTime")
            payload["sim_time_s"] = sim_time if sim_time > 0 else current_sim_time
            grouped.setdefault(kind, []).append(payload)
        self.control_runtime_logs.write(
            run_id,
            int(task.get("id") or 0),
            int(task.get("sceneId")) if task.get("sceneId") not in (None, "") else None,
            grouped,
        )

    def _run_computer_job_for_control_task(self, task: Dict[str, Any], binding: Dict[str, Any]) -> Dict[str, Any]:
        try:
            job = self.create_computer_job(
                {
                    "algorithmKey": task.get("algoKey") or "",
                    "params": {
                        "taskId": task.get("id"),
                        "sceneId": task.get("sceneId"),
                        "source": "controller-runtime",
                        "binding": {
                            "controlTarget": binding.get("controlTarget"),
                            "devices": [
                                {
                                    "id": device.get("id"),
                                    "name": device.get("name"),
                                    "endpoint": device.get("endpoint"),
                                }
                                for device in binding.get("devices") or []
                            ],
                        },
                    },
                }
            )
            return self.run_computer_job(str(job.get("jobId") or ""))
        except ValueError as exc:
            now = now_ms()
            return {
                "jobId": "",
                "algorithmKey": task.get("algoKey") or "",
                "status": "failed",
                "message": str(exc),
                "result": {"ok": False, "summary": str(exc), "artifacts": []},
                "trace": [
                    {
                        "time": now,
                        "actor": "controller-runtime",
                        "action": "run-computer-job",
                        "detail": str(exc),
                    }
                ],
                "createdAt": now,
                "updatedAt": now,
            }

    def _create_control_command_for_control_task(
        self,
        task: Dict[str, Any],
        binding: Dict[str, Any],
        computer_job: Dict[str, Any],
    ) -> Dict[str, Any]:
        if computer_job.get("status") not in {"succeeded", "done"}:
            return {}
        target = binding.get("controlTarget") if isinstance(binding.get("controlTarget"), dict) else {}
        devices = binding.get("devices") if isinstance(binding.get("devices"), list) else []
        device_id = str(
            target.get("deviceId")
            or (devices[0].get("id") if devices else "")
            or (devices[0].get("endpoint") if devices else "")
            or "signal-controller"
        )
        result = computer_job.get("result") if isinstance(computer_job.get("result"), dict) else {}
        command_payload = self._control_command_payload(task, binding, result)
        now = now_ms()
        command = {
            "commandId": "%s-%s-%s" % (device_id, task.get("id") or "task", now),
            "deviceId": device_id,
            "type": command_payload["type"],
            "targetPhase": command_payload["targetPhase"],
            "requestedSeconds": command_payload["requestedSeconds"],
            "status": "accepted_pending",
            "ack": {
                "state": "accepted_pending",
                "duration": 0,
                "message": command_payload["message"],
                "receivedAt": now,
                "computerJobId": computer_job.get("jobId") or "",
                "taskId": task.get("id"),
                "sceneId": task.get("sceneId"),
                "intent": command_payload["intent"],
                "mode": command_payload["mode"],
            },
            "signal": binding.get("signal") or {},
            "audit": [
                {
                    "time": now,
                    "actor": "controller-runtime",
                    "action": command_payload["type"],
                    "detail": "taskId=%s jobId=%s targetPhase=%s requestedSeconds=%s summary=%s"
                    % (
                        task.get("id"),
                        computer_job.get("jobId") or "",
                        command_payload["targetPhase"],
                        command_payload["requestedSeconds"],
                        result.get("summary") or "",
                    ),
                }
            ],
        }
        created = self.execute_control_command(self.create_control_command(command))
        self._record_control_result(task, computer_job, created)
        return created

    def _control_command_payload(self, task: Dict[str, Any], binding: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
        signal = binding.get("signal") if isinstance(binding.get("signal"), dict) else {}
        result_command = result.get("command") if isinstance(result.get("command"), dict) else {}
        result_policy = result.get("policy") if isinstance(result.get("policy"), dict) else {}
        target_phase = int(
            result_command.get("targetPhase")
            or result_policy.get("targetPhase")
            or signal.get("current_phase")
            or 1
        )
        requested_seconds = int(
            result_command.get("requestedSeconds")
            or result_command.get("seconds")
            or result_policy.get("requestedSeconds")
            or 8
        )
        command_type = self._normalize_control_command_type(str(result_command.get("type") or result_policy.get("type") or "green-extension"))
        if command_type == "set-mode":
            target_phase = 0
            requested_seconds = 0
        return {
            "type": command_type,
            "targetPhase": target_phase,
            "requestedSeconds": requested_seconds,
            "mode": str(result_command.get("mode") or result_policy.get("mode") or "auto"),
            "intent": str(task.get("typeName") or "控制任务"),
            "message": "Computer job 已生成控制策略，等待信号机 ACK。",
        }

    def _normalize_control_command_type(self, value: str) -> str:
        normalized = value.strip().replace("_", "-")
        if normalized in {"set-mode", "mode", "control-mode"}:
            return "set-mode"
        return "green-extension"

    def _attach_control_command_to_frame(self, frame: Optional[Dict[str, Any]], command: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not frame or not command:
            return frame
        next_frame = dict(frame)
        summary = dict(next_frame.get("summary") or {})
        summary["controlCommandId"] = command.get("commandId") or ""
        summary["controlCommandType"] = command.get("type") or ""
        summary["controlCommandStatus"] = command.get("status") or ""
        summary["controlCommandTargetPhase"] = command.get("targetPhase")
        summary["controlCommandRequestedSeconds"] = command.get("requestedSeconds")
        ack = command.get("ack") if isinstance(command.get("ack"), dict) else {}
        summary["controlCommandMode"] = ack.get("mode") or ""
        summary["controlCommandMessage"] = ack.get("message") or ""
        next_frame["summary"] = summary
        return next_frame

    def _control_command_summary(self, command: Dict[str, Any]) -> Dict[str, Any]:
        ack = command.get("ack") if isinstance(command.get("ack"), dict) else {}
        return {
            "commandId": command.get("commandId") or "",
            "deviceId": command.get("deviceId") or "",
            "type": command.get("type") or "",
            "targetPhase": command.get("targetPhase"),
            "requestedSeconds": command.get("requestedSeconds"),
            "mode": ack.get("mode") or "",
            "status": command.get("status") or "",
            "message": ack.get("message") or "",
        }

    def _record_control_result(self, task: Dict[str, Any], computer_job: Dict[str, Any], command: Dict[str, Any]) -> Dict[str, Any]:
        if not command:
            return {}
        ack = command.get("ack") if isinstance(command.get("ack"), dict) else {}
        return self.upsert_result_record(
            {
                "resultId": self._result_record_id("control", task.get("id"), computer_job.get("jobId") or command.get("commandId")),
                "kind": "control",
                "sceneId": task.get("sceneId"),
                "taskId": task.get("id"),
                "jobId": computer_job.get("jobId") or "",
                "status": command.get("status") or ack.get("state") or "accepted_pending",
                "summary": ack.get("message") or "Controller 已生成控制命令并等待 ACK。",
                "artifactUrl": "",
                "artifactPath": "",
                "metadata": {
                    "commandId": command.get("commandId"),
                    "deviceId": command.get("deviceId"),
                    "type": command.get("type"),
                    "targetPhase": command.get("targetPhase"),
                    "requestedSeconds": command.get("requestedSeconds"),
                    "ack": ack,
                    "audit": command.get("audit") or [],
                },
            }
        )

    def complete_control_task(self, task_id: int) -> Dict[str, Any]:
        task = self.get_control_task(task_id)
        if not task:
            raise ValueError("控制任务不存在。")
        runtime = self.get_control_runtime(task_id)
        if not self._control_task_is_running(task, runtime):
            runtime.update(
                {
                    "status": str(task.get("status") or runtime.get("status") or "ready"),
                    "updatedAt": now_ms(),
                    "source": runtime.get("source") or "controller-runtime",
                    "error": "控制任务尚未运行，不能直接完成。",
                }
            )
            self._save_runtime(runtime)
            raise ValueError(runtime["error"])
        command = self._ack_control_command_for_completed_task(task, runtime)
        latest_frame = runtime.get("latestFrame") or signal_status()
        if command:
            latest_frame = self._attach_control_command_to_frame(latest_frame, command)
        self.update_control_task(task_id, {"status": "done"})
        runtime.update(
            {
                "status": "done",
                "updatedAt": now_ms(),
                "stoppedAt": now_ms(),
                "source": runtime.get("source") or "controller-runtime",
                "latestFrame": latest_frame,
                "error": "",
                "controlCommand": self._control_command_summary(command),
            }
        )
        self._save_runtime(runtime)
        return runtime

    def _ack_control_command_for_completed_task(self, task: Dict[str, Any], runtime: Dict[str, Any]) -> Dict[str, Any]:
        command_id = self._runtime_control_command_id(runtime)
        if not command_id:
            return {}
        if not self.get_control_command(command_id):
            return {}
        return self.update_control_command_ack(
            command_id,
            {
                "status": "done",
                "actor": "controller-runtime",
                "detail": "taskId=%s marked complete by Controller runtime" % (task.get("id") or runtime.get("taskId")),
                "ack": {
                    "state": "done",
                    "message": "控制任务已完成，Controller runtime 记录回执。",
                    "completedAt": now_ms(),
                    "taskId": task.get("id") or runtime.get("taskId"),
                },
            },
        )

    def _ack_control_command_for_stopped_task(self, task: Dict[str, Any], runtime: Dict[str, Any]) -> Dict[str, Any]:
        command_id = self._runtime_control_command_id(runtime)
        if not command_id:
            return {}
        if not self.get_control_command(command_id):
            return {}
        return self.update_control_command_ack(
            command_id,
            {
                "status": "cancelled",
                "actor": "controller-runtime",
                "detail": "taskId=%s stopped by Controller runtime" % (task.get("id") or runtime.get("taskId")),
                "ack": {
                    "state": "cancelled",
                    "message": "控制任务已停止，Controller runtime 记录取消回执。",
                    "stoppedAt": now_ms(),
                    "taskId": task.get("id") or runtime.get("taskId"),
                },
            },
        )

    def _runtime_control_command_id(self, runtime: Dict[str, Any]) -> str:
        summary = runtime.get("controlCommand") if isinstance(runtime.get("controlCommand"), dict) else {}
        command_id = str(summary.get("commandId") or "").strip()
        if command_id:
            return command_id
        latest_frame = runtime.get("latestFrame") if isinstance(runtime.get("latestFrame"), dict) else {}
        frame_summary = latest_frame.get("summary") if isinstance(latest_frame.get("summary"), dict) else {}
        return str(frame_summary.get("controlCommandId") or "").strip()

    def stop_control_task(self, task_id: int) -> Dict[str, Any]:
        with self._control_task_lock(task_id):
            task = self.get_control_task(task_id)
            if not task:
                raise ValueError("控制任务不存在。")
            runtime = self.get_control_runtime(task_id)
            if not self._control_task_is_running(task, runtime):
                runtime.update(
                    {
                        "status": str(task.get("status") or runtime.get("status") or "ready"),
                        "updatedAt": now_ms(),
                        "source": runtime.get("source") or "controller-runtime",
                        "error": "控制任务尚未运行，不能停止。",
                    }
                )
                self._save_runtime(runtime)
                raise ValueError(runtime["error"])
            self._stop_control_plugin(task, runtime)
            self._finalize_control_run(task, runtime, "stopped")
            command = self._ack_control_command_for_stopped_task(task, runtime)
            latest_frame = runtime.get("latestFrame") or signal_status()
            if command:
                latest_frame = self._attach_control_command_to_frame(latest_frame, command)
            self.update_control_task(task_id, {"status": "ready"})
            runtime.update(
                {
                    "status": "ready",
                    "updatedAt": now_ms(),
                    "stoppedAt": now_ms(),
                    "source": runtime.get("source") or "controller-runtime",
                    "latestFrame": latest_frame,
                    "error": "",
                    "controlCommand": self._control_command_summary(command),
                }
            )
            self._save_runtime(runtime)
            return runtime

    def _control_task_is_running(self, task: Dict[str, Any], runtime: Dict[str, Any]) -> bool:
        return str(task.get("status") or "") == "running" and str(runtime.get("status") or "") == "running"

    def get_runtime(self, task_id: int) -> Dict[str, Any]:
        sensor_task = self.get_sensor_task(task_id)
        if sensor_task:
            scene = self.get_scene(int(sensor_task["sceneId"])) if sensor_task.get("sceneId") else None
            if not self._is_sumo_sensor_task(sensor_task, scene):
                snapshot = self.perception_engine.task_status(sensor_task)
                if snapshot.get("status") in {"running", "done", "error"} or snapshot.get("latestFrame"):
                    return {
                        "taskId": task_id,
                        "status": snapshot.get("status") or "ready",
                        "startedAt": int(float(snapshot.get("startedAt") or 0) * 1000) if snapshot.get("startedAt") else None,
                        "updatedAt": now_ms(),
                        "stoppedAt": int(float(snapshot.get("stoppedAt") or 0) * 1000) if snapshot.get("stoppedAt") else None,
                        "cursor": int(snapshot.get("cursor") or -1),
                        "latestFrame": snapshot.get("latestFrame"),
                        "source": snapshot.get("source") or "perception-engine",
                        "error": str(snapshot.get("error") or ""),
                        "detectionSummary": snapshot.get("detectionSummary"),
                    }
        return self._load_runtime(task_id, task_id, str(task_id), "sensor")

    def get_control_runtime(self, task_id: int) -> Dict[str, Any]:
        """Read a control runtime without colliding with same-numbered sensor tasks."""
        return self._load_runtime(
            task_id,
            control_runtime_storage_id(task_id),
            control_runtime_key(task_id),
            "control",
        )

    def _load_runtime(
        self,
        public_task_id: int,
        storage_task_id: int,
        runtime_key: str,
        runtime_kind: str,
    ) -> Dict[str, Any]:
        cached_runtime = self.realtime_bus.latest_runtime(runtime_key)
        if cached_runtime:
            return cached_runtime
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM task_runtime WHERE task_id = ?", (storage_task_id,)).fetchone()
        if not row:
            return {
                "taskId": public_task_id,
                "runtimeKey": runtime_key,
                "runtimeKind": runtime_kind,
                "status": "ready",
                "startedAt": None,
                "updatedAt": None,
                "stoppedAt": None,
                "cursor": -1,
                "latestFrame": None,
                "source": "none",
                "error": "",
            }
        runtime_extra = json_loads(row["runtime_json"], {}) if "runtime_json" in row.keys() else {}
        runtime = {
            **(runtime_extra if isinstance(runtime_extra, dict) else {}),
            "taskId": public_task_id,
            "runtimeKey": runtime_key,
            "runtimeKind": runtime_kind,
            "status": row["status"],
            "startedAt": row["started_at"],
            "updatedAt": row["updated_at"],
            "stoppedAt": row["stopped_at"],
            "cursor": row["cursor"],
            "latestFrame": json_loads(row["latest_frame_json"], None),
            "source": row["source"],
            "error": row["error"] or "",
        }
        latest_frame = runtime.get("latestFrame") if isinstance(runtime.get("latestFrame"), dict) else {}
        summary = latest_frame.get("summary") if isinstance(latest_frame.get("summary"), dict) else {}
        for control_key in ("stationControl", "sectionControl"):
            control_summary = summary.get(control_key) if isinstance(summary.get(control_key), dict) else {}
            if not control_summary:
                continue
            for source_key, target_key in (
                ("controlRunId", "controlRunId"),
                ("perceptionRunId", "perceptionRunId"),
                ("currentSimTimeS", "currentSimTimeS"),
                ("simTimeS", "currentSimTimeS"),
                ("signalSupplyState", "signalSupplyState"),
            ):
                if control_summary.get(source_key) not in (None, "") and runtime.get(target_key) in (None, ""):
                    runtime[target_key] = control_summary.get(source_key)
        frame_summary = summary if isinstance(summary, dict) else {}
        if frame_summary.get("simTimeS") is not None and runtime.get("simTimeS") in (None, ""):
            runtime["simTimeS"] = frame_summary.get("simTimeS")
        return runtime

    def create_control_command(self, command: Dict[str, Any]) -> Dict[str, Any]:
        now = now_ms()
        command = {**command, "createdAt": command.get("createdAt") or now, "updatedAt": now}
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO control_commands(
                    command_id, device_id, type, target_phase, requested_seconds, status,
                    ack_json, signal_json, audit_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM control_commands WHERE command_id = ?), ?), ?)
                """,
                (
                    command["commandId"],
                    command.get("deviceId") or "",
                    command.get("type") or "command",
                    int(command.get("targetPhase") or 0),
                    int(command.get("requestedSeconds") or 0),
                    command.get("status") or "pending",
                    json_dumps(command.get("ack") or {}),
                    json_dumps(command.get("signal") or {}),
                    json_dumps(command.get("audit") or []),
                    command["commandId"],
                    command["createdAt"],
                    command["updatedAt"],
                ),
            )
        return self.get_control_command(command["commandId"]) or command

    def execute_control_command(self, command: Dict[str, Any]) -> Dict[str, Any]:
        command_type = str(command.get("type") or "")
        if command_type not in {"green-extension", "set-mode"}:
            return command
        controller = get_signal_controller()
        requested_ack = command.get("ack") if isinstance(command.get("ack"), dict) else {}
        signal_snapshot: Dict[str, Any] = {}
        try:
            if command_type == "set-mode":
                ack = controller.set_control_mode(str(command.get("deviceId") or ""), str(requested_ack.get("mode") or "auto"))
            else:
                scene_id = int(requested_ack.get("sceneId") or 0)
                signal_id = str(requested_ack.get("tlLogicId") or "").strip()
                if scene_id and signal_id:
                    ack = self.sumo_runtime.extend_green(
                        scene_id,
                        signal_id,
                        int(command.get("targetPhase") or 0),
                        int(command.get("requestedSeconds") or 0),
                    )
                    signal_snapshot = self.sumo_runtime.signal_status(scene_id, signal_id)
                else:
                    ack = controller.extend_green(
                        str(command.get("deviceId") or ""),
                        int(command.get("targetPhase") or 1),
                        int(command.get("requestedSeconds") or 0),
                    )
            status = str(ack.get("state") or "accepted_pending")
        except Exception as exc:
            ack = {
                "state": "failed",
                "duration": 0,
                "message": str(exc),
                "receivedAt": now_ms(),
                "deviceId": command.get("deviceId") or "",
                "targetPhase": command.get("targetPhase") or 0,
                "requestedSeconds": command.get("requestedSeconds") or 0,
            }
            status = "failed"
        audit = list(command.get("audit") or [])
        audit.append(
            {
                "time": now_ms(),
                "actor": str(ack.get("source") or "controller-device-layer"),
                "action": "device-ack",
                "detail": "%s type=%s targetPhase=%s requestedSeconds=%s mode=%s"
                % (
                    status,
                    command_type,
                    command.get("targetPhase") or 0,
                    command.get("requestedSeconds") or 0,
                    ack.get("mode") or "",
                ),
            }
        )
        next_command = {
            **command,
            "status": status,
            "ack": {**(command.get("ack") or {}), **ack},
            "signal": signal_snapshot or controller.get_status(),
            "audit": audit,
        }
        return self.create_control_command(next_command)

    def update_control_command_ack(self, command_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        command = self.get_control_command(command_id)
        if not command:
            raise ValueError("控制命令不存在。")
        body = payload if isinstance(payload, dict) else {}
        incoming_ack = body.get("ack") if isinstance(body.get("ack"), dict) else body
        current_ack = command.get("ack") if isinstance(command.get("ack"), dict) else {}
        ack = {**current_ack, **(incoming_ack if isinstance(incoming_ack, dict) else {})}
        status = str(body.get("status") or ack.get("state") or command.get("status") or "accepted_pending")
        signal = body.get("signal") if isinstance(body.get("signal"), dict) else command.get("signal") or {}
        actor = str(body.get("actor") or ack.get("actor") or "controller-device-adapter")
        detail = str(
            body.get("detail")
            or ack.get("message")
            or "state=%s duration=%s"
            % (
                ack.get("state") or status,
                ack.get("duration") if ack.get("duration") is not None else "-",
            )
        )
        audit = list(command.get("audit") or [])
        audit.append(
            {
                "time": now_ms(),
                "actor": actor,
                "action": "command-ack-update",
                "detail": detail,
            }
        )
        updated = self.create_control_command(
            {
                **command,
                "status": status,
                "ack": ack,
                "signal": signal,
                "audit": audit,
            }
        )
        task_id = ack.get("taskId") or (command.get("ack") or {}).get("taskId")
        task = self.get_control_task(int(task_id)) if str(task_id or "").isdigit() else None
        if task:
            job_id = str(ack.get("computerJobId") or (command.get("ack") or {}).get("computerJobId") or "")
            self.upsert_result_record(
                {
                    "resultId": self._result_record_id("control", task.get("id"), job_id or command_id),
                    "kind": "control",
                    "sceneId": task.get("sceneId"),
                    "taskId": task.get("id"),
                    "jobId": job_id,
                    "status": status,
                    "summary": ack.get("message") or detail,
                    "metadata": {
                        "commandId": command_id,
                        "deviceId": command.get("deviceId"),
                        "ack": ack,
                        "audit": audit,
                    },
                }
            )
        return updated

    def get_control_command(self, command_id: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM control_commands WHERE command_id = ?", (command_id,)).fetchone()
            return self._control_command_from_row(row) if row else None

    def list_control_commands(self, device_id: str = "", limit: int = 50) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(int(limit or 50), 200))
        with self.connect() as conn:
            if device_id:
                rows = conn.execute(
                    "SELECT * FROM control_commands WHERE device_id = ? ORDER BY created_at DESC LIMIT ?",
                    (device_id, safe_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM control_commands ORDER BY created_at DESC LIMIT ?",
                    (safe_limit,),
                ).fetchall()
            return [self._control_command_from_row(row) for row in rows]

    def sensor_results(self, task_id: int, since: Optional[int], limit: int = 1) -> Dict[str, Any]:
        task = self.get_sensor_task(task_id)
        if not task:
            raise ValueError("感知任务不存在。")
        scene = self.get_scene(int(task["sceneId"])) if task.get("sceneId") else None
        binding = resolve_sensor_task_runtime(task, scene, None)
        if self._is_sumo_sensor_task(task, scene):
            return self._sumo_sensor_results(task_id, task, binding)
        engine_payload = self.perception_engine.task_results(task, since, limit)
        runtime = {
            **self.get_runtime(task_id),
            **(engine_payload.get("task") if isinstance(engine_payload.get("task"), dict) else {}),
        }
        computer_job = self._computer_job_from_runtime(runtime)
        frames = engine_payload.get("frames") if isinstance(engine_payload.get("frames"), list) else []
        if not frames:
            runtime.update({"source": runtime.get("source") or "none", "error": "当前任务暂无感知结果。", "updatedAt": now_ms()})
            self._save_runtime(runtime)
            return {
                "task": runtime,
                "frames": [],
                "nextSince": engine_payload.get("nextSince", runtime.get("cursor", -1)),
                "empty": True,
                "view": build_sensor_result_view(task, runtime, None, binding, runtime.get("error") or ""),
            }
        selected = []
        for offset, source_frame in enumerate(frames):
            frame = dict(source_frame)
            frame["taskId"] = task_id
            frame["sceneId"] = task.get("sceneId")
            frame["index"] = int(engine_payload.get("nextSince") or 0) - len(frames) + offset + 1
            frame = self._attach_computer_job_to_frame(frame, computer_job)
            selected.append(frame)
        runtime.update(
            {
                "status": runtime.get("status") or task.get("status") or "ready",
                "cursor": engine_payload.get("nextSince", selected[-1].get("index", runtime.get("cursor", -1))),
                "latestFrame": selected[-1],
                "source": "computer-runtime" if computer_job else "perception-engine",
                "error": "",
                "updatedAt": now_ms(),
            }
        )
        self._save_runtime(runtime)
        if computer_job:
            result_url = "/results/scene_%s/task_%s/result.json" % (task.get("sceneId") or "default", task_id)
            self.upsert_result_record(
                {
                    "resultId": self._result_record_id("perception", task_id, computer_job.get("jobId")),
                    "kind": "perception",
                    "sceneId": task.get("sceneId"),
                    "taskId": task_id,
                    "jobId": computer_job.get("jobId") or "",
                    "status": runtime.get("status") or "done",
                    "summary": build_sensor_result_view(task, runtime, selected[-1], binding).get("summary") or "",
                    "artifactUrl": result_url,
                    "artifactPath": str(self.static_root / result_url.lstrip("/").replace("/", "\\")),
                    "metadata": {
                        "nextSince": runtime.get("cursor", -1),
                        "latestFrameIndex": selected[-1].get("index"),
                        "detectionSummary": runtime.get("detectionSummary"),
                    },
                }
            )
        return {
            "task": runtime,
            "frames": selected,
            "nextSince": runtime.get("cursor", -1),
            "empty": False,
            "view": build_sensor_result_view(task, runtime, selected[-1], binding),
        }

    def _sumo_sensor_results(self, task_id: int, task: Dict[str, Any], binding: Dict[str, Any]) -> Dict[str, Any]:
        runtime = self.get_runtime(task_id)
        status = str(task.get("status") or runtime.get("status") or "ready")
        if status not in {"running", "done"} and not runtime.get("startedAt"):
            runtime.update(
                {
                    "status": status,
                    "source": "sumo-perception",
                    "error": "感知任务尚未启动，暂无 SUMO 感知结果。",
                    "updatedAt": now_ms(),
                }
            )
            self._save_runtime(runtime)
            return {
                "task": runtime,
                "frames": [],
                "nextSince": runtime.get("cursor", -1),
                "empty": True,
                "view": build_sensor_result_view(task, runtime, None, binding, runtime.get("error") or ""),
            }
        scene_id = task.get("sceneId") or (task.get("binding") or {}).get("sceneId")
        scene = self.get_scene(int(scene_id)) if scene_id not in (None, "") else None
        stream = {}
        frame = None
        if scene and has_sumo_perception(scene):
            stream = self._active_sumo_perception_stream(int(scene.get("id") or 0))
            if str(task.get("status") or runtime.get("status") or "") == "running":
                stream = stream or self._ensure_sumo_perception_stream(scene, task_id)
                stream = self._refresh_sumo_perception_stream(scene, stream, task)
                runtime = self.get_runtime(task_id)
            frame = runtime.get("latestFrame") if isinstance(runtime.get("latestFrame"), dict) else None
            if not frame and stream:
                payload = build_sumo_perception_result(task, scene, binding, self.static_root, runtime)
                frame = payload.get("latestFrame") if isinstance(payload.get("latestFrame"), dict) else None
                if frame:
                    runtime.update(
                        {
                            "latestFrame": frame,
                            "detectionSummary": payload.get("detectionSummary"),
                            "totalFrames": payload.get("totalFrames"),
                            "perceptionRunId": stream.get("runId"),
                            "streamStatus": stream.get("status"),
                            "simTimeS": stream.get("simTimeS"),
                        }
                    )
        if not frame:
            frame = runtime.get("latestFrame") if isinstance(runtime.get("latestFrame"), dict) else None
        if not frame:
            runtime.update({"source": "sumo-perception", "error": "当前任务暂无 SUMO 感知结果。", "updatedAt": now_ms()})
            self._save_runtime(runtime)
            return {
                "task": runtime,
                "frames": [],
                "nextSince": runtime.get("cursor", -1),
                "empty": True,
                "view": build_sensor_result_view(task, runtime, None, binding, runtime.get("error") or ""),
            }
        selected = dict(frame)
        selected["taskId"] = task_id
        selected["sceneId"] = task.get("sceneId")
        selected_summary = selected.get("summary") if isinstance(selected.get("summary"), dict) else {}
        selected["index"] = int(selected_summary.get("simTimeS") or selected.get("index") or runtime.get("cursor") or 0)
        if str(task.get("algoKey") or "") == "sumo-event-perception":
            run_id = str(stream.get("runId") or runtime.get("perceptionRunId") or "")
            event_items = self._public_perceived_event_payloads(
                run_id,
                float(selected_summary.get("simTimeS") or runtime.get("simTimeS") or 0),
            ) if run_id else []
            selected["layers"] = [
                {"type": "events", "items": event_items}
                if str(layer.get("type") or "") == "events"
                else layer
                for layer in (selected.get("layers") or [])
                if isinstance(layer, dict)
            ]
        runtime.update(
            {
                "status": runtime.get("status") or task.get("status") or "done",
                "cursor": selected.get("index", 0),
                "latestFrame": selected,
                "source": "sumo-perception",
                "error": "",
                "updatedAt": now_ms(),
                "simTimeS": (selected.get("summary") or {}).get("simTimeS") if isinstance(selected.get("summary"), dict) else runtime.get("simTimeS"),
                "perceptionRunId": stream.get("runId") or runtime.get("perceptionRunId"),
                "streamStatus": stream.get("status") or runtime.get("streamStatus"),
            }
        )
        self._save_runtime(runtime)
        self.upsert_result_record(
            {
                "resultId": self._result_record_id("perception", task_id, "sumo-perception"),
                "kind": "perception",
                "sceneId": task.get("sceneId"),
                "taskId": task_id,
                "jobId": "sumo-perception",
                "status": runtime.get("status") or "done",
                "summary": build_sensor_result_view(task, runtime, selected, binding).get("summary") or "",
                "metadata": {
                    "source": "sumo-perception",
                    "nextSince": runtime.get("cursor", -1),
                    "latestFrameIndex": selected.get("index"),
                },
            }
        )
        return {
            "task": runtime,
            "frames": [selected],
            "nextSince": runtime.get("cursor", -1),
            "empty": False,
            "view": build_sensor_result_view(task, runtime, selected, binding),
        }

    def _computer_job_from_runtime(self, runtime: Dict[str, Any]) -> Dict[str, Any]:
        latest_frame = runtime.get("latestFrame") if isinstance(runtime.get("latestFrame"), dict) else {}
        summary = latest_frame.get("summary") if isinstance(latest_frame.get("summary"), dict) else {}
        job_id = str(summary.get("computerJobId") or "").strip()
        if job_id:
            job = self.get_computer_job(job_id)
            if job:
                return job
        return {}

    def imported_roadnet_assets(self) -> Dict[str, Any]:
        with self.connect() as conn:
            rows = conn.execute("SELECT roadnet_id, asset_json, upload_meta_json FROM roadnet_assets").fetchall()
        return {
            row["roadnet_id"]: self._normalize_roadnet_asset_urls(
                json_loads(row["asset_json"], {}),
                json_loads(row["upload_meta_json"], {}),
            )
            for row in rows
        }

    def get_roadnet_asset(self, roadnet_id: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT asset_json, upload_meta_json FROM roadnet_assets WHERE roadnet_id = ?",
                (roadnet_id,),
            ).fetchone()
        if row:
            return self._normalize_roadnet_asset_urls(
                json_loads(row["asset_json"], {}),
                json_loads(row["upload_meta_json"], {}),
            )
        path = self.static_root / "roadnets" / ("%s.json" % roadnet_id)
        if path.exists():
            return json_loads(path.read_text(encoding="utf-8"), {})
        return None

    def roadnet_uploads(self) -> Dict[str, Any]:
        with self.connect() as conn:
            rows = conn.execute("SELECT roadnet_id, upload_meta_json FROM roadnet_assets").fetchall()
        return {row["roadnet_id"]: json_loads(row["upload_meta_json"], {}) for row in rows}

    def save_roadnet_asset(self, roadnet_id: str, asset: Dict[str, Any], upload_meta: Dict[str, Any]) -> None:
        ts = now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO roadnet_assets(roadnet_id, asset_json, upload_meta_json, created_at, updated_at)
                VALUES (?, ?, ?, COALESCE((SELECT created_at FROM roadnet_assets WHERE roadnet_id = ?), ?), ?)
                """,
                (roadnet_id, json_dumps(asset), json_dumps(upload_meta), roadnet_id, ts, ts),
            )

    def _normalize_roadnet_asset_urls(self, asset: Dict[str, Any], upload_meta: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(asset, dict):
            return asset
        web_map = asset.get("webMap")
        if not isinstance(web_map, dict):
            return asset
        web_asset_root = Path(str((upload_meta or {}).get("webAssetRoot") or ""))
        if not str(web_asset_root):
            return asset
        try:
            resolved_root = web_asset_root.expanduser().resolve()
            upload_root = self.upload_root.resolve()
            resolved_root.relative_to(upload_root)
        except Exception:
            return asset

        public_prefix = "/adapter-assets/%s" % quote(
            str(resolved_root.relative_to(upload_root)).replace("\\", "/"),
            safe="/",
        )
        normalized_web_map = {
            **web_map,
            "lanesUrl": "%s/lanes.geojson" % public_prefix,
            "nodesUrl": "%s/nodes.geojson" % public_prefix,
            "devicesUrl": "%s/devices.json" % public_prefix,
        }
        return {**asset, "webMap": normalized_web_map}

    def next_id(self, conn: sqlite3.Connection, table: str) -> int:
        row = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM %s" % table).fetchone()
        return int(row["next_id"])

    def unique_device_id(self, scene_id: int, candidate: str) -> str:
        base = safe_id(candidate) if candidate else "device"
        with self.connect() as conn:
            existing = {
                row["id"]
                for row in conn.execute("SELECT id FROM devices WHERE scene_id = ?", (scene_id,)).fetchall()
            }
        if base not in existing:
            return base
        index = 2
        while "%s-%s" % (base, index) in existing:
            index += 1
        return "%s-%s" % (base, index)

    def unique_data_source_id(self, scene_id: int, candidate: str) -> str:
        base = safe_id(candidate) if candidate else "data-source"
        with self.connect() as conn:
            existing = {
                row["id"]
                for row in conn.execute("SELECT id FROM data_sources WHERE scene_id = ?", (scene_id,)).fetchall()
            }
        if base not in existing:
            return base
        index = 2
        while "%s-%s" % (base, index) in existing:
            index += 1
        return "%s-%s" % (base, index)

    def unique_spatial_binding_id(self, scene_id: int, candidate: str) -> str:
        base = safe_id(candidate) if candidate else "binding"
        with self.connect() as conn:
            existing = {
                row["id"]
                for row in conn.execute("SELECT id FROM spatial_bindings WHERE scene_id = ?", (scene_id,)).fetchall()
            }
        if base not in existing:
            return base
        index = 2
        while "%s-%s" % (base, index) in existing:
                index += 1
        return "%s-%s" % (base, index)

    def upsert_result_record(self, record: Dict[str, Any]) -> Dict[str, Any]:
        result_id = str(record.get("resultId") or record.get("id") or "").strip()
        if not result_id:
            raise ValueError("ResultRecord id 不能为空。")
        now = now_ms()
        next_record = {
            "resultId": result_id,
            "kind": str(record.get("kind") or "generic"),
            "sceneId": record.get("sceneId"),
            "taskId": record.get("taskId"),
            "jobId": str(record.get("jobId") or ""),
            "status": str(record.get("status") or "running"),
            "summary": str(record.get("summary") or ""),
            "artifactUrl": str(record.get("artifactUrl") or ""),
            "artifactPath": str(record.get("artifactPath") or ""),
            "metadata": record.get("metadata") if isinstance(record.get("metadata"), dict) else {},
            "createdAt": int(record.get("createdAt") or now),
            "updatedAt": now,
            "expiresAt": record.get("expiresAt"),
        }
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO result_records(
                    result_id, kind, scene_id, task_id, job_id, status, summary,
                    artifact_url, artifact_path, metadata_json, created_at, updated_at, expires_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM result_records WHERE result_id = ?), ?), ?, ?)
                """,
                (
                    next_record["resultId"],
                    next_record["kind"],
                    next_record["sceneId"],
                    next_record["taskId"],
                    next_record["jobId"],
                    next_record["status"],
                    next_record["summary"],
                    next_record["artifactUrl"],
                    next_record["artifactPath"],
                    json_dumps(next_record["metadata"]),
                    next_record["resultId"],
                    next_record["createdAt"],
                    next_record["updatedAt"],
                    next_record["expiresAt"],
                ),
            )
        return self.get_result_record(result_id) or next_record

    def get_result_record(self, result_id: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM result_records WHERE result_id = ?", (result_id,)).fetchone()
        return self._result_record_from_row(row) if row else None

    def list_result_records(
        self,
        *,
        scene_id: Optional[int] = None,
        task_id: Optional[int] = None,
        job_id: str = "",
        kind: str = "",
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(int(limit or 50), 500))
        clauses: List[str] = []
        params: List[Any] = []
        if scene_id is not None:
            clauses.append("scene_id = ?")
            params.append(scene_id)
        if task_id is not None:
            clauses.append("task_id = ?")
            params.append(task_id)
        if job_id:
            clauses.append("job_id = ?")
            params.append(job_id)
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM result_records%s ORDER BY updated_at DESC LIMIT ?" % where,
                (*params, safe_limit),
            ).fetchall()
        return [self._result_record_from_row(row) for row in rows]

    def _result_record_from_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["result_id"],
            "resultId": row["result_id"],
            "kind": row["kind"],
            "sceneId": row["scene_id"],
            "taskId": row["task_id"],
            "jobId": row["job_id"] or "",
            "status": row["status"],
            "summary": row["summary"] or "",
            "artifactUrl": row["artifact_url"] or "",
            "artifactPath": row["artifact_path"] or "",
            "metadata": json_loads(row["metadata_json"], {}),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "expiresAt": row["expires_at"],
        }

    def _insert_algorithm(self, conn: sqlite3.Connection, algorithm: Dict[str, Any]) -> None:
        ts = now_iso()
        runner = algorithm.get("runner") if isinstance(algorithm.get("runner"), dict) else {}
        health = algorithm.get("health") if isinstance(algorithm.get("health"), dict) else {}
        implementation = str(algorithm.get("implementation") or runner.get("entrypoint") or "")
        runner_mode = str(algorithm.get("runnerMode") or runner.get("mode") or "")
        source = str(algorithm.get("source") or "legacy")
        enabled = 1 if source == "manifest" and str(algorithm.get("status") or "") in {"available", "degraded"} else int(bool(algorithm.get("enabled")))
        conn.execute(
            """
            INSERT OR REPLACE INTO algorithms(
                key, name, domain, input, output, metric, status, implementation,
                created_at, updated_at, version, runner_mode, manifest_json,
                health_json, source, enabled, last_seen_at
            )
            VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?,
                COALESCE((SELECT created_at FROM algorithms WHERE key = ?), ?), ?,
                ?, ?, ?, ?, ?, ?, ?
            )
            """,
            (
                algorithm["key"],
                algorithm["name"],
                algorithm["domain"],
                algorithm.get("input", ""),
                algorithm.get("output", ""),
                algorithm.get("metric", ""),
                algorithm.get("status", "retired"),
                implementation,
                algorithm["key"],
                ts,
                ts,
                str(algorithm.get("version") or ""),
                runner_mode,
                json_dumps(algorithm if source == "manifest" else {}),
                json_dumps(health),
                source,
                enabled,
                ts if source == "manifest" else algorithm.get("lastSeenAt"),
            ),
        )

    def _algorithm_from_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        manifest = json_loads(row["manifest_json"], {})
        health = json_loads(row["health_json"], {})
        return {
            **(manifest if isinstance(manifest, dict) else {}),
            "key": row["key"],
            "name": row["name"],
            "domain": row["domain"],
            "input": row["input"],
            "output": row["output"],
            "metric": row["metric"],
            "status": row["status"],
            "implementation": row["implementation"],
            "version": row["version"] or "",
            "runnerMode": row["runner_mode"] or "",
            "health": health if isinstance(health, dict) else {},
            "source": row["source"] or "legacy",
            "enabled": bool(row["enabled"]),
            "lastSeenAt": row["last_seen_at"],
        }

    def _typed_base(
        self,
        entity_id: Any,
        entity_type: str,
        status: str,
        *,
        name: str = "",
        version: str = "v1",
        config: Optional[Dict[str, Any]] = None,
        bindings: Optional[Dict[str, Any]] = None,
        created_at: Any = None,
        updated_at: Any = None,
    ) -> Dict[str, Any]:
        return {
            "id": str(entity_id),
            "type": entity_type,
            "version": version,
            "name": name or str(entity_id),
            "config": config or {},
            "bindings": bindings or {},
            "status": status or "unknown",
            "createdAt": created_at,
            "updatedAt": updated_at,
        }

    def _typed_scene(self, scene: Dict[str, Any]) -> Dict[str, Any]:
        return self._typed_base(
            scene.get("id"),
            "Scene",
            str(scene.get("status") or "ready"),
            name=str(scene.get("name") or ""),
            config={
                "roadnetId": scene.get("roadnetId"),
                "roadnetFormat": scene.get("roadnetFormat"),
                "dataMode": scene.get("dataMode"),
                "sceneType": scene.get("sceneType"),
                "tags": scene.get("tags") or [],
            },
            bindings={
                "dataSourceIds": [source.get("id") for source in scene.get("dataSources") or []],
                "deviceIds": [device.get("id") for device in scene.get("devices") or []],
                "spatialBindingIds": [binding.get("id") for binding in scene.get("spatialBindings") or []],
            },
        )

    def _typed_data_source(self, scene: Dict[str, Any], source: Dict[str, Any]) -> Dict[str, Any]:
        return self._typed_base(
            source.get("id"),
            str(source.get("sourceType") or "DataSource"),
            str(source.get("status") or "pending"),
            name=str(source.get("name") or ""),
            config={**(source.get("config") or {}), "endpoint": source.get("endpoint") or ""},
            bindings={"sceneId": scene.get("id"), "sceneName": scene.get("name")},
        )

    def _typed_device(self, scene: Dict[str, Any], device: Dict[str, Any]) -> Dict[str, Any]:
        return self._typed_base(
            device.get("id"),
            str(device.get("type") or "Device"),
            str(device.get("status") or "unknown"),
            name=str(device.get("name") or ""),
            config={
                "vendor": device.get("vendor") or "",
                "proto": device.get("proto") or "",
                "endpoint": device.get("endpoint") or "",
                "dataConfig": device.get("dataConfig") or "",
                "capabilities": device.get("capabilities") or [],
                "role": device.get("role") or "",
            },
            bindings={"sceneId": scene.get("id"), "pointIds": device.get("pointIds") or []},
        )

    def _typed_adapter_instance(self, scene: Dict[str, Any]) -> Dict[str, Any]:
        return self._typed_base(
            "adapter-scene-%s" % scene.get("id"),
            "AdapterInstance",
            str(scene.get("status") or "ready"),
            name="%s Adapter" % (scene.get("name") or scene.get("id")),
            config={"roadnetId": scene.get("roadnetId"), "roadnetSourceType": scene.get("roadnetSourceType")},
            bindings={"sceneId": scene.get("id")},
        )

    def _typed_task_instance(self, entity_type: str, task: Dict[str, Any]) -> Dict[str, Any]:
        return self._typed_base(
            task.get("id"),
            entity_type,
            str(task.get("status") or "ready"),
            name=str(task.get("typeName") or task.get("algoName") or task.get("id")),
            config={
                "algorithmKey": task.get("algoKey") or "",
                "algorithmName": task.get("algoName") or "",
                "parameterSummary": task.get("parameterSummary") or "",
                "dataSummary": task.get("dataSummary") or "",
            },
            bindings={**(task.get("binding") or {}), "sceneId": task.get("sceneId"), "sceneName": task.get("sceneName") or ""},
        )

    def _typed_compute_resource(self, resource: Dict[str, Any]) -> Dict[str, Any]:
        return self._typed_base(
            resource.get("id"),
            str(resource.get("type") or "ComputeResource"),
            str(resource.get("status") or "unknown"),
            name=str(resource.get("name") or ""),
            config={"capacity": resource.get("capacity"), "used": resource.get("used"), "detail": resource.get("detail") or ""},
        )

    def _typed_algorithm(self, algorithm: Dict[str, Any]) -> Dict[str, Any]:
        return self._typed_base(
            algorithm.get("key"),
            "Algorithm",
            str(algorithm.get("status") or "defined"),
            name=str(algorithm.get("name") or ""),
            config={
                "domain": algorithm.get("domain"),
                "input": algorithm.get("input"),
                "output": algorithm.get("output"),
                "metric": algorithm.get("metric"),
                "implementation": algorithm.get("implementation"),
            },
        )

    def _typed_runner_job(self, job: Dict[str, Any]) -> Dict[str, Any]:
        return self._typed_base(
            job.get("jobId"),
            "RunnerJob",
            str(job.get("status") or "queued"),
            name=str(job.get("algorithmKey") or job.get("runnerKey") or ""),
            config={"message": job.get("message") or "", "result": job.get("result") or {}},
            bindings={"algorithmKey": job.get("algorithmKey"), **(job.get("params") or {})},
            created_at=job.get("createdAt"),
            updated_at=job.get("updatedAt"),
        )

    def _typed_result_record(self, record: Dict[str, Any]) -> Dict[str, Any]:
        return self._typed_base(
            record.get("resultId"),
            "ResultRecord",
            str(record.get("status") or "unknown"),
            name=str(record.get("summary") or record.get("kind") or record.get("resultId")),
            config={"kind": record.get("kind"), "artifactUrl": record.get("artifactUrl"), "metadata": record.get("metadata") or {}},
            bindings={"sceneId": record.get("sceneId"), "taskId": record.get("taskId"), "jobId": record.get("jobId")},
            created_at=record.get("createdAt"),
            updated_at=record.get("updatedAt"),
        )

    def _typed_command(self, command: Dict[str, Any]) -> Dict[str, Any]:
        return self._typed_base(
            command.get("commandId"),
            "Command",
            str(command.get("status") or "pending"),
            name=str(command.get("type") or "command"),
            config={
                "targetPhase": command.get("targetPhase"),
                "requestedSeconds": command.get("requestedSeconds"),
                "ack": command.get("ack") or {},
            },
            bindings={"deviceId": command.get("deviceId"), "sceneId": self._command_scene_id(command)},
            created_at=command.get("createdAt"),
            updated_at=command.get("updatedAt"),
        )

    def _typed_ack_record(self, command: Dict[str, Any]) -> Dict[str, Any]:
        ack = command.get("ack") if isinstance(command.get("ack"), dict) else {}
        return self._typed_base(
            "%s-ack" % (command.get("commandId") or "command"),
            "AckRecord",
            str(ack.get("state") or command.get("status") or "pending"),
            name="ACK %s" % (command.get("commandId") or ""),
            config={"ack": ack, "audit": command.get("audit") or []},
            bindings={"commandId": command.get("commandId"), "deviceId": command.get("deviceId"), "sceneId": self._command_scene_id(command)},
            created_at=command.get("createdAt"),
            updated_at=command.get("updatedAt"),
        )

    def _command_scene_id(self, command: Dict[str, Any]) -> Optional[int]:
        ack = command.get("ack") if isinstance(command.get("ack"), dict) else {}
        task_id = ack.get("taskId")
        if task_id is None:
            return None
        task = self.get_control_task(int(task_id)) if str(task_id).isdigit() else None
        return int(task["sceneId"]) if task and task.get("sceneId") is not None else None

    def _insert_scene(self, conn: sqlite3.Connection, scene: Dict[str, Any], replace: bool = True) -> None:
        ts = now_iso()
        statement = "INSERT OR REPLACE" if replace else "INSERT"
        conn.execute(
            """
            %s INTO scenes(
                id, name, roadnet_id, roadnet_format, roadnet_fmt, roadnet_source_type, roadnet_file_name,
                data_mode, scene_type, description, status, tags_json, semantic_objects_json, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM scenes WHERE id = ?), ?), ?)
            """
            % statement,
            (
                int(scene["id"]),
                scene.get("name") or "未命名场景",
                scene.get("roadnetId") or scene.get("roadnet_id") or "roadnet-%s" % scene["id"],
                scene.get("roadnetFormat") or "geojson",
                scene.get("roadnetFmt") or "GeoJSON 路网",
                scene.get("roadnetSourceType") or "builtin",
                scene.get("roadnetFileName"),
                scene.get("dataMode") or "在线感知",
                scene.get("sceneType") or "intersection",
                scene.get("description") or "",
                scene.get("status") or "ready",
                json_dumps(scene.get("tags") or []),
                json_dumps(scene.get("semanticObjects") or {}),
                int(scene["id"]),
                ts,
                ts,
            ),
        )
        conn.execute("DELETE FROM devices WHERE scene_id = ?", (int(scene["id"]),))
        for device in scene.get("devices") or []:
            self._insert_device(conn, int(scene["id"]), device)
        conn.execute("DELETE FROM data_sources WHERE scene_id = ?", (int(scene["id"]),))
        for source in scene.get("dataSources") or []:
            self._insert_data_source(conn, int(scene["id"]), source)
        conn.execute("DELETE FROM spatial_bindings WHERE scene_id = ?", (int(scene["id"]),))
        for binding in scene.get("spatialBindings") or []:
            self._insert_spatial_binding(conn, int(scene["id"]), binding)

    def _insert_device(self, conn: sqlite3.Connection, scene_id: int, device: Dict[str, Any], replace: bool = True) -> None:
        ts = now_iso()
        device_id = str(device.get("id") or device.get("endpoint") or device.get("name") or "device").strip()
        capabilities = infer_device_capabilities(device)
        statement = "INSERT OR REPLACE" if replace else "INSERT"
        conn.execute(
            """
            %s INTO devices(id, scene_id, type, name, vendor, proto, endpoint, data_config, status, capabilities_json, role, point_ids_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM devices WHERE id = ?), ?), ?)
            """
            % statement,
            (
                device_id,
                scene_id,
                device.get("type") or "设备",
                device.get("name") or "未命名设备",
                device.get("vendor") or "-",
                device.get("proto") or "-",
                device.get("endpoint") or "",
                device.get("dataConfig") or "",
                device.get("status") or "待连接",
                json_dumps(capabilities),
                device.get("role") or "",
                json_dumps(device.get("pointIds") or []),
                device_id,
                ts,
                ts,
            ),
        )

    def _insert_data_source(self, conn: sqlite3.Connection, scene_id: int, source: Dict[str, Any]) -> None:
        ts = now_iso()
        source = self._normalize_data_source_for_write(source)
        source_id = str(source.get("id") or "%s-source-%s" % (scene_id, safe_id(source.get("name") or "data"))).strip()
        conn.execute(
            """
            INSERT OR REPLACE INTO data_sources(id, scene_id, name, source_type, endpoint, status, config_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM data_sources WHERE id = ?), ?), ?)
            """,
            (
                source_id,
                scene_id,
                source.get("name") or "数据源",
                source.get("sourceType") or "online",
                source.get("endpoint") or "",
                source.get("status") or "pending",
                json_dumps(source.get("config") or {}),
                source_id,
                ts,
                ts,
            ),
        )

    def _insert_spatial_binding(self, conn: sqlite3.Connection, scene_id: int, binding: Dict[str, Any]) -> None:
        ts = now_iso()
        binding_id = str(binding.get("id") or "%s-binding-%s" % (scene_id, safe_id(binding.get("label") or "item"))).strip()
        # Spatial bindings are the Adapter bridge between scene attributes and roadnet coordinates.
        conn.execute(
            """
            INSERT OR REPLACE INTO spatial_bindings(
                id, scene_id, target_type, target_id, roadnet_element_type, roadnet_element_id,
                label, position_json, coverage_area_json, transform_json, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM spatial_bindings WHERE id = ?), ?), ?)
            """,
            (
                binding_id,
                scene_id,
                binding.get("targetType") or "custom",
                binding.get("targetId") or "",
                binding.get("roadnetElementType") or "coordinate",
                binding.get("roadnetElementId") or "",
                binding.get("label") or "",
                json_dumps(binding.get("position") or {}),
                json_dumps(binding.get("coverageArea") or {}),
                json_dumps(binding.get("transform") or {}),
                binding_id,
                ts,
                ts,
            ),
        )

    def _insert_task(self, conn: sqlite3.Connection, table: str, task: Dict[str, Any], replace: bool = True) -> None:
        ts = now_iso()
        statement = "INSERT OR REPLACE" if replace else "INSERT"
        conn.execute(
            """
            %s INTO %s(id, type_name, algo_name, algo_key, status, scene_id, scene_name, parameter_summary, data_summary, binding_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM %s WHERE id = ?), ?), ?)
            """
            % (statement, table, table),
            (
                int(task["id"]),
                task.get("typeName") or task.get("type_name") or "任务",
                task.get("algoName") or task.get("algo_name") or "未选择",
                task.get("algoKey") or task.get("algo_key") or "",
                task.get("status") or "ready",
                task.get("sceneId"),
                task.get("sceneName") or "",
                task.get("parameterSummary") or "",
                task.get("dataSummary") or "",
                json_dumps(task.get("binding") or {}),
                int(task["id"]),
                ts,
                ts,
            ),
        )

    def _scene_from_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Dict[str, Any]:
        scene_id = int(row["id"])
        devices = [self._device_from_row(device) for device in conn.execute("SELECT * FROM devices WHERE scene_id = ? ORDER BY created_at, id", (scene_id,))]
        data_sources = [
            self._data_source_from_row(source)
            for source in conn.execute("SELECT * FROM data_sources WHERE scene_id = ? ORDER BY created_at, id", (scene_id,))
        ]
        scene = {
            "id": scene_id,
            "name": row["name"],
            "roadnetId": row["roadnet_id"],
            "roadnetFormat": row["roadnet_format"],
            "roadnetFmt": row["roadnet_fmt"],
            "roadnetSourceType": row["roadnet_source_type"],
            "roadnetFileName": row["roadnet_file_name"],
            "dataMode": row["data_mode"],
            "sceneType": row["scene_type"],
            "description": row["description"],
            "status": row["status"],
            "tags": json_loads(row["tags_json"], []),
            "devices": devices,
            "dataSources": data_sources,
            "spatialBindings": self.list_spatial_bindings(scene_id),
            "semanticObjects": json_loads(row["semantic_objects_json"], {}),
        }
        return self._normalize_scene_for_response(scene)

    def _normalize_scene_for_response(self, scene: Dict[str, Any]) -> Dict[str, Any]:
        """Keep imported SUMO files as ordinary Adapter scenes in the public workspace shape."""
        if scene.get("roadnetFormat") != "sumo":
            return scene

        normalized = dict(scene)
        if str(normalized.get("roadnetFmt") or "").startswith("SUMO"):
            normalized["roadnetFmt"] = "场景文件路网"
        if normalized.get("dataMode") in {"SUMO 仿真", "sumo"}:
            normalized["dataMode"] = "离线场景数据"
        if normalized.get("description") == "SUMO 场景自动接入":
            normalized["description"] = "场景文件自动接入"

        tags = [tag for tag in normalized.get("tags", []) if tag != "sumo"]
        if "scene-file" not in tags:
            tags.append("scene-file")
        if "traci" not in tags:
            tags.append("traci")
        normalized["tags"] = tags

        normalized["devices"] = [self._normalize_sumo_device(device) for device in normalized.get("devices", [])]
        normalized["dataSources"] = [
            self._normalize_sumo_data_source(source) for source in normalized.get("dataSources", [])
        ]
        self._ensure_sumo_context_defaults(normalized)
        return normalized

    def _normalize_sumo_device(self, device: Dict[str, Any]) -> Dict[str, Any]:
        if str(device.get("type") or "").upper() == "OBU" or "OBU" in str(device.get("name") or "").upper():
            return device
        if str(device.get("id")) != "sumo-traci" and device.get("proto") != "TraCI":
            return device
        normalized = dict(device)
        legacy_status = str(normalized.get("status") or "")
        normalized.update(
            {
                "type": "TraCI 接口",
                "name": "TraCI 场景接口",
                "vendor": "Eclipse",
                "proto": "TraCI",
                "dataConfig": "场景接入契约",
                "status": "接口已定义"
                if legacy_status in {"", "pending", "已加载", "待连接", "未连接", "异常"}
                else legacy_status,
                "role": "感知与控制接入接口",
            }
        )
        capabilities = list(normalized.get("capabilities") or [])
        for capability in ["data_replay", "vehicle_probe", "signal_control"]:
            if capability not in capabilities:
                capabilities.append(capability)
        normalized["capabilities"] = capabilities
        return normalized

    def _normalize_sumo_data_source(self, source: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(source)
        config = dict(normalized.get("config") or {})
        if normalized.get("name") == "SUMO 场景包" or config.get("mode") in {"SUMO 仿真", "sumo"}:
            normalized["name"] = "场景文件"
            config["mode"] = "场景文件接入"
            normalized["config"] = config
            if normalized.get("status") in {"", "pending", "待接入"}:
                normalized["status"] = "ready"
        if normalized.get("id") == "sumo-package":
            normalized["name"] = "场景文件"
        if normalized.get("id") == "sumo-results":
            normalized["name"] = "场景结果数据"
            config = dict(normalized.get("config") or {})
            config["hidden"] = True
            normalized["config"] = config
        return normalized

    def _ensure_sumo_context_defaults(self, scene: Dict[str, Any]) -> None:
        semantic_objects = scene.get("semanticObjects") or {}
        sumo_context = semantic_objects.get("sumo") if isinstance(semantic_objects, dict) else None
        if not isinstance(sumo_context, dict):
            return

        devices = list(scene.get("devices") or [])
        has_traci = any(device.get("proto") == "TraCI" or device.get("id") == "sumo-traci" for device in devices)
        if not has_traci:
            traci_contract = sumo_context.get("traciContract") if isinstance(sumo_context.get("traciContract"), dict) else {}
            devices.append(
                self._normalize_sumo_device(
                    {
                        "id": "sumo-traci",
                        "type": "TraCI 接口",
                        "name": "TraCI 场景接口",
                        "vendor": "Eclipse",
                        "proto": "TraCI",
                        "endpoint": traci_contract.get("sumocfgPath") or "",
                        "dataConfig": "场景接入契约",
                        "status": "接口已定义",
                        "capabilities": ["data_replay", "vehicle_probe", "signal_control"],
                        "role": "感知与控制接入接口",
                    }
                )
            )
            scene["devices"] = devices

        data_sources = list(scene.get("dataSources") or [])
        source_ids = {source.get("id") for source in data_sources}
        manifest = sumo_context.get("manifest") if isinstance(sumo_context.get("manifest"), dict) else {}
        package_root = str(manifest.get("packageRoot") or "").strip()
        if "sumo-package" not in source_ids and package_root:
            data_sources.append(
                {
                    "id": "sumo-package",
                    "name": "场景文件",
                    "sourceType": "offline",
                    "endpoint": package_root,
                    "status": "ready",
                    "config": {},
                }
            )
        if "sumo-results" not in source_ids and sumo_context.get("resultTables"):
            data_sources.append(
                {
                    "id": "sumo-results",
                    "name": "场景结果数据",
                    "sourceType": "offline",
                    "endpoint": package_root,
                    "status": "ready",
                    "config": {"hidden": True, "tableCount": len(sumo_context.get("resultTables") or [])},
                }
            )
        normalized_sources = [self._normalize_sumo_data_source(source) for source in data_sources]
        has_canonical_package = any(source.get("id") == "sumo-package" for source in normalized_sources)
        if has_canonical_package:
            for source in normalized_sources:
                config = dict(source.get("config") or {})
                is_legacy_package = (
                    source.get("id") != "sumo-package"
                    and source.get("name") == "场景文件"
                    and config.get("mode") == "场景文件接入"
                )
                if is_legacy_package:
                    config["hidden"] = True
                    source["config"] = config
        scene["dataSources"] = normalized_sources

    def _device_from_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "type": row["type"],
            "name": row["name"],
            "vendor": row["vendor"],
            "proto": row["proto"],
            "endpoint": row["endpoint"] or "",
            "dataConfig": row["data_config"] or "",
            "status": row["status"] or "待连接",
            "capabilities": json_loads(row["capabilities_json"], []),
            "role": row["role"] or "",
            "pointIds": json_loads(row["point_ids_json"], []),
        }

    def _data_source_from_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "sceneId": row["scene_id"],
            "name": row["name"],
            "sourceType": row["source_type"],
            "endpoint": row["endpoint"] or "",
            "status": row["status"],
            "config": json_loads(row["config_json"], {}),
        }

    def _spatial_binding_from_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "sceneId": row["scene_id"],
            "targetType": row["target_type"],
            "targetId": row["target_id"],
            "roadnetElementType": row["roadnet_element_type"],
            "roadnetElementId": row["roadnet_element_id"] or "",
            "label": row["label"] or "",
            "position": json_loads(row["position_json"], {}),
            "coverageArea": json_loads(row["coverage_area_json"], {}),
            "transform": json_loads(row["transform_json"], {}),
        }

    def _list_tasks(self, table: str, scene_id: Optional[int] = None) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            if scene_id is None:
                rows = conn.execute("SELECT * FROM %s ORDER BY id" % table).fetchall()
            else:
                rows = conn.execute("SELECT * FROM %s WHERE scene_id = ? ORDER BY id" % table, (int(scene_id),)).fetchall()
            return [self._task_from_row(row) for row in rows]

    def _get_task(self, table: str, task_id: int) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM %s WHERE id = ?" % table, (task_id,)).fetchone()
            return self._task_from_row(row) if row else None

    def _task_from_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        type_name = "节点保障" if row["type_name"] in {"站点保障", "site-priority"} else row["type_name"]
        return {
            "id": int(row["id"]),
            "typeName": type_name,
            "algoName": row["algo_name"],
            "algoKey": row["algo_key"],
            "status": row["status"],
            "sceneId": row["scene_id"],
            "sceneName": row["scene_name"] or "",
            "parameterSummary": row["parameter_summary"] or "",
            "dataSummary": row["data_summary"] or "",
            "binding": json_loads(row["binding_json"], {}),
        }

    def _control_command_from_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "commandId": row["command_id"],
            "deviceId": row["device_id"],
            "type": row["type"],
            "targetPhase": row["target_phase"],
            "requestedSeconds": row["requested_seconds"],
            "status": row["status"],
            "ack": json_loads(row["ack_json"], {}),
            "signal": json_loads(row["signal_json"], {}),
            "audit": json_loads(row["audit_json"], []),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    def _frames_for_task(self, task: Dict[str, Any]) -> List[Dict[str, Any]]:
        scene = self.get_scene(int(task["sceneId"])) if task.get("sceneId") else None
        keys = [task.get("algoKey") or "", scene.get("roadnetId") if scene else ""]
        frame_file = next((seed.FRAME_FILES[key] for key in keys if key in seed.FRAME_FILES), "")
        if not frame_file:
            return []
        path = self.static_root / "perception" / frame_file
        if not path.exists():
            return []
        payload = json_loads(path.read_text(encoding="utf-8"), {})
        frames = payload.get("frames") if isinstance(payload, dict) else []
        return frames if isinstance(frames, list) else []

    def _first_frame_for_task(self, task: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        frames = self._frames_for_task(task)
        if not frames:
            return None
        frame = dict(frames[0])
        frame["taskId"] = task["id"]
        frame["sceneId"] = task.get("sceneId")
        frame["index"] = 0
        return frame

    def _save_runtime(self, runtime: Dict[str, Any], *, checkpoint: bool = True) -> None:
        task_id = int(runtime.get("taskId") or 0)
        runtime_kind = str(runtime.get("runtimeKind") or "sensor")
        storage_task_id = control_runtime_storage_id(task_id) if runtime_kind == "control" else task_id
        runtime_key = control_runtime_key(task_id) if runtime_kind == "control" else str(task_id)
        runtime["runtimeKind"] = runtime_kind
        runtime["runtimeKey"] = runtime_key
        self.realtime_bus.publish_runtime(runtime)
        control_summary = self._control_stream_summary(runtime)
        if control_summary:
            with self._control_stream_cache_lock:
                self._control_stream_cache[task_id] = copy.deepcopy(control_summary)
        timestamp = now_ms()
        if not checkpoint and timestamp - int(self._runtime_checkpoint_at.get(storage_task_id) or 0) < 5000:
            return
        fixed_keys = {
            "taskId",
            "status",
            "startedAt",
            "updatedAt",
            "stoppedAt",
            "cursor",
            "source",
            "error",
            "latestFrame",
        }
        runtime_extra = {key: value for key, value in runtime.items() if key not in fixed_keys}
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO task_runtime(
                    task_id, status, started_at, updated_at, stopped_at, cursor,
                    source, error, latest_frame_json, runtime_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    storage_task_id,
                    runtime.get("status") or "ready",
                    runtime.get("startedAt"),
                    runtime.get("updatedAt"),
                    runtime.get("stoppedAt"),
                    runtime.get("cursor", -1),
                    runtime.get("source") or "none",
                    runtime.get("error") or "",
                    json_dumps(runtime.get("latestFrame")) if runtime.get("latestFrame") else None,
                    json_dumps(runtime_extra),
                ),
            )
        self._runtime_checkpoint_at[storage_task_id] = timestamp


def check_endpoint(endpoint: str, proto: str = "") -> Dict[str, Any]:
    text = endpoint.strip()
    if not text:
        return {"ok": False, "status": "待连接", "message": "缺少设备地址。"}
    parsed = urlparse(text if "://" in text else "//" + text)
    host = parsed.hostname or text.split(":")[0].strip("/")
    port = parsed.port
    if port is None:
        lower = (proto + " " + text).lower()
        port = 554 if "rtsp" in lower else 80
    try:
        with socket.create_connection((host, port), timeout=1.2):
            pass
        return {"ok": True, "status": "已连接", "message": "设备连接成功。", "detail": {"host": host, "port": port}}
    except Exception as exc:
        return {"ok": False, "status": "异常", "message": "设备连接失败。", "detail": {"host": host, "port": port, "error": str(exc)}}
