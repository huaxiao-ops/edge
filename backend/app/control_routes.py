from __future__ import annotations

from typing import Any, Callable, Optional

from flask import Blueprint, request

from .control import (
    build_control_scene_runtime,
    build_control_task_draft,
    build_control_task_draft_view,
    control_effects,
    control_page_view,
    control_task_view,
    green_extension_command,
    live_signal_replay,
    live_signal_view,
    resolve_control_task_runtime,
    signal_device_status,
    signal_status,
)
from .config import build_platform_config
from .responses import error, ok
from .store import PlatformStore


def register_control_routes(
    bp: Blueprint,
    store: PlatformStore,
    run: Callable[[Callable[[], Any], Optional[str]], Any],
) -> None:
    def task_view(task: dict, feature_key: str, runtime: Optional[dict] = None):
        resolved_runtime = runtime if runtime is not None else store.get_control_runtime_for_view(task)
        view = control_task_view(task, resolved_runtime, feature_key)
        scene_id = task.get("sceneId")
        view["sceneId"] = scene_id
        view["taskId"] = task.get("id")
        view["runId"] = resolved_runtime.get("controlRunId") or ""
        station_control = view.get("stationControl") if isinstance(view.get("stationControl"), dict) else None
        if station_control is not None:
            station_control["controlPipeline"] = store.control_pipeline_for_view(task, resolved_runtime)
        section_control = view.get("sectionControl") if isinstance(view.get("sectionControl"), dict) else None
        if section_control is not None:
            section_control["controlPipeline"] = store.control_pipeline_for_view(task, resolved_runtime)
        view["mapConfig"] = store.get_sumo_runtime_map_config(int(scene_id)) if scene_id not in (None, "") else {}
        return view

    @bp.get("/api/control/signal/replay")
    def control_signal_replay():
        return ok(replay=live_signal_replay())

    @bp.get("/api/control/signal/view")
    def control_signal_view():
        frame_index = int(request.args["frameIndex"]) if "frameIndex" in request.args else None
        return ok(view=live_signal_view(frame_index))

    @bp.get("/api/status")
    def control_signal_status():
        return ok(status={**signal_status(), "storage": store.storage_status()})

    @bp.get("/api/control/scenes/<int:scene_id>/runtime")
    @bp.get("/api/controller/scenes/<int:scene_id>/runtime")
    def control_scene_runtime(scene_id: int):
        scene = store.get_scene(scene_id)
        if not scene:
            return error("场景不存在。", 404)
        return ok(runtime=build_control_scene_runtime(scene, store.list_control_tasks()))

    @bp.get("/api/controller/tasks")
    def list_control_tasks():
        scene_id = request.args.get("sceneId")
        return ok(tasks=store.list_control_tasks(int(scene_id)) if scene_id not in (None, "") else store.list_control_tasks())

    @bp.get("/api/controller/tasks/draft")
    def control_task_draft():
        scene_id = request.args.get("sceneId")
        scene = store.get_scene(int(scene_id)) if scene_id not in (None, "") else None
        if scene_id not in (None, "") and not scene:
            return error("场景不存在。", 404)
        return ok(draft=build_control_task_draft(build_platform_config(), scene))

    @bp.post("/api/controller/tasks/draft/view")
    def control_task_draft_view():
        payload = request.get_json(silent=True) or {}
        task = payload.get("task") if isinstance(payload.get("task"), dict) else {}
        scene_id = task.get("sceneId") if isinstance(task, dict) else None
        if scene_id in (None, ""):
            scene_id = payload.get("sceneId")
        scene = store.get_scene(int(scene_id)) if scene_id not in (None, "") else None
        if scene_id not in (None, "") and not scene:
            return error("场景不存在。", 404)
        return ok(view=build_control_task_draft_view(build_platform_config(), scene, task=task))

    @bp.post("/api/controller/tasks")
    def create_control_task():
        payload = request.get_json(silent=True) or {}
        task = payload.get("task") if isinstance(payload.get("task"), dict) else payload
        return run(lambda: store.create_control_task(task), "task")

    @bp.post("/api/controller/tasks/<int:task_id>/bindings/check")
    def check_control_task_binding(task_id: int):
        payload = request.get_json(silent=True) or {}
        task = payload.get("task") if isinstance(payload.get("task"), dict) else store.get_control_task(task_id)
        if not task:
            return error("控制任务不存在。", 404)
        if task_id > 0:
            task = {**task, "id": task_id}
        scene_id = task.get("sceneId") or (task.get("binding") or {}).get("sceneId")
        scene = store.get_scene(int(scene_id)) if scene_id not in (None, "") else None
        return ok(binding=resolve_control_task_runtime(task, scene))

    @bp.patch("/api/controller/tasks/<int:task_id>")
    def update_control_task(task_id: int):
        payload = request.get_json(silent=True) or {}
        patch = payload.get("task") if isinstance(payload.get("task"), dict) else payload
        return run(lambda: store.update_control_task(task_id, patch), "task")

    @bp.delete("/api/controller/tasks/<int:task_id>")
    def delete_control_task(task_id: int):
        return run(lambda: store.delete_control_task(task_id), None)

    @bp.get("/api/control/page/view")
    @bp.get("/api/controller/page/view")
    def control_page_runtime_view():
        scene_id_raw = request.args.get("sceneId")
        scene_id = int(scene_id_raw) if scene_id_raw not in (None, "") else None
        if scene_id is not None and not store.get_scene(scene_id):
            return error("场景不存在。", 404)
        active_task_id_raw = request.args.get("activeTaskId")
        active_task_id = int(active_task_id_raw) if active_task_id_raw not in (None, "") else None
        return ok(
            view=control_page_view(
                store.list_control_tasks(),
                scene_resolver=store.get_scene,
                start_issue_resolver=store.control_task_start_issue,
                query=str(request.args.get("query") or ""),
                scene_id=scene_id,
                active_task_id=active_task_id,
            )
        )

    @bp.post("/api/control/tasks/<int:task_id>/start")
    @bp.post("/api/controller/tasks/<int:task_id>/start")
    def start_control_task(task_id: int):
        return run(lambda: store.start_control_task(task_id), "task")

    @bp.post("/api/control/tasks/<int:task_id>/complete")
    @bp.post("/api/controller/tasks/<int:task_id>/complete")
    def complete_control_task(task_id: int):
        return run(lambda: store.complete_control_task(task_id), "task")

    @bp.post("/api/control/tasks/<int:task_id>/stop")
    @bp.post("/api/controller/tasks/<int:task_id>/stop")
    def stop_control_task(task_id: int):
        return run(lambda: store.stop_control_task(task_id), "task")

    @bp.post("/api/controller/tasks/<int:task_id>/rerun")
    def rerun_control_task(task_id: int):
        try:
            result = store.rerun_section_priority_control_task(task_id)
        except RuntimeError as exc:
            return error(str(exc), 409)
        except ValueError as exc:
            return error(str(exc), 400)
        return ok(**result)

    @bp.get("/api/controller/tasks/<int:task_id>/baseline")
    def section_control_baseline(task_id: int):
        try:
            baseline = store.section_baseline_status(task_id)
        except ValueError as exc:
            return error(str(exc), 400)
        return ok(baseline=baseline)

    @bp.post("/api/controller/tasks/<int:task_id>/baseline/calibrate")
    def calibrate_section_control_baseline(task_id: int):
        payload = request.get_json(silent=True) or {}
        try:
            baseline = store.request_section_baseline_calibration(task_id, int(payload.get("cycleCount") or 1))
        except ValueError as exc:
            return error(str(exc), 400)
        return ok(baseline=baseline)

    @bp.get("/api/control/tasks/<int:task_id>/view")
    @bp.get("/api/controller/tasks/<int:task_id>/view")
    def control_task_runtime_view(task_id: int):
        task = store.get_control_task(task_id)
        if not task:
            return error("控制任务不存在。", 404)
        feature_key = str(request.args.get("featureKey") or "chain")
        return ok(view=task_view(task, feature_key))

    @bp.get("/api/controller/tasks/<int:task_id>/results")
    def control_task_results(task_id: int):
        task = store.get_control_task(task_id)
        if not task:
            return error("控制任务不存在。", 404)
        feature_key = str(request.args.get("featureKey") or "chain")
        runtime = store.get_control_runtime_for_view(task)
        return ok(result={"task": task, "runtime": runtime, "view": task_view(task, feature_key, runtime)})

    @bp.get("/api/controller/tasks/<int:task_id>/runs")
    def controller_task_runs(task_id: int):
        try:
            runs = store.list_control_task_runs(task_id)
        except ValueError as exc:
            return error(str(exc), 404)
        return ok(runs=runs)

    @bp.get("/api/controller/runs/<path:run_id>/analytics")
    def controller_run_analytics(run_id: str):
        try:
            analytics = store.control_run_analytics(run_id)
        except ValueError as exc:
            return error(str(exc), 404)
        return ok(analytics=analytics)

    @bp.get("/api/controller/runs/<path:run_id>/eta-impact")
    def controller_run_eta_impact(run_id: str):
        bus_id = str(request.args.get("busId") or "")
        checkpoint_key = str(request.args.get("checkpointKey") or "downstream_arrival")
        since_raw = request.args.get("since")
        try:
            since = float(since_raw) if since_raw not in (None, "") else None
            impact = store.control_run_eta_impact(run_id, bus_id, checkpoint_key, since)
        except ValueError as exc:
            return error(str(exc), 400)
        return ok(impact=impact)

    @bp.post("/api/controller/comparisons/view")
    def controller_comparison_view():
        payload = request.get_json(silent=True) or {}
        try:
            comparison = store.control_comparison_view(payload)
        except ValueError as exc:
            return error(str(exc), 400)
        return ok(comparison=comparison)

    @bp.post("/api/controller/experiments")
    def create_controller_experiment():
        payload = request.get_json(silent=True) or {}
        try:
            experiment = store.create_control_experiment(payload)
        except ValueError as exc:
            return error(str(exc), 400)
        return ok(experiment=experiment)

    @bp.get("/api/controller/experiments")
    def list_controller_experiments():
        scene_id = request.args.get("sceneId")
        if scene_id in (None, ""):
            return error("缺少 sceneId。", 400)
        return ok(
            experiments=store.list_control_experiments(
                int(scene_id),
                str(request.args.get("algorithmKey") or ""),
            )
        )

    @bp.get("/api/controller/experiments/<path:experiment_id>")
    def controller_experiment(experiment_id: str):
        try:
            experiment = store.get_control_experiment(experiment_id)
        except ValueError as exc:
            return error(str(exc), 404)
        return ok(experiment=experiment)

    @bp.post("/api/controller/experiments/<path:experiment_id>/cancel")
    def cancel_controller_experiment(experiment_id: str):
        try:
            experiment = store.cancel_control_experiment(experiment_id)
        except ValueError as exc:
            return error(str(exc), 404)
        return ok(experiment=experiment)

    @bp.get("/api/controller/signals/<path:device_id>/status")
    def controller_signal_device_status(device_id: str):
        return ok(status=signal_device_status(device_id))

    @bp.post("/api/controller/signals/<path:device_id>/green-extension")
    def controller_green_extension(device_id: str):
        payload = request.get_json(silent=True) or {}
        return run(lambda: store.create_control_command(green_extension_command(device_id, payload)), "command")

    @bp.get("/api/controller/commands")
    def controller_commands():
        limit = int(request.args.get("limit", "50"))
        return ok(commands=store.list_control_commands("", limit))

    @bp.get("/api/controller/commands/<path:command_id>")
    def controller_command_detail(command_id: str):
        command = store.get_control_command(command_id)
        if not command:
            return error("控制命令不存在。", 404)
        return ok(command=command)

    @bp.patch("/api/controller/commands/<path:command_id>/ack")
    def controller_command_ack(command_id: str):
        payload = request.get_json(silent=True) or {}
        return run(lambda: store.update_control_command_ack(command_id, payload), "command")

    @bp.get("/api/controller/signals/<path:device_id>/commands")
    def controller_signal_commands(device_id: str):
        limit = int(request.args.get("limit", "50"))
        return ok(commands=store.list_control_commands(device_id, limit))

    @bp.get("/api/control/effects")
    @bp.get("/api/controller/effects")
    def control_effect_result():
        return ok(effects=control_effects(str(request.args.get("algoKey") or "")))
