from __future__ import annotations

from perception_state.models import VehicleState


def perception_snapshot_to_rows(snapshot: dict) -> list[dict]:
    rows = []
    for vehicle in snapshot.get("vehicles", {}).values():
        assert isinstance(vehicle, VehicleState)
        rows.append({
            "sim_time_s": vehicle.sim_time_s,
            "bus_id": vehicle.bus_id,
            "is_loaded": vehicle.is_loaded,
            "stage": vehicle.current_stage,
            "edge_id": vehicle.edge_id,
            "lane_id": vehicle.lane_id,
            "position_m": vehicle.position_m,
            "speed_mps": vehicle.speed_mps,
            "distance_to_upstream_stop_m": vehicle.distance_to_upstream_stop_m,
            "distance_to_stopline_m": vehicle.distance_to_stopline_m,
            "distance_to_downstream_stop_m": vehicle.distance_to_downstream_stop_m,
            "source": vehicle.data_quality.source,
        })
    return rows

