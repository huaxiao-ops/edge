from __future__ import annotations

from .models import HeadwayResult, PredictionConfig, PredictionResult, VehicleState


def classify_headway(headway_s: float | None, cfg: PredictionConfig) -> str:
    if headway_s is None:
        return "not_available"
    if headway_s < cfg.on_time_min_s:
        return "predicted_early"
    if headway_s <= cfg.on_time_max_s:
        return "predicted_on_time"
    return "predicted_late"


def actual_status(headway_s: float | None, cfg: PredictionConfig) -> str:
    status = classify_headway(headway_s, cfg)
    return status.replace("predicted_", "actual_")


def classify_pair(
    sim_time_s: float,
    pair_id: str,
    front: VehicleState,
    rear: VehicleState,
    front_pred: PredictionResult,
    rear_pred: PredictionResult,
    cfg: PredictionConfig,
) -> HeadwayResult:
    if front.actual_downstream_arrival_s is not None:
        ref = front.actual_downstream_arrival_s
        source = "front_actual_downstream_arrival"
    else:
        ref = front_pred.eta_j9_downstream_stop_s
        source = "front_predicted_downstream_eta"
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
        near_threshold = False
    else:
        margin = min(abs(h - cfg.on_time_min_s), abs(h - cfg.on_time_max_s))
        near_threshold = margin <= cfg.near_threshold_margin_s
    confidence_reasons = []
    missing_inputs = []
    if front_pred.missing_inputs:
        missing_inputs.extend(f"front:{x}" for x in front_pred.missing_inputs)
    if rear_pred.missing_inputs:
        missing_inputs.extend(f"rear:{x}" for x in rear_pred.missing_inputs)
    if near_threshold:
        confidence_reasons.append("near_headway_threshold")
    if front_pred.confidence_level == "low" or rear_pred.confidence_level == "low":
        confidence = "low"
        confidence_reasons.append("low_eta_confidence")
    elif h is None:
        confidence = "unavailable"
        confidence_reasons.append("headway_not_available")
    elif near_threshold:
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
        near_threshold=near_threshold,
        prediction_confidence=confidence,
        confidence_reasons=confidence_reasons,
        instability_reasons=(["near_headway_threshold"] if near_threshold else []),
        missing_inputs=sorted(set(missing_inputs)),
    )
