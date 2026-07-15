from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from bus_priority_control.command import HOLD_COMMAND, SIGNAL_PRIORITY_REQUEST, SPEED_GUIDANCE_COMMAND, CommandResult, ControlCommand


class TraCIExecutor:
    NORMAL = "NORMAL"
    PRIORITY_CYCLE = "PRIORITY_CYCLE"
    COMPENSATION_CYCLE = "COMPENSATION_CYCLE"

    def __init__(
        self,
        sumo_tools: Path,
        sumo_stop_id: str,
        signal_memory: Any | None = None,
        signal_supply_config: dict[str, Any] | None = None,
    ):
        if str(sumo_tools) not in sys.path:
            sys.path.append(str(sumo_tools))
        import traci  # type: ignore

        self.traci = traci
        self.sumo_stop_id = sumo_stop_id
        self.signal_memory = signal_memory
        supply = signal_supply_config or {}
        self.fixed_extension_s = float(supply.get("fixed_extension_s", 8.0))
        self.countdown_no_request_s = float(supply.get("countdown_no_request_s", 12.0))
        self.request_lead_max_s = float(supply.get("request_lead_max_s", 45.0))
        self.intersection_id = str(supply.get("intersection_id", "J9"))
        phases = tuple(int(v) for v in supply.get("compensation_phase_ids", (0, 3, 6)))
        reductions = tuple(float(v) for v in supply.get("compensation_reduction_s", (3.0, 3.0, 2.0)))
        if len(phases) != len(reductions) or abs(sum(reductions) - self.fixed_extension_s) > 1e-6:
            raise ValueError("Signal compensation reductions must match the fixed extension")
        self.compensation_reductions = dict(zip(phases, reductions))
        self.base_phase_durations = tuple(float(v) for v in supply.get("base_phase_durations_s", (65.0, 3.0, 2.0, 60.0, 3.0, 2.0, 23.0, 3.0, 2.0)))
        self.normal_cycle_s = sum(self.base_phase_durations)

        self.signal_supply_state = self.NORMAL
        self.last_phase: int | None = None
        self.cycle_sequence = 0
        self.same_cycle_priority_used = False
        self.pending_recovery_s = 0.0
        self.priority_nominal_green_end_s: float | None = None
        self.compensated_phases: set[int] = set()
        self._signal_events: list[dict[str, Any]] = []
        self.request_count = 0
        self.accepted_request_count = 0
        self.compensation_cycle_count = 0
        self.actual_extension_total_s = 0.0
        self.restored_cycle_count = 0

    def _emit(self, sim_time: float, event_type: str, signal: Any | None = None, **values: Any) -> dict[str, Any]:
        event = {
            "sim_time_s": sim_time,
            "cycle_sequence": self.cycle_sequence,
            "current_phase": getattr(signal, "current_phase", values.pop("current_phase", "")),
            "signal_supply_state": self.signal_supply_state,
            "event_type": event_type,
            "requested_extension_s": values.pop("requested_extension_s", ""),
            "executed_extension_s": values.pop("executed_extension_s", ""),
            "pending_recovery_s": self.pending_recovery_s,
            "phase_reduction_s": values.pop("phase_reduction_s", ""),
            "base_phase_duration_s": values.pop("base_phase_duration_s", ""),
            "applied_phase_duration_s": values.pop("applied_phase_duration_s", ""),
            "cycle_length_s": values.pop("cycle_length_s", ""),
            "feedback_status": values.pop("feedback_status", ""),
            "reason": values.pop("reason", ""),
        }
        event.update(values)
        self._signal_events.append(event)
        return event

    def _reject_signal_request(self, command: ControlCommand, signal: Any | None, reason: str) -> dict[str, Any]:
        self._emit(
            float(command.start_time_s),
            "PRIORITY_REQUEST_REJECTED",
            signal,
            requested_extension_s=command.requested_extension_s or self.fixed_extension_s,
            feedback_status="rejected",
            reason=reason,
        )
        return CommandResult(
            "rejected",
            "fixed_green_extension_request_rejected",
            reject_reason=reason,
            protocol_feedback_status="rejected_by_sumo_signal_supply_emulator",
            metadata={"source_decision_id": command.source_decision_id},
        ).as_dict()

    def execute(self, command: ControlCommand, context: dict[str, Any]) -> dict[str, Any]:
        try:
            if command.command_type == HOLD_COMMAND:
                duration = float(command.duration_s or 0.0)
                self.traci.vehicle.setBusStop(command.vehicle_id, self.sumo_stop_id, duration=duration)
                return CommandResult("accepted", "hold", executed_value=duration, metadata={"source_decision_id": command.source_decision_id}).as_dict()
            if command.command_type == SPEED_GUIDANCE_COMMAND:
                speed = float(command.target_speed_mps or 0.0)
                duration = max(float(command.duration_s or 20.0), 1.0)
                self.traci.vehicle.slowDown(command.vehicle_id, speed, duration)
                return CommandResult("accepted", "speed_guidance", executed_speed_mps=speed, metadata={"source_decision_id": command.source_decision_id}).as_dict()
            if command.command_type == SIGNAL_PRIORITY_REQUEST:
                extension = float(command.requested_extension_s or 8.0)
                current_remaining = float(context.get("signal_remaining_phase_time_s") or 0.0)
                signal = context.get("signal_state")
                self.request_count += 1
                if signal is None:
                    return self._reject_signal_request(command, signal, "signal_state_missing")
                if abs(extension - self.fixed_extension_s) > 1e-6:
                    return self._reject_signal_request(command, signal, "fixed_extension_mismatch")
                if int(getattr(signal, "current_phase", -1)) != 0 or not bool(getattr(signal, "is_target_bus_phase", False)):
                    return self._reject_signal_request(command, signal, "not_A_priority_green")
                if current_remaining <= self.countdown_no_request_s:
                    return self._reject_signal_request(command, signal, "green_countdown_no_request")
                if current_remaining > self.request_lead_max_s:
                    return self._reject_signal_request(command, signal, "request_too_early")
                if self.signal_supply_state != self.NORMAL:
                    return self._reject_signal_request(command, signal, "signal_supply_not_normal")
                if self.same_cycle_priority_used:
                    return self._reject_signal_request(command, signal, "same_cycle_priority_already_used")
                if float(getattr(signal, "max_extension_available_s", self.fixed_extension_s) or 0.0) < self.fixed_extension_s:
                    return self._reject_signal_request(command, signal, "max_green_extension_insufficient")
                if float(getattr(signal, "next_phase_reducible_s", self.fixed_extension_s) or 0.0) < self.fixed_extension_s:
                    return self._reject_signal_request(command, signal, "next_cycle_recovery_capacity_insufficient")

                intersection_id = command.target_intersection_id or self.intersection_id
                self.traci.trafficlight.setPhaseDuration(intersection_id, current_remaining + extension)
                self.signal_supply_state = self.PRIORITY_CYCLE
                self.same_cycle_priority_used = True
                self.pending_recovery_s = extension
                self.priority_nominal_green_end_s = float(command.start_time_s) + current_remaining
                self.accepted_request_count += 1
                self.actual_extension_total_s += extension
                self._emit(
                    float(command.start_time_s),
                    "PRIORITY_REQUEST_ACCEPTED_AND_A_EXTENDED",
                    signal,
                    requested_extension_s=extension,
                    executed_extension_s=extension,
                    cycle_length_s=self.normal_cycle_s + extension,
                    feedback_status="accepted",
                    reason="fixed_A_green_extension_executed",
                )
                return CommandResult(
                    "accepted",
                    "fixed_green_extension_request",
                    executed_extension_s=extension,
                    protocol_feedback_status="accepted_by_sumo_signal_supply_emulator",
                    metadata={"source_decision_id": command.source_decision_id},
                ).as_dict()
            return CommandResult("accepted", "monitor_only", metadata={"source_decision_id": command.source_decision_id}).as_dict()
        except Exception as exc:
            return CommandResult("rejected", "traci_execution_failed", reject_reason=str(exc), metadata={"source_decision_id": command.source_decision_id}).as_dict()

    def release_hold_if_needed(self, sim_time: float, vehicle: Any, vm: Any) -> dict[str, Any] | None:
        return None

    def release_speed_if_needed(self, sim_time: float, vehicle: Any, vm: Any) -> dict[str, Any] | None:
        return None

    def apply_signal_debt_if_possible(self, sim_time: float, signal: Any) -> dict[str, Any] | None:
        if signal is None or getattr(signal, "current_phase", None) is None:
            return None
        phase = int(signal.current_phase)
        cycle_started = self.last_phase == 8 and phase == 0
        latest_event: dict[str, Any] | None = None

        if cycle_started:
            self.cycle_sequence += 1
            self.same_cycle_priority_used = False
            if self.signal_supply_state == self.PRIORITY_CYCLE:
                self.signal_supply_state = self.COMPENSATION_CYCLE
                self.compensated_phases.clear()
                self.compensation_cycle_count += 1
                latest_event = self._emit(
                    sim_time,
                    "COMPENSATION_CYCLE_STARTED",
                    signal,
                    cycle_length_s=self.normal_cycle_s - self.pending_recovery_s,
                    feedback_status="active",
                    reason="recover_extension_by_A_B_C_green_3_3_2",
                )
            elif self.signal_supply_state == self.COMPENSATION_CYCLE:
                self.signal_supply_state = self.NORMAL
                self.pending_recovery_s = 0.0
                self.priority_nominal_green_end_s = None
                self.compensated_phases.clear()
                self.restored_cycle_count += 1
                latest_event = self._emit(
                    sim_time,
                    "NORMAL_CYCLE_RESTORED",
                    signal,
                    cycle_length_s=self.normal_cycle_s,
                    feedback_status="restored",
                    reason="recovery_debt_cleared_priority_reenabled",
                )

        if self.signal_supply_state == self.COMPENSATION_CYCLE and phase in self.compensation_reductions and phase not in self.compensated_phases:
            reduction = self.compensation_reductions[phase]
            remaining = max(float(getattr(signal, "remaining_phase_time_s", 0.0) or 0.0), 0.0)
            applied_remaining = max(remaining - reduction, 0.0)
            self.traci.trafficlight.setPhaseDuration(getattr(signal, "signal_id", self.intersection_id), applied_remaining)
            signal.remaining_phase_time_s = applied_remaining
            signal.nominal_green_end_s = sim_time + applied_remaining if phase == 0 else signal.nominal_green_end_s
            self.compensated_phases.add(phase)
            latest_event = self._emit(
                sim_time,
                "COMPENSATION_PHASE_APPLIED",
                signal,
                phase_reduction_s=reduction,
                base_phase_duration_s=self.base_phase_durations[phase] if phase < len(self.base_phase_durations) else "",
                applied_phase_duration_s=(self.base_phase_durations[phase] - reduction) if phase < len(self.base_phase_durations) else applied_remaining,
                cycle_length_s=self.normal_cycle_s - self.fixed_extension_s,
                feedback_status="applied",
                reason=f"phase_{phase}_green_reduced",
            )

        signal.same_cycle_priority_used = self.signal_supply_state == self.PRIORITY_CYCLE
        signal.offset_transition_active = self.signal_supply_state == self.COMPENSATION_CYCLE
        signal.feedback_extension_s = self.fixed_extension_s if self.signal_supply_state == self.PRIORITY_CYCLE else None
        signal.next_phase_reducible_s = self.fixed_extension_s if self.signal_supply_state == self.NORMAL else 0.0
        signal.signal_supply_state = self.signal_supply_state
        if self.signal_supply_state == self.PRIORITY_CYCLE:
            signal.cycle_time_s = self.normal_cycle_s + self.fixed_extension_s
            if phase == 0 and self.priority_nominal_green_end_s is not None:
                signal.nominal_green_end_s = self.priority_nominal_green_end_s
        elif self.signal_supply_state == self.COMPENSATION_CYCLE:
            signal.cycle_time_s = self.normal_cycle_s - self.fixed_extension_s
            if phase != 0:
                signal.time_to_next_priority_green_s = self._time_to_next_A_green(phase, signal.remaining_phase_time_s, compensate=True)
        else:
            signal.cycle_time_s = self.normal_cycle_s

        self.last_phase = phase
        return latest_event

    def _time_to_next_A_green(self, phase: int, remaining: float | None, compensate: bool) -> float | None:
        if phase == 0:
            return 0.0
        if not 0 <= phase < len(self.base_phase_durations):
            return None
        total = max(float(remaining or 0.0), 0.0)
        for upcoming in range(phase + 1, len(self.base_phase_durations)):
            duration = self.base_phase_durations[upcoming]
            if compensate:
                duration -= self.compensation_reductions.get(upcoming, 0.0)
            total += max(duration, 0.0)
        return total

    def drain_signal_supply_events(self) -> list[dict[str, Any]]:
        events = list(self._signal_events)
        self._signal_events.clear()
        return events

    def signal_supply_summary(self) -> dict[str, Any]:
        return {
            "signal_priority_request_count": self.request_count,
            "signal_priority_accepted_count": self.accepted_request_count,
            "signal_compensation_cycle_count": self.compensation_cycle_count,
            "signal_actual_extension_total_s": self.actual_extension_total_s,
            "signal_normal_cycle_restored_count": self.restored_cycle_count,
            "signal_supply_final_state": self.signal_supply_state,
            "signal_recovery_debt_final_s": self.pending_recovery_s,
        }
