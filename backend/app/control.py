from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

from .algorithm_catalog import get_algorithm_catalog
from .config import PHASE_DURATIONS, SIGNAL_HEADS
from .devices import SignalController, get_signal_controller
from .section_priority import (
    SECTION_PRIORITY_CONTROL_ALGO_KEY,
    section_priority_parameter_presets,
    section_priority_parameter_summary,
)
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
    "queued": "排队中",
    "running": "运行中",
    "done": "已完成",
}

CONTROL_CANDIDATE_TONE_LABELS = {
    "good": "已反馈",
    "warn": "需复核",
    "normal": "观测",
}

STATION_PRIORITY_CONTROL_ALGO_KEY = "station-priority-control"
CONTROL_TASK_TYPE_ALIASES = {
    "site-priority": {"value": "node-priority", "label": "节点保障"},
    "站点保障": {"value": "node-priority", "label": "节点保障"},
    "节点保障": {"value": "node-priority", "label": "节点保障"},
}

STATION_PRIORITY_PARAMETER_FIELDS: List[Dict[str, Any]] = [
    {"key": "onTimeMinS", "label": "准点车头时距下限", "unit": "秒", "min": 0, "max": 600, "step": 1, "defaultValue": 150},
    {"key": "onTimeMaxS", "label": "准点车头时距上限", "unit": "秒", "min": 0, "max": 600, "step": 1, "defaultValue": 210},
    {"key": "targetHeadwayS", "label": "目标车头时距", "unit": "秒", "min": 0, "max": 600, "step": 1, "defaultValue": 180},
    {"key": "holdMinExecuteS", "label": "最小驻站等待执行时长", "unit": "秒", "min": 0, "max": 120, "step": 1, "defaultValue": 5},
    {"key": "holdMaxExtraTotalS", "label": "单车累计额外驻站等待上限", "unit": "秒", "min": 0, "max": 180, "step": 1, "defaultValue": 60},
    {"key": "greenExtensionSeconds", "label": "固定绿灯延长时长", "unit": "秒", "min": 0, "max": 30, "step": 1, "defaultValue": 8},
    {"key": "greenCountdownNoRequestS", "label": "绿灯倒计时禁发阈值", "unit": "秒", "min": 0, "max": 60, "step": 1, "defaultValue": 12},
    {"key": "earlySpeedMinKph", "label": "偏早低速引导下限", "unit": "公里/小时", "min": 0, "max": 80, "step": 0.1, "defaultValue": 15},
    {"key": "earlySpeedMaxKph", "label": "偏早低速引导上限", "unit": "公里/小时", "min": 0, "max": 80, "step": 0.1, "defaultValue": 25},
    {"key": "lateSpeedMinKph", "label": "偏晚辅助速度下限", "unit": "公里/小时", "min": 0, "max": 80, "step": 0.1, "defaultValue": 30},
    {"key": "lateSpeedMaxKph", "label": "偏晚辅助速度上限", "unit": "公里/小时", "min": 0, "max": 80, "step": 0.1, "defaultValue": 40},
    {"key": "requestLeadMinS", "label": "绿延请求窗口下限", "unit": "秒", "min": 0, "max": 120, "step": 1, "defaultValue": 12},
    {"key": "requestLeadMaxS", "label": "绿延请求窗口上限", "unit": "秒", "min": 0, "max": 180, "step": 1, "defaultValue": 45},
    {"key": "ackTimeoutSeconds", "label": "设备执行回执等待超时时间", "unit": "秒", "min": 0, "max": 180, "step": 1, "defaultValue": 30},
]

SECTION_PRIORITY_PARAMETER_FIELDS: List[Dict[str, Any]] = [
    {"key": "fixedExtensionS", "label": "固定绿延", "unit": "s", "min": 0, "max": 60, "step": 1, "defaultValue": 15},
    {"key": "distanceTriggerM", "label": "触发距离", "unit": "m", "min": 0, "max": 500, "step": 1, "defaultValue": 180},
    {"key": "laneChangeDurationS", "label": "换道持续", "unit": "s", "min": 0, "max": 60, "step": 1, "defaultValue": 12},
    {"key": "laneChangeCooldownS", "label": "换道冷却", "unit": "s", "min": 0, "max": 60, "step": 1, "defaultValue": 7},
    {"key": "queueWeight", "label": "排队权重", "unit": "", "min": 0, "max": 50, "step": 0.1, "defaultValue": 14},
    {"key": "speedWeight", "label": "速度权重", "unit": "", "min": 0, "max": 20, "step": 0.1, "defaultValue": 1.5},
    {"key": "occupancyWeight", "label": "占有率权重", "unit": "", "min": 0, "max": 5, "step": 0.01, "defaultValue": 0.2},
    {"key": "minScoreGain", "label": "最小收益", "unit": "", "min": 0, "max": 50, "step": 0.1, "defaultValue": 4},
]

SECTION_PRIORITY_CONTROL_FEATURES: List[Dict[str, Any]] = [
    {
        "key": "commands",
        "label": "控制结果",
        "stageMode": "table",
        "resultPanel": "section-command-table",
        "metrics": [
            {"label": "控制指令", "value": "车道诱导/绿延", "note": "按仿真时刻加载"},
            {"label": "优化效果", "value": "均速/等待", "note": "基线对比"},
            {"label": "保障对象", "value": "公交车", "note": "按车辆统计"},
            {"label": "数据来源", "value": "SUMO", "note": "output 回放"},
        ],
    },
]

STATION_PRIORITY_CONTROL_FEATURES: List[Dict[str, Any]] = [
    {
        "key": "commands",
        "label": "控制结果",
        "stageMode": "table",
        "resultPanel": "command-table",
        "metrics": [
            {"label": "控制指令", "value": "绿灯延长", "note": "按仿真时刻加载"},
            {"label": "控制效果", "value": "延误/排队", "note": "同窗展示"},
            {"label": "保障对象", "value": "公交车", "note": "按车辆统计"},
            {"label": "数据来源", "value": "SUMO", "note": "output 回放"},
        ],
    },
]

STATION_PRIORITY_STAGE_POINTS: Dict[str, List[Dict[str, Any]]] = {
    "commands": [
        {"label": "1", "title": "事件触发", "detail": "车辆进入虚拟站"},
        {"label": "2", "title": "状态读取", "detail": "排队/速度"},
        {"label": "3", "title": "指令生成", "detail": "绿灯延长"},
        {"label": "4", "title": "指令下发", "detail": "信号控制"},
    ],
    "effects": [
        {"label": "1", "title": "控制前", "detail": "基线状态"},
        {"label": "2", "title": "执行中", "detail": "指令生效"},
        {"label": "3", "title": "控制后", "detail": "回放对比"},
        {"label": "4", "title": "结论", "detail": "保障有效"},
    ],
}

SECTION_PRIORITY_STAGE_POINTS: Dict[str, List[Dict[str, Any]]] = {
    "commands": [
        {"label": "1", "title": "区段识别", "detail": "J9-J12 目标公交"},
        {"label": "2", "title": "车道评分", "detail": "排队/速度/占有率"},
        {"label": "3", "title": "控制生成", "detail": "车道诱导 + 绿延"},
        {"label": "4", "title": "效果评估", "detail": "均速/等待对比"},
    ],
}

CONTROL_DEVICE_STATUSES = {"已连接", "已加载", "回放中", "在线", "接口已定义", "待联动"}
CONTROL_PARAMETER_PRESETS: List[Dict[str, Any]] = [
    {
        "key": "station-priority-standard",
        "label": "进出站保障默认",
        "description": "按进出站保障算法默认配置：准点时距 150-210s，早到驻站等待，晚到绿延 8s 与速度引导。",
        "defaults": {
            "onTimeMinS": 150,
            "onTimeMaxS": 210,
            "targetHeadwayS": 180,
            "holdMinExecuteS": 5,
            "holdMaxExtraTotalS": 60,
            "greenExtensionSeconds": 8,
            "greenCountdownNoRequestS": 10,
            "earlySpeedMinKph": 15,
            "earlySpeedMaxKph": 25,
            "lateSpeedMinKph": 30,
            "lateSpeedMaxKph": 40,
            "speedGridStepKph": 0.36,
            "requestLeadMinS": 8,
            "requestLeadMaxS": 45,
            "ackTimeoutSeconds": 30,
        },
    },
    {
        "key": "station-priority-conservative",
        "label": "保守保障",
        "description": "控制更克制：缩短绿延、降低速度引导上限，并保留较长回执窗口。",
        "defaults": {
            "onTimeMinS": 150,
            "onTimeMaxS": 210,
            "targetHeadwayS": 180,
            "holdMinExecuteS": 5,
            "holdMaxExtraTotalS": 45,
            "greenExtensionSeconds": 6,
            "greenCountdownNoRequestS": 12,
            "earlySpeedMinKph": 15,
            "earlySpeedMaxKph": 22,
            "lateSpeedMinKph": 28,
            "lateSpeedMaxKph": 36,
            "speedGridStepKph": 0.36,
            "requestLeadMinS": 10,
            "requestLeadMaxS": 40,
            "ackTimeoutSeconds": 60,
        },
    },
    {
        "key": "station-priority-fast",
        "label": "快速保障",
        "description": "更积极地触发绿延和速度引导，用于晚点公交保障优先级较高的场景。",
        "defaults": {
            "onTimeMinS": 150,
            "onTimeMaxS": 210,
            "targetHeadwayS": 180,
            "holdMinExecuteS": 5,
            "holdMaxExtraTotalS": 75,
            "greenExtensionSeconds": 8,
            "greenCountdownNoRequestS": 8,
            "earlySpeedMinKph": 15,
            "earlySpeedMaxKph": 25,
            "lateSpeedMinKph": 32,
            "lateSpeedMaxKph": 40,
            "speedGridStepKph": 0.36,
            "requestLeadMinS": 6,
            "requestLeadMaxS": 50,
            "ackTimeoutSeconds": 30,
        },
    },
]
CONTROL_PARAMETER_PRESETS.extend(section_priority_parameter_presets())

def _sumo_virtual_control_device(scene: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    semantic = scene.get("semanticObjects") if isinstance(scene, dict) and isinstance(scene.get("semanticObjects"), dict) else {}
    sumo = semantic.get("perceptionSumo") if isinstance(semantic.get("perceptionSumo"), dict) else {}
    traci = semantic.get("sumo") if isinstance(semantic.get("sumo"), dict) else {}
    contract = traci.get("traciContract") if isinstance(traci.get("traciContract"), dict) else {}
    endpoint = str(sumo.get("sumocfgPath") or contract.get("sumocfgPath") or "SUMO output 回放")
    return {
        "id": "sumo-station-priority-controller",
        "type": "traci",
        "name": "SUMO TraCI 信号控制接口",
        "vendor": "SUMO",
        "proto": "TraCI",
        "endpoint": endpoint,
        "status": "接口已定义",
        "capabilities": ["signal_control"],
        "role": "进出站保障控制回放接口",
    }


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
        if (
            not matched_device
            and matched_binding
            and str(matched_binding.get("targetType") or "") == "signal"
            and signal_devices
        ):
            matched_device = signal_devices[0]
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
    if _is_station_priority_scene(scene) and not any(option.get("value") == "sumo-station-priority-controller" for option in options):
        virtual_device = _sumo_virtual_control_device(scene)
        options.append(
            {
                "value": str(virtual_device.get("id") or "sumo-station-priority-controller"),
                "type": "device",
                "label": str(virtual_device.get("name") or "SUMO TraCI 信号控制接口"),
                "detail": str(virtual_device.get("endpoint") or "SUMO output 回放"),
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


def _is_station_priority_scene(scene: Optional[Dict[str, Any]]) -> bool:
    if not scene:
        return False
    text = " ".join(
        [
            str(scene.get("name") or ""),
            str(scene.get("sceneType") or ""),
            str(scene.get("roadnetFormat") or ""),
            " ".join(str(tag) for tag in (scene.get("tags") or [])),
        ]
    )
    semantic = scene.get("semanticObjects") if isinstance(scene.get("semanticObjects"), dict) else {}
    return (
        "进出站" in text
        or "bus_priority" in text
        or "sumo" in text.lower()
        or isinstance(semantic.get("sumo"), dict)
    )


def _default_control_algorithm(algorithms: List[Dict[str, Any]], task_type: str = "") -> Dict[str, Any]:
    return algorithms[0] if algorithms else {}


def _default_control_task_type(task_type_options: List[Dict[str, Any]], scene: Optional[Dict[str, Any]]) -> str:
    station_type = next((item for item in task_type_options if item.get("value") == "station-priority"), None)
    if station_type:
        return str(station_type.get("label") or "进出站保障")
    return str((task_type_options[0] if task_type_options else {}).get("label") or "进出站保障")


def _control_algorithm_options(config: Dict[str, Any], task_type: str = "") -> List[Dict[str, Any]]:
    options = get_algorithm_catalog().algorithm_entries("control", include_degraded=False)
    filtered = [item for item in options if _control_algorithm_matches_task_type(str(item.get("key") or ""), task_type)]
    return filtered or options


def build_control_task_draft(config: Dict[str, Any], scene: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    task_type_options = config.get("controlTaskTypeOptions") or []
    default_task_type = _default_control_task_type(task_type_options, scene)
    algorithms = _control_algorithm_options(config, default_task_type)
    target_options = control_target_options(scene)
    default_target = target_options[0] if target_options else {}
    default_algorithm = _default_control_algorithm(algorithms, default_task_type)
    preset_options = _control_parameter_presets_for_algorithm(str(default_algorithm.get("key") or ""))
    default_preset = preset_options[0] if preset_options else {"label": "", "defaults": {}}
    return {
        "typeName": default_task_type,
        "taskTypeOptions": [dict(item) for item in task_type_options if isinstance(item, dict)],
        "algoKey": str(default_algorithm.get("key") or ""),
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
        "parameterPresets": [dict(item) for item in preset_options],
        "parameterFields": _control_parameter_fields_for_algorithm(str(default_algorithm.get("key") or "")),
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


def _control_parameter_number(values: Dict[str, Any], key: str, default: float) -> float:
    try:
        return float(values.get(key))
    except (TypeError, ValueError):
        return default


def _control_parameter_summary(preset: str, values: Dict[str, Any]) -> str:
    defaults = dict((CONTROL_PARAMETER_PRESETS[0] if CONTROL_PARAMETER_PRESETS else {}).get("defaults") or {})
    merged = {**defaults, **(values or {})}
    green = _control_parameter_number(merged, "greenExtensionSeconds", 8)
    on_min = _control_parameter_number(merged, "onTimeMinS", 150)
    on_max = _control_parameter_number(merged, "onTimeMaxS", 210)
    late_min = _control_parameter_number(merged, "lateSpeedMinKph", 30)
    late_max = _control_parameter_number(merged, "lateSpeedMaxKph", 40)
    label = preset or "进出站保障参数"
    return "%s · 绿延 %ss · 准点 %.0f-%.0fs · 晚到速度 %.0f-%.0fkm/h" % (
        label,
        int(green) if float(green).is_integer() else green,
        on_min,
        on_max,
        late_min,
        late_max,
    )


CONTROL_ALGORITHM_REGISTRY: Dict[str, Dict[str, Any]] = {
    STATION_PRIORITY_CONTROL_ALGO_KEY: {
        "taskTypes": [{"value": "station-priority", "label": "进出站保障"}],
        "parameterPresets": [dict(item) for item in CONTROL_PARAMETER_PRESETS if str(item.get("key") or "").startswith("station-priority")],
        "parameterFields": STATION_PRIORITY_PARAMETER_FIELDS,
        "summary": _control_parameter_summary,
        "features": STATION_PRIORITY_CONTROL_FEATURES,
        "stagePoints": STATION_PRIORITY_STAGE_POINTS,
    },
    SECTION_PRIORITY_CONTROL_ALGO_KEY: {
        "taskTypes": [{"value": "section-priority", "label": "区段保障"}],
        "parameterPresets": section_priority_parameter_presets(),
        "parameterFields": SECTION_PRIORITY_PARAMETER_FIELDS,
        "summary": section_priority_parameter_summary,
        "features": SECTION_PRIORITY_CONTROL_FEATURES,
        "stagePoints": SECTION_PRIORITY_STAGE_POINTS,
    },
}


def _control_algorithm_meta(algo_key: str) -> Dict[str, Any]:
    manifest = get_algorithm_catalog().get(str(algo_key or ""))
    if manifest and manifest.get("domain") == "control":
        return manifest
    return CONTROL_ALGORITHM_REGISTRY.get(str(algo_key or ""), {})


def _control_algorithm_task_types(algo_key: str) -> List[Dict[str, str]]:
    return [dict(item) for item in (_control_algorithm_meta(algo_key).get("taskTypes") or []) if isinstance(item, dict)]


def _control_algorithm_matches_task_type(algo_key: str, task_type: str = "") -> bool:
    text = str(task_type or "").strip()
    if not text:
        return True
    for item in _control_algorithm_task_types(algo_key):
        if text in {str(item.get("value") or ""), str(item.get("label") or "")}:
            return True
    return False


def _control_algorithm_entry(config: Dict[str, Any], algo_key: str) -> Dict[str, Any]:
    entry = next(
        (
            dict(item)
            for item in (config.get("algoEntries") or [])
            if isinstance(item, dict) and item.get("domain") == "control" and item.get("key") == algo_key
        ),
        {"key": algo_key, "domain": "control", "name": algo_key, "input": "", "output": "", "metric": ""},
    )
    entry["taskTypes"] = _control_algorithm_task_types(algo_key)
    return entry


def _control_parameter_field_fallbacks(presets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    defaults = dict((presets[0] if presets else {}).get("defaults") or {})
    return [
        {"key": key, "label": key, "unit": "", "min": 0, "max": 999999, "step": 1, "defaultValue": value}
        for key, value in defaults.items()
    ]


def _control_parameter_presets_for_algorithm(algo_key: str) -> List[Dict[str, Any]]:
    meta = _control_algorithm_meta(algo_key)
    presets = meta.get("parameterPresets") if isinstance(meta, dict) else None
    if isinstance(presets, list) and presets:
        return [dict(item) for item in presets if isinstance(item, dict)]
    return [dict(item) for item in CONTROL_PARAMETER_PRESETS if str(item.get("key") or "").startswith("station-priority")]


def _control_parameter_fields_for_algorithm(algo_key: str) -> List[Dict[str, Any]]:
    meta = _control_algorithm_meta(algo_key)
    fields = meta.get("parameterFields") if isinstance(meta, dict) else None
    if isinstance(fields, list) and fields:
        return [dict(item) for item in fields if isinstance(item, dict)]
    return _control_parameter_field_fallbacks(_control_parameter_presets_for_algorithm(algo_key))


def _control_parameter_summary_for_algorithm(algo_key: str, preset: str, values: Dict[str, Any]) -> str:
    if algo_key == SECTION_PRIORITY_CONTROL_ALGO_KEY:
        return section_priority_parameter_summary(preset, values)
    if algo_key == STATION_PRIORITY_CONTROL_ALGO_KEY:
        return _control_parameter_summary(preset, values)
    summary = _control_algorithm_meta(algo_key).get("summary")
    if callable(summary):
        return str(summary(preset, values))
    return _control_parameter_summary(preset, values)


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

    algorithms = _control_algorithm_options(config, str(draft.get("typeName") or ""))
    if algorithms and not any(item.get("key") == draft.get("algoKey") for item in algorithms):
        draft["algoKey"] = str(algorithms[0].get("key") or "")
    presets = _control_parameter_presets_for_algorithm(str(draft.get("algoKey") or ""))
    parameter_fields = _control_parameter_fields_for_algorithm(str(draft.get("algoKey") or ""))
    if not draft.get("paramPreset"):
        draft["paramPreset"] = presets[0]["label"] if presets else "进出站保障默认"
    selected_preset = next((item for item in presets if item.get("label") == draft.get("paramPreset")), None)
    if not selected_preset and presets:
        selected_preset = presets[0]
        draft["paramPreset"] = selected_preset.get("label")
        draft["parameterValues"] = {}
    if not draft["parameterValues"] and selected_preset:
        draft["parameterValues"] = dict(selected_preset.get("defaults") or {})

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
    parameter_summary = _control_parameter_summary_for_algorithm(
        str(draft.get("algoKey") or ""),
        str(draft.get("paramPreset") or ""),
        draft.get("parameterValues") or {},
    )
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
            "parameterFields": parameter_fields,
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
    if scene and _is_station_priority_scene(scene) and not signal_devices:
        signal_devices = [_sumo_virtual_control_device(scene)]
    target = _find_control_binding_target(task, scene, signal_devices)
    selected_devices = [target["device"]] if target.get("device") else ([] if target.get("requestedTargetId") else signal_devices)
    issue = ""
    if not scene:
        issue = "控制任务未绑定场景。"
    elif not devices and not signal_devices:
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


def _stage_points_for_task(
    feature_key: str,
    status: str,
    runtime: Optional[Dict[str, Any]] = None,
    stage_sources: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> List[Dict[str, Any]]:
    source_points = (stage_sources or {}).get(feature_key) or CONTROL_STAGE_POINTS.get(feature_key) or CONTROL_STAGE_POINTS["chain"]
    points = [dict(point) for point in source_points]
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
    station_control = _station_control_from_runtime(runtime)
    if station_control:
        commands = station_control.get("commands") if isinstance(station_control.get("commands"), list) else []
        effects = station_control.get("effects") if isinstance(station_control.get("effects"), list) else []
        source_label = str(station_control.get("sourceLabel") or station_control.get("source") or "SUMO output")
        events = [
            {
                "time": "仿真 %ss" % (station_control.get("simTimeS") or "-"),
                "title": "进出站事件接入",
                "detail": "%s · 读取虚拟站进/出事件 %s 条。" % (source_label, len(station_control.get("inputEvents") or [])),
                "tone": "normal",
            },
            {
                "time": _format_runtime_time(runtime.get("startedAt")),
                "title": "控制策略生成",
                "detail": "根据公交车进站触发、进口道排队和车道速度生成 %s 条控制指令。" % len(commands),
                "tone": "good" if commands else "warn",
            },
            {
                "time": _format_runtime_time(runtime.get("updatedAt")),
                "title": "控制指令下发",
                "detail": "首条指令：%s。" % (commands[0].get("instruction") if commands else "暂无可下发指令"),
                "tone": "good" if commands else "warn",
            },
            {
                "time": _format_runtime_time(runtime.get("updatedAt")),
                "title": "保障效果回放",
                "detail": "生成 %s 条公交保障效果记录，用于观察控制是否有效。" % len(effects),
                "tone": "good" if effects else "normal",
            },
        ]
        if runtime.get("stoppedAt") and str(runtime.get("status") or "") == "ready":
            events.append(
                {
                    "time": _format_runtime_time(runtime.get("stoppedAt")),
                    "title": "控制任务停止",
                    "detail": "任务已停止，后续不再下发新的控制指令。",
                    "tone": "normal",
                }
            )
        return events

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


def _station_control_from_runtime(runtime: Dict[str, Any]) -> Dict[str, Any]:
    latest_frame = runtime.get("latestFrame") if isinstance(runtime.get("latestFrame"), dict) else {}
    summary = latest_frame.get("summary") if isinstance(latest_frame.get("summary"), dict) else {}
    station_control = summary.get("stationControl") if isinstance(summary.get("stationControl"), dict) else {}
    return station_control


def _section_control_from_runtime(runtime: Dict[str, Any]) -> Dict[str, Any]:
    latest_frame = runtime.get("latestFrame") if isinstance(runtime.get("latestFrame"), dict) else {}
    summary = latest_frame.get("summary") if isinstance(latest_frame.get("summary"), dict) else {}
    section_control = summary.get("sectionControl") if isinstance(summary.get("sectionControl"), dict) else {}
    return section_control


def control_task_view(task: Dict[str, Any], runtime: Dict[str, Any], feature_key: str = "chain") -> Dict[str, Any]:
    status = str(task.get("status") or runtime.get("status") or "ready")
    expose_results = status in {"running", "done"}
    station_control = _station_control_from_runtime(runtime) if expose_results else {}
    section_control = _section_control_from_runtime(runtime) if expose_results else {}
    is_station_priority = str(task.get("algoKey") or "") == STATION_PRIORITY_CONTROL_ALGO_KEY
    is_section_priority = str(task.get("algoKey") or "") == SECTION_PRIORITY_CONTROL_ALGO_KEY
    valid_stage_keys = _control_algorithm_meta(str(task.get("algoKey") or "")).get("stagePoints")
    if not isinstance(valid_stage_keys, dict):
        valid_stage_keys = CONTROL_STAGE_POINTS
    default_key = "commands" if is_station_priority or is_section_priority else "chain"
    key = feature_key if feature_key in valid_stage_keys else default_key
    active_control = section_control if is_section_priority else station_control
    return {
        "taskId": task.get("id"),
        "status": status,
        "runtime": runtime,
        "stagePoints": _stage_points_for_task(key, status, runtime, valid_stage_keys),
        "events": active_control.get("events") if isinstance(active_control.get("events"), list) else _control_task_events(task, runtime),
        "commandRows": active_control.get("commands") if isinstance(active_control.get("commands"), list) else [],
        "effectRows": active_control.get("effects") if isinstance(active_control.get("effects"), list) else [],
        "stationControl": station_control,
        "sectionControl": section_control,
    }


def _control_task_page_row(
    task: Dict[str, Any],
    scene: Optional[Dict[str, Any]] = None,
    start_issue_resolver: Optional[Callable[[Dict[str, Any]], str]] = None,
) -> Dict[str, Any]:
    features = control_effects(str(task.get("algoKey") or "")).get("features", [])
    runtime = resolve_control_task_runtime(task, scene) if scene else None
    status = str(task.get("status") or "ready")
    issue = "" if status == "running" else str((runtime or {}).get("issue") or "")
    if status != "running" and not issue and start_issue_resolver:
        issue = str(start_issue_resolver(task) or "")
    runnable = bool((runtime or {}).get("runnable")) and not issue
    raw_type_name = str(task.get("typeName") or "控制任务")
    type_alias = CONTROL_TASK_TYPE_ALIASES.get(raw_type_name)
    return {
        "id": task.get("id"),
        "sceneId": task.get("sceneId"),
        "typeName": str((type_alias or {}).get("label") or raw_type_name),
        "algoName": str(task.get("algoName") or "未选择算法"),
        "sceneName": str(task.get("sceneName") or ""),
        "status": status,
        "statusLabel": CONTROL_STATUS_LABELS.get(status, status),
        "features": features,
        "issue": issue,
        "actions": _control_task_actions(status, runnable, issue),
    }


def control_page_view(
    tasks: List[Dict[str, Any]],
    signal_run: Optional[Dict[str, Any]] = None,
    scene_resolver: Optional[Any] = None,
    start_issue_resolver: Optional[Callable[[Dict[str, Any]], str]] = None,
    query: str = "",
    scene_id: Optional[int] = None,
    active_task_id: Optional[int] = None,
) -> Dict[str, Any]:
    scene_tasks = [task for task in tasks if scene_id is None or task.get("sceneId") == scene_id]
    run = signal_run or LIVE_SIGNAL_REPLAY["run"]
    done_count = len([task for task in scene_tasks if task.get("status") == "done"])
    footer_stats = [
        {"key": "doneTasks", "label": "完成任务", "value": str(done_count)},
        {"key": "greenExtension", "label": "绿延请求", "value": "%ss" % (run.get("requestedSeconds") or 0)},
    ]
    task_rows = [
        _control_task_page_row(
            task,
            scene_resolver(int(task.get("sceneId"))) if scene_resolver and task.get("sceneId") is not None else None,
            start_issue_resolver,
        )
        for task in scene_tasks
    ]
    task_types = get_algorithm_catalog().task_type_options("control")
    known_type_labels = {str(item.get("label") or "") for item in task_types}
    for task in scene_tasks:
        raw_label = str(task.get("typeName") or "").strip()
        alias = CONTROL_TASK_TYPE_ALIASES.get(raw_label)
        label = str((alias or {}).get("label") or raw_label)
        value = str((alias or {}).get("value") or "")
        if label and label not in known_type_labels:
            known_type_labels.add(label)
            task_types.append({"value": value or label, "label": label})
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
        "sceneId": scene_id,
        "activeTaskId": active_task_id if any(task.get("id") == active_task_id for task in scene_tasks) else (scene_tasks[0].get("id") if scene_tasks else None),
        "query": normalized_query,
        "totalTaskCount": len(scene_tasks),
        "filteredTaskCount": len(task_rows),
        "statusLabels": dict(CONTROL_STATUS_LABELS),
        "taskFeatures": {
            str(task.get("id")): control_effects(str(task.get("algoKey") or "")).get("features", [])
            for task in scene_tasks
            if task.get("id") is not None
        },
        "tasks": task_rows,
        "taskTypes": task_types,
        "candidates": control_effects("").get("candidates", []),
        "footerStats": footer_stats,
        "stage": {
            "syncLabel": "后端灯态同步",
            "footerStats": footer_stats,
        },
        "emptyText": "未找到匹配的控制任务" if normalized_query else "当前搜索条件下没有控制任务。",
    }


def control_effects(algo_key: str = "") -> Dict[str, Any]:
    meta = _control_algorithm_meta(algo_key)
    registry_features = meta.get("features") if isinstance(meta, dict) else None
    if isinstance(registry_features, list) and registry_features:
        features = [dict(feature) for feature in registry_features if isinstance(feature, dict)]
    else:
        features = [dict(feature) for feature in CONTROL_FEATURES]
    if algo_key == "signal-opt":
        features = [feature for feature in features if feature["key"] != "candidate"]
    elif algo_key == "cmts-gen":
        features = [feature for feature in features if feature["key"] != "phase"]
    stage_points = {key: [dict(point) for point in points] for key, points in CONTROL_STAGE_POINTS.items()}
    registry_stage_points = meta.get("stagePoints") if isinstance(meta, dict) else None
    for key, points in (registry_stage_points.items() if isinstance(registry_stage_points, dict) else []):
        stage_points[key] = [dict(point) for point in points]
    return {
        "features": features,
        "stagePoints": stage_points,
        "candidates": [
            {**candidate, "toneLabel": CONTROL_CANDIDATE_TONE_LABELS.get(candidate.get("tone") or "normal", "观测")}
            for candidate in CONTROL_EFFECT_CANDIDATES
        ],
    }
