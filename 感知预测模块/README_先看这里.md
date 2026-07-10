# 感知预测模块整理包

> 想直接运行完整模块，请执行 `一键运行感知预测模块.bat`，或在本目录运行 `python run_full_prediction_module.py`。

本目录是当前 v3_stage_c.1 在线感知、ETA 预测与 headway 判别模块的整理包，不是新的算法版本，也没有修改 v3 基础仿真场景原件。

研究范围：

```text
8.5 发车点 -> 上游虚拟站 -> J9 -> J9 下游虚拟站
```

J12/117 不属于本模块核心对象。本模块只做感知、五类 ETA 预测、相邻公交 headway 判别、固定 8s 绿延反事实判断和 monitor_only 日志反馈，不执行驻站、速度、换道或信号控制。

## 5 分钟快速使用

1. 双击 `一键运行感知预测模块.bat`，或运行：

   ```powershell
   python run_full_prediction_module.py
   ```

2. 运行完成后打开最新时间戳目录：

   ```text
   示例与验证/总启动运行结果/YYYYMMDD_HHMMSS
   ```

3. 先看：

   ```text
   run_summary.md
   ```

4. 想看每辆公交五类 ETA，打开 `vehicle_prediction_log.csv`。
5. 想看相邻公交 pair 的 early/on_time/late，打开 `headway_classification_log.csv`。
6. 想看固定绿延反事实判断，打开 `signal_scenario_log.csv`。
7. 想看实际到达、误差和分类正确性，打开 `feedback_and_accuracy.csv`。

## 推荐阅读顺序

1. `07_总启动代码与一键运行说明.md`
2. `01_感知预测模块完整设计说明.md`
3. `02_数学模型公式与参数逐项讲解.md`
4. `03_设备原始数据需求与算法派生结果边界.md`
5. `04_源代码文件指引与运行说明.md`
6. `05_验证结果与当前能力边界.md`
7. `06_代码文件公式对应与发车至下游站完整运行详解.md`

## 目录说明

- `run_full_prediction_module.py`：总启动入口，一条命令跑完整模块。
- `一键运行感知预测模块.bat`：Windows 一键启动脚本，只调用 Python 总入口。
- `07_总启动代码与一键运行说明.md`：总入口流程、参数、输出和常见问题。
- `源代码/`：当前整理包内的 core 和 adapters 源码。
- `配置与接口/`：模型配置、canonical schema、发车计划接口样例。
- `示例与验证/一键运行场景/`：从正式 v3 基线复制的最小 SUMO 运行文件集合。
- `示例与验证/总启动运行结果/`：总入口每次运行生成的时间戳结果目录。

## 当前边界

已经完成：核心预测代码与 SUMO 接口解耦、总入口可启动 SUMO 读取在线状态、输出五类 ETA、headway 判别、固定绿延反事实判断、反馈与精度汇总。

尚未完成：现场设备正式适配、GPS 地理围栏进出站算法、现场环境车辆排队识别、课题四真实发车计划接入、任何真实控制指令下发。
