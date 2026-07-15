from __future__ import annotations


def hold_objective(headway_s: float, hold_s: float, target_s: float, w_h: float, w_duration: float, w_follow: float, station_pressure: float = 0.0) -> tuple[float, dict]:
    terms = {
        "headway_term": w_h * (headway_s + hold_s - target_s) ** 2,
        "duration_term": w_duration * hold_s**2,
        "station_pressure_term": w_follow * station_pressure * hold_s**2,
    }
    return sum(terms.values()), terms

