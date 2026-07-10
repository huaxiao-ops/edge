# v3_03 进出站保障 review 包

本 review 包用于师兄和 DeepSeek 核查本轮“统一表驱动链路”修改。

完整工程包位置：

```text
C:\lyb\agent_workplace\sumo_case_jd\active\算法开发\outputs\阶段成果\第二阶段\v3_03_算法各模块最终整合\进出站保障
```

## 本轮核心结论

当前 v3_03 已改为统一表驱动链路：

```text
SUMO/TraCI
→ SumoPerceptionAdapter.step()
→ CsvPerceptionTableWriter.write_snapshot()
→ runs/<run_id>/perception_tables/perceived_*.csv
→ CsvPerceptionResultReader.read_latest()
→ build_control_context()
→ OnlineLoop.process_control_context()
→ ETA / headway / signal_window / control_decision
```

`table_replay` 复用同一个 `CsvPerceptionResultReader` 和 `build_control_context()`，只是读取已有的 `examples/perception_tables`。当前尚未接入真实数据库，CSV 表是平台表的文件化等价实现。

## 建议阅读顺序

1. `09_汇报口径一致性与代码级算法逻辑详解.md`：先看 PPT 口径是否与代码一致、执行框图、目标函数各项和权重说明。
2. `07_统一表驱动链路修改说明.md`：查看本轮为什么改、改成什么。
3. `08_表驱动链路代码调用证据.md`：核查具体调用链和代码搜索结论。
4. `06_运行结果与验收说明.md`：查看 SUMO 表驱动和 table_replay 的运行结果。
5. `01_进出站保障算法包总说明.md`：查看当前工程包总体口径。
6. `04_平台感知结果表接口与读表启动逻辑.md`：查看 perceived_* 表字段和平台对接逻辑。
7. `02_代码模块结构与文件作用详解.md`、`03_算法完整控制逻辑与数学公式.md`、`05_从v3_01_v3_02迁移到v3_03的代码拆分说明.md`：查看原有结构、公式和迁移说明。

## 最新运行结果

SUMO 在线表驱动：

```text
..\runs\sumo_online_table_loop_20260704_125922
```

核心指标：target_bus_count=20，pair_count=19，recovered_pair_count=16，target_teleport_count=0，background_teleport_count=3，error 为空。

表回放 dry-run：

```text
..\runs\table_replay_20260704_125707
```

核心指标：steps=3，pair_count=2，生成 ControlCommand，error 为空。

## 注意事项

- `07_感知结果表生成与控制读表机制说明.md` 是上一轮核查文件的更新说明，旧结论已被本轮代码修改替代。
- 本轮没有修改原 v3_01/v3_02。
- 本轮没有修改 ETA/headway/signal/hold/speed/control 公式和阈值。
- 未新增红断、车道引导、跳相位，未使用 50km/h。
