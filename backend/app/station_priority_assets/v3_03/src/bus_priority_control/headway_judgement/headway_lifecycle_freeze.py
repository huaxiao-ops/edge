from __future__ import annotations

from .headway_models import HeadwayResult


def pair_is_finished(pair: HeadwayResult) -> bool:
    return pair.predicted_status != "not_available" and pair.rear_eta_s is not None

