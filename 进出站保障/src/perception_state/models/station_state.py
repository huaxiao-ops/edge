from __future__ import annotations

from dataclasses import dataclass, field

from .data_quality import DataQuality


@dataclass
class StationState:
    sim_time_s: float
    upstream_stop_id: str
    downstream_stop_id: str
    upstream_base_dwell_s: float = 30.0
    downstream_base_dwell_s: float = 30.0
    data_quality: DataQuality = field(default_factory=DataQuality)

