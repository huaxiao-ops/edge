from __future__ import annotations

from typing import Any, Optional

from flask import jsonify


def ok(payload: Any = None, **extra: Any):
    body = {"ok": True, **extra}
    if payload is not None:
        body["data"] = payload
    return jsonify(body)


def error(message: str, status: int = 400):
    return jsonify({"ok": False, "error": message}), status


def workspace_response(workspace: Optional[dict]):
    return jsonify({"ok": True, "workspace": workspace})
