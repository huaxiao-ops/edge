from __future__ import annotations

from typing import Any, Dict, List, Optional

from .scene_map import build_scene_map_config
from .sumo_adapter import SumoPackageService


CONNECTED_DEVICE_STATUSES = {"已连接", "已加载", "回放中", "在线", "接口已定义"}
SENSOR_CAPABILITIES = {"camera_stream", "radar_fusion", "drone_stream", "rsu_v2x", "edge_compute", "vehicle_probe", "data_replay"}
CAPABILITY_LABELS = {
    "camera_stream": "视频",
    "radar_fusion": "雷达",
    "drone_stream": "无人机",
    "rsu_v2x": "V2X",
    "signal_control": "信号",
    "edge_compute": "边缘",
    "vehicle_probe": "车端",
    "data_replay": "数据",
}
ROADNET_FILE_ACCEPT = {
    "geojson": ".json,.geojson,application/json",
    "opennet": ".json,application/json",
    "sumo": ".net.xml,.xml,application/xml,text/xml",
}
SUMO_IMPORT_MODE_OPTIONS = [
    {"value": "package-path", "label": "服务器路径"},
    {"value": "package-zip", "label": "上传 ZIP"},
    {"value": "net-file", "label": "上传 .net.xml"},
]


class AdapterService:
    """Adapter treats Scene as the aggregate root for roadnet, data, devices and bindings."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.sumo = SumoPackageService(store)

    def scene_context(self, scene_id: int) -> Dict[str, Any]:
        scene = self.store.get_scene(scene_id)
        if not scene:
            raise ValueError("场景不存在。")
        scene = self.store.ensure_sumo_scene_roadnet(scene)

        roadnet_asset = self.store.get_roadnet_asset(str(scene.get("roadnetId") or ""))
        map_roadnet_asset = self._scene_map_roadnet_asset(scene_id, roadnet_asset)
        spatial_bindings = self.store.list_spatial_bindings(scene_id)
        semantic_objects = scene.get("semanticObjects") or {}
        readiness = self.readiness(scene, roadnet_asset, spatial_bindings, semantic_objects)
        devices = scene.get("devices") or []
        data_sources = scene.get("dataSources") or []

        return {
            "scene": scene,
            "roadnetAsset": roadnet_asset,
            "devices": devices,
            "dataSources": data_sources,
            "spatialBindings": spatial_bindings,
            "semanticObjects": semantic_objects,
            "readiness": readiness,
            "mapConfig": build_scene_map_config(
                scene,
                map_roadnet_asset,
                devices,
                data_sources,
                spatial_bindings,
                semantic_objects,
            ),
        }

    def _scene_map_roadnet_asset(
        self,
        scene_id: int,
        roadnet_asset: Optional[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        if not isinstance(roadnet_asset, dict):
            return roadnet_asset
        map_config_getter = getattr(self.store, "get_sumo_runtime_map_config", None)
        if not callable(map_config_getter):
            return roadnet_asset
        try:
            runtime_map = map_config_getter(scene_id)
        except Exception:
            return roadnet_asset
        web_map = runtime_map.get("webMap") if isinstance(runtime_map, dict) else None
        if not isinstance(web_map, dict) or not web_map.get("lanesUrl"):
            return roadnet_asset
        return {
            **roadnet_asset,
            "webMap": web_map,
            "runtimeJunctions": list(runtime_map.get("junctions") or []),
            "runtimeStations": list(runtime_map.get("stations") or []),
        }

    def build_scene_draft(self, config: Dict[str, Any]) -> Dict[str, Any]:
        roadnet_options = config.get("sceneRoadnetOptions") or []
        builtin = next((item for item in roadnet_options if isinstance(item, dict)), {})
        draft = {
            "name": "",
            "roadnetSourceType": "builtin",
            "builtinRoadnetId": str(builtin.get("key") or ""),
            "roadnetFormat": str(builtin.get("format") or "geojson"),
            "dataMode": str(((config.get("sceneDataModeOptions") or [{}])[0] or {}).get("label") or "离线数据"),
            "roadnetFileName": "",
            "sumoImportMode": "package-path",
            "sumoPackagePath": "",
            "sumoPackageFileName": "",
            "coordinateMode": "auto",
            "sourceCrs": "",
            "environmentType": "simulation",
            "dataSourceName": "",
            "dataSourceEndpoint": "",
            "dataSourceType": "online",
            "perceptionSumoEnabled": True,
            "perceptionModuleRoot": "感知预测模块",
            "perceptionSumocfgPath": "感知预测模块/示例与验证/一键运行场景/03_8_5_12统一基础场景/v3_base_8_5_to_12.sumocfg",
            "perceptionModelConfigPath": "感知预测模块/配置与接口/02_model_config.yaml",
            "perceptionDispatchPlanPath": "感知预测模块/配置与接口/current_sumo_dispatch_plan.json",
            "perceptionObuDevicesPath": "感知预测模块/配置与接口/current_sumo_obu_devices.json",
            "perceptionOutputDir": "感知预测模块/示例与验证/总启动运行结果",
            "perceptionUseGui": False,
            "roadnetAccept": dict(ROADNET_FILE_ACCEPT),
            "sumoImportModeOptions": [dict(item) for item in SUMO_IMPORT_MODE_OPTIONS],
            "roadnetSourceOptions": [dict(item) for item in config.get("sceneRoadnetSourceOptions") or []],
            "roadnetFormatOptions": [dict(item) for item in config.get("sceneRoadnetFormatOptions") or []],
            "roadnetOptions": [dict(item) for item in roadnet_options if isinstance(item, dict)],
            "dataModeOptions": [dict(item) for item in config.get("sceneDataModeOptions") or []],
        }
        return {**draft, "validation": self.check_scene_draft(draft, config)}

    def check_scene_draft(self, draft: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
        source_type = str(draft.get("roadnetSourceType") or "builtin")
        roadnet_format = str(draft.get("roadnetFormat") or "geojson")
        sumo_mode = str(draft.get("sumoImportMode") or "package-path")
        builtin_id = str(draft.get("builtinRoadnetId") or "")
        roadnet_file_selected = bool(draft.get("roadnetFileSelected") or draft.get("roadnetFileName"))
        sumo_zip_selected = bool(draft.get("sumoPackageFileSelected") or draft.get("sumoPackageFileName"))
        sumo_package_path = str(draft.get("sumoPackagePath") or "").strip()
        issues: List[Dict[str, str]] = []

        if source_type == "builtin":
            builtin_ids = {
                str(item.get("key") or "")
                for item in config.get("sceneRoadnetOptions") or []
                if isinstance(item, dict)
            }
            if not builtin_id or builtin_id not in builtin_ids:
                issues.append({"key": "roadnet", "level": "error", "message": "请选择要接入的已有路网。"})
        else:
            if roadnet_format not in ROADNET_FILE_ACCEPT:
                issues.append({"key": "roadnetFormat", "level": "error", "message": "暂不支持该路网格式。"})
            elif roadnet_format == "sumo":
                if sumo_mode == "package-path" and not sumo_package_path:
                    issues.append({"key": "sumoPackagePath", "level": "error", "message": "请填写 SUMO 包服务器路径。"})
                elif sumo_mode == "package-zip" and not sumo_zip_selected:
                    issues.append({"key": "sumoPackageFile", "level": "error", "message": "请选择 SUMO zip 文件。"})
                elif sumo_mode == "net-file" and not roadnet_file_selected:
                    issues.append({"key": "roadnetFile", "level": "error", "message": "请选择 SUMO .net.xml 文件。"})
                elif sumo_mode not in {item["value"] for item in SUMO_IMPORT_MODE_OPTIONS}:
                    issues.append({"key": "sumoImportMode", "level": "error", "message": "暂不支持该 SUMO 接入方式。"})
            elif not roadnet_file_selected:
                issues.append({"key": "roadnetFile", "level": "error", "message": "请选择要导入的路网文件。"})

        environment_type = str(draft.get("environmentType") or "simulation").strip()
        if environment_type not in {"real", "simulation"}:
            environment_type = "simulation"
        coordinate_mode = str(draft.get("coordinateMode") or "auto").strip().lower()
        if coordinate_mode not in {"auto", "wgs84", "local"}:
            issues.append({"key": "coordinateMode", "level": "error", "message": "坐标模式只支持自动识别、WGS84 或局部坐标。"})
            coordinate_mode = "auto"
        source_crs = str(draft.get("sourceCrs") or "").strip()
        if coordinate_mode == "wgs84" and source_crs and source_crs.upper() not in {"EPSG:4326", "OGC:CRS84", "CRS84"}:
            issues.append({"key": "sourceCrs", "level": "error", "message": "第一版只接受已转换为 WGS84 的地理坐标。"})

        blocking = [item for item in issues if item.get("level") == "error"]
        return {
            "canSave": not blocking,
            "issue": blocking[0]["message"] if blocking else "",
            "issues": issues,
            "roadnetAccept": ROADNET_FILE_ACCEPT.get(roadnet_format, ""),
            "normalized": {
                "roadnetSourceType": source_type,
                "roadnetFormat": roadnet_format,
                "sumoImportMode": sumo_mode,
                "environmentType": environment_type,
                "coordinateMode": coordinate_mode,
                "sourceCrs": source_crs,
            },
        }

    def build_scene_draft_view(self, draft: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
        base = self.build_scene_draft(config)
        incoming = draft if isinstance(draft, dict) else {}
        merged = {**base, **incoming}
        validation = self.check_scene_draft(merged, config)
        normalized = validation.get("normalized") if isinstance(validation.get("normalized"), dict) else {}
        devices = [dict(item) for item in (merged.get("devices") or []) if isinstance(item, dict)]
        pending_device = merged.get("deviceDraft") if isinstance(merged.get("deviceDraft"), dict) else {}
        device_name = str(pending_device.get("name") or "").strip()
        environment_type = str(normalized.get("environmentType") or merged.get("environmentType") or "simulation")

        source_type = str(normalized.get("roadnetSourceType") or merged.get("roadnetSourceType") or "builtin")
        roadnet_format = str(normalized.get("roadnetFormat") or merged.get("roadnetFormat") or "geojson")
        builtin = next(
            (
                item
                for item in config.get("sceneRoadnetOptions") or []
                if isinstance(item, dict) and str(item.get("key") or "") == str(merged.get("builtinRoadnetId") or "")
            ),
            {},
        )
        if source_type == "builtin":
            roadnet_summary = str(builtin.get("label") or merged.get("builtinRoadnetId") or "未选择路网")
        elif roadnet_format == "sumo":
            mode = str(normalized.get("sumoImportMode") or merged.get("sumoImportMode") or "package-path")
            roadnet_summary = {
                "package-path": "SUMO 包目录 · %s" % (str(merged.get("sumoPackagePath") or "").strip() or "未填写路径"),
                "package-zip": "SUMO zip · %s" % (str(merged.get("sumoPackageFileName") or "").strip() or "未选择文件"),
                "net-file": "SUMO net.xml · %s" % (str(merged.get("roadnetFileName") or "").strip() or "未选择文件"),
            }.get(mode, "SUMO 场景文件")
        else:
            roadnet_summary = "%s · %s" % (roadnet_format.upper(), str(merged.get("roadnetFileName") or "").strip() or "未选择文件")

        device_summary = "已加入 %s 个设备" % len(devices) if devices else ("待加入：%s" % device_name if device_name else "未加入设备")
        environment_summary = "仿真环境" if environment_type == "simulation" else "真实环境"
        check_summary = str(validation.get("issue") or ("接入配置可保存" if validation.get("canSave") else "接入配置不可保存"))
        return {
            "draft": merged,
            "validation": validation,
            "summary": {
                "roadnet": roadnet_summary,
                "dataSource": "由设备配置绑定",
                "environment": environment_summary,
                "device": device_summary,
                "check": check_summary,
            },
            "counts": {
                "deviceCount": len(devices),
                "warningCount": len([item for item in validation.get("issues") or [] if item.get("level") == "warning"]),
                "errorCount": len([item for item in validation.get("issues") or [] if item.get("level") == "error"]),
            },
            "canSave": bool(validation.get("canSave")),
        }

    def build_scene_create_plan(self, draft: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
        validation = self.check_scene_draft(draft, config)
        if not validation.get("canSave"):
            raise ValueError(str(validation.get("issue") or "场景草稿不可保存。"))

        normalized = validation.get("normalized") if isinstance(validation.get("normalized"), dict) else {}
        source_type = str(normalized.get("roadnetSourceType") or "builtin")
        roadnet_format = str(normalized.get("roadnetFormat") or "geojson")
        sumo_mode = str(normalized.get("sumoImportMode") or "package-path")
        name = str(draft.get("name") or "").strip() or "未命名场景"
        scene_base = {
            "name": name,
            "dataMode": str(draft.get("dataMode") or ("离线场景数据" if roadnet_format == "sumo" else "在线感知")),
            "devices": list(draft.get("devices") or []),
            "dataSourceDraft": {},
            "semanticObjects": self._build_scene_semantic_objects(draft),
        }

        if source_type == "builtin":
            scene = {
                **scene_base,
                "roadnetId": str(draft.get("builtinRoadnetId") or "").strip(),
                "roadnetSourceType": "builtin",
            }
            return {
                "mode": "builtin",
                "scene": self.store._normalize_scene_for_write(scene),
                "validation": validation,
                "requiresRoadnetFile": False,
                "requiresSumoPackagePath": False,
                "requiresSumoPackageZip": False,
            }

        if roadnet_format == "sumo" and sumo_mode != "net-file":
            scene = {
                **scene_base,
                "dataMode": str(draft.get("dataMode") or "离线场景数据"),
                "roadnetFormat": "sumo",
                "roadnetSourceType": "imported",
            }
            return {
                "mode": "sumo-package",
                "scene": scene,
                "packagePath": str(draft.get("sumoPackagePath") or "").strip() if sumo_mode == "package-path" else "",
                "validation": validation,
                "requiresRoadnetFile": False,
                "requiresSumoPackagePath": sumo_mode == "package-path",
                "requiresSumoPackageZip": sumo_mode == "package-zip",
            }

        roadnet_file_name = str(draft.get("roadnetFileName") or "roadnet.dat").strip()
        roadnet_id = str(draft.get("roadnetId") or "").strip() or self._imported_roadnet_id(name, roadnet_file_name)
        scene = {
            **scene_base,
            "roadnetId": roadnet_id,
            "roadnetFormat": roadnet_format,
            "roadnetSourceType": "imported",
            "roadnetFileName": roadnet_file_name,
        }
        return {
            "mode": "imported-roadnet",
            "scene": self.store._normalize_scene_for_write(scene),
            "validation": validation,
            "requiresRoadnetFile": True,
            "requiresSumoPackagePath": False,
            "requiresSumoPackageZip": False,
        }

    def create_scene_from_draft(
        self,
        draft: Dict[str, Any],
        config: Dict[str, Any],
        roadnet_file: Any = None,
        sumo_package_zip: Any = None,
    ) -> Dict[str, Any]:
        plan = self.build_scene_create_plan(draft, config)
        mode = str(plan.get("mode") or "")
        scene = plan.get("scene") if isinstance(plan.get("scene"), dict) else {}
        if mode == "builtin":
            created = self.store.create_scene(scene)
            return {
                "mode": mode,
                "plan": plan,
                "scene": created,
                "workspace": self.store.workspace(),
            }
        if mode == "sumo-package":
            if plan.get("requiresSumoPackageZip"):
                if sumo_package_zip is None:
                    raise ValueError("缺少 SUMO zip 文件。")
                result = self.import_sumo_zip(sumo_package_zip, scene)
            else:
                result = self.import_sumo_package(str(plan.get("packagePath") or ""), scene)
            return {
                **result,
                "mode": mode,
                "plan": plan,
                "workspace": self.store.workspace(),
            }
        if mode == "imported-roadnet":
            if roadnet_file is None:
                raise ValueError("缺少路网文件。")
            created = self.store.create_imported_scene(scene, {}, roadnet_file)
            return {
                "mode": mode,
                "plan": plan,
                "scene": created,
                "workspace": self.store.workspace(),
            }
        raise ValueError("未知场景创建模式。")

    def _build_scene_semantic_objects(self, draft: Dict[str, Any]) -> Dict[str, Any]:
        environment_type = str(draft.get("environmentType") or "simulation").strip()
        if environment_type not in {"real", "simulation"}:
            environment_type = "simulation"
        semantic = {
            "environment": {
                "type": environment_type,
                "label": "仿真环境" if environment_type == "simulation" else "真实环境",
            },
            "mapPresentation": {
                "coordinateMode": str(draft.get("coordinateMode") or "auto"),
                "sourceCrs": str(draft.get("sourceCrs") or "").strip(),
            },
        }
        if environment_type != "simulation" and not bool(draft.get("perceptionSumoEnabled")):
            return semantic
        if not bool(draft.get("perceptionSumoEnabled")) and environment_type != "simulation":
            return semantic
        config = {
            "enabled": True,
            "moduleRoot": str(draft.get("perceptionModuleRoot") or "").strip(),
            "sumocfgPath": str(draft.get("perceptionSumocfgPath") or "").strip(),
            "modelConfigPath": str(draft.get("perceptionModelConfigPath") or "").strip(),
            "dispatchPlanPath": str(draft.get("perceptionDispatchPlanPath") or "").strip(),
            "obuDevicesPath": str(draft.get("perceptionObuDevicesPath") or "").strip(),
            "outputDir": str(draft.get("perceptionOutputDir") or "").strip(),
            "useGui": bool(draft.get("perceptionUseGui")),
            "runner": "run_full_prediction_module.py",
        }
        semantic["perceptionSumo"] = config
        return semantic

    def inspect_sumo_draft(
        self,
        draft: Dict[str, Any],
        config: Dict[str, Any],
        sumo_package_zip: Any = None,
    ) -> Dict[str, Any]:
        plan = self.build_scene_create_plan(draft, config)
        if plan.get("mode") != "sumo-package":
            raise ValueError("当前草稿不是 SUMO 包接入方式。")
        if plan.get("requiresSumoPackageZip"):
            if sumo_package_zip is None:
                raise ValueError("缺少 SUMO zip 文件。")
            manifest = self.inspect_sumo_zip(sumo_package_zip)
        else:
            manifest = self.inspect_sumo_package(str(plan.get("packagePath") or ""))
        return {
            "manifest": manifest,
            "plan": plan,
            "summary": self._sumo_manifest_summary(manifest),
        }

    def readiness_for_scene(self, scene_id: int) -> Dict[str, Any]:
        return self.scene_context(scene_id)["readiness"]

    def scene_page_view(
        self,
        scenes: List[Dict[str, Any]],
        sense_tasks: List[Dict[str, Any]],
        control_tasks: List[Dict[str, Any]],
        active_scene_id: Optional[int] = None,
        query: str = "",
    ) -> Dict[str, Any]:
        normalized_query = str(query or "").strip().lower()
        scene_cards = [
            self._scene_card(scene, index)
            for index, scene in enumerate(scenes)
            if self._scene_matches_query(scene, normalized_query)
        ]
        active_scene = next((scene for scene in scenes if scene.get("id") == active_scene_id), None)
        if active_scene is None and scene_cards:
            active_id = scene_cards[0].get("id")
            active_scene = next((scene for scene in scenes if scene.get("id") == active_id), None)

        active_context = self.scene_context(int(active_scene["id"])) if active_scene and active_scene.get("id") is not None else None
        active_scene_view = self._active_scene_view(active_context) if active_context else None
        return {
            "query": normalized_query,
            "totalSceneCount": len(scenes),
            "filteredSceneCount": len(scene_cards),
            "emptyText": "未找到匹配的场景" if normalized_query else "暂无场景",
            "activeSceneId": active_scene.get("id") if active_scene else None,
            "stage": self._scene_stage_view(active_scene, len(scene_cards), sense_tasks, control_tasks),
            "scenes": scene_cards,
            "activeScene": active_scene_view,
        }

    def binding_candidates(self, scene_id: int) -> Dict[str, Any]:
        context = self.scene_context(scene_id)
        scene = context["scene"]
        roadnet_asset = context.get("roadnetAsset") or {}
        semantic_objects = context.get("semanticObjects") or {}
        sumo_objects = semantic_objects.get("sumo") if isinstance(semantic_objects.get("sumo"), dict) else {}

        targets: List[Dict[str, Any]] = []
        roadnet_elements: List[Dict[str, Any]] = []

        for device in scene.get("devices") or []:
            target_id = self._candidate_id(device, ["id", "endpoint", "name"])
            if not target_id:
                continue
            targets.append(
                self._candidate(
                    "device",
                    target_id,
                    str(device.get("name") or target_id),
                    str(device.get("endpoint") or device.get("proto") or device.get("type") or "场景设备"),
                    "scene.devices",
                )
            )

        for source in scene.get("dataSources") or []:
            target_id = self._candidate_id(source, ["id", "endpoint", "name"])
            if not target_id:
                continue
            targets.append(
                self._candidate(
                    "dataSource",
                    target_id,
                    str(source.get("name") or target_id),
                    str(source.get("endpoint") or source.get("sourceType") or "场景数据源"),
                    "scene.dataSources",
                )
            )

        for signal in self._semantic_list(semantic_objects, sumo_objects, "signals"):
            target_id = self._candidate_id(signal, ["id", "tlLogicId", "name"])
            if target_id:
                targets.append(self._candidate("signal", target_id, f"信号机 {target_id}", "SUMO/语义信号对象", "semantic.signals"))

        for detector in self._semantic_list(semantic_objects, sumo_objects, "detectors"):
            target_id = self._candidate_id(detector, ["id", "name"])
            if target_id:
                detail = str(detector.get("lane") or detector.get("edge") or "检测器")
                targets.append(self._candidate("detector", target_id, str(detector.get("name") or target_id), detail, "semantic.detectors"))

        for stop in self._semantic_list(semantic_objects, sumo_objects, "busStops"):
            target_id = self._candidate_id(stop, ["id", "name"])
            if target_id:
                detail = str(stop.get("lane") or stop.get("edge") or "公交站点")
                targets.append(self._candidate("busStop", target_id, str(stop.get("name") or target_id), detail, "semantic.busStops"))

        for line in roadnet_asset.get("laneLines") or []:
            element_id = self._candidate_id(line, ["lane_id", "id"])
            if element_id:
                roadnet_elements.append(
                    self._candidate("lane", element_id, str(line.get("lane_id") or line.get("id") or element_id), str(line.get("kind") or "lane"), "roadnet.laneLines")
                )

        for area in roadnet_asset.get("laneAreas") or []:
            element_id = self._candidate_id(area, ["lane_id", "id", "name"])
            if element_id:
                roadnet_elements.append(
                    self._candidate("area", element_id, str(area.get("name") or area.get("lane_id") or element_id), str(area.get("kind") or "area"), "roadnet.laneAreas")
                )

        for trigger in roadnet_asset.get("triggerAreas") or []:
            element_id = self._candidate_id(trigger, ["id", "name"])
            if element_id:
                roadnet_elements.append(
                    self._candidate("area", element_id, str(trigger.get("name") or element_id), str(trigger.get("source") or "trigger area"), "roadnet.triggerAreas")
                )

        for point in roadnet_asset.get("focusPoints") or []:
            element_id = self._candidate_id(point, ["id", "name"])
            if element_id:
                detail = "x=%s, y=%s" % (point.get("x", "-"), point.get("y", "-"))
                roadnet_elements.append(
                    self._candidate("coordinate", element_id, str(point.get("name") or element_id), detail, "roadnet.focusPoints")
                )

        for stop in self._semantic_list(semantic_objects, sumo_objects, "busStops"):
            lane_id = str(stop.get("lane") or "").strip()
            if lane_id:
                roadnet_elements.append(self._candidate("lane", lane_id, lane_id, "公交站关联车道", "semantic.busStops"))

        for detector in self._semantic_list(semantic_objects, sumo_objects, "detectors"):
            lane_id = str(detector.get("lane") or "").strip()
            if lane_id:
                roadnet_elements.append(self._candidate("lane", lane_id, lane_id, "检测器关联车道", "semantic.detectors"))

        return {
            "sceneId": scene_id,
            "targets": self._dedupe_candidates(targets),
            "roadnetElements": self._dedupe_candidates(roadnet_elements),
        }

    def inspect_sumo_package(self, package_path: str) -> Dict[str, Any]:
        return self.sumo.inspect_from_path(package_path)

    def inspect_sumo_zip(self, package_zip: Any) -> Dict[str, Any]:
        return self.sumo.inspect_zip(package_zip)

    def import_sumo_package(self, package_path: str, scene: Dict[str, Any]) -> Dict[str, Any]:
        return self.sumo.import_from_path(package_path, scene)

    def import_sumo_zip(self, package_zip: Any, scene: Dict[str, Any]) -> Dict[str, Any]:
        return self.sumo.import_zip(package_zip, scene)

    def sumo_context(self, scene_id: int) -> Dict[str, Any]:
        context = self.scene_context(scene_id)
        sumo = (context.get("semanticObjects") or {}).get("sumo")
        if not isinstance(sumo, dict):
            raise ValueError("该场景没有 SUMO 上下文。")
        return {
            "scene": context["scene"],
            "sumo": sumo,
            "roadnetAsset": context["roadnetAsset"],
            "readiness": context["readiness"],
        }

    def sumo_results(self, scene_id: int) -> Dict[str, Any]:
        return self.sumo.results_for_scene(scene_id)

    def readiness(
        self,
        scene: Dict[str, Any],
        roadnet_asset: Optional[Dict[str, Any]],
        spatial_bindings: List[Dict[str, Any]],
        semantic_objects: Dict[str, Any],
    ) -> Dict[str, Any]:
        devices = scene.get("devices") or []
        data_sources = scene.get("dataSources") or []
        capabilities = {
            capability
            for device in devices
            for capability in (device.get("capabilities") or [])
        }
        connected_devices = [
            device for device in devices if str(device.get("status") or "") in CONNECTED_DEVICE_STATUSES
        ]

        # Readiness is intentionally static in v1: it tells Sensor/Controller what the scene can support
        # before any algorithm or control task starts running.
        roadnet_ready = bool(roadnet_asset)
        device_ready = bool(connected_devices)
        data_ready = bool(data_sources) or any(str(device.get("dataConfig") or "").strip() for device in devices)
        binding_ready = bool(spatial_bindings)
        sensor_ready = roadnet_ready and device_ready and bool(capabilities & SENSOR_CAPABILITIES)
        controller_ready = roadnet_ready and any(
            "signal_control" in (device.get("capabilities") or []) for device in devices
        )

        issues: List[Dict[str, str]] = []
        self._append_issue(issues, roadnet_ready, "roadnet", "场景路网未就绪。")
        self._append_issue(issues, device_ready, "device", "场景暂无可用设备。")
        self._append_issue(issues, data_ready, "data", "设备绑定数据未配置。")
        self._append_issue(issues, binding_ready, "binding", "场景空间绑定未配置。")
        self._append_issue(issues, sensor_ready, "sensor", "感知输入能力不足。")
        self._append_issue(issues, controller_ready, "controller", "控制设备能力未配置。")

        bus_ready = bool((semantic_objects or {}).get("busLines") or (semantic_objects or {}).get("busStops"))
        if str(scene.get("sceneType") or "") == "bus_priority" and not bus_ready:
            issues.append({"key": "bus", "level": "warning", "message": "公交线路或站点语义对象未配置。"})

        return {
            "roadnetReady": roadnet_ready,
            "deviceReady": device_ready,
            "dataReady": data_ready,
            "bindingReady": binding_ready,
            "sensorReady": sensor_ready,
            "controllerReady": controller_ready,
            "issues": issues,
        }

    @staticmethod
    def _append_issue(issues: List[Dict[str, str]], ready: bool, key: str, message: str) -> None:
        if not ready:
            issues.append({"key": key, "level": "warning", "message": message})

    def _active_scene_view(self, context: Dict[str, Any]) -> Dict[str, Any]:
        scene = context["scene"]
        roadnet_asset = context.get("roadnetAsset") or {}
        readiness = context.get("readiness") or {}
        return {
            "id": scene.get("id"),
            "title": str(scene.get("name") or "场景详情"),
            "summary": "%s · %s · %s 台设备"
            % (scene.get("roadnetFmt") or "-", scene.get("dataMode") or "-", len(scene.get("devices") or [])),
            "roadnetDetails": self._roadnet_details(scene, roadnet_asset),
            "deviceRows": [self._device_row(device, index, scene) for index, device in enumerate(scene.get("devices") or [])],
            "dataSources": context.get("dataSources") or [],
            "spatialBindings": context.get("spatialBindings") or [],
            "readiness": readiness,
            "readinessItems": self._readiness_items(readiness),
            "readyMessage": "场景接入上下文已就绪" if not readiness.get("issues") else "",
        }

    @staticmethod
    def _scene_stage_view(
        active_scene: Optional[Dict[str, Any]],
        filtered_scene_count: int,
        sense_tasks: List[Dict[str, Any]],
        control_tasks: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        if active_scene:
            source_label = "导入路网" if active_scene.get("roadnetSourceType") == "imported" else "已有路网"
            title = str(active_scene.get("name") or "场景路网")
            subtitle = "%s · %s · %s" % (
                source_label,
                active_scene.get("roadnetFmt") or "-",
                active_scene.get("dataMode") or "-",
            )
            device_count = len(active_scene.get("devices") or [])
        else:
            title = "场景路网"
            subtitle = "选择场景后查看路网与设备挂接"
            device_count = 0
        return {
            "title": title,
            "subtitle": subtitle,
            "footerItems": [
                "场景 %s" % filtered_scene_count,
                "设备 %s" % device_count,
                "任务 %s" % (len(sense_tasks) + len(control_tasks)),
            ],
        }

    @staticmethod
    def _scene_card(scene: Dict[str, Any], index: int) -> Dict[str, Any]:
        return {
            "id": scene.get("id"),
            "index": index + 1,
            "name": str(scene.get("name") or "未命名场景"),
            "detail": str(scene.get("roadnetFileName") or "导入路网")
            if scene.get("roadnetSourceType") == "imported"
            else str(scene.get("dataMode") or "已有路网"),
            "roadnetSourceType": scene.get("roadnetSourceType"),
            "roadnetFmt": scene.get("roadnetFmt"),
            "dataMode": scene.get("dataMode"),
        }

    @staticmethod
    def _scene_matches_query(scene: Dict[str, Any], normalized_query: str) -> bool:
        if not normalized_query:
            return True
        values = [
            scene.get("name"),
            scene.get("roadnetFmt"),
            "导入路网" if scene.get("roadnetSourceType") == "imported" else "已有路网",
            scene.get("roadnetFileName"),
            scene.get("dataMode"),
        ]
        for device in scene.get("devices") or []:
            values.append(
                "%s %s %s %s %s %s %s"
                % (
                    device.get("type") or "",
                    device.get("name") or "",
                    device.get("vendor") or "",
                    device.get("proto") or "",
                    device.get("endpoint") or "",
                    device.get("dataConfig") or "",
                    device.get("status") or "",
                )
            )
        return any(normalized_query in str(value or "").lower() for value in values)

    @staticmethod
    def _roadnet_details(scene: Dict[str, Any], roadnet_asset: Dict[str, Any]) -> List[Dict[str, str]]:
        stats = roadnet_asset.get("stats") if isinstance(roadnet_asset.get("stats"), dict) else None
        details = [
            {"label": "ID", "value": str(scene.get("roadnetId") or "")},
            {"label": "文件", "value": str(scene.get("roadnetFileName") or "内置路网")},
        ]
        if stats:
            details.extend(
                [
                    {"label": "车道线", "value": str(stats.get("lane_line_count") or 0)},
                    {"label": "触发区", "value": str(stats.get("trigger_area_count") or 0)},
                ]
            )
        return details

    @staticmethod
    def _device_row(device: Dict[str, Any], index: int, scene: Dict[str, Any]) -> Dict[str, Any]:
        capabilities = [str(item) for item in (device.get("capabilities") or [])]
        return {
            **device,
            "index": index + 1,
            "status": str(device.get("status") or "待连接"),
            "endpointLabel": str(device.get("endpoint") or device.get("proto") or ""),
            "dataLabel": str(device.get("dataConfig") or scene.get("dataMode") or "-"),
            "capabilityLabel": AdapterService._format_capabilities(capabilities),
        }

    @staticmethod
    def _format_capabilities(capabilities: List[str]) -> str:
        return " / ".join(CAPABILITY_LABELS.get(capability, capability) for capability in capabilities) if capabilities else "未识别能力"

    @staticmethod
    def _readiness_items(readiness: Dict[str, Any]) -> List[Dict[str, Any]]:
        return [
            {"key": "roadnetReady", "label": "路网", "ready": bool(readiness.get("roadnetReady"))},
            {"key": "dataReady", "label": "数据", "ready": bool(readiness.get("dataReady"))},
            {"key": "deviceReady", "label": "设备", "ready": bool(readiness.get("deviceReady"))},
            {"key": "bindingReady", "label": "绑定", "ready": bool(readiness.get("bindingReady"))},
            {"key": "sensorReady", "label": "感知", "ready": bool(readiness.get("sensorReady"))},
            {"key": "controllerReady", "label": "控制", "ready": bool(readiness.get("controllerReady"))},
        ]

    @staticmethod
    def _sumo_manifest_summary(manifest: Dict[str, Any]) -> Dict[str, Any]:
        scenarios = manifest.get("scenarios") if isinstance(manifest.get("scenarios"), list) else []
        primary_id = str(manifest.get("primaryScenarioId") or "")
        primary = next((item for item in scenarios if str(item.get("id") or "") == primary_id), None) or (scenarios[0] if scenarios else {})
        stats = manifest.get("roadnetStats") if isinstance(manifest.get("roadnetStats"), dict) else {}
        additional_stats = manifest.get("additionalStats") if isinstance(manifest.get("additionalStats"), dict) else {}
        return {
            "label": "%s 个配置 · %s 条车道 · %s 个路口 · %s 张结果表"
            % (
                manifest.get("scenarioCount") or 0,
                stats.get("laneCount") or 0,
                stats.get("junctionCount") or 0,
                len(manifest.get("resultTables") or []),
            ),
            "primaryScenario": primary,
            "metrics": [
                {"key": "signals", "label": "信号灯", "value": stats.get("trafficLightCount") or 0},
                {"key": "busStops", "label": "公交站", "value": manifest.get("busStopCount") or 0},
                {"key": "detectors", "label": "检测器", "value": additional_stats.get("detectorCount") or 0},
            ],
            "warnings": manifest.get("warnings") or [],
        }

    @staticmethod
    def _imported_roadnet_id(name: str, file_name: str) -> str:
        raw = ("%s-%s" % (name or "scene", file_name or "roadnet")).lower()
        text = "".join(ch if ch.isalnum() else "-" for ch in raw)
        while "--" in text:
            text = text.replace("--", "-")
        return "imported-%s" % (text.strip("-")[:48] or "roadnet")

    @staticmethod
    def _candidate(kind: str, candidate_id: str, label: str, detail: str, source: str) -> Dict[str, Any]:
        candidate: Dict[str, Any] = {
            "type": kind,
            "id": candidate_id,
            "label": label,
            "detail": detail,
            "source": source,
        }
        if kind in {"device", "dataSource", "signal", "busStop", "busSegment", "detector", "custom"}:
            candidate["bindingDraft"] = {
                "targetType": AdapterService._normalize_spatial_target_type(kind),
                "targetId": candidate_id,
                "label": label,
            }
        if kind in {"lane", "junction", "edge", "stop", "area", "coordinate"}:
            candidate["bindingDraft"] = {
                **candidate.get("bindingDraft", {}),
                "roadnetElementType": AdapterService._normalize_roadnet_element_type(kind),
                "roadnetElementId": candidate_id,
            }
        return candidate

    @staticmethod
    def _candidate_id(item: Dict[str, Any], keys: List[str]) -> str:
        for key in keys:
            value = item.get(key)
            if value is not None and str(value).strip():
                return str(value).strip()
        return ""

    @staticmethod
    def _semantic_list(primary: Dict[str, Any], secondary: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
        candidates = []
        for source in (primary, secondary):
            value = source.get(key) if isinstance(source, dict) else None
            if isinstance(value, list):
                candidates.extend(item for item in value if isinstance(item, dict))
        return candidates

    @staticmethod
    def _normalize_spatial_target_type(kind: str) -> str:
        return kind if kind in {"device", "dataSource", "signal", "busStop", "busSegment", "detector", "custom"} else "custom"

    @staticmethod
    def _normalize_roadnet_element_type(kind: str) -> str:
        return kind if kind in {"lane", "junction", "edge", "stop", "area", "coordinate"} else "coordinate"

    @staticmethod
    def _dedupe_candidates(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        seen = set()
        deduped: List[Dict[str, str]] = []
        for candidate in candidates:
            key = (candidate.get("type", ""), candidate.get("id", ""))
            if not key[1] or key in seen:
                continue
            seen.add(key)
            deduped.append(candidate)
        return deduped
