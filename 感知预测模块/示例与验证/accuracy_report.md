# 提前量精度、请求判断和绿窗边界评价报告

## 1. 真实运行概况

- 目标公交到达 J9 下游：20/20
- 目标公交 teleport：0
- SUMO 在线与 CSV 回放不一致行：0
- core TraCI import：0
- 禁止控制调用：0

## 2. 提前量指标

60s 提前量下游 ETA MAE=28.075s，
RMSE=32.362s；
12s 提前量下游 ETA MAE=16.585s，
RMSE=23.141s。

各提前量完整结果见 `prediction_accuracy_by_horizon.csv`。所有 MAE、RMSE、分类准确率、
false request rate 和 missed request rate 都由日志逐行计算；若正样本或负样本数量为 0，
指标写为 `N/A`，不再输出虚假满分。

## 3. 绿窗边界

绿窗边界以 `clearance_margin_s = nominal_green_end_s - eta_clearance_s` 计算，分为
`already_clear`、`extension_can_clear`、`extension_cannot_clear` 三类。评价明细见
`green_window_boundary_evaluation.csv`。

## 4. 请求混淆矩阵

请求准确率不再写死。各提前量 TP/FP/TN/FN 见 `request_decision_accuracy.csv`。
当前真实 SUMO 基线仍可能缺少真实正请求样本；正分支由自动化 synthetic case 覆盖。
