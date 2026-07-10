from __future__ import annotations

from pathlib import Path

from .control_context import ControllerConfig, load_controller_config


def load_control_task_config(path: str | Path) -> ControllerConfig:
    return load_controller_config(path)

