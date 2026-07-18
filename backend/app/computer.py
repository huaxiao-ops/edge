from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Dict, List


def algorithm_domain_label(domain: str) -> str:
    return {"sense": "感知", "control": "控制", "computer": "计算"}.get(str(domain or ""), "算法")


def runner_manifest_for_algorithm(algorithm: Dict[str, Any]) -> Dict[str, Any]:
    implementation = str(algorithm.get("implementation") or "")
    domain = str(algorithm.get("domain") or "sense")
    runner_mode = str(algorithm.get("runnerMode") or "")
    status = str(algorithm.get("status") or "degraded")
    return {
        "key": algorithm["key"],
        "name": algorithm["name"],
        "kind": "control" if domain == "control" else "perception" if domain == "sense" else "batch",
        "algorithmKey": algorithm["key"],
        "status": status,
        "implementation": implementation,
        "runnerMode": runner_mode,
        "version": algorithm.get("version") or "",
        "health": algorithm.get("health") or {},
        "taskTypes": algorithm.get("taskTypes") or [],
        "resultContracts": algorithm.get("resultContracts") or [],
        "dataRequirements": algorithm.get("dataRequirements") or [],
        "targets": algorithm.get("targets") or [],
        "outputs": algorithm.get("outputs") or [],
        "permissions": algorithm.get("permissions") or {},
        "action": {
            "kind": "create-sensor-task"
            if runner_mode == "sensor-stream"
            else "create-control-task"
            if runner_mode == "control-stream"
            else "run-batch",
            "enabled": status == "available",
        },
        "paramsHint": {
            "input": algorithm.get("input") or "",
            "target": algorithm.get("target") or "",
            "output": algorithm.get("output") or "",
            "metric": algorithm.get("metric") or "",
            "runtime": runner_mode,
        },
    }


def build_runner_registry(algorithms: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [runner_manifest_for_algorithm(algorithm) for algorithm in algorithms]


def worker_label(worker: Dict[str, Any]) -> str:
    if worker.get("enabled"):
        return "运行中" if worker.get("running") else "已启用"
    return "未启用"


def build_computer_page_view(
    algorithms: List[Dict[str, Any]],
    resources: List[Dict[str, Any]],
    runners: List[Dict[str, Any]],
    jobs: List[Dict[str, Any]],
    worker: Dict[str, Any],
    query: str = "",
) -> Dict[str, Any]:
    normalized_query = str(query or "").strip().lower()
    sense_algorithms = [item for item in algorithms if item.get("domain") == "sense"]
    control_algorithms = [item for item in algorithms if item.get("domain") == "control"]
    connected_algorithms = [item for item in algorithms if item.get("status") == "available"]
    online_resources = [item for item in resources if item.get("status") == "online"]
    available_runners = [item for item in runners if item.get("status") == "available"]
    catalog_keys = {str(item.get("key") or "") for item in algorithms}
    visible_jobs = [item for item in jobs if str(item.get("algorithmKey") or "") in catalog_keys]
    active_jobs = [item for item in visible_jobs if item.get("status") in {"queued", "running"}]
    label = worker_label(worker)
    algorithm_rows = [
        {
            **algorithm,
            "domainLabel": algorithm_domain_label(str(algorithm.get("domain") or "")),
            "summary": "%s · %s -> %s"
            % (
                algorithm_domain_label(str(algorithm.get("domain") or "")),
                algorithm.get("input") or "",
                algorithm.get("output") or "",
            ),
            "detail": "%s · %s · v%s"
            % (algorithm.get("metric") or "-", algorithm.get("status") or "-", algorithm.get("version") or "-"),
            "integrationMode": (
                "内置兼容"
                if bool(((algorithm.get("runner") or {}).get("legacyStoreAccess")))
                else "SDK 模式"
            ),
            "contractSummary": {
                "data": [
                    str(item.get("label") or item.get("contract") or "")
                    for item in algorithm.get("dataRequirements") or []
                    if isinstance(item, dict)
                ],
                "targets": [
                    str(item.get("label") or item.get("entityType") or "")
                    for item in algorithm.get("targets") or []
                    if isinstance(item, dict)
                ],
                "outputs": [
                    str(item.get("label") or item.get("contract") or "")
                    for item in algorithm.get("outputs") or []
                    if isinstance(item, dict)
                ],
                "commands": [
                    str(item)
                    for item in ((algorithm.get("permissions") or {}).get("commandKinds") or [])
                    if str(item)
                ],
            },
        }
        for algorithm in algorithms
    ]
    resource_rows = [
        {
            **resource,
            "summary": resource.get("detail") or "",
            "detail": "%s · %s/%s"
            % (resource.get("status") or "-", resource.get("used") or 0, resource.get("capacity") or 0),
        }
        for resource in resources
    ]
    runner_rows = [
        {
            **runner,
            "kindLabel": (
                "感知 Runner"
                if runner.get("kind") == "perception"
                else "控制 Runner"
                if runner.get("kind") == "control"
                else "批处理 Runner"
            ),
            "summary": "%s · %s"
            % (
                (
                    "感知 Runner"
                    if runner.get("kind") == "perception"
                    else "控制 Runner"
                    if runner.get("kind") == "control"
                    else "批处理 Runner"
                ),
                ((runner.get("paramsHint") or {}).get("input")) or "",
            ),
            "detail": "%s · %s" % (runner.get("status") or "-", runner.get("implementation") or "-"),
        }
        for runner in runners
    ]
    job_rows = [
        {
            **job,
            "title": ((job.get("algorithm") or {}).get("name")) or job.get("algorithmKey") or job.get("runnerKey") or "Computer Job",
            "summary": job.get("message") or ((job.get("result") or {}).get("summary")) or "等待 Computer runtime 调度",
            "detail": "%s · %s" % (job.get("status") or "-", job.get("jobId") or "-"),
        }
        for job in visible_jobs
    ]
    if normalized_query:
        algorithm_rows = [row for row in algorithm_rows if _row_matches(row, normalized_query, ["name", "domainLabel", "summary", "detail", "implementation"])]
        resource_rows = [row for row in resource_rows if _row_matches(row, normalized_query, ["name", "summary", "detail", "status", "type"])]
        runner_rows = [row for row in runner_rows if _row_matches(row, normalized_query, ["name", "kindLabel", "summary", "detail", "implementation"])]
        job_rows = [row for row in job_rows if _row_matches(row, normalized_query, ["title", "summary", "detail", "status", "jobId"])]
    return {
        "query": normalized_query,
        "totals": {
            "algorithms": len(algorithms),
            "resources": len(resources),
            "runners": len(runners),
            "jobs": len(visible_jobs),
        },
        "filtered": {
            "algorithms": len(algorithm_rows),
            "resources": len(resource_rows),
            "runners": len(runner_rows),
            "jobs": len(job_rows),
        },
        "stage": {
            "moduleLabel": "E-computer",
            "title": "算法模块",
            "note": "算法注册、能力、资源和执行入口由后端 Computer 模块统一管理。",
            "badges": [
                "算法 %s" % len(algorithms),
                "在线资源 %s" % len(online_resources),
                "任务 %s" % len(visible_jobs),
                "Worker %s" % label,
            ],
            "statusTitle": "算法注册表",
            "statusSummary": "感知 %s 个 · 控制 %s 个 · 可接入 %s 个"
            % (len(sense_algorithms), len(control_algorithms), len(connected_algorithms)),
            "footerItems": [
                "模块 E-computer",
                "注册表 %s" % len(algorithms),
                "活跃任务 %s" % len(active_jobs),
                "Worker %s" % label,
            ],
        },
        "metrics": [
            {"key": "onlineResources", "label": "在线资源", "value": str(len(online_resources))},
            {"key": "availableRunners", "label": "可用 Runner", "value": str(len(available_runners))},
            {"key": "worker", "label": "Worker", "value": label},
        ],
        "worker": {
            "title": "Computer Worker",
            "detail": "轮询间隔 %ss · 批量 %s" % (worker.get("intervalSeconds") or "-", worker.get("batchLimit") or "-")
            if worker.get("enabled")
            else "后端自动推进未启用",
            "note": worker.get("lastError") or "最近推进 %s 项" % (((worker.get("lastTick") or {}).get("count")) or 0),
            "label": label,
            "raw": worker,
        },
        "algorithms": algorithm_rows,
        "resources": resource_rows,
        "runners": runner_rows,
        "jobs": job_rows,
        "emptyAlgorithmText": "未找到匹配的算法" if normalized_query else "暂无算法",
        "emptyRuntimeText": "未找到匹配的接入状态" if normalized_query else "暂无接入状态",
    }


def _row_matches(row: Dict[str, Any], query: str, keys: List[str]) -> bool:
    return any(query in str(row.get(key) or "").lower() for key in keys)


def initial_job_result(algorithm: Dict[str, Any], status: str) -> Dict[str, Any]:
    if status in {"failed", "rejected"}:
        return {
            "ok": False,
            "summary": "算法服务未接入。",
            "artifacts": [],
        }
    return {
        "ok": True,
        "summary": "任务已进入 Computer 队列，等待 runner 调度。",
        "artifacts": [],
        "runner": {
            "key": algorithm.get("key"),
            "name": algorithm.get("name"),
            "implementation": algorithm.get("implementation"),
        },
    }


def started_job_result() -> Dict[str, Any]:
    return {
        "ok": True,
        "summary": "Computer runner 已启动。",
        "artifacts": [],
        "progress": {"current": 0, "total": 1},
    }


def execute_runner(job: Dict[str, Any], algorithm: Dict[str, Any]) -> Dict[str, Any]:
    params = job.get("params") if isinstance(job.get("params"), dict) else {}
    implementation = str(algorithm.get("implementation") or "")
    endpoint = _http_endpoint(implementation, params)
    if endpoint:
        return _execute_http_runner(job, algorithm, endpoint, params)
    return {
        "ok": False,
        "summary": "%s 没有可执行的批处理适配器。" % (algorithm.get("name") or job.get("runnerKey")),
        "artifacts": [],
        "progress": {"current": 0, "total": 1},
        "runner": {
            "key": job.get("runnerKey"),
            "name": algorithm.get("name"),
            "implementation": implementation,
        },
    }


def _http_endpoint(implementation: str, params: Dict[str, Any]) -> str:
    if implementation.startswith("http://") or implementation.startswith("https://"):
        return implementation
    endpoint = str(params.get("endpoint") or params.get("url") or "").strip()
    if implementation in {"http", "http_adapter", "external_http"} and endpoint:
        return endpoint
    return ""


def _execute_http_runner(job: Dict[str, Any], algorithm: Dict[str, Any], endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
    payload = {
        "jobId": job.get("jobId"),
        "runnerKey": job.get("runnerKey"),
        "algorithm": algorithm,
        "params": {key: value for key, value in params.items() if key not in {"endpoint", "url"}},
    }
    timeout = _request_timeout(params)
    try:
        request = urllib.request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            body = json.loads(raw) if raw else {}
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {
            "ok": False,
            "summary": "HTTP runner 调用失败：%s" % exc,
            "artifacts": [],
            "progress": {"current": 0, "total": 1},
            "runner": {
                "key": job.get("runnerKey"),
                "name": algorithm.get("name"),
                "implementation": "http",
                "endpoint": endpoint,
            },
        }

    result = {
        "ok": bool(body.get("ok", True)),
        "summary": str(body.get("summary") or body.get("message") or "HTTP runner 执行完成。"),
        "artifacts": body.get("artifacts") or [],
        "progress": body.get("progress") or {"current": 1, "total": 1},
        "runner": {
            "key": job.get("runnerKey"),
            "name": algorithm.get("name"),
            "implementation": "http",
            "endpoint": endpoint,
        },
        "response": body,
    }
    if isinstance(body.get("command"), dict):
        result["command"] = body["command"]
    if isinstance(body.get("policy"), dict):
        result["policy"] = body["policy"]
    return result


def _request_timeout(params: Dict[str, Any]) -> float:
    try:
        return max(0.5, min(float(params.get("timeoutSeconds") or 5), 30.0))
    except (TypeError, ValueError):
        return 5.0
