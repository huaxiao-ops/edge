from __future__ import annotations

from typing import Any, Callable, Optional

from flask import Blueprint, current_app, request, send_from_directory

from .adapter_routes import register_adapter_routes
from .computer_routes import register_computer_routes
from .config import build_platform_config
from .control_routes import register_control_routes
from .responses import error, ok
from .sensor_routes import register_sensor_routes
from .store import PlatformStore
from .workspace_routes import register_workspace_routes


def create_api_blueprint(store: PlatformStore) -> Blueprint:
    bp = Blueprint("api", __name__)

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
        storage = store.storage_status()
        database = storage.get("database") or {}
        if not database.get("ok"):
            return error("数据库连接异常：%s" % (database.get("error") or "unknown"), 503)
        return ok(service="clawtlc-platform", status="ok", storage=storage)

    @bp.get("/api/config")
    def platform_config():
        return ok(config=build_platform_config())

    @bp.get("/api/object-hub")
    def object_hub():
        raw = request.args.get("sceneId")
        scene_id = int(raw) if raw not in (None, "") else None
        return ok(hub=store.object_hub(scene_id))

    @bp.get("/api/result-store/records")
    def result_store_records():
        scene_raw = request.args.get("sceneId")
        task_raw = request.args.get("taskId")
        return ok(
            records=store.list_result_records(
                scene_id=int(scene_raw) if scene_raw not in (None, "") else None,
                task_id=int(task_raw) if task_raw not in (None, "") else None,
                job_id=str(request.args.get("jobId") or ""),
                kind=str(request.args.get("kind") or ""),
                limit=int(request.args.get("limit", "50")),
            )
        )

    @bp.get("/api/result-store/records/<path:result_id>")
    def result_store_record(result_id: str):
        record = store.get_result_record(result_id)
        if not record:
            return error("结果记录不存在。", 404)
        return ok(record=record)

    register_control_routes(bp, store, run)
    adapter_handlers = register_adapter_routes(bp, store, run)
    register_sensor_routes(bp, store, run)
    register_computer_routes(bp, store)
    register_workspace_routes(
        bp,
        store,
        adapter_handlers.create_scene,
        adapter_handlers.update_scene,
        adapter_handlers.delete_scene,
    )

    @bp.get("/perception/<path:filename>")
    def perception_static(filename: str):
        return send_from_directory(store.static_root / "perception", filename)

    @bp.get("/media/<path:filename>")
    def media_static(filename: str):
        return send_from_directory(store.static_root / "media", filename)

    @bp.get("/results/<path:filename>")
    def results_static(filename: str):
        return send_from_directory(store.static_root / "results", filename)

    @bp.get("/roadnets/<path:filename>")
    def roadnet_static(filename: str):
        return send_from_directory(store.static_root / "roadnets", filename)

    @bp.get("/adapter-assets/<path:filename>")
    def adapter_asset_static(filename: str):
        return send_from_directory(store.upload_root, filename)

    return bp
