from __future__ import annotations

import argparse
import json
import sqlite3
import urllib.request
from pathlib import Path


def capture_from_sqlite(path: str) -> dict:
    source = sqlite3.connect("file:%s?mode=ro" % Path(path).resolve().as_posix(), uri=True)
    source.row_factory = sqlite3.Row
    try:
        return {
            "sensorTaskIds": [
                int(row["id"])
                for row in source.execute("SELECT id FROM sensor_tasks WHERE status IN ('running', 'queued') ORDER BY id")
            ],
            "controlTaskIds": [
                int(row["id"])
                for row in source.execute("SELECT id FROM control_tasks WHERE status IN ('running', 'queued') ORDER BY id")
            ],
        }
    finally:
        source.close()


def capture_from_api(base_url: str) -> dict:
    url = "%s/api/monitor/workspace" % base_url.rstrip("/")
    with urllib.request.urlopen(url, timeout=15) as response:
        payload = json.loads(response.read().decode("utf-8"))
    workspace = payload.get("workspace") if isinstance(payload.get("workspace"), dict) else payload
    return {
        "sensorTaskIds": [
            int(task["id"])
            for task in workspace.get("senseTasks") or []
            if isinstance(task, dict) and str(task.get("status") or "") in {"running", "queued"}
        ],
        "controlTaskIds": [
            int(task["id"])
            for task in workspace.get("controlTasks") or []
            if isinstance(task, dict) and str(task.get("status") or "") in {"running", "queued"}
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--sqlite")
    source.add_argument("--base-url")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    payload = capture_from_api(args.base_url) if args.base_url else capture_from_sqlite(args.sqlite)
    Path(args.output).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
