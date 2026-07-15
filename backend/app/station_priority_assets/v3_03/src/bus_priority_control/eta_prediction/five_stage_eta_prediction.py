from __future__ import annotations

from perception_state.models import DataQuality, LaneState, SignalState, VehicleState

from .effective_speed import effective_speed
from .eta_config import PredictionConfig
from .eta_models import PredictionResult
from .queue_delay_prediction import estimate_queue_wait
from .signal_delay_prediction import estimate_signal_wait
from .station_dwell_prediction import station_remaining_time


def predict_vehicle(vehicle: VehicleState, lane: LaneState | None, signal: SignalState | None, cfg: PredictionConfig) -> PredictionResult:
    missing_inputs: list[str] = []
    confidence_reasons: list[str] = []
    dq = vehicle.data_quality
    if dq.missing_fields:
        missing_inputs.extend(dq.missing_fields)
    if dq.data_age_s is not None and dq.data_age_s > cfg.data_stale_threshold_s:
        confidence_reasons.append("vehicle_data_stale")
        dq.data_stale = True
        dq.is_stale = True
    if lane is None:
        missing_inputs.append("lane_state")
        confidence_reasons.append("lane_state_missing")
    else:
        if not lane.queue_observation_complete:
            confidence_reasons.append("queue_observation_incomplete")
        if lane.data_quality.missing_fields:
            missing_inputs.extend(f"lane:{x}" for x in lane.data_quality.missing_fields)
    if signal is None:
        missing_inputs.append("signal_state")
        confidence_reasons.append("signal_state_missing")
    elif signal.remaining_phase_time_s is None:
        missing_inputs.append("signal_remaining_phase_time")
        confidence_reasons.append("signal_remaining_missing")

    if vehicle.actual_downstream_arrival_s is not None:
        return PredictionResult(
            sim_time_s=vehicle.sim_time_s,
            bus_id=vehicle.bus_id,
            eta_upstream_stop_arrival_s=vehicle.upstream_stop_arrival_time_s,
            eta_upstream_stop_departure_s=vehicle.upstream_stop_departure_time_s,
            eta_stopline_s=vehicle.actual_stopline_time_s,
            eta_clearance_s=vehicle.actual_clearance_time_s,
            eta_j9_downstream_stop_s=vehicle.actual_downstream_arrival_s,
            route_time_to_upstream_s=0.0,
            route_time_to_stopline_s=0.0,
            estimated_crossing_time_s=0.0,
            route_time_clearance_to_downstream_s=0.0,
            planned_base_dwell_s=vehicle.planned_base_dwell_s,
            served_dwell_s=vehicle.served_dwell_s,
            station_time_s=0.0,
            signal_time_s=0.0,
            queue_time_s=0.0,
            effective_speed_mps=vehicle.speed_mps,
            effective_speed_source="actual_arrival_locked",
            confidence_level="high",
            confidence_reasons=["actual_downstream_arrival_locked"],
            missing_inputs=missing_inputs,
            data_quality=dq,
            prediction_source="actual_downstream_arrival_locked",
            notes="ETA locked after downstream arrival.",
        )
    if not vehicle.is_loaded:
        return PredictionResult(
            sim_time_s=vehicle.sim_time_s,
            bus_id=vehicle.bus_id,
            eta_upstream_stop_arrival_s=None,
            eta_upstream_stop_departure_s=None,
            eta_stopline_s=None,
            eta_clearance_s=None,
            eta_j9_downstream_stop_s=None,
            planned_base_dwell_s=vehicle.planned_base_dwell_s,
            station_dwell_source="not_loaded",
            station_dwell_stage="not_loaded",
            confidence_level="not_available",
            confidence_reasons=["vehicle_not_loaded"],
            missing_inputs=missing_inputs or ["live_vehicle_state"],
            data_quality=DataQuality(
                quality="not_loaded",
                source=vehicle.data_quality.source,
                source_timestamp_s=vehicle.data_quality.source_timestamp_s,
                data_age_s=vehicle.data_quality.data_age_s,
                missing_fields=vehicle.data_quality.missing_fields or ["live_vehicle_state"],
                required_fields_complete=False,
                prediction_available=False,
                prediction_confidence="unavailable",
                data_quality_reasons=["vehicle_not_loaded"],
            ),
            prediction_source="not_loaded",
            notes="No offline target time used before live state exists.",
        )

    v_eff, v_source = effective_speed(vehicle, lane, cfg)
    if v_eff is None:
        if vehicle.stop_reason == "station":
            relaxed = VehicleState(**{**vehicle.__dict__, "is_stopped": False, "stop_reason": "none"})
            v_eff, v_source = effective_speed(relaxed, lane, cfg)
        if v_eff is None:
            v_eff = cfg.v_min_mps
            v_source = "fallback_v_min_after_missing_speed"

    station_time = station_remaining_time(vehicle)
    signal_wait, signal_source = estimate_signal_wait(vehicle, signal)
    queue_wait, queue_source = estimate_queue_wait(vehicle, lane, cfg)
    if vehicle.is_stopped and vehicle.stop_reason == "queue":
        signal_wait = 0.0
    if vehicle.is_stopped and vehicle.stop_reason == "signal":
        queue_wait = 0.0

    d_stopline = max(vehicle.distance_to_stopline_m or 0.0, 0.0)
    d_upstream = max(vehicle.distance_to_upstream_stop_m or 0.0, 0.0)
    d_crossing = max(vehicle.vehicle_length_m + cfg.extra_clear_distance_m + cfg.clear_buffer_m, 0.0)
    d_downstream = max(vehicle.distance_clearance_to_downstream_stop_m, 0.0)

    route_to_upstream = d_upstream / v_eff if vehicle.upstream_stop_arrival_time_s is None else 0.0
    route_to_stopline = d_stopline / v_eff
    crossing_time = d_crossing / max(v_eff, cfg.v_min_clear_mps, 1e-6)
    clearance_to_downstream = d_downstream / v_eff

    if vehicle.upstream_stop_arrival_time_s is not None:
        eta_upstream_arrival = vehicle.upstream_stop_arrival_time_s
    elif vehicle.distance_to_upstream_stop_m is not None:
        eta_upstream_arrival = vehicle.sim_time_s + route_to_upstream
    else:
        eta_upstream_arrival = None
        missing_inputs.append("distance_to_upstream_stop_m")

    if vehicle.upstream_stop_departure_time_s is not None:
        eta_upstream_departure = vehicle.upstream_stop_departure_time_s
    elif eta_upstream_arrival is not None:
        if vehicle.current_stage == "before_upstream_stop":
            eta_upstream_departure = eta_upstream_arrival + station_time
        elif vehicle.current_stage == "at_upstream_stop":
            eta_upstream_departure = vehicle.sim_time_s + station_time
        else:
            eta_upstream_departure = None
    else:
        eta_upstream_departure = None

    if vehicle.actual_stopline_time_s is not None:
        eta_stopline = vehicle.actual_stopline_time_s
        route_to_stopline = 0.0
    else:
        eta_stopline = vehicle.sim_time_s + station_time + signal_wait + queue_wait + route_to_stopline

    if vehicle.actual_clearance_time_s is not None:
        eta_clearance = vehicle.actual_clearance_time_s
        crossing_time = 0.0
    else:
        eta_clearance = eta_stopline + crossing_time

    eta_downstream = eta_clearance + clearance_to_downstream
    if vehicle.distance_to_downstream_stop_m is not None and vehicle.distance_to_downstream_stop_m <= 0.01:
        eta_downstream = vehicle.sim_time_s

    quality_penalty = bool(missing_inputs) or bool(confidence_reasons)
    if lane is not None and not lane.queue_observation_complete:
        quality_penalty = True
    confidence = "low" if quality_penalty else "medium"
    if not quality_penalty and (vehicle.actual_stopline_time_s is not None or (vehicle.speed_mps or 0.0) > cfg.v_min_mps):
        confidence = "high"
    if not confidence_reasons:
        confidence_reasons.append(f"speed_source={v_source}")
    dq.required_fields_complete = not missing_inputs
    dq.prediction_available = True
    dq.prediction_confidence = confidence
    dq.data_quality_reasons = confidence_reasons

    return PredictionResult(
        sim_time_s=vehicle.sim_time_s,
        bus_id=vehicle.bus_id,
        eta_upstream_stop_arrival_s=eta_upstream_arrival,
        eta_upstream_stop_departure_s=eta_upstream_departure,
        eta_stopline_s=eta_stopline,
        eta_clearance_s=eta_clearance,
        eta_j9_downstream_stop_s=eta_downstream,
        route_time_to_upstream_s=route_to_upstream,
        route_time_to_stopline_s=route_to_stopline,
        estimated_crossing_time_s=crossing_time,
        route_time_clearance_to_downstream_s=clearance_to_downstream,
        planned_base_dwell_s=vehicle.planned_base_dwell_s,
        served_dwell_s=vehicle.served_dwell_s,
        station_time_s=station_time,
        station_dwell_source=vehicle.station_dwell_source,
        station_dwell_stage=vehicle.station_dwell_stage,
        signal_time_s=signal_wait,
        queue_time_s=queue_wait,
        queue_vehicle_count_ahead=lane.queue_vehicle_count_ahead if lane else None,
        queue_length_ahead_m=lane.queue_length_ahead_m if lane else None,
        queue_observation_range_m=lane.queue_observation_range_m if lane else None,
        queue_observation_complete=bool(lane.queue_observation_complete) if lane else False,
        queue_source=f"{lane.queue_source}; {queue_source}" if lane else queue_source,
        queue_confidence=lane.queue_confidence if lane else "low",
        effective_speed_mps=v_eff,
        effective_speed_source=f"{v_source}; signal={signal_source}; queue={queue_source}",
        confidence_level=confidence,
        confidence_reasons=confidence_reasons,
        missing_inputs=sorted(set(missing_inputs)),
        data_quality=dq,
        prediction_source="canonical_online_or_table_state",
        notes="未使用离线目标到达时刻、预设标签或仿真对象作为ETA核心输入。",
    )
