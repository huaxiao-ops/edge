# Computer API v1

`Computer` 负责算法库、算法能力、计算资源和推理入口。当前第一阶段保留算法 tab 和算法注册表，推理接口只作为接入边界；未接入的算法会明确返回 `501`，不会在接口层伪装成功。

## Endpoint Summary

| 方法 | 路径 | 状态 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/algorithms` | implemented | 获取算法列表 |
| GET | `/api/perception/algorithms` | compatibility | 感知算法列表兼容路径 |
| POST | `/api/algorithms/:key/infer` | implemented | 算法推理入口，占位接入 |
| POST | `/api/algorithms` | planned | 注册算法 |
| PATCH | `/api/algorithms/:key` | planned | 更新算法配置 |
| DELETE | `/api/algorithms/:key` | planned | 下线算法 |
| GET | `/api/computer/resources` | planned | 计算资源列表 |
| POST | `/api/computer/jobs` | planned | 创建后台计算任务 |

## AlgorithmSpec

```ts
interface AlgorithmSpec {
  key: string
  name: string
  domain: 'sense' | 'control' | 'computer'
  input: string
  output: string
  metric: string
  status: 'registered' | 'defined' | 'disabled' | string
  implementation: 'not_connected' | 'result_provider' | 'http_service' | 'worker' | string
}
```

字段说明：

| 字段 | 说明 |
| --- | --- |
| `key` | 算法稳定标识，任务通过 `algoKey` 引用 |
| `name` | 展示名称 |
| `domain` | 所属模块：感知、控制、通用计算 |
| `input` | 输入数据说明 |
| `output` | 输出结果说明 |
| `metric` | 核心指标 |
| `status` | 注册状态 |
| `implementation` | 接入方式 |

## List Algorithms

`GET /api/algorithms`

Response:

```json
{
  "ok": true,
  "algorithms": [
    {
      "key": "radar-fusion-detect",
      "name": "雷视融合检测",
      "domain": "sense",
      "input": "路侧视频 + 雷达",
      "output": "融合目标 + BEV",
      "metric": "目标召回 / 延迟",
      "status": "registered",
      "implementation": "result_provider"
    },
    {
      "key": "signal-opt",
      "name": "信号优化模型",
      "domain": "control",
      "input": "流量数据",
      "output": "相位时长方案",
      "metric": "延误降低率",
      "status": "defined",
      "implementation": "not_connected"
    }
  ]
}
```

前端算法 tab 当前只需要展示算法库。若算法 `implementation=not_connected`，界面应显示“待接入”或“接口已预留”，不要提供会误导用户的成功运行状态。

## Infer Algorithm

`POST /api/algorithms/:key/infer`

Request:

```json
{
  "task": {
    "id": 4,
    "typeName": "对象感知",
    "algoKey": "radar-fusion-detect"
  },
  "scene": {
    "id": 3,
    "roadnetId": "jiading-platform-flow"
  },
  "devices": [
    {
      "id": "192.168.11.28",
      "capabilities": ["camera_stream", "radar_fusion"]
    }
  ],
  "cursor": 0,
  "parameters": {
    "threshold": 0.35
  }
}
```

Response when algorithm is not connected:

```json
{
  "ok": false,
  "error": "算法服务未接入。"
}
```

HTTP status: `501`

Response when algorithm key does not exist:

```json
{
  "ok": false,
  "error": "算法不存在。"
}
```

HTTP status: `501` in current implementation.

Response shape for connected algorithms:

```json
{
  "ok": true,
  "algorithm": {},
  "frame": {}
}
```

当前 v1 的 `Sensor` 任务结果由感知结果数据结构承载，`infer` 主要用于后续外部算法接入的固定边界。

## Planned Algorithm Registration

`POST /api/algorithms`

Planned request:

```json
{
  "algorithm": {
    "key": "custom-event-detect",
    "name": "交通事件感知",
    "domain": "sense",
    "input": "视频流 + 目标轨迹",
    "output": "事件列表 + 风险等级",
    "metric": "事件召回 / 延迟",
    "status": "registered",
    "implementation": "http_service",
    "config": {
      "baseUrl": "http://10.0.0.8:7000",
      "endpoint": "/api/perception/infer",
      "timeoutMs": 2500
    }
  }
}
```

Planned response:

```json
{
  "ok": true,
  "algorithm": {}
}
```

## Planned HTTP Algorithm Adapter

当 `implementation=http_service` 时，平台调用：

`POST {baseUrl}{endpoint}`

Request body:

```json
{
  "task": {},
  "scene": {},
  "devices": [],
  "algorithmKey": "custom-event-detect",
  "cursor": 0,
  "parameters": {}
}
```

Expected response:

```json
{
  "ok": true,
  "frame": {
    "taskId": 4,
    "frameId": "frame-0001",
    "timestamp": 1781438400000,
    "status": "running",
    "media": {
      "cameraUrl": "/perception/custom-camera.jpg",
      "bevUrl": "/perception/custom-bev.jpg"
    },
    "layers": [],
    "summary": {
      "source": "交通事件感知",
      "frame": "0001",
      "objectCount": 0,
      "eventCount": 1,
      "message": "检测到事件"
    }
  }
}
```

Failure response:

```json
{
  "ok": false,
  "error": "模型服务超时。"
}
```

平台适配器应把外部响应统一转换成 `PerceptionResultFrame` 或 `ControlResultFrame`。

## Planned Compute Resource

```ts
interface ComputeResource {
  id: string
  name: string
  type: 'local_cpu' | 'local_gpu' | 'edge_node' | 'remote_service'
  endpoint?: string
  status: 'online' | 'offline' | 'busy' | 'error'
  capabilities: string[]
  metrics?: {
    cpu?: number
    gpu?: number
    memory?: number
    queueLength?: number
  }
}
```

Planned endpoint:

`GET /api/computer/resources`

## Planned Job Object

```ts
interface ComputeJob {
  id: string
  algorithmKey: string
  resourceId: string
  status: 'queued' | 'running' | 'done' | 'failed'
  input: Record<string, unknown>
  output?: Record<string, unknown>
  error?: string
  createdAt: string
  updatedAt: string
}
```

Planned endpoint:

`POST /api/computer/jobs`

用于耗时算法，不应直接占用 Flask Web 进程。
