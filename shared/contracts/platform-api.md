# ClawTLC Platform API Contract v1

本契约面向新平台目录 `clawtlc-platform`，覆盖当前旁路服务 `backend:5010` 与 `frontend:5011`。目标是把平台能力拆成稳定模块：`Adapter`、`Sensor`、`Controller`、`Computer`，让后续功能按对象和接口接入，而不是继续堆页面级特殊逻辑。

## Scope

- `implemented`: 当前 Flask + SQLite v1 已可调用。
- `compatibility`: 为迁移后的前端保留的兼容接口，后续可逐步收口到模块接口。
- `planned`: 接口语义已定，当前后端尚未完整实现，调用方不能假设已经可用。

## Base URLs

- 本地后端：`http://127.0.0.1:5010`
- 183 旁路后端：`http://172.25.72.183:5010`
- 183 旁路前端：`http://172.25.72.183:5011`

前端通过 `VITE_MONITOR_API_BASE` 指向后端；未配置时按当前页面主机推导 `:5010`。

## Module Map

| 模块 | 平台含义 | 第一阶段范围 | 文档 |
| --- | --- | --- | --- |
| `Adapter` | 场景、路网、数据源、设备接入 | 场景增删改查、路网导入、设备增删改查、连接检查 | `adapter-api.md` |
| `Sensor` | 感知任务与感知结果 | 任务增删改查、运行/停止、结果帧、双视图结果 | `sensor-api.md` |
| `Controller` | 控制任务与控制指令 | 控制任务、Command Outbox、ACK、审计 | `controller-api.md` |
| `Computer` | 算法注册、Runner Job、ResultStore 写入 | 算法、runner、worker、job 状态机 | `computer-api.md` |
| `Object Hub` | typed platform entities | Scene/DataSource/Device/Task/Job/Result/Command 统一注册视图 | 本文 |
| `ResultStore` | 结果索引与 artifact URL | 感知结果、控制结果、后续仿真结果统一索引 | 本文 |

## Response Envelope

普通模块接口使用统一 envelope：

```json
{
  "ok": true,
  "scene": {},
  "task": {},
  "frames": []
}
```

错误返回：

```json
{
  "ok": false,
  "error": "场景不存在。"
}
```

兼容工作区接口返回：

```json
{
  "ok": true,
  "workspace": {
    "version": 1,
    "savedAt": "2026-06-14T20:40:00+0800",
    "scenes": [],
    "senseTasks": [],
    "controlTasks": [],
    "roadnetAssets": {},
    "roadnetUploads": {}
  }
}
```

## Common Conventions

- `id`: 数据库主键为数字时使用 integer；设备和路网资产可使用 string。
- `timestamp`: 前端结果帧使用毫秒时间戳；数据库审计字段使用 ISO 字符串。
- `Content-Type`: JSON 接口使用 `application/json`；路网导入使用 `multipart/form-data`。
- 资源 URL：以 `/perception/`、`/media/`、`/roadnets/` 开头的路径由后端静态服务解析。
- 删除语义：删除场景会级联删除其设备、感知任务、控制任务；若该路网未被其他场景引用，会清理路网资产记录。
- 算法语义：`Sensor` / `Controller` 只提交任务意图；`Computer` 创建/推进 Runner Job；Runner 调算法或设备适配器；结果写入 `ResultStore` 或 `Command Outbox`；前端读取后端 view model。

## Object Hub

`GET /api/object-hub?sceneId=`

返回平台统一对象注册视图。所有核心实体均使用稳定 shape：

```ts
interface HubEntity {
  id: string
  type: string
  version: string
  name: string
  config: Record<string, unknown>
  bindings: Record<string, unknown>
  status: string
  createdAt?: string | number | null
  updatedAt?: string | number | null
}
```

`entities` 当前包含：`Scene`、`DataSource`、`Device`、`AdapterInstance`、`SensorInstance`、`ControllerInstance`、`ComputeResource`、`Algorithm`、`RunnerJob`、`ResultRecord`、`Command`、`AckRecord`。

## ResultStore

`GET /api/result-store/records?sceneId=&taskId=&jobId=&kind=&limit=`

`GET /api/result-store/records/:resultId`

`ResultRecord` 是感知、控制、仿真等 runner 输出的统一索引：

```ts
interface ResultRecord {
  resultId: string
  kind: 'perception' | 'control' | string
  sceneId?: number | null
  taskId?: number | null
  jobId?: string
  status: string
  summary: string
  artifactUrl: string
  artifactPath: string
  metadata: Record<string, unknown>
  createdAt: number
  updatedAt: number
  expiresAt?: number | null
}
```

## Enumerations

### RoadnetFormat

| 值 | 含义 |
| --- | --- |
| `geojson` | GeoJSON 路网，推荐用于车道线、车道面、触发区 |
| `sumo` | SUMO `.net.xml` 路网 |
| `opennet` | OpenNet JSON 路网 |

### RoadnetSourceType

| 值 | 含义 |
| --- | --- |
| `builtin` | 平台内置路网 |
| `imported` | 用户导入路网 |

### DataMode

| 值 | 含义 |
| --- | --- |
| `在线感知` | 在线设备或服务输入 |
| `离线数据` | 文件、数据包、离线资源输入 |
| `场景文件接入` | 场景文件、路网包或离线资源输入 |
| `车路协同回放` | 车路协同历史数据输入 |

### DataSource.sourceType

| 值 | 含义 |
| --- | --- |
| `online` | 在线接口、流或设备 |
| `offline` | 离线文件或数据目录 |

### DeviceCapability

| 值 | 含义 |
| --- | --- |
| `camera_stream` | 路侧摄像头或视频流 |
| `radar_fusion` | 雷达或雷视融合流 |
| `drone_stream` | 无人机视频或飞控数据 |
| `rsu_v2x` | RSU / V2X 消息 |
| `signal_control` | 信号机查询或控制 |
| `edge_compute` | MEC / 边缘计算节点 |
| `vehicle_probe` | 车载终端或探针数据 |
| `data_replay` | 离线数据、历史数据或数据回放 |

### TaskStatus

| 值 | 含义 |
| --- | --- |
| `ready` | 已创建或已停止，可再次运行 |
| `running` | 正在运行或轮询结果 |
| `done` | 已完成一次运行，结果可浏览 |

后续可扩展 `failed`、`paused`，但 v1 后端当前只落库前三种。

### AlgorithmDomain

| 值 | 含义 |
| --- | --- |
| `sense` | 感知算法 |
| `control` | 控制算法 |
| `computer` | 通用计算模块 |

### AlgorithmImplementation

| 值 | 含义 |
| --- | --- |
| `not_connected` | 算法已登记，推理服务未接入 |
| `result_provider` | 平台已有结果数据可按感知结果帧输出 |
| `http_service` | planned，通过 HTTP 调用外部算法服务 |
| `worker` | planned，通过后台任务执行 |

## Core Objects

### Scene

```ts
interface Scene {
  id: number
  name: string
  roadnetId: string
  roadnetFormat: 'geojson' | 'sumo' | 'opennet'
  roadnetFmt: string
  roadnetSourceType: 'builtin' | 'imported'
  roadnetFileName: string | null
  dataMode: string
  devices: Device[]
  dataSources?: DataSource[]
}
```

字段含义：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `id` | 创建时可省略 | 场景 ID，省略时后端分配 |
| `name` | 是 | 场景名称 |
| `roadnetId` | 是 | 关联路网资产 ID |
| `roadnetFormat` | 是 | 路网格式 |
| `roadnetFmt` | 否 | 面向界面的格式说明 |
| `roadnetSourceType` | 否 | `builtin` 或 `imported` |
| `roadnetFileName` | 否 | 导入文件原始名称 |
| `dataMode` | 否 | 数据模式 |
| `devices` | 否 | 场景绑定设备 |
| `dataSources` | 否 | 场景数据源 |

### Device

```ts
interface Device {
  id: string
  type: string
  name: string
  vendor: string
  proto: string
  endpoint?: string
  dataConfig?: string
  status?: string
  capabilities?: DeviceCapability[]
  role?: string
  pointIds?: string[]
}
```

`endpoint` 可是 IP、`host:port`、RTSP URL、HTTP URL 或设备标识。`capabilities` 决定该设备能否被感知/控制任务选中。

### DataSource

```ts
interface DataSource {
  id: string
  sceneId: number
  name: string
  sourceType: 'online' | 'offline'
  endpoint?: string
  status: string
  config?: Record<string, unknown>
}
```

### RoadnetAsset

```ts
interface RoadnetAsset {
  key: string
  name: string
  viewport: { width: number; height: number; padding: number }
  sourceBounds?: {
    min_lng: number
    max_lng: number
    min_lat: number
    max_lat: number
  }
  stats?: {
    lane_line_count: number
    lane_area_count: number
    trigger_area_count: number
    focus_count: number
  }
  laneLines: RoadnetLineFeature[]
  laneAreas: RoadnetAreaFeature[]
  triggerAreas: RoadnetTriggerArea[]
  focusPoints: RoadnetFocusPoint[]
  primaryPath: [number, number][]
}
```

### TaskBinding

```ts
interface TaskBinding {
  sceneId: number | null
  focusPointId?: string | null
  deviceIds?: string[]
  inputCapabilities?: DeviceCapability[]
  dataSource?: string
  parameterPreset?: string
}
```

### SensorTask / ControlTask

```ts
interface PlatformTask {
  id: number
  typeName: string
  algoName: string
  algoKey: string
  status: 'ready' | 'running' | 'done'
  sceneId?: number | null
  sceneName?: string
  parameterSummary?: string
  dataSummary?: string
  binding?: TaskBinding
}
```

### AlgorithmSpec

```ts
interface AlgorithmSpec {
  key: string
  name: string
  domain: 'sense' | 'control' | 'computer'
  input: string
  output: string
  metric: string
  status: string
  implementation: string
}
```

### PerceptionResultFrame

```ts
interface PerceptionResultFrame {
  taskId: number
  index: number
  frameId: string
  timestamp: number
  status: 'ready' | 'running' | 'done'
  sceneId?: number | null
  media: {
    cameraUrl?: string
    bevUrl?: string
    cameraType?: 'image' | 'video'
    bevType?: 'image' | 'video'
    rawImagePath?: string
    schematicPath?: string
    schematicUrl?: string
  }
  layers: PerceptionLayer[]
  summary: {
    source: string
    frame: string
    objectCount: number
    eventCount: number
    riskLevel?: string
    message: string
  }
}
```

`media.cameraUrl + media.bevUrl` 是当前感知结果的标准双视图展示字段：左侧图像、右侧 BEV。

## Implemented Endpoint Index

| 模块 | 方法 | 路径 | 状态 |
| --- | --- | --- | --- |
| Health | GET | `/api/health` | implemented |
| Adapter | GET | `/api/scenes` | implemented |
| Adapter | POST | `/api/scenes` | implemented |
| Adapter | GET | `/api/scenes/:id` | implemented |
| Adapter | PATCH | `/api/scenes/:id` | implemented |
| Adapter | DELETE | `/api/scenes/:id` | implemented |
| Adapter | POST | `/api/scenes/:id/devices` | implemented |
| Adapter | PATCH | `/api/scenes/:id/devices/:deviceId` | implemented |
| Adapter | POST | `/api/adapter/devices/check` | implemented |
| Adapter | POST | `/api/adapter/scenes/:id/devices/:deviceId/check` | implemented |
| Adapter | DELETE | `/api/scenes/:id/devices/:deviceId` | implemented |
| Adapter | POST | `/api/devices/check` | implemented |
| Sensor | GET | `/api/sensor/tasks` | implemented |
| Sensor | POST | `/api/sensor/tasks` | implemented |
| Sensor | PATCH | `/api/sensor/tasks/:id` | implemented |
| Sensor | DELETE | `/api/sensor/tasks/:id` | implemented |
| Sensor | POST | `/api/sensor/tasks/:id/start` | implemented |
| Sensor | POST | `/api/sensor/tasks/:id/stop` | implemented |
| Sensor | GET | `/api/sensor/tasks/:id/results` | implemented |
| Computer | GET | `/api/algorithms` | implemented |
| Computer | POST | `/api/algorithms/:key/infer` | implemented |
| Workspace | GET | `/api/monitor/workspace` | compatibility |
| Workspace | POST | `/api/monitor/workspace/bootstrap` | compatibility |
| Workspace | POST/PATCH/DELETE | `/api/monitor/workspace/scenes` | compatibility |
| Workspace | POST/PATCH/DELETE | `/api/monitor/workspace/tasks` | compatibility |
| Sensor | GET/POST | `/api/perception/*` | compatibility |

## Document Set

- `adapter-api.md`: 场景、路网、设备、数据源接入。
- `sensor-api.md`: 感知任务、运行态、结果帧。
- `controller-api.md`: 控制任务、控制指令、ACK 与 planned 专用接口。
- `computer-api.md`: 算法库、推理入口、后续算法接入规范。
- `integration-guide.md`: 新功能接入顺序和前后端调用建议。
- `redbox-feature-checklist.md`: 截图红框功能与接口状态对照表。
