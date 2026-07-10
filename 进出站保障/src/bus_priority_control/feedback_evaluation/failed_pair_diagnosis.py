from __future__ import annotations

from pathlib import Path


def write_failed_pair_diagnosis(path: Path, theory_rows: list[dict]) -> None:
    lines = ["# failed_pair_diagnosis", ""]
    failed = [r for r in theory_rows if str(r.get("recovered_to_150_210", "")).lower() == "false"]
    if not failed:
        lines.append("No unrecovered pair with observed actual headway in this run.")
    for r in failed:
        lines.append(f"- {r['pair_id']}: actual={r.get('actual_headway_after_control_s')}, expected={r.get('expected_headway_after_control_s')}, source={r.get('difference_source')}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

