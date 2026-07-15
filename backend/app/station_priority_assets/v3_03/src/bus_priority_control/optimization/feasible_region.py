from __future__ import annotations


def hold_feasible_range(headway_s: float, used_s: float, rolling_max_s: float, total_max_s: float, h_min_s: float, h_max_s: float) -> tuple[float, float]:
    lower = max(0.0, h_min_s - headway_s)
    upper = min(rolling_max_s, total_max_s - used_s, h_max_s - headway_s)
    return lower, upper


def speed_grid(v_min: float, v_max: float, step: float) -> list[float]:
    vals: list[float] = []
    v = v_min
    while v <= v_max + 1e-9:
        vals.append(round(v, 2))
        v += step
    return vals

