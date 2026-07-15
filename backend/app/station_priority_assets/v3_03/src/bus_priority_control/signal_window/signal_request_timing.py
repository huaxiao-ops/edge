from __future__ import annotations


def within_request_window(sim_time_s: float, green_end_s: float | None, lead_min_s: float, lead_max_s: float) -> bool:
    if green_end_s is None:
        return False
    lead = green_end_s - sim_time_s
    return lead_min_s <= lead <= lead_max_s

