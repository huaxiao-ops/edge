from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.algorithm_catalog import AlgorithmCatalog
from app.algorithm_sdk import AlgorithmDataUnavailable
from app.algorithm_services import build_algorithm_services
from app.store import PlatformStore


class FakeControlLogWriter:
    def __init__(self) -> None:
        self.rows = []

    def write(self, run_id: str, task_id: int, scene_id: int, rows: Dict[str, Any]) -> Dict[str, int]:
        self.rows.append((run_id, task_id, scene_id, rows))
        count = sum(len(items) for items in rows.values())
        return {"received": count, "written": count, "dropped": 0}


class FakeSumoRuntime:
    def __init__(self) -> None:
        self.speed_calls = []

    def latest(self, scene_id: int) -> Dict[str, Any]:
        return {}

    def slow_down(
        self,
        scene_id: int,
        vehicle_id: str,
        speed_mps: float,
        duration_s: float,
        command_key: str,
    ) -> Dict[str, Any]:
        self.speed_calls.append((scene_id, vehicle_id, speed_mps, duration_s, command_key))
        return {
            "state": "applied",
            "source": "fake-sumo",
            "vehicleId": vehicle_id,
            "speedMps": speed_mps,
            "duration": duration_s,
            "simTimeS": 12.0,
        }

    def signal_status(self, scene_id: int, signal_id: str) -> Dict[str, Any]:
        return {}


class FakeStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.stream_updated_at = int(time.time() * 1000)
        self.sumo_runtime = FakeSumoRuntime()
        self.control_runtime_logs = FakeControlLogWriter()
        self.commands: Dict[str, Dict[str, Any]] = {}
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE perceived_object_state (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    scene_id INTEGER NOT NULL,
                    task_id INTEGER,
                    sim_time_s REAL NOT NULL,
                    object_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(run_id, sim_time_s, object_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE perceived_event (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    scene_id INTEGER NOT NULL,
                    task_id INTEGER,
                    sim_time_s REAL NOT NULL,
                    event_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(run_id, sim_time_s, event_id)
                )
                """
            )

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path))
        conn.row_factory = sqlite3.Row
        return conn

    def list_spatial_bindings(self, scene_id: int):
        return []

    def _active_sumo_perception_stream(self, scene_id: int) -> Dict[str, Any]:
        return {
            "runId": "perception-run-1",
            "sceneId": scene_id,
            "status": "running",
            "updatedAt": self.stream_updated_at,
        }

    def get_runtime(self, task_id: int) -> Dict[str, Any]:
        return {"taskId": task_id, "status": "running", "controlRunId": "control-run-1"}

    def get_control_command(self, command_id: str):
        return self.commands.get(command_id)

    def create_control_command(self, command: Dict[str, Any]) -> Dict[str, Any]:
        self.commands[str(command["commandId"])] = dict(command)
        return dict(command)


def manifest_payload() -> Dict[str, Any]:
    return {
        "schemaVersion": 2,
        "key": "service-only-control",
        "version": "1.0.0",
        "name": "服务门面控制算法",
        "domain": "control",
        "taskTypes": [{"value": "node-priority", "label": "节点保障"}],
        "runner": {
            "mode": "control-stream",
            "entrypoint": "tests.plugin_fixtures:ServiceOnlyControlPlugin",
            "sdkApiVersion": "1.0",
            "isolation": "in-process",
            "tickIntervalMs": 1000,
        },
        "dataRequirements": [
            {
                "key": "scene",
                "label": "场景",
                "contract": "platform.scene/v1",
                "source": "scene",
                "required": True,
                "cardinality": "one",
                "alignment": {"mode": "static", "clock": "simulation-time"},
            },
            {
                "key": "objects",
                "label": "对象状态",
                "contract": "perception.object-state/v1",
                "source": "perception-stream",
                "required": True,
                "cardinality": "one-or-more",
                "freshnessMs": 5000,
                "alignment": {"mode": "same-frame", "clock": "simulation-time"},
            },
            {
                "key": "events",
                "label": "事件流",
                "contract": "perception.event/v1",
                "source": "perception-stream",
                "required": True,
                "cardinality": "many",
                "allowEmpty": True,
                "freshnessSource": "stream",
                "freshnessMs": 5000,
                "alignment": {"mode": "latest-before", "windowMs": 300000, "clock": "simulation-time"},
            },
        ],
        "targets": [
            {
                "key": "targetBuses",
                "label": "目标公交",
                "entityType": "bus",
                "selection": "data-query",
                "cardinality": "one-or-more",
                "required": True,
            }
        ],
        "outputs": [
            {
                "key": "candidates",
                "label": "候选控制",
                "contract": "control.candidate/v1",
                "kind": "decision",
                "persistence": "sqlite",
                "renderer": "strategy-summary",
            },
            {
                "key": "metrics",
                "label": "算法指标",
                "contract": "control.metric/v1",
                "kind": "metric",
                "persistence": "sqlite",
                "renderer": "metric-table",
                "payloadSchema": {
                    "type": "object",
                    "required": ["name", "value", "simTimeS"],
                    "properties": {
                        "name": {"type": "string"},
                        "value": {"type": "number"},
                        "simTimeS": {"type": "number"},
                    },
                },
            }
        ],
        "permissions": {
            "readContracts": ["platform.scene/v1", "perception.object-state/v1", "perception.event/v1"],
            "commandKinds": ["vehicle.speed-guidance"],
        },
        "parameters": {
            "schema": {"type": "object", "additionalProperties": False, "properties": {}},
            "presets": [],
            "fields": [],
        },
        "summary": {
            "input": "标准对象感知",
            "target": "目标公交",
            "output": "速度引导与指标",
            "metric": "目标公交数",
        },
    }


def run_tests() -> None:
    root = Path(tempfile.mkdtemp(prefix="clawtlc-service-plugin-"))
    plugin_dir = root / "service-only"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "algorithm.json").write_text(
        json.dumps(manifest_payload(), ensure_ascii=False),
        encoding="utf-8",
    )
    catalog = AlgorithmCatalog(root)
    assert catalog.report()["active"] == 1, catalog.report()
    manifest = catalog.get("service-only-control")
    plugin = catalog.plugin("service-only-control")
    assert manifest and plugin
    assert not (manifest.get("runner") or {}).get("legacyStoreAccess")

    db_path = root / "service.sqlite3"
    store = FakeStore(db_path)
    now = int(time.time() * 1000)
    with store.connect() as conn:
        conn.execute(
            """
            INSERT INTO perceived_object_state(
                run_id, scene_id, task_id, sim_time_s, object_id,
                payload_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "perception-run-1",
                9,
                71,
                12.0,
                "bus_001",
                json.dumps({"vehicleId": "bus_001", "isBus": True, "speedMps": 7.5}),
                now,
                now,
            ),
        )
    task = {"id": 77, "sceneId": 9, "status": "running", "binding": {}}
    scene = {"id": 9, "name": "fixture scene", "spatialBindings": []}
    runtime = {
        "taskId": 77,
        "status": "running",
        "controlRunId": "control-run-1",
        "perceptionRunId": "perception-run-1",
        "currentSimTimeS": 12.0,
    }
    frame = {"sceneId": 9, "runId": "perception-run-1", "simTimeS": 12.0, "timestamp": now}
    services = build_algorithm_services(
        store,
        manifest,
        task=task,
        scene=scene,
        runtime=runtime,
        frame=frame,
    )
    context = {
        "manifest": manifest,
        "services": services,
        "task": task,
        "scene": scene,
        "runtime": runtime,
        "frame": frame,
    }
    started = plugin.start(context)
    assert started["sceneCount"] == 1
    first = plugin.tick(context)
    second = plugin.tick(context)
    assert first["storeBlocked"] is True
    assert first["objectCount"] == 1 and first["targetCount"] == 1
    assert first["command"]["status"] == "applied"
    assert second["command"]["commandId"] == first["command"]["commandId"]
    assert len(store.sumo_runtime.speed_calls) == 1
    assert store.control_runtime_logs.rows
    candidate_result = services.outputs.emit(
        "control.candidate/v1",
        {"pairId": "pair_01", "candidateAction": "speed_guidance", "candidateFeasible": False},
        simTimeS=12.0,
    )
    assert candidate_result["ok"] is True
    assert "candidate" in store.control_runtime_logs.rows[-1][3]
    assert services.data.read("perception.event/v1") == []
    store.stream_updated_at = now - 6000
    try:
        services.data.read("perception.event/v1")
        raise AssertionError("empty event contract should still enforce stream freshness")
    except AlgorithmDataUnavailable:
        pass
    store.stream_updated_at = now

    try:
        services.commands.submit(
            "signal.green-extension",
            {
                "sourceDecisionId": "not-allowed",
                "signalId": "J9",
                "targetPhase": 0,
                "requestedSeconds": 8,
            },
        )
        raise AssertionError("unauthorized command should fail")
    except PermissionError:
        pass

    try:
        services.outputs.emit("control.metric/v1", {"name": "missing-value"})
        raise AssertionError("invalid output payload should fail")
    except ValueError:
        pass

    with store.connect() as conn:
        conn.execute("UPDATE perceived_object_state SET updated_at = ?", (now - 6000,))
    try:
        services.data.read("perception.object-state/v1")
        raise AssertionError("stale perception should fail")
    except AlgorithmDataUnavailable:
        pass

    platform_root = root / "platform-store"
    platform = PlatformStore(
        db_path=platform_root / "instance" / "service.sqlite3",
        static_root=BACKEND_ROOT.parent / "frontend" / "public",
        upload_root=platform_root / "uploads",
    )
    platform.algorithm_catalog = catalog
    platform.sumo_runtime = FakeSumoRuntime()
    platform_frame = {
        "sceneId": 1,
        "runId": "perception-run-platform",
        "simTimeS": 21.0,
        "timestamp": int(time.time() * 1000),
        "vehicles": [{"vehicleId": "bus_009", "isBus": True, "speedMps": 6.5}],
    }
    platform.sumo_runtime.latest = lambda _scene_id: dict(platform_frame)
    platform_task = {
        "id": 88,
        "sceneId": 1,
        "status": "running",
        "typeName": "节点保障",
        "algoKey": "service-only-control",
        "binding": {},
    }
    platform_scene = platform.get_scene(1)
    assert platform_scene
    platform_now = int(time.time() * 1000)
    with platform.connect() as conn:
        conn.execute(
            """
            INSERT INTO perceived_object_state(
                run_id, scene_id, task_id, sim_time_s, object_id,
                payload_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "perception-run-platform",
                1,
                81,
                21.0,
                "bus_009",
                json.dumps({"vehicleId": "bus_009", "isBus": True, "speedMps": 6.5}),
                platform_now,
                platform_now,
            ),
        )
    platform._fresh_sumo_perception_stream = lambda _scene_id: {
        "runId": "perception-run-platform",
        "simTimeS": 21.0,
    }
    platform.create_control_task(platform_task)
    platform.update_control_task(88, {"status": "running"})
    platform_runtime = platform._start_mode_control_plugin(
        platform_task,
        platform_scene,
        {},
        manifest,
        plugin,
    )
    assert platform_runtime["controlRunId"].startswith("control-plugin-88-")
    assert platform_runtime["perceptionRunId"] == "perception-run-platform"
    ticked = platform._tick_control_plugin(
        platform_task,
        platform_scene,
        platform_runtime,
        platform_frame,
    )
    assert ticked["storeBlocked"] is True
    assert ticked["targetCount"] == 1
    assert platform.get_runtime(88)["controlRunId"] == platform_runtime["controlRunId"]


if __name__ == "__main__":
    run_tests()
    print("algorithm services tests passed")
