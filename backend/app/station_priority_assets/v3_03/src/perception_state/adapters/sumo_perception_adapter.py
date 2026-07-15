from __future__ import annotations

import os
import shutil
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict, deque
from pathlib import Path

SUMO_BIN = Path(os.environ.get("SUMO_BINARY", r"C:\lyb\sumo\bin\sumo.exe"))
SUMO_TOOLS = Path(os.environ.get("SUMO_HOME", r"C:\lyb\sumo")) / "tools"
if str(SUMO_TOOLS) not in sys.path:
    sys.path.append(str(SUMO_TOOLS))

import traci  # type: ignore  # noqa: E402

from perception_state.models import DataQuality, LaneState, SignalState, VehicleState


class SumoPerceptionAdapter:
    """SUMO/TraCI reader that emits canonical states.

    This adapter is the only stage_c1 module that imports TraCI. It never calls
    vehicle or traffic-light control APIs.
    """

    target_route_id = "v3_route_8_5_to_12"
    target_bus_type = "v3_TARGET_BUS"
    upstream_stop_id = "v3_bs_8_5_j9_upstream_virtual"
    downstream_stop_id = "v3_bs_j9_downstream_virtual"
    target_edges = ["41", "107", "102", "110", "241", "231", "213", "230", "258", "259", "255", "201", "117"]

    def __init__(self, source_scene_dir: Path, run_copy_dir: Path):
        self.source_scene_dir = Path(source_scene_dir)
        self.run_copy_dir = Path(run_copy_dir)
        self.scene_dir = self.run_copy_dir / "03_8_5_12统一基础场景"
        self.route_edges: list[str] = []
        self.target_ids: list[str] = []
        self.edge_lanes: dict[str, list[str]] = {}
        self.edge_lengths: dict[str, float] = {}
        self.cumulative: dict[str, float] = {}
        self.stop_defs: dict[str, dict] = {}
        self.target_link_indices: list[int] = []
        self.bus_speed_history: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=5))
        self.lane_speed_history: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=5))
        self.trackers: dict[str, dict] = {}
        self.target_teleports: set[str] = set()
        self.background_teleports = 0
        self.scene_dir = self._resolve_scene_dir(self.run_copy_dir)

    @staticmethod
    def _resolve_scene_dir(root: Path) -> Path:
        if root.name.startswith("03_8_5_12"):
            return root
        if root.exists():
            matches = [p for p in root.iterdir() if p.is_dir() and p.name.startswith("03_8_5_12")]
            if matches:
                return matches[0]
        return root / "03_8_5_12统一基础场景"

    def prepare_run_copy(self) -> None:
        self.run_copy_dir.parent.mkdir(parents=True, exist_ok=True)
        if self.run_copy_dir.exists():
            resolved = self.run_copy_dir.resolve()
            allowed = self.run_copy_dir.parent.resolve()
            if allowed not in resolved.parents:
                raise RuntimeError(f"Refuse to remove unexpected path: {resolved}")
            shutil.rmtree(self.run_copy_dir)
        shutil.copytree(self.source_scene_dir, self.run_copy_dir)
        self.scene_dir = self._resolve_scene_dir(self.run_copy_dir)
        (self.run_copy_dir / "07_无控制验证运行").mkdir(parents=True, exist_ok=True)

    def _read_xml(self, path: Path) -> ET.Element:
        return ET.parse(path).getroot()

    def load_static_network(self) -> None:
        rou_root = self._read_xml(self.scene_dir / "v3_base_8_5_to_12.rou.xml")
        route_el = rou_root.find(f"route[@id='{self.target_route_id}']")
        if route_el is None:
            raise RuntimeError("Missing target route")
        self.route_edges = route_el.get("edges", "").split()
        vehicles = [
            v for v in rou_root.findall("vehicle")
            if v.get("type") == self.target_bus_type or v.get("id", "").startswith("v3_target_bus_")
        ]
        vehicles.sort(key=lambda v: float(v.get("depart", "0")))
        self.target_ids = [v.get("id", "") for v in vehicles]
        self.trackers = {
            vid: {
                "sequence": i + 1,
                "planned_departure_time_s": float(vehicles[i].get("depart", "0")),
                "depart_seen_s": None,
                "upstream_arrival_s": None,
                "upstream_depart_s": None,
                "stopline_time_s": None,
                "clearance_time_s": None,
                "downstream_arrival_s": None,
                "downstream_depart_s": None,
                "completed": False,
                "last_progress_m": None,
            }
            for i, vid in enumerate(self.target_ids)
        }
        add_root = self._read_xml(self.scene_dir / "v3_base_8_5_to_12.add.xml")
        for stop in add_root.findall("busStop"):
            sid = stop.get("id", "")
            lane = stop.get("lane", "")
            edge = lane.rsplit("_", 1)[0]
            self.stop_defs[sid] = {
                "lane": lane,
                "edge": edge,
                "start": float(stop.get("startPos", "0")),
                "end": float(stop.get("endPos", "0")),
            }
        net_root = self._read_xml(self.scene_dir / "v3_base_8_5_to_12.net.xml")
        for edge in net_root.findall("edge"):
            eid = edge.get("id", "")
            if not eid or eid.startswith(":") or edge.get("function") == "internal":
                continue
            lanes = []
            for lane in edge.findall("lane"):
                lane_id = lane.get("id", "")
                lanes.append(lane_id)
                self.edge_lengths[eid] = float(lane.get("length", "0"))
            if lanes:
                self.edge_lanes[eid] = lanes
        total = 0.0
        for eid in self.route_edges:
            self.cumulative[eid] = total
            total += self.edge_lengths.get(eid, 0.0)
        for conn in net_root.findall("connection"):
            if conn.get("tl") == "J9" and conn.get("from") == "102" and conn.get("to") == "110" and conn.get("linkIndex") is not None:
                self.target_link_indices.append(int(conn.get("linkIndex", "0")))
        self.target_link_indices = sorted(set(self.target_link_indices))

    def abs_pos(self, edge_id: str, pos: float) -> float:
        return self.cumulative.get(edge_id, 0.0) + pos

    def progress(self, edge_id: str, lane_pos: float, route_index: int | None) -> float | None:
        if edge_id in self.cumulative:
            return self.cumulative[edge_id] + max(lane_pos, 0.0)
        if edge_id.startswith(":") and route_index is not None and 0 <= route_index < len(self.route_edges):
            return self.cumulative.get(self.route_edges[route_index], 0.0)
        return None

    def _green_for_target(self, state: str) -> bool:
        return any(0 <= idx < len(state) and state[idx] in ("G", "g") for idx in self.target_link_indices)

    @staticmethod
    def _time_to_next_priority_green(phase: int, remaining: float, durations: list[float]) -> float | None:
        if not durations or not 0 <= phase < len(durations):
            return None
        if phase == 0:
            return 0.0
        return max(remaining, 0.0) + sum(durations[phase + 1 :])

    def _j9_signal(self, sim_time: float) -> SignalState:
        try:
            phase = int(traci.trafficlight.getPhase("J9"))
            state = traci.trafficlight.getRedYellowGreenState("J9")
            remaining = max(float(traci.trafficlight.getNextSwitch("J9")) - sim_time, 0.0)
            logics = traci.trafficlight.getAllProgramLogics("J9")
            program = traci.trafficlight.getProgram("J9")
            logic = next((l for l in logics if getattr(l, "programID", "") == program), logics[0])
            durations = [float(p.duration) for p in logic.phases]
            planned = durations[0] if durations else 65.0
            next_dur = durations[(phase + 1) % len(durations)] if durations else 30.0
            is_target = phase == 0 and self._green_for_target(state)
            configured_available = 8.0
            next_min = None
            next_reducible = 8.0
            time_to_next_green = self._time_to_next_priority_green(phase, remaining, durations)
            return SignalState(
                sim_time_s=sim_time,
                signal_id="J9",
                current_phase=phase,
                phase_name=f"phase_{phase}",
                phase_state=state,
                remaining_phase_time_s=remaining,
                cycle_time_s=sum(durations) if durations else None,
                is_target_bus_phase=is_target,
                nominal_green_end_s=sim_time + remaining if is_target else None,
                target_phase_planned_green_s=planned,
                target_phase_max_green_s=planned + configured_available,
                next_phase_planned_duration_s=next_dur,
                next_phase_min_duration_s=next_min,
                countdown_active=bool(is_target and remaining <= 12.0),
                time_to_next_priority_green_s=time_to_next_green,
                signal_supply_state="NORMAL",
                delta_green_requested_s=8.0,
                max_extension_available_s=configured_available,
                next_phase_reducible_s=next_reducible,
                supply_source="sumo_signal_supply_emulator",
                data_quality=DataQuality(
                    quality="observed",
                    source="sumo_tls",
                    source_timestamp_s=sim_time,
                    data_age_s=0.0,
                    signal_phase_available=True,
                    signal_remaining_time_available=True,
                    data_quality_reasons=["sumo_observed_phase_with_configured_recovery_capacity"],
                ),
            )
        except Exception as exc:
            return SignalState(
                sim_time_s=sim_time,
                signal_id="J9",
                data_quality=DataQuality(
                    quality="missing",
                    source="sumo_tls",
                    missing_fields=[str(exc)],
                    required_fields_complete=False,
                    signal_phase_available=False,
                    signal_remaining_time_available=False,
                    prediction_confidence="low",
                    data_quality_reasons=["signal_read_failed"],
                ),
            )

    def _lane_state(self, lane_ids: list[str], sim_time: float) -> LaneState:
        vehicle_count = 0
        halting = 0
        speeds = []
        moving = []
        occ = []
        for lane_id in lane_ids:
            try:
                n = int(traci.lane.getLastStepVehicleNumber(lane_id))
                h = int(traci.lane.getLastStepHaltingNumber(lane_id))
                speed = float(traci.lane.getLastStepMeanSpeed(lane_id))
                occupancy = float(traci.lane.getLastStepOccupancy(lane_id))
                vehicle_count += n
                halting += h
                speeds.append(speed)
                occ.append(occupancy)
                if speed > 0.1:
                    moving.append(speed)
            except Exception:
                continue
        if moving:
            self.lane_speed_history["j9_approach"].append(sum(moving) / len(moving))
        hist = list(self.lane_speed_history["j9_approach"])
        return LaneState(
            sim_time_s=sim_time,
            lane_key="j9_approach",
            target_lane_id=";".join(lane_ids),
            vehicle_count=vehicle_count,
            halting_number=halting,
            mean_speed_mps=(sum(speeds) / len(speeds)) if speeds else None,
            moving_vehicle_speeds_mps=hist,
            occupancy=(sum(occ) / len(occ)) if occ else None,
            queue_vehicle_count=float(halting),
            queue_vehicle_count_ahead=None,
            queue_length_ahead_m=None,
            queue_observation_range_m=150.0,
            queue_observation_complete=False,
            queue_source="sumo_approach_halting_proxy_not_bus_ahead",
            queue_confidence="low",
            data_quality=DataQuality(
                quality="observed",
                source="sumo_lane",
                source_timestamp_s=sim_time,
                data_age_s=0.0,
                lane_state_available=True,
                queue_observation_complete=False,
                fallback_strategy_used="approach_halting_proxy",
                prediction_confidence="low",
                data_quality_reasons=["queue_not_limited_to_bus_ahead"],
            ),
        )

    def _vehicle_state(self, vid: str, sim_time: float, lane_state: LaneState) -> VehicleState:
        tr = self.trackers[vid]
        upstream = self.abs_pos("41", self.stop_defs[self.upstream_stop_id]["start"])
        upstream_end = self.abs_pos("41", self.stop_defs[self.upstream_stop_id]["end"])
        stopline = self.cumulative["102"] + self.edge_lengths["102"]
        bus_length = 12.0
        clearance = stopline + bus_length
        downstream = self.abs_pos("110", self.stop_defs[self.downstream_stop_id]["start"])
        downstream_end = self.abs_pos("110", self.stop_defs[self.downstream_stop_id]["end"])
        if vid not in traci.vehicle.getIDList():
            return VehicleState(
                sim_time_s=sim_time,
                bus_id=vid,
                sequence=tr["sequence"],
                is_loaded=False,
                planned_base_dwell_s=30.0,
                served_dwell_s=0.0,
                station_remaining_s=0.0,
                station_dwell_source="not_loaded_no_traci_state",
                station_dwell_stage="not_loaded",
                upstream_stop_arrival_time_s=tr["upstream_arrival_s"],
                upstream_stop_departure_time_s=tr["upstream_depart_s"],
                actual_stopline_time_s=tr["stopline_time_s"],
                actual_clearance_time_s=tr["clearance_time_s"],
                actual_downstream_arrival_s=tr["downstream_arrival_s"],
                planned_departure_time_s=tr["planned_departure_time_s"],
                data_quality=DataQuality(
                    quality="not_loaded",
                    source="sumo_vehicle",
                    source_timestamp_s=sim_time,
                    missing_fields=["live_vehicle_state"],
                    required_fields_complete=False,
                    vehicle_position_valid=False,
                    speed_valid=False,
                    prediction_available=False,
                    prediction_confidence="unavailable",
                    data_quality_reasons=["not_loaded_no_traci_state"],
                ),
            )
        edge_id = traci.vehicle.getRoadID(vid)
        lane_id = traci.vehicle.getLaneID(vid)
        lane_pos = float(traci.vehicle.getLanePosition(vid))
        route_index = int(traci.vehicle.getRouteIndex(vid))
        speed = float(traci.vehicle.getSpeed(vid))
        try:
            accel = float(traci.vehicle.getAcceleration(vid))
        except Exception:
            accel = None
        progress = self.progress(edge_id, lane_pos, route_index)
        tr["last_progress_m"] = progress
        if tr["depart_seen_s"] is None:
            tr["depart_seen_s"] = sim_time
        if progress is not None and tr["upstream_arrival_s"] is None and progress >= upstream:
            tr["upstream_arrival_s"] = sim_time
        if progress is not None and tr["upstream_arrival_s"] is not None and tr["upstream_depart_s"] is None and progress > upstream_end + 1.0:
            tr["upstream_depart_s"] = sim_time
        if progress is not None and tr["stopline_time_s"] is None and progress >= stopline:
            tr["stopline_time_s"] = sim_time
        if progress is not None and tr["clearance_time_s"] is None and progress >= clearance:
            tr["clearance_time_s"] = sim_time
        if progress is not None and tr["downstream_arrival_s"] is None and progress >= downstream:
            tr["downstream_arrival_s"] = sim_time
        if progress is not None and tr["downstream_arrival_s"] is not None and tr["downstream_depart_s"] is None and progress > downstream_end + 1.0:
            tr["downstream_depart_s"] = sim_time
        self.bus_speed_history[vid].append(speed)
        if tr["upstream_arrival_s"] is None:
            stage = "before_upstream_stop"
        elif tr["upstream_depart_s"] is None:
            stage = "at_upstream_stop"
        elif tr["stopline_time_s"] is None:
            stage = "between_upstream_and_j9_stopline"
        elif tr["clearance_time_s"] is None:
            stage = "inside_j9_conflict_area"
        elif tr["downstream_arrival_s"] is None:
            stage = "between_clearance_and_downstream_stop"
        else:
            stage = "arrived_j9_downstream_stop"
        is_stopped = speed < 0.1
        stop_reason = "none"
        planned_base_dwell = 30.0
        if tr["upstream_arrival_s"] is None:
            served_dwell = 0.0
            station_remaining = planned_base_dwell
            station_dwell_source = "planned_base_dwell_before_arrival"
            station_dwell_stage = "before_upstream_stop"
        elif tr["upstream_depart_s"] is None:
            stop_reason = "station"
            served_dwell = max(sim_time - tr["upstream_arrival_s"], 0.0)
            station_remaining = max(planned_base_dwell - served_dwell, 0.0)
            station_dwell_source = "observed_elapsed_dwell_at_upstream_stop"
            station_dwell_stage = "at_upstream_stop"
        else:
            served_dwell = planned_base_dwell
            station_remaining = 0.0
            station_dwell_source = "dwell_completed_after_upstream_departure"
            station_dwell_stage = "after_upstream_departure"
        if stage != "at_upstream_stop" and is_stopped and lane_state.halting_number and lane_state.halting_number > 0:
            stop_reason = "queue"
        elif stage != "at_upstream_stop" and is_stopped:
            stop_reason = "signal"
        return VehicleState(
            sim_time_s=sim_time,
            bus_id=vid,
            sequence=tr["sequence"],
            is_loaded=True,
            edge_id=edge_id,
            lane_id=lane_id,
            lane_position_m=lane_pos,
            route_index=route_index,
            position_m=progress,
            speed_mps=speed,
            acceleration_mps2=accel,
            speed_limit_mps=13.89,
            speed_history_mps=list(self.bus_speed_history[vid]),
            distance_to_upstream_stop_m=max(upstream - progress, 0.0) if progress is not None else None,
            distance_to_stopline_m=max(stopline - progress, 0.0) if progress is not None else None,
            distance_stopline_to_clearance_m=0.0,
            distance_clearance_to_downstream_stop_m=max(downstream - max(progress or stopline, clearance), 0.0) if progress is not None else 50.0,
            distance_to_downstream_stop_m=max(downstream - progress, 0.0) if progress is not None else None,
            vehicle_length_m=bus_length,
            clearance_buffer_m=0.0,
            current_stage=stage,
            is_stopped=is_stopped,
            stop_reason=stop_reason,
            planned_base_dwell_s=planned_base_dwell,
            served_dwell_s=min(served_dwell, planned_base_dwell),
            station_remaining_s=station_remaining,
            station_dwell_source=station_dwell_source,
            station_dwell_stage=station_dwell_stage,
            upstream_stop_arrival_time_s=tr["upstream_arrival_s"],
            upstream_stop_departure_time_s=tr["upstream_depart_s"],
            actual_stopline_time_s=tr["stopline_time_s"],
            actual_clearance_time_s=tr["clearance_time_s"],
            actual_downstream_arrival_s=tr["downstream_arrival_s"],
            planned_departure_time_s=tr["planned_departure_time_s"],
            data_quality=DataQuality(
                quality="observed",
                source="sumo_vehicle",
                source_timestamp_s=sim_time,
                data_age_s=0.0,
                vehicle_position_valid=progress is not None,
                speed_valid=speed >= 0,
                station_state_available=True,
                prediction_confidence="medium",
                data_quality_reasons=["sumo_live_vehicle_state"],
            ),
        )

    def start(self, log_path: Path) -> None:
        self.load_static_network()
        old_cwd = Path.cwd()
        os.chdir(self.scene_dir)
        cmd = [str(SUMO_BIN), "-c", str(self.scene_dir / "v3_base_8_5_to_12.sumocfg"), "--no-step-log", "true", "--log", str(log_path)]
        traci.start(cmd)
        os.chdir(old_cwd)

    def step(self) -> dict:
        traci.simulationStep()
        sim_time = float(traci.simulation.getTime())
        try:
            teleports = set(traci.simulation.getStartingTeleportIDList())
            self.target_teleports.update(teleports & set(self.target_ids))
            self.background_teleports += len(teleports - set(self.target_ids))
        except Exception:
            pass
        for vid in set(traci.simulation.getArrivedIDList()) & set(self.target_ids):
            self.trackers[vid]["completed"] = True
        lane_state = self._lane_state(self.edge_lanes.get("102", []) + self.edge_lanes.get("107", []), sim_time)
        signal = self._j9_signal(sim_time)
        vehicles = {vid: self._vehicle_state(vid, sim_time, lane_state) for vid in self.target_ids}
        return {"sim_time_s": sim_time, "vehicles": vehicles, "lanes": {"j9_approach": lane_state}, "signal": signal}

    def close(self) -> None:
        traci.close(False)

    def all_downstream_arrived(self) -> bool:
        return all(self.trackers[vid]["downstream_arrival_s"] is not None for vid in self.target_ids)


SumoInputAdapter = SumoPerceptionAdapter
