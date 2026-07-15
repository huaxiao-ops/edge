from __future__ import annotations

from perception_state.models import VehicleState

from bus_priority_control.eta_prediction import PredictionResult


def front_reference_time(front: VehicleState, front_pred: PredictionResult) -> tuple[float | None, str]:
    if front.actual_downstream_arrival_s is not None:
        return front.actual_downstream_arrival_s, "front_actual_downstream_arrival"
    return front_pred.eta_j9_downstream_stop_s, "front_predicted_downstream_eta"

