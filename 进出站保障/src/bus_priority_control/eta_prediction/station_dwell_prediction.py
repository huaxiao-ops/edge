from __future__ import annotations

from perception_state.models import VehicleState


def station_remaining_time(vehicle: VehicleState) -> float:
    return max(vehicle.station_remaining_s, 0.0)

