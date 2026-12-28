# FormFusion 发展路线

**简体中文** · [English](#english) · [项目首页](../README.md) · [实测报告](test-report.md)

**FormFusion 的目标是成为 Autodesk Fusion 生态中功能最完整、工程设计能力最强、AI 兼容性最好的 MCP + Skill 系统。**

FormFusion 以 Fusion 为主设计环境。项目范围既包括 Fusion 原生建模，也包括接收外部设计、向专业工具交付模型，以及把反馈落实到 Fusion 主模型。

已提交版本为 **v0.8.0**，当前候选版为 **v0.8.1**。详见[更新记录](../CHANGELOG.md)。后续计划按验收结果推进，版本号暂定。

## 如何衡量进展

| 目标 | 具体做法 | 验收依据 |
|---|---|---|
| 功能完整 | 优先使用 Autodesk 桌面 MCP，通过 Bridge 补充 Fusion API 操作，覆盖数据面板、零件、装配、验证和交付 | 按 Fusion 版本记录每个动作的可用后端、实机结果、失败条件和替代操作 |
| 工程设计能力强 | 将设计意图写入参数、约束和特征关系。让 Skill 指导选基准、改尺寸、检查装配和恢复失败步骤 | 修改关键参数后重新计算，核对尺寸、孔位、体积、约束、干涉和时间线健康状态 |
| AI 兼容性好 | 保持标准 MCP 和可独立加载的 Skill，支持纯文本、视觉及不同上下文容量的客户端 | 用两个不同的实际 AI 客户端接续同一设计，分别公布真实客户端、SDK 协议和模板测试结果 |

## FormFusion 里程碑

| 阶段 | 交付重点 | 完成条件 |
|---|---|---|
| v0.3.0 已交付 | 连接复用与 Bridge 分段批处理 | 同一模型对比逐步调用、复用连接、插件内分段执行。界面保持响应，取消或失败时能定位最后完成的步骤 |
| v0.4.0 已交付 | 增量状态、视觉反馈和按需加载工具 | 修改一个孔径后，返回变化的参数、受影响的特征和实测结果。可选同视角前后截图，纯文本客户端也能验收 |
| v0.5.0 已交付 | 参数化建模与工程设计增强。增加 CNC 与 FDM 预检、改参验证和 Skill 工艺指导 | 对安装板、法兰、外壳和转轴装配进行改参回归，记录约束、几何、运动及导出结果 |
| v0.6.0 已交付 | 意图驱动设计、参数骨架、分布式装配、结构设计、传动与轻量化 | 离线复算机构案例，审查组件归属，在隔离文档实测骨架与改参恢复。新增装配接口的实机覆盖见[测试报告](test-report.md) |
| v0.7.0 已交付 | 装配计划、严格归属、受控修复、姿态采样、多视图和源端分区读取 | [独立机械臂工程](test-report.md#a5-review)验证外部实例复用、原生特征、关节及 BOM |
| v0.8.0 已交付 | 实机基础测试、版本诊断、参数化安装板回归、性能门槛和故障路径 | [实机记录](test-report.md#perf-080)覆盖四孔板、改参恢复及 120 实例阵列。R3 机械臂重画完成后另行验收 |
| v0.8.1 候选版 | 任务控制、离线快照、超时语义、范围 BOM 与工具定义精简 | [兼容性复测](test-report.md#perf-081)已完成，待同版 Bridge 验证和耗时复核 |
| 后续 · 跨软件协作 | 围绕同一版 Fusion 设计组织文件交接，按需对接外部 Skill 或 MCP | 逐项记录 Fusion 导出、接收端读取、下游结果和反馈回验，标出未验证的环节 |
| 后续 · 多客户端接续 | 将写入绑定到会话与目标文档，重连后重新识别目标 | 客户端 A 建模、B 修改、A 复核。竞争写入、断线和人工切换文档时不误写、不重复提交 |

### 首轮性能验证

以[参数化四孔安装板](../skills/fusion-design/examples/mounting-plate.json)为固定任务，在相同硬件、Fusion 版本和视口设置下对比三组实现。冷启动与热连接分别统计请求次数、端到端耗时中位数与 P95、返回字节数和失败率。拆分连接、主线程排队、建模重算和截图编码耗时，单独记录模型推理时间。

每组先核对孔心、体积、草图约束和时间线，再测试取消、断线及切换文档。写入超时后先检查真实模型，禁止自动重放。评估增量响应时，对照完整状态检查漏报。先用数据判断连接复用的效果，再决定是否需要独立持久通道。

[DSH × Blender](https://github.com/sixtysevenlf/dsh-blender-plugin) 是[第三个设计参考](../NOTICE.md)。本项目借鉴其本机通信、会话管理、视口观察和结果验收思路。使用 FormFusion 无需安装 DSH 或 Blender。性能结论只采用 Fusion 实测数据。

## 跨软件协作

参照 [fusion360-expert 第 11 节](https://github.com/theneoai/awesome-skills/tree/main/skills/tool/cad/fusion360-expert) 的分工，按交付物选择协作软件。**只要 Fusion 负责主设计、集成或工程验收，这条工作流就属于 FormFusion。** 例如，供应商可以在 SOLIDWORKS 中维护零件源文件，FormFusion 在 Fusion 中维护整机装配和接口基准。

| 路径 | 当前 Fusion 侧能力 | 后续联合验收 |
|---|---|---|
| SOLIDWORKS、Inventor、FreeCAD ↔ Fusion | STEP 导出、STEP/STP 导入新文档 | 对照版本、实体数量、孔位、体积和配合界面。回传件单独检查，避免覆盖主设计 |
| Fusion → Blender | 导出 STL 网格 | 校验比例、坐标轴及朝向，取得对应版本的渲染图 |
| Fusion → PrusaSlicer | 导出 3MF 或 STL | 检查外形尺寸、摆放方向与预览，记录需回到 Fusion 修改的结构 |
| Fusion → AutoCAD | 导出指定草图 DXF | 比较单位、轮廓闭合性、孔径和中心距，标注工程图完成情况 |
| Fusion → Mastercam | 交付 STEP 几何及基准说明 | 由接收端确认几何版本和工艺验证状态，分别记录文件与工艺结果 |

先用[协作指引](../skills/fusion-design/references/interoperability.md)统一版本、单位和验收记录，再针对实际安装的外部工具验证文件交接。对已提供 MCP 的软件，可由同一 AI 客户端调用不同服务串联步骤。验证通过后再公布具体软件版本、所需工具和可自动执行的动作。当前版本未内置上述外部软件的控制器。

首个验收案例采用[四孔安装板](../skills/fusion-design/examples/mounting-plate.json)。Fusion 导出长 120 mm、孔边距 10 mm 的安装板后，接收端应测得横向孔距 100 mm。将 Fusion 主模型长度改为 160 mm 后重新交付，接收端应测得 140 mm，并确认旧版仍可追溯。这些数值是验收预期，尚未在外部软件实测。

## FormWeave

**FormWeave（形织）** 是独立的通用 CAD 项目构想，探索 MCP、Skill 和可选 CLI。它关注让不同 CAD 软件都能独立创建和维护主模型，包括通用设计表示、原生建模适配器和跨平台任务调度。

以安装板为例，在 Fusion 中建模、交给 FreeCAD 检查并将反馈带回 Fusion，属于 FormFusion。让同一份设计定义分别在 Fusion 和 FreeCAD 内生成可独立改参的原生特征树，属于 FormWeave 的探索方向。

## English

[返回中文](#formfusion-发展路线) · [Project overview](../README.md#english) · [Test report](test-report.md)

**FormFusion aims to offer the most complete feature set, strongest engineering design capabilities and broadest AI compatibility of any MCP + Skill system in the Autodesk Fusion ecosystem.**

The [latest committed version](../CHANGELOG.md) is **v0.8.0**. The **v0.8.1** candidate adds task handoff, local snapshot access and scoped BOM reads. See [pending checks](test-report.md#perf-081). Future milestones are proposals. Track coverage by Fusion version and backend, verify editable design intent after parameter changes, and distinguish live AI clients from SDK and configuration tests.

| Stage | Acceptance criteria |
|---|---|
| v0.3.0 · Delivered · Communication and batching | Compare per-step calls, connection reuse and bounded batches in Bridge. Keep Fusion responsive and report completed steps on failure or cancellation. |
| v0.4.0 · Delivered · Feedback and tool discovery | After a hole diameter change, return parameter differences, affected features and measurements. Offer matching viewport captures on demand and let text-only clients verify the result. |
| v0.5.0 · Delivered · Parametric design and engineering | Rebuild a plate, flange, enclosure and shaft assembly after edits. Check constraints, dimensions, interference, motion, timeline health and exports. Extend the Skill with methods for diagnosis and recovery. |
| v0.6.0 · Delivered · Design intent and engineering review | Compare transmissions, sections and mass changes. Audit ownership, create a skeleton, manage linked assemblies and verify parameter changes in isolation. See [test coverage](test-report.md) for desktop limits. |
| v0.7.0 · Delivered · Assembly and verification | [Desktop tests](test-report.md#a5-review) cover source-side filtering, parametric features, linked components, motion samples, BOM reconciliation and visual review on a separate arm design. |
| v0.8.0 · Delivered · Fusion smoke and performance gates | [Desktop results](test-report.md#perf-080) cover strict preflight, rebuilds and restoration, compact reads, snapshots, captures, exports and failure paths. The R3 arm redesign remains a separate acceptance milestone. |
| Cross-application collaboration | Track the Fusion revision, exported artifact, receiving application checks and feedback applied to the design. Report unverified steps explicitly. |
| Client handoff | Have one AI client create a design, another edit it and the first verify it. Check session and document identity across conflicting writes, reconnects and manual document changes. |

Benchmark the [mounting plate](../skills/fusion-design/examples/mounting-plate.json) on the same hardware, Fusion version and viewport settings. Report cold and warm runs, round trips, median and P95 latency, response size and failure rate. Separate connection, main-thread queueing, recompute, screenshot encoding and model inference costs. Validate geometry and recovery before comparing speed. Check incremental results against full state for omissions. [DSH × Blender](https://github.com/sixtysevenlf/dsh-blender-plugin) informs the communication, session and visual verification experiments. It is an optional design reference. Only Fusion benchmarks count toward these milestones.

### Fusion-led collaboration

FormFusion covers workflows where Fusion owns the design, integrates supplier parts or verifies engineering requirements. Examples include STEP exchange with SOLIDWORKS, Inventor and FreeCAD, STL visualization in Blender, 3MF or STL slicing in PrusaSlicer, sketch DXF drafting in AutoCAD and STEP handoff to Mastercam. A supplier may retain ownership of its own native part.

Start with versioned file exchange, verify each receiving application, then test coordination through separately connected tools where available. FormFusion provides the Fusion side and Skill guidance. The proposed plate benchmark checks that horizontal hole spacing changes from 100 mm to 140 mm when length increases from 120 mm to 160 mm and both margins remain 10 mm. These are expected values awaiting downstream verification.

### FormWeave vision

FormWeave is a separate proposal for a general CAD platform with MCP, Skills and a possible CLI. It explores application-independent design definitions, native modeling adapters and scheduling. Sending a Fusion plate to FreeCAD for review belongs to FormFusion. Building independently editable native feature trees in both systems from one shared definition is a FormWeave research goal.
