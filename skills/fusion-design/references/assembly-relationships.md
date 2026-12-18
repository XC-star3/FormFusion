# 按自由度建立装配关系

先列每个模块相对父级应保留的平移与转动。以机架为基准，分别选择定位、锁定和传动关系。每增加一项就复核剩余自由度，避免多个关系约束同一自由度。

| 场景 | 处理 |
|---|---|
| 随父级运动的底板 | `fusion_occurrence.ground_to_parent`，传 grounded 布尔值。`ground` 对应固定在空间中的 Pin，慎用于运动子装配 |
| 已经定位且相对静止的一组零件 | `fusion_rigid_group.create`，默认不含子件。轴承内外圈、转子与定子等需相对运动的部件不可整组锁死 |
| 仍需对位 | 在界面用 Joint 选取孔心、轴端等联接原点并检查翻转 |
| 已定位且有明确运动副 | `fusion_joint.create` 创建 As-Built Joint，设置关节轴、零位与 `fusion_motion.limits` |
| 需要分步贴合、居中、相切或限角 | `fusion_assembly_constraint.plan` 整理几何选择，在 Fusion 的 Constrain Components 执行。检查与 Joint 的重复限制 |

用 `fusion_motion_link.create` 关联两个转动或滑动关节。每个值取正，转动用度，滑动用 mm。20 齿主动轮带 40 齿外啮合从动轮，输入 360° 对应输出 180°，两轴正向一致时 reverse 为 true。丝杠转一圈对应一个导程，核对旋向。运动关联只描述位移关系，不能验证力矩、齿面接触或间隙。

安装偏移只表达初始位姿。避免依靠重复 Move 和 Capture Position 拼装。记录初值，在许可范围内检查零位、中间位、极限位、潜在干涉位及线缆包络，结束恢复初值。动前动后检查机架稳定、目标自由度和相邻部件净距。
