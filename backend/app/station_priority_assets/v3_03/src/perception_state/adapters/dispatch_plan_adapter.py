from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from perception_state.models import DispatchPlan


class DispatchPlanAdapter:
    def __init__(self, scene_dir: str | Path, route_file: str = "v3_base_8_5_to_12.rou.xml"):
        self.scene_dir = Path(scene_dir)
        self.route_file = route_file

    def load_plans(self) -> dict[str, DispatchPlan]:
        root = ET.parse(self.scene_dir / self.route_file).getroot()
        vehicles = [v for v in root.findall("vehicle") if v.get("id", "").startswith("v3_target_bus_")]
        vehicles.sort(key=lambda v: float(v.get("depart", "0")))
        plans = {}
        for i, veh in enumerate(vehicles):
            bus_id = veh.get("id", "")
            depart = float(veh.get("depart", "0"))
            plans[bus_id] = DispatchPlan(
                bus_id=bus_id,
                planned_departure_time_s=depart,
                planned_stop_sequence=[],
                base_dwell_time_s=30.0,
                planned_headway_s=180.0,
                plan_version="v3_03_copied_sumo_scene",
                source="sumo_route_file",
                effective_time_s=0.0,
                last_update_time_s=0.0,
            )
        return plans

