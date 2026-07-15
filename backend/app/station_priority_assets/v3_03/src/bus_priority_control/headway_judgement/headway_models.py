from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class HeadwayResult:
    sim_time_s: float
    pair_id: str
    front_bus_id: str
    rear_bus_id: str
    front_reference_time_s: float | None
    front_reference_source: str
    rear_eta_s: float | None
    predicted_headway_s: float | None
    predicted_status: str
    status_change_reason: str
    headway_margin_to_threshold_s: float | None = None
    near_threshold: bool = False
    classification_stable_duration_s: float | None = None
    classification_flip_count: int = 0
    prediction_confidence: str = "medium"
    confidence_reasons: list[str] = field(default_factory=list)
    instability_reasons: list[str] = field(default_factory=list)
    missing_inputs: list[str] = field(default_factory=list)

