from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.database import PlatformDatabase
from app.store import PlatformStore


def run_tests() -> None:
    database_url = os.environ.get("CLAWTLC_TEST_DATABASE_URL", "").strip()
    if not database_url:
        raise SystemExit("CLAWTLC_TEST_DATABASE_URL is required")
    with tempfile.TemporaryDirectory(prefix="clawtlc-migration-test-") as temp:
        root = Path(temp)
        sqlite_path = root / "legacy.sqlite3"
        production_database_url = os.environ.pop("CLAWTLC_DATABASE_URL", None)
        try:
            store = PlatformStore(
                db_path=sqlite_path,
                static_root=BACKEND_ROOT.parent / "frontend" / "public",
                upload_root=root / "uploads",
            )
        finally:
            if production_database_url is not None:
                os.environ["CLAWTLC_DATABASE_URL"] = production_database_url
        now = int(time.time() * 1000)
        run_id = "legacy-migration-run"
        with store.connect() as conn:
            conn.execute(
                """
                INSERT INTO perception_stream_runs(
                    run_id, scene_id, status, task_ids_json, started_at, updated_at,
                    stopped_at, sim_time_s, source, error
                ) VALUES (?, 5, 'stopped', '[1,2,3]', ?, ?, ?, 6, 'legacy', '')
                """,
                (run_id, now - 6000, now, now),
            )
            for sim_time in range(1, 7):
                for object_id in ("v3_target_bus_01", "ordinary_001"):
                    payload = json.dumps(
                        {
                            "vehicleId": object_id,
                            "targetBus": object_id.startswith("v3_target_bus"),
                            "speedMps": 8.0,
                        }
                    )
                    for table in ("perceived_object_state", "perceived_motion_state"):
                        conn.execute(
                            """
                            INSERT INTO %s(
                                run_id, scene_id, task_id, sim_time_s, object_id,
                                payload_json, created_at, updated_at
                            ) VALUES (?, 5, 1, ?, ?, ?, ?, ?)
                            """ % table,
                            (run_id, float(sim_time), object_id, payload, now - (7 - sim_time) * 1000, now),
                        )
            for table, id_column, entity_id in (
                ("perceived_lane_state", "lane_id", "102_0"),
                ("perceived_event", "event_id", "stream-start"),
                ("perceived_signal_state", "signal_id", "J9"),
            ):
                conn.execute(
                    """
                    INSERT INTO %s(
                        run_id, scene_id, task_id, sim_time_s, %s,
                        payload_json, created_at, updated_at
                    ) VALUES (?, 5, 1, 6, ?, '{}', ?, ?)
                    """ % (table, id_column),
                    (run_id, entity_id, now, now),
                )

        report_path = root / "report.json"
        subprocess.run(
            [
                sys.executable,
                str(BACKEND_ROOT / "scripts" / "migrate_sqlite_to_postgres.py"),
                "--sqlite",
                str(sqlite_path),
                "--database-url",
                database_url,
                "--hours",
                "24",
                "--report",
                str(report_path),
            ],
            check=True,
            cwd=str(BACKEND_ROOT),
        )
        target = PlatformDatabase(root / "unused.sqlite3", database_url)
        with target.connect() as conn:
            assert conn.execute("SELECT COUNT(*) AS count FROM scenes").fetchone()["count"] > 0
            assert conn.execute(
                "SELECT COUNT(*) AS count FROM vehicle_state_history WHERE object_id = 'v3_target_bus_01'"
            ).fetchone()["count"] == 6
            assert conn.execute(
                "SELECT COUNT(*) AS count FROM vehicle_state_history WHERE object_id = 'ordinary_001'"
            ).fetchone()["count"] == 1
            assert conn.execute(
                "SELECT COUNT(*) AS count FROM vehicle_latest_state WHERE run_id = ?",
                (run_id,),
            ).fetchone()["count"] == 2
            assert conn.execute(
                "SELECT COUNT(*) AS count FROM perceived_object_state"
            ).fetchone()["count"] == 0
            assert conn.execute(
                "SELECT COUNT(*) AS count FROM perception_run_summaries WHERE run_id = ?",
                (run_id,),
            ).fetchone()["count"] == 1
        assert report_path.is_file()


if __name__ == "__main__":
    run_tests()
    print("sqlite to postgres migration tests passed")
