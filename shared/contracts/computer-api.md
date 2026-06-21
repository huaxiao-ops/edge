# Computer API v1

`Computer` 负责算法库、算法能力、计算资源、runner 注册表和后台计算任务。当前实现已支持算法注册/更新、runner 清单、job 落库、HTTP runner 适配、同步 `run` 兼容入口，以及更接近 worker/orchestrator 的 `tick` 分步推进入口。

## Endpoint Summary

| 方法 | 路径 | 状态 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/algorithms` / `/api/computer/algorithms` | implemented | 获取算法列表 |
| GET | `/api/perception/algorithms` | compatibility | 感知算法列表兼容路径 |
| POST | `/api/algorithms/:key/infer` | implemented | 算法推理入口，占位接入 |
| POST | `/api/algorithms` / `/api/computer/algorithms` | implemented | 注册算法 |
| PATCH | `/api/algorithms/:key` / `/api/computer/algorithms/:key` | implemented | 更新算法配置 |
| DELETE | `/api/algorithms/:key` | planned | 下线算法 |
| GET | `/api/computer/resources` | implemented | 计算资源列表 |
| GET | `/api/computer/worker` | implemented | 后端 worker 状态 |
| GET | `/api/computer/page/view` | implemented | 获取算法页展示模型，支持 `query` 过滤 |
| GET | `/api/runners` / `/api/computer/runners` | implemented | runner 清单 |
| POST | `/api/computer/jobs` | implemented | 创建后台计算任务 |
| GET | `/api/computer/jobs` | implemented | 查询后台计算任务 |
| GET | `/api/computer/jobs/:jobId` | implemented | 查询任务详情 |
| GET | `/api/computer/jobs/:jobId/result` | implemented | 查询任务结果 envelope |
| POST | `/api/computer/jobs/:jobId/tick` | implemented | 单个任务分步推进 queued/running/succeeded/failed |
| POST | `/api/computer/jobs/tick` | implemented | 批量推进 queued/running jobs |
| POST | `/api/computer/jobs/:jobId/cancel` | implemented | 将未终态任务标记为 cancelled |
| POST | `/api/computer/jobs/:jobId/timeout` | implemented | 将未终态任务标记为 timeout |
| POST | `/api/computer/jobs/:jobId/run` | compatibility | 兼容同步推进到完成 |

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

前端算法 tab 当前只需要通过平台 store 展示算法库、runner、worker 和 job 状态。若算法 `implementation=not_connected`，界面应显示“待接入”或“接口已预留”，不要提供会误导用户的成功运行状态。

## Computer Page View

`GET /api/computer/page/view?limit=&query=`

后端聚合算法注册表、资源、runner、job 和 worker 状态，返回算法页展示模型，包括 stage badges/footer、状态摘要、metric chips、worker 文案、算法/资源/runner/job 展示行和过滤计数。前端算法页应优先渲染该 view，避免自行统计在线资源、活跃任务、worker label、搜索过滤和展示文案。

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

## Algorithm Registration

`POST /api/algorithms`

Request:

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

Response:

```json
{
  "ok": true,
  "algorithm": {}
}
```

## HTTP Algorithm Adapter

当 `implementation=http`、`http_adapter`、`external_http`，或 `implementation` 本身是 `http(s)://...` URL 时，平台调用：

`POST {params.endpoint}` 或 `POST {implementation}`

Request body:

```json
{
  "jobId": "job-1781438400000",
  "runnerKey": "custom-event-detect",
  "algorithm": {},
  "params": {}
}
```

Expected response:

```json
{
  "ok": true,
  "summary": "HTTP runner 执行完成。",
  "artifacts": [],
  "progress": { "current": 1, "total": 1 },
  "command": {
    "type": "green-extension",
    "targetPhase": 3,
    "requestedSeconds": 8
  },
  "policy": {}
}
```

Failure response:

```json
{
  "ok": false,
  "error": "模型服务超时。"
}
```

平台会把外部响应保存到 job `result.response`，并把 `command` / `policy` 提升到结果顶层，供 Controller 生成 typed `ControlCommand`。

## Compute Resource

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

`GET /api/computer/resources`

## Worker Runtime

轻量内置 worker 默认关闭。启用后，Flask app 会启动后台线程定时调用 `tick_computer_jobs()`，把 `queued/running` jobs 往前推进。后续迁到独立 worker 或 Celery/Redis 时，应复用同一套 job 状态机和 trace 语义。

配置：

```bash
CLAWTLC_COMPUTER_WORKER=1
CLAWTLC_COMPUTER_WORKER_INTERVAL=1.0
CLAWTLC_COMPUTER_WORKER_LIMIT=5
```

状态查询：

`GET /api/computer/worker`

Response:

```json
{
  "ok": true,
  "worker": {
    "enabled": true,
    "running": true,
    "intervalSeconds": 1.0,
    "batchLimit": 5,
    "lastTick": {
      "count": 1,
      "advanced": []
    },
    "lastError": ""
  }
}
```

## Job Object

```ts
interface ComputeJob {
  id: string
  jobId: string
  runnerKey: string
  algorithmKey: string
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'timeout'
  algorithm: AlgorithmSpec
  params: Record<string, unknown>
  result: Record<string, unknown>
  trace: Array<{
    time: number
    actor: string
    action: string
    detail: string
  }>
  message: string
  createdAt: number
  updatedAt: number
  stoppedAt?: number | null
}
```

### Create Job

`POST /api/computer/jobs`

Request:

```json
{
  "algorithmKey": "radar-fusion-detect",
  "params": {
    "sceneId": 1,
    "endpoint": "http://127.0.0.1:5999/infer"
  }
}
```

### Tick Job

`POST /api/computer/jobs/:jobId/tick`

`tick` 是 worker/orchestrator 友好的推进接口：

1. `queued -> running`：runner 领取任务，写入 `claim-job` trace。
2. `running -> succeeded/failed`：执行 runner，写入 `finish-job` 或 `fail-job` trace。
3. `cancel/timeout`：外部 orchestrator 或人工运维可把未终态 job 标记为 `cancelled` / `timeout`。
4. `succeeded/failed/cancelled/timeout`：幂等返回当前 job。

批量推进：

`POST /api/computer/jobs/tick`

Request:

```json
{
  "limit": 10
}
```

Response:

```json
{
  "ok": true,
  "count": 2,
  "advanced": []
}
```

前端页面只应通过平台 store 创建 job 并读取 `/api/computer/jobs`、`/api/computer/worker` 展示状态；推进由后端 worker/orchestrator 执行。`POST /api/computer/jobs/:jobId/run` 仍保留为兼容入口，会在一次请求中推进到完成，后续真实 worker 接入时应优先复用 `tick` 状态机。

## Runner ResultStore Contract

- Sensor 不直接执行算法；`POST /api/sensor/tasks/:id/start` 创建 Computer job，Perception Runner 调 `PerceptionEngine`，并把结果索引写入 `ResultStore`。
- Perception job 成功终态为 `succeeded`，其 `result.resultStore` 包含 `resultId`、`sceneId`、`taskId`、`jobId`、`status`、`artifactUrl`。
- Controller job 成功后生成 typed `ControlCommand`，命令与 ACK 同步写入 `ResultStore(kind=control)`，供 Controller view 和审计查询复用。
