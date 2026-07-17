from __future__ import annotations

from pathlib import Path
from typing import Any, Dict


class _StoreRuntimePlugin:
    def tick(self, context: Dict[str, Any]) -> Dict[str, Any]:
        callback = context.get("tick")
        return callback() if callable(callback) else self.snapshot(context)

    def stop(self, context: Dict[str, Any]) -> Dict[str, Any]:
        callback = context.get("stop")
        return callback() if callable(callback) else {}

    def snapshot(self, context: Dict[str, Any]) -> Dict[str, Any]:
        callback = context.get("snapshot")
        return callback() if callable(callback) else dict(context.get("runtime") or {})


class SumoPerceptionPlugin(_StoreRuntimePlugin):
    def healthcheck(self) -> Dict[str, Any]:
        from app.sumo_runtime_stream import SumoRuntimeManager

        return {"ok": SumoRuntimeManager is not None, "message": "持续 SUMO 感知运行时已加载"}

    def start(self, context: Dict[str, Any]) -> Dict[str, Any]:
        store = context["store"]
        return store._start_sumo_sensor_task(
            int(context["task"]["id"]),
            context["task"],
            context.get("scene"),
            context["binding"],
        )


class StationPriorityPlugin(_StoreRuntimePlugin):
    def healthcheck(self) -> Dict[str, Any]:
        from app.station_priority_runtime_adapter import StationPriorityRuntimeManager

        asset_root = Path(__file__).resolve().parents[1] / "station_priority_assets" / "v3_03"
        ok = StationPriorityRuntimeManager is not None and asset_root.is_dir()
        return {"ok": ok, "message": "进出站保障 v3_03 运行时已加载" if ok else "进出站保障资产缺失"}

    def start(self, context: Dict[str, Any]) -> Dict[str, Any]:
        return context["store"]._start_station_priority_control_task(
            context["task"],
            context.get("scene"),
            context["binding"],
        )


class SectionPriorityPlugin(_StoreRuntimePlugin):
    def healthcheck(self) -> Dict[str, Any]:
        from app.section_priority_runtime_adapter import SectionPriorityRuntimeManager

        asset_root = Path(__file__).resolve().parents[1] / "section_priority_assets"
        ok = SectionPriorityRuntimeManager is not None and asset_root.is_dir()
        return {"ok": ok, "message": "区段保障持续运行时已加载" if ok else "区段保障资产缺失"}

    def start(self, context: Dict[str, Any]) -> Dict[str, Any]:
        return context["store"]._start_section_priority_control_task(
            context["task"],
            context.get("scene"),
            context["binding"],
        )
