from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from jsonschema import Draft202012Validator

from .algorithm_sdk import AlgorithmDataUnavailable, AlgorithmServices


PERCEPTION_CONTRACTS: Dict[str, Tuple[str, str]] = {
    "perception.object-state/v1": ("perceived_object_state", "object_id"),
    "perception.motion-state/v1": ("perceived_motion_state", "object_id"),
    "perception.lane-state/v1": ("perceived_lane_state", "lane_id"),
    "perception.event/v1": ("perceived_event", "event_id"),
    "perception.signal-state/v1": ("perceived_signal_state", "signal_id"),
}
PLATFORM_DATA_CONTRACTS = frozenset(
    {
        "platform.scene/v1",
        "platform.spatial-binding/v1",
        "sumo.runtime-frame/v1",
        "computer.job-params/v1",
        *PERCEPTION_CONTRACTS.keys(),
    }
)
PLATFORM_OUTPUT_CONTRACTS = frozenset(
    {
        *PERCEPTION_CONTRACTS.keys(),
        "control.candidate/v1",
        "control.decision/v1",
        "control.command/v1",
        "control.execution/v1",
        "control.feedback/v1",
        "control.signal-supply/v1",
        "control.metric/v1",
        "control.checkpoint-eta/v1",
        "visual.sumo-runtime-map/v1",
        "computer.artifact/v1",
    }
)
CONTROL_OUTPUT_LOG_KINDS = {
    "control.candidate/v1": "candidate",
    "control.decision/v1": "decision",
    "control.command/v1": "command",
    "control.execution/v1": "execution",
    "control.feedback/v1": "feedback",
    "control.signal-supply/v1": "signal_supply",
    "control.metric/v1": "metric",
}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _json_loads(value: Any, fallback: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value or ""))
    except (TypeError, ValueError, json.JSONDecodeError):
        return fallback


def _number(value: Any, fallback: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _stable_command_id(task_id: int, command_kind: str, idempotency_key: str) -> str:
    digest = hashlib.sha256(
        ("%s:%s:%s" % (task_id, command_kind, idempotency_key)).encode("utf-8")
    ).hexdigest()[:20]
    return "algo-%s-%s" % (task_id, digest)


@dataclass(frozen=True)
class AlgorithmServiceScope:
    store: Any
    manifest: Mapping[str, Any]
    task: Mapping[str, Any]
    scene: Mapping[str, Any]
    runtime: Mapping[str, Any]
    frame: Mapping[str, Any]
    job: Mapping[str, Any]

    @property
    def task_id(self) -> int:
        return int(self.task.get("id") or 0)

    @property
    def scene_id(self) -> int:
        return int(self.scene.get("id") or self.task.get("sceneId") or 0)

    @property
    def control_run_id(self) -> str:
        return str(self.runtime.get("controlRunId") or "")

    @property
    def perception_run_id(self) -> str:
        return str(
            self.runtime.get("perceptionRunId")
            or self.frame.get("runId")
            or self.frame.get("perceptionRunId")
            or ""
        )

    @property
    def sim_time_s(self) -> float:
        return _number(
            self.frame.get("simTimeS")
            or self.runtime.get("currentSimTimeS")
            or self.runtime.get("simTimeS")
            or 0.0
        )


class ManifestAccess:
    def __init__(self, scope: AlgorithmServiceScope) -> None:
        self.scope = scope

    def data_requirement(self, contract: str) -> Dict[str, Any]:
        requirement = next(
            (
                dict(item)
                for item in self.scope.manifest.get("dataRequirements") or []
                if isinstance(item, Mapping) and str(item.get("contract") or "") == str(contract or "")
            ),
            None,
        )
        permitted = {
            str(item)
            for item in ((self.scope.manifest.get("permissions") or {}).get("readContracts") or [])
        }
        if requirement is None or contract not in permitted:
            raise PermissionError("算法 manifest 未声明读取数据契约：%s" % contract)
        return requirement

    def target(self, target_key: str) -> Dict[str, Any]:
        target = next(
            (
                dict(item)
                for item in self.scope.manifest.get("targets") or []
                if isinstance(item, Mapping) and str(item.get("key") or "") == str(target_key or "")
            ),
            None,
        )
        if target is None:
            raise PermissionError("算法 manifest 未声明作用对象：%s" % target_key)
        return target

    def output(self, contract: str) -> Dict[str, Any]:
        output = next(
            (
                dict(item)
                for item in self.scope.manifest.get("outputs") or []
                if isinstance(item, Mapping) and str(item.get("contract") or "") == str(contract or "")
            ),
            None,
        )
        if output is None:
            raise PermissionError("算法 manifest 未声明输出契约：%s" % contract)
        return output

    def command(self, command_kind: str) -> None:
        permitted = {
            str(item)
            for item in ((self.scope.manifest.get("permissions") or {}).get("commandKinds") or [])
        }
        if command_kind not in permitted:
            raise PermissionError("算法 manifest 未授权控制命令：%s" % command_kind)


class PlatformAlgorithmDataReader:
    def __init__(self, scope: AlgorithmServiceScope, access: ManifestAccess) -> None:
        self.scope = scope
        self.access = access

    def read(self, contract: str, **query: Any) -> Sequence[Mapping[str, Any]]:
        requirement = self.access.data_requirement(contract)
        if contract == "platform.scene/v1":
            rows = [dict(self.scope.scene)] if self.scope.scene else []
        elif contract == "platform.spatial-binding/v1":
            rows = [
                dict(item)
                for item in (
                    self.scope.scene.get("spatialBindings")
                    or self.scope.store.list_spatial_bindings(self.scope.scene_id)
                    or []
                )
                if isinstance(item, Mapping)
            ]
        elif contract == "sumo.runtime-frame/v1":
            frame = dict(self.scope.frame)
            if not frame and self.scope.scene_id:
                frame = dict(self.scope.store.sumo_runtime.latest(self.scope.scene_id) or {})
            rows = [frame] if frame else []
        elif contract == "computer.job-params/v1":
            params = self.scope.job.get("params")
            rows = [dict(params)] if isinstance(params, Mapping) else []
        elif contract in PERCEPTION_CONTRACTS:
            rows = self._read_perception(contract, requirement, query)
        else:
            raise ValueError("平台尚未提供数据契约：%s" % contract)
        return self._validate_rows(contract, requirement, rows)

    def _validate_rows(
        self,
        contract: str,
        requirement: Mapping[str, Any],
        rows: Sequence[Mapping[str, Any]],
    ) -> Sequence[Mapping[str, Any]]:
        cardinality = str(requirement.get("cardinality") or "")
        required = bool(requirement.get("required"))
        allow_empty = bool(requirement.get("allowEmpty"))
        if (required or cardinality in {"one", "one-or-more"}) and not rows and not allow_empty:
            raise AlgorithmDataUnavailable("必要数据契约当前无可用记录：%s" % contract)
        if cardinality in {"one", "optional-one"} and len(rows) > 1:
            raise AlgorithmDataUnavailable("数据契约 %s 只允许一条记录，实际为 %s 条。" % (contract, len(rows)))
        freshness_ms = int(requirement.get("freshnessMs") or 0)
        if freshness_ms:
            freshness_source = str(requirement.get("freshnessSource") or "records")
            if freshness_source == "stream":
                stream = self.scope.store._active_sumo_perception_stream(self.scope.scene_id)
                updated_values = [int(stream.get("updatedAt") or 0)] if stream else []
            else:
                updated_values = [
                    int(item.get("_updatedAt") or item.get("timestamp") or 0)
                    for item in rows
                    if isinstance(item, Mapping) and (item.get("_updatedAt") or item.get("timestamp"))
                ]
            if not updated_values or _now_ms() - max(updated_values) > freshness_ms:
                raise AlgorithmDataUnavailable("数据契约已超过新鲜度门槛：%s" % contract)
        payload_schema = requirement.get("payloadSchema")
        if isinstance(payload_schema, Mapping):
            validator = Draft202012Validator(dict(payload_schema))
            for index, row in enumerate(rows):
                errors = list(validator.iter_errors(dict(row)))
                if errors:
                    raise AlgorithmDataUnavailable(
                        "数据契约 %s 第 %s 条记录不符合 payloadSchema：%s"
                        % (contract, index + 1, errors[0].message)
                    )
        return rows

    def _read_perception(
        self,
        contract: str,
        requirement: Mapping[str, Any],
        query: Mapping[str, Any],
    ) -> List[Dict[str, Any]]:
        table, entity_column = PERCEPTION_CONTRACTS[contract]
        canonical_vehicle_contract = contract in {
            "perception.object-state/v1",
            "perception.motion-state/v1",
        }
        scene_id = int(query.get("sceneId") or self.scope.scene_id or 0)
        run_id = str(query.get("runId") or self.scope.perception_run_id or "")
        if not run_id and scene_id:
            stream = self.scope.store._active_sumo_perception_stream(scene_id)
            run_id = str((stream or {}).get("runId") or "")
        if not scene_id or not run_id:
            return []
        alignment = requirement.get("alignment") if isinstance(requirement.get("alignment"), Mapping) else {}
        mode = str(query.get("alignment") or alignment.get("mode") or "latest")
        requested_time = _number(query.get("simTimeS"), self.scope.sim_time_s)
        limit = max(1, min(int(query.get("limit") or 5000), 20_000))
        if canonical_vehicle_contract and mode == "latest":
            try:
                with self.scope.store.connect() as conn:
                    rows = conn.execute(
                        """
                        SELECT run_id, scene_id, task_id, sim_time_s, object_id AS entity_id,
                               payload_json, updated_at AS created_at, updated_at
                        FROM vehicle_latest_state
                        WHERE scene_id = ? AND run_id = ?
                        ORDER BY object_id
                        LIMIT ?
                        """,
                        (scene_id, run_id, limit),
                    ).fetchall()
                if rows:
                    return self._perception_rows(contract, rows)
            except Exception as exc:
                if "no such table" not in str(exc).lower():
                    raise
        if canonical_vehicle_contract:
            try:
                with self.scope.store.connect() as conn:
                    conn.execute("SELECT 1 FROM vehicle_state_history LIMIT 1").fetchone()
                table = "vehicle_state_history"
                entity_column = "object_id"
            except Exception as exc:
                if "no such table" not in str(exc).lower():
                    raise
                canonical_vehicle_contract = False
        where = ["scene_id = ?", "run_id = ?"]
        params: List[Any] = [scene_id, run_id]
        if mode == "window":
            window_ms = int(query.get("windowMs") or alignment.get("windowMs") or 0)
            start_time = max(0.0, requested_time - window_ms / 1000.0)
            where.extend(["sim_time_s >= ?", "sim_time_s <= ?"])
            params.extend([start_time, requested_time + 1e-6])
            updated_expression = "created_at" if canonical_vehicle_contract else "updated_at"
            sql = """
                SELECT run_id, scene_id, task_id, sim_time_s, %s AS entity_id,
                       payload_json, created_at, %s AS updated_at
                FROM %s
                WHERE %s
                ORDER BY sim_time_s ASC, %s ASC
                LIMIT ?
            """ % (
                entity_column,
                updated_expression,
                table,
                " AND ".join(where),
                entity_column if canonical_vehicle_contract else "id",
            )
        else:
            if mode in {"same-frame", "latest-before"} and requested_time > 0:
                where.append("sim_time_s <= ?")
                params.append(requested_time + 1e-6)
            time_sql = "SELECT MAX(sim_time_s) FROM %s WHERE %s" % (table, " AND ".join(where))
            with self.scope.store.connect() as conn:
                row = conn.execute(time_sql, tuple(params)).fetchone()
                selected_time = row[0] if row else None
            if selected_time is None:
                if canonical_vehicle_contract:
                    canonical_vehicle_contract = False
                    table, entity_column = PERCEPTION_CONTRACTS[contract]
                    time_sql = "SELECT MAX(sim_time_s) FROM %s WHERE %s" % (table, " AND ".join(where))
                    with self.scope.store.connect() as conn:
                        row = conn.execute(time_sql, tuple(params)).fetchone()
                        selected_time = row[0] if row else None
                if selected_time is None:
                    return []
            where.append("sim_time_s = ?")
            params.append(float(selected_time))
            sql = """
                SELECT run_id, scene_id, task_id, sim_time_s, %s AS entity_id,
                       payload_json, created_at, %s AS updated_at
                FROM %s
                WHERE %s
                ORDER BY %s ASC
                LIMIT ?
            """ % (
                entity_column,
                "created_at" if canonical_vehicle_contract else "updated_at",
                table,
                " AND ".join(where),
                entity_column if canonical_vehicle_contract else "id",
            )
        params.append(limit)
        with self.scope.store.connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return self._perception_rows(contract, rows)

    @staticmethod
    def _perception_rows(contract: str, rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        result = []
        for row in rows:
            payload = _json_loads(row["payload_json"], {})
            result.append(
                {
                    **(payload if isinstance(payload, dict) else {}),
                    "_contract": contract,
                    "_runId": row["run_id"],
                    "_sceneId": row["scene_id"],
                    "_taskId": row["task_id"],
                    "_simTimeS": row["sim_time_s"],
                    "_entityId": row["entity_id"],
                    "_updatedAt": row["updated_at"],
                }
            )
        return result


class PlatformAlgorithmTargetResolver:
    def __init__(
        self,
        scope: AlgorithmServiceScope,
        access: ManifestAccess,
        data: PlatformAlgorithmDataReader,
    ) -> None:
        self.scope = scope
        self.access = access
        self.data = data

    def resolve(self, target_key: str) -> Sequence[Mapping[str, Any]]:
        target = self.access.target(target_key)
        entity_type = str(target.get("entityType") or "")
        selection = str(target.get("selection") or "")
        if entity_type == "scene":
            return [dict(self.scope.scene)] if self.scope.scene else []
        if selection == "task-config":
            return self._task_targets(target_key)
        if selection == "scene-binding":
            return self._scene_targets(entity_type)
        if selection == "data-query":
            return self._data_targets(entity_type)
        if selection == "derived":
            return self._derived_targets(entity_type)
        return []

    def _task_targets(self, target_key: str) -> List[Dict[str, Any]]:
        binding = self.scope.task.get("binding")
        binding = binding if isinstance(binding, Mapping) else self.scope.runtime.get("binding")
        if not isinstance(binding, Mapping):
            return []
        value = binding.get(target_key)
        if value is None:
            value = (binding.get("targets") or {}).get(target_key) if isinstance(binding.get("targets"), Mapping) else None
        if isinstance(value, list):
            return [dict(item) if isinstance(item, Mapping) else {"id": item} for item in value]
        if isinstance(value, Mapping):
            return [dict(value)]
        return [{"id": value}] if value not in (None, "") else []

    def _scene_targets(self, entity_type: str) -> List[Dict[str, Any]]:
        if entity_type == "device":
            return [
                dict(item)
                for item in self.scope.scene.get("devices") or []
                if isinstance(item, Mapping)
            ]
        bindings = [
            dict(item)
            for item in (
                self.scope.scene.get("spatialBindings")
                or self.scope.store.list_spatial_bindings(self.scope.scene_id)
                or []
            )
            if isinstance(item, Mapping)
        ]
        aliases = {
            "signal": {"signal", "junction"},
            "junction": {"signal", "junction"},
            "lane": {"lane"},
            "bus-stop": {"busStop", "stop"},
            "corridor": {"busSegment", "corridor", "edge"},
            "spatial-binding": set(),
        }
        accepted = aliases.get(entity_type)
        if accepted is None or not accepted:
            return bindings
        return [
            item
            for item in bindings
            if str(item.get("targetType") or "") in accepted
            or str(item.get("roadnetElementType") or "") in accepted
        ]

    def _data_targets(self, entity_type: str) -> List[Dict[str, Any]]:
        try:
            rows = [
                dict(item)
                for item in self.data.read("perception.object-state/v1")
                if isinstance(item, Mapping)
            ]
        except PermissionError:
            frame = self.scope.frame or self.scope.store.sumo_runtime.latest(self.scope.scene_id)
            rows = [dict(item) for item in frame.get("vehicles") or [] if isinstance(item, Mapping)]
        if entity_type == "bus":
            return [
                item
                for item in rows
                if bool(item.get("isBus") or item.get("targetBus"))
                or "bus" in str(item.get("vehicleId") or item.get("id") or "").lower()
            ]
        return rows

    def _derived_targets(self, entity_type: str) -> List[Dict[str, Any]]:
        frame = self.scope.frame or self.scope.store.sumo_runtime.latest(self.scope.scene_id)
        if entity_type == "lane":
            return [dict(item) for item in frame.get("laneStats") or [] if isinstance(item, Mapping)]
        semantic = self.scope.scene.get("semanticObjects")
        if isinstance(semantic, Mapping):
            values = semantic.get(entity_type) or semantic.get("%ss" % entity_type)
            if isinstance(values, list):
                return [dict(item) for item in values if isinstance(item, Mapping)]
            if isinstance(values, Mapping):
                return [dict(values)]
        return []


class PlatformAlgorithmOutputSink:
    def __init__(self, scope: AlgorithmServiceScope, access: ManifestAccess) -> None:
        self.scope = scope
        self.access = access

    def emit(self, contract: str, payload: Mapping[str, Any], **metadata: Any) -> Mapping[str, Any]:
        output = self.access.output(contract)
        body = dict(payload or {})
        payload_schema = output.get("payloadSchema")
        if isinstance(payload_schema, Mapping):
            errors = list(Draft202012Validator(dict(payload_schema)).iter_errors(body))
            if errors:
                raise ValueError("输出契约 %s 校验失败：%s" % (contract, errors[0].message))
        if contract in PERCEPTION_CONTRACTS:
            return self._emit_perception(contract, body, metadata)
        if contract in CONTROL_OUTPUT_LOG_KINDS:
            return self._emit_control_log(contract, body, metadata)
        if str(output.get("kind") or "") == "artifact":
            return self._emit_result_record(contract, body, metadata)
        return {
            "ok": True,
            "contract": contract,
            "persistence": output.get("persistence") or "runtime",
            "payload": body,
        }

    def _emit_perception(
        self,
        contract: str,
        payload: Dict[str, Any],
        metadata: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        table, entity_column = PERCEPTION_CONTRACTS[contract]
        run_id = str(metadata.get("runId") or self.scope.perception_run_id or "")
        scene_id = int(metadata.get("sceneId") or self.scope.scene_id or 0)
        task_id = int(metadata.get("taskId") or self.scope.task_id or 0) or None
        sim_time = _number(metadata.get("simTimeS"), self.scope.sim_time_s)
        entity_id = str(
            metadata.get("entityId")
            or payload.get("objectId")
            or payload.get("vehicleId")
            or payload.get("laneId")
            or payload.get("eventId")
            or payload.get("signalId")
            or payload.get("tlLogicId")
            or ""
        )
        if not run_id or not scene_id or not entity_id:
            raise ValueError("感知输出缺少 runId、sceneId 或 entityId。")
        now = _now_ms()
        sql = """
            INSERT INTO %s(
                run_id, scene_id, task_id, sim_time_s, %s,
                payload_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id, sim_time_s, %s) DO UPDATE SET
                task_id = excluded.task_id,
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
        """ % (table, entity_column, entity_column)
        with self.scope.store.connect() as conn:
            conn.execute(
                sql,
                (
                    run_id,
                    scene_id,
                    task_id,
                    sim_time,
                    entity_id,
                    json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                    now,
                    now,
                ),
            )
        return {
            "ok": True,
            "contract": contract,
            "runId": run_id,
            "sceneId": scene_id,
            "taskId": task_id,
            "simTimeS": sim_time,
            "entityId": entity_id,
        }

    def _emit_control_log(
        self,
        contract: str,
        payload: Dict[str, Any],
        metadata: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        run_id = str(metadata.get("runId") or self.scope.control_run_id or "")
        if not run_id or not self.scope.task_id:
            raise ValueError("控制输出缺少 controlRunId 或 taskId。")
        sim_time = _number(metadata.get("simTimeS"), self.scope.sim_time_s)
        body = {**payload, "sim_time_s": sim_time}
        kind = CONTROL_OUTPUT_LOG_KINDS[contract]
        result = self.scope.store.control_runtime_logs.write(
            run_id,
            self.scope.task_id,
            self.scope.scene_id or None,
            {kind: [body]},
        )
        return {"ok": True, "contract": contract, "runId": run_id, **result}

    def _emit_result_record(
        self,
        contract: str,
        payload: Dict[str, Any],
        metadata: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        result_id = str(
            metadata.get("resultId")
            or "algo-%s-%s-%s"
            % (
                self.scope.task_id or self.scope.job.get("jobId") or "job",
                self.scope.manifest.get("key") or "algorithm",
                hashlib.sha1(contract.encode("utf-8")).hexdigest()[:8],
            )
        )
        return self.scope.store.upsert_result_record(
            {
                "resultId": result_id,
                "kind": str(metadata.get("kind") or self.scope.manifest.get("domain") or "computer"),
                "sceneId": self.scope.scene_id or None,
                "taskId": self.scope.task_id or None,
                "jobId": self.scope.job.get("jobId") or "",
                "status": str(metadata.get("status") or "done"),
                "summary": str(metadata.get("summary") or payload.get("summary") or ""),
                "artifactUrl": str(payload.get("artifactUrl") or ""),
                "artifactPath": str(payload.get("artifactPath") or ""),
                "metadata": {**payload, "contract": contract},
            }
        )


class PlatformAlgorithmCommandBus:
    def __init__(self, scope: AlgorithmServiceScope, access: ManifestAccess) -> None:
        self.scope = scope
        self.access = access

    def submit(self, command_kind: str, payload: Mapping[str, Any], **metadata: Any) -> Mapping[str, Any]:
        self.access.command(command_kind)
        self._ensure_active_control_session()
        body = dict(payload or {})
        idempotency_key = str(
            metadata.get("idempotencyKey")
            or body.get("sourceDecisionId")
            or body.get("decisionId")
            or body.get("commandId")
            or ""
        )
        if not idempotency_key:
            raise ValueError("控制命令必须提供 sourceDecisionId 或 idempotencyKey。")
        command_id = _stable_command_id(self.scope.task_id, command_kind, idempotency_key)
        existing = self.scope.store.get_control_command(command_id)
        if existing:
            return existing
        command_envelope = {
            "commandId": command_id,
            "controlRunId": self.scope.control_run_id,
            "sourceDecisionId": idempotency_key,
            "sceneId": self.scope.scene_id,
            "runId": str(self.scope.runtime.get("perceptionRunId") or self.scope.frame.get("runId") or ""),
            "kind": command_kind,
            "payload": body,
        }
        realtime_bus = getattr(self.scope.store, "realtime_bus", None)
        if realtime_bus is not None:
            command_envelope = realtime_bus.submit_command(command_envelope)
            realtime_bus.validate_command(
                command_envelope,
                scene_id=self.scope.scene_id,
                run_id=str(self.scope.runtime.get("perceptionRunId") or self.scope.frame.get("runId") or ""),
            )
        try:
            ack = self._execute(command_kind, body, command_id)
        except Exception as exc:
            if realtime_bus is not None:
                realtime_bus.ack_command(
                {
                    **command_envelope,
                    "accepted": False,
                    "executed": False,
                    "executedAt": _now_ms(),
                    "rejectReason": str(exc),
                })
            raise
        if realtime_bus is not None:
            realtime_bus.ack_command(
            {
                **command_envelope,
                "accepted": str(ack.get("state") or "") not in {"rejected", "error"},
                "executed": str(ack.get("state") or "") in {"applied", "done", "accepted"},
                "executedAt": _now_ms(),
                "result": ack,
                "rejectReason": str(ack.get("rejectReason") or ""),
            })
        record = {
            "commandId": command_id,
            "deviceId": str(body.get("deviceId") or body.get("signalId") or body.get("tlLogicId") or "sumo-traci"),
            "type": command_kind,
            "targetPhase": int(body.get("targetPhase") or 0),
            "requestedSeconds": int(
                body.get("requestedSeconds")
                or body.get("durationS")
                or body.get("duration")
                or 0
            ),
            "status": str(ack.get("state") or "applied"),
            "ack": {
                **ack,
                "taskId": self.scope.task_id,
                "sceneId": self.scope.scene_id,
                "controlRunId": self.scope.control_run_id,
                "sourceDecisionId": idempotency_key,
                "commandKind": command_kind,
                "payload": body,
            },
            "signal": (
                self.scope.store.sumo_runtime.signal_status(
                    self.scope.scene_id,
                    str(body.get("signalId") or body.get("tlLogicId") or ""),
                )
                if command_kind == "signal.green-extension"
                else {}
            ),
            "audit": [
                {
                    "time": _now_ms(),
                    "actor": str(self.scope.manifest.get("key") or "algorithm-plugin"),
                    "action": command_kind,
                    "detail": idempotency_key,
                }
            ],
        }
        return self.scope.store.create_control_command(record)

    def _ensure_active_control_session(self) -> None:
        if str(self.scope.task.get("status") or "") != "running":
            raise RuntimeError("控制任务当前未运行，拒绝下发命令。")
        current = self.scope.store.get_control_runtime(self.scope.task_id)
        current_run_id = str(current.get("controlRunId") or "")
        if self.scope.control_run_id and current_run_id != self.scope.control_run_id:
            raise RuntimeError("控制会话已切换，拒绝旧插件会话下发命令。")

    def _execute(self, command_kind: str, payload: Dict[str, Any], command_id: str) -> Dict[str, Any]:
        runtime = self.scope.store.sumo_runtime
        if command_kind == "signal.green-extension":
            return runtime.extend_green(
                self.scope.scene_id,
                str(payload.get("signalId") or payload.get("tlLogicId") or ""),
                int(payload.get("targetPhase") or 0),
                int(payload.get("requestedSeconds") or 0),
                command_id,
            )
        if command_kind == "signal.phase-duration":
            return runtime.set_phase_duration(
                self.scope.scene_id,
                str(payload.get("signalId") or payload.get("tlLogicId") or ""),
                int(payload.get("targetPhase") or 0),
                _number(payload.get("durationS")),
                command_id,
            )
        if command_kind == "vehicle.speed-guidance":
            return runtime.slow_down(
                self.scope.scene_id,
                str(payload.get("vehicleId") or ""),
                _number(payload.get("speedMps")),
                _number(payload.get("durationS")),
                command_id,
            )
        if command_kind == "vehicle.station-hold":
            return runtime.hold_vehicle(
                self.scope.scene_id,
                str(payload.get("vehicleId") or ""),
                str(payload.get("stopId") or ""),
                _number(payload.get("durationS")),
                command_id,
            )
        if command_kind == "vehicle.lane-change":
            return runtime.change_lane(
                self.scope.scene_id,
                str(payload.get("vehicleId") or ""),
                int(payload.get("laneIndex") or 0),
                _number(payload.get("durationS")),
                command_id,
            )
        raise ValueError("平台尚未实现控制命令：%s" % command_kind)


class PlatformAlgorithmRealtimeReader:
    def __init__(self, scope: AlgorithmServiceScope) -> None:
        self.scope = scope

    def latest_frame(self) -> Mapping[str, Any]:
        if self.scope.frame:
            return dict(self.scope.frame)
        return self.scope.store.realtime_bus.latest_frame(self.scope.scene_id)

    def latest_control_tick(self) -> Mapping[str, Any]:
        return self.scope.store.realtime_bus.latest_control_tick(self.scope.scene_id)


def build_algorithm_services(
    store: Any,
    manifest: Mapping[str, Any],
    *,
    task: Optional[Mapping[str, Any]] = None,
    scene: Optional[Mapping[str, Any]] = None,
    runtime: Optional[Mapping[str, Any]] = None,
    frame: Optional[Mapping[str, Any]] = None,
    job: Optional[Mapping[str, Any]] = None,
) -> AlgorithmServices:
    scope = AlgorithmServiceScope(
        store=store,
        manifest=manifest or {},
        task=task or {},
        scene=scene or {},
        runtime=runtime or {},
        frame=frame or {},
        job=job or {},
    )
    access = ManifestAccess(scope)
    data = PlatformAlgorithmDataReader(scope, access)
    return AlgorithmServices(
        data=data,
        targets=PlatformAlgorithmTargetResolver(scope, access, data),
        outputs=PlatformAlgorithmOutputSink(scope, access),
        commands=PlatformAlgorithmCommandBus(scope, access),
        realtime=PlatformAlgorithmRealtimeReader(scope),
    )
