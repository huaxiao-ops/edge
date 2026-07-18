from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Callable, NamedTuple, Optional

from flask import Blueprint, current_app, request

from .adapter import AdapterService
from .config import build_platform_config
from .roadnet_asset import build_uploaded_roadnet_asset
from .responses import error, ok
from .store import PlatformStore, check_endpoint


class AdapterRouteHandlers(NamedTuple):
    create_scene: Callable[[], Any]
    update_scene: Callable[[int], Any]
    delete_scene: Callable[[int], Any]


def register_adapter_routes(
    bp: Blueprint,
    store: PlatformStore,
    run: Callable[[Callable[[], Any], Optional[str]], Any],
) -> AdapterRouteHandlers:
    adapter = AdapterService(store)

    @bp.get("/api/scenes")
    def list_scenes():
        return ok(scenes=store.list_scenes())

    @bp.get("/api/adapter/scenes/draft")
    def adapter_scene_draft():
        return ok(draft=adapter.build_scene_draft(build_platform_config()))

    @bp.post("/api/adapter/scenes/draft/check")
    def check_adapter_scene_draft():
        payload = request.get_json(silent=True) or {}
        draft = payload.get("draft") if isinstance(payload.get("draft"), dict) else payload
        return ok(validation=adapter.check_scene_draft(draft, build_platform_config()))

    @bp.post("/api/adapter/scenes/draft/view")
    def adapter_scene_draft_view():
        payload = request.get_json(silent=True) or {}
        draft = payload.get("draft") if isinstance(payload.get("draft"), dict) else payload
        return ok(view=adapter.build_scene_draft_view(draft, build_platform_config()))

    @bp.post("/api/adapter/scenes/create-plan")
    def adapter_scene_create_plan():
        payload = request.get_json(silent=True) or {}
        draft = payload.get("draft") if isinstance(payload.get("draft"), dict) else payload
        try:
            return ok(plan=adapter.build_scene_create_plan(draft, build_platform_config()))
        except ValueError as exc:
            return error(str(exc), 400)

    @bp.post("/api/adapter/scenes/create")
    def adapter_scene_create_from_draft():
        try:
            if request.content_type and request.content_type.startswith("multipart/form-data"):
                draft_raw = request.form.get("draft", "{}")
                try:
                    draft = json.loads(draft_raw) if draft_raw else {}
                except Exception:
                    return error("场景草稿 JSON 解析失败。", 400)
                result = adapter.create_scene_from_draft(
                    draft,
                    build_platform_config(),
                    roadnet_file=request.files.get("roadnetFile"),
                    sumo_package_zip=request.files.get("sumoPackageZip"),
                )
            else:
                payload = request.get_json(silent=True) or {}
                draft = payload.get("draft") if isinstance(payload.get("draft"), dict) else payload
                result = adapter.create_scene_from_draft(draft, build_platform_config())
        except ValueError as exc:
            return error(str(exc), 400)
        except Exception as exc:
            current_app.logger.exception("adapter_scene_create_error")
            return error(str(exc), 500)
        return ok(**result)

    @bp.post("/api/adapter/scenes/sumo/inspect-draft")
    def adapter_scene_sumo_inspect_draft():
        try:
            if request.content_type and request.content_type.startswith("multipart/form-data"):
                draft_raw = request.form.get("draft", "{}")
                try:
                    draft = json.loads(draft_raw) if draft_raw else {}
                except Exception:
                    return error("场景草稿 JSON 解析失败。", 400)
                result = adapter.inspect_sumo_draft(
                    draft,
                    build_platform_config(),
                    sumo_package_zip=request.files.get("sumoPackageZip"),
                )
            else:
                payload = request.get_json(silent=True) or {}
                draft = payload.get("draft") if isinstance(payload.get("draft"), dict) else payload
                result = adapter.inspect_sumo_draft(draft, build_platform_config())
        except ValueError as exc:
            return error(str(exc), 400)
        except Exception as exc:
            current_app.logger.exception("adapter_scene_sumo_inspect_draft_error")
            return error(str(exc), 500)
        return ok(**result)

    @bp.post("/api/scenes")
    def create_scene():
        if request.content_type and request.content_type.startswith("multipart/form-data"):
            scene_raw = request.form.get("scene", "")
            # Legacy compatibility: current clients upload roadnetFile and let Adapter build the asset.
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

    @bp.get("/api/adapter/scenes/<int:scene_id>/binding-candidates")
    def adapter_scene_binding_candidates(scene_id: int):
        return run(lambda: adapter.binding_candidates(scene_id), "candidates")

    @bp.get("/api/adapter/page/view")
    def adapter_page_view():
        active_scene_id_raw = request.args.get("activeSceneId")
        active_scene_id = int(active_scene_id_raw) if active_scene_id_raw not in (None, "") else None
        query = str(request.args.get("query") or "")
        return run(
            lambda: adapter.scene_page_view(
                store.list_scenes(),
                store.list_sensor_tasks(),
                store.list_control_tasks(),
                active_scene_id=active_scene_id,
                query=query,
            ),
            "view",
        )

    @bp.post("/api/adapter/roadnets/convert")
    def convert_roadnet_asset():
        if not (request.content_type and request.content_type.startswith("multipart/form-data")):
            return error("路网转换需要 multipart/form-data。", 400)
        roadnet_file = request.files.get("roadnetFile")
        if roadnet_file is None:
            return error("缺少 roadnetFile。", 400)
        roadnet_id = str(request.form.get("roadnetId") or "").strip() or "preview-roadnet"
        roadnet_name = str(request.form.get("name") or "").strip() or roadnet_id
        roadnet_format = str(request.form.get("format") or "").strip()
        coordinate_mode = str(request.form.get("coordinateMode") or "auto").strip()
        source_crs = str(request.form.get("sourceCrs") or "").strip()

        def convert():
            suffix = Path(getattr(roadnet_file, "filename", "") or "roadnet.dat").suffix
            with tempfile.NamedTemporaryFile(prefix="roadnet-", suffix=suffix, delete=False) as temp:
                temp_path = Path(temp.name)
            try:
                roadnet_file.save(str(temp_path))
                return build_uploaded_roadnet_asset(
                    temp_path,
                    roadnet_id,
                    roadnet_name,
                    roadnet_format,
                    coordinate_mode=coordinate_mode,
                    source_crs=source_crs,
                )
            finally:
                temp_path.unlink(missing_ok=True)

        return run(convert, "asset")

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

    @bp.post("/api/adapter/devices/check")
    def check_device_draft():
        payload = request.get_json(silent=True) or {}
        device = payload.get("device") if isinstance(payload.get("device"), dict) else payload
        try:
            result = store.check_device_draft(device)
        except ValueError as exc:
            return error(str(exc), 400)
        except Exception as exc:
            current_app.logger.exception("device_draft_check_error")
            return error(str(exc), 500)
        return ok(**result)

    @bp.post("/api/adapter/devices/normalize")
    def normalize_device_draft():
        payload = request.get_json(silent=True) or {}
        device = payload.get("device") if isinstance(payload.get("device"), dict) else payload
        try:
            normalized = store.normalize_device_draft(device)
        except ValueError as exc:
            return error(str(exc), 400)
        except Exception as exc:
            current_app.logger.exception("device_draft_normalize_error")
            return error(str(exc), 500)
        return ok(device=normalized)

    @bp.post("/api/adapter/scenes/<int:scene_id>/devices/<path:device_id>/check")
    @bp.post("/api/scenes/<int:scene_id>/devices/<path:device_id>/check")
    def check_scene_device(scene_id: int, device_id: str):
        try:
            result = store.check_scene_device(scene_id, device_id)
        except ValueError as exc:
            return error(str(exc), 400)
        except Exception as exc:
            current_app.logger.exception("scene_device_check_error")
            return error(str(exc), 500)
        return ok(**result)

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

    return AdapterRouteHandlers(create_scene, update_scene, delete_scene)
