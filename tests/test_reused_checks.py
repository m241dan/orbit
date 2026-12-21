"""Verification that counts the agent's final check passes as its own: the leading steps the agent
ran in order, passing, on the tree as it is, with nothing between them and its ``complete_task``,
are reused rather than run again."""

import asyncio
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from orbit.agent.api import Verification, VerificationStep
from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import ChangedPaths, ContainerScan, Reply
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.runtimes import CLAUDE
from orbit.protocol import (
    Event,
    TaskSpec,
    ToolCallStarted,
    TurnEndReason,
    VerificationFinished,
    VerificationResult,
    VerificationStarted,
)
from orbit.tracing import Attributes, AttributeValue, NoSpan, SpanEventName, use_span
from tests.agent_fakes import STEP, FakeHost, FakeTree, Steps, agents_for, local_step_images
from tests.claim_fakes import (
    BUILD,
    RUNTIME,
    Call,
    FakeLiveProcesses,
    FedLauncher,
    Feed,
    Watch,
    completion,
    started,
)


def scan_with(live: FakeLiveProcesses, container_id: str) -> ContainerScan:
    """The scan of the turn's container ``container_id``, each the next ``live`` gives."""
    return partial(live, container_id)


LINT = VerificationStep(name="Lint", command=("ruff", "check"))
TYPES = VerificationStep(name="Types", command=("mypy",))
CHECKS = (STEP, LINT, TYPES)
"""The task checks, in config order."""

WEB = VerificationStep(name="Web", command=("npm", "test"), paths=("web/**",))
"""A step only a change to the web app calls for."""

PICKING = (WEB, *CHECKS)
"""Task checks led by one a change outside the web app drops."""

BASH = ToolCallStarted(
    turn_id="agent-1", agent_id="agent-1", call_id="bash", name="Bash", arguments={}
)
"""A foreign call, started."""

PASSED = "All verification steps passed."
"""How the reply to a claim that passed starts."""


class Workspace:
    """A working tree whose fingerprint is its ``state``, which the agent's edits change."""

    def __init__(self) -> None:
        self.state = "edited"

    async def __call__(self, root: str) -> object:
        return self.state


@dataclass(frozen=True, eq=False)
class EventSpan(NoSpan):
    """A span noting the ``events`` recorded on it, each by its name with its attributes."""

    events: list[tuple[str, dict[str, AttributeValue]]] = field(default_factory=list)

    def event(self, name: str, attributes: Attributes | None = None) -> None:
        self.events.append((name, dict(attributes or {})))

    def steps(self) -> list[tuple[AttributeValue, AttributeValue, AttributeValue]]:
        """Each verification step recorded: its name, result and duration."""
        return [
            (event["name"], event["result"], event["duration_ms"])
            for name, event in self.events
            if name == SpanEventName.VERIFY_STEP
        ]


Script = Callable[[Call, Feed, Workspace], Coroutine[Any, Any, None]]
"""Plays the agent up to its ``complete_task``, editing the workspace it's given."""


@dataclass
class Verified:
    """What came of a run: the ``runs`` of each step, the agent's and verification's, in order,
    the ``events`` verification published, the ``span`` it recorded on and the ``replies`` to the
    agent's ``complete_task``."""

    runs: list[str]
    events: list[Event]
    span: EventSpan
    replies: list[Reply]

    def verified(self, ran: int) -> list[str]:
        """The steps verification ran, after the agent's ``ran`` runs."""
        return self.runs[ran:]

    def finished(self) -> list[tuple[int, VerificationResult]]:
        """Each step verification finished, by number, and its result."""
        return [(e.step, e.result) for e in self.events if isinstance(e, VerificationFinished)]

    def started(self) -> list[int]:
        """The number of each step verification started running."""
        return [e.step for e in self.events if isinstance(e, VerificationStarted)]


async def run_check(call: Call, feed: Feed, step: VerificationStep, number: int) -> None:
    """Run ``step`` as the agent, the stream reporting the call's start as the ``number``-th."""
    feed(started(f"check-{number}", "run_check", step=step.name))
    await call("run_check", step=step.name)


async def runs_checks(
    call: Call, feed: Feed, steps: Sequence[VerificationStep], number: int = 0
) -> None:
    """Run ``steps`` in turn as the agent."""
    for offset, step in enumerate(steps):
        await run_check(call, feed, step, number + offset)


async def change_src(root: str, before: str, after: str) -> list[str] | None:
    """The paths a change outside the web app touched."""
    return ["src/orbit/cli.py"]


async def verify(
    script: Script,
    *results: bool,
    live: FakeLiveProcesses | None = None,
    checks: tuple[VerificationStep, ...] = CHECKS,
    changed: ChangedPaths | None = None,
) -> Verified:
    """Have an agent play ``script`` in a coder's tree with ``checks``, then claim its task done,
    each step run coming out as ``results`` say, the agent's first, its processes scanned by
    ``live`` and the paths it changed told by ``changed``, if given."""
    workspace = Workspace()
    replies: list[Reply] = []
    events: list[Event] = []

    async def plays(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
        await call("get_task")
        await script(call, feed, workspace)
        feed(completion())
        replies.append(await call("complete_task", summary="done"))
        return "completed"

    async def publish(event: Event) -> None:
        events.append(event)

    watch = Watch()
    host = FakeHost()
    agents, _ = agents_for(
        host=host,
        task_checks=checks,
        launchers={CLAUDE: FedLauncher(host, plays, watch)},
        container_scanner=partial(scan_with, live or FakeLiveProcesses()),
    )
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, publish)
    steps = Steps(*results)
    verification = Verification(steps, workspace, changed_paths=changed)
    verifier = Verifier(verification, lambda: checks, tasks, publish, FakeTree())
    verifier.images = local_step_images()
    run = watch.run = AgentRun(task_id, tasks, verifier, AgentDesk(agents, publish))
    run.start_turn("c1")
    with use_span(EventSpan("task")) as span:
        await asyncio.wait_for(run.run("base", "."), 10)
    return Verified(steps.runs, events, span, replies)


async def runs_every_check(call: Call, feed: Feed, workspace: Workspace) -> None:
    await runs_checks(call, feed, CHECKS)


async def test_steps_the_agent_ran_last_in_order_are_reused_not_run_again() -> None:
    verified = await verify(runs_every_check, True, True, True)

    assert verified.verified(3) == []
    assert verified.started() == []
    assert verified.finished() == [(0, "reused"), (1, "reused"), (2, "reused")]
    assert verified.span.steps() == [
        (STEP.name, "reused", 0),
        (LINT.name, "reused", 0),
        (TYPES.name, "reused", 0),
    ]
    assert [reply.text.startswith(PASSED) for reply in verified.replies] == [True]


async def test_a_reused_step_is_shown_reused() -> None:
    verified = await verify(runs_every_check, True, True, True)

    statuses = [
        [step.status for step in event.steps]
        for event in verified.events
        if event.type == "verification_changed"
    ]
    assert ["reused", "reused", "reused"] in statuses


async def test_picked_steps_the_agent_ran_are_reused_past_one_the_change_drops() -> None:
    verified = await verify(runs_every_check, True, True, True, checks=PICKING, changed=change_src)

    assert verified.verified(3) == []
    assert verified.finished() == [(0, "reused"), (1, "reused"), (2, "reused")]
    assert verified.span.steps() == [
        (STEP.name, "reused", 0),
        (LINT.name, "reused", 0),
        (TYPES.name, "reused", 0),
    ]
    assert [reply.text.startswith(PASSED) for reply in verified.replies] == [True]


async def runs_all_but_the_first(call: Call, feed: Feed, workspace: Workspace) -> None:
    await runs_checks(call, feed, CHECKS[1:])


async def test_steps_run_without_the_first_are_all_run_again() -> None:
    verified = await verify(runs_all_but_the_first, True, True, True, True, True)

    assert verified.verified(2) == [STEP.name, LINT.name, TYPES.name]
    assert verified.finished() == [(0, "passed"), (1, "passed"), (2, "passed")]


async def runs_bash_after_the_checks(call: Call, feed: Feed, workspace: Workspace) -> None:
    await runs_checks(call, feed, CHECKS)
    feed(BASH)


async def test_a_foreign_call_after_the_checks_has_every_step_run() -> None:
    verified = await verify(runs_bash_after_the_checks, *[True] * 6)

    assert verified.verified(3) == [STEP.name, LINT.name, TYPES.name]


async def edits_after_the_checks(call: Call, feed: Feed, workspace: Workspace) -> None:
    await runs_checks(call, feed, CHECKS)
    workspace.state = "edited again"


async def test_a_change_after_the_checks_has_every_step_run() -> None:
    verified = await verify(edits_after_the_checks, *[True] * 6)

    assert verified.verified(3) == [STEP.name, LINT.name, TYPES.name]


async def runs_the_first_two(call: Call, feed: Feed, workspace: Workspace) -> None:
    await runs_checks(call, feed, CHECKS[:2])


async def test_the_leading_steps_run_are_reused_and_the_rest_run() -> None:
    verified = await verify(runs_the_first_two, True, True, True)

    assert verified.verified(2) == [TYPES.name]
    assert verified.started() == [2]
    assert verified.finished() == [(0, "reused"), (1, "reused"), (2, "passed")]
    assert [(name, result) for name, result, _ in verified.span.steps()] == [
        (STEP.name, "reused"),
        (LINT.name, "reused"),
        (TYPES.name, "passed"),
    ]
    assert [reply.text.startswith(PASSED) for reply in verified.replies] == [True]


async def test_a_step_failing_after_those_reused_is_reported_as_the_failure() -> None:
    verified = await verify(runs_the_first_two, True, True, False)

    assert verified.verified(2) == [TYPES.name]
    assert verified.finished() == [(0, "reused"), (1, "reused"), (2, "failed")]
    [reply] = verified.replies
    assert TYPES.name in reply.text
    assert not reply.text.startswith(PASSED)


async def test_a_stray_process_at_the_claim_has_every_step_run() -> None:
    live = FakeLiveProcesses(RUNTIME, RUNTIME | {BUILD})

    verified = await verify(runs_every_check, *[True] * 6, live=live)

    assert verified.verified(3) == [STEP.name, LINT.name, TYPES.name]


async def ignore(event: Event) -> None:
    return None


async def test_a_check_without_reuse_runs_every_step() -> None:
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    steps = Steps(True, True, True)
    verification = Verification(steps, Workspace())
    verifier = Verifier(verification, lambda: CHECKS, Tasks(board, ignore), ignore)
    verifier.images = local_step_images()

    failure = await verifier.check(task_id, "base", ".")

    assert failure is None
    assert steps.runs == [STEP.name, LINT.name, TYPES.name]
