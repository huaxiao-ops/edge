from __future__ import annotations

from perception_state.models import SignalState

from bus_priority_control.eta_prediction import PredictionConfig, PredictionResult
from bus_priority_control.headway_judgement import HeadwayResult

from .signal_window_models import SignalScenarioResult


SUPPORTED_MODELS = {
    "same_cycle_next_phase_reduction",
    "cycle_length_increase",
    "next_cycle_offset_recovery",
    "feedback_only",
}


def executable_extension(signal: SignalState, cfg: PredictionConfig) -> tuple[float, str]:
    if cfg.signal_transition_model not in SUPPORTED_MODELS:
        return 0.0, "unsupported_transition_model"
    if cfg.signal_transition_model == "feedback_only":
        return max(signal.feedback_extension_s or 0.0, 0.0), "feedback_only"
    if signal.feedback_extension_s is not None:
        return max(signal.feedback_extension_s, 0.0), "signal_feedback_override"
    requested = signal.delta_green_requested_s if signal.delta_green_requested_s is not None else cfg.delta_green_fixed_s
    max_available = signal.max_extension_available_s if signal.max_extension_available_s is not None else cfg.max_extension_available_s
    next_reducible = signal.next_phase_reducible_s if signal.next_phase_reducible_s is not None else cfg.next_phase_reducible_s
    if cfg.signal_transition_model == "next_cycle_offset_recovery":
        delta = min(requested, max(max_available, 0.0), max(next_reducible, 0.0))
        if delta < requested:
            return delta, "next_cycle_recovery_capacity_insufficient"
        return delta, "next_cycle_offset_recovery"
    if cfg.signal_transition_model != "same_cycle_next_phase_reduction":
        return min(requested, max_available), cfg.signal_transition_model
    planned = signal.target_phase_planned_green_s
    max_green = signal.target_phase_max_green_s
    next_dur = signal.next_phase_planned_duration_s
    next_min = signal.next_phase_min_duration_s
    if planned is not None and max_green is not None:
        max_available = min(max_available, max(max_green - planned, 0.0))
    if next_dur is not None and next_min is not None:
        next_reducible = min(next_reducible, max(next_dur - next_min, 0.0))
    if max_available is None or next_reducible is None:
        return 0.0, "supply_parameters_missing"
    delta = min(requested, max(max_available, 0.0), max(next_reducible, 0.0))
    if delta < requested:
        return delta, "partial_supply_limited_by_configured_constraints"
    return delta, "same_cycle_next_phase_reduction"


def predict_signal_scenario(
    pair: HeadwayResult,
    rear_prediction: PredictionResult,
    signal: SignalState,
    cfg: PredictionConfig,
) -> SignalScenarioResult:
    nominal_end = signal.nominal_green_end_s
    eta_clearance = rear_prediction.eta_clearance_s
    clearance_margin = (nominal_end - eta_clearance) if (nominal_end is not None and eta_clearance is not None) else None
    can_clear_without = bool(nominal_end is not None and eta_clearance is not None and eta_clearance <= nominal_end)
    delta_exec, delta_reason = executable_extension(signal, cfg)
    extended_end = nominal_end + delta_exec if nominal_end is not None else None
    can_clear_with = bool(extended_end is not None and eta_clearance is not None and eta_clearance <= extended_end)
    deadline = nominal_end - cfg.request_lead_time_s if nominal_end is not None else None
    delta_requested = signal.delta_green_requested_s if signal.delta_green_requested_s is not None else cfg.delta_green_fixed_s

    if clearance_margin is None:
        category = "not_available"
    elif clearance_margin >= 0:
        category = "already_clear"
    elif delta_exec > 0 and clearance_margin >= -delta_exec:
        category = "extension_can_clear"
    else:
        category = "extension_cannot_clear"

    reasons: list[str] = []
    if nominal_end is None or eta_clearance is None:
        reasons.append("signal_missing_or_eta_unavailable")
    if pair.predicted_status != "predicted_late":
        reasons.append("pair_not_late")
    if can_clear_without:
        reasons.append("can_clear_without_extension")
    if not can_clear_with:
        reasons.append("supply_side_insufficient" if delta_exec > 0 else delta_reason)
    if deadline is None or signal.sim_time_s > deadline:
        reasons.append("past_request_deadline")
    if signal.countdown_active:
        reasons.append("green_countdown_active")
    if not signal.is_target_bus_phase:
        reasons.append("not_target_priority_phase")
    if signal.same_cycle_priority_used:
        reasons.append("same_cycle_priority_already_used")
    if signal.phase_locked:
        reasons.append("phase_locked")
    if signal.duty_control_active:
        reasons.append("duty_control_active")
    if signal.offset_transition_active:
        reasons.append("offset_transition_active")
    if delta_exec <= 0:
        reasons.append(delta_reason)

    theoretical_request = not reasons
    return SignalScenarioResult(
        sim_time_s=signal.sim_time_s,
        pair_id=pair.pair_id,
        bus_id=pair.rear_bus_id,
        nominal_green_end_s=nominal_end,
        eta_clearance_no_extension_s=eta_clearance,
        can_clear_without_extension=can_clear_without,
        delta_green_requested_s=delta_requested,
        delta_green_fixed_s=cfg.delta_green_fixed_s,
        max_extension_available_s=signal.max_extension_available_s if signal.max_extension_available_s is not None else cfg.max_extension_available_s,
        next_phase_reducible_s=signal.next_phase_reducible_s if signal.next_phase_reducible_s is not None else cfg.next_phase_reducible_s,
        predicted_executable_extension_s=delta_exec,
        extended_green_end_s=extended_end,
        eta_clearance_with_extension_s=eta_clearance,
        can_clear_with_extension=can_clear_with,
        clearance_margin_s=clearance_margin,
        clearance_margin_category=category,
        request_deadline_s=deadline,
        countdown_active=signal.countdown_active,
        theoretical_request=theoretical_request,
        request_reason="eligible_fixed_green_extension_request" if theoretical_request else ";".join(reasons),
        signal_transition_model=cfg.signal_transition_model,
        supply_source=signal.supply_source,
    )
