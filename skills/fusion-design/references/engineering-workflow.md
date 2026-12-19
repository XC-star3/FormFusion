# 工程装配交付与验收

## 计划和边界

先用 `fusion_design_plan.check` 把零件、采购总成、复用数量和关节端点整理成计划。每个 id 表示一个装配位置或一组同位同类件，parent 指向上级 assembly。数量沿父级相乘。相同零件在不同模块中用不同 id 和同一 part_number。骨架不计入物料。先按 build_order 建立骨架和零件，再组合子装配。下面是两套相同支架的最小示例。

```json
{"parts":[{"id":"Pair","kind":"assembly","quantity":2},{"id":"Plate","kind":"make","parent":"Pair","part_number":"P01"},{"id":"Motor","kind":"buy","parent":"Pair","part_number":"Motor-A"},{"id":"Screw","kind":"fastener","parent":"Pair","part_number":"M4x12","quantity":4}],"parameters":{"shaft_pitch":80,"half_pitch":"shaft_pitch / 2"},"production":true}
```

结果应为两块支板、两台电机和八颗螺钉。买件未指定 file_id 时先核对来源。`fusion_component_audit.inspect` 接受同一份计划与目标 document_id，按计划的采购边界核对料号、数量、同号多定义、非叶层实体、根层关节名称和健康状态。第三方总成按约定的采购单元计数。对明确免检的外购件，干涉输入只传需要检查的自制件路径。用 `fusion_assembly_place.clearance` 核对外部接口，零距离需结合安装意图判断。检查同名关节的端点、轴向和范围，名字匹配无法证明运动正确。

## 生成与局部排错

大型装配先用 `fusion_assembly_overview.get` 读取实例数、根实体数、关节名、时间线和约束状态。实例数包含所有层级，不能当作采购数量。需要修改的对象再用 `fusion_inspect.summary` 指定 sections 或按路径读取。旧版加载项未提供 assembly_overview 标记时，云端大装配优先仅查询目标分区和 `fusion_validate.check`。修改后重新读取，避免复用旧状态。

1. 云端操作只在目标和权限明确时使用。`fusion_project_asset.new_folder` 在指定父目录创建新目录，`copy` 向目标目录复制源设计。先核对源版本和同名冲突。每次保存后重新查询文件，等待 complete 和版本号确认。异步提交后短暂的 ID 不可用应重读状态，切勿直接再提交。`close_clean` 要求当前文档与文件 ID 均吻合且已保存、同步完成、无改动。
2. 用 `fusion_parameter_group.create` 建立一组新参数。每项写 value、unit、comment、favorite。按依赖排序后统一显式重算。不要用此操作覆盖已有参数。优先以 `fusion_round_stock.create` 或 `fusion_plate.create` 生成命名可编辑特征。前者在空组件中沿 +Z 建轴、套筒或含阵列孔的法兰。
3. 批任务先 check。工程交付建议 `strict=true`，检查 blockers。共享骨架或加工工具体等例外须逐步写明原因，设计类型冲突必须更正。`fusion_sketch_solver.get` 返回未约束实体及水平、垂直候选。核实自由度意图后再 constrain，一次添加一个关系。不要仅凭近似方向自动锁定设计。`fusion_timeline_audit.get` 定位最早异常，健康区段可按连续索引 group，之后重新读取索引。
4. 沿 `fusion_dependency_graph.inspect` 检查目标参数的下游特征。已确认正确表达式时，`fusion_repair.parameter` 传用户参数名、现有 expected_expression 与替换值 value。只修一个已核实的参数。若重算、健康或约束检查失败，检查恢复结果；连接中断或状态未知先核实当前文件。重新测量关键尺寸与配合。
5. 用 `fusion_assembly_place.insert` 关联插入同项目文件。先绕固定 X、Y、Z 轴按度旋转，再按 mm 平移。核对包围盒、原点及安装轴。固定组内零件可随父级固定，运动件保留所需自由度。已定位的关节可用 `point="first_origin"`，前提是第一个实例的原点就是运动中心。
6. `fusion_motion_sweep.run` 先读取驱动关节限位，按离散值采样并回读，可用 watch 同时读联动关节。旋转用度，滑动用 mm。镜像安装会改变局部轴方向。用 gap 指定两块指垫的叶级路径，用 expected_gap_mm 给出逐点净距，避免关节读数正确但开口错误。检查每个样本、是否检查干涉、碰撞数量和 restored。未选目标时不作碰撞判断，采样点之间仍有风险。
7. `fusion_visual_review.capture` 选择 1–4 个同尺寸视图。可用 focus 对准目标，hide 隐藏实例，fade 淡化本地实体，plane 与 offset_mm 做临时剖视。检查 restore_errors。修改显示属性或创建临时剖面可能使文档出现未保存标记。验收以几何实测为准。

## 平行连杆夹爪示例

先看驱动关节类型。A5 R2 的 `Grip` 是转动关节，连杆有效长度为 80 mm，闭合净距为零。两侧对称开合，预期净距为 `2 × 80 mm × sin(θ)`。计算时将角度换为弧度。回读实际角度并独立测量两块指垫间距。30° 对应 80 mm，48.6° 对应约 120.018 mm。若有硬性上限，按允许公差另行核对，不直接将结果取整判为合格。

## 七项工程验收

先明确评审对象、版本、工作姿态和载荷。试制设计传 `production=true`，以 `acceptance` 数组记录下表 26 个检查点。每个检查点用一条记录汇总同类接口，任何关键接口未通过，该项都不能报通过。遗漏项自动记为 `unverified`。未获得证据时不得根据外观推断。

| 类别 | 检查点 | 证据要求 |
|---|---|---|
| 功能 | input、transmission、output | 指明执行器、动力传递路径和输出动作，分别检查同步与动力来源 |
| 结构 | load_path、location、retention、locking | 检查载荷如何到达支座。逐个接口说明基准、紧固、防拔、防转与防松方法。随父级固定不提供实物紧固 |
| DFM | process、machining_access、wall_and_depth、fits | 核对材料与加工方法、装夹和刀具入口、剩余壁厚、有效牙深、极限配合及首件检验方法 |
| DFA | sequence、tool_access、service_access | 验证装入次序、工具包络、紧固操作和逆向拆卸。相邻面贴合不足以证明能锁紧 |
| 运动 | physical_coupling、travel、clearance | 核对实体传动能否产生联动、限位与净距是否符合要求。区分离散采样、连续轨迹与实物试验 |
| 性能 | self_weight、payload、drive_capacity、stiffness、strength | 使用实际材料、质量、重心和负载力臂。明确额定工况、占空比、制动、强度及挠度依据。区分峰值、额定转动和额定堵转扭矩 |
| CAD | ownership、timeline、constraints、rebuild | 核对组件与物料归属、时间线、草图和设计自由度、改参响应与恢复。分开记录零件和跨文件总装测试 |

输入示例见下方。数值与上下限须同单位。实测、设计值、估算和仿真分别标注来源。没有指定公差时记录偏差，不自行设合格区间。

```json
{"parts":[{"id":"Drive","kind":"buy"},{"id":"Link","kind":"make"}],"production":true,"acceptance":[{"check":"drive_capacity","status":"fail","source":"示例静力矩计算与驱动手册","detail":"水平闭爪空载，单位为 N·m","measured":41.37,"maximum":20,"unit":"N·m"},{"check":"strength","status":"unverified","source":"当前设计评审","detail":"缺少材料许用值与荷载组合"}]}
```

每条记录包含 check、status、source 和 detail。状态为 pass、fail、unverified 或 not_applicable。排除项需写明适用范围和理由。数值字段 measured、unit 与 minimum 或 maximum 一同传入。超界自动判失败，落在界内不会自动提升证据不足的项目。检查 `failed` 及 `incomplete`，同组可同时存在失败和待验证项。结果基于所提交的证据，不能代替加工或实物验证。若线上物料或健康检查失败，CAD 类一并失败。

## 交付记录

记录工程目录与版本、BOM 计划及差异、源件更新状态、关节极位与测量结果、参数扰动及恢复、视图和导出再导入结果。审查源件版本时向 `fusion_design_audit.inspect` 传 `versions=true`，未查询时不得声称全部为最新。分清单零件改参、同文件关联、跨文件更新和真正的工程验算。对未建立的关联和未试验的载荷明确标注。
