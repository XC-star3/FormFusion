# FormFusion 开发指南

[项目首页](../README.md) · [工具与示例](tools.md) · [测试报告](test-report.md) · [发展路线](roadmap.md)

## Architecture

FormFusion 通过两种传输共用同一套工具定义和执行逻辑。架构图见 [README](../README.md#系统架构)。为兼容已有安装，Python 发行包沿用 `fusion-design-mcp`，服务模块沿用 `fusion_mcp`，MCP 服务标识及 Skill 目录沿用 `fusion-design`。

| 模块 | 职责与约束 |
|---|---|
| [工具目录](../src/fusion_mcp/catalog.py) 与 [MCP 服务](../src/fusion_mcp/server.py) | 校验 `action`、`params` 和 `document_id`，按暴露模式生成工具。通过资源、提示词和工具分发同一份 Skill |
| [执行引擎](../src/fusion_mcp/engine.py) | 协调进程内锁与跨进程文件锁。批任务持有整批锁，取消在步骤之间生效。外部程序和人工操作仍可改变设计 |
| [后端适配](../src/fusion_mcp/backends.py) | 在同一异步任务中维护官方会话，使用实时 JSON Schema 校验请求。仅映射已支持的操作，已提交的写入不会跨后端重放 |
| [Fusion 加载项](../addin/FusionDesignBridge/dispatcher.py) | HTTP 线程只排队并触发自定义事件，Fusion 主线程负责验证文档、解析引用和执行操作。文档标识由创建 ID 和名称组成，存在歧义时拒绝写入 |
| [数据面板](../addin/FusionDesignBridge/handlers/data.py) | 官方桌面 MCP 优先查项目与文件索引。Bridge 通过 `Application.data` 访问目录和版本，通过 `ImportManager` 导入新文档。保存前核对活动文档 |
| [工程工作流](../src/fusion_mcp/engineering.py) 与 [Bridge 操作](../addin/FusionDesignBridge/handlers/engineering.py) | 核心层校验输入、计划和采样结果。Fusion 主线程生成特征、测量距离和恢复视图。运动采样不重放结果未知的写入 |

### 跨客户端与错误恢复

- 切换客户端后读回活动设计、参数和时间线。文档改名后刷新 `document_id`。原生整数引用和插件实体 Token 不可互换。
- 用 `background` 提交长任务，按 `task_id` 读取状态。进程意外退出可能留下 `running` 记录，先检查实际模型再判断哪些步骤需要补做。
- `tasks` 和 `snapshots` 存储任务摘要和模型元数据。比较快照时忽略不稳定的实体 Token。快照不含可恢复的 CAD 几何。
- [项目 ID 解析](../src/fusion_mcp/project_ids.py)在目标 Hub 的实时列表中核对官方短 ID。遇到未知编码时指定 `hub_id` 重新列项目，使用完整 ID。服务不切换活动 Hub，也不代理云端 OAuth。详见[数据操作指南](../skills/fusion-design/references/desktop-data.md)。

## Testing

在项目目录使用 Python 3.12 和 uv。自动化测试使用临时客户端目录和模拟服务，检测到本机 Fusion Schema 时也会校验输入契约。

```powershell
uv sync --locked
uv run pytest -q
uv run ruff check src scripts addin tests
```

实机脚本需要单独启动。先确认各脚本的文档范围和写入行为。

| 脚本 | 操作范围 |
|---|---|
| [desktop_data.py](../tests/fusion/desktop_data.py) | 只读。登录 Fusion，启用两个桌面后端并使用 `auto`。比较活动 Hub 的项目 ID，抽查目录、文件和版本，只输出计数和检查结果 |
| [assembly_review.py](../tests/fusion/assembly_review.py) | 仅适用于已打开的 A5 v0.7.0 工程。传 `--document-id` 和当前 Bridge 文档 ID，默认只读核对关节、健康和指垫净距。追加 `--sweep` 会驱动并恢复夹爪，可能产生未保存标记。脚本不会保存或关闭文档 |
| [v080_smoke.py](../tests/fusion/v080_smoke.py) | v0.8.0 基础 smoke test。只在新建未保存安装板上运行，检查 Bridge 状态、严格批预检、改参、紧凑概览、快照、截图、STEP/STL/3MF/F3D/DXF 导出和失败路径。不会操作机械臂 R3 或保存文档 |
| [v080_rebuild.py](../tests/fusion/v080_rebuild.py) | `--live` 在两份新建未保存的四孔板上各做 10 组独立改参与恢复。`--from-report` 只读复算本地报告 |
| [live.py](../tests/fusion/live.py) | 在未保存的新设计上验证跨会话建模。设置 `FUSION_TEST_HTTP=1` 可使用另行启动的本机 HTTP 服务作为第二个客户端 |
| [intent.py](../tests/fusion/intent.py) | 只读审查活动设计，在两个新建的未保存文档中验证双平面骨架及两组改参恢复。测试后切回原文档，保留测试标签页 |
| [gallery.py](../tests/fusion/gallery.py) | 在混合设计中运行示例。检查时间线与特征作用对象，单件成功不能证明组合工作流通过 |

```powershell
.\.venv\Scripts\python.exe tests\fusion\desktop_data.py
```

### 工程工作流

[机构计算](../src/fusion_mcp/mechanics.py)只接收数值，不连接 Fusion。修改公式或单位时同步核对[适用范围](tools.md#机构方案离线计算)和 [Skill 数值示例测试](../tests/test_mechanics.py)。测试直接读取三个参考主题，校验 MCP 输入并复算示例。协议测试通过 stdio 和 HTTP 复查工具、资源与提示词。

运行 [engineering_live.py](../tests/fusion/engineering_live.py) 新建四个未保存设计，在真实 stdio 会话内改参并核对约束、孔位、体积、关节和局部干涉，向 `.local` 下的新目录导出 STEP。`gallery.py` 另测八个示例在同一混合文档中的行为。工艺审查器位于 [dfm.py](../src/fusion_mcp/dfm.py)，离线输入和实际文档参数共用相同计算。新增规则需写明适用工艺、计量单位、触发边界和依据，覆盖临界值及无效输入。

### 增量对照

运行 [feedback_live.py](../tests/fusion/feedback_live.py) 会新建一份未保存安装板。测试通过 stdio 读取两次完整尺寸，核对单次孔径调整的增量、特征归属和图像顺序。旧版 Bridge 未提供归属时仅验证任务提示。实现见 [feedback.py](../src/fusion_mcp/feedback.py)。

### Bridge 分段与复测

配置 `segment_size` 取 1–8，默认 6，设 1 强制逐步。Bridge 在 60 ms 后不再开始下一条操作，单次 Fusion 调用不能被抢占。步骤需要前序结果时先完成和确认上一段。每个动作都重新验证文档。任务仅记录已收到的回执，断线后应读实际模型。默认本地目录下，插件在段内检查取消文件。自定义服务目录时取消最迟在下一段开始前生效。

运行 `.\.venv\Scripts\python.exe tests\fusion\benchmark.py` 将创建 18 份未保存的安装板。可用 `FUSION_BENCH_REPEATS` 指定每组 1–20 个热样本，默认 5 个。该脚本单独诊断每请求重连、复用连接和分段执行，耗时含查面与截图。每组输出一行 JSON，记录首次和热运行的 P50、P95、P99 与失败率。遇到首个失败停止，无自动重试。下方的配对门槛使用不同的计时范围和报告格式。

### 当前版本验收与历史归档

源码运行时读取 pyproject.toml，wheel 运行时读取发行包元数据，加载项启动时读取自身 manifest。升级时同步清单与项目版本并更新 uv.lock。运行实机测试前确认当前服务和运行中 Bridge 的版本。测试脚本的 v080 文件名保留以兼容旧命令。性能基线仍为 v0.6.0。以下命令复核当前工作树及已归档的 v0.8.0 数据。

```powershell
uv run python tests/fusion/v080_perf_gate.py docs/benchmarks/v080/array.json --scenario overview
uv run python tests/fusion/v080_perf_gate.py docs/benchmarks/v081/fixture-compact.json --scenario overview --current
uv run python tests/fusion/v080_perf_gate.py docs/benchmarks/v081/snapshot.json --scenario snapshot --current --bridge-version 0.8.0
```

默认离线校验固定 v0.8.0 历史报告。复核当前生成的报告时用 `--current`。测试旧 Bridge 兼容性时，采集和复算均显式指定 `--bridge-version 0.8.0`。加载项不同的报告不能用作同版通过证据。见[实测记录](test-report.md#perf-081)。

### 安装板验收

关闭 Fusion 的加载项窗口后运行 `.\scripts\doctor.ps1`。本地服务、磁盘清单和运行中 Bridge 均应与当前项目版本一致。以下命令通过两个 stdio 会话验证批预检、四孔孔位与通孔深度、体积、快照、改参恢复、相机及导出。另用两份安装板覆盖 20 组改参，至少 19 组成功且所有恢复均须通过。两项测试共创建三份未保存文档，保留标签页。输出文件名应未被占用。

```powershell
$run = Join-Path .local ([guid]::NewGuid().ToString('N'))
uv run python tests/fusion/v080_smoke.py --output "$run/smoke.json"
uv run python tests/fusion/v080_rebuild.py --live --output "$run/rebuild.json"
uv run python tests/fusion/v080_rebuild.py --from-report "$run/rebuild.json" --current
```

<a id="perf-benchmark"></a>

### v0.6.0 与当前版本配对基准

[perf_benchmark.py](../tests/fusion/perf_benchmark.py) 用同一解释器分别加载两个版本，核对服务版本与业务结果。用 Git 导出基线可避免切换工作树。概览基准额外使用 `tiktoken`，首次运行可能需要联网获取词表。用新的本地目录保存输出。

```powershell
$bench = Join-Path .local ([guid]::NewGuid().ToString('N'))
$base = Join-Path $bench v06
New-Item -ItemType Directory -Path $base -Force | Out-Null
git archive --format=zip --output="$bench/v06.zip" 33816b8 src config skills/fusion-design pyproject.toml
Expand-Archive -LiteralPath "$bench/v06.zip" -DestinationPath $base
uv run --with tiktoken python tests/fusion/perf_benchmark.py --baseline $base --fixture --output "$bench/fixture.json"
uv run python tests/fusion/v080_perf_gate.py "$bench/fixture.json" --scenario overview --current
uv run python tests/fusion/v080_perf_gate.py "$bench/fixture.json" --scenario snapshot --current
```

`--fixture` 使用真实 MCP 和加载项处理函数，底层为 [120 实例 SDK 模拟装配](../tests/fusion/perf_fixture.py)。实机可选 `--array` 新建一份未保存的混合设计，建立 12 × 10 隔套阵列并核对体积、实例数、实体归属及坐标。使用现有装配时，改用 `--document-id $doc` 做只读对照，`$doc` 取刚查询的活动 Bridge 文档标识。旧版全量读取对大型云端引用可能超时。计数区分 MCP 调用、内部请求、文本响应 token 和时间线访问行数。

```powershell
uv run --with tiktoken python tests/fusion/perf_benchmark.py --baseline $base --array --output "$bench/overview.json"
uv run python tests/fusion/v080_perf_gate.py "$bench/overview.json" --scenario overview --current
```

先激活要比较的参数化零件，将 `$doc` 设为其活动 Bridge 文档标识。运行 `--snapshot` 会通过两个版本的服务各创建一个本地元数据快照，不改动 CAD。按完整快照中的唯一时间线及参数记录数，从实际收到的记录总数中扣除首次读取量。比较结果时忽略易变的实体 token。基线重复行为零时无法计算降幅。新版 Bridge 的状态包含 `snapshot_summary=1`。

```powershell
uv run python tests/fusion/perf_benchmark.py --baseline $base --snapshot $doc --output "$bench/snapshot.json"
uv run python tests/fusion/v080_perf_gate.py "$bench/snapshot.json" --scenario snapshot --current
```

四孔板测试要求运行中的 Bridge 报告 `plate_recipe=1`。以下命令会新建并保留 12 个未保存文档。两版各预热一次，再交替执行五轮。比较 `batch.run` 往返耗时中位数，包括新建设计和批内验证。每次另测尺寸、体积、孔心、孔深和圆角，任一失败即停止。外部几何复核不计时。

```powershell
uv run python tests/fusion/perf_benchmark.py --baseline $base --plates --repeats 5 --output "$bench/plates.json"
uv run python tests/fusion/v080_perf_gate.py "$bench/plates.json" --scenario plates --current
```

配对脚本在整次任务包含完整计时数据时，分别累计 Bridge 主线程排队时间 `queue_ms` 和执行时间 `api_ms`。历史报告没有这些数据时不补零。P50 取中位数，P95、P99 按最近秩法计算。只有 5 个热样本时，后两者均等于最慢一次。失败率按失败次数除以实际尝试次数计算，包含预热。安装板要求每版至少 5 个热样本。配对脚本保留原始样本，失败时写出未完成标记并返回非零状态。[离线校验器](../tests/fusion/v080_perf_gate.py) 根据原始指标重算降幅，校验版本、数据完整性、业务结果等价性、几何验证和失败率。可用[已归档报告](test-report.md#perf-080)直接复核。

## 扩展和打包

1. 在工具目录声明动作和参数，在官方后端适配器或 Bridge 白名单中添加实现。MCP 进程不加载 `adsk`，加载项只在 Fusion 主线程操作模型。不要开放任意脚本和系统命令。
2. 补齐输入契约、失败路径及实机测试，同步更新[工具索引](tools.md#接口索引)和 [Skill](../skills/fusion-design/SKILL.md)。加载项变更后重新部署并重载。
3. 在项目根目录运行以下命令。Wheel 包含服务、Skill 和默认配置。完整源码 ZIP 另含加载项、Windows 维护脚本、集成模板与文档。

```powershell
uv build --wheel
.\.venv\Scripts\python.exe scripts\package.py
```
