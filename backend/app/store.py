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
        return {
            "version": WORKSPACE_VERSION,
            "savedAt": now_iso(),
            "scenes": self.list_scenes(),
            "senseTasks": self.list_sensor_tasks(),
            "controlTasks": self.list_control_tasks(),
            "roadnetAssets": self.imported_roadnet_assets(),
            "roadnetUploads": self.roadnet_uploads(),
        }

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
        scene["roadnetSourceType"] = "imported"
        file_name = getattr(file_storage, "filename", "") or scene.get("roadnetFileName") or "roadnet.dat"
        safe_name = safe_id(Path(file_name).stem) + Path(file_name).suffix
        roadnet_dir = self.upload_root / roadnet_id
        roadnet_dir.mkdir(parents=True, exist_ok=True)
        saved_path = roadnet_dir / safe_name
        file_storage.save(str(saved_path))
        scene["roadnetFileName"] = file_name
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
        return device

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
        return merged

    def delete_device(self, scene_id: int, device_id: str) -> None:
        with self.connect() as conn:
            before = conn.total_changes
            conn.execute("DELETE FROM devices WHERE scene_id = ? AND id = ?", (scene_id, device_id))
            if conn.total_changes == before:
                raise ValueError("设备不存在。")

    def add_data_source(self, scene_id: int, source: Dict[str, Any]) -> Dict[str, Any]:
        if not self.get_scene(scene_id):
            raise ValueError("场景不存在。")
        source["id"] = self.unique_data_source_id(scene_id, str(source.get("id") or source.get("name") or "data"))
        with self.connect() as conn:
            self._insert_data_source(conn, scene_id, source)
        return self.get_data_source(scene_id, source["id"]) or source

    def update_data_source(self, scene_id: int, source_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        current = self.get_data_source(scene_id, source_id)
        if not current:
            raise ValueError("数据源不存在。")
        merged = {**current, **patch, "id": source_id, "sceneId": scene_id}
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

    def create_sensor_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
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
        with self.connect() as conn:
            self._insert_task(conn, "control_tasks", merged, replace=True)
        return self._get_task("control_tasks", task_id) or merged

    def delete_control_task(self, task_id: int) -> None:
        with self.connect() as conn:
            before = conn.total_changes
            conn.execute("DELETE FROM control_tasks WHERE id = ?", (task_id,))
            if conn.total_changes == before:
                raise ValueError("控制任务不存在。")

    def list_algorithms(self) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            return [dict(row) for row in conn.execute("SELECT key, name, domain, input, output, metric, status, implementation FROM algorithms ORDER BY domain, key")]

    def infer_algorithm(self, key: str, payload: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        algorithm = next((item for item in self.list_algorithms() if item["key"] == key), None)
        if not algorithm:
            return False, {"error": "算法不存在。"}
        if algorithm.get("implementation") == "not_connected":
            return False, {"error": "算法服务未接入。", "algorithm": algorithm}
        return True, {"algorithm": algorithm, "frame": None}

    def start_sensor_task(self, task_id: int) -> Dict[str, Any]:
        task = self.get_sensor_task(task_id)
        if not task:
            raise ValueError("感知任务不存在。")
        task = self.update_sensor_task(task_id, {"status": "running"})
        frame = self._first_frame_for_task(task)
        runtime = {
            "taskId": task_id,
            "status": "running",
            "startedAt": now_ms(),
            "updatedAt": now_ms(),
            "stoppedAt": None,
            "cursor": 0 if frame else -1,
            "latestFrame": frame,
            "source": "algorithm-service" if frame else "none",
            "error": "" if frame else "当前任务暂无感知结果。",
        }
        self._save_runtime(runtime)
        return runtime

    def stop_sensor_task(self, task_id: int) -> Dict[str, Any]:
        task = self.get_sensor_task(task_id)
        if not task:
            raise ValueError("感知任务不存在。")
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

    def get_runtime(self, task_id: int) -> Dict[str, Any]:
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

    def sensor_results(self, task_id: int, since: Optional[int], limit: int = 1) -> Dict[str, Any]:
        task = self.get_sensor_task(task_id)
        if not task:
            raise ValueError("感知任务不存在。")
        frames = self._frames_for_task(task)
        runtime = self.get_runtime(task_id)
        if not frames:
            runtime.update({"source": "none", "error": "当前任务暂无感知结果。", "updatedAt": now_ms()})
            self._save_runtime(runtime)
            return {"task": runtime, "frames": [], "nextSince": runtime["cursor"], "empty": True}
        start = ((since if since is not None else runtime.get("cursor", -1)) + 1) % len(frames)
        selected = []
        for offset in range(max(1, min(limit, 20))):
            frame = dict(frames[(start + offset) % len(frames)])
            frame["taskId"] = task_id
            frame["sceneId"] = task.get("sceneId")
            frame["index"] = (start + offset) % len(frames)
            selected.append(frame)
        runtime.update(
            {
                "status": task.get("status", runtime["status"]),
                "cursor": selected[-1]["index"],
                "latestFrame": selected[-1],
                "source": "algorithm-service",
                "error": "",
                "updatedAt": now_ms(),
            }
        )
        self._save_runtime(runtime)
        return {"task": runtime, "frames": selected, "nextSince": runtime["cursor"], "empty": False}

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
                json_dumps(device.get("capabilities") or []),
                device.get("role") or "",
                json_dumps(device.get("pointIds") or []),
                device_id,
                ts,
                ts,
            ),
        )

    def _insert_data_source(self, conn: sqlite3.Connection, scene_id: int, source: Dict[str, Any]) -> None:
        ts = now_iso()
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
                source.get("status") or "ready",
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
