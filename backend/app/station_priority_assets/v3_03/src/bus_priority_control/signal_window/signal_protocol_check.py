from __future__ import annotations

from typing import Any

from perception_state.models import SignalState


def protocol_check(signal: SignalState, stable_s: float, cfg: Any, cycle_used: bool) -> tuple[bool, list[str], dict[str, Any]]:
    reasons: list[str] = []
    remaining = signal.remaining_phase_time_s
    if getattr(cfg, "phase_match_required", True) and not signal.is_target_bus_phase:
        reasons.append("phase_not_matched")
    if remaining is None:
        reasons.append("remaining_time_missing")
    else:
        if remaining < cfg.request_lead_min_s:
            reasons.append("request_too_late")
        if remaining > cfg.request_lead_max_s:
            reasons.append("request_too_early")
        if remaining <= cfg.green_countdown_no_request_s:
            reasons.append("countdown_no_request")
    if stable_s < cfg.stable_required_s:
        reasons.append("status_not_stable_enough")
    if cycle_used or signal.same_cycle_priority_used:
        reasons.append("same_cycle_priority_already_used")
    if signal.phase_locked:
        reasons.append("phase_locked")
    if signal.duty_control_active:
        reasons.append("duty_control_active")
    if signal.offset_transition_active:
        reasons.append("offset_transition_active")
    if getattr(signal, "signal_supply_state", "NORMAL") != "NORMAL":
        reasons.append("signal_supply_not_normal")
    if (signal.max_extension_available_s if signal.max_extension_available_s is not None else cfg.max_extension_s) < cfg.fixed_extension_s:
        reasons.append("max_green_extension_insufficient")
    if (signal.next_phase_reducible_s if signal.next_phase_reducible_s is not None else cfg.downstream_phase_reducible_s) < cfg.fixed_extension_s:
        reasons.append("downstream_phase_reducible_insufficient")
    return not reasons, reasons, {"remaining_phase_time_s": remaining}
