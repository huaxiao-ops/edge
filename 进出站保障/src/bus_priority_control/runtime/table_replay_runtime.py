from __future__ import annotations

from pathlib import Path

from .integrated_runtime import run_integrated


def run_table_replay(dry_run: bool = True, max_steps: int | None = None, output_dir: str | Path | None = None) -> Path:
    return run_integrated("table_replay", dry_run=dry_run, max_steps=max_steps, output_dir=output_dir)

