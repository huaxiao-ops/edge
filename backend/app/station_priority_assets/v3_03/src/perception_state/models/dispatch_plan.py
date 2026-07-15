from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class DispatchPlan:
    bus_id: str
    planned_departure_time_s: float
    planned_stop_sequence: list[dict[str, Any]]
    base_dwell_time_s: float
    planned_headway_s: float
    plan_version: str
    source: str
    effective_time_s: float
    last_update_time_s: float

