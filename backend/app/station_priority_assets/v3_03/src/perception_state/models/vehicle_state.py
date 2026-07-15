from __future__ import annotations

from dataclasses import dataclass, field

from .data_quality import DataQuality


@dataclass
class VehicleState:
    sim_time_s: float
    bus_id: str
    sequence: int
    is_loaded: bool
    edge_id: str = ""
    lane_id: str = ""
    lane_position_m: float | None = None
    route_index: int | None = None
    position_m: float | None = None
    speed_mps: float | None = None
    acceleration_mps2: float | None = None
    speed_limit_mps: float = 13.89
    speed_history_mps: list[float] = field(default_factory=list)
    distance_to_upstream_stop_m: float | None = None
    distance_to_stopline_m: float | None = None
    distance_stopline_to_clearance_m: float = 0.0
    distance_clearance_to_downstream_stop_m: float = 50.0
    distance_to_downstream_stop_m: float | None = None
    vehicle_length_m: float = 12.0
    clearance_buffer_m: float = 0.0
    current_stage: str = "not_loaded"
    is_stopped: bool = False
    stop_reason: str = "none"
    planned_base_dwell_s: float = 30.0
    served_dwell_s: float = 0.0
    station_remaining_s: float = 0.0
    station_dwell_source: str = "not_applicable"
    station_dwell_stage: str = "not_loaded"
    upstream_stop_arrival_time_s: float | None = None
    upstream_stop_departure_time_s: float | None = None
    actual_stopline_time_s: float | None = None
    actual_clearance_time_s: float | None = None
    actual_downstream_arrival_s: float | None = None
    planned_departure_time_s: float | None = None
    data_quality: DataQuality = field(default_factory=DataQuality)

