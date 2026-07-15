from __future__ import annotations

from pathlib import Path

from bus_priority_control.command import CommandResult, ControlCommand

from .obu_executor_stub import OBUExecutorStub
from .signal_device_executor_stub import SignalDeviceExecutorStub
from .traci_executor import TraCIExecutor


class DryRunExecutor:
    def execute(self, command: ControlCommand, context: dict) -> dict:
        return CommandResult("dry_run", f"dry_run_{command.command_type}", executed_value=command.duration_s or command.requested_extension_s or "", executed_speed_mps=command.target_speed_mps or "", metadata={"source_decision_id": command.source_decision_id}).as_dict()

    def release_hold_if_needed(self, sim_time: float, vehicle: object, vm: object) -> dict | None:
        return None

    def release_speed_if_needed(self, sim_time: float, vehicle: object, vm: object) -> dict | None:
        return None

    def apply_signal_debt_if_possible(self, sim_time: float, signal: object) -> dict | None:
        return None

    def drain_signal_supply_events(self) -> list[dict]:
        return []

    def signal_supply_summary(self) -> dict:
        return {}


def create_executor(
    mode: str,
    sumo_tools: Path | None = None,
    sumo_stop_id: str = "v3_bs_8_5_j9_upstream_virtual",
    signal_memory: object | None = None,
    signal_supply_config: dict | None = None,
):
    if mode == "traci":
        return TraCIExecutor(
            sumo_tools or Path(r"C:\lyb\sumo\tools"),
            sumo_stop_id=sumo_stop_id,
            signal_memory=signal_memory,
            signal_supply_config=signal_supply_config,
        )
    if mode == "obu_stub":
        return OBUExecutorStub()
    if mode == "signal_stub":
        return SignalDeviceExecutorStub()
    return DryRunExecutor()
