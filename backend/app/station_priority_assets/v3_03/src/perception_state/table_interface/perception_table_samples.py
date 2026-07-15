from __future__ import annotations

import csv
from pathlib import Path


def write_sample_tables(out_dir: str | Path) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    def write(name: str, rows: list[dict]) -> None:
        with (out / f"{name}.csv").open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    write("scene_config", [{"scene_id": "scene_j9_v3_03", "scene_name": "J9进出站保障", "environment_type": "table_replay", "route_id": "v3_8_5_to_J9", "intersection_id": "J9", "upstream_stop_id": "J9_upstream_virtual_stop", "downstream_stop_id": "J9_downstream_virtual_stop", "data_source_type": "CSV_TABLE", "active_flag": "true", "create_time": "2026-07-02", "update_time": "2026-07-02"}])
    write("perception_task", [{"task_id": "pt_motion_001", "scene_id": "scene_j9_v3_03", "task_type": "motion_perception", "algorithm_name": "table_sample", "data_source_id": "csv", "output_table_name": "perceived_motion_state", "status": "running", "start_time": "0", "last_update_time": "100", "health_status": "healthy"}])
    buses = ["v3_target_bus_01", "v3_target_bus_02", "v3_target_bus_03"]
    write("perceived_object_state", [{"scene_id": "scene_j9_v3_03", "timestamp": "100", "object_id": b, "object_type": "bus", "bus_id": b, "obu_id": b.replace("bus", "obu"), "device_id": "", "route_id": "v3_8_5_to_J9", "direction_id": "edge_102_to_110", "online_status": "true", "confidence": "0.99", "source_task_id": "pt_motion_001"} for b in buses])
    motion_rows = []
    for t in [100.0, 101.0, 102.0]:
        motion_rows.extend([
            {"scene_id": "scene_j9_v3_03", "timestamp": t, "object_id": buses[0], "bus_id": buses[0], "longitude": "", "latitude": "", "map_matched_edge_id": "110", "map_matched_lane_id": "110_0", "route_position_m": 1200 + t, "speed_mps": 8.3, "acceleration_mps2": 0.0, "heading_deg": 0, "distance_to_upstream_stop_m": 0, "distance_to_j9_stopline_m": 0, "distance_to_j9_clearance_m": 0, "distance_to_downstream_stop_m": max(0, 60 - (t - 100) * 8.3), "served_dwell_s": 30, "data_quality": "observed", "source_task_id": "pt_motion_001"},
            {"scene_id": "scene_j9_v3_03", "timestamp": t, "object_id": buses[1], "bus_id": buses[1], "longitude": "", "latitude": "", "map_matched_edge_id": "41", "map_matched_lane_id": "41_0", "route_position_m": 500 + t, "speed_mps": 0.0, "acceleration_mps2": 0.0, "heading_deg": 0, "distance_to_upstream_stop_m": 0, "distance_to_j9_stopline_m": 130, "distance_to_j9_clearance_m": 142, "distance_to_downstream_stop_m": 192, "served_dwell_s": 28 + (t - 100), "data_quality": "observed", "source_task_id": "pt_motion_001"},
            {"scene_id": "scene_j9_v3_03", "timestamp": t, "object_id": buses[2], "bus_id": buses[2], "longitude": "", "latitude": "", "map_matched_edge_id": "107", "map_matched_lane_id": "107_0", "route_position_m": 650 + t, "speed_mps": 7.5, "acceleration_mps2": 0.0, "heading_deg": 0, "distance_to_upstream_stop_m": 0, "distance_to_j9_stopline_m": 240, "distance_to_j9_clearance_m": 252, "distance_to_downstream_stop_m": 302, "served_dwell_s": 30, "data_quality": "observed", "source_task_id": "pt_motion_001"},
        ])
    write("perceived_motion_state", motion_rows)
    write("perceived_lane_state", [{"scene_id": "scene_j9_v3_03", "timestamp": t, "lane_id": "j9_approach", "mean_speed_mps": 8.0, "moving_speed_median_mps": 8.0, "vehicle_count": 5, "halting_number": 0, "queue_vehicle_count": 0, "queue_length_m": 0, "front_queue_vehicle_count_for_bus": 0, "data_quality": "observed", "source_task_id": "pt_lane_001"} for t in [100.0, 101.0, 102.0]])
    write("perceived_event", [
        {"scene_id": "scene_j9_v3_03", "timestamp": 40, "event_id": "e1", "object_id": buses[0], "bus_id": buses[0], "event_type": "arrive_downstream_stop", "event_position": "J9_downstream", "event_confidence": 1.0, "source_task_id": "pt_event_001"},
        {"scene_id": "scene_j9_v3_03", "timestamp": 70, "event_id": "e2", "object_id": buses[1], "bus_id": buses[1], "event_type": "enter_upstream_stop", "event_position": "J9_upstream", "event_confidence": 1.0, "source_task_id": "pt_event_001"},
        {"scene_id": "scene_j9_v3_03", "timestamp": 20, "event_id": "e3", "object_id": buses[2], "bus_id": buses[2], "event_type": "leave_upstream_stop", "event_position": "J9_upstream", "event_confidence": 1.0, "source_task_id": "pt_event_001"},
    ])
    write("perceived_signal_state", [{"scene_id": "scene_j9_v3_03", "timestamp": t, "intersection_id": "J9", "current_phase_id": "0", "current_signal_state": "GGGGGGrrrrrrr", "phase_elapsed_time_s": 30, "phase_remaining_time_s": 35, "nominal_green_end_s": t + 35, "cycle_position_s": 30, "cycle_length_s": 163, "countdown_state": "false", "priority_phase_id": "J9_priority_phase", "is_target_bus_phase": "true", "max_green_remaining_s": 8, "min_green_constraints": "{}", "locked_or_special_control_flag": "false", "next_phase_reducible_s": 8, "offset_transition_active": "false", "same_cycle_priority_used": "false", "feedback_extension_s": "", "time_to_next_priority_green_s": 0, "signal_supply_state": "NORMAL", "source_task_id": "pt_signal_001"} for t in [100.0, 101.0, 102.0]])
    write("control_task_config", [{"control_task_id": "ct_v3_03", "scene_id": "scene_j9_v3_03", "control_model_name": "bus_priority_online_controller_v3_03", "required_object_table": "perceived_object_state", "required_motion_table": "perceived_motion_state", "required_lane_table": "perceived_lane_state", "required_event_table": "perceived_event", "required_signal_table": "perceived_signal_state", "sampling_interval_s": 1, "status": "running", "start_time": 100, "last_update_time": 102}])
