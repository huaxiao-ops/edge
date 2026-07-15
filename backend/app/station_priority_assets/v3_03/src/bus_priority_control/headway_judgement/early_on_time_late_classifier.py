from __future__ import annotations

from bus_priority_control.eta_prediction import PredictionConfig


def classify_headway(headway_s: float | None, cfg: PredictionConfig) -> str:
    if headway_s is None:
        return "not_available"
    if headway_s < cfg.on_time_min_s:
        return "predicted_early"
    if headway_s <= cfg.on_time_max_s:
        return "predicted_on_time"
    return "predicted_late"


def actual_status(headway_s: float | None, cfg: PredictionConfig) -> str:
    return classify_headway(headway_s, cfg).replace("predicted_", "actual_")

