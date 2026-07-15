from __future__ import annotations

from perception_state.models import VehicleState

from bus_priority_control.eta_prediction import PredictionResult
from bus_priority_control.headway_judgement import HeadwayResult
from bus_priority_control.input_context import ControllerConfig
from bus_priority_control.optimization import choose_min_objective, speed_grid, speed_objective

from .candidate_models import Candidate


def calc_early_speed_candidate(pair: HeadwayResult, rear_vehicle: VehicleState, rear_pred: PredictionResult, cfg: ControllerConfig) -> Candidate:
    h = pair.predicted_headway_s
    if h is None:
        return Candidate("early_low_speed_guidance", False, "headway_not_available")
    if pair.predicted_status != "predicted_early":
        return Candidate("early_low_speed_guidance", False, "pair_not_predicted_early")
    if rear_vehicle.current_stage == "at_upstream_stop":
        return Candidate("early_low_speed_guidance", False, "hold_preferred_while_at_stop")
    d = max(rear_vehicle.distance_to_stopline_m or 0.0, 0.0)
    if d <= 5:
        return Candidate("early_low_speed_guidance", False, "distance_too_short")
    base_v = max(rear_pred.effective_speed_mps or rear_vehicle.speed_mps or cfg.early_speed_max_mps, cfg.early_speed_min_mps)
    t_base = d / max(base_v, 1e-6)
    options = []
    for v in speed_grid(cfg.early_speed_min_mps, cfg.early_speed_max_mps, cfg.speed_grid_step_mps):
        t_v = d / max(v, 1e-6)
        h_after = h + (t_v - t_base)
        if cfg.on_time_min_s <= h_after <= cfg.on_time_max_s:
            accel = abs((v - (rear_vehicle.speed_mps or v)) / max(cfg.speed_transition_duration_s, 1e-6))
            if accel <= cfg.max_accel_mps2:
                obj, terms = speed_objective(h_after, cfg.target_headway_s, v, cfg.early_speed_max_mps, accel, cfg.speed_w_headway, cfg.speed_w_speed, cfg.speed_w_accel)
                options.append({"value": v, "objective": obj, "terms": terms, "h_after": h_after})
    best = choose_min_objective(options, tie_key="value", reverse_tie=True)
    if not best:
        return Candidate("early_low_speed_guidance", False, "no_early_speed_feasible_region")
    return Candidate("early_low_speed_guidance", True, "early_speed_feasible_unique_argmin", selected_speed_mps=best["value"], feasible_range="[4.17,6.94] m/s", expected_headway_after_s=best["h_after"], objective_value=best["objective"], objective_terms=best["terms"])

