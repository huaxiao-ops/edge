from __future__ import annotations

from dataclasses import dataclass


@dataclass
class PredictionConfig:
    bus_speed_window_s: int = 5
    lane_speed_window_s: int = 5
    bus_speed_weight: float = 0.7
    lane_speed_weight: float = 0.3
    v_min_mps: float = 2.0
    v_min_clear_mps: float = 2.0
    extra_clear_distance_m: float = 0.0
    clear_buffer_m: float = 0.0
    queue_delay_per_vehicle_s: float = 2.0
    queue_delay_cap_s: float = 60.0
    startup_lost_time_s: float = 2.0
    discharge_rate_veh_per_s: float = 0.5
    average_vehicle_length_m: float = 6.0
    average_stopped_gap_m: float = 2.0
    delta_green_fixed_s: float = 8.0
    green_countdown_s: float = 10.0
    request_lead_time_s: float = 12.0
    signal_transition_model: str = "same_cycle_next_phase_reduction"
    on_time_min_s: float = 150.0
    on_time_max_s: float = 210.0
    planned_headway_s: float = 180.0
    planned_base_dwell_s: float = 30.0
    near_threshold_margin_s: float = 10.0
    data_stale_threshold_s: float = 3.0
    queue_observation_range_m: float = 150.0
    queue_halting_speed_threshold_mps: float = 0.1
    max_extension_available_s: float = 8.0
    next_phase_reducible_s: float = 8.0

