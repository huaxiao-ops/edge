from __future__ import annotations

import csv
import shutil
from pathlib import Path
from typing import Any

import yaml

from perception_state.adapters import SumoPerceptionAdapter
from perception_state.table_interface import CsvPerceptionResultReader, CsvPerceptionTableWriter
from perception_state.table_interface.perception_table_samples import write_sample_tables

from bus_priority_control.eta_prediction import PredictionConfig
from bus_priority_control.executors import create_executor
from bus_priority_control.feedback_evaluation.failed_pair_diagnosis import write_failed_pair_diagnosis
from bus_priority_control.feedback_evaluation.pair_recovery_summary import summarize_recovery
from bus_priority_control.feedback_evaluation.run_summary import write_run_summary
from bus_priority_control.feedback_evaluation.signal_speed_explanation import write_signal_speed_explanation
from bus_priority_control.feedback_evaluation.theory_vs_actual import build_theory_actual_rows
from bus_priority_control.input_context import build_control_context, load_controller_config

from .online_loop import OnlineLoop
from .run_outputs import CsvLog, create_run_dir


PACKAGE_ROOT = Path(__file__).resolve().parents[3]


def _load_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _open_logs(run_dir: Path) -> dict[str, CsvLog]:
    return {
        "perception": CsvLog(run_dir / "perception_state_log.csv", ["sim_time_s", "bus_id", "is_loaded", "stage", "edge_id", "lane_id", "position_m", "speed_mps", "distance_to_upstream_stop_m", "distance_to_stopline_m", "distance_to_downstream_stop_m", "source"]),
        "eta": CsvLog(run_dir / "eta_prediction_log.csv", ["sim_time_s", "bus_id", "eta_upstream_stop_arrival_s", "eta_upstream_stop_departure_s", "eta_stopline_s", "eta_clearance_s", "eta_j9_downstream_stop_s", "route_time_to_upstream_s", "route_time_to_stopline_s", "estimated_crossing_time_s", "route_time_clearance_to_downstream_s", "station_time_s", "signal_time_s", "queue_time_s", "effective_speed_mps", "effective_speed_source", "confidence_level", "confidence_reasons", "missing_inputs", "prediction_source", "notes"]),
        "headway": CsvLog(run_dir / "headway_classification_log.csv", ["sim_time_s", "pair_id", "front_bus_id", "rear_bus_id", "front_reference_time_s", "front_reference_source", "rear_eta_s", "predicted_headway_s", "predicted_status", "status_change_reason", "headway_margin_to_threshold_s", "near_threshold", "classification_stable_duration_s", "classification_flip_count", "prediction_confidence", "confidence_reasons", "instability_reasons", "missing_inputs"]),
        "signal": CsvLog(run_dir / "signal_window_log.csv", ["sim_time_s", "pair_id", "bus_id", "nominal_green_end_s", "eta_clearance_no_extension_s", "can_clear_without_extension", "delta_green_requested_s", "delta_green_fixed_s", "max_extension_available_s", "next_phase_reducible_s", "predicted_executable_extension_s", "extended_green_end_s", "eta_clearance_with_extension_s", "can_clear_with_extension", "clearance_margin_s", "clearance_margin_category", "request_deadline_s", "countdown_active", "theoretical_request", "request_reason", "signal_transition_model", "supply_source", "action_type", "control_action_issued", "actual_action"]),
        "candidate": CsvLog(run_dir / "controller_candidate_log.csv", ["sim_time_s", "pair_id", "front_bus_id", "rear_bus_id", "rear_stage", "predicted_status", "predicted_headway_s", "candidate_action", "candidate_feasible", "feasible_range", "selected_value", "selected_speed_mps", "expected_headway_after_s", "objective_value", "objective_terms", "reason", "extra"]),
        "decision": CsvLog(run_dir / "controller_decision_log.csv", ["sim_time_s", "pair_id", "front_bus_id", "rear_bus_id", "predicted_status", "predicted_headway_s", "stable_duration_s", "flip_count", "chosen_action", "issue_command", "control_value", "speed_mps", "expected_headway_after_s", "objective_value", "decision_reason", "memory_locked"]),
        "command": CsvLog(run_dir / "control_command_log.csv", ["command_id", "control_task_id", "timestamp", "bus_id", "pair_id", "command_type", "duration_s", "target_speed_mps", "target_intersection_id", "target_phase_id", "requested_extension_s", "reason", "expected_effect", "source_decision_id", "execution_status"]),
        "execution": CsvLog(run_dir / "control_execution_log.csv", ["sim_time_s", "bus_id", "pair_id", "command_type", "source_decision_id", "execution_status", "actual_action", "executed_value", "executed_speed_mps", "executed_extension_s", "reject_reason", "protocol_feedback_status"]),
        "feedback": CsvLog(run_dir / "control_feedback_log.csv", ["feedback_id", "command_id", "timestamp", "executor_type", "accepted_flag", "rejected_reason", "actual_start_time_s", "actual_duration_s", "actual_speed_mps", "executed_extension_s", "feedback_status"]),
        "signal_supply": CsvLog(run_dir / "signal_supply_log.csv", ["sim_time_s", "cycle_sequence", "current_phase", "signal_supply_state", "event_type", "requested_extension_s", "executed_extension_s", "pending_recovery_s", "phase_reduction_s", "base_phase_duration_s", "applied_phase_duration_s", "cycle_length_s", "feedback_status", "reason"]),
    }


def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _normalize_input_mode(input_mode: str, root_config: dict[str, Any]) -> str:
    aliases = (root_config.get("input_modes") or {}).get("aliases") or {"sumo_online": "sumo_online_table_loop"}
    return aliases.get(input_mode, input_mode)


def _timestamp_range(reader: CsvPerceptionResultReader) -> tuple[float | str, float | str]:
    values = [
        float(row["timestamp"])
        for row in reader.tables.get("perceived_motion_state", [])
        if row.get("timestamp") not in {None, ""}
    ]
    if not values:
        return "", ""
    return min(values), max(values)


def _signal_supply_settled(executor: Any) -> bool:
    state = getattr(executor, "signal_supply_state", "NORMAL")
    debt = float(getattr(executor, "pending_recovery_s", 0.0) or 0.0)
    return state == "NORMAL" and debt <= 0.0


def run_integrated(input_mode: str, dry_run: bool, max_steps: int | None = None, output_dir: str | Path | None = None, config_path: str | Path | None = None) -> Path:
    root_config = _load_yaml(Path(config_path) if config_path else PACKAGE_ROOT / "config" / "v3_03_integrated_config.yaml")
    requested_input_mode = input_mode
    input_mode = _normalize_input_mode(input_mode, root_config)
    if input_mode not in {"sumo_online_table_loop", "table_replay"}:
        raise ValueError(f"Unsupported input_mode: {requested_input_mode}")

    perception_cfg = root_config.get("perception_tables", {}) or {}
    table_dir_name = perception_cfg.get("table_dir_name", "perception_tables")
    freshness_threshold_s = float(perception_cfg.get("freshness_threshold_s", 2.0))
    timestamp_policy = perception_cfg.get("timestamp_policy", "latest_not_after_current")

    ctrl_cfg = load_controller_config(PACKAGE_ROOT / "config" / "control_model_params.yaml")
    if max_steps is not None:
        ctrl_cfg.max_steps = int(max_steps)
    pred_cfg = PredictionConfig(
        on_time_min_s=ctrl_cfg.on_time_min_s,
        on_time_max_s=ctrl_cfg.on_time_max_s,
        planned_headway_s=ctrl_cfg.target_headway_s,
        delta_green_fixed_s=ctrl_cfg.fixed_extension_s,
        green_countdown_s=ctrl_cfg.green_countdown_no_request_s,
        request_lead_time_s=ctrl_cfg.request_lead_min_s,
        signal_transition_model=ctrl_cfg.signal_transition_model,
        max_extension_available_s=ctrl_cfg.max_extension_s,
        next_phase_reducible_s=ctrl_cfg.downstream_phase_reducible_s,
    )
    run_dir = create_run_dir(Path(output_dir) if output_dir else PACKAGE_ROOT / "runs", prefix=f"{input_mode}_")
    logs = _open_logs(run_dir)
    signal_memory = None
    executor_mode = "dry_run" if dry_run else root_config.get("executor_mode", "dry_run")
    executor = create_executor(
        executor_mode,
        sumo_tools=Path(root_config.get("sumo_tools", r"C:\lyb\sumo\tools")),
        sumo_stop_id=ctrl_cfg.sumo_stop_id,
        signal_memory=signal_memory,
        signal_supply_config={
            "fixed_extension_s": ctrl_cfg.fixed_extension_s,
            "countdown_no_request_s": ctrl_cfg.green_countdown_no_request_s,
            "request_lead_max_s": ctrl_cfg.request_lead_max_s,
            "intersection_id": ctrl_cfg.sumo_junction_id,
            "compensation_phase_ids": ctrl_cfg.compensation_phase_ids,
            "compensation_reduction_s": ctrl_cfg.compensation_reduction_s,
            "base_phase_durations_s": ctrl_cfg.base_phase_durations_s,
        },
    )

    adapter = None
    table_writer: CsvPerceptionTableWriter | None = None
    if input_mode == "sumo_online_table_loop":
        perception_table_dir = run_dir / table_dir_name
        table_writer = CsvPerceptionTableWriter(
            perception_table_dir,
            route_id=ctrl_cfg.route_id,
            direction_id=ctrl_cfg.direction_id,
            priority_phase_id=ctrl_cfg.field_phase_id,
        )
        reader = CsvPerceptionResultReader(perception_table_dir, freshness_threshold_s=freshness_threshold_s, timestamp_policy=timestamp_policy)
        source_scene = PACKAGE_ROOT / "examples" / "sumo_scene"
        run_scene_copy = run_dir / "sumo_scene_copy"
        adapter = SumoPerceptionAdapter(source_scene, run_scene_copy)
        adapter.prepare_run_copy()
        adapter.load_static_network()
        target_bus_ids = adapter.target_ids
        adapter.start(run_dir / "sumo_run.log")
    else:
        perception_table_dir = PACKAGE_ROOT / "examples" / "perception_tables"
        if not any(perception_table_dir.glob("*.csv")):
            write_sample_tables(perception_table_dir)
        reader = CsvPerceptionResultReader(perception_table_dir, freshness_threshold_s=freshness_threshold_s, timestamp_policy=timestamp_policy)
        target_bus_ids = reader.target_bus_ids()
        replay_timestamps = reader.available_timestamps()

    loop = OnlineLoop(target_bus_ids, ctrl_cfg, pred_cfg, executor, logs)
    steps = 0
    error: str | None = None
    try:
        if input_mode == "sumo_online_table_loop":
            while steps < ctrl_cfg.max_steps:
                raw_snapshot = adapter.step()
                if raw_snapshot is None:
                    break
                sim_time = float(raw_snapshot["sim_time_s"])
                executor.apply_signal_debt_if_possible(sim_time, raw_snapshot.get("signal"))
                assert table_writer is not None
                table_writer.write_snapshot(sim_time, raw_snapshot)
                perception_frame = reader.read_latest(sim_time, target_bus_ids=target_bus_ids)
                control_context = build_control_context(
                    perception_frame,
                    target_bus_ids=target_bus_ids,
                    metadata={"input_mode": input_mode, "perception_table_dir": str(perception_table_dir), "external_source": "sumo_traci"},
                )
                loop.process_control_context(control_context)
                for event in executor.drain_signal_supply_events() if hasattr(executor, "drain_signal_supply_events") else []:
                    logs["signal_supply"].write(event)
                steps += 1
                if getattr(adapter, "all_downstream_arrived")() and _signal_supply_settled(executor):
                    break
        else:
            for sim_time in replay_timestamps[: ctrl_cfg.max_steps]:
                perception_frame = reader.read_latest(sim_time, target_bus_ids=target_bus_ids)
                control_context = build_control_context(
                    perception_frame,
                    target_bus_ids=target_bus_ids,
                    metadata={"input_mode": input_mode, "perception_table_dir": str(perception_table_dir), "external_source": "existing_perception_tables"},
                )
                loop.process_control_context(control_context)
                steps += 1
    except Exception as exc:
        error = repr(exc)
    finally:
        if input_mode == "sumo_online_table_loop" and adapter is not None:
            try:
                adapter.close()
            except Exception:
                pass
        for log in logs.values():
            log.close()

    theory_rows = build_theory_actual_rows(loop.pair_records, ctrl_cfg)
    _write_csv(run_dir / "theory_vs_actual.csv", theory_rows)
    _write_csv(run_dir / "pair_recovery_summary.csv", theory_rows)
    write_failed_pair_diagnosis(run_dir / "failed_pair_diagnosis.md", theory_rows)
    write_signal_speed_explanation(run_dir / "signal_speed_explanation.md")
    recovery = summarize_recovery(theory_rows)
    signal_supply_summary = executor.signal_supply_summary() if hasattr(executor, "signal_supply_summary") else {}
    ts_min, ts_max = _timestamp_range(reader)
    summary = {
        "requested_input_mode": requested_input_mode,
        "input_mode": input_mode,
        "executor_mode": executor_mode,
        "dry_run": dry_run,
        "steps": steps,
        "target_bus_count": len(target_bus_ids),
        "pair_count": max(len(target_bus_ids) - 1, 0),
        "control_command_row_count": loop.control_command_row_count,
        "command_count": loop.command_count,
        "non_monitor_command_count": loop.non_monitor_count,
        "recovered_pair_count": recovery["recovered_pair_count"],
        "perception_table_dir": str(perception_table_dir),
        "perception_table_written_row_count": sum(table_writer.rows_written.values()) if table_writer else 0,
        "perception_table_loaded_row_count": sum(reader.rows_loaded_by_table.values()),
        "perception_table_selected_row_count": sum(reader.rows_selected_by_table.values()),
        "perception_table_timestamp_min_s": ts_min,
        "perception_table_timestamp_max_s": ts_max,
        "perception_table_reader_calls": reader.read_calls,
        "target_teleport_count": len(getattr(adapter, "target_teleports", [])) if adapter is not None else "",
        "background_teleport_count": getattr(adapter, "background_teleports", "") if adapter is not None else "",
        "run_dir": str(run_dir),
        "error": error or "",
        "constraints": "five_eta;150_210;target_180;fixed_green_8s;speed<=40kmh;no_red_cut;no_lane_advice;no_phase_skip",
        **signal_supply_summary,
    }
    write_run_summary(run_dir / "run_summary", summary)
    if input_mode == "table_replay":
        shutil.copy2(run_dir / "run_summary.md", run_dir / "table_replay_dryrun_summary.md")
    return run_dir
