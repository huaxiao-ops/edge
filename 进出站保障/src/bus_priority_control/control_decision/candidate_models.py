from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Candidate:
    action_type: str
    feasible: bool
    reason: str
    selected_value: float | None = None
    selected_speed_mps: float | None = None
    feasible_range: str = ""
    expected_headway_after_s: float | None = None
    objective_value: float | None = None
    objective_terms: dict[str, float] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Decision:
    action_type: str
    issue_command: bool
    reason: str
    candidate: Candidate | None = None
    control_value: float | None = None
    speed_mps: float | None = None
    expected_headway_after_s: float | None = None
    objective_value: float | None = None

