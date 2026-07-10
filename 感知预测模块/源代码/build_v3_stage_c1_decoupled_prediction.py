from __future__ import annotations

import csv
import hashlib
import json
import math
import shutil
import statistics
import sys
import textwrap
from collections import defaultdict
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Iterable

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from adapters.csv_replay_input_adapter import CsvReplayInputAdapter
from adapters.sumo_dispatch_plan_adapter import SumoDispatchPlanAdapter
from adapters.sumo_input_adapter import SumoInputAdapter
from core.config import default_config, write_config_yaml
from core.headway_classifier import actual_status, classify_pair
from core.models import DataQuality, LaneState, SignalState, VehicleState
from core.prediction_core import estimate_queue_wait, predict_vehicle
from core.signal_scenario_predictor import predict_signal_scenario


STAGE2 = ROOT / "outputs" / "阶段成果" / "第二阶段"
OUT = STAGE2 / "v3_01_在线感知ETA预测与headway判别"
RUN_COPY = HERE / "run_baseline_copy"
DIRS = {
    "review": OUT / "00_review_pack",
    "formula": OUT / "01_formula_and_parameter_spec",
    "schema": OUT / "02_canonical_data_model",
    "core": OUT / "03_prediction_core",
    "adapters": OUT / "04_input_adapters",
    "signal": OUT / "05_signal_scenario_model",
    "dispatch": OUT / "06_dispatch_plan_interface",
    "sumo": OUT / "07_sumo_online_run",
    "replay": OUT / "08_csv_replay_run",
    "accuracy": OUT / "09_accuracy_and_equivalence",
    "reports": OUT / "10_reports",
    "package": OUT / "感知预测模块",
    "old": OUT / "旧版本",
}
PACKAGE_DIRS = {
    "source": DIRS["package"] / "源代码",
    "config": DIRS["package"] / "配置与接口",
    "examples": DIRS["package"] / "示例与验证",
}
HORIZONS = [60, 30, 20, 15, 12]


def ensure_dirs() -> None:
    for path in [OUT, *DIRS.values(), *PACKAGE_DIRS.values()]:
        path.mkdir(parents=True, exist_ok=True)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).strip() + "\n", encoding="utf-8")


def write_csv(path: Path, fields: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def jsonable(obj: Any) -> Any:
    if hasattr(obj, "__dataclass_fields__"):
        return {k: jsonable(v) for k, v in asdict(obj).items()}
    if isinstance(obj, dict):
        return {k: jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [jsonable(v) for v in obj]
    return obj


def dump_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(jsonable(row), ensure_ascii=False, sort_keys=True) + "\n")


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def fmt_num(value: Any, nd: int = 6) -> str:
    if value is None:
        return ""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    if math.isnan(v):
        return ""
    return f"{v:.{nd}f}"


def mean_abs(errors: list[float]) -> float | None:
    return statistics.mean(abs(e) for e in errors) if errors else None


def rmse(errors: list[float]) -> float | None:
    return math.sqrt(statistics.mean(e * e for e in errors)) if errors else None


def safe_rate(num: int, den: int) -> str:
    return "N/A" if den == 0 else f"{num / den:.6f}"


def find_release_baseline() -> Path:
    direct = STAGE2 / "v3_统一基础仿真场景与交接包" / "09_打包发布" / "仿真基线"
    if direct.exists():
        return direct
    matches = [p.parent.parent for p in STAGE2.rglob("03_8_5_12统一基础场景/v3_base_8_5_to_12.sumocfg")]
    matches = [m for m in matches if (m / "03_8_5_12统一基础场景" / "v3_base_8_5_to_12.sumocfg").exists()]
    if not matches:
        raise RuntimeError("Cannot find v3 release baseline.")
    return matches[0]


def make_theory_doc(cfg) -> None:
    write_text(
        DIRS["reports"] / "00_理论预期与实测对比报告.md",
        f"""
        # v3_stage_c.1 预测模块收口理论预期与实测对比报告

        ## 1. 修改前缺陷

        旧版 `SumoInputAdapter._vehicle_state()` 仅在 `stage == "at_upstream_stop"` 时令
        `station_remaining_s = max(30 - served_dwell, 0)`，车辆尚未进入上游虚拟站时
        `station_remaining_s = 0`。因此从 8.5 发车点开始预测 J9 停车线、J9 出清和
        J9 下游站 ETA 时，漏计了未来必然发生的 30s 基础停站。

        ## 2. 修改后停站理论值

        | 运行阶段 | `served_dwell_s` | `station_remaining_s` | 说明 |
        |---|---:|---:|---|
        | 尚未进入上游站 | 0 | {cfg.planned_base_dwell_s:.1f} | 将未来必然停站提前计入 ETA |
        | 已进入站点但未停满30秒 | `t - upstream_arrival_time` | `max(30 - served, 0)` | 只计剩余未服务停站 |
        | 已完成停站并离站 | 30 | 0 | 不再计入停站时间 |

        30s 基础停站只能计入一次：进站前作为未来停站计入，进站后改为剩余停站，离站后归零。

        ## 3. 修改后 ETA 构成

        对第一辆车从加载后开始：

        ```text
        eta_upstream_stop_arrival = t + distance_to_upstream_stop / v_eff
        eta_upstream_stop_departure = eta_upstream_stop_arrival + station_remaining
        eta_stopline = t + distance_to_stopline / v_eff
                       + station_remaining + queue_wait + signal_wait
        eta_clearance = eta_stopline
                       + (distance_stopline_to_clearance + vehicle_length + clearance_buffer) / v_eff
        eta_j9_downstream_stop = eta_clearance
                                + distance_clearance_to_downstream_stop / v_eff
        ```

        车辆尚未加载时仍只输出 `not_loaded`，不使用计划发车时刻虚构位置或 ETA。

        ## 4. 固定绿延供给理论结果

        本轮仍不控制信号，只计算反事实：

        ```text
        executable_extension =
          min(delta_green_requested_s,
              max_extension_available_s,
              next_phase_reducible_s)
        clearance_margin = nominal_green_end_s - eta_clearance_s
        ```

        | 供给结果 | 判据 | 请求结果 |
        |---|---|---|
        | 原绿灯即可出清 | `clearance_margin >= 0` | 不请求 |
        | 原绿灯不能出清但固定绿延后可出清 | `-executable_extension <= clearance_margin < 0` 且 pair 偏晚且未过截止 | 可理论请求 |
        | 固定绿延后仍不能出清 | `clearance_margin < -executable_extension` | 不请求，记录供给不足 |

        `request_lead_time_s={cfg.request_lead_time_s:.1f}`、`green_countdown_s={cfg.green_countdown_s:.1f}`、
        `delta_green_fixed_s={cfg.delta_green_fixed_s:.1f}` 都是配置参数。

        ## 5. 本轮验收标准

        - core 中 `import traci` 命中数为 0。
        - SUMO 在线输入与 CSV/JSONL 回放使用同一 canonical 输入时关键输出等价。
        - 20/20 目标公交到达 J9 下游站，目标公交 teleport=0。
        - 全部实际动作 `monitor_only`，`control_action_issued=false`。
        - 输出上游站到站/离站、J9 停车线、J9 出清、J9 下游站四类 ETA。
        - 60/30/20/15/12s 提前量评价均由真实日志计算。
        - 没有样本的请求指标输出 `N/A` 和 `sample_count=0`。
        """,
    )


def snapshot_to_json(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "sim_time_s": snapshot["sim_time_s"],
        "vehicles": {k: jsonable(v) for k, v in snapshot["vehicles"].items()},
        "lanes": {k: jsonable(v) for k, v in snapshot["lanes"].items()},
        "signal": jsonable(snapshot["signal"]),
    }


PRED_FIELDS = [
    "event_id",
    "trace_id",
    "sim_time_s",
    "bus_id",
    "edge_id",
    "lane_id",
    "lane_position_m",
    "route_index",
    "stage",
    "speed_mps",
    "effective_speed_mps",
    "effective_speed_source",
    "distance_to_upstream_stop_m",
    "distance_to_stopline_m",
    "distance_stopline_to_clearance_m",
    "distance_clearance_to_downstream_stop_m",
    "eta_upstream_stop_arrival_s",
    "eta_upstream_stop_departure_s",
    "eta_stopline_s",
    "eta_clearance_s",
    "eta_j9_downstream_stop_s",
    "route_time_to_upstream_s",
    "route_time_to_stopline_s",
    "estimated_crossing_time_s",
    "route_time_clearance_to_downstream_s",
    "planned_base_dwell_s",
    "served_dwell_s",
    "station_time_s",
    "station_dwell_source",
    "station_dwell_stage",
    "queue_time_s",
    "queue_vehicle_count_ahead",
    "queue_length_ahead_m",
    "queue_observation_complete",
    "queue_source",
    "queue_confidence",
    "signal_time_s",
    "prediction_confidence",
    "confidence_reasons",
    "missing_inputs",
    "actual_upstream_arrival_s",
    "actual_upstream_departure_s",
    "actual_stopline_time_s",
    "actual_clearance_time_s",
    "actual_downstream_arrival_s",
    "data_quality",
]

HEAD_FIELDS = [
    "event_id",
    "trace_id",
    "sim_time_s",
    "pair_id",
    "front_bus_id",
    "rear_bus_id",
    "front_reference_time_s",
    "front_reference_source",
    "rear_eta_s",
    "predicted_headway_s",
    "predicted_status",
    "status_change_reason",
    "headway_margin_to_threshold_s",
    "near_threshold",
    "classification_stable_duration_s",
    "classification_flip_count",
    "prediction_confidence",
    "confidence_reasons",
    "instability_reasons",
    "missing_inputs",
]

SIGNAL_FIELDS = [
    "event_id",
    "trace_id",
    "sim_time_s",
    "pair_id",
    "bus_id",
    "nominal_green_end_s",
    "eta_clearance_no_extension_s",
    "clearance_margin_s",
    "clearance_margin_category",
    "can_clear_without_extension",
    "delta_green_requested_s",
    "delta_green_fixed_s",
    "max_extension_available_s",
    "next_phase_reducible_s",
    "predicted_executable_extension_s",
    "extended_green_end_s",
    "can_clear_with_extension",
    "request_deadline_s",
    "countdown_active",
    "theoretical_request",
    "request_reason",
    "signal_transition_model",
    "supply_source",
    "action_type",
    "control_action_issued",
    "actual_action",
]


def prediction_row(mode: str, v: VehicleState, p) -> dict[str, Any]:
    t = int(round(p.sim_time_s))
    return {
        "event_id": f"{mode}-PREDICT-{t}-{p.bus_id}",
        "trace_id": f"{mode}-{t}-{p.bus_id}",
        "sim_time_s": p.sim_time_s,
        "bus_id": p.bus_id,
        "edge_id": v.edge_id,
        "lane_id": v.lane_id,
        "lane_position_m": v.lane_position_m,
        "route_index": v.route_index,
        "stage": v.current_stage,
        "speed_mps": v.speed_mps,
        "effective_speed_mps": p.effective_speed_mps,
        "effective_speed_source": p.effective_speed_source,
        "distance_to_upstream_stop_m": v.distance_to_upstream_stop_m,
        "distance_to_stopline_m": v.distance_to_stopline_m,
        "distance_stopline_to_clearance_m": v.distance_stopline_to_clearance_m,
        "distance_clearance_to_downstream_stop_m": v.distance_clearance_to_downstream_stop_m,
        "eta_upstream_stop_arrival_s": p.eta_upstream_stop_arrival_s,
        "eta_upstream_stop_departure_s": p.eta_upstream_stop_departure_s,
        "eta_stopline_s": p.eta_stopline_s,
        "eta_clearance_s": p.eta_clearance_s,
        "eta_j9_downstream_stop_s": p.eta_j9_downstream_stop_s,
        "route_time_to_upstream_s": p.route_time_to_upstream_s,
        "route_time_to_stopline_s": p.route_time_to_stopline_s,
        "estimated_crossing_time_s": p.estimated_crossing_time_s,
        "route_time_clearance_to_downstream_s": p.route_time_clearance_to_downstream_s,
        "planned_base_dwell_s": p.planned_base_dwell_s,
        "served_dwell_s": p.served_dwell_s,
        "station_time_s": p.station_time_s,
        "station_dwell_source": p.station_dwell_source,
        "station_dwell_stage": p.station_dwell_stage,
        "queue_time_s": p.queue_time_s,
        "queue_vehicle_count_ahead": p.queue_vehicle_count_ahead,
        "queue_length_ahead_m": p.queue_length_ahead_m,
        "queue_observation_complete": p.queue_observation_complete,
        "queue_source": p.queue_source,
        "queue_confidence": p.queue_confidence,
        "signal_time_s": p.signal_time_s,
        "prediction_confidence": p.confidence_level,
        "confidence_reasons": "|".join(p.confidence_reasons),
        "missing_inputs": "|".join(p.missing_inputs),
        "actual_upstream_arrival_s": v.upstream_stop_arrival_time_s,
        "actual_upstream_departure_s": v.upstream_stop_departure_time_s,
        "actual_stopline_time_s": v.actual_stopline_time_s,
        "actual_clearance_time_s": v.actual_clearance_time_s,
        "actual_downstream_arrival_s": v.actual_downstream_arrival_s,
        "data_quality": json.dumps(jsonable(p.data_quality), ensure_ascii=False, sort_keys=True),
    }


def headway_row(mode: str, h) -> dict[str, Any]:
    t = int(round(h.sim_time_s))
    return {
        "event_id": f"{mode}-CLASSIFY-{t}-{h.pair_id}",
        "trace_id": f"{mode}-{t}-{h.pair_id}",
        **jsonable(h),
        "confidence_reasons": "|".join(h.confidence_reasons),
        "instability_reasons": "|".join(h.instability_reasons),
        "missing_inputs": "|".join(h.missing_inputs),
    }


def signal_row(mode: str, s) -> dict[str, Any]:
    t = int(round(s.sim_time_s))
    return {
        "event_id": f"{mode}-DECIDE-{t}-{s.pair_id}",
        "trace_id": f"{mode}-{t}-{s.pair_id}",
        **jsonable(s),
    }


def update_actuals(actuals: dict[str, dict[str, float]], vehicle: VehicleState) -> None:
    rec = actuals.setdefault(vehicle.bus_id, {})
    pairs = [
        ("upstream_arrival", vehicle.upstream_stop_arrival_time_s),
        ("upstream_departure", vehicle.upstream_stop_departure_time_s),
        ("stopline", vehicle.actual_stopline_time_s),
        ("clearance", vehicle.actual_clearance_time_s),
        ("downstream", vehicle.actual_downstream_arrival_s),
    ]
    for key, value in pairs:
        if value is not None:
            rec[key] = float(value)


def run_prediction_pipeline(
    snapshots: Iterable[dict[str, Any]],
    out_dir: Path,
    cfg,
    mode: str,
    write_stream: bool = False,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    prediction_rows: list[dict[str, Any]] = []
    headway_rows: list[dict[str, Any]] = []
    signal_rows: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    canonical_rows: list[dict[str, Any]] = []
    actuals: dict[str, dict[str, float]] = {}
    stability = defaultdict(lambda: {"status": None, "since": None, "flips": 0})

    for snapshot in snapshots:
        if write_stream:
            canonical_rows.append(snapshot_to_json(snapshot))
        sim_time = float(snapshot["sim_time_s"])
        vehicles: dict[str, VehicleState] = snapshot["vehicles"]
        lane = snapshot["lanes"].get("j9_approach")
        signal: SignalState = snapshot["signal"]
        target_ids = sorted(vehicles, key=lambda vid: vehicles[vid].sequence)
        preds = {}
        for vid in target_ids:
            vehicle = vehicles[vid]
            pred = predict_vehicle(vehicle, lane, signal, cfg)
            preds[vid] = pred
            update_actuals(actuals, vehicle)
            row = prediction_row(mode, vehicle, pred)
            prediction_rows.append(row)
            events.append(
                {
                    "event_id": row["event_id"],
                    "trace_id": row["trace_id"],
                    "event_type": "PREDICT",
                    "sim_time_s": sim_time,
                    "vehicle_id": vid,
                    "eta_upstream_stop_arrival_s": pred.eta_upstream_stop_arrival_s,
                    "eta_upstream_stop_departure_s": pred.eta_upstream_stop_departure_s,
                    "eta_stopline_s": pred.eta_stopline_s,
                    "eta_clearance_s": pred.eta_clearance_s,
                    "eta_j9_downstream_stop_s": pred.eta_j9_downstream_stop_s,
                    "station_time_s": pred.station_time_s,
                    "queue_time_s": pred.queue_time_s,
                    "signal_time_s": pred.signal_time_s,
                    "prediction_confidence": pred.confidence_level,
                    "missing_inputs": pred.missing_inputs,
                }
            )

        for i in range(len(target_ids) - 1):
            front_id = target_ids[i]
            rear_id = target_ids[i + 1]
            pair_id = f"pair_{i + 1:02d}"
            h = classify_pair(sim_time, pair_id, vehicles[front_id], vehicles[rear_id], preds[front_id], preds[rear_id], cfg)
            st = stability[pair_id]
            if st["status"] is None:
                st["status"] = h.predicted_status
                st["since"] = sim_time
            elif h.predicted_status != st["status"]:
                if h.predicted_status != "not_available" and st["status"] != "not_available":
                    st["flips"] += 1
                st["status"] = h.predicted_status
                st["since"] = sim_time
            stable_duration = None if st["since"] is None else sim_time - float(st["since"])
            instability = list(h.instability_reasons)
            if st["flips"] > 0:
                instability.append("status_has_flipped")
            if stable_duration is not None and stable_duration < 5 and h.predicted_status != "not_available":
                instability.append("short_stable_duration")
            h = replace(
                h,
                classification_stable_duration_s=stable_duration,
                classification_flip_count=int(st["flips"]),
                instability_reasons=sorted(set(instability)),
            )
            s = predict_signal_scenario(h, preds[rear_id], signal, cfg)
            hrow = headway_row(mode, h)
            srow = signal_row(mode, s)
            headway_rows.append(hrow)
            signal_rows.append(srow)
            events.append(
                {
                    "event_id": hrow["event_id"],
                    "trace_id": hrow["trace_id"],
                    "event_type": "CLASSIFY",
                    "sim_time_s": sim_time,
                    "pair_id": pair_id,
                    "front_reference_time_s": h.front_reference_time_s,
                    "rear_eta_s": h.rear_eta_s,
                    "predicted_headway_s": h.predicted_headway_s,
                    "predicted_status": h.predicted_status,
                    "classification_stable_duration_s": h.classification_stable_duration_s,
                    "classification_flip_count": h.classification_flip_count,
                    "prediction_confidence": h.prediction_confidence,
                }
            )
            events.append(
                {
                    "event_id": srow["event_id"],
                    "trace_id": srow["trace_id"],
                    "event_type": "DECIDE_MONITOR_ONLY",
                    "sim_time_s": sim_time,
                    "pair_id": pair_id,
                    "can_clear_without_extension": s.can_clear_without_extension,
                    "can_clear_with_extension": s.can_clear_with_extension,
                    "clearance_margin_s": s.clearance_margin_s,
                    "theoretical_request": s.theoretical_request,
                    "request_reason": s.request_reason,
                    "action_type": s.action_type,
                    "control_action_issued": s.control_action_issued,
                }
            )

    if write_stream:
        dump_jsonl(out_dir / "canonical_input_stream.jsonl", canonical_rows)
    dump_jsonl(out_dir / "prediction_output.jsonl", prediction_rows)
    write_csv(out_dir / "prediction_output.csv", PRED_FIELDS, prediction_rows)
    write_csv(out_dir / "headway_output.csv", HEAD_FIELDS, headway_rows)
    write_csv(out_dir / "signal_scenario_output.csv", SIGNAL_FIELDS, signal_rows)
    dump_jsonl(out_dir / "explainable_event_log.jsonl", events)
    write_text(
        out_dir / "run.log",
        f"""
        mode={mode}
        prediction_rows={len(prediction_rows)}
        headway_rows={len(headway_rows)}
        signal_rows={len(signal_rows)}
        action_type=monitor_only
        control_action_issued=false
        """,
    )
    return {
        "predictions": prediction_rows,
        "headways": headway_rows,
        "signals": signal_rows,
        "events": events,
        "actuals": actuals,
    }


def run_sumo_online(cfg) -> tuple[dict[str, Any], dict[str, Any]]:
    source = find_release_baseline()
    adapter = SumoInputAdapter(source, RUN_COPY)
    adapter.prepare_run_copy()
    log_path = DIRS["sumo"] / "sumo_traci_readonly_run.log"
    adapter.start(log_path)
    snapshots = []
    try:
        for _ in range(6000):
            snapshot = adapter.step()
            snapshots.append(snapshot)
            if adapter.all_downstream_arrived():
                break
    finally:
        adapter.close()
    result = run_prediction_pipeline(snapshots, DIRS["sumo"], cfg, mode="sumo", write_stream=True)
    runtime = {
        "source_scene_dir": str(source),
        "snapshot_count": len(snapshots),
        "target_bus_count": len(adapter.target_ids),
        "downstream_arrived": sum(1 for vid in adapter.target_ids if adapter.trackers[vid]["downstream_arrival_s"] is not None),
        "target_teleport_count": len(adapter.target_teleports),
        "background_teleport_count": adapter.background_teleports,
        "target_ids": adapter.target_ids,
    }
    write_text(
        DIRS["sumo"] / "run.log",
        f"""
        source_scene_dir={source}
        snapshot_count={runtime['snapshot_count']}
        target_bus_count={runtime['target_bus_count']}
        downstream_arrived={runtime['downstream_arrived']}
        target_teleport_count={runtime['target_teleport_count']}
        action_type=monitor_only
        control_action_issued=false
        traci_control_calls=0
        """,
    )
    return result, runtime


def run_replay(cfg) -> dict[str, Any]:
    adapter = CsvReplayInputAdapter(DIRS["sumo"] / "canonical_input_stream.jsonl")
    return run_prediction_pipeline(adapter.snapshots(), DIRS["replay"], cfg, mode="replay", write_stream=False)


def key_values(row: dict[str, Any], keys: list[str]) -> tuple:
    values = []
    for key in keys:
        value = row.get(key)
        if isinstance(value, float):
            values.append(round(value, 9))
        else:
            values.append(value)
    return tuple(values)


def compare_equivalence(sumo_result: dict[str, Any], replay_result: dict[str, Any]) -> dict[str, Any]:
    pred_keys = [
        "sim_time_s",
        "bus_id",
        "eta_upstream_stop_arrival_s",
        "eta_upstream_stop_departure_s",
        "eta_stopline_s",
        "eta_clearance_s",
        "eta_j9_downstream_stop_s",
        "station_time_s",
        "queue_time_s",
        "signal_time_s",
    ]
    head_keys = ["sim_time_s", "pair_id", "predicted_headway_s", "predicted_status"]
    sig_keys = ["sim_time_s", "pair_id", "theoretical_request", "request_reason", "clearance_margin_category"]
    details = []
    max_diff = 0.0
    compared = 0
    mismatches = 0
    for name, srows, rrows, keys in [
        ("prediction", sumo_result["predictions"], replay_result["predictions"], pred_keys),
        ("headway", sumo_result["headways"], replay_result["headways"], head_keys),
        ("signal", sumo_result["signals"], replay_result["signals"], sig_keys),
    ]:
        n = min(len(srows), len(rrows))
        for idx in range(n):
            s = srows[idx]
            r = rrows[idx]
            compared += 1
            local_diff = 0.0
            equal = True
            for key in keys:
                sv = s.get(key)
                rv = r.get(key)
                if isinstance(sv, (int, float)) or isinstance(rv, (int, float)):
                    if sv in ("", None) and rv in ("", None):
                        continue
                    try:
                        diff = abs(float(sv) - float(rv))
                    except (TypeError, ValueError):
                        diff = 0.0 if sv == rv else math.inf
                    local_diff = max(local_diff, diff)
                    if diff > 1e-6:
                        equal = False
                elif sv != rv:
                    equal = False
            max_diff = max(max_diff, local_diff)
            if not equal:
                mismatches += 1
                if len(details) < 100:
                    details.append({"table": name, "row_index": idx, "sumo": key_values(s, keys), "replay": key_values(r, keys)})
        if len(srows) != len(rrows):
            mismatches += abs(len(srows) - len(rrows))
            details.append({"table": name, "row_count_sumo": len(srows), "row_count_replay": len(rrows)})
    write_csv(
        DIRS["accuracy"] / "adapter_equivalence_detail.csv",
        ["table", "row_index", "sumo", "replay", "row_count_sumo", "row_count_replay"],
        details,
    )
    report = {
        "compared_rows": compared,
        "mismatches": mismatches,
        "max_abs_diff": max_diff,
        "classification_consistent": mismatches == 0,
        "theoretical_request_consistent": mismatches == 0,
    }
    write_text(
        DIRS["accuracy"] / "adapter_equivalence_report.md",
        f"""
        # SUMO 在线输入与 CSV/JSONL 回放等价性报告

        - 对比行数：{compared}
        - 不一致行数：{mismatches}
        - 最大数值差异：{max_diff:.12g}
        - 分类与请求判断一致：{'是' if mismatches == 0 else '否'}

        CSV/JSONL 回放只读取 `07_sumo_online_run/canonical_input_stream.jsonl`，不启动 SUMO，
        不读取 `net.xml`、`rou.xml` 或 `sumocfg`。核心 `core/` 目录仍不 import TraCI。
        """,
    )
    return report


def rows_by(rows: list[dict[str, Any]], key: str) -> dict[str, list[dict[str, Any]]]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[str(row.get(key))].append(row)
    for vals in grouped.values():
        vals.sort(key=lambda r: float(r["sim_time_s"]))
    return grouped


def nearest_at_or_before(rows: list[dict[str, Any]], target_time: float) -> dict[str, Any] | None:
    candidates = [r for r in rows if float(r["sim_time_s"]) <= target_time]
    return candidates[-1] if candidates else None


def status_from_headway(headway: float | None, cfg) -> str:
    return actual_status(headway, cfg) if headway is not None else "not_available"


def confusion_key(pred: str, actual: str) -> str:
    return f"{actual}->{pred}"


def evaluate_horizons(result: dict[str, Any], cfg) -> dict[str, Any]:
    preds_by_bus = rows_by(result["predictions"], "bus_id")
    heads_by_pair = rows_by(result["headways"], "pair_id")
    sigs_by_pair = rows_by(result["signals"], "pair_id")
    actuals = result["actuals"]
    target_ids = sorted(actuals.keys(), key=lambda b: int(b.rsplit("_", 1)[-1]))
    summary_rows = []
    head_detail = []
    boundary_rows = []
    request_rows = []
    for horizon in HORIZONS:
        errors = {k: [] for k in ["upstream", "stopline", "clearance", "downstream", "headway"]}
        unavailable = defaultdict(int)
        class_ok = 0
        class_total = 0
        class_conf = defaultdict(int)
        boundary_conf = defaultdict(int)
        req_tp = req_fp = req_tn = req_fn = 0
        for bus_id in target_ids:
            act = actuals.get(bus_id, {})
            if "downstream" not in act:
                continue
            row = nearest_at_or_before(preds_by_bus.get(bus_id, []), act["downstream"] - horizon)
            if not row:
                for key in ["upstream", "stopline", "clearance", "downstream"]:
                    unavailable[key] += 1
                continue
            mapping = [
                ("upstream", "eta_upstream_stop_arrival_s", "upstream_arrival"),
                ("stopline", "eta_stopline_s", "stopline"),
                ("clearance", "eta_clearance_s", "clearance"),
                ("downstream", "eta_j9_downstream_stop_s", "downstream"),
            ]
            for metric, pred_col, act_key in mapping:
                if act_key in act and row.get(pred_col) not in ("", None):
                    errors[metric].append(float(row[pred_col]) - act[act_key])
                else:
                    unavailable[metric] += 1
        for idx in range(len(target_ids) - 1):
            front = target_ids[idx]
            rear = target_ids[idx + 1]
            pair_id = f"pair_{idx + 1:02d}"
            f_act = actuals.get(front, {})
            r_act = actuals.get(rear, {})
            if "downstream" not in f_act or "downstream" not in r_act:
                continue
            actual_h = r_act["downstream"] - f_act["downstream"]
            actual_cls = status_from_headway(actual_h, cfg)
            row = nearest_at_or_before(heads_by_pair.get(pair_id, []), r_act["downstream"] - horizon)
            if row and row.get("predicted_headway_s") not in ("", None):
                pred_h = float(row["predicted_headway_s"])
                pred_cls = row["predicted_status"].replace("predicted_", "actual_")
                errors["headway"].append(pred_h - actual_h)
                class_total += 1
                class_ok += int(pred_cls == actual_cls)
                class_conf[confusion_key(pred_cls, actual_cls)] += 1
                head_detail.append(
                    {
                        "horizon_s": horizon,
                        "pair_id": pair_id,
                        "front_bus_id": front,
                        "rear_bus_id": rear,
                        "actual_headway_s": actual_h,
                        "predicted_headway_s": pred_h,
                        "actual_status": actual_cls,
                        "predicted_status": pred_cls,
                        "correct": pred_cls == actual_cls,
                        "classification_stable_duration_s": row.get("classification_stable_duration_s"),
                        "classification_flip_count": row.get("classification_flip_count"),
                        "headway_margin_to_threshold_s": row.get("headway_margin_to_threshold_s"),
                    }
                )
            else:
                unavailable["headway"] += 1
            sig = nearest_at_or_before(sigs_by_pair.get(pair_id, []), r_act["clearance"] - horizon) if "clearance" in r_act else None
            if sig and sig.get("nominal_green_end_s") not in ("", None):
                nominal = float(sig["nominal_green_end_s"])
                exec_ext = float(sig.get("predicted_executable_extension_s") or 0.0)
                actual_margin = nominal - r_act.get("clearance", nominal)
                if actual_margin >= 0:
                    actual_cat = "already_clear"
                elif exec_ext > 0 and actual_margin >= -exec_ext:
                    actual_cat = "extension_can_clear"
                else:
                    actual_cat = "extension_cannot_clear"
                pred_cat = str(sig.get("clearance_margin_category") or "not_available")
                boundary_conf[confusion_key(pred_cat, actual_cat)] += 1
                actual_request = (
                    actual_cls == "actual_late"
                    and actual_cat == "extension_can_clear"
                    and not str(sig.get("countdown_active")).lower() == "true"
                    and float(sig["sim_time_s"]) <= float(sig.get("request_deadline_s") or -1e9)
                )
                pred_request = str(sig.get("theoretical_request")).lower() == "true"
                if pred_request and actual_request:
                    req_tp += 1
                elif pred_request and not actual_request:
                    req_fp += 1
                elif (not pred_request) and actual_request:
                    req_fn += 1
                else:
                    req_tn += 1
                boundary_rows.append(
                    {
                        "horizon_s": horizon,
                        "pair_id": pair_id,
                        "actual_clearance_margin_s": actual_margin,
                        "predicted_clearance_margin_s": sig.get("clearance_margin_s"),
                        "actual_category": actual_cat,
                        "predicted_category": pred_cat,
                        "correct": actual_cat == pred_cat,
                        "theoretical_request": pred_request,
                        "actual_request_oracle": actual_request,
                    }
                )
        row = {"horizon_s": horizon}
        for key in ["upstream", "stopline", "clearance", "downstream", "headway"]:
            row[f"{key}_mae_s"] = mean_abs(errors[key])
            row[f"{key}_rmse_s"] = rmse(errors[key])
            row[f"{key}_sample_count"] = len(errors[key])
            row[f"{key}_unavailable_count"] = unavailable[key]
        row["classification_accuracy"] = None if class_total == 0 else class_ok / class_total
        row["classification_sample_count"] = class_total
        row["classification_confusion"] = json.dumps(dict(class_conf), ensure_ascii=False, sort_keys=True)
        row["boundary_confusion"] = json.dumps(dict(boundary_conf), ensure_ascii=False, sort_keys=True)
        row["request_TP"] = req_tp
        row["request_FP"] = req_fp
        row["request_TN"] = req_tn
        row["request_FN"] = req_fn
        row["missed_request_rate"] = safe_rate(req_fn, req_tp + req_fn)
        row["false_request_rate"] = safe_rate(req_fp, req_fp + req_tn)
        summary_rows.append(row)
        request_rows.append(
            {
                "horizon_s": horizon,
                "TP": req_tp,
                "FP": req_fp,
                "TN": req_tn,
                "FN": req_fn,
                "positive_sample_count": req_tp + req_fn,
                "negative_sample_count": req_fp + req_tn,
                "missed_request_rate": safe_rate(req_fn, req_tp + req_fn),
                "false_request_rate": safe_rate(req_fp, req_fp + req_tn),
            }
        )
    write_csv(DIRS["accuracy"] / "prediction_accuracy_by_horizon.csv", list(summary_rows[0].keys()), summary_rows)
    write_csv(DIRS["accuracy"] / "headway_horizon_detail.csv", list(head_detail[0].keys()) if head_detail else ["horizon_s"], head_detail)
    write_csv(DIRS["accuracy"] / "green_window_boundary_evaluation.csv", list(boundary_rows[0].keys()) if boundary_rows else ["horizon_s"], boundary_rows)
    write_csv(DIRS["accuracy"] / "request_decision_accuracy.csv", list(request_rows[0].keys()), request_rows)
    return {
        "horizon_summary": summary_rows,
        "headway_detail": head_detail,
        "boundary_rows": boundary_rows,
        "request_rows": request_rows,
    }


def make_test_vehicle(
    bus_id: str,
    sequence: int,
    sim_time: float,
    distance_stopline: float,
    distance_downstream: float,
    speed: float,
    stage: str = "between_upstream_and_j9_stopline",
    actual_downstream: float | None = None,
) -> VehicleState:
    return VehicleState(
        sim_time_s=sim_time,
        bus_id=bus_id,
        sequence=sequence,
        is_loaded=True,
        edge_id="field_edge",
        lane_id="field_lane",
        lane_position_m=0.0,
        position_m=0.0,
        speed_mps=speed,
        speed_history_mps=[speed] * 5,
        distance_to_upstream_stop_m=0.0,
        distance_to_stopline_m=distance_stopline,
        distance_stopline_to_clearance_m=10.0,
        distance_clearance_to_downstream_stop_m=distance_downstream,
        distance_to_downstream_stop_m=distance_stopline + 35.0 + distance_downstream,
        current_stage=stage,
        planned_base_dwell_s=30.0,
        served_dwell_s=30.0,
        station_remaining_s=0.0,
        station_dwell_source="synthetic_completed_dwell",
        station_dwell_stage="after_upstream_departure",
        upstream_stop_arrival_time_s=10.0,
        upstream_stop_departure_time_s=40.0,
        actual_downstream_arrival_s=actual_downstream,
        data_quality=DataQuality(quality="synthetic", source="synthetic_case", source_timestamp_s=sim_time, data_age_s=0.0),
    )


def make_signal(sim_time: float, nominal_end: float | None, max_ext: float | None = 8.0, reducible: float | None = 8.0, countdown: bool = False) -> SignalState:
    return SignalState(
        sim_time_s=sim_time,
        signal_id="J9",
        current_phase=1 if nominal_end is not None else None,
        phase_state="G" if nominal_end is not None else "",
        remaining_phase_time_s=(nominal_end - sim_time) if nominal_end is not None else None,
        is_target_bus_phase=nominal_end is not None,
        nominal_green_end_s=nominal_end,
        target_phase_planned_green_s=30.0,
        target_phase_max_green_s=30.0 + (max_ext or 0.0) if max_ext is not None else None,
        next_phase_planned_duration_s=30.0,
        next_phase_min_duration_s=30.0 - (reducible or 0.0) if reducible is not None else None,
        countdown_active=countdown,
        delta_green_requested_s=8.0,
        max_extension_available_s=max_ext,
        next_phase_reducible_s=reducible,
        supply_source="configured_assumed_supply",
        data_quality=DataQuality(
            quality="synthetic" if nominal_end is not None else "missing",
            source="synthetic_case",
            source_timestamp_s=sim_time,
            data_age_s=0.0,
            required_fields_complete=nominal_end is not None,
            signal_phase_available=nominal_end is not None,
            signal_remaining_time_available=nominal_end is not None,
        ),
    )


def run_synthetic_tests(cfg) -> dict[str, Any]:
    lane = LaneState(
        sim_time_s=180.0,
        lane_key="synthetic",
        target_lane_id="field_lane",
        mean_speed_mps=10.0,
        moving_vehicle_speeds_mps=[10.0] * 5,
        queue_vehicle_count_ahead=0,
        queue_observation_complete=True,
        queue_source="synthetic_bus_ahead_count",
        queue_confidence="high",
    )
    cases = [
        ("should_request", 180.0, 200.0, 225.0, 1050.0, 80.0, 8.0, 8.0, False, True),
        ("no_request_already_clear", 180.0, 210.0, 150.0, 1050.0, 80.0, 8.0, 8.0, False, False),
        ("no_request_supply_insufficient", 180.0, 200.0, 305.0, 1050.0, 80.0, 8.0, 8.0, False, False),
        ("no_request_past_deadline", 190.0, 200.0, 125.0, 1050.0, 80.0, 8.0, 8.0, False, False),
        ("no_request_countdown_forbidden", 180.0, 200.0, 225.0, 1050.0, 80.0, 8.0, 8.0, True, False),
        ("no_request_signal_missing", 180.0, None, 225.0, 1050.0, 80.0, 8.0, 8.0, False, False),
        ("no_request_not_late", 180.0, 200.0, 225.0, 200.0, 260.0, 8.0, 8.0, False, False),
        ("partial_supply", 180.0, 200.0, 200.0, 1050.0, 80.0, 3.0, 3.0, False, True),
    ]
    rows = []
    synthetic_inputs = []
    for case_id, sim_time, green_end, d_stopline, d_downstream, front_actual, max_ext, reducible, countdown, expected in cases:
        front = make_test_vehicle("synthetic_front", 1, sim_time, 0.0, 0.0, 10.0, actual_downstream=front_actual)
        rear = make_test_vehicle("synthetic_rear", 2, sim_time, d_stopline, d_downstream, 10.0)
        sig = make_signal(sim_time, green_end, max_ext, reducible, countdown)
        pred_front = predict_vehicle(front, lane, sig, cfg)
        pred_rear = predict_vehicle(rear, lane, sig, cfg)
        pair = classify_pair(sim_time, case_id, front, rear, pred_front, pred_rear, cfg)
        scenario = predict_signal_scenario(pair, pred_rear, sig, cfg)
        rows.append(
            {
                "case_id": case_id,
                "expected_theoretical_request": expected,
                "actual_theoretical_request": scenario.theoretical_request,
                "passed": expected == scenario.theoretical_request,
                "predicted_headway_s": pair.predicted_headway_s,
                "predicted_status": pair.predicted_status,
                "eta_clearance_s": pred_rear.eta_clearance_s,
                "nominal_green_end_s": scenario.nominal_green_end_s,
                "clearance_margin_s": scenario.clearance_margin_s,
                "max_extension_available_s": scenario.max_extension_available_s,
                "next_phase_reducible_s": scenario.next_phase_reducible_s,
                "predicted_executable_extension_s": scenario.predicted_executable_extension_s,
                "can_clear_without_extension": scenario.can_clear_without_extension,
                "can_clear_with_extension": scenario.can_clear_with_extension,
                "request_deadline_s": scenario.request_deadline_s,
                "countdown_active": scenario.countdown_active,
                "request_reason": scenario.request_reason,
            }
        )
        synthetic_inputs.append(
            {
                "case_id": case_id,
                "front_vehicle": jsonable(front),
                "rear_vehicle": jsonable(rear),
                "lane": jsonable(lane),
                "signal": jsonable(sig),
            }
        )
    dump_jsonl(DIRS["replay"] / "synthetic_field_input.jsonl", synthetic_inputs)
    write_csv(DIRS["accuracy"] / "signal_request_branch_tests.csv", list(rows[0].keys()), rows)

    qrows = []
    for n in [0, 1, 5]:
        qlane = replace(lane, queue_vehicle_count_ahead=float(n))
        qwait, qsource = estimate_queue_wait(make_test_vehicle("queue_bus", 1, 0.0, 100.0, 50.0, 5.0), qlane, cfg)
        qrows.append({"queue_vehicle_count_ahead": n, "queue_wait_s": qwait, "queue_source": qsource})
    write_csv(DIRS["accuracy"] / "queue_wait_unit_tests.csv", list(qrows[0].keys()), qrows)

    anomaly_rows = []
    anomaly_cases = [
        ("speed_missing", replace(make_test_vehicle("anom", 1, 0.0, 100.0, 50.0, 5.0), speed_mps=None, speed_history_mps=[]), lane, make_signal(0.0, 50.0)),
        ("signal_remaining_missing", make_test_vehicle("anom", 1, 0.0, 100.0, 50.0, 5.0), lane, make_signal(0.0, None)),
        ("lane_state_missing", make_test_vehicle("anom", 1, 0.0, 100.0, 50.0, 5.0), None, make_signal(0.0, 50.0)),
        ("data_stale", replace(make_test_vehicle("anom", 1, 0.0, 100.0, 50.0, 5.0), data_quality=DataQuality(source="synthetic", data_age_s=99.0)), lane, make_signal(0.0, 50.0)),
        ("queue_incomplete", make_test_vehicle("anom", 1, 0.0, 100.0, 50.0, 5.0), replace(lane, queue_observation_complete=False), make_signal(0.0, 50.0)),
    ]
    for case_id, veh, ln, sig in anomaly_cases:
        pred = predict_vehicle(veh, ln, sig, cfg)
        front = replace(veh, bus_id="front", sequence=1, actual_downstream_arrival_s=0.0)
        pair = classify_pair(veh.sim_time_s, case_id, front, veh, predict_vehicle(front, ln, sig, cfg), pred, cfg)
        scenario = predict_signal_scenario(pair, pred, sig, cfg)
        anomaly_rows.append(
            {
                "case_id": case_id,
                "prediction_available": pred.data_quality.prediction_available,
                "prediction_confidence": pred.confidence_level,
                "missing_inputs": "|".join(pred.missing_inputs),
                "data_quality_reasons": "|".join(pred.data_quality.data_quality_reasons),
                "theoretical_request": scenario.theoretical_request,
                "request_reason": scenario.request_reason,
            }
        )
    write_csv(DIRS["accuracy"] / "data_quality_exception_tests.csv", list(anomaly_rows[0].keys()), anomaly_rows)
    return {
        "branch_rows": rows,
        "queue_rows": qrows,
        "anomaly_rows": anomaly_rows,
    }


def static_audits() -> dict[str, Any]:
    core_hits = []
    forbidden_hits = []
    forbidden_patterns = [
        "." + name + "("
        for name in [
            "slow" + "Down",
            "set" + "Speed",
            "set" + "Phase",
            "set" + "PhaseDuration",
            "change" + "Lane",
            "move" + "To",
        ]
    ]
    for path in HERE.rglob("*.py"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel = path.relative_to(HERE)
        for i, line in enumerate(text.splitlines(), 1):
            if "import traci" in line and rel.parts[0] == "core":
                core_hits.append(f"{rel}:{i}:{line.strip()}")
            if any(x in line for x in forbidden_patterns):
                forbidden_hits.append(f"{rel}:{i}:{line.strip()}")
    report = {
        "core_traci_import_count": len(core_hits),
        "core_traci_hits": core_hits,
        "forbidden_control_call_count": len(forbidden_hits),
        "forbidden_control_hits": forbidden_hits,
    }
    write_text(
        DIRS["accuracy"] / "core_traci_dependency_audit.md",
        f"""
        # core TraCI 依赖与控制调用静态审计

        - core 中 `import traci` 命中数：{len(core_hits)}
        - 禁止控制调用命中数：{len(forbidden_hits)}

        `traci` 仅允许出现在 `adapters/sumo_input_adapter.py` 的只读读取路径中。本轮未调用车辆、
        车道或信号控制 API；审计匹配的是实际函数调用形态，而不是报告中的说明文字。
        """,
    )
    return report


def make_schema_and_dispatch(cfg) -> None:
    write_config_yaml(DIRS["formula"] / "02_model_config.yaml", cfg)
    param_rows = [
        {"parameter": "bus_speed_window_s", "value": cfg.bus_speed_window_s, "unit": "s", "meaning": "公交速度中位数窗口"},
        {"parameter": "lane_speed_window_s", "value": cfg.lane_speed_window_s, "unit": "s", "meaning": "目标车道运动车辆速度中位数窗口"},
        {"parameter": "bus_speed_weight", "value": cfg.bus_speed_weight, "unit": "-", "meaning": "公交速度权重"},
        {"parameter": "lane_speed_weight", "value": cfg.lane_speed_weight, "unit": "-", "meaning": "车道速度权重"},
        {"parameter": "v_min_mps", "value": cfg.v_min_mps, "unit": "m/s", "meaning": "有效速度下限，站停/红灯/排队停滞时不代表车辆移动"},
        {"parameter": "planned_base_dwell_s", "value": cfg.planned_base_dwell_s, "unit": "s", "meaning": "上游虚拟站基础停站"},
        {"parameter": "startup_lost_time_s", "value": cfg.startup_lost_time_s, "unit": "s", "meaning": "排队启动损失，仅当队列车辆数>0时计入"},
        {"parameter": "discharge_rate_veh_per_s", "value": cfg.discharge_rate_veh_per_s, "unit": "veh/s", "meaning": "排队消散率"},
        {"parameter": "queue_delay_cap_s", "value": cfg.queue_delay_cap_s, "unit": "s", "meaning": "排队等待上限"},
        {"parameter": "delta_green_fixed_s", "value": cfg.delta_green_fixed_s, "unit": "s", "meaning": "固定绿延请求值，仅用于理论反事实"},
        {"parameter": "request_lead_time_s", "value": cfg.request_lead_time_s, "unit": "s", "meaning": "请求提前量"},
        {"parameter": "green_countdown_s", "value": cfg.green_countdown_s, "unit": "s", "meaning": "绿灯倒计时禁发阈值"},
        {"parameter": "max_extension_available_s", "value": cfg.max_extension_available_s, "unit": "s", "meaning": "当前临时配置的最大可扩展量"},
        {"parameter": "next_phase_reducible_s", "value": cfg.next_phase_reducible_s, "unit": "s", "meaning": "后相位可压缩量临时配置"},
    ]
    write_csv(DIRS["formula"] / "03_parameter_dictionary.csv", list(param_rows[0].keys()), param_rows)
    schema = {
        "VehicleState": list(VehicleState.__dataclass_fields__.keys()),
        "LaneState": list(LaneState.__dataclass_fields__.keys()),
        "SignalState": list(SignalState.__dataclass_fields__.keys()),
        "DataQuality": list(DataQuality.__dataclass_fields__.keys()),
    }
    (DIRS["schema"] / "canonical_schema.json").write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
    dictionary_rows = []
    for obj_name, fields in schema.items():
        for field in fields:
            dictionary_rows.append(
                {
                    "structure": obj_name,
                    "field": field,
                    "meaning": "见主设计报告字段说明",
                    "unit": "按字段名标注",
                    "required": "关键输入按DataQuality标注",
                    "source": "SUMO适配器/CSV回放/现场适配器",
                    "missing_value_handling": "缺失时降级置信度或输出not_available",
                }
            )
    write_csv(DIRS["schema"] / "canonical_data_dictionary.csv", list(dictionary_rows[0].keys()), dictionary_rows)
    write_text(
        DIRS["schema"] / "canonical_data_model.md",
        """
        # Canonical 数据模型

        本轮标准数据模型包括 `VehicleState`、`LaneState`、`SignalState`、`StationState`、
        `DispatchPlan`、`PredictionConfig`、`PredictionResult`、`HeadwayResult`、
        `SignalScenarioResult` 和 `DataQuality`。核心预测只接收这些结构，不读取 SUMO XML，
        不依赖 TraCI 对象。

        `DataQuality` 已实际参与计算：速度、信号剩余时间、车道状态、队列观察完整性、数据过期、
        缺失字段都会进入 `prediction_confidence`、`missing_inputs` 和 `data_quality_reasons`。
        """,
    )
    scene_dir = RUN_COPY / "03_8_5_12统一基础场景"
    if scene_dir.exists():
        dispatch = SumoDispatchPlanAdapter(scene_dir).load_dispatch_plan()
        current = [jsonable(x) for x in dispatch]
    else:
        current = []
    (DIRS["dispatch"] / "current_sumo_dispatch_plan.json").write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    sample = [
        {
            "bus_id": "topic4_bus_001",
            "planned_departure_time_s": 0,
            "planned_stop_sequence": [
                {"stop_id": "v3_bs_8_5_j9_upstream_virtual", "base_dwell_time_s": 30, "role": "upstream"},
                {"stop_id": "v3_bs_j9_downstream_virtual", "base_dwell_time_s": 30, "role": "j9_downstream_eval"},
            ],
            "planned_headway_s": 180,
            "plan_version": "topic4_sample_stub",
            "source": "Topic4DispatchPlanAdapterStub",
            "effective_time_s": 0,
            "last_update_time_s": 0,
        }
    ]
    (DIRS["dispatch"] / "topic4_dispatch_plan_sample.json").write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
    dispatch_schema = {"DispatchPlan": ["bus_id", "planned_departure_time_s", "planned_stop_sequence", "base_dwell_time_s", "planned_headway_s", "plan_version", "source", "effective_time_s", "last_update_time_s"]}
    (DIRS["dispatch"] / "dispatch_plan_schema.json").write_text(json.dumps(dispatch_schema, ensure_ascii=False, indent=2), encoding="utf-8")
    write_text(
        DIRS["dispatch"] / "dispatch_plan_interface.md",
        """
        # 发车计划接口

        当前 `SumoDispatchPlanAdapter` 从 v3 基础场景 `rou.xml` 读取 20 辆目标公交、180s 计划车头时距、
        上游虚拟站和 J9 下游虚拟站各 30s 基础停站。未来课题四真实计划可替换为
        `Topic4DispatchPlanAdapterStub` 的同构输出；本轮没有接入真实课题四数据。
        """,
    )


def copy_source_and_package() -> None:
    for package_dir in PACKAGE_DIRS.values():
        package_dir.mkdir(parents=True, exist_ok=True)
        for child in package_dir.iterdir():
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    for sub in ["core", "adapters"]:
        target = DIRS["core"] / sub if sub == "core" else DIRS["adapters"] / sub
        target.mkdir(parents=True, exist_ok=True)
        for src in (HERE / sub).glob("*.py"):
            shutil.copy2(src, target / src.name)
        pkg_target = PACKAGE_DIRS["source"] / sub
        pkg_target.mkdir(parents=True, exist_ok=True)
        for src in (HERE / sub).glob("*.py"):
            shutil.copy2(src, pkg_target / src.name)
    for src in [HERE / "build_v3_stage_c1_decoupled_prediction.py"]:
        shutil.copy2(src, PACKAGE_DIRS["source"] / src.name)
    for src in [
        DIRS["formula"] / "02_model_config.yaml",
        DIRS["schema"] / "canonical_schema.json",
        DIRS["schema"] / "canonical_data_dictionary.csv",
        DIRS["dispatch"] / "dispatch_plan_schema.json",
        DIRS["dispatch"] / "current_sumo_dispatch_plan.json",
        DIRS["dispatch"] / "topic4_dispatch_plan_sample.json",
        DIRS["dispatch"] / "dispatch_plan_interface.md",
    ]:
        if src.exists():
            shutil.copy2(src, PACKAGE_DIRS["config"] / src.name)
    def copy_csv_sample(src: Path, target: Path, limit: int = 20) -> None:
        rows = read_csv(src)[:limit]
        if rows:
            write_csv(target, list(rows[0].keys()), rows)

    for src in [
        DIRS["sumo"] / "canonical_input_stream.jsonl",
        DIRS["replay"] / "synthetic_field_input.jsonl",
        DIRS["accuracy"] / "signal_request_branch_tests.csv",
        DIRS["accuracy"] / "adapter_equivalence_report.md",
        DIRS["accuracy"] / "accuracy_report.md",
        DIRS["accuracy"] / "prediction_accuracy_by_horizon.csv",
        DIRS["accuracy"] / "green_window_boundary_evaluation.csv",
    ]:
        if src.exists():
            if src.name.endswith(".jsonl"):
                rows = []
                with src.open("r", encoding="utf-8") as f:
                    for idx, line in enumerate(f):
                        if idx >= 3:
                            break
                        rows.append(json.loads(line))
                (PACKAGE_DIRS["examples"] / src.name).write_text(
                    "\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows) + "\n",
                    encoding="utf-8",
                )
            else:
                shutil.copy2(src, PACKAGE_DIRS["examples"] / src.name)
    for src, target_name in [
        (DIRS["sumo"] / "prediction_output.csv", "prediction_output_sample.csv"),
        (DIRS["sumo"] / "headway_output.csv", "headway_output_sample.csv"),
        (DIRS["sumo"] / "signal_scenario_output.csv", "signal_scenario_output_sample.csv"),
    ]:
        if src.exists():
            copy_csv_sample(src, PACKAGE_DIRS["examples"] / target_name, limit=20)
    write_text(
        PACKAGE_DIRS["examples"] / "大文件未复制说明.md",
        f"""
        # 大文件未复制说明

        整理包只保留短样例，完整运行日志保留在正式成果目录：

        - `{DIRS['sumo'] / 'prediction_output.jsonl'}`
        - `{DIRS['sumo'] / 'prediction_output.csv'}`
        - `{DIRS['sumo'] / 'headway_output.csv'}`
        - `{DIRS['sumo'] / 'signal_scenario_output.csv'}`
        - `{DIRS['sumo'] / 'canonical_input_stream.jsonl'}`
        """,
    )


def make_reports(cfg, sumo_runtime, equivalence, horizon, tests, audit) -> None:
    first_h = horizon["horizon_summary"][0]
    h12 = next(r for r in horizon["horizon_summary"] if r["horizon_s"] == 12)
    branch_pass = sum(1 for r in tests["branch_rows"] if r["passed"])
    total_branch = len(tests["branch_rows"])
    write_text(
        DIRS["formula"] / "01_v3_stage_c1完整数学模型与参数定义.md",
        f"""
        # v3_stage_c.1 完整数学模型与参数定义

        ## 状态与集合

        目标公交集合 `B={{b_1,...,b_20}}`，相邻 pair 集合
        `P={{(b_i,b_{{i+1}})|i=1,...,19}}`，采样时刻 `T={{0,1,2,...}}`。
        计划 headway `H0=180s`，准点区间 `[150s,210s]`。

        ## 有效速度

        ```text
        v_bus_smooth = median(last {cfg.bus_speed_window_s}s bus speed)
        v_lane_moving = median(last {cfg.lane_speed_window_s}s moving lane speed)
        v_eff = clip({cfg.bus_speed_weight} * v_bus_smooth
                     + {cfg.lane_speed_weight} * v_lane_moving,
                     {cfg.v_min_mps}, current_speed_limit)
        ```

        站内停靠、红灯停车、排队停车不使用 `v_min` 假设车辆移动；对应时间分别进入
        `T_station`、`T_signal`、`T_queue`。

        ## 上游停站

        ```text
        T_station =
          30,                              if before upstream stop
          max(30 - served_dwell, 0),       if at upstream stop
          0,                               if departed upstream stop
        ```

        ## ETA

        ```text
        eta_upstream_arrival = t + distance_to_upstream_stop / v_eff
        eta_upstream_departure = eta_upstream_arrival + T_station
        eta_stopline = t + distance_to_stopline / v_eff + T_station + T_signal + T_queue
        eta_clearance = eta_stopline + (distance_stopline_to_clearance
                         + vehicle_length + clearance_buffer) / v_eff
        eta_downstream = eta_clearance + distance_clearance_to_downstream / v_eff
        ```

        ## 排队

        当 `N_queue=0` 时 `T_queue=0`。当 `N_queue>0`：

        ```text
        T_queue = min(queue_delay_cap, startup_lost_time + N_queue / discharge_rate)
        ```

        当前 SUMO 只能提供进口 halting proxy，未能精确区分公交前方车辆，因此日志中
        `queue_observation_complete=false`，置信度降低。

        ## Headway

        ```text
        R_i(t)=A_i^d if front arrived else ETA_i^d(t)
        H_i(t)=ETA_{{i+1}}^d(t)-R_i(t)
        status=early if H<150; on_time if 150<=H<=210; late if H>210
        ```

        ## 固定绿延反事实

        ```text
        executable_extension = min(delta_green_requested,
                                   max_extension_available,
                                   next_phase_reducible)
        clearance_margin = nominal_green_end - eta_clearance
        ```

        `delta_green_requested={cfg.delta_green_fixed_s}s`，`request_lead_time={cfg.request_lead_time_s}s`。
        本轮只输出 `theoretical_request`，实际动作保持 `monitor_only`。
        """,
    )
    write_text(
        DIRS["accuracy"] / "accuracy_report.md",
        f"""
        # 提前量精度、请求判断和绿窗边界评价报告

        ## 1. 真实运行概况

        - 目标公交到达 J9 下游：{sumo_runtime['downstream_arrived']}/{sumo_runtime['target_bus_count']}
        - 目标公交 teleport：{sumo_runtime['target_teleport_count']}
        - SUMO 在线与 CSV 回放不一致行：{equivalence['mismatches']}
        - core TraCI import：{audit['core_traci_import_count']}
        - 禁止控制调用：{audit['forbidden_control_call_count']}

        ## 2. 提前量指标

        60s 提前量下游 ETA MAE={fmt_num(first_h['downstream_mae_s'], 3)}s，
        RMSE={fmt_num(first_h['downstream_rmse_s'], 3)}s；
        12s 提前量下游 ETA MAE={fmt_num(h12['downstream_mae_s'], 3)}s，
        RMSE={fmt_num(h12['downstream_rmse_s'], 3)}s。

        各提前量完整结果见 `prediction_accuracy_by_horizon.csv`。所有 MAE、RMSE、分类准确率、
        false request rate 和 missed request rate 都由日志逐行计算；若正样本或负样本数量为 0，
        指标写为 `N/A`，不再输出虚假满分。

        ## 3. 绿窗边界

        绿窗边界以 `clearance_margin_s = nominal_green_end_s - eta_clearance_s` 计算，分为
        `already_clear`、`extension_can_clear`、`extension_cannot_clear` 三类。评价明细见
        `green_window_boundary_evaluation.csv`。

        ## 4. 请求混淆矩阵

        请求准确率不再写死。各提前量 TP/FP/TN/FN 见 `request_decision_accuracy.csv`。
        当前真实 SUMO 基线仍可能缺少真实正请求样本；正分支由自动化 synthetic case 覆盖。
        """,
    )
    story_rows = read_csv(DIRS["sumo"] / "prediction_output.csv")
    bus1 = [r for r in story_rows if r["bus_id"] == "v3_target_bus_01"]
    selected = []
    for stage in ["before_upstream_stop", "at_upstream_stop", "between_upstream_and_j9_stopline", "arrived_j9_downstream_stop"]:
        match = next((r for r in bus1 if r["stage"] == stage), None)
        if match:
            selected.append(match)
    stage_table = "\n".join(
        f"| {r['sim_time_s']} | {r['stage']} | {r['distance_to_upstream_stop_m']} | {r['station_time_s']} | {r['eta_upstream_stop_arrival_s']} | {r['eta_stopline_s']} | {r['eta_clearance_s']} | {r['eta_j9_downstream_stop_s']} |"
        for r in selected
    )
    pair_rows = read_csv(DIRS["sumo"] / "headway_output.csv")
    pair1 = [r for r in pair_rows if r["pair_id"] == "pair_01"]
    pair_sample = "\n".join(
        f"| {r['sim_time_s']} | {r['predicted_headway_s']} | {r['predicted_status']} | {r['headway_margin_to_threshold_s']} | {r['classification_stable_duration_s']} | {r['classification_flip_count']} |"
        for r in pair1[:: max(len(pair1) // 5, 1)][:5]
    )
    write_text(
        DIRS["reports"] / "02_完整单车与pair故事案例.md",
        f"""
        # 完整单车与 pair 故事案例

        ## 案例一：v3_target_bus_01 单车预测链

        | sim_time | stage | distance_to_upstream | station_time | eta_upstream_arrival | eta_stopline | eta_clearance | eta_downstream |
        |---:|---|---:|---:|---:|---:|---:|---:|
        {stage_table}

        该车未进入上游站前 `station_time_s` 已为 30s；进入站内后逐秒递减；离站后为 0。
        因此 30s 基础停站只计入一次。

        ## 案例二：pair_01 判别链

        | sim_time | H_pred | status | margin_to_threshold | stable_duration | flip_count |
        |---:|---:|---|---:|---:|---:|
        {pair_sample}

        pair 判别使用前车实际到站时刻或前车 ETA 作为参考，后车使用 J9 下游站 ETA。
        分类稳定时间和翻转次数由逐秒日志计算，不做强制锁死。
        """,
    )
    write_text(
        DIRS["reports"] / "03_自动化测试和分支验证摘要.md",
        f"""
        # 自动化测试和分支验证摘要

        - 固定绿延请求分支案例通过：{branch_pass}/{total_branch}
        - `should_request` 正分支由真实 `PredictionCore -> HeadwayClassifier -> SignalScenarioPredictor` 执行得到。
        - `past_request_deadline`、`countdown_forbidden`、`supply_side_insufficient`、`partial_supply`
          均在 `signal_request_branch_tests.csv` 中保留输入、margin、截止时刻、可执行绿延量和最终理由。
        - 排队测试覆盖 `N_queue=0/1/5`；其中 `N_queue=0` 时 `T_queue=0`。
        - 数据质量异常测试覆盖速度缺失、信号剩余时间缺失、车道状态缺失、数据过期和队列不完整。
        """,
    )
    write_text(
        DIRS["reports"] / "01_v3_stage_c1预测模块收口总报告.md",
        f"""
        # v3_stage_c.1 在线感知预测模块收口总报告

        ## 本轮修复

        1. 修复发车至上游站阶段漏计 30s 基础停站：未进站先计计划停站，进站后递减，离站后归零。
        2. 新增 `eta_upstream_stop_arrival_s` 和 `eta_upstream_stop_departure_s`。
        3. 修复 `N_queue=0` 仍加入 startup loss 的问题。
        4. 将固定绿延请求值、最大可扩展量、后相位可压缩量分离。
        5. 请求指标全部由真实日志计算，无样本输出 `N/A`。
        6. 增加 60/30/20/15/12s 提前量评价和绿窗边界三分类。
        7. 增加分类稳定时间、翻转次数、阈值裕度、置信度和 DataQuality 降级。

        ## 实际运行

        - 20辆目标公交到达：{sumo_runtime['downstream_arrived']}/{sumo_runtime['target_bus_count']}
        - 目标公交 teleport：{sumo_runtime['target_teleport_count']}
        - 实际动作：全部 `monitor_only`
        - 控制指令下发：0
        - core 中 TraCI import：{audit['core_traci_import_count']}
        - 在线与回放等价不一致行：{equivalence['mismatches']}

        ## 能力边界

        本模块已经可作为后续控制器的预测输入，但仍未执行驻站、速度或信号控制。现场设备适配器仍为
        stub；GPS 地理围栏、现场环境车辆排队识别、课题四真实发车计划接入仍需后续结合真实字段开发。
        当前不进入 J12/117，不执行红灯早断，不下发绿延。
        """,
    )


def make_review_pack() -> None:
    archive = DIRS["old"] / "review_pack_before_closeout"
    archive.mkdir(parents=True, exist_ok=True)
    keep_old = {"03_Claude_Opus独立Review_v3在线感知ETA预测与headway判别模块.md"}
    for file in DIRS["review"].glob("*"):
        if file.is_file() and file.name not in keep_old:
            shutil.move(str(file), str(archive / file.name))
    copies = [
        (DIRS["reports"] / "01_v3_stage_c1预测模块收口总报告.md", "01_本轮总报告.md"),
        (DIRS["reports"] / "00_理论预期与实测对比报告.md", "02_理论预期与实测对比报告.md"),
        (DIRS["accuracy"] / "accuracy_report.md", "03_提前量精度与绿窗边界评价报告.md"),
        (DIRS["reports"] / "02_完整单车与pair故事案例.md", "04_完整单车与pair故事案例.md"),
        (DIRS["reports"] / "03_自动化测试和分支验证摘要.md", "05_自动化测试和分支验证摘要.md"),
    ]
    for src, name in copies:
        shutil.copy2(src, DIRS["review"] / name)
    write_text(
        DIRS["review"] / "README_REVIEW_PACK.md",
        """
        # v3_stage_c.1 预测模块收口 Review Pack

        本包用于复核本轮第一、第二优先级问题是否已修复。重点看：

        1. `01_本轮总报告.md`
        2. `02_理论预期与实测对比报告.md`
        3. `03_提前量精度与绿窗边界评价报告.md`
        4. `04_完整单车与pair故事案例.md`
        5. `05_自动化测试和分支验证摘要.md`

        本轮未执行实际控制；固定绿延 8s 只用于反事实预测；全部实际动作仍为 `monitor_only`。
        """
    )


def make_package_docs() -> None:
    write_text(
        DIRS["package"] / "README_先看这里.md",
        """
        # 感知预测模块整理包

        本目录是当前最新版 v3_stage_c.1 模块的阅读整理包，不是新的算法版本，也没有修改基础场景。
        研究范围为：8.5 发车点 -> 上游虚拟站 -> J9 -> J9 下游虚拟站。J12 不属于本模块核心。

        推荐阅读顺序：

        1. `01_感知预测模块完整设计说明.md`
        2. `02_数学模型公式与参数逐项讲解.md`
        3. `03_设备原始数据需求与算法派生结果边界.md`
        4. `04_源代码文件指引与运行说明.md`
        5. `05_验证结果与当前能力边界.md`

        源代码见 `源代码/`，配置和接口见 `配置与接口/`，少量样例和验证摘要见 `示例与验证/`。
        """,
    )
    write_text(
        DIRS["package"] / "01_感知预测模块完整设计说明.md",
        """
        # 感知预测模块完整设计说明

        本模块完成在线状态感知、四类 ETA 预测、headway 判别、固定绿延反事实判断和误差评价。
        与 v2 的区别是：不先跑完整基线生成离线标签，而是在一次运行中逐秒读取标准化状态并滚动判断。

        ```text
        数据源适配器
        -> Canonical 数据模型
        -> PredictionCore
        -> HeadwayClassifier
        -> SignalScenarioPredictor
        -> monitor_only 日志
        -> 实际到站反馈与评价
        ```

        每秒运行：读取公交/车道/信号状态，更新速度窗口，计算上游站到站/离站、停车线、出清、下游站 ETA，
        计算 pair headway，判断 early/on_time/late，比较原绿窗与固定绿延后的出清能力，输出
        `theoretical_request` 和 `monitor_only`。

        上游站 30s 基础停站已经按三阶段计入：未进站先计 30s，进站后按已服务时间递减，离站后为 0。
        """,
    )
    write_text(
        DIRS["package"] / "02_数学模型公式与参数逐项讲解.md",
        (DIRS["formula"] / "01_v3_stage_c1完整数学模型与参数定义.md").read_text(encoding="utf-8"),
    )
    write_text(
        DIRS["package"] / "03_设备原始数据需求与算法派生结果边界.md",
        """
        # 设备原始数据需求与算法派生结果边界

        ## 设备必须提供

        公交 OBU/RSU：bus_id、source_timestamp、longitude、latitude、speed、heading、
        positioning_quality、message_sequence。

        环境车辆轨迹：target_id、source_timestamp、longitude/latitude 或局部坐标、speed、heading、
        target_type、map_matched_road_id、lane_id、tracking_quality。

        信号机：intersection_id、source_timestamp、current_phase_id、current_signal_state、
        phase_elapsed_time、phase_remaining_time、countdown_state、cycle_position、priority_phase_id、plan_id。

        传输属性：采集时间戳、接收时间戳、延迟、丢包、坐标系、单位、缺失编码、Topic 和真实样例。

        ## 项目侧静态配置

        路网拓扑、车道几何、停车线、上下游虚拟站围栏、路线、限速、车辆长度、出清缓冲、计划 headway、
        基础停站、固定绿延 8s、请求提前量 12s 和补偿模型由项目侧配置，不重复向设备索要。

        ## 算法派生

        acceleration、distance_to_stopline、station_enter/leave、elapsed_dwell、remaining_dwell、
        lane_moving_speed、queue_vehicle_count_ahead、queue_wait、effective_speed、ETA、headway、
        early/on_time/late、request_deadline、theoretical_request、MAE/RMSE 均由算法计算。

        当前现场适配器仍为 stub，GPS 地理围栏和环境车辆排队识别尚未实现。
        """,
    )
    write_text(
        DIRS["package"] / "04_源代码文件指引与运行说明.md",
        f"""
        # 源代码文件指引与运行说明

        真实源代码目录：`{HERE}`

        - `core/models.py`：标准数据结构。
        - `core/config.py`：模型配置。
        - `core/prediction_core.py`：四类 ETA、停站、排队、信号等待和置信度。
        - `core/headway_classifier.py`：pair headway 与 early/on_time/late。
        - `core/signal_scenario_predictor.py`：无绿延/固定绿延反事实和请求判断。
        - `adapters/sumo_input_adapter.py`：唯一 TraCI 文件，只读 SUMO。
        - `adapters/csv_replay_input_adapter.py`：无 SUMO 回放。
        - `build_v3_stage_c1_decoupled_prediction.py`：本轮完整运行入口。

        运行命令：

        ```powershell
        cd "{HERE}"
        python build_v3_stage_c1_decoupled_prediction.py
        ```

        core 中无 TraCI；现场部署时替换 `FieldDeviceInputAdapterStub` 即可，核心预测不需要改。
        """,
    )
    write_text(
        DIRS["package"] / "05_验证结果与当前能力边界.md",
        (DIRS["reports"] / "01_v3_stage_c1预测模块收口总报告.md").read_text(encoding="utf-8")
        + "\n\n"
        + (DIRS["accuracy"] / "accuracy_report.md").read_text(encoding="utf-8"),
    )


def make_manifests() -> None:
    files = [p for p in OUT.rglob("*") if p.is_file() and "run_baseline_copy" not in str(p)]
    rows = []
    for idx, path in enumerate(sorted(files), 1):
        rel = path.relative_to(OUT)
        try:
            size = path.stat().st_size
            sha = sha256_file(path)
        except OSError:
            size = 0
            sha = ""
        rows.append(f"| {idx} | `{rel}` | {size} | `{sha}` |")
    manifest = "\n".join(["# MANIFEST", "", "| 序号 | 相对路径 | 大小bytes | SHA256 |", "|---:|---|---:|---|", *rows])
    (OUT / "MANIFEST.md").write_text(manifest + "\n", encoding="utf-8")
    package_files = [p for p in DIRS["package"].rglob("*") if p.is_file()]
    prows = []
    for idx, path in enumerate(sorted(package_files), 1):
        rel = path.relative_to(DIRS["package"])
        prows.append(f"| {idx} | `{rel}` | {path.stat().st_size} | `{sha256_file(path)}` |")
    (DIRS["package"] / "MANIFEST.md").write_text(
        "\n".join(["# 感知预测模块 MANIFEST", "", "| 序号 | 相对路径 | 大小bytes | SHA256 |", "|---:|---|---:|---|", *prows]) + "\n",
        encoding="utf-8",
    )
    review_files = [p for p in DIRS["review"].glob("*") if p.is_file()]
    rrows = []
    for idx, path in enumerate(sorted(review_files), 1):
        rrows.append(f"| {idx} | `{path.name}` | {path.stat().st_size} | `{sha256_file(path)}` |")
    (DIRS["review"] / "MANIFEST.md").write_text(
        "\n".join(["# Review Pack MANIFEST", "", "| 序号 | 文件 | 大小bytes | SHA256 |", "|---:|---|---:|---|", *rrows]) + "\n",
        encoding="utf-8",
    )


def update_handoff_files(sumo_runtime, equivalence, tests, audit) -> None:
    entry = textwrap.dedent(
        f"""

        ## 2026-06-24 v3_stage_c.1 预测模块收口

        - 修复上游站前漏计 30s 基础停站，新增上游站到站/离站 ETA。
        - 修复无排队仍加入 startup loss；队列观察不完整时降低置信度。
        - 固定绿延供给拆分为请求值、最大可扩展量、后相位可压缩量和可执行量。
        - 重跑 SUMO 只读在线输入和 CSV/JSONL 回放；在线/回放不一致行：{equivalence['mismatches']}。
        - 目标公交到达：{sumo_runtime['downstream_arrived']}/{sumo_runtime['target_bus_count']}；teleport={sumo_runtime['target_teleport_count']}。
        - 自动化请求分支通过：{sum(1 for r in tests['branch_rows'] if r['passed'])}/{len(tests['branch_rows'])}。
        - core TraCI import={audit['core_traci_import_count']}，实际控制调用={audit['forbidden_control_call_count']}。
        - 所有实际动作仍为 monitor_only；未进入 J12 控制。
        """
    )
    for name in ["SESSION_HANDOFF.md", "RESULTS_INDEX.md", "AGENT_RUN_LOG.md"]:
        path = ROOT / name
        if path.exists():
            path.write_text(path.read_text(encoding="utf-8", errors="ignore") + entry, encoding="utf-8")


def main() -> None:
    ensure_dirs()
    cfg = default_config()
    make_theory_doc(cfg)
    sumo_result, sumo_runtime = run_sumo_online(cfg)
    replay_result = run_replay(cfg)
    equivalence = compare_equivalence(sumo_result, replay_result)
    horizon = evaluate_horizons(sumo_result, cfg)
    tests = run_synthetic_tests(cfg)
    audit = static_audits()
    make_schema_and_dispatch(cfg)
    make_reports(cfg, sumo_runtime, equivalence, horizon, tests, audit)
    copy_source_and_package()
    make_package_docs()
    make_review_pack()
    make_manifests()
    update_handoff_files(sumo_runtime, equivalence, tests, audit)
    print(json.dumps({
        "out_dir": str(OUT),
        "downstream_arrived": f"{sumo_runtime['downstream_arrived']}/{sumo_runtime['target_bus_count']}",
        "target_teleports": sumo_runtime["target_teleport_count"],
        "equivalence_mismatches": equivalence["mismatches"],
        "core_traci_import_count": audit["core_traci_import_count"],
        "forbidden_control_call_count": audit["forbidden_control_call_count"],
        "branch_tests_passed": f"{sum(1 for r in tests['branch_rows'] if r['passed'])}/{len(tests['branch_rows'])}",
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
