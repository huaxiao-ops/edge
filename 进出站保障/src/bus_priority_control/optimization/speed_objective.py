from __future__ import annotations


def speed_objective(headway_after_s: float, target_headway_s: float, v: float, v_ref: float, accel: float, w_h: float, w_speed: float, w_accel: float) -> tuple[float, dict]:
    terms = {
        "headway_term": w_h * (headway_after_s - target_headway_s) ** 2,
        "speed_term": w_speed * (v - v_ref) ** 2,
        "accel_term": w_accel * accel**2,
    }
    return sum(terms.values()), terms

