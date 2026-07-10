from __future__ import annotations

from typing import Any, Dict, List

from . import seed


NAV_TABS: List[Dict[str, str]] = [
    {"key": "scene", "label": "场景", "sub": "E-adapter", "order": "1"},
    {"key": "sense", "label": "感知", "sub": "E-sensor", "order": "2"},
    {"key": "control", "label": "控制", "sub": "E-controller", "order": "3"},
    {"key": "algo", "label": "算法", "sub": "E-computer", "order": "4"},
]

SCENE_ROADNET_OPTIONS: List[Dict[str, str]] = [
    {
        "key": "gaosubei",
        "label": "高速北路网",
        "format": "geojson",
        "formatLabel": "GeoJSON 车道线 + 触发区",
        "sourceType": "builtin",
    },
    {
        "key": "shuiyangjiang",
        "label": "水阳江路网",
        "format": "opennet",
        "formatLabel": "OpenNet 车道边界 + 触发区",
        "sourceType": "builtin",
    },
    {
        "key": "jiading-platform-flow",
        "label": "嘉定示范区路网",
        "format": "geojson",
        "formatLabel": "GeoJSON 标线 + 雷视融合区",
        "sourceType": "builtin",
    },
    {
        "key": "roadside-video-flow",
        "label": "路侧视频感知路网",
        "format": "geojson",
        "formatLabel": "GeoJSON 路侧地图元素 + 视频感知区",
        "sourceType": "builtin",
    },
]

SIGNAL_HEADS: List[Dict[str, Any]] = [
    {"label": "北", "phases": {"1": "r", "2": "r", "3": "g", "4": "r", "5": "g", "6": "r"}},
    {"label": "西", "phases": {"1": "g", "2": "r", "3": "r", "4": "r", "5": "r", "6": "g"}},
    {"label": "南", "phases": {"1": "r", "2": "g", "3": "r", "4": "g", "5": "r", "6": "r"}},
    {"label": "东", "phases": {"1": "g", "2": "r", "3": "r", "4": "r", "5": "r", "6": "g"}},
    {"label": "北左", "phases": {"1": "r", "2": "r", "3": "r", "4": "r", "5": "g", "6": "r"}},
    {"label": "西左", "phases": {"1": "r", "2": "r", "3": "g", "4": "r", "5": "r", "6": "r"}},
]

PHASE_DURATIONS: List[int] = [30, 25, 20, 30, 25, 20]


def option(value: str, label: str) -> Dict[str, str]:
    return {"value": value, "label": label}


def build_platform_config() -> Dict[str, Any]:
    return {
        "version": 1,
        "navTabs": NAV_TABS,
        "sceneRoadnetOptions": SCENE_ROADNET_OPTIONS,
        "sceneRoadnetSourceOptions": [
            option("builtin", "使用已有路网"),
            option("imported", "导入新路网"),
        ],
        "sceneRoadnetFormatOptions": [
            option("geojson", "GeoJSON 路网"),
            option("sumo", "SUMO 包 / 路网"),
            option("opennet", "OpenNet 路网 (.json)"),
        ],
        "sceneDataModeOptions": [
            option("offline", "离线数据"),
            option("online", "在线感知"),
            option("scene-file", "场景文件接入"),
            option("replay", "车路协同回放"),
        ],
        "sceneDeviceTypeOptions": [
            option("roadside-camera", "路侧摄像头"),
            option("radar", "雷达"),
            option("drone", "无人机"),
            option("signal", "信号机"),
            option("rsu", "RSU"),
            option("obu", "OBU"),
            option("mec", "MEC"),
            option("traci", "TraCI 接口"),
        ],
        "sceneDeviceVendorOptions": [
            option("hisense", "海信"),
            option("hikvision", "海康威视"),
            option("dahua", "大华"),
            option("robosense", "RoboSense"),
            option("openclaw", "OpenClaw"),
            option("eclipse", "Eclipse"),
            option("custom", "国产工控"),
        ],
        "sceneDeviceProtoOptions": [
            option("v2x", "V2X"),
            option("gb28181", "GB/T 28181"),
            option("ntcip", "NTCIP"),
            option("private", "私有协议"),
            option("rtsp", "RTSP"),
            option("mavlink", "MAVLink"),
            option("traci", "TraCI"),
        ],
        "senseTaskTypeOptions": [
            option("object", "对象感知"),
            option("state", "状态感知"),
            option("event", "事件感知"),
        ],
        "senseDeviceCategories": [
            {"key": "roadside-camera", "label": "路侧摄像头", "capabilities": ["camera_stream"]},
            {"key": "radar", "label": "雷达", "capabilities": ["radar_fusion"]},
            {"key": "drone", "label": "无人机", "capabilities": ["drone_stream"]},
            {"key": "sumo-traci", "label": "SUMO 回放", "capabilities": ["data_replay"]},
        ],
        "senseTaskSceneBindingOptions": [
            option("current", "当前场景"),
            option("select", "指定场景"),
        ],
        "senseTaskParamPresetOptions": [
            option("standard", "标准阈值"),
            option("sparse", "轻量阈值"),
            option("dense", "高灵敏阈值"),
            option("custom", "自定义参数"),
        ],
        "senseTaskDataSourceOptions": [
            option("camera", "路侧摄像头流"),
            option("fusion", "雷达融合流"),
            option("drone", "无人机流"),
            option("replay", "回放数据"),
            option("scene-file", "场景文件数据"),
        ],
        "controlTaskTypeOptions": [
            option("station-priority", "进出站保障"),
            option("section-priority", "区段保障"),
            option("site-priority", "站点保障"),
            option("integrated-priority", "综合保障"),
        ],
        "algoEntries": seed.ALGORITHMS,
        "signalHeads": SIGNAL_HEADS,
        "phaseDurations": PHASE_DURATIONS,
    }
