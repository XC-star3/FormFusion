# 验收与复核

需要节省上下文时，按 group=review 查能力，按 sections 读取时间线和实体。改孔前对目标文档调用 fusion_snapshot.take，设置 measure=true。改参后用 fusion_compare.delta 对照 before，检查 changed_sections、uncompared、health 及 affected_features。批任务给出的 workflow_feature_hints 仅为候选。确认圆柱面的轴线位置和邻接面再认定是孔，外圆角也可能具有相同半径。

需要视觉复核时给前快照指定 view，比较时再开 images。尺寸以测量为准。缺少改前观测时如实标记，不能用当前状态补造。

机构复核按[工况](structural-design.md)列出预期、实际和未测项。对照[传动](transmission.md)的理论轴距和行程测量模型。做[轻量化](lightweighting.md)前另存质量、质心和刚度依据，不能只从快照推断。增加减重槽后，按实际净体积、孔位、剩余筋宽与底厚验收，停用标准四孔板体积公式。

检查文档标识、实体数量、时间线 health、underconstrained 和关键尺寸。健康的时间线也可能存在欠约束草图。修改尺寸后再测量，不能只读取参数表。
四孔圆角板理论体积为 (长×宽−(4−π)×角半径²−π×孔径²)×厚度，适用于四个完整等径通孔且互不重叠。用 geometry.faces 检查圆柱半径和轴线位置，以距边尺寸验收。截图裁切时先 fit，改用与视图相符的宽高比并复查。
