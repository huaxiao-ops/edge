from __future__ import annotations

import math
import os
from copy import deepcopy
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


Point = Tuple[float, float]
LOCAL_DISPLAY_BOUNDS = [-0.012, -0.007, 0.012, 0.007]


def build_scene_map_config(
    scene: Dict[str, Any],
    roadnet_asset: Optional[Dict[str, Any]],
    devices: Sequence[Dict[str, Any]],
    data_sources: Sequence[Dict[str, Any]],
    bindings: Sequence[Dict[str, Any]],
    semantic_objects: Dict[str, Any],
) -> Dict[str, Any]:
    asset = roadnet_asset or {}
    coordinate_reference = _coordinate_reference(asset, semantic_objects)
    transform = _display_transform(asset, coordinate_reference)
    sources = _roadnet_sources(asset, transform)
    element_index = _feature_index(sources)
    binding_features: List[Dict[str, Any]] = []
    coverage_features: List[Dict[str, Any]] = []
    positioned_targets: Dict[Tuple[str, str], Point] = {}

    for binding in bindings:
        point, point_is_display = _binding_point(binding, element_index)
        if point is not None:
            display_point = point if point_is_display else _to_display(point, transform)
            target_key = (str(binding.get("targetType") or ""), str(binding.get("targetId") or ""))
            positioned_targets[target_key] = display_point
            binding_features.append(
                _point_feature(
                    str(binding.get("id") or binding.get("targetId") or "binding"),
                    display_point,
                    _properties(
                        "binding",
                        str(binding.get("id") or binding.get("targetId") or "binding"),
                        str(binding.get("label") or binding.get("targetId") or "空间绑定"),
                        targetType=target_key[0],
                        targetId=target_key[1],
                        roadnetElementType=str(binding.get("roadnetElementType") or ""),
                        roadnetElementId=str(binding.get("roadnetElementId") or ""),
                    ),
                )
            )
        coverage_feature = _coverage_feature(binding, transform)
        if coverage_feature:
            coverage_features.append(coverage_feature)

    feature_groups = {
        "devices": _collection(_target_features("device", devices, positioned_targets)),
        "dataSources": _collection(_target_features("dataSource", data_sources, positioned_targets)),
        "bindings": _collection(binding_features),
        "coverage": _collection(coverage_features),
        "semanticObjects": _collection(
            _asset_semantic_features(asset, transform)
            + _semantic_features(semantic_objects, positioned_targets)
        ),
    }
    bounds = _source_bounds(sources, binding_features + coverage_features, transform)
    basemap = _basemap_config(coordinate_reference)
    unbound_devices = sum(1 for item in devices if ("device", _target_id(item)) not in positioned_targets)
    return {
        "schemaVersion": 1,
        "engine": "maplibre",
        "coordinateReference": coordinate_reference,
        "bounds": bounds,
        "displayTransform": transform,
        "sources": sources,
        "features": feature_groups,
        "capabilities": {
            "selectRoadElement": True,
            "placeBinding": True,
            "drawCoverage": True,
            "coverageTypes": ["Polygon", "Circle", "Sector"],
            "basemap": bool(basemap["available"]),
            "nodeDisplayMode": "selection-only" if _is_sumo_asset(asset) else "always",
        },
        "basemap": basemap,
        "status": {
            "deviceCount": len(devices),
            "dataSourceCount": len(data_sources),
            "bindingCount": len(bindings),
            "unboundDeviceCount": unbound_devices,
        },
    }


def validate_spatial_binding(
    scene: Dict[str, Any],
    roadnet_asset: Optional[Dict[str, Any]],
    binding: Dict[str, Any],
) -> Dict[str, Any]:
    normalized = deepcopy(binding)
    target_type = str(normalized.get("targetType") or "").strip()
    target_id = str(normalized.get("targetId") or "").strip()
    if not target_type or not target_id:
        raise ValueError("空间绑定必须指定目标类型和目标 ID。")

    known_targets = _known_targets(scene).get(target_type, set())
    if known_targets and target_id not in known_targets:
        raise ValueError("空间绑定目标不存在：%s/%s。" % (target_type, target_id))

    semantic = scene.get("semanticObjects") if isinstance(scene.get("semanticObjects"), dict) else {}
    coordinate_kind = str(_coordinate_reference(roadnet_asset or {}, semantic)["kind"])
    element_id = str(normalized.get("roadnetElementId") or "").strip()
    position = normalized.get("position")
    if isinstance(position, dict) and position:
        try:
            normalized["position"] = _normalize_position(position, coordinate_kind)
        except ValueError:
            if element_id:
                normalized.pop("position", None)
            else:
                raise
    coverage = normalized.get("coverageArea")
    if isinstance(coverage, dict) and coverage:
        normalized["coverageArea"] = _normalize_coverage(coverage, coordinate_kind)

    known_elements = _known_roadnet_elements(roadnet_asset or {})
    if element_id and known_elements and element_id not in known_elements:
        raise ValueError("路网元素不存在：%s。" % element_id)
    if not element_id and not normalized.get("position"):
        raise ValueError("空间绑定必须选择路网元素或在地图上放置点位。")
    return normalized


def _coordinate_reference(asset: Dict[str, Any], semantic: Dict[str, Any]) -> Dict[str, Any]:
    existing = asset.get("coordinateReference")
    if isinstance(existing, dict) and existing.get("kind") in {"wgs84", "local"}:
        kind = str(existing["kind"])
        return {
            "kind": kind,
            "units": existing.get("units") or ("degrees" if kind == "wgs84" else "m"),
            "sourceCrs": existing.get("sourceCrs") or ("EPSG:4326" if kind == "wgs84" else ""),
            "label": existing.get("label") or ("WGS84" if kind == "wgs84" else "局部工程坐标"),
        }
    web_map = asset.get("webMap")
    if isinstance(web_map, dict) and web_map.get("coordinateSystem") == "wgs84":
        return {"kind": "wgs84", "units": "degrees", "sourceCrs": "EPSG:4326", "label": "WGS84"}
    presentation = semantic.get("mapPresentation")
    if isinstance(presentation, dict) and presentation.get("coordinateMode") == "wgs84":
        return {
            "kind": "wgs84",
            "units": "degrees",
            "sourceCrs": str(presentation.get("sourceCrs") or "EPSG:4326"),
            "label": "WGS84",
        }
    return {"kind": "local", "units": "m", "sourceCrs": "", "label": "局部工程坐标"}


def _display_transform(asset: Dict[str, Any], coordinate_reference: Dict[str, Any]) -> Dict[str, Any]:
    if coordinate_reference["kind"] == "wgs84":
        bounds = _asset_source_bounds(asset)
        return {"type": "identity", "sourceBounds": bounds, "displayBounds": bounds}
    web_map = asset.get("webMap") if isinstance(asset.get("webMap"), dict) else {}
    web_bounds = web_map.get("bounds")
    projection = web_map.get("projection") if isinstance(web_map.get("projection"), dict) else {}
    source_bounds = projection.get("convBoundary")
    if (
        isinstance(source_bounds, list)
        and len(source_bounds) == 4
        and isinstance(web_bounds, list)
        and len(web_bounds) == 4
        and all(isinstance(value, (int, float)) and math.isfinite(value) for value in [*source_bounds, *web_bounds])
    ):
        return {
            "type": "affine",
            "sourceBounds": [float(value) for value in source_bounds],
            "displayBounds": [float(value) for value in web_bounds],
        }
    map_sources = asset.get("mapSources")
    source_bounds = _geojson_sources_bounds(map_sources) if isinstance(map_sources, dict) else None
    if source_bounds is None:
        viewport = asset.get("viewport") if isinstance(asset.get("viewport"), dict) else {}
        source_bounds = [0.0, 0.0, float(viewport.get("width") or 1100), float(viewport.get("height") or 620)]
    return {"type": "affine", "sourceBounds": source_bounds, "displayBounds": list(LOCAL_DISPLAY_BOUNDS)}


def _roadnet_sources(asset: Dict[str, Any], transform: Dict[str, Any]) -> Dict[str, Any]:
    web_map = asset.get("webMap")
    if isinstance(web_map, dict) and web_map.get("lanesUrl"):
        return {
            "roads": {"url": str(web_map.get("lanesUrl") or ""), "data": _collection([])},
            "areas": _collection([]),
            "nodes": {"url": str(web_map.get("nodesUrl") or ""), "data": _collection([])},
        }
    raw_sources = asset.get("mapSources")
    if isinstance(raw_sources, dict) and raw_sources:
        return {
            key: _transform_collection(raw_sources.get(key) or _collection([]), transform)
            for key in ("roads", "areas", "nodes")
        }
    roads: List[Dict[str, Any]] = []
    for line in asset.get("laneLines") or []:
        points = [_to_display(_pair(point), transform) for point in line.get("points") or []]
        if len(points) < 2:
            continue
        source_id = str(line.get("lane_id") or line.get("id") or "road")
        roads.append(
            _feature(
                str(line.get("id") or source_id),
                {"type": "LineString", "coordinates": points},
                _properties("lane", source_id, source_id, kind=str(line.get("kind") or "road")),
            )
        )
    areas: List[Dict[str, Any]] = []
    for area in list(asset.get("laneAreas") or []) + list(asset.get("triggerAreas") or []):
        rings = [_closed_ring([_to_display(_pair(point), transform) for point in ring]) for ring in area.get("rings") or [] if len(ring) >= 3]
        if not rings:
            continue
        source_id = str(area.get("lane_id") or area.get("id") or "area")
        areas.append(
            _feature(
                str(area.get("id") or source_id),
                {"type": "Polygon", "coordinates": rings},
                _properties("area", source_id, str(area.get("name") or source_id), kind=str(area.get("kind") or "area")),
            )
        )
    nodes: List[Dict[str, Any]] = []
    for point in asset.get("focusPoints") or []:
        source_id = str(point.get("id") or point.get("name") or "point")
        nodes.append(
            _point_feature(
                source_id,
                _to_display((float(point.get("x") or 0), float(point.get("y") or 0)), transform),
                _properties("junction", source_id, str(point.get("name") or source_id), kind="focus"),
            )
        )
    return {"roads": _collection(roads), "areas": _collection(areas), "nodes": _collection(nodes)}


def _target_features(
    target_type: str,
    items: Sequence[Dict[str, Any]],
    positioned_targets: Dict[Tuple[str, str], Point],
) -> List[Dict[str, Any]]:
    result = []
    for item in items:
        target_id = _target_id(item)
        point = positioned_targets.get((target_type, target_id))
        if point is None:
            continue
        result.append(
            _point_feature(
                target_id,
                point,
                _properties(
                    target_type,
                    target_id,
                    str(item.get("name") or target_id),
                    deviceType=str(item.get("type") or item.get("sourceType") or ""),
                    status=str(item.get("status") or "待检查"),
                    capabilities=",".join(str(value) for value in item.get("capabilities") or []),
                ),
            )
        )
    return result


def _semantic_features(
    semantic: Dict[str, Any],
    positioned_targets: Dict[Tuple[str, str], Point],
) -> List[Dict[str, Any]]:
    result = []
    sumo = semantic.get("sumo") if isinstance(semantic.get("sumo"), dict) else {}
    for key, target_type in {"signals": "signal", "busStops": "busStop", "detectors": "detector"}.items():
        values = semantic.get(key) or sumo.get(key) or []
        for item in values if isinstance(values, list) else []:
            if not isinstance(item, dict):
                continue
            target_id = _target_id(item)
            point = positioned_targets.get((target_type, target_id))
            if point is not None:
                result.append(_point_feature(target_id, point, _properties(target_type, target_id, str(item.get("name") or target_id))))
    return result


def _asset_semantic_features(asset: Dict[str, Any], transform: Dict[str, Any]) -> List[Dict[str, Any]]:
    result: List[Dict[str, Any]] = []
    seen = set()
    for junction in asset.get("runtimeJunctions") or []:
        if not isinstance(junction, dict):
            continue
        source_id = str(junction.get("junctionId") or junction.get("tlLogicId") or "").strip()
        point = _position_pair(junction.get("position") or {})
        if not source_id or point is None:
            continue
        seen.add(source_id)
        result.append(
            _point_feature(
                source_id,
                point,
                _properties(
                    "junction",
                    source_id,
                    source_id,
                    semanticRole="signal-junction",
                    tlLogicId=str(junction.get("tlLogicId") or source_id),
                    movementLabel=str(junction.get("movementLabel") or ""),
                    status="ready",
                ),
            )
        )
    for station in asset.get("runtimeStations") or []:
        if not isinstance(station, dict):
            continue
        source_id = str(station.get("stationId") or station.get("id") or "").strip()
        point = _position_pair(station.get("position") or {})
        if not source_id or point is None:
            continue
        seen.add(source_id)
        result.append(
            _point_feature(
                source_id,
                point,
                _properties(
                    "stop",
                    source_id,
                    str(station.get("name") or station.get("label") or source_id),
                    semanticRole="virtual-bus-stop",
                    laneId=str(station.get("laneId") or ""),
                    status="ready",
                ),
            )
        )
    for station in asset.get("virtualStations") or []:
        if not isinstance(station, dict):
            continue
        source_id = str(station.get("sourceId") or station.get("id") or "").strip()
        world_position = station.get("worldPosition") if isinstance(station.get("worldPosition"), dict) else {}
        point = _position_pair(world_position)
        if not source_id or source_id in seen or point is None:
            continue
        result.append(
            _point_feature(
                source_id,
                _to_display(point, transform),
                _properties(
                    "stop",
                    source_id,
                    str(station.get("label") or station.get("name") or source_id),
                    laneId=str(station.get("laneId") or ""),
                    semanticRole="virtual-bus-stop",
                    status="ready",
                ),
            )
        )
    return result


def _is_sumo_asset(asset: Dict[str, Any]) -> bool:
    source_format = str(asset.get("sourceFormat") or "").lower()
    source_kind = str(asset.get("sourceKind") or "").lower()
    return source_format == "sumo" or source_kind.startswith("sumo") or bool(asset.get("runtimeJunctions"))


def _binding_point(binding: Dict[str, Any], element_index: Dict[str, Point]) -> Tuple[Optional[Point], bool]:
    position = binding.get("position")
    if isinstance(position, dict) and position:
        return (_position_pair(position), False)
    return (element_index.get(str(binding.get("roadnetElementId") or "")), True)


def _coverage_feature(binding: Dict[str, Any], transform: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    coverage = binding.get("coverageArea")
    if not isinstance(coverage, dict) or not coverage:
        return None
    geometry = _coverage_geometry(coverage, transform)
    if not geometry:
        return None
    binding_id = str(binding.get("id") or binding.get("targetId") or "coverage")
    return _feature(
        "coverage:%s" % binding_id,
        geometry,
        _properties("coverage", binding_id, str(binding.get("label") or binding.get("targetId") or "覆盖范围"), coverageType=str(coverage.get("type") or "Polygon")),
    )


def _coverage_geometry(coverage: Dict[str, Any], transform: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    kind = str(coverage.get("type") or "").lower()
    if kind == "polygon":
        value = coverage.get("coordinates") or []
        rings = value if value and isinstance(value[0], list) and value[0] and isinstance(value[0][0], (list, tuple)) else [value]
        display_rings = [_closed_ring([_to_display(_pair(point), transform) for point in ring]) for ring in rings if len(ring) >= 3]
        return {"type": "Polygon", "coordinates": display_rings} if display_rings else None
    center = coverage.get("center") if isinstance(coverage.get("center"), dict) else {}
    center_point = _position_pair(center)
    radius = float(coverage.get("radiusM") or 0)
    if center_point is None or radius <= 0:
        return None
    sweep = float(coverage.get("angleDeg") or 60) if kind == "sector" else 360.0
    start = float(coverage.get("bearingDeg") or 0) - sweep / 2 if kind == "sector" else 0.0
    count = max(18, int(sweep / 6))
    arc = [_offset_point(center_point, radius, start + sweep * index / count, transform) for index in range(count + 1)]
    ring = [center_point, *arc, center_point] if kind == "sector" else arc
    return {"type": "Polygon", "coordinates": [_closed_ring([_to_display(point, transform) for point in ring])]}


def _normalize_position(position: Dict[str, Any], expected_kind: str) -> Dict[str, Any]:
    kind = str(position.get("coordinateSystem") or position.get("kind") or expected_kind).lower()
    if kind != expected_kind:
        raise ValueError("空间绑定坐标系与场景坐标系不一致。")
    point = _position_pair(position)
    if point is None:
        raise ValueError("空间绑定点位坐标无效。")
    if kind == "wgs84":
        if not (-180 <= point[0] <= 180 and -90 <= point[1] <= 90):
            raise ValueError("WGS84 点位经纬度无效。")
        return {"coordinateSystem": "wgs84", "lng": point[0], "lat": point[1]}
    return {"coordinateSystem": "local", "x": point[0], "y": point[1]}


def _normalize_coverage(coverage: Dict[str, Any], expected_kind: str) -> Dict[str, Any]:
    kind = str(coverage.get("type") or "").strip().title()
    if kind not in {"Polygon", "Circle", "Sector"}:
        raise ValueError("覆盖区只支持 Polygon、Circle 或 Sector。")
    coordinate_system = str(coverage.get("coordinateSystem") or expected_kind).lower()
    if coordinate_system != expected_kind:
        raise ValueError("覆盖区坐标系与场景坐标系不一致。")
    if kind == "Polygon":
        value = coverage.get("coordinates")
        if not isinstance(value, list):
            raise ValueError("Polygon 覆盖区缺少坐标。")
        ring = value[0] if value and isinstance(value[0], list) and value[0] and isinstance(value[0][0], (list, tuple)) else value
        points = [_pair(point) for point in ring]
        if len(points) < 3 or len(set(points)) < 3:
            raise ValueError("Polygon 覆盖区至少需要三个不同点。")
        return {"type": kind, "coordinateSystem": expected_kind, "coordinates": [_closed_ring(points)]}
    center = coverage.get("center") if isinstance(coverage.get("center"), dict) else {}
    radius = _positive_number(coverage.get("radiusM"), "覆盖半径")
    result: Dict[str, Any] = {
        "type": kind,
        "coordinateSystem": expected_kind,
        "center": _normalize_position({**center, "coordinateSystem": expected_kind}, expected_kind),
        "radiusM": radius,
    }
    if kind == "Sector":
        result["bearingDeg"] = _finite_number(coverage.get("bearingDeg", 0), "扇区朝向") % 360
        angle = _positive_number(coverage.get("angleDeg", 60), "扇区张角")
        if angle > 360:
            raise ValueError("扇区张角不能超过 360 度。")
        result["angleDeg"] = angle
    return result


def _known_targets(scene: Dict[str, Any]) -> Dict[str, set[str]]:
    result = {
        "device": {_target_id(item) for item in scene.get("devices") or []},
        "dataSource": {_target_id(item) for item in scene.get("dataSources") or []},
    }
    semantic = scene.get("semanticObjects") if isinstance(scene.get("semanticObjects"), dict) else {}
    sumo = semantic.get("sumo") if isinstance(semantic.get("sumo"), dict) else {}
    for key, target_type in {"signals": "signal", "busStops": "busStop", "detectors": "detector"}.items():
        values = semantic.get(key) or sumo.get(key) or []
        result[target_type] = {_target_id(item) for item in values if isinstance(item, dict)}
    return result


def _known_roadnet_elements(asset: Dict[str, Any]) -> set[str]:
    values: set[str] = set()
    for key in ("laneLines", "laneAreas", "triggerAreas", "focusPoints"):
        for item in asset.get(key) or []:
            for field in ("id", "lane_id", "name"):
                value = str(item.get(field) or "").strip()
                if value:
                    values.add(value)
    for collection in (asset.get("mapSources") or {}).values() if isinstance(asset.get("mapSources"), dict) else []:
        for feature in collection.get("features") or []:
            props = feature.get("properties") or {}
            for field in ("sourceId", "laneId", "edgeId", "junctionId"):
                value = str(props.get(field) or "").strip()
                if value:
                    values.add(value)
    return values


def _feature_index(sources: Dict[str, Any]) -> Dict[str, Point]:
    result: Dict[str, Point] = {}
    for source in sources.values():
        collection = source.get("data") if isinstance(source, dict) and isinstance(source.get("data"), dict) else source
        if not isinstance(collection, dict):
            continue
        for feature in collection.get("features") or []:
            props = feature.get("properties") or {}
            source_id = str(props.get("sourceId") or "")
            center = _geometry_center(feature.get("geometry") or {})
            if source_id and center:
                result[source_id] = center
    return result


def _transform_collection(collection: Dict[str, Any], transform: Dict[str, Any]) -> Dict[str, Any]:
    result = deepcopy(collection)
    for feature in result.get("features") or []:
        geometry = feature.get("geometry")
        if isinstance(geometry, dict):
            geometry["coordinates"] = _transform_coordinates(geometry.get("coordinates"), transform)
    return result


def _transform_coordinates(value: Any, transform: Dict[str, Any]) -> Any:
    if isinstance(value, (list, tuple)) and len(value) >= 2 and all(isinstance(item, (int, float)) for item in value[:2]):
        return list(_to_display((float(value[0]), float(value[1])), transform))
    if isinstance(value, list):
        return [_transform_coordinates(item, transform) for item in value]
    return value


def _to_display(point: Point, transform: Dict[str, Any]) -> Point:
    if transform.get("type") == "identity":
        return point
    source = transform["sourceBounds"]
    display = transform["displayBounds"]
    span_x = max(float(source[2]) - float(source[0]), 1e-9)
    span_y = max(float(source[3]) - float(source[1]), 1e-9)
    x = float(display[0]) + (point[0] - float(source[0])) / span_x * (float(display[2]) - float(display[0]))
    y = float(display[1]) + (point[1] - float(source[1])) / span_y * (float(display[3]) - float(display[1]))
    return (round(x, 9), round(y, 9))


def _offset_point(center: Point, radius_m: float, bearing_deg: float, transform: Dict[str, Any]) -> Point:
    radians = math.radians(bearing_deg)
    if transform.get("type") == "identity":
        lat_scale = 111_320.0
        lng_scale = max(1.0, lat_scale * math.cos(math.radians(center[1])))
        return (center[0] + math.sin(radians) * radius_m / lng_scale, center[1] + math.cos(radians) * radius_m / lat_scale)
    return (center[0] + math.sin(radians) * radius_m, center[1] + math.cos(radians) * radius_m)


def _basemap_config(coordinate_reference: Dict[str, Any]) -> Dict[str, Any]:
    if coordinate_reference["kind"] != "wgs84":
        return {"available": False, "enabled": False, "styleUrl": "", "tileUrl": ""}
    style_url = str(os.getenv("SCENE_MAP_STYLE_URL") or "").strip()
    tile_url = str(os.getenv("SCENE_MAP_TILE_URL") or "").strip()
    return {"available": bool(style_url or tile_url), "enabled": bool(style_url or tile_url), "styleUrl": style_url, "tileUrl": tile_url}


def _source_bounds(
    sources: Dict[str, Any],
    extras: Sequence[Dict[str, Any]],
    transform: Dict[str, Any],
) -> List[float]:
    points: List[Point] = []
    for source in sources.values():
        collection = source.get("data") if isinstance(source, dict) and isinstance(source.get("data"), dict) else source
        if isinstance(collection, dict):
            for feature in collection.get("features") or []:
                points.extend(_coordinate_pairs((feature.get("geometry") or {}).get("coordinates")))
    for feature in extras:
        points.extend(_coordinate_pairs((feature.get("geometry") or {}).get("coordinates")))
    if not points:
        return list(transform.get("displayBounds") or LOCAL_DISPLAY_BOUNDS)
    return [min(item[0] for item in points), min(item[1] for item in points), max(item[0] for item in points), max(item[1] for item in points)]


def _asset_source_bounds(asset: Dict[str, Any]) -> List[float]:
    source = asset.get("sourceBounds") if isinstance(asset.get("sourceBounds"), dict) else {}
    values = [source.get("min_lng"), source.get("min_lat"), source.get("max_lng"), source.get("max_lat")]
    if all(isinstance(value, (int, float)) and math.isfinite(value) for value in values):
        return [float(value) for value in values]
    web_bounds = (asset.get("webMap") or {}).get("bounds") if isinstance(asset.get("webMap"), dict) else None
    return [float(value) for value in web_bounds] if isinstance(web_bounds, list) and len(web_bounds) == 4 else list(LOCAL_DISPLAY_BOUNDS)


def _geojson_sources_bounds(sources: Dict[str, Any]) -> Optional[List[float]]:
    points: List[Point] = []
    for collection in sources.values():
        if isinstance(collection, dict):
            for feature in collection.get("features") or []:
                points.extend(_coordinate_pairs((feature.get("geometry") or {}).get("coordinates")))
    if not points:
        return None
    return [min(item[0] for item in points), min(item[1] for item in points), max(item[0] for item in points), max(item[1] for item in points)]


def _geometry_center(geometry: Dict[str, Any]) -> Optional[Point]:
    points = list(_coordinate_pairs(geometry.get("coordinates")))
    if not points:
        return None
    return (sum(item[0] for item in points) / len(points), sum(item[1] for item in points) / len(points))


def _coordinate_pairs(value: Any) -> Iterable[Point]:
    if isinstance(value, (list, tuple)) and len(value) >= 2 and all(isinstance(item, (int, float)) for item in value[:2]):
        yield (float(value[0]), float(value[1]))
    elif isinstance(value, list):
        for item in value:
            yield from _coordinate_pairs(item)


def _properties(element_type: str, source_id: str, label: str, **extra: Any) -> Dict[str, Any]:
    return {"featureId": "%s:%s" % (element_type, source_id), "elementType": element_type, "sourceId": source_id, "label": label, **extra}


def _collection(features: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return {"type": "FeatureCollection", "features": list(features)}


def _feature(feature_id: str, geometry: Dict[str, Any], properties: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "Feature", "id": feature_id, "geometry": geometry, "properties": properties}


def _point_feature(feature_id: str, point: Point, properties: Dict[str, Any]) -> Dict[str, Any]:
    return _feature(feature_id, {"type": "Point", "coordinates": [point[0], point[1]]}, properties)


def _closed_ring(points: Sequence[Point]) -> List[List[float]]:
    ring = [[float(point[0]), float(point[1])] for point in points]
    if ring and ring[0] != ring[-1]:
        ring.append(list(ring[0]))
    return ring


def _target_id(item: Dict[str, Any]) -> str:
    return str(item.get("id") or item.get("endpoint") or item.get("name") or "")


def _position_pair(position: Dict[str, Any]) -> Optional[Point]:
    if "lng" in position or str(position.get("coordinateSystem") or "") == "wgs84":
        return _finite_pair(position.get("lng"), position.get("lat"))
    return _finite_pair(position.get("x"), position.get("y"))


def _pair(value: Any) -> Point:
    if isinstance(value, dict):
        point = _position_pair(value)
    elif isinstance(value, (list, tuple)) and len(value) >= 2:
        point = _finite_pair(value[0], value[1])
    else:
        point = None
    if point is None:
        raise ValueError("坐标必须包含两个有限数值。")
    return point


def _finite_pair(first: Any, second: Any) -> Optional[Point]:
    try:
        point = (float(first), float(second))
    except (TypeError, ValueError):
        return None
    return point if all(math.isfinite(value) for value in point) else None


def _finite_number(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("%s必须是有限数值。" % label) from exc
    if not math.isfinite(number):
        raise ValueError("%s必须是有限数值。" % label)
    return number


def _positive_number(value: Any, label: str) -> float:
    number = _finite_number(value, label)
    if number <= 0:
        raise ValueError("%s必须大于 0。" % label)
    return number
