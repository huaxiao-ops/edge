from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from perception_state.models import LaneState, SignalState, VehicleState


PERCEIVED_TABLE_FIELDS: dict[str, list[str]] = {
    "perceived_object_state": [
        "scene_id",
        "timestamp",
        "object_id",
        "object_type",
        "bus_id",
        "obu_id",
        "device_id",
        "route_id",
        "direction_id",
        "online_status",
        "confidence",
        "source_task_id",
        "sequence",
    ],
    "perceived_motion_state": [
        "scene_id",
        "timestamp",
        "object_id",
        "bus_id",
        "longitude",
        "latitude",
        "map_matched_edge_id",
        "map_matched_lane_id",
        "route_position_m",
        "speed_mps",
        "acceleration_mps2",
        "heading_deg",
        "distance_to_upstream_stop_m",
        "distance_to_j9_stopline_m",
        "distance_to_j9_clearance_m",
        "distance_to_downstream_stop_m",
        "served_dwell_s",
        "station_remaining_s",
        "current_stage",
        "planned_departure_time_s",
        "online_status",
        "data_quality",
        "source_task_id",
        "sequence",
    ],
    "perceived_lane_state": [
        "scene_id",
        "timestamp",
        "lane_id",
        "mean_speed_mps",
        "moving_speed_median_mps",
        "vehicle_count",
        "halting_number",
        "queue_vehicle_count",
        "queue_length_m",
        "front_queue_vehicle_count_for_bus",
        "data_quality",
        "source_task_id",
    ],
    "perceived_event": [
        "scene_id",
        "timestamp",
        "event_id",
        "object_id",
        "bus_id",
        "event_type",
        "event_position",
        "event_confidence",
        "source_task_id",
    ],
    "perceived_signal_state": [
        "scene_id",
        "timestamp",
        "intersection_id",
        "current_phase_id",
        "current_signal_state",
        "phase_elapsed_time_s",
        "phase_remaining_time_s",
        "nominal_green_end_s",
        "cycle_position_s",
        "cycle_length_s",
        "countdown_state",
        "priority_phase_id",
        "is_target_bus_phase",
        "max_green_remaining_s",
        "min_green_constraints",
        "locked_or_special_control_flag",
        "next_phase_reducible_s",
        "offset_transition_active",
        "same_cycle_priority_used",
        "feedback_extension_s",
        "time_to_next_priority_green_s",
        "signal_supply_state",
        "source_task_id",
    ],
}


def _cell(value: Any) -> Any:
    return "" if value is None else value


def _median_or_mean(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(float(v) for v in values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


class CsvPerceptionTableWriter:
    """Write canonical perception snapshots into platform-like perceived_* CSV tables."""

    def __init__(
        self,
        table_dir: str | Path,
        scene_id: str = "scene_j9_v3_03",
        route_id: str = "v3_8_5_to_J9",
        direction_id: str = "edge_102_to_110",
        priority_phase_id: str = "J9_priority_phase",
    ):
        self.table_dir = Path(table_dir)
        self.table_dir.mkdir(parents=True, exist_ok=True)
        self.scene_id = scene_id
        self.route_id = route_id
        self.direction_id = direction_id
        self.priority_phase_id = priority_phase_id
        self._written_events: set[str] = set()
        self.rows_written: dict[str, int] = {name: 0 for name in PERCEIVED_TABLE_FIELDS}
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        for table_name, fields in PERCEIVED_TABLE_FIELDS.items():
            path = self.table_dir / f"{table_name}.csv"
            if not path.exists() or path.stat().st_size == 0:
                with path.open("w", newline="", encoding="utf-8-sig") as f:
                    csv.DictWriter(f, fieldnames=fields).writeheader()

    def _append_rows(self, table_name: str, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        fields = PERCEIVED_TABLE_FIELDS[table_name]
        with (self.table_dir / f"{table_name}.csv").open("a", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            writer.writerows(rows)
        self.rows_written[table_name] += len(rows)

    def write_snapshot(self, timestamp: float, snapshot: dict[str, Any]) -> dict[str, int]:
        vehicles = list((snapshot.get("vehicles") or {}).values())
        lanes = snapshot.get("lanes") or {}
        signal = snapshot.get("signal")

        rows_by_table = {
            "perceived_object_state": self._object_rows(timestamp, vehicles),
            "perceived_motion_state": self._motion_rows(timestamp, vehicles),
            "perceived_lane_state": self._lane_rows(timestamp, lanes),
            "perceived_event": self._event_rows(timestamp, vehicles),
            "perceived_signal_state": self._signal_rows(timestamp, signal),
        }
        for table_name, rows in rows_by_table.items():
            self._append_rows(table_name, rows)
        return {name: len(rows) for name, rows in rows_by_table.items()}

    def _object_rows(self, timestamp: float, vehicles: list[VehicleState]) -> list[dict[str, Any]]:
        rows = []
        for vehicle in vehicles:
            rows.append(
                {
                    "scene_id": self.scene_id,
                    "timestamp": timestamp,
                    "object_id": vehicle.bus_id,
                    "object_type": "bus",
                    "bus_id": vehicle.bus_id,
                    "obu_id": vehicle.bus_id.replace("bus", "obu"),
                    "device_id": "",
                    "route_id": self.route_id,
                    "direction_id": self.direction_id,
                    "online_status": str(bool(vehicle.is_loaded)).lower(),
                    "confidence": 1.0 if vehicle.is_loaded else 0.0,
                    "source_task_id": "sumo_perception_adapter",
                    "sequence": vehicle.sequence,
                }
            )
        return rows

    def _motion_rows(self, timestamp: float, vehicles: list[VehicleState]) -> list[dict[str, Any]]:
        rows = []
        for vehicle in vehicles:
            distance_to_clearance = None
            if vehicle.distance_to_stopline_m is not None:
                distance_to_clearance = max(
                    vehicle.distance_to_stopline_m + vehicle.vehicle_length_m + vehicle.clearance_buffer_m,
                    0.0,
                )
            rows.append(
                {
                    "scene_id": self.scene_id,
                    "timestamp": timestamp,
                    "object_id": vehicle.bus_id,
                    "bus_id": vehicle.bus_id,
                    "longitude": "",
                    "latitude": "",
                    "map_matched_edge_id": vehicle.edge_id,
                    "map_matched_lane_id": vehicle.lane_id,
                    "route_position_m": _cell(vehicle.position_m),
                    "speed_mps": _cell(vehicle.speed_mps if vehicle.speed_mps is not None else 0.0),
                    "acceleration_mps2": _cell(vehicle.acceleration_mps2 if vehicle.acceleration_mps2 is not None else 0.0),
                    "heading_deg": "",
                    "distance_to_upstream_stop_m": _cell(vehicle.distance_to_upstream_stop_m),
                    "distance_to_j9_stopline_m": _cell(vehicle.distance_to_stopline_m),
                    "distance_to_j9_clearance_m": _cell(distance_to_clearance),
                    "distance_to_downstream_stop_m": _cell(vehicle.distance_to_downstream_stop_m),
                    "served_dwell_s": vehicle.served_dwell_s,
                    "station_remaining_s": vehicle.station_remaining_s,
                    "current_stage": vehicle.current_stage,
                    "planned_departure_time_s": _cell(vehicle.planned_departure_time_s),
                    "online_status": str(bool(vehicle.is_loaded)).lower(),
                    "data_quality": vehicle.data_quality.quality,
                    "source_task_id": "sumo_perception_adapter",
                    "sequence": vehicle.sequence,
                }
            )
        return rows

    def _lane_rows(self, timestamp: float, lanes: dict[str, LaneState]) -> list[dict[str, Any]]:
        rows = []
        for lane_key, lane in lanes.items():
            rows.append(
                {
                    "scene_id": self.scene_id,
                    "timestamp": timestamp,
                    "lane_id": lane.target_lane_id or lane_key,
                    "mean_speed_mps": _cell(lane.mean_speed_mps),
                    "moving_speed_median_mps": _cell(_median_or_mean(lane.moving_vehicle_speeds_mps)),
                    "vehicle_count": _cell(lane.vehicle_count),
                    "halting_number": _cell(lane.halting_number),
                    "queue_vehicle_count": _cell(lane.queue_vehicle_count),
                    "queue_length_m": _cell(lane.queue_length_m),
                    "front_queue_vehicle_count_for_bus": _cell(lane.queue_vehicle_count_ahead),
                    "data_quality": lane.data_quality.quality,
                    "source_task_id": "sumo_perception_adapter",
                }
            )
        return rows

    def _event_rows(self, timestamp: float, vehicles: list[VehicleState]) -> list[dict[str, Any]]:
        event_specs = [
            ("enter_upstream_stop", "upstream_stop_arrival_time_s", "J9_upstream_virtual_stop"),
            ("leave_upstream_stop", "upstream_stop_departure_time_s", "J9_upstream_virtual_stop"),
            ("reach_stopline", "actual_stopline_time_s", "J9_stopline"),
            ("clear_j9", "actual_clearance_time_s", "J9_clearance"),
            ("arrive_downstream_stop", "actual_downstream_arrival_s", "J9_downstream_virtual_stop"),
        ]
        rows = []
        for vehicle in vehicles:
            for event_type, attr, position in event_specs:
                event_time = getattr(vehicle, attr)
                if event_time is None or event_time > timestamp:
                    continue
                event_id = f"{vehicle.bus_id}:{event_type}:{event_time:.3f}"
                if event_id in self._written_events:
                    continue
                self._written_events.add(event_id)
                rows.append(
                    {
                        "scene_id": self.scene_id,
                        "timestamp": event_time,
                        "event_id": event_id,
                        "object_id": vehicle.bus_id,
                        "bus_id": vehicle.bus_id,
                        "event_type": event_type,
                        "event_position": position,
                        "event_confidence": 1.0,
                        "source_task_id": "sumo_perception_adapter",
                    }
                )
        return rows

    def _signal_rows(self, timestamp: float, signal: SignalState | None) -> list[dict[str, Any]]:
        if signal is None:
            return []
        return [
            {
                "scene_id": self.scene_id,
                "timestamp": timestamp,
                "intersection_id": signal.signal_id,
                "current_phase_id": _cell(signal.current_phase),
                "current_signal_state": signal.phase_state,
                "phase_elapsed_time_s": "",
                "phase_remaining_time_s": _cell(signal.remaining_phase_time_s),
                "nominal_green_end_s": _cell(signal.nominal_green_end_s),
                "cycle_position_s": "",
                "cycle_length_s": _cell(signal.cycle_time_s),
                "countdown_state": str(bool(signal.countdown_active)).lower(),
                "priority_phase_id": self.priority_phase_id,
                "is_target_bus_phase": str(bool(signal.is_target_bus_phase)).lower(),
                "max_green_remaining_s": _cell(signal.max_extension_available_s),
                "min_green_constraints": "{}",
                "locked_or_special_control_flag": str(bool(signal.phase_locked or signal.duty_control_active)).lower(),
                "next_phase_reducible_s": _cell(signal.next_phase_reducible_s),
                "offset_transition_active": str(bool(signal.offset_transition_active)).lower(),
                "same_cycle_priority_used": str(bool(signal.same_cycle_priority_used)).lower(),
                "feedback_extension_s": _cell(signal.feedback_extension_s),
                "time_to_next_priority_green_s": _cell(signal.time_to_next_priority_green_s),
                "signal_supply_state": signal.signal_supply_state,
                "source_task_id": "sumo_perception_adapter",
            }
        ]
