from __future__ import annotations

from bus_priority_control.headway_judgement.early_on_time_late_classifier import actual_status
from bus_priority_control.input_context import ControllerConfig


def build_theory_actual_rows(pair_records: dict[str, dict], cfg: ControllerConfig) -> list[dict]:
    rows = []
    for pair_id, rec in pair_records.items():
        actual = rec.get("actual_headway_after_control_s")
        expected = rec.get("expected_headway_after_control_s")
        rows.append({
            "pair_id": pair_id,
            "front_bus_id": rec.get("front_bus_id", ""),
            "rear_bus_id": rec.get("rear_bus_id", ""),
            "first_control_time_s": rec.get("first_control_time_s", ""),
            "first_control_action": rec.get("first_control_action", "monitor_only"),
            "baseline_headway_at_decision_s": rec.get("baseline_headway_at_decision_s", ""),
            "expected_headway_after_control_s": expected if expected is not None else "",
            "actual_headway_after_control_s": actual if actual is not None else "",
            "actual_status_after_control": actual_status(actual, cfg) if actual is not None else "",
            "theory_actual_error_s": (actual - expected) if actual is not None and expected is not None else "",
            "recovered_to_150_210": (cfg.on_time_min_s <= actual <= cfg.on_time_max_s) if actual is not None else "",
            "difference_source": "actual_matches_or_table_dryrun" if actual is not None else "actual_downstream_not_observed",
        })
    return rows

