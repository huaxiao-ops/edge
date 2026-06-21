from __future__ import annotations

from typing import Any, Callable

from flask import Blueprint, request

from .responses import error, workspace_response
from .store import PlatformStore


def register_workspace_routes(
    bp: Blueprint,
    store: PlatformStore,
    create_scene: Callable[[], Any],
    update_scene: Callable[[int], Any],
    delete_scene: Callable[[int], Any],
) -> None:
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
        try:
            if kind == "sense":
                store.create_sensor_task(task)
            elif kind == "control":
                store.create_control_task(task)
            else:
                return error("任务类型必须是 sense 或 control。", 400)
        except ValueError as exc:
            return error(str(exc), 400)
        return workspace_response(store.workspace())

    @bp.patch("/api/monitor/workspace/tasks/<kind>/<int:task_id>")
    def workspace_update_task(kind: str, task_id: int):
        payload = request.get_json(silent=True) or {}
        patch = payload.get("task")
        if not isinstance(patch, dict):
            return error("缺少 task 数据。", 400)
        try:
            if kind == "sense":
                store.update_sensor_task(task_id, patch)
            elif kind == "control":
                store.update_control_task(task_id, patch)
            else:
                return error("任务类型必须是 sense 或 control。", 400)
        except ValueError as exc:
            return error(str(exc), 400)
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
