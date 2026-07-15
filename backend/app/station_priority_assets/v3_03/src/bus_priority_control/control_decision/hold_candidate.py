from __future__ import annotations

from perception_state.models import VehicleState

from bus_priority_control.headway_judgement import HeadwayResult
from bus_priority_control.input_context import ControllerConfig
from bus_priority_control.optimization import choose_min_objective, hold_feasible_range, hold_objective

from .candidate_models import Candidate
from .controller_memory import VehicleControlMemory


def calc_hold_candidate(pair: HeadwayResult, rear_vehicle: VehicleState, vm: VehicleControlMemory, cfg: ControllerConfig) -> Candidate:
    h = pair.predicted_headway_s
    if h is None:
        return Candidate("hold", False, "headway_not_available")
    if pair.predicted_status != "predicted_early":
        return Candidate("hold", False, "pair_not_predicted_early")
    if rear_vehicle.current_stage != "at_upstream_stop":
        return Candidate("hold", False, "rear_not_at_upstream_stop")
    if rear_vehicle.upstream_stop_departure_time_s is not None:
        return Candidate("hold", False, "rear_already_departed")
    if vm.hold_issued:
        return Candidate("hold", False, "hold_already_issued")
    lower, upper = hold_feasible_range(h, vm.hold_total_s, cfg.hold_rolling_add_max_s, cfg.hold_max_extra_total_s, cfg.on_time_min_s, cfg.on_time_max_s)
    if upper < lower or upper < cfg.hold_min_execute_s:
        return Candidate("hold", False, "no_hold_feasible_region", feasible_range=f"[{lower:.1f},{upper:.1f}]")
    options = []
    for u in range(int(max(lower, cfg.hold_min_execute_s)), int(upper) + 1):
        obj, terms = hold_objective(h, float(u), cfg.target_headway_s, cfg.hold_w_headway, cfg.hold_w_duration, cfg.hold_w_follow)
        options.append({"value": float(u), "objective": obj, "terms": terms})
    best = choose_min_objective(options)
    if not best:
        return Candidate("hold", False, "no_hold_option_after_grid")
    return Candidate(
        "hold",
        True,
        "hold_feasible_unique_argmin",
        selected_value=best["value"],
        feasible_range=f"[{lower:.1f},{upper:.1f}]",
        expected_headway_after_s=h + best["value"],
        objective_value=best["objective"],
        objective_terms=best["terms"],
    )

