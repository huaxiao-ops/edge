from __future__ import annotations

from .candidate_models import Candidate


def monitor_candidate(reason: str = "monitor_only") -> Candidate:
    return Candidate("monitor_only", True, reason)

