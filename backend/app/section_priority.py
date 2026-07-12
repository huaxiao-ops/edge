from __future__ import annotations

import csv
from html import escape
import importlib.util
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote


SECTION_PRIORITY_CONTROL_ALGO_KEY = "section-priority-control"
SECTION_PRIORITY_ASSET_ROOT = Path(__file__).resolve().parent / "section_priority_assets"
SECTION_PRIORITY_OUTPUT_DIR = SECTION_PRIORITY_ASSET_ROOT / "analysis_outputs"

TRIALS_CSV = SECTION_PRIORITY_OUTPUT_DIR / "j12_approach_control_trials.csv"
LANE_EVENTS_CSV = SECTION_PRIORITY_OUTPUT_DIR / "j12_approach_lane_selection_events.csv"
SIGNAL_EVENTS_CSV = SECTION_PRIORITY_OUTPUT_DIR / "j12_approach_signal_extension_events.csv"
BASELINE_CSV = SECTION_PRIORITY_OUTPUT_DIR / "j12_approach_bus_stats_baseline_current.csv"
PRIORITY_CSV = SECTION_PRIORITY_OUTPUT_DIR / "j12_approach_bus_stats_priority_current.csv"
SUMMARY_TXT = SECTION_PRIORITY_OUTPUT_DIR / "j12_approach_control_summary.txt"
RUNNER_SCRIPT = SECTION_PRIORITY_ASSET_ROOT / "run_j12_approach_joint_control.py"

SECTION_PRIORITY_PLAYBACK_STEP_S = 2.0
SECTION_PRIORITY_PLAYBACK_SPEED = 1.0
SECTION_PRIORITY_PLAYBACK_TIME_COMPENSATION_S = 1708.0


def is_section_priority_control_task(task: Dict[str, Any], scene: Optional[Dict[str, Any]] = None) -> bool:
    text = " ".join(
        [
            str(task.get("algoKey") or ""),
            str(task.get("algoName") or ""),
            str(task.get("typeName") or ""),
            str((scene or {}).get("name") or ""),
        ]
    )
    return task.get("algoKey") == SECTION_PRIORITY_CONTROL_ALGO_KEY or "区段保障" in text


def section_priority_algorithm_entry() -> Dict[str, Any]:
    return {
        "key": SECTION_PRIORITY_CONTROL_ALGO_KEY,
        "name": "区段保障控制",
        "domain": "control",
        "input": "SUMO 路网 + 公交轨迹 + 车道状态",
        "output": "车道诱导 + 绿延控制指令 + 区段通行效果",
        "metric": "区段均速提升 / 指令命中率",
        "status": "registered",
        "implementation": "section_priority_control",
    }


def section_priority_parameter_presets() -> List[Dict[str, Any]]:
    return [
        {
            "key": "section-priority-standard",
            "label": "区段保障默认",
            "description": "J9-J12 区段保障默认策略：J12 进口道车道诱导，绿灯固定延长 15s。",
            "defaults": {
                "fixedExtensionS": 15,
                "distanceTriggerM": 180,
                "laneChangeDurationS": 12,
                "laneChangeCooldownS": 7,
                "queueWeight": 14,
                "speedWeight": 1.5,
                "occupancyWeight": 0.2,
                "leaderGapThresholdM": 75,
                "leaderSpeedThresholdMps": 5,
                "minScoreGain": 4,
            },
        }
    ]


def section_priority_parameter_summary(preset: str, values: Dict[str, Any]) -> str:
    defaults = dict(section_priority_parameter_presets()[0]["defaults"])
    merged = {**defaults, **(values or {})}
    return "%s · 绿延 %ss · 触发 %.0fm · 换道 %.0fs" % (
        preset or "区段保障默认",
        _fmt_num(merged.get("fixedExtensionS"), 15),
        _to_float(merged.get("distanceTriggerM"), 180),
        _to_float(merged.get("laneChangeDurationS"), 12),
    )


def build_section_priority_runtime(
    task: Dict[str, Any],
    scene: Dict[str, Any],
    binding: Dict[str, Any],
    playback_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    playback = dict(playback_context or {})
    now = int(time.time() * 1000)
    started_at = int(playback.get("startedAt") or playback.get("playbackStartedAt") or now)
    sim_time = _current_sim_time(started_at)
    summary = _build_section_control_summary(task, scene, binding, started_at, sim_time)
    return {
        "taskId": task.get("id"),
        "status": "running",
        "startedAt": started_at,
        "updatedAt": now,
        "stoppedAt": None,
        "cursor": int(sim_time),
        "latestFrame": {
            "timestamp": now,
            "simTimeS": sim_time,
            "summary": {
                "sectionControl": summary,
            },
        },
        "source": SECTION_PRIORITY_CONTROL_ALGO_KEY,
        "error": "",
        "binding": binding,
    }


def refresh_section_priority_runtime(
    task: Dict[str, Any],
    scene: Dict[str, Any],
    runtime: Dict[str, Any],
) -> Dict[str, Any]:
    started_at = int(runtime.get("startedAt") or int(time.time() * 1000))
    binding = runtime.get("binding") if isinstance(runtime.get("binding"), dict) else {}
    next_runtime = build_section_priority_runtime(task, scene, binding, {"startedAt": started_at})
    next_runtime["controlCommand"] = runtime.get("controlCommand")
    return next_runtime


def rerun_section_priority_assets(timeout_s: int = 180) -> Dict[str, Any]:
    missing = []
    if shutil.which("sumo") is None:
        missing.append("sumo")
    for module_name in ("traci", "sumolib"):
        if importlib.util.find_spec(module_name) is None:
            missing.append(module_name)
    if missing:
        raise RuntimeError("区段保障重跑依赖缺失：%s。当前仍可使用离线回放结果。" % "、".join(missing))
    if not RUNNER_SCRIPT.is_file():
        raise RuntimeError("区段保障运行脚本不存在：%s" % RUNNER_SCRIPT)
    proc = subprocess.run(
        [sys.executable, str(RUNNER_SCRIPT)],
        cwd=str(SECTION_PRIORITY_ASSET_ROOT),
        text=True,
        capture_output=True,
        timeout=timeout_s,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError("区段保障重跑失败：%s" % (detail or "unknown error"))
    return {
        "status": "succeeded",
        "message": "区段保障算法已重跑并刷新离线结果。",
        "stdout": proc.stdout[-4000:],
    }


def _current_sim_time(started_at: int) -> float:
    elapsed = max(0.0, (int(time.time() * 1000) - started_at) / 1000.0)
    return round(SECTION_PRIORITY_PLAYBACK_TIME_COMPENSATION_S + elapsed * SECTION_PRIORITY_PLAYBACK_SPEED, 1)


def _build_section_control_summary(
    task: Dict[str, Any],
    scene: Dict[str, Any],
    binding: Dict[str, Any],
    started_at: int,
    sim_time: float,
) -> Dict[str, Any]:
    rows = _load_section_rows()
    trials = rows["trials"]
    baseline_records = rows["baseline"]
    priority_records = rows["priority"]
    lane_events = rows["lane_events"]
    signal_events = rows["signal_events"]

    metrics = _section_metrics(trials, baseline_records, priority_records)
    all_commands = _section_command_rows(lane_events, signal_events)
    all_effects = _section_effect_rows(baseline_records, priority_records)
    visible_commands = [row for row in all_commands if float(row.get("triggerSimTimeS") or 0) <= sim_time + 0.5]
    visible_effects = [row for row in all_effects if float(row.get("endSimTimeS") or 0) <= sim_time + 0.5]
    visible_events = _section_event_rows(visible_commands, visible_effects)

    return {
        "taskId": task.get("id"),
        "sceneId": scene.get("id"),
        "simTimeS": sim_time,
        "playbackStepS": SECTION_PRIORITY_PLAYBACK_STEP_S,
        "playbackSpeed": SECTION_PRIORITY_PLAYBACK_SPEED,
        "playbackTimeCompensationS": SECTION_PRIORITY_PLAYBACK_TIME_COMPENSATION_S,
        "source": "section-priority-control",
        "sourceLabel": "SUMO output",
        "scope": "J9_to_J12 / J12 approach",
        "strategy": metrics.get("selectedStrategy") or "ext15_queue_first",
        "media": _section_media(scene, binding, visible_commands, visible_effects, metrics, sim_time),
        "metrics": metrics,
        "commands": visible_commands,
        "effects": visible_effects,
        "events": visible_events,
        "allCommands": all_commands,
        "allEffects": all_effects,
        "currentCommandCount": len(visible_commands),
        "currentEffectCount": len(visible_effects),
        "totalCommandCount": len(all_commands),
        "totalEffectCount": len(all_effects),
        "simulationSummary": {
            "startedAt": started_at,
            "summaryText": _read_text(SUMMARY_TXT),
            "baselineCount": len(baseline_records),
            "priorityCount": len(priority_records),
        },
    }


def _load_section_rows() -> Dict[str, List[Dict[str, Any]]]:
    required = [TRIALS_CSV, LANE_EVENTS_CSV, SIGNAL_EVENTS_CSV, BASELINE_CSV, PRIORITY_CSV]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise RuntimeError("区段保障离线结果缺失：%s" % "；".join(missing))
    return {
        "trials": _read_csv(TRIALS_CSV),
        "lane_events": _read_csv(LANE_EVENTS_CSV),
        "signal_events": _read_csv(SIGNAL_EVENTS_CSV),
        "baseline": _read_csv(BASELINE_CSV),
        "priority": _read_csv(PRIORITY_CSV),
    }


def _read_csv(path: Path) -> List[Dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return [dict(row) for row in csv.DictReader(fh)]


def _read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8").strip()


def _section_metrics(
    trials: List[Dict[str, Any]],
    baseline_records: List[Dict[str, Any]],
    priority_records: List[Dict[str, Any]],
) -> Dict[str, Any]:
    best = _best_trial(trials)
    baseline_avg = _to_float(best.get("baseline_avg_kph"), _mean_kph(baseline_records))
    priority_avg = _to_float(best.get("priority_avg_kph"), _mean_kph(priority_records))
    improvement = _to_float(best.get("improvement_pct"), _percent_gain(baseline_avg, priority_avg))
    return {
        "segment": "J9_to_J12",
        "approach": "J12 approach",
        "selectedStrategy": best.get("strategy") or "ext15_queue_first",
        "fixedExtensionS": _to_float(best.get("fixed_extension_s"), 15),
        "baselineAvgKph": round(baseline_avg, 3),
        "priorityAvgKph": round(priority_avg, 3),
        "improvementPct": round(improvement, 2),
        "baselineCompleted": len(baseline_records),
        "priorityCompleted": len(priority_records),
    }


def _best_trial(trials: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not trials:
        return {}
    return max(trials, key=lambda row: _to_float(row.get("improvement_pct"), -9999))


def _section_command_rows(
    lane_events: List[Dict[str, Any]],
    signal_events: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for index, row in enumerate(lane_events, start=1):
        sim_time = _to_float(row.get("time_s"), 0)
        from_lane = str(row.get("from_lane") or "-")
        to_lane = str(row.get("to_lane") or "-")
        edge_id = str(row.get("edge_id") or "-")
        bus_id = str(row.get("vehicle_id") or "-")
        rows.append(
            {
                "commandId": "section-lane-%03d" % index,
                "kind": "lane-guidance",
                "kindLabel": "车道诱导",
                "busId": bus_id,
                "routeId": str(row.get("route_id") or ""),
                "triggerSimTimeS": sim_time,
                "triggerTime": _sim_label(sim_time),
                "target": "edge %s lane %s" % (edge_id, to_lane),
                "edgeId": edge_id,
                "fromLane": from_lane,
                "toLane": to_lane,
                "scoreGain": _to_float(row.get("score_gain"), 0),
                "command": "建议 %s 从 %s_%s 调整至 %s_%s" % (bus_id, edge_id, from_lane, edge_id, to_lane),
                "commandItems": [
                    {"label": "边", "value": edge_id, "tone": "normal"},
                    {"label": "车道", "value": "%s -> %s" % (from_lane, to_lane), "tone": "good"},
                    {"label": "分数提升", "value": _fmt_num(row.get("score_gain"), 0), "tone": "good"},
                ],
                "requestedSeconds": 0,
                "status": "issued",
                "statusLabel": "已生成",
                "instruction": "按 J12 进口道排队/速度/占有率选择更优车道。",
                "reason": "best_201_lane=%s，score_gain=%s" % (row.get("best_201_lane") or "-", row.get("score_gain") or "0"),
                "tone": "good",
            }
        )
    offset = len(rows)
    for index, row in enumerate(signal_events, start=1):
        sim_time = _to_float(row.get("time_s"), 0)
        bus_id = str(row.get("vehicle_id") or "-")
        requested = _to_float(row.get("fixed_extension_s"), 0)
        rows.append(
            {
                "commandId": "section-signal-%03d" % index,
                "kind": "green-extension",
                "kindLabel": "信号绿延",
                "busId": bus_id,
                "routeId": str(row.get("route_id") or ""),
                "triggerSimTimeS": sim_time,
                "triggerTime": _sim_label(sim_time),
                "target": "J12",
                "edgeId": "",
                "fromLane": "",
                "toLane": "",
                "distanceM": _to_float(row.get("distance_m"), 0),
                "remainingBeforeS": _to_float(row.get("remaining_before_s"), 0),
                "etaS": _to_float(row.get("eta_s"), 0),
                "requestedSeconds": requested,
                "targetPhase": 0,
                "phase": "J12",
                "command": "J12 绿灯延长 %ss" % _fmt_num(requested, 0),
                "commandItems": [
                    {"label": "距离", "value": "%sm" % _fmt_num(row.get("distance_m"), 0), "tone": "normal"},
                    {"label": "剩余", "value": "%ss" % _fmt_num(row.get("remaining_before_s"), 0), "tone": "warn"},
                    {"label": "ETA", "value": "%ss" % _fmt_num(row.get("eta_s"), 0), "tone": "normal"},
                    {"label": "绿延", "value": "%ss" % _fmt_num(requested, 0), "tone": "good"},
                ],
                "status": "issued",
                "statusLabel": "已生成",
                "instruction": "车辆预计无法在当前绿灯内通过，触发固定绿延。",
                "reason": "eta=%ss，remaining=%ss" % (_fmt_num(row.get("eta_s"), 0), _fmt_num(row.get("remaining_before_s"), 0)),
                "tone": "good",
            }
        )
    return sorted(rows, key=lambda item: (float(item.get("triggerSimTimeS") or 0), str(item.get("commandId") or "")))


def _section_effect_rows(
    baseline_records: List[Dict[str, Any]],
    priority_records: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    baseline_by_vehicle = {str(row.get("vehicle_id") or ""): row for row in baseline_records}
    rows = []
    for index, row in enumerate(priority_records, start=1):
        bus_id = str(row.get("vehicle_id") or "")
        baseline = baseline_by_vehicle.get(bus_id, {})
        travel = _to_float(row.get("travel_time_s"), 0)
        baseline_travel = _to_float(baseline.get("travel_time_s"), travel)
        saved = baseline_travel - travel
        speed = _to_float(row.get("avg_speed_kph"), 0)
        baseline_speed = _to_float(baseline.get("avg_speed_kph"), speed)
        end_time = _to_float(row.get("end_time_s"), 0)
        rows.append(
            {
                "commandId": "section-effect-%03d" % index,
                "busId": bus_id,
                "routeId": str(row.get("route_id") or ""),
                "stationName": "J9-J12 区段",
                "triggerTime": _sim_label(_to_float(row.get("start_time_s"), 0)),
                "enterTime": _sim_label(_to_float(row.get("start_time_s"), 0)),
                "leaveTime": _sim_label(end_time),
                "endSimTimeS": end_time,
                "baselineTravelTimeS": baseline_travel,
                "priorityTravelTimeS": travel,
                "travelTime": "%ss" % _fmt_num(travel, 0),
                "baselineSpeedKph": baseline_speed,
                "prioritySpeedKph": speed,
                "speedBefore": "%.2f km/h" % baseline_speed,
                "speedAfter": "%.2f km/h" % speed,
                "redWaitS": _to_float(row.get("red_wait_s"), 0),
                "redWait": "%ss" % _fmt_num(row.get("red_wait_s"), 0),
                "savedSeconds": "%ss" % _fmt_num(saved, 0),
                "optimizationSeconds": round(saved, 2),
                "optimizationTime": "%ss" % _fmt_num(saved, 0),
                "effective": speed >= baseline_speed or saved >= 0,
                "result": "有效" if speed >= baseline_speed or saved >= 0 else "待复核",
                "evidence": "均速 %.2f -> %.2f km/h，红灯等待 %ss" % (
                    baseline_speed,
                    speed,
                    _fmt_num(row.get("red_wait_s"), 0),
                ),
                "queueBefore": "-",
                "queueAfter": "-",
                "delayBefore": "%ss" % _fmt_num(baseline_travel, 0),
                "delayAfter": "%ss" % _fmt_num(travel, 0),
            }
        )
    return sorted(rows, key=lambda item: float(item.get("endSimTimeS") or 0))


def _section_event_rows(
    commands: List[Dict[str, Any]],
    effects: List[Dict[str, Any]],
) -> List[Dict[str, str]]:
    events: List[Dict[str, str]] = []
    for row in commands[-12:]:
        kind_label = str(row.get("kindLabel") or "控制指令")
        events.append(
            {
                "time": str(row.get("triggerTime") or "-"),
                "title": kind_label,
                "detail": str(row.get("command") or row.get("instruction") or ""),
                "tone": "good" if row.get("kind") == "green-extension" else "normal",
            }
        )
    if effects:
        latest = effects[-1]
        events.append(
            {
                "time": str(latest.get("leaveTime") or "-"),
                "title": "优化效果",
                "detail": "%s 完成区段通行，%s，%s" % (
                    latest.get("busId") or "-",
                    latest.get("speedAfter") or "-",
                    latest.get("evidence") or "",
                ),
                "tone": "good" if latest.get("effective") else "warn",
            }
        )
    return events


def _section_media(
    scene: Dict[str, Any],
    binding: Dict[str, Any],
    commands: List[Dict[str, Any]],
    effects: List[Dict[str, Any]],
    metrics: Dict[str, Any],
    sim_time: float,
) -> Dict[str, str]:
    svg = _section_visual_svg(scene, binding, commands, effects, metrics, sim_time)
    data_url = "data:image/svg+xml;charset=utf-8,%s" % quote(svg)
    return {
        "cameraUrl": data_url,
        "cameraType": "svg",
        "bevUrl": data_url,
        "bevType": "svg",
    }


def _section_visual_svg(
    scene: Dict[str, Any],
    binding: Dict[str, Any],
    commands: List[Dict[str, Any]],
    effects: List[Dict[str, Any]],
    metrics: Dict[str, Any],
    sim_time: float,
) -> str:
    width = 960
    height = 540
    lane_y = [206, 248, 290]
    latest_commands = commands[-6:]
    latest_effect = effects[-1] if effects else {}
    lane_commands = [row for row in latest_commands if row.get("kind") == "lane-guidance"]
    signal_commands = [row for row in latest_commands if row.get("kind") == "green-extension"]
    buses = _section_visual_buses(latest_commands, latest_effect, sim_time)
    command_items = "".join(
        "<tspan x='680' dy='%d'>%s %s · %s</tspan>"
        % (
            0 if index == 0 else 24,
            escape(str(row.get("triggerTime") or "-")),
            escape(str(row.get("busId") or "-")),
            escape(str(row.get("command") or row.get("instruction") or ""))[:46],
        )
        for index, row in enumerate(latest_commands[-5:])
    )
    if not command_items:
        command_items = "<tspan x='680' dy='0'>等待区段控制指令进入回放窗口</tspan>"

    bus_shapes = "".join(
        "<g><rect x='{x:.1f}' y='{y:.1f}' width='54' height='20' rx='4' fill='{fill}'/>"
        "<circle cx='{cx1:.1f}' cy='{cy:.1f}' r='4' fill='#111827'/>"
        "<circle cx='{cx2:.1f}' cy='{cy:.1f}' r='4' fill='#111827'/>"
        "<text x='{tx:.1f}' y='{ty:.1f}' font-size='11' font-weight='700' fill='white'>{label}</text></g>".format(
            x=bus["x"],
            y=bus["y"],
            fill=bus["fill"],
            cx1=bus["x"] + 11,
            cx2=bus["x"] + 43,
            cy=bus["y"] + 22,
            tx=bus["x"] + 6,
            ty=bus["y"] + 14,
            label=escape(bus["label"]),
        )
        for bus in buses
    )

    lane_arrows = "".join(
        "<path d='M {x1} {y1} C {cx} {cy}, {cx} {ty}, {x2} {ty}' fill='none' stroke='#2563eb' "
        "stroke-width='3' marker-end='url(#arrow)'/><text x='{tx}' y='{label_y}' font-size='12' fill='#1d4ed8'>"
        "{label}</text>".format(
            x1=468,
            y1=lane_y[int(_to_float(row.get("fromLane"), 1)) % 3],
            cx=520 + index * 18,
            cy=178,
            x2=600,
            ty=lane_y[int(_to_float(row.get("toLane"), 1)) % 3],
            tx=508,
            label_y=160 + index * 18,
            label=escape("%s 换道 %s->%s" % (row.get("busId") or "-", row.get("fromLane") or "-", row.get("toLane") or "-")),
        )
        for index, row in enumerate(lane_commands[-3:])
    )

    signal_badge = (
        "<rect x='710' y='154' width='128' height='40' rx='8' fill='#dcfce7' stroke='#16a34a'/>"
        "<text x='724' y='179' font-size='14' font-weight='700' fill='#166534'>J12 绿延 %ss</text>"
        % escape(_fmt_num(signal_commands[-1].get("requestedSeconds"), 0))
        if signal_commands
        else "<rect x='710' y='154' width='128' height='40' rx='8' fill='#f8fafc' stroke='#cbd5e1'/>"
             "<text x='728' y='179' font-size='14' font-weight='700' fill='#475569'>J12 待触发</text>"
    )
    title = escape(str(scene.get("name") or "区段保障仿真"))
    target = escape(str(binding.get("targetLabel") or binding.get("targetId") or "J9-J12"))
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
  <defs>
    <marker id="arrow" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
      <path d="M0,0 L0,6 L7,3 z" fill="#2563eb"/>
    </marker>
  </defs>
  <rect width="960" height="540" fill="#f8fafc"/>
  <rect x="28" y="28" width="904" height="484" rx="16" fill="#ffffff" stroke="#e2e8f0"/>
  <text x="56" y="68" font-size="22" font-weight="700" fill="#0f172a">J9-J12 区段保障回放</text>
  <text x="56" y="94" font-size="13" fill="#64748b">{title} · {target} · 仿真 {_fmt_num(sim_time, 0)}s</text>

  <rect x="70" y="170" width="610" height="160" rx="14" fill="#e5e7eb"/>
  <line x1="96" y1="206" x2="654" y2="206" stroke="#ffffff" stroke-width="2" stroke-dasharray="16 12"/>
  <line x1="96" y1="248" x2="654" y2="248" stroke="#ffffff" stroke-width="2" stroke-dasharray="16 12"/>
  <line x1="96" y1="290" x2="654" y2="290" stroke="#ffffff" stroke-width="2" stroke-dasharray="16 12"/>
  <text x="92" y="154" font-size="13" fill="#334155">J9</text>
  <text x="625" y="154" font-size="13" fill="#334155">J12 approach</text>
  <rect x="644" y="158" width="16" height="184" rx="3" fill="#334155"/>
  <circle cx="652" cy="184" r="6" fill="#22c55e"/>
  <circle cx="652" cy="206" r="6" fill="#111827" opacity="0.35"/>
  <circle cx="652" cy="228" r="6" fill="#111827" opacity="0.35"/>
  {bus_shapes}
  {lane_arrows}
  {signal_badge}

  <rect x="56" y="374" width="276" height="86" rx="10" fill="#f8fafc" stroke="#e2e8f0"/>
  <text x="78" y="404" font-size="13" fill="#64748b">基线均速</text>
  <text x="78" y="434" font-size="26" font-weight="700" fill="#0f172a">{_fmt_num(metrics.get("baselineAvgKph"), 0)} km/h</text>
  <rect x="356" y="374" width="276" height="86" rx="10" fill="#f8fafc" stroke="#e2e8f0"/>
  <text x="378" y="404" font-size="13" fill="#64748b">优化均速</text>
  <text x="378" y="434" font-size="26" font-weight="700" fill="#166534">{_fmt_num(metrics.get("priorityAvgKph"), 0)} km/h</text>
  <rect x="656" y="374" width="220" height="86" rx="10" fill="#f8fafc" stroke="#e2e8f0"/>
  <text x="678" y="404" font-size="13" fill="#64748b">提升率</text>
  <text x="678" y="434" font-size="26" font-weight="700" fill="#166534">{_fmt_num(metrics.get("improvementPct"), 0)}%</text>

  <text x="680" y="238" font-size="14" font-weight="700" fill="#0f172a">最近控制指令</text>
  <text x="680" y="266" font-size="12" fill="#475569">{command_items}</text>
</svg>"""


def _section_visual_buses(
    commands: List[Dict[str, Any]],
    latest_effect: Dict[str, Any],
    sim_time: float,
) -> List[Dict[str, Any]]:
    latest_by_bus: Dict[str, Dict[str, Any]] = {}
    for row in commands:
        bus_id = str(row.get("busId") or "")
        if bus_id:
            latest_by_bus[bus_id] = row
    if latest_effect.get("busId"):
        latest_by_bus[str(latest_effect.get("busId"))] = latest_effect
    if not latest_by_bus:
        latest_by_bus["bus_new_0.0"] = {"busId": "bus_new_0.0", "triggerSimTimeS": sim_time, "toLane": 1}

    buses = []
    for index, row in enumerate(list(latest_by_bus.values())[-5:]):
        trigger = _to_float(row.get("triggerSimTimeS") or row.get("endSimTimeS"), sim_time)
        lane = int(_to_float(row.get("toLane"), index % 3)) % 3
        progress = ((sim_time - trigger) % 80) / 80
        x = 120 + progress * 440 + index * 16
        buses.append(
            {
                "x": min(598, max(104, x)),
                "y": [194, 236, 278][lane] - 10,
                "fill": "#16a34a" if row.get("kind") == "green-extension" else "#2563eb",
                "label": _short_bus_id(str(row.get("busId") or row.get("vehicle_id") or "bus")),
            }
        )
    return buses


def _short_bus_id(value: str) -> str:
    text = value.replace("v3_target_", "").replace("bus_new_", "bus")
    return text[:9] or "bus"


def _mean_kph(records: List[Dict[str, Any]]) -> float:
    speeds = [_to_float(row.get("avg_speed_kph"), 0) for row in records]
    speeds = [value for value in speeds if value > 0]
    return sum(speeds) / len(speeds) if speeds else 0.0


def _percent_gain(before: float, after: float) -> float:
    if before == 0:
        return 0.0
    return (after - before) / before * 100.0


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _fmt_num(value: Any, default: float = 0.0) -> str:
    number = _to_float(value, default)
    if number.is_integer():
        return str(int(number))
    return ("%.2f" % number).rstrip("0").rstrip(".")


def _sim_label(value: Any) -> str:
    return "仿真 %ss" % _fmt_num(value, 0)
