from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Sequence, Tuple


AUDIT_LOG_KINDS = frozenset(
    {
        "execution",
        "feedback",
        "signal_supply",
        "effect",
        "lane_command",
        "signal_command",
        "section_execution",
    }
)
DIAGNOSTIC_LOG_KINDS = frozenset({"candidate", "decision", "command", "classification", "section_snapshot"})
REDUNDANT_LOG_KINDS = frozenset({"perception", "eta", "headway", "signal"})
SEMANTIC_FIELDS = {
    "candidate": (
        "pair_id",
        "front_bus_id",
        "rear_bus_id",
        "rear_stage",
        "predicted_status",
        "action_type",
        "candidate_action",
        "feasible",
        "candidate_feasible",
        "reason",
    ),
    "decision": (
        "pair_id",
        "front_bus_id",
        "rear_bus_id",
        "predicted_status",
        "selected_action",
        "chosen_action",
        "issue_command",
        "control_action_issued",
        "memory_locked",
        "reason",
        "decision_reason",
    ),
    "command": (
        "pair_id",
        "bus_id",
        "vehicle_id",
        "command_type",
        "status",
        "reason",
    ),
    "classification": ("pair_id", "bus_id", "vehicle_id", "status", "stage", "classification"),
    "section_snapshot": ("tracked_count", "completed_count", "vehicle_count", "lane_count", "run_status"),
}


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


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class ControlRuntimeLogPolicy:
    diagnostic_heartbeat_s: float = 30.0
    max_rows_per_tick: int = 500
    diagnostics_retention_hours: int = 72

    @classmethod
    def from_environment(cls) -> "ControlRuntimeLogPolicy":
        return cls(
            diagnostic_heartbeat_s=_env_float("CONTROL_DIAGNOSTIC_HEARTBEAT_S", 30.0, 5.0),
            max_rows_per_tick=_env_int("CONTROL_LOG_MAX_ROWS_PER_TICK", 500, 20),
            diagnostics_retention_hours=_env_int("CONTROL_DIAGNOSTIC_RETENTION_HOURS", 72, 24),
        )


class ControlRuntimeLogWriter:
    """Routes semantic diagnostics and durable control audit events to separate stores."""

    def __init__(
        self,
        connect: Callable[[], sqlite3.Connection],
        json_dumps: Callable[[Any], str],
        policy: ControlRuntimeLogPolicy | None = None,
        ensure_diagnostic_partition: Callable[[int], None] | None = None,
    ) -> None:
        self.connect = connect
        self.json_dumps = json_dumps
        self.policy = policy or ControlRuntimeLogPolicy.from_environment()
        self.ensure_diagnostic_partition = ensure_diagnostic_partition
        self.lock = threading.RLock()
        self._diagnostic_state: Dict[Tuple[str, str, str], Tuple[str, float]] = {}
        self._started_at = int(time.time() * 1000)
        self._metrics = {
            "received": 0,
            "auditWritten": 0,
            "diagnosticWritten": 0,
            "auditPayloadBytes": 0,
            "diagnosticPayloadBytes": 0,
            "skipped": 0,
            "lastWriteAt": 0,
        }

    def write(
        self,
        run_id: str,
        task_id: int,
        scene_id: int | None,
        log_rows: Mapping[str, Sequence[Mapping[str, Any]]],
    ) -> Dict[str, int]:
        if not run_id:
            return {"received": 0, "written": 0, "auditWritten": 0, "diagnosticWritten": 0, "dropped": 0}
        now = int(time.time() * 1000)
        received = sum(len(rows or ()) for rows in log_rows.values())
        audits: Dict[Tuple[str, float, str], Tuple[Any, ...]] = {}
        diagnostics: List[Tuple[Any, ...]] = []
        heartbeat_groups: Dict[Tuple[str, float], List[Dict[str, Any]]] = {}
        skipped = 0
        max_sim_time = 0.0
        selected_candidates = self._selected_candidate_keys(log_rows)

        with self.lock:
            for kind_value, rows in log_rows.items():
                kind = str(kind_value)
                for index, raw in enumerate(rows or ()):
                    row = dict(raw)
                    sim_time = self._number(row.get("sim_time_s", row.get("timestamp")))
                    max_sim_time = max(max_sim_time, sim_time)
                    audit = self._is_audit(kind, row, selected_candidates)
                    entity_id = self._entity_id(kind, row, index, audit=audit)
                    if kind in REDUNDANT_LOG_KINDS:
                        skipped += 1
                        continue
                    if audit:
                        audits[(kind, sim_time, entity_id)] = (
                            run_id,
                            int(task_id or 0),
                            scene_id,
                            kind,
                            sim_time,
                            entity_id,
                            self.json_dumps(row),
                            now,
                            now,
                        )
                        continue
                    if kind not in DIAGNOSTIC_LOG_KINDS:
                        audits[(kind, sim_time, entity_id)] = (
                            run_id,
                            int(task_id or 0),
                            scene_id,
                            kind,
                            sim_time,
                            entity_id,
                            self.json_dumps(row),
                            now,
                            now,
                        )
                        continue
                    state_hash = self._state_hash(kind, row)
                    state_key = (run_id, kind, entity_id)
                    previous = self._diagnostic_state.get(state_key)
                    heartbeat_due = previous is None or sim_time < previous[1] or sim_time - previous[1] >= self.policy.diagnostic_heartbeat_s
                    if previous is not None and previous[0] == state_hash and not heartbeat_due:
                        skipped += 1
                        continue
                    self._diagnostic_state[state_key] = (state_hash, sim_time)
                    if previous is not None and previous[0] == state_hash:
                        heartbeat_groups.setdefault((kind, sim_time), []).append(
                            {
                                "entityId": entity_id,
                                "payload": self._heartbeat_payload(kind, row, sim_time),
                            }
                        )
                        continue
                    diagnostics.append(
                        (
                            run_id,
                            int(task_id or 0),
                            scene_id,
                            kind,
                            sim_time,
                            entity_id,
                            state_hash,
                            self.json_dumps(row),
                            now,
                            now,
                        )
                    )

            for (kind, sim_time), heartbeat_rows in heartbeat_groups.items():
                heartbeat_payload = {"diagnosticHeartbeat": True, "rows": heartbeat_rows}
                heartbeat_hash = hashlib.sha256(
                    json.dumps(heartbeat_payload, ensure_ascii=True, sort_keys=True, default=str).encode("utf-8")
                ).hexdigest()[:24]
                diagnostics.append(
                    (
                        run_id,
                        int(task_id or 0),
                        scene_id,
                        kind,
                        sim_time,
                        "heartbeat:%s" % sim_time,
                        heartbeat_hash,
                        self.json_dumps(heartbeat_payload),
                        now,
                        now,
                    )
                )

            audit_rows = list(audits.values())
            diagnostic_limit = max(0, self.policy.max_rows_per_tick - len(audit_rows))
            if len(diagnostics) > diagnostic_limit:
                skipped += len(diagnostics) - diagnostic_limit
                diagnostics = diagnostics[:diagnostic_limit]
            if diagnostics and self.ensure_diagnostic_partition is not None:
                self.ensure_diagnostic_partition(now)
            with closing(self.connect()) as conn:
                with conn:
                    if audit_rows:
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
                            audit_rows,
                        )
                    if diagnostics:
                        conn.executemany(
                            """
                            INSERT INTO control_runtime_diagnostics(
                                run_id, task_id, scene_id, kind, sim_time_s, entity_id,
                                state_hash, payload_json, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            diagnostics,
                        )
                    self._update_run_summary(
                        conn,
                        run_id,
                        int(task_id or 0),
                        scene_id,
                        max_sim_time,
                        len(audit_rows),
                        len(diagnostics),
                        skipped,
                        now,
                    )
            self._metrics["received"] += received
            self._metrics["auditWritten"] += len(audit_rows)
            self._metrics["diagnosticWritten"] += len(diagnostics)
            self._metrics["auditPayloadBytes"] += sum(len(str(row[6]).encode("utf-8")) for row in audit_rows)
            self._metrics["diagnosticPayloadBytes"] += sum(len(str(row[7]).encode("utf-8")) for row in diagnostics)
            self._metrics["skipped"] += skipped
            self._metrics["lastWriteAt"] = now

        written = len(audit_rows) + len(diagnostics)
        return {
            "received": received,
            "written": written,
            "auditWritten": len(audit_rows),
            "diagnosticWritten": len(diagnostics),
            "dropped": skipped,
        }

    def finalize_run(
        self,
        run_id: str,
        task_id: int,
        scene_id: int | None,
        *,
        status: str,
        sim_time_s: float = 0.0,
        summary: Mapping[str, Any] | None = None,
    ) -> None:
        if not run_id:
            return
        now = int(time.time() * 1000)
        with self.lock, closing(self.connect()) as conn:
            with conn:
                conn.execute(
                    """
                    INSERT INTO control_run_summaries(
                        run_id, task_id, scene_id, status, started_at, stopped_at,
                        sim_time_s, audit_count, diagnostic_count, skipped_count,
                        summary_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, 0, ?, ?, ?)
                    ON CONFLICT(run_id) DO UPDATE SET
                        status = excluded.status,
                        stopped_at = excluded.stopped_at,
                        sim_time_s = CASE WHEN excluded.sim_time_s > control_run_summaries.sim_time_s
                            THEN excluded.sim_time_s ELSE control_run_summaries.sim_time_s END,
                        summary_json = excluded.summary_json,
                        updated_at = excluded.updated_at
                    """,
                    (
                        run_id,
                        int(task_id or 0),
                        scene_id,
                        str(status or "completed"),
                        now,
                        now,
                        self._number(sim_time_s),
                        self.json_dumps(dict(summary or {})),
                        now,
                        now,
                    ),
                )
        self._diagnostic_state = {key: value for key, value in self._diagnostic_state.items() if key[0] != run_id}

    def status(self) -> Dict[str, Any]:
        with self.lock:
            elapsed_s = max(1.0, (int(time.time() * 1000) - self._started_at) / 1000.0)
            metrics = dict(self._metrics)
        total_written = int(metrics["auditWritten"]) + int(metrics["diagnosticWritten"])
        total_payload_bytes = int(metrics["auditPayloadBytes"]) + int(metrics["diagnosticPayloadBytes"])
        return {
            **metrics,
            "sampleWindowS": round(elapsed_s, 1),
            "projectionReady": elapsed_s >= 60.0,
            "diagnosticHeartbeatS": self.policy.diagnostic_heartbeat_s,
            "diagnosticsRetentionHours": self.policy.diagnostics_retention_hours,
            "rowsPerSecond": round(total_written / elapsed_s, 3),
            "projectedRowsPerDay": round(total_written / elapsed_s * 86400),
            "payloadBytesPerSecond": round(total_payload_bytes / elapsed_s, 1),
            "projectedPayloadBytesPerDay": round(total_payload_bytes / elapsed_s * 86400),
        }

    def diagnostic_cutoff_ms(self, timestamp: int | None = None) -> int:
        current = int(timestamp or time.time() * 1000)
        return current - self.policy.diagnostics_retention_hours * 3_600_000

    @staticmethod
    def _selected_candidate_keys(
        log_rows: Mapping[str, Sequence[Mapping[str, Any]]],
    ) -> set[Tuple[str, str, str]]:
        selected: set[Tuple[str, str, str]] = set()
        for raw in log_rows.get("decision", ()) or ():
            row = dict(raw)
            if not (_truthy(row.get("issue_command")) or _truthy(row.get("control_action_issued"))):
                continue
            decision_id = str(row.get("source_decision_id") or row.get("decision_id") or "")
            pair_id = str(row.get("pair_id") or "")
            action = str(row.get("chosen_action") or row.get("selected_action") or "")
            if decision_id and action:
                selected.add((decision_id, pair_id, action))
        return selected

    def _is_audit(
        self,
        kind: str,
        row: Mapping[str, Any],
        selected_candidates: set[Tuple[str, str, str]] | None = None,
    ) -> bool:
        if kind in AUDIT_LOG_KINDS:
            return True
        if kind == "candidate":
            candidate_key = (
                str(row.get("source_decision_id") or row.get("decision_id") or ""),
                str(row.get("pair_id") or ""),
                str(row.get("candidate_action") or row.get("action_type") or ""),
            )
            return bool(selected_candidates and candidate_key in selected_candidates)
        if kind == "command":
            command_type = str(row.get("command_type") or row.get("kind") or "").upper()
            return command_type not in {"", "MONITOR_ONLY", "MONITOR"}
        if kind == "decision":
            return _truthy(row.get("issue_command")) or _truthy(row.get("control_action_issued"))
        return False

    def _state_hash(self, kind: str, row: Mapping[str, Any]) -> str:
        fields = SEMANTIC_FIELDS.get(kind) or tuple(sorted(row))
        semantic = {field: row.get(field) for field in fields if field in row}
        encoded = json.dumps(semantic, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def _heartbeat_payload(kind: str, row: Mapping[str, Any], sim_time: float) -> Dict[str, Any]:
        fields_by_kind = {
            "candidate": (
                "pair_id",
                "front_bus_id",
                "rear_bus_id",
                "rear_stage",
                "predicted_status",
                "candidate_action",
                "candidate_feasible",
                "reason",
            ),
            "decision": (
                "pair_id",
                "front_bus_id",
                "rear_bus_id",
                "predicted_status",
                "chosen_action",
                "issue_command",
                "memory_locked",
                "decision_reason",
            ),
            "command": ("pair_id", "bus_id", "vehicle_id", "command_type", "status", "reason"),
            "classification": ("pair_id", "bus_id", "vehicle_id", "status", "stage", "classification"),
            "section_snapshot": ("tracked_count", "completed_count", "vehicle_count", "lane_count", "run_status"),
        }
        fields = fields_by_kind.get(kind, SEMANTIC_FIELDS.get(kind) or ())
        payload = {field: row.get(field) for field in fields if field in row}
        if kind == "candidate":
            payload.setdefault("candidate_action", row.get("action_type"))
            payload.setdefault("candidate_feasible", row.get("feasible"))
        elif kind == "decision":
            payload.setdefault("chosen_action", row.get("selected_action"))
            payload.setdefault("issue_command", row.get("control_action_issued"))
            payload.setdefault("decision_reason", row.get("reason"))
        payload["sim_time_s"] = sim_time
        return payload

    def _entity_id(self, kind: str, row: Mapping[str, Any], index: int, *, audit: bool = False) -> str:
        vehicle = row.get("bus_id") or row.get("vehicle_id") or row.get("object_id") or ""
        pair = row.get("pair_id") or ""
        action = row.get("command_type") or row.get("candidate_action") or row.get("event_type") or row.get("kind") or ""
        if audit:
            event = row.get("source_decision_id") or row.get("command_id") or row.get("feedback_id") or index
            values: Iterable[Any] = (vehicle, pair, action, event)
        else:
            values = (vehicle, pair, action or row.get("lane_id") or row.get("signal_id") or "", row.get("stage") or row.get("rear_stage") or "")
        return ":".join(str(value) for value in values)

    def _update_run_summary(
        self,
        conn: sqlite3.Connection,
        run_id: str,
        task_id: int,
        scene_id: int | None,
        sim_time_s: float,
        audit_count: int,
        diagnostic_count: int,
        skipped_count: int,
        now: int,
    ) -> None:
        conn.execute(
            """
            INSERT INTO control_run_summaries(
                run_id, task_id, scene_id, status, started_at, stopped_at,
                sim_time_s, audit_count, diagnostic_count, skipped_count,
                summary_json, created_at, updated_at
            ) VALUES (?, ?, ?, 'running', ?, NULL, ?, ?, ?, ?, '{}', ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                sim_time_s = CASE WHEN excluded.sim_time_s > control_run_summaries.sim_time_s
                    THEN excluded.sim_time_s ELSE control_run_summaries.sim_time_s END,
                audit_count = control_run_summaries.audit_count + excluded.audit_count,
                diagnostic_count = control_run_summaries.diagnostic_count + excluded.diagnostic_count,
                skipped_count = control_run_summaries.skipped_count + excluded.skipped_count,
                updated_at = excluded.updated_at
            """,
            (
                run_id,
                task_id,
                scene_id,
                now,
                self._number(sim_time_s),
                audit_count,
                diagnostic_count,
                skipped_count,
                now,
                now,
            ),
        )

    @staticmethod
    def _number(value: Any) -> float:
        try:
            return round(float(value or 0.0), 3)
        except (TypeError, ValueError):
            return 0.0
