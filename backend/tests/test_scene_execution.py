from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
import sys

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scene_execution import SceneExecutionRepository, SceneScheduler


class _Bus:
    def __init__(self) -> None:
        self.executions = []

    def acquire_scheduler_lease(self, owner_id: str) -> bool:
        return True

    def publish_execution(self, execution: dict) -> None:
        self.executions.append(execution)

    def latest_liveness(self, scene_id: int) -> dict:
        return {}


class SceneExecutionSchedulerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.path = Path(self.tempdir.name) / "scene-execution.sqlite3"

        @contextmanager
        def connect():
            conn = sqlite3.connect(self.path)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

        self.connect = connect
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE scene_execution_sessions (
                    execution_id TEXT PRIMARY KEY, scene_id INTEGER NOT NULL, status TEXT NOT NULL,
                    requested_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, speed_rate REAL NOT NULL,
                    token_cost REAL NOT NULL, owner_id TEXT NOT NULL DEFAULT '', runner_slot INTEGER,
                    execution_epoch INTEGER NOT NULL DEFAULT 0, run_id TEXT NOT NULL DEFAULT '',
                    message TEXT NOT NULL DEFAULT '', first_frame_persisted_at INTEGER,
                    last_persisted_sequence INTEGER NOT NULL DEFAULT 0
                )
                """
            )
        self.repository = SceneExecutionRepository(self.connect)
        self.bus = _Bus()

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_four_slots_are_unique_and_fifth_stays_queued(self) -> None:
        for scene_id in range(1, 6):
            self.repository.request(scene_id, 2.0)
        scheduler = SceneScheduler(self.repository, self.bus, capacity_tokens=4, runner_count=4)

        assigned = scheduler.tick()

        self.assertEqual(4, len(assigned))
        self.assertEqual({0, 1, 2, 3}, {item.runner_slot for item in assigned})
        fifth = self.repository.active_for_scene(5)
        self.assertIsNotNone(fifth)
        self.assertEqual("queued", fifth.status)

        self.repository.update(assigned[0].execution_id, "stopped", message="test release")
        assigned_after_release = scheduler.tick()
        self.assertEqual(1, len(assigned_after_release))
        self.assertEqual(5, assigned_after_release[0].scene_id)
        self.assertNotIn(assigned_after_release[0].runner_slot, {item.runner_slot for item in assigned[1:]})

    def test_four_x_rate_consumes_two_capacity_tokens(self) -> None:
        for scene_id in range(1, 4):
            self.repository.request(scene_id, 4.0)
        scheduler = SceneScheduler(self.repository, self.bus, capacity_tokens=4, runner_count=4)

        assigned = scheduler.tick()

        self.assertEqual(2, len(assigned))
        self.assertEqual([1, 2], [item.scene_id for item in assigned])
        self.assertEqual("queued", self.repository.active_for_scene(3).status)

    def test_one_x_rate_uses_half_a_token(self) -> None:
        for scene_id in range(1, 5):
            self.repository.request(scene_id, 1.0)
        scheduler = SceneScheduler(self.repository, self.bus, capacity_tokens=2, runner_count=4)

        assigned = scheduler.tick()

        self.assertEqual(4, len(assigned))
        self.assertTrue(all(item.token_cost == 0.5 for item in assigned))


if __name__ == "__main__":
    unittest.main()
