from __future__ import annotations

from typing import Any

from .control_context import ControlContext


def build_control_context(perception_frame: dict[str, Any], target_bus_ids: list[str] | None = None, metadata: dict[str, Any] | None = None) -> ControlContext:
    """Build the control model input from a frame read from perceived_* tables."""

    merged_metadata = dict(perception_frame.get("metadata") or {})
    if metadata:
        merged_metadata.update(metadata)
    frame_target_ids = target_bus_ids or sorted(perception_frame.get("vehicles", {}).keys())
    return ControlContext(
        sim_time_s=float(perception_frame["sim_time_s"]),
        vehicles=perception_frame.get("vehicles", {}),
        lane_state=(perception_frame.get("lanes") or {}).get("j9_approach"),
        signal_state=perception_frame.get("signal"),
        target_bus_ids=frame_target_ids,
        station_state=perception_frame.get("station"),
        dispatch_plans=perception_frame.get("dispatch_plans", {}),
        metadata=merged_metadata,
    )
