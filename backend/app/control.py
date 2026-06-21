from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from .config import PHASE_DURATIONS, SIGNAL_HEADS
from .devices import SignalController, get_signal_controller
from .sensor import normalize_runtime_devices


LIVE_SIGNAL_REPLAY: Dict[str, Any] = {
    "run": {
        "source": "live_data_2.txt",
        "device": "0tlCS",
        "endpoint": "0.0.0.0:9090",
        "peer": "10.201.1.90:52586",
        "requestId": "20260530134657000",
        "requestType": "0x03 green-extension",
        "targetPhase": 3,
        "requestedSeconds": 8,
        "triggerRemaining": 25,
        "verifyWindow": 60,
        "result": "未在验证窗口内观测到绿灯延长",
    },
    "frames": [
        {
            "seq": "000003",
            "time": "13:45:14",
            "timestamp": 1780148714,
            "phase": 1,
            "lamp": "green",
            "elapsed": 58,
            "remaining": 37,
            "total": 95,
            "note": "接入后首个实时相位",
        },
        {
            "seq": "000076",
            "time": "13:45:49",
            "timestamp": 1780148749,
            "phase": 1,
            "lamp": "yellow",
            "elapsed": 93,
            "remaining": 2,
            "total": 95,
            "note": "相位 1 绿转黄",
        },
        {
            "seq": "000082",
            "time": "13:45:52",
            "timestamp": 1780148752,
            "phase": 2,
            "lamp": "green",
            "elapsed": 1,
            "remaining": 34,
            "total": 35,
            "note": "相位 2 放行",
        },
        {
            "seq": "000147",
            "time": "13:46:23",
            "timestamp": 1780148783,
            "phase": 2,
            "lamp": "yellow",
            "elapsed": 32,
            "remaining": 3,
            "total": 35,
            "note": "相位 2 绿转黄",
        },
        {
            "seq": "000154",
            "time": "13:46:26",
            "timestamp": 1780148786,
            "phase": 3,
            "lamp": "green",
            "elapsed": 0,
            "remaining": 50,
            "total": 50,
            "note": "相位 3 开始放行",
        },
        {
            "seq": "000206",
            "time": "13:46:51",
            "timestamp": 1780148811,
            "phase": 3,
            "lamp": "green",
            "elapsed": 25,
            "remaining": 25,
            "total": 50,
            "note": "触发绿延请求",
        },
        {
            "seq": "000212",
            "time": "13:46:53",
            "timestamp": 1780148813,
            "phase": 3,
            "lamp": "green",
            "elapsed": 27,
            "remaining": 23,
            "total": 50,
            "note": "收到 accepted_pending 反馈",
        },
        {
            "seq": "000253",
            "time": "13:47:13",
            "timestamp": 1780148833,
            "phase": 3,
            "lamp": "yellow",
            "elapsed": 47,
            "remaining": 3,
            "total": 50,
            "note": "相位 3 未延长并转黄",
        },
        {
            "seq": "000260",
            "time": "13:47:16",
            "timestamp": 1780148836,
            "phase": None,
            "lamp": "none",
            "elapsed": None,
            "remaining": None,
            "total": None,
            "note": "无运行相位",
        },
        {
            "seq": "000262",
            "time": "13:47:17",
            "timestamp": 1780148837,
            "phase": 1,
            "lamp": "green",
            "elapsed": 1,
            "remaining": 94,
            "total": 95,
            "note": "回到相位 1",
        },
    ],
    "events": [
        {
            "time": "13:45:14",
            "title": "实时灯态接入",
            "detail": "设备 0tlCS 开始上报 0x05 realtime_phase，相位 1 绿灯，剩余 37s。",
            "tone": "normal",
        },
        {
            "time": "13:46:51",
            "title": "绿延请求下发",
            "detail": "目标相位 3，触发时 remaining=25s，请求本地策略延长 8s。",
            "tone": "good",
        },
        {
            "time": "13:46:53",
            "title": "信号机反馈",
            "detail": "0x04 priority_feedback 返回 accepted_pending，duration=0，无拒绝原因。",
            "tone": "normal",
        },
        {
            "time": "13:47:13",
            "title": "实测转黄",
            "detail": "相位 3 在 total=50s 内转黄，未观察到剩余时间或总时长增加。",
            "tone": "warn",
        },
        {
            "time": "13:47:16",
            "title": "验证结论",
            "detail": "60s 验证窗口内未观测到绿灯延长，当前结果仅作为实测回放接入。",
            "tone": "warn",
        },
    ],
}

CONTROL_FEATURES: List[Dict[str, Any]] = [
    {
        "key": "chain",
        "label": "执行链路",
        "stageMode": "chain",
        "resultPanel": "event",
        "metrics": [
            {"label": "输入", "value": "灯态", "note": "实时相位"},
            {"label": "判断", "value": "阈值", "note": "remaining 触发"},
            {"label": "下发", "value": "请求", "note": "信号机反馈"},
            {"label": "验证", "value": "回放", "note": "窗口复核"},
        ],
    },
    {
        "key": "phase",
        "label": "相位回放",
        "stageMode": "phase",
        "resultPanel": "phase",
        "metrics": [
            {"label": "当前相位", "value": "P3", "note": "实测回放"},
            {"label": "已运行", "value": "25s", "note": "触发点"},
            {"label": "剩余", "value": "25s", "note": "请求阈值"},
            {"label": "周期", "value": "50s", "note": "原始配时"},
        ],
    },
    {
        "key": "verify",
        "label": "绿延验证",
        "stageMode": "verify",
        "resultPanel": "verify",
        "metrics": [
            {"label": "目标相位", "value": "P3", "note": "北向放行"},
            {"label": "绿延请求", "value": "+8s", "note": "remaining=25s"},
            {"label": "反馈", "value": "收到", "note": "accepted_pending"},
            {"label": "结论", "value": "未延长", "note": "60s 窗口"},
        ],
    },
    {
        "key": "candidate",
        "label": "候选片段",
        "stageMode": "table",
        "resultPanel": "candidate",
        "metrics": [
            {"label": "片段", "value": "4", "note": "候选记录"},
            {"label": "请求", "value": "2", "note": "绿延相关"},
            {"label": "复核", "value": "1", "note": "需人工确认"},
            {"label": "正常", "value": "2", "note": "相位切换"},
        ],
    },
    {
        "key": "event",
        "label": "执行事件",
        "stageMode": "timeline",
        "resultPanel": "event",
        "metrics": [
            {"label": "事件", "value": "5", "note": "实测记录"},
            {"label": "请求", "value": "1", "note": "绿延下发"},
            {"label": "反馈", "value": "1", "note": "信号机返回"},
            {"label": "告警", "value": "2", "note": "验证关注"},
        ],
    },
]

CONTROL_STAGE_POINTS: Dict[str, List[Dict[str, Any]]] = {
    "chain": [
        {"label": "1", "title": "实时灯态", "detail": "0x05 phase 上报", "active": True},
        {"label": "2", "title": "触发判断", "detail": "P3 remaining=25s"},
        {"label": "3", "title": "绿延下发", "detail": "0x03 +8s 请求"},
        {"label": "4", "title": "反馈验证", "detail": "60s 窗口复核"},
    ],
    "phase": [
        {"label": "1", "title": "P1 放行", "detail": "13:45:14"},
        {"label": "2", "title": "P2 放行", "detail": "13:45:52"},
        {"label": "3", "title": "P3 放行", "detail": "13:46:26", "active": True},
        {"label": "4", "title": "P3 转黄", "detail": "13:47:13"},
    ],
    "verify": [
        {"label": "1", "title": "触发", "detail": "remaining=25s"},
        {"label": "2", "title": "请求", "detail": "+8s", "active": True},
        {"label": "3", "title": "反馈", "detail": "duration=0"},
        {"label": "4", "title": "结论", "detail": "未观测延长"},
    ],
    "table": [
        {"label": "1", "title": "C01", "detail": "绿延请求", "active": True},
        {"label": "2", "title": "C02", "detail": "P1 切换"},
        {"label": "3", "title": "C03", "detail": "P2 切换"},
        {"label": "4", "title": "C04", "detail": "反馈片段"},
    ],
    "timeline": [
        {"label": "1", "title": "接入", "detail": "13:45:14"},
        {"label": "2", "title": "下发", "detail": "13:46:51", "active": True},
        {"label": "3", "title": "反馈", "detail": "13:46:53"},
        {"label": "4", "title": "验证", "detail": "13:47:13"},
    ],
}

CONTROL_EFFECT_CANDIDATES: List[Dict[str, str]] = [
    {
        "id": "C01",
        "phase": "P3",
        "trigger": "13:46:51",
        "request": "+8s",
        "feedback": "accepted_pending",
        "result": "未延长",
        "tone": "warn",
    },
    {
        "id": "C02",
        "phase": "P1",
        "trigger": "13:45:49",
        "request": "观测",
        "feedback": "绿转黄",
        "result": "正常切换",
        "tone": "normal",
    },
    {
        "id": "C03",
        "phase": "P2",
        "trigger": "13:46:23",
        "request": "观测",
        "feedback": "绿转黄",
        "result": "正常切换",
        "tone": "normal",
    },
    {
        "id": "C04",
        "phase": "P3",
        "trigger": "13:46:53",
        "request": "+8s",
        "feedback": "duration=0",
        "result": "待复核",
        "tone": "good",
    },
]

CONTROL_STATUS_LABELS = {
    "ready": "待运行",
    "running": "运行中",
    "done": "已完成",
}

CONTROL_CANDIDATE_TONE_LABELS = {
    "good": "已反馈",
    "warn": "需复核",
    "normal": "观测",
}

CONTROL_DEVICE_STATUSES = {"已连接", "已加载", "回放中", "在线", "接口已定义", "待联动"}
CONTROL_PARAMETER_PRESETS: List[Dict[str, Any]] = [
    {
        "key": "execution-wait",
        "label": "执行等待",
        "description": "生成控制命令后等待设备 ACK 或人工完成。",
        "defaults": {"ackTimeoutSeconds": 30, "retryLimit": 0},
    },
    {
        "key": "safe-ack",
        "label": "稳妥回执",
        "description": "为外部信号机网关保留较长 ACK 窗口。",
        "defaults": {"ackTimeoutSeconds": 60, "retryLimit": 1},
    },
    {
        "key": "manual-review",
        "label": "人工复核",
        "description": "控制命令生成后需人工复核再完成任务。",
        "defaults": {"ackTimeoutSeconds": 0, "retryLimit": 0},
    },
]


SIGNAL_STATUS_STARTED_AT = time.monotonic()


def _resolve_phase(total_elapsed: int) -> Dict[str, Any]:
    cycle_duration = sum(PHASE_DURATIONS)
    if cycle_duration <= 0:
        return {
            "current_phase": 1,
            "phase_elapsed": 0,
            "phase_duration": 30,
            "phase_remaining": 30,
        }

    cycle_elapsed = total_elapsed % cycle_duration
    cursor = 0
    for index, duration in enumerate(PHASE_DURATIONS, start=1):
        next_cursor = cursor + duration
        if cycle_elapsed < next_cursor:
            phase_elapsed = cycle_elapsed - cursor
            return {
                "current_phase": index,
                "phase_elapsed": phase_elapsed,
                "phase_duration": duration,
                "phase_remaining": max(duration - phase_elapsed, 0),
            }
        cursor = next_cursor

    duration = PHASE_DURATIONS[-1]
    return {
        "current_phase": len(PHASE_DURATIONS),
        "phase_elapsed": duration,
        "phase_duration": duration,
        "phase_remaining": 0,
    }


def _resolve_lamp(current_phase: int, phase_remaining: int) -> str:
    if current_phase not in {1, 3, 5}:
        return "red"
    if phase_remaining <= 3:
        return "yellow"
    return "green"


def live_signal_replay() -> Dict[str, Any]:
    return {
        "run": dict(LIVE_SIGNAL_REPLAY["run"]),
        "frames": [dict(frame) for frame in LIVE_SIGNAL_REPLAY["frames"]],
        "events": [dict(event) for event in LIVE_SIGNAL_REPLAY["events"]],
    }


def _lamp_to_signal_state(lamp: str) -> str:
    if lamp == "yellow":
        return "y"
    if lamp == "green":
        return "g"
    return "r"


def _lamp_label(lamp: str) -> str:
    if lamp == "green":
        return "绿灯"
    if lamp == "yellow":
        return "黄灯"
    return "灭灯/空相位"


def _frame_phase_label(frame: Dict[str, Any]) -> str:
    phase = frame.get("phase")
    if not phase:
        return "无运行相位"
    return "实测相位 %s · %ss / %ss · 剩余 %ss" % (
        phase,
        frame.get("elapsed") if frame.get("elapsed") is not None else "-",
        frame.get("total") if frame.get("total") is not None else "-",
        frame.get("remaining") if frame.get("remaining") is not None else "-",
    )


def _signal_heads_for_frame(frame: Dict[str, Any]) -> List[Dict[str, str]]:
    phase = frame.get("phase")
    lamp = str(frame.get("lamp") or "none")
    return [
        {
            "label": str(item.get("label") or ""),
            "state": _lamp_to_signal_state(lamp)
            if phase and (item.get("phases") or {}).get(str(phase)) == "g"
            else "r",
        }
        for item in SIGNAL_HEADS
    ]


def live_signal_view(frame_index: Optional[int] = None) -> Dict[str, Any]:
    replay = live_signal_replay()
    frames = replay["frames"]
    if frame_index is None:
        frame_index = int((time.monotonic() - SIGNAL_STATUS_STARTED_AT) / 1.6)
    safe_index = frame_index % len(frames) if frames else 0
    frame = frames[safe_index] if frames else {
        "seq": "-",
        "time": "--:--:--",
        "timestamp": 0,
        "phase": None,
        "lamp": "none",
        "elapsed": None,
        "remaining": None,
        "total": None,
        "note": "暂无回放数据",
    }
    run = replay["run"]
    return {
        "run": run,
        "frames": frames,
        "events": replay["events"],
        "currentFrame": frame,
        "frameIndex": safe_index,
        "phaseLabel": _frame_phase_label(frame),
        "lampLabel": _lamp_label(str(frame.get("lamp") or "none")),
        "signalHeads": _signal_heads_for_frame(frame),
        "summaryRows": [
            {"label": "实测来源", "value": run.get("source") or "-", "note": "%s · %s" % (run.get("device") or "-", run.get("peer") or "-")},
            {
                "label": "目标控制",
                "value": "相位 %s 绿延 %ss" % (run.get("targetPhase") or "-", run.get("requestedSeconds") or 0),
                "note": "触发阈值 remaining<=%ss" % (run.get("triggerRemaining") or "-"),
            },
            {
                "label": "反馈状态",
                "value": "accepted_pending / duration=0",
                "note": "request_id %s" % (run.get("requestId") or "-"),
            },
            {
                "label": "验证结果",
                "value": run.get("result") or "暂无验证结果",
                "note": "%ss 验证窗口" % (run.get("verifyWindow") or "-"),
            },
        ],
    }


def signal_status(controller: Optional[SignalController] = None) -> Dict[str, Any]:
    return (controller or get_signal_controller()).get_status()


def signal_device_status(device_id: str = "", controller: Optional[SignalController] = None) -> Dict[str, Any]:
    resolved_device_id = device_id or LIVE_SIGNAL_REPLAY["run"].get("device") or "signal-controller"
    return (controller or get_signal_controller()).get_device_status(resolved_device_id)


def green_extension_command(
    device_id: str,
    payload: Optional[Dict[str, Any]] = None,
    controller: Optional[SignalController] = None,
) -> Dict[str, Any]:
    body = payload or {}
    target_phase = int(body.get("targetPhase") or LIVE_SIGNAL_REPLAY["run"].get("targetPhase") or 1)
    requested_seconds = int(body.get("seconds") or body.get("requestedSeconds") or LIVE_SIGNAL_REPLAY["run"].get("requestedSeconds") or 0)
    resolved_device_id = device_id or LIVE_SIGNAL_REPLAY["run"].get("device") or "signal-controller"
    command_id = "%s-%s" % (resolved_device_id, int(time.time() * 1000))
    signal_controller = controller or get_signal_controller()
    status = signal_controller.get_status()
    ack = signal_controller.extend_green(resolved_device_id, target_phase, requested_seconds)
    return {
        "commandId": command_id,
        "deviceId": resolved_device_id,
        "type": "green-extension",
        "targetPhase": target_phase,
        "requestedSeconds": requested_seconds,
        "status": ack.get("state") or "accepted_pending",
        "ack": ack,
        "signal": status,
        "audit": [
            {
                "time": int(time.time()),
                "actor": ack.get("source") or "controller-device-layer",
                "action": "green-extension",
                "detail": "targetPhase=%s requestedSeconds=%s" % (target_phase, requested_seconds),
            }
        ],
    }


def _control_task_actions(status: str, runnable: bool, issue: str = "") -> List[Dict[str, Any]]:
    return [
        {
            "key": "start",
            "label": "启动",
            "enabled": status != "running" and runnable,
            "disabledReason": "任务运行中。" if status == "running" else (issue if not runnable else ""),
        },
        {
            "key": "complete",
            "label": "完成",
            "enabled": status == "running",
            "disabledReason": "" if status == "running" else "任务尚未运行。",
        },
        {
            "key": "stop",
            "label": "停止",
            "enabled": status == "running",
            "disabledReason": "" if status == "running" else "任务尚未运行。",
        },
    ]


def _device_id(device: Dict[str, Any]) -> str:
    return str(device.get("id") or device.get("endpoint") or device.get("name") or "").strip()


def _is_control_device_available(device: Dict[str, Any]) -> bool:
    return str(device.get("status") or "") in CONTROL_DEVICE_STATUSES


def _find_control_binding_target(task: Dict[str, Any], scene: Optional[Dict[str, Any]], signal_devices: List[Dict[str, Any]]) -> Dict[str, Any]:
    binding = task.get("binding") if isinstance(task.get("binding"), dict) else {}
    target_id = str(
        task.get("controlTargetId")
        or task.get("signalDeviceId")
        or task.get("spatialBindingId")
        or binding.get("controlTargetId")
        or binding.get("signalDeviceId")
        or binding.get("spatialBindingId")
        or ""
    ).strip()
    target_type = str(task.get("controlTargetType") or binding.get("controlTargetType") or "").strip()
    spatial_bindings = (scene.get("spatialBindings") or []) if scene else []

    matched_binding = None
    if target_id:
        matched_binding = next(
            (
                item
                for item in spatial_bindings
                if str(item.get("id") or "") == target_id
                or str(item.get("targetId") or "") == target_id
                or str(item.get("label") or "") == target_id
            ),
            None,
        )
    else:
        matched_binding = next(
            (
                item
                for item in spatial_bindings
                if str(item.get("targetType") or "") in {"signal", "device"}
            ),
            None,
        )

    device_target = str((matched_binding or {}).get("targetId") or target_id or "").strip()
    matched_device = None
    if device_target:
        matched_device = next(
            (
                device
                for device in signal_devices
                if device_target
                in {
                    _device_id(device),
                    str(device.get("id") or "").strip(),
                    str(device.get("name") or "").strip(),
                    str(device.get("endpoint") or "").strip(),
                }
            ),
            None,
        )
    elif signal_devices:
        matched_device = signal_devices[0]

    return {
        "requestedTargetId": target_id,
        "requestedTargetType": target_type,
        "spatialBinding": matched_binding,
        "device": matched_device,
        "deviceTarget": device_target,
    }


def control_target_options(scene: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    if not scene:
        return []
    devices = normalize_runtime_devices(scene.get("devices") or [])
    options: List[Dict[str, str]] = []
    for binding in scene.get("spatialBindings") or []:
        if str(binding.get("targetType") or "") not in {"signal", "device"}:
            continue
        value = str(binding.get("id") or binding.get("targetId") or "").strip()
        if not value:
            continue
        options.append(
            {
                "value": value,
                "type": "spatialBinding",
                "label": str(binding.get("label") or binding.get("targetId") or value),
                "detail": "%s · %s" % (binding.get("targetType") or "target", binding.get("roadnetElementType") or "roadnet"),
            }
        )
    for device in devices:
        if "signal_control" not in (device.get("capabilities") or []):
            continue
        value = _device_id(device)
        if not value:
            continue
        options.append(
            {
                "value": value,
                "type": "device",
                "label": str(device.get("name") or value),
                "detail": str(device.get("endpoint") or device.get("proto") or device.get("type") or "signal device"),
            }
        )
    seen = set()
    deduped = []
    for option in options:
        key = "%s:%s" % (option["type"], option["value"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(option)
    return deduped


def build_control_task_draft(config: Dict[str, Any], scene: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    task_type_options = config.get("controlTaskTypeOptions") or []
    algorithms = [
        item
        for item in (config.get("algoEntries") or [])
        if isinstance(item, dict) and item.get("domain") == "control"
    ]
    target_options = control_target_options(scene)
    default_target = target_options[0] if target_options else {}
    default_preset = CONTROL_PARAMETER_PRESETS[0]
    return {
        "typeName": str((task_type_options[-1] if task_type_options else {}).get("label") or "信号方案下发"),
        "taskTypeOptions": [dict(item) for item in task_type_options if isinstance(item, dict)],
        "algoKey": str((algorithms[0] if algorithms else {}).get("key") or ""),
        "algorithmOptions": [dict(item) for item in algorithms],
        "sceneBinding": "current",
        "sceneId": (scene or {}).get("id"),
        "paramPreset": default_preset["label"],
        "parameterValues": dict(default_preset.get("defaults") or {}),
        "dataSource": "",
        "deviceIds": [],
        "controlTargetId": str(default_target.get("value") or ""),
        "controlTargetType": str(default_target.get("type") or ""),
        "targetOptions": target_options,
        "parameterPresets": [dict(item) for item in CONTROL_PARAMETER_PRESETS],
    }


def _control_algorithm_summary(algorithms: List[Dict[str, Any]], algo_key: str, fallback: str = "未选择算法") -> Dict[str, str]:
    algorithm = next((item for item in algorithms if str(item.get("key") or "") == algo_key), None)
    return {
        "key": algo_key,
        "name": str((algorithm or {}).get("name") or fallback),
        "input": str((algorithm or {}).get("input") or ""),
        "output": str((algorithm or {}).get("output") or ""),
        "metric": str((algorithm or {}).get("metric") or ""),
    }


def build_control_task_draft_view(
    config: Dict[str, Any],
    scene: Optional[Dict[str, Any]] = None,
    task: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    base = build_control_task_draft(config, scene)
    incoming = task if isinstance(task, dict) else {}
    draft = {**base, **incoming}
    draft["sceneId"] = draft.get("sceneId") if draft.get("sceneId") is not None else (scene or {}).get("id")
    if not isinstance(draft.get("parameterValues"), dict):
        draft["parameterValues"] = {}

    target_options = control_target_options(scene)
    draft["targetOptions"] = target_options
    if not str(draft.get("controlTargetId") or "").strip() and target_options:
        draft["controlTargetId"] = str(target_options[0].get("value") or "")
        draft["controlTargetType"] = str(target_options[0].get("type") or "")

    presets = [dict(item) for item in CONTROL_PARAMETER_PRESETS]
    if not draft.get("paramPreset"):
        draft["paramPreset"] = presets[0]["label"] if presets else "执行等待"
    selected_preset = next((item for item in presets if item.get("label") == draft.get("paramPreset")), None)
    if not draft["parameterValues"] and selected_preset:
        draft["parameterValues"] = dict(selected_preset.get("defaults") or {})

    algorithms = [dict(item) for item in (config.get("algoEntries") or []) if isinstance(item, dict) and item.get("domain") == "control"]
    check_task = {
        "id": int(draft.get("id") or 0),
        "typeName": str(draft.get("typeName") or ""),
        "algoKey": str(draft.get("algoKey") or ""),
        "sceneId": draft.get("sceneId"),
        "status": "ready",
        "controlTargetId": str(draft.get("controlTargetId") or ""),
        "controlTargetType": str(draft.get("controlTargetType") or ""),
        "paramPreset": str(draft.get("paramPreset") or ""),
        "parameterValues": draft.get("parameterValues") or {},
        "binding": {
            "sceneId": draft.get("sceneId"),
            "controlTargetId": str(draft.get("controlTargetId") or ""),
            "controlTargetType": str(draft.get("controlTargetType") or ""),
            "parameterPreset": str(draft.get("paramPreset") or ""),
            "parameterValues": draft.get("parameterValues") or {},
        },
    }
    binding = resolve_control_task_runtime(check_task, scene)
    target = binding.get("controlTarget") or {}
    target_label = str(target.get("label") or target.get("deviceId") or target.get("targetId") or "自动匹配控制对象")
    selected_target = next((item for item in target_options if item.get("value") == draft.get("controlTargetId")), None)
    parameter_summary = "%s · %s" % (draft.get("paramPreset") or "控制参数", "执行等待")
    algorithm = _control_algorithm_summary(algorithms, str(draft.get("algoKey") or ""), "未选择控制算法")
    can_save = bool(str(draft.get("typeName") or "").strip()) and bool(binding.get("canSave"))
    return {
        "draft": draft,
        "binding": binding,
        "summary": {
            "algorithm": algorithm.get("name") or "未选择算法",
            "parameter": parameter_summary,
            "target": "%s · %s" % (selected_target.get("label"), selected_target.get("detail")) if selected_target else target_label,
            "check": str(binding.get("checkSummary") or ("目标可运行" if binding.get("runnable") else "目标不可运行")),
        },
        "options": {
            "taskTypes": [dict(item) for item in (config.get("controlTaskTypeOptions") or []) if isinstance(item, dict)],
            "algorithms": algorithms,
            "targets": target_options,
            "parameterPresets": presets,
        },
        "canSave": can_save,
    }


def resolve_control_task_runtime(task: Dict[str, Any], scene: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    devices = normalize_runtime_devices(scene.get("devices") or []) if scene else []
    signal_devices = [
        device
        for device in devices
        if _is_control_device_available(device) and "signal_control" in (device.get("capabilities") or [])
    ]
    target = _find_control_binding_target(task, scene, signal_devices)
    selected_devices = [target["device"]] if target.get("device") else ([] if target.get("requestedTargetId") else signal_devices)
    issue = ""
    if not scene:
        issue = "控制任务未绑定场景。"
    elif not devices:
        issue = "当前场景没有接入控制设备。"
    elif not signal_devices:
        issue = "当前场景没有可用信号控制设备。"
    elif target.get("requestedTargetId") and not target.get("spatialBinding") and not target.get("device"):
        issue = "控制目标未在当前场景登记。"
    elif target.get("requestedTargetId") and not target.get("device"):
        issue = "控制目标未匹配到可用信号机设备。"

    status = str(task.get("status") or "ready")
    runnable = not issue
    check_summary = issue or ("目标可运行" if runnable else "目标不可运行")
    selected_device_id = _device_id(selected_devices[0]) if selected_devices else ""
    resolved_target_id = target.get("requestedTargetId") or selected_device_id
    return {
        "taskId": task.get("id"),
        "sceneId": scene.get("id") if scene else None,
        "status": status,
        "statusLabel": CONTROL_STATUS_LABELS.get(status, status),
        "requiredCapabilities": ["signal_control"],
        "devices": selected_devices,
        "controlTarget": {
            "targetId": resolved_target_id,
            "targetType": target.get("requestedTargetType") or ("spatialBinding" if target.get("spatialBinding") else "device"),
            "label": (target.get("spatialBinding") or {}).get("label") or (selected_devices[0].get("name") if selected_devices else ""),
            "deviceId": selected_device_id,
            "spatialBindingId": (target.get("spatialBinding") or {}).get("id") or "",
        },
        "runnable": runnable,
        "canSave": runnable,
        "issue": issue,
        "checkSummary": check_summary,
        "actions": _control_task_actions(status, runnable, issue),
        "signal": signal_status(),
    }


def build_control_scene_runtime(scene: Optional[Dict[str, Any]], tasks: List[Dict[str, Any]]) -> Dict[str, Any]:
    devices = normalize_runtime_devices(scene.get("devices") or []) if scene else []
    signal_devices = [
        device
        for device in devices
        if _is_control_device_available(device) and "signal_control" in (device.get("capabilities") or [])
    ]
    bindings = [
        resolve_control_task_runtime(task, scene)
        for task in tasks
        if scene is None or task.get("sceneId") == scene.get("id")
    ]
    return {
        "sceneId": scene.get("id") if scene else None,
        "devices": signal_devices,
        "tasks": bindings,
        "readiness": {
            "deviceCount": len(devices),
            "signalDeviceCount": len(signal_devices),
            "runnableControlTaskCount": len([binding for binding in bindings if binding.get("runnable")]),
        },
    }


def _active_stage_index(status: str, feature_key: str, runtime: Optional[Dict[str, Any]] = None) -> int:
    if runtime and runtime.get("error"):
        return 1
    if feature_key in {"candidate", "event"}:
        return 0
    if status == "done":
        return 3
    if status == "running":
        return 2
    return 0


def _stage_points_for_task(feature_key: str, status: str, runtime: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    points = [dict(point) for point in CONTROL_STAGE_POINTS.get(feature_key) or CONTROL_STAGE_POINTS["chain"]]
    active_index = min(_active_stage_index(status, feature_key, runtime), max(len(points) - 1, 0))
    for index, point in enumerate(points):
        point["active"] = index == active_index
    return points


def _format_runtime_time(value: Any) -> str:
    if not value:
        return "--:--:--"
    try:
        return time.strftime("%H:%M:%S", time.localtime(int(value) / 1000))
    except Exception:
        return "--:--:--"


def _control_task_events(task: Dict[str, Any], runtime: Dict[str, Any]) -> List[Dict[str, str]]:
    events = [
        {
            "time": "--:--:--",
            "title": "任务就绪",
            "detail": "%s 等待后端 Controller runtime 调度。" % (task.get("typeName") or "控制任务"),
            "tone": "normal",
        }
    ]
    if runtime.get("startedAt"):
        events.append(
            {
                "time": _format_runtime_time(runtime.get("startedAt")),
                "title": "控制任务启动",
                "detail": "后端已生成控制命令上下文，source=%s。" % (runtime.get("source") or "controller-runtime"),
                "tone": "good",
            }
        )
    latest_frame = runtime.get("latestFrame") if isinstance(runtime.get("latestFrame"), dict) else {}
    frame_summary = latest_frame.get("summary") if isinstance(latest_frame.get("summary"), dict) else {}
    if frame_summary.get("computerJobId"):
        events.append(
            {
                "time": _format_runtime_time(runtime.get("updatedAt")),
                "title": "Computer 执行",
                "detail": "%s · %s" % (frame_summary.get("computerJobStatus") or "-", frame_summary.get("computerJobMessage") or ""),
                "tone": "good" if frame_summary.get("computerJobStatus") == "done" else "warn",
            }
        )
    if frame_summary.get("controlCommandId"):
        command_detail = frame_summary.get("controlCommandMessage") or ""
        if frame_summary.get("controlCommandType") == "green-extension":
            command_detail = "相位 %s 绿延 %ss · %s" % (
                frame_summary.get("controlCommandTargetPhase") or "-",
                frame_summary.get("controlCommandRequestedSeconds") or 0,
                command_detail,
            )
        elif frame_summary.get("controlCommandType") == "set-mode":
            command_detail = "模式 %s · %s" % (frame_summary.get("controlCommandMode") or "-", command_detail)
        events.append(
            {
                "time": _format_runtime_time(runtime.get("updatedAt")),
                "title": "控制命令",
                "detail": "%s · %s" % (frame_summary.get("controlCommandStatus") or "-", command_detail),
                "tone": "normal",
            }
        )
    if runtime.get("error"):
        events.append(
            {
                "time": _format_runtime_time(runtime.get("updatedAt")),
                "title": "运行门槛未通过",
                "detail": str(runtime.get("error") or "控制任务无法运行。"),
                "tone": "warn",
            }
        )
    elif runtime.get("status") == "done":
        events.append(
            {
                "time": _format_runtime_time(runtime.get("updatedAt")),
                "title": "控制任务完成",
                "detail": "后端已记录完成回执，任务进入 done 状态。",
                "tone": "good",
            }
        )
    elif runtime.get("status") == "running":
        events.append(
            {
                "time": _format_runtime_time(runtime.get("updatedAt")),
                "title": "等待控制回执",
                "detail": "命令已处于运行态，等待设备 ACK 或人工完成。",
                "tone": "normal",
            }
        )
    elif runtime.get("stoppedAt"):
        events.append(
            {
                "time": _format_runtime_time(runtime.get("stoppedAt")),
                "title": "控制任务停止",
                "detail": "后端已停止任务并回到 ready 状态。",
                "tone": "normal",
            }
        )
    return events


def control_task_view(task: Dict[str, Any], runtime: Dict[str, Any], feature_key: str = "chain") -> Dict[str, Any]:
    status = str(task.get("status") or runtime.get("status") or "ready")
    key = feature_key if feature_key in CONTROL_STAGE_POINTS else "chain"
    return {
        "taskId": task.get("id"),
        "status": status,
        "runtime": runtime,
        "stagePoints": _stage_points_for_task(key, status, runtime),
        "events": _control_task_events(task, runtime),
    }


def _control_task_page_row(task: Dict[str, Any], scene: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    features = control_effects(str(task.get("algoKey") or "")).get("features", [])
    runtime = resolve_control_task_runtime(task, scene) if scene else None
    status = str(task.get("status") or "ready")
    return {
        "id": task.get("id"),
        "typeName": str(task.get("typeName") or "控制任务"),
        "algoName": str(task.get("algoName") or "未选择算法"),
        "sceneName": str(task.get("sceneName") or ""),
        "status": status,
        "statusLabel": CONTROL_STATUS_LABELS.get(status, status),
        "features": features,
        "issue": str((runtime or {}).get("issue") or ""),
        "actions": (runtime or {}).get("actions") or _control_task_actions(status, False, "控制任务未绑定场景。"),
    }


def control_page_view(
    tasks: List[Dict[str, Any]],
    signal_run: Optional[Dict[str, Any]] = None,
    scene_resolver: Optional[Any] = None,
    query: str = "",
) -> Dict[str, Any]:
    run = signal_run or LIVE_SIGNAL_REPLAY["run"]
    done_count = len([task for task in tasks if task.get("status") == "done"])
    footer_stats = [
        {"key": "doneTasks", "label": "完成任务", "value": str(done_count)},
        {"key": "greenExtension", "label": "绿延请求", "value": "%ss" % (run.get("requestedSeconds") or 0)},
    ]
    task_rows = [
        _control_task_page_row(
            task,
            scene_resolver(int(task.get("sceneId"))) if scene_resolver and task.get("sceneId") is not None else None,
        )
        for task in tasks
    ]
    normalized_query = str(query or "").strip().lower()
    if normalized_query:
        task_rows = [
            row
            for row in task_rows
            if any(
                normalized_query in str(row.get(key) or "").lower()
                for key in ["typeName", "algoName", "sceneName", "status", "statusLabel", "issue"]
            )
        ]
    return {
        "query": normalized_query,
        "totalTaskCount": len(tasks),
        "filteredTaskCount": len(task_rows),
        "statusLabels": dict(CONTROL_STATUS_LABELS),
        "taskFeatures": {
            str(task.get("id")): control_effects(str(task.get("algoKey") or "")).get("features", [])
            for task in tasks
            if task.get("id") is not None
        },
        "tasks": task_rows,
        "candidates": control_effects("").get("candidates", []),
        "footerStats": footer_stats,
        "stage": {
            "syncLabel": "后端灯态同步",
            "footerStats": footer_stats,
        },
        "emptyText": "未找到匹配的控制任务" if normalized_query else "当前搜索条件下没有控制任务。",
    }


def control_effects(algo_key: str = "") -> Dict[str, Any]:
    features = [dict(feature) for feature in CONTROL_FEATURES]
    if algo_key == "signal-opt":
        features = [feature for feature in features if feature["key"] != "candidate"]
    elif algo_key == "cmts-gen":
        features = [feature for feature in features if feature["key"] != "phase"]
    return {
        "features": features,
        "stagePoints": {key: [dict(point) for point in points] for key, points in CONTROL_STAGE_POINTS.items()},
        "candidates": [
            {**candidate, "toneLabel": CONTROL_CANDIDATE_TONE_LABELS.get(candidate.get("tone") or "normal", "观测")}
            for candidate in CONTROL_EFFECT_CANDIDATES
        ],
    }
