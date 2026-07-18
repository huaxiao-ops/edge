from __future__ import annotations

from flask import Blueprint, current_app, request

from .responses import error, ok
from .computer import build_computer_page_view
from .store import PlatformStore


def register_computer_routes(bp: Blueprint, store: PlatformStore) -> None:
    def worker_snapshot():
        worker = current_app.config.get("COMPUTER_WORKER")
        if not worker:
            return {"running": False, "enabled": False}
        return {**worker.snapshot(), "enabled": True}

    @bp.get("/api/algorithms")
    @bp.get("/api/computer/algorithms")
    @bp.get("/api/perception/algorithms")
    def algorithms():
        return ok(algorithms=store.list_algorithms())

    @bp.post("/api/algorithms")
    @bp.post("/api/computer/algorithms")
    def register_algorithm():
        payload = request.get_json(silent=True) or {}
        algorithm = payload.get("algorithm") if isinstance(payload.get("algorithm"), dict) else payload
        try:
            return ok(algorithm=store.register_algorithm(algorithm))
        except ValueError as exc:
            return error(str(exc), 400)

    @bp.patch("/api/algorithms/<key>")
    @bp.patch("/api/computer/algorithms/<key>")
    def update_algorithm(key: str):
        payload = request.get_json(silent=True) or {}
        patch = payload.get("algorithm") if isinstance(payload.get("algorithm"), dict) else payload
        try:
            return ok(algorithm=store.update_algorithm(key, patch))
        except ValueError as exc:
            return error(str(exc), 404 if str(exc) == "算法不存在。" else 400)

    @bp.post("/api/computer/algorithms/rescan")
    def rescan_algorithms():
        return ok(report=store.rescan_algorithms(), algorithms=store.list_algorithms())

    @bp.get("/api/computer/algorithms/schema")
    def algorithm_manifest_schema():
        try:
            return ok(schema=store.algorithm_manifest_schema())
        except ValueError as exc:
            return error(str(exc), 500)

    @bp.get("/api/computer/algorithms/<key>/manifest")
    def algorithm_manifest(key: str):
        try:
            return ok(manifest=store.algorithm_manifest(key))
        except ValueError as exc:
            return error(str(exc), 404)

    @bp.post("/api/computer/algorithms/<key>/validate")
    def validate_algorithm(key: str):
        try:
            return ok(algorithm=store.validate_algorithm(key))
        except ValueError as exc:
            return error(str(exc), 404)

    @bp.get("/api/computer/resources")
    def computer_resources():
        return ok(resources=store.computer_resources())

    @bp.get("/api/computer/worker")
    def computer_worker():
        return ok(worker=worker_snapshot())

    @bp.get("/api/computer/page/view")
    def computer_page_view():
        algorithms = store.list_algorithms()
        resources = store.computer_resources()
        runners = store.list_runners()
        jobs = store.list_computer_jobs("", int(request.args.get("limit", "20")))
        return ok(view=build_computer_page_view(algorithms, resources, runners, jobs, worker_snapshot(), query=str(request.args.get("query") or "")))

    @bp.get("/api/runners")
    @bp.get("/api/computer/runners")
    def computer_runners():
        return ok(runners=store.list_runners())

    @bp.post("/api/computer/jobs")
    def create_computer_job():
        payload = request.get_json(silent=True) or {}
        try:
            return ok(job=store.create_computer_job(payload))
        except ValueError as exc:
            return error(str(exc), 400)

    @bp.get("/api/computer/jobs")
    def computer_jobs():
        status = str(request.args.get("status") or "")
        limit = int(request.args.get("limit", "50"))
        return ok(jobs=store.list_computer_jobs(status, limit))

    @bp.get("/api/computer/jobs/<path:job_id>")
    def computer_job_detail(job_id: str):
        job = store.get_computer_job(job_id)
        if not job:
            return error("计算任务不存在。", 404)
        return ok(job=job)

    @bp.get("/api/computer/jobs/<path:job_id>/result")
    def computer_job_result(job_id: str):
        try:
            return ok(**store.get_computer_job_result(job_id))
        except ValueError as exc:
            return error(str(exc), 404)

    @bp.post("/api/computer/jobs/<path:job_id>/run")
    def run_computer_job(job_id: str):
        try:
            return ok(job=store.run_computer_job(job_id))
        except ValueError as exc:
            return error(str(exc), 400)

    @bp.post("/api/computer/jobs/<path:job_id>/tick")
    def tick_computer_job(job_id: str):
        try:
            return ok(job=store.tick_computer_job(job_id))
        except ValueError as exc:
            return error(str(exc), 400)

    @bp.post("/api/computer/jobs/<path:job_id>/cancel")
    def cancel_computer_job(job_id: str):
        payload = request.get_json(silent=True) or {}
        try:
            return ok(job=store.cancel_computer_job(job_id, str(payload.get("reason") or "")))
        except ValueError as exc:
            return error(str(exc), 400)

    @bp.post("/api/computer/jobs/<path:job_id>/timeout")
    def timeout_computer_job(job_id: str):
        payload = request.get_json(silent=True) or {}
        try:
            return ok(job=store.timeout_computer_job(job_id, str(payload.get("reason") or "")))
        except ValueError as exc:
            return error(str(exc), 400)

    @bp.post("/api/computer/jobs/tick")
    def tick_computer_jobs():
        limit = int((request.get_json(silent=True) or {}).get("limit") or request.args.get("limit", "10"))
        return ok(**store.tick_computer_jobs(limit))

    @bp.post("/api/algorithms/<key>/infer")
    @bp.post("/api/computer/algorithms/<key>/infer")
    def infer_algorithm(key: str):
        payload = request.get_json(silent=True) or {}
        success, result = store.infer_algorithm(key, payload)
        if not success:
            return error(result.get("error", "算法服务未接入。"), 501)
        return ok(**result)
