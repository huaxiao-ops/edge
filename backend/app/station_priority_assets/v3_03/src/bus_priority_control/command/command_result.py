from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class CommandResult:
    execution_status: str
    actual_action: str
    executed_value: float | str = ""
    executed_speed_mps: float | str = ""
    executed_extension_s: float | str = ""
    reject_reason: str = ""
    protocol_feedback_status: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        data = {
            "execution_status": self.execution_status,
            "actual_action": self.actual_action,
            "executed_value": self.executed_value,
            "executed_speed_mps": self.executed_speed_mps,
            "executed_extension_s": self.executed_extension_s,
            "reject_reason": self.reject_reason,
            "protocol_feedback_status": self.protocol_feedback_status,
        }
        data.update(self.metadata)
        return data

