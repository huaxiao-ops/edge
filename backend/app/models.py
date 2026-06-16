from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional


TaskStatus = Literal["ready", "running", "done"]
RoadnetFormat = Literal["geojson", "sumo", "opennet"]
RoadnetSourceType = Literal["builtin", "imported"]
AlgorithmDomain = Literal["sense", "control", "computer"]
SceneType = Literal["intersection", "corridor", "station", "highway", "bus_priority", "custom"]


@dataclass
class Device:
    id: str
    type: str
    name: str
    vendor: str
    proto: str
    endpoint: str = ""
    dataConfig: str = ""
    status: str = "待连接"
    capabilities: List[str] = field(default_factory=list)
    role: str = ""
    pointIds: List[str] = field(default_factory=list)


@dataclass
class DataSource:
    id: str
    sceneId: int
    name: str
    sourceType: Literal["offline", "online"]
    endpoint: str = ""
    status: str = "ready"
    config: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SpatialBinding:
    id: str
    sceneId: int
    targetType: str
    targetId: str
    roadnetElementType: str
    roadnetElementId: str = ""
    label: str = ""
    position: Dict[str, Any] = field(default_factory=dict)
    coverageArea: Dict[str, Any] = field(default_factory=dict)
    transform: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AdapterReadiness:
    roadnetReady: bool
    deviceReady: bool
    dataReady: bool
    bindingReady: bool
    sensorReady: bool
    controllerReady: bool
    issues: List[Dict[str, str]] = field(default_factory=list)


@dataclass
class Scene:
    id: int
    name: str
    roadnetId: str
    roadnetFormat: RoadnetFormat
    roadnetFmt: str
    roadnetSourceType: RoadnetSourceType
    roadnetFileName: Optional[str]
    dataMode: str
    sceneType: SceneType = "intersection"
    description: str = ""
    status: str = "ready"
    tags: List[str] = field(default_factory=list)
    devices: List[Device] = field(default_factory=list)
    dataSources: List[DataSource] = field(default_factory=list)
    spatialBindings: List[SpatialBinding] = field(default_factory=list)
    semanticObjects: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TaskBinding:
    sceneId: Optional[int]
    focusPointId: Optional[str] = None
    deviceIds: List[str] = field(default_factory=list)
    inputCapabilities: List[str] = field(default_factory=list)
    dataSource: str = ""
    parameterPreset: str = ""


@dataclass
class SensorTask:
    id: int
    typeName: str
    algoName: str
    algoKey: str
    status: TaskStatus = "ready"
    sceneId: Optional[int] = None
    sceneName: str = ""
    parameterSummary: str = ""
    dataSummary: str = ""
    binding: Optional[TaskBinding] = None


@dataclass
class AlgorithmSpec:
    key: str
    name: str
    domain: AlgorithmDomain
    input: str
    output: str
    metric: str
    status: str = "registered"
    implementation: str = "not_connected"


@dataclass
class ModuleInstance:
    id: str
    module: Literal["adapter", "sensor", "controller", "computer"]
    typeKey: str
    name: str
    version: str
    status: str
    bindings: Dict[str, Any] = field(default_factory=dict)
    config: Dict[str, Any] = field(default_factory=dict)
