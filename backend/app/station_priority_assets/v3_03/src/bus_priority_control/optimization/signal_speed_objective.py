from __future__ import annotations


def signal_speed_objective(margin_s: float, margin_target_s: float, v: float, v_ref: float, accel: float, headway_after_s: float, target_headway_s: float, w_margin: float, w_speed: float, w_accel: float, w_headway: float) -> tuple[float, dict]:
    terms = {
        "margin_term": w_margin * (margin_s - margin_target_s) ** 2,
        "speed_term": w_speed * (v - v_ref) ** 2,
        "accel_term": w_accel * accel**2,
        "headway_term": w_headway * (headway_after_s - target_headway_s) ** 2,
    }
    return sum(terms.values()), terms

