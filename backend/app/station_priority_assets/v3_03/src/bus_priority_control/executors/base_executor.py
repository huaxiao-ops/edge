from __future__ import annotations

from typing import Any, Protocol

from bus_priority_control.command import ControlCommand


class BaseExecutor(Protocol):
    def execute(self, command: ControlCommand, context: dict[str, Any]) -> dict[str, Any]:
        ...

    def release_hold_if_needed(self, sim_time: float, vehicle: Any, vm: Any) -> dict[str, Any] | None:
        ...

    def release_speed_if_needed(self, sim_time: float, vehicle: Any, vm: Any) -> dict[str, Any] | None:
        ...

    def apply_signal_debt_if_possible(self, sim_time: float, signal: Any) -> dict[str, Any] | None:
        ...

    def drain_signal_supply_events(self) -> list[dict[str, Any]]:
        ...

    def signal_supply_summary(self) -> dict[str, Any]:
        ...
