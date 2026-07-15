from __future__ import annotations


def is_fresh(current_time_s: float, source_timestamp_s: float | None, max_age_s: float = 3.0) -> bool:
    if source_timestamp_s is None:
        return False
    return current_time_s - source_timestamp_s <= max_age_s

