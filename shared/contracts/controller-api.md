# Controller API v1

`Controller` 负责把感知结果、场景状态和控制算法输出组织成可追踪的控制任务与控制指令。当前后端已具备专用 Controller API、控制运行态、typed ControlCommand 落库、设备抽象执行与 ACK 回写入口。

## Current Implementation Boundary

| 能力 | 当前状态 | 调用方式 |
| --- | --- | --- |
| 控制任务保存 | implemented | `POST /api/controller/tasks`，兼容 `/api/monitor/workspace/tasks` |
| 控制任务修改 | implemented | `PATCH /api/controller/tasks/:id`，兼容 workspace 路径 |
| 控制任务删除 | implemented | `DELETE /api/controller/tasks/:id`，兼容 workspace 路径 |
| 专用控制任务列表 | implemented | `GET /api/controller/tasks` |
| 新增控制任务草稿 | implemented | `GET /api/controller/tasks/draft?sceneId=` |
| 新增控制任务弹窗视图 | implemented | `POST /api/controller/tasks/draft/view`，前端读取任务类型、算法、参数模板、控制对象候选、摘要和保存门禁 |
| 控制任务绑定校验 | implemented | `POST /api/controller/tasks/:id/bindings/check` |
| 控制任务运行 | implemented | `POST /api/controller/tasks/:id/start` / `stop` / `complete` |
| 运行结果展示 | implemented | `GET /api/controller/tasks/:id/results` |
| 控制页视图 | implemented | `GET /api/controller/page/view?query=`，前端通过平台 store 读取过滤后的任务行、feature、actions、候选片段和页脚统计 |
| 控制任务视图 | implemented | `GET /api/controller/tasks/:id/view?featureKey=...`，前端通过平台 store 读取 |
| 绿灯延长指令 | implemented | `POST /api/controller/signals/:deviceId/green-extension` |
| 信号机状态查询 | implemented | `GET /api/controller/signals/:deviceId/status`，默认 backend-clock，可切换 HTTP signal adapter |
| 信号回放视图 | implemented | `GET /api/control/signal/view`，前端通过平台 store 轮询，不自行递增帧 |
| 控制执行 ACK / 审计 | implemented | `GET /api/controller/commands/:commandId` / `PATCH /api/controller/commands/:commandId/ack` |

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

## Dedicated Task APIs

### List Control Tasks

`GET /api/controller/tasks`

Response:

```json
{
  "ok": true,
  "tasks": []
}
```

### Create Control Draft

`GET /api/controller/tasks/draft?sceneId=`

后端按平台配置、当前场景信号控制设备、空间绑定、任务类型候选、算法候选和控制参数模板生成新增控制任务草稿。前端表单应优先展示 `taskTypeOptions`、`algorithmOptions`、`targetOptions` 与 `parameterPresets`，不再自行把全局配置、全局算法表、`scene.devices` / `spatialBindings` 或感知参数模板当作控制任务权威。

Response:

```json
{
  "ok": true,
  "draft": {
    "typeName": "信号方案下发",
    "taskTypeOptions": [
      {
        "value": "signal-apply",
        "label": "信号方案下发"
      }
    ],
    "algoKey": "signal-opt",
    "algorithmOptions": [
      {
        "key": "signal-opt",
        "name": "信号优化模型",
        "domain": "control"
      }
    ],
    "sceneBinding": "current",
    "sceneId": 3,
    "paramPreset": "执行等待",
    "parameterValues": {
      "ackTimeoutSeconds": 30,
      "retryLimit": 0
    },
    "controlTargetId": "signal-1",
    "controlTargetType": "device",
    "parameterPresets": [
      {
        "key": "execution-wait",
        "label": "执行等待",
        "description": "生成控制命令后等待设备 ACK 或人工完成。",
        "defaults": {
          "ackTimeoutSeconds": 30,
          "retryLimit": 0
        }
      }
    ],
    "targetOptions": [
      {
        "value": "signal-1",
        "type": "device",
        "label": "路口信号机",
        "detail": "mock://signal-1"
      }
    ]
  }
}
```

### Check Control Binding

`POST /api/controller/tasks/:id/bindings/check`

后端校验控制任务或新增草稿的场景、信号控制设备与空间绑定。`taskId=0` 时用于新增草稿校验，草稿可提交扁平的 `sceneId`、`controlTargetId`、`controlTargetType`、`paramPreset` 和 `parameterValues`，不要求前端构造 `binding`。

Request:

```json
{
  "task": {
    "id": 0,
    "typeName": "信号方案下发",
    "algoKey": "signal-opt",
    "status": "ready",
    "sceneId": 3,
    "controlTargetId": "signal-1",
    "controlTargetType": "device",
    "paramPreset": "执行等待",
    "parameterValues": {
      "ackTimeoutSeconds": 30,
      "retryLimit": 0
    }
  }
}
```

Response:

```json
{
  "ok": true,
  "binding": {
    "taskId": 0,
    "sceneId": 3,
    "status": "ready",
    "statusLabel": "待运行",
    "requiredCapabilities": ["signal_control"],
    "devices": [],
    "controlTarget": {
      "targetId": "signal-1",
      "targetType": "device",
      "label": "1号信号机",
      "deviceId": "signal-1",
      "spatialBindingId": ""
    },
    "runnable": true,
    "issue": "",
    "actions": [],
    "signal": {}
  }
}
```

### Create Control Task

`POST /api/controller/tasks`

Request:

```json
{
  "task": {
    "typeName": "绿灯延长",
    "algoKey": "signal-opt",
    "sceneId": 3,
    "controlTargetId": "192.168.11.25",
    "controlTargetType": "device",
    "paramPreset": "执行等待",
    "parameterValues": {
      "ackTimeoutSeconds": 30,
      "retryLimit": 0
    }
  }
}
```

前端新建控制任务时应提交 `sceneId`、`controlTargetId`、`controlTargetType`、`paramPreset` 和 `parameterValues` 等用户意图字段；`binding` 由后端归一化生成，旧版 `binding` 字段仅作为兼容输入。

### Start / Stop / Complete Control Task

Paths:

- `POST /api/controller/tasks/:id/start`
- `POST /api/controller/tasks/:id/stop`
- `POST /api/controller/tasks/:id/complete`
- `GET /api/controller/tasks/:id/results`

Start response:

```json
{
  "ok": true,
  "task": {
    "taskId": 7,
    "status": "running",
    "startedAt": 1781438400000,
    "updatedAt": 1781438400000,
    "latestFrame": {},
    "source": "computer-runtime",
    "computerJob": {},
    "controlCommand": {},
    "error": ""
  }
}
```

Runtime gate:

- `start` 会由后端重新计算 `resolve_control_task_runtime()`；不可运行时返回错误并写入 `task_runtime.error`。
- `complete` / `stop` 只允许作用于 `running` 任务。若任务尚未运行，后端返回错误并保留当前任务状态，防止绕过控制命令、ACK 和审计链路直接推进状态。
- `complete` 若 runtime 中已有 `ControlCommand`，后端会同步把该命令 ACK 更新为 `done`，追加 `command-ack-update` 审计记录，并把最新命令状态回写到 `latestFrame.summary`。
- `stop` 若 runtime 中已有 `ControlCommand`，后端会同步把该命令 ACK 更新为 `cancelled`，追加 `command-ack-update` 审计记录，并把最新命令状态回写到 `latestFrame.summary`。

## Command Schema

所有控制动作应落为可审计 `Command`，再由设备适配器执行。

```ts
interface ControlCommand {
  commandId: string
  deviceId: string
  type: 'green-extension' | 'set-mode'
  targetPhase: number
  requestedSeconds: number
  status: 'pending' | 'accepted_pending' | 'accepted' | 'done' | 'failed' | 'timeout' | string
  ack: Record<string, unknown>
  signal: Record<string, unknown>
  audit: Array<{
    time: number
    actor: string
    action: string
    detail: string
  }>
  createdAt: number
  updatedAt: number
}
```

## Signal APIs

默认设备层为后端时钟模拟器。接外部信号机网关时设置：

```bash
CLAWTLC_SIGNAL_CONTROLLER=http
CLAWTLC_SIGNAL_HTTP_BASE_URL=http://127.0.0.1:5998/
CLAWTLC_SIGNAL_HTTP_TIMEOUT=2.0
```

HTTP signal adapter 会调用外部网关：

| Method | Path | 说明 |
| --- | --- | --- |
| `GET` | `/status` | 平台级灯态兜底查询 |
| `GET` | `/signals/:deviceId/status` | 单设备灯态查询 |
| `POST` | `/signals/:deviceId/green-extension` | 下发绿延请求，body 包含 `deviceId`、`targetPhase`、`requestedSeconds` |
| `GET` | `/mode` | 查询控制模式 |
| `POST` | `/signals/:deviceId/mode` | 切换控制模式，body 包含 `deviceId`、`mode` |

外部响应可直接返回对象，也可返回 `{ "ok": true, "status": {...} }` 或 `{ "ok": true, "ack": {...} }` 包装。平台会归一化成 `SignalStatus` 和 `ControlCommand.ack`。

### Query Signal Status

`GET /api/controller/signals/:deviceId/status`

Response:

```json
{
  "ok": true,
  "status": {
    "deviceId": "192.168.11.25",
    "status": "online",
    "source": "controller-device-layer",
    "signal": {
      "control_mode": "backend-clock",
      "current_phase": 3,
      "phase_elapsed": 12,
      "phase_duration": 50,
      "phase_remaining": 38,
      "lamp": "green",
      "timestamp": 1781438400
    },
    "phase": 3,
    "lamp": "green",
    "updatedAt": 1781438400
  }
}
```

### Signal Replay View

`GET /api/control/signal/view`

不传 `frameIndex` 时，后端按服务端时钟返回当前回放帧；传入 `frameIndex` 时固定返回指定帧，用于人工点选复核。前端不应自行递增回放帧。

控制页的 `page view`、`task view` 和 `signal view` 都应由平台 store 统一轮询并下发给组件；页面组件只负责展示当前视图、选择任务特性和提交用户动作。

### Green Extension

`POST /api/controller/signals/:deviceId/green-extension`

Request:

```json
{
  "targetPhase": 3,
  "requestedSeconds": 8
}
```

Response:

```json
{
  "ok": true,
  "command": {
    "commandId": "192-168-11-25-1781438400000",
    "deviceId": "192.168.11.25",
    "type": "green-extension",
    "targetPhase": 3,
    "requestedSeconds": 8,
    "status": "accepted_pending",
    "ack": {},
    "signal": {},
    "audit": []
  }
}
```

### Command ACK

`GET /api/controller/commands/:commandId`

Response:

```json
{
  "ok": true,
  "command": {
    "commandId": "cmd-20260614-0001",
    "status": "accepted_pending",
    "ack": {},
    "signal": {},
    "audit": []
  }
}
```

`PATCH /api/controller/commands/:commandId/ack`

Request:

```json
{
  "ack": {
    "state": "done",
    "duration": 8,
    "message": "真实设备已确认绿延"
  },
  "status": "done",
  "actor": "signal-adapter",
  "detail": "priority_feedback duration=8"
}
```

Response:

```json
{
  "ok": true,
  "command": {
    "commandId": "cmd-20260614-0001",
    "status": "done",
    "ack": {
      "state": "done",
      "duration": 8,
      "message": "真实设备已确认绿延"
    }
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
