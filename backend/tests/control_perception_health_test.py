from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import app.store as store_module
from app.control import control_page_view
from app.store import PlatformStore


def run_tests() -> None:
    root = Path(tempfile.mkdtemp(prefix="clawtlc-control-health-"))
    repo_root = BACKEND_ROOT.parent
    store = PlatformStore(
        root / "instance" / "test.sqlite3",
        repo_root / "frontend" / "public",
        root / "uploads",
    )
    scene_id = int(store.list_scenes()[0]["id"])
    task_ids = []
    for type_name, algo_key in (
        ("对象感知", "sumo-object-perception"),
        ("事件感知", "sumo-event-perception"),
        ("状态感知", "sumo-state-perception"),
    ):
        task = store.create_sensor_task(
            {
                "typeName": type_name,
                "algoKey": algo_key,
                "sceneId": scene_id,
                "status": "running",
            }
        )
        task_ids.append(int(task["id"]))
    control = store.create_control_task(
        {
            "typeName": "进出站保障",
            "algoKey": "station-priority-control",
            "sceneId": scene_id,
            "status": "running",
        }
    )
    control_id = int(control["id"])
    run_id = "health-test-run"
    base_now = 1_000_000
    original_now_ms = store_module.now_ms
    store_module.now_ms = lambda: base_now
    try:
        with store.connect() as conn:
            conn.execute(
                """
                INSERT INTO perception_stream_runs(
                    run_id, scene_id, status, task_ids_json, started_at, updated_at,
                    stopped_at, sim_time_s, source, error
                ) VALUES (?, ?, 'running', ?, ?, ?, NULL, 10, 'test', '')
                """,
                (run_id, scene_id, json.dumps(task_ids), base_now - 4000, base_now - 4000),
            )
            payload = {"vehicleId": "target_bus_01", "simTimeS": 10}
            conn.execute(
                """
                INSERT INTO perceived_motion_state(
                    run_id, scene_id, task_id, sim_time_s, object_id,
                    payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, 10, 'target_bus_01', ?, ?, ?)
                """,
                (run_id, scene_id, task_ids[0], json.dumps(payload), base_now - 4000, base_now - 4000),
            )

        assert store._control_perception_health(scene_id)["status"] == "healthy"
        with store.connect() as conn:
            conn.execute(
                "UPDATE perception_stream_runs SET updated_at = ? WHERE run_id = ?",
                (base_now - 10000, run_id),
            )
        runtime = {
            "taskId": control_id,
            "status": "running",
            "latestFrame": {"summary": {"stationControl": {"commands": [{"id": "kept"}]}}},
            "controlRunId": "control-run",
            "perceptionHealth": "healthy",
        }
        waiting = store._apply_control_perception_health(control, runtime)
        assert waiting["status"] == "running"
        assert waiting["perceptionHealth"] == "waiting"
        assert waiting["latestFrame"] == runtime["latestFrame"]

        with store.connect() as conn:
            conn.execute(
                "UPDATE perception_stream_runs SET updated_at = ? WHERE run_id = ?",
                (base_now - 20000, run_id),
            )
        assert store._control_perception_health(scene_id)["status"] == "degraded"

        rows = control_page_view(
            [{**control, "status": "running"}],
            scene_resolver=store.get_scene,
            start_issue_resolver=lambda _task: "SUMO感知流无新鲜数据",
        )["tasks"]
        assert rows[0]["issue"] == ""

        with store.connect() as conn:
            conn.execute(
                "UPDATE perception_stream_runs SET updated_at = ? WHERE run_id = ?",
                (base_now - 31000, run_id),
            )
        failed = store._apply_control_perception_health(control, runtime, fail_task=True)
        assert failed["status"] == "error"
        assert store.get_control_task(control_id)["status"] == "error"
    finally:
        store_module.now_ms = original_now_ms


if __name__ == "__main__":
    run_tests()
    print("control perception health tests passed")
