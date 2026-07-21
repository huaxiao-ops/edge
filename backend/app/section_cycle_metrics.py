from __future__ import annotations

import hashlib
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set
from xml.etree import ElementTree as ET


SECTION_START_EDGE = "255"
SECTION_END_EDGE = "117"
SECTION_TRAVEL_EDGES = ("255", "201", "117")
SECTION_METRIC_VERSION = "j11-j12-v1"


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _iter_tag(root: ET.Element, name: str) -> Iterable[ET.Element]:
    return (item for item in root.iter() if _strip_ns(item.tag) == name)


def _scene_sumocfg_value(scene: Mapping[str, Any]) -> str:
    semantic = scene.get("semanticObjects") if isinstance(scene.get("semanticObjects"), dict) else {}
    perception = semantic.get("perceptionSumo") if isinstance(semantic.get("perceptionSumo"), dict) else {}
    if perception.get("enabled") and perception.get("sumocfgPath"):
        return str(perception.get("sumocfgPath") or "")
    sumo = semantic.get("sumo") if isinstance(semantic.get("sumo"), dict) else {}
    contract = sumo.get("traciContract") if isinstance(sumo.get("traciContract"), dict) else {}
    return str(contract.get("sumocfgPath") or "")


def _resolve_path(value: str, repo_root: Path) -> Optional[Path]:
    text = str(value or "").strip().strip('"')
    if not text:
        return None
    raw = Path(text).expanduser()
    candidates = [raw] if raw.is_absolute() else [repo_root / raw, repo_root.parent / raw, Path.cwd() / raw]
    return next((item.resolve() for item in candidates if item.is_file()), None)


def _referenced_files(sumocfg_path: Path) -> List[Path]:
    discovered: Set[Path] = {sumocfg_path.resolve()}
    queue = [sumocfg_path.resolve()]
    while queue:
        current = queue.pop(0)
        try:
            root = ET.parse(str(current)).getroot()
        except (ET.ParseError, OSError):
            continue
        for item in root.iter():
            if current == sumocfg_path.resolve() and _strip_ns(item.tag) not in {
                "net-file",
                "route-files",
                "additional-files",
            }:
                continue
            for key in ("file", "value"):
                value = str(item.get(key) or "")
                for token in value.split(","):
                    token = token.strip()
                    if not token.lower().endswith((".xml", ".sumocfg")):
                        continue
                    candidate = (current.parent / token).resolve()
                    if candidate.is_file() and candidate not in discovered:
                        discovered.add(candidate)
                        queue.append(candidate)
    return sorted(discovered, key=lambda item: str(item).lower())


def _sumo_version() -> str:
    binary = shutil.which("sumo")
    if not binary:
        return "sumo-unavailable"
    try:
        completed = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            check=False,
            text=True,
            timeout=5,
        )
        return (completed.stdout or completed.stderr or "sumo-unknown").splitlines()[0].strip()
    except Exception:
        return "sumo-unknown"


def _edge_lengths(net_path: Path) -> Dict[str, float]:
    root = ET.parse(str(net_path)).getroot()
    lengths: Dict[str, float] = {}
    for edge in _iter_tag(root, "edge"):
        edge_id = str(edge.get("id") or "")
        if not edge_id or edge_id.startswith(":"):
            continue
        lane_lengths: List[float] = []
        for lane in edge:
            if _strip_ns(lane.tag) != "lane":
                continue
            try:
                lane_lengths.append(float(lane.get("length") or 0.0))
            except (TypeError, ValueError):
                continue
        if lane_lengths:
            lengths[edge_id] = max(lane_lengths)
    return lengths


def _target_vehicle_ids(route_paths: Iterable[Path]) -> Set[str]:
    target_ids: Set[str] = set()
    for route_path in route_paths:
        try:
            root = ET.parse(str(route_path)).getroot()
        except (ET.ParseError, OSError):
            continue
        routes = {
            str(route.get("id") or ""): str(route.get("edges") or "").split()
            for route in _iter_tag(root, "route")
            if route.get("id")
        }
        for vehicle in _iter_tag(root, "vehicle"):
            vehicle_id = str(vehicle.get("id") or "").strip()
            vehicle_type = str(vehicle.get("type") or "").lower()
            if not vehicle_id or ("target_bus" not in vehicle_id.lower() and "target_bus" not in vehicle_type):
                continue
            edges = routes.get(str(vehicle.get("route") or ""), [])
            nested = next((item for item in vehicle if _strip_ns(item.tag) == "route"), None)
            if nested is not None and nested.get("edges"):
                edges = str(nested.get("edges") or "").split()
            if SECTION_START_EDGE in edges and SECTION_END_EDGE in edges:
                if edges.index(SECTION_START_EDGE) < edges.index(SECTION_END_EDGE):
                    target_ids.add(vehicle_id)
    return target_ids


def build_section_metric_config(scene: Mapping[str, Any], repo_root: Path) -> Dict[str, Any]:
    sumocfg_path = _resolve_path(_scene_sumocfg_value(scene), repo_root)
    if not sumocfg_path:
        raise RuntimeError("场景缺少可用的 SUMO 配置文件，无法生成区段实测基线。")
    root = ET.parse(str(sumocfg_path)).getroot()
    net_value = next((str(item.get("value") or "").split(",", 1)[0].strip() for item in _iter_tag(root, "net-file")), "")
    net_path = (sumocfg_path.parent / net_value).resolve()
    if not net_value or not net_path.is_file():
        raise RuntimeError("SUMO 配置缺少可用路网，无法计算 J11-J12 行程距离。")
    route_paths: List[Path] = []
    for item in _iter_tag(root, "route-files"):
        for token in str(item.get("value") or "").split(","):
            candidate = (sumocfg_path.parent / token.strip()).resolve()
            if token.strip() and candidate.is_file():
                route_paths.append(candidate)
    lengths = _edge_lengths(net_path)
    missing = [edge for edge in SECTION_TRAVEL_EDGES if edge not in lengths]
    if missing:
        raise RuntimeError("SUMO 路网缺少 J11-J12 测量边：%s。" % "、".join(missing))
    version = _sumo_version()
    digest = hashlib.sha256()
    digest.update(SECTION_METRIC_VERSION.encode("utf-8"))
    digest.update(version.encode("utf-8"))
    for path in _referenced_files(sumocfg_path):
        try:
            fingerprint_path = path.relative_to(sumocfg_path.parent)
        except ValueError:
            fingerprint_path = path
        digest.update(str(fingerprint_path).replace("\\", "/").encode("utf-8"))
        digest.update(path.read_bytes())
    return {
        "fingerprint": digest.hexdigest(),
        "metricVersion": SECTION_METRIC_VERSION,
        "sumoVersion": version,
        "sumocfgPath": str(sumocfg_path),
        "edgeLengthsM": {edge: round(lengths[edge], 3) for edge in SECTION_TRAVEL_EDGES},
        "expectedVehicleIds": sorted(_target_vehicle_ids(route_paths)),
        "startEdge": SECTION_START_EDGE,
        "endEdge": SECTION_END_EDGE,
        "segmentLabel": "J11-J12",
    }


@dataclass
class SectionCycleMetricTracker:
    run_id: str
    scene_id: int
    task_id: int
    mode: str
    config: Mapping[str, Any]
    started_at: int
    active: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    completed: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    seen_target_ids: Set[str] = field(default_factory=set)
    last_sim_time_s: float = 0.0

    def update(self, vehicles: Iterable[Mapping[str, Any]], sim_time_s: float) -> None:
        sim_time = float(sim_time_s or 0.0)
        expected = set(self.config.get("expectedVehicleIds") or [])
        edge_lengths = self.config.get("edgeLengthsM") if isinstance(self.config.get("edgeLengthsM"), dict) else {}
        for vehicle in vehicles:
            vehicle_id = str(vehicle.get("vehicleId") or vehicle.get("id") or "")
            if not vehicle_id:
                continue
            target = bool(vehicle.get("targetBus")) or "target_bus" in vehicle_id.lower()
            if not target or (expected and vehicle_id not in expected):
                continue
            self.seen_target_ids.add(vehicle_id)
            edge_id = str(vehicle.get("edgeId") or "")
            lane_position = max(0.0, float(vehicle.get("lanePositionM") or 0.0))
            speed_mps = max(0.0, float(vehicle.get("speedMps") or 0.0))
            if edge_id == SECTION_START_EDGE and vehicle_id not in self.active and vehicle_id not in self.completed:
                self.active[vehicle_id] = {
                    "vehicleId": vehicle_id,
                    "routeId": str(vehicle.get("routeId") or ""),
                    "startSimTimeS": sim_time,
                    "startLanePositionM": lane_position,
                    "lastSimTimeS": sim_time,
                    "stoppedTimeS": 0.0,
                    "queueTimeS": 0.0,
                }
            state = self.active.get(vehicle_id)
            if not state:
                continue
            delta = max(0.0, min(5.0, sim_time - float(state.get("lastSimTimeS") or sim_time)))
            state["lastSimTimeS"] = sim_time
            if speed_mps < 0.1:
                state["stoppedTimeS"] = float(state.get("stoppedTimeS") or 0.0) + delta
            if speed_mps < 1.0:
                state["queueTimeS"] = float(state.get("queueTimeS") or 0.0) + delta
            if edge_id != SECTION_END_EDGE:
                continue
            distance = (
                max(0.0, float(edge_lengths.get(SECTION_START_EDGE) or 0.0) - float(state.get("startLanePositionM") or 0.0))
                + float(edge_lengths.get("201") or 0.0)
                + lane_position
            )
            travel_time = max(0.0, sim_time - float(state.get("startSimTimeS") or sim_time))
            average_speed = distance / max(1.0, travel_time) * 3.6
            self.completed[vehicle_id] = {
                **state,
                "endSimTimeS": round(sim_time, 3),
                "endLanePositionM": round(lane_position, 3),
                "distanceM": round(distance, 3),
                "travelTimeS": round(travel_time, 3),
                "averageSpeedKph": round(average_speed, 3),
                "stoppedTimeS": round(float(state.get("stoppedTimeS") or 0.0), 3),
                "queueTimeS": round(float(state.get("queueTimeS") or 0.0), 3),
            }
            self.active.pop(vehicle_id, None)
        self.last_sim_time_s = sim_time

    def progress(self) -> Dict[str, Any]:
        expected = set(self.config.get("expectedVehicleIds") or []) or set(self.seen_target_ids)
        speeds = [float(row.get("averageSpeedKph") or 0.0) for row in self.completed.values()]
        return {
            "mode": self.mode,
            "expectedBusCount": len(expected),
            "completedBusCount": len(self.completed),
            "averageSpeedKph": round(sum(speeds) / len(speeds), 3) if speeds else None,
            "simTimeS": round(self.last_sim_time_s, 3),
        }

    def finalize(self, reason: str, stopped_at: int) -> Dict[str, Any]:
        expected = set(self.config.get("expectedVehicleIds") or []) or set(self.seen_target_ids)
        completed_ids = set(self.completed)
        complete = bool(expected) and expected.issubset(completed_ids) and reason == "target-buses-completed"
        speeds = [float(row.get("averageSpeedKph") or 0.0) for row in self.completed.values()]
        return {
            "runId": self.run_id,
            "sceneId": self.scene_id,
            "taskId": self.task_id,
            "mode": self.mode,
            "status": "completed" if complete else "invalid",
            "reason": reason,
            "fingerprint": self.config.get("fingerprint") or "",
            "metricVersion": self.config.get("metricVersion") or SECTION_METRIC_VERSION,
            "expectedBusCount": len(expected),
            "completedBusCount": len(self.completed),
            "averageSpeedKph": round(sum(speeds) / len(speeds), 3) if speeds else None,
            "vehicleResults": [self.completed[key] for key in sorted(self.completed)],
            "startedAt": self.started_at,
            "completedAt": stopped_at,
            "simTimeS": round(self.last_sim_time_s, 3),
        }


def aggregate_baseline_cycles(cycles: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    grouped: Dict[str, List[Mapping[str, Any]]] = {}
    cycle_rows = [dict(item) for item in cycles]
    for cycle in cycle_rows:
        for row in cycle.get("vehicleResults") or []:
            if isinstance(row, dict) and row.get("vehicleId"):
                grouped.setdefault(str(row["vehicleId"]), []).append(row)
    vehicles: List[Dict[str, Any]] = []
    for vehicle_id in sorted(grouped):
        rows = grouped[vehicle_id]
        vehicles.append(
            {
                "vehicleId": vehicle_id,
                "averageSpeedKph": round(sum(float(row.get("averageSpeedKph") or 0.0) for row in rows) / len(rows), 3),
                "travelTimeS": round(sum(float(row.get("travelTimeS") or 0.0) for row in rows) / len(rows), 3),
                "stoppedTimeS": round(sum(float(row.get("stoppedTimeS") or 0.0) for row in rows) / len(rows), 3),
                "queueTimeS": round(sum(float(row.get("queueTimeS") or 0.0) for row in rows) / len(rows), 3),
                "sampleCount": len(rows),
            }
        )
    speeds = [float(row.get("averageSpeedKph") or 0.0) for row in vehicles]
    return {
        "cycleCount": len(cycle_rows),
        "sampleCount": len(vehicles),
        "averageSpeedKph": round(sum(speeds) / len(speeds), 3) if speeds else None,
        "vehicleResults": vehicles,
    }


def compare_control_cycle(control_cycle: Mapping[str, Any], baseline: Mapping[str, Any]) -> Dict[str, Any]:
    baseline_by_id = {
        str(row.get("vehicleId") or ""): row
        for row in baseline.get("vehicleResults") or []
        if isinstance(row, dict) and row.get("vehicleId")
    }
    paired: List[Dict[str, Any]] = []
    for row in control_cycle.get("vehicleResults") or []:
        if not isinstance(row, dict):
            continue
        vehicle_id = str(row.get("vehicleId") or "")
        base = baseline_by_id.get(vehicle_id)
        if not base:
            continue
        baseline_speed = float(base.get("averageSpeedKph") or 0.0)
        control_speed = float(row.get("averageSpeedKph") or 0.0)
        paired.append(
            {
                **dict(row),
                "baselineAverageSpeedKph": round(baseline_speed, 3),
                "improvementPct": round((control_speed - baseline_speed) / baseline_speed * 100.0, 2)
                if baseline_speed
                else None,
            }
        )
    baseline_speeds = [float(row.get("baselineAverageSpeedKph") or 0.0) for row in paired]
    control_speeds = [float(row.get("averageSpeedKph") or 0.0) for row in paired]
    baseline_avg = sum(baseline_speeds) / len(baseline_speeds) if baseline_speeds else 0.0
    control_avg = sum(control_speeds) / len(control_speeds) if control_speeds else 0.0
    return {
        "pairedSampleCount": len(paired),
        "baselineAverageSpeedKph": round(baseline_avg, 3) if paired else None,
        "controlAverageSpeedKph": round(control_avg, 3) if paired else None,
        "improvementPct": round((control_avg - baseline_avg) / baseline_avg * 100.0, 2)
        if paired and baseline_avg
        else None,
        "vehicleResults": paired,
    }
