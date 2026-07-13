import csv
import os
import statistics
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import traci


BASE_DIR = Path(__file__).resolve().parent
CFG_PATH = BASE_DIR / "vissim_net_with_internal_14400.sumocfg"
OUTPUT_DIR = BASE_DIR / "analysis_outputs"
OUTPUT_DIR.mkdir(exist_ok=True)
SUMO_BINARY = "sumo"

TARGET_DIRECTION = "J9_to_J12"
TARGET_ROUTE_IDS = {"b72_0", "bnew_0", "v3_route_8_5_to_12"}
APPROACH_EDGES = ("259", "255", "201", "117")
START_EDGE = "259"
END_EDGE = "117"
CONTROL_TLS_ID = "J12"
TARGET_LINK_INDICES = (1, 2, 3)
GREEN_CHARS = set("GgO")
RED_CHARS = set("rRyY")
STOPPED_SPEED = 0.1
RED_WAIT_DISTANCE = 120.0
GREEN_ENTRY_BUFFER = 1.2
ANALYSIS_START_TIME_S = 800.0
ANALYSIS_END_TIME_S = 2600.0

BASELINE_CSV = OUTPUT_DIR / "j12_approach_bus_stats_baseline_current.csv"
PRIORITY_CSV = OUTPUT_DIR / "j12_approach_bus_stats_priority_current.csv"
TRIALS_CSV = OUTPUT_DIR / "j12_approach_control_trials.csv"
SUMMARY_TXT = OUTPUT_DIR / "j12_approach_control_summary.txt"
LANE_EVENTS_CSV = OUTPUT_DIR / "j12_approach_lane_selection_events.csv"
SIGNAL_EVENTS_CSV = OUTPUT_DIR / "j12_approach_signal_extension_events.csv"
VEHICLE_TIMELINE_CSV = OUTPUT_DIR / "vehicle_prediction_log.csv"
LANE_SPEED_TIMELINE_CSV = OUTPUT_DIR / "j12_approach_lane_speed_timeline.csv"


@dataclass(frozen=True)
class StrategyConfig:
    name: str
    fixed_extension_s: float
    lane_change_duration: float
    lane_change_cooldown: float
    queue_weight: float
    speed_weight: float
    occupancy_weight: float
    leader_gap_threshold: float
    leader_speed_threshold: float
    distance_trigger_m: float
    min_score_gain: float


STRATEGY_CANDIDATES = [
    StrategyConfig("ext8_lane_balance", 8.0, 10.0, 8.0, 12.0, 2.0, 0.18, 70.0, 4.5, 140.0, 6.0),
    StrategyConfig("ext12_lane_balance", 12.0, 10.0, 8.0, 12.0, 2.0, 0.18, 70.0, 4.5, 160.0, 5.0),
    StrategyConfig("ext15_queue_first", 15.0, 12.0, 7.0, 14.0, 1.5, 0.20, 75.0, 5.0, 180.0, 4.0),
]


def load_sim_end():
    root = ET.parse(CFG_PATH).getroot()
    time_node = root.find("time")
    end_node = time_node.find("end") if time_node is not None else None
    if end_node is None or end_node.get("value") is None:
        raise ValueError(f"SUMO config missing end time: {CFG_PATH}")
    return float(end_node.get("value"))


def load_cfg_route_files():
    root = ET.parse(CFG_PATH).getroot()
    input_node = root.find("input")
    route_node = input_node.find("route-files") if input_node is not None else None
    if route_node is None or route_node.get("value") is None:
        raise ValueError(f"SUMO config missing route-files: {CFG_PATH}")
    return [(CFG_PATH.parent / item.strip()).resolve() for item in route_node.get("value").split(",")]


def load_net():
    net_path = BASE_DIR / "vissim1.net.xml"
    root = ET.parse(net_path).getroot()
    edge_meta = {}
    for edge in root.findall("edge"):
        edge_id = edge.get("id")
        if not edge_id or edge_id.startswith(":"):
            continue
        lane = edge.find("lane")
        edge_meta[edge_id] = {
            "from": edge.get("from"),
            "to": edge.get("to"),
            "length": float(lane.get("length")) if lane is not None else 0.0,
        }
    return edge_meta


def load_routes():
    routes = {}
    for route_file in load_cfg_route_files():
        root = ET.parse(route_file).getroot()
        for route in root.findall("route"):
            route_id = route.get("id")
            edges = route.get("edges")
            if route_id and edges:
                routes[route_id] = edges.split()
    return routes


def build_target_segments():
    edge_meta = load_net()
    routes = load_routes()
    segments = {}
    for route_id, route_edges in routes.items():
        if route_id not in TARGET_ROUTE_IDS:
            continue
        if not all(edge_id in route_edges for edge_id in APPROACH_EDGES):
            continue
        start_index = route_edges.index(START_EDGE)
        end_index = route_edges.index(END_EDGE)
        if start_index >= end_index:
            continue
        segment_edges = route_edges[start_index : end_index + 1]
        segments[route_id] = {
            "route_id": route_id,
            "direction": TARGET_DIRECTION,
            "segment_edges": segment_edges,
            "distance_m": sum(edge_meta[edge_id]["length"] for edge_id in segment_edges),
        }
    return segments


def write_csv(records, path):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "vehicle_id",
                "route_id",
                "direction",
                "distance_m",
                "travel_time_s",
                "avg_speed_mps",
                "avg_speed_kph",
                "red_wait_s",
                "start_time_s",
                "end_time_s",
                "last_edge",
            ]
        )
        for record in sorted(records, key=lambda item: item["start_time_s"]):
            writer.writerow(
                [
                    record["vehicle_id"],
                    record["route_id"],
                    record["direction"],
                    round(record["distance_m"], 2),
                    round(record["travel_time_s"], 2),
                    round(record["avg_speed_mps"], 3),
                    round(record["avg_speed_kph"], 3),
                    int(record["red_wait_s"]),
                    round(record["start_time_s"], 2),
                    round(record["end_time_s"], 2),
                    record["last_edge"],
                ]
            )


def write_rows(path, rows, fieldnames):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def read_csv_records(path):
    records = []
    with path.open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            records.append(
                {
                    "vehicle_id": row["vehicle_id"],
                    "route_id": row["route_id"],
                    "direction": row["direction"],
                    "distance_m": float(row["distance_m"]),
                    "travel_time_s": float(row["travel_time_s"]),
                    "avg_speed_mps": float(row["avg_speed_mps"]),
                    "avg_speed_kph": float(row["avg_speed_kph"]),
                    "red_wait_s": float(row["red_wait_s"]),
                    "start_time_s": float(row["start_time_s"]),
                    "end_time_s": float(row["end_time_s"]),
                    "last_edge": row["last_edge"],
                }
            )
    return records


def timeline_vehicle_row(sim_time, veh_id, route_id, current_stage):
    edge_id = traci.vehicle.getRoadID(veh_id)
    lane_id = traci.vehicle.getLaneID(veh_id)
    return {
        "sim_time_s": round(sim_time, 2),
        "vehicle_id": veh_id,
        "route_id": route_id,
        "edge_id": edge_id,
        "lane_id": lane_id,
        "lane_position_m": round(traci.vehicle.getLanePosition(veh_id), 2),
        "speed_mps": round(max(0.0, traci.vehicle.getSpeed(veh_id)), 3),
        "current_stage": current_stage,
    }


def lane_speed_rows(sim_time):
    rows = []
    for edge_id in APPROACH_EDGES:
        try:
            lane_count = int(traci.edge.getLaneNumber(edge_id))
        except traci.TraCIException:
            lane_count = 0
        for lane_index in range(lane_count):
            lane_id = f"{edge_id}_{lane_index}"
            try:
                vehicle_ids = list(traci.lane.getLastStepVehicleIDs(lane_id))
                speeds = [max(0.0, traci.vehicle.getSpeed(veh_id)) for veh_id in vehicle_ids]
                mean_speed = sum(speeds) / len(speeds) if speeds else 0.0
                rows.append(
                    {
                        "sim_time_s": round(sim_time, 2),
                        "lane_id": lane_id,
                        "vehicle_count": len(vehicle_ids),
                        "average_speed_kph": round(mean_speed * 3.6, 3),
                        "queue_count": sum(1 for speed in speeds if speed < 3.33),
                        "stopped_count": sum(1 for speed in speeds if speed < STOPPED_SPEED),
                    }
                )
            except traci.TraCIException:
                continue
    return rows


def mean_speed(records):
    if not records:
        return 0.0
    return statistics.mean(record["avg_speed_kph"] for record in records)


def analysis_window_records(records):
    return [
        record
        for record in records
        if ANALYSIS_START_TIME_S <= float(record.get("start_time_s", 0)) <= ANALYSIS_END_TIME_S
    ]


def is_red_waiting(veh_id):
    speed = traci.vehicle.getSpeed(veh_id)
    if speed >= STOPPED_SPEED:
        return False
    tls_info = traci.vehicle.getNextTLS(veh_id)
    if not tls_info:
        return False
    tls_id, _index, distance, state = tls_info[0]
    return tls_id == CONTROL_TLS_ID and distance <= RED_WAIT_DISTANCE and state in RED_CHARS


class J12ApproachController:
    def __init__(self, target_segments, config):
        self.target_segments = target_segments
        self.config = config
        self.lane_events = []
        self.signal_events = []
        self.last_lane_change_time = {}
        self.extended_phases = set()

    def reset_vehicle(self, veh_id):
        if veh_id in traci.vehicle.getIDList():
            traci.vehicle.setSpeed(veh_id, -1)

    def phase_key(self):
        return (
            traci.trafficlight.getPhase(CONTROL_TLS_ID),
            round(traci.simulation.getTime() - (traci.trafficlight.getNextSwitch(CONTROL_TLS_ID) - 9999999), 3),
        )

    def current_phase_instance(self):
        return (
            traci.trafficlight.getPhase(CONTROL_TLS_ID),
            round(traci.trafficlight.getNextSwitch(CONTROL_TLS_ID), 2),
        )

    def lane_scores_on_201(self):
        scores = {}
        for lane_index in (0, 1, 2):
            lane_id = f"201_{lane_index}"
            halting = traci.lane.getLastStepHaltingNumber(lane_id)
            mean_speed_lane = traci.lane.getLastStepMeanSpeed(lane_id)
            occupancy = traci.lane.getLastStepOccupancy(lane_id)
            scores[lane_index] = {
                "lane_id": lane_id,
                "halting": halting,
                "mean_speed": mean_speed_lane,
                "occupancy": occupancy,
                "score": (
                    -self.config.queue_weight * halting
                    + self.config.speed_weight * mean_speed_lane
                    - self.config.occupancy_weight * occupancy
                ),
            }
        return scores

    def desired_lane_on_edge(self, edge_id, lane_scores):
        best_lane_index = max(lane_scores, key=lambda idx: lane_scores[idx]["score"])
        if edge_id == "259":
            return 0 if best_lane_index == 0 else 1
        if edge_id == "255":
            return best_lane_index
        if edge_id == "201":
            return best_lane_index
        return None

    def maybe_change_lane(self, sim_time, veh_id, route_id):
        edge_id = traci.vehicle.getRoadID(veh_id)
        if edge_id not in {"259", "255", "201"}:
            return
        if sim_time - self.last_lane_change_time.get(veh_id, -999.0) < self.config.lane_change_cooldown:
            return

        lane_scores = self.lane_scores_on_201()
        desired_lane = self.desired_lane_on_edge(edge_id, lane_scores)
        if desired_lane is None:
            return

        current_lane = traci.vehicle.getLaneIndex(veh_id)
        current_score = lane_scores[0 if edge_id == "259" and current_lane == 0 else min(current_lane, 2)]["score"]
        desired_score = lane_scores[0 if edge_id == "259" and desired_lane == 0 else min(desired_lane, 2)]["score"]
        score_gain = desired_score - current_score

        leader = traci.vehicle.getLeader(veh_id, self.config.leader_gap_threshold)
        blocked_by_leader = False
        if leader is not None:
            leader_id, gap = leader
            blocked_by_leader = gap <= self.config.leader_gap_threshold and traci.vehicle.getSpeed(leader_id) <= self.config.leader_speed_threshold

        if desired_lane == current_lane or (score_gain < self.config.min_score_gain and not blocked_by_leader):
            return

        try:
            traci.vehicle.changeLane(veh_id, desired_lane, self.config.lane_change_duration)
            self.last_lane_change_time[veh_id] = sim_time
            self.lane_events.append(
                {
                    "time_s": round(sim_time, 2),
                    "vehicle_id": veh_id,
                    "route_id": route_id,
                    "edge_id": edge_id,
                    "from_lane": current_lane,
                    "to_lane": desired_lane,
                    "score_gain": round(score_gain, 2),
                    "best_201_lane": max(lane_scores, key=lambda idx: lane_scores[idx]["score"]),
                    "halting_201_0": lane_scores[0]["halting"],
                    "halting_201_1": lane_scores[1]["halting"],
                    "halting_201_2": lane_scores[2]["halting"],
                }
            )
        except traci.TraCIException:
            return

    def maybe_extend_green(self, sim_time, veh_id, route_id):
        tls_items = [item for item in traci.vehicle.getNextTLS(veh_id) if item[0] == CONTROL_TLS_ID and item[1] in TARGET_LINK_INDICES]
        if not tls_items:
            return
        tls_id, link_index, distance, state = tls_items[0]
        if distance > self.config.distance_trigger_m:
            return
        if state not in GREEN_CHARS:
            return

        phase_state = traci.trafficlight.getRedYellowGreenState(tls_id)
        if link_index >= len(phase_state) or phase_state[link_index] not in GREEN_CHARS:
            return

        phase_signature = (traci.trafficlight.getPhase(tls_id), round(traci.trafficlight.getNextSwitch(tls_id), 2))
        if phase_signature in self.extended_phases:
            return

        remaining = max(0.0, traci.trafficlight.getNextSwitch(tls_id) - sim_time)
        current_speed = max(traci.vehicle.getSpeed(veh_id), 4.0)
        eta = distance / current_speed
        if eta + GREEN_ENTRY_BUFFER <= remaining:
            return
        if eta > remaining + self.config.fixed_extension_s:
            return

        traci.trafficlight.setPhaseDuration(tls_id, remaining + self.config.fixed_extension_s)
        self.extended_phases.add(phase_signature)
        self.signal_events.append(
            {
                "time_s": round(sim_time, 2),
                "vehicle_id": veh_id,
                "route_id": route_id,
                "distance_m": round(distance, 2),
                "remaining_before_s": round(remaining, 2),
                "eta_s": round(eta, 2),
                "fixed_extension_s": self.config.fixed_extension_s,
            }
        )

    def control_vehicle(self, sim_time, veh_id, route_id):
        self.maybe_change_lane(sim_time, veh_id, route_id)
        self.maybe_extend_green(sim_time, veh_id, route_id)


def run_simulation(target_segments, controller=None, collect_timeline=False, expected_completed=None, stop_after_s=None):
    sim_end = load_sim_end()
    if stop_after_s is not None:
        sim_end = min(sim_end, float(stop_after_s))
    edge_meta = load_net()
    tracked = {}
    completed = []
    vehicle_timeline = []
    lane_speed_timeline = []

    traci.start(
        [
            SUMO_BINARY,
            "-c",
            str(CFG_PATH),
            "--end",
            str(ANALYSIS_END_TIME_S),
            "--no-step-log",
            "true",
            "--no-warnings",
            "true",
            "--duration-log.disable",
            "true",
        ]
    )
    try:
        while traci.simulation.getTime() < sim_end:
            traci.simulationStep()
            sim_time = traci.simulation.getTime()
            vehicle_ids = set(traci.vehicle.getIDList())

            for veh_id in vehicle_ids:
                route_id = traci.vehicle.getRouteID(veh_id)
                if route_id not in target_segments or veh_id in tracked:
                    continue
                if traci.vehicle.getRoadID(veh_id) == START_EDGE:
                    tracked[veh_id] = {
                        "vehicle_id": veh_id,
                        "route_id": route_id,
                        "direction": TARGET_DIRECTION,
                        "distance_m": target_segments[route_id]["distance_m"],
                        "start_time_s": sim_time,
                        "red_wait_s": 0,
                        "last_edge": START_EDGE,
                    }

            for veh_id in list(tracked):
                if veh_id not in vehicle_ids:
                    if controller is not None:
                        controller.reset_vehicle(veh_id)
                    tracked.pop(veh_id, None)
                    continue

                data = tracked[veh_id]
                if controller is not None:
                    controller.control_vehicle(sim_time, veh_id, data["route_id"])
                current_edge = traci.vehicle.getRoadID(veh_id)
                data["last_edge"] = current_edge

                if is_red_waiting(veh_id):
                    data["red_wait_s"] += 1

                if collect_timeline:
                    vehicle_timeline.append(
                        timeline_vehicle_row(
                            sim_time,
                            veh_id,
                            data["route_id"],
                            "priority" if controller is not None else "baseline",
                        )
                    )

                if current_edge != END_EDGE:
                    continue

                data["end_time_s"] = sim_time
                data["travel_time_s"] = data["end_time_s"] - data["start_time_s"]
                data["avg_speed_mps"] = data["distance_m"] / max(data["travel_time_s"], 1.0)
                data["avg_speed_kph"] = data["avg_speed_mps"] * 3.6
                completed.append(data)
                if controller is not None:
                    controller.reset_vehicle(veh_id)
                tracked.pop(veh_id, None)

            if collect_timeline:
                lane_speed_timeline.extend(lane_speed_rows(sim_time))

            if expected_completed and len(completed) >= expected_completed and not tracked:
                break
    finally:
        traci.close()

    if collect_timeline:
        return completed, vehicle_timeline, lane_speed_timeline
    return completed


def evaluate_trial(target_segments, baseline_records, config):
    controller = J12ApproachController(target_segments, config)
    records = run_simulation(
        target_segments,
        controller,
        expected_completed=len(baseline_records) or None,
        stop_after_s=ANALYSIS_END_TIME_S,
    )
    records = analysis_window_records(records)
    baseline_avg = mean_speed(baseline_records)
    priority_avg = mean_speed(records)
    improvement = (priority_avg - baseline_avg) / baseline_avg * 100.0
    return {
        "config": config,
        "records": records,
        "controller": controller,
        "baseline_avg_kph": baseline_avg,
        "priority_avg_kph": priority_avg,
        "improvement_pct": improvement,
        "count_ok": len(records) >= len(baseline_records),
    }


def pick_best_trial(trials):
    valid = [trial for trial in trials if trial["count_ok"]]
    search_space = valid or trials
    return max(search_space, key=lambda item: item["improvement_pct"])


def build_summary(target_segments, baseline_records, best_trial, all_trials):
    lines = [
        f"Scenario: {CFG_PATH.name}",
        "Control scope: J12 approach only",
        f"Approach segment: {' '.join(APPROACH_EDGES)}",
        "Lane strategy: choose the lane with the lowest queue / best score on J12 inbound lanes",
        "Signal strategy: fixed green extension only",
        "",
        "Tracked routes:",
    ]
    for route_id in sorted(target_segments):
        segment = target_segments[route_id]
        lines.append(
            f"- {route_id}: distance={segment['distance_m']:.2f} m, segment={' '.join(segment['segment_edges'])}"
        )

    lines.extend(
        [
            "",
            f"Baseline avg speed: {mean_speed(baseline_records):.3f} km/h",
            f"Priority avg speed: {mean_speed(best_trial['records']):.3f} km/h",
            f"Improvement: {best_trial['improvement_pct']:.2f}%",
            f"Baseline completed buses: {len(baseline_records)}",
            f"Priority completed buses: {len(best_trial['records'])}",
            "",
            f"Selected strategy: {best_trial['config'].name}",
            f"fixed_extension_s={best_trial['config'].fixed_extension_s}",
            f"distance_trigger_m={best_trial['config'].distance_trigger_m}",
            f"lane_change_duration={best_trial['config'].lane_change_duration}",
            "",
            "Trial ranking:",
        ]
    )
    for trial in sorted(all_trials, key=lambda item: item["improvement_pct"], reverse=True):
        lines.append(
            f"- {trial['config'].name}: improvement={trial['improvement_pct']:.2f}%, "
            f"avg_speed={trial['priority_avg_kph']:.2f} km/h, count_ok={trial['count_ok']}"
        )
    return "\n".join(lines)


def main():
    target_segments = build_target_segments()
    print("Tracked routes:")
    for route_id in sorted(target_segments):
        print(f"- {route_id}: {' '.join(target_segments[route_id]['segment_edges'])}")

    print("")
    print("Running baseline simulation for the current replay window.")
    baseline_records = analysis_window_records(run_simulation(target_segments, stop_after_s=ANALYSIS_END_TIME_S))
    write_csv(baseline_records, BASELINE_CSV)
    baseline_avg = mean_speed(baseline_records)
    print("")
    print(f"Baseline J12-approach avg speed: {baseline_avg:.3f} km/h, count={len(baseline_records)}")

    configs = STRATEGY_CANDIDATES if os.environ.get("SECTION_PRIORITY_SEARCH") == "1" else [STRATEGY_CANDIDATES[-1]]
    trials = []
    if len(configs) == 1:
        config = configs[0]
        print("")
        print(f"Running strategy: {config.name}")
        controller = J12ApproachController(target_segments, config)
        replay_records, vehicle_timeline, lane_speed_timeline = run_simulation(
            target_segments,
            controller,
            collect_timeline=True,
            expected_completed=len(baseline_records) or None,
            stop_after_s=ANALYSIS_END_TIME_S,
        )
        replay_records = analysis_window_records(replay_records)
        priority_avg = mean_speed(replay_records)
        improvement = (priority_avg - baseline_avg) / (baseline_avg or 1.0) * 100.0
        best_trial = {
            "config": config,
            "records": replay_records,
            "controller": controller,
            "baseline_avg_kph": baseline_avg,
            "priority_avg_kph": priority_avg,
            "improvement_pct": improvement,
            "count_ok": len(replay_records) >= len(baseline_records),
            "vehicle_timeline": vehicle_timeline,
            "lane_speed_timeline": lane_speed_timeline,
        }
        trials.append(best_trial)
        print(
            f"  avg speed={best_trial['priority_avg_kph']:.3f} km/h, "
            f"improvement={best_trial['improvement_pct']:.2f}%, count_ok={best_trial['count_ok']}"
        )
    else:
        for config in configs:
            print("")
            print(f"Running strategy: {config.name}")
            trial = evaluate_trial(target_segments, baseline_records, config)
            trials.append(trial)
            print(
                f"  avg speed={trial['priority_avg_kph']:.3f} km/h, "
                f"improvement={trial['improvement_pct']:.2f}%, count_ok={trial['count_ok']}"
            )
            if trial["improvement_pct"] >= 15.0 and trial["count_ok"]:
                print("  Target reached in search; stopping early.")
                break
        best_trial = pick_best_trial(trials)
        replay_controller = J12ApproachController(target_segments, best_trial["config"])
        replay_records, vehicle_timeline, lane_speed_timeline = run_simulation(
            target_segments,
            replay_controller,
            collect_timeline=True,
            expected_completed=len(baseline_records) or None,
            stop_after_s=ANALYSIS_END_TIME_S,
        )
        replay_records = analysis_window_records(replay_records)
        baseline_avg_for_replay = best_trial["baseline_avg_kph"] or 1.0
        best_trial = {
            **best_trial,
            "records": replay_records,
            "controller": replay_controller,
            "priority_avg_kph": mean_speed(replay_records),
            "improvement_pct": (mean_speed(replay_records) - baseline_avg_for_replay) / baseline_avg_for_replay * 100.0,
            "count_ok": len(replay_records) >= len(baseline_records),
            "vehicle_timeline": vehicle_timeline,
            "lane_speed_timeline": lane_speed_timeline,
        }
    write_csv(best_trial["records"], PRIORITY_CSV)
    write_rows(
        TRIALS_CSV,
        [
            {
                "strategy": trial["config"].name,
                "fixed_extension_s": trial["config"].fixed_extension_s,
                "baseline_avg_kph": round(trial["baseline_avg_kph"], 3),
                "priority_avg_kph": round(trial["priority_avg_kph"], 3),
                "improvement_pct": round(trial["improvement_pct"], 2),
                "count_ok": trial["count_ok"],
            }
            for trial in trials
        ],
        ["strategy", "fixed_extension_s", "baseline_avg_kph", "priority_avg_kph", "improvement_pct", "count_ok"],
    )
    write_rows(
        LANE_EVENTS_CSV,
        best_trial["controller"].lane_events,
        [
            "time_s",
            "vehicle_id",
            "route_id",
            "edge_id",
            "from_lane",
            "to_lane",
            "score_gain",
            "best_201_lane",
            "halting_201_0",
            "halting_201_1",
            "halting_201_2",
        ],
    )
    write_rows(
        SIGNAL_EVENTS_CSV,
        best_trial["controller"].signal_events,
        ["time_s", "vehicle_id", "route_id", "distance_m", "remaining_before_s", "eta_s", "fixed_extension_s"],
    )
    write_rows(
        VEHICLE_TIMELINE_CSV,
        best_trial.get("vehicle_timeline") or [],
        ["sim_time_s", "vehicle_id", "route_id", "edge_id", "lane_id", "lane_position_m", "speed_mps", "current_stage"],
    )
    write_rows(
        LANE_SPEED_TIMELINE_CSV,
        best_trial.get("lane_speed_timeline") or [],
        ["sim_time_s", "lane_id", "vehicle_count", "average_speed_kph", "queue_count", "stopped_count"],
    )
    SUMMARY_TXT.write_text(build_summary(target_segments, baseline_records, best_trial, trials), encoding="utf-8")

    print("")
    print(f"Best strategy: {best_trial['config'].name}")
    print(f"Optimized avg speed: {best_trial['priority_avg_kph']:.3f} km/h")
    print(f"Improvement: {best_trial['improvement_pct']:.2f}%")
    if best_trial["improvement_pct"] >= 15.0 and best_trial["count_ok"]:
        print("Target reached.")
    else:
        print("Target not reached.")


if __name__ == "__main__":
    main()
