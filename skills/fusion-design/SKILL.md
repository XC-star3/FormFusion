---
name: fusion-design
description: Use Autodesk Fusion (Fusion 360) for parametric parts, assemblies, load paths, transmission selection, lightweight design, CNC and FDM reviews, validation and CAD handoffs. 用于 Fusion 项目与版本管理、参数化建模、结构方案与传力路径、传动机构选型、轻量化设计、CNC 可加工性、FDM 打印设计、装配验证、文件导入导出，以及与 Blender、SOLIDWORKS、Inventor、FreeCAD、PrusaSlicer、AutoCAD、Mastercam 的协作。
---

# FormFusion · Autodesk Fusion 工程设计

用用户的语言说明设计意图、实际结果和未验证项。工具可能带客户端前缀，按功能与输入定义匹配。没有 MCP 时可以交付设计建议或批任务草案，不声称已操作 Fusion。

以 Fusion 为主设计环境。先确定交付目标、模型来源和负责修改的主文件。涉及外部软件时，读[跨软件协作](references/interoperability.md)，按任务选择文件交接或调用已连接的工具。分别报告 Fusion 验证、外部执行和反馈回验的结果。

## 机构方案与改型

- 机构选型或结构改版先读[结构设计](references/structural-design.md)。按需求优先级和工况追踪载荷到支座，确定必须保留的接口、允许的变形和验收方法。
- 涉及齿轮、链、带、丝杠、绳驱动或联轴器时读[传动机构](references/transmission.md)。把传动比、轴距、支承、轴向限位和张紧空间一起落实到装配。
- 要减重、开窗、改筋或降低关节负担时读[轻量化](references/lightweighting.md)。先比较机构简化与质量分布，再按受力分区去料。用同一工况比较改前改后。

方案阶段可用 `fusion_mechanics.check` 离线复算参考中的数值示例。工具不可用时按文中公式估算并注明假设。区分理论值、Fusion 实测、仿真和试验结果。几何检查不能证明承载能力。

## 设计架构与零件归属

工程装配、物料核对、批量改参或运动验证先读[工程装配工作流](references/engineering-workflow.md)。用 `fusion_design_plan` 规划独立定义与采购边界。批任务先做严格预检，读回实际结果，按 `fusion_component_audit` 核对 BOM。只对选定的装配接口做运动和干涉检查。

涉及试制、实机可行性、可制造性或交付验收时，按[工程装配工作流](references/engineering-workflow.md)中的「七项工程验收」记录证据。在 `fusion_design_plan.check` 或 `fusion_component_audit.inspect` 中传 `production=true`，分别报告物料匹配、几何健康和 `acceptance.status`。出现失效或证据不足时，列出具体接口、计算假设与复测条件，保留原件和已验证基线。

新建或改型先读[架构选型](references/design-architecture.md)。先列独立制造、采购、替换、运动和 BOM 边界，再用 `fusion_design_intent.plan` 评估 Part、Hybrid 或分布式装配。已有文档先用 `fusion_design_audit.inspect` 只读检查。多实体项逐一分类，不自动拆件或转换文档。

多件联动时按[参数骨架](references/skeleton-modeling.md)整理轴距、接口、间隙和运动包络。按[抗变更顺序](references/resilient-modeling.md)建模。Hybrid 先建并命名组件，在界面激活它，工具调用显式指定 component。根层只保留约定的公共几何。

有外部引用或物料统计时读[分布式装配](references/distributed-assembly.md)。按[装配关系](references/assembly-relationships.md)区分随父级固定、空间固定、刚性组、关节、约束和运动关联，复核剩余自由度。需要界面操作的步骤单独说明。

## 建模流程

1. 调用 `fusion_status` 和 `fusion_capabilities`，确认当前可用的操作和后端。根据目标工具的 action 和 params 定义调用。在精简模式下用 `fusion_call`。仅在需要时查询详细操作说明。
2. 区分新建和修改。新建默认独立未保存文档、毫米和度。修改先读取 `fusion_inspect`、参数与时间线，记录文档标识和变更前快照。写入携带当前 document_id。已有模型的直接建模模式、外部引用或用户选择可能改变可行方案。
3. 确定基准和会随尺寸变化保持不变的关系。先看功能、载荷方向、材料和制造方式。制造方式未知时保留通用参数，标记待确认项。只追问会改变设计功能的缺失条件。用用户参数和表达式驱动草图尺寸及特征，命名关键特征。数字坐标只定义初始位置。优先草图约束，避免靠固定所有图元消除自由度。
4. 已确定工艺时，按需读 [CNC](references/manufacturing.md) 或 [FDM](references/3d-printing.md)。用 `fusion_dfm.check` 评审候选尺寸，或把同一输入放入 `fusion_batch` 的 `review`。先用 check 查看依赖、预计几何和风险。只在用户指定平台时选用供应商规则。保持功能尺寸，提出修改前说明影响。
5. 在所属组件中创建特征。选择前复核实体、几何特征和预期数量。修改拓扑、切换后端或重连后重查引用。不要将原生 MCP 整数 Token 当作 Bridge 的字符串引用。
6. 读回关键尺寸、约束、实体数量和特征健康状态。改参后用 `fusion_dfm.inspect` 将 `$参数名` 绑定到文档，再用实测几何复核。标准四孔板用 `fusion_plate.verify`。按要求检查装配或干涉。可用时配合等轴测和正交截图。报告测量值及单位，区分通过、失败和未检查。只按请求保存或导出，保留已有文件。

7. 对可复用设计按[改参验收](references/design-robustness.md)声明响应量与不变量。先用 `fusion_design_audit.check` 审查配方。隔离测试用 `fusion_robustness_test`，核对改后尺寸和恢复结果。有时间线异常先排查最早失败项。

## 跨会话与恢复

- 后台任务只允许控制会话取消。重连后仅在用户明确要求接管时使用单次 takeover_token。不要公开令牌。取消请求发出后核对任务状态和实际设计。
- 结果为 unknown 或 partial 时，先检查已完成步骤和实际模型。not_started 只说明当前请求未开始。已有 snapshot_id 可离线读取，指定 before 和 after 可离线比较。
- 大型装配优先按采购料号停止展开。先查 bom 能力，scoped 可用时再限制子装配路径或深度，核对是否有截断，汇总完整分页后再评审数量。

## 按需阅读

- 查看 Hub、项目、文件夹、文件版本，或打开、导入、保存设计时先读[桌面数据与文件](references/desktop-data.md)。优先复用已登录的 Fusion 桌面端。
- 新建与编辑参见 [设计意图](references/design-intent.md)、[参数化](references/parametric-design.md)、[草图](references/sketch-constraints.md)。
- 几何和装配参见 [实体](references/solid-modeling.md)、[曲面](references/surface-modeling.md)、[机械结构](references/mechanical-design.md)、[装配](references/assembly.md)。
- 工艺参见 [公差](references/tolerances.md)、[材料](references/materials.md)、[制造](references/manufacturing.md)、[打印](references/3d-printing.md)。
- 验收和故障参见 [检查](references/model-validation.md)、[恢复](references/error-recovery.md)、[API](references/fusion-api.md)。
- 四孔板从 [安装板任务](examples/mounting-plate.json) 读取，按需求调整参数后把对象作为 fusion_batch 的 params。其他任务通过 fusion_knowledge 查询 examples。

批处理部分失败时读取已完成步骤，先检查当前模型，避免重复提交整批。没有明确授权时不要删除、覆盖、云端保存或改变已有设计类型。
