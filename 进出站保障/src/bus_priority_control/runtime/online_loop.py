from __future__ import annotations

from dataclasses import asdict
from typing import Any

from perception_state.logs import perception_snapshot_to_rows

from bus_priority_control.command import HOLD_COMMAND, MONITOR_ONLY_COMMAND, SIGNAL_PRIORITY_REQUEST, SPEED_GUIDANCE_COMMAND, ControlCommand
from bus_priority_control.command.command_table_mapper import command_to_table_row
from bus_priority_control.control_decision.controller_memory import PairControlMemory, SignalCycleMemory, VehicleControlMemory
from bus_priority_control.control_decision.decision_policy import select_decision
from bus_priority_control.control_decision.early_speed_candidate import calc_early_speed_candidate
from bus_priority_control.control_decision.hold_candidate import calc_hold_candidate
from bus_priority_control.control_decision.late_signal_speed_candidate import calc_late_signal_speed_candidate
from bus_priority_control.control_decision.late_speed_only_candidate import calc_late_speed_only_candidate
from bus_priority_control.control_decision.signal_only_candidate import calc_late_signal_only_candidate
from bus_priority_control.eta_prediction import PredictionConfig, predict_vehicle
from bus_priority_control.eta_prediction.eta_diagnostics import prediction_to_log_row
from bus_priority_control.headway_judgement import classify_pair
from bus_priority_control.input_context import ControlContext, ControllerConfig
from bus_priority_control.signal_window import predict_signal_scenario
from bus_priority_control.signal_window.signal_window_diagnostics import signal_result_to_log_row


def decision_to_commands(sim_time: float, pair, decision, cfg: ControllerConfig) -> list[ControlCommand]:
    if not decision.issue_command or not decision.candidate:
        return [ControlCommand(pair.rear_bus_id, pair.pair_id, MONITOR_ONLY_COMMAND, sim_time, reason=decision.reason, source_decision_id=f"{sim_time}:{pair.pair_id}:monitor")]
    did = f"{sim_time}:{pair.pair_id}:{decision.action_type}"
    if decision.action_type == "hold":
        return [ControlCommand(pair.rear_bus_id, pair.pair_id, HOLD_COMMAND, sim_time, duration_s=decision.control_value, reason=decision.reason, expected_effect=f"expected_headway_after_s={decision.expected_headway_after_s}", source_decision_id=did)]
    if decision.action_type in {"early_low_speed_guidance", "late_speed_guidance_only"}:
        return [ControlCommand(pair.rear_bus_id, pair.pair_id, SPEED_GUIDANCE_COMMAND, sim_time, duration_s=cfg.speed_min_execute_duration_s, target_speed_mps=decision.speed_mps, reason=decision.reason, expected_effect=f"expected_headway_after_s={decision.expected_headway_after_s}", source_decision_id=did)]
    if decision.action_type == "signal_request_only":
        return [ControlCommand(pair.rear_bus_id, pair.pair_id, SIGNAL_PRIORITY_REQUEST, sim_time, target_intersection_id=cfg.field_intersection_id, target_phase_id=cfg.field_phase_id, requested_extension_s=cfg.fixed_extension_s, reason=decision.reason, expected_effect=f"expected_headway_after_s={decision.expected_headway_after_s}", source_decision_id=did)]
    if decision.action_type == "signal_request_plus_speed_guidance":
        return [
            ControlCommand(pair.rear_bus_id, pair.pair_id, SIGNAL_PRIORITY_REQUEST, sim_time, target_intersection_id=cfg.field_intersection_id, target_phase_id=cfg.field_phase_id, requested_extension_s=cfg.fixed_extension_s, reason=decision.reason, expected_effect=f"expected_headway_after_s={decision.expected_headway_after_s}", source_decision_id=did),
            ControlCommand(pair.rear_bus_id, pair.pair_id, SPEED_GUIDANCE_COMMAND, sim_time, duration_s=cfg.speed_min_execute_duration_s, target_speed_mps=decision.speed_mps, reason=decision.reason, expected_effect=f"expected_headway_after_s={decision.expected_headway_after_s}", source_decision_id=did),
        ]
    return [ControlCommand(pair.rear_bus_id, pair.pair_id, MONITOR_ONLY_COMMAND, sim_time, reason=decision.reason, source_decision_id=did)]


class OnlineLoop:
    def __init__(self, target_bus_ids: list[str], ctrl_cfg: ControllerConfig, pred_cfg: PredictionConfig, executor: Any, logs: dict[str, Any]):
        self.target_bus_ids = target_bus_ids
        self.ctrl_cfg = ctrl_cfg
        self.pred_cfg = pred_cfg
        self.executor = executor
        self.logs = logs
        self.vehicle_memory = {bus_id: VehicleControlMemory(bus_id) for bus_id in target_bus_ids}
        self.pair_memory = {f"pair_{i:02d}": PairControlMemory(f"pair_{i:02d}") for i in range(1, max(len(target_bus_ids), 1))}
        self.signal_memory = SignalCycleMemory()
        self.pair_records: dict[str, dict] = {}
        self.control_command_row_count = 0
        self.command_count = 0
        self.non_monitor_count = 0
        self.last_predictions: dict[str, Any] = {}

    def process_control_context(self, control_context: ControlContext) -> None:
        sim_time = float(control_context.sim_time_s)
        vehicles = control_context.vehicles
        lane = control_context.lane_state
        signal = control_context.signal_state
        snapshot = {"sim_time_s": sim_time, "vehicles": vehicles, "lanes": {"j9_approach": lane} if lane else {}, "signal": signal}
        self.logs["perception"].writerows(perception_snapshot_to_rows(snapshot))
        predictions = {bus_id: predict_vehicle(vehicles[bus_id], lane, signal, self.pred_cfg) for bus_id in self.target_bus_ids if bus_id in vehicles}
        self.last_predictions = predictions
        for pred in predictions.values():
            self.logs["eta"].write(prediction_to_log_row(pred))
        for i in range(len(self.target_bus_ids) - 1):
            front_id = self.target_bus_ids[i]
            rear_id = self.target_bus_ids[i + 1]
            if front_id not in vehicles or rear_id not in vehicles or front_id not in predictions or rear_id not in predictions:
                continue
            pair_id = f"pair_{i+1:02d}"
            pair = classify_pair(sim_time, pair_id, vehicles[front_id], vehicles[rear_id], predictions[front_id], predictions[rear_id], self.pred_cfg)
            pm = self.pair_memory[pair_id]
            stable_s = pm.update_status(sim_time, pair.predicted_status)
            pair.classification_stable_duration_s = stable_s
            pair.classification_flip_count = pm.flip_count
            self.logs["headway"].write(asdict(pair))
            sig_result = predict_signal_scenario(pair, predictions[rear_id], signal, self.pred_cfg) if signal else None
            if sig_result:
                self.logs["signal"].write(signal_result_to_log_row(sig_result))
            vm = self.vehicle_memory[rear_id]
            candidates = {
                "hold": calc_hold_candidate(pair, vehicles[rear_id], vm, self.ctrl_cfg),
                "early_low_speed_guidance": calc_early_speed_candidate(pair, vehicles[rear_id], predictions[rear_id], self.ctrl_cfg),
                "signal_request_plus_speed_guidance": calc_late_signal_speed_candidate(pair, vehicles[rear_id], predictions[rear_id], signal, self.ctrl_cfg, self.signal_memory, stable_s),
                "signal_request_only": calc_late_signal_only_candidate(pair, predictions[rear_id], signal, self.ctrl_cfg, self.signal_memory, stable_s),
                "late_speed_guidance_only": calc_late_speed_only_candidate(pair, vehicles[rear_id], predictions[rear_id], signal, self.ctrl_cfg),
            }
            for cand in candidates.values():
                row = asdict(cand)
                row.update(sim_time_s=sim_time, pair_id=pair_id, front_bus_id=front_id, rear_bus_id=rear_id, rear_stage=vehicles[rear_id].current_stage, predicted_status=pair.predicted_status, predicted_headway_s=pair.predicted_headway_s, candidate_action=cand.action_type, candidate_feasible=cand.feasible)
                self.logs["candidate"].write(row)
            decision = select_decision(pair.predicted_status, candidates, memory_locked=pm.controlled)
            self.logs["decision"].write({
                "sim_time_s": sim_time,
                "pair_id": pair_id,
                "front_bus_id": front_id,
                "rear_bus_id": rear_id,
                "predicted_status": pair.predicted_status,
                "predicted_headway_s": pair.predicted_headway_s,
                "stable_duration_s": stable_s,
                "flip_count": pm.flip_count,
                "chosen_action": decision.action_type,
                "issue_command": decision.issue_command,
                "control_value": decision.control_value,
                "speed_mps": decision.speed_mps,
                "expected_headway_after_s": decision.expected_headway_after_s,
                "objective_value": decision.objective_value,
                "decision_reason": decision.reason,
                "memory_locked": pm.controlled,
            })
            commands = decision_to_commands(sim_time, pair, decision, self.ctrl_cfg)
            for command in commands:
                command_row = command_to_table_row(command)
                self.logs["command"].write(command_row)
                self.control_command_row_count += 1
                if command.command_type != MONITOR_ONLY_COMMAND:
                    context = {"signal_remaining_phase_time_s": getattr(signal, "remaining_phase_time_s", None)}
                    result = self.executor.execute(command, context)
                    result.update(sim_time_s=sim_time, bus_id=command.vehicle_id, pair_id=pair_id, command_type=command.command_type, source_decision_id=command.source_decision_id)
                    self.logs["execution"].write(result)
                    feedback_row = {
                        "feedback_id": f"fb_{command.source_decision_id}:{command.command_type}",
                        "command_id": command_row["command_id"],
                        "timestamp": sim_time,
                        "executor_type": type(self.executor).__name__,
                        "accepted_flag": result.get("execution_status") in {"accepted", "assumed_accepted", "dry_run"},
                        "rejected_reason": result.get("reject_reason", ""),
                        "actual_start_time_s": sim_time,
                        "actual_duration_s": command.duration_s or "",
                        "actual_speed_mps": result.get("executed_speed_mps", ""),
                        "executed_extension_s": result.get("executed_extension_s", ""),
                        "feedback_status": result.get("execution_status", ""),
                    }
                    self.logs["feedback"].write(feedback_row)
                    self.command_count += 1
                    self.non_monitor_count += 1
                    pm.controlled = True
                    pm.first_control_time_s = pm.first_control_time_s or sim_time
                    pm.first_control_action = pm.first_control_action or decision.action_type
                    pm.expected_headway_after_control_s = decision.expected_headway_after_s
                    pm.baseline_headway_at_decision_s = pair.predicted_headway_s
                    if command.command_type == SIGNAL_PRIORITY_REQUEST and signal is not None:
                        self.signal_memory.requested_cycles.add(self.signal_memory.cycle_key(signal))
            self.pair_records.setdefault(pair_id, {"front_bus_id": front_id, "rear_bus_id": rear_id})
            rec = self.pair_records[pair_id]
            rec.update(
                first_control_time_s=pm.first_control_time_s,
                first_control_action=pm.first_control_action or "monitor_only",
                baseline_headway_at_decision_s=pm.baseline_headway_at_decision_s,
                expected_headway_after_control_s=pm.expected_headway_after_control_s,
            )
            front_actual = vehicles[front_id].actual_downstream_arrival_s
            rear_actual = vehicles[rear_id].actual_downstream_arrival_s
            if front_actual is not None and rear_actual is not None:
                rec["actual_headway_after_control_s"] = rear_actual - front_actual
