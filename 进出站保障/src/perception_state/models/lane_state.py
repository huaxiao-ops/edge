from __future__ import annotations

from dataclasses import dataclass, field

from .data_quality import DataQuality


@dataclass
class LaneState:
    sim_time_s: float
    lane_key: str
    target_lane_id: str = ""
    vehicle_count: int | None = None
    halting_number: int | None = None
    mean_speed_mps: float | None = None
    moving_vehicle_speeds_mps: list[float] = field(default_factory=list)
    occupancy: float | None = None
    queue_length_m: float | None = None
    queue_vehicle_count: float | None = None
    queue_vehicle_count_ahead: float | None = None
    queue_length_ahead_m: float | None = None
    queue_observation_range_m: float | None = None
    queue_observation_complete: bool = False
    queue_source: str = "unavailable"
    queue_confidence: str = "low"
    data_quality: DataQuality = field(default_factory=DataQuality)

