# Agent Harness 业界设计模式校准

> 调研日期：2026-07-21
>
> 适用范围：RF-Agent P0/P1 基础改造
>
> 来源边界：仅使用 Anthropic、OpenAI、LangChain/LangGraph 官方文档；本文提炼设计不变量，不建议直接引入这些框架。

## 1. 结论

业界优秀 Harness 的共同点不是功能菜单更多，而是少数运行时不变量完整闭环：

1. 一次运行有明确的输入、身份、终止条件和结构化结果。
2. 模型提出工具调用，运行时决定是否允许并负责执行；安全边界不能只靠提示词。
3. 会话状态、单次运行状态和长期记忆是不同生命周期，不应混成一个文件或全局对象。
4. Trace 跟随一次运行传播，并默认控制敏感数据暴露。
5. 一旦支持暂停和恢复，就必须同时定义可持久化状态、稳定游标和副作用重放语义；否则应把暂停定义为本次运行的终止，而不是制造“伪恢复”。
6. 复杂度必须由已经发生的需求或失败样本购买。多 Agent、DAG、数据库 checkpoint、并发工具都不是 Harness 成立的前提。

这与 RF-Agent 已确定的四个最小保障一致：`Run Contract`、`Tool Enforcement`、`State Correctness`、`Regression Gate`。当前方向不需要换框架，但应使用下面的业界不变量进一步收紧 P0/P1 验收标准。

## 2. 如何理解“功能完整性”

本项目的功能完整性不等于复刻 OpenAI Agents SDK 或 LangGraph 的全部能力，而是：

> 对 RF-Agent 已经承诺支持的每条主路径，都能从入口走到可判定的终态；成功、失败、拒绝和状态写入都具有稳定语义，并有测试证明关键不变量。

因此，P0 的最小完整闭环应当是：

```text
RunRequest
  -> immutable RunContext
  -> bounded agent loop
  -> policy-enforced tool execution
  -> transcript/session + trace persistence
  -> exactly one terminal RunResult
```

每个箭头都要覆盖正常路径和失败路径。暂不支持的能力必须明确返回“不支持”或被排除在公开接口之外，不能以半成品状态存在。

Anthropic 的官方总结是：从最简单的方案开始，只在确有需要时增加复杂度；成功实现通常依赖简单、可组合模式，而不是复杂框架。其三个核心原则是保持简单、提高执行透明度、认真设计并测试 Agent-Computer Interface（ACI）。[Anthropic: Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)

## 3. Anthropic：简单性和 Agent Loop

### 3.1 值得采纳

#### A. 先区分固定工作流与自主 Agent

Anthropic 把 workflow 定义为代码预设路径，把 agent 定义为由模型动态决定过程和工具使用。它建议：明确任务优先使用可预测 workflow，只有开放问题才使用 agent；Agent 会用延迟和成本换取灵活性。[官方说明](https://www.anthropic.com/engineering/building-effective-agents#when-and-when-not-to-use-agents)

对 RF-Agent 的含义：

- 保留一个最小 ReAct loop，不把 Memory、Session、Skill 和父子 Agent 分别发展成独立编排引擎。
- 确定性的安全检查、路径校验、压缩协议校验必须用代码完成，不能交给 LLM 判断。
- 只有“下一步做什么”可由模型决定；“能不能做、怎样记录、何时停止”归 Harness 决定。

#### B. Agent 的本质是“环境反馈驱动的有界循环”

Anthropic 描述的 Agent 实现可以很直接：模型使用工具，从真实环境结果获得反馈并继续；同时应允许人工检查点，并设置最大迭代等停止条件。[官方说明](https://www.anthropic.com/engineering/building-effective-agents#agents)

对 RF-Agent 的含义：

- P0-01 必须把 `max_iterations` 作为公开运行契约的一部分，并产生明确的 `MAX_ITERATIONS` 终态。
- 每个工具结果必须真实回填对话；工具异常不能伪装成普通成功文本。
- RunResult 必须由 Harness 生成，不能靠解析模型最后一句话判断是否完成。

#### C. 工具 interface 比堆 Prompt 更重要

Anthropic 要求像设计 HCI 一样设计 ACI：工具描述应说明用法、边界和错误场景，参数应尽量让错误难以发生，并用真实样本测试模型如何调用工具。[官方说明](https://www.anthropic.com/engineering/building-effective-agents#appendix-2-prompt-engineering-your-tools)

对 RF-Agent 的含义：

- P0-02 的 ToolExecutor 负责强制策略；P1 再优化工具描述和 schema，二者职责不能互换。
- 相近工具应有清楚边界；路径、mode、effect 等信息使用结构化字段，不藏在说明文字中。
- 新工具必须有 contract test：合法参数、非法参数、策略拒绝、handler 失败。

### 3.2 暂不采纳

- Prompt chaining、routing、parallelization、orchestrator-workers、evaluator-optimizer 是按问题选择的模式，不是基础 Harness 的必装模块。[Anthropic 的模式目录](https://www.anthropic.com/engineering/building-effective-agents#building-blocks-workflows-and-agents)
- 当前不引入自动 evaluator loop、多数投票或动态 worker graph；这些只有在 Eval 阶段有测量证据后再设计。
- 不因为官方文章列出 MCP 或框架就替换现有 tool interface；P0 的目标是修复不变量，而不是迁移技术栈。

## 4. OpenAI Agents SDK：运行契约和执行边界

### 4.1 Run 与 Result

OpenAI Agents SDK 的 Runner loop 有清楚的三类推进：返回最终输出则结束；发生 handoff 切换 active agent；产生 tool call 则执行、追加结果并继续。超过 `max_turns` 会失败而不是继续失控运行。[OpenAI: Running agents](https://openai.github.io/openai-agents-python/running_agents/)

其结果对象把面向用户的 `final_output`、本轮新增 items、最后 active agent、原始响应、guardrail 结果、usage、interruptions 和可恢复 state 分开暴露；流式运行只有在事件流完全结束后才算完成。[OpenAI: Results](https://openai.github.io/openai-agents-python/results/)

#### 值得采纳

- `RunResult` 是唯一终态出口；CLI 只格式化结果。
- 结果至少包含 `run_id / status / content / iterations / usage / structured error / diagnostics`。
- tool call 和 tool result 是 transcript 的结构化 items，不压平成不可逆字符串。
- 最大迭代是正常可观测终态，不应抛失上下文的通用异常。
- 如果以后做 streaming，必须等完整事件流关闭后才能写最终 Session/RunResult；P0 不需要为尚未存在的 streaming 预造抽象。

#### 暂不采纳

- 当前没有 handoff，也没有多种 final output type，所以不照搬 `last_agent`、泛型 output union 等字段。
- 当前不提供 server-managed conversation state、stream cancel protocol 或完整 replay state；没有调用者需求的字段不进入 P0 interface。
- 不直接依赖 OpenAI Agents SDK，避免改变现有 Anthropic/OpenAI 双 adapter 边界。

### 4.2 Agents-as-tools 与 Handoff 必须二选一地表达语义

OpenAI 官方把常见多 Agent 编排分成两类：

- **Agents as tools**：manager 保持对会话和最终回答的控制，specialist 只完成有边界的子任务。
- **Handoffs**：triage agent 把当前会话交给 specialist，specialist 成为后续 active agent。

[OpenAI: Agent orchestration](https://openai.github.io/openai-agents-python/multi_agent/)

#### 值得采纳

RF-Agent 当前父 Agent 调用 Coding/Daily Agent 后再综合结果，更接近 agents-as-tools。P0 应明确这一语义：

- parent run 保持会话所有权和最终输出责任。
- child run 使用新的 `run_id`，携带 `parent_run_id`，返回结构化 RunResult。
- child 不偷偷替换 parent 的 system prompt、session owner 或 trace identity。

#### 暂不采纳

- 不同时增加 handoff。只有出现“specialist 必须直接接管后续用户对话”的真实用例时，才设计 active-agent 与会话所有权迁移。
- 不抽象通用 multi-agent graph；当前一个 parent-child contract 足够。

### 4.3 Guardrails 与 ToolExecutor

OpenAI 官方明确区分：agent input guardrail 只在链路第一个 agent 运行，output guardrail 只检查最终 agent 输出；需要覆盖每次函数工具调用时，必须使用执行前后的 tool guardrail。[OpenAI: Guardrails](https://openai.github.io/openai-agents-python/guardrails/)

官方还指出，并行 input guardrail 虽然降低延迟，但失败前模型可能已经消耗 token 甚至执行工具；阻塞 guardrail 才能保证失败时副作用尚未发生。[同一官方页面的 Execution modes](https://openai.github.io/openai-agents-python/guardrails/#execution-modes)

#### 值得采纳

- P0-02 的强制顺序保持：`lookup -> validate -> authorize -> approve if needed -> re-authorize -> execute -> normalize -> trace`。审批是人的意图确认，不替代执行时 policy；审批等待期间环境或参数可能变化，因此执行前要再次授权。
- 所有有副作用工具使用阻塞式执行前授权；Plan 模式、workspace scope 和人工确认都在 handler 之前完成。
- policy denial 结构化返回并写 Trace；不能只从模型可见工具列表中隐藏。
- 输入合法性、安全授权、业务语义校验是不同概念。P0 只实现前两项；领域 guardrail 留给资金安全阶段。

#### 暂不采纳

- 不引入“另一个 LLM 做 guardrail”。确定性权限和路径边界必须由代码判断。
- 不实现并行 guardrail；当前没有延迟数据证明值得承担副作用竞态。
- 不照搬 SDK 多层 tripwire/exception 类层次；RF-Agent 只需稳定 error code 与终态映射。

### 4.4 Session 不是 Run，也不是长期 Memory

OpenAI Session 为一个明确 `session_id` 自动维护跨多次 run 的会话历史，并明确要求不要同时叠加多种 continuation 机制。[OpenAI: Sessions](https://openai.github.io/openai-agents-python/sessions/)

#### 值得采纳

- `session_id` 是多轮会话标识，`run_id` 是一次执行标识，两者不能互相代替。
- 一个 run 只选择一种历史来源；RF-Agent P0 选择本地 SessionStore，不再同时从多个隐式路径拼历史。
- Session 保存完整规范化 transcript；Memory 仅保存跨会话的长期事实或偏好。
- 显式 session identity 支持同一 cwd 下多个会话；cwd 只能是 metadata。

#### 暂不采纳

- 不增加 Redis、SQLAlchemy、加密 Session 等 adapter；当前单机文件存储配合 schema、原子写和损坏隔离即可。
- 不提前创建通用 Session protocol；出现第二种真实实现时再抽象。

### 4.5 Tracing 跟随运行上下文传播

OpenAI 官方 tracing 为 Runner、agent、generation、function tool、guardrail 和 handoff 建立层级 span，并使用 `contextvar` 跟踪当前 trace；运行配置允许关闭敏感输入输出记录。[OpenAI: Tracing](https://openai.github.io/openai-agents-python/tracing/)

#### 值得采纳

- 每个 run 有不可变 trace identity；parent-child 通过 lineage 关联，不能改写共享 writer 的“当前 trace_id”。
- 身份保持单一含义：`run_id` 标识一次执行，`trace_id` 标识该执行的端到端 Trace，`session_id` 关联多次运行，`parent_run_id/parent_span_id` 表达调用树；不能用一个可变字段兼任这些身份。
- 最小事件层级保持 `run -> model turn/tool call -> result`，足以定位 Agent loop。
- 敏感正文默认不记；显式 debug 模式也必须统一脱敏。
- Trace export 失败不应破坏主任务，但必须进入日志和 RunResult diagnostics。

#### 暂不采纳

- P0 不实现通用 span processor、远程 exporter 或 observability vendor adapter。
- 不记录完整 prompt、原始工具参数和结果作为默认行为。

## 5. LangGraph：持久化、恢复与中断的不变量

### 5.1 Checkpoint 与长期 Store 是两套生命周期

LangGraph 官方将 checkpointer 定义为单个 thread 的执行状态快照，用于会话连续性、human-in-the-loop 和故障恢复；store 用于跨 thread 的长期事实和偏好。[LangGraph: Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)

#### 值得采纳

- RF-Agent 的 Session 接近 thread-scoped state，Memory 接近 cross-session store；目录和 API 必须分离。
- 写入必须带 schema version，失败不伪装为空状态，保证最近一个完整版本可恢复。
- `session_id` 是加载会话状态的稳定游标，但绝不能复用为 `run_id`。

#### 暂不采纳

- P0 不需要逐节点 checkpoint、time travel、pending writes 或数据库 checkpointer。
- 当前 Agent loop 很短，先做 run 级原子 Session 保存；只有真实长任务恢复需求出现后，才把 checkpoint 粒度下沉到 tool/turn。

### 5.2 “可暂停”必须包含“可恢复”

LangGraph interrupt 会先通过持久化层保存状态，再以相同 `thread_id` 恢复；resume payload 必须可序列化。恢复时包含 interrupt 的节点会从头重新执行，而不是从 Python 代码中间继续。[LangGraph: Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)

#### 值得采纳

RF-Agent P0 需要做一个明确选择：

1. **当前推荐**：CLI 内同步询问并立即批准/拒绝，不宣称支持跨进程 resume；拒绝产生确定的 tool denial 或 run 终态。
2. **P0 对 ESC 的选择**：保留 `INTERRUPTED`，但明确把它定义为“本次运行已经终止，调用者必须重新发起”，而不是可恢复暂停，因此不暴露 `pending_actions`。
3. **未来可选**：若要跨窗口/跨进程等待批准，则必须同时持久化 `RunState + pending action + session cursor`，并提供显式 resume interface。

`RunStatus.INTERRUPTED` 不能只是一个名字。如果没有可恢复快照，它应被定义为“本次运行已终止，调用者需重新发起”，或暂不暴露该状态。

### 5.3 恢复意味着副作用可能重放

LangGraph 明确要求：恢复时节点会从头运行，因此 interrupt 前的副作用必须幂等；其 Functional API 还要求非确定性操作和副作用放入可 checkpoint 的 task，并用幂等键或结果检查避免重复执行。[LangGraph: Interrupt rules](https://docs.langchain.com/oss/python/langgraph/interrupts#rules-of-interrupts)；[LangGraph: Functional API - determinism and idempotency](https://docs.langchain.com/oss/python/langgraph/functional-api)

#### 值得采纳

- P0-02 的工具调用应有稳定 `tool_call_id` 并记录执行结果，为未来去重留下最小证据。
- P0 禁止“暂停后从某一行继续”的假设。
- P1 若引入 resume，首先为 WRITE/PRIVILEGED 工具定义幂等策略；否则只允许重新确认，不自动重放。

#### 暂不采纳

- 不为了未来 resume 立即引入 task engine、DAG 或 event sourcing。
- 不承诺 exactly-once 外部副作用；在没有外部事务支持时，诚实目标是“可检测重放 + 幂等/人工确认”。

## 6. 对 RF-Agent P0/P1 的具体校准

| RF-Agent 项目 | 业界校准后的最小要求 | 结论 |
|---|---|---|
| P0-01 Run Contract | bounded loop；唯一终态 Result；结构化 tool items/error/usage；最大迭代可判定 | 保留并收紧验收 |
| P0-02 Tool Enforcement | 每次调用执行前阻塞校验；隐藏工具不是授权；副作用先批准后执行 | 必须采纳 |
| P0-03 Trace | per-run identity；parent-child lineage；默认不记录敏感正文；失败可诊断 | 必须采纳 |
| P0-04 Memory | 与 Session 分离；唯一显式 root；schema + 原子写 + 损坏报告 | 必须采纳 |
| P0-05 Session | 显式 session cursor；与 run identity 分离；只使用一种历史来源 | 必须采纳 |
| P0-06 Context | tool call/result 保持结构；Session 保存可继续运行的 transcript | 必须采纳 |
| P0-07 Gate | 测主路径和失败路径，不用覆盖率数字代替不变量 | 必须采纳 |
| P1 Skill/LLM adapter | tools/schema/错误语义做 contract test；Skill 为派生上下文 | 继续保持轻量 |
| Durable resume | RunState、稳定 cursor、可序列化 pending action、幂等副作用缺一不可 | 暂缓；不做半套 |
| Timeout/cancellation | 在最大迭代之外表达 LLM/tool 超时、调用方取消和 retryability | P1 按真实长任务补充 |
| Handoff | active agent 和会话所有权迁移 | 暂缓 |
| DAG/并发/checkpoint DB | 只有长任务、恢复或性能数据出现后才有价值 | 暂缓 |

### 6.1 建议补充到 P0-01 的验收细节

- 一次 `run()` 恰好返回一个 terminal `RunResult`。
- `status` 与 `error` 组合合法：成功无 error；失败有稳定 error code；最大迭代保留最后完整 transcript。
- 每次 tool call 有唯一 `tool_call_id`，对应零个结果时只能处于明确 pending/denied 状态，完成后恰好一个 result。
- parent-child 使用新 run_id 和 parent_run_id；当前 manager 保持最终回答所有权。
- `INTERRUPTED` 只用于 ESC 终止，使用稳定 `USER_ABORTED` error code；它不表示等待批准，也不承诺恢复。只有未来引入可恢复暂停时，才同时增加结构化 `pending_actions`。

### 6.2 建议补充到 P0-02 的验收细节

- model 未看到工具、model 伪造工具调用、直接从内部调用 executor 三种入口得到相同授权结果。
- WRITE/PRIVILEGED 策略在 handler 调用前完成，测试可以证明 handler 未被触发。
- shell 黑名单只作为 defense-in-depth；真正授权依据是 capability、scope、mode 和 approval。
- 需要 approval 的动作在批准后、handler 执行前再次 authorization，避免批准代替 policy 或等待期间状态变化。
- P0 不为资金安全业务规则增加通用 guardrail 框架；领域规则后续作为 ToolExecutor 之外的显式 policy/evaluator 接入。

### 6.3 建议补充到 P0-05/P0-06 的验收细节

- 一个 run 只有一个 transcript source；不会把 Session、CLI 历史和模型 continuation 重复拼接。
- 保存的是能够构造下一轮输入的结构化 items，而非只有最终文本。
- cwd 相同但 session_id 不同的会话互不覆盖；session_id 相同的多次 run 按确定顺序追加。
- Memory 检索失败不清空 Session，Session 损坏也不伪装成空会话。

## 7. 当前明确不做

下面这些能力在优秀框架中真实存在，但不属于 RF-Agent P0/P1 的“功能完整性”：

- 引入 OpenAI Agents SDK、LangGraph 或新的 orchestration framework。
- handoff、通用多 Agent 拓扑、动态 worker graph。
- 工具并发、并行 guardrail、DAG scheduler。
- 跨进程 durable resume、逐节点 checkpoint、time travel。
- Redis/Postgres Session、远程 Trace exporter、事件总线。
- LLM guardrail、evaluator-optimizer、Judge、资金安全领域规则。
- 为未来可能出现的第二种实现预建 Repository、processor、plugin 等抽象。

这些不是永远拒绝，而是必须由第二个真实实现、已观察故障、长任务恢复需求或评测数据触发。

## 8. 基础 Harness 的最终校准标准

P0/P1 完成后，RF-Agent 应能用以下问题做 yes/no 验收：

1. 每次运行能否唯一识别，并只结束一次？
2. 调用者能否不解析自然语言就区分完成、失败、拒绝和达到迭代上限？
3. 任意工具调用是否都在副作用发生前经过相同的 validation 和 authorization？
4. 父子运行是否隔离 identity，同时保留可查询 lineage？
5. Session、Run、Memory 是否分别对应多轮会话、单次执行和长期事实？
6. 任意保存失败或数据损坏是否可见，并保留最近一个完整版本？
7. Trace 是否足够定位模型轮次和工具调用，同时默认不泄露敏感正文？
8. 压缩和持久化后，tool call/result 协议是否仍完整？
9. 所有已承诺路径是否有正常、失败和边界测试？
10. 暂不支持的能力是否被明确排除，而不是以不完整接口暴露？

十项全部为 yes，才可称为“功能完整的基础 Harness”。

## 9. 官方来源索引

- [Anthropic — Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
- [OpenAI Agents SDK — Running agents](https://openai.github.io/openai-agents-python/running_agents/)
- [OpenAI Agents SDK — Results](https://openai.github.io/openai-agents-python/results/)
- [OpenAI Agents SDK — Agent orchestration](https://openai.github.io/openai-agents-python/multi_agent/)
- [OpenAI Agents SDK — Guardrails](https://openai.github.io/openai-agents-python/guardrails/)
- [OpenAI Agents SDK — Sessions](https://openai.github.io/openai-agents-python/sessions/)
- [OpenAI Agents SDK — Tracing](https://openai.github.io/openai-agents-python/tracing/)
- [LangGraph — Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [LangGraph — Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [LangGraph — Functional API](https://docs.langchain.com/oss/python/langgraph/functional-api)
