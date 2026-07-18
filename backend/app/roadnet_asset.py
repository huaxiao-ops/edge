from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

Point = Tuple[float, float]

STAGE_WIDTH = 1100
STAGE_HEIGHT = 620
STAGE_PADDING = 54


def build_uploaded_roadnet_asset(
    path: Path,
    key: str,
    name: str,
    roadnet_format: str,
    coordinate_mode: str = "auto",
    source_crs: str = "",
) -> Dict[str, Any]:
    fmt = str(roadnet_format or "").lower()
    if fmt == "sumo" or path.name.endswith(".net.xml"):
        from .sumo_adapter import build_roadnet_asset as build_sumo_roadnet_asset

        return build_sumo_roadnet_asset(path, key, name)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if _looks_like_asset(payload):
        asset = dict(payload)
        asset["key"] = key
        asset["name"] = name
        return _upgrade_existing_asset(asset)
    if fmt == "geojson" or payload.get("type") == "FeatureCollection":
        return _build_geojson_asset(payload, key, name, path.name, coordinate_mode, source_crs)
    return _build_json_asset(payload, key, name, coordinate_mode, source_crs)


def _looks_like_asset(payload: Any) -> bool:
    return isinstance(payload, dict) and all(key in payload for key in ["laneLines", "laneAreas", "triggerAreas", "primaryPath"])


def _build_json_asset(payload: Dict[str, Any], key: str, name: str, coordinate_mode: str, source_crs: str) -> Dict[str, Any]:
    lines = _read_feature_lines(payload.get("lines") or payload.get("laneLines") or payload.get("lane_lines") or [])
    areas = _read_feature_areas(payload.get("areas") or payload.get("laneAreas") or payload.get("lane_areas") or [])
    triggers = _read_trigger_areas(payload.get("triggers") or payload.get("triggerAreas") or payload.get("trigger_areas") or [])
    focus = _read_focus_points(payload.get("focusPoints") or payload.get("focus_points") or [])
    primary = _read_points(payload.get("primaryPath") or payload.get("primary_path") or [])
    if not lines and not areas:
        opennet_lines, opennet_areas, opennet_focus = _read_opennet(payload)
        lines.extend(opennet_lines)
        areas.extend(opennet_areas)
        focus.extend(opennet_focus)
    coordinate_kind = _resolve_coordinate_kind(coordinate_mode, source_crs, False, _all_points(lines, areas, triggers, focus, primary))
    return _build_asset(key, name, lines, areas, triggers, focus, primary, coordinate_kind, source_crs)


def _build_geojson_asset(
    payload: Dict[str, Any],
    key: str,
    name: str,
    source_name: str,
    coordinate_mode: str,
    source_crs: str,
) -> Dict[str, Any]:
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
    raw_points = _all_points(lines, areas, triggers, focus_points, [])
    coordinate_kind = _resolve_coordinate_kind(coordinate_mode, source_crs, True, raw_points)
    return _build_asset(key, name, lines, areas, triggers, focus_points, [], coordinate_kind, source_crs)


def _build_asset(
    key: str,
    name: str,
    raw_lines: List[Dict[str, Any]],
    raw_areas: List[Dict[str, Any]],
    raw_triggers: List[Dict[str, Any]],
    raw_focus: List[Dict[str, Any]],
    raw_primary: List[Point],
    coordinate_kind: str = "local",
    source_crs: str = "",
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
        "schemaVersion": 2,
        "key": key,
        "name": name,
        "coordinateReference": {
            "kind": coordinate_kind,
            "units": "degrees" if coordinate_kind == "wgs84" else "m",
            "sourceCrs": source_crs or ("EPSG:4326" if coordinate_kind == "wgs84" else ""),
            "label": "WGS84" if coordinate_kind == "wgs84" else "局部工程坐标",
        },
        "displayTransform": {
            "type": "identity" if coordinate_kind == "wgs84" else "affine",
            "sourceBounds": [bounds["minX"], bounds["minY"], bounds["maxX"], bounds["maxY"]],
        },
        "mapSources": _build_map_sources(raw_lines, raw_areas, raw_triggers, raw_focus),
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


def _resolve_coordinate_kind(
    coordinate_mode: str,
    source_crs: str,
    geojson: bool,
    points: List[Point],
) -> str:
    mode = str(coordinate_mode or "auto").strip().lower()
    crs = str(source_crs or "").strip().upper()
    if mode not in {"auto", "wgs84", "local"}:
        raise ValueError("坐标模式只支持 auto、wgs84 或 local。")
    if mode == "local":
        return "local"
    if mode == "wgs84":
        if crs and crs not in {"EPSG:4326", "OGC:CRS84", "CRS84"}:
            raise ValueError("当前仅支持已转换为 WGS84 的地理坐标。")
        if points and not _points_are_wgs84(points):
            raise ValueError("路网坐标超出 WGS84 经纬度范围。")
        return "wgs84"
    if crs in {"EPSG:4326", "OGC:CRS84", "CRS84"}:
        return "wgs84"
    return "wgs84" if geojson and bool(points) and _points_are_wgs84(points) else "local"


def _points_are_wgs84(points: List[Point]) -> bool:
    return all(-180 <= point[0] <= 180 and -90 <= point[1] <= 90 for point in points)


def _build_map_sources(
    lines: List[Dict[str, Any]],
    areas: List[Dict[str, Any]],
    triggers: List[Dict[str, Any]],
    focus: List[Dict[str, Any]],
) -> Dict[str, Any]:
    road_features = []
    for line in lines:
        source_id = str(line.get("lane_id") or line.get("id") or "road")
        road_features.append(
            {
                "type": "Feature",
                "id": str(line.get("id") or source_id),
                "geometry": {"type": "LineString", "coordinates": [list(point) for point in line.get("points") or []]},
                "properties": {
                    "featureId": "lane:%s" % source_id,
                    "elementType": "lane",
                    "sourceId": source_id,
                    "label": source_id,
                    "kind": str(line.get("kind") or "road"),
                },
            }
        )
    area_features = []
    for area in [*areas, *triggers]:
        source_id = str(area.get("lane_id") or area.get("id") or "area")
        area_features.append(
            {
                "type": "Feature",
                "id": str(area.get("id") or source_id),
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [_close_raw_ring(ring) for ring in area.get("rings") or []],
                },
                "properties": {
                    "featureId": "area:%s" % source_id,
                    "elementType": "area",
                    "sourceId": source_id,
                    "label": str(area.get("name") or source_id),
                    "kind": str(area.get("kind") or ("trigger" if area in triggers else "area")),
                },
            }
        )
    node_features = []
    for item in focus:
        point = item.get("point")
        if not point:
            continue
        source_id = str(item.get("id") or item.get("name") or "point")
        node_features.append(
            {
                "type": "Feature",
                "id": source_id,
                "geometry": {"type": "Point", "coordinates": list(point)},
                "properties": {
                    "featureId": "junction:%s" % source_id,
                    "elementType": "junction",
                    "sourceId": source_id,
                    "label": str(item.get("name") or source_id),
                    "kind": "focus",
                },
            }
        )
    return {
        "roads": {"type": "FeatureCollection", "features": road_features},
        "areas": {"type": "FeatureCollection", "features": area_features},
        "nodes": {"type": "FeatureCollection", "features": node_features},
    }


def _close_raw_ring(ring: List[Point]) -> List[List[float]]:
    values = [[float(point[0]), float(point[1])] for point in ring]
    if values and values[0] != values[-1]:
        values.append(list(values[0]))
    return values


def _upgrade_existing_asset(asset: Dict[str, Any]) -> Dict[str, Any]:
    if int(asset.get("schemaVersion") or 1) >= 2 and isinstance(asset.get("coordinateReference"), dict):
        return asset
    asset["schemaVersion"] = 2
    asset["coordinateReference"] = {
        "kind": "local",
        "units": "m",
        "sourceCrs": "",
        "label": "局部工程坐标",
    }
    viewport = asset.get("viewport") if isinstance(asset.get("viewport"), dict) else {}
    asset["displayTransform"] = {
        "type": "affine",
        "sourceBounds": [0, 0, float(viewport.get("width") or STAGE_WIDTH), float(viewport.get("height") or STAGE_HEIGHT)],
    }
    return asset


def _read_feature_lines(items: List[Any]) -> List[Dict[str, Any]]:
    lines = []
    for index, item in enumerate(items):
        points = _read_points(item.get("points") if isinstance(item, dict) else [])
        if len(points) >= 2:
            lines.append({"id": item.get("id") or "line-%s" % (index + 1), "lane_id": item.get("lane_id"), "kind": item.get("kind") or "center_line", "points": points})
    return lines


def _read_opennet(payload: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    lanes = _first_list(payload, ["lanes", "laneList", "laneInfos"])
    lines: List[Dict[str, Any]] = []
    areas: List[Dict[str, Any]] = []
    focus: List[Dict[str, Any]] = []
    for index, lane in enumerate(lanes):
        if not isinstance(lane, dict):
            continue
        lane_id = str(lane.get("id") or lane.get("lane_id") or lane.get("laneId") or "lane-%s" % (index + 1))
        center = _read_geometry_points(
            lane.get("centerLine")
            or lane.get("center_line")
            or lane.get("centerline")
            or lane.get("geometry")
            or lane.get("shape")
        )
        if len(center) >= 2:
            lines.append({"id": "%s-center" % lane_id, "lane_id": lane_id, "kind": "center_line", "points": center})
        for side, value in (
            ("left", lane.get("leftBoundary") or lane.get("left_boundary")),
            ("right", lane.get("rightBoundary") or lane.get("right_boundary")),
        ):
            boundary = _read_geometry_points(value)
            if len(boundary) >= 2:
                lines.append({"id": "%s-%s" % (lane_id, side), "lane_id": lane_id, "kind": "boundary_%s" % side, "points": boundary})
        rings = _read_geometry_rings(lane.get("polygon") or lane.get("laneArea") or lane.get("area") or lane.get("rings"))
        if rings:
            areas.append({"id": "%s-area" % lane_id, "lane_id": lane_id, "kind": "lane_area", "name": str(lane.get("name") or lane_id), "rings": rings})

    for index, item in enumerate(_first_list(payload, ["junctions", "intersections", "focusPoints", "focus_points"])):
        if not isinstance(item, dict):
            continue
        point = _read_point(item.get("center") or item.get("position") or item)
        if point:
            focus.append(
                {
                    "id": str(item.get("id") or "junction-%s" % (index + 1)),
                    "name": str(item.get("name") or item.get("label") or item.get("id") or "路口 %s" % (index + 1)),
                    "point": point,
                }
            )
    return lines, areas, focus


def _first_list(payload: Dict[str, Any], keys: List[str]) -> List[Any]:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, list):
            return value
    return []


def _read_geometry_points(value: Any) -> List[Point]:
    if isinstance(value, dict):
        value = value.get("coordinates") or value.get("points") or value.get("shape")
    return _read_points(value)


def _read_geometry_rings(value: Any) -> List[List[Point]]:
    if isinstance(value, dict):
        value = value.get("coordinates") or value.get("rings") or value.get("points")
    if not isinstance(value, list):
        return []
    if value and _read_point(value[0]):
        ring = _read_points(value)
        return [ring] if len(ring) >= 3 else []
    return [ring for ring in (_read_points(item) for item in value) if len(ring) >= 3]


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
