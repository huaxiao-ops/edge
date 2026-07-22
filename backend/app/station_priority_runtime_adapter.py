from __future__ import annotations

import os
import sys
import threading
import types
from collections import deque
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


ASSET_ROOT = Path(__file__).resolve().parent / "station_priority_assets" / "v3_03"
ALGORITHM_SRC = ASSET_ROOT / "src"
if str(ALGORITHM_SRC) not in sys.path:
    sys.path.insert(0, str(ALGORITHM_SRC))

from bus_priority_control.command import MONITOR_ONLY_COMMAND  # noqa: E402
from bus_priority_control.eta_prediction import PredictionConfig  # noqa: E402
from bus_priority_control.executors.traci_executor import TraCIExecutor  # noqa: E402
from bus_priority_control.input_context import ControlContext, load_controller_config  # noqa: E402
from perception_state.adapters import SumoPerceptionAdapter  # noqa: E402
from perception_state.models import DataQuality, LaneState, SignalState, StationState, VehicleState  # noqa: E402


if "perception_state.logs" not in sys.modules:
    compatibility_logs = types.ModuleType("perception_state.logs")

    def _perception_snapshot_to_rows(snapshot: Dict[str, Any]) -> List[Dict[str, Any]]:
        return [
            {
                "sim_time_s": vehicle.sim_time_s,
                "bus_id": vehicle.bus_id,
                "is_loaded": vehicle.is_loaded,
                "stage": vehicle.current_stage,
                "edge_id": vehicle.edge_id,
                "lane_id": vehicle.lane_id,
                "position_m": vehicle.position_m,
                "speed_mps": vehicle.speed_mps,
                "distance_to_upstream_stop_m": vehicle.distance_to_upstream_stop_m,
                "distance_to_stopline_m": vehicle.distance_to_stopline_m,
                "distance_to_downstream_stop_m": vehicle.distance_to_downstream_stop_m,
                "source": vehicle.data_quality.source,
            }
            for vehicle in (snapshot.get("vehicles") or {}).values()
        ]

    compatibility_logs.perception_snapshot_to_rows = _perception_snapshot_to_rows
    sys.modules["perception_state.logs"] = compatibility_logs

from bus_priority_control.runtime.online_loop import OnlineLoop  # noqa: E402


LOG_KINDS = (
    "perception",
    "eta",
    "headway",
    "signal",
    "candidate",
    "decision",
    "command",
    "execution",
    "feedback",
    "signal_supply",
)


class BufferedRuntimeLog:
    def __init__(self) -> None:
        self.rows: List[Dict[str, Any]] = []

    def write(self, row: Dict[str, Any]) -> None:
        self.rows.append(dict(row))

    def writerows(self, rows: Iterable[Dict[str, Any]]) -> None:
        for row in rows:
            self.write(row)

    def drain(self) -> List[Dict[str, Any]]:
        rows = self.rows
        self.rows = []
        return rows


class _PlatformTrafficLight:
    def __init__(self, facade: "PlatformTraCIFacade") -> None:
        self.facade = facade

    def setPhaseDuration(self, signal_id: str, duration_s: float) -> None:
        status = self.facade.runtime_manager.signal_status(self.facade.scene_id, signal_id)
        phase = int(status.get("current_phase") if status.get("current_phase") is not None else -1)
        if phase < 0:
            raise RuntimeError("共享 SUMO 实时流缺少当前信号相位。")
        self.facade.last_ack = self.facade.runtime_manager.set_phase_duration(
            self.facade.scene_id,
            signal_id,
            phase,
            float(duration_s),
            self.facade.command_key("signal"),
        )


class _PlatformVehicle:
    def __init__(self, facade: "PlatformTraCIFacade") -> None:
        self.facade = facade

    def slowDown(self, vehicle_id: str, speed_mps: float, duration_s: float) -> None:
        self.facade.last_ack = self.facade.runtime_manager.slow_down(
            self.facade.scene_id,
            vehicle_id,
            float(speed_mps),
            float(duration_s),
            self.facade.command_key("speed"),
        )

    def setBusStop(self, vehicle_id: str, stop_id: str, duration: float) -> None:
        self.facade.last_ack = self.facade.runtime_manager.hold_vehicle(
            self.facade.scene_id,
            vehicle_id,
            stop_id,
            float(duration),
            self.facade.command_key("hold"),
        )


class PlatformTraCIFacade:
    """Small TraCI surface backed by the platform-owned scene worker."""

    def __init__(self, runtime_manager: Any, scene_id: int, control_run_id: str) -> None:
        self.runtime_manager = runtime_manager
        self.scene_id = int(scene_id)
        self.control_run_id = str(control_run_id)
        self.source_decision_id = ""
        self.command_type = ""
        self.last_ack: Dict[str, Any] = {}
        self.trafficlight = _PlatformTrafficLight(self)
        self.vehicle = _PlatformVehicle(self)

    def begin(self, source_decision_id: str, command_type: str) -> None:
        self.source_decision_id = str(source_decision_id or "")
        self.command_type = str(command_type or "")
        self.last_ack = {}

    def command_key(self, endpoint: str) -> str:
        return ":".join(
            value
            for value in (self.control_run_id, self.source_decision_id, self.command_type, endpoint)
            if value
        )

    def consume_ack(self) -> Dict[str, Any]:
        ack = dict(self.last_ack)
        self.last_ack = {}
        return ack


class PlatformAlgorithmExecutor:
    """Delegates policy and supply-state behavior to the unmodified v3_03 executor."""

    def __init__(self, delegate: TraCIExecutor, facade: PlatformTraCIFacade) -> None:
        self.delegate = delegate
        self.facade = facade
        self.results: Dict[str, Dict[str, Any]] = {}

    def __getattr__(self, name: str) -> Any:
        return getattr(self.delegate, name)

    def execute(self, command: Any, context: Dict[str, Any]) -> Dict[str, Any]:
        result_key = "%s:%s" % (command.source_decision_id, command.command_type)
        if result_key in self.results:
            return dict(self.results[result_key])
        self.facade.begin(command.source_decision_id, command.command_type)
        result = dict(self.delegate.execute(command, context) or {})
        ack = self.facade.consume_ack()
        if ack:
            result.update(
                {
                    "platform_ack": ack,
                    "previousNextSwitchSimTimeS": ack.get("previousNextSwitchSimTimeS"),
                    "nextSwitchSimTimeS": ack.get("nextSwitchSimTimeS"),
                    "authoritativeSimTimeS": ack.get("simTimeS"),
                }
            )
        self.results[result_key] = dict(result)
        return result

    def apply_signal_debt_if_possible(self, sim_time: float, signal: SignalState) -> Any:
        phase = getattr(signal, "current_phase", "")
        self.facade.begin("supply:%s:%s" % (sim_time, phase), "SIGNAL_SUPPLY")
        return self.delegate.apply_signal_debt_if_possible(sim_time, signal)

    def drain_signal_supply_events(self) -> List[Dict[str, Any]]:
        return self.delegate.drain_signal_supply_events()


class StationPriorityPerceptionProjector:
    """Projects persisted platform payloads into the algorithm's canonical models."""

    def __init__(self) -> None:
        scene_root = ASSET_ROOT / "examples" / "sumo_scene"
        self.static = SumoPerceptionAdapter(scene_root, scene_root)
        self.static.load_static_network()
        self.speed_history: Dict[str, deque] = {bus_id: deque(maxlen=5) for bus_id in self.static.target_ids}
        self.lane_speed_history: deque = deque(maxlen=5)
        self.previous_speed: Dict[str, tuple[float, float]] = {}

    @property
    def target_bus_ids(self) -> List[str]:
        return list(self.static.target_ids)

    @staticmethod
    def _number(value: Any) -> Optional[float]:
        if value in (None, ""):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _tracker_thresholds(self) -> Dict[str, float]:
        upstream = self.static.abs_pos("41", self.static.stop_defs[self.static.upstream_stop_id]["start"])
        upstream_end = self.static.abs_pos("41", self.static.stop_defs[self.static.upstream_stop_id]["end"])
        stopline = self.static.cumulative["102"] + self.static.edge_lengths["102"]
        clearance = stopline + 12.0
        downstream = self.static.abs_pos("110", self.static.stop_defs[self.static.downstream_stop_id]["start"])
        return {
            "upstream": upstream,
            "upstreamEnd": upstream_end,
            "stopline": stopline,
            "clearance": clearance,
            "downstream": downstream,
        }

    def _vehicle_state(self, bus_id: str, row: Optional[Dict[str, Any]], sim_time: float, lane: LaneState) -> VehicleState:
        tracker = self.static.trackers[bus_id]
        thresholds = self._tracker_thresholds()
        if not row:
            return VehicleState(
                sim_time_s=sim_time,
                bus_id=bus_id,
                sequence=int(tracker["sequence"]),
                is_loaded=False,
                planned_departure_time_s=tracker["planned_departure_time_s"],
                upstream_stop_arrival_time_s=tracker["upstream_arrival_s"],
                upstream_stop_departure_time_s=tracker["upstream_depart_s"],
                actual_stopline_time_s=tracker["stopline_time_s"],
                actual_clearance_time_s=tracker["clearance_time_s"],
                actual_downstream_arrival_s=tracker["downstream_arrival_s"],
                data_quality=DataQuality(quality="not_loaded", source="sqlite-perception"),
            )
        edge_id = str(row.get("edgeId") or row.get("mapMatchedEdgeId") or "")
        lane_id = str(row.get("laneId") or row.get("mapMatchedLaneId") or "")
        lane_pos = self._number(row.get("lanePositionM")) or 0.0
        route_index_value = self._number(row.get("routeIndex"))
        route_index = int(route_index_value) if route_index_value is not None else None
        if route_index is None and edge_id in self.static.route_edges:
            route_index = self.static.route_edges.index(edge_id)
        progress = self.static.progress(edge_id, lane_pos, route_index)
        speed = max(0.0, self._number(row.get("speedMps")) or 0.0)
        acceleration = self._number(row.get("accelerationMps2"))
        previous = self.previous_speed.get(bus_id)
        if acceleration is None and previous and sim_time > previous[0]:
            acceleration = (speed - previous[1]) / (sim_time - previous[0])
        self.previous_speed[bus_id] = (sim_time, speed)
        self.speed_history[bus_id].append(speed)
        if progress is not None:
            tracker["last_progress_m"] = progress
            if tracker["depart_seen_s"] is None:
                tracker["depart_seen_s"] = sim_time
            if tracker["upstream_arrival_s"] is None and progress >= thresholds["upstream"]:
                tracker["upstream_arrival_s"] = sim_time
            if tracker["upstream_arrival_s"] is not None and tracker["upstream_depart_s"] is None and progress > thresholds["upstreamEnd"] + 1.0:
                tracker["upstream_depart_s"] = sim_time
            if tracker["stopline_time_s"] is None and progress >= thresholds["stopline"]:
                tracker["stopline_time_s"] = sim_time
            if tracker["clearance_time_s"] is None and progress >= thresholds["clearance"]:
                tracker["clearance_time_s"] = sim_time
            if tracker["downstream_arrival_s"] is None and progress >= thresholds["downstream"]:
                tracker["downstream_arrival_s"] = sim_time
        if tracker["upstream_arrival_s"] is None:
            stage = "before_upstream_stop"
        elif tracker["upstream_depart_s"] is None:
            stage = "at_upstream_stop"
        elif tracker["stopline_time_s"] is None:
            stage = "between_upstream_and_j9_stopline"
        elif tracker["clearance_time_s"] is None:
            stage = "inside_j9_conflict_area"
        elif tracker["downstream_arrival_s"] is None:
            stage = "between_clearance_and_downstream_stop"
        else:
            stage = "arrived_j9_downstream_stop"
        served_dwell = 0.0
        station_remaining = 30.0
        if tracker["upstream_arrival_s"] is not None and tracker["upstream_depart_s"] is None:
            served_dwell = min(max(sim_time - float(tracker["upstream_arrival_s"]), 0.0), 30.0)
            station_remaining = max(30.0 - served_dwell, 0.0)
        elif tracker["upstream_depart_s"] is not None:
            served_dwell = 30.0
            station_remaining = 0.0
        stopped = speed < 0.1
        stop_reason = "station" if stage == "at_upstream_stop" else "queue" if stopped and (lane.halting_number or 0) > 0 else "signal" if stopped else "none"
        return VehicleState(
            sim_time_s=sim_time,
            bus_id=bus_id,
            sequence=int(tracker["sequence"]),
            is_loaded=True,
            edge_id=edge_id,
            lane_id=lane_id,
            lane_position_m=lane_pos,
            route_index=route_index,
            position_m=progress,
            speed_mps=speed,
            acceleration_mps2=acceleration,
            speed_history_mps=list(self.speed_history[bus_id]),
            distance_to_upstream_stop_m=max(thresholds["upstream"] - progress, 0.0) if progress is not None else None,
            distance_to_stopline_m=max(thresholds["stopline"] - progress, 0.0) if progress is not None else None,
            distance_clearance_to_downstream_stop_m=max(thresholds["downstream"] - max(progress or thresholds["stopline"], thresholds["clearance"]), 0.0) if progress is not None else 50.0,
            distance_to_downstream_stop_m=max(thresholds["downstream"] - progress, 0.0) if progress is not None else None,
            current_stage=stage,
            is_stopped=stopped,
            stop_reason=stop_reason,
            served_dwell_s=served_dwell,
            station_remaining_s=station_remaining,
            station_dwell_source="sqlite_perception_projector",
            station_dwell_stage=stage,
            upstream_stop_arrival_time_s=tracker["upstream_arrival_s"],
            upstream_stop_departure_time_s=tracker["upstream_depart_s"],
            actual_stopline_time_s=tracker["stopline_time_s"],
            actual_clearance_time_s=tracker["clearance_time_s"],
            actual_downstream_arrival_s=tracker["downstream_arrival_s"],
            planned_departure_time_s=tracker["planned_departure_time_s"],
            data_quality=DataQuality(quality="observed", source="sqlite-perception"),
        )

    def _lane_state(self, rows: List[Dict[str, Any]], sim_time: float) -> LaneState:
        row = next((item for item in rows if str(item.get("segment") or item.get("laneId") or "") == "J9-J10"), rows[0] if rows else {})
        mean_speed = self._number(row.get("averageSpeedKph"))
        mean_speed = mean_speed / 3.6 if mean_speed is not None else self._number(row.get("meanSpeedMps"))
        if mean_speed is not None and mean_speed > 0.1:
            self.lane_speed_history.append(mean_speed)
        queue_count = self._number(row.get("queueCount")) or self._number(row.get("queueVehicleCount")) or 0.0
        return LaneState(
            sim_time_s=sim_time,
            lane_key="j9_approach",
            target_lane_id=str(row.get("laneId") or "J9-J10"),
            vehicle_count=int(self._number(row.get("vehicleCount")) or 0),
            halting_number=int(self._number(row.get("stoppedCount")) or queue_count),
            mean_speed_mps=mean_speed,
            moving_vehicle_speeds_mps=list(self.lane_speed_history),
            queue_vehicle_count=queue_count,
            queue_observation_range_m=150.0,
            queue_observation_complete=False,
            queue_source="sqlite_sumo_lane_stats",
            queue_confidence="low",
            data_quality=DataQuality(quality="observed", source="sqlite-perception"),
        )

    def _signal_state(self, rows: List[Dict[str, Any]], sim_time: float, executor: PlatformAlgorithmExecutor, ctrl_cfg: Any) -> Optional[SignalState]:
        row = next((item for item in rows if str(item.get("tlLogicId") or item.get("junctionId") or "") == ctrl_cfg.sumo_junction_id), None)
        if not row:
            return None
        phase = int(self._number(row.get("phaseIndex")) or 0)
        raw_state = str(row.get("rawState") or "")
        remaining = self._number(row.get("remainingS"))
        is_target = phase == 0 and self.static._green_for_target(raw_state)
        durations = tuple(ctrl_cfg.base_phase_durations_s)
        planned = durations[0] if durations else 65.0
        supply_state = str(executor.signal_supply_state or "NORMAL")
        available = float(ctrl_cfg.fixed_extension_s) if supply_state == "NORMAL" else 0.0
        return SignalState(
            sim_time_s=sim_time,
            signal_id=ctrl_cfg.sumo_junction_id,
            current_phase=phase,
            phase_name="phase_%s" % phase,
            phase_state=raw_state,
            remaining_phase_time_s=remaining,
            cycle_time_s=sum(durations) if durations else None,
            is_target_bus_phase=is_target,
            nominal_green_end_s=sim_time + remaining if is_target and remaining is not None else None,
            target_phase_planned_green_s=planned,
            target_phase_max_green_s=planned + float(ctrl_cfg.fixed_extension_s),
            countdown_active=bool(is_target and remaining is not None and remaining <= ctrl_cfg.green_countdown_no_request_s),
            same_cycle_priority_used=bool(executor.same_cycle_priority_used),
            offset_transition_active=supply_state == "COMPENSATION_CYCLE",
            feedback_extension_s=float(ctrl_cfg.fixed_extension_s) if supply_state == "PRIORITY_CYCLE" else None,
            signal_supply_state=supply_state,
            delta_green_requested_s=float(ctrl_cfg.fixed_extension_s),
            max_extension_available_s=available,
            next_phase_reducible_s=available,
            supply_source="platform_shared_sumo",
            data_quality=DataQuality(quality="observed", source="sqlite-perception"),
        )

    def build_context(self, snapshot: Dict[str, Any], executor: PlatformAlgorithmExecutor, ctrl_cfg: Any) -> ControlContext:
        sim_time = float(snapshot.get("simTimeS") or 0.0)
        lane = self._lane_state(list(snapshot.get("lanes") or []), sim_time)
        vehicle_rows = {
            str(item.get("vehicleId") or item.get("id") or ""): dict(item)
            for item in snapshot.get("vehicles") or []
            if str(item.get("vehicleId") or item.get("id") or "")
        }
        vehicles = {
            bus_id: self._vehicle_state(bus_id, vehicle_rows.get(bus_id), sim_time, lane)
            for bus_id in self.target_bus_ids
        }
        signal = self._signal_state(list(snapshot.get("signals") or []), sim_time, executor, ctrl_cfg)
        return ControlContext(
            sim_time_s=sim_time,
            vehicles=vehicles,
            lane_state=lane,
            signal_state=signal,
            target_bus_ids=self.target_bus_ids,
            station_state=StationState(sim_time, ctrl_cfg.field_stop_id, "J9_downstream_virtual_stop"),
            metadata={
                "input_mode": "platform_sqlite_stream",
                "perceptionRunId": snapshot.get("perceptionRunId"),
                "controlRunId": snapshot.get("controlRunId"),
            },
        )


class StationPriorityRuntimeSession:
    def __init__(
        self,
        runtime_manager: Any,
        scene_id: int,
        task_id: int,
        control_run_id: str,
        perception_run_id: str,
        parameter_values: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.scene_id = int(scene_id)
        self.task_id = int(task_id)
        self.control_run_id = str(control_run_id)
        self.perception_run_id = str(perception_run_id)
        self.projector = StationPriorityPerceptionProjector()
        self.ctrl_cfg = load_controller_config(ASSET_ROOT / "config" / "control_model_params.yaml")
        self._apply_parameter_values(parameter_values or {})
        self.pred_cfg = PredictionConfig(
            on_time_min_s=self.ctrl_cfg.on_time_min_s,
            on_time_max_s=self.ctrl_cfg.on_time_max_s,
            planned_headway_s=self.ctrl_cfg.target_headway_s,
            delta_green_fixed_s=self.ctrl_cfg.fixed_extension_s,
            green_countdown_s=self.ctrl_cfg.green_countdown_no_request_s,
            request_lead_time_s=self.ctrl_cfg.request_lead_min_s,
            signal_transition_model=self.ctrl_cfg.signal_transition_model,
            max_extension_available_s=self.ctrl_cfg.max_extension_s,
            next_phase_reducible_s=self.ctrl_cfg.downstream_phase_reducible_s,
        )
        sumo_home = Path(os.environ.get("SUMO_HOME", "/usr/share/sumo"))
        facade = PlatformTraCIFacade(runtime_manager, self.scene_id, self.control_run_id)
        delegate = TraCIExecutor(
            sumo_home / "tools",
            self.ctrl_cfg.sumo_stop_id,
            signal_supply_config={
                "fixed_extension_s": self.ctrl_cfg.fixed_extension_s,
                "countdown_no_request_s": self.ctrl_cfg.green_countdown_no_request_s,
                "request_lead_max_s": self.ctrl_cfg.request_lead_max_s,
                "intersection_id": self.ctrl_cfg.sumo_junction_id,
                "compensation_phase_ids": self.ctrl_cfg.compensation_phase_ids,
                "compensation_reduction_s": self.ctrl_cfg.compensation_reduction_s,
                "base_phase_durations_s": self.ctrl_cfg.base_phase_durations_s,
            },
        )
        delegate.traci = facade
        self.executor = PlatformAlgorithmExecutor(delegate, facade)
        self.logs = {kind: BufferedRuntimeLog() for kind in LOG_KINDS}
        self.loop = OnlineLoop(self.projector.target_bus_ids, self.ctrl_cfg, self.pred_cfg, self.executor, self.logs)
        self.latest_decisions: Dict[str, Dict[str, Any]] = {}
        self.commands: Dict[str, Dict[str, Any]] = {}
        self.executions: Dict[str, Dict[str, Any]] = {}
        self.active_pair_ids: set[str] = set()
        self.last_sim_time = -1.0

    def _apply_parameter_values(self, values: Dict[str, Any]) -> None:
        direct = {
            "onTimeMinS": "on_time_min_s",
            "onTimeMaxS": "on_time_max_s",
            "targetHeadwayS": "target_headway_s",
            "holdMinExecuteS": "hold_min_execute_s",
            "holdMaxExtraTotalS": "hold_max_extra_total_s",
            "greenExtensionSeconds": "fixed_extension_s",
            "greenCountdownNoRequestS": "green_countdown_no_request_s",
            "requestLeadMinS": "request_lead_min_s",
            "requestLeadMaxS": "request_lead_max_s",
        }
        speed = {
            "earlySpeedMinKph": "early_speed_min_mps",
            "earlySpeedMaxKph": "early_speed_max_mps",
            "lateSpeedMinKph": "late_speed_min_mps",
            "lateSpeedMaxKph": "late_speed_max_mps",
        }
        for key, attribute in direct.items():
            if key in values:
                setattr(self.ctrl_cfg, attribute, float(values[key]))
        for key, attribute in speed.items():
            if key in values:
                setattr(self.ctrl_cfg, attribute, float(values[key]) / 3.6)
        if "greenExtensionSeconds" in values:
            extension = float(values["greenExtensionSeconds"])
            self.ctrl_cfg.max_extension_s = extension
            self.ctrl_cfg.downstream_phase_reducible_s = extension
            recovery_total = sum(self.ctrl_cfg.compensation_reduction_s)
            if recovery_total > 0:
                self.ctrl_cfg.compensation_reduction_s = tuple(
                    extension * value / recovery_total
                    for value in self.ctrl_cfg.compensation_reduction_s
                )

    @staticmethod
    def _command_key(row: Dict[str, Any]) -> str:
        return "%s:%s:%s" % (
            row.get("source_decision_id") or row.get("command_id") or "",
            row.get("command_type") or "",
            row.get("bus_id") or "",
        )

    @staticmethod
    def _active_decisions(
        decisions: Dict[str, Dict[str, Any]],
        context: Optional[ControlContext],
    ) -> List[Dict[str, Any]]:
        if context is None:
            return []
        rows: List[Dict[str, Any]] = []
        for decision in decisions.values():
            rear_bus_id = str(decision.get("rear_bus_id") or "")
            vehicle = context.vehicles.get(rear_bus_id)
            if vehicle is None or not vehicle.is_loaded:
                continue
            if vehicle.upstream_stop_arrival_time_s is None:
                continue
            if vehicle.actual_downstream_arrival_s is not None:
                continue
            if str(vehicle.current_stage or "") == "arrived_j9_downstream_stop":
                continue
            rows.append(dict(decision))
        return rows

    def tick(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        sim_time = float(snapshot.get("simTimeS") or 0.0)
        if sim_time <= self.last_sim_time:
            return self.snapshot({})
        context = self.projector.build_context(snapshot, self.executor, self.ctrl_cfg)
        if context.signal_state is not None:
            self.executor.apply_signal_debt_if_possible(sim_time, context.signal_state)
        self.loop.process_control_context(context)
        for event in self.executor.drain_signal_supply_events():
            self.logs["signal_supply"].write(event)
        drained = {kind: log.drain() for kind, log in self.logs.items()}
        for row in drained["decision"]:
            self.latest_decisions[str(row.get("pair_id") or "")] = dict(row)
        for row in drained["command"]:
            if str(row.get("command_type") or "") != MONITOR_ONLY_COMMAND:
                self.commands[self._command_key(row)] = dict(row)
        for row in drained["execution"]:
            self.executions[self._command_key(row)] = dict(row)
        self.last_sim_time = sim_time
        return self.snapshot(drained, context)

    def snapshot(self, drained: Dict[str, List[Dict[str, Any]]], context: Optional[ControlContext] = None) -> Dict[str, Any]:
        command_rows = []
        for key, command in self.commands.items():
            command_rows.append({**command, **self.executions.get(key, {})})
        all_decisions = list(self.latest_decisions.values())
        if context is not None:
            active_decisions = self._active_decisions(self.latest_decisions, context)
            self.active_pair_ids = {str(row.get("pair_id") or "") for row in active_decisions}
        else:
            active_decisions = [
                dict(row)
                for pair_id, row in self.latest_decisions.items()
                if pair_id in self.active_pair_ids
            ]
        return {
            "simTimeS": self.last_sim_time,
            "signalSupplyState": str(self.executor.signal_supply_state or ""),
            "pendingRecoveryS": float(self.executor.pending_recovery_s or 0.0),
            "decisions": active_decisions,
            "allDecisions": all_decisions,
            "commands": command_rows,
            "pairRecords": [dict(value, pair_id=key) for key, value in self.loop.pair_records.items()],
            "logRows": drained,
            "signal": asdict(context.signal_state) if context and context.signal_state else {},
            "vehicles": [asdict(value) for value in context.vehicles.values()] if context else [],
        }


class StationPriorityRuntimeManager:
    def __init__(self, runtime_manager: Any) -> None:
        self.runtime_manager = runtime_manager
        self.lock = threading.RLock()
        self.sessions: Dict[str, StationPriorityRuntimeSession] = {}

    def start(
        self,
        scene_id: int,
        task_id: int,
        control_run_id: str,
        perception_run_id: str,
        parameter_values: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self.lock:
            self.sessions[control_run_id] = StationPriorityRuntimeSession(
                self.runtime_manager,
                scene_id,
                task_id,
                control_run_id,
                perception_run_id,
                parameter_values,
            )

    def tick(self, control_run_id: str, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        with self.lock:
            session = self.sessions.get(str(control_run_id))
            if session is None:
                raise RuntimeError("进出站保障实时算法会话不存在。")
            return session.tick(snapshot)

    def has(self, control_run_id: str) -> bool:
        with self.lock:
            return str(control_run_id or "") in self.sessions

    def target_bus_ids(self, control_run_id: str) -> List[str]:
        with self.lock:
            session = self.sessions.get(str(control_run_id or ""))
            return list(session.projector.target_bus_ids) if session else []

    def stop(self, control_run_id: str) -> None:
        with self.lock:
            self.sessions.pop(str(control_run_id or ""), None)

    def stop_scene(self, scene_id: int) -> None:
        with self.lock:
            for run_id in [key for key, value in self.sessions.items() if value.scene_id == int(scene_id)]:
                self.sessions.pop(run_id, None)
