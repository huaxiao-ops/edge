from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from perception_state.models import DispatchPlan, LaneState, SignalState, StationState, VehicleState


@dataclass
class ControllerConfig:
    on_time_min_s: float = 150.0
    on_time_max_s: float = 210.0
    target_headway_s: float = 180.0
    stable_required_s: float = 3.0
    base_dwell_s: float = 30.0
    hold_max_extra_total_s: float = 60.0
    hold_rolling_add_max_s: float = 30.0
    hold_min_execute_s: float = 5.0
    hold_command_lead_s: float = 6.0
    hold_w_headway: float = 1.0
    hold_w_duration: float = 0.04
    hold_w_follow: float = 0.15
    early_speed_min_mps: float = 4.17
    early_speed_max_mps: float = 6.94
    late_speed_min_mps: float = 8.33
    late_speed_max_mps: float = 11.11
    speed_grid_step_mps: float = 0.1
    speed_transition_duration_s: float = 6.0
    speed_min_command_interval_s: float = 10.0
    speed_min_execute_duration_s: float = 20.0
    speed_duration_factor: float = 1.5
    max_accel_mps2: float = 1.2
    max_decel_mps2: float = 1.5
    release_after_stopline: bool = True
    speed_w_headway: float = 1.0
    speed_w_speed: float = 0.3
    speed_w_accel: float = 0.5
    fixed_extension_s: float = 8.0
    max_extension_s: float = 8.0
    downstream_phase_reducible_s: float = 8.0
    request_lead_min_s: float = 12.0
    request_lead_max_s: float = 45.0
    green_countdown_no_request_s: float = 12.0
    clearance_buffer_s: float = 2.0
    margin_target_s: float = 2.5
    phase_match_required: bool = True
    late_w_margin: float = 1.0
    late_w_speed: float = 0.2
    late_w_accel: float = 0.3
    late_w_headway: float = 0.1
    sumo_junction_id: str = "J9"
    field_intersection_id: str = "J9"
    signal_transition_model: str = "next_cycle_offset_recovery"
    compensation_phase_ids: tuple[int, ...] = (0, 3, 6)
    compensation_reduction_s: tuple[float, ...] = (3.0, 3.0, 2.0)
    base_phase_durations_s: tuple[float, ...] = (65.0, 3.0, 2.0, 60.0, 3.0, 2.0, 23.0, 3.0, 2.0)
    sumo_phase_id: str = "phase_0"
    field_phase_id: str = "J9_priority_phase"
    sumo_stop_id: str = "v3_bs_8_5_j9_upstream_virtual"
    field_stop_id: str = "J9_upstream_virtual_stop"
    route_id: str = "v3_8_5_to_J9"
    direction_id: str = "edge_102_to_110"
    sampling_period_s: float = 1.0
    max_steps: int = 6000


@dataclass
class ControlContext:
    sim_time_s: float
    vehicles: dict[str, VehicleState]
    lane_state: LaneState | None
    signal_state: SignalState | None
    target_bus_ids: list[str]
    station_state: StationState | None = None
    dispatch_plans: dict[str, DispatchPlan] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


def load_controller_config(path: str | Path) -> ControllerConfig:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    flat: dict[str, Any] = {}
    headway = data.get("headway", {})
    flat.update(
        on_time_min_s=headway.get("on_time_min_s", 150.0),
        on_time_max_s=headway.get("on_time_max_s", 210.0),
        target_headway_s=headway.get("target_headway_s", 180.0),
        stable_required_s=headway.get("stable_required_s", 3.0),
    )
    hold = data.get("hold", {})
    flat.update(
        base_dwell_s=hold.get("base_dwell_s", 30.0),
        hold_max_extra_total_s=hold.get("max_extra_total_s", 60.0),
        hold_rolling_add_max_s=hold.get("rolling_add_max_s", 30.0),
        hold_min_execute_s=hold.get("min_execute_s", 5.0),
        hold_command_lead_s=hold.get("command_lead_s", 6.0),
        hold_w_headway=hold.get("weights_headway", 1.0),
        hold_w_duration=hold.get("weights_duration", 0.04),
        hold_w_follow=hold.get("weights_follow", 0.15),
    )
    speed = data.get("speed_guidance", {})
    flat.update(
        early_speed_min_mps=speed.get("early_min_mps", 4.17),
        early_speed_max_mps=speed.get("early_max_mps", 6.94),
        late_speed_min_mps=speed.get("late_min_mps", 8.33),
        late_speed_max_mps=speed.get("late_max_mps", 11.11),
        speed_grid_step_mps=speed.get("speed_grid_step_mps", 0.1),
        speed_transition_duration_s=speed.get("transition_duration_s", 6.0),
        speed_min_command_interval_s=speed.get("min_command_interval_s", 10.0),
        speed_min_execute_duration_s=speed.get("min_execute_duration_s", 20.0),
        speed_duration_factor=speed.get("duration_factor", 1.5),
        max_accel_mps2=speed.get("max_accel_mps2", 1.2),
        max_decel_mps2=speed.get("max_decel_mps2", 1.5),
        release_after_stopline=speed.get("release_after_stopline", True),
        speed_w_headway=speed.get("weights_headway", 1.0),
        speed_w_speed=speed.get("weights_speed", 0.3),
        speed_w_accel=speed.get("weights_accel", 0.5),
    )
    sig = data.get("signal_priority", {})
    flat.update(
        fixed_extension_s=sig.get("fixed_extension_s", 8.0),
        max_extension_s=sig.get("max_extension_s", 8.0),
        downstream_phase_reducible_s=sig.get("downstream_phase_reducible_s", 8.0),
        request_lead_min_s=sig.get("request_lead_min_s", 12.0),
        request_lead_max_s=sig.get("request_lead_max_s", 45.0),
        green_countdown_no_request_s=sig.get("green_countdown_no_request_s", 12.0),
        clearance_buffer_s=sig.get("clearance_buffer_s", 2.0),
        margin_target_s=sig.get("margin_target_s", 2.5),
        phase_match_required=sig.get("phase_match_required", True),
        late_w_margin=sig.get("weights_margin", 1.0),
        late_w_speed=sig.get("weights_speed", 0.2),
        late_w_accel=sig.get("weights_accel", 0.3),
        late_w_headway=sig.get("weights_headway", 0.1),
        sumo_junction_id=sig.get("sumo_junction_id", "J9"),
        field_intersection_id=sig.get("field_intersection_id", "J9"),
        signal_transition_model=sig.get("signal_transition_model", "next_cycle_offset_recovery"),
        compensation_phase_ids=tuple(int(v) for v in sig.get("compensation_phase_ids", [0, 3, 6])),
        compensation_reduction_s=tuple(float(v) for v in sig.get("compensation_reduction_s", [3.0, 3.0, 2.0])),
        base_phase_durations_s=tuple(float(v) for v in sig.get("base_phase_durations_s", [65.0, 3.0, 2.0, 60.0, 3.0, 2.0, 23.0, 3.0, 2.0])),
        sumo_phase_id=sig.get("sumo_phase_id", "phase_0"),
        field_phase_id=sig.get("field_phase_id", "J9_priority_phase"),
        sumo_stop_id=sig.get("sumo_stop_id", "v3_bs_8_5_j9_upstream_virtual"),
        field_stop_id=sig.get("field_stop_id", "J9_upstream_virtual_stop"),
        route_id=sig.get("route_id", "v3_8_5_to_J9"),
        direction_id=sig.get("direction_id", "edge_102_to_110"),
    )
    runtime = data.get("runtime", {})
    flat.update(sampling_period_s=runtime.get("sampling_period_s", 1.0), max_steps=int(runtime.get("max_steps", 6000)))
    return ControllerConfig(**flat)
