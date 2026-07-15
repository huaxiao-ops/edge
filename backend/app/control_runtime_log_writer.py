from __future__ import annotations

import math
import os
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Sequence, Tuple


CRITICAL_LOG_KINDS = frozenset({"execution", "feedback", "signal_supply", "effect"})
SAMPLED_LOG_KINDS = frozenset(
    {"perception", "eta", "headway", "signal", "candidate", "decision", "command", "classification", "section_snapshot"}
)
PRUNABLE_LOG_KINDS = frozenset(
    {"perception", "eta", "headway", "signal", "candidate", "classification", "section_snapshot"}
)


def _env_float(name: str, default: float, minimum: float) -> float:
    try:
        return max(minimum, float(os.getenv(name, default)))
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int, minimum: int) -> int:
    try:
        return max(minimum, int(os.getenv(name, default)))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class ControlRuntimeLogPolicy:
    sample_interval_s: float = 5.0
    max_rows_per_tick: int = 500
    max_rows_per_run: int = 100_000
    retention_days: int = 7
    maintenance_interval_s: float = 60.0

    @classmethod
    def from_environment(cls) -> "ControlRuntimeLogPolicy":
        return cls(
            sample_interval_s=_env_float("CONTROL_LOG_SAMPLE_INTERVAL_S", 5.0, 1.0),
            max_rows_per_tick=_env_int("CONTROL_LOG_MAX_ROWS_PER_TICK", 500, 20),
            max_rows_per_run=_env_int("CONTROL_LOG_MAX_ROWS_PER_RUN", 100_000, 1_000),
            retention_days=_env_int("CONTROL_LOG_RETENTION_DAYS", 7, 1),
            maintenance_interval_s=_env_float("CONTROL_LOG_MAINTENANCE_INTERVAL_S", 60.0, 10.0),
        )


class ControlRuntimeLogWriter:
    """Compacts high-frequency algorithm traces while preserving control audit events."""

    def __init__(
        self,
        connect: Callable[[], sqlite3.Connection],
        json_dumps: Callable[[Any], str],
        policy: ControlRuntimeLogPolicy | None = None,
    ) -> None:
        self.connect = connect
        self.json_dumps = json_dumps
        self.policy = policy or ControlRuntimeLogPolicy.from_environment()
        self.lock = threading.RLock()
        self.last_maintenance_monotonic = 0.0

    def write(
        self,
        run_id: str,
        task_id: int,
        scene_id: int | None,
        log_rows: Mapping[str, Sequence[Mapping[str, Any]]],
    ) -> Dict[str, int]:
        if not run_id:
            return {"received": 0, "written": 0, "dropped": 0}
        received = sum(len(rows or ()) for rows in log_rows.values())
        prepared = self._prepare_rows(run_id, task_id, scene_id, log_rows)
        written = len(prepared)
        with self.lock, closing(self.connect()) as conn:
            with conn:
                if prepared:
                    conn.executemany(
                        """
                        INSERT INTO control_runtime_logs(
                            run_id, task_id, scene_id, kind, sim_time_s, entity_id,
                            payload_json, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(run_id, kind, sim_time_s, entity_id) DO UPDATE SET
                            payload_json = excluded.payload_json,
                            updated_at = excluded.updated_at
                        """,
                        prepared,
                    )
                self._maintain_if_due(conn, run_id)
        return {"received": received, "written": written, "dropped": max(0, received - written)}

    def _prepare_rows(
        self,
        run_id: str,
        task_id: int,
        scene_id: int | None,
        log_rows: Mapping[str, Sequence[Mapping[str, Any]]],
    ) -> List[Tuple[Any, ...]]:
        now = int(time.time() * 1000)
        critical: List[Tuple[Any, ...]] = []
        sampled: Dict[Tuple[str, float, str], Tuple[Any, ...]] = {}
        for kind, rows in log_rows.items():
            for index, raw in enumerate(rows or ()):
                row = dict(raw)
                sim_time = self._number(row.get("sim_time_s", row.get("timestamp")))
                entity_id = self._entity_id(str(kind), row, index)
                is_critical = self._is_critical(str(kind), row)
                stored_time = sim_time if is_critical else self._sample_bucket(sim_time)
                values = (
                    run_id,
                    int(task_id or 0),
                    scene_id,
                    str(kind),
                    stored_time,
                    entity_id,
                    self.json_dumps(row),
                    now,
                    now,
                )
                if is_critical:
                    critical.append(values)
                else:
                    sampled[(str(kind), stored_time, entity_id)] = values
        limit = self.policy.max_rows_per_tick
        if len(critical) >= limit:
            return critical
        return critical + list(sampled.values())[: max(0, limit - len(critical))]

    def _is_critical(self, kind: str, row: Mapping[str, Any]) -> bool:
        if kind in CRITICAL_LOG_KINDS:
            return True
        if kind in {"lane_command", "signal_command", "section_execution"}:
            return True
        if kind == "command":
            command_type = str(row.get("command_type") or row.get("kind") or "").upper()
            return command_type not in {"", "MONITOR_ONLY", "MONITOR"}
        if kind == "decision":
            return bool(row.get("issue_command") or row.get("control_action_issued"))
        return kind not in SAMPLED_LOG_KINDS

    def _sample_bucket(self, sim_time: float) -> float:
        interval = self.policy.sample_interval_s
        return round(math.floor(max(0.0, sim_time) / interval) * interval, 3)

    def _entity_id(self, kind: str, row: Mapping[str, Any], index: int) -> str:
        vehicle = row.get("bus_id") or row.get("vehicle_id") or row.get("object_id") or ""
        pair = row.get("pair_id") or ""
        action = row.get("command_type") or row.get("candidate_action") or row.get("event_type") or row.get("kind") or ""
        if kind in CRITICAL_LOG_KINDS or self._is_critical(kind, row):
            event = row.get("source_decision_id") or row.get("command_id") or row.get("feedback_id") or index
            values: Iterable[Any] = (vehicle, pair, action, event)
        else:
            values = (vehicle, pair, action or row.get("lane_id") or row.get("signal_id") or "", row.get("stage") or "")
        return ":".join(str(value) for value in values)

    def _maintain_if_due(self, conn: sqlite3.Connection, run_id: str) -> None:
        now_mono = time.monotonic()
        if now_mono - self.last_maintenance_monotonic < self.policy.maintenance_interval_s:
            return
        self.last_maintenance_monotonic = now_mono
        cutoff = int((time.time() - self.policy.retention_days * 86400) * 1000)
        conn.execute("DELETE FROM control_runtime_logs WHERE created_at < ?", (cutoff,))
        count = int(
            conn.execute("SELECT COUNT(*) FROM control_runtime_logs WHERE run_id = ?", (run_id,)).fetchone()[0]
        )
        excess = max(0, count - self.policy.max_rows_per_run)
        if not excess:
            return
        placeholders = ",".join("?" for _ in PRUNABLE_LOG_KINDS)
        conn.execute(
            """
            DELETE FROM control_runtime_logs
            WHERE id IN (
                SELECT id FROM control_runtime_logs
                WHERE run_id = ? AND kind IN (%s)
                ORDER BY id ASC
                LIMIT ?
            )
            """ % placeholders,
            (run_id, *sorted(PRUNABLE_LOG_KINDS), excess),
        )

    @staticmethod
    def _number(value: Any) -> float:
        try:
            return round(float(value or 0.0), 3)
        except (TypeError, ValueError):
            return 0.0
