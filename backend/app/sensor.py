from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .sumo_perception import (
    SUMO_DATA_SOURCE_ID,
    SUMO_DATA_SOURCE_LABEL,
    has_sumo_perception,
    is_sumo_data_source_name,
    is_sumo_perception_algorithm,
    sumo_algorithm_by_key,
    sumo_algorithm_key_for_task_type,
    sumo_algorithm_options,
    sumo_data_source_option,
    sumo_virtual_device,
)


DeviceCapability = str

CONNECTED_STATUSES = {"已连接", "回放中", "已加载", "在线", "接口已定义"}
GENERIC_DATA_SOURCE_LABELS = {"场景数据源", "在线数据", "离线数据", "数据源", "默认数据源"}

TASK_STATUS_LABELS = {
    "ready": "待运行",
    "running": "运行中",
    "done": "已完成",
}

CAPABILITY_LABELS = {
    "camera_stream": "视频",
    "radar_fusion": "雷达",
    "drone_stream": "无人机",
    "rsu_v2x": "V2X",
    "signal_control": "信号",
    "edge_compute": "边缘",
    "vehicle_probe": "车端",
    "data_replay": "回放",
}

SENSE_DEVICE_CATEGORIES = [
    {"key": "roadside-camera", "label": "路侧摄像头", "capabilities": ["camera_stream"]},
    {"key": "radar", "label": "雷达", "capabilities": ["radar_fusion"]},
    {"key": "drone", "label": "无人机", "capabilities": ["drone_stream"]},
    {"key": "sumo-traci", "label": "SUMO 回放", "capabilities": ["data_replay"]},
]

CAPABILITY_PATTERNS = {
    "camera_stream": re.compile(r"摄像|camera|rtsp|gb/?t?\s*28181|28181", re.I),
    "radar_fusion": re.compile(r"雷视|雷达|radar|fusion|融合", re.I),
    "drone_stream": re.compile(r"无人机|低空|uav|drone|mavlink", re.I),
    "rsu_v2x": re.compile(r"rsu|v2x|路侧", re.I),
    "signal_control": re.compile(r"信号|signal|ntcip|相位|控制机", re.I),
    "edge_compute": re.compile(r"mec|边缘|compute|计算", re.I),
    "vehicle_probe": re.compile(r"obu|车载|vehicle|probe|traci|sumo", re.I),
    "data_replay": re.compile(r"回放|replay|离线|traci|sumo|仿真", re.I),
}

TASK_CAPABILITY_PATTERNS = {
    "camera_stream": [
        re.compile(r"yolo|对象|目标|camera|摄像", re.I),
        re.compile(r"bev|状态|路口", re.I),
    ],
    "rsu_v2x": [re.compile(r"bev|状态|v2x|rsu", re.I)],
    "radar_fusion": [re.compile(r"雷视|融合|fusion|radar", re.I)],
    "drone_stream": [re.compile(r"无人机|低空|uav|drone", re.I)],
    "edge_compute": [re.compile(r"事件|scene-graph|场景图", re.I)],
    "vehicle_probe": [re.compile(r"sumo|traci|obu|车端|车辆", re.I)],
    "data_replay": [re.compile(r"回放|replay|sumo|traci|仿真", re.I)],
}

SENSOR_PARAMETER_PRESETS = [
    {
        "key": "standard",
        "label": "标准阈值",
        "description": "默认在线感知参数，兼顾稳定性和刷新速度。",
        "defaults": {"confidence": 0.5, "sampleInterval": 1, "resultWindow": 30},
    },
    {
        "key": "sparse",
        "label": "轻量阈值",
        "description": "降低计算压力，适合低帧率或边缘资源紧张场景。",
        "defaults": {"confidence": 0.62, "sampleInterval": 2, "resultWindow": 20},
    },
    {
        "key": "dense",
        "label": "高灵敏阈值",
        "description": "提高召回，适合事件排查和密集交通观测。",
        "defaults": {"confidence": 0.35, "sampleInterval": 1, "resultWindow": 45},
    },
    {
        "key": "custom",
        "label": "自定义参数",
        "description": "保留给后续参数表单扩展，由后端 schema 约束。",
        "defaults": {"confidence": 0.5, "sampleInterval": 1, "resultWindow": 30},
    },
]

SENSOR_PARAMETER_FIELDS = [
    {
        "key": "confidence",
        "label": "置信度阈值",
        "type": "number",
        "unit": "",
        "min": 0.05,
        "max": 0.95,
        "step": 0.05,
    },
    {
        "key": "sampleInterval",
        "label": "采样周期",
        "type": "number",
        "unit": "s",
        "min": 1,
        "max": 10,
        "step": 1,
    },
    {
        "key": "resultWindow",
        "label": "结果窗口",
        "type": "number",
        "unit": "s",
        "min": 5,
        "max": 120,
        "step": 5,
    },
]


def sensor_data_source_options(config: Dict[str, Any], scene: Optional[Dict[str, Any]] = None) -> List[Dict[str, str]]:
    scene_sources = [
        source
        for source in ((scene or {}).get("dataSources") or [])
        if isinstance(source, dict) and not (isinstance(source.get("config"), dict) and source["config"].get("hidden"))
    ]
    sumo_option = [sumo_data_source_option(scene)] if has_sumo_perception(scene) else []
    device_sources = [
        option
        for option in device_data_source_options(scene)
        if not (sumo_option and is_sumo_data_source_name(option.get("label")))
    ]
    if scene_sources:
        return sumo_option + [
            {
                "value": str(source.get("id") or source.get("name") or "场景数据源"),
                "label": str(source.get("name") or source.get("id") or "场景数据源"),
                "detail": str(source.get("endpoint") or source.get("sourceType") or "已登记"),
            }
            for source in scene_sources
        ] + device_sources
    if device_sources:
        return sumo_option + device_sources
    return sumo_option + [
        {
            "value": str(item.get("label") or item.get("value") or ""),
            "label": str(item.get("label") or item.get("value") or "数据源"),
            "detail": "后端默认",
        }
        for item in (config.get("senseTaskDataSourceOptions") or [])
        if isinstance(item, dict)
    ]


def device_data_source_options(scene: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    options: List[Dict[str, str]] = []
    seen: set[str] = set()
    for device in sensor_scene_runtime_devices(scene):
        data_config = str(device.get("dataConfig") or "").strip()
        endpoint = str(device.get("endpoint") or "").strip()
        if not data_config and not endpoint:
            continue
        label = data_config or endpoint
        if label in seen:
            continue
        seen.add(label)
        options.append(
            {
                "value": str(device.get("id") or label),
                "label": label,
                "detail": "%s 绑定数据" % str(device.get("name") or device.get("type") or "设备"),
            }
        )
    return options


def sensor_algorithm_options(
    config: Dict[str, Any],
    scene: Optional[Dict[str, Any]] = None,
    task_type: str = "",
) -> List[Dict[str, Any]]:
    algorithms = [
        dict(item)
        for item in (config.get("algoEntries") or [])
        if isinstance(item, dict) and item.get("domain") == "sense"
    ]
    if not has_sumo_perception(scene):
        return algorithms

    sumo_algorithms = sumo_algorithm_options(task_type)
    sumo_keys = {str(item.get("key") or "") for item in sumo_algorithms}
    return sumo_algorithms + [item for item in algorithms if str(item.get("key") or "") not in sumo_keys]


def default_sensor_algorithm_key(
    algorithms: List[Dict[str, Any]],
    scene: Optional[Dict[str, Any]],
    task_type: str = "",
) -> str:
    if has_sumo_perception(scene):
        sumo_key = sumo_algorithm_key_for_task_type(task_type)
        if any(str(item.get("key") or "") == sumo_key for item in algorithms):
            return sumo_key
    return str((algorithms[0] if algorithms else {}).get("key") or "")


def build_sensor_task_draft(config: Dict[str, Any], scene: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    task_type_options = config.get("senseTaskTypeOptions") or []
    task_type = str((task_type_options[0] if task_type_options else {}).get("label") or "对象感知")
    algorithms = sensor_algorithm_options(config, scene, task_type)
    default_algo_key = default_sensor_algorithm_key(algorithms, scene, task_type)
    schema = sensor_parameter_schema(
        default_algo_key,
        task_type,
    )
    default_preset = next(
        (item for item in schema.get("presets", []) if item.get("label") == schema.get("defaultPreset")),
        schema.get("presets", [{}])[0],
    )
    data_source_options = sensor_data_source_options(config, scene)
    sumo_source = next((item for item in data_source_options if item.get("value") == SUMO_DATA_SOURCE_ID), None)
    data_source = str(((sumo_source or data_source_options[0]) if data_source_options else {}).get("label") or "路侧摄像头流")
    return {
        "typeName": task_type,
        "taskTypeOptions": [dict(item) for item in task_type_options if isinstance(item, dict)],
        "algoKey": default_algo_key,
        "algorithmOptions": [dict(item) for item in algorithms],
        "sceneBinding": "current",
        "sceneId": (scene or {}).get("id"),
        "paramPreset": schema.get("defaultPreset") or "标准阈值",
        "parameterValues": dict(default_preset.get("defaults") or {}),
        "dataSource": data_source,
        "dataSourceOptions": data_source_options,
        "deviceIds": [],
        "controlTargetId": "",
        "controlTargetType": "",
    }


def _algorithm_summary(algorithms: List[Dict[str, Any]], algo_key: str, fallback: str = "未选择算法") -> Dict[str, str]:
    algorithm = next((item for item in algorithms if str(item.get("key") or "") == algo_key), None)
    if not algorithm and is_sumo_perception_algorithm(algo_key):
        algorithm = sumo_algorithm_by_key(algo_key)
    return {
        "key": algo_key,
        "name": str((algorithm or {}).get("name") or fallback),
        "input": str((algorithm or {}).get("input") or ""),
        "output": str((algorithm or {}).get("output") or ""),
        "metric": str((algorithm or {}).get("metric") or ""),
    }


def _sensor_parameter_summary(preset: str, values: Dict[str, Any]) -> str:
    parts = []
    sample = values.get("sampleInterval") if isinstance(values, dict) else None
    window = values.get("resultWindow") if isinstance(values, dict) else None
    confidence = values.get("confidence") if isinstance(values, dict) else None
    if sample not in (None, ""):
        parts.append("采样 %ss" % sample)
    if window not in (None, ""):
        parts.append("窗口 %ss" % window)
    if confidence not in (None, ""):
        parts.append("阈值 %s" % confidence)
    return "%s · %s" % (preset or "标准阈值", " · ".join(parts) if parts else "参数待配置")


def build_sensor_task_draft_view(
    config: Dict[str, Any],
    scene: Optional[Dict[str, Any]] = None,
    task: Optional[Dict[str, Any]] = None,
    tasks: Optional[List[Dict[str, Any]]] = None,
    focus_point_id: Optional[str] = None,
) -> Dict[str, Any]:
    base = build_sensor_task_draft(config, scene)
    incoming = task if isinstance(task, dict) else {}
    draft = {**base, **incoming}
    draft["sceneId"] = draft.get("sceneId") if draft.get("sceneId") is not None else (scene or {}).get("id")
    draft["deviceIds"] = draft.get("deviceIds") if isinstance(draft.get("deviceIds"), list) else []

    data_source_options = sensor_data_source_options(config, scene)
    draft["dataSourceOptions"] = data_source_options
    if not str(draft.get("dataSource") or "").strip() and data_source_options:
        sumo_source = next((item for item in data_source_options if item.get("value") == SUMO_DATA_SOURCE_ID), None)
        draft["dataSource"] = str((sumo_source or data_source_options[0]).get("label") or "")
    algorithms = sensor_algorithm_options(config, scene, str(draft.get("typeName") or ""))
    if has_sumo_perception(scene) and is_sumo_data_source_name(draft.get("dataSource")):
        expected_sumo_key = sumo_algorithm_key_for_task_type(draft.get("typeName"))
        if expected_sumo_key:
            draft["algoKey"] = expected_sumo_key
    elif not any(str(item.get("key") or "") == str(draft.get("algoKey") or "") for item in algorithms):
        draft["algoKey"] = default_sensor_algorithm_key(algorithms, scene, str(draft.get("typeName") or ""))

    schema = sensor_parameter_schema(str(draft.get("algoKey") or ""), str(draft.get("typeName") or ""))
    if not draft.get("paramPreset"):
        draft["paramPreset"] = schema.get("defaultPreset") or "标准阈值"
    selected_preset = next((item for item in schema.get("presets", []) if item.get("label") == draft.get("paramPreset")), None)
    parameter_values = draft.get("parameterValues") if isinstance(draft.get("parameterValues"), dict) else {}
    if not parameter_values and selected_preset:
        parameter_values = dict(selected_preset.get("defaults") or {})
    draft["parameterValues"] = parameter_values

    check_task = {
        "id": int(draft.get("id") or 0),
        "typeName": str(draft.get("typeName") or ""),
        "algoKey": str(draft.get("algoKey") or ""),
        "sceneId": draft.get("sceneId"),
        "status": "ready",
        "deviceIds": draft.get("deviceIds") or [],
        "dataSource": str(draft.get("dataSource") or ""),
        "paramPreset": str(draft.get("paramPreset") or ""),
        "parameterValues": parameter_values,
        "binding": {
            "sceneId": draft.get("sceneId"),
            "deviceIds": draft.get("deviceIds") or [],
            "dataSource": str(draft.get("dataSource") or ""),
            "parameterPreset": str(draft.get("paramPreset") or ""),
            "parameterValues": parameter_values,
            "focusPointId": focus_point_id,
        },
    }
    runtime = build_sensor_scene_runtime(scene, tasks or [], focus_point_id, draft.get("deviceIds") or [])
    binding = resolve_sensor_task_runtime(check_task, scene, focus_point_id)
    data_source_check = binding.get("dataSourceCheck") or {}
    data_source_summary = (
        str(data_source_check.get("issue") or "")
        or "%s · %s" % (data_source_check.get("sourceName") or draft.get("dataSource") or "未选择数据", data_source_check.get("detail") or "已登记")
    )
    algorithm = _algorithm_summary(algorithms, str(draft.get("algoKey") or ""), "未选择感知算法")
    scene_name = str((scene or {}).get("name") or "未绑定场景")
    can_save = bool(str(draft.get("typeName") or "").strip()) and bool(binding.get("canSave"))
    return {
        "draft": draft,
        "schema": schema,
        "runtime": runtime,
        "binding": binding,
        "summary": {
            "algorithm": algorithm.get("name") or "未选择算法",
            "parameter": _sensor_parameter_summary(str(draft.get("paramPreset") or ""), parameter_values),
            "data": "%s · %s" % (draft.get("dataSource") or "未选择数据", scene_name),
            "device": str(runtime.get("selectedDeviceSummary") or ""),
            "check": str(binding.get("checkSummary") or ("感知输入可运行" if binding.get("runnable") else "感知输入不可运行")),
            "dataSourceCheck": data_source_summary,
        },
        "options": {
            "taskTypes": [dict(item) for item in (config.get("senseTaskTypeOptions") or []) if isinstance(item, dict)],
            "algorithms": algorithms,
            "dataSources": data_source_options,
            "parameterPresets": schema.get("presets") or [],
            "deviceGroups": runtime.get("deviceGroups") or [],
        },
        "canSave": can_save,
    }


def sensor_parameter_schema(algo_key: str = "", task_type: str = "") -> Dict[str, Any]:
    default_preset = SENSOR_PARAMETER_PRESETS[0]
    return {
        "schemaVersion": 1,
        "algoKey": algo_key,
        "taskType": task_type,
        "presets": [dict(item) for item in SENSOR_PARAMETER_PRESETS],
        "fields": [dict(item) for item in SENSOR_PARAMETER_FIELDS],
        "defaultPreset": default_preset["label"],
        "summaryTemplate": "{preset} · 采样 {sampleInterval}s · 窗口 {resultWindow}s",
    }


def device_runtime_id(device: Dict[str, Any], index: int) -> str:
    return (
        str(device.get("id") or "").strip()
        or str(device.get("endpoint") or "").strip()
        or str(device.get("name") or "").strip()
        or "device-%s" % (index + 1)
    )


def infer_device_capabilities(device: Dict[str, Any]) -> List[DeviceCapability]:
    capabilities = set(device.get("capabilities") or [])
    text = " ".join(
        str(device.get(key) or "")
        for key in ["type", "proto", "dataConfig", "data_config", "name"]
    )
    for capability, pattern in CAPABILITY_PATTERNS.items():
        if pattern.search(text):
            capabilities.add(capability)
    return sorted(capabilities)


def normalize_runtime_devices(devices: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    normalized = []
    for index, device in enumerate(devices):
        item = dict(device)
        item["id"] = device_runtime_id(item, index)
        item["capabilities"] = infer_device_capabilities(item)
        item["connected"] = str(item.get("status") or "") in CONNECTED_STATUSES
        normalized.append(item)
    return normalized


def sensor_scene_runtime_devices(scene: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    devices = normalize_runtime_devices((scene or {}).get("devices") or [])
    if has_sumo_perception(scene):
        virtual_device = sumo_virtual_device(scene)
        existing_ids = {str(device.get("id") or "") for device in devices}
        if str(virtual_device.get("id") or "") not in existing_ids:
            devices.append(virtual_device)
    return devices


def infer_task_required_capabilities(task: Dict[str, Any]) -> List[DeviceCapability]:
    binding = task.get("binding") if isinstance(task.get("binding"), dict) else {}
    explicit = binding.get("inputCapabilities") or binding.get("input_capabilities") or []
    if explicit:
        return sorted({str(item) for item in explicit})

    text = " ".join(
        str(task.get(key) or "")
        for key in ["typeName", "type_name", "algoName", "algo_name", "algoKey", "algo_key", "dataSummary", "data_summary"]
    )
    required = set()
    for capability, patterns in TASK_CAPABILITY_PATTERNS.items():
        if any(pattern.search(text) for pattern in patterns):
            required.add(capability)
    return sorted(required)


def sensor_task_actions(status: str, runnable: bool, issue: str = "") -> List[Dict[str, Any]]:
    return [
        {
            "key": "start",
            "label": "运行",
            "enabled": status != "running" and runnable,
            "disabledReason": "任务运行中。" if status == "running" else (issue if not runnable else ""),
        },
        {
            "key": "stop",
            "label": "停止",
            "enabled": status == "running",
            "disabledReason": "" if status == "running" else "任务尚未运行。",
        },
    ]


def format_capabilities(capabilities: List[DeviceCapability]) -> str:
    return "/".join(CAPABILITY_LABELS.get(capability, capability) for capability in capabilities) if capabilities else "通用输入"


def sensor_task_binding_label(runnable: bool, devices: List[Dict[str, Any]], required_capabilities: List[DeviceCapability], issue: str) -> str:
    if not runnable:
        return issue
    return "%s 台设备 · %s" % (len(devices), format_capabilities(required_capabilities))


def resolve_data_source_check(task: Dict[str, Any], scene: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    binding = task.get("binding") if isinstance(task.get("binding"), dict) else {}
    requested = str(task.get("dataSource") or binding.get("dataSource") or "").strip()
    if has_sumo_perception(scene) and (is_sumo_data_source_name(requested) or requested in {"", "场景文件", "场景文件数据"}):
        option = sumo_data_source_option(scene)
        return {
            "sourceId": SUMO_DATA_SOURCE_ID,
            "sourceName": SUMO_DATA_SOURCE_LABEL,
            "sourceType": "sumo",
            "endpoint": option.get("detail") or "",
            "status": "ready",
            "issue": "",
            "detail": option.get("detail") or "TraCI / SUMO",
        }
    sources = (scene.get("dataSources") or []) if scene else []
    visible_sources = [
        source
        for source in sources
        if isinstance(source, dict) and not (isinstance(source.get("config"), dict) and source.get("config", {}).get("hidden"))
    ]
    legacy_device_sources = [
        device
        for device in sensor_scene_runtime_devices(scene)
        if device.get("connected")
        and (str(device.get("dataConfig") or "").strip() or str(device.get("endpoint") or "").strip())
    ]

    matched = None
    if requested:
        matched = next(
            (
                source
                for source in visible_sources
                if requested
                in {
                    str(source.get("id") or "").strip(),
                    str(source.get("name") or "").strip(),
                    str(source.get("endpoint") or "").strip(),
                }
            ),
            None,
        )
    elif len(visible_sources) == 1:
        matched = visible_sources[0]

    issue = ""
    legacy_source = None
    if not scene:
        issue = "感知任务未绑定场景。"
    elif not visible_sources:
        if requested in GENERIC_DATA_SOURCE_LABELS and legacy_device_sources:
            legacy_source = legacy_device_sources[0]
        elif requested:
            legacy_source = next(
                (
                    device
                    for device in legacy_device_sources
                    if requested
                    in {
                        str(device.get("id") or "").strip(),
                        str(device.get("name") or "").strip(),
                        str(device.get("dataConfig") or "").strip(),
                        str(device.get("endpoint") or "").strip(),
                    }
                    or requested in str(device.get("dataConfig") or "")
                ),
                None,
            )
        elif legacy_device_sources:
            legacy_source = legacy_device_sources[0]
        if not legacy_source:
            issue = "当前场景没有可用数据源。"
    elif requested and not matched:
        issue = "任务数据源未在当前场景登记。"
    else:
        source = matched or visible_sources[0]
        endpoint = str(source.get("endpoint") or "").strip()
        status = str(source.get("status") or "").strip().lower()
        config = source.get("config") if isinstance(source.get("config"), dict) else {}
        source_type = str(source.get("sourceType") or "").strip().lower()
        if status in {"error", "failed", "disabled"}:
            issue = "数据源状态不可用。"
        elif source_type == "online" and not endpoint:
            issue = "在线数据源缺少 endpoint。"
        elif source_type == "offline" and not endpoint and not config.get("tables") and not config.get("resultTables"):
            issue = "离线数据源缺少文件或结果表配置。"
        matched = source

    source = matched if isinstance(matched, dict) else None
    if legacy_source and not source:
        return {
            "sourceId": str(legacy_source.get("id") or ""),
            "sourceName": requested or str(legacy_source.get("dataConfig") or legacy_source.get("name") or "设备数据源"),
            "sourceType": "device",
            "endpoint": str(legacy_source.get("endpoint") or ""),
            "status": "ready",
            "issue": "",
            "detail": str(legacy_source.get("name") or legacy_source.get("dataConfig") or legacy_source.get("endpoint") or ""),
        }
    return {
        "sourceId": str((source or {}).get("id") or ""),
        "sourceName": str((source or {}).get("name") or requested or ""),
        "sourceType": str((source or {}).get("sourceType") or ""),
        "endpoint": str((source or {}).get("endpoint") or ""),
        "status": "ready" if not issue else "error",
        "issue": issue,
        "detail": str((source or {}).get("endpoint") or (source or {}).get("sourceType") or ""),
    }


def build_sensor_device_groups(devices: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    groups = []
    for category in SENSE_DEVICE_CATEGORIES:
        capabilities = set(category["capabilities"])
        rows = [
            device
            for device in devices
            if _device_visible_in_sensor_group(device, str(category.get("key") or ""))
            and any(capability in (device.get("capabilities") or []) for capability in capabilities)
        ]
        groups.append({**category, "devices": rows})
    return groups


def _device_visible_in_sensor_group(device: Dict[str, Any], category_key: str) -> bool:
    text = " ".join(
        str(device.get(key) or "")
        for key in ("id", "type", "name", "proto", "role", "dataConfig")
    ).lower()
    if "obu" in text or "车辆 obu" in text:
        return False
    if category_key == "sumo-traci":
        return "sumo" in text or "traci" in text
    return True


def selected_device_summary(device_groups: List[Dict[str, Any]], selected_device_ids: List[str]) -> str:
    selected = {str(item) for item in selected_device_ids if str(item).strip()}
    if not selected:
        return ""
    labels = []
    for group in device_groups:
        for device in group.get("devices") or []:
            if str(device.get("id") or "") in selected or str(device.get("name") or "") in selected:
                label = str(device.get("name") or device.get("id") or "").strip()
                if label:
                    labels.append(label)
    return "、".join(labels)


def _layer_items(frame: Optional[Dict[str, Any]], layer_type: str) -> List[Dict[str, Any]]:
    if not frame:
        return []
    for layer in frame.get("layers") or []:
        if layer.get("type") == layer_type and isinstance(layer.get("items"), list):
            return layer["items"]
    return []


def _result_mode(task: Optional[Dict[str, Any]]) -> str:
    text = str((task or {}).get("typeName") or "")
    if "事件" in text:
        return "event"
    if "状态" in text:
        return "state"
    return "object" if task else "roadnet"


def _result_camera_title(task: Optional[Dict[str, Any]], binding: Optional[Dict[str, Any]]) -> str:
    required = set((binding or {}).get("requiredCapabilities") or [])
    data_summary = str((task or {}).get("dataSummary") or "")
    algo_key = str((task or {}).get("algoKey") or "")
    if is_sumo_perception_algorithm(algo_key) or is_sumo_data_source_name(data_summary):
        return "结果查看"
    if "drone_stream" in required or "无人机" in data_summary:
        return "图像 · 无人机"
    if algo_key == "roadside-video-detect" or "路侧摄像头" in data_summary:
        return "图像 · 路侧"
    return "图像"


def _frame_source_label(source: Optional[str]) -> str:
    if source == "sumo-perception":
        return "SUMO 回放"
    if source == "computer-runtime":
        return "Computer"
    if source == "algorithm-service":
        return "算法服务"
    if source == "none":
        return "无数据"
    return "治理回放"


def build_sensor_result_view(
    task: Optional[Dict[str, Any]],
    runtime: Dict[str, Any],
    frame: Optional[Dict[str, Any]],
    binding: Optional[Dict[str, Any]] = None,
    error: str = "",
) -> Dict[str, Any]:
    objects = _layer_items(frame, "objects")
    events = _layer_items(frame, "events")
    states = _layer_items(frame, "states")
    labels = {
        "vehicle": "机动车",
        "truck": "货车",
        "bus": "公交车",
        "cyclist": "非机动车",
        "pedestrian": "行人",
    }
    counts: Dict[str, int] = {}
    for item in objects:
        label = labels.get(str(item.get("type") or ""), "目标")
        counts[label] = counts.get(label, 0) + 1
    object_stats = []
    if objects and any("speedKph" in item or "headingDeg" in item for item in objects):
        for item in objects[:6]:
            parts = [str(item.get("id") or item.get("label") or "车辆")]
            speed = item.get("speedKph")
            heading = item.get("headingDeg")
            distance = item.get("distanceToJ9StopLineM")
            lane = item.get("laneId")
            if speed not in (None, ""):
                parts.append("%.1fkm/h" % float(speed))
            if heading not in (None, ""):
                parts.append("%.1f°" % float(heading))
            if lane:
                parts.append(str(lane))
            if distance not in (None, ""):
                parts.append("距J9 %.1fm" % float(distance))
            object_stats.append(" · ".join(parts))
    else:
        object_stats = ["%s %s" % (label, count) for label, count in counts.items()]

    state_stats = []
    for item in states[:6]:
        state_stats.append(
            "%s · 排队%s辆 · %.1fm · %s"
            % (
                item.get("laneId") or item.get("label") or "车道",
                item.get("queueVehicleCount") if item.get("queueVehicleCount") is not None else "-",
                float(item.get("queueLengthM") or 0),
                item.get("runState") or "运行",
            )
        )

    status = str((task or {}).get("status") or runtime.get("status") or "ready")
    if error:
        summary = error
    elif not task:
        summary = "选择任务后查看结果"
    elif not frame:
        summary = "等待感知结果帧" if status == "running" else "任务尚未运行"
    else:
        summary = str(((frame.get("summary") or {}).get("message")) or "暂无结果摘要")

    badges = []
    if task:
        badges = [
            str(task.get("algoName") or "未选择算法"),
            _frame_source_label((frame.get("summary") or {}).get("source") if frame else runtime.get("source")),
            str(task.get("parameterSummary") or "参数待配置"),
            str(task.get("dataSummary") or "数据待接入"),
            "帧 %s" % frame.get("frameId") if frame else TASK_STATUS_LABELS.get(status, status),
        ]

    media = frame.get("media") if frame else {}
    media = media if isinstance(media, dict) else {}
    result_mode = _result_mode(task)
    frame_summary = frame.get("summary") if isinstance((frame or {}).get("summary"), dict) else {}
    is_sumo_result = frame_summary.get("source") == "sumo-perception" or is_sumo_perception_algorithm((task or {}).get("algoKey"))
    if is_sumo_result and result_mode == "object":
        objects = [item for item in objects if bool(item.get("targetBus"))]
        object_stats = []
        for item in objects[:6]:
            parts = [str(item.get("id") or item.get("vehicleId") or item.get("label") or "目标公交")]
            if item.get("speedKph") not in (None, ""):
                parts.append("%.1fkm/h" % float(item.get("speedKph")))
            if item.get("laneId"):
                parts.append(str(item.get("laneId")))
            object_stats.append(" · ".join(parts))
    if is_sumo_result and result_mode == "object":
        panel_title = "当前在网公交"
    elif is_sumo_result and result_mode == "state":
        panel_title = "车道状态"
    elif is_sumo_result and result_mode == "event":
        panel_title = "事件列表"
    else:
        panel_title = "BEV"
    return {
        "mode": result_mode,
        "sceneName": str((task or {}).get("sceneName") or "当前场景"),
        "summary": summary,
        "cameraTitle": _result_camera_title(task, binding),
        "panelTitle": panel_title,
        "media": {
            "cameraUrl": media.get("cameraUrl"),
            "cameraType": media.get("cameraType"),
            "bevUrl": media.get("bevUrl"),
            "bevType": media.get("bevType"),
        },
        "objects": objects,
        "events": events,
        "states": states,
        "objectStats": object_stats,
        "stateStats": state_stats,
        "badges": badges,
    }


def resolve_sensor_task_runtime(
    task: Dict[str, Any],
    scene: Optional[Dict[str, Any]],
    active_focus_point_id: Optional[str] = None,
) -> Dict[str, Any]:
    binding = task.get("binding") if isinstance(task.get("binding"), dict) else {}
    devices = sensor_scene_runtime_devices(scene)
    required_capabilities = infer_task_required_capabilities(task)
    data_source_check = resolve_data_source_check(task, scene)
    if data_source_check.get("sourceType") == "sumo":
        required_capabilities = ["vehicle_probe", "data_replay"]
    explicit_device_source = task.get("deviceIds") if isinstance(task.get("deviceIds"), list) else None
    explicit_device_ids = {
        str(item)
        for item in (explicit_device_source or binding.get("deviceIds") or binding.get("device_ids") or [])
        if str(item).strip()
    }
    matched_by_explicit = [
        device
        for device in devices
        if str(device.get("id") or "") in explicit_device_ids or str(device.get("name") or "") in explicit_device_ids
    ]
    matched_by_capability = [
        device
        for device in devices
        if device.get("connected")
        and (
            not required_capabilities
            or any(capability in (device.get("capabilities") or []) for capability in required_capabilities)
        )
    ]
    matched_devices = (
        [device for device in matched_by_explicit if device.get("connected")]
        if matched_by_explicit
        else matched_by_capability
    )

    issue = ""
    if not scene:
        issue = "感知任务未绑定场景。"
    elif not devices:
        issue = "当前场景没有接入设备。"
    elif explicit_device_ids and not matched_by_explicit:
        issue = "已选设备不在当前场景。"
    elif explicit_device_ids and matched_by_explicit and not matched_devices:
        issue = "已选设备未连接。"
    elif not any(device.get("connected") for device in devices):
        issue = "当前场景没有可用设备，请先完成设备检查。"
    elif not matched_devices:
        issue = "当前场景没有满足任务输入能力的设备。"
    elif data_source_check.get("issue"):
        issue = str(data_source_check.get("issue") or "数据源不可用。")

    status = str(task.get("status") or "ready")
    runnable = not issue
    check_summary = issue or ("感知输入可运行" if runnable else "感知输入不可运行")
    return {
        "taskId": task.get("id"),
        "sceneId": scene.get("id") if scene else None,
        "status": status,
        "statusLabel": TASK_STATUS_LABELS.get(status, status),
        "focusPointId": binding.get("focusPointId") or active_focus_point_id,
        "requiredCapabilities": required_capabilities,
        "devices": matched_devices,
        "runnable": runnable,
        "canSave": runnable,
        "issue": issue,
        "checkSummary": check_summary,
        "dataSourceCheck": data_source_check,
        "bindingLabel": sensor_task_binding_label(runnable, matched_devices, required_capabilities, issue),
        "actions": sensor_task_actions(status, runnable, issue),
    }


def normalize_sensor_task_binding(
    task: Dict[str, Any],
    scene: Optional[Dict[str, Any]],
    active_focus_point_id: Optional[str] = None,
) -> Dict[str, Any]:
    binding = task.get("binding") if isinstance(task.get("binding"), dict) else {}
    runtime = resolve_sensor_task_runtime(task, scene, active_focus_point_id)
    next_binding = {
        "sceneId": task.get("sceneId") if task.get("sceneId") is not None else (scene.get("id") if scene else None),
        "focusPointId": binding.get("focusPointId") or active_focus_point_id,
        "deviceIds": [str(device.get("id") or "") for device in runtime.get("devices") or [] if device.get("id")],
        "inputCapabilities": runtime.get("requiredCapabilities") or [],
        "dataSource": binding.get("dataSource") or "",
        "parameterPreset": binding.get("parameterPreset") or "",
    }
    for key, value in binding.items():
        if key not in next_binding:
            next_binding[key] = value
    return next_binding


def build_sensor_scene_runtime(
    scene: Optional[Dict[str, Any]],
    tasks: List[Dict[str, Any]],
    active_focus_point_id: Optional[str] = None,
    selected_device_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    devices = sensor_scene_runtime_devices(scene)
    bindings = [
        resolve_sensor_task_runtime(task, scene, active_focus_point_id)
        for task in tasks
        if scene is None or task.get("sceneId") == scene.get("id")
    ]
    device_groups = build_sensor_device_groups(devices)
    return {
        "sceneId": scene.get("id") if scene else None,
        "devices": devices,
        "deviceGroups": device_groups,
        "selectedDeviceSummary": selected_device_summary(device_groups, selected_device_ids or []),
        "tasks": bindings,
        "readiness": {
            "deviceCount": len(devices),
            "connectedDeviceCount": len([device for device in devices if device.get("connected")]),
            "runnableSenseTaskCount": len([binding for binding in bindings if binding.get("runnable")]),
            "runningSenseTaskCount": len([task for task in tasks if task.get("status") == "running" and (scene is None or task.get("sceneId") == scene.get("id"))]),
        },
        "footerStats": [
            {
                "key": "runningTasks",
                "label": "运行任务",
                "value": str(len([task for task in tasks if task.get("status") == "running" and (scene is None or task.get("sceneId") == scene.get("id"))])),
            },
            {
                "key": "devices",
                "label": "设备",
                "value": "%s/%s" % (len([device for device in devices if device.get("connected")]), len(devices)),
            },
            {
                "key": "runnableTasks",
                "label": "可运行",
                "value": str(len([binding for binding in bindings if binding.get("runnable")])),
            },
        ],
    }


def _task_scene_label(task: Dict[str, Any], scene: Optional[Dict[str, Any]]) -> str:
    return str(task.get("sceneName") or ((scene or {}).get("name")) or "未绑定场景")


def build_sensor_page_view(
    scene: Optional[Dict[str, Any]],
    tasks: List[Dict[str, Any]],
    active_task_id: Optional[int] = None,
    collapsed_left: bool = False,
    active_focus_point_id: Optional[str] = None,
    query: str = "",
) -> Dict[str, Any]:
    scene_tasks = [task for task in tasks if scene is None or task.get("sceneId") == scene.get("id")]
    runtime = build_sensor_scene_runtime(scene, tasks, active_focus_point_id)
    bindings = {binding.get("taskId"): binding for binding in runtime.get("tasks", [])}
    active_task = next((task for task in scene_tasks if task.get("id") == active_task_id), None)
    if not active_task and active_task_id is not None:
        active_task = next((task for task in tasks if task.get("id") == active_task_id), None)

    stage_title = str((scene or {}).get("name") or "场景路网感知")
    stage_subtitle = "加载场景路网后，可直接在中央舞台查看热点位置和任务挂接范围。"
    if collapsed_left:
        stage_title = str((active_task or {}).get("typeName") or (scene or {}).get("name") or "可视化窗口")
        stage_subtitle = (
            "%s · %s · %s"
            % (
                str((active_task or {}).get("algoName") or "未选择算法"),
                str((active_task or {}).get("parameterSummary") or "参数待配置"),
                str((active_task or {}).get("dataSummary") or "数据待接入"),
            )
            if active_task
            else "选择任务后查看结果"
        )

    task_views = []
    for task in scene_tasks:
        task_scene = scene if scene and task.get("sceneId") == scene.get("id") else None
        binding = bindings.get(task.get("id"))
        if not binding:
            binding = resolve_sensor_task_runtime(task, task_scene, active_focus_point_id)
        status = str(task.get("status") or binding.get("status") or "ready")
        task_views.append(
            {
                "id": task.get("id"),
                "typeName": str(task.get("typeName") or "感知任务"),
                "algoName": str(task.get("algoName") or "未选择算法"),
                "algoKey": str(task.get("algoKey") or ""),
                "status": status,
                "sceneId": task.get("sceneId"),
                "sceneLabel": _task_scene_label(task, task_scene),
                "paramLabel": str(task.get("parameterSummary") or "参数待配置"),
                "dataLabel": str(task.get("dataSummary") or "数据待接入"),
                "bindingLabel": str(binding.get("bindingLabel") or "后端上下文同步中"),
                "runnable": bool(binding.get("runnable")),
                "statusLabel": str(binding.get("statusLabel") or TASK_STATUS_LABELS.get(status, status)),
                "actions": binding.get("actions") or sensor_task_actions(status, bool(binding.get("runnable")), str(binding.get("issue") or "")),
            }
        )

    normalized_query = str(query or "").strip().lower()
    if normalized_query:
        task_views = [
            item
            for item in task_views
            if any(
                normalized_query in str(item.get(key) or "").lower()
                for key in [
                    "typeName",
                    "algoName",
                    "algoKey",
                    "status",
                    "statusLabel",
                    "sceneLabel",
                    "paramLabel",
                    "dataLabel",
                    "bindingLabel",
                ]
            )
        ]

    if collapsed_left and active_task:
        active_binding = bindings.get(active_task.get("id")) or resolve_sensor_task_runtime(active_task, scene, active_focus_point_id)
        footer_items = [
            _task_scene_label(active_task, scene),
            str(active_task.get("parameterSummary") or "参数待配置"),
            "匹配设备 %s" % len(active_binding.get("devices") or [])
            if active_binding.get("runnable")
            else str(active_binding.get("issue") or "设备待匹配"),
        ]
    else:
        footer_items = ["%s %s" % (item.get("label"), item.get("value")) for item in runtime.get("footerStats") or []]

    return {
        "sceneId": scene.get("id") if scene else None,
        "activeTaskId": active_task.get("id") if active_task else None,
        "stageTitle": stage_title,
        "stageSubtitle": stage_subtitle,
        "footerItems": footer_items,
        "tasks": task_views,
        "query": normalized_query,
        "totalTaskCount": len(scene_tasks),
        "filteredTaskCount": len(task_views),
        "emptyText": "未找到匹配的感知任务" if normalized_query else "暂无感知任务",
        "readiness": runtime.get("readiness") or {},
    }
