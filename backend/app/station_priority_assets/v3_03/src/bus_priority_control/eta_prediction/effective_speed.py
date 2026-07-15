from __future__ import annotations

import statistics

from perception_state.models import LaneState, VehicleState

from .eta_config import PredictionConfig


def _median(values: list[float]) -> float | None:
    clean = [float(v) for v in values if v is not None and v >= 0]
    if not clean:
        return None
    return float(statistics.median(clean))


def effective_speed(vehicle: VehicleState, lane: LaneState | None, cfg: PredictionConfig) -> tuple[float | None, str]:
    if vehicle.is_stopped and vehicle.stop_reason == "station":
        return None, "station_stop_no_vmin_motion"
    bus_speed = _median(vehicle.speed_history_mps[-cfg.bus_speed_window_s :])
    lane_speed = _median((lane.moving_vehicle_speeds_mps if lane else [])[-cfg.lane_speed_window_s :])
    if bus_speed is None and vehicle.speed_mps is not None and vehicle.speed_mps > 0:
        bus_speed = vehicle.speed_mps
    if lane_speed is None and lane is not None and lane.mean_speed_mps is not None and lane.mean_speed_mps > 0:
        lane_speed = lane.mean_speed_mps
    if bus_speed is None and lane_speed is None:
        return None, "speed_unavailable"
    if bus_speed is None:
        raw = lane_speed
        source = "lane_speed_only"
    elif lane_speed is None:
        raw = bus_speed
        source = "bus_speed_only"
    else:
        raw = cfg.bus_speed_weight * bus_speed + cfg.lane_speed_weight * lane_speed
        source = "weighted_bus_lane_median"
    assert raw is not None
    return min(max(raw, cfg.v_min_mps), vehicle.speed_limit_mps), source

