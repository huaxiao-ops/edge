from __future__ import annotations

from dataclasses import dataclass, field

from perception_state.models import DataQuality


@dataclass
class PredictionResult:
    sim_time_s: float
    bus_id: str
    eta_upstream_stop_arrival_s: float | None
    eta_upstream_stop_departure_s: float | None
    eta_stopline_s: float | None
    eta_clearance_s: float | None
    eta_j9_downstream_stop_s: float | None
    route_time_to_upstream_s: float | None = None
    route_time_to_stopline_s: float | None = None
    estimated_crossing_time_s: float | None = None
    route_time_clearance_to_downstream_s: float | None = None
    planned_base_dwell_s: float = 30.0
    served_dwell_s: float = 0.0
    station_time_s: float = 0.0
    station_dwell_source: str = ""
    station_dwell_stage: str = ""
    signal_time_s: float = 0.0
    queue_time_s: float = 0.0
    queue_vehicle_count_ahead: float | None = None
    queue_length_ahead_m: float | None = None
    queue_observation_range_m: float | None = None
    queue_observation_complete: bool = False
    queue_source: str = ""
    queue_confidence: str = "low"
    effective_speed_mps: float | None = None
    effective_speed_source: str = ""
    confidence_level: str = "unavailable"
    confidence_reasons: list[str] = field(default_factory=list)
    missing_inputs: list[str] = field(default_factory=list)
    data_quality: DataQuality = field(default_factory=DataQuality)
    prediction_source: str = ""
    notes: str = ""

