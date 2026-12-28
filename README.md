# FormFusion

**简体中文** · [English](#english)

FormFusion 是以 **Autodesk Fusion 为主设计环境**的 MCP + Skill 系统。你可以用不同 AI 客户端在 Fusion 中设计零件、修改参数和验证装配，也可以把模型交给其他软件渲染、切片、制图或进行工程协作。

> 我们的目标是成为 Autodesk Fusion 生态中功能最完整、工程设计能力最强、AI 兼容性最好的 MCP + Skill 系统。

[快速安装](#windows-快速开始) · [五轴机械臂演示](#五轴机械臂演示) · [系统架构](#系统架构) · [跨软件协作](#跨软件协作) · [工具与示例](docs/tools.md) · [Skill](skills/fusion-design/SKILL.md) · [兼容性与实测](docs/test-report.md) · [发展路线](docs/roadmap.md) · [更新记录](CHANGELOG.md)

**项目范围**　FormFusion 在 Fusion 中维护主模型、参数、装配关系和版本，按任务与其他软件协作。它提供本机 MCP 服务、Fusion 加载项和工程设计 Skill，无需额外的模型 API Key 或独立建模 CLI。[FormWeave（形织）](docs/roadmap.md#formweave) 是另一个通用 CAD 构想，允许不同 CAD 软件各自作为主设计环境。

## v0.8.1 · 任务接续与装配读取

后台批任务由提交会话控制。其他会话可以查看进度，持有单次接管令牌的客户端可通过 [fusion_task.takeover](docs/tools.md#fusion_task) 接管取消权限。请重启所有旧版 MCP 进程，以便各客户端执行相同的权限检查。已有快照可在 Fusion 离线或建模忙碌时读取、比较。

[物料清单](docs/tools.md#fusion_bom)支持按采购料号停止展开。按子装配或层级读取、分页和统计耗时需重载 Bridge 0.8.1。已在 Bridge 0.8.0 上完成兼容性测试，四孔板配对耗时未通过全部门槛。查看[实测与限制](docs/test-report.md#perf-081)。

## v0.8.0 · 本地实机验证

Fusion 2707.1.38 与 Bridge 0.8.0 上，四孔板 20 组改参全部重建并恢复。相对 v0.6.0，批量建模热测中位数降低 31.07%，120 实例阵列的装配概览由两次 MCP 调用降到一次。查看[数据与适用范围](docs/test-report.md#perf-080)及[复测步骤](docs/development.md#perf-benchmark)。机械臂 R3 另行验收。

## 五轴机械臂演示

### v0.7.0 R2 · 长管臂与平行连杆夹爪

![Fusion 重新导入 STEP 后的五轴机械臂，黑色空心圆管连接肩、肘和腕，夹爪张开 80 mm](docs/images/a5-distributed.png)

两段空心圆管分别连接肩、肘、腕，轴距各 550 mm。伸直闭爪时，肩轴到指端实测 **1320 mm**。8 种子装配组成 12 个顶层实例，按采购和制造边界计 26 种物料、73 件。总装根层没有实体。

夹爪复用四组连杆和两组夹指。驱动 `Grip` 转动 30° 时，两块指垫平行，净距实测 **80 mm**。转到 48.6° 时实测 120.018 mm。查看[夹爪特写](docs/images/a5-gripper.png)、[运动和改参验收](docs/test-report.md#a5-review)及[五项性能指标](docs/test-report.md#perf-070)。

**试制状态**　R2 尚未通过[七项工程评审](docs/test-report.md#a5-engineering)。水平满伸时的空载肩部静力矩估算为 41.37 N·m，超过现有电机的额定堵转扭矩。管端固定和夹爪实体传动也需要改型。

### 早期概念装配

> 参考 PDF 里的轴位和尺寸，用 Fusion Hub 里已有的因克斯电机搭一台五轴机械臂。不同关节可以复用同款电机，夹爪两指要能同步开合。

| 工作姿态 · 五轴装配 | 折叠姿态 · 两段臂管错开收拢 |
|:---:|:---:|
| ![Fusion 轴测图，展示回转底座、肩肘关节、腕部和双指夹爪](docs/images/five-axis-arm.png) | ![Fusion 侧视图，展示两段 550 mm 臂管折叠后的相对位置](docs/images/five-axis-arm-folded.png) |

**五个关节选用三款电机。** 底座（J1）用一台 A6408，肩部和肘部（J2、J3）各用一台 A6416，腕部俯仰和末端滚转（J4、J5）各用一台较轻的 A4310。电机均从 Hub 的「电机库 → 因克斯」以副本形式嵌入，装配可独立打开，后续不会自动同步库中的更改。

本次演示用 FormFusion 新建设计、导出并重新导入文件，配合 Fusion 原生 API 插入电机、建模和设置运动联动。在 Fusion 中驱动夹爪主关节 `GL1`，两指保持平行，净开口为 **0–120 mm**。伸直闭爪时，从肩轴到指端实测 **1320 mm**（550 + 550 + 220 mm）。

- **重新导入**　F3D 保留了五轴限位和夹爪联动。STEP 保留了导出时的装配姿态，共 342 个实体。
- **验证边界**　伸直、折叠和夹爪全开三种姿态下，新增结构均未检出干涉。水平满伸时，仅 2.5 kg 负载就需约 32.4 N·m 的肩部静力矩，超过 A6416 的额定堵转扭矩 20 N·m。这版概念装配用于运动演示。

## 先选对数据入口

**查看 Fusion 数据面板中的项目和文件，不需要单独登录 Fusion Data MCP。** 桌面端使用 Fusion 已登录的账号及其访问权限。项目数据仍可能需要联网访问 Autodesk，不能把数据面板当成本地磁盘目录。

| 你手里的内容 | 使用方式 | 是否需要单独配置云服务 |
|---|---|---|
| 已打开、尚未保存的设计 | `fusion_document.list`、`fusion_status`、`fusion_inspect` | 否 |
| 数据面板里的 Hub、项目、目录、文件和版本 | 用桌面数据工具浏览，按 `file_id` 打开 | 否，需登录 Fusion 桌面版 |
| 磁盘上的 STEP、STP、F3D | `fusion_import.new` 读入新文档，`fusion_export` 导出到新路径 | 否 |
| 不经过桌面端，独立查询 Autodesk 云数据 | 在支持 OAuth 的客户端另配 [Fusion Data MCP](integrations/generic/fusion-data.optional.json) | 是，默认关闭 |

## Windows 快速开始

准备 Autodesk Fusion 桌面版、Python 3.12、[uv](https://docs.astral.sh/uv/) 和一个支持 MCP 的客户端。将源码包解压到长期保留的可写目录。在该目录打开 PowerShell，以普通用户身份运行以下脚本。

```powershell
.\scripts\install.ps1
```

1. **启用桌面连接。** 启动并登录 Fusion，在「首选项 → 常规 → API」启用 Fusion MCP Server。在「实用程序 → 脚本和加载项」确认 `FusionDesignBridge` 正在运行。若安装时 Fusion 已打开，停止后重新运行该加载项。
2. **检查连接。** 运行 `.\scripts\doctor.ps1`。同时看到 `native connected` 和 `bridge connected` 时可使用两个后端。v0.8.1 的 Bridge 注册 54 个处理模块，官方工具数由当前版本和许可决定。
3. **选择客户端。** 只配置实际使用的客户端，或手动导入模板。重载客户端的 MCP 连接后，先调用 `fusion_status`，再调用 `fusion_capabilities`。
4. **第一次试用建议只读。** “列出 Fusion 当前 Hub 的项目，显示前 10 个。不要打开或修改任何设计。” 再让 AI 按项目列出根目录文件和子文件夹。

**重载后仍看到旧版本时**，先关闭 Fusion 的加载项窗口，运行 `.\scripts\doctor.ps1`。对照本地服务、已安装 Bridge 和运行中 Bridge 三个版本。客户端调用 `fusion_status` 时，`server_version` 表示当前 MCP 会话加载的服务版本，`bridge.bridge_version` 表示 Fusion 内运行的插件版本，`bridge.version` 是 Fusion 本身的版本。只有客户端仍使用旧服务时，重连该客户端的 MCP 即可。

已有安装继续使用 `fusion_mcp` 模块、`fusion_*` 工具、`fusion-design` Skill 和 `.fusion-design` 用户目录，无需迁移。安装会创建项目内的 `.venv`、部署加载项和通用 Skill、生成客户端模板并运行诊断。它保留已有 AI 客户端配置，不向 Fusion 内置 Python 安装第三方包。客户端启动命令引用该项目的绝对路径，移动目录后需重新生成配置。

### 接入客户端

以下是可选示例，按需选一条。配置器会备份原文件，保留其他 MCP 服务器，遇到冲突会停止。JSON/JSONC 的格式和注释可能变化。

```powershell
.\scripts\configure.ps1 -Client ClaudeCode
.\scripts\configure.ps1 -Client Gemini,Cursor,VSCode
.\scripts\configure.ps1 -Client Codex
```

| 客户端类型 | 接入方式 |
|---|---|
| Claude Code、Claude Desktop、Gemini CLI、Codex、Cursor、VS Code、OpenCode、Cline、Roo Code | 配置器名称依次为 `ClaudeCode`、`ClaudeDesktop`、`Gemini`、`Codex`、`Cursor`、`VSCode`、`OpenCode`、`Cline`、`RooCode` |
| Cherry Studio、其他 MCP 宿主 | 从 `%USERPROFILE%\.fusion-design\templates` 选择手动导入模板 |
| DeepSeek、Qwen、GLM、Kimi、Ollama 等 | 通过支持 MCP 和工具调用的宿主接入。实际效果取决于宿主和模型 |

默认使用 **stdio**，客户端按需启动服务。通用配置示例如下，实际路径优先使用安装器生成的模板。

```json
{
  "mcpServers": {
    "fusion": {
      "command": "C:/path/to/Fusion_MCP/.venv/Scripts/python.exe",
      "args": ["-m", "fusion_mcp"]
    }
  }
}
```

多个客户端也可以共享 **Streamable HTTP**。在独立 PowerShell 窗口启动服务进程，关闭窗口即停止服务。

```powershell
$env:FUSION_TRANSPORT = "http"
.\.venv\Scripts\python.exe -m fusion_mcp
```

客户端连接 `http://127.0.0.1:27183/mcp`，设置请求头 `Authorization: Bearer <本机密钥>`。密钥取自 `%USERPROFILE%\.fusion-design\http.json` 中的 `secret`。请使用客户端的密钥管理功能，避免将密钥写入仓库或聊天。不能设置该请求头的客户端请用 stdio。

## 系统架构

```mermaid
flowchart TB
    Client["任意 MCP 客户端"] --> Service["FormFusion · stdio / Streamable HTTP"]
    Skill["fusion-design · 工程知识与示例"] --> Client
    Skill --> Service
    Service --> Core["工具契约、能力发现、写锁、快照和批任务"]
    Core --> Native["Autodesk 桌面 MCP · 27182"]
    Core --> Bridge["FusionDesignBridge · 27184"]
    Native --> Fusion["本机 Fusion 会话"]
    Bridge --> Fusion
    Fusion --> Data["当前账号可访问的项目数据"]
    Fusion -->|导出| Files["STEP、STL、3MF、草图 DXF"]
    Files -.-> Apps["协作软件 · CAD、渲染、切片、制图"]
    Apps -.->|返回 STEP 或评审意见| Fusion
    Client -. "独立 OAuth，可选" .-> Cloud["Fusion Data MCP"]
```

- **服务层**共用一套工具契约、参数校验和返回结构。客户端可通过工具、Resources 和 Prompts 获取工程知识。
- **核心层**先检查官方服务实际公开的工具及输入 Schema。在 `auto` 模式下，匹配的操作优先走官方桌面 MCP，其他操作交给 Bridge。已提交的写操作超时后不换后端重放。
- **加载项**通过本机鉴权请求和自定义事件，在 Fusion 主线程调用 Python API。浏览数据面板无需活动设计，修改已有设计必须核对当前文档。
- **跨客户端接续**依靠同一个 Fusion 会话、参数、时间线和本地任务记录。服务使用跨进程锁协调本项目发出的操作，无法阻止人工编辑。切换客户端后重新读取模型及实体引用。

详见[架构与运行边界](docs/development.md#architecture)和 [Autodesk 桌面 MCP 说明](https://help.autodesk.com/cloudhelp/ENU/ADSKMCP-FusionDesktopMcp/files/ADSKMCP_FusionDesktopMcp_connecting_to_the_fusion_mcp_server_html.html)。

## 跨软件协作

例如，设计一个电子外壳时，先在 Fusion 中确定壁厚、孔位和装配间隙。用同一版模型导出 STL 给 Blender 做展示，导出 3MF 给 PrusaSlicer 试排版，导出 STEP 给供应商复核接口。如果试装发现孔位偏差，回到 Fusion 修改驱动尺寸，重新验收并生成新版文件。

| 协作任务 | FormFusion 负责 | 接收端负责 |
|---|---|---|
| SOLIDWORKS、Inventor、FreeCAD 交换零件 | 导出 STEP，或把返回的 STEP/STP 导入独立文档 | 核对单位、基准、关键尺寸和实体数量。原生特征树与装配约束需另行确认 |
| Blender 渲染 | 导出指定组件的 STL，提供参考尺寸和朝向 | 核对比例与轴向，设置材质、灯光和相机 |
| PrusaSlicer 切片 | 导出 3MF 或 STL，记录外形尺寸 | 核对尺寸、摆放方向和切片预览 |
| AutoCAD 制图、Mastercam 工艺准备 | 按用途导出草图 DXF 或实体 STEP | 分别完成制图或工艺验证，检查轮廓、基准和版本 |

**当前能力**　v0.8.1 提供 Fusion 侧文件导入、导出和[协作指引](skills/fusion-design/references/interoperability.md)。外部步骤由相应软件、已接入的工具或人工完成。导出成功只证明文件已生成，接收端的执行结果需单独验证。具体计划见[协作路线](docs/roadmap.md#跨软件协作)。

## 桌面数据工具

下表的 `工具.动作` 是说明用的简写。MCP 调用时，工具名、`action` 和 `params` 分开传递。`document_id` 放在 `arguments` 顶层。

| 工具 | 动作 | 适用范围 |
|---|---|---|
| `fusion_hubs` | `list`、`get` | 列出账号可见 Hub。`get` 默认返回活动 Hub，指定 `hub_id` 不切换工作区 |
| `fusion_projects` | `list`、`search`、`get` | 当前或指定 Hub。按 `query` 筛选项目名，`get` 返回 `root_folder_id` |
| `fusion_folders` | `list`、`get` | 传 `project_id` 访问根目录，或传 `folder_id` 访问指定目录。`list` 返回直接子目录 |
| `fusion_files` | `list`、`search`、`get`、`open` | 枚举直接文件、按名称搜索、读取详情或按 `file_id` 打开 |
| `fusion_versions` | `list`、`get` | 用 `file_id` 查版本历史，按新到旧返回。详情同时需要 `version_id`，不提升或删除版本 |
| `fusion_import` | `new` | 将本地 STEP、STP、F3D 绝对路径 `path` 导入新文档，不自动保存 |
| `fusion_save` | `save`、`save_as` | 明确授权后更新已保存文档，或指定新名称和目标目录另存。首次保存用 `save_as` |

**枚举和搜索有不同的范围。** `files.search` 仅传 `query` 时使用官方桌面搜索，可加 `project_id` 限定项目。它返回 `exhaustive=false`，`total` 只统计此次搜索命中的结果。指定 `folder_id` 时由 Bridge 匹配当前目录的文件名。要完整遍历一个项目，请在每一级分别调用 `folders.list` 和 `files.list`，再依次进入子目录。列表默认每页 25 项，`limit` 可取 1–100，将 `next_start` 原样用于下一页的 `page_start`，直到返回 `null`。

**按 ID 操作。** 官方短项目 ID 和加载项完整 ID 可能不同。服务会在目标 Hub 的实际项目中核对短 ID，匹配不唯一时停止。跨 Hub 浏览时先用 `hub_id` 列项目，在访问项目根目录时保留该 `hub_id`。不要按名称猜测、拼接 ID 或混用 `file_id`、`version_id`、`document_id`。

### 只读示例

依次向 MCP 发送以下 `tools/call` 参数。把占位符替换为前一步结果中的真实 ID。

```json
{"name":"fusion_projects","arguments":{"action":"list","params":{"limit":10}}}
```
```json
{"name":"fusion_folders","arguments":{"action":"list","params":{"project_id":"<project_id>"}}}
```
```json
{"name":"fusion_files","arguments":{"action":"list","params":{"folder_id":"<folder_id>"}}}
```
```json
{"name":"fusion_versions","arguments":{"action":"list","params":{"file_id":"<file_id>"}}}
```

### 打开、导入和保存

打开项目文件用 `fusion_files.open`。导入本地文件的调用如下。

```json
{"name":"fusion_import","arguments":{"action":"new","params":{"path":"C:/CAD/bracket.step"}}}
```

打开或导入会改变工作会话。随后重新读取 `fusion_status` 和 `fusion_inspect`，确认目标再修改。需要本地副本时用 `fusion_export`。以下另存示例会向 Autodesk 项目提交设计，仅在用户指定目标后执行。

```json
{"name":"fusion_save","arguments":{"action":"save_as","document_id":"<当前文档 ID>","params":{"name":"Bracket-02","folder_id":"<目标文件夹 ID>"}}}
```

另存前检查同名文件，已存在就停止。返回 `submitted=true` 仅说明桌面端接受了保存请求。请等待同步，再通过文件详情和版本历史核实。保存可能改变文档标识。桌面数据工具需在 `fusion_batch` 之外单独调用。

## 建模能力与工作流

**v0.8.1 工程装配与验证**　先按[装配计划](docs/tools.md#工程装配与自主验证)核对制造和采购边界。按需启用严格预检，生成参数化轴套与法兰，分层关联零件，复核 BOM、关节运动和多视图剖面。参数修复会先核对原表达式。

**意图驱动设计**　按独立零件、复用和物料清单选择设计类型。生成参数骨架，审查组件归属与多实体项，管理外部组件、刚性组和运动关联。用隔离配方改参、实测并恢复。[操作示例和限制](docs/tools.md#意图骨架与装配验收)

**工艺评审**　`fusion_batch.check` 检查依赖、循环引用和四孔板的圆角破边风险。`fusion_dfm.check` 可离线评审 CNC 孔与型腔、FDM 壁厚与试片、孔轴间隙。改参后用 `fusion_dfm.inspect` 读回用户参数，再用 `fusion_plate.verify` 对照板件几何。[输入示例与范围](docs/tools.md#工程预检与改参复核)

用 `fusion_capabilities.list` 的 `group` 按需发现工具。改参前用 `fusion_snapshot.take` 采集尺寸，改后用 `fusion_compare.delta` 查看变化、受影响特征和可选的同视角截图。见[增量验收](docs/tools.md#按需发现和增量验收)。

Bridge 复用本机连接，按依赖分段执行批任务。用 `fusion_task.get` 查看 `last_done`、`last_operation` 和下一步 `step`。旧插件自动逐条执行。

| 领域 | 能力 |
|---|---|
| 设计与参数 | 独立新建设计、零件与装配意图、用户及模型参数、表达式、时间线、快照和比较 |
| 草图与实体 | 草图几何、约束、驱动尺寸、基准几何、拉伸、旋转、扫掠、放样、孔、圆角、抽壳、布尔与阵列 |
| 装配 | 组件、实例、关节、运动范围和干涉检查 |
| 验收 | 拓扑选择、距离、面积、体积、物理属性、模型健康、视角和真实视口截图 |
| 本地交付 | STEP、STL、3MF、F3D 和草图 DXF，拒绝覆盖已有导出文件 |

实际可用动作以 `fusion_capabilities` 的 `via` 为准，空数组表示当前不可用。返回结果包含 `ok`、`backend` 和 `result`，失败时读取错误信息。注册数量不代表所有功能都经过实机验证。完整参数见[工具索引](docs/tools.md)。

**试做一个参数化零件**

> 新建未保存的四孔安装板。长 120、宽 80、厚 8，外角 R5，孔径 6，孔心距相邻两边各 10，单位 mm。读取 fusion_knowledge 的 examples/mounting-plate.json，先用 fusion_batch 的 check 检查，再用 run 执行。核实草图约束和实际体积，不保存。

**换一个客户端继续**

> 读取当前设计、用户参数和时间线。确认是刚建的安装板后，把长度改成 160、厚度改成 10、孔径改成 8。核对四个孔心坐标和体积，报告检查结果。

**评审机构方案**　按[结构设计](skills/fusion-design/references/structural-design.md)梳理工况和传力路径，比较[传动方案](skills/fusion-design/references/transmission.md)，再核对[轻量化](skills/fusion-design/references/lightweighting.md)对刚度和关节重力矩的影响。用 [`fusion_mechanics.check`](docs/tools.md#机构方案离线计算) 离线复算尺寸和前后差异。强度和寿命需另行验证。

[FormFusion Skill](skills/fusion-design/SKILL.md) 含 26 篇参考和 [8 个任务示例](skills/fusion-design/examples)。支持 Agent Skills 的客户端可直接加载目录，其他客户端可用 `fusion_knowledge`、`fusion://knowledge/SKILL.md` 或 `fusion_design` 提示词。工程知识和工作流不依赖特定 AI 平台。

## 配置与维护

安装后的用户目录为 `%USERPROFILE%\.fusion-design`。在其中编辑 `config.toml`，初始值如下。客户端启动服务时的 `FUSION_BACKEND`、`FUSION_MODE`、`FUSION_TRANSPORT` 等环境变量优先于配置文件。端口也可由 `FUSION_NATIVE_PORT`、`FUSION_HTTP_PORT` 和 `FUSION_BRIDGE_PORT` 覆盖。

```toml
backend = "auto"
transport = "stdio"
mode = "standard"
native_port = 27182
http_port = 27183
bridge_port = 27184
timeout = 45
segment_size = 6
```

- `backend` 可选 `auto`、`native`、`bridge`。只用官方后端时，无法使用插件提供的完整目录、版本、导入和参数化批处理。只用插件时，可按目录查文件，无法使用官方全局搜索。
- `mode` 可选 `compact`（6 个入口，通过 `fusion_call` 分派）、`standard`（75 个工具）和 `full`（76 个工具，增加受限的 `fusion_native`）。
- 三个端口必须不同。修改官方端口时同步调整 Fusion 首选项。修改加载项端口后重新安装并重载插件。`timeout` 为服务等待秒数，耗时操作超时后先查实际状态。

| 任务 | PowerShell 命令及影响 |
|---|---|
| 诊断 | `.\scripts\doctor.ps1` 查看依赖、工具数量和实时连接 |
| 重新部署 | `.\scripts\install.ps1` 使用当前源码，保留客户端配置 |
| 更新 | `.\scripts\update.ps1` 部署已取得的新版源码，刷新已登记的客户端接入 |
| 卸载 | `.\scripts\uninstall.ps1` 移除托管的接入、Skill 和插件，保留设计、备份、设置、任务记录、源码及虚拟环境 |

更新或卸载前请停止加载项并关闭相关客户端。配置备份保存在 `backups`，任务和快照保存在 `tasks`、`snapshots`。加载项位置为 `%APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\FusionDesignBridge`。

## 安全、限制与排错

仅接入可信的本机客户端。HTTP 服务和 Bridge 分别使用独立凭据，仅监听回环地址。项目不提供任意脚本执行入口。工具返回的文件名、参数和截图可能被所选 AI 客户端发送给模型服务，请按数据保密要求选择宿主。

- **无法连接桌面端**时检查 Fusion 首选项里的 MCP 开关及端口 `27182`。重载 Bridge，并确认其他 Fusion 实例没有占用 `27184`。官方 API 文档查询若仅返回成功回执，服务会尝试读取本机的 Python API 定义。
- **目标不明确**时重新读取 `fusion_status`。未保存设计可能需要 Bridge 才能获得文档 ID。项目短 ID 无法解析时，指定 `hub_id` 重新列项目，使用返回的完整 ID。
- **截图裁切或导出失败**时先用 `fusion_view.fit` 调整视图。检查导出父目录是否存在、后缀是否匹配、目标文件是否已存在。DXF 需要指定草图。
- **找不到工具**时先核对 `mode`、`fusion_capabilities` 和 Bridge 版本。更新后重启正在运行的 MCP 服务和加载项。
- **项目可见但搜不到文件**时核对账号、Hub 和目录权限，改用逐层枚举。不要因为搜索为空就创建同名文件。
- **HTTP 403** 时检查回环地址、端口和 `http.json`，不要混用 `bridge.json`。
- **批任务部分完成或超时**时用 `fusion_task` 查看已执行步骤，重新读取设计。取消仅影响未执行步骤。快照只保存摘要，不能回滚 CAD 文件。
- 当前面向 Windows 桌面。未提供完整 CAM、CAE、工程图自动化、云端无界面建模或跨机器实时协作。

## 验证与开发

v0.5.0 在 Fusion 2707.1.23 完成安装板、法兰、外壳和转轴装配的改参回归，四者均全约束并导出 STEP。另在混合文档中跑通 8 个示例。[实测报告](docs/test-report.md)列出尺寸、运动姿态与验证范围。

在 Fusion 2707.1.23 上，v0.2.0 实测可读取 2 个 Hub，当前 Hub 的 29 个项目在两个桌面后端逐一匹配。真实 stdio 请求验证了父子目录、文件分页和历史版本查询。**没有在用户项目中执行保存或另存**。导入和打开操作的本轮验证使用模拟对象。各品牌客户端的配置测试与真实 AI 端到端验收分开记录。

```powershell
uv sync --locked
uv run pytest -q
uv run ruff check src scripts addin tests
# 可选，需已登录的 Fusion、两个桌面后端及可读项目，仅查询元数据
.\.venv\Scripts\python.exe tests\fusion\desktop_data.py
```

[验证报告](docs/test-report.md) · [故障处理](#安全限制与排错) · [开发指南](docs/development.md) · [参考项目与官方文档](NOTICE.md) · [AGPL-3.0 许可证](LICENSE)

---

## English

[返回中文](#formfusion) · **English**

FormFusion is an MCP + Skill system with **Autodesk Fusion as the primary design environment**. Use different AI clients to build parametric parts and verify assemblies in Fusion, then work with other applications for rendering, slicing, drafting or engineering review.

> Our goal is to offer the most complete feature set, strongest engineering design capabilities and broadest AI compatibility of any MCP + Skill system in the Autodesk Fusion ecosystem.

[Quick start](#windows-quick-start) · [Five-axis arm demo](#five-axis-robot-arm-demo) · [Architecture](#architecture) · [Working across applications](#working-across-applications) · [Tools and examples](docs/tools.md) · [Skill](skills/fusion-design/SKILL.md) · [Compatibility and tests](docs/test-report.md) · [Roadmap](docs/roadmap.md#english) · [Changelog](CHANGELOG.md)

**Scope.** Fusion holds the editable design, parameters, assembly relationships and versions. FormFusion combines a local MCP server, a Fusion add-in and an engineering Skill. It requires no additional model API key or standalone modeling CLI. [FormWeave (形织)](docs/roadmap.md#formweave-vision) is a separate concept in which any supported CAD application could be the primary design environment.

### v0.8.1 task handoff and assembly reads

Background tasks have one controlling session. Other clients can read progress or present a single-use takeover token to assume control. Restart all older MCP processes to enforce this consistently. Stored snapshots can be read and compared while Fusion is busy or offline. Scoped BOM traversal, paging and diagnostics require Bridge 0.8.1. [Compatibility checks on Bridge 0.8.0](docs/test-report.md#perf-081) include an outstanding plate latency regression gate.

### v0.8.0 desktop verification

All 20 mounting-plate edits rebuilt and restored in Fusion 2707.1.38 with Bridge 0.8.0. Against v0.6.0, median warm batch latency fell by 31.07%. A 120-instance array required one MCP call for the assembly overview, down from two. See the [measurements and limits](docs/test-report.md#perf-080).

### Five-axis robot arm demo

#### v0.7.0 R2 · Tubular arm and parallel-link gripper

![Fusion STEP reimport showing two tubular arm sections and an 80 mm gripper opening](docs/images/a5-distributed.png)

The shoulder, elbow and wrist axes are spaced 550 mm apart. With the arm straight and the gripper closed, the measured reach from shoulder axis to fingertips was **1320 mm**. Eight subassembly designs supply 12 top-level instances. The BOM counts 73 items across 26 part numbers. The root contains no bodies.

Four linkage pairs drive two instances of the same jaw assembly. At 30° of `Grip` rotation the parallel pads were **80 mm** apart. At 48.6° the gap was 120.018 mm. See the [gripper close-up](docs/images/a5-gripper.png), [motion and rebuild tests](docs/test-report.md#a5-review) and [performance results](docs/test-report.md#perf-070).

**Prototype status**　R2 has open [engineering findings](docs/test-report.md#a5-engineering). At horizontal reach, estimated unloaded shoulder torque is 41.37 N·m, above the installed motor's rated stall torque. Tube retention and physical gripper transmission also need redesign.

#### Earlier concept assembly

> Build a five-axis arm using the joint layout and dimensions in the PDF and the existing motor models in Fusion Hub. Reuse motor models where appropriate and make the two gripper fingers move together.

| Working pose · Five-axis assembly | Folded pose · Offset links nest side by side |
|:---:|:---:|
| ![Fusion isometric view of the rotating base, shoulder, elbow, wrist and two-finger gripper](docs/images/five-axis-arm.png) | ![Fusion side view showing the two 550 mm links folded alongside each other](docs/images/five-axis-arm-folded.png) |

**Three motor models cover five axes.** The assembly embeds copies from the Hub folder `电机库 → 因克斯`. The base (J1) uses an A6408. The shoulder and elbow (J2–J3) each use an A6416. Wrist pitch and tool roll (J4–J5) each use a lighter A4310. The assembly opens independently and does not sync later changes from the motor library.

FormFusion created the design and handled export and reimport. The demo also used the native Fusion API to insert motors, model the parts and link joint motion. Driving `GL1` keeps the fingers parallel through a **0–120 mm** opening. With the arm straight and the gripper closed, the measured reach from shoulder axis to fingertips was **1320 mm** (550 + 550 + 220 mm).

- **Round-trip checks** — The F3D retained all five joint limits and the gripper motion links. The STEP file reopened with 342 solids in the exported pose.
- **Engineering limits** — Fusion found no interference involving the new parts in the straight, folded and fully open gripper poses. At full horizontal reach, a 2.5 kg payload alone requires about 32.4 N·m at the shoulder, exceeding the A6416's rated stall torque of 20 N·m. This concept demonstrates motion only.

### Choose a data source

**You can browse the Fusion Data Panel without a separate Fusion Data MCP sign-in.** The desktop tools use your current Fusion account and permissions. Project data may still require a network connection to Autodesk.

| What you want to access | How to access it | Separate cloud setup |
|---|---|---|
| Open designs, including unsaved work | Use `fusion_document.list`, `fusion_status` and `fusion_inspect` | No |
| Hubs, projects, folders, files and versions in the Data Panel | Browse with the desktop data tools and open a design by `file_id` | No. Sign in to desktop Fusion |
| Local STEP, STP and F3D files | Use `fusion_import.new` to create a document and `fusion_export` to write a new local file | No |
| Autodesk cloud data independently of desktop Fusion | Configure [Fusion Data MCP](integrations/generic/fusion-data.optional.json) in an OAuth-capable client | Yes. Disabled by default |

### Windows quick start

Install Autodesk Fusion, Python 3.12 and [uv](https://docs.astral.sh/uv/). Choose an MCP client. Extract the source package to a writable directory you plan to keep. Open PowerShell there as a regular user and run the installer.

```powershell
.\scripts\install.ps1
```

1. **Enable the desktop backends.** Sign in to Fusion and enable Fusion MCP Server under Preferences → General → API. In Utilities → Scripts and Add-Ins, check that `FusionDesignBridge` is running. If Fusion was open during installation, stop and start the add-in.
2. **Check the connection.** Run `.\scripts\doctor.ps1`. Look for `native connected` and `bridge connected`. Bridge v0.8.1 registers 54 handlers. Autodesk's tool list depends on the Fusion build and license.
3. **Connect your client.** Configure the clients you use or import a generated template. Reload the MCP connection, then call `fusion_status` and `fusion_capabilities`.
4. **Start with a read-only request.** Try “List the first ten projects in the active Fusion hub. Leave all designs closed and unchanged.” Then ask for the files and subfolders at the root of a project.

Existing installations keep the `fusion_mcp` module, `fusion_*` tools, `fusion-design` Skill and `.fusion-design` user directory. No migration is required. The installer creates `.venv` in the project directory, deploys the add-in and Skill, generates client templates and runs diagnostics. It leaves existing AI client settings and Fusion's bundled Python environment untouched. Client launch commands use absolute paths. Regenerate the configuration if you move the project.

#### Connect a client

Choose one of the following examples or supply your own list of clients. The configuration script backs up the original file, preserves other MCP entries and stops on conflicts. JSON and JSONC formatting and comments may change.

```powershell
.\scripts\configure.ps1 -Client ClaudeCode
.\scripts\configure.ps1 -Client Gemini,Cursor,VSCode
.\scripts\configure.ps1 -Client Codex
```

| Client | Setup |
|---|---|
| Claude Code, Claude Desktop, Gemini CLI, Codex, Cursor, VS Code, OpenCode, Cline, Roo Code | Use `ClaudeCode`, `ClaudeDesktop`, `Gemini`, `Codex`, `Cursor`, `VSCode`, `OpenCode`, `Cline` or `RooCode` respectively |
| Cherry Studio and other MCP hosts | Manually import a template from `%USERPROFILE%\.fusion-design\templates` |
| DeepSeek, Qwen, GLM, Kimi, Ollama and others | Choose a host that supports MCP and a model that can call tools. Behavior depends on both |

With **stdio**, the default transport, the client launches the server on demand. The following example shows the generic format. Use the generated template for the actual Python path.

```json
{
  "mcpServers": {
    "fusion": {
      "command": "C:/path/to/Fusion_MCP/.venv/Scripts/python.exe",
      "args": ["-m", "fusion_mcp"]
    }
  }
}
```

To share **Streamable HTTP** across clients, start the server in a separate PowerShell window. Closing that window stops the server.

```powershell
$env:FUSION_TRANSPORT = "http"
.\.venv\Scripts\python.exe -m fusion_mcp
```

Connect to `http://127.0.0.1:27183/mcp` and set the header `Authorization: Bearer <local-secret>`. Read `secret` from `%USERPROFILE%\.fusion-design\http.json` and store it in the client's credential manager. Keep it out of chat and source control. Use stdio if your client cannot set the header.

### Architecture

```mermaid
flowchart TB
    Client["MCP client"] --> Service["FormFusion · stdio / Streamable HTTP"]
    Skill["fusion-design · Engineering guidance and examples"] --> Client
    Skill --> Service
    Service --> Core["Tool schemas, discovery, locks, snapshots and batches"]
    Core --> Native["Autodesk desktop MCP · 27182"]
    Core --> Bridge["FusionDesignBridge · 27184"]
    Native --> Fusion["Local Fusion session"]
    Bridge --> Fusion
    Fusion --> Data["Project data available to the signed-in account"]
    Fusion -->|Export| Files["STEP, STL, 3MF, sketch DXF"]
    Files -.-> Apps["Other CAD, rendering, slicing and drafting applications"]
    Apps -.->|Returned STEP or review feedback| Fusion
    Client -. "Optional separate OAuth connection" .-> Cloud["Fusion Data MCP"]
```

- **MCP server.** Both transports share tool definitions, input validation and response formats. Clients can access engineering guidance through tools, resources and prompts.
- **Routing.** The core discovers the live Autodesk tools and checks their input schemas. In `auto` mode it prefers a matching native operation and uses Bridge for additional capabilities. If a submitted write times out, the server never replays it on another backend.
- **Fusion add-in.** Bridge authenticates local requests and dispatches them to the Fusion main thread through custom events. Browsing the Data Panel requires no active design. Editing an existing design requires its current document ID.
- **Switching clients.** Clients share the Fusion session, parameters, timeline and local task records. A cross-process lock coordinates operations issued through this project. Manual edits remain possible. Refresh the model and entity references after switching clients.

See [architecture and runtime limits](docs/development.md#architecture) and [Autodesk's desktop MCP connection guide](https://help.autodesk.com/cloudhelp/ENU/ADSKMCP-FusionDesktopMcp/files/ADSKMCP_FusionDesktopMcp_connecting_to_the_fusion_mcp_server_html.html).

### Working across applications

For an electronics enclosure, define the wall thickness, hole positions and assembly clearances in Fusion. Export the same revision as STL for a Blender visualization, 3MF for a PrusaSlicer layout and STEP for a supplier review. If a fit check reveals a misplaced hole, change the driving dimension in Fusion, verify the revision and regenerate the deliverables.

| Task | FormFusion's role | Receiving application or operator |
|---|---|---|
| Exchange parts with SOLIDWORKS, Inventor or FreeCAD | Export STEP or import a returned STEP/STP file into a separate document | Check units, datums, critical dimensions and body count. Verify feature history and assembly constraints separately |
| Render in Blender | Export the selected component as STL with reference dimensions and orientation | Check scale and axes, then set materials, lighting and cameras |
| Slice in PrusaSlicer | Export 3MF or STL and record overall dimensions | Verify size, orientation and the slice preview |
| Draft in AutoCAD or prepare work in Mastercam | Export a sketch as DXF or a solid as STEP | Check profiles, datums and revisions before drafting or process verification |

**Current coverage.** v0.7.0 provides Fusion-side file import, export and [handoff guidance](skills/fusion-design/references/interoperability.md). A separate application, connected tool or human operator carries out the downstream work. Verify the receiving side independently before reporting success. See the [roadmap](docs/roadmap.md#english).

### Desktop data tools

This guide uses `tool.action` as shorthand. In an MCP request, pass the tool name separately from `action` and `params`. Put `document_id` at the top level of `arguments`.

| Tool | Actions | Scope |
|---|---|---|
| `fusion_hubs` | `list`, `get` | List visible hubs. `get` defaults to the active hub. Passing `hub_id` leaves the active workspace unchanged |
| `fusion_projects` | `list`, `search`, `get` | Browse the active or specified hub. Filter names with `query`. `get` returns `root_folder_id` |
| `fusion_folders` | `list`, `get` | Pass `project_id` for the root or `folder_id` for a specific folder. `list` returns direct subfolders |
| `fusion_files` | `list`, `search`, `get`, `open` | List direct files, search by name, read details or open by `file_id` |
| `fusion_versions` | `list`, `get` | List versions newest first by `file_id`. Details also require `version_id`. No promotion or deletion |
| `fusion_import` | `new` | Import an absolute local STEP, STP or F3D `path` into a new document without saving it |
| `fusion_save` | `save`, `save_as` | With explicit authorization, save changes or specify a new name and destination. Use `save_as` for the first save |

**Search results can be incomplete.** With only `query`, `files.search` uses the desktop search index. Add `project_id` to narrow the search. The response includes `exhaustive=false` and `total` counts only the returned matches. Pass `folder_id` to search names in one folder through Bridge. For a complete inventory, call both `folders.list` and `files.list` at each level and visit every subfolder. Pages default to 25 items. Set `limit` to 1–100 and pass each `next_start` as the next `page_start` until it is `null`.

**Use the returned IDs.** The native server may return short project IDs while Bridge returns full IDs. The service checks short IDs against the target hub and stops if it cannot find a unique match. For another hub, pass `hub_id` when listing projects and again when browsing a project root. Keep `file_id`, `version_id` and `document_id` distinct.

#### Read-only example

Send these `tools/call` parameters in order. Replace each placeholder with an ID from the preceding response.

```json
{"name":"fusion_projects","arguments":{"action":"list","params":{"limit":10}}}
```

```json
{"name":"fusion_folders","arguments":{"action":"list","params":{"project_id":"<project_id>"}}}
```

```json
{"name":"fusion_files","arguments":{"action":"list","params":{"folder_id":"<folder_id>"}}}
```

```json
{"name":"fusion_versions","arguments":{"action":"list","params":{"file_id":"<file_id>"}}}
```

#### Open, import and save

Use `fusion_files.open` for a project file. To import a local file, use the following request.

```json
{"name":"fusion_import","arguments":{"action":"new","params":{"path":"C:/CAD/bracket.step"}}}
```

Opening or importing can change the active document. Read `fusion_status` and `fusion_inspect` again before editing. Use `fusion_export` for a local copy. The next example submits a design to an Autodesk project. Run it only after the user has specified the destination and requested the save.

```json
{"name":"fusion_save","arguments":{"action":"save_as","document_id":"<current-document-id>","params":{"name":"Bracket-02","folder_id":"<destination-folder-id>"}}}
```

Bridge stops if the destination already contains a file with that name. A response of `submitted=true` confirms that Fusion accepted the request. Wait for synchronization and verify the file details and version history. Saving can change the document ID. Call desktop data tools separately from `fusion_batch`.

### Modeling capabilities and workflow

**v0.7.0 assembly verification**　[Plan an assembly](docs/tools.md#工程装配与自主验证), enforce ownership checks, create parametric shafts and flanges, insert linked parts and verify quantities, joint positions and section views. Guarded parameter repair checks the original expression first.

**Intent-driven design**　Choose a design type, plan a skeleton, audit component ownership and review multi-body definitions. Manage linked components, rigid groups, motion links and BOM counts. Test and restore parameter changes in a new unsaved design. [Examples and scope](docs/tools.md#意图骨架与装配验收)

**Manufacturing review**　`fusion_batch.check` checks dependencies, cycles and rounded plate clearances. Use `fusion_dfm.check` offline for CNC holes and pockets, FDM walls and coupons, or worst-case fits. After edits, bind `$parameter` values with `fusion_dfm.inspect` and compare measured plate geometry with `fusion_plate.verify`. Findings are advisory. Supplier checks are opt-in.

Filter `fusion_capabilities.list` by `group`. Use `fusion_snapshot.take` with `measure=true` before editing and `fusion_compare.delta` afterwards for changed fields, feature owners and optional paired images.

Bridge reuses local connections and batches resolved steps. Inspect `last_done`, `last_operation` and `step` with `fusion_task.get`. Older add-ins use individual calls.

| Area | Capabilities |
|---|---|
| Designs and parameters | New independent designs, part and assembly intent, user and model parameters, expressions, timelines, snapshots and comparisons |
| Sketches and solids | Sketch geometry, constraints, driving dimensions, construction geometry, extrude, revolve, sweep, loft, holes, fillets, shells, Boolean operations and patterns |
| Assemblies | Components, occurrences, joints, motion limits and interference checks |
| Verification | Topology selection, distance, area, volume, physical properties, model health, view controls and viewport screenshots |
| Local export | STEP, STL, 3MF, F3D and sketch DXF. Existing export files are protected from overwrite |

Check `via` in `fusion_capabilities` for each action. An empty array means the action is unavailable in the current session. Successful responses include `ok`, `backend` and `result`. Check the error details on failure. Tool registration alone does not establish live test coverage. See the [tool reference](docs/tools.md) for parameters.

**Create a parametric part**

> Create a new, unsaved mounting plate measuring 120 × 80 × 8 mm. Round the outside corners to R5. Add four 6 mm through-holes with each center 10 mm from both adjacent edges. Read examples/mounting-plate.json through fusion_knowledge. Use fusion_batch to check the plan, then run it. Verify sketch constraints and measure the volume. Leave the design unsaved.

**Continue in a second client**

> Read the active design, user parameters and timeline. Confirm that this is the mounting plate. Change its length to 160 mm, thickness to 10 mm and hole diameter to 8 mm. Report the four hole centers and measured volume.

**Review a mechanism.** Trace [load paths](skills/fusion-design/references/structural-design.md), compare [transmissions](skills/fusion-design/references/transmission.md) and assess how [weight reduction](skills/fusion-design/references/lightweighting.md) changes stiffness and gravity moments. [`fusion_mechanics.check`](docs/tools.md#机构方案离线计算) computes geometry and compares declared inputs offline. Verify strength and service life separately.

The [FormFusion Skill](skills/fusion-design/SKILL.md) contains 26 references and [eight example workflows](skills/fusion-design/examples). Clients that support Agent Skills can load the directory directly. Others can use the `fusion_knowledge` tool, the `fusion://knowledge/SKILL.md` resource or the `fusion_design` prompt. The engineering notes are written primarily in Chinese.

### Configuration and maintenance

Edit `%USERPROFILE%\.fusion-design\config.toml` to change the defaults below. Environment variables such as `FUSION_BACKEND`, `FUSION_MODE` and `FUSION_TRANSPORT` take precedence when the client launches the server. Port overrides are `FUSION_NATIVE_PORT`, `FUSION_HTTP_PORT` and `FUSION_BRIDGE_PORT`.

```toml
backend = "auto"
transport = "stdio"
mode = "standard"
native_port = 27182
http_port = 27183
bridge_port = 27184
timeout = 45
segment_size = 6
```

- `backend` accepts `auto`, `native` or `bridge`. Native-only mode lacks full folder browsing, version history, imports and parametric batches. Bridge-only mode supports folder searches but lacks the native global search index.
- `mode` accepts `compact` (6 entry points including `fusion_call`), `standard` (75 tools) or `full` (76 tools including restricted `fusion_native` operations).
- Assign three different ports. Match the native port in Fusion Preferences. After changing the Bridge port, rerun the installer and reload the add-in. The `timeout` value is in seconds. Check the actual state before retrying any timed-out operation.

| Task | PowerShell command and effect |
|---|---|
| Diagnose | `.\scripts\doctor.ps1` checks dependencies, tool counts and connections |
| Redeploy | `.\scripts\install.ps1` installs the current source while preserving client settings |
| Update | `.\scripts\update.ps1` deploys the new source you have downloaded and refreshes registered clients |
| Uninstall | `.\scripts\uninstall.ps1` removes managed client entries, Skills and add-in files. It preserves designs, backups, settings, task history, source files and the virtual environment |

Stop the add-in and close affected clients before updating or uninstalling. The user directory contains `backups`, `tasks` and `snapshots`. The add-in lives at `%APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\FusionDesignBridge`.

### Security, limitations and troubleshooting

Connect only trusted local clients. The HTTP service and Bridge listen on loopback and use separate credentials. The project exposes no arbitrary script execution tool. Your AI client may send filenames, parameters and screenshots to its model provider. Choose a host that meets your confidentiality requirements.

- **Desktop connection issues.** Check the Fusion MCP preference and port `27182`. Reload Bridge and check for another Fusion instance on `27184`. If API documentation returns only an acknowledgement, the server tries local Python API definitions.
- **Ambiguous target.** Refresh `fusion_status`. Unsaved designs may require Bridge for a document ID. For short project IDs that fail to resolve, list projects with an explicit `hub_id` and use the full ID.
- **Cropped screenshots or failed exports.** Use `fusion_view.fit` before capture. For exports, use an existing parent directory, a matching extension and a new filename. DXF requires a sketch.
- **Missing tools.** Check `mode`, `fusion_capabilities` and the Bridge version. Restart active MCP processes and reload the add-in after an update.
- **A project is visible but files are missing.** Verify the account, hub and folder permissions. Browse folders individually before assuming that a file does not exist.
- **HTTP 403.** Check the loopback address, port and credential in `http.json`. Bridge uses a separate `bridge.json` credential.
- **Partial batch or timeout.** Use `fusion_task` to see which steps finished and inspect the live design. Cancellation affects pending steps only. Snapshots store summaries and cannot restore CAD files.
- **Platform scope.** This release targets Windows desktop Fusion. Full CAM, CAE, drawing automation, headless cloud modeling and real-time collaboration across machines are outside its scope.

### Verification and development

On Fusion 2707.1.23, v0.5.0 rebuilt and exported a plate, flange, enclosure and pivot assembly after parameter edits. All four had fully constrained sketches. All eight examples also ran in a shared hybrid design. See the [test report](docs/test-report.md) for measurements and limits.

On Fusion 2707.1.23, v0.2.0 read two hubs and matched all 29 projects in the active hub across both desktop backends. Live stdio requests verified parent and child folders, file pagination and access to an earlier file version. **No save or Save As operation was performed in a user project.** Tests for opening and importing files used simulated objects. Client configuration tests are tracked separately from end-to-end tests with AI applications.

```powershell
uv sync --locked
uv run pytest -q
uv run ruff check src scripts addin tests
# Optional read-only metadata test. Sign in to Fusion and enable both backends.
.\.venv\Scripts\python.exe tests\fusion\desktop_data.py
```

[Test report](docs/test-report.md) · [Troubleshooting](#security-limitations-and-troubleshooting) · [Development](docs/development.md) · [References and Autodesk documentation](NOTICE.md) · [AGPL-3.0 license](LICENSE)

[Back to English](#english) · [返回中文](#formfusion)
