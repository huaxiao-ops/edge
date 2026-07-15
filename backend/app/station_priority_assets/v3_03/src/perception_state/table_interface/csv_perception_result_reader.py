from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from perception_state.models import DataQuality, LaneState, SignalState, StationState, VehicleState

from .csv_perception_table_writer import PERCEIVED_TABLE_FIELDS


def _to_float(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    return float(value)


def _to_int(value: Any, default: int = 0) -> int:
    if value is None or value == "":
        return default
    return int(float(value))


def _to_bool(value: Any) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _sequence_from_bus_id(bus_id: str) -> int:
    try:
        return int(bus_id.rsplit("_", 1)[-1])
    except Exception:
        return 0


class CsvPerceptionResultReader:
    """Read perceived_* CSV tables and build control-ready perception frames."""

    def __init__(
        self,
        table_dir: str | Path,
        freshness_threshold_s: float = 2.0,
        timestamp_policy: str = "latest_not_after_current",
    ):
        self.table_dir = Path(table_dir)
        self.freshness_threshold_s = freshness_threshold_s
        self.timestamp_policy = timestamp_policy
        self.tables: dict[str, list[dict[str, str]]] = {name: [] for name in PERCEIVED_TABLE_FIELDS}
        self._headers: dict[str, list[str]] = {}
        self._positions: dict[str, int] = {}
        self.read_calls = 0
        self.rows_loaded_by_table: dict[str, int] = {name: 0 for name in PERCEIVED_TABLE_FIELDS}
        self.rows_selected_by_table: dict[str, int] = {name: 0 for name in PERCEIVED_TABLE_FIELDS}
        self.last_frame_timestamp_s: float | None = None

    def _load_new_rows(self, table_name: str) -> None:
        path = self.table_dir / f"{table_name}.csv"
        if not path.exists():
            return
        with path.open("r", newline="", encoding="utf-8-sig") as f:
            if table_name not in self._headers:
                header_line = f.readline()
                if not header_line:
                    return
                self._headers[table_name] = next(csv.reader([header_line]))
                self._positions[table_name] = f.tell()
            else:
                f.seek(self._positions[table_name])
            new_text = f.read()
            self._positions[table_name] = f.tell()
        if not new_text.strip():
            return
        reader = csv.DictReader(new_text.splitlines(), fieldnames=self._headers[table_name])
        rows = [row for row in reader if any((v or "").strip() for v in row.values())]
        self.tables[table_name].extend(rows)
        self.rows_loaded_by_table[table_name] += len(rows)

    def _load_all_new_rows(self) -> None:
        for table_name in PERCEIVED_TABLE_FIELDS:
            self._load_new_rows(table_name)

    def available_timestamps(self) -> list[float]:
        self._load_all_new_rows()
        stamps = {
            float(row["timestamp"])
            for table in ("perceived_motion_state", "perceived_signal_state")
            for row in self.tables.get(table, [])
            if row.get("timestamp") not in {None, ""}
        }
        return sorted(stamps)

    def target_bus_ids(self) -> list[str]:
        self._load_new_rows("perceived_object_state")
        ids = {row["bus_id"] for row in self.tables.get("perceived_object_state", []) if row.get("object_type") == "bus" and row.get("bus_id")}
        return sorted(ids)

    def read_latest(self, timestamp: float, target_bus_ids: list[str] | None = None) -> dict[str, Any]:
        self._load_all_new_rows()
        frame_ts = self._latest_timestamp("perceived_motion_state", timestamp)
        if frame_ts is None:
            raise RuntimeError(f"No perceived_motion_state rows available at or before {timestamp}")
        freshness_s = timestamp - frame_ts
        if freshness_s > self.freshness_threshold_s:
            raise RuntimeError(f"Perception motion table is stale: requested={timestamp}, latest={frame_ts}, age={freshness_s}")

        motion_rows = self._rows_at("perceived_motion_state", frame_ts)
        if target_bus_ids:
            wanted = set(target_bus_ids)
            motion_rows = [row for row in motion_rows if row.get("bus_id") in wanted]
        lane_rows = self._latest_rows("perceived_lane_state", timestamp)
        signal_rows = self._latest_rows("perceived_signal_state", timestamp)
        event_rows = [row for row in self.tables.get("perceived_event", []) if _to_float(row.get("timestamp"), -1.0) <= timestamp]

        selected = {
            "perceived_motion_state": len(motion_rows),
            "perceived_lane_state": len(lane_rows),
            "perceived_signal_state": len(signal_rows),
            "perceived_event": len(event_rows),
            "perceived_object_state": len(self.tables.get("perceived_object_state", [])),
        }
        for table, count in selected.items():
            self.rows_selected_by_table[table] = self.rows_selected_by_table.get(table, 0) + count

        vehicles = {row["bus_id"]: self._vehicle_from_row(row, event_rows) for row in motion_rows}
        lane = self._lane_from_row(lane_rows[0]) if lane_rows else None
        signal = self._signal_from_row(signal_rows[0]) if signal_rows else None
        self.read_calls += 1
        self.last_frame_timestamp_s = frame_ts
        return {
            "sim_time_s": frame_ts,
            "vehicles": vehicles,
            "lanes": {"j9_approach": lane} if lane else {},
            "signal": signal,
            "station": StationState(frame_ts, "J9_upstream_virtual_stop", "J9_downstream_virtual_stop"),
            "dispatch_plans": {},
            "metadata": {
                "source": "perception_tables",
                "table_dir": str(self.table_dir),
                "requested_timestamp_s": timestamp,
                "frame_timestamp_s": frame_ts,
                "freshness_s": freshness_s,
                "selected_rows": selected,
                "rows_loaded_by_table": dict(self.rows_loaded_by_table),
            },
        }

    def _latest_timestamp(self, table_name: str, timestamp: float) -> float | None:
        stamps = [
            float(row["timestamp"])
            for row in self.tables.get(table_name, [])
            if row.get("timestamp") not in {None, ""} and float(row["timestamp"]) <= timestamp
        ]
        if not stamps:
            return None
        if self.timestamp_policy != "latest_not_after_current":
            raise RuntimeError(f"Unsupported timestamp_policy: {self.timestamp_policy}")
        return max(stamps)

    def _rows_at(self, table_name: str, timestamp: float) -> list[dict[str, str]]:
        return [row for row in self.tables.get(table_name, []) if _to_float(row.get("timestamp")) == timestamp]

    def _latest_rows(self, table_name: str, timestamp: float) -> list[dict[str, str]]:
        latest = self._latest_timestamp(table_name, timestamp)
        return [] if latest is None else self._rows_at(table_name, latest)

    def _vehicle_from_row(self, row: dict[str, str], events: list[dict[str, str]]) -> VehicleState:
        bus_id = row["bus_id"]
        ev = [e for e in events if e.get("bus_id") == bus_id]
        latest = {e.get("event_type"): _to_float(e.get("timestamp")) for e in ev}
        timestamp = float(row["timestamp"])
        dist_up = _to_float(row.get("distance_to_upstream_stop_m"))
        dist_stopline = _to_float(row.get("distance_to_j9_stopline_m"))
        dist_clearance = _to_float(row.get("distance_to_j9_clearance_m"))
        dist_down = _to_float(row.get("distance_to_downstream_stop_m"))
        explicit_stage = row.get("current_stage") or ""
        if explicit_stage:
            stage = explicit_stage
        elif not _to_bool(row.get("online_status", "true")):
            stage = "not_loaded"
        elif latest.get("arrive_downstream_stop") is not None:
            stage = "arrived_j9_downstream_stop"
        elif latest.get("clear_j9") is not None:
            stage = "between_clearance_and_downstream_stop"
        elif latest.get("reach_stopline") is not None:
            stage = "inside_j9_conflict_area"
        elif latest.get("leave_upstream_stop") is not None:
            stage = "between_upstream_and_j9_stopline"
        elif latest.get("enter_upstream_stop") is not None or (dist_up is not None and dist_up <= 0.1):
            stage = "at_upstream_stop"
        else:
            stage = "before_upstream_stop"
        served = _to_float(row.get("served_dwell_s"), 0.0) or 0.0
        station_remaining = _to_float(row.get("station_remaining_s"))
        if station_remaining is None:
            station_remaining = 0.0 if stage not in {"before_upstream_stop", "at_upstream_stop"} else max(30.0 - served, 0.0)
        speed = _to_float(row.get("speed_mps"), 0.0)
        is_loaded = _to_bool(row.get("online_status", "true"))
        return VehicleState(
            sim_time_s=timestamp,
            bus_id=bus_id,
            sequence=_to_int(row.get("sequence"), _sequence_from_bus_id(bus_id)),
            is_loaded=is_loaded,
            edge_id=row.get("map_matched_edge_id", ""),
            lane_id=row.get("map_matched_lane_id", ""),
            position_m=_to_float(row.get("route_position_m")),
            speed_mps=speed,
            acceleration_mps2=_to_float(row.get("acceleration_mps2"), 0.0),
            speed_history_mps=[speed or 0.0],
            distance_to_upstream_stop_m=dist_up,
            distance_to_stopline_m=dist_stopline,
            distance_stopline_to_clearance_m=max((dist_clearance or 0.0) - (dist_stopline or 0.0), 0.0),
            distance_clearance_to_downstream_stop_m=max((dist_down or 0.0) - (dist_clearance or 0.0), 0.0),
            distance_to_downstream_stop_m=dist_down,
            current_stage=stage,
            is_stopped=(speed or 0.0) <= 0.1,
            stop_reason="station" if stage == "at_upstream_stop" else "none",
            served_dwell_s=served,
            station_remaining_s=station_remaining,
            station_dwell_source="perceived_event_or_motion_table",
            station_dwell_stage=stage,
            upstream_stop_arrival_time_s=latest.get("enter_upstream_stop"),
            upstream_stop_departure_time_s=latest.get("leave_upstream_stop"),
            actual_stopline_time_s=latest.get("reach_stopline"),
            actual_clearance_time_s=latest.get("clear_j9"),
            actual_downstream_arrival_s=latest.get("arrive_downstream_stop"),
            planned_departure_time_s=_to_float(row.get("planned_departure_time_s")),
            data_quality=DataQuality(quality=row.get("data_quality", "observed"), source="perception_table", source_timestamp_s=timestamp, data_age_s=0.0),
        )

    def _lane_from_row(self, row: dict[str, str]) -> LaneState:
        timestamp = float(row["timestamp"])
        speed = _to_float(row.get("moving_speed_median_mps")) or _to_float(row.get("mean_speed_mps")) or 0.0
        return LaneState(
            sim_time_s=timestamp,
            lane_key="j9_approach",
            target_lane_id=row.get("lane_id", ""),
            vehicle_count=_to_int(row.get("vehicle_count")),
            halting_number=_to_int(row.get("halting_number")),
            mean_speed_mps=_to_float(row.get("mean_speed_mps")),
            moving_vehicle_speeds_mps=[speed],
            queue_vehicle_count=_to_float(row.get("queue_vehicle_count"), 0.0),
            queue_length_m=_to_float(row.get("queue_length_m"), 0.0),
            queue_vehicle_count_ahead=_to_float(row.get("front_queue_vehicle_count_for_bus"), 0.0),
            queue_observation_complete=True,
            queue_source="perception_table",
            queue_confidence="medium",
            data_quality=DataQuality(quality=row.get("data_quality", "observed"), source="perception_table", source_timestamp_s=timestamp, data_age_s=0.0),
        )

    def _signal_from_row(self, row: dict[str, str]) -> SignalState:
        timestamp = float(row["timestamp"])
        phase_raw = row.get("current_phase_id", "")
        try:
            phase = int(float(phase_raw))
        except Exception:
            phase = None
        remaining = _to_float(row.get("phase_remaining_time_s"), 0.0)
        nominal = _to_float(row.get("nominal_green_end_s"))
        explicit_target = row.get("is_target_bus_phase")
        if explicit_target not in {None, ""}:
            is_target = _to_bool(explicit_target)
        else:
            is_target = phase == 0
        return SignalState(
            sim_time_s=timestamp,
            signal_id=row.get("intersection_id", "J9"),
            current_phase=phase,
            phase_name=f"phase_{phase}" if phase is not None else phase_raw,
            phase_state=row.get("current_signal_state", ""),
            remaining_phase_time_s=remaining,
            cycle_time_s=_to_float(row.get("cycle_length_s"), 90.0),
            is_target_bus_phase=is_target,
            nominal_green_end_s=nominal,
            countdown_active=_to_bool(row.get("countdown_state", "false")),
            same_cycle_priority_used=_to_bool(row.get("same_cycle_priority_used", "false")),
            offset_transition_active=_to_bool(row.get("offset_transition_active", "false")),
            feedback_extension_s=_to_float(row.get("feedback_extension_s")),
            time_to_next_priority_green_s=_to_float(row.get("time_to_next_priority_green_s")),
            signal_supply_state=row.get("signal_supply_state") or "NORMAL",
            delta_green_requested_s=8.0,
            max_extension_available_s=_to_float(row.get("max_green_remaining_s"), 8.0),
            next_phase_reducible_s=_to_float(row.get("next_phase_reducible_s"), 8.0),
            supply_source="perception_table_signal_state",
            data_quality=DataQuality(quality="observed", source="perception_table", source_timestamp_s=timestamp, data_age_s=0.0),
        )
