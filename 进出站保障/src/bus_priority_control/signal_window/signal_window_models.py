from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SignalScenarioResult:
    sim_time_s: float
    pair_id: str
    bus_id: str
    nominal_green_end_s: float | None
    eta_clearance_no_extension_s: float | None
    can_clear_without_extension: bool
    delta_green_requested_s: float
    delta_green_fixed_s: float
    max_extension_available_s: float | None
    next_phase_reducible_s: float | None
    predicted_executable_extension_s: float
    extended_green_end_s: float | None
    eta_clearance_with_extension_s: float | None
    can_clear_with_extension: bool
    clearance_margin_s: float | None = None
    clearance_margin_category: str = "not_available"
    request_deadline_s: float | None = None
    countdown_active: bool = False
    theoretical_request: bool = False
    request_reason: str = ""
    signal_transition_model: str = ""
    supply_source: str = "unknown"
    action_type: str = "monitor_only"
    control_action_issued: bool = False
    actual_action: str = "monitor_only"

