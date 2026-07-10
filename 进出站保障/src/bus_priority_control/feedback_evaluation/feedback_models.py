from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ControlFeedback:
    command_id: str
    timestamp: float
    executor_type: str
    accepted_flag: bool
    rejected_reason: str = ""
    actual_duration_s: float | None = None
    actual_speed_mps: float | None = None
    executed_extension_s: float | None = None
    feedback_status: str = ""

