from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from bus_priority_control.command import HOLD_COMMAND, SIGNAL_PRIORITY_REQUEST, SPEED_GUIDANCE_COMMAND, CommandResult, ControlCommand


class TraCIExecutor:
    def __init__(self, sumo_tools: Path, sumo_stop_id: str, signal_memory: Any | None = None):
        if str(sumo_tools) not in sys.path:
            sys.path.append(str(sumo_tools))
        import traci  # type: ignore

        self.traci = traci
        self.sumo_stop_id = sumo_stop_id
        self.signal_memory = signal_memory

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
                self.traci.trafficlight.setPhaseDuration(command.target_intersection_id or "J9", current_remaining + extension)
                return CommandResult("assumed_accepted", "fixed_green_extension_request", executed_extension_s=extension, metadata={"source_decision_id": command.source_decision_id}).as_dict()
            return CommandResult("accepted", "monitor_only", metadata={"source_decision_id": command.source_decision_id}).as_dict()
        except Exception as exc:
            return CommandResult("rejected", "traci_execution_failed", reject_reason=str(exc), metadata={"source_decision_id": command.source_decision_id}).as_dict()

    def release_hold_if_needed(self, sim_time: float, vehicle: Any, vm: Any) -> dict[str, Any] | None:
        return None

    def release_speed_if_needed(self, sim_time: float, vehicle: Any, vm: Any) -> dict[str, Any] | None:
        return None

    def apply_signal_debt_if_possible(self, sim_time: float, signal: Any) -> dict[str, Any] | None:
        return None

