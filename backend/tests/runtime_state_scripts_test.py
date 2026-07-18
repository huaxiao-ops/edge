from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from scripts.capture_runtime_state import capture_from_api, capture_from_sqlite
from scripts.resume_runtime_tasks import summarize_start


class WorkspaceHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        payload = {
            "workspace": {
                "senseTasks": [
                    {"id": 22, "status": "running"},
                    {"id": 23, "status": "ready"},
                ],
                "controlTasks": [
                    {"id": 7, "status": "running"},
                    {"id": 8, "status": "error"},
                ],
            }
        }
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args: object) -> None:
        return


def run_tests() -> None:
    with tempfile.TemporaryDirectory(prefix="clawtlc-runtime-state-") as temp:
        db_path = Path(temp) / "legacy.sqlite3"
        source = sqlite3.connect(str(db_path))
        source.executescript(
            """
            CREATE TABLE sensor_tasks(id INTEGER PRIMARY KEY, status TEXT NOT NULL);
            CREATE TABLE control_tasks(id INTEGER PRIMARY KEY, status TEXT NOT NULL);
            INSERT INTO sensor_tasks VALUES (22, 'running'), (23, 'ready');
            INSERT INTO control_tasks VALUES (7, 'running'), (8, 'error');
            """
        )
        source.commit()
        source.close()
        expected = {"sensorTaskIds": [22], "controlTaskIds": [7]}
        assert capture_from_sqlite(str(db_path)) == expected
        assert summarize_start(
            22,
            {
                "task": {"id": 22, "status": "running"},
                "runtime": {
                    "status": "running",
                    "perceptionRunId": "perception-run-22",
                    "controlRunId": None,
                    "latestFrame": {"vehicles": [{"id": "omitted-from-report"}]},
                },
            },
        ) == {
            "taskId": 22,
            "ok": True,
            "status": "running",
            "controlRunId": None,
            "perceptionRunId": "perception-run-22",
        }

        server = ThreadingHTTPServer(("127.0.0.1", 0), WorkspaceHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            assert capture_from_api("http://127.0.0.1:%s" % server.server_port) == expected
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    run_tests()
    print("runtime state script tests passed")
