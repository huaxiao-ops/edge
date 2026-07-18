from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path


def post(url: str) -> dict:
    request = urllib.request.Request(url, data=b"{}", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def summarize_start(task_id: int, response: dict) -> dict:
    task = response.get("task") or {}
    runtime = response.get("runtime") or {}
    return {
        "taskId": task_id,
        "ok": True,
        "status": task.get("status") or runtime.get("status"),
        "controlRunId": runtime.get("controlRunId"),
        "perceptionRunId": runtime.get("perceptionRunId"),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:5010")
    args = parser.parse_args()
    state = json.loads(Path(args.state).read_text(encoding="utf-8"))
    report = {"sensors": [], "controls": []}
    for task_id in state.get("sensorTaskIds") or []:
        try:
            result = post("%s/api/sensor/tasks/%s/start" % (args.base_url.rstrip("/"), task_id))
            report["sensors"].append(summarize_start(task_id, result))
        except (urllib.error.URLError, ValueError) as exc:
            report["sensors"].append({"taskId": task_id, "ok": False, "error": str(exc)})
    if state.get("sensorTaskIds"):
        time.sleep(6)
    for task_id in state.get("controlTaskIds") or []:
        try:
            result = post("%s/api/controller/tasks/%s/start" % (args.base_url.rstrip("/"), task_id))
            report["controls"].append(summarize_start(task_id, result))
        except (urllib.error.URLError, ValueError) as exc:
            report["controls"].append({"taskId": task_id, "ok": False, "error": str(exc)})
    print(json.dumps(report, ensure_ascii=False))
    return 0 if all(item["ok"] for group in report.values() for item in group) else 1


if __name__ == "__main__":
    raise SystemExit(main())
