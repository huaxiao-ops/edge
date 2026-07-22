from __future__ import annotations

import math
import statistics
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional


STATION_CHECKPOINTS = (
    ("upstream_arrival", "上游站到达", "eta_upstream_stop_arrival_s", "upstream_stop_arrival_time_s"),
    ("upstream_departure", "上游站离开", "eta_upstream_stop_departure_s", "upstream_stop_departure_time_s"),
    ("j9_stopline", "J9 停止线", "eta_stopline_s", "actual_stopline_time_s"),
    ("j9_clearance", "J9 冲突区清空", "eta_clearance_s", "actual_clearance_time_s"),
    ("downstream_arrival", "下游虚拟站到达", "eta_j9_downstream_stop_s", "actual_downstream_arrival_s"),
)
SECTION_CHECKPOINTS = (
    ("j11_entry", "J11 检测入口"),
    ("j12_approach", "J12 进口道"),
    ("j12_stopline", "J12 停止线"),
    ("j12_clearance", "J12 清空"),
    ("downstream_evaluation", "下游评估点"),
)
SAMPLE_INTERVAL_S = 5.0
DETAIL_RETENTION_MS = 30 * 24 * 60 * 60 * 1000


def _number(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _percentile(values: List[float], percentile: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percentile
    low = int(math.floor(position))
    high = int(math.ceil(position))
    if low == high:
        return ordered[low]
    weight = position - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


@dataclass
class EvaluationSession:
    run_id: str
    task_id: int
    scene_id: int
    algorithm_key: str
    eta_source: str
    checkpoint_version: str
    expected_bus_ids: set[str]
    parameters: Dict[str, Any] = field(default_factory=dict)
    punctuality: Dict[str, Any] = field(default_factory=dict)
    last_sample_bucket: Dict[str, tuple[int, int]] = field(default_factory=dict)
    high_frequency_until_s: Dict[str, float] = field(default_factory=dict)
    last_semantic_state: Dict[str, tuple[str, str]] = field(default_factory=dict)
    seen_trigger_tokens: set[str] = field(default_factory=set)
    actuals: Dict[tuple[str, str], float] = field(default_factory=dict)


class ControlEvaluationManager:
    def __init__(
        self,
        connect: Callable[[], Any],
        json_dumps: Callable[[Any], str],
        json_loads: Callable[[Any, Any], Any],
        now_ms: Callable[[], int],
        ensure_checkpoint_partition: Optional[Callable[[int], None]] = None,
    ) -> None:
        self.connect = connect
        self.json_dumps = json_dumps
        self.json_loads = json_loads
        self.now_ms = now_ms
        self.ensure_checkpoint_partition = ensure_checkpoint_partition
        self.lock = threading.RLock()
        self.sessions: Dict[str, EvaluationSession] = {}

    def recover_interrupted_runs(self) -> int:
        now = self.now_ms()
        with self.connect() as conn:
            cursor = conn.execute(
                """
                UPDATE control_run_evaluations
                SET status = 'interrupted', complete = ?, stopped_at = COALESCE(stopped_at, ?), updated_at = ?
                WHERE status = 'running'
                """,
                (False, now, now),
            )
        with self.lock:
            self.sessions.clear()
        return int(getattr(cursor, "rowcount", 0) or 0)

    def start_run(
        self,
        *,
        run_id: str,
        task: Mapping[str, Any],
        manifest: Mapping[str, Any],
        parameter_values: Mapping[str, Any],
        parameter_preset: str,
        fingerprint: str,
        expected_bus_ids: Iterable[str],
        experiment_id: str = "",
        variant_id: str = "",
    ) -> None:
        evaluation = manifest.get("evaluation") if isinstance(manifest.get("evaluation"), dict) else {}
        eta_source = str(evaluation.get("etaSource") or "none")
        checkpoint_version = str(evaluation.get("checkpointVersion") or "control-checkpoints-v1")
        punctuality = dict(evaluation.get("punctuality") or {}) if isinstance(evaluation.get("punctuality"), dict) else {}
        fields = manifest.get("parameterFields") if isinstance(manifest.get("parameterFields"), list) else []
        metadata = [
            {
                "key": str(item.get("key") or ""),
                "label": str(item.get("label") or item.get("key") or ""),
                "description": str(item.get("description") or ""),
                "unit": str(item.get("unit") or ""),
                "min": item.get("min"),
                "max": item.get("max"),
                "step": item.get("step"),
                "value": parameter_values.get(str(item.get("key") or "")),
            }
            for item in fields
            if isinstance(item, dict) and item.get("key")
        ]
        now = self.now_ms()
        if self.ensure_checkpoint_partition:
            self.ensure_checkpoint_partition(now)
        expected = {str(item) for item in expected_bus_ids if str(item)}
        session = EvaluationSession(
            run_id=str(run_id),
            task_id=int(task.get("id") or 0),
            scene_id=int(task.get("sceneId") or 0),
            algorithm_key=str(task.get("algoKey") or ""),
            eta_source=eta_source,
            checkpoint_version=checkpoint_version,
            expected_bus_ids=expected,
            parameters=dict(parameter_values),
            punctuality=punctuality,
        )
        with self.lock:
            self.sessions[str(run_id)] = session
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO control_run_evaluations(
                    run_id, task_id, scene_id, algorithm_key, algorithm_version,
                    status, complete, eta_source, checkpoint_version, sumo_fingerprint,
                    experiment_id, variant_id, parameter_preset, parameter_json,
                    parameter_metadata_json, expected_bus_ids_json, metrics_json,
                    evidence_json, started_at, stopped_at, sim_time_s, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'running', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, ?, ?)
                ON CONFLICT(run_id) DO NOTHING
                """,
                (
                    str(run_id), int(task.get("id") or 0), int(task.get("sceneId") or 0),
                    str(task.get("algoKey") or ""), str(manifest.get("version") or ""),
                    False, eta_source, checkpoint_version, str(fingerprint or ""),
                    str(experiment_id or "") or None, str(variant_id or "") or None,
                    str(parameter_preset or ""), self.json_dumps(dict(parameter_values)),
                    self.json_dumps(metadata), self.json_dumps(sorted(expected)),
                    self.json_dumps({}), self.json_dumps({"punctuality": punctuality}), now, now, now,
                ),
            )

    def _session(self, run_id: str) -> Optional[EvaluationSession]:
        run_id = str(run_id)
        with self.lock:
            cached = self.sessions.get(run_id)
        if cached:
            return cached

        # Control ticks can arrive from a different runtime context than the
        # request that started the run. Rehydrate the small mutable cursor from
        # PostgreSQL instead of silently dropping ETA samples.
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM control_run_evaluations WHERE run_id = ? AND status = 'running'",
                (run_id,),
            ).fetchone()
            if not row:
                return None
            actual_rows = conn.execute(
                """
                SELECT bus_id, checkpoint_key, actual_arrival_sim_time_s
                FROM control_checkpoint_results WHERE run_id = ?
                """,
                (run_id,),
            ).fetchall()
            sample_rows = conn.execute(
                """
                SELECT bus_id, MAX(sim_time_s) AS max_sim_time_s
                FROM control_checkpoint_samples WHERE run_id = ? GROUP BY bus_id
                """,
                (run_id,),
            ).fetchall()
        expected = self.json_loads(row["expected_bus_ids_json"], [])
        evidence = self.json_loads(row["evidence_json"], {})
        session = EvaluationSession(
            run_id=run_id,
            task_id=int(row["task_id"] or 0),
            scene_id=int(row["scene_id"] or 0),
            algorithm_key=str(row["algorithm_key"] or ""),
            eta_source=str(row["eta_source"] or "none"),
            checkpoint_version=str(row["checkpoint_version"] or "control-checkpoints-v1"),
            expected_bus_ids={str(item) for item in expected or [] if str(item)},
            parameters=dict(self.json_loads(row["parameter_json"], {})),
            punctuality=dict(evidence.get("punctuality") or {}) if isinstance(evidence, dict) else {},
            last_sample_bucket={
                str(item["bus_id"]): (int(SAMPLE_INTERVAL_S), int(float(item["max_sim_time_s"] or 0) // SAMPLE_INTERVAL_S))
                for item in sample_rows
            },
            actuals={
                (str(item["bus_id"]), str(item["checkpoint_key"])): float(item["actual_arrival_sim_time_s"])
                for item in actual_rows
            },
        )
        with self.lock:
            return self.sessions.setdefault(run_id, session)

    def sample_station(self, run_id: str, result: Mapping[str, Any]) -> None:
        session = self._session(run_id)
        if not session:
            return
        log_rows = result.get("logRows") if isinstance(result.get("logRows"), dict) else {}
        eta_rows = [row for row in log_rows.get("eta") or [] if isinstance(row, dict)]
        headway_rows = [row for row in log_rows.get("headway") or [] if isinstance(row, dict)]
        command_rows = [
            row for row in log_rows.get("command") or []
            if isinstance(row, dict) and str(row.get("command_type") or row.get("commandType") or "").upper() != "MONITOR_ONLY"
        ]
        vehicles = [row for row in result.get("vehicles") or [] if isinstance(row, dict)]
        latest_headway_by_bus: Dict[str, Dict[str, Any]] = {}
        for row in headway_rows:
            bus_id = str(row.get("rear_bus_id") or row.get("bus_id") or row.get("busId") or "")
            if not bus_id:
                continue
            previous = latest_headway_by_bus.get(bus_id)
            if previous is None or (_number(row.get("sim_time_s")) or 0.0) >= (_number(previous.get("sim_time_s")) or 0.0):
                latest_headway_by_bus[bus_id] = row
        triggered_buses: set[str] = set()
        for row in command_rows:
            bus_id = self._control_row_bus_id(row)
            sim_time = _number(row.get("sim_time_s") or row.get("simTimeS") or row.get("timestamp"))
            token = self._control_trigger_token(row, bus_id)
            if not bus_id or sim_time is None or token in session.seen_trigger_tokens:
                continue
            session.seen_trigger_tokens.add(token)
            session.high_frequency_until_s[bus_id] = max(
                session.high_frequency_until_s.get(bus_id, 0.0), sim_time + 60.0,
            )
            triggered_buses.add(bus_id)
        actual_changed_buses: set[str] = set()
        for vehicle in vehicles:
            bus_id = str(vehicle.get("bus_id") or vehicle.get("busId") or "")
            if not bus_id:
                continue
            session.expected_bus_ids.add(bus_id)
            for key, _label, _eta_field, actual_field in STATION_CHECKPOINTS:
                actual = _number(vehicle.get(actual_field))
                if actual is not None:
                    if self._set_actual(session, bus_id, key, actual):
                        actual_changed_buses.add(bus_id)
        samples: List[Dict[str, Any]] = []
        for row in eta_rows:
            bus_id = str(row.get("bus_id") or row.get("busId") or "")
            sim_time = _number(row.get("sim_time_s") or row.get("simTimeS"))
            if not bus_id or sim_time is None:
                continue
            sample_interval = 1.0 if sim_time <= session.high_frequency_until_s.get(bus_id, -1.0) else SAMPLE_INTERVAL_S
            bucket_key = (int(sample_interval), int(sim_time // sample_interval))
            stage = str(row.get("current_stage") or row.get("stage") or "")
            classification = str(row.get("classification") or row.get("predicted_status") or "")
            semantic_state = (stage, classification)
            semantic_changed = session.last_semantic_state.get(bus_id) not in {None, semantic_state}
            session.last_semantic_state[bus_id] = semantic_state
            immediate = bus_id in actual_changed_buses or semantic_changed or bus_id in triggered_buses
            if not immediate and session.last_sample_bucket.get(bus_id) == bucket_key:
                continue
            session.last_sample_bucket[bus_id] = bucket_key
            headway = latest_headway_by_bus.get(bus_id) or {}
            for key, _label, eta_field, _actual_field in STATION_CHECKPOINTS:
                if (bus_id, key) in session.actuals:
                    continue
                predicted = _number(row.get(eta_field))
                if predicted is None:
                    continue
                payload = {"confidence": row.get("confidence_level"), "source": row.get("prediction_source")}
                if key == str(session.punctuality.get("checkpointKey") or ""):
                    payload.update(self._station_punctuality_payload(session, headway, predicted))
                samples.append({
                    "busId": bus_id,
                    "checkpointKey": key,
                    "simTimeS": sim_time,
                    "predictedArrivalSimTimeS": predicted,
                    "predictionSource": "native",
                    "stage": stage,
                    "payload": payload,
                })
        self._persist_samples(session, samples)

    @staticmethod
    def _control_row_bus_id(row: Mapping[str, Any]) -> str:
        return str(
            row.get("bus_id") or row.get("busId") or row.get("rear_bus_id")
            or row.get("vehicle_id") or row.get("vehicleId") or ""
        )

    @staticmethod
    def _control_trigger_token(row: Mapping[str, Any], bus_id: str = "") -> str:
        return str(
            row.get("sourceDecisionId") or row.get("source_decision_id")
            or row.get("decision_id") or row.get("decisionId")
            or row.get("commandId") or row.get("command_id")
            or "%s:%s:%s" % (
                bus_id,
                row.get("sim_time_s") or row.get("simTimeS") or "",
                row.get("command_type") or row.get("commandType") or row.get("kind") or "",
            )
        )

    @staticmethod
    def _station_punctuality_payload(
        session: EvaluationSession,
        headway: Mapping[str, Any],
        predicted_arrival_s: float,
    ) -> Dict[str, Any]:
        config = session.punctuality
        front_reference_raw = headway.get("front_reference_time_s")
        if front_reference_raw in (None, ""):
            front_reference_raw = headway.get("frontReferenceTimeS")
        front_reference = _number(front_reference_raw)
        minimum = _number(session.parameters.get(str(config.get("minimumParameter") or "")))
        maximum = _number(session.parameters.get(str(config.get("maximumParameter") or "")))
        target = _number(session.parameters.get(str(config.get("targetParameter") or "")))
        predicted_headway_raw = headway.get("predicted_headway_s")
        if predicted_headway_raw in (None, ""):
            predicted_headway_raw = headway.get("predictedHeadwayS")
        predicted_headway = _number(predicted_headway_raw)
        payload: Dict[str, Any] = {
            "frontReferenceTimeS": front_reference,
            "predictedHeadwayS": predicted_headway,
        }
        if front_reference is None or minimum is None or maximum is None or target is None:
            return payload
        target_min = front_reference + minimum
        target_max = front_reference + maximum
        target_arrival = front_reference + target
        if predicted_arrival_s < target_min:
            status = "early"
            deviation = predicted_arrival_s - target_min
        elif predicted_arrival_s > target_max:
            status = "late"
            deviation = predicted_arrival_s - target_max
        else:
            status = "on_time"
            deviation = 0.0
        payload.update({
            "targetMinArrivalSimTimeS": target_min,
            "targetMaxArrivalSimTimeS": target_max,
            "targetArrivalSimTimeS": target_arrival,
            "punctualityStatus": status,
            "deviationToBandS": deviation,
        })
        return payload

    def sample_section(
        self,
        run_id: str,
        snapshot: Mapping[str, Any],
        metric_config: Mapping[str, Any],
    ) -> None:
        session = self._session(run_id)
        if not session:
            return
        sim_time = _number(snapshot.get("simTimeS")) or 0.0
        lengths = metric_config.get("edgeLengthsM") if isinstance(metric_config.get("edgeLengthsM"), dict) else {}
        l255 = float(lengths.get("255") or 0.0)
        l201 = float(lengths.get("201") or 0.0)
        queue_count = sum(
            int(row.get("queueVehicleCount") or row.get("queueCount") or 0)
            for row in snapshot.get("lanes") or [] if isinstance(row, dict)
        )
        signal = next(
            (row for row in snapshot.get("signals") or [] if isinstance(row, dict) and str(row.get("junctionId") or row.get("tlLogicId") or "") == "J12"),
            {},
        )
        aspect = str(signal.get("corridorAspect") or signal.get("aspect") or "").lower()
        signal_delay = float(signal.get("remainingS") or 0.0) if aspect in {"red", "yellow"} else 0.0
        samples: List[Dict[str, Any]] = []
        for vehicle in snapshot.get("vehicles") or []:
            if not isinstance(vehicle, dict):
                continue
            bus_id = str(vehicle.get("vehicleId") or vehicle.get("id") or "")
            if not bus_id or not (bool(vehicle.get("targetBus")) or "target_bus" in bus_id.lower()):
                continue
            edge = str(vehicle.get("edgeId") or "")
            if edge not in {"255", "201", "117"}:
                continue
            session.expected_bus_ids.add(bus_id)
            pos = max(0.0, _number(vehicle.get("lanePositionM")) or 0.0)
            speed = max(2.0, _number(vehicle.get("speedMps")) or 0.0)
            if edge == "255":
                self._set_actual(session, bus_id, "j11_entry", sim_time)
            if edge == "201":
                self._set_actual(session, bus_id, "j12_approach", sim_time)
                if l201 and pos >= l201 - 2.0:
                    self._set_actual(session, bus_id, "j12_stopline", sim_time)
            if edge == "117":
                self._set_actual(session, bus_id, "j12_clearance", sim_time)
                if pos >= 8.0:
                    self._set_actual(session, bus_id, "downstream_evaluation", sim_time)
            bucket = int(sim_time // SAMPLE_INTERVAL_S)
            bucket_key = (int(SAMPLE_INTERVAL_S), bucket)
            semantic_state = (edge, str(vehicle.get("laneId") or ""))
            semantic_changed = session.last_semantic_state.get(bus_id) not in {None, semantic_state}
            session.last_semantic_state[bus_id] = semantic_state
            control_rows = snapshot.get("control") if isinstance(snapshot.get("control"), list) else []
            new_trigger = self._consume_new_trigger(session, control_rows, bus_id)
            if not semantic_changed and not new_trigger and session.last_sample_bucket.get(bus_id) == bucket_key:
                continue
            session.last_sample_bucket[bus_id] = bucket_key
            remaining = self._section_remaining_distances(edge, pos, l255, l201)
            queue_delay = min(60.0, queue_count * 1.5)
            for checkpoint_key, distance in remaining.items():
                if (bus_id, checkpoint_key) in session.actuals or distance is None:
                    continue
                delay = signal_delay + queue_delay if checkpoint_key in {"j12_stopline", "j12_clearance", "downstream_evaluation"} else 0.0
                samples.append({
                    "busId": bus_id,
                    "checkpointKey": checkpoint_key,
                    "simTimeS": sim_time,
                    "predictedArrivalSimTimeS": sim_time + max(0.0, distance) / speed + delay,
                    "predictionSource": "platform-evaluator",
                    "stage": edge,
                    "payload": {
                        "remainingDistanceM": distance,
                        "rollingSpeedMps": speed,
                        "speedKph": speed * 3.6,
                        "queueVehicleCount": queue_count,
                        "queueDelayS": queue_delay,
                        "signalDelayS": signal_delay,
                    },
                })
        self._persist_samples(session, samples)

    @staticmethod
    def _consume_new_trigger(session: EvaluationSession, rows: Iterable[Mapping[str, Any]], bus_id: str) -> bool:
        found = False
        for row in rows:
            row_bus_id = str(row.get("bus_id") or row.get("busId") or row.get("vehicleId") or "")
            if row_bus_id and row_bus_id != bus_id:
                continue
            token = str(
                row.get("sourceDecisionId") or row.get("decision_id") or row.get("decisionId")
                or row.get("commandId") or row.get("command_id") or ""
            )
            if not token:
                token = "%s:%s:%s:%s" % (
                    bus_id,
                    row.get("sim_time_s") or row.get("simTimeS") or "",
                    row.get("action_type") or row.get("actionType") or row.get("kind") or "",
                    row.get("status") or "",
                )
            if token in session.seen_trigger_tokens:
                continue
            session.seen_trigger_tokens.add(token)
            found = True
        return found

    @staticmethod
    def _section_remaining_distances(edge: str, pos: float, l255: float, l201: float) -> Dict[str, Optional[float]]:
        if edge == "255":
            to_201 = max(0.0, l255 - pos)
            return {
                "j12_approach": to_201,
                "j12_stopline": to_201 + l201,
                "j12_clearance": to_201 + l201,
                "downstream_evaluation": to_201 + l201 + 8.0,
            }
        if edge == "201":
            to_end = max(0.0, l201 - pos)
            return {"j12_stopline": to_end, "j12_clearance": to_end, "downstream_evaluation": to_end + 8.0}
        if edge == "117":
            return {"downstream_evaluation": max(0.0, 8.0 - pos)}
        return {}

    def _set_actual(self, session: EvaluationSession, bus_id: str, key: str, actual: float) -> bool:
        token = (bus_id, key)
        if token in session.actuals:
            return False
        session.actuals[token] = float(actual)
        now = self.now_ms()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO control_checkpoint_results(
                    run_id, bus_id, checkpoint_key, actual_arrival_sim_time_s,
                    sample_count, detail_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 0, ?, ?, ?)
                ON CONFLICT(run_id, bus_id, checkpoint_key) DO NOTHING
                """,
                (session.run_id, bus_id, key, float(actual), self.json_dumps({}), now, now),
            )
        return True

    def _persist_samples(self, session: EvaluationSession, samples: List[Dict[str, Any]]) -> None:
        if not samples:
            return
        now = self.now_ms()
        if self.ensure_checkpoint_partition:
            self.ensure_checkpoint_partition(now)
        rows = [(
            session.run_id, row["busId"], row["checkpointKey"], float(row["simTimeS"]),
            float(row["predictedArrivalSimTimeS"]), row["predictionSource"], row.get("stage") or "",
            self.json_dumps(row.get("payload") or {}), now,
        ) for row in samples]
        with self.connect() as conn:
            statement = """
                INSERT INTO control_checkpoint_samples(
                    run_id, bus_id, checkpoint_key, sim_time_s,
                    predicted_arrival_sim_time_s, prediction_source, stage, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """
            if getattr(conn, "backend", "sqlite") != "postgresql":
                statement += " ON CONFLICT(run_id, bus_id, checkpoint_key, sim_time_s) DO NOTHING"
            conn.executemany(statement, rows)

    def finalize_run(self, run_id: str, status: str, sim_time_s: float, evidence: Mapping[str, Any]) -> Dict[str, Any]:
        session = self._session(run_id)
        if not session:
            return {}
        now = self.now_ms()
        with self.connect() as conn:
            actual_rows = conn.execute(
                "SELECT * FROM control_checkpoint_results WHERE run_id = ? ORDER BY bus_id, checkpoint_key",
                (run_id,),
            ).fetchall()
            for actual_row in actual_rows:
                samples = conn.execute(
                    """
                    SELECT sim_time_s, predicted_arrival_sim_time_s
                    FROM control_checkpoint_samples
                    WHERE run_id = ? AND bus_id = ? AND checkpoint_key = ?
                    ORDER BY sim_time_s
                    """,
                    (run_id, actual_row["bus_id"], actual_row["checkpoint_key"]),
                ).fetchall()
                actual = float(actual_row["actual_arrival_sim_time_s"])
                predictions = [float(row["predicted_arrival_sim_time_s"]) for row in samples if row["predicted_arrival_sim_time_s"] is not None]
                errors = [value - actual for value in predictions]
                abs_errors = [abs(value) for value in errors]
                detail = {"errorsS": errors, "sampleTimesS": [float(row["sim_time_s"]) for row in samples]}
                conn.execute(
                    """
                    UPDATE control_checkpoint_results SET
                        first_prediction_sim_time_s = ?, last_prediction_sim_time_s = ?,
                        sample_count = ?, mae_s = ?, p90_abs_error_s = ?, bias_s = ?,
                        final_error_s = ?, coverage = ?, detail_json = ?, updated_at = ?
                    WHERE run_id = ? AND bus_id = ? AND checkpoint_key = ?
                    """,
                    (
                        predictions[0] if predictions else None, predictions[-1] if predictions else None,
                        len(predictions), statistics.mean(abs_errors) if abs_errors else None,
                        _percentile(abs_errors, 0.9), statistics.mean(errors) if errors else None,
                        errors[-1] if errors else None, 1.0 if predictions else 0.0,
                        self.json_dumps(detail), now, run_id, actual_row["bus_id"], actual_row["checkpoint_key"],
                    ),
                )
            result_rows = conn.execute(
                "SELECT * FROM control_checkpoint_results WHERE run_id = ?", (run_id,)
            ).fetchall()
            metrics = self._aggregate_metrics(result_rows)
            metrics.update(self._evidence_metrics(evidence))
            final_checkpoint = "downstream_arrival" if session.algorithm_key == "station-priority-control" else "downstream_evaluation"
            completed_buses = {str(row["bus_id"]) for row in result_rows if str(row["checkpoint_key"]) == final_checkpoint}
            complete = bool(session.expected_bus_ids) and session.expected_bus_ids.issubset(completed_buses) and status == "cycle-completed"
            metrics.update({
                "expectedBusCount": len(session.expected_bus_ids),
                "completedBusCount": len(completed_buses),
                "cycleResultStatus": "complete" if complete else "incomplete",
            })
            conn.execute(
                """
                UPDATE control_run_evaluations SET status = ?, complete = ?, stopped_at = ?,
                    sim_time_s = ?, metrics_json = ?, evidence_json = ?, expected_bus_ids_json = ?, updated_at = ?
                WHERE run_id = ?
                """,
                (status, complete, now, float(sim_time_s or 0), self.json_dumps(metrics), self.json_dumps(dict(evidence)), self.json_dumps(sorted(session.expected_bus_ids)), now, run_id),
            )
        with self.lock:
            self.sessions.pop(run_id, None)
        return metrics

    @staticmethod
    def _evidence_metrics(evidence: Mapping[str, Any]) -> Dict[str, Any]:
        commands = [
            row for row in (evidence.get("allCommands") or evidence.get("commands") or [])
            if isinstance(row, Mapping)
        ]
        effects = [
            row for row in (evidence.get("allEffects") or evidence.get("effects") or [])
            if isinstance(row, Mapping)
        ]
        accepted = 0
        green_extension_s = 0.0
        command_kinds = {"greenExtension": 0, "speedGuidance": 0, "stationHold": 0, "laneChange": 0}
        for command in commands:
            status = str(command.get("executionStatus") or command.get("status") or "").lower()
            if not any(token in status for token in ("reject", "fail", "error", "cancel")):
                accepted += 1
            kind = str(command.get("kind") or command.get("commandType") or command.get("actionType") or "").lower()
            if "green" in kind or "signal" in kind:
                command_kinds["greenExtension"] += 1
                green_extension_s += float(command.get("appliedSeconds") or command.get("requestedSeconds") or 0.0)
            if "speed" in kind:
                command_kinds["speedGuidance"] += 1
            if "hold" in kind:
                command_kinds["stationHold"] += 1
            if "lane" in kind:
                command_kinds["laneChange"] += 1
        travel_times: List[float] = []
        stopped_times: List[float] = []
        queue_times: List[float] = []
        average_speeds: List[float] = []
        headway_deviations: List[float] = []
        recovered_count = 0
        lane_change_gains: List[float] = []
        for effect in effects:
            for key, output in (
                ("travelTimeS", travel_times), ("stoppedTimeS", stopped_times),
                ("queueTimeS", queue_times), ("averageSpeedKph", average_speeds),
            ):
                value = _number(effect.get(key))
                if value is None and key == "travelTimeS":
                    text = str(effect.get("travelTime") or "").rstrip("s秒")
                    value = _number(text)
                if value is not None:
                    output.append(value)
            expected_headway = _number(effect.get("expectedHeadwayS"))
            actual_headway = _number(effect.get("actualHeadwayS"))
            if expected_headway is not None and actual_headway is not None:
                headway_deviations.append(abs(actual_headway - expected_headway))
            if bool(effect.get("recovered")) or bool(effect.get("effective")):
                recovered_count += 1
            score_gain = _number(effect.get("scoreGain"))
            if score_gain is not None:
                lane_change_gains.append(score_gain)
        for command in commands:
            score_gain = _number(command.get("scoreGain"))
            if score_gain is not None:
                lane_change_gains.append(score_gain)
        groups = [row for row in (evidence.get("allClassificationGroups") or evidence.get("classificationGroups") or []) if isinstance(row, Mapping)]
        classifications = {
            str(row.get("status") or row.get("classification") or row.get("key") or "unknown"): int(row.get("count") or len(row.get("items") or []))
            for row in groups
        }
        return {
            "controlCost": {
                "commandCount": len(commands),
                "acceptedCount": accepted,
                "acceptanceRate": accepted / len(commands) if commands else None,
                "greenExtensionTotalS": round(green_extension_s, 3),
                **command_kinds,
            },
            "distributions": {
                "travelTimeS": travel_times,
                "stoppedTimeS": stopped_times,
                "queueTimeS": queue_times,
                "averageSpeedKph": average_speeds,
            },
            "outcome": {
                "headwayDeviationS": statistics.mean(headway_deviations) if headway_deviations else None,
                "recoveryRate": recovered_count / len(effects) if effects else None,
                "averageSpeedKph": statistics.mean(average_speeds) if average_speeds else None,
                "travelTimeS": statistics.mean(travel_times) if travel_times else None,
                "stoppedTimeS": statistics.mean(stopped_times) if stopped_times else None,
                "queueTimeS": statistics.mean(queue_times) if queue_times else None,
                "laneChangeHitRate": command_kinds["laneChange"] / len(commands) if commands else None,
                "laneChangeBenefit": statistics.mean(lane_change_gains) if lane_change_gains else None,
            },
            "classifications": classifications,
        }

    @staticmethod
    def _aggregate_metrics(rows: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
        by_checkpoint: Dict[str, List[Mapping[str, Any]]] = {}
        for row in rows:
            by_checkpoint.setdefault(str(row["checkpoint_key"]), []).append(row)
        checkpoints = []
        for key, items in by_checkpoint.items():
            def mean_field(field: str) -> Optional[float]:
                values = [float(item[field]) for item in items if item[field] is not None]
                return statistics.mean(values) if values else None
            checkpoints.append({
                "checkpointKey": key,
                "busCount": len({str(item["bus_id"]) for item in items}),
                "maeS": mean_field("mae_s"),
                "p90AbsErrorS": mean_field("p90_abs_error_s"),
                "biasS": mean_field("bias_s"),
                "finalErrorS": mean_field("final_error_s"),
                "coverage": mean_field("coverage"),
            })
        return {"checkpoints": checkpoints}

    def list_task_runs(self, task_id: int) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM control_run_evaluations WHERE task_id = ? ORDER BY started_at DESC",
                (int(task_id),),
            ).fetchall()
        return [self._evaluation_row(row) for row in rows]

    def analytics(self, run_id: str) -> Dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM control_run_evaluations WHERE run_id = ?", (run_id,)).fetchone()
            if not row:
                raise ValueError("控制运行评价不存在。")
            samples = conn.execute(
                "SELECT * FROM control_checkpoint_samples WHERE run_id = ? ORDER BY bus_id, checkpoint_key, sim_time_s",
                (run_id,),
            ).fetchall()
            results = conn.execute(
                "SELECT * FROM control_checkpoint_results WHERE run_id = ? ORDER BY bus_id, checkpoint_key",
                (run_id,),
            ).fetchall()
        return {
            "run": self._evaluation_row(row),
            "samples": [self._sample_row(item) for item in samples],
            "checkpointResults": [self._result_row(item) for item in results],
        }

    def eta_impact(
        self,
        run_id: str,
        bus_id: str,
        checkpoint_key: str = "downstream_arrival",
        since_sim_time_s: Optional[float] = None,
    ) -> Dict[str, Any]:
        run_id = str(run_id or "")
        bus_id = str(bus_id or "")
        checkpoint_key = str(checkpoint_key or "downstream_arrival")
        if not run_id or not bus_id:
            raise ValueError("ETA 联动查询缺少运行 ID 或公交 ID。")
        with self.connect() as conn:
            run_row = conn.execute(
                "SELECT * FROM control_run_evaluations WHERE run_id = ?", (run_id,),
            ).fetchone()
            if not run_row:
                raise ValueError("控制运行评价不存在。")
            if str(run_row["algorithm_key"] or "") != "station-priority-control":
                raise ValueError("ETA 指令联动第一版仅支持进出站保障。")
            sample_sql = """
                SELECT * FROM control_checkpoint_samples
                WHERE run_id = ? AND bus_id = ? AND checkpoint_key = ?
            """
            sample_params: List[Any] = [run_id, bus_id, checkpoint_key]
            if since_sim_time_s is not None:
                sample_sql += " AND sim_time_s > ?"
                sample_params.append(float(since_sim_time_s))
            sample_sql += " ORDER BY sim_time_s"
            sample_rows = conn.execute(sample_sql, tuple(sample_params)).fetchall()
            result_row = conn.execute(
                """
                SELECT * FROM control_checkpoint_results
                WHERE run_id = ? AND bus_id = ? AND checkpoint_key = ?
                """,
                (run_id, bus_id, checkpoint_key),
            ).fetchone()
            log_rows = conn.execute(
                """
                SELECT id, kind, sim_time_s, entity_id, payload_json
                FROM control_runtime_logs
                WHERE run_id = ? AND kind IN ('command', 'execution', 'feedback')
                ORDER BY sim_time_s, id
                """,
                (run_id,),
            ).fetchall()
        expected_bus_ids = self.json_loads(run_row["expected_bus_ids_json"], [])
        if bus_id not in {str(item) for item in expected_bus_ids or []} and not sample_rows:
            raise ValueError("当前公交不属于该控制运行。")
        samples = []
        for row in sample_rows:
            normalized = self._sample_row(row)
            payload = normalized.get("payload") if isinstance(normalized.get("payload"), dict) else {}
            samples.append({
                **normalized,
                "frontReferenceTimeS": _number(payload.get("frontReferenceTimeS")),
                "targetMinArrivalSimTimeS": _number(payload.get("targetMinArrivalSimTimeS")),
                "targetMaxArrivalSimTimeS": _number(payload.get("targetMaxArrivalSimTimeS")),
                "targetArrivalSimTimeS": _number(payload.get("targetArrivalSimTimeS")),
                "predictedHeadwayS": _number(payload.get("predictedHeadwayS")),
                "punctualityStatus": str(payload.get("punctualityStatus") or ""),
                "deviationToBandS": _number(payload.get("deviationToBandS")),
            })
        return {
            "runId": run_id,
            "taskId": int(run_row["task_id"] or 0),
            "sceneId": int(run_row["scene_id"] or 0),
            "busId": bus_id,
            "checkpointKey": checkpoint_key,
            "etaSource": str(run_row["eta_source"] or "native"),
            "samples": samples,
            "commandEvents": self._eta_command_events(log_rows, bus_id),
            "actualArrivalSimTimeS": float(result_row["actual_arrival_sim_time_s"]) if result_row else None,
        }

    def _eta_command_events(self, rows: Iterable[Mapping[str, Any]], bus_id: str) -> List[Dict[str, Any]]:
        grouped: Dict[str, Dict[str, Any]] = {}
        action_labels = {
            "HOLD_AT_STOP": "驻站等待",
            "HOLD_COMMAND": "驻站等待",
            "hold": "驻站等待",
            "SPEED_GUIDANCE": "速度引导",
            "SPEED_GUIDANCE_COMMAND": "速度引导",
            "LOW_SPEED_GUIDANCE": "低速引导",
            "SIGNAL_PRIORITY_REQUEST": "绿灯延长",
            "PRIORITY_EXTENSION": "绿灯延长",
            "signal_request_only": "绿灯延长",
        }
        prepared: List[tuple[Mapping[str, Any], Dict[str, Any], str, str, str]] = []
        source_bus_ids: Dict[str, str] = {}
        command_bus_ids: Dict[str, str] = {}
        for row in rows:
            payload = self.json_loads(row["payload_json"], {})
            if not isinstance(payload, dict):
                continue
            command_id = str(payload.get("command_id") or payload.get("commandId") or "")
            source_decision_id = str(
                payload.get("source_decision_id") or payload.get("sourceDecisionId")
                or payload.get("decision_id") or payload.get("decisionId") or ""
            )
            row_bus_id = self._control_row_bus_id(payload)
            if not row_bus_id and str(row["kind"] or "") == "command":
                row_bus_id = str(row["entity_id"] or "")
            if row_bus_id:
                if source_decision_id:
                    source_bus_ids[source_decision_id] = row_bus_id
                if command_id:
                    command_bus_ids[command_id] = row_bus_id
            prepared.append((row, payload, row_bus_id, command_id, source_decision_id))
        for row, payload, row_bus_id, command_id, source_decision_id in prepared:
            row_bus_id = row_bus_id or source_bus_ids.get(source_decision_id, "") or command_bus_ids.get(command_id, "")
            if row_bus_id != bus_id:
                continue
            action = str(
                payload.get("command_type") or payload.get("commandType")
                or payload.get("control_action") or payload.get("actionType") or ""
            )
            if action.upper() == "MONITOR_ONLY":
                continue
            group_key = source_decision_id or command_id or "%s:%s" % (row["sim_time_s"], action)
            event = grouped.setdefault(group_key, {
                "sourceDecisionId": source_decision_id,
                "commandIds": [],
                "triggerSimTimeS": float(row["sim_time_s"] or 0.0),
                "executionSimTimeS": None,
                "kinds": [],
                "labels": [],
                "statuses": [],
                "acceptedValues": [],
            })
            event["triggerSimTimeS"] = min(event["triggerSimTimeS"], float(row["sim_time_s"] or 0.0))
            kind = str(row["kind"] or "")
            if kind in {"execution", "feedback"}:
                event["executionSimTimeS"] = float(row["sim_time_s"] or 0.0) if event["executionSimTimeS"] is None else min(
                    event["executionSimTimeS"], float(row["sim_time_s"] or 0.0),
                )
            if command_id and command_id not in event["commandIds"]:
                event["commandIds"].append(command_id)
            if kind and kind not in event["kinds"]:
                event["kinds"].append(kind)
            label = action_labels.get(action, action) if action else ""
            if label and label not in event["labels"]:
                event["labels"].append(label)
            status = str(payload.get("execution_status") or payload.get("status") or "")
            if status:
                event["statuses"].append(status)
            accepted = payload.get("accepted_flag", payload.get("accepted"))
            if accepted is not None:
                event["acceptedValues"].append(self._optional_bool(accepted))
        result: List[Dict[str, Any]] = []
        for event in grouped.values():
            statuses = {str(item).lower() for item in event.pop("statuses")}
            accepted_values = event.pop("acceptedValues")
            if False in accepted_values or statuses.intersection({"rejected", "failed", "stub_not_sent"}):
                execution_status = "rejected"
                accepted: Optional[bool] = False
            elif True in accepted_values or statuses.intersection({"accepted", "accepted_pending", "applied", "done", "assumed_accepted"}):
                execution_status = "applied"
                accepted = True
            else:
                execution_status = "pending"
                accepted = None
            labels = event.pop("labels")
            result.append({
                **event,
                "label": " + ".join(labels) if labels else "控制指令",
                "executionStatus": execution_status,
                "accepted": accepted,
            })
        return sorted(result, key=lambda item: float(item.get("triggerSimTimeS") or 0.0))

    @staticmethod
    def _optional_bool(value: Any) -> bool:
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "accepted", "applied", "done"}
        return bool(value)

    def comparison(self, run_ids: Iterable[str], reference_run_id: str) -> Dict[str, Any]:
        unique = list(dict.fromkeys(str(item) for item in run_ids if str(item)))
        if len(unique) < 2:
            raise ValueError("至少选择两个完整运行进行对比。")
        analytics = [self.analytics(run_id) for run_id in unique]
        runs = [item["run"] for item in analytics]
        reference = next((item for item in runs if item["runId"] == reference_run_id), None)
        if not reference:
            raise ValueError("参考运行不在当前对比集合中。")
        compatibility = (reference["sceneId"], reference["algorithmKey"], reference["algorithmVersion"], reference["sumoFingerprint"], reference["checkpointVersion"])
        incompatible = [item["runId"] for item in runs if (item["sceneId"], item["algorithmKey"], item["algorithmVersion"], item["sumoFingerprint"], item["checkpointVersion"]) != compatibility]
        incomplete = [item["runId"] for item in runs if not item["complete"]]
        if incompatible:
            raise ValueError("运行的场景、算法版本、SUMO 指纹或 checkpoint 定义不兼容。")
        if incomplete:
            raise ValueError("正式对比只接受完整 cycle：%s。" % "、".join(incomplete))
        return {"referenceRunId": reference_run_id, "runs": runs, "analytics": analytics}

    def cleanup_samples(self) -> int:
        cutoff = self.now_ms() - DETAIL_RETENTION_MS
        with self.connect() as conn:
            return conn.execute("DELETE FROM control_checkpoint_samples WHERE created_at < ?", (cutoff,)).rowcount

    def _evaluation_row(self, row: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "runId": row["run_id"], "taskId": int(row["task_id"]), "sceneId": int(row["scene_id"]),
            "algorithmKey": row["algorithm_key"], "algorithmVersion": row["algorithm_version"],
            "status": row["status"], "complete": bool(row["complete"]), "etaSource": row["eta_source"],
            "checkpointVersion": row["checkpoint_version"], "sumoFingerprint": row["sumo_fingerprint"],
            "experimentId": row["experiment_id"] or "", "variantId": row["variant_id"] or "",
            "parameterPreset": row["parameter_preset"] or "", "parameters": self.json_loads(row["parameter_json"], {}),
            "parameterMetadata": self.json_loads(row["parameter_metadata_json"], []),
            "expectedBusIds": self.json_loads(row["expected_bus_ids_json"], []),
            "metrics": self.json_loads(row["metrics_json"], {}), "evidence": self.json_loads(row["evidence_json"], {}),
            "startedAt": int(row["started_at"]), "stoppedAt": row["stopped_at"], "simTimeS": float(row["sim_time_s"] or 0),
        }

    def _sample_row(self, row: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "busId": row["bus_id"], "checkpointKey": row["checkpoint_key"], "simTimeS": float(row["sim_time_s"]),
            "predictedArrivalSimTimeS": _number(row["predicted_arrival_sim_time_s"]),
            "predictionSource": row["prediction_source"], "stage": row["stage"],
            "payload": self.json_loads(row["payload_json"], {}),
        }

    def _result_row(self, row: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "busId": row["bus_id"], "checkpointKey": row["checkpoint_key"],
            "actualArrivalSimTimeS": float(row["actual_arrival_sim_time_s"]), "sampleCount": int(row["sample_count"] or 0),
            "maeS": _number(row["mae_s"]), "p90AbsErrorS": _number(row["p90_abs_error_s"]),
            "biasS": _number(row["bias_s"]), "finalErrorS": _number(row["final_error_s"]),
            "coverage": _number(row["coverage"]), "detail": self.json_loads(row["detail_json"], {}),
        }
