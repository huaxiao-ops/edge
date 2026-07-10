from __future__ import annotations

from .candidate_models import Candidate, Decision


def _decision_from_candidate(c: Candidate, reason: str) -> Decision:
    return Decision(c.action_type, c.action_type != "monitor_only", reason, c, c.selected_value, c.selected_speed_mps, c.expected_headway_after_s, c.objective_value)


def select_decision(predicted_status: str, candidates: dict[str, Candidate], memory_locked: bool = False) -> Decision:
    if memory_locked:
        return Decision("monitor_only", False, "memory_locked_or_frozen")
    if predicted_status == "predicted_early":
        for key in ("hold", "early_low_speed_guidance"):
            c = candidates.get(key)
            if c and c.feasible:
                return _decision_from_candidate(c, c.reason)
        return Decision("monitor_only", False, "early_no_feasible_candidate")
    if predicted_status == "predicted_on_time":
        return Decision("monitor_only", False, "predicted_on_time_monitor")
    if predicted_status == "predicted_late":
        for key in ("signal_request_plus_speed_guidance", "signal_request_only", "late_speed_guidance_only"):
            c = candidates.get(key)
            if c and c.feasible:
                return _decision_from_candidate(c, c.reason)
        return Decision("monitor_only", False, "late_no_feasible_candidate")
    return Decision("monitor_only", False, "status_not_available")

