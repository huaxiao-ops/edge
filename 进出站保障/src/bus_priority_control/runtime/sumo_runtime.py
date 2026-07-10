from __future__ import annotations

from pathlib import Path

from .integrated_runtime import run_integrated


def run_sumo_online(dry_run: bool = False, max_steps: int | None = None, output_dir: str | Path | None = None) -> Path:
    return run_integrated("sumo_online_table_loop", dry_run=dry_run, max_steps=max_steps, output_dir=output_dir)
