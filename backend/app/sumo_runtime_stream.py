from __future__ import annotations

import json
import math
import queue
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from .sumo_web_assets import build_coordinate_mapper, build_projection, build_sumo_web_assets, parse_location


SUMO_RUNTIME_STEP_S = 0.2
SUMO_RUNTIME_PERSIST_INTERVAL_S = 1.0
SUMO_RUNTIME_CYCLE_MAX_S = 5000.0
SUMO_RUNTIME_DEFAULT_SPEED_RATE = 2.0
SUMO_RUNTIME_SPEED_RATES = (1.0, 2.0, 4.0)
SUMO_RUNTIME_FRAME_FPS = 5.0
SUMO_RUNTIME_MAX_PUBLISH_FPS = 10.0
CORRIDOR_EDGES = ("102", "110", "241", "231", "213", "230", "258", "259", "255", "201", "117")
CORRIDOR_SEGMENTS = (
    ("J9-J10", ("102", "110", "241", "231")),
    ("J10-J11", ("213", "230", "258", "259")),
    ("J11-J12", ("255", "201", "117")),
)
SECTION_APPROACH_LANES = ("201_0", "201_1", "201_2")
SECTION_TARGET_ROUTES = {"b72_0", "bnew_0", "v3_route_8_5_to_12"}


def _sumo_runtime_frame_advance_s(speed_rate: float) -> float:
    requested = max(SUMO_RUNTIME_STEP_S, float(speed_rate) / SUMO_RUNTIME_FRAME_FPS)
    step_count = max(1, int(round(requested / SUMO_RUNTIME_STEP_S)))
    return round(step_count * SUMO_RUNTIME_STEP_S, 3)


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _iter_tag(root: ET.Element, name: str):
    return (item for item in root.iter() if _strip_ns(item.tag) == name)


def _shape(value: Any) -> List[Tuple[float, float]]:
    points: List[Tuple[float, float]] = []
    for token in str(value or "").split():
        try:
            x, y = token.split(",", 1)
            points.append((float(x), float(y)))
        except (TypeError, ValueError):
            continue
    return points


def _center(points: List[Tuple[float, float]], fallback: Tuple[float, float]) -> Tuple[float, float]:
    if not points:
        return fallback
    return (sum(item[0] for item in points) / len(points), sum(item[1] for item in points) / len(points))


def _distance_to_segment(point: Tuple[float, float], start: Tuple[float, float], end: Tuple[float, float]) -> float:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    if dx == 0 and dy == 0:
        return math.hypot(point[0] - start[0], point[1] - start[1])
    ratio = max(0.0, min(1.0, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / (dx * dx + dy * dy)))
    nearest = (start[0] + ratio * dx, start[1] + ratio * dy)
    return math.hypot(point[0] - nearest[0], point[1] - nearest[1])


def _signal_anchor(
    center: Tuple[float, float],
    polygon: List[Tuple[float, float]],
    lane_segments: List[Tuple[Tuple[float, float], Tuple[float, float]]],
    occupied: Optional[List[Tuple[float, float]]] = None,
) -> Tuple[float, float]:
    radius = max(16.0, max((math.hypot(x - center[0], y - center[1]) for x, y in polygon), default=0.0) + 14.0)
    occupied = occupied or []
    candidates = []
    for index, (dx, dy) in enumerate(((1, 0), (0.7, 0.7), (0, 1), (-0.7, 0.7), (-1, 0), (-0.7, -0.7), (0, -1), (0.7, -0.7))):
        candidate = (center[0] + dx * radius, center[1] + dy * radius)
        clearance = min((_distance_to_segment(candidate, start, end) for start, end in lane_segments), default=radius)
        # Prefer the upper/right roadside when clear, while road clearance remains decisive.
        preference = (0.7 if dx > 0 else 0.0) + (0.35 if dy > 0 else 0.0) - index * 0.001
        separation = min((math.hypot(candidate[0] - point[0], candidate[1] - point[1]) for point in occupied), default=radius * 4)
        collision_penalty = 100.0 if separation < radius * 1.8 else 0.0
        candidates.append((clearance + preference + min(separation, radius * 4) * 0.25 - collision_penalty, candidate))
    return max(candidates, key=lambda item: item[0])[1]


def _sumo_path(value: Any, repo_root: Path) -> Optional[Path]:
    text = str(value or "").strip().strip('"')
    if not text:
        return None
    raw = Path(text).expanduser()
    candidates = [raw] if raw.is_absolute() else [repo_root / raw, repo_root.parent / raw, Path.cwd() / raw]
    return next((item.resolve() for item in candidates if item.exists()), None)


def _sumocfg_net_path(sumocfg_path: Path) -> Path:
    root = ET.parse(str(sumocfg_path)).getroot()
    value = ""
    for item in _iter_tag(root, "net-file"):
        value = str(item.get("value") or "").split(",", 1)[0].strip()
        if value:
            break
    path = (sumocfg_path.parent / value).resolve()
    if not value or not path.is_file():
        raise RuntimeError("SUMO 配置缺少可用的 net-file：%s" % sumocfg_path)
    return path


def _sumocfg_additional_paths(sumocfg_path: Path) -> List[Path]:
    root = ET.parse(str(sumocfg_path)).getroot()
    paths: List[Path] = []
    for item in _iter_tag(root, "additional-files"):
        for token in str(item.get("value") or "").split(","):
            path = (sumocfg_path.parent / token.strip()).resolve()
            if token.strip() and path.is_file():
                paths.append(path)
    return paths


def _point_along_shape(points: List[Tuple[float, float]], distance_m: float) -> Tuple[float, float]:
    if not points:
        return (0.0, 0.0)
    remaining = max(0.0, float(distance_m))
    for index in range(1, len(points)):
        start = points[index - 1]
        end = points[index]
        length = math.hypot(end[0] - start[0], end[1] - start[1])
        if length <= 0:
            continue
        if remaining <= length:
            ratio = remaining / length
            return (start[0] + (end[0] - start[0]) * ratio, start[1] + (end[1] - start[1]) * ratio)
        remaining -= length
    return points[-1]


def _station_name(station_id: str, raw_name: str) -> str:
    normalized = station_id.lower().replace("-", "_")
    if "j9_upstream" in normalized:
        return "J9上游虚拟站"
    if "j9_downstream" in normalized:
        return "J9下游虚拟站"
    if "j12_downstream" in normalized:
        return "J12下游评价站"
    if "j10" in normalized:
        return "J10虚拟站"
    if "j11" in normalized:
        return "J11虚拟站"
    if "j12" in normalized:
        return "J12虚拟站"
    if raw_name.strip() and raw_name.strip() != station_id:
        return raw_name.strip()
    return station_id or "虚拟站"


def _runtime_stations(
    sumocfg_path: Path,
    net_root: ET.Element,
    coordinate: Callable[[Tuple[float, float]], Tuple[float, float]],
) -> List[Dict[str, Any]]:
    lane_shapes = {
        str(lane.get("id") or ""): _shape(lane.get("shape"))
        for lane in _iter_tag(net_root, "lane")
        if str(lane.get("id") or "") and _shape(lane.get("shape"))
    }
    stations: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for additional_path in _sumocfg_additional_paths(sumocfg_path):
        try:
            root = ET.parse(str(additional_path)).getroot()
        except ET.ParseError:
            continue
        for stop in _iter_tag(root, "busStop"):
            station_id = str(stop.get("id") or "").strip()
            lane_id = str(stop.get("lane") or "").strip()
            station_marker = "%s %s" % (station_id, str(stop.get("name") or ""))
            if "virtual" not in station_marker.lower():
                continue
            if not station_id or station_id in seen or lane_id not in lane_shapes:
                continue
            try:
                start_pos = float(stop.get("startPos") or 0)
                end_pos = float(stop.get("endPos") or start_pos)
            except (TypeError, ValueError):
                continue
            center_pos = (start_pos + end_pos) / 2
            lng, lat = coordinate(_point_along_shape(lane_shapes[lane_id], center_pos))
            stations.append(
                {
                    "stationId": station_id,
                    "name": _station_name(station_id, str(stop.get("name") or "")),
                    "laneId": lane_id,
                    "startPosM": round(min(start_pos, end_pos), 3),
                    "endPosM": round(max(start_pos, end_pos), 3),
                    "position": {"lng": lng, "lat": lat},
                }
            )
            seen.add(station_id)
    return stations


def _prepare_runtime_scene(source_sumocfg: Path, runtime_dir: Path) -> Path:
    scene_dir = runtime_dir / "scene"
    if scene_dir.exists():
        shutil.rmtree(str(scene_dir), ignore_errors=True)
    shutil.copytree(str(source_sumocfg.parent), str(scene_dir), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    copied = scene_dir / source_sumocfg.name
    for xml_path in scene_dir.rglob("*.xml"):
        try:
            root = ET.parse(str(xml_path)).getroot()
        except ET.ParseError:
            continue
        for item in root.iter():
            for key in ("file", "value"):
                value = str(item.get(key) or "").strip()
                if ".xml" not in value.lower():
                    continue
                for token in value.split(","):
                    target = (xml_path.parent / token.strip()).resolve()
                    if target.suffix.lower() == ".xml":
                        target.parent.mkdir(parents=True, exist_ok=True)
    return copied


def _runtime_target_vehicle_ids(sumocfg_path: Path) -> set[str]:
    root = ET.parse(str(sumocfg_path)).getroot()
    route_files: List[Path] = []
    for item in _iter_tag(root, "route-files"):
        for token in str(item.get("value") or "").split(","):
            path = (sumocfg_path.parent / token.strip()).resolve()
            if token.strip() and path.is_file():
                route_files.append(path)
    target_ids: set[str] = set()
    for route_file in route_files:
        try:
            route_root = ET.parse(str(route_file)).getroot()
        except ET.ParseError:
            continue
        for vehicle in _iter_tag(route_root, "vehicle"):
            vehicle_id = str(vehicle.get("id") or "").strip()
            vehicle_type = str(vehicle.get("type") or "").lower()
            if vehicle_id and ("target_bus" in vehicle_id.lower() or "target_bus" in vehicle_type):
                target_ids.add(vehicle_id)
    return target_ids


def _sumo_cycle_completion_reason(
    target_vehicle_ids: set[str],
    completed_target_vehicle_ids: set[str],
    sim_time_s: float,
) -> str:
    if not target_vehicle_ids:
        return ""
    if target_vehicle_ids.issubset(completed_target_vehicle_ids):
        return "target-buses-completed"
    if sim_time_s >= SUMO_RUNTIME_CYCLE_MAX_S:
        return "max-sim-time"
    return ""


def _scene_sumo_config(scene: Dict[str, Any]) -> Dict[str, Any]:
    semantic = scene.get("semanticObjects") if isinstance(scene.get("semanticObjects"), dict) else {}
    direct = semantic.get("perceptionSumo") if isinstance(semantic.get("perceptionSumo"), dict) else {}
    if direct.get("enabled"):
        return dict(direct)
    sumo = semantic.get("sumo") if isinstance(semantic.get("sumo"), dict) else {}
    contract = sumo.get("traciContract") if isinstance(sumo.get("traciContract"), dict) else {}
    return {"enabled": bool(contract.get("sumocfgPath")), "sumocfgPath": contract.get("sumocfgPath") or ""}


def _scene_web_map(scene: Dict[str, Any]) -> Dict[str, Any]:
    semantic = scene.get("semanticObjects") if isinstance(scene.get("semanticObjects"), dict) else {}
    sumo = semantic.get("sumo") if isinstance(semantic.get("sumo"), dict) else {}
    return dict(sumo.get("webMap") or {}) if isinstance(sumo.get("webMap"), dict) else {}


@dataclass
class RuntimeSubscription:
    worker: "SceneSumoRuntime"
    queue: queue.Queue = field(default_factory=lambda: queue.Queue(maxsize=1))
    closed: bool = False

    def get(self, timeout: float = 15.0) -> Optional[Dict[str, Any]]:
        if self.closed:
            return None
        try:
            return self.queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.worker.unsubscribe(self)


class SceneSumoRuntime:
    def __init__(
        self,
        scene: Dict[str, Any],
        run_id: str,
        repo_root: Path,
        upload_root: Path,
        on_persist: Callable[[Dict[str, Any]], None],
        on_publish: Callable[[Dict[str, Any]], None],
        on_control_tick: Callable[[Dict[str, Any]], None],
        external_subscriber_count: Callable[[int], int],
        on_status: Callable[[int, str, str, str], None],
        on_cycle: Callable[[int, str, str, str, float], bool],
    ) -> None:
        self.scene = json.loads(json.dumps(scene, ensure_ascii=False))
        self.scene_id = int(scene.get("id") or 0)
        self.run_id = run_id
        self.repo_root = repo_root
        self.upload_root = upload_root
        self.on_persist = on_persist
        self.on_publish = on_publish
        self.on_control_tick = on_control_tick
        self.external_subscriber_count = external_subscriber_count
        self.on_status = on_status
        self.on_cycle = on_cycle
        self.stop_event = threading.Event()
        self.ready_event = threading.Event()
        self.thread = threading.Thread(target=self._run, name="sumo-scene-%s" % self.scene_id, daemon=True)
        self.lock = threading.RLock()
        self.subscribers: List[RuntimeSubscription] = []
        self.latest_frame: Dict[str, Any] = {}
        self.error = ""
        self.connection: Any = None
        self.control_queue: queue.Queue = queue.Queue()
        self.signal_extensions: Dict[str, Dict[str, Any]] = {}
        self.control_results: Dict[str, Dict[str, Any]] = {}
        self.map_config = build_runtime_map_config(scene, repo_root, upload_root)
        self.speed_rate = SUMO_RUNTIME_DEFAULT_SPEED_RATE
        self.subscribed_vehicle_ids: set[str] = set()
        self.last_persist_duration_ms = 0.0
        self.max_persist_duration_ms = 0.0
        self.last_publish_gap_ms = 0.0
        self.last_publish_monotonic = 0.0

    def start(self) -> None:
        self.thread.start()

    def wait_ready(self, timeout: float = 15.0) -> None:
        self.ready_event.wait(timeout)
        if self.error:
            raise RuntimeError(self.error)
        if not self.latest_frame:
            raise RuntimeError("SUMO 实时流启动超时，尚未收到 TraCI 帧。")

    def stop(self) -> None:
        self.stop_event.set()
        if self.thread.is_alive() and self.thread is not threading.current_thread():
            self.thread.join(timeout=4.0)

    def subscribe(self) -> RuntimeSubscription:
        subscription = RuntimeSubscription(self)
        with self.lock:
            self.subscribers.append(subscription)
            latest = dict(self.latest_frame)
        if latest:
            subscription.queue.put_nowait(latest)
        return subscription

    def unsubscribe(self, subscription: RuntimeSubscription) -> None:
        with self.lock:
            if subscription in self.subscribers:
                self.subscribers.remove(subscription)

    def subscriber_count(self) -> int:
        with self.lock:
            return sum(1 for item in self.subscribers if not item.closed)

    def runtime_settings(self) -> Dict[str, Any]:
        with self.lock:
            speed_rate = self.speed_rate
        return {
            "sceneId": self.scene_id,
            "speedRate": speed_rate,
            "allowedSpeedRates": list(SUMO_RUNTIME_SPEED_RATES),
            "running": self.thread.is_alive() and not self.stop_event.is_set(),
            "subscriberCount": self.subscriber_count(),
            "lastPersistDurationMs": round(self.last_persist_duration_ms, 3),
            "maxPersistDurationMs": round(self.max_persist_duration_ms, 3),
            "lastPublishGapMs": round(self.last_publish_gap_ms, 3),
        }

    def set_speed_rate(self, value: Any) -> Dict[str, Any]:
        try:
            speed_rate = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("SUMO 仿真档位仅支持 1x、2x 或 4x。") from exc
        if speed_rate not in SUMO_RUNTIME_SPEED_RATES:
            raise ValueError("SUMO 仿真档位仅支持 1x、2x 或 4x。")
        with self.lock:
            self.speed_rate = speed_rate
        return self.runtime_settings()

    def extend_green(
        self,
        signal_id: str,
        target_phase: int,
        requested_seconds: int,
        command_key: str = "",
        timeout: float = 3.0,
    ) -> Dict[str, Any]:
        return self._submit_control(
            {
                "action": "extend-green",
                "signalId": str(signal_id or ""),
                "targetPhase": int(target_phase),
                "requestedSeconds": int(requested_seconds),
                "commandKey": str(command_key or ""),
            },
            timeout,
        )

    def set_phase_duration(
        self,
        signal_id: str,
        target_phase: int,
        duration_s: float,
        command_key: str = "",
        timeout: float = 3.0,
    ) -> Dict[str, Any]:
        return self._submit_control(
            {
                "action": "set-phase-duration",
                "signalId": str(signal_id or ""),
                "targetPhase": int(target_phase),
                "durationS": float(duration_s),
                "commandKey": str(command_key or ""),
            },
            timeout,
        )

    def slow_down(
        self,
        vehicle_id: str,
        speed_mps: float,
        duration_s: float,
        command_key: str = "",
        timeout: float = 3.0,
    ) -> Dict[str, Any]:
        return self._submit_control(
            {
                "action": "slow-down",
                "vehicleId": str(vehicle_id or ""),
                "speedMps": float(speed_mps),
                "durationS": float(duration_s),
                "commandKey": str(command_key or ""),
            },
            timeout,
        )

    def hold_vehicle(
        self,
        vehicle_id: str,
        stop_id: str,
        duration_s: float,
        command_key: str = "",
        timeout: float = 3.0,
    ) -> Dict[str, Any]:
        return self._submit_control(
            {
                "action": "hold-vehicle",
                "vehicleId": str(vehicle_id or ""),
                "stopId": str(stop_id or ""),
                "durationS": float(duration_s),
                "commandKey": str(command_key or ""),
            },
            timeout,
        )

    def change_lane(
        self,
        vehicle_id: str,
        lane_index: int,
        duration_s: float,
        command_key: str = "",
        timeout: float = 3.0,
    ) -> Dict[str, Any]:
        return self._submit_control(
            {
                "action": "change-lane",
                "vehicleId": str(vehicle_id or ""),
                "laneIndex": int(lane_index),
                "durationS": float(duration_s),
                "commandKey": str(command_key or ""),
            },
            timeout,
        )

    def _submit_control(self, values: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        command_key = str(values.get("commandKey") or "")
        if command_key and command_key in self.control_results:
            return dict(self.control_results[command_key])
        if threading.current_thread() is self.thread:
            if self.connection is None:
                raise RuntimeError("SUMO TraCI connection 尚未就绪。")
            result = self._execute_control(self.connection, values)
            if command_key:
                self.control_results[command_key] = dict(result)
            return result
        request: Dict[str, Any] = {
            **values,
            "event": threading.Event(),
        }
        self.control_queue.put(request)
        if not request["event"].wait(timeout):
            raise RuntimeError("SUMO 控制命令执行超时。")
        if request.get("error"):
            raise RuntimeError(str(request["error"]))
        result = dict(request.get("result") or {})
        if command_key:
            self.control_results[command_key] = result
        return result

    def _publish(self, frame: Dict[str, Any]) -> None:
        published_at = time.monotonic()
        with self.lock:
            if self.last_publish_monotonic:
                self.last_publish_gap_ms = max(0.0, (published_at - self.last_publish_monotonic) * 1000.0)
            self.last_publish_monotonic = published_at
            frame["runtimePerformance"] = {
                "lastPersistDurationMs": round(self.last_persist_duration_ms, 3),
                "maxPersistDurationMs": round(self.max_persist_duration_ms, 3),
                "lastPublishGapMs": round(self.last_publish_gap_ms, 3),
            }
            self.latest_frame = frame
            subscribers = list(self.subscribers)
        for subscription in subscribers:
            if subscription.closed:
                continue
            try:
                subscription.queue.get_nowait()
            except queue.Empty:
                pass
            try:
                subscription.queue.put_nowait(frame)
            except queue.Full:
                pass
        self.on_publish(frame)

    def _run(self) -> None:
        try:
            while not self.stop_event.is_set():
                cycle = self._run_cycle()
                if self.stop_event.is_set() or not cycle:
                    break
                reason, sim_time = cycle
                previous_run_id = self.run_id
                next_run_id = "sumo-scene-%s-%s" % (self.scene_id, time.time_ns())
                self.run_id = next_run_id
                if not self.on_cycle(self.scene_id, previous_run_id, next_run_id, reason, sim_time):
                    self.run_id = previous_run_id
                    break
                self.signal_extensions.clear()
                self.control_results.clear()
                self.subscribed_vehicle_ids.clear()
        except Exception as exc:
            self.error = "SUMO 实时流失败：%s" % exc
            self.on_status(self.scene_id, self.run_id, "error", self.error)
        finally:
            self.connection = None
            self._fail_pending_control_commands(self.error or "SUMO 实时流已停止。")
            self.ready_event.set()

    def _run_cycle(self) -> Optional[Tuple[str, float]]:
        connection = None
        label = "clawtlc-scene-%s-%s" % (self.scene_id, int(time.time() * 1000))
        try:
            binary = shutil.which("sumo")
            if not binary:
                raise RuntimeError("SUMO 运行依赖缺失：未找到 sumo 命令。")
            config = _scene_sumo_config(self.scene)
            sumocfg_path = _sumo_path(config.get("sumocfgPath"), self.repo_root)
            if not sumocfg_path:
                raise RuntimeError("场景缺少可用的 SUMO 配置文件。")
            try:
                import traci  # type: ignore
            except ImportError as exc:
                raise RuntimeError("SUMO 运行依赖缺失：无法导入 traci。") from exc
            runtime_dir = self.upload_root.parent / "sumo-runtime" / ("scene-%s" % self.scene_id) / self.run_id
            runtime_dir.mkdir(parents=True, exist_ok=True)
            runtime_sumocfg = _prepare_runtime_scene(sumocfg_path, runtime_dir)
            target_vehicle_ids = _runtime_target_vehicle_ids(runtime_sumocfg)
            completed_target_vehicle_ids: set[str] = set()
            seen_target_vehicle_ids: set[str] = set()
            command = [
                binary,
                "-c",
                str(runtime_sumocfg),
                "--step-length",
                str(SUMO_RUNTIME_STEP_S),
                "--no-step-log",
                "true",
                "--quit-on-end",
                "true",
                "--tripinfo-output",
                str(runtime_dir / "tripinfo.xml"),
                "--summary-output",
                str(runtime_dir / "summary.xml"),
                "--vehroute-output",
                str(runtime_dir / "vehroutes.xml"),
            ]
            traci.start(command, label=label, verbose=False)
            connection = traci.getConnection(label)
            self.connection = connection
            sequence = 0
            next_tick = time.monotonic()
            last_persist_sim = -SUMO_RUNTIME_PERSIST_INTERVAL_S
            last_publish_at = 0.0
            while not self.stop_event.is_set():
                control_applied = self._drain_control_commands(connection)
                current_sim_time = float(connection.simulation.getTime())
                with self.lock:
                    speed_rate = self.speed_rate
                frame_advance_s = _sumo_runtime_frame_advance_s(speed_rate)
                target_sim_time = current_sim_time + frame_advance_s
                next_persist_sim = last_persist_sim + SUMO_RUNTIME_PERSIST_INTERVAL_S
                if current_sim_time + 0.001 < next_persist_sim < target_sim_time - 0.001:
                    target_sim_time = next_persist_sim
                connection.simulationStep(round(target_sim_time, 3))
                sequence += 1
                sim_time = round(float(connection.simulation.getTime()), 3)
                actual_advance_s = max(SUMO_RUNTIME_STEP_S, sim_time - current_sim_time)
                should_persist = sim_time - last_persist_sim >= SUMO_RUNTIME_PERSIST_INTERVAL_S - 0.001
                now_monotonic = time.monotonic()
                should_publish = (
                    control_applied
                    or not self.ready_event.is_set()
                    or (
                        (self.subscriber_count() > 0 or self.external_subscriber_count(self.scene_id) > 0)
                        and now_monotonic - last_publish_at >= (1.0 / SUMO_RUNTIME_MAX_PUBLISH_FPS) - 0.001
                    )
                )
                frame = None
                if should_persist or should_publish or not self.ready_event.is_set():
                    frame = self._build_frame(connection, sequence)
                    self._publish(frame)
                    if should_publish:
                        last_publish_at = now_monotonic
                    if not self.ready_event.is_set():
                        self.ready_event.set()
                arrived = {str(item) for item in connection.simulation.getArrivedIDList()}
                try:
                    arrived.update(str(item) for item in connection.simulation.getEndingTeleportIDList())
                except Exception:
                    pass
                active_target_vehicle_ids = {
                    str(item)
                    for item in connection.vehicle.getIDList()
                    if str(item) in target_vehicle_ids
                }
                completed_target_vehicle_ids.update(seen_target_vehicle_ids - active_target_vehicle_ids)
                seen_target_vehicle_ids.update(active_target_vehicle_ids)
                completed_target_vehicle_ids.update(arrived.intersection(target_vehicle_ids))
                if should_persist:
                    last_persist_sim = sim_time
                    if frame is None:
                        frame = self._build_frame(connection, sequence)
                    persist_started = time.monotonic()
                    try:
                        self.on_control_tick(frame)
                        self.on_persist(frame)
                    finally:
                        persist_duration_ms = max(0.0, (time.monotonic() - persist_started) * 1000.0)
                        with self.lock:
                            self.last_persist_duration_ms = persist_duration_ms
                            self.max_persist_duration_ms = max(self.max_persist_duration_ms, persist_duration_ms)
                cycle_reason = _sumo_cycle_completion_reason(
                    target_vehicle_ids,
                    completed_target_vehicle_ids,
                    sim_time,
                )
                if cycle_reason:
                    return cycle_reason, sim_time
                if connection.simulation.getMinExpectedNumber() <= 0:
                    self.on_status(self.scene_id, self.run_id, "done", "SUMO 仿真已完成。")
                    return None
                wall_step_s = actual_advance_s / speed_rate
                next_tick += wall_step_s
                delay = next_tick - time.monotonic()
                if delay > 0:
                    self.stop_event.wait(delay)
                elif delay < -wall_step_s * 3:
                    next_tick = time.monotonic()
            return None
        finally:
            self.connection = None
            if connection is not None:
                try:
                    connection.close(False)
                except Exception:
                    pass

    def _drain_control_commands(self, connection: Any) -> bool:
        processed = False
        while True:
            try:
                request = self.control_queue.get_nowait()
            except queue.Empty:
                return processed
            processed = True
            try:
                command_key = str(request.get("commandKey") or "")
                if command_key and command_key in self.control_results:
                    request["result"] = dict(self.control_results[command_key])
                else:
                    request["result"] = self._execute_control(connection, request)
                    if command_key:
                        self.control_results[command_key] = dict(request["result"])
            except Exception as exc:
                request["error"] = str(exc)
            finally:
                request["event"].set()

    def _fail_pending_control_commands(self, message: str) -> None:
        while True:
            try:
                request = self.control_queue.get_nowait()
            except queue.Empty:
                return
            request["error"] = message
            request["event"].set()

    def _execute_control(self, connection: Any, request: Dict[str, Any]) -> Dict[str, Any]:
        action = str(request.get("action") or "extend-green")
        if action == "extend-green":
            return self._apply_green_extension(
                connection,
                str(request.get("signalId") or ""),
                int(request.get("targetPhase") or 0),
                int(request.get("requestedSeconds") or 0),
            )
        if action == "set-phase-duration":
            return self._apply_phase_duration(
                connection,
                str(request.get("signalId") or ""),
                int(request.get("targetPhase") or 0),
                float(request.get("durationS") or 0),
            )
        if action == "slow-down":
            return self._apply_slow_down(
                connection,
                str(request.get("vehicleId") or ""),
                float(request.get("speedMps") or 0),
                float(request.get("durationS") or 0),
            )
        if action == "hold-vehicle":
            return self._apply_vehicle_hold(
                connection,
                str(request.get("vehicleId") or ""),
                str(request.get("stopId") or ""),
                float(request.get("durationS") or 0),
            )
        if action == "change-lane":
            return self._apply_change_lane(
                connection,
                str(request.get("vehicleId") or ""),
                int(request.get("laneIndex") or 0),
                float(request.get("durationS") or 0),
            )
        raise ValueError("未知 SUMO 控制动作：%s" % action)

    def _signal_phase_snapshot(self, connection: Any, signal_id: str, target_phase: int) -> Tuple[float, int, float, float]:
        signal_id = str(signal_id or "").strip()
        if not signal_id:
            raise ValueError("SUMO 信号控制命令缺少 tlLogicId。")
        if signal_id not in {str(item) for item in connection.trafficlight.getIDList()}:
            raise ValueError("SUMO 场景中不存在信号机 %s。" % signal_id)
        sim_time = float(connection.simulation.getTime())
        current_phase = int(connection.trafficlight.getPhase(signal_id))
        if current_phase != int(target_phase):
            raise RuntimeError(
                "SUMO 信号机 %s 当前相位为 %s，目标相位 %s 不可执行。"
                % (signal_id, current_phase, target_phase)
            )
        next_switch = float(connection.trafficlight.getNextSwitch(signal_id))
        return sim_time, current_phase, next_switch, max(0.0, next_switch - sim_time)

    def _apply_phase_duration(
        self,
        connection: Any,
        signal_id: str,
        target_phase: int,
        duration_s: float,
    ) -> Dict[str, Any]:
        if duration_s <= 0:
            raise ValueError("SUMO 相位剩余时长必须大于 0。")
        sim_time, current_phase, previous_next_switch, previous_remaining = self._signal_phase_snapshot(
            connection, signal_id, target_phase
        )
        connection.trafficlight.setPhaseDuration(signal_id, duration_s)
        next_switch = float(connection.trafficlight.getNextSwitch(signal_id))
        delta = next_switch - previous_next_switch
        if delta > 0:
            self.signal_extensions[signal_id] = {
                "phaseIndex": current_phase,
                "extensionS": delta,
                "nextSwitchSimTimeS": next_switch,
            }
        return {
            "state": "applied",
            "duration": round(delta, 3),
            "message": "SUMO TraCI 已将 %s 相位 %s 剩余时长设置为 %.1fs。" % (signal_id, current_phase, duration_s),
            "receivedAt": int(time.time() * 1000),
            "source": "sumo-traci",
            "signalId": signal_id,
            "targetPhase": current_phase,
            "simTimeS": round(sim_time, 3),
            "previousRemainingS": round(previous_remaining, 3),
            "remainingS": round(max(0.0, next_switch - sim_time), 3),
            "previousNextSwitchSimTimeS": round(previous_next_switch, 3),
            "nextSwitchSimTimeS": round(next_switch, 3),
        }

    def _apply_slow_down(self, connection: Any, vehicle_id: str, speed_mps: float, duration_s: float) -> Dict[str, Any]:
        if vehicle_id not in {str(item) for item in connection.vehicle.getIDList()}:
            raise ValueError("SUMO 场景中不存在运行车辆 %s。" % vehicle_id)
        if speed_mps < 0 or duration_s <= 0:
            raise ValueError("SUMO 速度引导参数无效。")
        connection.vehicle.slowDown(vehicle_id, speed_mps, duration_s)
        return {
            "state": "applied",
            "source": "sumo-traci",
            "vehicleId": vehicle_id,
            "speedMps": round(speed_mps, 3),
            "duration": round(duration_s, 3),
            "simTimeS": round(float(connection.simulation.getTime()), 3),
        }

    def _apply_vehicle_hold(self, connection: Any, vehicle_id: str, stop_id: str, duration_s: float) -> Dict[str, Any]:
        if vehicle_id not in {str(item) for item in connection.vehicle.getIDList()}:
            raise ValueError("SUMO 场景中不存在运行车辆 %s。" % vehicle_id)
        if not stop_id or duration_s <= 0:
            raise ValueError("SUMO 驻站保持参数无效。")
        connection.vehicle.setBusStop(vehicle_id, stop_id, duration=duration_s)
        return {
            "state": "applied",
            "source": "sumo-traci",
            "vehicleId": vehicle_id,
            "stopId": stop_id,
            "duration": round(duration_s, 3),
            "simTimeS": round(float(connection.simulation.getTime()), 3),
        }

    def _apply_change_lane(self, connection: Any, vehicle_id: str, lane_index: int, duration_s: float) -> Dict[str, Any]:
        if vehicle_id not in {str(item) for item in connection.vehicle.getIDList()}:
            raise ValueError("SUMO 场景中不存在运行车辆 %s。" % vehicle_id)
        if lane_index < 0 or duration_s <= 0:
            raise ValueError("SUMO 换道参数无效。")
        previous_lane = int(connection.vehicle.getLaneIndex(vehicle_id))
        connection.vehicle.changeLane(vehicle_id, lane_index, duration_s)
        return {
            "state": "applied",
            "source": "sumo-traci",
            "vehicleId": vehicle_id,
            "previousLaneIndex": previous_lane,
            "laneIndex": lane_index,
            "duration": round(duration_s, 3),
            "simTimeS": round(float(connection.simulation.getTime()), 3),
        }

    def _apply_green_extension(self, connection: Any, signal_id: str, target_phase: int, requested_seconds: int) -> Dict[str, Any]:
        signal_id = str(signal_id or "").strip()
        if not signal_id:
            raise ValueError("SUMO 绿延命令缺少 tlLogicId。")
        if requested_seconds <= 0:
            raise ValueError("SUMO 绿延秒数必须大于 0。")
        signal_ids = {str(item) for item in connection.trafficlight.getIDList()}
        if signal_id not in signal_ids:
            raise ValueError("SUMO 场景中不存在信号机 %s。" % signal_id)
        sim_time = float(connection.simulation.getTime())
        current_phase = int(connection.trafficlight.getPhase(signal_id))
        if current_phase != int(target_phase):
            raise RuntimeError(
                "SUMO 信号机 %s 当前相位为 %s，目标相位 %s 不可绿延。"
                % (signal_id, current_phase, target_phase)
            )
        previous_next_switch = float(connection.trafficlight.getNextSwitch(signal_id))
        previous_remaining = max(0.0, previous_next_switch - sim_time)
        connection.trafficlight.setPhaseDuration(signal_id, previous_remaining + requested_seconds)
        next_switch = float(connection.trafficlight.getNextSwitch(signal_id))
        applied_seconds = max(0.0, next_switch - previous_next_switch)
        self.signal_extensions[signal_id] = {
            "phaseIndex": current_phase,
            "extensionS": applied_seconds,
            "nextSwitchSimTimeS": next_switch,
        }
        return {
            "state": "applied",
            "duration": round(applied_seconds, 3),
            "message": "SUMO TraCI 已将 %s 相位 %s 延长 %.1fs。" % (signal_id, current_phase, applied_seconds),
            "receivedAt": int(time.time() * 1000),
            "source": "sumo-traci",
            "signalId": signal_id,
            "targetPhase": current_phase,
            "requestedSeconds": requested_seconds,
            "simTimeS": round(sim_time, 3),
            "previousRemainingS": round(previous_remaining, 3),
            "remainingS": round(max(0.0, next_switch - sim_time), 3),
            "previousNextSwitchSimTimeS": round(previous_next_switch, 3),
            "nextSwitchSimTimeS": round(next_switch, 3),
        }

    def _build_frame(self, connection: Any, sequence: int) -> Dict[str, Any]:
        import traci.constants as tc  # type: ignore

        sim_time = round(float(connection.simulation.getTime()), 3)
        vehicles = []
        vehicle_ids = [str(item) for item in connection.vehicle.getIDList()]
        basic_subscription_vars = tuple(
            value
            for value in (
                getattr(tc, "VAR_POSITION", None),
                getattr(tc, "VAR_ROAD_ID", None),
                getattr(tc, "VAR_LANE_ID", None),
                getattr(tc, "VAR_SPEED", None),
                getattr(tc, "VAR_ANGLE", None),
            )
            if value is not None
        )
        target_subscription_vars = tuple(
            dict.fromkeys(
                value
                for value in (
                    *basic_subscription_vars,
                    getattr(tc, "VAR_ROUTE_ID", None),
                    getattr(tc, "VAR_LANE_INDEX", None),
                    getattr(tc, "VAR_LANEPOSITION", None),
                    getattr(tc, "VAR_ROUTE_INDEX", None),
                    getattr(tc, "VAR_ACCELERATION", None),
                    getattr(tc, "VAR_LENGTH", None),
                    getattr(tc, "VAR_MINGAP", None),
                )
                if value is not None
            )
        )
        for vehicle_id in set(vehicle_ids) - self.subscribed_vehicle_ids:
            try:
                subscription_vars = (
                    target_subscription_vars
                    if "target_bus" in vehicle_id.lower()
                    else basic_subscription_vars
                )
                connection.vehicle.subscribe(vehicle_id, subscription_vars)
                self.subscribed_vehicle_ids.add(vehicle_id)
            except Exception:
                continue
        self.subscribed_vehicle_ids.intersection_update(vehicle_ids)
        subscription_results = connection.vehicle.getAllSubscriptionResults() or {}

        def value(result: Dict[Any, Any], variable: Any, fallback: Any = None) -> Any:
            if variable is not None and variable in result and result[variable] is not None:
                return result[variable]
            return fallback

        speed_by_vehicle: Dict[str, float] = {}
        for vehicle_id in vehicle_ids:
            try:
                result = subscription_results.get(vehicle_id) or {}
                target_bus = "target_bus" in vehicle_id.lower()
                position = value(result, getattr(tc, "VAR_POSITION", None))
                if not position:
                    continue
                x, y = position
                lng, lat = self.map_config["coordinateMapper"]((float(x), float(y)))
                route_id = str(value(result, getattr(tc, "VAR_ROUTE_ID", None), "") or "")
                edge_id = str(value(result, getattr(tc, "VAR_ROAD_ID", None), "") or "")
                lane_id = str(value(result, getattr(tc, "VAR_LANE_ID", None), "") or "")
                lane_index_value = value(result, getattr(tc, "VAR_LANE_INDEX", None))
                if lane_index_value is None:
                    lane_suffix = lane_id.rsplit("_", 1)[-1]
                    lane_index_value = int(lane_suffix) if lane_suffix.isdigit() else 0
                lane_index = int(lane_index_value)
                speed_mps = max(0.0, float(value(result, getattr(tc, "VAR_SPEED", None), 0.0) or 0.0))
                speed_by_vehicle[vehicle_id] = speed_mps
                leader = None
                next_tls = []
                if target_bus or route_id in SECTION_TARGET_ROUTES:
                    raw_leader = connection.vehicle.getLeader(vehicle_id, 200.0)
                    if raw_leader:
                        leader_id, gap = raw_leader
                        leader_speed = speed_by_vehicle.get(str(leader_id))
                        if leader_speed is None:
                            leader_speed = max(0.0, float(connection.vehicle.getSpeed(leader_id)))
                        leader = {
                            "vehicleId": str(leader_id),
                            "gapM": round(float(gap), 3),
                            "speedMps": round(leader_speed, 3),
                        }
                    next_tls = [
                        {
                            "tlLogicId": str(item[0]),
                            "linkIndex": int(item[1]),
                            "distanceM": round(float(item[2]), 3),
                            "state": str(item[3]),
                        }
                        for item in connection.vehicle.getNextTLS(vehicle_id)
                    ]
                vehicles.append(
                    {
                        "id": str(vehicle_id),
                        "vehicleId": str(vehicle_id),
                        "routeId": route_id,
                        "edgeId": edge_id,
                        "laneId": lane_id,
                        "laneIndex": lane_index,
                        "lanePositionM": round(
                            float(value(result, getattr(tc, "VAR_LANEPOSITION", None), 0.0) or 0.0),
                            2,
                        ),
                        "routeIndex": int(value(result, getattr(tc, "VAR_ROUTE_INDEX", None), 0) or 0),
                        "speedMps": round(speed_mps, 3),
                        "speedKph": round(speed_mps * 3.6, 2),
                        "accelerationMps2": round(
                            float(value(result, getattr(tc, "VAR_ACCELERATION", None), 0.0) or 0.0),
                            3,
                        ),
                        "angle": round(float(value(result, getattr(tc, "VAR_ANGLE", None), 0.0) or 0.0), 2),
                        "lengthM": round(float(value(result, getattr(tc, "VAR_LENGTH", None), 5.0) or 5.0), 2),
                        "minGapM": round(float(value(result, getattr(tc, "VAR_MINGAP", None), 2.5) or 2.5), 2),
                        "position": {"lng": lng, "lat": lat},
                        "targetBus": target_bus or "target" in route_id.lower(),
                        "leader": leader,
                        "nextTls": next_tls,
                        "simTimeS": sim_time,
                    }
                )
            except Exception:
                continue
        signals = []
        junctions = self.map_config.get("junctions") or []
        known = {str(item.get("tlLogicId") or item.get("junctionId") or ""): item for item in junctions}
        for signal_id in connection.trafficlight.getIDList():
            signal_id = str(signal_id)
            static = known.get(signal_id)
            if junctions and not static:
                continue
            try:
                raw_state = str(connection.trafficlight.getRedYellowGreenState(signal_id) or "")
                phase_index = int(connection.trafficlight.getPhase(signal_id))
                next_switch = float(connection.trafficlight.getNextSwitch(signal_id))
                remaining = int(math.ceil(max(0.0, next_switch - sim_time)))
                program_id = str(connection.trafficlight.getProgram(signal_id) or "")
                indices = [int(item) for item in (static or {}).get("corridorLinkIndices") or []]
                states = [raw_state[index] for index in indices if 0 <= index < len(raw_state)] or list(raw_state)
                aspect = "green" if any(item in "Gg" for item in states) else "yellow" if any(item in "Yy" for item in states) else "red" if any(item in "Rr" for item in states) else "unknown"
                nominal = 0.0
                phases = (static or {}).get("phases") or []
                if 0 <= phase_index < len(phases):
                    nominal = float(phases[phase_index].get("durationS") or 0)
                actual_duration = float(connection.trafficlight.getPhaseDuration(signal_id))
                active_extension = self.signal_extensions.get(signal_id) or {}
                active_phase = int(active_extension.get("phaseIndex")) if active_extension.get("phaseIndex") is not None else -1
                if active_phase != phase_index or abs(float(active_extension.get("nextSwitchSimTimeS") or 0) - next_switch) > 0.01:
                    self.signal_extensions.pop(signal_id, None)
                    active_extension = {}
                extension_seconds = max(
                    max(0.0, actual_duration - nominal) if nominal else 0.0,
                    float(active_extension.get("extensionS") or 0),
                )
                signals.append(
                    {
                        "junctionId": str((static or {}).get("junctionId") or signal_id),
                        "tlLogicId": signal_id,
                        "phaseIndex": phase_index,
                        "programId": program_id,
                        "rawState": raw_state,
                        "corridorAspect": aspect,
                        "remainingS": remaining,
                        "nextSwitchSimTimeS": round(next_switch, 3),
                        "extensionS": round(extension_seconds, 1),
                        "simTimeS": sim_time,
                    }
                )
            except Exception:
                continue
        lane_stats = self._lane_stats(connection, sim_time, vehicles)
        return {
            "runId": self.run_id,
            "sceneId": self.scene_id,
            "sequence": sequence,
            "eventId": "%s:%s" % (self.run_id, sequence),
            "simTimeS": sim_time,
            "streamStatus": "running",
            "speedRate": self.speed_rate,
            "timestamp": int(time.time() * 1000),
            "vehicles": vehicles,
            "signals": signals,
            "laneStats": lane_stats,
        }

    def _lane_stats(
        self,
        connection: Any,
        sim_time: float,
        vehicles: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        vehicles_by_lane: Dict[str, List[Dict[str, Any]]] = {}
        for vehicle in vehicles or []:
            lane_id = str(vehicle.get("laneId") or "")
            if lane_id:
                vehicles_by_lane.setdefault(lane_id, []).append(vehicle)

        def lane_queue(lane_id: str) -> Tuple[List[float], int, int, float]:
            lane_vehicles = vehicles_by_lane.get(lane_id)
            if lane_vehicles is None:
                vehicle_ids = list(connection.lane.getLastStepVehicleIDs(lane_id))
                lane_vehicles = [
                    {
                        "vehicleId": item,
                        "speedMps": max(0.0, float(connection.vehicle.getSpeed(item))),
                        "lengthM": float(connection.vehicle.getLength(item)),
                        "minGapM": float(connection.vehicle.getMinGap(item)),
                    }
                    for item in vehicle_ids
                ]
            speeds = [max(0.0, float(item.get("speedMps") or 0)) for item in lane_vehicles]
            halted = [item for item in lane_vehicles if float(item.get("speedMps") or 0) < 0.1]
            try:
                queue_count = int(connection.lane.getLastStepHaltingNumber(lane_id))
            except Exception:
                queue_count = len(halted)
            stopped_count = sum(1 for speed in speeds if speed < 0.5)
            queue_length_m = sum(
                float(item.get("lengthM") or 5.0) + float(item.get("minGapM") or 2.5)
                for item in halted
            )
            return speeds, queue_count, stopped_count, queue_length_m

        def run_state(queue_count: int, average_speed_kph: float) -> str:
            if queue_count > 0:
                return "排队"
            if average_speed_kph < 15.0:
                return "缓行"
            return "畅通"

        rows: List[Dict[str, Any]] = []
        for segment, edges in CORRIDOR_SEGMENTS:
            speeds: List[float] = []
            vehicle_count = 0
            queue_count = 0
            stopped_count = 0
            queue_length_m = 0.0
            for edge_id in edges:
                try:
                    for lane_index in range(int(connection.edge.getLaneNumber(edge_id))):
                        lane_id = "%s_%s" % (edge_id, lane_index)
                        ids = list(connection.lane.getLastStepVehicleIDs(lane_id))
                        lane_speeds, lane_queue_count, lane_stopped_count, lane_queue_length_m = lane_queue(lane_id)
                        speeds.extend(lane_speeds)
                        vehicle_count += len(ids)
                        queue_count += lane_queue_count
                        stopped_count += lane_stopped_count
                        queue_length_m = max(queue_length_m, lane_queue_length_m)
                except Exception:
                    continue
            average_speed_kph = round((sum(speeds) / len(speeds) * 3.6) if speeds else 0.0, 2)
            rows.append(
                {
                    "id": segment,
                    "laneId": segment,
                    "segment": segment,
                    "edgeIds": list(edges),
                    "vehicleCount": vehicle_count,
                    "averageSpeedKph": average_speed_kph,
                    "queueCount": queue_count,
                    "queueVehicleCount": queue_count,
                    "stoppedCount": stopped_count,
                    "stoppedVehicleCount": stopped_count,
                    "queueLengthM": round(queue_length_m, 2),
                    "runState": run_state(queue_count, average_speed_kph),
                    "simTimeS": sim_time,
                }
            )
        for lane_id in SECTION_APPROACH_LANES:
            try:
                vehicle_ids = list(connection.lane.getLastStepVehicleIDs(lane_id))
                speeds, queue_count, stopped_count, queue_length_m = lane_queue(lane_id)
                mean_speed = float(connection.lane.getLastStepMeanSpeed(lane_id))
                average_speed_kph = round(max(0.0, mean_speed) * 3.6, 2)
                rows.append(
                    {
                        "id": lane_id,
                        "laneId": lane_id,
                        "segment": "J12 approach",
                        "edgeIds": ["201"],
                        "vehicleCount": len(vehicle_ids),
                        "averageSpeedKph": average_speed_kph,
                        "meanSpeedMps": round(max(0.0, mean_speed), 3),
                        "queueCount": queue_count,
                        "queueVehicleCount": queue_count,
                        "stoppedCount": stopped_count,
                        "stoppedVehicleCount": stopped_count,
                        "queueLengthM": round(queue_length_m, 2),
                        "runState": run_state(queue_count, average_speed_kph),
                        "occupancy": round(float(connection.lane.getLastStepOccupancy(lane_id)), 3),
                        "simTimeS": sim_time,
                    }
                )
            except Exception:
                continue
        return rows


class SumoRuntimeManager:
    def __init__(
        self,
        repo_root: Path,
        upload_root: Path,
        on_persist: Callable[[Dict[str, Any]], None],
        on_publish: Callable[[Dict[str, Any]], None],
        on_control_tick: Callable[[Dict[str, Any]], None],
        external_subscriber_count: Callable[[int], int],
        on_status: Callable[[int, str, str, str], None],
        on_cycle: Callable[[int, str, str, str, float], bool],
    ) -> None:
        self.repo_root = repo_root
        self.upload_root = upload_root
        self.on_persist = on_persist
        self.on_publish = on_publish
        self.on_control_tick = on_control_tick
        self.external_subscriber_count = external_subscriber_count
        self.on_status = on_status
        self.on_cycle = on_cycle
        self.lock = threading.RLock()
        self.workers: Dict[int, SceneSumoRuntime] = {}
        self.map_configs: Dict[int, Dict[str, Any]] = {}

    def ensure(self, scene: Dict[str, Any], run_id: str) -> SceneSumoRuntime:
        scene_id = int(scene.get("id") or 0)
        with self.lock:
            worker = self.workers.get(scene_id)
            if worker and worker.thread.is_alive() and worker.run_id == run_id:
                return worker
            if worker:
                worker.stop()
            worker = SceneSumoRuntime(
                scene,
                run_id,
                self.repo_root,
                self.upload_root,
                self.on_persist,
                self.on_publish,
                self.on_control_tick,
                self.external_subscriber_count,
                self.on_status,
                self.on_cycle,
            )
            self.workers[scene_id] = worker
            self.map_configs[scene_id] = worker.map_config
            worker.start()
        worker.wait_ready()
        return worker

    def stop(self, scene_id: int) -> None:
        with self.lock:
            worker = self.workers.pop(scene_id, None)
        if worker:
            worker.stop()

    def latest(self, scene_id: int) -> Dict[str, Any]:
        with self.lock:
            worker = self.workers.get(scene_id)
        if not worker:
            return {}
        with worker.lock:
            return dict(worker.latest_frame)

    def runtime_settings(self, scene_id: int) -> Dict[str, Any]:
        with self.lock:
            worker = self.workers.get(int(scene_id))
        if worker:
            return worker.runtime_settings()
        return {
            "sceneId": int(scene_id),
            "speedRate": SUMO_RUNTIME_DEFAULT_SPEED_RATE,
            "allowedSpeedRates": list(SUMO_RUNTIME_SPEED_RATES),
            "running": False,
        }

    def set_speed_rate(self, scene_id: int, value: Any) -> Dict[str, Any]:
        worker = self._running_worker(scene_id)
        return worker.set_speed_rate(value)

    def extend_green(
        self,
        scene_id: int,
        signal_id: str,
        target_phase: int,
        requested_seconds: int,
        command_key: str = "",
    ) -> Dict[str, Any]:
        with self.lock:
            worker = self.workers.get(int(scene_id))
        if not worker or not worker.thread.is_alive():
            raise ValueError("当前场景没有运行中的 SUMO 感知流。")
        return worker.extend_green(signal_id, target_phase, requested_seconds, command_key)

    def set_phase_duration(
        self,
        scene_id: int,
        signal_id: str,
        target_phase: int,
        duration_s: float,
        command_key: str = "",
    ) -> Dict[str, Any]:
        worker = self._running_worker(scene_id)
        return worker.set_phase_duration(signal_id, target_phase, duration_s, command_key)

    def slow_down(
        self,
        scene_id: int,
        vehicle_id: str,
        speed_mps: float,
        duration_s: float,
        command_key: str = "",
    ) -> Dict[str, Any]:
        worker = self._running_worker(scene_id)
        return worker.slow_down(vehicle_id, speed_mps, duration_s, command_key)

    def hold_vehicle(
        self,
        scene_id: int,
        vehicle_id: str,
        stop_id: str,
        duration_s: float,
        command_key: str = "",
    ) -> Dict[str, Any]:
        worker = self._running_worker(scene_id)
        return worker.hold_vehicle(vehicle_id, stop_id, duration_s, command_key)

    def change_lane(
        self,
        scene_id: int,
        vehicle_id: str,
        lane_index: int,
        duration_s: float,
        command_key: str = "",
    ) -> Dict[str, Any]:
        worker = self._running_worker(scene_id)
        return worker.change_lane(vehicle_id, lane_index, duration_s, command_key)

    def _running_worker(self, scene_id: int) -> SceneSumoRuntime:
        with self.lock:
            worker = self.workers.get(int(scene_id))
        if not worker or not worker.thread.is_alive():
            raise ValueError("当前场景没有运行中的 SUMO 感知流。")
        return worker

    def signal_status(self, scene_id: int, signal_id: str) -> Dict[str, Any]:
        frame = self.latest(scene_id)
        signal = next(
            (
                item
                for item in frame.get("signals") or []
                if str(item.get("tlLogicId") or item.get("junctionId") or "") == str(signal_id or "")
            ),
            {},
        )
        if not signal:
            return {}
        return {
            **signal,
            "control_mode": "sumo-traci",
            "current_phase": signal.get("phaseIndex"),
            "phase_remaining": signal.get("remainingS"),
            "lamp": signal.get("corridorAspect"),
            "timestamp": frame.get("timestamp"),
        }

    def subscribe(self, scene_id: int) -> RuntimeSubscription:
        with self.lock:
            worker = self.workers.get(scene_id)
        if not worker or not worker.thread.is_alive():
            raise ValueError("当前场景没有运行中的 SUMO 感知流。")
        return worker.subscribe()

    def map_config(self, scene: Dict[str, Any]) -> Dict[str, Any]:
        scene_id = int(scene.get("id") or 0)
        with self.lock:
            cached = self.map_configs.get(scene_id)
        if cached:
            return _public_map_config(cached)
        config = build_runtime_map_config(scene, self.repo_root, self.upload_root)
        with self.lock:
            self.map_configs[scene_id] = config
        return _public_map_config(config)


def _public_map_config(config: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in config.items() if key != "coordinateMapper"}


def build_runtime_map_config(scene: Dict[str, Any], repo_root: Path, upload_root: Path) -> Dict[str, Any]:
    config = _scene_sumo_config(scene)
    sumocfg_path = _sumo_path(config.get("sumocfgPath"), repo_root)
    if not sumocfg_path:
        return {
            "engine": "maplibre",
            "webMap": _scene_web_map(scene),
            "junctions": [],
            "stations": [],
            "corridor": {"edges": list(CORRIDOR_EDGES), "segments": []},
        }
    net_path = _sumocfg_net_path(sumocfg_path)
    root = ET.parse(str(net_path)).getroot()
    web_map = _scene_web_map(scene)
    source_crs = str((web_map.get("projection") or {}).get("sourceCrs") or "")
    projection = build_projection(parse_location(root), source_crs)
    coordinate = build_coordinate_mapper(projection)
    if not web_map:
        target = upload_root / "runtime-maps" / ("scene-%s" % int(scene.get("id") or 0))
        web_map = build_sumo_web_assets(
            net_path,
            {"signals": [], "detectors": []},
            target,
            "/adapter-assets/runtime-maps/scene-%s" % int(scene.get("id") or 0),
            source_crs,
            [],
        )
    lane_segments: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []
    for lane in _iter_tag(root, "lane"):
        points = _shape(lane.get("shape"))
        lane_segments.extend((points[index - 1], points[index]) for index in range(1, len(points)))
    phases_by_signal: Dict[str, List[Dict[str, Any]]] = {}
    for logic in _iter_tag(root, "tlLogic"):
        phases_by_signal[str(logic.get("id") or "")] = [
            {"index": index, "durationS": float(phase.get("duration") or 0), "state": str(phase.get("state") or "")}
            for index, phase in enumerate(item for item in logic if _strip_ns(item.tag) == "phase")
        ]
    links_by_signal: Dict[str, List[int]] = {}
    controlled_links_by_signal: Dict[str, List[Dict[str, Any]]] = {}
    for connection in _iter_tag(root, "connection"):
        signal_id = str(connection.get("tl") or "")
        if not signal_id or str(connection.get("from") or "") not in CORRIDOR_EDGES or str(connection.get("to") or "") not in CORRIDOR_EDGES:
            continue
        try:
            link_index = int(connection.get("linkIndex") or 0)
            links_by_signal.setdefault(signal_id, []).append(link_index)
            controlled_links_by_signal.setdefault(signal_id, []).append(
                {
                    "linkIndex": link_index,
                    "fromEdge": str(connection.get("from") or ""),
                    "toEdge": str(connection.get("to") or ""),
                    "fromLane": str(connection.get("fromLane") or ""),
                    "toLane": str(connection.get("toLane") or ""),
                }
            )
        except ValueError:
            continue
    junctions = []
    occupied_anchors: List[Tuple[float, float]] = []
    preferred = {"J9", "J10", "J11", "J12"}
    for junction in _iter_tag(root, "junction"):
        junction_id = str(junction.get("id") or "")
        signal_id = str(junction.get("tl") or junction_id)
        if signal_id not in phases_by_signal or (preferred.intersection(phases_by_signal) and signal_id not in preferred):
            continue
        fallback = (float(junction.get("x") or 0), float(junction.get("y") or 0))
        polygon = _shape(junction.get("shape"))
        center = _center(polygon, fallback)
        anchor = _signal_anchor(center, polygon, lane_segments, occupied_anchors)
        occupied_anchors.append(anchor)
        controlled_links = controlled_links_by_signal.get(signal_id) or []
        movements = sorted(
            {
                "%s→%s" % (item.get("fromEdge") or "?", item.get("toEdge") or "?")
                for item in controlled_links
            }
        )
        junctions.append(
            {
                "junctionId": junction_id,
                "tlLogicId": signal_id,
                "position": {"lng": coordinate(center)[0], "lat": coordinate(center)[1]},
                "signalAnchor": {"lng": coordinate(anchor)[0], "lat": coordinate(anchor)[1]},
                "polygon": [coordinate(item) for item in polygon],
                "corridorLinkIndices": sorted(set(links_by_signal.get(signal_id) or [])),
                "controlledLinks": controlled_links,
                "movementLabel": (
                    "J9→J12 走廊方向 · %s" % " / ".join(movements)
                    if movements
                    else "J9→J12 走廊方向"
                ),
                "phases": phases_by_signal.get(signal_id) or [],
            }
        )
    order = {"J9": 9, "J10": 10, "J11": 11, "J12": 12}
    junctions.sort(key=lambda item: order.get(str(item.get("tlLogicId") or ""), 999))
    return {
        "engine": "maplibre",
        "webMap": web_map,
        "junctions": junctions,
        "stations": _runtime_stations(sumocfg_path, root, coordinate),
        "corridor": {
            "startEdge": "102",
            "endEdge": "117",
            "edges": list(CORRIDOR_EDGES),
            "segments": [{"id": name, "edgeIds": list(edges)} for name, edges in CORRIDOR_SEGMENTS],
        },
        "coordinateMapper": coordinate,
    }
