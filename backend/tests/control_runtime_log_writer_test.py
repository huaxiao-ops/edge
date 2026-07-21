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


SCHEMA = """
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
);
CREATE TABLE IF NOT EXISTS control_runtime_diagnostics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    task_id INTEGER NOT NULL,
    scene_id INTEGER,
    kind TEXT NOT NULL,
    sim_time_s REAL NOT NULL,
    entity_id TEXT NOT NULL DEFAULT '',
    state_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS control_run_summaries (
    run_id TEXT PRIMARY KEY,
    task_id INTEGER NOT NULL,
    scene_id INTEGER,
    status TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    stopped_at INTEGER,
    sim_time_s REAL NOT NULL DEFAULT 0,
    audit_count INTEGER NOT NULL DEFAULT 0,
    diagnostic_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    summary_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
"""


def make_writer(path: Path, heartbeat_s: float = 30.0) -> tuple[ControlRuntimeLogWriter, object]:
    def connect() -> sqlite3.Connection:
        conn = sqlite3.connect(str(path))
        conn.executescript(SCHEMA)
        return conn

    writer = ControlRuntimeLogWriter(
        connect,
        lambda value: json.dumps(value, separators=(",", ":")),
        ControlRuntimeLogPolicy(
            diagnostic_heartbeat_s=heartbeat_s,
            max_rows_per_tick=500,
            diagnostics_retention_hours=72,
        ),
    )
    return writer, connect


def test_semantic_diagnostics_and_critical_audit() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        writer, connect = make_writer(Path(temp_dir) / "logs.sqlite3")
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
                    "candidate": [{**row, "candidate_action": "monitor", "candidate_feasible": False} for row in rows],
                    "decision": [{**row, "issue_command": False, "selected_action": "monitor_only"} for row in rows],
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
            audits = conn.execute("SELECT COUNT(*) FROM control_runtime_logs WHERE run_id='run-1'").fetchone()[0]
            diagnostics = conn.execute("SELECT COUNT(*) FROM control_runtime_diagnostics WHERE run_id='run-1'").fetchone()[0]
            summary = conn.execute("SELECT * FROM control_run_summaries WHERE run_id='run-1'").fetchone()
        assert audits == 10, audits
        assert diagnostics == 60, diagnostics
        assert summary[7] == 10, summary
        assert summary[8] == 60, summary
        assert summary[9] == 740, summary


def test_heartbeat_and_selected_chain_are_preserved() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        writer, connect = make_writer(Path(temp_dir) / "logs.sqlite3", heartbeat_s=30.0)
        base = {
            "bus_id": "bus_01",
            "pair_id": "pair_01",
            "candidate_action": "signal_request_only",
            "candidate_feasible": False,
            "reason": "outside_window",
        }
        for sim_time in (0.0, 10.0, 29.0, 30.0):
            writer.write("run-heartbeat", 8, 4, {"candidate": [{**base, "sim_time_s": sim_time}]})
        selected = {
            **base,
            "sim_time_s": 31.0,
            "candidate_feasible": True,
            "source_decision_id": "decision-31",
        }
        writer.write(
            "run-heartbeat",
            8,
            4,
            {
                "candidate": [selected],
                "decision": [
                    {
                        "sim_time_s": 31.0,
                        "pair_id": "pair_01",
                        "source_decision_id": "decision-31",
                        "chosen_action": "signal_request_only",
                        "issue_command": True,
                    }
                ],
                "command": [{"sim_time_s": 31.0, "bus_id": "bus_01", "command_type": "SIGNAL_PRIORITY_REQUEST"}],
                "signal_supply": [{"sim_time_s": 31.0, "event_type": "PRIORITY_EXTENSION"}],
            },
        )
        writer.finalize_run("run-heartbeat", 8, 4, status="completed", sim_time_s=31.0, summary={"ok": True})
        with closing(connect()) as conn:
            diagnostic_times = [
                row[0]
                for row in conn.execute(
                    "SELECT sim_time_s FROM control_runtime_diagnostics WHERE run_id='run-heartbeat' ORDER BY sim_time_s"
                )
            ]
            audit_kinds = {
                row[0]
                for row in conn.execute(
                    "SELECT kind FROM control_runtime_logs WHERE run_id='run-heartbeat'"
                )
            }
            summary = conn.execute(
                "SELECT status, stopped_at, summary_json FROM control_run_summaries WHERE run_id='run-heartbeat'"
            ).fetchone()
        assert diagnostic_times == [0.0, 30.0], diagnostic_times
        assert audit_kinds == {"candidate", "decision", "command", "signal_supply"}, audit_kinds
        assert summary[0] == "completed" and summary[1] is not None
        assert json.loads(summary[2]) == {"ok": True}


def test_source_decision_id_alone_does_not_make_candidate_permanent() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        writer, connect = make_writer(Path(temp_dir) / "logs.sqlite3")
        writer.write(
            "run-monitor",
            9,
            5,
            {
                "candidate": [
                    {
                        "sim_time_s": 1.0,
                        "pair_id": "pair_01",
                        "rear_bus_id": "bus_02",
                        "candidate_action": "signal_request_only",
                        "source_decision_id": "1.0:pair_01:monitor",
                        "candidate_feasible": False,
                        "reason": "pair_not_predicted_late",
                    }
                ],
                "decision": [
                    {
                        "sim_time_s": 1.0,
                        "pair_id": "pair_01",
                        "source_decision_id": "1.0:pair_01:monitor",
                        "chosen_action": "monitor_only",
                        "issue_command": False,
                    }
                ],
            },
        )
        with closing(connect()) as conn:
            audits = conn.execute("SELECT COUNT(*) FROM control_runtime_logs").fetchone()[0]
            diagnostics = conn.execute("SELECT COUNT(*) FROM control_runtime_diagnostics").fetchone()[0]
        assert audits == 0, audits
        assert diagnostics == 2, diagnostics


def test_stable_heartbeats_are_batched_by_kind() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        writer, connect = make_writer(Path(temp_dir) / "logs.sqlite3", heartbeat_s=30.0)
        for sim_time in (0.0, 30.0):
            writer.write(
                "run-batch",
                10,
                5,
                {
                    "candidate": [
                        {
                            "sim_time_s": sim_time,
                            "pair_id": "pair_%02d" % index,
                            "rear_bus_id": "bus_%02d" % index,
                            "candidate_action": "monitor",
                            "candidate_feasible": False,
                            "reason": "stable",
                        }
                        for index in range(20)
                    ]
                },
            )
        with closing(connect()) as conn:
            rows = conn.execute(
                "SELECT entity_id, payload_json FROM control_runtime_diagnostics WHERE run_id='run-batch' ORDER BY id"
            ).fetchall()
        assert len(rows) == 21, len(rows)
        heartbeat = json.loads(rows[-1][1])
        assert rows[-1][0].startswith("heartbeat:")
        assert heartbeat["diagnosticHeartbeat"] is True
        assert len(heartbeat["rows"]) == 20


if __name__ == "__main__":
    test_semantic_diagnostics_and_critical_audit()
    test_heartbeat_and_selected_chain_are_preserved()
    test_source_decision_id_alone_does_not_make_candidate_permanent()
    test_stable_heartbeats_are_batched_by_kind()
    print("control runtime log writer tests passed")
