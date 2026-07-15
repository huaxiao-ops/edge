# v3_03 进出站保障算法包

本包采用统一表驱动架构。无论外部数据源来自 SUMO 仿真，还是未来真实 OBU、RSU、雷视、MEC、信号机，均先由 `perception_state` 生成 `perceived_*` 感知结果表；`bus_priority_control` 不直接读取外部数据源，而是按时间戳读取感知结果表后进行 ETA 预测、headway 判别、信号绿窗判断和控制决策。

当前本地 CSV `perceived_*` 表是平台数据库表的文件化等价实现。真实数据库、消息缓存、OBU 与信号机执行反馈仍需后续平台联调接入。

## 目录结构

```text
进出站保障/
├─ src/
│  ├─ perception_state/          # 感知适配与标准状态/感知结果表生成
│  └─ bus_priority_control/      # 公交优先在线控制模型
├─ config/                       # 场景、表结构、控制参数、执行器配置
├─ examples/perception_tables/   # 历史感知结果表示例
├─ runs/                         # 每次运行输出
├─ reports/                      # 工程说明与验收报告
├─ 00_review_pack/               # 师兄/DeepSeek review 包
├─ run_v3_03_integrated_algorithm.py
└─ 一键运行v3_03进出站保障算法.bat
```

`perception_state` 只负责从外部数据源生成标准状态和 `perceived_*` 表，不做 ETA、headway、信号价值判断或控制命令。ETA、headway、signal_window、candidate、optimization、ControlCommand、executor、feedback 均在 `bus_priority_control` 内部。

## 统一数据流

SUMO 在线表驱动链路：

```text
SUMO/TraCI
→ SumoPerceptionAdapter.step()
→ TraCIExecutor.apply_signal_debt_if_possible()（同步信号供给侧状态）
→ CsvPerceptionTableWriter.write_snapshot()
→ runs/<run_id>/perception_tables/perceived_*.csv
→ CsvPerceptionResultReader.read_latest()
→ build_control_context()
→ OnlineLoop.process_control_context()
→ ETA / headway / signal_window / control_decision
→ ControlCommand
→ TraCIExecutor
→ feedback_evaluation
```

历史表回放链路：

```text
examples/perception_tables/perceived_*.csv
→ CsvPerceptionResultReader.read_latest()
→ build_control_context()
→ OnlineLoop.process_control_context()
→ ETA / headway / signal_window / control_decision
→ ControlCommand
→ dry_run feedback
```

两条链路共用同一个 `CsvPerceptionResultReader` 和 `build_control_context()`，区别只在于感知表来源：SUMO 在线模式实时写表后读表，`table_replay` 直接读取已有感知表。

## 运行方式

推荐运行 SUMO 在线表驱动模式：

```powershell
cd C:\lyb\agent_workplace\sumo_case_jd\active\算法开发\outputs\阶段成果\第二阶段\v3_03_算法各模块最终整合\进出站保障
python run_v3_03_integrated_algorithm.py --input-mode sumo_online_table_loop --max-steps 7200
```

兼容旧命令：

```powershell
python run_v3_03_integrated_algorithm.py --input-mode sumo_online --max-steps 7200
```

`sumo_online` 只是兼容别名，内部已经映射到 `sumo_online_table_loop`，不会再把 SUMO snapshot 直接送入控制模型。

读取已有感知结果表 dry-run：

```powershell
python run_v3_03_integrated_algorithm.py --input-mode table_replay --dry-run
```

## 运行输出

SUMO 在线表驱动模式输出在：

```text
runs/sumo_online_table_loop_<timestamp>/
├─ perception_tables/
│  ├─ perceived_object_state.csv
│  ├─ perceived_motion_state.csv
│  ├─ perceived_lane_state.csv
│  ├─ perceived_event.csv
│  └─ perceived_signal_state.csv
├─ perception_state_log.csv
├─ eta_prediction_log.csv
├─ headway_classification_log.csv
├─ signal_window_log.csv
├─ signal_supply_log.csv
├─ controller_candidate_log.csv
├─ controller_decision_log.csv
├─ control_command_log.csv
├─ control_execution_log.csv
├─ control_feedback_log.csv
├─ theory_vs_actual.csv
├─ pair_recovery_summary.csv
├─ failed_pair_diagnosis.md
├─ signal_speed_explanation.md
└─ run_summary.md
```

`perception_tables/perceived_*.csv` 是控制模块当次读取的感知结果表；`perception_state_log.csv` 是追溯日志，不作为控制主输入。

## 控制记忆与重复下发防护

当前采用“车辆道路阶段锁 + 命令类型失败重试冷却 + 信号周期锁”，不再采用同一 pair 成功控制一次后锁定到运行结束的机制：

- hold/speed 按 `pair + current_stage` 锁定，同一阶段最多成功执行一次，进入下一阶段可重新决策；
- 到站前不预存 hold，实际进入上游站后按最新 ETA/headway 重新求解；
- 信号请求独立按周期锁定，不受此前速度命令影响；
- 只有 `accepted`、`assumed_accepted`、`dry_run` 产生锁，失败 10s 后可重试；
- `monitor_only` 不锁定，到达下游虚拟站后才最终冻结。

## A 相位右转控制与跨周期补偿

J9 仍采用 163s 配时：A/B/C 绿灯分别为 65/60/23s，黄灯均为 3s、全红均为 2s。目标公交保持 `102→110` 右转，但按导师要求在 SUMO 中由 A 相位模拟控制：`linkIndex 0/1` 仅在 A 绿 `phase_0` 为绿、A 黄为黄，B/C 及全红阶段均为红。控制模型只在显式 `is_target_bus_phase=true` 时判断固定绿延价值，倒计时剩余时间 `<=12s` 禁止请求，正常请求窗口为 `(12s, 45s]`。

信号职责分为两层：

- 控制模型使用 `next_cycle_offset_recovery` 预测模型，判断“不延长不能出清、固定延长 8s 后可以出清”后生成 `SIGNAL_PRIORITY_REQUEST`；
- `TraCIExecutor` 作为 SUMO 信号设备模拟器独立验收请求并执行：优先周期 A 绿 `+8s`，下一补偿周期 A/B/C 绿分别 `-3/-3/-2s`，再下一周期恢复原配时并重新允许请求；黄灯和全红不变。

对应周期总长依次为 `171s → 155s → 163s`。供给侧事件写入 `signal_supply_log.csv`；`perceived_signal_state.csv` 同时提供供给状态、同周期是否已用、实际延长反馈和距离下一次 A 绿的时间。当前实现是 SUMO 设备模拟，不代表真实信号机已经接入。

## 最新验收结果

完整 SUMO 在线表驱动运行：

```text
runs/sumo_online_table_loop_20260713_214848
```

核心结果：目标公交 21/21，`pair_count=20`，`recovered_pair_count=17`，目标公交 teleport 为 0，背景车辆 teleport 为 4，`error` 为空；执行 45 条速度引导、1 条驻站等待和 2 条固定绿延请求，最大速度 39.708km/h。两次信号请求均由 SUMO 信号设备模拟器接受，累计实际绿延 16s，并完成 2 个 `3/3/2` 补偿周期和 2 次正常恢复，最终状态为 `NORMAL`、补偿债务为 0。

新增普通目标公交 `v3_target_bus_21` 构成 `pair_20`，未写入预设 late 标签或目标到达时刻。3789s 时算法在线预测其 J9 出清时刻为 3819.637s，正常 A 绿结束为 3814s，固定绿延后结束为 3822s，因此自主判断“不延长不能出清、延长 8s 后可以出清”。供给侧接受请求，车辆实际于 3819s 出清，形成严格绿延价值案例。该运行生成并读取了 `runs/sumo_online_table_loop_20260713_214848/perception_tables/perceived_*.csv`。

表回放 dry-run：

```text
runs/table_replay_20260713_220307
```

核心结果：不启动 SUMO，从 `examples/perception_tables` 读取已有感知表，`steps=3`、`pair_count=2`，复用同一 reader、`ControlContext` 和控制模型，生成 ControlCommand，`error` 为空。

## 当前边界

本包没有接入真实平台数据库，没有 SQL 查询、DB engine 或 cursor。当前 `CsvPerceptionResultReader` 是本地 CSV 表读取器；`DatabasePerceptionResultAdapter` 保留为未来数据库/cache 接口 stub。SUMO 侧 `TraCIExecutor` 已能返回设备模拟器的 accepted/rejected、实际延长和补偿状态，但真实 OBU、司机端、信号机仍需平台联调；真实设备反馈将覆盖控制侧预测，作为最终权威结果。

算法公式与控制约束保持不变：五类 ETA、150/210 判别、目标 headway 180s、固定绿延 8s、偏早 hold/低速引导、偏晚 signal+speed/signal only/speed-only 降级均保留；未新增红断、车道引导、跳相位，未使用 50km/h。

Review 包位置：

```text
C:\lyb\agent_workplace\sumo_case_jd\active\算法开发\outputs\阶段成果\第二阶段\v3_03_算法各模块最终整合\进出站保障\00_review_pack
```
