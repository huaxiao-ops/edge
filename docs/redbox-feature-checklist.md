# Red-Box Feature Interface Checklist

这份清单把截图红框功能映射到平台模块、接口和当前状态，便于展示前快速验收，也便于后续分工实现。

## Status Legend

| 状态 | 含义 |
| --- | --- |
| `done` | 当前已实现并通过基础链路验证 |
| `partial` | 数据结构或兼容入口存在，但专用接口/完整交互未完成 |
| `planned` | 接口已定义，待实现 |

## Platform Interface

| 功能 | 模块 | 接口 | 前端位置 | 状态 | 验收方式 |
| --- | --- | --- | --- | --- | --- |
| 平台界面 | Shell | `GET /` | 全屏路网底图 + 左右悬浮工作台 | done | 打开 `5011`，四个 tab 可切换 |
| 工作区加载 | Workspace | `GET /api/monitor/workspace` | 初始化场景、任务、路网资产 | done | 页面刷新后数据不丢 |
| 工作区初始化 | Workspace | `POST /api/monitor/workspace/bootstrap` | 首次导入前端种子状态 | done | 空库时可初始化 |
| Object Hub | Platform | `GET /api/object-hub` | 平台对象注册视图 | done | 返回 Scene/DataSource/Device/Task/Job/Result/Command typed entities |
| ResultStore | Platform | `GET /api/result-store/records` | 感知/控制结果索引 | done | Sensor/Controller 执行后可按 task/job 查询结果索引 |
| 算法 tab | Computer | `GET /api/algorithms` | 算法库 tab | done | tab 读取后端算法/runner/job view model |

## Module 1: Adapter

| 功能 | 接口 | 状态 | 说明 |
| --- | --- | --- | --- |
| 场景列表 | `GET /api/scenes` | done | 返回全部场景和设备 |
| 页面视图模型 | `GET /api/adapter/page/view` | done | 场景列表过滤、舞台摘要、设备行、路网详情和接入检查项由 Adapter 后端生成 |
| 新增场景弹窗视图模型 | `POST /api/adapter/scenes/draft/view` | done | 场景弹窗路网、数据源、设备摘要、校验文案和保存门禁由 Adapter 后端生成 |
| 加载场景路网并可视化 | `/roadnets/:file` 或 `workspace.roadnetAssets` | done | 前端 `StageCanvas` 渲染 |
| 加载场景路网信息 | `GET /api/scenes/:id` | done | 返回 `roadnetId`、格式、文件名 |
| 加载场景设备信息 | `GET /api/scenes/:id` | done | 返回 `devices` |
| 新增场景 | `POST /api/scenes` | done | JSON 或 multipart |
| 导入路网 | `POST /api/scenes` multipart | done | 当前作为新增场景的一部分 |
| 路网数据转换 | `POST /api/adapter/roadnets/convert` | done | Adapter 后端转换，前端本地解析仅兜底 |
| 加入设备 | `POST /api/scenes/:id/devices` / `POST /api/adapter/devices/normalize` | done | 新增设备并生成 ID；未保存草稿能力由 Adapter 后端推断 |
| 设备连接 | `POST /api/adapter/devices/check` / `POST /api/adapter/scenes/:id/devices/:deviceId/check` | done | Adapter 后端 TCP 探测；未保存草稿返回带状态和能力的 device，已保存场景设备写回状态；`/api/devices/check` 仅保留兼容探测 |
| 设备数据配置 | `PATCH /api/scenes/:id/devices/:deviceId` | done | 修改 endpoint、协议、能力、配置 |
| 删除场景 | `DELETE /api/scenes/:id` | done | 级联清理场景任务 |
| 单独导入路网资产 | `POST /api/adapter/roadnets/convert` | done | 转换不创建场景，返回可渲染 `RoadnetAsset` |
| 数据源 CRUD | `/api/adapter/scenes/:id/data-sources` | done | 场景详情页已接入 Adapter 专用增删改，数据源状态由后端按 endpoint 归一化 |
| 空间绑定 CRUD | `/api/adapter/scenes/:id/spatial-bindings` | done | 场景详情页已接入 Adapter 专用增删改 |
| 空间绑定候选 | `GET /api/adapter/scenes/:id/binding-candidates` | done | 后端从设备、数据源、路网资产和 SUMO/语义对象生成可选目标/路网元素 |

## Module 2: Sensor

| 功能 | 接口 | 状态 | 说明 |
| --- | --- | --- | --- |
| 感知任务列表 | `GET /api/sensor/tasks` | done | 返回对象/状态/事件感知任务 |
| 新增感知任务 | `POST /api/sensor/tasks` | done | 绑定场景、设备、算法、参数 |
| 加载任务类型 | 前端枚举 + `typeName` | done | 对象感知、状态感知、事件感知 |
| 加载算法 | `GET /api/algorithms` | done | 按 `domain=sense` 筛选 |
| 加载参数 | `GET /api/sensor/parameter-schemas` + `binding.parameterValues` | done | 参数模板、字段 schema 和自定义数值由后端归一化保存 |
| 加载场景 | `GET /api/scenes` | done | 任务绑定 `sceneId` |
| 加载数据 | `Adapter Scene.dataSources` / `binding.dataSource` | done | 新增感知任务优先使用当前场景 Adapter 数据源，后端归一化保存摘要 |
| 数据源可用性检查 | `POST /api/sensor/tasks/:id/bindings/check` | done | Sensor runtime 校验 dataSource 是否在场景登记或可由旧设备数据源承接 |
| 运行任务 | `POST /api/sensor/tasks/:id/start` | done | 写入 runtime，并由后端创建/运行 Computer job |
| 停止任务运行 | `POST /api/sensor/tasks/:id/stop` | done | runtime 置 ready |
| 删除任务 | `DELETE /api/sensor/tasks/:id` | done | 同步清理运行态 |
| 运行结果展示 | `GET /api/sensor/tasks/:id/results` | done | 左图像、右 BEV、摘要，并携带 Computer job 状态；结果游标由后端 runtime 推进，前端不再维护 since |
| 页面视图模型 | `GET /api/sensor/page/view` | done | Sense 页面标题、页脚、任务卡片状态、binding 文案、动作按钮和远端任务过滤由后端生成，前端优先渲染 view model |
| 新增任务弹窗视图模型 | `POST /api/sensor/tasks/draft/view` | done | 弹窗任务类型、算法、数据源、设备组、参数 schema、摘要和保存门禁由 Sensor 后端聚合返回 |
| 交通对象视觉感知 | `AlgorithmSpec: yolov8` | partial | 算法登记，推理未接入 |
| 交通对象雷视融合感知 | `AlgorithmSpec: radar-fusion-detect` | done | 结果帧可展示 |
| 交通事件感知 | `AlgorithmSpec` + `layers.events` | partial | 结果协议支持，算法待接入 |
| 交通状态感知 | `AlgorithmSpec` + `summary` | partial | 结果协议支持，算法待接入 |
| 后端任务绑定校验 | `POST /api/sensor/tasks/:id/bindings/check` | done | 支持已有任务和新增草稿校验，返回 runnable、issue、设备匹配 |
| 新增任务保存门禁 | `POST /api/sensor/tasks/:id/bindings/check` | done | 返回 `canSave` 与 `checkSummary`，弹窗保存按钮和校验文案以后端判定为准 |

## Module 3: Controller

| 功能 | 接口 | 状态 | 说明 |
| --- | --- | --- | --- |
| 控制任务列表 | `GET /api/controller/tasks` | done | 控制页可脱离 workspace 兼容路径读取任务 |
| 页面视图模型 | `GET /api/controller/page/view?query=` | done | 控制任务过滤、任务行、feature、状态标签、运行 actions、候选片段和页脚统计由后端生成 |
| 新增任务弹窗视图模型 | `POST /api/controller/tasks/draft/view` | done | 控制弹窗任务类型、算法、参数模板、控制对象候选、摘要和保存门禁由 Controller 后端聚合返回 |
| 前端控制编排削薄 | `ControlTaskWorkbench` | done | 左侧控制任务编排只渲染后端 `controlPageView.tasks`，不再接收本地 feature/runtime 回调 |
| 新增控制任务 | `POST /api/controller/tasks` | done | 后端归一化任务、场景、算法摘要 |
| 修改控制任务 | `PATCH /api/controller/tasks/:id` | done | 后端保存字段并归一化 |
| 删除控制任务 | `DELETE /api/controller/tasks/:id` | done | 同步清理运行态 |
| 专用控制任务列表 | `GET /api/controller/tasks` | done | 已实现 Controller 专用入口 |
| 运行控制任务 | `POST /api/controller/tasks/:id/start` | done | 写入 controller runtime，由后端创建/运行 Computer job，并生成 typed ControlCommand |
| 停止控制任务运行 | `POST /api/controller/tasks/:id/stop` | done | runtime 回到 ready |
| 运行结果展示 | `GET /api/controller/tasks/:id/results` | done | 返回 task、runtime、view、Computer job 与控制命令事件 |
| 控制对象绑定 | `Task.binding.controlTargetId` + `GET /api/controller/scenes/:id/runtime` | done | 新增控制任务可绑定信号机/空间绑定目标，runtime 校验目标是否在场景登记 |
| 新增任务保存门禁 | `POST /api/controller/tasks/:id/bindings/check` | done | 返回 `canSave` 与 `checkSummary`，弹窗保存按钮和校验文案以后端判定为准 |
| 直左冲突保护 | `ControlTask.typeName=直左冲突保护` | partial | 任务 runtime 已接入，真实算法和指令适配待接 |
| 掉头冲突保护 | `ControlTask.typeName=掉头冲突保护` | partial | 任务 runtime 已接入，真实算法和指令适配待接 |
| 信号机状态查询 | `GET /api/controller/signals/:deviceId/status` | done | 已走后端 `SignalController` 设备抽象；默认 backend-clock，可用 `CLAWTLC_SIGNAL_CONTROLLER=http` 接外部信号机网关 |
| 信号回放视图 | `GET /api/control/signal/view` | done | 不传 `frameIndex` 时由后端时钟返回当前帧；前端只轮询视图，人工点选时才传帧号 |
| 控制命令审计 | `GET /api/controller/commands` / `GET /api/controller/commands/:id` / `PATCH /api/controller/commands/:id/ack` | done | 控制任务生成 `green-extension` / `set-mode` typed 命令，走设备抽象并落库 ACK，同时写入 ResultStore |
| 绿灯延长 | `POST /api/controller/signals/:deviceId/green-extension` + `GET /api/controller/commands` + `PATCH /api/controller/commands/:id/ack` | done | 已走设备抽象生成命令并记录 ACK，支持真实硬件后续 ACK 回写 |
| 嘉定公交运行保障 | `ControlTask.typeName=嘉定公交运行保障` | planned | 需公交优先策略 |

## Module 4: Computer

| 功能 | 接口 | 状态 | 说明 |
| --- | --- | --- | --- |
| 算法列表 | `GET /api/algorithms` / `GET /api/computer/algorithms` | done | 当前来自 SQLite 注册表 |
| 页面视图模型 | `GET /api/computer/page/view?query=` | done | 算法页搜索过滤、stage、指标、worker 文案、算法/资源/runner/job 展示行由后端生成 |
| 感知算法列表兼容 | `GET /api/perception/algorithms` | done | 前端感知页使用 |
| Runner 清单 | `GET /api/runners` / `GET /api/computer/runners` | done | 由后端 Computer runner 模块从算法注册表投影统一执行入口 |
| 算法推理入口 | `POST /api/algorithms/:key/infer` | partial | 未接入返回 `501` |
| 算法注册 | `POST /api/algorithms` / `POST /api/computer/algorithms` | done | 写入 Computer 算法注册表 |
| 算法配置更新 | `PATCH /api/algorithms/:key` / `PATCH /api/computer/algorithms/:key` | done | 更新 status、implementation、输入输出等配置 |
| 计算资源列表 | `GET /api/computer/resources` | done | 返回注册表、结果提供器、HTTP 适配器状态 |
| Computer worker 状态 | `GET /api/computer/worker` | done | 可用 `CLAWTLC_COMPUTER_WORKER=1` 启动后端轻量 worker，轮询推进 queued/running jobs |
| 后台计算任务 | `POST /api/computer/jobs` + `GET /api/computer/worker` + `POST /api/computer/jobs/:id/tick` + `POST /api/computer/jobs/tick` + `POST /api/computer/jobs/:id/run` + `POST /api/computer/jobs/:id/cancel` + `POST /api/computer/jobs/:id/timeout` + `GET /api/computer/jobs/:id/result` | done | 任务已落库，状态机为 queued/running/succeeded/failed/cancelled/timeout；`/run` 仅保留兼容 |

## Priority For Next Implementation

1. 接真实信号机网关联调，把 `HttpSignalController` 的外部 ACK 与现场协议字段对齐。
2. 将当前轻量 `ComputerJobWorker` 替换为独立 worker 进程或 Celery/Redis，复用同一套 job/tick 状态机。
3. 将 ResultStore cleanup policy 做成后台清理任务，并补充可视化运维页。

## Quick Acceptance

```bash
curl http://127.0.0.1:5010/api/health
curl http://127.0.0.1:5010/api/scenes
curl -X POST http://127.0.0.1:5010/api/adapter/devices/normalize -H "Content-Type: application/json" -d "{\"device\":{\"name\":\"测试摄像头\",\"type\":\"路侧摄像头\",\"proto\":\"RTSP\",\"endpoint\":\"rtsp://example/live\"}}"
curl -X POST http://127.0.0.1:5010/api/adapter/devices/check -H "Content-Type: application/json" -d "{\"device\":{\"name\":\"测试设备\",\"proto\":\"TCP\",\"endpoint\":\"127.0.0.1:80\"}}"
curl -X POST http://127.0.0.1:5010/api/adapter/scenes/1/devices/north-camera/check
curl -X POST http://127.0.0.1:5010/api/adapter/scenes/1/data-sources -H "Content-Type: application/json" -d "{\"name\":\"测试数据源\",\"sourceType\":\"online\",\"endpoint\":\"rtsp://example/live\"}"
curl http://127.0.0.1:5010/api/adapter/scenes/1/binding-candidates
curl -X POST http://127.0.0.1:5010/api/adapter/scenes/1/spatial-bindings -H "Content-Type: application/json" -d "{\"targetType\":\"device\",\"targetId\":\"north-camera\",\"roadnetElementType\":\"lane\",\"roadnetElementId\":\"lane-1\",\"label\":\"测试绑定\"}"
curl http://127.0.0.1:5010/api/sensor/tasks
curl -X POST http://127.0.0.1:5010/api/sensor/tasks -H "Content-Type: application/json" -d "{\"typeName\":\"对象感知\",\"algoKey\":\"radar-fusion-detect\",\"sceneId\":1,\"dataSource\":\"场景数据源\",\"paramPreset\":\"标准阈值\"}"
curl "http://127.0.0.1:5010/api/sensor/parameter-schemas?algoKey=radar-fusion-detect"
curl -X POST http://127.0.0.1:5010/api/sensor/tasks/1/bindings/check -H "Content-Type: application/json" -d "{}"
curl -X POST http://127.0.0.1:5010/api/sensor/tasks/0/bindings/check -H "Content-Type: application/json" -d "{\"task\":{\"typeName\":\"对象感知\",\"algoKey\":\"radar-fusion-detect\",\"sceneId\":1,\"binding\":{\"sceneId\":1,\"dataSource\":\"不存在的数据源\"}}}"
curl -X POST http://127.0.0.1:5010/api/sensor/tasks/1/start -H "Content-Type: application/json" -d "{}"
curl http://127.0.0.1:5010/api/sensor/tasks/1/results
curl http://127.0.0.1:5010/api/controller/tasks
curl -X POST http://127.0.0.1:5010/api/controller/tasks -H "Content-Type: application/json" -d "{\"typeName\":\"感知触发控制联动\",\"algoKey\":\"signal-opt\",\"sceneId\":1,\"binding\":{\"sceneId\":1,\"controlTargetId\":\"10.10.1.6\",\"controlTargetType\":\"device\",\"signalDeviceId\":\"10.10.1.6\"}}"
curl -X POST http://127.0.0.1:5010/api/controller/tasks/1/start
curl http://127.0.0.1:5010/api/controller/tasks/1/results
curl http://127.0.0.1:5010/api/controller/signals/0tlCS/status
curl -X POST http://127.0.0.1:5010/api/controller/signals/10.10.1.6/green-extension -H "Content-Type: application/json" -d "{\"targetPhase\":3,\"requestedSeconds\":8}"
curl http://127.0.0.1:5010/api/controller/commands
# 将上一条返回的 commandId 代入：
curl -X PATCH http://127.0.0.1:5010/api/controller/commands/command-xxx/ack -H "Content-Type: application/json" -d "{\"ack\":{\"state\":\"done\",\"duration\":8,\"message\":\"真实设备已确认绿延\"},\"status\":\"done\",\"actor\":\"signal-adapter\"}"
curl http://127.0.0.1:5010/api/controller/signals/10.10.1.6/commands
# 外部信号机网关模式：
# set CLAWTLC_SIGNAL_CONTROLLER=http
# set CLAWTLC_SIGNAL_HTTP_BASE_URL=http://127.0.0.1:5998/
# set CLAWTLC_SIGNAL_HTTP_TIMEOUT=2.0
curl http://127.0.0.1:5010/api/algorithms
curl http://127.0.0.1:5010/api/computer/runners
curl http://127.0.0.1:5010/api/computer/resources
curl http://127.0.0.1:5010/api/computer/worker
# 后端轻量 worker 模式：
# set CLAWTLC_COMPUTER_WORKER=1
# set CLAWTLC_COMPUTER_WORKER_INTERVAL=1.0
# set CLAWTLC_COMPUTER_WORKER_LIMIT=5
curl -X POST http://127.0.0.1:5010/api/computer/jobs -H "Content-Type: application/json" -d "{\"algorithmKey\":\"radar-fusion-detect\",\"params\":{\"sceneId\":1}}"
curl http://127.0.0.1:5010/api/computer/jobs
# Algo 页只创建 job；启用 worker 后会自动推进。手动验收时将上一条返回的 jobId 代入：
curl -X POST http://127.0.0.1:5010/api/computer/jobs/job-xxx/tick
curl -X POST http://127.0.0.1:5010/api/computer/jobs/job-xxx/tick
curl -X POST http://127.0.0.1:5010/api/computer/jobs/job-xxx/run
curl http://127.0.0.1:5010/api/computer/jobs/job-xxx/result
# HTTP runner 验收：先把算法 implementation 改成 http，再在 job params 中传 endpoint
curl -X PATCH http://127.0.0.1:5010/api/computer/algorithms/radar-fusion-detect -H "Content-Type: application/json" -d "{\"implementation\":\"http\"}"
curl -X POST http://127.0.0.1:5010/api/computer/jobs -H "Content-Type: application/json" -d "{\"algorithmKey\":\"radar-fusion-detect\",\"params\":{\"endpoint\":\"http://127.0.0.1:5999/infer\",\"sceneId\":1}}"
```

浏览器验收：

- 场景 tab：新增场景、导入路网、添加设备、检查设备、删除场景。
- 感知 tab：新增对象/状态/事件感知任务，绑定设备，运行，浏览左图像右 BEV 结果，停止，删除。
- 控制 tab：控制任务仍可显示和切换；专用控制执行功能按 planned 文档继续实现。
- 算法 tab：保留算法库入口，未接入算法不显示为已成功运行。
