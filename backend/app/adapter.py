from __future__ import annotations

from typing import Any, Dict, List, Optional

from .sumo_adapter import SumoPackageService


CONNECTED_DEVICE_STATUSES = {"已连接", "已加载", "回放中", "在线", "接口已定义"}
SENSOR_CAPABILITIES = {"camera_stream", "radar_fusion", "drone_stream", "rsu_v2x", "edge_compute", "data_replay"}


class AdapterService:
    """Adapter treats Scene as the aggregate root for roadnet, data, devices and bindings."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.sumo = SumoPackageService(store)

    def scene_context(self, scene_id: int) -> Dict[str, Any]:
        scene = self.store.get_scene(scene_id)
        if not scene:
            raise ValueError("场景不存在。")

        roadnet_asset = self.store.get_roadnet_asset(str(scene.get("roadnetId") or ""))
        spatial_bindings = self.store.list_spatial_bindings(scene_id)
        semantic_objects = scene.get("semanticObjects") or {}
        readiness = self.readiness(scene, roadnet_asset, spatial_bindings, semantic_objects)

        return {
            "scene": scene,
            "roadnetAsset": roadnet_asset,
            "devices": scene.get("devices") or [],
            "dataSources": scene.get("dataSources") or [],
            "spatialBindings": spatial_bindings,
            "semanticObjects": semantic_objects,
            "readiness": readiness,
        }

    def readiness_for_scene(self, scene_id: int) -> Dict[str, Any]:
        return self.scene_context(scene_id)["readiness"]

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
        self._append_issue(issues, data_ready, "data", "场景数据源未配置。")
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
