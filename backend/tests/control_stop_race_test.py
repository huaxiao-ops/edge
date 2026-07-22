from __future__ import annotations

import sys
import tempfile
import threading
import time
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.store import PlatformStore


def run_tests() -> None:
    with tempfile.TemporaryDirectory(prefix="clawtlc-control-stop-") as temp:
        root = Path(temp)
        store = PlatformStore(
            db_path=root / "instance" / "platform.sqlite3",
            static_root=BACKEND_ROOT.parent / "frontend" / "public",
            upload_root=root / "uploads",
        )
        task = store.create_control_task(
            {
                "typeName": "进出站保障",
                "algoKey": "station-priority-control",
                "sceneId": 1,
                "paramPreset": "进出站保障默认",
                "parameterValues": {},
            }
        )
        task_id = int(task["id"])
        store.update_control_task(task_id, {"status": "running"})
        runtime = {
            "taskId": task_id,
            "status": "running",
            "startedAt": int(time.time() * 1000),
            "updatedAt": int(time.time() * 1000),
            "controlRunId": "race-control-run",
            "perceptionRunId": "race-perception-run",
            "latestFrame": {},
            "source": "test",
            "error": "",
        }
        store._save_runtime(runtime)

        tick_entered = threading.Event()
        release_tick = threading.Event()

        def blocking_tick(_task, _scene, current_runtime, _frame=None):
            tick_entered.set()
            assert release_tick.wait(timeout=5)
            current_runtime.update({"status": "running", "runStatus": "running"})
            store._save_runtime(current_runtime)
            return current_runtime

        store._tick_station_priority_control_task = blocking_tick
        scene = store.get_scene(1) or {"id": 1}
        tick_thread = threading.Thread(
            target=lambda: store._tick_control_plugin(task, scene, runtime, {}),
            daemon=True,
        )
        stop_result = {}

        def stop_task() -> None:
            stop_result.update(store.stop_control_task(task_id))

        tick_thread.start()
        assert tick_entered.wait(timeout=5)
        stop_thread = threading.Thread(target=stop_task, daemon=True)
        stop_thread.start()
        time.sleep(0.1)
        assert stop_thread.is_alive(), "stop should wait for the in-flight control tick"
        release_tick.set()
        tick_thread.join(timeout=5)
        stop_thread.join(timeout=5)
        assert not tick_thread.is_alive() and not stop_thread.is_alive()
        assert stop_result["status"] == "ready"
        assert store.get_control_task(task_id)["status"] == "ready"
        assert store.get_runtime(task_id)["status"] == "ready"

        stale_tick = store._tick_control_plugin(task, scene, runtime, {})
        assert stale_tick["status"] == "ready"
        assert store.get_runtime(task_id)["status"] == "ready"


if __name__ == "__main__":
    run_tests()
    print("control stop race tests passed")
