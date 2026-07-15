from __future__ import annotations

from typing import Any

from bus_priority_control.command import SIGNAL_PRIORITY_REQUEST, CommandResult, ControlCommand


class SignalDeviceExecutorStub:
    def execute(self, command: ControlCommand, context: dict[str, Any]) -> dict[str, Any]:
        if command.command_type != SIGNAL_PRIORITY_REQUEST:
            return CommandResult("rejected", "signal_device_unsupported_command_stub", reject_reason="signal_device_executor_accepts_signal_priority_only", metadata={"source_decision_id": command.source_decision_id}).as_dict()
        return CommandResult(
            execution_status="stub_not_sent",
            actual_action="field_fixed_green_extension_request_stub",
            executed_extension_s=command.requested_extension_s or "",
            protocol_feedback_status="pending_real_device_feedback",
            reject_reason="field_signal_protocol_not_connected",
            metadata={"future_dispatch_note": "future signal controller must return accepted/rejected feedback", "source_decision_id": command.source_decision_id},
        ).as_dict()

    def release_hold_if_needed(self, sim_time: float, vehicle: Any, vm: Any) -> dict[str, Any] | None:
        return None

    def release_speed_if_needed(self, sim_time: float, vehicle: Any, vm: Any) -> dict[str, Any] | None:
        return None

    def apply_signal_debt_if_possible(self, sim_time: float, signal: Any) -> dict[str, Any] | None:
        return None

