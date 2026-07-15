from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class DataQuality:
    quality: str = "observed"
    source: str = "unknown"
    source_timestamp_s: float | None = None
    data_age_s: float | None = None
    missing_fields: list[str] = field(default_factory=list)
    is_stale: bool = False
    required_fields_complete: bool = True
    data_stale: bool = False
    data_out_of_order: bool = False
    duplicate_record: bool = False
    vehicle_position_valid: bool = True
    speed_valid: bool = True
    lane_state_available: bool = True
    queue_observation_complete: bool = True
    signal_phase_available: bool = True
    signal_remaining_time_available: bool = True
    station_state_available: bool = True
    fallback_strategy_used: str = ""
    prediction_available: bool = True
    prediction_confidence: str = "medium"
    data_quality_reasons: list[str] = field(default_factory=list)

