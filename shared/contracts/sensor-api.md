# Sensor API v1

`Sensor` 负责感知任务的创建、设备绑定、运行态管理和结果展示。当前平台已支持对象感知、状态感知、事件感知三类任务的通用结构；结果展示统一采用“左侧图像 / 右侧 BEV”。

## Task Categories

| 类型 | `typeName` | 常见输入能力 | 输出 |
| --- | --- | --- | --- |
| 对象感知 | `对象感知` | `camera_stream`、`radar_fusion`、`drone_stream` | 车辆、行人、非机动车、轨迹 |
| 状态感知 | `状态感知` | `camera_stream`、`rsu_v2x`、`edge_compute` | 排队长度、速度、占有率、交通状态 |
| 事件感知 | `事件感知` | `camera_stream`、`radar_fusion`、`edge_compute` | 逆行、拥堵、冲突、异常停车等事件 |

## Endpoint Summary

| 方法 | 路径 | 状态 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/sensor/tasks` | implemented | 获取感知任务列表 |
| GET | `/api/sensor/tasks/draft` | implemented | 获取新增感知任务后端草稿默认值 |
| POST | `/api/sensor/tasks/draft/view` | implemented | 根据当前草稿生成新增任务弹窗展示模型、选项、运行校验和保存门禁 |
| POST | `/api/sensor/tasks` | implemented | 新增感知任务 |
| PATCH | `/api/sensor/tasks/:id` | implemented | 修改感知任务 |
| DELETE | `/api/sensor/tasks/:id` | implemented | 删除感知任务并清理运行态 |
| POST | `/api/sensor/tasks/:id/start` | implemented | 启动任务 |
| POST | `/api/sensor/tasks/:id/stop` | implemented | 停止任务 |
| GET | `/api/sensor/tasks/:id/results` | implemented | 获取结果帧 |
| GET | `/api/sensor/scenes/:sceneId/runtime` | implemented | 获取场景感知运行上下文 |
| GET | `/api/sensor/page/view` | implemented | 获取感知页面展示模型 |
| GET | `/api/sensor/parameter-schemas` | implemented | 获取算法/任务类型参数 schema |
| POST | `/api/sensor/tasks/:id/bindings/check` | implemented | 校验已有任务或新增草稿的设备/数据源绑定 |
| GET | `/api/perception/algorithms` | compatibility | 感知算法列表兼容路径 |
| POST | `/api/perception/tasks/:id/start` | compatibility | 启动任务兼容路径 |
| POST | `/api/perception/tasks/:id/stop` | compatibility | 停止任务兼容路径 |
| GET | `/api/perception/tasks/:id/snapshot` | compatibility | 获取运行快照 |
| GET | `/api/perception/tasks/:id/results` | compatibility | 获取结果帧兼容路径 |

## SensorTask Schema

```ts
interface SensorTask {
  id: number
  typeName: '对象感知' | '状态感知' | '事件感知' | string
  algoName: string
  algoKey: string
  status: 'ready' | 'running' | 'done'
  sceneId?: number | null
  sceneName?: string
  parameterSummary?: string
  dataSummary?: string
  binding?: {
    sceneId: number | null
    focusPointId?: string | null
    deviceIds?: string[]
    inputCapabilities?: DeviceCapability[]
    dataSource?: string
    parameterPreset?: string
  }
}
```

## List Sensor Tasks

`GET /api/sensor/tasks`

Response:

```json
{
  "ok": true,
  "tasks": [
    {
      "id": 4,
      "typeName": "对象感知",
      "algoName": "雷视融合检测",
      "algoKey": "radar-fusion-detect",
      "status": "ready",
      "sceneId": 3,
      "sceneName": "嘉定示范区雷视融合场景",
      "parameterSummary": "标准阈值 · 采样 1s",
      "dataSummary": "雷达融合流 · 雷视融合感知节点",
      "binding": {
        "sceneId": 3,
        "deviceIds": ["192.168.11.28", "192.168.11.29"],
        "inputCapabilities": ["camera_stream", "radar_fusion"],
        "dataSource": "雷达融合流",
        "parameterPreset": "标准阈值"
      }
    }
  ]
}
```

## Create Sensor Draft

`GET /api/sensor/tasks/draft?sceneId=`

后端按平台配置、当前场景已登记数据源、任务类型候选、算法候选和参数 schema 生成新增感知任务草稿。前端应优先展示 `taskTypeOptions`、`algorithmOptions` 与 `dataSourceOptions`，不再自行把全局配置、全局算法表、`scene.dataSources` 或本地默认配置当作候选权威。

Response excerpt:

```json
{
  "ok": true,
  "draft": {
    "typeName": "对象感知",
    "taskTypeOptions": [
      {
        "value": "object",
        "label": "对象感知"
      }
    ],
    "algoKey": "gaosubei-traffic-detect",
    "algorithmOptions": [
      {
        "key": "gaosubei-traffic-detect",
        "name": "高速北交通感知",
        "domain": "sense"
      }
    ],
    "sceneId": 1,
    "paramPreset": "标准阈值",
    "parameterValues": {
      "confidence": 0.5,
      "sampleInterval": 1,
      "resultWindow": 30
    },
    "dataSource": "路侧摄像头流",
    "dataSourceOptions": [
      {
        "value": "camera-source",
        "label": "路侧摄像头流",
        "detail": "rtsp://..."
      }
    ]
  }
}
```

## Create Sensor Task

`POST /api/sensor/tasks`

Request:

```json
{
  "task": {
    "typeName": "对象感知",
    "algoName": "雷视融合检测",
    "algoKey": "radar-fusion-detect",
    "sceneId": 3,
    "sceneName": "嘉定示范区雷视融合场景",
    "parameterSummary": "标准阈值 · 采样 1s",
    "dataSummary": "雷达融合流 · 雷视融合9-1",
    "binding": {
      "sceneId": 3,
      "focusPointId": null,
      "deviceIds": ["192.168.11.28"],
      "inputCapabilities": ["camera_stream", "radar_fusion"],
      "dataSource": "雷达融合流",
      "parameterPreset": "标准阈值"
    }
  }
}
```

Response:

```json
{
  "ok": true,
  "task": {
    "id": 6,
    "typeName": "对象感知",
    "algoName": "雷视融合检测",
    "algoKey": "radar-fusion-detect",
    "status": "ready",
    "sceneId": 3
  }
}
```

Validation expectation:

- `sceneId` 应指向已有场景。
- `deviceIds` 应来自该场景设备。
- `inputCapabilities` 应与算法输入匹配。
- 后端会在写入时规范化 `binding`，并在启动任务时重新计算运行态绑定。前端可以提前展示校验结果，但不能把前端校验当作最终放行依据。
- 新建任务时前端应提交 `sceneId`、`dataSource`、`deviceIds`、`focusPointId`、`paramPreset` 和 `parameterValues` 等用户意图字段；`binding` 由后端归一化生成，旧版 `binding` 字段仅作为兼容输入。

## Update Sensor Task

`PATCH /api/sensor/tasks/:id`

Request:

```json
{
  "task": {
    "parameterSummary": "高灵敏阈值 · 采样 500ms",
    "binding": {
      "sceneId": 3,
      "deviceIds": ["192.168.11.28", "192.168.11.29"],
      "inputCapabilities": ["camera_stream", "radar_fusion"],
      "dataSource": "雷达融合流",
      "parameterPreset": "高灵敏阈值"
    }
  }
}
```

## Delete Sensor Task

`DELETE /api/sensor/tasks/:id`

Response:

```json
{
  "ok": true
}
```

删除时会同步删除 `task_runtime` 中的运行态。

## Start Sensor Task

`POST /api/sensor/tasks/:id/start`

兼容路径：`POST /api/perception/tasks/:id/start`

Request body 可包含前端运行上下文：

```json
{
  "task": {},
  "scene": {},
  "devices": [],
  "focusPointId": null,
  "inputCapabilities": ["camera_stream", "radar_fusion"],
  "binding": {}
}
```

启动时 Sensor 后端会读取当前任务、场景、设备、数据源和算法输入能力，重新执行 `resolve_sensor_task_runtime()`。若 `runnable=false`，接口返回错误并把 `task_runtime.error` 写成后端判定原因；前端只提交启动意图，不在页面侧维护最终运行 gate。

Response:

```json
{
  "ok": true,
  "task": {
    "taskId": 4,
    "status": "running",
    "startedAt": 1781438400000,
    "updatedAt": 1781438400000,
    "stoppedAt": null,
    "cursor": 0,
    "latestFrame": {},
    "source": "algorithm-service",
    "error": ""
  }
}
```

没有可用结果时：

```json
{
  "ok": true,
  "task": {
    "taskId": 9,
    "status": "running",
    "cursor": -1,
    "latestFrame": null,
    "source": "none",
    "error": "当前任务暂无感知结果。"
  }
}
```

## Stop Sensor Task

`POST /api/sensor/tasks/:id/stop`

Response:

```json
{
  "ok": true,
  "task": {
    "taskId": 4,
    "status": "ready",
    "stoppedAt": 1781438410000,
    "cursor": 3,
    "latestFrame": {}
  }
}
```

## Runtime Snapshot

兼容路径：`GET /api/perception/tasks/:id/snapshot`

Response:

```json
{
  "ok": true,
  "task": {
    "taskId": 4,
    "status": "running",
    "startedAt": 1781438400000,
    "updatedAt": 1781438405000,
    "stoppedAt": null,
    "cursor": 2,
    "latestFrame": {},
    "source": "algorithm-service",
    "error": ""
  }
}
```

## Fetch Results

`GET /api/sensor/tasks/:id/results?limit=`

兼容路径：`GET /api/perception/tasks/:id/results?limit=`

默认由后端 `task_runtime.cursor` 推进结果帧。`since` 仍可作为兼容/调试参数传入，但前端页面不应维护自己的感知结果游标。

Query:

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `since` | number | runtime cursor | 兼容参数；不传时以后端 runtime cursor 为准 |
| `limit` | number | `1` | 每次最多 `20` 帧 |

Response:

```json
{
  "ok": true,
  "task": {
    "taskId": 4,
    "status": "running",
    "cursor": 3,
    "source": "algorithm-service",
    "error": ""
  },
  "frames": [
    {
      "taskId": 4,
      "index": 3,
      "frameId": "frame-0004",
      "timestamp": 1781438403000,
      "status": "running",
      "sceneId": 3,
      "media": {
        "cameraUrl": "/perception/platform-flow-camera-001.jpg",
        "bevUrl": "/perception/platform-flow-bev-001.jpg",
        "cameraType": "image",
        "bevType": "image"
      },
      "layers": [
        {
          "type": "objects",
          "items": [
            {
              "id": "veh-001",
              "type": "vehicle",
              "label": "车辆",
              "confidence": 0.92,
              "center": { "x": 522, "y": 318 }
            }
          ]
        }
      ],
      "summary": {
        "source": "雷视融合检测",
        "frame": "0004",
        "objectCount": 18,
        "eventCount": 1,
        "riskLevel": "normal",
        "message": "检测到 18 个交通参与者"
      }
    }
  ],
  "nextSince": 3,
  "empty": false
}
```

无结果：

```json
{
  "ok": true,
  "task": {
    "taskId": 9,
    "status": "running",
    "cursor": -1,
    "source": "none",
    "error": "当前任务暂无感知结果。"
  },
  "frames": [],
  "nextSince": -1,
  "empty": true
}
```

## PerceptionResultFrame Layers

### objects

```json
{
  "type": "objects",
  "items": [
    {
      "id": "veh-001",
      "type": "vehicle",
      "label": "车辆",
      "confidence": 0.92,
      "center": { "x": 522, "y": 318 },
      "worldBounds": {
        "min_x": 120.1,
        "max_x": 124.8,
        "min_y": 32.4,
        "max_y": 35.6
      }
    }
  ]
}
```

### tracks

```json
{
  "type": "tracks",
  "items": [
    {
      "id": "veh-001",
      "type": "vehicle",
      "points": [
        { "x": 500, "y": 310 },
        { "x": 522, "y": 318 }
      ]
    }
  ]
}
```

### events

```json
{
  "type": "events",
  "items": [
    {
      "id": "event-001",
      "type": "queue",
      "level": "normal",
      "label": "排队增长",
      "frameId": "frame-0004",
      "count": 1,
      "active": 1
    }
  ]
}
```

### zones

```json
{
  "type": "zones",
  "items": [
    {
      "id": "zone-001",
      "type": "roi",
      "bounds": {
        "x": 450,
        "y": 260,
        "width": 180,
        "height": 120
      }
    }
  ]
}
```

## Result Display Contract

当前 UI 标准：

- 左卡显示 `media.cameraUrl`，标题为图像来源或设备来源。
- 右卡显示 `media.bevUrl`，标题为 BEV。
- `cameraType` / `bevType` 为 `video` 时使用 `<video>`；否则按图片显示。
- 下方展示 `summary.objectCount`、`summary.eventCount`、`summary.frame`、`summary.source`、`summary.message`。
- 中央路网只展示场景定位、任务范围和轻量叠加；不在抽象路网上强行密集画全部车辆。

## State Transition

| 当前状态 | 动作 | 下一状态 | 说明 |
| --- | --- | --- | --- |
| `ready` | start | `running` | 写入 runtime，取第一帧 |
| `running` | results | `running` | 推进 cursor，更新 latestFrame |
| `running` | stop | `ready` | 停止轮询，保存 stoppedAt |
| 任意 | delete | deleted | 删除任务和 runtime |

## Sensor Validation Rules

平台 store 会在新增任务草稿和运行前检查：

- 任务已绑定场景。
- 当前场景有设备。
- 至少一个绑定设备或匹配能力设备处于 `已连接`、`已加载`、`回放中` 或 `在线`。
- 设备能力覆盖任务 `inputCapabilities`。
- 数据源是否在 Adapter 场景中登记，或可由旧设备 `dataConfig` 承接。
- 参数 schema 是否可解析。

当前后端已实现：

- `GET /api/sensor/tasks/draft`: 后端按平台配置、当前场景、数据源候选和参数 schema 返回新增感知任务草稿默认值。
- `GET /api/sensor/parameter-schemas`: 按 `algoKey` / `taskType` 返回参数字段、模板和默认值。
- `GET /api/sensor/scenes/:sceneId/runtime`: 返回场景设备分组、运行任务和 readiness。
- `GET /api/sensor/page/view`: 返回 Sense 页面展示模型，包括 `stageTitle`、`stageSubtitle`、`footerItems`、任务卡片列表、状态标签、动作按钮、`query`、`totalTaskCount`、`filteredTaskCount` 和 `emptyText`。前端页面应优先渲染该 view，避免自行拼接任务状态、页脚统计、绑定文案和远端任务过滤结果。
- `POST /api/sensor/tasks/:id/bindings/check`: 后端校验场景、设备、算法、数据源绑定，`taskId=0` 时支持新增草稿校验；草稿可提交扁平的 `sceneId`、`dataSource`、`deviceIds`、`paramPreset` 和 `parameterValues`，不要求前端构造 `binding`。

新增感知任务弹窗不应直接调用 Sensor API；应由平台 store 读取 `parameter-schemas`、`scene runtime` 和 `bindings/check`，再把草稿 runtime、binding 和参数 schema 下发给组件展示。

## Planned Sensor Extensions

- `GET /api/sensor/tasks/:id/events`: 单独获取事件流。
- `GET /api/sensor/tasks/:id/metrics`: 单独获取运行指标。
- `POST /api/sensor/tasks/:id/export`: 导出任务结果。
- SSE/WebSocket 结果流：当前 v1 使用 1s HTTP 轮询。
