from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from quangan.llm.types import TokenUsage


class RunMode(StrEnum):
    EXECUTE = "execute"
    PLAN = "plan"


class RunStatus(StrEnum):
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
