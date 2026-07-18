# Algorithm Plugin Schema v2

平台算法接入由一个可信目录包完成：

```text
backend/app/algorithm_plugins/<algorithm-key>/
  algorithm.json
  plugin.py
  assets/                  # 可选，只读算法资产
  original_algorithm/      # 可选，原始算法实现
```

部署目录后调用 `POST /api/computer/algorithms/rescan`。Catalog 只有在 JSON
Schema、SDK 版本、生命周期和健康检查全部通过后，才会把算法开放给算法页和任务草稿。

## Manifest 负责声明什么

`algorithm.json` 必须符合
`backend/app/algorithm_plugins/algorithm.schema.json`，主要分为：

- `runner`：运行模式、Python 入口、SDK API 版本、tick 周期。
- `dataRequirements`：算法读取的数据契约、来源、数量、新鲜度和时间对齐方式。
- `targets`：算法作用对象、选择方式、数量和需要的设备能力。
- `outputs`：结果契约、持久化方式和前端通用 renderer。
- `permissions`：允许读取的数据契约和允许下发的控制命令。
- `parameters`：机器校验 schema、预设和前端字段描述。

数据契约使用带版本的稳定 ID，例如：

```json
{
  "key": "signals",
  "label": "实时信号状态",
  "contract": "perception.signal-state/v1",
  "source": "perception-stream",
  "required": true,
  "cardinality": "one-or-more",
  "freshnessMs": 5000,
  "alignment": {
    "mode": "same-frame",
    "clock": "simulation-time"
  }
}
```

作用对象描述算法最终影响谁，而不是数据来自哪里：

```json
{
  "key": "prioritySignal",
  "label": "优先信号",
  "entityType": "signal",
  "selection": "scene-binding",
  "cardinality": "one",
  "required": true,
  "capabilities": ["signal_control"]
}
```

输出同时决定持久化和通用可视化：

```json
{
  "key": "commands",
  "label": "控制指令",
  "contract": "control.command/v1",
  "kind": "control-command",
  "persistence": "sqlite",
  "renderer": "control-command-stream"
}
```

## 插件类

插件必须继承 `SensorStreamAlgorithm`、`ControlStreamAlgorithm` 或
`BatchAlgorithm`。只有方法名相同但没有继承 SDK 基类的类会被 Catalog 拒绝。
公开生命周期固定为 `healthcheck/start/tick/stop/snapshot`，实现类只需要覆盖
`on_start`，按需覆盖其他 `on_*` 方法。

```python
from app.algorithm_sdk import AlgorithmRunContext, ControlStreamAlgorithm


class ExampleControlPlugin(ControlStreamAlgorithm):
    def healthcheck(self):
        return {"ok": True, "message": "算法资产可用"}

    def on_start(self, context: AlgorithmRunContext):
        scene = context.services.data.read("platform.scene/v1")[0]
        targets = context.services.targets.resolve("targetBuses")
        return {"status": "running", "sceneName": scene["name"], "targetCount": len(targets)}

    def on_tick(self, context: AlgorithmRunContext):
        objects = context.services.data.read("perception.object-state/v1")
        result = run_original_algorithm(objects)
        context.services.outputs.emit("control.metric/v1", result.metric)
        if result.command:
            context.services.commands.submit(
                "vehicle.speed-guidance",
                result.command,
                idempotencyKey=result.decision_id,
            )
        return {"status": "running", "lastDecisionId": result.decision_id}
```

平台会为非 legacy 的 `control-stream` 插件创建和持久化
`controlRunId/perceptionRunId`，并在共享 SUMO 感知帧入库后调用 `tick`。相同场景仍只允许
一个控制任务运行。插件重复提交同一 `idempotencyKey` 时，Command Bus 返回第一次回执，
不会重复操作 SUMO。

## 稳定服务

`context.services` 始终包含以下门面：

- `data.read(contract, **query)`：按 manifest 权限读取数据，执行基数、新鲜度、
  `same-frame/latest-before/window` 对齐和可选 `payloadSchema` 校验。
- `targets.resolve(targetKey)`：按任务配置、场景空间绑定、数据查询或派生方式解析作用对象。
- `outputs.emit(contract, payload, **metadata)`：校验 `payloadSchema` 后写入感知表、
  控制日志或 ResultRecord。
- `commands.submit(kind, payload, idempotencyKey=...)`：检查命令权限、任务状态和
  `controlRunId` 后，通过共享 SUMO worker 执行并保存回执。

当前输入契约：

- `platform.scene/v1`
- `platform.spatial-binding/v1`
- `sumo.runtime-frame/v1`
- `computer.job-params/v1`
- `perception.object-state/v1`
- `perception.motion-state/v1`
- `perception.lane-state/v1`
- `perception.event/v1`
- `perception.signal-state/v1`

当前输出契约：

- 上述五类 `perception.*` 感知记录
- `control.command/v1`
- `control.metric/v1`
- `visual.sumo-runtime-map/v1`
- `computer.artifact/v1`

当前命令：

- `signal.green-extension`
- `signal.phase-duration`
- `vehicle.speed-guidance`
- `vehicle.station-hold`
- `vehicle.lane-change`

`legacyStoreAccess` 只用于现有五个内置算法迁移，算法页会标记为“内置兼容”。Catalog
使用固定内置 key 清单保护该能力，其他插件声明此字段会直接校验失败。新插件没有
`PlatformStore`，访问 `context.platform_store` 会直接失败；算法页将其标记为“SDK 模式”。

## 原始算法改造边界

原始算法保留判断公式、参数和内部数据结构。平台适配代码只负责：

1. 把 manifest 声明的标准数据快照转换成原始算法输入。
2. 把原始算法输出转换成 manifest 声明的输出契约。
3. 通过 Command Bus 提交 manifest 允许的命令。
4. 在 `stop` 中释放会话资源，在 `snapshot` 中返回只读状态。

算法包不能自行连接平台 SQLite、启动第二个 SUMO 会话或绕过 Command Bus 操作
TraCI。这样新增算法通常只增加一个目录，不需要修改前端、任务弹窗或平台路由。
