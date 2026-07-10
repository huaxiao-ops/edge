from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import statistics
import sys
import textwrap
import time
from collections import defaultdict
from datetime import datetime
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Iterable


class UserFacingError(RuntimeError):
    """Error already formatted for non-developer users."""


PACKAGE_DIR = Path(__file__).resolve().parent
SOURCE_DIR = PACKAGE_DIR / "源代码"
CONFIG_PATH = PACKAGE_DIR / "配置与接口" / "02_model_config.yaml"
EXAMPLE_DIR = PACKAGE_DIR / "示例与验证"
BASE_RESULT_DIR = EXAMPLE_DIR / "总启动运行结果"
ONE_CLICK_SCENE_ROOT = EXAMPLE_DIR / "一键运行场景"
STANDARD_SCENE_SUBDIR = "03_8_5_12统一基础场景"
STANDARD_SUMOCFG_NAME = "v3_base_8_5_to_12.sumocfg"
SAMPLING_PERIOD_S = 1.0
HORIZONS = [60, 30, 20, 15, 12]
REQUIRED_SCENE_FILES = [
    "v3_base_8_5_to_12.sumocfg",
    "v3_base_8_5_to_12.net.xml",
    "v3_base_8_5_to_12.rou.xml",
    "v3_background_enterflow_medium.rou.xml",
    "v3_original_busline.rou.xml",
    "v3_original_busstop.add.xml",
    "v3_background_morning_hour_flow.add.xml",
    "v3_base_8_5_to_12.add.xml",
]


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


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="一键运行 v3_stage_c.1 在线感知、ETA预测与headway判别模块。"
    )
    parser.add_argument("--gui", action="store_true", help="使用 sumo-gui 图形界面运行；默认使用 sumo 无界面运行。")
    parser.add_argument("--check-only", action="store_true", help="只检查环境和输入文件，不启动 SUMO。")
    parser.add_argument("--scene-dir", type=str, default="", help="可选：手动指定 v3 仿真基线根目录。")
    parser.add_argument("--sumocfg", type=str, default="", help="可选：手动指定当前 v3 基线的 .sumocfg 文件。")
    parser.add_argument("--output-dir", type=str, default="", help="可选：手动指定运行结果根目录；实际结果仍写入其下的时间戳子目录。")
    parser.add_argument("--max-steps", type=int, default=6000, help="最大仿真步数，默认 6000。")
    parser.add_argument("--verbose", action="store_true", help="更高频输出终端运行摘要。")
    parser.add_argument("--debug", action="store_true", help="出现未预期错误时输出 Python 堆栈。")
    return parser.parse_args()


def parse_args() -> argparse.Namespace:
    """Backward-compatible alias for older notes."""
    return parse_arguments()


def fail(message: str) -> None:
    raise UserFacingError(message)


def jsonable(obj: Any) -> Any:
    if hasattr(obj, "__dataclass_fields__"):
        return {k: jsonable(v) for k, v in asdict(obj).items()}
    if isinstance(obj, dict):
        return {k: jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [jsonable(v) for v in obj]
    return obj


def write_csv(path: Path, fields: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(jsonable(row), ensure_ascii=False, sort_keys=True) + "\n")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).strip() + "\n", encoding="utf-8")


class TeeLogger:
    """Write console text both to terminal and run_console.log."""

    def __init__(self, original: Any, log_file: Any):
        self.original = original
        self.log_file = log_file

    def write(self, text: str) -> int:
        self.original.write(text)
        self.log_file.write(text)
        return len(text)

    def flush(self) -> None:
        self.original.flush()
        self.log_file.flush()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_scalar(value: str) -> Any:
    value = value.strip()
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    try:
        if any(ch in value for ch in [".", "e", "E"]):
            return float(value)
        return int(value)
    except ValueError:
        return value


def load_simple_yaml(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        fail(f"未找到模型配置文件：{path}")
    data: dict[str, dict[str, Any]] = {}
    current: str | None = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not line.startswith(" ") and line.endswith(":"):
            current = line[:-1].strip()
            data[current] = {}
            continue
        if current and ":" in line:
            key, value = line.split(":", 1)
            data[current][key.strip()] = parse_scalar(value)
    return data


def resolve_package_paths(args: argparse.Namespace) -> dict[str, Path]:
    """Resolve all package-relative paths without depending on a local absolute workspace."""
    result_base = Path(args.output_dir).expanduser().resolve() if args.output_dir else BASE_RESULT_DIR
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    result_dir = result_base / timestamp
    return {
        "package_dir": PACKAGE_DIR,
        "source_dir": SOURCE_DIR,
        "config_path": CONFIG_PATH,
        "example_dir": EXAMPLE_DIR,
        "one_click_scene_root": ONE_CLICK_SCENE_ROOT,
        "result_base": result_base,
        "result_dir": result_dir,
        "run_scene_copy": result_dir / "sumo_scene_copy",
    }


def apply_config_from_yaml(cfg: Any, yaml_data: dict[str, dict[str, Any]]) -> None:
    for section in ["prediction", "headway"]:
        for key, value in yaml_data.get(section, {}).items():
            if hasattr(cfg, key):
                setattr(cfg, key, value)
    signal = yaml_data.get("signal_priority", {})
    for key, value in signal.items():
        if key == "delta_green_requested_s":
            continue
        if hasattr(cfg, key):
            setattr(cfg, key, value)


def resolve_sumo_executable(gui: bool) -> tuple[Path, Path | None, list[str]]:
    exe_name = "sumo-gui" if gui else "sumo"
    exe_file = exe_name + ".exe" if os.name == "nt" else exe_name
    warnings: list[str] = []
    sumo_home_raw = os.environ.get("SUMO_HOME", "").strip()
    sumo_home = Path(sumo_home_raw) if sumo_home_raw else None
    candidates: list[Path] = []
    if sumo_home:
        candidates.append(sumo_home / "bin" / exe_file)
    which = shutil.which(exe_name) or shutil.which(exe_file)
    if which:
        candidates.append(Path(which))
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve(), sumo_home, warnings
    if sumo_home and not (sumo_home / "bin").exists():
        fail(f"SUMO_HOME 已设置，但不存在 bin 目录：{sumo_home / 'bin'}")
    if not sumo_home:
        warnings.append("未设置 SUMO_HOME，且未在 PATH 中找到 SUMO 可执行文件。")
    fail(
        "未找到 SUMO 可执行文件。请安装 SUMO，并设置 SUMO_HOME，或把 sumo/sumo-gui 加入 PATH。"
    )


def resolve_sumo_tools(sumo_exe: Path, sumo_home: Path | None) -> Path:
    candidates: list[Path] = []
    if sumo_home:
        candidates.append(sumo_home / "tools")
    candidates.append(sumo_exe.parent.parent / "tools")
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    fail(
        "未找到 SUMO tools 目录，无法导入 TraCI。请确认 SUMO_HOME/tools 存在。"
    )


def validate_scene_root(root: Path) -> Path:
    required = Path(STANDARD_SCENE_SUBDIR) / STANDARD_SUMOCFG_NAME
    if not (root / required).exists():
        fail(f"场景目录不完整，缺少：{root / required}")
    scene_dir = root / STANDARD_SCENE_SUBDIR
    missing = [name for name in REQUIRED_SCENE_FILES if not (scene_dir / name).exists()]
    if missing:
        fail(f"场景目录缺少运行必需文件：{', '.join(missing)}\n目录：{scene_dir}")
    return root.resolve()


def scene_root_from_sumocfg(sumocfg_raw: str) -> Path:
    sumocfg = Path(sumocfg_raw).expanduser().resolve()
    if not sumocfg.exists():
        fail(f"手动指定的 SUMO 配置文件不存在：{sumocfg}")
    if sumocfg.name != STANDARD_SUMOCFG_NAME:
        fail(
            "当前总启动入口面向 v3 正式基线运行，--sumocfg 需指向 "
            f"`{STANDARD_SUMOCFG_NAME}`。收到：{sumocfg.name}"
        )
    if sumocfg.parent.name != STANDARD_SCENE_SUBDIR:
        fail(
            "当前 SumoInputAdapter 需要标准 v3 场景布局："
            f"`.../{STANDARD_SCENE_SUBDIR}/{STANDARD_SUMOCFG_NAME}`。\n收到：{sumocfg}"
        )
    return validate_scene_root(sumocfg.parent.parent)


def find_scene_root(manual_scene: str = "", manual_sumocfg: str = "") -> Path:
    required = Path(STANDARD_SCENE_SUBDIR) / STANDARD_SUMOCFG_NAME
    if manual_sumocfg:
        return scene_root_from_sumocfg(manual_sumocfg)
    if manual_scene:
        root = Path(manual_scene).expanduser().resolve()
        return validate_scene_root(root)

    if (ONE_CLICK_SCENE_ROOT / required).exists():
        return validate_scene_root(ONE_CLICK_SCENE_ROOT)

    candidates: list[Path] = []
    stage2 = PACKAGE_DIR.parent.parent
    preferred = stage2 / "v3_统一基础仿真场景与交接包" / "09_打包发布" / "仿真基线"
    candidates.append(preferred)
    candidates.append(stage2 / "v3_统一基础仿真场景与交接包")
    candidates.append(PACKAGE_DIR.parent)
    for base in candidates:
        if (base / required).exists():
            return validate_scene_root(base)

    matches = []
    for base in [stage2, PACKAGE_DIR.parent]:
        if base.exists():
            matches.extend(base.rglob(STANDARD_SUMOCFG_NAME))
    for sumocfg in matches:
        if sumocfg.parent.name == STANDARD_SCENE_SUBDIR:
            return validate_scene_root(sumocfg.parent.parent)
    fail(
        "未找到 v3 基础仿真场景。请确认上级目录存在 v3_统一基础仿真场景与交接包，"
        "或使用 --scene-dir / --sumocfg 手动指定仿真基线。"
    )


def ensure_one_click_scene(source_scene_root: Path) -> Path:
    """Copy only the SUMO files required by the one-click run into the package."""
    target_scene_dir = ONE_CLICK_SCENE_ROOT / STANDARD_SCENE_SUBDIR
    source_scene_dir = source_scene_root / STANDARD_SCENE_SUBDIR
    target_scene_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name in REQUIRED_SCENE_FILES:
        src = source_scene_dir / name
        dst = target_scene_dir / name
        if not src.exists():
            fail(f"正式 v3 基线缺少运行必需文件，无法生成一键运行场景：{src}")
        if not dst.exists() or sha256_file(src) != sha256_file(dst):
            shutil.copy2(src, dst)
            copied.append(name)
    # sumocfg writes relative outputs into ../07_无控制验证运行; keep only the directory.
    (ONE_CLICK_SCENE_ROOT / "07_无控制验证运行").mkdir(parents=True, exist_ok=True)
    if copied:
        print(f"[场景] 已同步一键运行场景最小文件集合：{', '.join(copied)}")
    else:
        print("[场景] 一键运行场景已存在，且与正式基线必需文件一致。")
    return validate_scene_root(ONE_CLICK_SCENE_ROOT)


def check_writable(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    probe = path / ".write_test.tmp"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        fail(f"输出目录不可写：{path}\n原因：{exc}")


def import_runtime_modules(sumo_tools: Path, sumo_exe: Path) -> dict[str, Any]:
    if not SOURCE_DIR.exists():
        fail(f"未找到源码目录：{SOURCE_DIR}")
    if str(sumo_tools) not in sys.path:
        sys.path.insert(0, str(sumo_tools))
    if str(SOURCE_DIR) not in sys.path:
        sys.path.insert(0, str(SOURCE_DIR))
    try:
        import adapters.sumo_input_adapter as sumo_input_adapter
        from adapters.sumo_dispatch_plan_adapter import SumoDispatchPlanAdapter
        from core.config import default_config
        from core.headway_classifier import actual_status, classify_pair
        from core.prediction_core import predict_vehicle
        from core.signal_scenario_predictor import predict_signal_scenario
    except ImportError as exc:
        fail(
            "源码模块导入失败。请确认 SUMO 的 TraCI 可用，且“源代码/core、源代码/adapters”完整。\n"
            f"具体缺失：{exc}"
        )
    sumo_input_adapter.SUMO_BIN = sumo_exe
    return {
        "SumoInputAdapter": sumo_input_adapter.SumoInputAdapter,
        "SumoDispatchPlanAdapter": SumoDispatchPlanAdapter,
        "default_config": default_config,
        "actual_status": actual_status,
        "classify_pair": classify_pair,
        "predict_vehicle": predict_vehicle,
        "predict_signal_scenario": predict_signal_scenario,
    }


def static_control_audit() -> dict[str, Any]:
    forbidden_patterns = [
        ".slowDown(",
        ".setSpeed(",
        ".setPhase(",
        ".setPhaseDuration(",
        ".changeLane(",
        ".moveTo(",
    ]
    core_traci_hits = []
    forbidden_hits = []
    for py in SOURCE_DIR.rglob("*.py"):
        text = py.read_text(encoding="utf-8", errors="ignore")
        rel = py.relative_to(SOURCE_DIR)
        for i, line in enumerate(text.splitlines(), 1):
            if rel.parts and rel.parts[0] == "core" and "import traci" in line:
                core_traci_hits.append(f"{rel}:{i}:{line.strip()}")
            if any(pattern in line for pattern in forbidden_patterns):
                forbidden_hits.append(f"{rel}:{i}:{line.strip()}")
    return {
        "core_traci_import_count": len(core_traci_hits),
        "core_traci_hits": core_traci_hits,
        "forbidden_control_call_count": len(forbidden_hits),
        "forbidden_control_hits": forbidden_hits,
    }


def print_loaded_config(cfg: Any, config_path: Path) -> None:
    rows = [
        ("采样周期", SAMPLING_PERIOD_S, "s"),
        ("公交速度平滑窗口", cfg.bus_speed_window_s, "s"),
        ("车道速度平滑窗口", cfg.lane_speed_window_s, "s"),
        ("公交速度权重", cfg.bus_speed_weight, "-"),
        ("车道速度权重", cfg.lane_speed_weight, "-"),
        ("最低有效速度", cfg.v_min_mps, "m/s"),
        ("基础停站时间", cfg.planned_base_dwell_s, "s"),
        ("计划Headway", cfg.planned_headway_s, "s"),
        ("偏早阈值", cfg.on_time_min_s, "s"),
        ("偏晚阈值", cfg.on_time_max_s, "s"),
        ("固定绿延值", cfg.delta_green_fixed_s, "s"),
        ("请求提前量", cfg.request_lead_time_s, "s"),
        ("倒计时禁发阈值", cfg.green_countdown_s, "s"),
        ("信号周期补偿方式", cfg.signal_transition_model, "-"),
    ]
    print("\n[配置] 已加载模型配置：")
    print(f"  {config_path}")
    for name, value, unit in rows:
        print(f"  - {name}: {value} {unit}")


def locate_sumo_binary(gui: bool) -> tuple[Path, Path | None, list[str]]:
    """Required entry-point function name; delegates to the SUMO resolver."""
    return resolve_sumo_executable(gui)


def load_runtime_configuration(paths: dict[str, Path], modules: dict[str, Any]) -> Any:
    yaml_data = load_simple_yaml(paths["config_path"])
    cfg = modules["default_config"]()
    apply_config_from_yaml(cfg, yaml_data)
    print_loaded_config(cfg, paths["config_path"])
    return cfg


def check_runtime_environment(paths: dict[str, Path], scene_root: Path, sumo_exe: Path, sumo_tools: Path, audit: dict[str, Any]) -> None:
    if sys.version_info < (3, 10):
        fail(f"Python 版本过低：{sys.version.split()[0]}。建议使用 Python 3.10 或更高版本。")
    if not sumo_exe.exists():
        fail(f"SUMO 可执行文件不存在：{sumo_exe}")
    if not sumo_tools.exists():
        fail(f"SUMO tools 目录不存在：{sumo_tools}")
    if not paths["source_dir"].exists():
        fail(f"源码目录不存在：{paths['source_dir']}")
    if not paths["config_path"].exists():
        fail(f"模型配置文件不存在：{paths['config_path']}")
    validate_scene_root(scene_root)
    check_writable(paths["result_dir"])
    if audit["core_traci_import_count"] != 0:
        fail("core 目录出现 TraCI 依赖，停止运行。")
    if audit["forbidden_control_call_count"] != 0:
        fail("检测到 slowDown/setSpeed/setPhase/changeLane/moveTo 等禁止控制调用，停止运行。")


def initialize_adapters(adapter_cls: Any, scene_root: Path, run_scene_copy: Path) -> Any:
    return adapter_cls(scene_root, run_scene_copy)


def start_sumo(adapter: Any, result_dir: Path) -> None:
    adapter.prepare_run_copy()
    adapter.start(result_dir / "sumo_readonly_run.log")


def shutdown_runtime(adapter: Any | None) -> None:
    if adapter is None:
        return
    try:
        adapter.close()
    except Exception as exc:
        print(f"[清理警告] TraCI/SUMO 关闭时返回异常：{exc}")


def snapshot_to_json(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "sim_time_s": snapshot["sim_time_s"],
        "vehicles": {k: jsonable(v) for k, v in snapshot["vehicles"].items()},
        "lanes": {k: jsonable(v) for k, v in snapshot["lanes"].items()},
        "signal": jsonable(snapshot["signal"]),
    }


def update_actuals(actuals: dict[str, dict[str, float]], vehicle: Any) -> None:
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


def prediction_row(mode: str, vehicle: Any, pred: Any) -> dict[str, Any]:
    t = int(round(float(pred.sim_time_s)))
    return {
        "event_id": f"{mode}-PREDICT-{t}-{pred.bus_id}",
        "trace_id": f"{mode}-{t}-{pred.bus_id}",
        "sim_time_s": pred.sim_time_s,
        "bus_id": pred.bus_id,
        "edge_id": vehicle.edge_id,
        "lane_id": vehicle.lane_id,
        "lane_position_m": vehicle.lane_position_m,
        "route_index": vehicle.route_index,
        "stage": vehicle.current_stage,
        "speed_mps": vehicle.speed_mps,
        "effective_speed_mps": pred.effective_speed_mps,
        "effective_speed_source": pred.effective_speed_source,
        "distance_to_upstream_stop_m": vehicle.distance_to_upstream_stop_m,
        "distance_to_stopline_m": vehicle.distance_to_stopline_m,
        "distance_stopline_to_clearance_m": vehicle.distance_stopline_to_clearance_m,
        "distance_clearance_to_downstream_stop_m": vehicle.distance_clearance_to_downstream_stop_m,
        "eta_upstream_stop_arrival_s": pred.eta_upstream_stop_arrival_s,
        "eta_upstream_stop_departure_s": pred.eta_upstream_stop_departure_s,
        "eta_stopline_s": pred.eta_stopline_s,
        "eta_clearance_s": pred.eta_clearance_s,
        "eta_j9_downstream_stop_s": pred.eta_j9_downstream_stop_s,
        "route_time_to_upstream_s": pred.route_time_to_upstream_s,
        "route_time_to_stopline_s": pred.route_time_to_stopline_s,
        "estimated_crossing_time_s": pred.estimated_crossing_time_s,
        "route_time_clearance_to_downstream_s": pred.route_time_clearance_to_downstream_s,
        "planned_base_dwell_s": pred.planned_base_dwell_s,
        "served_dwell_s": pred.served_dwell_s,
        "station_time_s": pred.station_time_s,
        "station_dwell_source": pred.station_dwell_source,
        "station_dwell_stage": pred.station_dwell_stage,
        "queue_time_s": pred.queue_time_s,
        "queue_vehicle_count_ahead": pred.queue_vehicle_count_ahead,
        "queue_length_ahead_m": pred.queue_length_ahead_m,
        "queue_observation_complete": pred.queue_observation_complete,
        "queue_source": pred.queue_source,
        "queue_confidence": pred.queue_confidence,
        "signal_time_s": pred.signal_time_s,
        "prediction_confidence": pred.confidence_level,
        "confidence_reasons": "|".join(pred.confidence_reasons),
        "missing_inputs": "|".join(pred.missing_inputs),
        "actual_upstream_arrival_s": vehicle.upstream_stop_arrival_time_s,
        "actual_upstream_departure_s": vehicle.upstream_stop_departure_time_s,
        "actual_stopline_time_s": vehicle.actual_stopline_time_s,
        "actual_clearance_time_s": vehicle.actual_clearance_time_s,
        "actual_downstream_arrival_s": vehicle.actual_downstream_arrival_s,
        "data_quality": json.dumps(jsonable(pred.data_quality), ensure_ascii=False, sort_keys=True),
    }


def headway_row(mode: str, headway: Any) -> dict[str, Any]:
    t = int(round(float(headway.sim_time_s)))
    return {
        "event_id": f"{mode}-CLASSIFY-{t}-{headway.pair_id}",
        "trace_id": f"{mode}-{t}-{headway.pair_id}",
        **jsonable(headway),
        "confidence_reasons": "|".join(headway.confidence_reasons),
        "instability_reasons": "|".join(headway.instability_reasons),
        "missing_inputs": "|".join(headway.missing_inputs),
    }


def signal_row(mode: str, scenario: Any) -> dict[str, Any]:
    t = int(round(float(scenario.sim_time_s)))
    return {
        "event_id": f"{mode}-DECIDE-{t}-{scenario.pair_id}",
        "trace_id": f"{mode}-{t}-{scenario.pair_id}",
        **jsonable(scenario),
    }


def process_perception(mode: str, sim_time: float, vehicle: Any) -> dict[str, Any]:
    """Build a PERCEIVE event from the canonical VehicleState emitted by the adapter."""
    t = int(round(sim_time))
    return {
        "event_id": f"{mode}-PERCEIVE-{t}-{vehicle.bus_id}",
        "trace_id": f"{mode}-{t}-{vehicle.bus_id}",
        "event_type": "PERCEIVE",
        "sim_time_s": sim_time,
        "vehicle_id": vehicle.bus_id,
        "is_loaded": vehicle.is_loaded,
        "edge_id": vehicle.edge_id,
        "lane_id": vehicle.lane_id,
        "lane_position_m": vehicle.lane_position_m,
        "current_stage": vehicle.current_stage,
        "speed_mps": vehicle.speed_mps,
        "acceleration_mps2": vehicle.acceleration_mps2,
        "distance_to_upstream_stop_m": vehicle.distance_to_upstream_stop_m,
        "distance_to_stopline_m": vehicle.distance_to_stopline_m,
        "distance_stopline_to_clearance_m": vehicle.distance_stopline_to_clearance_m,
        "distance_clearance_to_downstream_stop_m": vehicle.distance_clearance_to_downstream_stop_m,
        "station_remaining_s": vehicle.station_remaining_s,
        "data_quality": json.dumps(jsonable(vehicle.data_quality), ensure_ascii=False, sort_keys=True),
    }


def process_prediction(mode: str, vehicle: Any, lane: Any, signal: Any, cfg: Any, predict_vehicle: Any) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """Call core.prediction_core.predict_vehicle and format logs."""
    pred = predict_vehicle(vehicle, lane, signal, cfg)
    prow = prediction_row(mode, vehicle, pred)
    event = {
        "event_id": prow["event_id"],
        "trace_id": prow["trace_id"],
        "event_type": "PREDICT",
        "sim_time_s": pred.sim_time_s,
        "vehicle_id": vehicle.bus_id,
        "eta_upstream_stop_arrival_s": pred.eta_upstream_stop_arrival_s,
        "eta_upstream_stop_departure_s": pred.eta_upstream_stop_departure_s,
        "eta_stopline_s": pred.eta_stopline_s,
        "eta_clearance_s": pred.eta_clearance_s,
        "eta_j9_downstream_stop_s": pred.eta_j9_downstream_stop_s,
        "station_time_s": pred.station_time_s,
        "queue_time_s": pred.queue_time_s,
        "signal_time_s": pred.signal_time_s,
        "prediction_confidence": pred.confidence_level,
    }
    return pred, prow, event


def process_headway_classification(
    mode: str,
    sim_time: float,
    pair_id: str,
    front_vehicle: Any,
    rear_vehicle: Any,
    front_pred: Any,
    rear_pred: Any,
    cfg: Any,
    classify_pair: Any,
    stability: dict[str, dict[str, Any]],
) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """Call HeadwayClassifier and add stability/flip counters in the launch layer."""
    h = classify_pair(sim_time, pair_id, front_vehicle, rear_vehicle, front_pred, rear_pred, cfg)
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
    hrow = headway_row(mode, h)
    event = {
        "event_id": hrow["event_id"],
        "trace_id": hrow["trace_id"],
        "event_type": "CLASSIFY",
        "sim_time_s": sim_time,
        "pair_id": pair_id,
        "front_bus_id": front_vehicle.bus_id,
        "rear_bus_id": rear_vehicle.bus_id,
        "predicted_headway_s": h.predicted_headway_s,
        "predicted_status": h.predicted_status,
        "classification_stable_duration_s": h.classification_stable_duration_s,
        "classification_flip_count": h.classification_flip_count,
    }
    return h, hrow, event


def process_signal_scenario(mode: str, headway: Any, rear_prediction: Any, signal: Any, cfg: Any, predict_signal_scenario: Any) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """Call SignalScenarioPredictor; this remains monitor_only and never controls SUMO."""
    scenario = predict_signal_scenario(headway, rear_prediction, signal, cfg)
    srow = signal_row(mode, scenario)
    event = {
        "event_id": srow["event_id"],
        "trace_id": srow["trace_id"],
        "event_type": "DECIDE_MONITOR_ONLY",
        "sim_time_s": scenario.sim_time_s,
        "pair_id": scenario.pair_id,
        "bus_id": scenario.bus_id,
        "clearance_margin_s": scenario.clearance_margin_s,
        "clearance_margin_category": scenario.clearance_margin_category,
        "theoretical_request": scenario.theoretical_request,
        "request_reason": scenario.request_reason,
        "action_type": scenario.action_type,
        "control_action_issued": scenario.control_action_issued,
    }
    return scenario, srow, event


def process_feedback(mode: str, sim_time: float, vehicle: Any, actuals: dict[str, dict[str, float]], feedback_seen: set[tuple[str, str]]) -> list[dict[str, Any]]:
    """Record actual milestone events once they become observable."""
    update_actuals(actuals, vehicle)
    fields = [
        ("upstream_stop_arrival", vehicle.upstream_stop_arrival_time_s),
        ("upstream_stop_departure", vehicle.upstream_stop_departure_time_s),
        ("j9_stopline", vehicle.actual_stopline_time_s),
        ("j9_clearance", vehicle.actual_clearance_time_s),
        ("j9_downstream_arrival", vehicle.actual_downstream_arrival_s),
    ]
    rows: list[dict[str, Any]] = []
    t = int(round(sim_time))
    for event_name, value in fields:
        key = (vehicle.bus_id, event_name)
        if value is None or key in feedback_seen:
            continue
        feedback_seen.add(key)
        rows.append(
            {
                "event_id": f"{mode}-FEEDBACK-{t}-{vehicle.bus_id}-{event_name}",
                "trace_id": f"{mode}-{t}-{vehicle.bus_id}",
                "event_type": "FEEDBACK",
                "sim_time_s": sim_time,
                "vehicle_id": vehicle.bus_id,
                "feedback_event": event_name,
                "actual_time_s": float(value),
            }
        )
    return rows


def run_prediction_loop(adapter: Any, modules: dict[str, Any], cfg: Any, max_steps: int, verbose: bool = False) -> dict[str, Any]:
    predict_vehicle = modules["predict_vehicle"]
    classify_pair = modules["classify_pair"]
    predict_signal_scenario = modules["predict_signal_scenario"]

    canonical_rows: list[dict[str, Any]] = []
    prediction_rows: list[dict[str, Any]] = []
    headway_rows: list[dict[str, Any]] = []
    signal_rows: list[dict[str, Any]] = []
    event_rows: list[dict[str, Any]] = []
    actuals: dict[str, dict[str, float]] = {}
    stability = defaultdict(lambda: {"status": None, "since": None, "flips": 0})
    feedback_seen: set[tuple[str, str]] = set()
    progress_interval_s = 60 if verbose else 300

    started = time.time()
    for step in range(max_steps):
        snapshot = adapter.step()
        canonical_rows.append(snapshot_to_json(snapshot))
        sim_time = float(snapshot["sim_time_s"])
        vehicles = snapshot["vehicles"]
        lane = snapshot["lanes"].get("j9_approach")
        signal = snapshot["signal"]
        target_ids = sorted(vehicles, key=lambda vid: vehicles[vid].sequence)

        preds: dict[str, Any] = {}
        step_prediction_confidence_anomalies = 0
        for vid in target_ids:
            vehicle = vehicles[vid]
            event_rows.append(process_perception("fullrun", sim_time, vehicle))
            pred, prow, pevent = process_prediction("fullrun", vehicle, lane, signal, cfg, predict_vehicle)
            preds[vid] = pred
            prediction_rows.append(prow)
            event_rows.append(pevent)
            event_rows.extend(process_feedback("fullrun", sim_time, vehicle, actuals, feedback_seen))
            if pred.confidence_level in {"low", "unavailable"}:
                step_prediction_confidence_anomalies += 1

        current_headway_status = defaultdict(int)
        current_theoretical_request_count = 0
        current_pair_count = 0
        for i in range(len(target_ids) - 1):
            front_id = target_ids[i]
            rear_id = target_ids[i + 1]
            pair_id = f"pair_{i + 1:02d}"
            h, hrow, hevent = process_headway_classification(
                "fullrun",
                sim_time,
                pair_id,
                vehicles[front_id],
                vehicles[rear_id],
                preds[front_id],
                preds[rear_id],
                cfg,
                classify_pair,
                stability,
            )
            scenario, srow, sevent = process_signal_scenario("fullrun", h, preds[rear_id], signal, cfg, predict_signal_scenario)
            headway_rows.append(hrow)
            signal_rows.append(srow)
            event_rows.extend([hevent, sevent])
            current_pair_count += int(h.predicted_status != "not_available")
            current_headway_status[h.predicted_status] += 1
            current_theoretical_request_count += int(bool(scenario.theoretical_request))

        if step % progress_interval_s == 0 or adapter.all_downstream_arrived():
            loaded = sum(1 for vid in target_ids if vehicles[vid].is_loaded)
            upstream_arrived = sum(1 for vid in target_ids if vehicles[vid].upstream_stop_arrival_time_s is not None)
            passed_j9 = sum(1 for vid in target_ids if vehicles[vid].actual_clearance_time_s is not None)
            arrived = sum(
                1
                for vid in adapter.target_ids
                if adapter.trackers[vid]["downstream_arrival_s"] is not None
            )
            active = sum(1 for vid in target_ids if vehicles[vid].is_loaded and vehicles[vid].actual_downstream_arrival_s is None)
            print(
                "[运行] "
                f"sim_time={sim_time:.0f}s，已发出={loaded}/{len(adapter.target_ids)}，"
                f"上游到站={upstream_arrived}/{len(adapter.target_ids)}，"
                f"已通过J9={passed_j9}/{len(adapter.target_ids)}，"
                f"J9下游到达={arrived}/{len(adapter.target_ids)}，"
                f"活动公交={active}，可计算pair={current_pair_count}，"
                f"early/on_time/late/not_available="
                f"{current_headway_status.get('predicted_early', 0)}/"
                f"{current_headway_status.get('predicted_on_time', 0)}/"
                f"{current_headway_status.get('predicted_late', 0)}/"
                f"{current_headway_status.get('not_available', 0)}，"
                f"theoretical_request={current_theoretical_request_count}，"
                f"低置信/不可用预测={step_prediction_confidence_anomalies}"
            )
        if adapter.all_downstream_arrived():
            break

    elapsed = time.time() - started
    return {
        "canonical_rows": canonical_rows,
        "prediction_rows": prediction_rows,
        "headway_rows": headway_rows,
        "signal_rows": signal_rows,
        "event_rows": event_rows,
        "actuals": actuals,
        "elapsed_wall_time_s": elapsed,
    }


def run_online_loop(adapter: Any, modules: dict[str, Any], cfg: Any, max_steps: int) -> dict[str, Any]:
    """Compatibility wrapper for earlier documentation."""
    return run_prediction_loop(adapter, modules, cfg, max_steps, verbose=False)


def mean_abs(errors: list[float]) -> float | None:
    return statistics.mean(abs(x) for x in errors) if errors else None


def rmse(errors: list[float]) -> float | None:
    return math.sqrt(statistics.mean(x * x for x in errors)) if errors else None


def group_rows(rows: list[dict[str, Any]], key: str) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get(key))].append(row)
    for group in grouped.values():
        group.sort(key=lambda r: float(r["sim_time_s"]))
    return grouped


def nearest_at_or_before(rows: list[dict[str, Any]], target_time: float) -> dict[str, Any] | None:
    candidates = [r for r in rows if float(r["sim_time_s"]) <= target_time]
    return candidates[-1] if candidates else None


def status_from_headway(actual_status_func: Any, headway_s: float | None, cfg: Any) -> str:
    if headway_s is None:
        return "not_available"
    return actual_status_func(headway_s, cfg)


def evaluate_results(result: dict[str, Any], modules: dict[str, Any], cfg: Any) -> dict[str, Any]:
    actual_status_func = modules["actual_status"]
    predictions = result["prediction_rows"]
    headways = result["headway_rows"]
    signals = result["signal_rows"]
    actuals = result["actuals"]
    preds_by_bus = group_rows(predictions, "bus_id")
    heads_by_pair = group_rows(headways, "pair_id")
    sigs_by_pair = group_rows(signals, "pair_id")
    target_ids = sorted(actuals.keys(), key=lambda b: int(b.rsplit("_", 1)[-1]))

    eta_metric_rows = []
    eta_error_bucket: dict[str, list[float]] = defaultdict(list)
    eta_mapping = [
        ("upstream_arrival", "eta_upstream_stop_arrival_s"),
        ("upstream_departure", "eta_upstream_stop_departure_s"),
        ("stopline", "eta_stopline_s"),
        ("clearance", "eta_clearance_s"),
        ("downstream", "eta_j9_downstream_stop_s"),
    ]
    for bus_id in target_ids:
        act = actuals.get(bus_id, {})
        bus_rows = preds_by_bus.get(bus_id, [])
        for actual_key, pred_key in eta_mapping:
            if actual_key not in act:
                continue
            row = nearest_at_or_before(bus_rows, act[actual_key])
            if not row or row.get(pred_key) in ("", None):
                continue
            error = float(row[pred_key]) - act[actual_key]
            eta_error_bucket[actual_key].append(error)
            eta_metric_rows.append(
                {
                    "bus_id": bus_id,
                    "eta_type": actual_key,
                    "sample_time_s": row["sim_time_s"],
                    "predicted_time_s": row[pred_key],
                    "actual_time_s": act[actual_key],
                    "error_s": error,
                    "abs_error_s": abs(error),
                }
            )

    eta_summary = []
    for key in ["upstream_arrival", "upstream_departure", "stopline", "clearance", "downstream"]:
        errors = eta_error_bucket[key]
        eta_summary.append(
            {
                "eta_type": key,
                "sample_count": len(errors),
                "mae_s": mean_abs(errors),
                "rmse_s": rmse(errors),
            }
        )

    pair_rows = []
    class_correct = 0
    class_total = 0
    headway_errors = []
    for i in range(len(target_ids) - 1):
        front = target_ids[i]
        rear = target_ids[i + 1]
        pair_id = f"pair_{i + 1:02d}"
        f_act = actuals.get(front, {})
        r_act = actuals.get(rear, {})
        if "downstream" not in f_act or "downstream" not in r_act:
            continue
        actual_headway = r_act["downstream"] - f_act["downstream"]
        actual_status = status_from_headway(actual_status_func, actual_headway, cfg)
        row = nearest_at_or_before(heads_by_pair.get(pair_id, []), r_act["downstream"])
        if row and row.get("predicted_headway_s") not in ("", None):
            predicted_headway = float(row["predicted_headway_s"])
            predicted_status = str(row["predicted_status"]).replace("predicted_", "actual_")
            error = predicted_headway - actual_headway
            correct = predicted_status == actual_status
            headway_errors.append(error)
            class_total += 1
            class_correct += int(correct)
            pair_rows.append(
                {
                    "pair_id": pair_id,
                    "front_bus_id": front,
                    "rear_bus_id": rear,
                    "sample_time_s": row["sim_time_s"],
                    "predicted_headway_s": predicted_headway,
                    "actual_headway_s": actual_headway,
                    "headway_error_s": error,
                    "predicted_status": predicted_status,
                    "actual_status": actual_status,
                    "classification_correct": correct,
                    "classification_stable_duration_s": row.get("classification_stable_duration_s"),
                    "classification_flip_count": row.get("classification_flip_count"),
                }
            )

    horizon_rows = []
    for horizon in HORIZONS:
        downstream_errors = []
        class_ok = 0
        class_n = 0
        for bus_id in target_ids:
            act = actuals.get(bus_id, {})
            if "downstream" not in act:
                continue
            row = nearest_at_or_before(preds_by_bus.get(bus_id, []), act["downstream"] - horizon)
            if row and row.get("eta_j9_downstream_stop_s") not in ("", None):
                downstream_errors.append(float(row["eta_j9_downstream_stop_s"]) - act["downstream"])
        for i in range(len(target_ids) - 1):
            front = target_ids[i]
            rear = target_ids[i + 1]
            pair_id = f"pair_{i + 1:02d}"
            f_act = actuals.get(front, {})
            r_act = actuals.get(rear, {})
            if "downstream" not in f_act or "downstream" not in r_act:
                continue
            row = nearest_at_or_before(heads_by_pair.get(pair_id, []), r_act["downstream"] - horizon)
            if row and row.get("predicted_status") not in ("", None, "not_available"):
                actual_h = r_act["downstream"] - f_act["downstream"]
                actual_s = status_from_headway(actual_status_func, actual_h, cfg)
                predicted_s = str(row["predicted_status"]).replace("predicted_", "actual_")
                class_n += 1
                class_ok += int(predicted_s == actual_s)
        horizon_rows.append(
            {
                "horizon_s": horizon,
                "downstream_eta_sample_count": len(downstream_errors),
                "downstream_eta_mae_s": mean_abs(downstream_errors),
                "downstream_eta_rmse_s": rmse(downstream_errors),
                "classification_sample_count": class_n,
                "classification_accuracy": None if class_n == 0 else class_ok / class_n,
            }
        )

    signal_positive = sum(1 for row in signals if str(row.get("theoretical_request")).lower() == "true")
    non_monitor = sum(1 for row in signals if row.get("action_type") != "monitor_only")
    control_issued = sum(1 for row in signals if str(row.get("control_action_issued")).lower() == "true")
    confidence_distribution: dict[str, int] = defaultdict(int)
    for row in predictions:
        confidence_distribution[str(row.get("prediction_confidence") or "unknown")] += 1

    return {
        "eta_detail": eta_metric_rows,
        "eta_summary": eta_summary,
        "pair_summary": pair_rows,
        "horizon_summary": horizon_rows,
        "headway_mae_s": mean_abs(headway_errors),
        "headway_rmse_s": rmse(headway_errors),
        "classification_accuracy": None if class_total == 0 else class_correct / class_total,
        "classification_correct": class_correct,
        "classification_total": class_total,
        "theoretical_request_true_count": signal_positive,
        "non_monitor_action_count": non_monitor,
        "control_action_issued_count": control_issued,
        "prediction_confidence_distribution": dict(confidence_distribution),
    }


def format_optional(value: Any, digits: int = 3) -> str:
    if value is None or value == "":
        return "N/A"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def build_run_summary(
    result: dict[str, Any],
    metrics: dict[str, Any],
    runtime: dict[str, Any],
    audit: dict[str, Any],
    cfg: Any,
) -> dict[str, Any]:
    return {
        "runtime": runtime,
        "audit": audit,
        "metrics": {
            "headway_mae_s": metrics["headway_mae_s"],
            "headway_rmse_s": metrics["headway_rmse_s"],
            "classification_accuracy": metrics["classification_accuracy"],
            "classification_correct": metrics["classification_correct"],
            "classification_total": metrics["classification_total"],
            "theoretical_request_true_count": metrics["theoretical_request_true_count"],
            "non_monitor_action_count": metrics["non_monitor_action_count"],
            "control_action_issued_count": metrics["control_action_issued_count"],
            "prediction_confidence_distribution": metrics["prediction_confidence_distribution"],
        },
        "config": {
            "sampling_period_s": SAMPLING_PERIOD_S,
            "bus_speed_window_s": cfg.bus_speed_window_s,
            "lane_speed_window_s": cfg.lane_speed_window_s,
            "bus_speed_weight": cfg.bus_speed_weight,
            "lane_speed_weight": cfg.lane_speed_weight,
            "v_min_mps": cfg.v_min_mps,
            "planned_base_dwell_s": cfg.planned_base_dwell_s,
            "planned_headway_s": cfg.planned_headway_s,
            "on_time_min_s": cfg.on_time_min_s,
            "on_time_max_s": cfg.on_time_max_s,
            "delta_green_fixed_s": cfg.delta_green_fixed_s,
            "request_lead_time_s": cfg.request_lead_time_s,
            "green_countdown_s": cfg.green_countdown_s,
            "signal_transition_model": cfg.signal_transition_model,
        },
    }


def build_feedback_rows(metrics: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in metrics["eta_detail"]:
        rows.append(
            {
                "record_type": "eta_feedback",
                "object_id": row.get("bus_id"),
                "eta_type": row.get("eta_type"),
                "sample_time_s": row.get("sample_time_s"),
                "predicted_value_s": row.get("predicted_time_s"),
                "actual_value_s": row.get("actual_time_s"),
                "error_s": row.get("error_s"),
                "abs_error_s": row.get("abs_error_s"),
                "predicted_status": "",
                "actual_status": "",
                "classification_correct": "",
            }
        )
    for row in metrics["pair_summary"]:
        rows.append(
            {
                "record_type": "headway_feedback",
                "object_id": row.get("pair_id"),
                "eta_type": "downstream_headway",
                "sample_time_s": row.get("sample_time_s"),
                "predicted_value_s": row.get("predicted_headway_s"),
                "actual_value_s": row.get("actual_headway_s"),
                "error_s": row.get("headway_error_s"),
                "abs_error_s": abs(float(row["headway_error_s"])) if row.get("headway_error_s") not in ("", None) else "",
                "predicted_status": row.get("predicted_status"),
                "actual_status": row.get("actual_status"),
                "classification_correct": row.get("classification_correct"),
            }
        )
    return rows


def write_runtime_outputs(
    result_dir: Path,
    result: dict[str, Any],
    metrics: dict[str, Any],
    runtime: dict[str, Any],
    audit: dict[str, Any],
    cfg: Any,
) -> None:
    result_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(result_dir / "canonical_input_stream.jsonl", result["canonical_rows"])
    write_csv(result_dir / "vehicle_prediction_log.csv", PRED_FIELDS, result["prediction_rows"])
    write_csv(result_dir / "headway_classification_log.csv", HEAD_FIELDS, result["headway_rows"])
    write_csv(result_dir / "signal_scenario_log.csv", SIGNAL_FIELDS, result["signal_rows"])
    write_csv(
        result_dir / "feedback_and_accuracy.csv",
        [
            "record_type",
            "object_id",
            "eta_type",
            "sample_time_s",
            "predicted_value_s",
            "actual_value_s",
            "error_s",
            "abs_error_s",
            "predicted_status",
            "actual_status",
            "classification_correct",
        ],
        build_feedback_rows(metrics),
    )
    write_jsonl(result_dir / "runtime_events.jsonl", result["event_rows"])
    write_csv(result_dir / "eta_error_detail.csv", list(metrics["eta_detail"][0].keys()) if metrics["eta_detail"] else ["bus_id"], metrics["eta_detail"])
    write_csv(result_dir / "eta_accuracy_summary.csv", list(metrics["eta_summary"][0].keys()), metrics["eta_summary"])
    write_csv(result_dir / "pair_headway_classification_summary.csv", list(metrics["pair_summary"][0].keys()) if metrics["pair_summary"] else ["pair_id"], metrics["pair_summary"])
    write_csv(result_dir / "horizon_accuracy_summary.csv", list(metrics["horizon_summary"][0].keys()), metrics["horizon_summary"])

    summary = build_run_summary(result, metrics, runtime, audit, cfg)
    (result_dir / "run_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    eta_lines = "\n".join(
        f"| {row['eta_type']} | {row['sample_count']} | {format_optional(row['mae_s'])} | {format_optional(row['rmse_s'])} |"
        for row in metrics["eta_summary"]
    )
    horizon_lines = "\n".join(
        f"| {row['horizon_s']} | {row['downstream_eta_sample_count']} | "
        f"{format_optional(row['downstream_eta_mae_s'])} | "
        f"{format_optional(row['downstream_eta_rmse_s'])} | "
        f"{row['classification_sample_count']} | "
        f"{format_optional(row['classification_accuracy'])} |"
        for row in metrics["horizon_summary"]
    )
    confidence_lines = "\n".join(
        f"- {key}: {value}" for key, value in sorted(metrics["prediction_confidence_distribution"].items())
    )
    write_text(
        result_dir / "run_summary.md",
        f"""
        # 感知预测模块总启动运行汇总报告

        ## 1. 运行范围

        本次由 `run_full_prediction_module.py` 启动，范围为 8.5 发车点 -> 上游虚拟站 -> J9 -> J9 下游虚拟站。
        SUMO 只作为在线状态数据源；本次没有执行 hold、speed guidance、lane change 或信号控制。

        ## 2. 输入与环境

        - SUMO 场景根目录：`{runtime['scene_root']}`
        - 本次运行场景副本：`{runtime['run_scene_copy']}`
        - SUMO 可执行文件：`{runtime['sumo_executable']}`
        - 模型配置文件：`{CONFIG_PATH}`
        - 输出目录：`{result_dir}`

        ## 3. 运行结果

        - 目标公交数：{runtime['target_bus_count']}
        - 到达 J9 下游目标公交：{runtime['downstream_arrived']}/{runtime['target_bus_count']}
        - 目标公交 teleport：{runtime['target_teleport_count']}
        - 预测记录数：{len(result['prediction_rows'])}
        - Headway记录数：{len(result['headway_rows'])}
        - 固定绿延反事实记录数：{len(result['signal_rows'])}
        - theoretical_request=true：{metrics['theoretical_request_true_count']}
        - 非 monitor_only 动作数：{metrics['non_monitor_action_count']}
        - control_action_issued=true 数：{metrics['control_action_issued_count']}
        - core 中 import traci 命中：{audit['core_traci_import_count']}
        - 禁止控制调用命中：{audit['forbidden_control_call_count']}

        ## 4. ETA 精度

        | ETA类型 | 样本数 | MAE(s) | RMSE(s) |
        |---|---:|---:|---:|
        {eta_lines}

        ## 5. Headway 与分类

        - Headway MAE：{format_optional(metrics['headway_mae_s'])}s
        - Headway RMSE：{format_optional(metrics['headway_rmse_s'])}s
        - 分类正确：{metrics['classification_correct']}/{metrics['classification_total']}
        - 分类准确率：{format_optional(metrics['classification_accuracy'])}

        ## 6. 提前量摘要

        | 提前量(s) | 下游ETA样本数 | 下游ETA MAE(s) | 下游ETA RMSE(s) | 分类样本数 | 分类准确率 |
        |---:|---:|---:|---:|---:|---:|
        {horizon_lines}

        ## 7. 数据质量与置信度摘要

        {confidence_lines}

        ## 8. 输出文件

        - `canonical_input_stream.jsonl`：每秒 canonical 标准输入流。
        - `vehicle_prediction_log.csv`：每秒五类 ETA 和预测分项。
        - `headway_classification_log.csv`：每秒 pair headway、早晚点状态、稳定性。
        - `signal_scenario_log.csv`：固定绿延反事实和 monitor_only 决策。
        - `feedback_and_accuracy.csv`：实际到达、预测误差、Headway误差和分类正确性。
        - `runtime_events.jsonl`：PERCEIVE/PREDICT/CLASSIFY/DECIDE_MONITOR_ONLY/FEEDBACK 事件链。
        - `eta_accuracy_summary.csv`：ETA 误差汇总。
        - `pair_headway_classification_summary.csv`：相邻公交 pair 最终判别汇总。
        - `horizon_accuracy_summary.csv`：60/30/20/15/12s 提前量摘要。
        - `run_console.log`：本次终端运行日志。
        - `run_summary.json`：机器可读汇总。
        """,
    )


def write_outputs(
    result: dict[str, Any],
    metrics: dict[str, Any],
    runtime: dict[str, Any],
    audit: dict[str, Any],
    cfg: Any,
) -> None:
    """Compatibility wrapper: older notes used the fixed base result directory."""
    write_runtime_outputs(BASE_RESULT_DIR, result, metrics, runtime, audit, cfg)


def run(args: argparse.Namespace) -> None:
    paths = resolve_package_paths(args)
    paths["result_dir"].mkdir(parents=True, exist_ok=True)
    log_file = (paths["result_dir"] / "run_console.log").open("w", encoding="utf-8")
    original_stdout = sys.stdout
    original_stderr = sys.stderr
    sys.stdout = TeeLogger(original_stdout, log_file)
    sys.stderr = TeeLogger(original_stderr, log_file)
    adapter = None
    adapter_closed = False
    try:
        print("=== v3_stage_c.1 在线感知预测模块总启动 ===")
        print(f"[路径] 整理包目录：{paths['package_dir']}")
        print(f"[路径] 本次结果目录：{paths['result_dir']}")

        source_scene_root = find_scene_root(args.scene_dir, args.sumocfg)
        scene_root = ensure_one_click_scene(source_scene_root)
        sumo_exe, sumo_home, warnings = locate_sumo_binary(args.gui)
        sumo_tools = resolve_sumo_tools(sumo_exe, sumo_home)
        modules = import_runtime_modules(sumo_tools, sumo_exe)
        cfg = load_runtime_configuration(paths, modules)
        audit = static_control_audit()
        check_runtime_environment(paths, scene_root, sumo_exe, sumo_tools, audit)

        if warnings:
            for warning in warnings:
                print(f"[警告] {warning}")
        print("\n[环境检查]")
        print(f"  Python: {sys.version.split()[0]}")
        print(f"  SUMO_HOME: {os.environ.get('SUMO_HOME', '(未设置，已通过可执行文件推断 tools)')}")
        print(f"  SUMO可执行文件: {sumo_exe}")
        print(f"  SUMO tools: {sumo_tools}")
        print(f"  一键运行场景根目录: {scene_root}")
        print(f"  SUMO配置文件: {scene_root / STANDARD_SCENE_SUBDIR / STANDARD_SUMOCFG_NAME}")
        print(f"  core中import traci命中: {audit['core_traci_import_count']}")
        print(f"  禁止控制调用命中: {audit['forbidden_control_call_count']}")
        if args.check_only:
            print("\n[完成] check-only 模式：环境和输入文件检查通过，未启动 SUMO。")
            return

        adapter = initialize_adapters(modules["SumoInputAdapter"], scene_root, paths["run_scene_copy"])
        print("\n[SUMO] 正在复制一键运行场景到本次时间戳目录，并启动只读 TraCI 输入...")
        start_sumo(adapter, paths["result_dir"])
        try:
            result = run_prediction_loop(adapter, modules, cfg, args.max_steps, verbose=args.verbose)
        finally:
            shutdown_runtime(adapter)
            adapter_closed = True

        downstream_arrived = sum(
            1 for vid in adapter.target_ids if adapter.trackers[vid]["downstream_arrival_s"] is not None
        )
        upstream_arrived = sum(
            1 for vid in adapter.target_ids if adapter.trackers[vid]["upstream_arrival_s"] is not None
        )
        upstream_departed = sum(
            1 for vid in adapter.target_ids if adapter.trackers[vid]["upstream_depart_s"] is not None
        )
        j9_cleared = sum(
            1 for vid in adapter.target_ids if adapter.trackers[vid]["clearance_time_s"] is not None
        )
        runtime = {
            "package_dir": str(paths["package_dir"]),
            "scene_root": str(scene_root),
            "run_scene_copy": str(paths["run_scene_copy"]),
            "sumocfg": str(scene_root / STANDARD_SCENE_SUBDIR / STANDARD_SUMOCFG_NAME),
            "sumo_executable": str(sumo_exe),
            "sumo_home": str(sumo_home) if sumo_home else "",
            "sumo_tools": str(sumo_tools),
            "gui": bool(args.gui),
            "target_bus_count": len(adapter.target_ids),
            "upstream_arrived": upstream_arrived,
            "upstream_departed": upstream_departed,
            "j9_cleared": j9_cleared,
            "downstream_arrived": downstream_arrived,
            "target_teleport_count": len(adapter.target_teleports),
            "background_teleport_count": adapter.background_teleports,
            "elapsed_wall_time_s": result["elapsed_wall_time_s"],
            "max_steps": args.max_steps,
        }
        print("\n[评价] 正在计算 ETA、Headway、分类准确性和反馈指标...")
        metrics = evaluate_results(result, modules, cfg)
        write_runtime_outputs(paths["result_dir"], result, metrics, runtime, audit, cfg)

        print("\n=== 运行完成 ===")
        print(f"目标公交进入上游站：{upstream_arrived}/{len(adapter.target_ids)}")
        print(f"目标公交完成上游30s停站并离站：{upstream_departed}/{len(adapter.target_ids)}")
        print(f"目标公交通过J9出清：{j9_cleared}/{len(adapter.target_ids)}")
        print(f"目标公交到达J9下游：{downstream_arrived}/{len(adapter.target_ids)}")
        print(f"目标公交teleport：{len(adapter.target_teleports)}")
        print(f"vehicle prediction记录：{len(result['prediction_rows'])}")
        print(f"headway记录：{len(result['headway_rows'])}")
        print(f"signal scenario记录：{len(result['signal_rows'])}")
        print(f"分类正确：{metrics['classification_correct']}/{metrics['classification_total']}")
        print(f"全部实际动作：monitor_only；control_action_issued=true 数：{metrics['control_action_issued_count']}")
        print(f"结果目录：{paths['result_dir']}")
        print(f"汇总报告：{paths['result_dir'] / 'run_summary.md'}")
    finally:
        if adapter is not None and not adapter_closed:
            shutdown_runtime(adapter)
        sys.stdout = original_stdout
        sys.stderr = original_stderr
        log_file.close()


def main() -> int:
    args = parse_args()
    try:
        run(args)
        return 0
    except UserFacingError as exc:
        print("\n[启动失败]")
        print(str(exc))
        return 2
    except Exception:
        print("\n[未预期错误] 运行中出现异常。")
        if args.debug:
            raise
        print("如需查看 Python 堆栈，请加 --debug 重新运行。")
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
