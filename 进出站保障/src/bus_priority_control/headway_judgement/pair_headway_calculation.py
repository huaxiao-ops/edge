from __future__ import annotations

from perception_state.models import VehicleState

from bus_priority_control.eta_prediction import PredictionConfig, PredictionResult

from .early_on_time_late_classifier import classify_headway
from .front_reference_time import front_reference_time
from .headway_models import HeadwayResult


def classify_pair(
    sim_time_s: float,
    pair_id: str,
    front: VehicleState,
    rear: VehicleState,
    front_pred: PredictionResult,
    rear_pred: PredictionResult,
    cfg: PredictionConfig,
) -> HeadwayResult:
    ref, source = front_reference_time(front, front_pred)
    rear_eta = rear_pred.eta_j9_downstream_stop_s
    if ref is None or rear_eta is None:
        h = None
        reason = "front_or_rear_eta_not_available"
    else:
        h = rear_eta - ref
        if h < cfg.on_time_min_s:
            reason = "H_pred < H_min"
        elif h <= cfg.on_time_max_s:
            reason = "H_min <= H_pred <= H_max"
        else:
            reason = "H_pred > H_max"
    if h is None:
        margin = None
        near = False
    else:
        margin = min(abs(h - cfg.on_time_min_s), abs(h - cfg.on_time_max_s))
        near = margin <= cfg.near_threshold_margin_s
    confidence_reasons: list[str] = []
    missing_inputs: list[str] = []
    if front_pred.missing_inputs:
        missing_inputs.extend(f"front:{x}" for x in front_pred.missing_inputs)
    if rear_pred.missing_inputs:
        missing_inputs.extend(f"rear:{x}" for x in rear_pred.missing_inputs)
    if near:
        confidence_reasons.append("near_headway_threshold")
    if front_pred.confidence_level == "low" or rear_pred.confidence_level == "low":
        confidence = "low"
        confidence_reasons.append("low_eta_confidence")
    elif h is None:
        confidence = "unavailable"
        confidence_reasons.append("headway_not_available")
    elif near:
        confidence = "medium"
    else:
        confidence = "high"
    return HeadwayResult(
        sim_time_s=sim_time_s,
        pair_id=pair_id,
        front_bus_id=front.bus_id,
        rear_bus_id=rear.bus_id,
        front_reference_time_s=ref,
        front_reference_source=source if ref is not None else "not_available",
        rear_eta_s=rear_eta,
        predicted_headway_s=h,
        predicted_status=classify_headway(h, cfg),
        status_change_reason=reason,
        headway_margin_to_threshold_s=margin,
        near_threshold=near,
        prediction_confidence=confidence,
        confidence_reasons=confidence_reasons,
        instability_reasons=(["near_headway_threshold"] if near else []),
        missing_inputs=sorted(set(missing_inputs)),
    )

