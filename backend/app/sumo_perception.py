from __future__ import annotations

import csv
import json
import math
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote


SUMO_DATA_SOURCE_ID = "sumo-perception"
SUMO_DATA_SOURCE_LABEL = "SUMO 感知数据"
_PLAYBACK_CACHE: Dict[str, Dict[str, Any]] = {}
_SUMO_MAP_CACHE: Dict[str, Dict[str, Any]] = {}
_MAX_RUNTIME_EVENTS = 300000
_MAX_CSV_ROWS = 120000
_SUMO_PLAYBACK_SPEED = 6.0
_SUMO_PLAYBACK_WINDOW_S = 3600
_SUMO_STATION_VIEW_MIN_M = 300.0
_STATION_EVENT_FEEDBACK_MAP: Dict[str, Tuple[str, str, str]] = {
    "upstream_stop_arrival": ("enter", "上游虚拟站", "v3_bs_8_5_j9_upstream_virtual"),
    "upstream_stop_departure": ("leave", "上游虚拟站", "v3_bs_8_5_j9_upstream_virtual"),
    "j9_downstream_arrival": ("enter", "J9下游虚拟站", "v3_bs_j9_downstream_virtual"),
    "j9_downstream_departure": ("leave", "J9下游虚拟站", "v3_bs_j9_downstream_virtual"),
    "downstream_stop_departure": ("leave", "J9下游虚拟站", "v3_bs_j9_downstream_virtual"),
}
_STATION_EVENT_CSV_FIELD_MAP: Dict[str, Tuple[str, str, str]] = {
    "actual_upstream_arrival_s": ("enter", "上游虚拟站", "v3_bs_8_5_j9_upstream_virtual"),
    "actual_upstream_departure_s": ("leave", "上游虚拟站", "v3_bs_8_5_j9_upstream_virtual"),
    "actual_downstream_arrival_s": ("enter", "J9下游虚拟站", "v3_bs_j9_downstream_virtual"),
    "actual_downstream_departure_s": ("leave", "J9下游虚拟站", "v3_bs_j9_downstream_virtual"),
}
_STATION_EVENT_FIELD_LABEL = {"enter": "进入虚拟站时刻", "leave": "离开虚拟站时刻"}
_STATION_EVENT_ACTION_LABEL = {"enter": "进入", "leave": "离开"}
SUMO_SENSOR_ALGORITHMS: List[Dict[str, str]] = [
    {
        "key": "sumo-object-perception",
        "name": "SUMO 对象感知算法",
        "domain": "sense",
        "input": "SUMO TraCI 车辆状态",
        "output": "车辆位置、速度、航向角、时间戳",
        "metric": "车辆数 / 刷新延迟",
        "status": "registered",
        "implementation": "sumo_perception",
    },
    {
        "key": "sumo-event-perception",
        "name": "虚拟站台进出算法",
        "domain": "sense",
        "input": "OBU / SUMO 虚拟站触发记录",
        "output": "进入虚拟站时刻、离开虚拟站时刻",
        "metric": "事件时刻 / 时间一致性",
        "status": "registered",
        "implementation": "sumo_perception",
    },
    {
        "key": "sumo-state-perception",
        "name": "SUMO 状态感知算法",
        "domain": "sense",
        "input": "SUMO 车道与车辆运行状态",
        "output": "排队车辆数、进口道排队、车道运行状态",
        "metric": "排队长度 / 车道状态",
        "status": "registered",
        "implementation": "sumo_perception",
    },
]


def sumo_task_mode(task_type: Any = "") -> str:
    text = str(task_type or "").lower()
    if "event" in text or "事件" in text:
        return "event"
    if "state" in text or "状态" in text:
        return "state"
    return "object"


def sumo_algorithm_options(task_type: Any = "") -> List[Dict[str, str]]:
    try:
        from .algorithm_catalog import get_algorithm_catalog

        catalog_algorithms = get_algorithm_catalog().algorithm_entries("sense", include_degraded=False)
        if catalog_algorithms:
            algorithms = catalog_algorithms
        else:
            algorithms = SUMO_SENSOR_ALGORITHMS
    except Exception:
        algorithms = SUMO_SENSOR_ALGORITHMS
    mode = sumo_task_mode(task_type)
    key = {
        "object": "sumo-object-perception",
        "event": "sumo-event-perception",
        "state": "sumo-state-perception",
    }.get(mode, "sumo-object-perception")
    primary = [item for item in algorithms if item.get("key") == key]
    rest = [item for item in algorithms if item.get("key") != key]
    return [dict(item) for item in primary + rest]


def sumo_algorithm_key_for_task_type(task_type: Any = "") -> str:
    options = sumo_algorithm_options(task_type)
    return str((options[0] if options else {}).get("key") or "")


def sumo_algorithm_by_key(key: Any) -> Optional[Dict[str, str]]:
    text = str(key or "").strip()
    match = next((item for item in SUMO_SENSOR_ALGORITHMS if item.get("key") == text), None)
    return dict(match) if match else None


def is_sumo_perception_algorithm(key: Any) -> bool:
    return sumo_algorithm_by_key(key) is not None


def sumo_perception_config(scene: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    semantic = scene.get("semanticObjects") if isinstance(scene, dict) else {}
    semantic = semantic if isinstance(semantic, dict) else {}
    config = semantic.get("perceptionSumo")
    if isinstance(config, dict) and config.get("enabled"):
        return dict(config)
    sumo = semantic.get("sumo")
    if isinstance(sumo, dict):
        contract = sumo.get("traciContract") if isinstance(sumo.get("traciContract"), dict) else {}
        return {
            "enabled": True,
            "moduleRoot": "",
            "sumocfgPath": str(contract.get("sumocfgPath") or ""),
            "modelConfigPath": "",
            "dispatchPlanPath": "",
            "outputDir": "",
            "runner": "run_full_prediction_module.py",
            "useGui": False,
        }
    return {}


def has_sumo_perception(scene: Optional[Dict[str, Any]]) -> bool:
    return bool(sumo_perception_config(scene))


def sumo_data_source_option(scene: Optional[Dict[str, Any]]) -> Dict[str, str]:
    config = sumo_perception_config(scene)
    detail = str(config.get("sumocfgPath") or config.get("moduleRoot") or "TraCI / SUMO")
    return {"value": SUMO_DATA_SOURCE_ID, "label": SUMO_DATA_SOURCE_LABEL, "detail": detail}


def sumo_virtual_device(scene: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    config = sumo_perception_config(scene)
    endpoint = str(config.get("sumocfgPath") or config.get("moduleRoot") or "sumo")
    return {
        "id": "sumo-traci-perception",
        "type": "SUMO TraCI",
        "name": "SUMO 感知接口",
        "vendor": "SUMO",
        "proto": "TraCI",
        "endpoint": endpoint,
        "dataConfig": SUMO_DATA_SOURCE_LABEL,
        "status": "已连接",
        "capabilities": ["vehicle_probe", "data_replay", "edge_compute"],
        "role": "SUMO 对象/事件/状态感知",
        "connected": True,
    }


def is_sumo_data_source_name(value: Any) -> bool:
    text = str(value or "").strip().lower()
    return text in {SUMO_DATA_SOURCE_ID, SUMO_DATA_SOURCE_LABEL.lower()} or "sumo" in text or "traci" in text


def clear_sumo_perception_cache() -> None:
    _PLAYBACK_CACHE.clear()
    _SUMO_MAP_CACHE.clear()


def build_sumo_perception_result(
    task: Dict[str, Any],
    scene: Dict[str, Any],
    binding: Dict[str, Any],
    static_root: Path,
    playback_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    now = int(time.time() * 1000)
    config = sumo_perception_config(scene)
    dispatch_plan = _read_dispatch_plan(config, static_root)
    frame = _build_frame(task, scene, binding, config, dispatch_plan, static_root, now, playback_context or {})
    frames = [frame]
    return {
        "taskId": task.get("id"),
        "status": "done",
        "frames": frames,
        "totalFrames": len(frames),
        "progressPercent": 100,
        "cursor": 0,
        "latestFrame": frame,
        "detectionSummary": _summarize_frame(frame),
        "source": "sumo-perception",
    }


def build_sumo_control_context(
    scene: Dict[str, Any],
    static_root: Path,
    playback_context: Optional[Dict[str, Any]] = None,
    event_window_s: float = 240.0,
    event_limit: int = 10,
) -> Dict[str, Any]:
    """Return SUMO playback facts used by station-priority control tasks."""
    now = int(time.time() * 1000)
    config = sumo_perception_config(scene)
    if not config:
        return {}
    context = playback_context or {}
    compensation_s = _sumo_playback_time_compensation_s(context)
    playback_speed = _sumo_playback_speed(context)
    playback_step_s = _sumo_playback_step_s(context)
    dispatch_plan = _read_dispatch_plan(config, static_root)
    sim_time = _sumo_playback_tick(now, context)
    playback = _read_sumo_playback(config, static_root, sim_time, now)
    vehicles = playback.get("vehicles") or _vehicle_objects(dispatch_plan, sim_time, now)
    sim_time = _sumo_playback_display_time(float(playback.get("simTimeS") or sim_time), playback_context)
    states = _lane_states(vehicles, playback.get("laneStates") or [], sim_time, now)

    timeline = playback.get("stationEventTimeline") if isinstance(playback.get("stationEventTimeline"), list) else []
    if not timeline:
        timeline = playback.get("stationEvents") if isinstance(playback.get("stationEvents"), list) else []
    if not timeline:
        timeline = _fallback_station_events(dispatch_plan, vehicles, sim_time, now)
    events = _select_station_control_events(timeline, sim_time, now, event_window_s, event_limit)
    return {
        "source": str(playback.get("source") or ""),
        "label": str(playback.get("label") or "SUMO output"),
        "simTimeS": sim_time,
        "timeRange": playback.get("timeRange"),
        "vehicles": vehicles,
        "events": events,
        "eventTimeline": _sort_station_events(timeline),
        "states": states,
        "playbackTimeCompensationS": compensation_s,
        "playbackSpeed": playback_speed,
        "playbackStepS": playback_step_s,
    }


def _select_station_control_events(
    timeline: Iterable[Dict[str, Any]],
    sim_time: float,
    now: int,
    event_window_s: float,
    event_limit: int,
) -> List[Dict[str, Any]]:
    events = _sort_station_events(timeline)
    if not events:
        return []
    current = float(sim_time or 0)
    near_events = [
        item
        for item in events
        if abs((_to_float(item.get("simTimeS")) or 0.0) - current) <= event_window_s
    ]
    if not near_events:
        near_events = sorted(events, key=lambda item: abs((_to_float(item.get("simTimeS")) or 0.0) - current))[:event_limit]
    enter_events = [item for item in near_events if str(item.get("eventKind") or "") == "enter"]
    leave_events = [item for item in near_events if str(item.get("eventKind") or "") == "leave"]
    selected = (enter_events[: max(3, event_limit // 2)] + leave_events[: max(2, event_limit // 2)])[:event_limit]
    if not selected:
        selected = near_events[:event_limit]
    return [_materialize_station_event(item, current, now) for item in _sort_station_events(selected)]


def _repo_root(static_root: Path) -> Path:
    for path in [static_root, *static_root.parents]:
        if (path / "backend").exists() and (path / "frontend").exists():
            return path
    return static_root.parents[1] if len(static_root.parents) > 1 else Path.cwd()


def _candidate_paths(path_text: Any, static_root: Path) -> List[Path]:
    text = str(path_text or "").strip()
    if not text:
        return []
    raw = Path(text)
    if raw.is_absolute():
        return [raw]
    repo_root = _repo_root(static_root)
    return [repo_root / raw, static_root / raw, Path.cwd() / raw, Path.cwd().parent / raw]


def _read_dispatch_plan(config: Dict[str, Any], static_root: Path) -> List[Dict[str, Any]]:
    for path in _candidate_paths(config.get("dispatchPlanPath"), static_root):
        try:
            if path.is_file():
                payload = json.loads(path.read_text(encoding="utf-8"))
                return payload if isinstance(payload, list) else []
        except (OSError, json.JSONDecodeError):
            continue
    return []


def _build_frame(
    task: Dict[str, Any],
    scene: Dict[str, Any],
    binding: Dict[str, Any],
    config: Dict[str, Any],
    dispatch_plan: List[Dict[str, Any]],
    static_root: Path,
    now: int,
    playback_context: Dict[str, Any],
) -> Dict[str, Any]:
    mode = _task_mode(task)
    sim_time = _sumo_playback_tick(now, playback_context)
    playback = _read_sumo_playback(config, static_root, sim_time, now)
    vehicles = playback.get("vehicles") or _vehicle_objects(dispatch_plan, sim_time, now)
    selected_obu_vehicle_ids = _selected_obu_vehicle_ids(binding) if mode == "event" else set()
    display_vehicles = _filter_vehicles_by_ids(vehicles, selected_obu_vehicle_ids) if selected_obu_vehicle_ids else vehicles
    sumo_map = _read_sumo_map(config, static_root, playback)
    if sumo_map:
        history_vehicles = playback.get("historyVehicles") if isinstance(playback.get("historyVehicles"), list) else []
        display_history_vehicles = _filter_vehicles_by_ids(history_vehicles, selected_obu_vehicle_ids) if selected_obu_vehicle_ids else history_vehicles
        sumo_map = _sumo_map_with_focus(sumo_map, display_vehicles + display_history_vehicles)
        vehicles = _place_vehicles_on_sumo_map(vehicles, sumo_map)
        display_vehicles = _filter_vehicles_by_ids(vehicles, selected_obu_vehicle_ids) if selected_obu_vehicle_ids else vehicles
        history_vehicles = _place_vehicles_on_sumo_map(history_vehicles, sumo_map)
        display_history_vehicles = _filter_vehicles_by_ids(history_vehicles, selected_obu_vehicle_ids) if selected_obu_vehicle_ids else history_vehicles
        display_vehicles = _attach_vehicle_trails(display_vehicles, display_history_vehicles)
        playback["historyVehicles"] = history_vehicles
    sim_time = _sumo_playback_display_time(float(playback.get("simTimeS") or sim_time), playback_context)
    events = _station_events(playback, dispatch_plan, vehicles, sim_time, now)
    events = _filter_events_by_selected_obu(events, binding)
    states = _lane_states(vehicles, playback.get("laneStates") or [], sim_time, now)
    svg = _build_svg(scene, display_vehicles, events, states, mode, playback, sumo_map, _frame_task_title(task, mode))
    frame_id = "sumo-%s-%s" % (task.get("id") or "task", sim_time)
    layers = _layers_for_mode(mode, vehicles, events, states)
    object_count = len(vehicles) if mode == "object" else 0
    event_count = len(events) if mode == "event" else 0
    state_count = len(states) if mode == "state" else 0
    uses_table_panel = mode in {"object", "event", "state"}
    return {
        "taskId": task.get("id"),
        "sceneId": scene.get("id"),
        "index": 0,
        "frameId": frame_id,
        "timestamp": now,
        "status": "done",
        "media": {
            "cameraUrl": _svg_data_url(svg),
            "cameraType": "image",
            "bevUrl": "" if uses_table_panel else _svg_data_url(svg),
            "bevType": "table" if uses_table_panel else "image",
        },
        "layers": layers,
        "summary": {
            "source": "sumo-perception",
            "frame": frame_id,
            "objectCount": object_count,
            "eventCount": event_count,
            "stateCount": state_count,
            "riskLevel": "medium" if mode == "state" and any(int(item.get("queueVehicleCount") or 0) >= 6 for item in states) else "low",
            "message": _summary_for_mode(mode, vehicles, events, states, playback),
            "sumocfgPath": str(config.get("sumocfgPath") or ""),
            "bindingDevices": len(binding.get("devices") or []),
            "simTimeS": sim_time,
            "playbackSource": str(playback.get("source") or ""),
            "playbackLabel": str(playback.get("label") or ""),
            "sumoMap": str(sumo_map.get("label") if sumo_map else ""),
        },
    } 


def _sumo_playback_tick(now: int, playback_context: Dict[str, Any]) -> int:
    started_at = _to_float(playback_context.get("playbackStartedAt") or playback_context.get("startedAt"))
    compensation_s = _sumo_playback_time_compensation_s(playback_context)
    playback_speed = _sumo_playback_speed(playback_context)
    if started_at is not None and started_at > 0:
        elapsed_s = max(0.0, (now - started_at) / 1000.0)
        return _sumo_playback_sim_time(elapsed_s, playback_speed, compensation_s, playback_context)
    return _sumo_playback_sim_time(now / 1000.0, playback_speed, compensation_s, playback_context) % _SUMO_PLAYBACK_WINDOW_S


def _sumo_playback_time_compensation_s(playback_context: Dict[str, Any]) -> float:
    for key in ("playbackTimeCompensationS", "simulationPlaybackTimeCompensationS", "sumoPlaybackTimeCompensationS"):
        parsed = _to_float(playback_context.get(key))
        if parsed is not None:
            return max(0.0, parsed)
    return 0.0


def _sumo_playback_speed(playback_context: Dict[str, Any]) -> float:
    for key in ("playbackSpeed", "playbackSpeedMultiplier", "simulationPlaybackSpeed", "sumoPlaybackSpeed"):
        parsed = _to_float(playback_context.get(key))
        if parsed is not None:
            return max(0.0, parsed)
    return _SUMO_PLAYBACK_SPEED


def _sumo_playback_step_s(playback_context: Dict[str, Any]) -> float:
    for key in ("playbackStepS", "simulationPlaybackStepS", "sumoPlaybackStepS"):
        parsed = _to_float(playback_context.get(key))
        if parsed is not None:
            return max(0.0, parsed)
    return 0.0


def _sumo_playback_sim_time(
    elapsed_s: float,
    playback_speed: float,
    compensation_s: float,
    playback_context: Dict[str, Any],
) -> int:
    sim_time = max(0.0, elapsed_s) * playback_speed
    sim_time = _sumo_playback_display_time(sim_time, playback_context)
    return int(sim_time + compensation_s)


def _sumo_playback_display_time(sim_time: float, playback_context: Dict[str, Any]) -> int:
    step_s = _sumo_playback_step_s(playback_context)
    if step_s > 0:
        sim_time = math.floor(sim_time / step_s) * step_s
    return int(sim_time)


def _task_mode(task: Dict[str, Any]) -> str:
    key = str(task.get("algoKey") or "")
    if key == "sumo-event-perception":
        return "event"
    if key == "sumo-state-perception":
        return "state"
    if key == "sumo-object-perception":
        return "object"
    return sumo_task_mode(task.get("typeName"))


def _layers_for_mode(
    mode: str,
    vehicles: List[Dict[str, Any]],
    events: List[Dict[str, Any]],
    states: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    if mode == "event":
        return [{"type": "events", "items": events}]
    if mode == "state":
        return [{"type": "states", "items": states}]
    return [{"type": "objects", "items": vehicles}]


def _read_sumo_playback(config: Dict[str, Any], static_root: Path, target_time: int, now: int) -> Dict[str, Any]:
    root = _resolve_output_dir(config, static_root)
    if not root:
        return {}
    runtime_path = root / "runtime_events.jsonl"
    if runtime_path.is_file():
        playback = _read_runtime_events(runtime_path, target_time, now)
        if playback.get("vehicles"):
            return playback
    csv_path = root / "vehicle_prediction_log.csv"
    if csv_path.is_file():
        playback = _read_vehicle_prediction_csv(csv_path, target_time, now)
        if playback.get("vehicles"):
            return playback
    return {}


def _read_sumo_map(config: Dict[str, Any], static_root: Path, playback: Dict[str, Any]) -> Dict[str, Any]:
    net_path = _resolve_sumo_net_path(config, static_root, playback)
    if not net_path or not net_path.is_file():
        return {}
    try:
        stat = net_path.stat()
    except OSError:
        return {}
    cache_key = "%s:%s:%s" % (net_path.resolve(), stat.st_mtime_ns, stat.st_size)
    cached = _SUMO_MAP_CACHE.get(cache_key)
    if cached is not None:
        return cached
    payload = _parse_sumo_net(net_path)
    if payload:
        payload["virtualStations"] = _virtual_stations_for_map(config, static_root, net_path, payload)
    _SUMO_MAP_CACHE.clear()
    _SUMO_MAP_CACHE[cache_key] = payload
    return payload


def _resolve_sumo_net_path(config: Dict[str, Any], static_root: Path, playback: Dict[str, Any]) -> Optional[Path]:
    for sumocfg in _candidate_paths(config.get("sumocfgPath"), static_root):
        net_path = _net_file_from_sumocfg(sumocfg)
        if net_path and net_path.is_file():
            return net_path

    output_root = _resolve_output_dir(config, static_root)
    if output_root:
        copied = sorted((output_root / "sumo_scene_copy").rglob("*.net.xml")) if (output_root / "sumo_scene_copy").exists() else []
        if copied:
            return copied[0]
        direct = sorted(output_root.rglob("*.net.xml"))
        if direct:
            return direct[0]

    playback_source = Path(str(playback.get("source") or ""))
    if playback_source:
        for parent in playback_source.parents:
            matches = sorted(parent.rglob("*.net.xml")) if parent.exists() else []
            if matches:
                return matches[0]

    module_root = str(config.get("moduleRoot") or "").strip()
    for root in _candidate_paths(module_root, static_root):
        matches = sorted(root.rglob("*.net.xml")) if root.exists() else []
        if matches:
            return matches[0]
    return None


def _net_file_from_sumocfg(sumocfg_path: Path) -> Optional[Path]:
    if not sumocfg_path.is_file():
        return None
    try:
        root = ET.parse(sumocfg_path).getroot()
    except (ET.ParseError, OSError):
        return None
    node = root.find(".//net-file")
    value = str((node.attrib.get("value") if node is not None else "") or "").strip()
    if not value:
        return None
    raw = Path(value)
    return raw if raw.is_absolute() else (sumocfg_path.parent / raw).resolve()


def _additional_files_from_sumocfg(sumocfg_path: Path) -> List[Path]:
    if not sumocfg_path.is_file():
        return []
    try:
        root = ET.parse(sumocfg_path).getroot()
    except (ET.ParseError, OSError):
        return []
    files: List[Path] = []
    for node in root.findall(".//additional-files"):
        value = str(node.attrib.get("value") or "").strip()
        if not value:
            continue
        for token in value.replace(";", ",").split(","):
            text = token.strip()
            if not text:
                continue
            raw = Path(text)
            files.append(raw if raw.is_absolute() else (sumocfg_path.parent / raw).resolve())
    return files


def _parse_sumo_net(path: Path) -> Dict[str, Any]:
    lanes = []
    bounds: Optional[List[float]] = None
    try:
        tree = ET.parse(path)
    except (ET.ParseError, OSError):
        return {}
    for edge in tree.getroot().iter("edge"):
        if edge.attrib.get("function") == "internal":
            lane_opacity = 0.36
        else:
            lane_opacity = 0.82
        edge_id = str(edge.attrib.get("id") or "")
        for lane in edge.findall("lane"):
            lane_id = str(lane.attrib.get("id") or "")
            shape = _parse_shape(lane.attrib.get("shape"))
            if len(shape) < 2:
                continue
            geom_length = _polyline_length(shape)
            sumo_length = _to_float(lane.attrib.get("length")) or geom_length
            lane_item = {
                "id": lane_id,
                "edgeId": edge_id,
                "shape": shape,
                "geomLength": geom_length,
                "sumoLength": sumo_length,
                "width": _to_float(lane.attrib.get("width")) or 3.2,
                "opacity": lane_opacity,
            }
            lanes.append(lane_item)
            for x, y in shape:
                if bounds is None:
                    bounds = [x, y, x, y]
                else:
                    bounds[0] = min(bounds[0], x)
                    bounds[1] = min(bounds[1], y)
                    bounds[2] = max(bounds[2], x)
                    bounds[3] = max(bounds[3], y)
    lane_by_id = {item["id"]: item for item in lanes}
    return {
        "source": str(path),
        "label": path.name,
        "lanes": lanes,
        "laneById": lane_by_id,
        "bounds": bounds or [0.0, 0.0, 1.0, 1.0],
    }


def _virtual_stations_for_map(
    config: Dict[str, Any],
    static_root: Path,
    net_path: Path,
    sumo_map: Dict[str, Any],
) -> List[Dict[str, Any]]:
    station_targets = _virtual_station_targets()
    stops: List[Dict[str, Any]] = []
    for path in _candidate_additional_paths(config, static_root, net_path):
        stops.extend(_bus_stops_from_additional(path))

    by_id = {str(item.get("id") or ""): item for item in stops}
    lane_by_id = sumo_map.get("laneById") if isinstance(sumo_map.get("laneById"), dict) else {}
    stations: List[Dict[str, Any]] = []
    for station_id, fallback_name in station_targets.items():
        raw = by_id.get(station_id) or _find_bus_stop_by_id_fragment(stops, station_id)
        station = _virtual_station_from_bus_stop(raw, station_id, fallback_name, lane_by_id)
        if station:
            stations.append(station)

    if stations:
        return stations
    return _fallback_virtual_stations(sumo_map, station_targets)


def _virtual_station_targets() -> Dict[str, str]:
    targets: Dict[str, str] = {}
    for _kind, station_name, station_id in list(_STATION_EVENT_FEEDBACK_MAP.values()) + list(_STATION_EVENT_CSV_FIELD_MAP.values()):
        targets[station_id] = station_name
    return targets


def _candidate_additional_paths(config: Dict[str, Any], static_root: Path, net_path: Path) -> List[Path]:
    paths: List[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key in seen or not path.is_file():
            return
        seen.add(key)
        paths.append(path)

    for sumocfg in _candidate_paths(config.get("sumocfgPath"), static_root):
        for path in _additional_files_from_sumocfg(sumocfg):
            add(path)
    for pattern in ("*.add.xml", "*additional*.xml", "*bus*.xml"):
        for path in sorted(net_path.parent.rglob(pattern)):
            add(path)
    return paths


def _bus_stops_from_additional(path: Path) -> List[Dict[str, Any]]:
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return []
    stops: List[Dict[str, Any]] = []
    for node in root.iter():
        if _strip_xml_ns(node.tag) != "busStop":
            continue
        stops.append(
            {
                "id": str(node.attrib.get("id") or ""),
                "name": str(node.attrib.get("name") or node.attrib.get("id") or ""),
                "lane": str(node.attrib.get("lane") or ""),
                "startPos": node.attrib.get("startPos"),
                "endPos": node.attrib.get("endPos"),
                "source": str(path),
            }
        )
    return stops


def _strip_xml_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find_bus_stop_by_id_fragment(stops: List[Dict[str, Any]], station_id: str) -> Optional[Dict[str, Any]]:
    station_text = station_id.lower()
    for item in stops:
        text = "%s %s" % (item.get("id") or "", item.get("name") or "")
        if station_text in text.lower() or ("upstream" in station_text and "upstream" in text.lower()) or ("downstream" in station_text and "downstream" in text.lower()):
            return item
    return None


def _virtual_station_from_bus_stop(
    raw: Optional[Dict[str, Any]],
    station_id: str,
    fallback_name: str,
    lane_by_id: Dict[str, Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    lane = lane_by_id.get(str(raw.get("lane") or ""))
    if not lane:
        return None
    start_pos = _to_float(raw.get("startPos"))
    end_pos = _to_float(raw.get("endPos"))
    lane_position = _station_lane_position(start_pos, end_pos, lane)
    world_x, world_y, heading = _point_on_lane(lane, lane_position)
    return {
        "id": station_id,
        "sourceId": raw.get("id") or station_id,
        "name": raw.get("name") or fallback_name,
        "label": fallback_name,
        "laneId": lane.get("id") or raw.get("lane") or "",
        "lanePositionM": round(lane_position, 1),
        "worldPosition": {"x": round(world_x, 2), "y": round(world_y, 2)},
        "headingDeg": round(heading, 1),
    }


def _station_lane_position(start_pos: Optional[float], end_pos: Optional[float], lane: Dict[str, Any]) -> float:
    lane_length = float(lane.get("sumoLength") or lane.get("geomLength") or 0.0)
    values = [value for value in [start_pos, end_pos] if value is not None]
    if values:
        position = sum(values) / len(values)
        if position < 0 and lane_length:
            position = max(0.0, lane_length + position)
        return max(0.0, min(lane_length or position, position))
    return lane_length * 0.5


def _fallback_virtual_stations(sumo_map: Dict[str, Any], station_targets: Dict[str, str]) -> List[Dict[str, Any]]:
    lanes = sumo_map.get("lanes") if isinstance(sumo_map.get("lanes"), list) else []
    lanes = [lane for lane in lanes if isinstance(lane, dict) and str(lane.get("id") or "").startswith("v3")]
    if not lanes:
        lanes = [lane for lane in (sumo_map.get("lanes") or []) if isinstance(lane, dict)]
    if not lanes:
        return []
    stations: List[Dict[str, Any]] = []
    for index, (station_id, station_name) in enumerate(station_targets.items()):
        lane = lanes[min(index * max(1, len(lanes) - 1), len(lanes) - 1)]
        lane_length = float(lane.get("sumoLength") or lane.get("geomLength") or 0.0)
        position = lane_length * (0.18 if index == 0 else 0.82)
        world_x, world_y, heading = _point_on_lane(lane, position)
        stations.append(
            {
                "id": station_id,
                "name": station_name,
                "label": station_name,
                "laneId": lane.get("id") or "",
                "lanePositionM": round(position, 1),
                "worldPosition": {"x": round(world_x, 2), "y": round(world_y, 2)},
                "headingDeg": round(heading, 1),
                "estimated": True,
            }
        )
    return stations


def _parse_shape(value: Any) -> List[Tuple[float, float]]:
    points: List[Tuple[float, float]] = []
    for token in str(value or "").split():
        parts = token.split(",", 1)
        if len(parts) != 2:
            continue
        x = _to_float(parts[0])
        y = _to_float(parts[1])
        if x is not None and y is not None:
            points.append((x, y))
    return points


def _place_vehicles_on_sumo_map(vehicles: List[Dict[str, Any]], sumo_map: Dict[str, Any]) -> List[Dict[str, Any]]:
    lane_by_id = sumo_map.get("laneById") if isinstance(sumo_map.get("laneById"), dict) else {}
    placed = []
    for index, item in enumerate(vehicles):
        vehicle = dict(item)
        point = _vehicle_world_on_lane(vehicle, lane_by_id)
        if point:
            world_x, world_y, heading, lane = point
            screen_x, screen_y = _project_sumo_point(world_x, world_y, sumo_map)
            vehicle["center"] = {"x": round(screen_x, 1), "y": round(screen_y, 1)}
            vehicle["worldPosition"] = {"x": round(world_x, 2), "y": round(world_y, 2)}
            vehicle["headingDeg"] = round(heading, 1)
            vehicle["mapLaneFound"] = True
        else:
            vehicle["mapLaneFound"] = False
        placed.append(vehicle)
    return placed


def _sumo_map_with_focus(sumo_map: Dict[str, Any], vehicles: List[Dict[str, Any]]) -> Dict[str, Any]:
    lane_by_id = sumo_map.get("laneById") if isinstance(sumo_map.get("laneById"), dict) else {}
    station_points: List[Tuple[float, float]] = []
    active_lane_ids = set()
    for vehicle in vehicles:
        point = _vehicle_world_on_lane(vehicle, lane_by_id)
        if not point:
            continue
        _x, _y, _heading, lane = point
        lane_id = str(lane.get("id") or "")
        active_lane_ids.add(lane_id)
    for station in sumo_map.get("virtualStations") or []:
        if not isinstance(station, dict):
            continue
        world = station.get("worldPosition") if isinstance(station.get("worldPosition"), dict) else {}
        x = _to_float(world.get("x"))
        y = _to_float(world.get("y"))
        if x is not None and y is not None:
            station_points.append((x, y))
        lane_id = str(station.get("laneId") or "")
        if lane_id:
            active_lane_ids.add(lane_id)
    if station_points:
        focused = dict(sumo_map)
        focused["viewBounds"] = _bounds_around_points(
            station_points,
            padding=70.0,
            min_size=_SUMO_STATION_VIEW_MIN_M,
        )
        focused["activeLaneIds"] = active_lane_ids
        focused["viewMode"] = "station-neighborhood"
        return focused
    focused = dict(sumo_map)
    focused["activeLaneIds"] = active_lane_ids
    focused["viewMode"] = "fixed-map"
    return focused


def _bounds_around_points(
    points: List[Tuple[float, float]],
    padding: float,
    min_size: float,
) -> List[float]:
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    width = max_x - min_x
    height = max_y - min_y
    if width < min_size:
        extra = (min_size - width) / 2
        min_x -= extra
        max_x += extra
    if height < min_size:
        extra = (min_size - height) / 2
        min_y -= extra
        max_y += extra
    return [min_x - padding, min_y - padding, max_x + padding, max_y + padding]


def _vehicle_world_on_lane(
    vehicle: Dict[str, Any],
    lane_by_id: Dict[str, Dict[str, Any]],
) -> Optional[Tuple[float, float, float, Dict[str, Any]]]:
    lane = lane_by_id.get(str(vehicle.get("laneId") or ""))
    if not lane:
        lane = _find_lane_by_edge(lane_by_id, str(vehicle.get("edgeId") or ""))
    if not lane:
        return None
    lane_position = _to_float(vehicle.get("lanePositionM")) or _to_float(vehicle.get("positionM")) or 0.0
    world_x, world_y, heading = _point_on_lane(lane, lane_position)
    return world_x, world_y, heading, lane


def _attach_vehicle_trails(vehicles: List[Dict[str, Any]], history_vehicles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    trails: Dict[str, List[Dict[str, float]]] = {}
    for item in history_vehicles:
        center = item.get("center") if isinstance(item.get("center"), dict) else {}
        vehicle_id = str(item.get("id") or "")
        if not vehicle_id or center.get("x") is None or center.get("y") is None:
            continue
        trails.setdefault(vehicle_id, []).append({"x": float(center.get("x") or 0), "y": float(center.get("y") or 0)})
    placed = []
    for item in vehicles:
        vehicle = dict(item)
        vehicle_trail = trails.get(str(vehicle.get("id") or ""), [])[-8:]
        if vehicle_trail:
            center = vehicle.get("center") if isinstance(vehicle.get("center"), dict) else {}
            if center.get("x") is not None and center.get("y") is not None:
                vehicle_trail.append({"x": float(center.get("x") or 0), "y": float(center.get("y") or 0)})
            vehicle["trail"] = vehicle_trail
        placed.append(vehicle)
    return placed


def _find_lane_by_edge(lane_by_id: Dict[str, Dict[str, Any]], edge_id: str) -> Optional[Dict[str, Any]]:
    if not edge_id:
        return None
    prefix = "%s_" % edge_id
    for lane_id, lane in lane_by_id.items():
        if lane_id.startswith(prefix):
            return lane
    return None


def _point_on_lane(lane: Dict[str, Any], lane_position: float) -> Tuple[float, float, float]:
    shape = lane.get("shape") if isinstance(lane.get("shape"), list) else []
    if not shape:
        return 0.0, 0.0, 0.0
    geom_length = float(lane.get("geomLength") or _polyline_length(shape) or 1.0)
    sumo_length = float(lane.get("sumoLength") or geom_length or 1.0)
    distance = max(0.0, min(geom_length, lane_position / sumo_length * geom_length))
    walked = 0.0
    for start, end in zip(shape, shape[1:]):
        segment = _distance(start, end)
        if segment <= 0:
            continue
        if walked + segment >= distance:
            ratio = (distance - walked) / segment
            x = start[0] + (end[0] - start[0]) * ratio
            y = start[1] + (end[1] - start[1]) * ratio
            return x, y, _angle_degrees(start, end)
        walked += segment
    start, end = shape[-2], shape[-1]
    return shape[-1][0], shape[-1][1], _angle_degrees(start, end)


def _project_sumo_point(x: float, y: float, sumo_map: Dict[str, Any]) -> Tuple[float, float]:
    bounds = sumo_map.get("viewBounds") if isinstance(sumo_map.get("viewBounds"), list) else sumo_map.get("bounds")
    bounds = bounds if isinstance(bounds, list) else [0.0, 0.0, 1.0, 1.0]
    min_x, min_y, max_x, max_y = [float(value) for value in bounds]
    width = max(1.0, max_x - min_x)
    height = max(1.0, max_y - min_y)
    left, top, view_w, view_h = 52.0, 92.0, 856.0, 350.0
    scale = min(view_w / width, view_h / height)
    draw_w = width * scale
    draw_h = height * scale
    offset_x = left + (view_w - draw_w) / 2
    offset_y = top + (view_h - draw_h) / 2
    return offset_x + (x - min_x) * scale, offset_y + (max_y - y) * scale


def _polyline_length(shape: List[Tuple[float, float]]) -> float:
    return sum(_distance(start, end) for start, end in zip(shape, shape[1:]))


def _distance(start: Tuple[float, float], end: Tuple[float, float]) -> float:
    return ((end[0] - start[0]) ** 2 + (end[1] - start[1]) ** 2) ** 0.5


def _angle_degrees(start: Tuple[float, float], end: Tuple[float, float]) -> float:
    import math

    # Convert SUMO x/y heading into the screen's 0-360 degree convention.
    return (90 - math.degrees(math.atan2(end[1] - start[1], end[0] - start[0]))) % 360


def _resolve_output_dir(config: Dict[str, Any], static_root: Path) -> Optional[Path]:
    candidates = _candidate_paths(config.get("outputDir"), static_root)
    module_root = str(config.get("moduleRoot") or "").strip()
    if not candidates and module_root:
        for root in _candidate_paths(module_root, static_root):
            candidates.append(root / "示例与验证" / "总启动运行结果")
    for base in candidates:
        if not base.exists():
            continue
        if (base / "runtime_events.jsonl").is_file() or (base / "vehicle_prediction_log.csv").is_file():
            return base
        children = [
            path
            for path in base.iterdir()
            if path.is_dir() and ((path / "runtime_events.jsonl").is_file() or (path / "vehicle_prediction_log.csv").is_file())
        ]
        if children:
            return sorted(children, key=lambda path: path.stat().st_mtime, reverse=True)[0]
    return None


def _read_runtime_events(path: Path, target_time: int, now: int) -> Dict[str, Any]:
    cache = _cached_playback(path, "runtime", lambda: _parse_runtime_events(path))
    frames = cache.get("frames") if isinstance(cache.get("frames"), dict) else {}
    if not frames:
        return {}
    sim_time, rows = _nearest_frame(frames, target_time)
    vehicles = [_vehicle_from_output_row(row, index, now) for index, row in enumerate(rows)]
    vehicles = [item for item in vehicles if item]
    history_rows = _history_rows(frames, sim_time, steps=8)
    history_vehicles = [_vehicle_from_output_row(row, index, now) for index, row in enumerate(history_rows)]
    history_vehicles = [item for item in history_vehicles if item]
    station_events = _station_events_for_time(cache.get("stationEvents") or [], sim_time, now)
    return {
        "available": True,
        "source": str(path),
        "label": "runtime_events.jsonl",
        "simTimeS": sim_time,
        "vehicles": vehicles,
        "historyVehicles": history_vehicles,
        "stationEvents": station_events,
        "stationEventTimeline": cache.get("stationEvents") or [],
        "laneStates": [],
        "timeRange": cache.get("timeRange"),
    }


def _parse_runtime_events(path: Path) -> Dict[str, Any]:
    frames: Dict[float, List[Dict[str, Any]]] = {}
    station_events: List[Dict[str, Any]] = []
    seen_station_events = set()
    with path.open("r", encoding="utf-8", errors="ignore") as handle:
        for index, line in enumerate(handle):
            if index >= _MAX_RUNTIME_EVENTS:
                break
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            event_type = str(row.get("event_type") or "").upper()
            if event_type == "FEEDBACK":
                event = _station_event_from_feedback(row)
                if event:
                    key = str(event.get("id") or "")
                    if key not in seen_station_events:
                        seen_station_events.add(key)
                        station_events.append(event)
                continue
            if event_type != "PERCEIVE":
                continue
            if not _truthy(row.get("is_loaded")):
                continue
            sim_time = _to_float(row.get("sim_time_s"))
            if sim_time is None:
                continue
            frames.setdefault(sim_time, []).append(row)
    return {
        "frames": frames,
        "stationEvents": _sort_station_events(station_events),
        "timeRange": _time_range(frames),
    }


def _read_vehicle_prediction_csv(path: Path, target_time: int, now: int) -> Dict[str, Any]:
    cache = _cached_playback(path, "csv", lambda: _parse_vehicle_prediction_csv(path))
    frames = cache.get("frames") if isinstance(cache.get("frames"), dict) else {}
    if not frames:
        return {}
    sim_time, rows = _nearest_frame(frames, target_time)
    vehicles = [_vehicle_from_output_row(row, index, now) for index, row in enumerate(rows)]
    vehicles = [item for item in vehicles if item]
    history_rows = _history_rows(frames, sim_time, steps=8)
    history_vehicles = [_vehicle_from_output_row(row, index, now) for index, row in enumerate(history_rows)]
    history_vehicles = [item for item in history_vehicles if item]
    station_events = _station_events_for_time(cache.get("stationEvents") or [], sim_time, now)
    return {
        "available": True,
        "source": str(path),
        "label": "vehicle_prediction_log.csv",
        "simTimeS": sim_time,
        "vehicles": vehicles,
        "historyVehicles": history_vehicles,
        "stationEvents": station_events,
        "stationEventTimeline": cache.get("stationEvents") or [],
        "laneStates": [],
        "timeRange": cache.get("timeRange"),
    }


def _parse_vehicle_prediction_csv(path: Path) -> Dict[str, Any]:
    frames: Dict[float, List[Dict[str, Any]]] = {}
    station_events: List[Dict[str, Any]] = []
    seen_station_events = set()
    with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as handle:
        reader = csv.DictReader(handle)
        for index, row in enumerate(reader):
            if index >= _MAX_CSV_ROWS:
                break
            for event in _station_events_from_prediction_row(row):
                key = str(event.get("id") or "")
                if key and key not in seen_station_events:
                    seen_station_events.add(key)
                    station_events.append(event)
            stage = str(row.get("stage") or row.get("current_stage") or "")
            if "not_loaded" in stage:
                continue
            sim_time = _to_float(row.get("sim_time_s"))
            if sim_time is None:
                continue
            frames.setdefault(sim_time, []).append(row)
    return {
        "frames": frames,
        "stationEvents": _sort_station_events(station_events),
        "timeRange": _time_range(frames),
    }


def _station_event_from_feedback(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    event_name = str(row.get("feedback_event") or "").strip()
    definition = _STATION_EVENT_FEEDBACK_MAP.get(event_name)
    if not definition:
        return None
    vehicle_id = str(row.get("vehicle_id") or row.get("bus_id") or "").strip()
    sim_time = _to_float(row.get("actual_time_s")) or _to_float(row.get("sim_time_s"))
    return _station_event_base(vehicle_id, definition, sim_time, "runtime_events.jsonl", event_name)


def _station_events_from_prediction_row(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    vehicle_id = str(row.get("bus_id") or row.get("vehicle_id") or "").strip()
    events = []
    for field, definition in _STATION_EVENT_CSV_FIELD_MAP.items():
        sim_time = _to_float(row.get(field))
        event = _station_event_base(vehicle_id, definition, sim_time, "vehicle_prediction_log.csv", field)
        if event:
            events.append(event)
    return events


def _station_event_base(
    vehicle_id: str,
    definition: Tuple[str, str, str],
    sim_time: Optional[float],
    source: str,
    source_event: str,
) -> Optional[Dict[str, Any]]:
    if not vehicle_id or sim_time is None:
        return None
    kind, station_name, station_id = definition
    action = _STATION_EVENT_ACTION_LABEL.get(kind, kind)
    field_label = _STATION_EVENT_FIELD_LABEL.get(kind, "虚拟站事件时刻")
    rounded_time = round(float(sim_time), 1)
    return {
        "id": "%s-%s-%s-%.1f" % (vehicle_id, station_id, kind, rounded_time),
        "type": "virtual-station-%s" % kind,
        "eventKind": kind,
        "fieldLabel": field_label,
        "level": "info",
        "label": "%s %s%s" % (vehicle_id, action, station_name),
        "busId": vehicle_id,
        "stationId": station_id,
        "stationName": station_name,
        "simTimeS": rounded_time,
        "source": source,
        "sourceEvent": source_event,
    }


def _sort_station_events(events: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(
        [dict(item) for item in events if isinstance(item, dict)],
        key=lambda item: (
            _to_float(item.get("simTimeS")) or 0.0,
            str(item.get("busId") or ""),
            str(item.get("eventKind") or ""),
        ),
    )


def _station_events_for_time(
    timeline: Iterable[Dict[str, Any]],
    sim_time: float,
    now: int,
    limit: int = 8,
) -> List[Dict[str, Any]]:
    events = _sort_station_events(timeline)
    if not events:
        return []
    current = float(sim_time or 0)
    recent = [
        item
        for item in events
        if (_to_float(item.get("simTimeS")) or 0.0) <= current
        and current - (_to_float(item.get("simTimeS")) or 0.0) <= 180
    ][-4:]
    upcoming = [
        item
        for item in events
        if current < (_to_float(item.get("simTimeS")) or 0.0) <= current + 180
    ][: max(0, limit - len(recent))]
    selected = recent + upcoming
    if not selected:
        selected = sorted(events, key=lambda item: abs((_to_float(item.get("simTimeS")) or 0.0) - current))[:limit]
    return [_materialize_station_event(item, current, now) for item in _sort_station_events(selected)[:limit]]


def _materialize_station_event(item: Dict[str, Any], current_sim_time: float, now: int) -> Dict[str, Any]:
    event = dict(item)
    event_sim_time = _to_float(event.get("simTimeS")) or 0.0
    delta = event_sim_time - current_sim_time
    event["eventTime"] = int(now + delta * 1000)
    event["timestamp"] = now
    event["relativeSimTimeS"] = round(delta, 1)
    event["active"] = abs(delta) <= 3
    return event


def _cached_playback(path: Path, kind: str, loader) -> Dict[str, Any]:
    try:
        stat = path.stat()
    except OSError:
        return {}
    cache_key = "%s:%s:%s:%s" % (kind, path.resolve(), stat.st_mtime_ns, stat.st_size)
    cached = _PLAYBACK_CACHE.get(cache_key)
    if cached is not None:
        return cached
    payload = loader()
    _PLAYBACK_CACHE.clear()
    _PLAYBACK_CACHE[cache_key] = payload
    return payload


def _nearest_frame(frames: Dict[float, List[Dict[str, Any]]], target_time: int) -> Tuple[float, List[Dict[str, Any]]]:
    times = sorted(frames)
    if not times:
        return 0.0, []
    max_count = max(len(frames.get(value) or []) for value in times)
    rich_threshold = min(3, max_count)
    rich_times = [value for value in times if len(frames.get(value) or []) >= rich_threshold]
    moving_times = [
        value
        for value in rich_times
        if _frame_motion_score(frames.get(value) or []) > 0.2
    ]
    playback_times = moving_times or rich_times or times
    sim_time = playback_times[target_time % len(playback_times)]
    return sim_time, frames.get(sim_time) or []


def _time_range(frames: Dict[float, List[Dict[str, Any]]]) -> Dict[str, float]:
    if not frames:
        return {"min": 0.0, "max": 0.0}
    times = sorted(frames)
    return {"min": float(times[0]), "max": float(times[-1])}


def _history_rows(frames: Dict[float, List[Dict[str, Any]]], sim_time: float, steps: int = 6) -> List[Dict[str, Any]]:
    times = [value for value in sorted(frames) if value < sim_time]
    rows: List[Dict[str, Any]] = []
    for value in times[-steps:]:
        rows.extend(frames.get(value) or [])
    return rows


def _frame_motion_score(rows: List[Dict[str, Any]]) -> float:
    return sum(max(0.0, _to_float(row.get("speed_mps")) or _to_float(row.get("effective_speed_mps")) or 0.0) for row in rows)


def _vehicle_from_output_row(row: Dict[str, Any], index: int, now: int) -> Dict[str, Any]:
    vehicle_id = str(row.get("vehicle_id") or row.get("bus_id") or row.get("id") or "sumo_bus_%02d" % (index + 1))
    lane_id = str(row.get("lane_id") or "")
    edge_id = str(row.get("edge_id") or "")
    lane_position = _to_float(row.get("lane_position_m"))
    position = _to_float(row.get("position_m"))
    distance = _to_float(row.get("distance_to_stopline_m"))
    speed_mps = _to_float(row.get("speed_mps")) or _to_float(row.get("effective_speed_mps")) or 0.0
    sim_time = _to_float(row.get("sim_time_s")) or 0.0
    lane_index = _lane_index(lane_id, index)
    axis = lane_position if lane_position is not None else (position if position is not None else sim_time * max(speed_mps, 1.0))
    x = round(80 + (float(axis) % 760), 1)
    y = round(132 + lane_index * 86, 1)
    heading = _heading_for_lane(lane_id, edge_id, lane_index)
    return {
        "id": vehicle_id,
        "type": "bus",
        "label": "%s · %.1fkm/h · %.1f°" % (vehicle_id, speed_mps * 3.6, heading),
        "confidence": 1,
        "center": {"x": x, "y": y},
        "timestamp": now,
        "simTimeS": sim_time,
        "longitude": round(121.236 + x / 100000, 7),
        "latitude": round(31.284 + y / 100000, 7),
        "speedMps": round(speed_mps, 2),
        "speedKph": round(speed_mps * 3.6, 1),
        "headingDeg": heading,
        "roadSegment": edge_id or "SUMO edge",
        "edgeId": edge_id,
        "laneId": lane_id or "SUMO lane",
        "lanePositionM": round(lane_position, 1) if lane_position is not None else None,
        "positionM": round(position, 1) if position is not None else (round(lane_position, 1) if lane_position is not None else None),
        "distanceToJ9StopLineM": round(distance, 1) if distance is not None else None,
        "stage": str(row.get("current_stage") or row.get("stage") or ""),
    }


def _vehicle_objects(dispatch_plan: List[Dict[str, Any]], sim_time: int, now: int) -> List[Dict[str, Any]]:
    plan = dispatch_plan[:6] if dispatch_plan else []
    if not plan:
        plan = [{"bus_id": "sumo_bus_%02d" % index, "planned_departure_time_s": (index - 1) * 180.0} for index in range(1, 7)]
    vehicles = []
    for index, row in enumerate(plan):
        bus_id = str(row.get("bus_id") or row.get("vehicle_id") or "sumo_bus_%02d" % (index + 1))
        depart = float(row.get("planned_departure_time_s") or index * 180)
        elapsed = max(0.0, (sim_time - depart) % 900)
        speed_mps = round(7.5 + ((index * 1.7 + elapsed / 40) % 5.2), 2)
        heading = round(86 + ((index * 9 + elapsed / 30) % 24), 1)
        x = round(80 + ((elapsed * 0.72 + index * 92) % 700), 1)
        y = round(118 + (index % 3) * 82, 1)
        distance = max(0.0, round(620 - elapsed * speed_mps * 0.35 + index * 18, 1))
        lane_position = round((elapsed * speed_mps) % 760, 1)
        vehicles.append(
            {
                "id": bus_id,
                "type": "bus",
                "label": "%s · %.1fm/s · %.1f°" % (bus_id, speed_mps, heading),
                "confidence": 1,
                "center": {"x": x, "y": y},
                "timestamp": now,
                "simTimeS": sim_time,
                "longitude": round(121.236 + x / 100000, 7),
                "latitude": round(31.284 + y / 100000, 7),
                "speedMps": speed_mps,
                "speedKph": round(speed_mps * 3.6, 1),
                "headingDeg": heading,
                "roadSegment": "8.5 发车点-J9",
                "edgeId": "synthetic",
                "laneId": "J9_in_%s" % ((index % 3) + 1),
                "lanePositionM": lane_position,
                "positionM": lane_position,
                "distanceToJ9StopLineM": distance,
            }
        )
    return vehicles


def _station_events(
    playback: Dict[str, Any],
    dispatch_plan: List[Dict[str, Any]],
    vehicles: List[Dict[str, Any]],
    sim_time: int,
    now: int,
) -> List[Dict[str, Any]]:
    station_events = playback.get("stationEvents") if isinstance(playback.get("stationEvents"), list) else []
    if station_events:
        return [dict(item) for item in station_events if isinstance(item, dict)]

    timeline = playback.get("stationEventTimeline") if isinstance(playback.get("stationEventTimeline"), list) else []
    if timeline:
        return _station_events_for_time(timeline, sim_time, now)

    return _fallback_station_events(dispatch_plan, vehicles, sim_time, now)


def _fallback_station_events(
    dispatch_plan: List[Dict[str, Any]],
    vehicles: List[Dict[str, Any]],
    sim_time: int,
    now: int,
) -> List[Dict[str, Any]]:
    plan = dispatch_plan[:4] if dispatch_plan else [
        {"bus_id": item.get("id"), "planned_departure_time_s": index * 160.0}
        for index, item in enumerate(vehicles[:4])
    ]
    templates: List[Tuple[float, Tuple[str, str, str]]] = [
        (35.0, ("enter", "上游虚拟站", "v3_bs_8_5_j9_upstream_virtual")),
        (65.0, ("leave", "上游虚拟站", "v3_bs_8_5_j9_upstream_virtual")),
        (205.0, ("enter", "J9下游虚拟站", "v3_bs_j9_downstream_virtual")),
        (235.0, ("leave", "J9下游虚拟站", "v3_bs_j9_downstream_virtual")),
    ]
    timeline = []
    for index, row in enumerate(plan):
        bus_id = str(row.get("bus_id") or row.get("vehicle_id") or "sumo_bus_%02d" % (index + 1))
        depart = float(row.get("planned_departure_time_s") or index * 180)
        for offset, definition in templates:
            event = _station_event_base(bus_id, definition, depart + offset, "dispatch_plan", "estimated")
            if event:
                event["estimated"] = True
                timeline.append(event)
    return _station_events_for_time(timeline, sim_time, now)


def _filter_events_by_selected_obu(events: List[Dict[str, Any]], binding: Dict[str, Any]) -> List[Dict[str, Any]]:
    vehicle_ids = _selected_obu_vehicle_ids(binding)
    if not vehicle_ids:
        return events
    return [item for item in events if str(item.get("busId") or "") in vehicle_ids]


def _filter_vehicles_by_ids(vehicles: List[Dict[str, Any]], vehicle_ids: set) -> List[Dict[str, Any]]:
    if not vehicle_ids:
        return vehicles
    return [item for item in vehicles if str(item.get("id") or item.get("vehicleId") or "") in vehicle_ids]


def _selected_obu_vehicle_ids(binding: Dict[str, Any]) -> set:
    devices = binding.get("devices") if isinstance(binding.get("devices"), list) else []
    selected = set()
    for device in devices:
        if not isinstance(device, dict):
            continue
        text = " ".join(
            str(device.get(key) or "")
            for key in ["id", "name", "type", "proto", "endpoint", "dataConfig", "data_config", "role"]
        )
        if "obu" not in text.lower() and "车载" not in text and "车辆" not in text:
            continue
        selected.update(_vehicle_ids_from_text(text))
    return selected


def _vehicle_ids_from_text(text: str) -> set:
    import re

    vehicle_ids = set(re.findall(r"v3_target_bus_\d+", text, flags=re.I))
    vehicle_ids.update(re.findall(r"target_bus_\d+", text, flags=re.I))
    normalized = set()
    for item in vehicle_ids:
        value = item
        if value.startswith("target_bus_"):
            value = "v3_%s" % value
        normalized.add(value)
    return normalized


def _lane_states(
    vehicles: List[Dict[str, Any]],
    output_states: Iterable[Dict[str, Any]],
    sim_time: int,
    now: int,
) -> List[Dict[str, Any]]:
    states = []
    for item in output_states:
        if isinstance(item, dict):
            states.append(dict(item))
    if states:
        return [_enrich_lane_state(item, vehicles, index, sim_time, now) for index, item in enumerate(states)]
    lanes = sorted({str(item.get("laneId") or "") for item in vehicles if item.get("laneId")})[:4] or ["J9_in_1", "J9_in_2", "J9_in_3"]
    states = []
    for index, lane_id in enumerate(lanes):
        lane_vehicles = [item for item in vehicles if item.get("laneId") == lane_id]
        near_stop = [
            item
            for item in lane_vehicles
            if item.get("distanceToJ9StopLineM") in (None, "") or float(item.get("distanceToJ9StopLineM") or 0) <= 120
        ]
        slow = [item for item in near_stop if float(item.get("speedKph") or 0) < 12]
        dynamic_wave = int((sim_time / 45 + index * 2) % 7)
        queue_count = max(len(slow), dynamic_wave)
        stopped = len([item for item in lane_vehicles if float(item.get("speedKph") or 0) < 3])
        avg_speed = _average([float(item.get("speedKph") or 0) for item in lane_vehicles]) if lane_vehicles else max(0.0, 18 - queue_count * 1.8)
        states.append(
            {
                "id": "state-%s" % lane_id,
                "type": "lane-state",
                "label": "J9进口道 %s" % lane_id,
                "timestamp": now,
                "approach": "J9进口道",
                "laneId": lane_id,
                "queueVehicleCount": queue_count,
                "queueLengthM": round(queue_count * 7.8, 1),
                "stoppedVehicleCount": stopped,
                "averageSpeedKph": round(avg_speed, 1),
                "tailPositionM": round(145 + queue_count * 7.8 + index * 12, 1),
                "frontQueueVehicles": [str(item.get("id")) for item in lane_vehicles[:3]],
                "vehicleCount": len(lane_vehicles),
                "center": _state_center(lane_vehicles, index),
                "runState": "排队" if queue_count >= 6 else ("缓行" if queue_count >= 3 else "畅通"),
            }
        )
    return states


def _enrich_lane_state(
    state: Dict[str, Any],
    vehicles: List[Dict[str, Any]],
    index: int,
    sim_time: int,
    now: int,
) -> Dict[str, Any]:
    lane_id = str(state.get("laneId") or state.get("lane_id") or "")
    lane_vehicles = [item for item in vehicles if str(item.get("laneId") or "") == lane_id] if lane_id else []
    enriched = dict(state)
    enriched["id"] = str(enriched.get("id") or "state-%s" % (lane_id or index + 1))
    enriched["type"] = str(enriched.get("type") or "lane-state")
    enriched["label"] = str(enriched.get("label") or "J9进口道 %s" % (lane_id or index + 1))
    enriched["timestamp"] = enriched.get("timestamp") or now
    enriched["laneId"] = lane_id or str(enriched.get("label") or "")
    if "queueVehicleCount" not in enriched:
        slow = [item for item in lane_vehicles if float(item.get("speedKph") or 0) < 12]
        enriched["queueVehicleCount"] = max(len(slow), int((sim_time / 45 + index * 2) % 7))
    if "queueLengthM" not in enriched:
        enriched["queueLengthM"] = round(float(enriched.get("queueVehicleCount") or 0) * 7.8, 1)
    if "stoppedVehicleCount" not in enriched:
        enriched["stoppedVehicleCount"] = len([item for item in lane_vehicles if float(item.get("speedKph") or 0) < 3])
    if "averageSpeedKph" not in enriched:
        enriched["averageSpeedKph"] = round(_average([float(item.get("speedKph") or 0) for item in lane_vehicles]), 1) if lane_vehicles else 0
    if "frontQueueVehicles" not in enriched:
        enriched["frontQueueVehicles"] = [str(item.get("id")) for item in lane_vehicles[:3]]
    if "vehicleCount" not in enriched:
        enriched["vehicleCount"] = len(lane_vehicles)
    if not isinstance(enriched.get("center"), dict):
        enriched["center"] = _state_center(lane_vehicles, index)
    if not enriched.get("runState"):
        queue_count = int(enriched.get("queueVehicleCount") or 0)
        enriched["runState"] = "排队" if queue_count >= 6 else ("缓行" if queue_count >= 3 else "畅通")
    return enriched


def _state_center(lane_vehicles: List[Dict[str, Any]], index: int) -> Dict[str, float]:
    centers = [
        item.get("center")
        for item in lane_vehicles
        if isinstance(item.get("center"), dict)
        and item["center"].get("x") is not None
        and item["center"].get("y") is not None
    ]
    if centers:
        return {
            "x": round(_average([float(center.get("x") or 0) for center in centers]), 1),
            "y": round(_average([float(center.get("y") or 0) for center in centers]), 1),
        }
    return {"x": 160.0, "y": round(162 + index * 58, 1)}


def _summary_for_mode(
    mode: str,
    vehicles: List[Dict[str, Any]],
    events: List[Dict[str, Any]],
    states: List[Dict[str, Any]],
    playback: Dict[str, Any],
) -> str:
    source = "SUMO 输出回放" if playback.get("available") else "SUMO 任务配置"
    if mode == "event":
        return "%s：进入/离开虚拟站时刻已生成，共 %s 条。" % (source, len(events))
    if mode == "state":
        queue_total = sum(int(item.get("queueVehicleCount") or 0) for item in states)
        slow_lanes = len([item for item in states if item.get("runState") != "畅通"])
        return "%s：J9进口道排队车辆 %s 辆，缓行/排队车道 %s 条。" % (source, queue_total, slow_lanes)
    return "%s：当前帧车辆位置、速度、航向角和时间戳已生成，共 %s 辆。" % (source, len(vehicles))


def _summarize_frame(frame: Dict[str, Any]) -> Dict[str, Any]:
    layers = frame.get("layers") if isinstance(frame.get("layers"), list) else []
    objects = next((layer.get("items") or [] for layer in layers if layer.get("type") == "objects"), [])
    events = next((layer.get("items") or [] for layer in layers if layer.get("type") == "events"), [])
    states = next((layer.get("items") or [] for layer in layers if layer.get("type") == "states"), [])
    return {
        "totalObjects": len(objects),
        "totalEvents": len(events),
        "totalStates": len(states),
        "byType": {"bus": len([item for item in objects if item.get("type") == "bus"])},
    }


def _build_svg(
    scene: Dict[str, Any],
    vehicles: List[Dict[str, Any]],
    events: List[Dict[str, Any]],
    states: List[Dict[str, Any]],
    mode: str,
    playback: Dict[str, Any],
    sumo_map: Dict[str, Any],
    task_title: str,
) -> str:
    vehicle_nodes = _vehicle_svg_nodes(vehicles, animated=bool(playback.get("available"))) if mode in {"object", "event", "state"} else ""
    vehicle_layer = '<g clip-path="url(#mapClip)">%s</g>' % vehicle_nodes if vehicle_nodes else ""
    event_nodes = ""
    queue_nodes = ""
    map_nodes = _sumo_map_svg_nodes(sumo_map, vehicles) if sumo_map else _fallback_road_svg_nodes()
    scene_title = str(scene.get("name") or "当前场景")
    sim_time = playback.get("simTimeS")
    sim_label = "仿真 %.1fs" % float(sim_time) if sim_time not in (None, "") else "仿真回放"
    return """
<svg xmlns="http://www.w3.org/2000/svg" width="960" height="540" viewBox="0 0 960 540">
  <defs>
    <linearGradient id="bg" x1="0" x2="1" y1="0" y2="1">
      <stop offset="0" stop-color="#0b2f45"/>
      <stop offset="1" stop-color="#06131f"/>
    </linearGradient>
    <marker id="arrow" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto">
      <path d="M0 0 L8 4 L0 8 Z" fill="#67e8f9"/>
    </marker>
    <clipPath id="mapClip">
      <rect x="42" y="88" width="876" height="362" rx="4"/>
    </clipPath>
  </defs>
  <rect width="960" height="540" fill="url(#bg)"/>
  <text x="42" y="56" fill="#e0f7ff" font-size="24" font-weight="700">%s · %s</text>
  <text x="820" y="48" fill="#67e8f9" font-size="13" text-anchor="end">%s</text>
  %s
  %s
  %s
  %s
</svg>
""" % (
        _escape_svg(scene_title),
        _escape_svg(task_title),
        _escape_svg(sim_label),
        map_nodes,
        vehicle_layer,
        event_nodes,
        queue_nodes,
    ) 


def _frame_task_title(task: Dict[str, Any], mode: str) -> str:
    title = str(task.get("displayTitle") or task.get("typeName") or "").strip()
    if title.upper().startswith("SUMO "):
        title = title[5:].strip()
    return title or {"object": "对象感知", "event": "事件感知", "state": "状态感知"}.get(mode, "感知")


def _sumo_map_svg_nodes(sumo_map: Dict[str, Any], vehicles: List[Dict[str, Any]]) -> str:
    lanes = sumo_map.get("lanes") if isinstance(sumo_map.get("lanes"), list) else []
    active_lanes = {str(item.get("laneId") or "") for item in vehicles}
    active_lanes.update(str(item) for item in (sumo_map.get("activeLaneIds") or []))
    view_bounds = sumo_map.get("viewBounds") if isinstance(sumo_map.get("viewBounds"), list) else None
    base_paths = []
    active_paths = []
    for lane in lanes:
        shape = lane.get("shape") if isinstance(lane.get("shape"), list) else []
        if len(shape) < 2:
            continue
        if view_bounds and not _lane_intersects_bounds(shape, view_bounds, padding=80):
            continue
        points = [_project_sumo_point(float(x), float(y), sumo_map) for x, y in shape]
        path = _svg_path_from_points(points)
        if not path:
            continue
        lane_id = str(lane.get("id") or "")
        opacity = float(lane.get("opacity") or 0.65)
        width = max(1.2, min(4.5, float(lane.get("width") or 3.2) * 0.7))
        base_paths.append(
            '<path d="%s" fill="none" stroke="#1c6f86" stroke-width="%.1f" stroke-linecap="round" stroke-linejoin="round" opacity="%.2f"/>'
            % (path, width, opacity)
        )
        if lane_id in active_lanes:
            active_paths.append(
                '<path d="%s" fill="none" stroke="#67e8f9" stroke-width="%.1f" stroke-linecap="round" stroke-linejoin="round" opacity="0.95"/>'
                % (path, width + 1.8)
            )
    label = _escape_svg(str(sumo_map.get("label") or "SUMO net.xml"))
    station_nodes = _virtual_station_svg_nodes(sumo_map)
    return (
        '<rect x="42" y="88" width="876" height="362" rx="4" fill="rgba(3, 16, 28, 0.32)" stroke="rgba(103, 232, 249, 0.12)"/>'
        '<g clip-path="url(#mapClip)"><g opacity="0.45" stroke="#123d52" stroke-width="1">%s</g>'
        '<g>%s</g><g>%s</g><g>%s</g></g>'
        '<text x="58" y="436" fill="#8fc6dd" font-size="12">SUMO地图 · %s · 黄色站牌为虚拟站，亮色圆点为车辆位置</text>'
        % (_map_grid_svg(), "".join(base_paths), "".join(active_paths), station_nodes, label)
    )


def _virtual_station_svg_nodes(sumo_map: Dict[str, Any]) -> str:
    stations = sumo_map.get("virtualStations") if isinstance(sumo_map.get("virtualStations"), list) else []
    nodes: List[str] = []
    view_bounds = sumo_map.get("viewBounds") if isinstance(sumo_map.get("viewBounds"), list) else None
    for index, station in enumerate(stations):
        if not isinstance(station, dict):
            continue
        world = station.get("worldPosition") if isinstance(station.get("worldPosition"), dict) else {}
        world_x = _to_float(world.get("x"))
        world_y = _to_float(world.get("y"))
        if world_x is None or world_y is None:
            continue
        if view_bounds and not _point_in_bounds(world_x, world_y, view_bounds, padding=45):
            continue
        x, y = _project_sumo_point(world_x, world_y, sumo_map)
        label = _escape_svg(str(station.get("label") or station.get("name") or station.get("id") or "虚拟站"))
        station_id = _escape_svg(str(station.get("sourceId") or station.get("id") or ""))
        text_x = min(790.0, max(58.0, x + 18))
        text_y = max(110.0, min(424.0, y - 18 if index % 2 == 0 else y + 26))
        leader_end_y = text_y + (5 if index % 2 == 0 else -12)
        nodes.append(
            '<g class="virtual-station">'
            '<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#facc15" stroke-width="2" stroke-dasharray="4 4" opacity="0.86"/>'
            '<circle cx="%.1f" cy="%.1f" r="13" fill="#facc15" opacity="0.2"/>'
            '<path d="M%.1f %.1f l10 -10 l10 10 l-10 10 Z" fill="#facc15" stroke="#fff7ad" stroke-width="2"/>'
            '<rect x="%.1f" y="%.1f" width="168" height="34" rx="4" fill="rgba(55, 36, 4, 0.88)" stroke="rgba(250, 204, 21, 0.72)"/>'
            '<text x="%.1f" y="%.1f" fill="#fef9c3" font-size="12" font-weight="800">%s</text>'
            '<text x="%.1f" y="%.1f" fill="#fde68a" font-size="9">%s</text>'
            '</g>'
            % (
                x,
                y,
                text_x,
                leader_end_y,
                x,
                y,
                x - 10,
                y,
                text_x,
                text_y - 18,
                text_x + 9,
                text_y - 5,
                label[:18],
                text_x + 9,
                text_y + 9,
                station_id[:26],
            )
        )
    return "".join(nodes)


def _point_in_bounds(x: float, y: float, bounds: List[float], padding: float = 0.0) -> bool:
    min_x, min_y, max_x, max_y = [float(value) for value in bounds]
    return min_x - padding <= x <= max_x + padding and min_y - padding <= y <= max_y + padding


def _fallback_road_svg_nodes() -> str:
    return """
  <g stroke="#5eead4" stroke-width="3" opacity="0.55">
    <path d="M70 150 C250 110 420 120 610 170 S800 250 890 220" fill="none"/>
    <path d="M70 235 C250 195 430 205 610 255 S800 330 890 310" fill="none"/>
    <path d="M70 320 C255 285 430 292 620 335 S810 415 895 395" fill="none"/>
  </g>
  <g stroke="#94a3b8" stroke-width="1" stroke-dasharray="8 8" opacity="0.55">
    <line x1="110" y1="116" x2="110" y2="340"/>
    <line x1="760" y1="190" x2="760" y2="430"/>
  </g>
  <text x="86" y="106" fill="#bae6fd" font-size="13">上游虚拟站</text>
  <text x="720" y="180" fill="#bae6fd" font-size="13">J9下游虚拟站</text>
"""


def _svg_path_from_points(points: List[Tuple[float, float]]) -> str:
    if not points:
        return ""
    head = "M%.1f %.1f" % points[0]
    tail = ["L%.1f %.1f" % point for point in points[1:]]
    return " ".join([head] + tail)


def _lane_intersects_bounds(shape: List[Tuple[float, float]], bounds: List[float], padding: float = 0.0) -> bool:
    min_x, min_y, max_x, max_y = [float(value) for value in bounds]
    min_x -= padding
    min_y -= padding
    max_x += padding
    max_y += padding
    for x, y in shape:
        if min_x <= float(x) <= max_x and min_y <= float(y) <= max_y:
            return True
    for start, end in zip(shape, shape[1:]):
        if _segment_intersects_rect(start, end, min_x, min_y, max_x, max_y):
            return True
    return False


def _segment_intersects_rect(
    start: Tuple[float, float],
    end: Tuple[float, float],
    min_x: float,
    min_y: float,
    max_x: float,
    max_y: float,
) -> bool:
    x1, y1 = float(start[0]), float(start[1])
    x2, y2 = float(end[0]), float(end[1])
    if max(x1, x2) < min_x or min(x1, x2) > max_x or max(y1, y2) < min_y or min(y1, y2) > max_y:
        return False
    if _point_in_rect(x1, y1, min_x, min_y, max_x, max_y) or _point_in_rect(x2, y2, min_x, min_y, max_x, max_y):
        return True
    rect_edges = [
        ((min_x, min_y), (max_x, min_y)),
        ((max_x, min_y), (max_x, max_y)),
        ((max_x, max_y), (min_x, max_y)),
        ((min_x, max_y), (min_x, min_y)),
    ]
    return any(_segments_intersect((x1, y1), (x2, y2), edge_start, edge_end) for edge_start, edge_end in rect_edges)


def _point_in_rect(x: float, y: float, min_x: float, min_y: float, max_x: float, max_y: float) -> bool:
    return min_x <= x <= max_x and min_y <= y <= max_y


def _segments_intersect(
    a1: Tuple[float, float],
    a2: Tuple[float, float],
    b1: Tuple[float, float],
    b2: Tuple[float, float],
) -> bool:
    def orientation(p: Tuple[float, float], q: Tuple[float, float], r: Tuple[float, float]) -> float:
        return (q[1] - p[1]) * (r[0] - q[0]) - (q[0] - p[0]) * (r[1] - q[1])

    def on_segment(p: Tuple[float, float], q: Tuple[float, float], r: Tuple[float, float]) -> bool:
        return (
            min(p[0], r[0]) <= q[0] <= max(p[0], r[0])
            and min(p[1], r[1]) <= q[1] <= max(p[1], r[1])
        )

    o1 = orientation(a1, a2, b1)
    o2 = orientation(a1, a2, b2)
    o3 = orientation(b1, b2, a1)
    o4 = orientation(b1, b2, a2)
    if (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0):
        return True
    eps = 1e-9
    return (
        abs(o1) <= eps and on_segment(a1, b1, a2)
        or abs(o2) <= eps and on_segment(a1, b2, a2)
        or abs(o3) <= eps and on_segment(b1, a1, b2)
        or abs(o4) <= eps and on_segment(b1, a2, b2)
    )


def _map_grid_svg() -> str:
    lines = []
    for x in range(80, 901, 80):
        lines.append('<line x1="%s" y1="96" x2="%s" y2="442"/>' % (x, x))
    for y in range(120, 441, 64):
        lines.append('<line x1="50" y1="%s" x2="910" y2="%s"/>' % (y, y))
    return "".join(lines)


def _vehicle_svg_nodes(vehicles: List[Dict[str, Any]], animated: bool) -> str:
    nodes = []
    for item in vehicles:
        center = item.get("center") if isinstance(item.get("center"), dict) else {}
        x = float(center.get("x") or 0)
        y = float(center.get("y") or 0)
        heading = float(item.get("headingDeg") or 0)
        speed = float(item.get("speedKph") or 0)
        label = _escape_svg(str(item.get("id") or ""))[-18:]
        trail = item.get("trail") if isinstance(item.get("trail"), list) else []
        trail_points = [
            (float(point.get("x") or 0), float(point.get("y") or 0))
            for point in trail
            if isinstance(point, dict) and point.get("x") is not None and point.get("y") is not None
        ]
        trail_node = ""
        if len(trail_points) >= 2:
            trail_node = (
                '<path d="%s" fill="none" stroke="#facc15" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" opacity="0.72"/>'
                % _svg_path_from_points(trail_points)
            )
        pulse = '<animate attributeName="r" values="18;24;18" dur="1.4s" repeatCount="indefinite"/><animate attributeName="opacity" values="0.32;0.08;0.32" dur="1.4s" repeatCount="indefinite"/>'
        nodes.append(
            '%s<g transform="translate(%.1f %.1f)">'
            '<circle cx="0" cy="0" r="20" fill="#67e8f9" opacity="0.18">%s</circle>'
            '<circle cx="0" cy="0" r="10" fill="#67e8f9" stroke="#02111f" stroke-width="4"/>'
            '<line x1="0" y1="0" x2="32" y2="0" stroke="#f8fafc" stroke-width="4" marker-end="url(#arrow)" transform="rotate(%.1f)"/>'
            '<rect x="16" y="-18" width="144" height="34" rx="4" fill="rgba(2, 17, 31, 0.78)" stroke="rgba(103, 232, 249, 0.22)"/>'
            '<text x="24" y="-5" fill="#e0f7ff" font-size="12" font-weight="700">%s</text>'
            '<text x="24" y="10" fill="#facc15" font-size="10">%.1fkm/h · %s</text></g>'
            % (trail_node, x, y, pulse if animated else "", heading - 90, label, speed, _escape_svg(str(item.get("laneId") or "")))
        )
    return "".join(nodes)


def _event_svg_nodes(events: List[Dict[str, Any]]) -> str:
    nodes = []
    for index, item in enumerate(events[:6]):
        y = 132 + index * 46
        field_label = str(item.get("fieldLabel") or item.get("label") or "虚拟站事件")
        bus_id = str(item.get("busId") or "-")
        station_name = str(item.get("stationName") or item.get("stationId") or "-")
        sim_time = _to_float(item.get("simTimeS"))
        sim_label = "仿真 %.1fs" % sim_time if sim_time is not None else "仿真时间 -"
        is_active = bool(item.get("active"))
        stroke = "#facc15" if is_active else "#155e75"
        fill = "rgba(113, 63, 18, 0.72)" if is_active else "rgba(14, 56, 82, 0.7)"
        text = "%s · %s · %s · %s" % (field_label, bus_id, station_name, sim_label)
        nodes.append(
            '<g><rect x="105" y="%s" width="760" height="30" rx="4" fill="%s" stroke="%s"/>'
            '<text x="124" y="%s" fill="#dff6ff" font-size="13">%s</text></g>'
            % (y, fill, stroke, y + 20, _escape_svg(text))
        )
    return "".join(nodes)


def _queue_svg_nodes(states: List[Dict[str, Any]]) -> str:
    nodes = []
    for index, item in enumerate(states[:6]):
        queue_count = int(item.get("queueVehicleCount") or 0)
        queue_length = float(item.get("queueLengthM") or 0)
        run_state = str(item.get("runState") or "运行")
        color = "#ef4444" if run_state == "排队" else ("#facc15" if run_state == "缓行" else "#22c55e")
        width = min(180, 26 + queue_length * 1.25)
        center = item.get("center") if isinstance(item.get("center"), dict) else {}
        center_x = _to_float(center.get("x"))
        center_y = _to_float(center.get("y"))
        if center_x is None or center_y is None:
            center_x = 170.0
            center_y = 156 + index * 58
        badge_x = max(64.0, min(746.0, center_x + 22))
        badge_y = max(112.0, min(410.0, center_y - 28))
        nodes.append(
            '<g>'
            '<circle cx="%.1f" cy="%.1f" r="13" fill="%s" opacity="0.22" stroke="%s" stroke-width="2"/>'
            '<rect x="%.1f" y="%.1f" width="170" height="50" rx="5" fill="rgba(3, 19, 33, 0.88)" stroke="%s" stroke-width="1.2"/>'
            '<rect x="%.1f" y="%.1f" width="%.1f" height="6" rx="3" fill="%s" opacity="0.88"/>'
            '<text x="%.1f" y="%.1f" fill="#e0f7ff" font-size="12" font-weight="700">%s · %s</text>'
            '<text x="%.1f" y="%.1f" fill="#bae6fd" font-size="11">排队%s辆 · %.1fm · 均速%.1fkm/h</text>'
            '</g>'
            % (
                center_x,
                center_y,
                color,
                color,
                badge_x,
                badge_y,
                color,
                badge_x + 10,
                badge_y + 36,
                width,
                color,
                badge_x + 10,
                badge_y + 19,
                _escape_svg(str(item.get("laneId") or "")),
                _escape_svg(run_state),
                badge_x + 10,
                badge_y + 32,
                queue_count,
                queue_length,
                float(item.get("averageSpeedKph") or 0),
            )
        )
    return "".join(nodes)


def _footer_text(
    mode: str,
    vehicles: List[Dict[str, Any]],
    events: List[Dict[str, Any]],
    states: List[Dict[str, Any]],
    playback: Dict[str, Any],
) -> str:
    source = playback.get("label") or "SUMO output"
    return "%s · 当前帧 %s 辆车 · SUMO 地图车辆回放" % (source, len(vehicles))


def _lane_index(lane_id: str, fallback: int) -> int:
    tail = lane_id.rsplit("_", 1)[-1]
    try:
        return max(0, min(3, int(tail)))
    except (TypeError, ValueError):
        return fallback % 3


def _heading_for_lane(lane_id: str, edge_id: str, lane_index: int) -> float:
    seed = sum(ord(ch) for ch in (lane_id + edge_id))
    return round(82 + lane_index * 7 + (seed % 13), 1)


def _average(values: List[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _to_float(value: Any) -> Optional[float]:
    try:
        if value in (None, ""):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _svg_data_url(svg: str) -> str:
    return "data:image/svg+xml;charset=utf-8,%s" % quote(svg)


def _escape_svg(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
