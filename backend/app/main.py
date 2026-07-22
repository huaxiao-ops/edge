from __future__ import annotations

import os
from pathlib import Path

from flask import Flask

from .computer_worker import ComputerJobWorker
from .routes import create_api_blueprint
from .store import PlatformStore


def create_app() -> Flask:
    base_dir = Path(__file__).resolve().parents[1]
    repo_dir = base_dir.parent
    instance_dir = Path(os.environ.get("CLAWTLC_INSTANCE_DIR", base_dir / "instance")).resolve()
    static_root = Path(os.environ.get("CLAWTLC_STATIC_ROOT", repo_dir / "frontend" / "public")).resolve()
    upload_root = Path(os.environ.get("CLAWTLC_UPLOAD_ROOT", instance_dir / "uploads")).resolve()
    db_path = Path(os.environ.get("CLAWTLC_DB_PATH", instance_dir / "clawtlc.sqlite3")).resolve()

    app = Flask(__name__)
    store = PlatformStore(
        db_path=db_path,
        static_root=static_root,
        upload_root=upload_root,
        database_url=os.environ.get("CLAWTLC_DATABASE_URL", ""),
    )
    app.config["PLATFORM_STORE"] = store
    worker = _maybe_start_computer_worker(store)
    app.config["COMPUTER_WORKER"] = worker
    app.register_blueprint(create_api_blueprint(store))

    @app.after_request
    def add_cors_headers(response):
        response.headers["Access-Control-Allow-Origin"] = os.environ.get("CLAWTLC_CORS_ORIGIN", "*")
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        response.headers["Access-Control-Allow-Methods"] = "GET,POST,PATCH,DELETE,OPTIONS"
        return response

    @app.route("/", methods=["GET"])
    def root():
        return {"ok": True, "service": "clawtlc-platform-api"}

    return app


def _maybe_start_computer_worker(store: PlatformStore):
    if os.environ.get("CLAWTLC_PROCESS_ROLE", "monolith").strip().lower() not in {"api", "monolith"}:
        return None
    enabled = os.environ.get("CLAWTLC_COMPUTER_WORKER", "").strip().lower() in {"1", "true", "yes", "on"}
    if not enabled:
        return None
    interval = float(os.environ.get("CLAWTLC_COMPUTER_WORKER_INTERVAL", "1.0") or 1.0)
    limit = int(os.environ.get("CLAWTLC_COMPUTER_WORKER_LIMIT", "5") or 5)
    worker = ComputerJobWorker(store, interval_seconds=interval, batch_limit=limit)
    worker.start()
    return worker
