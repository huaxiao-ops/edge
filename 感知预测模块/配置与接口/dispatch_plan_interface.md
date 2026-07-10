# 发车计划接口

当前 `SumoDispatchPlanAdapter` 从 v3 基础场景 `rou.xml` 读取 20 辆目标公交、180s 计划车头时距、
上游虚拟站和 J9 下游虚拟站各 30s 基础停站。未来课题四真实计划可替换为
`Topic4DispatchPlanAdapterStub` 的同构输出；本轮没有接入真实课题四数据。
