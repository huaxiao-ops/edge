from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.store import PERCEPTION_MAINTENANCE_INTERVAL_MS, PlatformStore


def run_tests() -> None:
    database_url = os.environ.get("CLAWTLC_TEST_DATABASE_URL", "").strip()
    if not database_url:
        raise SystemExit("CLAWTLC_TEST_DATABASE_URL is required")
    with tempfile.TemporaryDirectory(prefix="clawtlc-postgres-test-") as temp:
        root = Path(temp)
        store = PlatformStore(
            db_path=root / "unused.sqlite3",
            static_root=Path(__file__).resolve().parents[2] / "frontend" / "public",
            upload_root=root / "uploads",
            database_url=database_url,
        )
        assert store.database_backend == "postgresql"
        assert store.storage_status()["database"]["ok"] is True
        record = store.upsert_result_record(
            {
                "resultId": "postgres-integration-result",
                "kind": "integration",
                "status": "done",
                "summary": "PostgreSQL JSONB integration",
                "metadata": {"database": "postgresql", "nested": {"ok": True}},
            }
        )
        assert record["metadata"]["nested"]["ok"] is True
        timestamp = int(time.time() * 1000)
        integration_run_id = "postgres-integration-run-%s" % timestamp
        store.database.ensure_perception_history_partitions(timestamp)
        with store.connect() as conn:
            conn.execute(
                """
                INSERT INTO perceived_event(
                    run_id, scene_id, task_id, sim_time_s, event_id,
                    payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    integration_run_id,
                    1,
                    None,
                    1.0,
                    "postgres-integration-event",
                    '{"eventKind":"enter"}',
                    timestamp,
                    timestamp,
                ),
            )
        events = store._perceived_event_payloads_until(integration_run_id, 1.0)
        assert events and events[0]["eventKind"] == "enter"

        task = store.create_control_task(
            {
                "typeName": "进出站保障",
                "algoKey": "station-priority-control",
                "sceneId": 1,
                "paramPreset": "进出站保障默认",
                "parameterValues": {},
            }
        )
        store.delete_control_task(int(task["id"]))
        assert store.get_control_task(int(task["id"])) is None

        store.database.ensure_vehicle_history_partition(timestamp)
        with store.connect() as conn:
            partitions = conn.execute(
                """
                SELECT COUNT(*) AS count
                FROM pg_inherits
                JOIN pg_class parent ON pg_inherits.inhparent = parent.oid
                WHERE parent.relname IN (
                    'vehicle_state_history',
                    'perceived_lane_state',
                    'perceived_event',
                    'perceived_signal_state'
                )
                """
            ).fetchone()["count"]
        assert int(partitions) >= 4

        old_timestamp = timestamp - 25 * 3_600_000
        store.database.ensure_vehicle_history_partition(old_timestamp)
        suffix = time.strftime("%Y%m%d%H", time.gmtime(old_timestamp / 1000.0))
        partition_name = "vehicle_state_history_%s" % suffix
        lock_conn = store.connect()
        try:
            lock_conn.execute("LOCK TABLE %s IN ACCESS SHARE MODE" % partition_name)
            started = time.monotonic()
            store._maintain_perception_storage(timestamp)
            assert time.monotonic() - started < 5
            maintenance = store.storage_status()["maintenance"]
            assert maintenance["status"] == "error"
            assert "lock timeout" in str((maintenance.get("detail") or {}).get("error") or "").lower()
        finally:
            lock_conn.rollback()
            lock_conn.close()

        store._maintain_perception_storage(timestamp + PERCEPTION_MAINTENANCE_INTERVAL_MS + 1)
        with store.connect() as conn:
            remaining = conn.execute(
                "SELECT to_regclass(?) AS partition_name",
                ("public.%s" % partition_name,),
            ).fetchone()["partition_name"]
        assert remaining is None


if __name__ == "__main__":
    run_tests()
    print("postgres repository integration tests passed")
