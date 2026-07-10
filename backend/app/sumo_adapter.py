from __future__ import annotations

import csv
import hashlib
import os
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote
from xml.etree import ElementTree as ET

from .store import json_dumps, json_loads, now_iso, safe_id
from .sumo_web_assets import build_sumo_web_assets, parse_location as parse_sumo_location


STAGE_WIDTH = 1100
STAGE_HEIGHT = 620
STAGE_PADDING = 54
DEFAULT_LANE_WIDTH = 3.5
SUMO_PACKAGE_ROOT = "sumo-packages"
SUMO_ZIP_ROOT = "_sumo_zip_uploads"
SUMO_CONVERTED_ROADNET_FORMAT = "geojson"
SUMO_CONVERTED_ROADNET_LABEL = "SUMO 转 GeoJSON 路网"
SUMO_VIRTUAL_STATION_IDS = {
    "v3_bs_8_5_j9_upstream_virtual": "上游虚拟站",
    "v3_bs_j9_downstream_virtual": "J9下游虚拟站",
}
SUMO_STATION_FOCUS_PADDING = 100.0
SUMO_STATION_FOCUS_MIN_SIZE = 420.0


Point = Tuple[float, float]


class SumoPackageService:
    """SUMO packages are Adapter inputs that become SceneContext, not fixed demo scenes."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def inspect_from_path(self, package_path: str) -> Dict[str, Any]:
        root = self._resolve_allowed_path(package_path)
        if not root.exists():
            raise ValueError("SUMO 包路径不存在。")
        if root.is_file() and root.suffix.lower() == ".zip":
            root = self._extract_zip(root, self.store.upload_root / SUMO_ZIP_ROOT / safe_id(root.stem))
        if not root.is_dir():
            raise ValueError("SUMO 包路径必须是目录或 zip 文件。")
        return self.inspect_root(root)

    def inspect_zip(self, package_zip: Any) -> Dict[str, Any]:
        filename = Path(getattr(package_zip, "filename", "") or "sumo-package.zip")
        target = self.store.upload_root / SUMO_ZIP_ROOT / ("%s-%s" % (int(time.time() * 1000), safe_id(filename.stem)))
        zip_path = target.with_suffix(".zip")
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        package_zip.save(str(zip_path))
        root = self._extract_zip(zip_path, target)
        return self.inspect_root(root)

    def import_from_path(self, package_path: str, scene_patch: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        root = self._resolve_allowed_path(package_path)
        if not root.exists():
            raise ValueError("SUMO 包路径不存在。")
        package_id = self._package_id(root)
        target = self.store.upload_root / SUMO_PACKAGE_ROOT / package_id
        if root.is_file() and root.suffix.lower() == ".zip":
            if target.exists():
                shutil.rmtree(str(target), ignore_errors=True)
            root = self._extract_zip(root, target)
        elif root.is_dir():
            if target.exists():
                shutil.rmtree(str(target), ignore_errors=True)
            shutil.copytree(str(root), str(target), ignore=shutil.ignore_patterns("__pycache__", ".git", ".venv"))
            root = target
        else:
            raise ValueError("SUMO 包路径必须是目录或 zip 文件。")
        return self.import_root(root, scene_patch or {})

    def import_zip(self, package_zip: Any, scene_patch: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        filename = Path(getattr(package_zip, "filename", "") or "sumo-package.zip")
        package_id = "%s-%s" % (int(time.time() * 1000), safe_id(filename.stem))
        target = self.store.upload_root / SUMO_PACKAGE_ROOT / package_id
        zip_path = target.with_suffix(".zip")
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        package_zip.save(str(zip_path))
        root = self._extract_zip(zip_path, target)
        return self.import_root(root, scene_patch or {})

    def import_root(self, root: Path, scene_patch: Dict[str, Any]) -> Dict[str, Any]:
        manifest = self.inspect_root(root)
        scenario = self._select_scenario(manifest, str(scene_patch.get("scenarioId") or ""))
        net_path = root / scenario["netFile"]
        sumocfg_path = root / scenario["sumocfg"] if scenario.get("sumocfg") else None
        roadnet_id = "sumo-%s" % manifest["packageId"]
        asset = build_roadnet_asset(
            net_path,
            roadnet_id,
            str(scene_patch.get("name") or manifest["name"]),
            sumocfg_path=sumocfg_path,
        )
        web_asset_dir = root / "_web_roadnet"
        web_map = build_sumo_web_assets(
            net_path,
            scenario,
            web_asset_dir,
            self._public_asset_prefix(web_asset_dir),
            str(scene_patch.get("sourceCrs") or ""),
            build_sumo_devices(root, scenario) + list(scene_patch.get("devices") or []),
        )
        asset["webMap"] = web_map
        asset["sourceBounds"] = {
            "min_lng": web_map["bounds"][0],
            "min_lat": web_map["bounds"][1],
            "max_lng": web_map["bounds"][2],
            "max_lat": web_map["bounds"][3],
        }
        asset["stats"] = {**asset.get("stats", {}), **web_map.get("stats", {})}
        result_tables = read_result_tables(root, manifest)
        semantic_objects = scene_patch.get("semanticObjects") if isinstance(scene_patch.get("semanticObjects"), dict) else {}
        sumo_context = {
            "manifest": manifest,
            "primaryScenario": scenario,
            "resultTables": result_tables["tables"],
            "resultSummary": result_tables["summary"],
            "traciContract": build_traci_contract(root, scenario),
            "webMap": web_map,
        }
        data_sources = build_sumo_data_sources(root, manifest, scenario, result_tables)
        draft_source = self._data_source_from_draft(scene_patch, len(data_sources) + 1)
        if draft_source:
            data_sources.append(draft_source)
        data_sources += list(scene_patch.get("dataSources") or [])

        scene = {
            "name": str(scene_patch.get("name") or manifest["name"]),
            "roadnetId": roadnet_id,
            "roadnetFormat": SUMO_CONVERTED_ROADNET_FORMAT,
            "roadnetFmt": SUMO_CONVERTED_ROADNET_LABEL,
            "roadnetSourceType": "imported",
            "roadnetFileName": Path(scenario["sumocfg"]).name,
            "dataMode": str(scene_patch.get("dataMode") or "离线场景数据"),
            "sceneType": "bus_priority" if manifest["busStopCount"] else "custom",
            "description": str(scene_patch.get("description") or "场景文件自动接入"),
            "tags": ["scene-file", "traci"],
            "devices": build_sumo_devices(root, scenario) + list(scene_patch.get("devices") or []),
            "dataSources": data_sources,
            "spatialBindings": build_sumo_spatial_bindings(root, scenario, asset),
            "semanticObjects": {
                **semantic_objects,
                "sumo": sumo_context,
                "busLines": manifest.get("busLines", []),
                "busStops": manifest.get("busStops", []),
                "detectors": manifest.get("detectors", []),
                "signals": manifest.get("signals", []),
            },
        }

        created = self.store.create_scene(scene)
        self.store.save_roadnet_asset(
            roadnet_id,
            asset,
            {
                "fileName": Path(scenario["netFile"]).name,
                "savedPath": str(net_path),
                "uploadedAt": now_iso(),
                "format": SUMO_CONVERTED_ROADNET_FORMAT,
                "sourceFormat": "sumo",
                "sumocfgPath": str(sumocfg_path) if sumocfg_path else "",
                "packageRoot": str(root),
                "packageId": manifest["packageId"],
                "webAssetRoot": str(web_asset_dir),
            },
        )
        context = {
            "scene": self.store.get_scene(int(created["id"])),
            "roadnetAsset": asset,
            "sumo": sumo_context,
        }
        return {"scene": context["scene"], "context": context, "manifest": manifest}

    def _public_asset_prefix(self, path: Path) -> str:
        upload_root = self.store.upload_root.resolve()
        resolved = path.resolve()
        if not is_relative_to(resolved, upload_root):
            raise ValueError("标准地图资产不在上传目录内。")
        return "/adapter-assets/%s" % quote(rel(upload_root, resolved), safe="/")

    def _data_source_from_draft(self, scene_patch: Dict[str, Any], index: int) -> Optional[Dict[str, Any]]:
        draft = scene_patch.get("dataSourceDraft") if isinstance(scene_patch.get("dataSourceDraft"), dict) else {}
        name = str(draft.get("name") or "").strip()
        endpoint = str(draft.get("endpoint") or "").strip()
        if not name and not endpoint:
            return None
        return {
            "id": "sumo-extra-source-%s" % index,
            "name": name or "场景数据源",
            "sourceType": draft.get("sourceType") or "offline",
            "endpoint": endpoint,
            "status": "ready" if endpoint else "pending",
            "config": {"mode": str(scene_patch.get("dataMode") or "离线场景数据")},
        }

    def results_for_scene(self, scene_id: int) -> Dict[str, Any]:
        scene = self.store.get_scene(scene_id)
        if not scene:
            raise ValueError("场景不存在。")
        sumo = (scene.get("semanticObjects") or {}).get("sumo")
        if not isinstance(sumo, dict):
            raise ValueError("该场景没有 SUMO 上下文。")
        manifest = sumo.get("manifest") or {}
        package_root = manifest.get("packageRoot")
        if not package_root:
            raise ValueError("SUMO 包路径缺失。")
        return read_result_tables(Path(package_root), manifest)

    def _resolve_allowed_path(self, package_path: str) -> Path:
        text = str(package_path or "").strip().strip('"')
        if not text:
            raise ValueError("缺少 SUMO 包路径。")
        target = Path(text).expanduser().resolve()
        allowed_roots = self._allowed_roots()
        if not any(is_relative_to(target, root) for root in allowed_roots):
            allowed = "、".join(str(root) for root in allowed_roots)
            raise ValueError("SUMO 包路径不在允许范围内：%s" % allowed)
        return target

    def _allowed_roots(self) -> List[Path]:
        configured = os.environ.get("SUMO_IMPORT_ROOTS", "")
        roots = [Path(item).expanduser().resolve() for item in configured.split(os.pathsep) if item.strip()]
        roots.extend(
            [
                self.store.upload_root.resolve(),
                self.store.static_root.resolve(),
                self.store.upload_root.resolve().parents[2],
                self.store.upload_root.resolve().parents[3] if len(self.store.upload_root.resolve().parents) > 3 else self.store.upload_root.resolve(),
                Path.cwd().resolve(),
                Path.cwd().resolve().parent,
                Path.cwd().resolve().parent.parent,
                Path("/data/ClawTLC").resolve(),
            ]
        )
        deduped: List[Path] = []
        for root in roots:
            if root not in deduped:
                deduped.append(root)
        return deduped

    def _extract_zip(self, zip_path: Path, target: Path) -> Path:
        if target.exists():
            shutil.rmtree(str(target), ignore_errors=True)
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(str(zip_path)) as archive:
            for member in archive.infolist():
                if member.is_dir():
                    continue
                destination = (target / member.filename).resolve()
                if not is_relative_to(destination, target.resolve()):
                    raise ValueError("SUMO zip 包含非法路径。")
            archive.extractall(str(target))
        children = [item for item in target.iterdir() if item.is_dir()]
        files = [item for item in target.iterdir() if item.is_file()]
        if len(children) == 1 and not files:
            return children[0]
        return target

    def inspect_root(self, root: Path) -> Dict[str, Any]:
        root = root.resolve()
        sumocfg_files = sorted(root.rglob("*.sumocfg"))
        preferred = [item for item in sumocfg_files if "required_helpers" not in {part.lower() for part in item.parts}]
        if preferred:
            sumocfg_files = preferred
        if not sumocfg_files:
            net_files = sorted(root.rglob("*.net.xml"))
            if not net_files:
                raise ValueError("没有找到 .sumocfg 或 .net.xml。")
            sumocfg_files = []

        scenarios = [parse_sumo_scenario(root, path) for path in sumocfg_files]
        if not scenarios:
            net_path = sorted(root.rglob("*.net.xml"))[0]
            scenarios = [scenario_from_net(root, net_path)]

        primary = self._select_scenario({"scenarios": scenarios}, "")
        result_tables = discover_result_tables(root)
        manifest = {
            "packageId": self._package_id(root),
            "name": normalize_package_name(root.name),
            "packageRoot": str(root),
            "scenarioCount": len(scenarios),
            "scenarios": scenarios,
            "primaryScenarioId": primary["id"],
            "roadnetStats": primary["roadnetStats"],
            "routeStats": primary["routeStats"],
            "additionalStats": primary["additionalStats"],
            "resultTables": result_tables,
            "busStopCount": primary["additionalStats"].get("busStopCount", 0),
            "busLines": primary.get("busLines", []),
            "busStops": primary.get("busStops", []),
            "detectors": primary.get("detectors", []),
            "signals": primary.get("signals", []),
            "warnings": build_manifest_warnings(scenarios, result_tables),
        }
        return manifest

    def _select_scenario(self, manifest: Dict[str, Any], scenario_id: str) -> Dict[str, Any]:
        scenarios = manifest.get("scenarios") or []
        if not scenarios:
            raise ValueError("SUMO 包没有可用场景。")
        if scenario_id:
            selected = next((item for item in scenarios if item.get("id") == scenario_id), None)
            if selected:
                return selected
        return sorted(scenarios, key=scenario_score, reverse=True)[0]

    def _package_id(self, root: Path) -> str:
        upload_package_root = (self.store.upload_root / SUMO_PACKAGE_ROOT).resolve()
        resolved = root.resolve()
        if resolved.parent == upload_package_root:
            return resolved.name
        name = normalize_package_name(root.stem if root.is_file() else root.name)
        ascii_slug = "".join(ch if (ch.isascii() and ch.isalnum()) else "-" for ch in name.lower())
        while "--" in ascii_slug:
            ascii_slug = ascii_slug.replace("--", "-")
        digest = hashlib.sha1(str(root).encode("utf-8")).hexdigest()[:10]
        return "%s-%s" % (ascii_slug.strip("-") or "sumo-package", digest)


def parse_sumo_scenario(root: Path, sumocfg_path: Path) -> Dict[str, Any]:
    xml = parse_xml(sumocfg_path)
    base = sumocfg_path.parent
    input_node = first_child(xml, "input")
    time_node = first_child(xml, "time")
    output_node = first_child(xml, "output")
    net_files = resolve_value_paths(root, base, node_value(first_child(input_node, "net-file")))
    route_files = resolve_value_paths(root, base, node_value(first_child(input_node, "route-files")))
    additional_files = resolve_value_paths(root, base, node_value(first_child(input_node, "additional-files")))
    net_file = net_files[0] if net_files else next(iter(sorted(root.rglob("*.net.xml"))), None)
    if not net_file:
        raise ValueError("SUMO 配置缺少 net-file。")

    output_files = []
    if output_node is not None:
        for child in list(output_node):
            value = node_value(child)
            if value:
                output_files.extend(relativize_paths(root, resolve_value_paths(root, base, value)))

    route_stats = merge_stats([parse_route_file(path) for path in route_files])
    additional_stats = merge_additional_stats([parse_additional_file(path) for path in additional_files])
    roadnet_stats = parse_net_stats(net_file)
    projection = parse_net_projection(net_file)
    signals = parse_signals(net_file)
    scenario = {
        "id": safe_id(sumocfg_path.stem),
        "name": scenario_name(sumocfg_path),
        "sumocfg": rel(root, sumocfg_path),
        "netFile": rel(root, net_file),
        "routeFiles": relativize_paths(root, route_files),
        "additionalFiles": relativize_paths(root, additional_files),
        "outputFiles": output_files,
        "time": {
            "begin": node_value(first_child(time_node, "begin")) or "0",
            "end": node_value(first_child(time_node, "end")) or "",
            "stepLength": node_value(first_child(time_node, "step-length")) or "1",
        },
        "roadnetStats": roadnet_stats,
        "projection": projection,
        "routeStats": route_stats,
        "additionalStats": additional_stats,
        "busLines": route_stats.get("busLines", []),
        "busStops": additional_stats.get("busStops", []),
        "detectors": additional_stats.get("detectors", []),
        "signals": signals,
    }
    return scenario


def scenario_from_net(root: Path, net_path: Path) -> Dict[str, Any]:
    return {
        "id": safe_id(net_path.stem),
        "name": scenario_name(net_path),
        "sumocfg": "",
        "netFile": rel(root, net_path),
        "routeFiles": [],
        "additionalFiles": [],
        "outputFiles": [],
        "time": {"begin": "0", "end": "", "stepLength": "1"},
        "roadnetStats": parse_net_stats(net_path),
        "projection": parse_net_projection(net_path),
        "routeStats": {},
        "additionalStats": {},
        "busLines": [],
        "busStops": [],
        "detectors": [],
        "signals": parse_signals(net_path),
    }


def parse_net_stats(path: Path) -> Dict[str, Any]:
    root = parse_xml(path)
    edges = list(iter_tag(root, "edge"))
    lanes = list(iter_tag(root, "lane"))
    junctions = list(iter_tag(root, "junction"))
    connections = list(iter_tag(root, "connection"))
    tls = list(iter_tag(root, "tlLogic"))
    phases = list(iter_tag(root, "phase"))
    external_edges = [edge for edge in edges if not (edge.get("id") or "").startswith(":")]
    return {
        "edgeCount": len(edges),
        "externalEdgeCount": len(external_edges),
        "laneCount": len(lanes),
        "junctionCount": len(junctions),
        "connectionCount": len(connections),
        "trafficLightCount": len(tls),
        "phaseCount": len(phases),
    }


def parse_net_projection(path: Path) -> Dict[str, Any]:
    root = parse_xml(path)
    location = parse_sumo_location(root)
    proj = str(location.get("projParameter") or "").strip()
    return {
        "projParameter": proj,
        "netOffset": location.get("netOffset") or [0, 0],
        "convBoundary": location.get("convBoundary") or [],
        "origBoundary": location.get("origBoundary") or [],
        "requiresSourceCrs": not bool(proj and proj != "!"),
    }


def parse_signals(path: Path) -> List[Dict[str, Any]]:
    root = parse_xml(path)
    signals = []
    for index, tls in enumerate(iter_tag(root, "tlLogic")):
        phases = list(iter_tag(tls, "phase"))
        signals.append(
            {
                "id": tls.get("id") or "tls-%s" % (index + 1),
                "type": tls.get("type") or "",
                "programId": tls.get("programID") or "",
                "phaseCount": len(phases),
            }
        )
    return signals[:120]


def parse_route_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    root = parse_xml(path)
    vehicles = list(iter_tag(root, "vehicle"))
    routes = list(iter_tag(root, "route"))
    vtypes = list(iter_tag(root, "vType"))
    bus_lines = sorted({vehicle.get("line") for vehicle in vehicles if vehicle.get("line")})
    return {
        "vehicleCount": len(vehicles),
        "routeCount": len(routes),
        "vehicleTypeCount": len(vtypes),
        "busLines": bus_lines,
        "vehicles": [
            {
                "id": vehicle.get("id") or "",
                "type": vehicle.get("type") or "",
                "route": vehicle.get("route") or "",
                "depart": vehicle.get("depart") or "",
                "line": vehicle.get("line") or "",
            }
            for vehicle in vehicles[:80]
        ],
    }


def parse_additional_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    root = parse_xml(path)
    bus_stops = [
        {
            "id": stop.get("id") or "",
            "name": stop.get("name") or stop.get("id") or "",
            "lane": stop.get("lane") or "",
            "startPos": stop.get("startPos") or "",
            "endPos": stop.get("endPos") or "",
            "lines": stop.get("lines") or "",
        }
        for stop in iter_tag(root, "busStop")
    ]
    detectors = [
        {
            "id": detector.get("id") or "",
            "type": strip_ns(detector.tag),
            "lane": detector.get("lane") or "",
            "pos": detector.get("pos") or "",
            "file": detector.get("file") or "",
        }
        for detector in list(iter_tag(root, "inductionLoop")) + list(iter_tag(root, "laneAreaDetector"))
    ]
    return {
        "busStopCount": len(bus_stops),
        "detectorCount": len(detectors),
        "busStops": bus_stops[:120],
        "detectors": detectors[:120],
    }


def build_roadnet_asset(
    net_path: Path,
    key: str,
    name: str,
    sumocfg_path: Optional[Path] = None,
) -> Dict[str, Any]:
    root = parse_xml(net_path)
    raw_lines: List[Dict[str, Any]] = []
    raw_areas: List[Dict[str, Any]] = []
    raw_triggers: List[Dict[str, Any]] = []
    raw_lane_meta: Dict[str, Dict[str, Any]] = {}
    longest_path: List[Point] = []

    for edge in iter_tag(root, "edge"):
        edge_id = edge.get("id") or ""
        function = (edge.get("function") or "").lower()
        if function in {"crossing", "walkingarea"}:
            continue
        for lane_index, lane in enumerate(iter_tag(edge, "lane")):
            lane_id = lane.get("id") or "%s_%s" % (edge_id, lane_index)
            points = parse_shape(lane.get("shape"))
            if len(points) < 2:
                continue
            width = to_float(lane.get("width"), DEFAULT_LANE_WIDTH)
            geom_length = path_length(points)
            sumo_length = to_float(lane.get("length"), geom_length) or geom_length
            raw_lane_meta[lane_id] = {
                "id": lane_id,
                "edgeId": edge_id,
                "points": points,
                "geomLength": geom_length,
                "sumoLength": sumo_length,
            }
            raw_lines.append({"id": "%s-center" % lane_id, "lane_id": lane_id, "kind": "center_line", "points": points})
            area = lane_area(points, width)
            if area:
                raw_areas.append({"id": "%s-area" % lane_id, "lane_id": lane_id, "kind": "lane_area", "name": lane_id, "rings": [area]})
            if not edge_id.startswith(":") and path_length(points) > path_length(longest_path):
                longest_path = points

    for index, junction in enumerate(iter_tag(root, "junction")):
        junction_id = junction.get("id") or "junction-%s" % (index + 1)
        if junction_id.startswith(":") or (junction.get("type") or "").lower() == "internal":
            continue
        shape = close_ring(parse_shape(junction.get("shape")))
        center = (to_float(junction.get("x")), to_float(junction.get("y")))
        if len(shape) >= 4:
            center_point = polygon_center(shape)
            raw_areas.append({"id": "%s-area" % junction_id, "lane_id": None, "kind": "junction_area", "name": junction_id, "rings": [shape]})
            raw_triggers.append({"id": junction_id, "name": junction_id, "source": net_path.name, "center": center_point, "rings": [shape]})
        elif center[0] is not None and center[1] is not None:
            x = float(center[0])
            y = float(center[1])
            box = close_ring([(x - 3, y - 3), (x + 3, y - 3), (x + 3, y + 3), (x - 3, y + 3)])
            raw_triggers.append({"id": junction_id, "name": junction_id, "source": net_path.name, "center": (x, y), "rings": [box]})

    virtual_stations = build_virtual_station_focuses(net_path, sumocfg_path, raw_lane_meta)
    for station in virtual_stations:
        raw_triggers.append(station_trigger_area(station, net_path.name))

    station_bounds = station_focus_bounds(virtual_stations)
    if station_bounds:
        clipped_lines = [
            line for line in raw_lines if points_intersect_bounds(line.get("points") or [], station_bounds, padding=90.0)
        ]
        clipped_areas = [
            area for area in raw_areas if rings_intersect_bounds(area.get("rings") or [], station_bounds, padding=90.0)
        ]
        clipped_triggers = [
            trigger
            for trigger in raw_triggers
            if points_intersect_bounds([trigger.get("center")], station_bounds, padding=90.0)
            or rings_intersect_bounds(trigger.get("rings") or [], station_bounds, padding=90.0)
        ]
        if clipped_lines or clipped_areas or clipped_triggers:
            raw_lines = clipped_lines
            raw_areas = clipped_areas
            raw_triggers = clipped_triggers
            bounds = station_bounds
        else:
            bounds = expand_bounds(points_bounds(all_points(raw_lines, raw_areas, raw_triggers)))
    else:
        bounds = expand_bounds(points_bounds(all_points(raw_lines, raw_areas, raw_triggers)))

    lane_lines = [
        {**line, "points": [project(point, bounds) for point in line["points"]]}
        for line in raw_lines
    ]
    lane_areas = [
        {**area, "rings": [[project(point, bounds) for point in ring] for ring in area["rings"]]}
        for area in raw_areas
    ]
    trigger_areas = [
        {
            **area,
            "center": project(area["center"], bounds),
            "rings": [[project(point, bounds) for point in ring] for ring in area["rings"]],
        }
        for area in raw_triggers
    ]
    primary_path = [project(point, bounds) for point in longest_path] if longest_path else longest_lane_path(lane_lines)
    station_focus_points = [
        {
            "id": station["id"],
            "name": station["name"],
            "pin": index + 1,
            "x": project(station["point"], bounds)[0],
            "y": project(station["point"], bounds)[1],
        }
        for index, station in enumerate(virtual_stations[:8])
    ]
    focus_points = station_focus_points or build_focus_points(trigger_areas, primary_path)
    projected_stations = [
        {
            "id": station["id"],
            "sourceId": station.get("sourceId") or station["id"],
            "name": station["name"],
            "label": station.get("label") or station["name"],
            "laneId": station.get("laneId") or "",
            "x": project(station["point"], bounds)[0],
            "y": project(station["point"], bounds)[1],
            "worldPosition": {
                "x": round(station["point"][0], 3),
                "y": round(station["point"][1], 3),
            },
        }
        for station in virtual_stations
    ]
    return {
        "key": key,
        "name": name,
        "sourceKind": "sumo-converted-geojson",
        "sourceFormat": "sumo",
        "focusMode": "virtual-station-neighborhood" if virtual_stations else "full-map",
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
            "virtual_station_count": len(virtual_stations),
        },
        "laneLines": lane_lines,
        "laneAreas": lane_areas,
        "triggerAreas": trigger_areas,
        "focusPoints": focus_points,
        "virtualStations": projected_stations,
        "primaryPath": primary_path,
    }


def build_virtual_station_focuses(
    net_path: Path,
    sumocfg_path: Optional[Path],
    lane_by_id: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    stations: List[Dict[str, Any]] = []
    primary_candidates: List[Tuple[Dict[str, Any], Path]] = []
    fallback_candidates: List[Tuple[Dict[str, Any], Path]] = []
    seen: set[str] = set()
    for additional_path in sumo_additional_paths(net_path, sumocfg_path):
        for stop in parse_additional_file(additional_path).get("busStops", []):
            if not is_virtual_station_stop(stop):
                continue
            if str(stop.get("id") or "") in SUMO_VIRTUAL_STATION_IDS:
                primary_candidates.append((stop, additional_path))
            else:
                fallback_candidates.append((stop, additional_path))

    for stop, additional_path in primary_candidates or fallback_candidates:
        station_id = str(stop.get("id") or stop.get("name") or "").strip()
        if not station_id or station_id in seen:
            continue
        lane = lane_by_id.get(str(stop.get("lane") or ""))
        if not lane:
            continue
        point = point_on_lane_position(
            lane.get("points") or [],
            station_lane_position(stop, lane),
            float(lane.get("sumoLength") or lane.get("geomLength") or 1.0),
        )
        if not point:
            continue
        seen.add(station_id)
        label = SUMO_VIRTUAL_STATION_IDS.get(station_id) or str(stop.get("name") or station_id)
        stations.append(
            {
                "id": station_id,
                "sourceId": station_id,
                "name": label,
                "label": label,
                "laneId": lane.get("id") or stop.get("lane") or "",
                "point": point,
                "source": str(additional_path),
            }
        )
    return stations


def is_virtual_station_stop(stop: Dict[str, Any]) -> bool:
    stop_id = str(stop.get("id") or "")
    text = "%s %s" % (stop_id, stop.get("name") or "")
    lower = text.lower()
    return stop_id in SUMO_VIRTUAL_STATION_IDS or "virtual" in lower or "虚拟" in text


def sumo_additional_paths(net_path: Path, sumocfg_path: Optional[Path]) -> List[Path]:
    paths: List[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        if not path.is_file():
            return
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key in seen:
            return
        seen.add(key)
        paths.append(path)

    if sumocfg_path and sumocfg_path.is_file():
        try:
            xml = parse_xml(sumocfg_path)
            input_node = first_child(xml, "input")
            for path in resolve_value_paths(sumocfg_path.parent, sumocfg_path.parent, node_value(first_child(input_node, "additional-files"))):
                add(path)
        except ValueError:
            pass

    for pattern in ("*.add.xml", "*additional*.xml", "*bus*.xml"):
        for path in sorted(net_path.parent.rglob(pattern)):
            add(path)
    return paths


def station_lane_position(stop: Dict[str, Any], lane: Dict[str, Any]) -> float:
    lane_length = float(lane.get("sumoLength") or lane.get("geomLength") or 0.0)
    positions = [
        value
        for value in [to_float(stop.get("startPos")), to_float(stop.get("endPos"))]
        if value is not None
    ]
    if not positions:
        return lane_length * 0.5
    position = sum(positions) / len(positions)
    if position < 0 and lane_length:
        position = lane_length + position
    return max(0.0, min(lane_length or position, position))


def point_on_lane_position(points: List[Point], lane_position: float, sumo_length: float) -> Optional[Point]:
    if len(points) < 2:
        return None
    geom_length = path_length(points) or 1.0
    target = max(0.0, min(geom_length, lane_position / max(sumo_length, 1e-9) * geom_length))
    walked = 0.0
    for start, end in zip(points, points[1:]):
        segment = path_length([start, end])
        if segment <= 0:
            continue
        if walked + segment >= target:
            ratio = (target - walked) / segment
            return (start[0] + (end[0] - start[0]) * ratio, start[1] + (end[1] - start[1]) * ratio)
        walked += segment
    return points[-1]


def station_trigger_area(station: Dict[str, Any], source: str) -> Dict[str, Any]:
    x, y = station["point"]
    size = 9.0
    ring = close_ring([(x - size, y - size), (x + size, y - size), (x + size, y + size), (x - size, y + size)])
    return {
        "id": "virtual-station-%s" % station["id"],
        "name": station["name"],
        "source": source,
        "center": station["point"],
        "rings": [ring],
    }


def station_focus_bounds(stations: List[Dict[str, Any]]) -> Optional[Dict[str, float]]:
    points = [station.get("point") for station in stations if station.get("point")]
    if not points:
        return None
    bounds = points_bounds(points)
    width = bounds["maxX"] - bounds["minX"]
    height = bounds["maxY"] - bounds["minY"]
    if width < SUMO_STATION_FOCUS_MIN_SIZE:
        extra = (SUMO_STATION_FOCUS_MIN_SIZE - width) / 2
        bounds["minX"] -= extra
        bounds["maxX"] += extra
    if height < SUMO_STATION_FOCUS_MIN_SIZE:
        extra = (SUMO_STATION_FOCUS_MIN_SIZE - height) / 2
        bounds["minY"] -= extra
        bounds["maxY"] += extra
    bounds["minX"] -= SUMO_STATION_FOCUS_PADDING
    bounds["maxX"] += SUMO_STATION_FOCUS_PADDING
    bounds["minY"] -= SUMO_STATION_FOCUS_PADDING
    bounds["maxY"] += SUMO_STATION_FOCUS_PADDING
    return bounds


def points_intersect_bounds(points: List[Any], bounds: Dict[str, float], padding: float = 0.0) -> bool:
    cleaned = [point for point in points if isinstance(point, (list, tuple)) and len(point) >= 2]
    if not cleaned:
        return False
    point_bounds = points_bounds([(float(point[0]), float(point[1])) for point in cleaned])
    return not (
        point_bounds["maxX"] < bounds["minX"] - padding
        or point_bounds["minX"] > bounds["maxX"] + padding
        or point_bounds["maxY"] < bounds["minY"] - padding
        or point_bounds["minY"] > bounds["maxY"] + padding
    )


def rings_intersect_bounds(rings: List[List[Point]], bounds: Dict[str, float], padding: float = 0.0) -> bool:
    for ring in rings:
        if points_intersect_bounds(ring, bounds, padding):
            return True
    return False


def build_sumo_devices(root: Path, scenario: Dict[str, Any]) -> List[Dict[str, Any]]:
    sumocfg = str(root / scenario["sumocfg"]) if scenario.get("sumocfg") else str(root / scenario["netFile"])
    return [
        {
            "id": "sumo-traci",
            "type": "TraCI 接口",
            "name": "TraCI 场景接口",
            "vendor": "Eclipse",
            "proto": "TraCI",
            "endpoint": sumocfg,
            "dataConfig": "场景接入契约",
            "status": "接口已定义",
            "capabilities": ["data_replay", "vehicle_probe", "signal_control"],
            "role": "感知与控制接入接口",
        }
    ]


def build_sumo_data_sources(root: Path, manifest: Dict[str, Any], scenario: Dict[str, Any], results: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {
            "id": "sumo-package",
            "name": "场景文件",
            "sourceType": "offline",
            "endpoint": str(root),
            "status": "ready",
            "config": {
                "scenarioId": scenario["id"],
                "sumocfg": scenario.get("sumocfg", ""),
                "netFile": scenario["netFile"],
                "routeFiles": scenario.get("routeFiles", []),
                "additionalFiles": scenario.get("additionalFiles", []),
            },
        },
        {
            "id": "sumo-results",
            "name": "场景结果数据",
            "sourceType": "offline",
            "endpoint": str(root),
            "status": "ready" if results["tables"] else "pending",
            "config": {
                "hidden": True,
                "tableCount": len(results["tables"]),
                "files": [table["path"] for table in results["tables"]],
                "manifestResultCount": len(manifest.get("resultTables") or []),
            },
        },
    ]


def build_sumo_spatial_bindings(root: Path, scenario: Dict[str, Any], asset: Dict[str, Any]) -> List[Dict[str, Any]]:
    bindings: List[Dict[str, Any]] = []
    for stop in scenario.get("busStops", [])[:80]:
        bindings.append(
            {
                "id": safe_id("bus-stop-%s" % stop.get("id", "")),
                "targetType": "busStop",
                "targetId": stop.get("id", ""),
                "roadnetElementType": "lane",
                "roadnetElementId": stop.get("lane", ""),
                "label": stop.get("name") or stop.get("id", ""),
                "position": {"lane": stop.get("lane"), "startPos": stop.get("startPos"), "endPos": stop.get("endPos")},
                "coverageArea": {},
                "transform": {"source": "sumo-additional"},
            }
        )
    for detector in scenario.get("detectors", [])[:80]:
        bindings.append(
            {
                "id": safe_id("detector-%s" % detector.get("id", "")),
                "targetType": "detector",
                "targetId": detector.get("id", ""),
                "roadnetElementType": "lane",
                "roadnetElementId": detector.get("lane", ""),
                "label": detector.get("id", ""),
                "position": {"lane": detector.get("lane"), "pos": detector.get("pos")},
                "coverageArea": {},
                "transform": {"source": "sumo-additional"},
            }
        )
    for signal in scenario.get("signals", [])[:80]:
        bindings.append(
            {
                "id": safe_id("signal-%s" % signal.get("id", "")),
                "targetType": "signal",
                "targetId": signal.get("id", ""),
                "roadnetElementType": "junction",
                "roadnetElementId": signal.get("id", ""),
                "label": "信号机 %s" % signal.get("id", ""),
                "position": {},
                "coverageArea": {},
                "transform": {"source": "sumo-net"},
            }
        )
    return bindings


def build_traci_contract(root: Path, scenario: Dict[str, Any]) -> Dict[str, Any]:
    sumocfg = str(root / scenario["sumocfg"]) if scenario.get("sumocfg") else ""
    return {
        "status": "not_connected",
        "sumocfgPath": sumocfg,
        "commandSpec": {
            "program": "sumo",
            "args": ["-c", sumocfg] if sumocfg else [],
            "cwd": str(root),
        },
        "supportedOperations": [
            "simulationStep",
            "vehicle.getIDList",
            "vehicle.getSpeed",
            "vehicle.getLaneID",
            "vehicle.slowDown",
            "vehicle.setStopParameter",
            "trafficlight.getPhase",
            "trafficlight.setPhase",
            "trafficlight.setPhaseDuration",
        ],
        "notes": "本轮只暴露 TraCI 契约，实际运行由后续 Sensor/Controller runner 接入。",
    }


def discover_result_tables(root: Path) -> List[Dict[str, Any]]:
    tables = []
    for path in sorted(root.rglob("*.csv")):
        if any(part.lower() in {"node_modules", "__pycache__"} for part in path.parts):
            continue
        tables.append(inspect_csv_table(root, path))
    for path in sorted(root.rglob("*.md")):
        if path.name.lower().startswith("readme"):
            continue
        tables.append({"name": path.stem, "path": rel(root, path), "type": "markdown", "rows": None, "columns": []})
    return tables[:120]


def read_result_tables(root: Path, manifest: Dict[str, Any]) -> Dict[str, Any]:
    tables = []
    for table in manifest.get("resultTables") or discover_result_tables(root):
        path = root / table["path"]
        if table.get("type") == "csv" and path.exists():
            tables.append(read_csv_preview(root, path))
        elif path.exists():
            tables.append({**table, "preview": read_text_preview(path)})
    summary = summarize_result_tables(tables)
    return {"tables": tables, "summary": summary}


def inspect_csv_table(root: Path, path: Path) -> Dict[str, Any]:
    header: List[str] = []
    row_count = 0
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, [])
            for row_count, _row in enumerate(reader, start=1):
                if row_count > 100000:
                    break
    except Exception:
        header = []
    return {"name": path.stem, "path": rel(root, path), "type": "csv", "rows": row_count, "columns": header[:40]}


def read_csv_preview(root: Path, path: Path) -> Dict[str, Any]:
    table = inspect_csv_table(root, path)
    preview = []
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            for index, row in enumerate(reader):
                if index >= 8:
                    break
                preview.append({key: row.get(key, "") for key in (reader.fieldnames or [])[:12]})
    except Exception:
        preview = []
    return {**table, "preview": preview}


def summarize_result_tables(tables: List[Dict[str, Any]]) -> Dict[str, Any]:
    names = {table["name"]: table for table in tables}
    summary: Dict[str, Any] = {"tableCount": len(tables)}
    efficiency = names.get("efficiency_detail") or names.get("03_v2_efficiency_formula_detail")
    if efficiency:
        for row in efficiency.get("preview") or []:
            metric = row.get("metric")
            if metric:
                summary[metric] = row.get("value")
    pair = names.get("pair_comparison") or names.get("03_v2_baseline_vs_control_pair_comparison")
    if pair:
        summary["pairRows"] = pair.get("rows")
    action = names.get("action_log") or names.get("03_v2_action_log")
    if action:
        summary["actionRows"] = action.get("rows")
    signal = names.get("signal_priority_log") or names.get("03_v2_signal_priority_log")
    if signal:
        summary["signalPriorityRows"] = signal.get("rows")
    return summary


def build_manifest_warnings(scenarios: List[Dict[str, Any]], result_tables: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    warnings = []
    if not result_tables:
        warnings.append({"key": "results", "message": "未发现场景结果数据。"})
    if not any(item.get("sumocfg") for item in scenarios):
        warnings.append({"key": "sumocfg", "message": "未发现 .sumocfg，仅按路网文件接入。"})
    return warnings


def scenario_score(scenario: Dict[str, Any]) -> int:
    text = json_dumps(scenario).lower()
    score = 0
    for keyword in ["control", "优化", "03_v2", "integrated"]:
        if keyword.lower() in text:
            score += 10
    for keyword in ["baseline", "no_control", "无控制"]:
        if keyword.lower() in text:
            score += 2
    return score


def merge_stats(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    vehicles: List[Dict[str, Any]] = []
    bus_lines = set()
    for item in items:
        for key, value in item.items():
            if isinstance(value, int):
                result[key] = result.get(key, 0) + value
        vehicles.extend(item.get("vehicles", []))
        bus_lines.update(item.get("busLines", []))
    result["vehicles"] = vehicles[:120]
    result["busLines"] = sorted(bus_lines)
    return result


def merge_additional_stats(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {"busStopCount": 0, "detectorCount": 0, "busStops": [], "detectors": []}
    for item in items:
        result["busStopCount"] += int(item.get("busStopCount") or 0)
        result["detectorCount"] += int(item.get("detectorCount") or 0)
        result["busStops"].extend(item.get("busStops") or [])
        result["detectors"].extend(item.get("detectors") or [])
    result["busStops"] = result["busStops"][:120]
    result["detectors"] = result["detectors"][:120]
    return result


def parse_xml(path: Path) -> ET.Element:
    try:
        return ET.parse(str(path)).getroot()
    except Exception as exc:
        raise ValueError("XML 解析失败：%s" % path.name) from exc


def iter_tag(root: Optional[ET.Element], name: str) -> Iterable[ET.Element]:
    if root is None:
        return []
    return (item for item in root.iter() if strip_ns(item.tag) == name)


def first_child(root: Optional[ET.Element], name: str) -> Optional[ET.Element]:
    if root is None:
        return None
    return next((item for item in list(root) if strip_ns(item.tag) == name), None)


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1]


def node_value(node: Optional[ET.Element]) -> str:
    return (node.get("value") if node is not None else "") or ""


def resolve_value_paths(root: Path, base: Path, value: str) -> List[Path]:
    paths = []
    for item in str(value or "").split(","):
        text = item.strip()
        if not text:
            continue
        path = (base / text).resolve()
        if path.exists():
            paths.append(path)
        else:
            fallback = (root / text).resolve()
            if fallback.exists():
                paths.append(fallback)
    return paths


def relativize_paths(root: Path, paths: List[Path]) -> List[str]:
    return [rel(root, path) for path in paths]


def rel(root: Path, path: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve())).replace("\\", "/")
    except Exception:
        return str(path)


def is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except Exception:
        return False


def normalize_package_name(name: str) -> str:
    text = str(name or "").replace("_", " ").replace("-", " ").strip()
    return text or "场景文件"


def scenario_name(path: Path) -> str:
    parent = path.parent.parent.name if path.parent.name.lower() in {"sumocfg", "network"} else path.parent.name
    return normalize_package_name(parent or path.stem)


def parse_shape(value: Optional[str]) -> List[Point]:
    points = []
    for item in str(value or "").strip().split():
        if "," not in item:
            continue
        left, right = item.split(",", 1)
        x = to_float(left)
        y = to_float(right)
        if x is not None and y is not None:
            points.append((float(x), float(y)))
    return points


def to_float(value: Any, fallback: Optional[float] = None) -> Optional[float]:
    try:
        return float(value)
    except Exception:
        return fallback


def lane_area(points: List[Point], width: float) -> List[Point]:
    if len(points) < 2:
        return []
    half = max(width or DEFAULT_LANE_WIDTH, 0.6) / 2
    left = offset_polyline(points, half)
    right = offset_polyline(points, -half)
    if len(left) < 2 or len(right) < 2:
        return []
    return close_ring(left + list(reversed(right)))


def offset_polyline(points: List[Point], offset: float) -> List[Point]:
    result = []
    for index, point in enumerate(points):
        normal = segment_normal(points[index - 1] if index else None, points[index + 1] if index + 1 < len(points) else None, point)
        result.append((point[0] + normal[0] * offset, point[1] + normal[1] * offset))
    return result


def segment_normal(prev: Optional[Point], nxt: Optional[Point], point: Point) -> Point:
    if prev and nxt:
        dx = nxt[0] - prev[0]
        dy = nxt[1] - prev[1]
    elif nxt:
        dx = nxt[0] - point[0]
        dy = nxt[1] - point[1]
    elif prev:
        dx = point[0] - prev[0]
        dy = point[1] - prev[1]
    else:
        return (0, 0)
    length = (dx * dx + dy * dy) ** 0.5 or 1
    return (-dy / length, dx / length)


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


def path_length(points: List[Point]) -> float:
    return sum(((points[index][0] - points[index - 1][0]) ** 2 + (points[index][1] - points[index - 1][1]) ** 2) ** 0.5 for index in range(1, len(points)))


def all_points(lines: List[Dict[str, Any]], areas: List[Dict[str, Any]], triggers: List[Dict[str, Any]]) -> List[Point]:
    points: List[Point] = []
    for line in lines:
        points.extend(line["points"])
    for area in areas:
        for ring in area["rings"]:
            points.extend(ring)
    for trigger in triggers:
        points.append(trigger["center"])
        for ring in trigger["rings"]:
            points.extend(ring)
    return points


def points_bounds(points: List[Point]) -> Dict[str, float]:
    if not points:
        return {"minX": 0, "maxX": 1, "minY": 0, "maxY": 1}
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return {"minX": min(xs), "maxX": max(xs), "minY": min(ys), "maxY": max(ys)}


def expand_bounds(bounds: Dict[str, float]) -> Dict[str, float]:
    span_x = max(bounds["maxX"] - bounds["minX"], 1e-9)
    span_y = max(bounds["maxY"] - bounds["minY"], 1e-9)
    return {
        "minX": bounds["minX"] - span_x * 0.08,
        "maxX": bounds["maxX"] + span_x * 0.08,
        "minY": bounds["minY"] - span_y * 0.08,
        "maxY": bounds["maxY"] + span_y * 0.08,
    }


def project(point: Point, bounds: Dict[str, float]) -> List[float]:
    span_x = max(bounds["maxX"] - bounds["minX"], 1e-9)
    span_y = max(bounds["maxY"] - bounds["minY"], 1e-9)
    scale = min((STAGE_WIDTH - 2 * STAGE_PADDING) / span_x, (STAGE_HEIGHT - 2 * STAGE_PADDING) / span_y)
    offset_x = (STAGE_WIDTH - span_x * scale) / 2
    offset_y = (STAGE_HEIGHT - span_y * scale) / 2
    return [round(offset_x + (point[0] - bounds["minX"]) * scale, 3), round(offset_y + (bounds["maxY"] - point[1]) * scale, 3)]


def longest_lane_path(lane_lines: List[Dict[str, Any]]) -> List[List[float]]:
    best: List[List[float]] = []
    best_length = -1.0
    for line in lane_lines:
        points = line.get("points") or []
        length = path_length([(float(point[0]), float(point[1])) for point in points])
        if length > best_length:
            best = points
            best_length = length
    return best


def build_focus_points(trigger_areas: List[Dict[str, Any]], primary_path: List[List[float]]) -> List[Dict[str, Any]]:
    if trigger_areas:
        scored = sorted(trigger_areas, key=lambda item: area_score(item.get("rings") or []), reverse=True)[:8]
        return [
            {"id": item["id"], "name": item["name"], "pin": index + 1, "x": item["center"][0], "y": item["center"][1]}
            for index, item in enumerate(scored)
        ]
    if len(primary_path) >= 2:
        return [
            {"id": "focus-%s" % (index + 1), "name": "路段 %s" % (index + 1), "pin": index + 1, "x": point[0], "y": point[1]}
            for index, point in enumerate(sample_path(primary_path, [0.18, 0.38, 0.62, 0.82]))
        ]
    return []


def area_score(rings: List[List[List[float]]]) -> float:
    ring = rings[0] if rings else []
    if len(ring) < 3:
        return 0
    total = 0.0
    for index in range(1, len(ring)):
        total += ring[index - 1][0] * ring[index][1] - ring[index][0] * ring[index - 1][1]
    return abs(total) / 2


def sample_path(path: List[List[float]], ratios: List[float]) -> List[List[float]]:
    if len(path) < 2:
        return path
    lengths = [
        ((path[index][0] - path[index - 1][0]) ** 2 + (path[index][1] - path[index - 1][1]) ** 2) ** 0.5
        for index in range(1, len(path))
    ]
    total = sum(lengths) or 1
    samples = []
    for ratio in ratios:
        cursor = total * ratio
        for index, length in enumerate(lengths):
            if cursor <= length:
                start = path[index]
                end = path[index + 1]
                local = 0 if length == 0 else cursor / length
                samples.append([start[0] + (end[0] - start[0]) * local, start[1] + (end[1] - start[1]) * local])
                break
            cursor -= length
    return samples


def read_text_preview(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")[:1200]
    except Exception:
        return ""
