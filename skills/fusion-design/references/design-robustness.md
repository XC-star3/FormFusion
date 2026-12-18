# 用改参验证设计意图

先列不变量和响应量。例如边距固定的安装板，板长从 120 改到 160 mm，两侧边距各 10 mm，横向孔距应从 100 变为 140 mm。分开检查“参数变了”“几何跟随”“接口保持”“恢复成功”。

`fusion_robustness_test.check` 离线校验配方、试验值和可计算的板件或工艺条件。`run` 只在新建未保存文档中重建，拒绝现有 document_id、后台任务和导出。测试结束保留该文档。示例 params 如下。

```json
{"job":{"parameters":{"length_mm":120},"steps":[{"operation":"create_plate","length":"$length_mm","width":80,"thickness":8}]},"cases":[{"parameter":"length_mm","value_mm":160,"expected_size_mm":[160,80,8]}]}
```

每次只改一个独立的字面长度，测试值用 mm。记录依赖、参数读回、健康、全约束、实体数量和恢复结果。单实体可指定局部包围盒预期，组件用完整路径。多实体或无尺寸预期的试验还需独立测量关键接口。update_ms 包含调用与重算耗时。review 是附加工艺意见，需单独处理。

- 在允许范围内选下限、名义值附近和上限。逐项确认 passed 和 restored。恢复项对比原表达式及观测数据，无法证明整个模型拓扑相同。
- 已有模型或分布式装配先只读审查和快照。在获准的隔离副本检查引用更新、最小壁厚、轴距、干涉、驱动极限与 BOM。用 `fusion_plate.verify`、`fusion_measure` 和 `fusion_compare.delta` 补足验收。
- 遇到断线、文档切换、外部编辑或恢复失败，先核对报告中的测试文档和当前参数，再决定如何恢复。unknown 不能自动重放。批任务 task_id 对应初始建模，试验结论以本次返回的 cases 为准。
