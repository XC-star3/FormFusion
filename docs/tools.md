# FormFusion 工具与示例

[项目首页](../README.md) · [示例任务](#示例任务) · [接口索引](#接口索引) · [兼容性与实测](test-report.md)

所有客户端通过 MCP tools/list 查询输入。工具名采用 fusion_ 前缀。standard 为 75 个工具，full 额外提供受限的 fusion_native 及更多字段说明。compact 保留状态、能力、知识、批任务、任务管理和 fusion_call。精简模式下调用 fusion_call 时增加 tool 字段，例如 "inspect"。

## 单步调用

```json
{"name":"fusion_status","arguments":{}}
```

```json
{"name":"fusion_parameters","arguments":{"action":"set","document_id":"<从状态原样复制>","params":{"name":"plate_length","value":160,"unit":"mm"}}}
```

先读取 fusion_capabilities，params.tool 可限定工具。via 为空表示当前没有匹配实现。有多个后端时根据输入选择，实际结果的 backend 指明来源。返回结构为 ok、backend 和 result，发生错误时检查 isError、error、outcome 或任务的 state。截图另有 MCP ImageContent。不要在不同会话间重用原生整数引用。

- 长度默认 mm，角度默认 deg。参数值可用数值、带单位字符串或 Fusion 表达式。Bridge 的 internal_value 使用 Fusion 内部单位。
- XY、XZ、YZ、X、Y、Z、origin 分别表示组件的基准面、轴和原点。组件参数 component 使用完整实例路径。默认操作根组件。
- 引用使用唯一名称或 Bridge 的实体 token。参数 entities 可接受引用列表，部分操作也支持几何选择器。例子为 `{"body":"Block","entity":"edge","filter":{"geometry":"line","parallel_to":"Z","length":"8 mm"},"expected_count":4}`。默认预期一个匹配。near 是模型坐标中的点，normal 是单位方向，area_mm2 表示面积。
- 草图用 describe 获取 points、curves 与 profiles。Bridge 中 extrude 的 sketch 是草图标识，index 是轮廓序号。原生支持该能力时 sketch 也可传入原生轮廓的整数 token。operation_type 选 new、join、cut、intersect。涉及多个相交实体的切除明确给出 participants。
- 通过 joint.create 建立已定位装配关节，first 和 second 是实例路径。kind 为 rigid、revolute、slider、cylindrical、pin_slot、planar 或 ball。运动控制适用于提供 rotation 或 slide 通道的关节。
- 导出写本地绝对路径，父目录需存在。首次保存用 fusion_save.save_as 指定新名称和目标文件夹或项目根目录。仅在用户明确要求后执行保存。

## 按需发现和增量验收

`fusion_capabilities.list` 按 `tool` 或 `group` 筛选。分组为 data、sketch、solid、assembly、review 和 system。筛选时设 `detail=true` 只附上选中工具的 FormFusion Schema。无筛选时 detail 返回官方原始 Schema。`fusion_inspect.summary` 和 `fusion_snapshot.get` 可用 `sections` 只取需要的内容。

```json
{"name":"fusion_snapshot","arguments":{"action":"take","document_id":"<当前文档>","params":{"measure":true,"view":"top","width":800,"height":600}}}
```

修改目标参数后，引用上一步的 snapshot_id。省略 after 时读取实时模型，也可指定同一文档的第二份快照。

```json
{"name":"fusion_compare","arguments":{"action":"delta","document_id":"<当前文档>","params":{"before":"<快照 ID>","sections":["parameters","measurements","bodies"],"images":true}}}
```

- 不要图像时省略 view 和 images。指定 view 会调整视口并将 PNG 存入本机 views 目录，要求 document_id。images 按前后顺序返回两张相同方向与像素尺寸的 PNG。Fusion 自动适配视野，外形改变时缩放可能不同。
- measure 读取根组件圆柱面，包含通孔、外圆角和轴。比较时消去相同项，根据位置和邻接关系复核用途。其他组件请按路径单独查询。
- delta 忽略 token，按名称、组件路径或时间线索引匹配，重名时回退到列表位置。changed_sections 保留完整变更范围，uncompared 标明缺失的观测。diff 继续返回整组前后数据。
- affected_features 取自已变化的模型参数所属对象。owner_mapping 表示返回的归属信息是否齐全。workflow_feature_hints 来自最近批任务中声明的参数关系，名称在时间线唯一时才显示。改名或手动解绑后要重新检查。

## 桌面项目与文件

[桌面数据操作指南](../skills/fusion-design/references/desktop-data.md)说明了 ID、范围和权限。目录输入二选一，使用 folder_id，或 project_id 加可选 hub_id。列表按 next_start 翻页，limit 默认 25，最大 100。files.search 的原生结果只代表搜索样本，带 folder_id 时只查询当前目录。七个数据工具禁止在批处理中调用。save 和 save_as 均需当前 document_id，首次保存指定名称及目标，submitted 不保证云端同步完成。

## 批处理

fusion_batch 的 params 直接使用示例 JSON 内容。action=check 离线校验引用、排列参数依赖、拒绝循环，并返回可求值安装板的预期体积、孔心及边缘余量。需要 Fusion 求值的尺寸会标为 deferred。其他几何仍需实机验证。action=run 默认在独立新文档执行，指定 document_id 才会向已有文档写入。要在同一文档建多个零件使用 intent=hybrid。批处理依赖 Bridge，以保持引用稳定。

```json
{
  "version":"1.0",
  "units":"mm",
  "parameters":{"edge":10},
  "steps":[
    {"id":"cube","operation":"create_plate","length":"$edge","width":"$edge","thickness":"$edge"},
    {"operation":"measure.volume","entities":["@cube.token"]}
  ]
}
```

units 指批任务中用户参数的默认单位，普通步骤坐标仍按 mm 处理。复合板件接受正长度数值、带单位长度或已存在的长度参数名。以 @步骤名.字段.序号 引用结果。步骤上限 100。background=true 返回 task_id，通过 fusion_task.get 查询。取消只阻止尚未执行的步骤。遇到 partial、unknown 时检查 done、step、document_id、实际时间线及几何。已有设计的批任务及关键修改会记录本地检查快照。快照不能复原设计。

## 工程装配与自主验证

完整步骤和边界见[工程装配工作流](../skills/fusion-design/references/engineering-workflow.md)。以下新增工具均为独立调用。离线 check 无需 Fusion。实时审查、修改和截图应携带当前 document_id，创建目录和复制文件按明确的云端 ID 定位。只有显式授权时才提交云端写入。

```json
{"name":"fusion_design_plan","arguments":{"action":"check","params":{"production":true,"parts":[{"id":"Joint","kind":"assembly","quantity":2},{"id":"Side","kind":"make","parent":"Joint","quantity":2,"part_number":"P01"},{"id":"Drive","kind":"buy","parent":"Joint","part_number":"M01"}]}}}
```

把同一计划交给 `fusion_component_audit.inspect` 检查实物数量和归属。这里预期四块侧板和两台驱动器。buy 和 fastener 按明确的采购料号停止展开。`joints` 的每项填写 name、first、second 和 kind，前两端为计划中的节点 ID。线上核对根层关节名称，仍要检查轴向和运动范围。`fusion_dependency_graph.check` 分析声明的参数关系，inspect 读取实际下游参数及可用的特征归属。

```json
{"name":"fusion_parameter_group","arguments":{"action":"create","document_id":"<当前文档>","params":{"values":{"FlangeOD":{"value":90,"favorite":true},"FlangeID":{"value":"FlangeOD / 3"},"FlangeT":{"value":12}}}}}
```

```json
{"name":"fusion_round_stock","arguments":{"action":"create","document_id":"<当前文档>","params":{"name":"Drive flange","diameter":"FlangeOD","bore":"FlangeID","length":"FlangeT","pcd":64,"hole_diameter":4.5,"count":6}}}
```

`fusion_batch.check` 和 run 可选 `strict=true`，阻止未处理的架构提示。例外按步骤 ID 给出理由，如 `"exceptions":{"tool":"临时布尔工具体"}`。严格模式最终还要求草图全约束。`fusion_sketch_solver` 列出未约束图元，constrain 按明确选择加单项关系。`fusion_timeline_audit` 按零基索引分组，范围包含两端。`fusion_repair.parameter` 先比对原表达式，经确认后局部更改并复核，失败尝试恢复。未实现任意拓扑修复。

```json
{"name":"fusion_motion_sweep","arguments":{"action":"run","document_id":"<总装文档>","params":{"joint":"GripUpper","channel":"slide","values":[0,30,60],"watch":[{"joint":"GripLower","channel":"slide"}],"gap":["Finger:1+Pad:1","Finger:2+Pad:1"],"expected_gap_mm":[0,60,120],"occurrences":["Finger:1+Pad:1","Finger:2+Pad:1"]}}}
```

最多 40 个样本，默认遇到干涉停止并尝试恢复。`stop_on_collision=false` 允许继续采样，务必检查 collisions。未指定实例时不执行干涉计算。`fusion_visual_review.capture` 支持 views、focus、hide、fade、plane 和 offset_mm，按输入顺序返回 MCP 图片。`fusion_assembly_place.get` 返回的变换矩阵平移量按 Fusion 内部 cm，其余带单位字段按字段名读取。`fusion_joint.create` 的 point 可用 first_origin 指定第一实例原点。

`gap` 传两个叶级实例的完整路径，按每个样本测量最小距离。可选 `expected_gap_mm` 必须与采样值一一对应。不符时保留实测值并返回 partial。最小距离为零不能区分接触与穿透。对免检外购件，`occurrences` 只列需要检查的叶件，避免选入含外购件的父装配。

## 意图骨架与装配验收

Bridge 0.7.0 的 `component.list`、`inspect.summary` 和 `design_audit.inspect` 默认跳过逐实例的云端版本查询。传 `versions=true` 开启。`version_requested=false` 时 `out_of_date=null` 表示未查询，不能视为最新。更新或替换前单独核实来源和版本。

先用 `fusion_design_intent.plan` 评估独立零件数和交付目标。`concept` 表示概念探索，`reuse`、`collaboration`、`bom`、`production` 会提高独立文件的优先级。零件数量仅作提示。`get` 和 `fusion_design_audit.inspect` 读取活动设计，均需 document_id。旧 Bridge 缺少实体计数时会逐实例读取。多实体、层级、陈旧引用、时间线和欠约束提示用于人工复核，工具不会重组模型。

```json
{"name":"fusion_design_intent","arguments":{"action":"plan","params":{"parts":9,"bom":true,"reuse":true}}}
```

```json
{"name":"fusion_skeleton","arguments":{"action":"plan","params":{"parameters":{"joint_pitch":120,"brace":"joint_pitch / 2"},"spans":[{"name":"Pitch","parameter":"joint_pitch"},{"name":"Brace","parameter":"brace","axis":"y","plane":"XZ"}]}}}
```

`plan` 返回可审查的 job，每条构造线从指定平面的原点沿局部轴延伸，最多 20 条。`create` 只新建未保存的 Part。用 `fusion_design_audit.check` 传 `{"job": ...}` 查看参数依赖、特征归属与顺序。`fusion_batch.check` 的 architecture 返回同类风险。新建 Part 内创建组件或在新建 Assembly 中直接构造零件会使 valid 为 false，run 在创建文档前拒绝。使用 Hybrid 时按实例路径显式指定 component。

```json
{"name":"fusion_robustness_test","arguments":{"action":"check","params":{"job":{"parameters":{"length_mm":120},"steps":[{"operation":"create_plate","length":"$length_mm","width":80,"thickness":8}]},"cases":[{"parameter":"length_mm","value_mm":160,"expected_size_mm":[160,80,8]}]}}}
```

`run` 只在新建的未保存文档中同步重建 Part 或 Hybrid 配方，禁止导出。最多 12 次独立字面长度试验。每次记录依赖、尺寸、健康和约束，尝试恢复并读回。可选 component 限定局部实体范围。expected_size_mm 需一个实体，省略时不会判定尺寸是否符合目标。检查每项 passed、restored 及附加 review。状态 unknown 时先检查测试文档，避免重放。task_id 只跟踪建模阶段。

下列操作需要 Bridge 0.6.0。所有已有设计写入带目标 document_id，先查 `fusion_capabilities`。新增工具通过独立调用执行，不嵌入批任务。

| 工具 | 用法与范围 |
|---|---|
| projection、derive | 前者按 Bridge 引用投影到指定草图，linked 默认 true。后者从另一已打开、已保存且无修改的文档派生根层几何，favorites 可选。可传目标 component |
| external_component、fastener | 用 file_id 关联插入同项目的 Fusion 设计。offset 是毫米三元组，紧固件 offsets 最多 32 处，仅做平移。replace 和 update 作用于直接外部子件，替换默认单实例，更新可能影响共享引用。失败先查实际实例 |
| occurrence、rigid_group、motion_link | ground 是 Pin，ground_to_parent 随父级固定。刚性组至少两个实例。联动仅支持转动或滑动，value_one 和 value_two 分别为对应关节的正角度或正行程，reverse 控制反向 |
| edit_in_place、bom | 前者只读外部引用和活动组件，编辑及同步在界面执行。后者默认按叶组件定义统计，include_assemblies 加入父级，materials 附单件直接实体的材料和质量（kg），需复核遗漏和采购边界 |

`fusion_assembly_constraint.plan` 可离线描述对齐、角度、相切或居中，value 仅用于对齐偏移（mm）和角度（deg）。它只返回手工执行计划。详见[装配关系](../skills/fusion-design/references/assembly-relationships.md)和[分布式装配](../skills/fusion-design/references/distributed-assembly.md)。

```json
{"name":"fusion_assembly_constraint","arguments":{"action":"plan","params":{"first":"Seat:1","second":"Frame:1","constraints":[{"kind":"align","first_geometry":"底面","second_geometry":"安装面","value":0}]}}}
```

## 机构方案离线计算

`fusion_mechanics.check` 在本地计算已声明的数值。`items` 包含 1–80 项，`id` 在请求内唯一。字段名标明单位，使用 JSON 数字，齿数与头数用整数。读取 `result.items.<id>.metrics`。无需启动 Fusion，工具不读取模型、不解析参数表达式，也不作为 `fusion_batch` 步骤或工艺 `review` 使用。

| kind | 输入与适用条件 | 返回量 |
|---|---|---|
| `spur_pair` | 主从轮 `driver_teeth`、`driven_teeth` 和 `module_mm`，标准外啮合无变位直齿轮 | 两轮分度圆直径、速比大小、标准中心距 |
| `chain` | 主从轮齿数和 `pitch_mm`，滚子链 | 两轮分度圆直径、平均速比大小 |
| `timing_belt` | 主从轮齿数、`pitch_mm` 和 `center_mm`，开口双轮且无张紧轮 | 节圆直径、速比大小、理论节线长和小轮包角 |
| `screw` | `pitch_mm`、`starts` 和相对转数 `turns`，前进为正 | 导程和有符号位移 |
| `rectangle` | `width_mm` 和垂直中性轴的 `height_mm`，实心矩形 | 面积、截面二次矩、抗弯截面系数 |
| `mass_change` | `before` 和 `after` 各含 `mass_kg`，可成对补充有效重力臂 `arm_mm` 或同工况刚度 `stiffness_n_per_mm` | 节省质量和百分比，按输入给出重力矩、刚度损失率。减重与刚度损失均为正才返回两者百分比的比值 |

```json
{"name":"fusion_mechanics","arguments":{"action":"check","params":{"items":[
  {"id":"pair","kind":"spur_pair","driver_teeth":20,"driven_teeth":40,"module_mm":1.5},
  {"id":"wrist","kind":"mass_change","before":{"mass_kg":0.5,"arm_mm":400},"after":{"mass_kg":0.4,"arm_mm":550}}
]}}}
```

上例速比大小为 2，中心距为 45 mm。腕部减重 0.1 kg，给定姿态下重力矩却从 1.962 增到 2.1582 N·m。计算假设与更多可运行输入见[结构设计](../skills/fusion-design/references/structural-design.md)、[传动机构](../skills/fusion-design/references/transmission.md)和[轻量化](../skills/fusion-design/references/lightweighting.md)。结果不判定强度、驱动能力或安全性。实际制造尺寸另交 `fusion_dfm` 复核。

## 工程预检与改参复核

`fusion_dfm.check` 可离线使用。传入 1–80 个有唯一 id 的检查项，长度默认 mm，也可以写 cm 或 in。输入公差以对称的单边偏差绝对值表示，间隙为直径间隙。`features` 中的项目由调用方声明。它不扫描任意模型猜测加工特征。

| 工艺 | kind | 输入与结果 |
|---|---|---|
| cnc | hole | diameter、depth，可选 edge_distance、blind、stock_thickness、thread_depth、side。给出深径比、侧壁与底壁余量、有效螺纹的剩余空间 |
| cnc | pocket | depth、inside_radius、cutter_diameter，可选 reach、width、floor_radius。核对立壁内角、腔宽、刀具可达长度和底部过渡 |
| fdm | wall | thickness、line_width、perimeters，可选 load 和 support_access。估算并排走线余量、跨层受力及支撑移除风险 |
| fdm | coupon | nominal、measured、target、axis 与 surface。按内孔或外形分别给出固定和比例修正的候选尺寸 |
| 两者 | fit | bore、shaft、bore_tolerance、shaft_tolerance，可选 required_clearance。返回最坏情况最小与最大直径间隙 |

```json
{"name":"fusion_dfm","arguments":{"action":"check","params":{"process":"fdm","features":[{"id":"side_wall","kind":"wall","thickness":1.2,"line_width":0.45,"perimeters":3,"load":"across_layers"}]}}}
```

手动复核 `findings`。`review_count=0` 只表示已输入的项目未触发提示。`profile` 默认为 generic。可选 quanzhou-2026-08 仅筛查供应商特定版本的部分孔类规则。详见 [CNC](../skills/fusion-design/references/manufacturing.md) 和 [FDM](../skills/fusion-design/references/3d-printing.md) 示例。

`fusion_dfm.inspect` 要求 document_id，允许用 `$名称` 从当前设计绑定用户长度参数。修改后重新调用。下面的 `edge_distance` 仅适用于孔心投影落在直边范围内的示例板，圆角区域请使用实际最近边界。将本例的 params 作为批任务顶层的 `review` 时，check 会基于任务内数值型或带单位的长度预检，run 成功后还会按 Fusion 返回的参数重新计算。表达式参数请改在建模后用 inspect。工艺提示不会改写模型。

```json
{"name":"fusion_dfm","arguments":{"action":"inspect","document_id":"<当前文档>","params":{"process":"cnc","features":[{"id":"mount","kind":"hole","diameter":"$hole_diameter","depth":"$plate_thickness","edge_distance":"$hole_margin"}]}}}
```

`fusion_plate.verify` 面向从原点沿 +Z 拉伸的矩形板。传唯一实体引用和预期尺寸或用户参数名，此处参数名不带 `$`。读取 `matches` 和各项 `checks`；调用成功后仍可能存在偏差。带额外沉孔、槽、拔模或旋转的零件需要单独验收。

```json
{"name":"fusion_plate","arguments":{"action":"verify","document_id":"<当前文档>","params":{"body":"<当前实体 token>","length":"plate_length","width":"plate_width","thickness":"plate_thickness","hole_diameter":"hole_diameter","hole_margin":"hole_margin","corner_radius":"corner_radius"}}}
```

## 示例任务

工程知识由 [fusion-design](../skills/fusion-design/SKILL.md) 集中维护。支持 Agent Skills 的客户端可以直接加载该目录，其他客户端可读取 `fusion://knowledge/SKILL.md`、调用 `fusion_knowledge` 或将 `request` 传给 `fusion_design` 提示词。客户端规则见 [integrations](../integrations)，合并时保留现有项目指令。

[八个可执行的 JSON 批任务](../skills/fusion-design/examples) 集中维护，避免打包两份设计。通过 fusion_knowledge.list 查找，read 读取 JSON，作为 fusion_batch 的 params 传入。

- [四孔安装板](../skills/fusion-design/examples/mounting-plate.json) 与 [立方体](../skills/fusion-design/examples/cube.json) 展示参数联动。
- [阶梯轴](../skills/fusion-design/examples/shaft.json)、[轴套](../skills/fusion-design/examples/bushing.json)、[法兰](../skills/fusion-design/examples/flange.json) 展示旋转、切除和阵列。
- [L 形支架](../skills/fusion-design/examples/bracket.json)、[外壳](../skills/fusion-design/examples/enclosure.json) 展示开孔和抽壳。
- [转轴装配](../skills/fusion-design/examples/assembly.json) 展示混合设计、实例接地和旋转关节。

安装板、立方体、法兰、外壳和转轴装配适合检查完全约束。其余示例重点展示几何操作，部分草图仍有自由度。

**建议测试提示词**

> 用四孔板示例创建新设计，检查约束和体积，再把长改成 160 mm，厚改成 10 mm，孔径改成 8 mm。用测量结果证明孔心仍距相邻边各 10 mm，给出俯视截图。不要云端保存。

> Inspect the current assembly. Report the fixed component, the Pivot rotation and any timeline warnings. Do not modify the design.

## 接口索引

下面每项以操作名开头，后跟 params 内的字段。问号表示可选。配置和后端以当前会话为准。

### fusion_project_asset

`new_folder folder_id name` · `copy folder_id file_id` · `close_clean file_id`

### fusion_assembly_overview

`get` 要求当前 `document_id`。一次读取实例数、根实体数、空间固定数、外部引用数、关节名、时间线项数、异常及欠约束草图。实例数包含嵌套实例。按采购边界统计用 `fusion_component_audit`。需要实体引用或局部明细时用 `fusion_inspect.summary` 并指定 `sections`。

### fusion_assembly_place

`insert file_id offset ?rotation_deg ?ground_to_parent` · `get occurrences ?mass` · `clearance first second`

### fusion_timeline_audit

`get` · `group start end name`

### fusion_sketch_solver

`get sketch ?component` · `constrain sketch kind entities ?component`

### fusion_parameter_group

`create values` · `favorites names favorite`

### fusion_repair

`parameter name expected_expression value`

### fusion_visual_review

`capture views ?hide ?fade ?focus ?plane ?offset_mm ?width ?height ?component`

### fusion_round_stock

`create name diameter length ?bore ?pcd ?hole_diameter ?count ?component`

### fusion_design_plan

`check parts ?joints ?parameters ?concept ?production ?acceptance`

设置 `production=true` 或传 `acceptance` 时，按[七项工程验收](../skills/fusion-design/references/engineering-workflow.md#七项工程验收)汇总 26 个检查点。未提交的证据保持待验证。数值超出同单位的上下限时判为失败。离线审查只检查提交的记录，无法自行确认来源内容。

### fusion_component_audit

`inspect parts ?joints ?parameters ?concept ?production ?acceptance`

`matched` 表示当前 BOM、所列根关节名称与模型健康核对结果。`acceptance.status` 单独给出工程评审结论。核对失败会令 CAD 类失败。核对通过后仍要检查其余各项和缺失证据。

### fusion_dependency_graph

`check parameters` · `inspect ?parameter`

### fusion_motion_sweep

`check values ?minimum ?maximum` · `run joint values ?channel ?occurrences ?watch ?stop_on_collision ?gap ?expected_gap_mm`

### fusion_design_intent

`plan parts ?concept ?reuse ?collaboration ?bom ?production` · `get`

### fusion_design_audit

`check job` · `inspect ?versions`

### fusion_robustness_test

`check job cases` · `run job cases`

### fusion_skeleton

`plan parameters spans` · `create parameters spans`

### fusion_projection

`create sketch entities ?linked`

### fusion_derive

`create source_document_id entities ?favorites ?name`

### fusion_external_component

`list` · `insert file_id ?offset` · `replace occurrence file_id ?replace_all` · `update occurrence`

### fusion_rigid_group

`list` · `create occurrences ?include_children ?name`

### fusion_motion_link

`list` · `create first second value_one value_two ?reverse ?name`

### fusion_assembly_constraint

`plan first second constraints`

### fusion_edit_in_place

`get occurrence`

### fusion_bom

`list ?include_assemblies ?materials ?purchase_boundaries ?subassembly ?max_depth ?page_start ?limit ?diagnostics`

大型装配先传 `purchase_boundaries`，内容是互不重复的采购料号（最多 256 个）。定义没有料号时才使用组件名。采购单元计数一次，跳过内部结构，`body_count` 为 null。Bridge 0.8.0 已支持该功能。查询 `fusion_capabilities.list` 的 bom 条目，`purchase_boundaries` 与 `scoped` 分别表示采购边界与范围查询可用。

Bridge 0.8.1 支持用 `subassembly` 指定完整实例路径，读取其下级。第一层深度为 1，`max_depth` 可设 1–64。到达深度限制的装配列在 `truncated_assemblies`，需要看到这些定义时同时传 `include_assemblies=true`。根实体数仍指当前文档。按定义完成汇总后再分页，`limit` 为 1–100，启用分页后默认每页 25 项。将 `next_start` 用作下次 `page_start`，直到 null。分页限制输出和材料计算量，每页重新遍历指定范围，读取期间不要改动设计。诊断项列出遍历实例数、定义数、采购件数及枚举、汇总、材料和总耗时（ms）。

```json
{"name":"fusion_bom","arguments":{"action":"list","document_id":"<活动文档 ID>","params":{"include_assemblies":true,"purchase_boundaries":["Motor-A"],"max_depth":2,"limit":25,"diagnostics":true}}}
```

### fusion_fastener

`insert file_id offsets`

### fusion_status

`get`

从 v0.8.0 起，`result.server_version` 表示本次 MCP 连接加载的服务版本。`result.bridge.bridge_version` 是 Fusion 进程中运行的加载项版本，`result.bridge.version` 是 Fusion 的产品版本。Bridge 为 `null` 时检查 `result.errors.bridge`。运行 `.\scripts\doctor.ps1` 可对照磁盘清单，确认需要重载的是加载项还是客户端的 MCP 连接。

### fusion_capabilities

`list ?tool ?detail ?group`

### fusion_knowledge

`list` · `read topic`

### fusion_document

`list` · `new ?intent` · `activate target` · `open file_id` · `save ?name ?folder_id ?comment`

### fusion_hubs

`list ?page_start ?limit` · `get ?hub_id`

### fusion_projects

`list ?hub_id ?page_start ?limit` · `search query ?hub_id ?page_start ?limit` · `get project_id ?hub_id`

### fusion_folders

`list ?project_id ?hub_id ?folder_id ?page_start ?limit` · `get ?project_id ?hub_id ?folder_id`

### fusion_files

`list ?folder_id ?project_id ?hub_id ?page_start ?limit` · `search query ?project_id ?folder_id ?page_start ?limit` · `get file_id` · `open file_id`

### fusion_versions

`list file_id ?page_start ?limit` · `get file_id version_id`

### fusion_import

`new path`

### fusion_save

`save ?comment` · `save_as name ?folder_id ?project_id ?hub_id ?comment`

### fusion_inspect

`summary ?sections ?versions` · `bodies` · `selection` · `timeline` · `licensing`

### fusion_history

`list` · `undo` · `redo`

### fusion_api_search

`search searchPattern ?apiCategory ?filter`

### fusion_parameters

`list ?all` · `get name` · `set name value ?unit ?comment` · `create name value ?unit ?comment` · `update name value ?unit ?comment`

### fusion_sketch

`list` · `create ?plane ?name` · `describe sketch`

### fusion_sketch_geometry

`point sketch point` · `line sketch start end` · `rectangle sketch start end` · `circle sketch center radius` · `arc sketch start through end` · `spline sketch points` · `slot sketch start end width` · `polygon sketch center radius sides`

Additional options — construction

### fusion_constraints

`coincident sketch entities` · `horizontal sketch entities` · `vertical sketch entities` · `parallel sketch entities` · `perpendicular sketch entities` · `tangent sketch entities` · `concentric sketch entities` · `equal sketch entities` · `midpoint sketch entities` · `symmetric sketch entities` · `collinear sketch entities` · `fixed sketch entities` · `smooth sketch entities`

### fusion_dimensions

`distance sketch entities text ?value ?driving ?orientation` · `angle sketch entities text ?value ?driving ?orientation` · `radius sketch entities text ?value ?driving ?orientation` · `diameter sketch entities text ?value ?driving ?orientation`

### fusion_construction

`plane plane distance` · `axis start end` · `point point`

### fusion_feature

`extrude sketch distance ?index ?negative` · `revolve sketch axis ?index ?angle` · `loft sections` · `sweep sketch path ?index` · `pipe path diameter`

Additional options — operation_type participants

### fusion_modify

`fillet entities radius` · `chamfer entities distance` · `shell entities thickness` · `draft entities plane angle` · `thicken entities thickness` · `delete target confirm_name`

Additional options — operation_type

### fusion_hole

`through points diameter` · `blind points diameter depth` · `counterbore points diameter outer recess ?depth` · `countersink points diameter outer angle ?depth`

Additional options — negative participants

### fusion_thread

`create face internal standard designation class ?modeled ?right_handed`

### fusion_boolean

`join target tools ?keep` · `cut target tools ?keep` · `intersect target tools ?keep`

### fusion_pattern

`mirror entities plane` · `circular entities axis count ?angle` · `rectangular entities axis count spacing ?second_axis ?second_count ?second_spacing`

### fusion_transform

`copy body ?destination` · `scale body factor ?center` · `move body offset` · `rotate body axis angle`

### fusion_split

`body target tool` · `face target tool`

### fusion_component

`list ?versions` · `create name ?offset` · `instance source ?offset` · `rename occurrence name`

### fusion_occurrence

`get occurrence` · `ground occurrence grounded` · `position occurrence offset` · `ground_to_parent occurrence grounded`

### fusion_joint

`list` · `create first second kind ?point ?axis ?secondary` · `update joint kind ?axis ?secondary`

### fusion_motion

`get joint ?channel` · `limits joint min max ?channel` · `set joint value ?channel`

### fusion_interference

`check occurrences ?coincident`

### fusion_measure

`distance entities` · `angle entities` · `length entities` · `area entities` · `volume entities`

### fusion_geometry

`select body entity ?filter ?expected_count` · `faces body` · `edges body` · `vertices body`

### fusion_properties

`get body`

### fusion_mechanics

`check items`

### fusion_dfm

`check process features ?profile` · `inspect process features ?profile`

### fusion_validate

`check`

### fusion_analyze

`summary`

### fusion_appearance

`libraries` · `material body library name` · `appearance body library name` · `color body rgb`

### fusion_view

`iso` · `front` · `top` · `left` · `right` · `back` · `bottom` · `fit` · `focus target` · `highlight entities`

### fusion_capture

`get ?width ?height ?view`

### fusion_export

`step path ?target` · `stl path ?target` · `3mf path ?target` · `f3d path ?target` · `dxf path sketch`

### fusion_batch

`run steps ?parameters ?units ?version ?name ?background ?intent ?review ?strict ?exceptions` · `check steps ?parameters ?units ?version ?name ?background ?intent ?review ?strict ?exceptions`

### fusion_task

`get task_id` · `cancel task_id` · `list` · `takeover task_id takeover_token`

同一用户目录的会话共享只读进度。仅当前控制会话可取消。后台提交时返回单次 `takeover_token`，接管后立即换发，旧令牌失效。令牌不在 list/get 中返回，请勿写入共享日志。重连后要接管正在执行的任务，向 `takeover` 传任务 ID 和上次收到的令牌。已请求取消、已结束、旧版无令牌的任务不可接管。重启所有旧版服务后权限约束才覆盖全部客户端。

`cancel_requested` 表示收到请求，`cancellation` 记录会话和时间。已进入 Fusion 的操作可能继续完成。工作进程退出后，读取新版未完成记录时会检查独占锁，已失去工作进程的任务转为 `unknown`。结合 `last_done`、`step` 和实际模型判断进度，不自动重放。

错误字段 `outcome` 中，`rejected` 表示预检或权限被拒，`not_started` 表示请求未进入 Fusion 执行阶段，`unknown` 表示无法确认执行结果。复合任务看整体 state 与最后一条请求的 `last_request_outcome`，单步未开始不能证明此前的写入未发生。

### fusion_snapshot

`take ?view ?width ?height ?measure` · `get snapshot_id ?sections`

`get` 和显式传入两份快照 ID 的 `compare` 在本地完成，无需等待建模锁。Bridge 离线时，compare 的能力条目包含 `requires=["after"]`。省略 after 的实时比较和新建快照仍需要 Bridge。

### fusion_compare

`diff before ?after` · `delta before ?after ?images ?sections`

### fusion_plate

`create length width thickness ?hole_margin ?hole_diameter ?corner_radius ?name` · `verify body length width thickness ?hole_margin ?hole_diameter ?corner_radius`

### fusion_native

`schema tool` · `read queryType ?arguments` · `create featureType object` · `update featureType modifications`
