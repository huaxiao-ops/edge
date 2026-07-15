from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


HOLD_COMMAND = "HOLD_COMMAND"
SPEED_GUIDANCE_COMMAND = "SPEED_GUIDANCE_COMMAND"
SIGNAL_PRIORITY_REQUEST = "SIGNAL_PRIORITY_REQUEST"
MONITOR_ONLY_COMMAND = "MONITOR_ONLY"


@dataclass
class ControlCommand:
    vehicle_id: str
    pair_id: str
    command_type: str
    start_time_s: float
    duration_s: float | None = None
    target_speed_mps: float | None = None
    target_intersection_id: str = ""
    target_phase_id: str = ""
    requested_extension_s: float | None = None
    reason: str = ""
    expected_effect: str = ""
    source_decision_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

