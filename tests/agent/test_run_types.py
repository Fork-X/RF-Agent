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
