from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


def clean_dict(obj: Any) -> dict[str, Any]:
    return asdict(obj)


@dataclass
class DataQuality:
    quality: str = "observed"
    source: str = "unknown"
    source_timestamp_s: float | None = None
    data_age_s: float | None = None
    missing_fields: list[str] = field(default_factory=list)
    is_stale: bool = False
    required_fields_complete: bool = True
    data_stale: bool = False
    data_out_of_order: bool = False
    duplicate_record: bool = False
    vehicle_position_valid: bool = True
    speed_valid: bool = True
    lane_state_available: bool = True
    queue_observation_complete: bool = True
    signal_phase_available: bool = True
    signal_remaining_time_available: bool = True
    station_state_available: bool = True
    fallback_strategy_used: str = ""
    prediction_available: bool = True
    prediction_confidence: str = "medium"
    data_quality_reasons: list[str] = field(default_factory=list)


@dataclass
class VehicleState:
    sim_time_s: float
    bus_id: str
    sequence: int
    is_loaded: bool
    edge_id: str = ""
    lane_id: str = ""
    lane_position_m: float | None = None
    route_index: int | None = None
    position_m: float | None = None
    speed_mps: float | None = None
    acceleration_mps2: float | None = None
    speed_limit_mps: float = 13.89
    speed_history_mps: list[float] = field(default_factory=list)
    distance_to_upstream_stop_m: float | None = None
    distance_to_stopline_m: float | None = None
    distance_stopline_to_clearance_m: float = 10.0
    distance_clearance_to_downstream_stop_m: float = 50.0
    distance_to_downstream_stop_m: float | None = None
    vehicle_length_m: float = 12.0
    clearance_buffer_m: float = 3.0
    current_stage: str = "not_loaded"
    is_stopped: bool = False
    stop_reason: str = "none"
    planned_base_dwell_s: float = 30.0
    served_dwell_s: float = 0.0
    station_remaining_s: float = 0.0
    station_dwell_source: str = "not_applicable"
    station_dwell_stage: str = "not_loaded"
    upstream_stop_arrival_time_s: float | None = None
    upstream_stop_departure_time_s: float | None = None
    actual_stopline_time_s: float | None = None
    actual_clearance_time_s: float | None = None
    actual_downstream_arrival_s: float | None = None
    planned_departure_time_s: float | None = None
    data_quality: DataQuality = field(default_factory=DataQuality)


@dataclass
class LaneState:
    sim_time_s: float
    lane_key: str
    target_lane_id: str = ""
    vehicle_count: int | None = None
    halting_number: int | None = None
    mean_speed_mps: float | None = None
    moving_vehicle_speeds_mps: list[float] = field(default_factory=list)
    occupancy: float | None = None
    queue_length_m: float | None = None
    queue_vehicle_count: float | None = None
    queue_vehicle_count_ahead: float | None = None
    queue_length_ahead_m: float | None = None
    queue_observation_range_m: float | None = None
    queue_observation_complete: bool = False
    queue_source: str = "unavailable"
    queue_confidence: str = "low"
    data_quality: DataQuality = field(default_factory=DataQuality)


@dataclass
class SignalState:
    sim_time_s: float
    signal_id: str = "J9"
    current_phase: int | None = None
    phase_name: str = ""
    phase_state: str = ""
    remaining_phase_time_s: float | None = None
    cycle_time_s: float | None = None
    is_target_bus_phase: bool = False
    nominal_green_end_s: float | None = None
    target_phase_planned_green_s: float | None = None
    target_phase_max_green_s: float | None = None
    next_phase_planned_duration_s: float | None = None
    next_phase_min_duration_s: float | None = None
    countdown_active: bool = False
    same_cycle_priority_used: bool = False
    phase_locked: bool = False
    duty_control_active: bool = False
    offset_transition_active: bool = False
    feedback_extension_s: float | None = None
    delta_green_requested_s: float | None = 8.0
    max_extension_available_s: float | None = None
    next_phase_reducible_s: float | None = None
    supply_source: str = "unknown"
    data_quality: DataQuality = field(default_factory=DataQuality)


@dataclass
class StationState:
    sim_time_s: float
    upstream_stop_id: str
    downstream_stop_id: str
    upstream_base_dwell_s: float = 30.0
    downstream_base_dwell_s: float = 30.0
    data_quality: DataQuality = field(default_factory=DataQuality)


@dataclass
class DispatchPlan:
    bus_id: str
    planned_departure_time_s: float
    planned_stop_sequence: list[dict[str, Any]]
    base_dwell_time_s: float
    planned_headway_s: float
    plan_version: str
    source: str
    effective_time_s: float
    last_update_time_s: float


@dataclass
class PredictionConfig:
    bus_speed_window_s: int = 5
    lane_speed_window_s: int = 5
    bus_speed_weight: float = 0.7
    lane_speed_weight: float = 0.3
    v_min_mps: float = 2.0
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
    low_confidence_horizon_s: float = 60.0
    medium_confidence_horizon_s: float = 30.0
    eta_volatility_high_s: float = 20.0
    eta_volatility_medium_s: float = 10.0
    data_stale_threshold_s: float = 3.0
    queue_observation_range_m: float = 150.0
    queue_halting_speed_threshold_mps: float = 0.1
    max_extension_available_s: float = 8.0
    next_phase_reducible_s: float = 8.0


@dataclass
class PredictionResult:
    sim_time_s: float
    bus_id: str
    eta_upstream_stop_arrival_s: float | None
    eta_upstream_stop_departure_s: float | None
    eta_stopline_s: float | None
    eta_clearance_s: float | None
    eta_j9_downstream_stop_s: float | None
    route_time_to_upstream_s: float | None = None
    route_time_to_stopline_s: float | None = None
    estimated_crossing_time_s: float | None = None
    route_time_clearance_to_downstream_s: float | None = None
    planned_base_dwell_s: float = 30.0
    served_dwell_s: float = 0.0
    station_time_s: float = 0.0
    station_dwell_source: str = ""
    station_dwell_stage: str = ""
    signal_time_s: float = 0.0
    queue_time_s: float = 0.0
    queue_vehicle_count_ahead: float | None = None
    queue_length_ahead_m: float | None = None
    queue_observation_range_m: float | None = None
    queue_observation_complete: bool = False
    queue_source: str = ""
    queue_confidence: str = "low"
    effective_speed_mps: float | None = None
    effective_speed_source: str = ""
    confidence_level: str = "unavailable"
    confidence_reasons: list[str] = field(default_factory=list)
    missing_inputs: list[str] = field(default_factory=list)
    data_quality: DataQuality = field(default_factory=DataQuality)
    prediction_source: str = ""
    notes: str = ""


@dataclass
class HeadwayResult:
    sim_time_s: float
    pair_id: str
    front_bus_id: str
    rear_bus_id: str
    front_reference_time_s: float | None
    front_reference_source: str
    rear_eta_s: float | None
    predicted_headway_s: float | None
    predicted_status: str
    status_change_reason: str
    headway_margin_to_threshold_s: float | None = None
    near_threshold: bool = False
    classification_stable_duration_s: float | None = None
    classification_flip_count: int = 0
    prediction_confidence: str = "medium"
    confidence_reasons: list[str] = field(default_factory=list)
    instability_reasons: list[str] = field(default_factory=list)
    missing_inputs: list[str] = field(default_factory=list)


@dataclass
class SignalScenarioResult:
    sim_time_s: float
    pair_id: str
    bus_id: str
    nominal_green_end_s: float | None
    eta_clearance_no_extension_s: float | None
    can_clear_without_extension: bool
    delta_green_requested_s: float
    delta_green_fixed_s: float
    max_extension_available_s: float | None
    next_phase_reducible_s: float | None
    predicted_executable_extension_s: float
    extended_green_end_s: float | None
    eta_clearance_with_extension_s: float | None
    can_clear_with_extension: bool
    clearance_margin_s: float | None = None
    clearance_margin_category: str = "not_available"
    request_deadline_s: float | None = None
    countdown_active: bool = False
    theoretical_request: bool = False
    request_reason: str = ""
    signal_transition_model: str = ""
    supply_source: str = "unknown"
    action_type: str = "monitor_only"
    control_action_issued: bool = False
    actual_action: str = "monitor_only"
