from __future__ import annotations

from perception_state.models import SignalState, VehicleState

from bus_priority_control.eta_prediction import PredictionResult
from bus_priority_control.headway_judgement import HeadwayResult
from bus_priority_control.input_context import ControllerConfig
from bus_priority_control.optimization import choose_min_objective, signal_speed_objective, speed_grid
from bus_priority_control.signal_window.signal_protocol_check import protocol_check

from .candidate_models import Candidate
from .controller_memory import SignalCycleMemory


def calc_late_signal_speed_candidate(pair: HeadwayResult, rear_vehicle: VehicleState, rear_pred: PredictionResult, signal: SignalState | None, cfg: ControllerConfig, sm: SignalCycleMemory, stable_s: float) -> Candidate:
    if pair.predicted_status != "predicted_late":
        return Candidate("signal_request_plus_speed_guidance", False, "pair_not_predicted_late")
    if signal is None or signal.nominal_green_end_s is None:
        return Candidate("signal_request_plus_speed_guidance", False, "signal_or_green_end_missing")
    cycle_key = sm.cycle_key(signal)
    ok, reasons, proto = protocol_check(signal, stable_s, cfg, cycle_key in sm.requested_cycles)
    if not ok:
        return Candidate("signal_request_plus_speed_guidance", False, "protocol_check_failed", extra={"protocol_reasons": reasons, **proto})
    d_clear = max(rear_vehicle.distance_to_stopline_m or 0.0, 0.0) + rear_vehicle.vehicle_length_m
    fixed_time = max(rear_vehicle.station_remaining_s, 0.0) + max(rear_pred.queue_time_s, 0.0)
    g_ext = signal.nominal_green_end_s + cfg.fixed_extension_s
    h = pair.predicted_headway_s or cfg.on_time_max_s
    options = []
    for v in speed_grid(cfg.late_speed_min_mps, cfg.late_speed_max_mps, cfg.speed_grid_step_mps):
        clear_time = rear_vehicle.sim_time_s + fixed_time + d_clear / max(v, 1e-6)
        normal_limit = signal.nominal_green_end_s - cfg.clearance_buffer_s
        extended_limit = g_ext - cfg.clearance_buffer_s
        if normal_limit < clear_time <= extended_limit:
            margin = (g_ext - cfg.clearance_buffer_s) - clear_time
            h_after = max(cfg.on_time_min_s, min(h - max((rear_pred.effective_speed_mps or v) - v, 0.0), cfg.on_time_max_s))
            accel = abs((v - (rear_vehicle.speed_mps or v)) / max(cfg.speed_transition_duration_s, 1e-6))
            obj, terms = signal_speed_objective(margin, cfg.margin_target_s, v, cfg.late_speed_min_mps, accel, h_after, cfg.target_headway_s, cfg.late_w_margin, cfg.late_w_speed, cfg.late_w_accel, cfg.late_w_headway)
            options.append({"value": v, "objective": obj, "terms": terms, "h_after": h_after, "margin": margin})
    best = choose_min_objective(options)
    if not best:
        return Candidate("signal_request_plus_speed_guidance", False, "fixed_green_extension_not_effective_under_speed_constraint", extra={"extended_green_end_s": g_ext})
    return Candidate("signal_request_plus_speed_guidance", True, "late_signal_speed_feasible_unique_argmin", selected_value=cfg.fixed_extension_s, selected_speed_mps=best["value"], feasible_range="[8s extension + 8.33,11.11] m/s", expected_headway_after_s=best["h_after"], objective_value=best["objective"], objective_terms=best["terms"], extra={"cycle_key": cycle_key, "clearance_margin_s": best["margin"]})
