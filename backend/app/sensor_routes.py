from __future__ import annotations

import json
from typing import Any, Callable, Optional

from flask import Blueprint, Response, request, stream_with_context

from .responses import error, ok
from .config import build_platform_config
from .sumo_perception import is_sumo_data_source_name, is_sumo_perception_algorithm
from .sensor import (
    build_sensor_page_view,
    build_sensor_scene_runtime,
    build_sensor_task_draft_view,
    build_sensor_task_draft,
    resolve_sensor_task_runtime,
    sensor_parameter_schema,
)
from .store import PlatformStore


def register_sensor_routes(
    bp: Blueprint,
    store: PlatformStore,
    run: Callable[[Callable[[], Any], Optional[str]], Any],
) -> None:
    @bp.get("/api/sensor/scenes/<int:scene_id>/runtime/stream")
    def sumo_scene_runtime_stream(scene_id: int):
        scene = store.get_scene(scene_id)
        if not scene:
            return error("场景不存在。", 404)
        try:
            subscription = store.subscribe_sumo_runtime(scene_id)
        except ValueError as exc:
            return error(str(exc), 409)
        control_task_id = request.args.get("controlTaskId")
        control_stream_task_id: Optional[int] = None
        if control_task_id not in (None, ""):
            try:
                candidate_task_id = int(control_task_id)
                control_task = store.get_control_task(candidate_task_id)
                if control_task and int(control_task.get("sceneId") or 0) == scene_id:
                    control_stream_task_id = candidate_task_id
                    store.latest_control_stream_summary(candidate_task_id)
            except (TypeError, ValueError):
                control_stream_task_id = None
        include_background = str(request.args.get("includeBackground") or "").strip().lower() in {
            "1", "true", "yes", "on"
        }
        last_event_id = str(request.headers.get("Last-Event-ID") or "")

        def events():
            delivered_event_id = last_event_id
            try:
                yield "retry: 1500\n\n"
                while True:
                    frame = subscription.get(timeout=15.0)
                    if frame is None:
                        yield "event: heartbeat\ndata: {}\n\n"
                        continue
                    payload = dict(frame)
                    if not include_background:
                        payload["vehicles"] = [
                            dict(item)
                            for item in frame.get("vehicles") or []
                            if isinstance(item, dict) and bool(item.get("targetBus"))
                        ]
                    payload["events"] = store.latest_sumo_station_events(scene_id, float(payload.get("simTimeS") or 0))
                    if control_stream_task_id is not None:
                        payload["control"] = store.latest_control_stream_summary(control_stream_task_id)
                    event_id = str(payload.get("eventId") or "%s:%s" % (payload.get("runId") or "sumo", payload.get("sequence") or 0))
                    if event_id == delivered_event_id:
                        continue
                    delivered_event_id = event_id
                    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                    yield "id: %s\nevent: frame\ndata: %s\n\n" % (event_id, data)
            finally:
                subscription.close()

        return Response(
            stream_with_context(events()),
            content_type="text/event-stream; charset=utf-8",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

    @bp.get("/api/sensor/scenes/<int:scene_id>/runtime/settings")
    def sumo_scene_runtime_settings(scene_id: int):
        scene = store.get_scene(scene_id)
        if not scene:
            return error("场景不存在。", 404)
        return ok(settings=store.sumo_runtime_settings(scene_id))

    @bp.patch("/api/sensor/scenes/<int:scene_id>/runtime/settings")
    def update_sumo_scene_runtime_settings(scene_id: int):
        scene = store.get_scene(scene_id)
        if not scene:
            return error("场景不存在。", 404)
        payload = request.get_json(silent=True) or {}
        try:
            settings = store.update_sumo_runtime_settings(scene_id, payload.get("speedRate"))
        except ValueError as exc:
            return error(str(exc), 409)
        return ok(settings=settings)

    @bp.get("/api/sensor/tasks")
    def list_sensor_tasks():
        scene_id = request.args.get("sceneId")
        return ok(tasks=store.list_sensor_tasks(int(scene_id)) if scene_id not in (None, "") else store.list_sensor_tasks())

    @bp.get("/api/sensor/tasks/draft")
    def sensor_task_draft():
        scene_id = request.args.get("sceneId")
        scene = store.get_scene(int(scene_id)) if scene_id not in (None, "") else None
        if scene_id not in (None, "") and not scene:
            return error("场景不存在。", 404)
        return ok(draft=build_sensor_task_draft(build_platform_config(), scene))

    @bp.post("/api/sensor/tasks/draft/view")
    def sensor_task_draft_view():
        payload = request.get_json(silent=True) or {}
        task = payload.get("task") if isinstance(payload.get("task"), dict) else {}
        scene_id = task.get("sceneId") if isinstance(task, dict) else None
        if scene_id in (None, ""):
            scene_id = payload.get("sceneId")
        scene = store.get_scene(int(scene_id)) if scene_id not in (None, "") else None
        if scene_id not in (None, "") and not scene:
            return error("场景不存在。", 404)
        focus_point_id = payload.get("focusPointId") or (task.get("binding") or {}).get("focusPointId")
        return ok(
            view=build_sensor_task_draft_view(
                build_platform_config(),
                scene,
                task=task,
                tasks=store.list_sensor_tasks(),
                focus_point_id=focus_point_id,
            )
        )

    @bp.get("/api/sensor/parameter-schemas")
    def sensor_parameter_schemas():
        return ok(schema=sensor_parameter_schema(str(request.args.get("algoKey") or ""), str(request.args.get("taskType") or "")))

    @bp.get("/api/sensor/scenes/<int:scene_id>/runtime")
    def scene_sensor_runtime(scene_id: int):
        scene = store.get_scene(scene_id)
        if not scene:
            return error("场景不存在。", 404)
        focus_point_id = request.args.get("focusPointId")
        device_ids = request.args.getlist("deviceIds")
        return ok(runtime=build_sensor_scene_runtime(scene, store.list_sensor_tasks(), focus_point_id, device_ids))

    @bp.get("/api/sensor/page/view")
    def sensor_page_view():
        scene_id = request.args.get("sceneId")
        scene = store.get_scene(int(scene_id)) if scene_id not in (None, "") else None
        if scene_id not in (None, "") and not scene:
            return error("场景不存在。", 404)
        active_task_id_raw = request.args.get("activeTaskId")
        active_task_id = int(active_task_id_raw) if active_task_id_raw not in (None, "") else None
        collapsed_left = str(request.args.get("collapsedLeft") or "").lower() in {"1", "true", "yes", "on"}
        focus_point_id = request.args.get("focusPointId")
        query = str(request.args.get("query") or "")
        return ok(
            view=build_sensor_page_view(
                scene,
                store.list_sensor_tasks(),
                active_task_id=active_task_id,
                collapsed_left=collapsed_left,
                active_focus_point_id=focus_point_id,
                query=query,
            )
        )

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
        return run(lambda: store.delete_sensor_task(task_id), None)

    @bp.post("/api/sensor/tasks/<int:task_id>/bindings/check")
    def check_sensor_task_binding(task_id: int):
        payload = request.get_json(silent=True) or {}
        focus_point_id = payload.get("focusPointId") or (payload.get("binding") or {}).get("focusPointId")
        task = payload.get("task") if isinstance(payload.get("task"), dict) else store.get_sensor_task(task_id)
        if not task:
            return error("感知任务不存在。", 404)
        if task_id > 0:
            task = {**task, "id": task_id}
        scene_id = task.get("sceneId") or (task.get("binding") or {}).get("sceneId")
        scene = store.get_scene(int(scene_id)) if scene_id not in (None, "") else None
        return ok(binding=resolve_sensor_task_runtime(task, scene, focus_point_id))

    @bp.post("/api/sensor/tasks/<int:task_id>/start")
    @bp.post("/api/perception/tasks/<int:task_id>/start")
    def start_sensor_task(task_id: int):
        payload = request.get_json(silent=True) or {}
        focus_point_id = payload.get("focusPointId") or (payload.get("binding") or {}).get("focusPointId")
        return run(lambda: store.start_sensor_task(task_id, focus_point_id), "task")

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
        task = store.get_sensor_task(task_id)
        view = result.get("view") if isinstance(result.get("view"), dict) else {}
        if task:
            runtime = result.get("runtime") if isinstance(result.get("runtime"), dict) else store.get_runtime(task_id)
            result["view"] = {
                **view,
                "sceneId": task.get("sceneId"),
                "taskId": task_id,
                "runId": runtime.get("perceptionRunId") or runtime.get("runId") or "",
            }
        if task and (
            is_sumo_perception_algorithm(task.get("algoKey"))
            or is_sumo_data_source_name(task.get("dataSource"))
        ):
            scene_id = task.get("sceneId")
            map_config = store.get_sumo_runtime_map_config(int(scene_id)) if scene_id not in (None, "") else {}
            view = result.get("view") if isinstance(result.get("view"), dict) else {}
            if map_config:
                result["view"] = {**view, "mapConfig": map_config}
        return ok(**result)

    @bp.get("/api/perception/tasks/<int:task_id>/snapshot")
    def sensor_snapshot(task_id: int):
        return ok(task=store.get_runtime(task_id))
