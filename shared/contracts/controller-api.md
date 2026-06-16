# Controller API v1

`Controller` 负责把感知结果、场景状态和控制算法输出组织成可追踪的控制任务与控制指令。当前后端已具备 `control_tasks` 存储和工作区兼容保存能力；专用控制接口在 v1 中先定义契约，后续按本文档实现。

## Current Implementation Boundary

| 能力 | 当前状态 | 调用方式 |
| --- | --- | --- |
| 控制任务保存 | implemented | `/api/monitor/workspace/tasks`，`kind=control` |
| 控制任务修改 | implemented | `/api/monitor/workspace/tasks/control/:id` |
| 控制任务删除 | implemented | `/api/monitor/workspace/tasks/control/:id` |
| 专用控制任务列表 | planned | `/api/controller/tasks` |
| 绿灯延长指令 | planned | `/api/controller/signals/:deviceId/green-extension` |
| 信号机状态查询 | planned | `/api/controller/signals/:deviceId/status` |
| 控制执行 ACK / 审计 | planned | `/api/controller/commands/:commandId` |

## ControlTask Schema

```ts
interface ControlTask {
  id: number
  typeName: string
  algoName: string
  algoKey: string
  status: 'ready' | 'running' | 'done'
  sceneId?: number | null
  sceneName?: string
  parameterSummary?: string
  dataSummary?: string
  binding?: {
    sceneId: number | null
    deviceIds?: string[]
    inputCapabilities?: DeviceCapability[]
    dataSource?: string
    parameterPreset?: string
    upstreamSensorTaskId?: number
    signalDeviceId?: string
  }
}
```

推荐 `typeName`：

| 类型 | 说明 |
| --- | --- |
| `直左冲突保护` | 根据冲突检测结果校验/调整相位 |
| `掉头冲突保护` | 根据掉头冲突风险触发保护策略 |
| `信号机状态查询` | 查询当前相位、灯态、周期 |
| `绿灯延长` | 对目标相位发出延长请求 |
| `嘉定公交运行保障` | 公交优先、绿波或延误保障策略 |
| `感知触发控制联动` | 从感知摘要进入控制任务 |

## Compatibility Task APIs

### Create Control Task

`POST /api/monitor/workspace/tasks`

Request:

```json
{
  "kind": "control",
  "task": {
    "typeName": "绿灯延长",
    "algoName": "信号优化模型",
    "algoKey": "signal-opt",
    "status": "ready",
    "sceneId": 3,
    "sceneName": "嘉定示范区雷视融合场景",
    "parameterSummary": "目标相位 3 · 延长 8s",
    "dataSummary": "雷视融合检测摘要 · 控制联动",
    "binding": {
      "sceneId": 3,
      "deviceIds": ["192.168.11.25"],
      "inputCapabilities": ["signal_control"],
      "upstreamSensorTaskId": 4,
      "signalDeviceId": "192.168.11.25"
    }
  }
}
```

Response:

```json
{
  "ok": true,
  "workspace": {}
}
```

### Update Control Task

`PATCH /api/monitor/workspace/tasks/control/:id`

Request:

```json
{
  "task": {
    "status": "ready",
    "parameterSummary": "目标相位 3 · 延长 10s"
  }
}
```

### Delete Control Task

`DELETE /api/monitor/workspace/tasks/control/:id`

## Planned Dedicated Task APIs

### List Control Tasks

`GET /api/controller/tasks`

Planned response:

```json
{
  "ok": true,
  "tasks": []
}
```

### Create Control Task

`POST /api/controller/tasks`

Planned request:

```json
{
  "task": {
    "typeName": "绿灯延长",
    "algoName": "信号优化模型",
    "algoKey": "signal-opt",
    "sceneId": 3,
    "binding": {
      "sceneId": 3,
      "upstreamSensorTaskId": 4,
      "signalDeviceId": "192.168.11.25",
      "deviceIds": ["192.168.11.25"],
      "inputCapabilities": ["signal_control"]
    }
  }
}
```

### Start / Stop Control Task

Planned paths:

- `POST /api/controller/tasks/:id/start`
- `POST /api/controller/tasks/:id/stop`
- `GET /api/controller/tasks/:id/results`

Planned start response:

```json
{
  "ok": true,
  "task": {
    "taskId": 7,
    "status": "running",
    "startedAt": 1781438400000,
    "updatedAt": 1781438400000,
    "latestCommand": null,
    "error": ""
  }
}
```

## Command Schema

所有控制动作应落为可审计 `Command`，再由设备适配器执行。

```ts
interface ControlCommand {
  id: string
  taskId: number
  sceneId: number
  deviceId: string
  type: 'signal_status_query' | 'green_extension' | 'plan_apply' | 'priority_request'
  payload: Record<string, unknown>
  status: 'pending' | 'sent' | 'ack' | 'failed' | 'timeout'
  issuedAt: string
  ackAt?: string | null
  error?: string
  trace?: {
    sensorTaskId?: number
    resultFrameId?: string
    algorithmKey?: string
  }
}
```

## Planned Signal APIs

### Query Signal Status

`GET /api/controller/signals/:deviceId/status?sceneId=`

Planned response:

```json
{
  "ok": true,
  "status": {
    "deviceId": "192.168.11.25",
    "sceneId": 3,
    "timestamp": 1781438400000,
    "cycle": 96,
    "phaseIndex": 3,
    "phaseName": "东西直行",
    "remainingSeconds": 18,
    "heads": [
      { "direction": "东", "state": "green" },
      { "direction": "西", "state": "green" }
    ]
  }
}
```

### Green Extension

`POST /api/controller/signals/:deviceId/green-extension`

Planned request:

```json
{
  "sceneId": 3,
  "taskId": 7,
  "phaseIndex": 3,
  "phaseName": "东西直行",
  "requestSeconds": 8,
  "maxSeconds": 12,
  "reason": "公交车辆接近停止线",
  "trace": {
    "sensorTaskId": 4,
    "resultFrameId": "frame-0004",
    "algorithmKey": "radar-fusion-detect"
  }
}
```

Planned response:

```json
{
  "ok": true,
  "command": {
    "id": "cmd-20260614-0001",
    "taskId": 7,
    "sceneId": 3,
    "deviceId": "192.168.11.25",
    "type": "green_extension",
    "status": "sent",
    "payload": {
      "phaseIndex": 3,
      "requestSeconds": 8,
      "maxSeconds": 12
    }
  }
}
```

### Command ACK

`GET /api/controller/commands/:commandId`

Planned response:

```json
{
  "ok": true,
  "command": {
    "id": "cmd-20260614-0001",
    "status": "ack",
    "ackAt": "2026-06-14T20:45:03+0800",
    "payload": {},
    "trace": {}
  }
}
```

## Control Result Schema

```ts
interface ControlResultFrame {
  taskId: number
  frameId: string
  timestamp: number
  status: 'running' | 'done'
  summary: {
    source: string
    action: string
    result: string
    message: string
  }
  commands: ControlCommand[]
  timeline: Array<{
    time: string
    label: string
    detail: string
    level?: 'info' | 'success' | 'warning' | 'error'
  }>
  metrics?: {
    delayReduction?: number
    queueChange?: number
    passCount?: number
  }
}
```

## Sensor To Controller Link

感知到控制的通用链路：

1. `SensorTask` 运行并产出 `PerceptionResultFrame`。
2. 控制任务通过 `binding.upstreamSensorTaskId` 绑定感知任务。
3. 控制算法读取 `summary`、`layers.events`、`layers.objects` 或状态指标。
4. 控制任务生成 `ControlCommand`。
5. 设备适配器发送指令并等待 ACK。
6. `ControlResultFrame` 展示指令、回执和效果指标。

## Safety Requirements

控制接口实现时必须满足：

- 每个控制动作有 `commandId`，可追踪、可重试、可审计。
- 外部设备调用必须设置超时。
- 失败不能伪装成成功，必须返回 `failed`、`timeout` 或明确 `error`。
- 绿灯延长必须包含最大延长秒数和目标相位，避免无边界控制。
- 控制命令应记录上游感知帧或人工触发来源。
