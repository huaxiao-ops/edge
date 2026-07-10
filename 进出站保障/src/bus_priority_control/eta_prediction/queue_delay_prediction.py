from __future__ import annotations

from perception_state.models import LaneState, VehicleState

from .eta_config import PredictionConfig


def estimate_queue_wait(vehicle: VehicleState, lane: LaneState | None, cfg: PredictionConfig) -> tuple[float, str]:
    if vehicle.is_stopped and vehicle.stop_reason == "signal":
        return 0.0, "red_stop_accounted_by_signal_wait"
    if lane is None:
        return 0.0, "no_lane_state"
    queue_count = lane.queue_vehicle_count_ahead
    if queue_count is None:
        queue_count = lane.queue_vehicle_count
    if queue_count is not None:
        if queue_count <= 0:
            return 0.0, "queue_vehicle_count_zero"
        wait = cfg.startup_lost_time_s + queue_count / max(cfg.discharge_rate_veh_per_s, 1e-6)
        return min(cfg.queue_delay_cap_s, wait), "device_queue_vehicle_count_model"
    queue_length = lane.queue_length_ahead_m
    if queue_length is None:
        queue_length = lane.queue_length_m
    if queue_length is not None:
        if queue_length <= 0:
            return 0.0, "queue_length_zero"
        denom = cfg.average_vehicle_length_m + cfg.average_stopped_gap_m
        vehicle_count = queue_length / max(denom, 1e-6)
        wait = cfg.startup_lost_time_s + vehicle_count / max(cfg.discharge_rate_veh_per_s, 1e-6)
        return min(cfg.queue_delay_cap_s, wait), "device_queue_length_model"
    if lane.halting_number is not None:
        if lane.halting_number <= 0:
            return 0.0, "halting_number_zero"
        return min(cfg.queue_delay_cap_s, lane.halting_number * cfg.queue_delay_per_vehicle_s), "halting_number_proxy"
    return 0.0, "queue_unavailable_zero"

