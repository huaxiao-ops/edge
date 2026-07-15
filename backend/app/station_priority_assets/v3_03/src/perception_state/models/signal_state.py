from __future__ import annotations

from dataclasses import dataclass, field

from .data_quality import DataQuality


@dataclass
class SignalState:
    sim_time_s: float
    signal_id: str = "J9"
    current_phase: int | None = None
    phase_name: str = ""
    phase_state: str = ""
    remaining_phase_time_s: float | None = None
    cycle_time_s: float | None = None
    is_target_bus_phase: bool = False
    nominal_green_end_s: float | None = None
    target_phase_planned_green_s: float | None = None
    target_phase_max_green_s: float | None = None
    next_phase_planned_duration_s: float | None = None
    next_phase_min_duration_s: float | None = None
    countdown_active: bool = False
    same_cycle_priority_used: bool = False
    phase_locked: bool = False
    duty_control_active: bool = False
    offset_transition_active: bool = False
    feedback_extension_s: float | None = None
    time_to_next_priority_green_s: float | None = None
    signal_supply_state: str = "NORMAL"
    delta_green_requested_s: float | None = 8.0
    max_extension_available_s: float | None = None
    next_phase_reducible_s: float | None = None
    supply_source: str = "unknown"
    data_quality: DataQuality = field(default_factory=DataQuality)
