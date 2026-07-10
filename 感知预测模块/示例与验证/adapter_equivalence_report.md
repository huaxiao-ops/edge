# SUMO 在线输入与 CSV/JSONL 回放等价性报告

- 对比行数：205378
- 不一致行数：0
- 最大数值差异：0
- 分类与请求判断一致：是

CSV/JSONL 回放只读取 `07_sumo_online_run/canonical_input_stream.jsonl`，不启动 SUMO，
不读取 `net.xml`、`rou.xml` 或 `sumocfg`。核心 `core/` 目录仍不 import TraCI。
