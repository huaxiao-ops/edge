from __future__ import annotations

import json
import shutil
import socket
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

from . import seed
from .computer import build_runner_registry, execute_runner, initial_job_result, started_job_result
from .config import SCENE_ROADNET_OPTIONS
from .control import resolve_control_task_runtime, signal_status
from .devices import get_signal_controller
from .perception_engine import PerceptionEngine
from .roadnet_asset import build_uploaded_roadnet_asset
from .sensor import (
    build_sensor_result_view,
    infer_device_capabilities,
    normalize_runtime_devices,
    normalize_sensor_task_binding,
    resolve_sensor_task_runtime,
)


WORKSPACE_VERSION = 1


def now_ms() -> int:
    return int(time.time() * 1000)


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def json_loads(value: Any, fallback: Any = None) -> Any:
    if value in (None, ""):
        return fallback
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
    def __init__(self, db_path: Path, static_root: Path, upload_root: Path) -> None:
        self.db_path = db_path
        self.static_root = static_root
        self.upload_root = upload_root
        self.perception_engine = PerceptionEngine(static_root)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.upload_root.mkdir(parents=True, exist_ok=True)
        self.init_schema()
        self.seed_if_empty()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def init_schema(self) -> None:
        with self.connect() as conn:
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
                    updated_at TEXT NOT NULL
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
                    latest_frame_json TEXT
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
                """
            )
            self._ensure_column(conn, "scenes", "scene_type", "TEXT NOT NULL DEFAULT 'intersection'")
            self._ensure_column(conn, "scenes", "description", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "scenes", "status", "TEXT NOT NULL DEFAULT 'ready'")
            self._ensure_column(conn, "scenes", "tags_json", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column(conn, "scenes", "semantic_objects_json", "TEXT NOT NULL DEFAULT '{}'")

    def _ensure_column(self, conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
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
                "INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)",
                ("seeded_at", now_iso()),
            )

    def workspace(self) -> Dict[str, Any]:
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
        return self.get_scene(int(scene["id"])) or scene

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
        scene = self._normalize_scene_for_write(scene)
        if not asset:
            asset = build_uploaded_roadnet_asset(saved_path, roadnet_id, str(scene.get("name") or roadnet_id), str(scene.get("roadnetFormat") or ""))
        created = self.create_scene(scene)
        self.save_roadnet_asset(
            roadnet_id,
            asset,
            {
                "fileName": file_name,
                "savedPath": str(saved_path),
                "uploadedAt": now_iso(),
                "format": scene.get("roadnetFormat"),
            },
        )
        return created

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
            before = conn.total_changes
            conn.execute("DELETE FROM devices WHERE scene_id = ? AND id = ?", (scene_id, device_id))
            if conn.total_changes == before:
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
            before = conn.total_changes
            conn.execute("DELETE FROM data_sources WHERE scene_id = ? AND id = ?", (scene_id, source_id))
            if conn.total_changes == before:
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
        if not self.get_scene(scene_id):
            raise ValueError("场景不存在。")
        binding["id"] = self.unique_spatial_binding_id(scene_id, str(binding.get("id") or binding.get("label") or "binding"))
        with self.connect() as conn:
            self._insert_spatial_binding(conn, scene_id, binding)
        return self.get_spatial_binding(scene_id, binding["id"]) or binding

    def update_spatial_binding(self, scene_id: int, binding_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        current = self.get_spatial_binding(scene_id, binding_id)
        if not current:
            raise ValueError("空间绑定不存在。")
        merged = {**current, **patch, "id": binding_id, "sceneId": scene_id}
        with self.connect() as conn:
            self._insert_spatial_binding(conn, scene_id, merged)
        return self.get_spatial_binding(scene_id, binding_id) or merged

    def delete_spatial_binding(self, scene_id: int, binding_id: str) -> None:
        with self.connect() as conn:
            before = conn.total_changes
            conn.execute("DELETE FROM spatial_bindings WHERE scene_id = ? AND id = ?", (scene_id, binding_id))
            if conn.total_changes == before:
                raise ValueError("空间绑定不存在。")

    def get_spatial_binding(self, scene_id: int, binding_id: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM spatial_bindings WHERE scene_id = ? AND id = ?",
                (scene_id, binding_id),
            ).fetchone()
            return self._spatial_binding_from_row(row) if row else None

    def list_sensor_tasks(self) -> List[Dict[str, Any]]:
        return self._list_tasks("sensor_tasks")

    def list_control_tasks(self) -> List[Dict[str, Any]]:
        return self._list_tasks("control_tasks")

    def get_sensor_task(self, task_id: int) -> Optional[Dict[str, Any]]:
        return self._get_task("sensor_tasks", task_id)

    def get_control_task(self, task_id: int) -> Optional[Dict[str, Any]]:
        return self._get_task("control_tasks", task_id)

    def create_sensor_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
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
        with self.connect() as conn:
            self._insert_task(conn, "sensor_tasks", merged, replace=True)
        return self.get_sensor_task(task_id) or merged

    def delete_sensor_task(self, task_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM task_runtime WHERE task_id = ?", (task_id,))
            before = conn.total_changes
            conn.execute("DELETE FROM sensor_tasks WHERE id = ?", (task_id,))
            if conn.total_changes == before:
                raise ValueError("感知任务不存在。")

    def create_control_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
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
        normalized, scene = self._normalize_task_for_write("control", task)
        normalized["dataSummary"] = self._task_data_summary("control", normalized, scene)
        return normalized

    def _normalize_task_for_write(self, kind: str, task: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
        normalized = dict(task or {})
        type_name = str(normalized.get("typeName") or normalized.get("type_name") or "").strip()
        if not type_name:
            raise ValueError("任务类型不能为空。")

        binding = normalized.get("binding") if isinstance(normalized.get("binding"), dict) else {}
        scene_id = normalized.get("sceneId", normalized.get("scene_id", binding.get("sceneId")))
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
            scene_id = None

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
        return normalized, scene

    def _find_algorithm(self, key: str, domain: str) -> Optional[Dict[str, Any]]:
        if not key:
            return None
        return next(
            (
                item
                for item in self.list_algorithms()
                if item.get("key") == key and item.get("domain") == domain
            ),
            None,
        )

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
            for device in normalize_runtime_devices(scene.get("devices") or [])
            if str(device.get("id")) in selected_ids or str(device.get("name")) in selected_ids
        ]
        if not devices:
            return "设备未匹配"
        return "、".join(str(device.get("name") or device.get("id")) for device in devices)

    def delete_control_task(self, task_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM task_runtime WHERE task_id = ?", (task_id,))
            before = conn.total_changes
            conn.execute("DELETE FROM control_tasks WHERE id = ?", (task_id,))
            if conn.total_changes == before:
                raise ValueError("控制任务不存在。")

    def list_algorithms(self) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            return [dict(row) for row in conn.execute("SELECT key, name, domain, input, output, metric, status, implementation FROM algorithms ORDER BY domain, key")]

    def register_algorithm(self, algorithm: Dict[str, Any]) -> Dict[str, Any]:
        item = self._normalize_algorithm_for_write(algorithm)
        with self.connect() as conn:
            self._insert_algorithm(conn, item)
        return self.get_algorithm(str(item["key"])) or item

    def update_algorithm(self, key: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        current = self.get_algorithm(key)
        if not current:
            raise ValueError("算法不存在。")
        merged = {**current, **patch, "key": key}
        item = self._normalize_algorithm_for_write(merged)
        with self.connect() as conn:
            self._insert_algorithm(conn, item)
        return self.get_algorithm(key) or item

    def get_algorithm(self, key: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT key, name, domain, input, output, metric, status, implementation FROM algorithms WHERE key = ?",
                (key,),
            ).fetchone()
            return dict(row) if row else None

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
        connected = [item for item in algorithms if item.get("implementation") != "not_connected"]
        return [
            {
                "id": "algorithm-registry",
                "name": "算法注册表",
                "type": "registry",
                "status": "online",
                "capacity": len(algorithms),
                "used": len(algorithms),
                "detail": "SQLite registry · %s 个算法" % len(algorithms),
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
            {
                "id": "external-http",
                "name": "外部 HTTP 算法适配器",
                "type": "adapter",
                "status": "not_configured",
                "capacity": 0,
                "used": 0,
                "detail": "待配置推理服务 endpoint",
            },
        ]

    def list_runners(self) -> List[Dict[str, Any]]:
        return build_runner_registry(self.list_algorithms())

    def create_computer_job(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        algorithm_key = str(payload.get("algorithmKey") or payload.get("algoKey") or payload.get("runnerKey") or "").strip()
        algorithm = self.get_algorithm(algorithm_key) if algorithm_key else None
        if not algorithm:
            raise ValueError("算法不存在。")
        implementation = str(algorithm.get("implementation") or "not_connected")
        status = "queued" if implementation != "not_connected" else "failed"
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
        if self._is_perception_runner_job(job, algorithm):
            return self._execute_perception_runner(job, algorithm)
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
        if algorithm.get("implementation") == "not_connected":
            return False, {"error": "算法服务未接入。", "algorithm": algorithm}
        return True, {"algorithm": algorithm, "frame": None}

    def start_sensor_task(self, task_id: int, focus_point_id: Optional[str] = None) -> Dict[str, Any]:
        task = self.get_sensor_task(task_id)
        if not task:
            raise ValueError("感知任务不存在。")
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
        self.perception_engine.stop_task(task_id)
        self.update_sensor_task(task_id, {"status": "ready"})
        runtime = self.get_runtime(task_id)
        runtime.update(
            {
                "status": "ready",
                "updatedAt": now_ms(),
                "stoppedAt": now_ms(),
            }
        )
        self._save_runtime(runtime)
        return runtime

    def start_control_task(self, task_id: int) -> Dict[str, Any]:
        task = self.get_control_task(task_id)
        if not task:
            raise ValueError("控制任务不存在。")
        scene = self.get_scene(int(task["sceneId"])) if task.get("sceneId") else None
        binding = resolve_control_task_runtime(task, scene)
        if not binding["runnable"]:
            runtime = self.get_runtime(task_id)
            runtime.update(
                {
                    "status": "ready",
                    "updatedAt": now_ms(),
                    "source": "controller-runtime",
                    "error": binding["issue"] or "控制任务无法运行。",
                }
            )
            self._save_runtime(runtime)
            raise ValueError(runtime["error"])
        task = self.update_control_task(task_id, {"status": "running"})
        computer_job = self._run_computer_job_for_control_task(task, binding)
        control_command = self._create_control_command_for_control_task(task, binding, computer_job)
        signal_frame = self._attach_computer_job_to_frame(binding.get("signal"), computer_job)
        signal_frame = self._attach_control_command_to_frame(signal_frame, control_command)
        computer_error = "" if computer_job.get("status") in {"succeeded", "done", "queued", "running"} else (computer_job.get("message") or "Computer job 执行失败。")
        runtime = {
            "taskId": task_id,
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
        runtime = self.get_runtime(task_id)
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
        task = self.get_control_task(task_id)
        if not task:
            raise ValueError("控制任务不存在。")
        runtime = self.get_runtime(task_id)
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
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM task_runtime WHERE task_id = ?", (task_id,)).fetchone()
        if not row:
            return {
                "taskId": task_id,
                "status": "ready",
                "startedAt": None,
                "updatedAt": None,
                "stoppedAt": None,
                "cursor": -1,
                "latestFrame": None,
                "source": "none",
                "error": "",
            }
        return {
            "taskId": row["task_id"],
            "status": row["status"],
            "startedAt": row["started_at"],
            "updatedAt": row["updated_at"],
            "stoppedAt": row["stopped_at"],
            "cursor": row["cursor"],
            "latestFrame": json_loads(row["latest_frame_json"], None),
            "source": row["source"],
            "error": row["error"] or "",
        }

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
        try:
            if command_type == "set-mode":
                requested_ack = command.get("ack") if isinstance(command.get("ack"), dict) else {}
                ack = controller.set_control_mode(str(command.get("deviceId") or ""), str(requested_ack.get("mode") or "auto"))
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
            "signal": controller.get_status(),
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
        engine_payload = self.perception_engine.task_results(task, since, limit)
        runtime = {
            **self.get_runtime(task_id),
            **(engine_payload.get("task") if isinstance(engine_payload.get("task"), dict) else {}),
        }
        computer_job = self._computer_job_from_runtime(runtime)
        frames = engine_payload.get("frames") if isinstance(engine_payload.get("frames"), list) else []
        scene = self.get_scene(int(task["sceneId"])) if task.get("sceneId") else None
        binding = resolve_sensor_task_runtime(task, scene, None)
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
            rows = conn.execute("SELECT roadnet_id, asset_json FROM roadnet_assets").fetchall()
        return {row["roadnet_id"]: json_loads(row["asset_json"], {}) for row in rows}

    def get_roadnet_asset(self, roadnet_id: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT asset_json FROM roadnet_assets WHERE roadnet_id = ?",
                (roadnet_id,),
            ).fetchone()
        if row:
            return json_loads(row["asset_json"], {})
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
        conn.execute(
            """
            INSERT OR REPLACE INTO algorithms(key, name, domain, input, output, metric, status, implementation, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM algorithms WHERE key = ?), ?), ?)
            """,
            (
                algorithm["key"],
                algorithm["name"],
                algorithm["domain"],
                algorithm.get("input", ""),
                algorithm.get("output", ""),
                algorithm.get("metric", ""),
                algorithm.get("status", "registered"),
                algorithm.get("implementation", "not_connected"),
                algorithm["key"],
                ts,
                ts,
            ),
        )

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

    def _list_tasks(self, table: str) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM %s ORDER BY id" % table).fetchall()
            return [self._task_from_row(row) for row in rows]

    def _get_task(self, table: str, task_id: int) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM %s WHERE id = ?" % table, (task_id,)).fetchone()
            return self._task_from_row(row) if row else None

    def _task_from_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": int(row["id"]),
            "typeName": row["type_name"],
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

    def _save_runtime(self, runtime: Dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO task_runtime(task_id, status, started_at, updated_at, stopped_at, cursor, source, error, latest_frame_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    runtime["taskId"],
                    runtime.get("status") or "ready",
                    runtime.get("startedAt"),
                    runtime.get("updatedAt"),
                    runtime.get("stoppedAt"),
                    runtime.get("cursor", -1),
                    runtime.get("source") or "none",
                    runtime.get("error") or "",
                    json_dumps(runtime.get("latestFrame")) if runtime.get("latestFrame") else None,
                ),
            )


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
