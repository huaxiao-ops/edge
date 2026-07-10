from __future__ import annotations


REQUIRED_TABLE_FIELDS: dict[str, list[str]] = {
    "scene_config": ["scene_id", "scene_name", "environment_type", "route_id", "intersection_id", "active_flag"],
    "perception_task": ["task_id", "scene_id", "task_type", "output_table_name", "status", "last_update_time", "health_status"],
    "perceived_object_state": ["scene_id", "timestamp", "object_id", "object_type", "bus_id", "route_id", "online_status", "source_task_id"],
    "perceived_motion_state": ["scene_id", "timestamp", "object_id", "bus_id", "route_position_m", "speed_mps", "distance_to_upstream_stop_m", "distance_to_j9_stopline_m", "distance_to_downstream_stop_m", "data_quality", "source_task_id"],
    "perceived_lane_state": ["scene_id", "timestamp", "lane_id", "mean_speed_mps", "vehicle_count", "halting_number", "queue_vehicle_count", "source_task_id"],
    "perceived_event": ["scene_id", "timestamp", "event_id", "bus_id", "event_type", "event_confidence", "source_task_id"],
    "perceived_signal_state": ["scene_id", "timestamp", "intersection_id", "current_phase_id", "phase_remaining_time_s", "nominal_green_end_s", "priority_phase_id", "source_task_id"],
    "control_task_config": ["control_task_id", "scene_id", "control_model_name", "required_motion_table", "required_signal_table", "sampling_interval_s", "status"],
}

