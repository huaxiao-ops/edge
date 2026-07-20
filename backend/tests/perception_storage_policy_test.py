from __future__ import annotations

import tempfile
import time
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.store import PlatformStore


def run_tests() -> None:
    with tempfile.TemporaryDirectory(prefix="clawtlc-storage-policy-") as temp:
        root = Path(temp)
        store = PlatformStore(
            db_path=root / "instance" / "service.sqlite3",
            static_root=Path(__file__).resolve().parents[2] / "frontend" / "public",
            upload_root=root / "uploads",
        )
        scene_id = 5
        run_id = "storage-policy-run"
        now = int(time.time() * 1000)
        with store.connect() as conn:
            for index, (type_name, key) in enumerate(
                (
                    ("对象感知", "sumo-object-perception"),
                    ("事件感知", "sumo-event-perception"),
                    ("状态感知", "sumo-state-perception"),
                ),
                start=901,
            ):
                conn.execute(
                    """
                    INSERT INTO sensor_tasks(
                        id, type_name, algo_name, algo_key, status, scene_id, scene_name,
                        parameter_summary, data_summary, binding_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'running', ?, 'storage scene', '', '', '{}', ?, ?)
                    """,
                    (index, type_name, key, key, scene_id, "2026-07-18T00:00:00+0800", "2026-07-18T00:00:00+0800"),
                )
            conn.execute(
                """
                INSERT INTO perception_stream_runs(
                    run_id, scene_id, status, task_ids_json, started_at, updated_at,
                    stopped_at, sim_time_s, source, error
                ) VALUES (?, ?, 'running', '[901,902,903]', ?, ?, NULL, 0, 'test', '')
                """,
                (run_id, scene_id, now, now),
            )
        for sim_time in range(1, 6):
            timestamp = now + sim_time * 1000
            store._persist_live_sumo_frame(
                {
                    "runId": run_id,
                    "sceneId": scene_id,
                    "sequence": sim_time,
                    "eventId": "%s:%s" % (run_id, sim_time),
                    "simTimeS": float(sim_time),
                    "timestamp": timestamp,
                    "vehicles": [
                        {
                            "vehicleId": "v3_target_bus_01",
                            "targetBus": True,
                            "edgeId": "999",
                            "speedMps": 8.0,
                            "speedKph": 28.8,
                        },
                        {
                            "vehicleId": "ordinary_001",
                            "targetBus": False,
                            "edgeId": "999",
                            "speedMps": 10.0,
                            "speedKph": 36.0,
                        },
                    ],
                    "laneStats": [{"laneId": "999_0", "averageSpeedKph": 32.4}],
                    "signals": [{"tlLogicId": "J9", "phaseIndex": 0, "remainingS": 10}],
                }
            )
        with store.connect() as conn:
            latest = conn.execute("SELECT COUNT(*) AS count FROM vehicle_latest_state").fetchone()["count"]
            target_history = conn.execute(
                "SELECT COUNT(*) AS count FROM vehicle_state_history WHERE object_id = 'v3_target_bus_01'"
            ).fetchone()["count"]
            ordinary_history = conn.execute(
                "SELECT COUNT(*) AS count FROM vehicle_state_history WHERE object_id = 'ordinary_001'"
            ).fetchone()["count"]
            legacy_objects = conn.execute("SELECT COUNT(*) AS count FROM perceived_object_state").fetchone()["count"]
            legacy_motion = conn.execute("SELECT COUNT(*) AS count FROM perceived_motion_state").fetchone()["count"]
            stream_events = conn.execute(
                "SELECT COUNT(*) AS count FROM perceived_event WHERE event_id LIKE 'stream-start-%'"
            ).fetchone()["count"]
        assert latest == 2
        assert target_history == 5
        assert ordinary_history == 1
        assert legacy_objects == 0 and legacy_motion == 0
        assert stream_events == 1
        target_snapshot = store._perceived_payloads_at_time(
            "perceived_motion_state",
            run_id,
            5.0,
            target_only=True,
        )
        assert [item.get("vehicleId") for item in target_snapshot] == ["v3_target_bus_01"]

        with store.connect() as conn:
            store._save_perception_run_summary(
                conn,
                run_id,
                scene_id,
                "test-completed",
                5.0,
                now + 6000,
            )
            summary = conn.execute(
                "SELECT summary_json FROM perception_run_summaries WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        assert summary is not None
        assert store.storage_status()["database"]["ok"] is True


if __name__ == "__main__":
    run_tests()
    print("perception storage policy tests passed")
