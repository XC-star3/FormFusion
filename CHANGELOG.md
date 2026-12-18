# FormFusion 更新记录

## 0.6.0 · 2026-12-18

- **工程设计**　将《结构设计的思维逻辑》《传动机构简述》《轻量化设计指南》整理为[三个工程主题](NOTICE.md#design-review-references)。`fusion_mechanics.check` 离线计算直齿轮、链轮、同步带、丝杠和矩形截面，比较质量、重力矩与刚度。
- **意图与骨架**　按零件边界、复用、协作和 BOM 选择 Part、Hybrid 或分布式装配。新增参数骨架、关联投影与派生。批任务预检列出组件归属、跨件引用和特征顺序风险。
- **装配**　新增外部引用管理、紧固件文件放置、随父级固定、刚性组、运动关联和按组件定义汇总的 BOM。在位编辑提供上下文读取，装配约束提供操作计划，实际编辑与约束在 Fusion 界面完成。
- **验收**　只读审查多实体、层级、参数、欠约束和时间线。通过新建未保存文档进行改参、测量和恢复验证。新增六篇建模与验收指引。见[接口与边界](docs/tools.md#意图骨架与装配验收)和[测试记录](docs/test-report.md)。
- **升级**　standard 62 个工具，full 63 个，compact 6 个入口。重新加载 Bridge 0.6.0 并重启 MCP 会话以启用全部新增操作。离线计算和计划无需启动 Fusion。

## 0.5.0 · 2026-12-17

新增参数依赖排序、循环检测、跨单位更新、安装板圆角余量预检与几何复核。`fusion_dfm` 支持离线、实时参数和批任务工艺评审。更新全约束法兰、外壳、转轴装配示例与 CNC、FDM、材料、公差、故障恢复 Skill。兼容 Bridge 0.4.0。

## 0.4.0 · 2026-12-17

按组或单工具获取 Schema，按需读取模型分区。新增参数归属、圆柱面测量、增量比较和成对截图。保留原有整组 diff 和无图模式。

## 0.3.0 · 2026-12-17

复用 Bridge HTTP 连接，按引用依赖、操作个数和主线程时间预算分段。安装板的孔点与尺寸也参与分段。记录最后确认步骤，取消、失败和结果未知时不重放写入。新增[安装板性能测试](tests/fusion/benchmark.py)。

## 项目命名与文档 · 2026-12-16

Fusion Design MCP 更名为 **FormFusion**，以 Autodesk Fusion 为主设计环境，支持[跨软件协作](README.md#跨软件协作)。[FormWeave（形织）](docs/roadmap.md#formweave) 保留为多种 CAD 均可主导设计的通用项目构想。中英文说明统一到 [README](README.md)，现有工具名、Skill 标识和配置路径保持兼容。

## 0.2.0 · 2026-12-16

新增七个桌面数据工具，覆盖 Hub、项目、目录、文件与版本查询、本地 STEP/STP/F3D 导入和显式保存。新增桌面项目 ID 核对、目录分页、保存目标检查、只读实机测试及 Skill 数据指南。更新中文 README、英文说明和插件版本诊断。Fusion Data MCP 仍为可选连接。

## 0.1.0 · 2026-12-15

Initial Windows implementation of the local MCP service, native adapter, Python Bridge, portable engineering Skill, task examples, client configuration and validation scripts.
