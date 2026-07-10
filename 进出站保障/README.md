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

## 最新验收结果

完整 SUMO 在线表驱动运行：

```text
runs/sumo_online_table_loop_20260704_125922
```

核心结果：目标公交 20/20，pair_count=19，recovered_pair_count=16，target_teleport_count=0，background_teleport_count=3，error 为空。该运行生成并读取了 `runs/sumo_online_table_loop_20260704_125922/perception_tables/perceived_*.csv`。

表回放 dry-run：

```text
runs/table_replay_20260704_125707
```

核心结果：从 `examples/perception_tables` 读取已有感知表，steps=3，pair_count=2，生成 ControlCommand，error 为空。

## 当前边界

本包没有接入真实平台数据库，没有 SQL 查询、DB engine 或 cursor。当前 `CsvPerceptionResultReader` 是本地 CSV 表读取器；`DatabasePerceptionResultAdapter` 保留为未来数据库/cache 接口 stub。后续接师兄平台时，应替换表 writer/reader 为真实平台表或消息缓存接口，并接入真实 OBU、司机端、信号机 accepted/rejected 反馈。

算法公式与控制约束保持不变：五类 ETA、150/210 判别、目标 headway 180s、固定绿延 8s、偏早 hold/低速引导、偏晚 signal+speed/signal only/speed-only 降级均保留；未新增红断、车道引导、跳相位，未使用 50km/h。

Review 包位置：

```text
C:\lyb\agent_workplace\sumo_case_jd\active\算法开发\outputs\阶段成果\第二阶段\v3_03_算法各模块最终整合\进出站保障\00_review_pack
```
