from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from core.models import DispatchPlan


class SumoDispatchPlanAdapter:
    def __init__(self, scene_dir: Path):
        self.scene_dir = Path(scene_dir)

    def load_dispatch_plan(self) -> list[DispatchPlan]:
        rou = self.scene_dir / "v3_base_8_5_to_12.rou.xml"
        root = ET.parse(rou).getroot()
        vehicles = [
            v for v in root.findall("vehicle")
            if v.get("type") == "v3_TARGET_BUS" or v.get("id", "").startswith("v3_target_bus_")
        ]
        vehicles.sort(key=lambda x: float(x.get("depart", "0")))
        plans: list[DispatchPlan] = []
        for idx, veh in enumerate(vehicles):
            headway = 180.0 if idx > 0 else 180.0
            stops = [
                {"stop_id": "v3_bs_8_5_j9_upstream_virtual", "base_dwell_time_s": 30.0, "role": "upstream"},
                {"stop_id": "v3_bs_j9_downstream_virtual", "base_dwell_time_s": 30.0, "role": "j9_downstream_eval"},
            ]
            plans.append(
                DispatchPlan(
                    bus_id=veh.get("id", ""),
                    planned_departure_time_s=float(veh.get("depart", "0")),
                    planned_stop_sequence=stops,
                    base_dwell_time_s=30.0,
                    planned_headway_s=headway,
                    plan_version="sumo_v3_base_stage_c1",
                    source="SumoDispatchPlanAdapter:rou.xml",
                    effective_time_s=0.0,
                    last_update_time_s=0.0,
                )
            )
        return plans

