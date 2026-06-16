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
| 算法 tab | Computer | `GET /api/algorithms` | 算法库 tab | partial | tab 保留，未接入算法显示待接入 |

## Module 1: Adapter

| 功能 | 接口 | 状态 | 说明 |
| --- | --- | --- | --- |
| 场景列表 | `GET /api/scenes` | done | 返回全部场景和设备 |
| 加载场景路网并可视化 | `/roadnets/:file` 或 `workspace.roadnetAssets` | done | 前端 `StageCanvas` 渲染 |
| 加载场景路网信息 | `GET /api/scenes/:id` | done | 返回 `roadnetId`、格式、文件名 |
| 加载场景设备信息 | `GET /api/scenes/:id` | done | 返回 `devices` |
| 新增场景 | `POST /api/scenes` | done | JSON 或 multipart |
| 导入路网 | `POST /api/scenes` multipart | done | 当前作为新增场景的一部分 |
| 路网数据转换 | 前端 `roadnetImport.ts` | done | 后端专用转换接口 planned |
| 加入设备 | `POST /api/scenes/:id/devices` | done | 新增设备并生成 ID |
| 设备连接 | `POST /api/devices/check` | done | TCP 探测，前端写回状态 |
| 设备数据配置 | `PATCH /api/scenes/:id/devices/:deviceId` | done | 修改 endpoint、协议、能力、配置 |
| 删除场景 | `DELETE /api/scenes/:id` | done | 级联清理场景任务 |
| 单独导入路网资产 | `POST /api/adapter/roadnets/import` | planned | 后续从前端转换迁到后端 |
| 数据源 CRUD | `/api/adapter/scenes/:id/data-sources` | done | 场景数据源已纳入 Adapter |

## Module 2: Sensor

| 功能 | 接口 | 状态 | 说明 |
| --- | --- | --- | --- |
| 感知任务列表 | `GET /api/sensor/tasks` | done | 返回对象/状态/事件感知任务 |
| 新增感知任务 | `POST /api/sensor/tasks` | done | 绑定场景、设备、算法、参数 |
| 加载任务类型 | 前端枚举 + `typeName` | done | 对象感知、状态感知、事件感知 |
| 加载算法 | `GET /api/algorithms` | done | 按 `domain=sense` 筛选 |
| 加载参数 | `binding.parameterPreset` | partial | 当前为预设摘要，复杂参数 schema planned |
| 加载场景 | `GET /api/scenes` | done | 任务绑定 `sceneId` |
| 加载数据 | `Scene.dataSources` / `binding.dataSource` | partial | 结构存在，专用数据源接口 planned |
| 运行任务 | `POST /api/sensor/tasks/:id/start` | done | 写入 runtime，返回快照 |
| 停止任务运行 | `POST /api/sensor/tasks/:id/stop` | done | runtime 置 ready |
| 删除任务 | `DELETE /api/sensor/tasks/:id` | done | 同步清理运行态 |
| 运行结果展示 | `GET /api/sensor/tasks/:id/results` | done | 左图像、右 BEV、摘要 |
| 交通对象视觉感知 | `AlgorithmSpec: yolov8` | partial | 算法登记，推理未接入 |
| 交通对象雷视融合感知 | `AlgorithmSpec: radar-fusion-detect` | done | 结果帧可展示 |
| 交通事件感知 | `AlgorithmSpec` + `layers.events` | partial | 结果协议支持，算法待接入 |
| 交通状态感知 | `AlgorithmSpec` + `summary` | partial | 结果协议支持，算法待接入 |
| 后端任务绑定校验 | `POST /api/sensor/tasks/:id/bindings/check` | planned | 当前主要由前端检查 |

## Module 3: Controller

| 功能 | 接口 | 状态 | 说明 |
| --- | --- | --- | --- |
| 控制任务列表 | `GET /api/monitor/workspace` | partial | 工作区里有 `controlTasks` |
| 新增控制任务 | `POST /api/monitor/workspace/tasks` | partial | `kind=control` |
| 修改控制任务 | `PATCH /api/monitor/workspace/tasks/control/:id` | partial | 已可保存字段 |
| 删除控制任务 | `DELETE /api/monitor/workspace/tasks/control/:id` | partial | 已可删除 |
| 专用控制任务列表 | `GET /api/controller/tasks` | planned | 待实现 |
| 运行控制任务 | `POST /api/controller/tasks/:id/start` | planned | 待实现 runtime |
| 停止控制任务运行 | `POST /api/controller/tasks/:id/stop` | planned | 待实现 runtime |
| 运行结果展示 | `GET /api/controller/tasks/:id/results` | planned | 待实现 `ControlResultFrame` |
| 直左冲突保护 | `ControlTask.typeName=直左冲突保护` | planned | 算法和指令待接 |
| 掉头冲突保护 | `ControlTask.typeName=掉头冲突保护` | planned | 算法和指令待接 |
| 信号机状态查询 | `GET /api/controller/signals/:deviceId/status` | planned | 需设备适配器 |
| 绿灯延长 | `POST /api/controller/signals/:deviceId/green-extension` | planned | 需命令、ACK、审计 |
| 嘉定公交运行保障 | `ControlTask.typeName=嘉定公交运行保障` | planned | 需公交优先策略 |

## Module 4: Computer

| 功能 | 接口 | 状态 | 说明 |
| --- | --- | --- | --- |
| 算法列表 | `GET /api/algorithms` | done | 当前来自 SQLite 种子 |
| 感知算法列表兼容 | `GET /api/perception/algorithms` | done | 前端感知页使用 |
| 算法推理入口 | `POST /api/algorithms/:key/infer` | partial | 未接入返回 `501` |
| 算法注册 | `POST /api/algorithms` | planned | 待实现 |
| 算法配置更新 | `PATCH /api/algorithms/:key` | planned | 待实现 |
| 计算资源列表 | `GET /api/computer/resources` | planned | 待实现 |
| 后台计算任务 | `POST /api/computer/jobs` | planned | 待实现 worker |

## Priority For Next Implementation

1. 补 `Controller` 专用任务接口，让控制页不再依赖工作区兼容路径。
2. 补 `ControlCommand` 和 ACK 记录，先实现信号机状态查询与绿灯延长的可审计闭环。
3. 把 `RoadnetAsset` 转换从前端迁到后端，提供 `/api/adapter/roadnets/convert`。
4. 给 `SensorTask` 增加后端绑定校验，避免直接调用接口绕过设备能力检查。
5. 给 `Computer` 增加算法注册和 HTTP 算法适配器。

## Quick Acceptance

```bash
curl http://127.0.0.1:5010/api/health
curl http://127.0.0.1:5010/api/scenes
curl http://127.0.0.1:5010/api/sensor/tasks
curl http://127.0.0.1:5010/api/algorithms
```

浏览器验收：

- 场景 tab：新增场景、导入路网、添加设备、检查设备、删除场景。
- 感知 tab：新增对象/状态/事件感知任务，绑定设备，运行，浏览左图像右 BEV 结果，停止，删除。
- 控制 tab：控制任务仍可显示和切换；专用控制执行功能按 planned 文档继续实现。
- 算法 tab：保留算法库入口，未接入算法不显示为已成功运行。
