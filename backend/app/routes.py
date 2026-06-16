from __future__ import annotations

import json
from typing import Any, Callable, Optional

from flask import Blueprint, current_app, request, send_from_directory

from .adapter import AdapterService
from .responses import error, ok, workspace_response
from .store import PlatformStore, check_endpoint


def create_api_blueprint(store: PlatformStore) -> Blueprint:
    bp = Blueprint("api", __name__)
    adapter = AdapterService(store)

    def run(action: Callable[[], Any], key: Optional[str] = None):
        try:
            result = action()
        except ValueError as exc:
            return error(str(exc), 400)
        except Exception as exc:
            current_app.logger.exception("api_error")
            return error(str(exc), 500)
        if key:
            return ok(**{key: result})
        return ok(result)

    @bp.get("/api/health")
    def health():
        return ok(service="clawtlc-platform", status="ok")

    @bp.get("/api/scenes")
    def list_scenes():
        return ok(scenes=store.list_scenes())

    @bp.post("/api/scenes")
    def create_scene():
        if request.content_type and request.content_type.startswith("multipart/form-data"):
            scene_raw = request.form.get("scene", "")
            asset_raw = request.form.get("asset", "")
            roadnet_file = request.files.get("roadnetFile")
            if not scene_raw or roadnet_file is None:
                return error("导入场景缺少 scene 或 roadnetFile。", 400)
            try:
                scene = json.loads(scene_raw)
                asset = json.loads(asset_raw) if asset_raw else {}
            except Exception:
                return error("场景或路网资产 JSON 解析失败。", 400)
            return run(lambda: store.create_imported_scene(scene, asset, roadnet_file), "scene")
        payload = request.get_json(silent=True) or {}
        scene = payload.get("scene") if isinstance(payload.get("scene"), dict) else payload
        return run(lambda: store.create_scene(scene), "scene")

    @bp.get("/api/scenes/<int:scene_id>")
    def get_scene(scene_id: int):
        scene = store.get_scene(scene_id)
        if not scene:
            return error("场景不存在。", 404)
        return ok(scene=scene)

    @bp.patch("/api/scenes/<int:scene_id>")
    def update_scene(scene_id: int):
        payload = request.get_json(silent=True) or {}
        patch = payload.get("scene") if isinstance(payload.get("scene"), dict) else payload
        return run(lambda: store.update_scene(scene_id, patch), "scene")

    @bp.delete("/api/scenes/<int:scene_id>")
    def delete_scene(scene_id: int):
        return run(lambda: store.delete_scene(scene_id))

    @bp.get("/api/adapter/scenes/<int:scene_id>/context")
    def adapter_scene_context(scene_id: int):
        return run(lambda: adapter.scene_context(scene_id), "context")

    @bp.get("/api/adapter/scenes/<int:scene_id>/readiness")
    def adapter_scene_readiness(scene_id: int):
        return run(lambda: adapter.readiness_for_scene(scene_id), "readiness")

    @bp.post("/api/adapter/sumo-packages/inspect")
    def inspect_sumo_package():
        if request.content_type and request.content_type.startswith("multipart/form-data"):
            package_zip = request.files.get("packageZip")
            if package_zip is None:
                return error("缺少 SUMO zip 文件。", 400)
            return run(lambda: adapter.inspect_sumo_zip(package_zip), "manifest")
        payload = request.get_json(silent=True) or {}
        package_path = str(payload.get("packagePath") or "")
        return run(lambda: adapter.inspect_sumo_package(package_path), "manifest")

    @bp.post("/api/adapter/sumo-packages/import")
    def import_sumo_package():
        try:
            if request.content_type and request.content_type.startswith("multipart/form-data"):
                package_zip = request.files.get("packageZip")
                scene_raw = request.form.get("scene", "{}")
                if package_zip is None:
                    return error("缺少 SUMO zip 文件。", 400)
                try:
                    scene = json.loads(scene_raw) if scene_raw else {}
                except Exception:
                    return error("场景 JSON 解析失败。", 400)
                result = adapter.import_sumo_zip(package_zip, scene)
            else:
                payload = request.get_json(silent=True) or {}
                scene = payload.get("scene") if isinstance(payload.get("scene"), dict) else {}
                package_path = str(payload.get("packagePath") or "")
                result = adapter.import_sumo_package(package_path, scene)
        except ValueError as exc:
            return error(str(exc), 400)
        except Exception as exc:
            current_app.logger.exception("sumo_import_error")
            return error(str(exc), 500)
        return ok(**result, workspace=store.workspace())

    @bp.get("/api/adapter/scenes/<int:scene_id>/sumo/context")
    def adapter_sumo_context(scene_id: int):
        return run(lambda: adapter.sumo_context(scene_id), "context")

    @bp.get("/api/adapter/scenes/<int:scene_id>/sumo/results")
    def adapter_sumo_results(scene_id: int):
        return run(lambda: adapter.sumo_results(scene_id), "results")

    @bp.post("/api/scenes/<int:scene_id>/devices")
    def add_device(scene_id: int):
        payload = request.get_json(silent=True) or {}
        device = payload.get("device") if isinstance(payload.get("device"), dict) else payload
        return run(lambda: store.add_device(scene_id, device), "device")

    @bp.patch("/api/scenes/<int:scene_id>/devices/<path:device_id>")
    def update_device(scene_id: int, device_id: str):
        payload = request.get_json(silent=True) or {}
        patch = payload.get("device") if isinstance(payload.get("device"), dict) else payload
        return run(lambda: store.update_device(scene_id, device_id, patch), "device")

    @bp.delete("/api/scenes/<int:scene_id>/devices/<path:device_id>")
    def delete_device(scene_id: int, device_id: str):
        return run(lambda: store.delete_device(scene_id, device_id))

    @bp.post("/api/adapter/scenes/<int:scene_id>/data-sources")
    def add_data_source(scene_id: int):
        payload = request.get_json(silent=True) or {}
        source = payload.get("dataSource") if isinstance(payload.get("dataSource"), dict) else payload
        return run(lambda: store.add_data_source(scene_id, source), "dataSource")

    @bp.patch("/api/adapter/scenes/<int:scene_id>/data-sources/<path:source_id>")
    def update_data_source(scene_id: int, source_id: str):
        payload = request.get_json(silent=True) or {}
        patch = payload.get("dataSource") if isinstance(payload.get("dataSource"), dict) else payload
        return run(lambda: store.update_data_source(scene_id, source_id, patch), "dataSource")

    @bp.delete("/api/adapter/scenes/<int:scene_id>/data-sources/<path:source_id>")
    def delete_data_source(scene_id: int, source_id: str):
        return run(lambda: store.delete_data_source(scene_id, source_id))

    @bp.post("/api/adapter/scenes/<int:scene_id>/spatial-bindings")
    def add_spatial_binding(scene_id: int):
        payload = request.get_json(silent=True) or {}
        binding = payload.get("spatialBinding") if isinstance(payload.get("spatialBinding"), dict) else payload
        return run(lambda: store.add_spatial_binding(scene_id, binding), "spatialBinding")

    @bp.patch("/api/adapter/scenes/<int:scene_id>/spatial-bindings/<path:binding_id>")
    def update_spatial_binding(scene_id: int, binding_id: str):
        payload = request.get_json(silent=True) or {}
        patch = payload.get("spatialBinding") if isinstance(payload.get("spatialBinding"), dict) else payload
        return run(lambda: store.update_spatial_binding(scene_id, binding_id, patch), "spatialBinding")

    @bp.delete("/api/adapter/scenes/<int:scene_id>/spatial-bindings/<path:binding_id>")
    def delete_spatial_binding(scene_id: int, binding_id: str):
        return run(lambda: store.delete_spatial_binding(scene_id, binding_id))

    @bp.post("/api/devices/check")
    @bp.post("/api/monitor/devices/check")
    def check_device():
        payload = request.get_json(silent=True) or {}
        return check_endpoint(str(payload.get("endpoint") or ""), str(payload.get("proto") or ""))

    @bp.get("/api/sensor/tasks")
    def list_sensor_tasks():
        return ok(tasks=store.list_sensor_tasks())

    @bp.post("/api/sensor/tasks")
    def create_sensor_task():
        payload = request.get_json(silent=True) or {}
        task = payload.get("task") if isinstance(payload.get("task"), dict) else payload
        return run(lambda: store.create_sensor_task(task), "task")

    @bp.patch("/api/sensor/tasks/<int:task_id>")
    def update_sensor_task(task_id: int):
        payload = request.get_json(silent=True) or {}
        patch = payload.get("task") if isinstance(payload.get("task"), dict) else payload
        return run(lambda: store.update_sensor_task(task_id, patch), "task")

    @bp.delete("/api/sensor/tasks/<int:task_id>")
    def delete_sensor_task(task_id: int):
        return run(lambda: store.delete_sensor_task(task_id))

    @bp.post("/api/sensor/tasks/<int:task_id>/start")
    @bp.post("/api/perception/tasks/<int:task_id>/start")
    def start_sensor_task(task_id: int):
        return run(lambda: store.start_sensor_task(task_id), "task")

    @bp.post("/api/sensor/tasks/<int:task_id>/stop")
    @bp.post("/api/perception/tasks/<int:task_id>/stop")
    def stop_sensor_task(task_id: int):
        return run(lambda: store.stop_sensor_task(task_id), "task")

    @bp.get("/api/sensor/tasks/<int:task_id>/results")
    @bp.get("/api/perception/tasks/<int:task_id>/results")
    def sensor_results(task_id: int):
        since_raw = request.args.get("since")
        since = int(since_raw) if since_raw not in (None, "") else None
        limit = max(1, min(int(request.args.get("limit", "1")), 20))
        try:
            result = store.sensor_results(task_id, since, limit)
        except ValueError as exc:
            return error(str(exc), 404)
        return ok(**result)

    @bp.get("/api/perception/tasks/<int:task_id>/snapshot")
    def sensor_snapshot(task_id: int):
        return ok(task=store.get_runtime(task_id))

    @bp.get("/api/algorithms")
    @bp.get("/api/perception/algorithms")
    def algorithms():
        return ok(algorithms=store.list_algorithms())

    @bp.post("/api/algorithms/<key>/infer")
    def infer_algorithm(key: str):
        payload = request.get_json(silent=True) or {}
        success, result = store.infer_algorithm(key, payload)
        if not success:
            return error(result.get("error", "算法服务未接入。"), 501)
        return ok(**result)

    @bp.get("/api/monitor/workspace")
    def get_workspace():
        return workspace_response(store.workspace())

    @bp.post("/api/monitor/workspace/bootstrap")
    def bootstrap_workspace():
        payload = request.get_json(silent=True) or {}
        workspace = payload.get("workspace")
        if not isinstance(workspace, dict):
            return error("缺少工作区初始化数据。", 400)
        return workspace_response(store.bootstrap_workspace(workspace))

    @bp.post("/api/monitor/workspace/scenes")
    def workspace_create_scene():
        response = create_scene()
        if isinstance(response, tuple):
            return response
        return workspace_response(store.workspace())

    @bp.patch("/api/monitor/workspace/scenes/<int:scene_id>")
    def workspace_update_scene(scene_id: int):
        response = update_scene(scene_id)
        if isinstance(response, tuple):
            return response
        return workspace_response(store.workspace())

    @bp.delete("/api/monitor/workspace/scenes/<int:scene_id>")
    def workspace_delete_scene(scene_id: int):
        response = delete_scene(scene_id)
        if isinstance(response, tuple):
            return response
        return workspace_response(store.workspace())

    @bp.post("/api/monitor/workspace/tasks")
    def workspace_create_task():
        payload = request.get_json(silent=True) or {}
        kind = str(payload.get("kind") or "").strip().lower()
        task = payload.get("task")
        if not isinstance(task, dict):
            return error("缺少 task 数据。", 400)
        if kind == "sense":
            store.create_sensor_task(task)
        elif kind == "control":
            store.create_control_task(task)
        else:
            return error("任务类型必须是 sense 或 control。", 400)
        return workspace_response(store.workspace())

    @bp.patch("/api/monitor/workspace/tasks/<kind>/<int:task_id>")
    def workspace_update_task(kind: str, task_id: int):
        payload = request.get_json(silent=True) or {}
        patch = payload.get("task")
        if not isinstance(patch, dict):
            return error("缺少 task 数据。", 400)
        if kind == "sense":
            store.update_sensor_task(task_id, patch)
        elif kind == "control":
            store.update_control_task(task_id, patch)
        else:
            return error("任务类型必须是 sense 或 control。", 400)
        return workspace_response(store.workspace())

    @bp.delete("/api/monitor/workspace/tasks/<kind>/<int:task_id>")
    def workspace_delete_task(kind: str, task_id: int):
        if kind == "sense":
            store.delete_sensor_task(task_id)
        elif kind == "control":
            store.delete_control_task(task_id)
        else:
            return error("任务类型必须是 sense 或 control。", 400)
        return workspace_response(store.workspace())

    @bp.get("/perception/<path:filename>")
    def perception_static(filename: str):
        return send_from_directory(store.static_root / "perception", filename)

    @bp.get("/media/<path:filename>")
    def media_static(filename: str):
        return send_from_directory(store.static_root / "media", filename)

    @bp.get("/roadnets/<path:filename>")
    def roadnet_static(filename: str):
        return send_from_directory(store.static_root / "roadnets", filename)

    return bp
