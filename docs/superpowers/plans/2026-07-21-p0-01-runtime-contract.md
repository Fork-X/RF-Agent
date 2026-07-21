# P0-01 Runtime Contract Implementation Plan

> **For agentic workers:** Execute this plan task by task with red-green-refactor discipline. Do not implement P0-02 policy, P0-03 trace redesign, P0-05 session storage, or P1 durable resume while completing this plan. After each task, run the listed checks and commit only the named scope.

**Goal:** Make every main-agent and child-agent invocation return one structured, unambiguous terminal result while preserving the current CLI experience and the existing bounded tool loop.

**Architecture:** Keep the existing `Agent` as the runtime; add one run-contract module and extend the existing tool-types module. `Agent.run(RunRequest) -> RunResult` is the only execution interface. Coding and Daily remain stateless agents-as-tools: each child gets a unique run ID, shares the session ID, carries the parent run ID, and returns control to the main Agent. No wrapper runtime, handoff engine, checkpoint layer, event bus, or new dependency is introduced.

**Tech stack:** Python 3.12, asyncio, dataclasses, Enum, pathlib, pytest, pytest-asyncio, Ruff, Mypy, uv.

**Global constraints:**

- Preserve direct answers, sync and async tools, multiple tool calls in model order, multi-turn tools, skill triggers, context compression callbacks, provider switching, ESC abort, token display, history save, and Coding/Daily routing.
- Approved behavior change: `Agent.run(str, plan_only)` becomes `Agent.run(RunRequest)` and returns `RunResult`; no long-lived compatibility overload.
- P0 `INTERRUPTED` is terminal and non-resumable. It means the caller must start a new run. Do not add `pending_actions` without checkpoint and resume semantics.
- A failed tool call is an observation that the model may recover from. It becomes a `RunDiagnostic`; it does not automatically fail the whole run.
- External task cancellation that was not triggered by `Agent.abort()` must continue to raise `asyncio.CancelledError`.
- Existing TraceWriter behavior is only adapted to the new call shape. Per-run trace isolation and redaction belong to P0-03.
- The current 14 Mypy errors are baseline debt owned by P0-07. This plan must not add errors; pytest, Ruff, and compileall must be green.

**Source design:** [`2026-07-21-harness-foundation-design.md`](../specs/2026-07-21-harness-foundation-design.md), section P0-01.

---

## 1. Compatibility contract before editing

P0-01 touches four capability domains:

| Domain | Old behavior | New behavior | Compatibility proof |
|---|---|---|---|
| Agent Loop | `run()` returns text or raises interrupt/max exceptions | `run()` returns exactly one terminal `RunResult` | scripted Fake LLM tests for all loop paths |
| Multi-Agent | child returns text; no run lineage | child returns structured result to parent; parent still answers user | parent/child integration test |
| CLI | prints final text, tokens; saves completed session; reports ESC/error | renders the same outcomes from RunResult | CLI adapter tests |
| Tool | handler returns string; failures become text | string remains valid; runtime normalizes into `ToolExecutionResult` | sync/async/failure tests |

The following are explicitly out of scope: effect/scope policy, filesystem sandboxing, shell approval redesign, trace identity persistence, session schema, context compression grouping, LLM adapter cleanup.

## Task 1: Add immutable run contracts

**Files:**

- Create: `src/quangan/agent/types.py`
- Modify: `src/quangan/agent/__init__.py`
- Create: `tests/agent/test_run_types.py`

### Step 1: Write failing contract tests

Create `tests/agent/test_run_types.py` with these cases:

```python
from pathlib import Path

import pytest

from quangan.agent.types import (
    RunContext,
    RunError,
    RunMode,
    RunRequest,
    RunResult,
    RunStatus,
)
from quangan.llm.types import TokenUsage


def test_run_request_defaults_to_execute() -> None:
    request = RunRequest(message="hello", session_id="session-1")
    assert request.mode is RunMode.EXECUTE
    assert request.parent_run_id is None


def test_run_context_is_immutable() -> None:
    context = RunContext(
        run_id="run-1",
        session_id="session-1",
        parent_run_id=None,
        agent_name="main",
        workspace_root=Path("/tmp").resolve(),
        mode=RunMode.EXECUTE,
    )
    with pytest.raises(AttributeError):
        context.run_id = "run-2"  # type: ignore[misc]


def test_completed_result_rejects_error() -> None:
    with pytest.raises(ValueError, match="COMPLETED"):
        RunResult(
            run_id="run-1",
            status=RunStatus.COMPLETED,
            content="ok",
            iterations=1,
            usage=TokenUsage(),
            error=RunError(code="INVALID", message="must not exist"),
        )


def test_non_completed_result_requires_error() -> None:
    with pytest.raises(ValueError, match="requires an error"):
        RunResult(
            run_id="run-1",
            status=RunStatus.FAILED,
            content="",
            iterations=1,
            usage=TokenUsage(),
        )
```

Run:

```bash
uv run pytest -q tests/agent/test_run_types.py
```

Expected: collection fails because `quangan.agent.types` does not exist.

### Step 2: Implement the contracts

Create `src/quangan/agent/types.py` with this public shape:

```python
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from quangan.llm.types import TokenUsage


class RunMode(str, Enum):
    EXECUTE = "execute"
    PLAN = "plan"


class RunStatus(str, Enum):
    COMPLETED = "completed"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    MAX_ITERATIONS = "max_iterations"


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
class RunError:
    code: str
    message: str
    retryable: bool = False


@dataclass(frozen=True)
class RunDiagnostic:
    code: str
    message: str
    iteration: int | None = None
    tool_name: str | None = None
    tool_call_id: str | None = None


@dataclass(frozen=True)
class RunResult:
    run_id: str
    status: RunStatus
    content: str
    iterations: int
    usage: TokenUsage
    error: RunError | None = None
    diagnostics: tuple[RunDiagnostic, ...] = ()

    def __post_init__(self) -> None:
        if self.status is RunStatus.COMPLETED and self.error is not None:
            raise ValueError("COMPLETED result cannot contain an error")
        if self.status is not RunStatus.COMPLETED and self.error is None:
            raise ValueError(f"{self.status.name} result requires an error")
```

Export all seven types from `src/quangan/agent/__init__.py`. Keep the existing exception exports for source compatibility, but the new `run()` implementation must not raise them as normal terminal outcomes.

### Step 3: Verify and commit

Run:

```bash
uv run pytest -q tests/agent/test_run_types.py
uv run --extra dev ruff check src/quangan/agent/types.py tests/agent/test_run_types.py
```

Expected: all tests pass and Ruff reports no errors.

Commit:

```bash
git add src/quangan/agent/types.py src/quangan/agent/__init__.py tests/agent/test_run_types.py
git commit -m "feat(agent): add structured run contracts"
```

## Task 2: Normalize tool execution without rewriting tools

**Files:**

- Modify: `src/quangan/tools/types.py`
- Modify: `src/quangan/agent/agent.py`
- Create: `tests/agent/test_tool_execution_result.py`

### Step 1: Write failing normalization tests

Test these externally observable cases through `_execute_tool_call()` until P0-02 introduces the public executor:

- existing sync string handler becomes successful `ToolExecutionResult`;
- existing async string handler becomes successful `ToolExecutionResult`;
- missing tool returns code `TOOL_NOT_FOUND`;
- invalid JSON arguments return `TOOL_ARGUMENTS_INVALID`;
- raised handler exception returns `TOOL_EXECUTION_FAILED` and does not escape;
- a handler that already returns `ToolExecutionResult.failure()` keeps its code and retryability.

Use one stable call factory:

```python
def tool_call(name: str, arguments: str = "{}") -> ToolCall:
    return {
        "id": "call-1",
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }
```

Run:

```bash
uv run pytest -q tests/agent/test_tool_execution_result.py
```

Expected: imports or assertions fail because tool results are still plain `ToolResult` dictionaries.

### Step 2: Add a single consistent result model

Add the following dataclasses to `src/quangan/tools/types.py` before the tool-function type aliases, so the aliases can reference the concrete result type:

```python
@dataclass(frozen=True)
class ToolExecutionError:
    code: str
    message: str
    retryable: bool = False


@dataclass(frozen=True)
class ToolExecutionResult:
    content: str
    error: ToolExecutionError | None = None

    @property
    def success(self) -> bool:
        return self.error is None

    @classmethod
    def ok(cls, content: str) -> ToolExecutionResult:
        return cls(content=content)

    @classmethod
    def failure(
        cls,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        content: str | None = None,
    ) -> ToolExecutionResult:
        return cls(
            content=content if content is not None else message,
            error=ToolExecutionError(code=code, message=message, retryable=retryable),
        )

    def to_message(self, tool_call_id: str, name: str) -> ToolResult:
        return ToolResult(
            tool_call_id=tool_call_id,
            role="tool",
            name=name,
            content=self.content,
        )
```

Change `ToolFunctionSync`, `ToolFunctionAsync`, and `ToolFunction` to accept `str | ToolExecutionResult`. Do not edit existing tool implementations.

### Step 3: Make `_execute_tool_call()` return the normalized type

Implement this error mapping in `src/quangan/agent/agent.py`:

| Condition | Code | retryable |
|---|---|---:|
| tool is absent | `TOOL_NOT_FOUND` | false |
| arguments are not valid JSON object data | `TOOL_ARGUMENTS_INVALID` | false |
| handler raises | `TOOL_EXECUTION_FAILED` | false |
| handler returns a structured failure | preserve handler code | preserve |

After awaiting a handler, normalize with:

```python
execution = (
    result
    if isinstance(result, ToolExecutionResult)
    else ToolExecutionResult.ok(str(result))
)
```

The existing result callback receives `execution.content`; TraceWriter receives both `execution.content` and `execution.success`. Do not stringify the dataclass. `_execute_tool_call()` returns the `ToolExecutionResult`. The run loop will convert it to an LLM `ToolResult` in Task 3.

### Step 4: Verify and commit

Run:

```bash
uv run pytest -q tests/agent/test_tool_execution_result.py
uv run --extra dev ruff check src/quangan/tools/types.py src/quangan/agent/agent.py tests/agent/test_tool_execution_result.py
```

Expected: all tests pass.

Commit:

```bash
git add src/quangan/tools/types.py src/quangan/agent/agent.py tests/agent/test_tool_execution_result.py
git commit -m "refactor(tools): normalize execution results"
```

## Task 3: Cover and convert the successful Agent loop

**Files:**

- Modify: `src/quangan/agent/agent.py`
- Modify: `src/quangan/agents/coding/__init__.py`
- Modify: `src/quangan/agents/daily/__init__.py`
- Modify: `src/quangan/cli/context.py`
- Modify: `src/quangan/cli/main.py`
- Create: `tests/agent/fakes.py`
- Create: `tests/agent/test_run_loop.py`

### Step 1: Build a deterministic Fake LLM

`tests/agent/fakes.py` must keep a FIFO list of `AgentCallResponse`, record every `AgentCallRequest`, and expose an `asyncio.Event` when a call starts. It must implement `agent_call()` and `chat()` without network access. For exhaustion, raise `AssertionError("No scripted LLM response remains")`.

Provide response helpers with concrete OpenAI-compatible messages:

```python
def text_response(content: str, *, total_tokens: int = 0) -> AgentCallResponse:
    return AgentCallResponse(
        message={"role": "assistant", "content": content},
        usage=TokenUsage(total=total_tokens),
    )


def tool_response(*calls: ToolCall, total_tokens: int = 0) -> AgentCallResponse:
    return AgentCallResponse(
        message={"role": "assistant", "content": "", "tool_calls": list(calls)},
        tool_calls=list(calls),
        usage=TokenUsage(total=total_tokens),
    )
```

### Step 2: Write success-path tests first

Add tests proving:

1. direct text returns `COMPLETED`, one iteration, content, run ID, and cumulative usage;
2. one sync tool is executed and its result appears in the next LLM request;
3. one async tool behaves identically;
4. two tool calls from one model response execute once each in declared order;
5. a tool call followed by another tool call and final text reports three iterations;
6. two sequential runs get distinct run IDs and clear the active context after each run;
7. plan request still exposes only readonly definitions to the model;
8. a matching Skill trigger is activated before the user message reaches the model;
9. usage above the configured threshold still invokes the compression hook;
10. the existing TraceWriter still starts once and receives LLM/tool events (identity isolation remains P0-03).

Construct every call as:

```python
result = await agent.run(
    RunRequest(message="do work", session_id="session-1", mode=RunMode.EXECUTE)
)
```

Run:

```bash
uv run pytest -q tests/agent/test_run_loop.py
```

Expected: failures show the old string interface and missing context fields.

### Step 3: Add runtime identity to AgentConfig

Add required fields to `AgentConfig`:

```python
agent_name: str
workspace_root: Path
```

Resolve the root once in `Agent.__init__`:

```python
self._agent_name = config.agent_name
self._workspace_root = config.workspace_root.resolve(strict=False)
self._current_run_context: RunContext | None = None
```

Expose only the composition seam needed by child tools:

```python
@property
def current_run_context(self) -> RunContext | None:
    return self._current_run_context
```

Update the three composition roots in the same edit so the project remains runnable:

- main: `agent_name="main"`, `workspace_root=Path(cwd)`;
- coding: `agent_name="coding"`, `workspace_root=Path(work_dir)`;
- daily: `agent_name="daily"`, `workspace_root=Path(work_dir)` after adding an explicit `work_dir` factory argument.

### Step 4: Convert the successful run loop

Change the public signature to exactly:

```python
async def run(self, request: RunRequest) -> RunResult:
```

At entry, create one context:

```python
context = RunContext(
    run_id=uuid4().hex,
    session_id=request.session_id,
    parent_run_id=request.parent_run_id,
    agent_name=self._agent_name,
    workspace_root=self._workspace_root,
    mode=request.mode,
)
```

Use `request.message` for skill triggers and history. Use `request.mode is RunMode.PLAN` when selecting tool definitions. Accumulate usage across all model turns into a run-local `TokenUsage`; copy it into both `RunResult.usage` and `_last_token_usage` at termination.

For every tool execution:

```python
execution = await self._execute_tool_call(tool_call)
self._messages.append(execution.to_message(tool_call["id"], tool_name))
if execution.error is not None:
    diagnostics.append(
        RunDiagnostic(
            code=execution.error.code,
            message=execution.error.message,
            iteration=iteration,
            tool_name=tool_name,
            tool_call_id=tool_call["id"],
        )
    )
```

When the model returns no tools, return `RunResult(status=COMPLETED, error=None)`. Put the active-context reset in `finally` so every exit clears it.

### Step 5: Migrate every runtime caller atomically

Do not leave a commit where CLI or child handlers still call the old signature.

- Add `session_id: str = ""` to `CLIContext`; `_create_cli_context()` derives the compatibility value with `get_session_file_path(cwd).stem`.
- `process_user_message()` creates a `RunRequest` and renders `COMPLETED` content. Add the full status branches from Task 6 now; Task 6 locks them with focused tests.
- Coding/Daily handlers read `agent.current_run_context`, create a child `RunRequest` with shared session, parent mode, and parent run ID, then map the child result to `ToolExecutionResult`. Add the exact failure mapping described in Task 5 now; Task 5 locks it with integration tests.
- Pass `cwd` to both child factories and pass `cwd` into `_create_agent()` so every AgentConfig receives an explicit workspace.

Run the legacy suite immediately after migration:

```bash
uv run pytest -q
```

Expected: all pre-existing tests remain green before adding the focused parent-child and CLI tests.

### Step 6: Verify and commit

Run:

```bash
uv run pytest -q tests/agent/test_run_types.py tests/agent/test_tool_execution_result.py tests/agent/test_run_loop.py
uv run python -m compileall -q src tests
```

Expected: all selected tests pass and compilation is silent.

Commit:

```bash
git add src/quangan/agent/agent.py src/quangan/agents src/quangan/cli/context.py src/quangan/cli/main.py tests/agent
git commit -m "feat(agent): return structured run results"
```

## Task 4: Define every terminal and cancellation path

**Files:**

- Modify: `src/quangan/agent/agent.py`
- Modify: `tests/agent/test_run_loop.py`
- Create: `tests/agent/test_interrupt.py`

### Step 1: Add failing terminal-state tests

Cover this exact status/error matrix:

| Event | Status | Error code | retryable |
|---|---|---|---:|
| model/runtime raises ordinary exception | `FAILED` | `RUN_FAILED` | false |
| loop consumes configured maximum | `MAX_ITERATIONS` | `MAX_ITERATIONS` | false |
| `Agent.abort()` cancels the active LLM call | `INTERRUPTED` | `USER_ABORTED` | true |
| second `run()` starts while first is active | `FAILED` | `CONCURRENT_RUN_UNSUPPORTED` | true |
| caller cancels task without `Agent.abort()` | exception propagates | no RunResult | n/a |

Also assert that tool failure diagnostics do not prevent a later `COMPLETED` result.

### Step 2: Implement one terminal-result helper

Add a private `_build_result()` that copies usage and diagnostics and is called by every normal terminal branch. Do not create a ResultBuilder class.

Concurrency handling must be non-mutating:

```python
if self._current_run_context is not None:
    return RunResult(
        run_id=uuid4().hex,
        status=RunStatus.FAILED,
        content="",
        iterations=0,
        usage=TokenUsage(),
        error=RunError(
            code="CONCURRENT_RUN_UNSUPPORTED",
            message="The same Agent instance cannot run concurrently",
            retryable=True,
        ),
    )
```

Clear `_cancel_event` once at run start, not before each model call. Check `_aborted` at loop start, after each model response, and before each tool call so an abort cannot be erased or followed by a new side effect.

Handle cancellation as:

```python
except asyncio.CancelledError:
    if not self._aborted:
        raise
    return interrupted_result
```

Ordinary exceptions become `FAILED`. Maximum iteration becomes a returned result, not `AgentMaxIterationsError`. In every terminal branch, preserve the completed transcript accumulated so far.
Reset `_aborted` and clear the active context in `finally`, so an interrupted run cannot poison the next sequential run.

### Step 3: Verify and commit

Run:

```bash
uv run pytest -q tests/agent/test_run_loop.py tests/agent/test_interrupt.py tests/test_esc_interrupt.py
uv run --extra dev ruff check src/quangan/agent/agent.py tests/agent
```

Expected: all tests pass; the pre-existing low-level cancellation tests remain green.

Commit:

```bash
git add src/quangan/agent/agent.py tests/agent/test_run_loop.py tests/agent/test_interrupt.py
git commit -m "feat(agent): make terminal states explicit"
```

## Task 5: Preserve agents-as-tools and add lineage

**Files:**

- Modify: `src/quangan/agents/coding/__init__.py`
- Modify: `src/quangan/agents/daily/__init__.py`
- Modify: `src/quangan/cli/main.py`
- Create: `tests/agent/test_parent_child.py`
- Modify: `tests/test_async_main_init.py`

### Step 1: Write a parent-child integration test

Use a scripted main Agent whose first response calls `coding_agent` or `daily_agent` and whose second response returns final text. Patch the child factory with a fake child that records its `RunRequest` and returns a completed `RunResult`.

Assert:

- child `session_id` equals parent `session_id`;
- child `parent_run_id` equals parent `run_id`;
- child result content is appended as the parent tool result;
- parent performs the second LLM turn and owns the final content;
- child failure becomes a failed tool observation and the parent can still complete;
- Coding and Daily factories both receive the explicit current work directory.

Run:

```bash
uv run pytest -q tests/agent/test_parent_child.py
```

Expected: child calls still receive strings and have no lineage.

### Step 2: Adapt child handlers without adding handoff

Confirm the Task 3 migration uses this exact behavior; correct it if the integration test finds drift. Inside `_register_sub_agents`, read `agent.current_run_context`. If it is absent, return:

```python
ToolExecutionResult.failure(
    "PARENT_CONTEXT_MISSING",
    "Child agent invocation requires an active parent run",
)
```

Build every child request as:

```python
RunRequest(
    message=args["task"],
    session_id=parent.session_id,
    mode=parent.mode,
    parent_run_id=parent.run_id,
)
```

Map child completion to `ToolExecutionResult.ok(child.content)`. Map every non-completed child status to a failed tool result using `child.error.code` and `child.error.retryable`; use `child.content` when non-empty and otherwise use `child.error.message` as the model-visible content. The main Agent remains responsible for the user-facing answer.

Confirm `create_daily_agent()` requires `work_dir: str` immediately after `client`; do not use `Path.cwd()` inside the factory. Update the main caller and factory docstring if the test exposes a missed call site.

### Step 3: Verify and commit

Run:

```bash
uv run pytest -q tests/agent/test_parent_child.py tests/test_async_main_init.py
uv run python -m compileall -q src tests
```

Expected: selected tests pass.

Commit:

```bash
git add src/quangan/agents src/quangan/cli/main.py tests/agent/test_parent_child.py tests/test_async_main_init.py
git commit -m "feat(agent): propagate parent child run lineage"
```

## Task 6: Adapt CLI output and temporary session identity

**Files:**

- Modify: `src/quangan/cli/context.py`
- Modify: `src/quangan/cli/main.py`
- Modify: `tests/test_cli_context.py`
- Modify: `tests/test_cli_commands.py`
- Modify: `tests/test_async_main_init.py`
- Create: `tests/test_process_user_message.py`

### Step 1: Write CLI adapter tests

Mock `ctx.agent.run()` with each terminal result and assert:

- `COMPLETED`: prints content and `result.usage.total`, then saves session once;
- `INTERRUPTED`: prints `⚡ 调用已中断，可以继续输入`, does not save;
- `FAILED`: prints `调用失败: <message>`, does not save;
- `MAX_ITERATIONS`: prints the structured max-iteration message, does not save;
- all paths reset `is_agent_running` and `current_spinner`.

Also assert the outgoing request uses the context session ID and converts plan mode to `RunMode.PLAN`.

### Step 2: Verify the compatibility session ID

Task 3 must already have added `session_id: str = ""` to `CLIContext`. Until P0-05 creates a true SessionStore identity, verify `_create_cli_context()` derives it from the current legacy file path:

```python
session_id = get_session_file_path(cwd).stem
```

This preserves the existing one-session-per-cwd behavior while separating run identity from session identity. P0-05 will replace only this derivation and storage adapter.

### Step 3: Verify RunResult is rendered in one place

Confirm `process_user_message()` calls:

```python
result = await ctx.agent.run(
    RunRequest(
        message=message_to_send,
        session_id=ctx.session_id,
        mode=RunMode.PLAN if ctx.is_plan_mode else RunMode.EXECUTE,
    )
)
```

Branch only on `result.status`. Do not parse `content` or error message text to determine state. Save history only for `COMPLETED`, matching current behavior. Use `result.usage` for token display. Keep the outer exception handler for unexpected adapter/programming errors, but normal run failures must arrive as RunResult.

### Step 4: Verify and commit

Run:

```bash
uv run pytest -q tests/test_process_user_message.py tests/test_cli_context.py tests/test_cli_commands.py tests/test_async_main_init.py
uv run --extra dev ruff check src/quangan/cli tests/test_process_user_message.py tests/test_cli_context.py tests/test_cli_commands.py tests/test_async_main_init.py
```

Expected: all selected tests pass.

Commit:

```bash
git add src/quangan/cli tests/test_process_user_message.py tests/test_cli_context.py tests/test_cli_commands.py tests/test_async_main_init.py
git commit -m "refactor(cli): render structured run results"
```

## Task 7: Full regression and scope audit

**Files:**

- Modify if needed: `README.md`
- Modify: `docs/superpowers/specs/2026-07-21-harness-foundation-design.md` only from the integration window

### Step 1: Audit public-call migration

Run:

```bash
rg -n "await .*\.run\(" src tests
rg -n "AgentConfig\(" src tests
rg -n "AgentInterruptedError|AgentMaxIterationsError" src tests
```

Expected:

- every Agent call passes one `RunRequest`;
- all three AgentConfig factories supply `agent_name` and `workspace_root`;
- legacy exceptions may remain exported, but no runtime caller depends on them for terminal flow.

### Step 2: Audit feature completeness

Run the focused suite:

```bash
uv run pytest -q tests/agent tests/test_process_user_message.py tests/test_esc_interrupt.py tests/test_async_main_init.py tests/test_cli_context.py tests/test_cli_commands.py
```

Then run all existing regression tests:

```bash
uv run pytest -q
uv run --extra dev ruff check .
uv run python -m compileall -q src tests
```

Expected: all tests pass, Ruff passes, compileall is silent.

Run Mypy and compare with the recorded baseline:

```bash
uv run --extra dev mypy src tests
```

Expected for P0-01: no new error location or error class beyond the recorded 14 errors in 5 files. Do not hide baseline errors with `ignore` comments; P0-07 owns the all-green Mypy gate.

### Step 3: Verify no scope creep or placeholders

Run:

```bash
git diff --check
git diff -U0 codex/harness-foundation...HEAD | rg "^\+.*(TODO|TBD|NotImplemented|pending_actions|checkpoint|handoff)"
git diff --stat codex/harness-foundation...HEAD
```

Expected:

- no whitespace errors;
- the placeholder scan returns no matches in added runtime lines;
- no durable-resume, handoff, policy, or trace-redesign implementation;
- diff is limited to run contracts, tool-result normalization, Agent callers, and tests.

### Step 4: Commit any final documentation-only correction

If README needed an interface example update:

```bash
git add README.md
git commit -m "docs: document structured agent run interface"
```

Do not mark P0-01 `DONE` in the task worktree. Report commit hashes and verification evidence to the integration window; only `codex/harness-foundation` updates the shared status table after review.

## Acceptance mapping

| P0-01 requirement | Evidence |
|---|---|
| caller does not parse text for status | run-type invariants and CLI adapter tests |
| direct answer and tool loop remain functional | Fake LLM run-loop tests |
| sync/async/multiple/multi-turn tools remain functional | run-loop tests |
| tool failures are structured and recoverable | normalization and run diagnostic tests |
| interruption and max iteration are explicit | terminal-state tests |
| parent-child lineage is explicit | parent-child integration test |
| manager retains final answer ownership | parent-child two-turn assertion |
| existing CLI output remains usable | process-user-message tests |
| no over-design | no wrapper runtime, handoff, checkpoint, event bus, or new dependency in diff audit |
