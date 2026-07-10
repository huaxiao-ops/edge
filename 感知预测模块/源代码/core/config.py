from __future__ import annotations

from pathlib import Path

from .models import PredictionConfig


def default_config() -> PredictionConfig:
    return PredictionConfig()


def write_config_yaml(path: Path, cfg: PredictionConfig) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        "prediction:",
        f"  bus_speed_window_s: {cfg.bus_speed_window_s}",
        f"  lane_speed_window_s: {cfg.lane_speed_window_s}",
        f"  bus_speed_weight: {cfg.bus_speed_weight}",
        f"  lane_speed_weight: {cfg.lane_speed_weight}",
        f"  v_min_mps: {cfg.v_min_mps}",
        f"  queue_delay_per_vehicle_s: {cfg.queue_delay_per_vehicle_s}",
        f"  queue_delay_cap_s: {cfg.queue_delay_cap_s}",
        f"  startup_lost_time_s: {cfg.startup_lost_time_s}",
        f"  discharge_rate_veh_per_s: {cfg.discharge_rate_veh_per_s}",
        f"  average_vehicle_length_m: {cfg.average_vehicle_length_m}",
        f"  average_stopped_gap_m: {cfg.average_stopped_gap_m}",
        f"  planned_base_dwell_s: {cfg.planned_base_dwell_s}",
        f"  near_threshold_margin_s: {cfg.near_threshold_margin_s}",
        f"  low_confidence_horizon_s: {cfg.low_confidence_horizon_s}",
        f"  medium_confidence_horizon_s: {cfg.medium_confidence_horizon_s}",
        f"  eta_volatility_high_s: {cfg.eta_volatility_high_s}",
        f"  eta_volatility_medium_s: {cfg.eta_volatility_medium_s}",
        f"  data_stale_threshold_s: {cfg.data_stale_threshold_s}",
        f"  queue_observation_range_m: {cfg.queue_observation_range_m}",
        f"  queue_halting_speed_threshold_mps: {cfg.queue_halting_speed_threshold_mps}",
        "signal_priority:",
        f"  delta_green_requested_s: {cfg.delta_green_fixed_s}",
        f"  delta_green_fixed_s: {cfg.delta_green_fixed_s}",
        f"  max_extension_available_s: {cfg.max_extension_available_s}",
        f"  next_phase_reducible_s: {cfg.next_phase_reducible_s}",
        f"  green_countdown_s: {cfg.green_countdown_s}",
        f"  request_lead_time_s: {cfg.request_lead_time_s}",
        f"  signal_transition_model: {cfg.signal_transition_model}",
        "headway:",
        f"  planned_headway_s: {cfg.planned_headway_s}",
        f"  on_time_min_s: {cfg.on_time_min_s}",
        f"  on_time_max_s: {cfg.on_time_max_s}",
    ]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
