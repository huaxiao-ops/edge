from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.store import PlatformStore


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
        store.database.ensure_vehicle_history_partition(timestamp)
        store.database.ensure_perception_history_partitions(timestamp)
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


if __name__ == "__main__":
    run_tests()
    print("postgres repository integration tests passed")
