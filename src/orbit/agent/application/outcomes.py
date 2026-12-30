import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from orbit.agent.application.ports import (
    HostFailed,
    Publish,
    TreeFailed,
)
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.endings import CANCELLED, Ending, bug, error
from orbit.agent.domain.habitat_waits import HabitatNeed
from orbit.agent.domain.verification import StepFailure
from orbit.execution import ignore_awaited
from orbit.execution.cancelling import cancelling
from orbit.protocol import ACTIVE_STATUSES, AGENT_FAILED, GIT_FAILED, ErrorOccurred, TaskStatus


@dataclass(frozen=True)
class Outcome:
    status: TaskStatus
    failure: StepFailure | None = None
    summaries: tuple[str, ...] = ()
    reason: str = ""
    detail: str = ""
    habitat: HabitatNeed | None = None
    appeal: str | None = None
    unchecked: str | None = None


def ended(status: TaskStatus, why: Ending) -> Outcome:
    reason, detail = why
    return Outcome(status, reason=reason, detail=detail)


async def see_to_end(
    tasks: Tasks, task_id: str, default: Outcome, outcome: Awaitable[Outcome]
) -> Outcome:
    """Record ``outcome`` as task ``task_id``'s end: ``default`` if it's cancelled, and in error,
    re-raised, if it breaks on a bug. ``outcome`` must start the task, leaving no await between its
    start and this guard."""
    reached = default
    try:
        reached = await outcome
    except Exception as exc:
        reached = ended("error", bug(exc))
        raise
    finally:
        if tasks.board.get(task_id).status in ACTIVE_STATUSES:
            await tasks.finish(task_id, reached.status, reached.reason, reached.detail)
    return reached


async def tree_failed(publish: Publish, exc: TreeFailed) -> Outcome:
    return await _failed(publish, GIT_FAILED, exc)


async def run_failed(publish: Publish, exc: HostFailed) -> Outcome:
    return await _failed(publish, AGENT_FAILED, exc)


async def _failed(publish: Publish, code: str, exc: Exception) -> Outcome:
    await publish(ErrorOccurred(code=code, message=str(exc)))
    return ended("error", error(str(exc)))


@dataclass(frozen=True)
class UserStop:
    """``cleanup`` runs however the task is cancelled, before it ends as cancelled for
    ``reason``."""

    reason: str
    cleanup: Callable[[], Awaitable[None]] = ignore_awaited


async def run_task_to_end(
    tasks: Tasks,
    task_id: str,
    run: Callable[[], Awaitable[Outcome]],
    stop: UserStop,
    publish: Publish,
) -> Outcome:
    """Stopped on its own, the task ends as ``stop`` says; when the lane itself is stopping, it ends
    as cancelled and the cancellation goes on. A failure of the tree or of the host is published,
    and anything else is a bug that escapes."""
    default = ended("cancelled", (CANCELLED, ""))
    return await see_to_end(
        tasks, task_id, default, _run_from_start(tasks, task_id, run, stop, publish)
    )


async def _run_from_start(
    tasks: Tasks,
    task_id: str,
    run: Callable[[], Awaitable[Outcome]],
    stop: UserStop,
    publish: Publish,
) -> Outcome:
    try:
        await tasks.start(task_id)
        return await run()
    except asyncio.CancelledError:
        await stop.cleanup()
        if cancelling():
            raise
        return ended("cancelled", (stop.reason, ""))
    except TreeFailed as exc:
        return await tree_failed(publish, exc)
    except HostFailed as exc:
        return await run_failed(publish, exc)


def is_waiting(outcome: Outcome) -> bool:
    waits = (outcome.habitat, outcome.appeal, outcome.unchecked)
    return any(wait is not None for wait in waits)
