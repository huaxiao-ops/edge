from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class VehicleControlMemory:
    bus_id: str
    hold_total_s: float = 0.0
    hold_issued: bool = False
    hold_until_s: float | None = None
    speed_active: bool = False
    speed_target_mps: float | None = None
    speed_start_s: float | None = None
    speed_end_s: float | None = None
    signal_requested: bool = False
    frozen: bool = False


@dataclass
class PairControlMemory:
    pair_id: str
    last_status: str = ""
    status_since_s: float = 0.0
    flip_count: int = 0
    controlled: bool = False
    first_control_time_s: float | None = None
    first_control_action: str = ""
    expected_headway_after_control_s: float | None = None
    baseline_headway_at_decision_s: float | None = None
    final_evaluated: bool = False
    frozen: bool = False

    def update_status(self, sim_time_s: float, status: str) -> float:
        if not self.last_status:
            self.last_status = status
            self.status_since_s = sim_time_s
            return 1.0
        if status != self.last_status:
            self.flip_count += 1
            self.last_status = status
            self.status_since_s = sim_time_s
        return max(sim_time_s - self.status_since_s + 1.0, 1.0)


@dataclass
class SignalCycleMemory:
    requested_cycles: set[str] = field(default_factory=set)
    pending_debt_s: float = 0.0
    debt_source_cycle: str = ""
    applied_phase_keys: set[str] = field(default_factory=set)

    def cycle_key(self, signal: object) -> str:
        phase = getattr(signal, "current_phase", None)
        cycle_position = int((getattr(signal, "sim_time_s", 0.0) or 0.0) // max(getattr(signal, "cycle_time_s", 60.0) or 60.0, 1.0))
        return f"J9:{cycle_position}:phase_{phase}"

