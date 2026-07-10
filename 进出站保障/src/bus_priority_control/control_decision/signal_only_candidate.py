from __future__ import annotations

from perception_state.models import SignalState

from bus_priority_control.eta_prediction import PredictionResult
from bus_priority_control.headway_judgement import HeadwayResult
from bus_priority_control.input_context import ControllerConfig
from bus_priority_control.signal_window.signal_protocol_check import protocol_check

from .candidate_models import Candidate
from .controller_memory import SignalCycleMemory


def calc_late_signal_only_candidate(pair: HeadwayResult, rear_pred: PredictionResult, signal: SignalState | None, cfg: ControllerConfig, sm: SignalCycleMemory, stable_s: float) -> Candidate:
    if pair.predicted_status != "predicted_late":
        return Candidate("signal_request_only", False, "pair_not_predicted_late")
    if signal is None or signal.nominal_green_end_s is None or rear_pred.eta_clearance_s is None:
        return Candidate("signal_request_only", False, "signal_or_eta_missing")
    cycle_key = sm.cycle_key(signal)
    ok, reasons, proto = protocol_check(signal, stable_s, cfg, cycle_key in sm.requested_cycles)
    if not ok:
        return Candidate("signal_request_only", False, "protocol_check_failed", extra={"protocol_reasons": reasons, **proto})
    extended_end = signal.nominal_green_end_s + cfg.fixed_extension_s
    if rear_pred.eta_clearance_s <= extended_end - cfg.clearance_buffer_s and rear_pred.eta_clearance_s > signal.nominal_green_end_s:
        return Candidate("signal_request_only", True, "late_signal_only_after_speed_capture_unneeded", selected_value=cfg.fixed_extension_s, expected_headway_after_s=pair.predicted_headway_s, extra={"cycle_key": cycle_key})
    return Candidate("signal_request_only", False, "signal_only_not_sufficient_or_not_needed")

