from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

Point = Tuple[float, float]

STAGE_WIDTH = 1100
STAGE_HEIGHT = 620
STAGE_PADDING = 54


def build_uploaded_roadnet_asset(path: Path, key: str, name: str, roadnet_format: str) -> Dict[str, Any]:
    fmt = str(roadnet_format or "").lower()
    if fmt == "sumo" or path.name.endswith(".net.xml"):
        from .sumo_adapter import build_roadnet_asset as build_sumo_roadnet_asset

        return build_sumo_roadnet_asset(path, key, name)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if _looks_like_asset(payload):
        asset = dict(payload)
        asset["key"] = key
        asset["name"] = name
        return asset
    if fmt == "geojson" or payload.get("type") == "FeatureCollection":
        return _build_geojson_asset(payload, key, name, path.name)
    return _build_json_asset(payload, key, name)


def _looks_like_asset(payload: Any) -> bool:
    return isinstance(payload, dict) and all(key in payload for key in ["laneLines", "laneAreas", "triggerAreas", "primaryPath"])


def _build_json_asset(payload: Dict[str, Any], key: str, name: str) -> Dict[str, Any]:
    lines = _read_feature_lines(payload.get("lines") or payload.get("laneLines") or payload.get("lane_lines") or [])
    areas = _read_feature_areas(payload.get("areas") or payload.get("laneAreas") or payload.get("lane_areas") or [])
    triggers = _read_trigger_areas(payload.get("triggers") or payload.get("triggerAreas") or payload.get("trigger_areas") or [])
    focus = _read_focus_points(payload.get("focusPoints") or payload.get("focus_points") or [])
    primary = _read_points(payload.get("primaryPath") or payload.get("primary_path") or [])
    return _build_asset(key, name, lines, areas, triggers, focus, primary)


def _build_geojson_asset(payload: Dict[str, Any], key: str, name: str, source_name: str) -> Dict[str, Any]:
    if payload.get("type") != "FeatureCollection" or not isinstance(payload.get("features"), list):
        raise ValueError("GeoJSON 文件必须是 FeatureCollection。")
    lines: List[Dict[str, Any]] = []
    areas: List[Dict[str, Any]] = []
    triggers: List[Dict[str, Any]] = []
    focus_points: List[Dict[str, Any]] = []
    for feature in payload.get("features") or []:
        geometry = feature.get("geometry") if isinstance(feature, dict) else {}
        props = feature.get("properties") if isinstance(feature, dict) and isinstance(feature.get("properties"), dict) else {}
        geom_type = geometry.get("type") if isinstance(geometry, dict) else ""
        coordinates = geometry.get("coordinates") if isinstance(geometry, dict) else None
        label = str(props.get("name") or props.get("label") or props.get("id") or "")
        lane_id = props.get("lane_id") or props.get("laneId") or props.get("id")
        raw_kind = str(props.get("kind") or props.get("type") or props.get("role") or "").lower()
        if geom_type == "LineString":
            points = _read_points(coordinates)
            if len(points) >= 2:
                lines.append({"id": "geo-line-%s" % (len(lines) + 1), "lane_id": lane_id, "kind": "center_line", "points": points})
        elif geom_type == "MultiLineString":
            for group in coordinates or []:
                points = _read_points(group)
                if len(points) >= 2:
                    lines.append({"id": "geo-line-%s" % (len(lines) + 1), "lane_id": lane_id, "kind": "center_line", "points": points})
        elif geom_type in {"Polygon", "MultiPolygon"}:
            polygons = [coordinates] if geom_type == "Polygon" else coordinates or []
            for polygon in polygons:
                rings = [_read_points(ring) for ring in polygon or []]
                rings = [ring for ring in rings if len(ring) >= 3]
                if not rings:
                    continue
                if "trigger" in raw_kind or "detect" in raw_kind or props.get("trigger"):
                    center = _polygon_center(rings[0])
                    triggers.append({
                        "id": "geo-trigger-%s" % (len(triggers) + 1),
                        "name": label or "监测点 %s" % (len(triggers) + 1),
                        "source": source_name,
                        "center": center,
                        "rings": rings,
                    })
                else:
                    areas.append({
                        "id": "geo-area-%s" % (len(areas) + 1),
                        "lane_id": lane_id,
                        "kind": "lane_area",
                        "name": label or (str(lane_id) if lane_id else "区域 %s" % (len(areas) + 1)),
                        "rings": rings,
                    })
        elif geom_type == "Point":
            point = _read_point(coordinates)
            if point:
                focus_points.append({"id": "geo-focus-%s" % (len(focus_points) + 1), "name": label or "关注点", "point": point})
    return _build_asset(key, name, lines, areas, triggers, focus_points, [])


def _build_asset(
    key: str,
    name: str,
    raw_lines: List[Dict[str, Any]],
    raw_areas: List[Dict[str, Any]],
    raw_triggers: List[Dict[str, Any]],
    raw_focus: List[Dict[str, Any]],
    raw_primary: List[Point],
) -> Dict[str, Any]:
    bounds = _expand_bounds(_points_bounds(_all_points(raw_lines, raw_areas, raw_triggers, raw_focus, raw_primary)))
    lane_lines = [{**line, "points": [_project(point, bounds) for point in line["points"]]} for line in raw_lines]
    lane_areas = [
        {**area, "rings": [[_project(point, bounds) for point in ring] for ring in area["rings"]]}
        for area in raw_areas
    ]
    trigger_areas = [
        {
            **trigger,
            "center": _project(trigger["center"], bounds),
            "rings": [[_project(point, bounds) for point in ring] for ring in trigger["rings"]],
        }
        for trigger in raw_triggers
    ]
    primary_path = [_project(point, bounds) for point in raw_primary] if len(raw_primary) >= 2 else _longest_path(lane_lines)
    focus_points = _focus_points(raw_focus, trigger_areas, primary_path, bounds)
    if not lane_lines and not lane_areas and not trigger_areas:
        raise ValueError("导入失败：没有读到可渲染的车道线、区域或路口。")
    return {
        "key": key,
        "name": name,
        "viewport": {"width": STAGE_WIDTH, "height": STAGE_HEIGHT, "padding": STAGE_PADDING},
        "sourceBounds": {
            "min_lng": round(bounds["minX"], 9),
            "max_lng": round(bounds["maxX"], 9),
            "min_lat": round(bounds["minY"], 9),
            "max_lat": round(bounds["maxY"], 9),
        },
        "stats": {
            "lane_line_count": len(lane_lines),
            "lane_area_count": len(lane_areas),
            "trigger_area_count": len(trigger_areas),
            "focus_count": len(focus_points),
        },
        "laneLines": lane_lines,
        "laneAreas": lane_areas,
        "triggerAreas": trigger_areas,
        "focusPoints": focus_points,
        "primaryPath": primary_path,
    }


def _read_feature_lines(items: List[Any]) -> List[Dict[str, Any]]:
    lines = []
    for index, item in enumerate(items):
        points = _read_points(item.get("points") if isinstance(item, dict) else [])
        if len(points) >= 2:
            lines.append({"id": item.get("id") or "line-%s" % (index + 1), "lane_id": item.get("lane_id"), "kind": item.get("kind") or "center_line", "points": points})
    return lines


def _read_feature_areas(items: List[Any]) -> List[Dict[str, Any]]:
    areas = []
    for index, item in enumerate(items):
        rings = [_read_points(ring) for ring in (item.get("rings") if isinstance(item, dict) else [])]
        rings = [ring for ring in rings if len(ring) >= 3]
        if rings:
            areas.append({"id": item.get("id") or "area-%s" % (index + 1), "lane_id": item.get("lane_id"), "kind": item.get("kind") or "lane_area", "name": item.get("name") or "", "rings": rings})
    return areas


def _read_trigger_areas(items: List[Any]) -> List[Dict[str, Any]]:
    triggers = []
    for index, item in enumerate(items):
        rings = [_read_points(ring) for ring in (item.get("rings") if isinstance(item, dict) else [])]
        rings = [ring for ring in rings if len(ring) >= 3]
        center = _read_point(item.get("center") if isinstance(item, dict) else None) or (_polygon_center(rings[0]) if rings else None)
        if rings and center:
            triggers.append({"id": item.get("id") or "trigger-%s" % (index + 1), "name": item.get("name") or "监测点 %s" % (index + 1), "source": item.get("source") or "", "center": center, "rings": rings})
    return triggers


def _read_focus_points(items: List[Any]) -> List[Dict[str, Any]]:
    points = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        point = _read_point(item.get("point")) or _read_point([item.get("x"), item.get("y")])
        if point:
            points.append({"id": item.get("id") or "focus-%s" % (index + 1), "name": item.get("name") or "关注点 %s" % (index + 1), "pin": item.get("pin") or index + 1, "point": point})
    return points


def _read_points(value: Any) -> List[Point]:
    if not isinstance(value, list):
        return []
    points = []
    for item in value:
        point = _read_point(item)
        if point:
            points.append(point)
    return points


def _read_point(value: Any) -> Optional[Point]:
    if isinstance(value, dict):
        value = [value.get("x", value.get("lng")), value.get("y", value.get("lat"))]
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        return None
    try:
        return (float(value[0]), float(value[1]))
    except (TypeError, ValueError):
        return None


def _all_points(lines: List[Dict[str, Any]], areas: List[Dict[str, Any]], triggers: List[Dict[str, Any]], focus: List[Dict[str, Any]], primary: List[Point]) -> List[Point]:
    points = list(primary)
    for line in lines:
        points.extend(line.get("points") or [])
    for area in areas:
        for ring in area.get("rings") or []:
            points.extend(ring)
    for trigger in triggers:
        points.append(trigger["center"])
        for ring in trigger.get("rings") or []:
            points.extend(ring)
    for item in focus:
        if item.get("point"):
            points.append(item["point"])
    return points


def _points_bounds(points: List[Point]) -> Dict[str, float]:
    if not points:
        return {"minX": 0.0, "maxX": 1.0, "minY": 0.0, "maxY": 1.0}
    return {
        "minX": min(point[0] for point in points),
        "maxX": max(point[0] for point in points),
        "minY": min(point[1] for point in points),
        "maxY": max(point[1] for point in points),
    }


def _expand_bounds(bounds: Dict[str, float]) -> Dict[str, float]:
    span_x = max(bounds["maxX"] - bounds["minX"], 1.0)
    span_y = max(bounds["maxY"] - bounds["minY"], 1.0)
    pad_x = span_x * 0.08
    pad_y = span_y * 0.08
    return {"minX": bounds["minX"] - pad_x, "maxX": bounds["maxX"] + pad_x, "minY": bounds["minY"] - pad_y, "maxY": bounds["maxY"] + pad_y}


def _project(point: Point, bounds: Dict[str, float]) -> List[float]:
    span_x = max(bounds["maxX"] - bounds["minX"], 1.0)
    span_y = max(bounds["maxY"] - bounds["minY"], 1.0)
    scale = min((STAGE_WIDTH - 2 * STAGE_PADDING) / span_x, (STAGE_HEIGHT - 2 * STAGE_PADDING) / span_y)
    offset_x = (STAGE_WIDTH - span_x * scale) / 2
    offset_y = (STAGE_HEIGHT - span_y * scale) / 2
    return [round(offset_x + (point[0] - bounds["minX"]) * scale, 2), round(STAGE_HEIGHT - (offset_y + (point[1] - bounds["minY"]) * scale), 2)]


def _polygon_center(points: List[Point]) -> Point:
    if not points:
        return (0.0, 0.0)
    return (sum(point[0] for point in points) / len(points), sum(point[1] for point in points) / len(points))


def _path_length(points: List[List[float]]) -> float:
    total = 0.0
    for index in range(1, len(points)):
        total += ((points[index][0] - points[index - 1][0]) ** 2 + (points[index][1] - points[index - 1][1]) ** 2) ** 0.5
    return total


def _longest_path(lines: List[Dict[str, Any]]) -> List[List[float]]:
    best: List[List[float]] = []
    for line in lines:
        points = line.get("points") or []
        if _path_length(points) > _path_length(best):
            best = points
    return best


def _focus_points(raw_focus: List[Dict[str, Any]], triggers: List[Dict[str, Any]], primary_path: List[List[float]], bounds: Dict[str, float]) -> List[Dict[str, Any]]:
    if raw_focus:
        return [
            {"id": item["id"], "name": item["name"], "pin": index + 1, "x": _project(item["point"], bounds)[0], "y": _project(item["point"], bounds)[1]}
            for index, item in enumerate(raw_focus[:8])
        ]
    if triggers:
        return [
            {"id": item["id"], "name": item["name"], "pin": index + 1, "x": item["center"][0], "y": item["center"][1]}
            for index, item in enumerate(triggers[:8])
        ]
    if len(primary_path) >= 2:
        return [
            {"id": "focus-%s" % (index + 1), "name": "路口 %s" % (index + 1), "pin": index + 1, "x": primary_path[min(len(primary_path) - 1, index)][0], "y": primary_path[min(len(primary_path) - 1, index)][1]}
            for index in range(min(4, len(primary_path)))
        ]
    return []
