from __future__ import annotations

import csv
import importlib.util
import re
import statistics
import sys
import threading
from pathlib import Path
from types import ModuleType
from typing import Any, Dict, List, Mapping, Optional, Tuple


ASSET_ROOT = Path(__file__).resolve().parent / "section_priority_assets"
ALGORITHM_PATH = ASSET_ROOT / "run_j12_approach_joint_control.py"
BASELINE_PATH = ASSET_ROOT / "analysis_outputs" / "j12_approach_bus_stats_baseline_current.csv"
SECTION_DETECTION_EDGES = {"255", "201", "117"}


class PlatformSectionTraCIException(RuntimeError):
    pass


class _SimulationFacade:
    def __init__(self, owner: "PlatformSectionTraCIFacade") -> None:
        self.owner = owner

    def getTime(self) -> float:
        return self.owner.sim_time


class _VehicleFacade:
    def __init__(self, owner: "PlatformSectionTraCIFacade") -> None:
        self.owner = owner

    def getIDList(self) -> List[str]:
        return list(self.owner.vehicles)

    def _row(self, vehicle_id: str) -> Dict[str, Any]:
        row = self.owner.vehicles.get(str(vehicle_id))
        if row is None:
            raise PlatformSectionTraCIException("vehicle not found: %s" % vehicle_id)
        return row

    def getRoadID(self, vehicle_id: str) -> str:
        return str(self._row(vehicle_id).get("edgeId") or "")

    def getLaneID(self, vehicle_id: str) -> str:
        return str(self._row(vehicle_id).get("laneId") or "")

    def getLaneIndex(self, vehicle_id: str) -> int:
        row = self._row(vehicle_id)
        value = row.get("laneIndex")
        if value not in (None, ""):
            return int(value)
        lane_id = str(row.get("laneId") or "")
        try:
            return int(lane_id.rsplit("_", 1)[-1])
        except (TypeError, ValueError):
            return 0

    def getLanePosition(self, vehicle_id: str) -> float:
        return float(self._row(vehicle_id).get("lanePositionM") or 0.0)

    def getSpeed(self, vehicle_id: str) -> float:
        return float(self._row(vehicle_id).get("speedMps") or 0.0)

    def getLeader(self, vehicle_id: str, distance_m: float) -> Optional[Tuple[str, float]]:
        leader = self._row(vehicle_id).get("leader")
        if not isinstance(leader, dict):
            return None
        leader_id = str(leader.get("vehicleId") or "")
        if not leader_id or leader_id not in self.owner.vehicles:
            return None
        gap = float(leader.get("gapM") or 0.0)
        if gap > float(distance_m or 0.0):
            return None
        return leader_id, gap

    def getNextTLS(self, vehicle_id: str) -> List[Tuple[str, int, float, str]]:
        rows = self._row(vehicle_id).get("nextTls") or []
        return [
            (
                str(row.get("tlLogicId") or ""),
                int(row.get("linkIndex") or 0),
                float(row.get("distanceM") or 0.0),
                str(row.get("state") or ""),
            )
            for row in rows
            if isinstance(row, dict)
        ]

    def changeLane(self, vehicle_id: str, lane_index: int, duration_s: float) -> None:
        command_key = self.owner.command_key("lane", vehicle_id)
        try:
            ack = self.owner.runtime_manager.change_lane(
                self.owner.scene_id,
                str(vehicle_id),
                int(lane_index),
                float(duration_s),
                command_key,
            )
        except Exception as exc:
            raise PlatformSectionTraCIException(str(exc)) from exc
        self.owner.record_execution("lane-guidance", vehicle_id, command_key, ack)

    def setSpeed(self, vehicle_id: str, speed_mps: float) -> None:
        if float(speed_mps) < 0:
            return
        raise PlatformSectionTraCIException("section runtime does not support direct setSpeed")


class _LaneFacade:
    def __init__(self, owner: "PlatformSectionTraCIFacade") -> None:
        self.owner = owner

    def _row(self, lane_id: str) -> Dict[str, Any]:
        return self.owner.lanes.get(str(lane_id)) or {}

    def getLastStepHaltingNumber(self, lane_id: str) -> int:
        row = self._row(lane_id)
        return int(row.get("queueCount", row.get("stoppedCount", 0)) or 0)

    def getLastStepMeanSpeed(self, lane_id: str) -> float:
        row = self._row(lane_id)
        if row.get("meanSpeedMps") not in (None, ""):
            return float(row.get("meanSpeedMps") or 0.0)
        return float(row.get("averageSpeedKph") or 0.0) / 3.6

    def getLastStepOccupancy(self, lane_id: str) -> float:
        return float(self._row(lane_id).get("occupancy") or 0.0)


class _TrafficLightFacade:
    def __init__(self, owner: "PlatformSectionTraCIFacade") -> None:
        self.owner = owner

    def _row(self, signal_id: str) -> Dict[str, Any]:
        row = self.owner.signals.get(str(signal_id))
        if row is None:
            raise PlatformSectionTraCIException("signal not found: %s" % signal_id)
        return row

    def getPhase(self, signal_id: str) -> int:
        return int(self._row(signal_id).get("phaseIndex") or 0)

    def getNextSwitch(self, signal_id: str) -> float:
        return float(self._row(signal_id).get("nextSwitchSimTimeS") or self.owner.sim_time)

    def getRedYellowGreenState(self, signal_id: str) -> str:
        return str(self._row(signal_id).get("rawState") or "")

    def setPhaseDuration(self, signal_id: str, duration_s: float) -> None:
        row = self._row(signal_id)
        target_phase = int(row.get("phaseIndex") or 0)
        current_remaining = max(
            0.0,
            float(row.get("nextSwitchSimTimeS") or self.owner.sim_time) - self.owner.sim_time,
        )
        requested_duration = max(0.0, float(duration_s))
        if requested_duration <= current_remaining:
            return
        command_key = self.owner.command_key("signal", self.owner.current_vehicle_id)
        try:
            ack = self.owner.runtime_manager.set_phase_duration(
                self.owner.scene_id,
                str(signal_id),
                target_phase,
                requested_duration,
                command_key,
            )
        except Exception as exc:
            raise PlatformSectionTraCIException(str(exc)) from exc
        row["nextSwitchSimTimeS"] = ack.get("nextSwitchSimTimeS")
        row["remainingS"] = ack.get("remainingS")
        row["extensionS"] = ack.get("duration")
        self.owner.record_execution("green-extension", self.owner.current_vehicle_id, command_key, ack)


class PlatformSectionTraCIFacade:
    TraCIException = PlatformSectionTraCIException

    def __init__(self, runtime_manager: Any, scene_id: int, control_run_id: str) -> None:
        self.runtime_manager = runtime_manager
        self.scene_id = int(scene_id)
        self.control_run_id = str(control_run_id)
        self.sim_time = 0.0
        self.current_vehicle_id = ""
        self.vehicles: Dict[str, Dict[str, Any]] = {}
        self.lanes: Dict[str, Dict[str, Any]] = {}
        self.signals: Dict[str, Dict[str, Any]] = {}
        self.executions: List[Dict[str, Any]] = []
        self.simulation = _SimulationFacade(self)
        self.vehicle = _VehicleFacade(self)
        self.lane = _LaneFacade(self)
        self.trafficlight = _TrafficLightFacade(self)

    def update(self, snapshot: Mapping[str, Any]) -> None:
        self.sim_time = float(snapshot.get("simTimeS") or 0.0)
        self.vehicles = {
            str(row.get("vehicleId") or row.get("id") or ""): dict(row)
            for row in snapshot.get("vehicles") or []
            if isinstance(row, dict) and (row.get("vehicleId") or row.get("id"))
        }
        self.lanes = {
            str(row.get("laneId") or row.get("id") or ""): dict(row)
            for row in snapshot.get("lanes") or []
            if isinstance(row, dict) and (row.get("laneId") or row.get("id"))
        }
        self.signals = {
            str(row.get("tlLogicId") or row.get("junctionId") or ""): dict(row)
            for row in snapshot.get("signals") or []
            if isinstance(row, dict) and (row.get("tlLogicId") or row.get("junctionId"))
        }

    def command_key(self, action: str, vehicle_id: str) -> str:
        return "%s:%s:%.3f:%s" % (self.control_run_id, action, self.sim_time, vehicle_id or "signal")

    def record_execution(self, action: str, vehicle_id: str, command_key: str, ack: Mapping[str, Any]) -> None:
        self.executions.append(
            {
                "sim_time_s": self.sim_time,
                "vehicle_id": str(vehicle_id or ""),
                "kind": action,
                "source_decision_id": command_key,
                "execution_status": "accepted" if str(ack.get("state") or "") == "applied" else str(ack.get("state") or "rejected"),
                "platform_ack": dict(ack),
            }
        )

    def drain_executions(self) -> List[Dict[str, Any]]:
        rows = self.executions
        self.executions = []
        return rows


class SectionPrioritySession:
    def __init__(
        self,
        runtime_manager: Any,
        scene_id: int,
        task_id: int,
        control_run_id: str,
        parameter_values: Optional[Mapping[str, Any]] = None,
    ) -> None:
        self.scene_id = int(scene_id)
        self.task_id = int(task_id)
        self.control_run_id = str(control_run_id)
        self.module = self._load_algorithm_module()
        self.facade = PlatformSectionTraCIFacade(runtime_manager, scene_id, control_run_id)
        self.module.traci = self.facade
        self.target_segments = self.module.build_target_segments()
        self.config = self._strategy(parameter_values or {})
        self.controller = self.module.J12ApproachController(self.target_segments, self.config)
        self.tracked: Dict[str, Dict[str, Any]] = {}
        self.completed_ids: set[str] = set()
        self.effects: List[Dict[str, Any]] = []
        self.commands: List[Dict[str, Any]] = []
        self.command_ids: set[str] = set()
        self.baseline_records = self._baseline_records()
        self.lock = threading.RLock()

    def close(self) -> None:
        sys.modules.pop(self.module.__name__, None)

    def _load_algorithm_module(self) -> ModuleType:
        if not ALGORITHM_PATH.is_file():
            raise RuntimeError("区段保障算法资产缺失：%s" % ALGORITHM_PATH)
        name = "clawtlc_section_priority_%s" % re.sub(r"\W+", "_", self.control_run_id)
        spec = importlib.util.spec_from_file_location(name, ALGORITHM_PATH)
        if spec is None or spec.loader is None:
            raise RuntimeError("无法加载区段保障算法资产。")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module

    def _strategy(self, values: Mapping[str, Any]) -> Any:
        defaults = self.module.STRATEGY_CANDIDATES[-1]
        fields = {
            "fixed_extension_s": ("fixedExtensionS",),
            "lane_change_duration": ("laneChangeDurationS",),
            "lane_change_cooldown": ("laneChangeCooldownS",),
            "queue_weight": ("queueWeight",),
            "speed_weight": ("speedWeight",),
            "occupancy_weight": ("occupancyWeight",),
            "leader_gap_threshold": ("leaderGapThresholdM",),
            "leader_speed_threshold": ("leaderSpeedThresholdMps",),
            "distance_trigger_m": ("distanceTriggerM",),
            "min_score_gain": ("minScoreGain",),
        }
        resolved = {}
        for field, keys in fields.items():
            value = next((values.get(key) for key in keys if values.get(key) not in (None, "")), getattr(defaults, field))
            resolved[field] = float(value)
        return self.module.StrategyConfig(str(values.get("strategy") or defaults.name), **resolved)

    def tick(self, snapshot: Mapping[str, Any]) -> Dict[str, Any]:
        with self.lock:
            self.facade.update(snapshot)
            sim_time = self.facade.sim_time
            alive = set(self.facade.vehicles)
            for vehicle_id in list(self.tracked):
                if vehicle_id not in alive:
                    self.tracked.pop(vehicle_id, None)
            for vehicle_id, vehicle in sorted(self.facade.vehicles.items()):
                route_id = str(vehicle.get("routeId") or "")
                if route_id not in self.module.TARGET_ROUTE_IDS:
                    continue
                edge_id = str(vehicle.get("edgeId") or "")
                if edge_id == self.module.START_EDGE and vehicle_id not in self.tracked and vehicle_id not in self.completed_ids:
                    distance = float((self.target_segments.get(route_id) or {}).get("distance_m") or 0.0)
                    self.tracked[vehicle_id] = {
                        "startTimeS": sim_time,
                        "distanceM": distance,
                        "redWaitS": 0.0,
                        "routeId": route_id,
                    }
                tracked = self.tracked.get(vehicle_id)
                if not tracked:
                    continue
                self.facade.current_vehicle_id = vehicle_id
                if self.module.is_red_waiting(vehicle_id):
                    tracked["redWaitS"] += 1.0
                self.controller.control_vehicle(sim_time, vehicle_id, route_id)
                if edge_id == self.module.END_EDGE and vehicle_id not in self.completed_ids:
                    self._complete(vehicle_id, tracked, sim_time)
            executions = self.facade.drain_executions()
            new_commands = self._collect_commands(executions)
            summary = self._summary(snapshot)
            return {
                "summary": summary,
                "commands": list(self.commands),
                "effects": list(self.effects),
                "logRows": {
                    "section_snapshot": [
                        {
                            "sim_time_s": sim_time,
                            "vehicle_count": len(summary["currentVehicleSpeeds"]),
                            "lane_count": len(summary["currentLaneSpeeds"]),
                            "tracked_count": len(self.tracked),
                        }
                    ],
                    "lane_command": [row for row in new_commands if row.get("kind") == "lane-guidance"],
                    "signal_command": [row for row in new_commands if row.get("kind") == "green-extension"],
                    "section_execution": executions,
                    "effect": list(self.effects[-1:]) if self.effects and self.effects[-1].get("endSimTimeS") == sim_time else [],
                },
            }

    def _collect_commands(self, executions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        new_rows: List[Dict[str, Any]] = []
        lane_events = list(self.controller.lane_events)
        signal_events = list(self.controller.signal_events)
        for kind, events in (("lane-guidance", lane_events), ("green-extension", signal_events)):
            for event in events:
                command_id = "%s:%s:%s:%s" % (
                    self.control_run_id,
                    kind,
                    event.get("time_s"),
                    event.get("vehicle_id"),
                )
                if command_id in self.command_ids:
                    continue
                execution = next(
                    (
                        row
                        for row in executions
                        if row.get("kind") == kind
                        and str(row.get("vehicle_id") or "") == str(event.get("vehicle_id") or "")
                        and abs(float(row.get("sim_time_s") or 0) - float(event.get("time_s") or 0)) < 0.01
                    ),
                    {},
                )
                row = self._command_row(kind, event, execution, command_id)
                self.command_ids.add(command_id)
                self.commands.append(row)
                new_rows.append(row)
        self.commands.sort(key=lambda row: float(row.get("triggerSimTimeS") or 0))
        return new_rows

    def _command_row(self, kind: str, event: Mapping[str, Any], execution: Mapping[str, Any], command_id: str) -> Dict[str, Any]:
        sim_time = float(event.get("time_s") or 0.0)
        bus_id = str(event.get("vehicle_id") or "")
        ack = dict(execution.get("platform_ack") or {})
        applied = 0.0
        remaining_before = None
        remaining_after = None
        if kind == "lane-guidance":
            from_lane = event.get("from_lane")
            to_lane = event.get("to_lane")
            command = "车道 %s -> %s" % (from_lane, to_lane)
            target = "edge %s lane %s" % (event.get("edge_id") or "-", to_lane)
            items = [
                {"label": "车道", "value": "%s -> %s" % (from_lane, to_lane), "tone": "good"},
                {"label": "分数提升", "value": str(event.get("score_gain") or 0), "tone": "good"},
            ]
            requested = 0
        else:
            requested = int(float(event.get("fixed_extension_s") or 0))
            remaining_before = float(ack.get("previousRemainingS", event.get("remaining_before_s") or 0.0))
            remaining_after = float(ack.get("remainingS", remaining_before + requested))
            applied = float(ack.get("duration", max(0.0, remaining_after - remaining_before)) or 0.0)
            command = "J12 绿延请求 +%ss · 实际 +%ss · %.1fs -> %.1fs" % (
                requested,
                "%g" % applied,
                remaining_before,
                remaining_after,
            )
            target = "J12 · link %s" % (event.get("link_index") or "1/2/3")
            items = [
                {"label": "绿延前", "value": "%.1fs" % remaining_before, "tone": "normal"},
                {"label": "绿延后", "value": "%.1fs" % remaining_after, "tone": "good"},
                {"label": "ETA", "value": "%ss" % event.get("eta_s"), "tone": "normal"},
                {"label": "请求", "value": "+%ss" % requested, "tone": "normal"},
                {"label": "实际延长", "value": "+%ss" % ("%g" % applied), "tone": "good"},
            ]
        status = str(execution.get("execution_status") or ("accepted" if ack else "issued"))
        return {
            "commandId": command_id,
            "sourceDecisionId": execution.get("source_decision_id") or command_id,
            "kind": kind,
            "kindLabel": "车道诱导" if kind == "lane-guidance" else "信号绿延",
            "busId": bus_id,
            "routeId": str(event.get("route_id") or ""),
            "triggerSimTimeS": sim_time,
            "triggerTime": "仿真 %.1fs" % sim_time,
            "target": target,
            "command": command,
            "commandItems": items,
            "requestedSeconds": requested,
            "appliedSeconds": round(applied, 3),
            "remainingBeforeS": round(remaining_before, 3) if remaining_before is not None else None,
            "remainingAfterS": round(remaining_after, 3) if remaining_after is not None else None,
            "status": status,
            "statusLabel": "已执行" if status == "accepted" else status,
            "executionStatus": status,
            "rejectReason": execution.get("reject_reason") or "",
            "instruction": "执行原区段保障算法生成的%s。" % ("车道选择" if kind == "lane-guidance" else "J12绿延请求"),
            "reason": "score_gain=%s" % event.get("score_gain") if kind == "lane-guidance" else "ETA进入原算法固定绿延窗口",
            "platformAck": ack,
            "previousNextSwitchSimTimeS": ack.get("previousNextSwitchSimTimeS"),
            "nextSwitchSimTimeS": ack.get("nextSwitchSimTimeS"),
            "tone": "good",
            "sim_time_s": sim_time,
            "vehicle_id": bus_id,
        }

    def _complete(self, vehicle_id: str, tracked: Mapping[str, Any], sim_time: float) -> None:
        start = float(tracked.get("startTimeS") or sim_time)
        travel = max(0.0, sim_time - start)
        distance = float(tracked.get("distanceM") or 0.0)
        speed_kph = distance / max(travel, 1.0) * 3.6
        baseline_speed = self._baseline_speed(vehicle_id)
        improvement = speed_kph - baseline_speed if baseline_speed else 0.0
        command = next((row for row in reversed(self.commands) if row.get("busId") == vehicle_id), {})
        self.effects.append(
            {
                "commandId": command.get("commandId") or "section-effect:%s:%s" % (self.control_run_id, vehicle_id),
                "busId": vehicle_id,
                "routeId": tracked.get("routeId") or "",
                "startSimTimeS": start,
                "endSimTimeS": sim_time,
                "enterTime": "%.1fs" % start,
                "leaveTime": "%.1fs" % sim_time,
                "travelTime": "%.1fs" % travel,
                "speedBefore": "%.2f km/h" % baseline_speed if baseline_speed else "-",
                "speedAfter": "%.2f km/h" % speed_kph,
                "redWait": "%.0fs" % float(tracked.get("redWaitS") or 0.0),
                "improvementKph": round(improvement, 3),
                "effective": speed_kph >= baseline_speed if baseline_speed else True,
                "result": "已完成",
                "evidence": "本次共享 SUMO 会话实测完成，未读取旧回放结果。",
                "sim_time_s": sim_time,
                "vehicle_id": vehicle_id,
            }
        )
        self.completed_ids.add(vehicle_id)
        self.tracked.pop(vehicle_id, None)

    def _summary(self, snapshot: Mapping[str, Any]) -> Dict[str, Any]:
        sim_time = float(snapshot.get("simTimeS") or 0.0)
        vehicles = [
            {
                "vehicleId": row.get("vehicleId") or row.get("id"),
                "busId": row.get("vehicleId") or row.get("id"),
                "routeId": row.get("routeId") or "",
                "edgeId": row.get("edgeId") or "",
                "laneId": row.get("laneId") or "",
                "lanePositionM": float(row.get("lanePositionM") or 0.0),
                "speedMps": float(row.get("speedMps") or 0.0),
                "speedKph": float(row.get("speedKph") or 0.0),
                "simTimeS": sim_time,
            }
            for row in snapshot.get("vehicles") or []
            if isinstance(row, dict)
            and str(row.get("routeId") or "") in self.module.TARGET_ROUTE_IDS
            and str(row.get("edgeId") or "") in SECTION_DETECTION_EDGES
        ]
        lanes = [
            dict(row)
            for row in snapshot.get("lanes") or []
            if isinstance(row, dict)
            and (
                str(row.get("segment") or "") == "J11-J12"
                or str(row.get("laneId") or "").split("_", 1)[0] in SECTION_DETECTION_EDGES
            )
        ]
        segment_summary = next((row for row in lanes if str(row.get("segment") or "") == "J11-J12"), None)
        metric_rows = [segment_summary] if segment_summary else lanes
        current_vehicle_count = sum(max(0, int(row.get("vehicleCount") or 0)) for row in metric_rows)
        weighted_speed_total = sum(
            max(0, int(row.get("vehicleCount") or 0))
            * float(row.get("averageSpeedKph") or float(row.get("meanSpeedMps") or 0.0) * 3.6)
            for row in metric_rows
        )
        current_average_speed = weighted_speed_total / current_vehicle_count if current_vehicle_count else 0.0
        current_queue_count = sum(
            max(0, int(row.get("queueVehicleCount") if row.get("queueVehicleCount") is not None else row.get("queueCount") or 0))
            for row in metric_rows
        )
        current_stopped_count = sum(
            max(0, int(row.get("stoppedVehicleCount") if row.get("stoppedVehicleCount") is not None else row.get("stoppedCount") or 0))
            for row in metric_rows
        )
        baseline_avg = statistics.mean(float(row.get("avg_speed_kph") or 0.0) for row in self.baseline_records) if self.baseline_records else 0.0
        completed_speeds = [self._speed_from_effect(row) for row in self.effects]
        priority_avg = statistics.mean(completed_speeds) if completed_speeds else 0.0
        improvement = (priority_avg - baseline_avg) / baseline_avg * 100.0 if baseline_avg and completed_speeds else 0.0
        return {
            "taskId": self.task_id,
            "sceneId": self.scene_id,
            "controlRunId": self.control_run_id,
            "currentSimTimeS": sim_time,
            "simTimeS": sim_time,
            "source": "platform-perception-live-section-algorithm",
            "sourceLabel": "平台持续感知 · 原区段算法实时控制",
            "scope": "J11-J12 检测区段（255 -> 117，控制点 J12；地图展示 J9-J12 走廊）",
            "strategy": self.config.name,
            "runStatus": "running",
            "media": {},
            "metrics": {
                "segment": "J11_to_J12",
                "segmentLabel": "J11-J12",
                "approach": "J12 approach",
                "selectedStrategy": self.config.name,
                "fixedExtensionS": float(self.config.fixed_extension_s),
                "baselineAvgKph": round(baseline_avg, 3),
                "priorityAvgKph": round(priority_avg, 3),
                "improvementPct": round(improvement, 2),
                "baselineCompleted": len(self.baseline_records),
                "priorityCompleted": len(self.effects),
                "currentAverageSpeedKph": round(current_average_speed, 3),
                "currentVehicleCount": current_vehicle_count,
                "currentQueueVehicleCount": current_queue_count,
                "currentStoppedVehicleCount": current_stopped_count,
            },
            "currentVehicleSpeeds": vehicles,
            "currentLaneSpeeds": lanes,
            "commands": list(self.commands),
            "effects": list(self.effects),
            "events": [
                {"id": row.get("commandId"), "simTimeS": row.get("triggerSimTimeS"), "message": row.get("command")}
                for row in self.commands
            ],
            "allCommands": list(self.commands),
            "allEffects": list(self.effects),
            "currentCommandCount": len(self.commands),
            "currentEffectCount": len(self.effects),
            "totalCommandCount": len(self.commands),
            "totalEffectCount": len(self.effects),
            "simulationSummary": {
                "source": "sumo-traci-live",
                "simTimeS": sim_time,
                "vehicleCount": len(snapshot.get("vehicles") or []),
                "signalCount": len(snapshot.get("signals") or []),
                "trackedBusCount": len(self.tracked),
            },
        }

    def _baseline_records(self) -> List[Dict[str, Any]]:
        if not BASELINE_PATH.is_file():
            return []
        with BASELINE_PATH.open("r", encoding="utf-8-sig", newline="") as handle:
            return [dict(row) for row in csv.DictReader(handle)]

    def _baseline_speed(self, vehicle_id: str) -> float:
        row = next((item for item in self.baseline_records if str(item.get("vehicle_id") or "") == vehicle_id), None)
        try:
            return float((row or {}).get("avg_speed_kph") or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _speed_from_effect(row: Mapping[str, Any]) -> float:
        try:
            return float(str(row.get("speedAfter") or "0").split()[0])
        except (TypeError, ValueError):
            return 0.0


class SectionPriorityRuntimeManager:
    def __init__(self, runtime_manager: Any) -> None:
        self.runtime_manager = runtime_manager
        self.sessions: Dict[str, SectionPrioritySession] = {}
        self.lock = threading.RLock()

    def start(
        self,
        scene_id: int,
        task_id: int,
        control_run_id: str,
        parameter_values: Optional[Mapping[str, Any]] = None,
    ) -> SectionPrioritySession:
        session = SectionPrioritySession(
            self.runtime_manager,
            scene_id,
            task_id,
            control_run_id,
            parameter_values,
        )
        with self.lock:
            self.sessions[control_run_id] = session
        return session

    def tick(self, control_run_id: str, snapshot: Mapping[str, Any]) -> Dict[str, Any]:
        with self.lock:
            session = self.sessions.get(str(control_run_id))
        if session is None:
            raise RuntimeError("区段保障实时算法会话不存在。")
        return session.tick(snapshot)

    def has(self, control_run_id: str) -> bool:
        with self.lock:
            return str(control_run_id) in self.sessions

    def stop(self, control_run_id: str) -> None:
        with self.lock:
            session = self.sessions.pop(str(control_run_id), None)
        if session is not None:
            session.close()

    def stop_scene(self, scene_id: int) -> None:
        with self.lock:
            keys = [key for key, session in self.sessions.items() if session.scene_id == int(scene_id)]
            sessions = [self.sessions.pop(key) for key in keys]
        for session in sessions:
            session.close()
