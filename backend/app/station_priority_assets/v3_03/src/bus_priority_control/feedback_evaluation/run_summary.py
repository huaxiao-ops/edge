from __future__ import annotations

import json
from pathlib import Path


def write_run_summary(path: Path, summary: dict) -> None:
    md = ["# run_summary", ""]
    for key, value in summary.items():
        md.append(f"- {key}: {value}")
    path.with_suffix(".md").write_text("\n".join(md) + "\n", encoding="utf-8")
    path.with_suffix(".json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

