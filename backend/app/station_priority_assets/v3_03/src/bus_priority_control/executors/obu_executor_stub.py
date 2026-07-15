from __future__ import annotations

from typing import Any

from bus_priority_control.command import HOLD_COMMAND, SPEED_GUIDANCE_COMMAND, CommandResult, ControlCommand


class OBUExecutorStub:
    def execute(self, command: ControlCommand, context: dict[str, Any]) -> dict[str, Any]:
        if command.command_type == HOLD_COMMAND:
            action = "obu_hold_instruction_stub"
            note = "future dispatch to onboard OBU or driver terminal for station holding"
        elif command.command_type == SPEED_GUIDANCE_COMMAND:
            action = "obu_speed_guidance_stub"
            note = "future dispatch to onboard OBU or driver terminal for target-speed guidance"
        else:
            action = "obu_unsupported_command_stub"
            note = "OBU executor handles vehicle commands only"
        return CommandResult("stub_not_sent", action, reject_reason="field_obu_protocol_not_connected", metadata={"future_dispatch_note": note, "source_decision_id": command.source_decision_id}).as_dict()

    def release_hold_if_needed(self, sim_time: float, vehicle: Any, vm: Any) -> dict[str, Any] | None:
        return None

    def release_speed_if_needed(self, sim_time: float, vehicle: Any, vm: Any) -> dict[str, Any] | None:
        return None

    def apply_signal_debt_if_possible(self, sim_time: float, signal: Any) -> dict[str, Any] | None:
        return None

