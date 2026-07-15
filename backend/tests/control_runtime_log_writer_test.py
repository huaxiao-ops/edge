from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.control_runtime_log_writer import ControlRuntimeLogPolicy, ControlRuntimeLogWriter  # noqa: E402


def test_sampling_and_critical_audit() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = Path(temp_dir) / "logs.sqlite3"

        def connect() -> sqlite3.Connection:
            conn = sqlite3.connect(str(db_path))
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS control_runtime_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    task_id INTEGER NOT NULL,
                    scene_id INTEGER,
                    kind TEXT NOT NULL,
                    sim_time_s REAL NOT NULL,
                    entity_id TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(run_id, kind, sim_time_s, entity_id)
                )
                """
            )
            return conn

        writer = ControlRuntimeLogWriter(
            connect,
            lambda value: json.dumps(value, separators=(",", ":")),
            ControlRuntimeLogPolicy(
                sample_interval_s=5.0,
                max_rows_per_tick=500,
                max_rows_per_run=10_000,
                retention_days=7,
                maintenance_interval_s=9999,
            ),
        )
        for tick in range(10):
            rows = [
                {"sim_time_s": tick, "bus_id": "bus_%02d" % index, "pair_id": "pair_%02d" % index}
                for index in range(20)
            ]
            writer.write(
                "run-1",
                7,
                3,
                {
                    "perception": rows,
                    "candidate": [{**row, "candidate_action": "monitor"} for row in rows],
                    "decision": [{**row, "issue_command": False} for row in rows],
                    "command": [{**row, "command_type": "MONITOR_ONLY"} for row in rows],
                    "execution": [
                        {
                            "sim_time_s": tick,
                            "vehicle_id": "bus_00",
                            "command_type": "SPEED_GUIDANCE_COMMAND",
                            "source_decision_id": "decision-%s" % tick,
                            "execution_status": "accepted",
                        }
                    ],
                },
            )
        with closing(connect()) as conn:
            sampled = conn.execute(
                "SELECT COUNT(*) FROM control_runtime_logs WHERE run_id='run-1' AND kind != 'execution'"
            ).fetchone()[0]
            executions = conn.execute(
                "SELECT COUNT(*) FROM control_runtime_logs WHERE run_id='run-1' AND kind = 'execution'"
            ).fetchone()[0]
        assert sampled == 160, sampled
        assert executions == 10, executions
        assert sampled + executions < 10 * 20 * 4


def test_run_cap_prunes_samples_before_commands() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = Path(temp_dir) / "logs.sqlite3"

        def connect() -> sqlite3.Connection:
            conn = sqlite3.connect(str(db_path))
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS control_runtime_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    task_id INTEGER NOT NULL,
                    scene_id INTEGER,
                    kind TEXT NOT NULL,
                    sim_time_s REAL NOT NULL,
                    entity_id TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(run_id, kind, sim_time_s, entity_id)
                )
                """
            )
            return conn

        writer = ControlRuntimeLogWriter(
            connect,
            lambda value: json.dumps(value, separators=(",", ":")),
            ControlRuntimeLogPolicy(
                sample_interval_s=5.0,
                max_rows_per_tick=50,
                max_rows_per_run=3,
                retention_days=7,
                maintenance_interval_s=10.0,
            ),
        )
        writer.write(
            "run-cap",
            8,
            4,
            {
                "perception": [
                    {"sim_time_s": 1, "vehicle_id": "bus_%s" % index}
                    for index in range(6)
                ],
                "lane_command": [
                    {"sim_time_s": 1, "vehicle_id": "bus_0", "command_id": "lane-command-1"}
                ],
            },
        )
        with closing(connect()) as conn:
            kinds = [
                row[0]
                for row in conn.execute(
                    "SELECT kind FROM control_runtime_logs WHERE run_id='run-cap' ORDER BY id"
                ).fetchall()
            ]
        assert "lane_command" in kinds, kinds
        assert len(kinds) == 3, kinds


if __name__ == "__main__":
    test_sampling_and_critical_audit()
    test_run_cap_prunes_samples_before_commands()
    print("control runtime log writer tests passed")
