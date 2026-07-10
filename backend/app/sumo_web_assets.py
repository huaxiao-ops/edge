from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from xml.etree import ElementTree as ET

try:
    from pyproj import CRS, Transformer
except Exception:  # pragma: no cover - exercised on hosts without optional GIS deps.
    CRS = None
    Transformer = None


Point = Tuple[float, float]


def build_sumo_web_assets(
    net_path: Path,
    scenario: Dict[str, Any],
    output_dir: Path,
    public_prefix: str,
    source_crs: str = "",
    extra_devices: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Convert SUMO network geometry into browser-native GeoJSON assets.

    The adapter stores these files as scene assets so Sensor/Controller keep using SceneContext
    while the frontend renders true map coordinates instead of compressed canvas coordinates.
    """

    root = parse_xml(net_path)
    location = parse_location(root)
    projection = build_projection(location, source_crs)
    coordinate = build_coordinate_mapper(projection)

    lanes = build_lane_geojson(root, coordinate)
    nodes = build_node_geojson(root, scenario, coordinate)
    devices = build_device_payload(root, scenario, coordinate, extra_devices or [])
    bounds = feature_collection_bounds([lanes, nodes], devices)
    stats = {
        "laneFeatureCount": len(lanes["features"]),
        "nodeFeatureCount": len(nodes["features"]),
        "deviceCount": len(devices["devices"]),
        "signalCount": len([item for item in devices["devices"] if item.get("type") == "信号机"]),
        "detectorCount": len([item for item in devices["devices"] if item.get("type") == "检测器"]),
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    write_json(output_dir / "lanes.geojson", lanes)
    write_json(output_dir / "nodes.geojson", nodes)
    write_json(output_dir / "devices.json", devices)

    meta = {
        "engine": "maplibre",
        "coordinateSystem": projection.get("coordinateSystem", "wgs84"),
        "lanesUrl": "%s/lanes.geojson" % public_prefix,
        "nodesUrl": "%s/nodes.geojson" % public_prefix,
        "devicesUrl": "%s/devices.json" % public_prefix,
        "bounds": bounds,
        "projection": projection,
        "stats": stats,
    }
    write_json(output_dir / "roadnet-meta.json", meta)
    return meta


def parse_location(root: ET.Element) -> Dict[str, Any]:
    location = next((item for item in root.iter() if strip_ns(item.tag) == "location"), None)
    if location is None:
        return {"netOffset": [0.0, 0.0], "projParameter": "", "convBoundary": [], "origBoundary": []}
    return {
        "netOffset": parse_pair(location.get("netOffset")) or [0.0, 0.0],
        "projParameter": location.get("projParameter") or "",
        "convBoundary": parse_bounds(location.get("convBoundary")),
        "origBoundary": parse_bounds(location.get("origBoundary")),
    }


def build_projection(location: Dict[str, Any], source_crs: str) -> Dict[str, Any]:
    proj = str(location.get("projParameter") or "").strip()
    manual_crs = str(source_crs or "").strip()
    if proj and proj != "!":
        return {
            "source": "sumo-location",
            "sourceCrs": proj,
            "projParameter": proj,
            "netOffset": location.get("netOffset") or [0, 0],
            "convBoundary": location.get("convBoundary") or [],
            "origBoundary": location.get("origBoundary") or [],
        }
    if not manual_crs:
        return {
            "source": "sumo-local",
            "sourceCrs": "",
            "coordinateSystem": "local",
            "projParameter": proj,
            "netOffset": location.get("netOffset") or [0, 0],
            "convBoundary": location.get("convBoundary") or [],
            "origBoundary": location.get("origBoundary") or [],
            "warning": "missing-source-crs",
        }
    return {
        "source": "manual-source-crs",
        "sourceCrs": manual_crs,
        "projParameter": proj,
        "netOffset": location.get("netOffset") or [0, 0],
        "convBoundary": location.get("convBoundary") or [],
        "origBoundary": location.get("origBoundary") or [],
    }


def build_coordinate_mapper(projection: Dict[str, Any]) -> Callable[[Point], List[float]]:
    if projection.get("coordinateSystem") == "local":
        bounds = projection.get("convBoundary") or [0.0, 0.0, 1.0, 1.0]
        if len(bounds) < 4:
            bounds = [0.0, 0.0, 1.0, 1.0]
        min_x, min_y, max_x, max_y = [float(item or 0) for item in bounds[:4]]
        span_x = max(max_x - min_x, 1e-9)
        span_y = max(max_y - min_y, 1e-9)

        def map_local(point: Point) -> List[float]:
            lng = ((point[0] - min_x) / span_x - 0.5) * 0.08
            lat = ((point[1] - min_y) / span_y - 0.5) * 0.045
            return [round(lng, 9), round(lat, 9)]

        return map_local

    if CRS is None or Transformer is None:
        raise ValueError("后端缺少 pyproj，无法将 SUMO 坐标转换为 WGS84。")
    try:
        crs = CRS.from_user_input(projection["sourceCrs"])
        transformer = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    except Exception as exc:
        raise ValueError("sourceCrs 无法识别：%s" % projection.get("sourceCrs")) from exc

    offset = projection.get("netOffset") or [0.0, 0.0]
    offset_x = float(offset[0] or 0)
    offset_y = float(offset[1] or 0)

    def map_point(point: Point) -> List[float]:
        # SUMO net coordinates are shifted by netOffset from the original projected coordinates.
        lng, lat = transformer.transform(point[0] - offset_x, point[1] - offset_y)
        return [round(float(lng), 9), round(float(lat), 9)]

    return map_point


def build_lane_geojson(root: ET.Element, coordinate: Callable[[Point], List[float]]) -> Dict[str, Any]:
    features: List[Dict[str, Any]] = []
    for edge in iter_tag(root, "edge"):
        edge_id = edge.get("id") or ""
        edge_function = (edge.get("function") or "").lower()
        for lane in iter_tag(edge, "lane"):
            lane_id = lane.get("id") or ""
            points = parse_shape(lane.get("shape"))
            if len(points) < 2:
                continue
            coords = [coordinate(point) for point in points]
            features.append(
                {
                    "type": "Feature",
                    "id": lane_id,
                    "geometry": {"type": "LineString", "coordinates": coords},
                    "properties": {
                        "laneId": lane_id,
                        "edgeId": edge_id,
                        "index": to_number(lane.get("index")),
                        "speed": to_number(lane.get("speed")),
                        "width": to_number(lane.get("width")),
                        "length": to_number(lane.get("length")),
                        "function": edge_function or "normal",
                    },
                }
            )
    return {"type": "FeatureCollection", "features": features}


def build_node_geojson(
    root: ET.Element,
    scenario: Dict[str, Any],
    coordinate: Callable[[Point], List[float]],
) -> Dict[str, Any]:
    signal_by_id = {str(item.get("id") or ""): item for item in scenario.get("signals", [])}
    features: List[Dict[str, Any]] = []
    for junction in iter_tag(root, "junction"):
        junction_id = junction.get("id") or ""
        if junction_id.startswith(":") or (junction.get("type") or "").lower() == "internal":
            continue
        point = parse_junction_point(junction)
        if point is None:
            continue
        signal = signal_by_id.get(junction_id)
        shape = parse_shape(junction.get("shape"))
        geometry: Dict[str, Any]
        if len(shape) >= 3:
            ring = [coordinate(item) for item in close_ring(shape)]
            geometry = {"type": "Polygon", "coordinates": [ring]}
        else:
            geometry = {"type": "Point", "coordinates": coordinate(point)}
        features.append(
            {
                "type": "Feature",
                "id": junction_id,
                "geometry": geometry,
                "properties": {
                    "junctionId": junction_id,
                    "type": junction.get("type") or "",
                    "tlLogicId": signal.get("id") if signal else "",
                    "phaseCount": signal.get("phaseCount") if signal else 0,
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def build_device_payload(
    root: ET.Element,
    scenario: Dict[str, Any],
    coordinate: Callable[[Point], List[float]],
    extra_devices: List[Dict[str, Any]],
) -> Dict[str, Any]:
    lane_index = index_lanes(root)
    devices: List[Dict[str, Any]] = [
        {
            "id": "sumo-traci",
            "name": "TraCI 场景接口",
            "type": "TraCI 接口",
            "proto": "TraCI",
            "status": "接口已定义",
            "capabilities": ["data_replay", "vehicle_probe", "signal_control"],
            "position": first_network_position(root, coordinate),
            "roadnetBinding": {"type": "network", "id": scenario.get("netFile") or ""},
        }
    ]

    for signal in scenario.get("signals", [])[:300]:
        point = junction_position(root, str(signal.get("id") or ""), coordinate)
        if not point:
            continue
        devices.append(
            {
                "id": "signal-%s" % signal.get("id"),
                "name": "信号机 %s" % signal.get("id"),
                "type": "信号机",
                "proto": "TraCI",
                "status": "接口已定义",
                "capabilities": ["signal_control"],
                "position": point,
                "roadnetBinding": {"type": "junction", "id": signal.get("id") or ""},
            }
        )

    for stop in scenario.get("busStops", [])[:300]:
        point = point_on_lane(lane_index.get(str(stop.get("lane") or "")), stop.get("startPos"), coordinate)
        if not point:
            continue
        devices.append(
            {
                "id": "bus-stop-%s" % stop.get("id"),
                "name": stop.get("name") or stop.get("id") or "公交站",
                "type": "公交站",
                "proto": "SUMO",
                "status": "ready",
                "capabilities": ["data_replay"],
                "position": point,
                "roadnetBinding": {"type": "lane", "id": stop.get("lane") or ""},
            }
        )

    for detector in scenario.get("detectors", [])[:300]:
        point = point_on_lane(lane_index.get(str(detector.get("lane") or "")), detector.get("pos"), coordinate)
        if not point:
            continue
        devices.append(
            {
                "id": "detector-%s" % detector.get("id"),
                "name": detector.get("id") or "检测器",
                "type": "检测器",
                "proto": "SUMO",
                "status": "ready",
                "capabilities": ["data_replay", "vehicle_probe"],
                "position": point,
                "roadnetBinding": {"type": "lane", "id": detector.get("lane") or ""},
            }
        )

    for device in extra_devices:
        normalized = normalize_extra_device(device)
        if normalized:
            devices.append(normalized)

    return {"devices": devices}


def normalize_extra_device(device: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    position = device.get("position") if isinstance(device.get("position"), dict) else {}
    lng = position.get("lng", device.get("lng"))
    lat = position.get("lat", device.get("lat"))
    if lng in (None, "") or lat in (None, ""):
        return None
    return {
        "id": str(device.get("id") or device.get("name") or "external-device"),
        "name": str(device.get("name") or device.get("id") or "外置设备"),
        "type": str(device.get("type") or "外置设备"),
        "proto": str(device.get("proto") or ""),
        "status": str(device.get("status") or "待连接"),
        "capabilities": list(device.get("capabilities") or []),
        "position": {"lng": float(lng), "lat": float(lat)},
        "roadnetBinding": device.get("roadnetBinding") or {},
    }


def feature_collection_bounds(collections: List[Dict[str, Any]], devices: Dict[str, Any]) -> List[float]:
    values: List[List[float]] = []
    for collection in collections:
        for feature in collection.get("features") or []:
            collect_coordinates(feature.get("geometry"), values)
    for device in devices.get("devices") or []:
        position = device.get("position") or {}
        if "lng" in position and "lat" in position:
            values.append([float(position["lng"]), float(position["lat"])])
    if not values:
        return [0, 0, 1, 1]
    lngs = [item[0] for item in values]
    lats = [item[1] for item in values]
    return [round(min(lngs), 9), round(min(lats), 9), round(max(lngs), 9), round(max(lats), 9)]


def collect_coordinates(geometry: Optional[Dict[str, Any]], values: List[List[float]]) -> None:
    if not geometry:
        return
    coordinates = geometry.get("coordinates")
    if geometry.get("type") == "Point" and isinstance(coordinates, list) and len(coordinates) >= 2:
        values.append([float(coordinates[0]), float(coordinates[1])])
    elif isinstance(coordinates, list):
        collect_nested_coordinates(coordinates, values)


def collect_nested_coordinates(coordinates: Any, values: List[List[float]]) -> None:
    if (
        isinstance(coordinates, list)
        and len(coordinates) >= 2
        and isinstance(coordinates[0], (int, float))
        and isinstance(coordinates[1], (int, float))
    ):
        values.append([float(coordinates[0]), float(coordinates[1])])
        return
    if isinstance(coordinates, list):
        for item in coordinates:
            collect_nested_coordinates(item, values)


def index_lanes(root: ET.Element) -> Dict[str, List[Point]]:
    lanes: Dict[str, List[Point]] = {}
    for lane in iter_tag(root, "lane"):
        lane_id = lane.get("id") or ""
        points = parse_shape(lane.get("shape"))
        if lane_id and len(points) >= 2:
            lanes[lane_id] = points
    return lanes


def first_network_position(root: ET.Element, coordinate: Callable[[Point], List[float]]) -> Dict[str, float]:
    for junction in iter_tag(root, "junction"):
        point = parse_junction_point(junction)
        if point:
            lng, lat = coordinate(point)
            return {"lng": lng, "lat": lat}
    return {"lng": 0, "lat": 0}


def junction_position(root: ET.Element, junction_id: str, coordinate: Callable[[Point], List[float]]) -> Optional[Dict[str, float]]:
    for junction in iter_tag(root, "junction"):
        if (junction.get("id") or "") != junction_id:
            continue
        point = parse_junction_point(junction)
        if not point:
            return None
        lng, lat = coordinate(point)
        return {"lng": lng, "lat": lat}
    return None


def parse_junction_point(junction: ET.Element) -> Optional[Point]:
    x = to_float(junction.get("x"))
    y = to_float(junction.get("y"))
    if x is not None and y is not None:
        return (x, y)
    shape = parse_shape(junction.get("shape"))
    if shape:
        return polygon_center(shape)
    return None


def point_on_lane(points: Optional[List[Point]], pos: Any, coordinate: Callable[[Point], List[float]]) -> Optional[Dict[str, float]]:
    if not points:
        return None
    distance = to_float(pos, 0) or 0
    point = sample_polyline_by_distance(points, distance)
    lng, lat = coordinate(point)
    return {"lng": lng, "lat": lat}


def sample_polyline_by_distance(points: List[Point], distance: float) -> Point:
    if len(points) == 1:
        return points[0]
    cursor = max(distance, 0)
    for index in range(1, len(points)):
        start = points[index - 1]
        end = points[index]
        segment = ((end[0] - start[0]) ** 2 + (end[1] - start[1]) ** 2) ** 0.5
        if cursor <= segment:
            ratio = 0 if segment == 0 else cursor / segment
            return (start[0] + (end[0] - start[0]) * ratio, start[1] + (end[1] - start[1]) * ratio)
        cursor -= segment
    return points[-1]


def write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def parse_xml(path: Path) -> ET.Element:
    try:
        return ET.parse(str(path)).getroot()
    except Exception as exc:
        raise ValueError("XML 解析失败：%s" % path.name) from exc


def iter_tag(root: Optional[ET.Element], name: str) -> Iterable[ET.Element]:
    if root is None:
        return []
    return (item for item in root.iter() if strip_ns(item.tag) == name)


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1]


def parse_shape(value: Optional[str]) -> List[Point]:
    points: List[Point] = []
    for item in str(value or "").strip().split():
        if "," not in item:
            continue
        left, right = item.split(",", 1)
        x = to_float(left)
        y = to_float(right)
        if x is not None and y is not None:
            points.append((float(x), float(y)))
    return points


def parse_pair(value: Optional[str]) -> Optional[List[float]]:
    values = [to_float(item) for item in str(value or "").split(",")]
    values = [float(item) for item in values if item is not None]
    return values[:2] if len(values) >= 2 else None


def parse_bounds(value: Optional[str]) -> List[float]:
    values = [to_float(item) for item in str(value or "").split(",")]
    return [float(item) for item in values if item is not None][:4]


def to_float(value: Any, fallback: Optional[float] = None) -> Optional[float]:
    try:
        return float(value)
    except Exception:
        return fallback


def to_number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except Exception:
        return None
    return int(number) if number.is_integer() else number


def close_ring(points: List[Point]) -> List[Point]:
    if len(points) < 3:
        return points
    return points if points[0] == points[-1] else points + [points[0]]


def polygon_center(ring: List[Point]) -> Point:
    if not ring:
        return (0, 0)
    xs = [point[0] for point in ring]
    ys = [point[1] for point in ring]
    return ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
