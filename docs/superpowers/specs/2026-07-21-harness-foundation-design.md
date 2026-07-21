# RF-Agent Harness 基础能力优化技术方案

> 状态：Approved（2026-07-21），允许生成实施计划；代码仍按 P0 逐项复核后执行
>
> 基线提交：`aa6eac5fb08164416ec6264f847e0f5e7b867e81`
>
> 集成分支：`codex/harness-foundation`
>
> 维护方式：本文件是 P0/P1 基础改造的单一事实源；仅集成窗口更新状态
>
> 业界校准：[`docs/research/2026-07-21-industry-agent-harness-patterns.md`](../../research/2026-07-21-industry-agent-harness-patterns.md)

## 1. 结论先行

RF-Agent 已经具备 Agent demo 的主要元素：ReAct 循环、工具、Skill、Memory、Session、Trace 和父子 Agent 路由。但它目前还不能被视为一个可靠的 Harness，核心差距不是“功能不够多”，而是以下保障没有形成闭环：

1. 一次运行没有独立、不可混淆的上下文和结构化结果。
2. 工具权限主要依赖提示词、`readonly` 过滤和字符串黑名单，执行时缺少统一强制策略。
3. Trace、Memory、Session 存在隔离、路径或持久化正确性问题。
4. 核心状态机、权限边界和父子运行关系缺少回归测试。

本轮不重写项目，也不引入外部 Agent 框架。我们保留现有 `Agent` 循环和多 Agent 形态，只建立四个最小保障：

- **Run Contract**：一次运行有明确输入、上下文、状态和结果。
- **Tool Enforcement**：所有工具调用经过同一个执行入口和策略检查。
- **State Correctness**：Trace、Memory、Session 路径明确、隔离可靠、写入原子化。
- **Regression Gate**：关键不变量有测试，静态检查成为合入门禁。

评测体系、LLM-as-Judge、资金安全领域规则不进入本轮实现。基础 Harness 完成后，它们应作为 Harness 的调用者或扩展模块接入，而不是反向污染运行时。

## 2. 什么才算本项目的最小 Harness

本项目采用以下工程定义：

> Harness 是包裹 Agentic Loop 的可控执行环境。它负责构造运行上下文、约束能力、管理状态、记录过程，并以稳定结果结束一次运行。

因此，最小闭环必须满足：

```text
RunRequest
  -> RunContext
  -> Agent Loop
  -> Tool Policy + Execution
  -> Trace + State Persistence
  -> RunResult
```

仅仅“LLM 能调用工具并返回文本”属于 Agent demo；只有上面这条链路的关键不变量都可验证，才属于 Harness。

## 3. 设计原则与边界

### 3.1 已确认的硬约束

1. **功能完整性优先**：重构前先用 characterization tests 锁定现有可用行为；未经本文件明确批准，不删除能力、不改变默认用户体验。
2. **参考业界，不照搬框架**：只吸收官方实现中已经证明有价值的运行契约、guardrails、session、trace 和 durable execution 原则；不因“业内常见”引入当前没有需求的层。
3. **第一性原理**：每项设计从本项目真实失败模式出发，能够说明它保护了哪个不变量。
4. **少即是多**：新增 module、interface、adapter 或依赖前必须通过删除测试——删除它以后，复杂度是否会重新散落到多个调用方。
5. **兼容性变化必须显式**：安全收紧、存储迁移或公开 interface 改动必须在实施计划中列出旧行为、新行为和迁移方式。

### 3.2 第一性原理

- **一个运行入口**：CLI、父 Agent 和子 Agent 最终都调用同一个运行接口。
- **一个工具执行入口**：策略校验、执行、错误归一化和 Trace 不能分散在每个工具中。
- **执行时强制**：提示词和工具列表只改善模型行为，不承担安全保证。
- **显式状态优于模块全局变量**：工作目录、session、run、parent run 必须随上下文传递。
- **先正确，再优化**：P0/P1 不做工具并发、文件缓存、向量检索等性能扩展。
- **真实变化才建立 seam**：LLM 已有多个实现，保留统一 interface；文件存储目前只有一种实现，直接注入根路径，不新增空洞的 Repository 抽象。
- **测试穿过正式 interface**：不以测试便利为由暴露内部状态。

### 3.3 本轮非目标

- 不接入 LangGraph、OpenAI Agents SDK 或其他外部运行框架。
- 不实现评测集、Judge、版本对比和回归评分。
- 不实现资金安全规则、风险标签、交易拦截或领域知识库。
- 不实现多机调度、分布式 Trace、数据库存储或 Web UI。
- 不把无状态子 Agent 改成长期驻留 Agent，除非后续有数据证明创建成本是瓶颈。
- 不实现工具 DAG、并发调度、文件缓存和向量检索。

### 3.4 业界设计校准

只采纳能够保护当前闭环的运行时不变量：

| 官方设计 | 本项目采纳 | 本项目暂不采纳 |
|---|---|---|
| Anthropic：简单、可组合的 Agent loop 与清晰 ACI | 有界循环、明确停止条件、工具 interface 优先于 Prompt 约束 | 为框架完整性增加编排层 |
| OpenAI Agents SDK：结构化 RunResult、工具 guardrails、trace/span lineage | 单一运行结果、执行前 guardrail、run/parent 关联 | handoff、托管 tracing、框架级 orchestration |
| LangGraph：thread/checkpoint/store 生命周期分离，可恢复执行必须处理重放 | 区分 run/session/memory 身份；为将来重放保留稳定 tool_call_id | 数据库 checkpoint、图执行、跨进程恢复 |

当前 Coding/Daily 是 **agents-as-tools**：子 Agent 只完成委派任务并把结果交还主 Agent，主 Agent 保留最终回答权。P0 不引入 handoff 语义。

“少即是多”的删除测试落实为：P0 只新增两个稳定数据契约 module（run types、tool result types），运行循环仍由 `Agent` 实现；只有策略散落已被复现时才在 P0-02 抽出 `ToolExecutor`。

## 4. 当前基线

### 4.1 可复现检查

基于 Python 3.12.13 和基线提交：

| 检查 | 当前结果 | 解释 |
|---|---:|---|
| `uv run pytest -q` | 129 passed | 已有测试全部通过 |
| `ruff check .` | passed | 风格与基础 lint 通过 |
| `python -m compileall -q src tests` | passed | 语法编译通过 |
| `mypy src tests` | 14 errors / 5 files | LLM interface、stream 返回值、config 类型和 close 协议等仍不一致 |

### 4.2 测试覆盖结构性缺口

现有测试集中在 CLI 命令、重试、异常类型、路径工具函数和 SkillValidator。以下核心路径没有直接行为测试：

- `Agent.run()` 的完整工具循环和终止状态。
- Plan 模式在执行时阻止有副作用工具。
- 父子 Agent 的 run/trace 关联关系。
- 文件工具的 workspace 越界和符号链接逃逸。
- `TraceWriter` 的并发/嵌套运行隔离。
- Memory 实际落盘路径和损坏数据处理。
- Session 多实例隔离、原子保存和损坏恢复。
- 压缩前后 tool call 与 tool result 的协议完整性。

### 4.3 最小复现证据

在临时目录中直接调用当前实现，得到以下结果：

- 以 `.memory` 作为调用方传入路径时，`get_memory_dir()` 返回 `.memory/.memory`。
- 父运行调用 `start_trace()` 后，子运行再次调用 `start_trace()`；父运行恢复后写入的事件携带子运行的 trace_id。
- `_is_dangerous_op("echo ok; rm /tmp/demo")` 返回 `False`，`check_command_safety()` 也返回 `None`。

这些复现只调用纯本地实现，没有执行危险命令或访问用户数据。

### 4.4 功能完整性兼容矩阵

每个 P0 worktree 都必须声明它影响下表中的哪些能力，并提供对应回归证据：

| 能力域 | 当前必须保留的行为 | P0 允许的变化 |
|---|---|---|
| Agent Loop | 直接文本回答；单个和多个 tool calls；同步/异步工具；多轮迭代；最大迭代保护；ESC 中断 | `Agent.run()` 改为结构化结果，但 CLI 最终文本体验保持一致 |
| Multi-Agent | 主 Agent 可路由 Coding/Daily；子 Agent 保持无状态隔离；用户原始任务可传递；结果返回主 Agent | 增加 run/session/parent lineage；不增加新的 Agent 层级 |
| LLM Provider | DashScope、Kimi、Kimi Code/Anthropic、OpenAI 配置和运行路径；provider 切换；重试和取消 | 统一类型和错误契约；不删除 provider |
| Tool | 现有文件、代码、命令、浏览器、系统、搜索和 Memory 工具仍可按所属 Agent 使用 | Plan 模式执行时强制；越界拒绝；`PRIVILEGED` 工具增加明确确认 |
| Skill | SKILL.md 扫描、tag 过滤、自动触发、手动激活、优先级排序、`/skills` 查看 | 修复错误元数据和生命周期；不删除现有 Skill 内容 |
| Context | 历史消息保留；达到阈值时压缩；保留最近消息；压缩回调仍可触发 Life Memory | 压缩边界改为完整交互组；无效消息历史显式失败 |
| Memory | Core/Life 两层文件；recall/update/consolidate；压缩时自动沉淀 | 统一真实根目录、原子写、schema 校验；旧数据可迁移 |
| Session | 按工作目录恢复和保存；`/clear` 归档；跨启动恢复 | 在兼容默认 session 的基础上增加显式 session_id；损坏文件不再静默当作空会话 |
| CLI | `/help`、`/clear`、`/history`、`/tools`、`/skills`、`/plan`、`/exec`、`/provider`、`/exit`；token 展示 | 只适配结构化 RunResult 和后续 session 参数，不删除命令 |
| Trace/Log | 运行、LLM 和工具过程仍可排查；普通日志不阻断主流程 | Trace 改为 per-run、默认元数据和脱敏；故障可观察 |

显式批准的基础行为变化只有三类：

1. 公开运行 interface 从“字符串或异常”收敛为 `RunResult`，由 CLI adapter 保持面向用户的文本输出。
2. 高风险工具从默认直接执行收紧为策略拒绝或人工确认。
3. 损坏或不兼容的持久化数据从“静默当作空数据”改为“保留现场并报告错误”。

除此之外的行为变化均视为回归，必须停止合并并回到设计评审。

## 5. 待处理问题总表

状态约定：`OPEN` 未开始，`IN_PROGRESS` 进行中，`DONE` 已满足验收标准，`DEFERRED` 明确暂缓。

### 5.1 P0：不修复就不能称为可靠 Harness

| ID | 状态 | 问题与证据 | 风险 | 目标结果 |
|---|---|---|---|---|
| P0-01 | OPEN | `Agent.run()` 只返回字符串；工具异常被 `_execute_tool_call()` 捕获后转换为普通文本 | 调用者无法可靠区分成功、失败、中断和达到迭代上限 | 建立 `RunRequest / RunContext / RunResult / ToolExecutionResult`，失败语义结构化 |
| P0-02 | OPEN | 文件工具直接 `resolve()` 后读写任意路径；`run_shell` 无工作目录和路径约束；命令保护依赖字符串黑名单；Plan 模式只过滤发给模型的定义 | 模型可越过 workspace 或通过 shell 组合绕开规则；Plan 模式没有执行时保证 | 所有工具调用经过统一策略；文件 canonical path 必须位于 workspace；Plan 模式执行时拒绝副作用；原始 shell 每次执行前确认 |
| P0-03 | OPEN | 同一个 `TraceWriter` 被父子 Agent 共用，`start_trace()` 改写共享 `_trace_id`；默认记录完整 prompt、参数和结果；写入失败完全吞掉 | 父子事件串线，敏感内容落盘，Trace 失败不可发现 | 每次运行绑定独立 trace context，记录 parent-child lineage；默认元数据模式；集中脱敏；Trace 降级可观测 |
| P0-04 | OPEN | 调用方把 `.memory` 目录传给 `get_memory_dir(project_root)`，函数再次追加 `.memory`，实际可能写到 `.memory/.memory`；参数名在 `cwd/project_root/memory_dir` 间混用 | 启动读取、工具检索和自动沉淀可能访问不同位置，记忆看似成功实则丢失 | 只接受明确的 `memory_root: Path`；所有调用共享同一根目录；关键写入原子化；错误不再伪装为空数据 |
| P0-05 | OPEN | Session 仅按 cwd 映射为单一文件；并发实例互相覆盖；直接 `write_text()`；加载损坏 JSON 时静默返回空会话 | 多窗口丢失历史，崩溃中断可能损坏文件，故障被误判为“没有历史” | 显式 `session_id`；schema version；临时文件 + replace；损坏文件隔离并报告 |
| P0-06 | OPEN | 压缩按消息条数切片，可能拆开 assistant tool call 和对应 tool result；最新 summary 后新增的 system/skill 消息可能被重复拼接 | LLM 请求协议非法、上下文语义断裂、Skill 重复注入 | 定义消息序列不变量；压缩以完整 turn/tool-call group 为单位；构建请求时去重并验证 |
| P0-07 | OPEN | 核心路径无回归测试；Mypy 有 14 个错误；默认 `uv sync` 不安装 Ruff/Mypy；仓库无自动化检查配置 | 重构无法证明不破坏运行时，多个窗口合并后风险快速累积 | 为每个 P0 不变量增加测试；最终 pytest/Ruff/Mypy/compileall 全绿；统一开发依赖和检查命令 |

### 5.2 P1：P0 稳定后提升可维护性和可用性

| ID | 状态 | 问题与证据 | 处理方向 |
|---|---|---|---|
| P1-01 | OPEN | Skill 依赖在 Agent 构造时验证，但真实工具在构造后才注册；router Skill 声明的工具与所在 Agent 实际工具不一致 | 工具注册完成后统一校验；无效 Skill fail-fast 或显式禁用；修正 router/coding/daily 元数据 |
| P1-02 | OPEN | Skill 停用只移除 `_active_skills`，已经注入的 system prompt 仍永久存在；再次激活会重复注入 | active skill 作为运行时派生上下文，不永久追加到历史；停用立即生效 |
| P1-03 | OPEN | 压缩阈值固定为 16K，未使用模型窗口；在 LLM 响应后才判断压缩，无法预防下一次请求超窗 | 使用模型预算和预估 token 在请求前决策；保留安全余量；补充大上下文测试 |
| P1-04 | OPEN | 记忆检索使用简单 `query.split()` + substring；中文和长问题召回不稳定；LLM 整合结果校验弱 | 先做规范化、确定性关键词匹配和 schema 校验；没有数据前不引入向量库 |
| P1-05 | OPEN | `ILLMClient` 的 config、stream、close interface 与实现不一致，Mypy 已暴露；资源关闭生命周期不统一 | 收敛一个真实 interface；为 OpenAI/Anthropic adapter 建 contract tests |
| P1-06 | OPEN | 工具普遍用带 emoji 的字符串表达错误，调用者只能解析自然语言；命令 exit code 1 被泛化成“无匹配” | Harness 内部保留结构化错误码、退出码和可重试属性，只在 CLI adapter 格式化文本 |
| P1-07 | OPEN | 文档与实现漂移：旧 TODO 中部分方案已经落地，部分路径和迭代数过时；Daily Agent 文档列出的工具与代码不一致 | 完成 P0 后同步 README/architecture；旧 TODO 增加 superseded 状态或归档索引 |
| P1-08 | OPEN | 多 Session 缺少 CLI 选择和显式命名体验 | 在 P0 存储隔离之上增加最小 `--session` / `/session` 交互，不做复杂会话管理 UI |
| P1-09 | OPEN | 系统工具、网络工具的权限粒度只有 readonly 布尔值 | 根据真实工具需求扩展最小 policy；没有第二种策略前不建立插件式策略框架 |
| P1-10 | OPEN | 当前 ESC 只能终止本次运行；没有持久化 checkpoint、pending action 或副作用重放规则 | 仅在真实长任务暂停/恢复需求出现后，设计 durable resume、幂等工具调用、超时和取消语义 |

### 5.3 明确暂缓的优化

| 项目 | 状态 | 原因 |
|---|---|---|
| 只读工具并发、工具 DAG | DEFERRED | 当前首要问题是执行正确性和权限；并发会放大 Trace、状态和排序问题 |
| 文件读取缓存、长期复用子 Agent | DEFERRED | 尚无性能测量；无状态子 Agent 当前提供了更好的隔离和更低心智负担 |
| 倒排索引、向量记忆检索 | DEFERRED | 当前 Memory 路径和写入正确性尚未保障，先修数据源 |
| 分层摘要、复杂信息提取器 | DEFERRED | 先确保消息协议完整和预算时机正确，再根据失败样本优化质量 |
| OS 级沙箱、容器隔离 | DEFERRED | 是长期增强项；P0 先采取工作区约束、最小能力和显式确认 |
| Replay、Eval、Judge、资金安全领域模块 | DEFERRED | 依赖稳定 RunResult、Trace 和测试入口；基础 Harness 完成后单独设计 |

## 6. 既有 TODO 对账

现有 `.docs/todo/` 不删除，但它们不再直接作为实施入口：

| 既有文档 | 当前判断 | 新归属 |
|---|---|---|
| `security-enhancement.md` | 问题仍有效，但“扩充黑名单”不能作为安全保证 | P0-02、P0-03 |
| `error-handling-improvement.md` | 日志和 LLM 重试已部分实现；结构化失败仍未完成 | P0-01、P1-05、P1-06 |
| `memory-retrieval-optimization.md` | 优化方向暂缓，必须先修路径和持久化正确性 | P0-04、P1-04 |
| `session-store-optimization.md` | 多 session 诉求仍有效 | P0-05、P1-08 |
| `context-compression-improvement.md` | 质量优化暂缓，协议完整性和触发时机优先 | P0-06、P1-03 |
| `skill-trigger-improvement.md` | ASCII 词边界和 priority 已实现；生命周期问题仍在 | P1-01、P1-02 |
| `sub-agent-state.md` | 不采纳“先加缓存”；保留无状态设计 | DEFERRED |
| `tool-concurrency.md` | 不进入 P0/P1 | DEFERRED |

## 7. 目标架构

```mermaid
flowchart LR
    CLI["CLI adapter"] --> Runtime["AgentRuntime.run"]
    Runtime --> LLM["ILLMClient seam"]
    Runtime --> Executor["ToolExecutor.execute"]
    Executor --> Policy["Tool policy"]
    Executor --> Handlers["Tool implementations"]
    Runtime --> Trace["Per-run Trace sink"]
    Runtime --> Session["SessionStore"]
    Runtime --> Memory["MemoryStore"]
    Executor --> Child["Child AgentRuntime"]
    Child -. "parent_run_id" .-> Runtime
```

### 7.1 外部运行 interface

目标不是增加大量类，而是把调用者必须知道的内容压缩为一个稳定 interface：

```python
@dataclass(frozen=True)
class RunRequest:
    message: str
    session_id: str
    mode: RunMode = RunMode.EXECUTE
    parent_run_id: str | None = None

@dataclass(frozen=True)
class RunContext:
    run_id: str
    session_id: str
    parent_run_id: str | None
    agent_name: str
    workspace_root: Path
    mode: RunMode

@dataclass(frozen=True)
class RunResult:
    run_id: str
    status: RunStatus
    content: str
    iterations: int
    usage: TokenUsage
    error: RunError | None = None
    diagnostics: tuple[RunDiagnostic, ...] = ()
```

这里的 `AgentRuntime` 是目标 module 的职责名称，P0 可以继续由现有 `Agent` 类实现，不要求为了命名额外创建一层包装。

约束：

- `run_id` 每次调用唯一，子 Agent 不能复用父 run_id。
- `session_id` 表示会话归属，父子 Agent 可以共享 session_id。
- 子 Agent 必须携带 `parent_run_id`，形成可查询调用树。
- `workspace_root` 在运行开始时 canonicalize，运行中不可改变。
- `RunStatus` 区分 `COMPLETED / FAILED / INTERRUPTED / MAX_ITERATIONS`；其中 P0 的 `INTERRUPTED` 仅表示“本次运行已终止，调用者必须重新发起”，不承诺暂停后恢复。
- 每次运行只产生一个终态；工具失败可以作为结构化 observation 交回模型恢复，不自动把整次 run 判定为失败。
- P0 不暴露名不副实的 `pending_actions`；只有 P1-10 同时实现 checkpoint、恢复入口和副作用幂等语义时才增加。
- CLI 只负责把 `RunResult` 格式化给用户，不参与运行状态判断。

### 7.2 ToolExecutor 深模块

所有工具，无论来自主 Agent、Coding Agent 还是 Daily Agent，都必须走：

```text
lookup -> validate arguments -> authorize -> approve if needed
       -> re-authorize -> execute -> normalize result -> trace
```

它只暴露一个 interface：

```python
await executor.execute(tool_call, run_context) -> ToolExecutionResult
```

首期 policy 保持最小：

- `READ`：Plan/Execute 可用，但仍受 workspace 或显式 system scope 约束。
- `WRITE`：仅 Execute 可用；workspace 写入必须在 canonical root 内。
- `PRIVILEGED`：shell、启动应用、浏览器写操作等；仅 Execute 可用，并按默认策略确认。

安全规则：

1. Plan 模式在 executor 再次校验，不能只依赖工具列表过滤。
2. 文件路径使用 `resolve(strict=False)` 后通过 `Path.is_relative_to(workspace_root)` 判断；对已存在父路径解析符号链接，阻止 symlink escape。
3. `run_shell` 可以继续注册，但归类为 `PRIVILEGED`，每次执行前必须确认。
4. shell 字符串黑名单只保留为附加拒绝规则，不能作为授权依据。
5. P0 禁止无人管理的 background 进程；需要时后续设计显式 process handle。
6. 所有拒绝都返回结构化 `POLICY_DENIED`，同时进入 Trace。
7. 人工确认只表达意图，不替代 policy；等待确认后必须用最终参数和当前上下文重新授权。

### 7.3 Per-run Trace

`TraceWriter` 不再保存“当前 trace_id”。运行开始时创建绑定对象：

```python
trace = trace_writer.for_run(run_context)
trace.event("run_started", ...)
```

最低事件集合：

- `run_started`
- `llm_request`
- `llm_response`
- `tool_requested`
- `tool_completed` / `tool_denied`
- `run_completed` / `run_failed` / `run_interrupted`

身份映射固定为：`run_id == trace_id`；`session_id` 作为同一会话的 group identity；`parent_run_id` 作为父 trace/span identity。P0 不再额外生成第二套难以关联的 trace 标识。

默认只记录：模型、消息角色与长度、工具名、耗时、状态、token usage、error code。完整 prompt、工具参数和工具结果必须显式开启，并经过统一脱敏；API key、authorization、cookie、token、private key 等键永不明文记录。

Trace 失败不阻断 Agent，但必须写入普通日志并累计到 `RunResult` 的 diagnostics，不能完全静默。

### 7.4 MemoryStore 与 SessionStore

两者均采用具体文件实现，不提前创建抽象 adapter：

```python
memory_store = MemoryStore(memory_root: Path)
session_store = SessionStore(session_root: Path)
```

共同规则：

- 根目录只在 composition root 计算一次，再显式注入。
- 文件包含 `schema_version`。
- 写入流程为同目录临时文件、flush、`os.replace()`。
- JSON 解析或 schema 校验失败时，保留原文件、返回明确错误；不得伪装为空数据。
- Store 的测试直接使用 `tmp_path`，不需要 InMemory adapter。

Session 最小键为 `session_id`，cwd 作为 metadata 而不是唯一身份。Memory 本轮仍可保持个人全局根目录，不额外引入 project/user 多租户模型。

### 7.5 消息与压缩不变量

P0 不急于抽出新的 Conversation 类，先在现有 runtime 内建立并测试以下不变量：

1. assistant 消息声明的每个 tool call，都有且只有一个对应 tool result。
2. tool result 不得出现在对应 assistant tool call 之前。
3. 压缩边界不能落在一组 assistant tool calls 与 tool results 中间。
4. system、active skill、summary 和普通历史各有唯一来源，不重复拼接。
5. 发送给 LLM 前执行轻量校验；发现无效历史时 fail-fast 并保留现场。

如果实现后这组逻辑仍使 `Agent` 过深，再在 P1 抽取内部 `ConversationState` module；P0 不先造抽象。

## 8. P0 实施顺序

### P0-00：基线与协作入口

- 状态：`IN_PROGRESS`
- 分支：`codex/harness-foundation`
- 内容：接入远程 main、固定基线、建立本方案、忽略 `.worktrees/`。
- 完成标准：方案经用户确认，生成逐任务实施计划。

### P0-01：运行契约与核心状态机测试

- 建立 `RunRequest / RunContext / RunResult` 和结构化错误。
- 用 Fake LLM 覆盖：直接回答、单工具、多轮工具、工具失败、中断、最大迭代。
- 更新 CLI 和父子 Agent 调用方，不长期保留双 interface。
- 明确当前 Coding/Daily 为 agents-as-tools；子 run 共享 session_id、使用独立 run_id 并携带 parent_run_id。
- 验收：调用者无需解析文本即可判断运行状态；每次运行只有一个终态；主 Agent 保留最终回答权；原有用户输出行为保持可用。

### P0-02：工具策略与工作区安全

- 在单一 executor 强制 mode、effect 和 scope。
- 所有文件/代码工具接收注入的 workspace root。
- 覆盖 `..`、绝对路径、相似前缀目录、symlink escape、Plan 模式伪造调用、shell 组合命令。
- 验收：未授权调用在 handler 执行前被拒绝；拒绝结果和 Trace 一致。

### P0-03：Trace 隔离、调用树与脱敏

- Trace 绑定 RunContext，不使用共享可变 trace_id。
- 父子 run 记录 lineage。
- 默认元数据模式和敏感键脱敏。
- 验收：嵌套父子运行和两个并发运行的事件不串线；敏感测试数据不出现在 JSONL。

### P0-04：Memory 路径与持久化正确性

- 统一 `memory_root` 语义并修复 `.memory/.memory`。
- 增加 schema 校验、原子写和损坏文件错误。
- 验收：启动注入、recall、life memory、consolidate 访问同一根目录；失败不会覆盖原数据。

### P0-05：Session 隔离与原子保存

- 引入显式 `session_id` 和 schema version。
- 支持同 cwd 多 session，不做复杂 UI。
- 增加原子保存和损坏文件隔离。
- 验收：两个 session 交错保存互不覆盖；模拟中断后至少一个完整版本可读。

### P0-06：上下文协议完整性

- 将消息按完整交互组选择压缩边界。
- 去除 Skill/system/summary 重复来源。
- 发送 LLM 前验证 tool call/result 配对。
- 验收：包含多个 tool calls 的长会话压缩后仍满足协议不变量。

### P0-07：统一质量门禁

- 修完当前 Mypy 错误或明确收窄检查配置，不使用无依据的 ignore。
- 合并 dev 依赖声明，提供单一验证命令。
- 增加最小 CI：pytest、Ruff、Mypy、compileall。
- 验收：四项检查全绿，README 写明同一组本地命令。

依赖关系：

```text
P0-01 -> P0-02
      -> P0-03
      -> P0-06

P0-04 与 P0-05 可独立进行

全部 P0 -> P0-07 -> 合入 main 候选
```

## 9. P1 实施顺序

P1 只在全部 P0 验收后开始：

1. `P1-01/P1-02`：Skill 配置验证和动态上下文生命周期。
2. `P1-05/P1-06`：LLM adapter contract 与统一错误语义。
3. `P1-03`：模型感知的上下文预算和请求前压缩。
4. `P1-04`：Memory 检索与整合结果校验。
5. `P1-08/P1-09`：Session 最小交互和按真实需求细化权限。
6. `P1-10`：有真实长任务需求后再补 durable resume、幂等、超时和取消。
7. `P1-07`：清理文档漂移、标记旧 TODO 状态。

P1 完成后再为 Eval/资金安全方向做独立设计评审。

## 10. 测试策略

### 10.1 原则

- 默认测试不访问真实 LLM、网络、用户主目录和系统应用。
- Fake LLM 返回预先定义的 assistant/tool-call 序列。
- 文件、Memory、Session、Trace 使用 `tmp_path`。
- 测试可观察结果和 interface，不断言私有字段或具体实现步骤。
- 每个 bug 先写能失败的测试，再修改实现。

### 10.2 必须新增的测试组

```text
tests/runtime/test_run_contract.py
tests/runtime/test_tool_loop.py
tests/runtime/test_context_integrity.py
tests/tools/test_policy_enforcement.py
tests/tools/test_workspace_scope.py
tests/trace/test_trace_lineage.py
tests/trace/test_trace_redaction.py
tests/memory/test_memory_store.py
tests/session/test_session_store.py
tests/llm/test_client_contract.py       # P1
tests/skills/test_skill_lifecycle.py    # P1
```

路径是建议落点，可在实施计划中根据现有包结构微调；不为了目录美观移动无关测试。

### 10.3 合入门禁

```bash
uv run pytest -q
uv run ruff check .
uv run mypy src tests
uv run python -m compileall -q src tests
```

不设覆盖率百分比 KPI；必须覆盖本文件声明的关键不变量和失败路径。

## 11. Worktree 多窗口协作协议

### 11.1 分支角色

- `main`：稳定基线，不直接开发。
- `codex/harness-foundation`：集成分支；维护本文件、合并任务、跑完整回归。
- `codex/harness-<issue-id>-<slug>`：单问题实现分支。

建议目录：

```text
.worktrees/
  p0-01-runtime-contract/
  p0-02-tool-safety/
  p0-03-trace-context/
```

只在任务真实启动时创建 worktree，不预建 P1。

### 11.2 单任务交付约定

每个窗口只认领一个 ID，并在交付时提供：

```text
Issue: P0-xx
Branch: codex/harness-p0-xx-...
Commit: <sha>
Changed: <files/modules>
Tests: <commands and results>
Risks: <remaining risk or none>
```

只有集成窗口更新本文件的状态，避免多个 worktree 冲突修改任务表。

### 11.3 并行限制

- 同时修改 `src/quangan/agent/agent.py` 的任务不得并行合并。
- P0-01 先完成；P0-02、P0-03、P0-06 再基于它启动。
- P0-04 和 P0-05 可与 Agent runtime 工作并行，因为文件范围独立。
- 每次合并一个任务后先跑完整门禁，再合下一个。
- 不在任务分支顺手修复无关问题；新发现问题先登记，再决定优先级。

## 12. 风险与控制

| 风险 | 控制方式 |
|---|---|
| 运行 interface 改动影响 CLI 和子 Agent | P0-01 单独完成；Fake LLM 先锁定现有成功路径 |
| 工具策略过严降低可用性 | 默认安全；通过明确配置逐项放开，不通过提示词隐式绕过 |
| Trace 脱敏后调试信息不足 | 默认 metadata；本地显式 debug 模式可记录脱敏后的内容 |
| Store 迁移导致旧数据不可读 | 先读取旧 schema，写入新 schema；迁移前保留备份，不原地破坏 |
| 多 worktree 修改核心文件冲突 | 按依赖串行核心任务，只并行独立 store 模块 |
| 改造范围膨胀 | 所有新需求必须映射到 P0/P1 验收标准，否则登记为 DEFERRED |

## 13. 基础 Harness 完成定义

当且仅当以下条件全部满足，才宣布 demo 已具备基础 Harness 能力：

- 每次运行产生唯一 `run_id`、结构化 `RunResult` 和明确终止状态。
- 父子 Agent 调用可通过 `parent_run_id` 完整关联。
- 所有工具调用在执行前经过统一 policy；Plan 模式和 workspace 限制由代码强制。
- 默认 Trace 不泄露 prompt、密钥和完整工具内容，且运行之间不串线。
- Memory 和 Session 根路径唯一、写入原子、损坏可报告、并发不互相覆盖。
- 上下文压缩不会破坏 tool call/result 协议。
- pytest、Ruff、Mypy、compileall 全部通过。
- README 和架构文档与实际 interface、命令和工具集一致。

达到这里以后，再进入下一份独立方案：`Harness Eval 基础闭环`；资金安全评测 Agent 在 Eval 基础闭环稳定后设计。
