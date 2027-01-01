import asyncio
import sys
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan

from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.ports import (
    ContainerPlace,
    HiddenFilesUnread,
    SpecCopyFailed,
    StepRunner,
    TreeFailed,
)
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.set_runs import SetResult, SetRuns, SetSite
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.containers import BindMount, ContainerSpec
from orbit.agent.domain.memory import MemoryRank
from orbit.agent.domain.mounts import HIDDEN_FOLDER, KEPT_TARGET
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import (
    CheckSet,
    StepFailed,
    StepFailure,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
    word_hidden_files_unprepared,
    word_retry,
    word_set_cancelled,
    word_set_failed,
)
from orbit.protocol import (
    GIT_FAILED,
    AgentExited,
    AgentStarted,
    ErrorOccurred,
    Event,
    Notice,
    RunningAgent,
    StepState,
    StepStatus,
    VerificationChanged,
)
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal
from orbit.tracing import SpanName
from tests.agent_fakes import START, FakeTree, Steps, Ticks, gate_steps, settled, trace_as
from tests.habitat_fakes import FakeCheckouts, FakeSpecCopies
from tests.habitat_path import LOCAL_MIRROR, prove_habitat
from tests.local_runtime import LocalRuntime
from tests.memory_fakes import RankedMemory
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

MUTATION = VerificationStep("Mutation tests", ("mutmut", "run"), "slow")
SOAK = VerificationStep("Soak", ("soak",), "slow")
SLOW = CheckSet("slow", (MUTATION, SOAK))
FAST = CheckSet("fast", (VerificationStep("Smoke", ("smoke",), "fast"),))
CHECKOUT = "/state/checkouts/ws/set-slow"


RUN_ENV = {"DEPLOY_TOKEN": "run-variable"}


async def find_run_env() -> Mapping[str, str]:
    return RUN_ENV


def images_making(
    checkouts: FakeCheckouts,
    runtime: LocalRuntime | None = None,
    copies: FakeSpecCopies | None = None,
) -> StepImages:
    record = prove_habitat("ws", None, ("Dockerfile",))
    run = RunSite(runtime or LocalRuntime(), addresses=RunAddresses())
    site = ContainerSite(
        run,
        "ws",
        LOCAL_MIRROR,
        lambda: record,
        checkouts,
        find_run_env,
        "test-podman",
        spec_copies=copies or FakeSpecCopies(),
    )
    return StepImages(site)


class Runs:
    """Runs of ``sets`` in ``tree``, halted while :attr:`halted` says so and heard by a trigger
    while :attr:`listens` says so, their steps in containers of the proven slice, started in
    :attr:`runtime` with hidden files written to :attr:`copies`, unless a subclass says otherwise;
    a hidden set's files are :attr:`hidden`, each set read noted in :attr:`reads`, unless
    :attr:`unread` is set."""

    images: StepImages | None = None

    def __init__(
        self,
        steps: StepRunner,
        *sets: CheckSet,
        tree: FakeTree | None = None,
        traced: Traced | None = None,
        slots: CheckSlots | None = None,
    ) -> None:
        self.events: list[Event] = []
        self.heard: list[SetResult] = []
        self.finished: list[SetOutcome] = []
        self.halted = False
        self.listens = False
        self.tree = tree or FakeTree()
        self.slots = slots or CheckSlots()
        self.checkouts = FakeCheckouts()
        self.runtime = LocalRuntime()
        self.copies = self.make_copies()
        self.hidden: dict[str, str] = {}
        self.reads: list[tuple[str, str]] = []
        self.results: list[SetResult] = []
        self.unread: HiddenFilesUnread | None = None
        self.memory = RankedMemory()
        seat = CheckSeat(lambda: self.slots, "ws", lambda: BACKGROUND, lambda: self.memory)
        site = SetSite(
            self.tree,
            steps,
            self.publish,
            lambda: self.halted,
            self.hear,
            self.finish,
            seat,
            self.images or images_making(self.checkouts, self.runtime, self.copies),
            self.read_hidden,
            self.end,
            clock=Ticks(),
        )
        tracing = trace_as(SetTracing) if traced is None else SetTracing(traced.telemetry, "ws")
        self.runs = SetRuns(sets or (SLOW,), site, tracing)

    def make_copies(self) -> FakeSpecCopies:
        return FakeSpecCopies()

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def read_hidden(self, name: str, step: VerificationStep) -> Mapping[str, str]:
        self.reads.append((name, step.name))
        if self.unread is not None:
            raise self.unread
        return self.hidden

    async def hear(self, result: SetResult) -> None:
        self.heard.append(result)

    async def end(self, result: SetResult) -> None:
        self.results.append(result)

    async def finish(self, outcome: SetOutcome) -> bool:
        self.finished.append(outcome)
        return self.listens

    def exits(self) -> list[AgentExited]:
        return [event for event in self.events if isinstance(event, AgentExited)]

    def starts(self) -> list[AgentStarted]:
        return [event for event in self.events if isinstance(event, AgentStarted)]

    def notices(self) -> list[str]:
        return [event.message for event in self.events if isinstance(event, Notice)]

    async def ended(self, count: int = 1) -> None:
        """Return once ``count`` runs have ended."""
        await eventually(lambda: len(self.exits()) >= count)


class RefusedRuns(Runs):
    """Runs whose steps are refused, as in a workspace that isn't a git repository, so each
    makes no checkout of the mirror."""

    images = StepImages()


def shown(*statuses: StepStatus, title: str = "slow", output: str = "") -> VerificationChanged:
    names = (MUTATION.name, SOAK.name)
    steps = tuple(StepState(name=n, status=s) for n, s in zip(names, statuses, strict=True))
    return VerificationChanged(steps=steps, title=title, output=output)


async def test_a_run_shows_its_steps_under_its_name_in_a_set_up_checkout_of_the_base() -> None:
    steps = Steps(True, True, True)
    tree = FakeTree()
    tree.setup = Setup(command=("uv", "sync"))
    runs = Runs(steps, tree=tree)

    runs.runs.run("slow", "slow")
    await runs.ended()

    assert (runs.checkouts.made, runs.checkouts.dropped) == ([(CHECKOUT, "base")], [CHECKOUT])
    assert tree.prepared == []
    assert steps.runs == ["setup", "Mutation tests", "Soak"]
    assert steps.roots == [CHECKOUT] * 3
    assert runs.events == [
        AgentStarted(agent_id="set-slow", role="checker", task_id="startup"),
        shown("pending", "pending"),
        shown("running", "pending"),
        shown("passed", "pending"),
        shown("passed", "running"),
        shown("passed", "passed"),
        AgentExited(agent_id="set-slow", reason="finished"),
    ]
    assert runs.runs.failures == {}


async def test_every_step_of_a_set_gets_the_directory_kept_for_the_set() -> None:
    runtime = LocalRuntime()

    class Watched(Runs):
        images = images_making(FakeCheckouts(), runtime)

    runs = Watched(Steps(True, True))
    runs.runs.run("slow", "slow")
    await runs.ended()

    kept = BindMount("/state/checkouts/ws/kept-slow", KEPT_TARGET, "writable")
    assert [kept in spec.binds for _, spec in runtime.started] == [True, True]


async def test_a_failing_reporting_set_adds_its_notice_and_keeps_its_failure() -> None:
    runs = Runs(Steps(False))
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert runs.notices() == [
        "slow reported: Mutation tests failed. Its output ended:\n\n1 test failed"
    ]
    assert shown("failed", "pending") in runs.events
    assert runs.runs.failures == {"slow": StepFailure(MUTATION, "1 test failed")}
    assert runs.exits() == [AgentExited(agent_id="set-slow", reason="finished")]


async def test_a_failing_run_shows_its_steps_trimmed_output_in_the_panel_before_its_notice() -> (
    None
):
    async def survived(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        return StepFailed("\n  3 mutants survived  \n")

    runs = Runs(survived)
    runs.runs.run("slow", "slow")
    await runs.ended()

    failed = shown("failed", "pending", output="3 mutants survived")
    assert runs.events[-3:] == [
        failed,
        Notice(message=word_set_failed("slow", MUTATION.name, "3 mutants survived")),
        AgentExited(agent_id="set-slow", reason="finished"),
    ]
    assert runs.runs.panel == failed


async def test_a_step_killed_every_time_fails_the_run_saying_so() -> None:
    killed = StepKilled("Killed")
    runs = Runs(Steps(killed, killed, killed))
    runs.runs.run("slow", "slow")
    await runs.ended()

    reason = "Mutation tests was killed, likely out of memory"
    assert Notice(message=word_set_failed("slow", MUTATION.name, reason)) in runs.events
    assert Notice(message=word_retry(MUTATION, 2)) in runs.events


async def test_a_step_killed_every_time_raises_no_set_finished_for_a_listening_trigger() -> None:
    killed = StepKilled("Killed")
    traced = Traced()
    runs = Runs(Steps(killed, killed, killed), traced=traced)
    runs.listens = True
    runs.runs.run("slow", "slow")
    await runs.ended()

    reason = "Mutation tests was killed, likely out of memory"
    assert runs.finished == []
    assert runs.notices()[-1] == word_set_failed("slow", MUTATION.name, reason)
    assert runs.runs.failures == {"slow": StepFailure(MUTATION, reason)}
    assert runs.runs.panel == shown("failed", "pending", output=reason)
    [span] = traced.spans(SpanName.CHECK_SET)
    assert attributes(span)["orbit.verify.result"] == "killed"
    assert attributes(span)["orbit.verify.failed_step"] == MUTATION.name


async def test_a_holding_set_killed_every_time_is_heard_failing_and_raises_nothing() -> None:
    killed = StepKilled("Killed")
    stress = CheckSet("stress", (MUTATION, SOAK), "holds_merges")
    runs = Runs(Steps(killed, killed, killed), stress)
    runs.listens = True
    runs.runs.run("stress", "nightly")
    await runs.ended()

    reason = "Mutation tests was killed, likely out of memory"
    [heard] = runs.heard
    assert heard.failure == StepFailure(MUTATION, reason)
    assert runs.finished == []


async def test_a_holding_sets_failing_run_shows_its_output_in_the_panel() -> None:
    stress = CheckSet("stress", (MUTATION, SOAK), "holds_merges")
    runs = Runs(Steps(False), stress)
    runs.runs.run("stress", "nightly")
    await runs.ended()

    panel = runs.runs.panel
    assert panel is not None and (panel.title, panel.output) == ("stress", "1 test failed")


async def test_a_run_after_a_failure_shows_no_output_and_a_passing_one_adds_none() -> None:
    runs = Runs(Steps(False, True, True))
    runs.runs.run("slow", "slow")
    await runs.ended()
    runs.runs.run("slow", "slow")
    await runs.ended(2)

    starts = [i for i, event in enumerate(runs.events) if isinstance(event, AgentStarted)]
    second = runs.events[starts[1] :]
    assert [event.output for event in second if isinstance(event, VerificationChanged)] == [""] * 5
    assert runs.runs.panel == shown("passed", "passed")


async def test_a_holding_sets_runs_are_heard_with_their_commit_and_trigger_and_no_notice() -> None:
    stress = CheckSet("stress", (MUTATION, SOAK), "holds_merges")
    runs = Runs(Steps(True, False, True, True), stress)
    runs.runs.run("stress", "nightly")
    await runs.ended()
    runs.runs.run("stress", "by-hand")
    await runs.ended(2)
    assert runs.notices() == []
    assert runs.heard == [
        SetResult(
            stress,
            "base",
            "nightly",
            failures=(StepFailure(SOAK, "1 test failed"),),
            verdicts=((MUTATION.name, "passed"), (SOAK.name, "unstarted")),
        ),
        SetResult(
            stress,
            "base",
            "by-hand",
            verdicts=((MUTATION.name, "passed"), (SOAK.name, "passed")),
        ),
    ]


async def test_a_reporting_sets_runs_are_not_heard() -> None:
    runs = Runs(Steps(False))
    runs.runs.run("slow", "slow")
    await runs.ended()
    assert runs.heard == []


async def test_a_holding_set_fired_again_while_it_runs_is_heard_from_the_last_trigger() -> None:
    steps, gate = gate_steps(True, True, True, True)
    stress = CheckSet("stress", (MUTATION, SOAK), "holds_merges")
    runs = Runs(steps, stress)
    runs.runs.run("stress", "first")
    runs.runs.run("stress", "second")
    runs.runs.run("stress", "third")
    gate.set()
    await runs.ended(2)
    assert [result.trigger for result in runs.heard] == ["first", "third"]


async def test_a_passing_run_raises_set_finished_passed_on_its_commit() -> None:
    runs = Runs(Steps(True, True))
    runs.runs.run("slow", "slow")
    await runs.ended()
    assert runs.finished == [SetOutcome("slow", "base")]
    assert runs.finished[0].status == "passed"


async def test_a_failing_run_raises_set_finished_failed_with_its_step_and_output() -> None:
    runs = Runs(Steps(False))
    runs.runs.run("slow", "slow")
    await runs.ended()
    assert runs.finished == [SetOutcome("slow", "base", (MUTATION.name, "1 test failed"))]
    assert runs.finished[0].status == "failed"


async def test_a_failing_reporting_set_a_trigger_listens_for_gives_no_notice() -> None:
    runs = Runs(Steps(False))
    runs.listens = True
    runs.runs.run("slow", "slow")
    await runs.ended()
    assert runs.notices() == []
    assert runs.runs.failures == {"slow": StepFailure(MUTATION, "1 test failed")}


async def test_a_holding_sets_failure_is_heard_and_raises_set_finished_too() -> None:
    stress = CheckSet("stress", (MUTATION, SOAK), "holds_merges")
    runs = Runs(Steps(False), stress)
    runs.runs.run("stress", "nightly")
    await runs.ended()
    assert runs.heard == [
        SetResult(
            stress,
            "base",
            "nightly",
            failures=(StepFailure(MUTATION, "1 test failed"),),
            verdicts=((MUTATION.name, "unstarted"),),
        )
    ]
    assert runs.finished == [SetOutcome("stress", "base", (MUTATION.name, "1 test failed"))]
    assert runs.notices() == []


async def test_a_run_cancelled_or_one_git_cannot_start_raises_nothing() -> None:
    steps, _ = gate_steps(True)
    runs = Runs(steps)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)
    await runs.runs.stop()
    runs.tree.failures["base_commit"] = TreeFailed("git rev-parse failed")
    runs.runs.run("slow", "slow")
    await runs.ended(2)
    assert runs.finished == []


async def test_a_failing_setup_fails_the_run_before_its_steps() -> None:
    steps = Steps(False)
    tree = FakeTree()
    tree.setup = Setup(command=("uv", "sync"))
    runs = Runs(steps, tree=tree)
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert steps.runs == ["setup"]
    assert runs.notices() == ["slow reported: setup failed. Its output ended:\n\n1 test failed"]


async def test_a_base_git_cannot_find_is_reported() -> None:
    steps = Steps()
    tree = FakeTree()
    tree.failures["base_commit"] = TreeFailed("git rev-parse failed")
    runs = Runs(steps, tree=tree)
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert runs.events[-2:] == [
        ErrorOccurred(code=GIT_FAILED, message="slow couldn't run: git rev-parse failed"),
        AgentExited(agent_id="set-slow", reason="crashed"),
    ]
    assert (steps.runs, runs.checkouts.made) == ([], [])


async def test_a_refused_run_makes_no_tree_or_checkout_and_fails_its_first_step() -> None:
    steps, tree = Steps(), FakeTree()
    runs = RefusedRuns(steps, tree=tree)
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert (tree.copied, runs.checkouts.made, steps.runs) == ([], [], [])
    assert runs.finished == [
        SetOutcome("slow", "base", (MUTATION.name, word_work_refusal(NOT_A_REPOSITORY)))
    ]
    assert runs.runs.panel == shown("failed", "pending", output=word_work_refusal(NOT_A_REPOSITORY))


async def test_a_set_there_is_no_run_of_runs_nothing() -> None:
    runs = Runs(Steps())
    runs.runs.run("nightly", "nightly")
    await settled()
    assert runs.events == []


async def test_a_set_given_anew_runs_when_its_trigger_fires() -> None:
    runs = Runs(Steps(True))
    runs.runs.use_sets((FAST,))
    runs.runs.run("fast", "fast")
    await runs.ended()
    assert [start.agent_id for start in runs.starts()] == ["set-fast"]


async def test_a_set_left_out_when_sets_are_given_anew_keeps_its_run() -> None:
    steps = Steps(True, True)
    runs = Runs(steps)
    runs.runs.use_sets((FAST,))
    runs.runs.run("slow", "slow")
    await runs.ended()
    assert steps.runs == ["Mutation tests", "Soak"]


async def test_a_set_changed_while_it_runs_ends_as_it_started_and_runs_as_changed_next() -> None:
    steps, gate = gate_steps(True, True, False)
    runs = Runs(steps)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)
    holding = CheckSet("slow", (MUTATION,), "holds_merges")
    runs.runs.use_sets((holding,))
    gate.set()
    await runs.ended()
    assert runs.heard == [] and runs.notices() == []

    runs.runs.run("slow", "nightly")
    await runs.ended(2)
    assert steps.runs == ["Mutation tests", "Soak", "Mutation tests"]
    assert runs.heard == [
        SetResult(
            holding,
            "base",
            "nightly",
            failures=(StepFailure(MUTATION, "1 test failed"),),
            verdicts=((MUTATION.name, "unstarted"),),
        )
    ]
    assert runs.runs.panel == VerificationChanged(
        steps=(StepState(name=MUTATION.name, status="failed"),),
        title="slow",
        output="1 test failed",
    )


async def test_the_running_set_is_the_one_its_run_took_and_none_once_it_ends() -> None:
    steps, gate = gate_steps(True, True)
    runs = Runs(steps)
    assert runs.runs.find_running_set("slow") is None
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)
    runs.runs.use_sets((CheckSet("slow", (MUTATION,), "holds_merges"),))

    assert runs.runs.find_running_set("slow") is SLOW
    assert runs.runs.find_running_set("nightly") is None
    gate.set()
    await runs.ended()
    assert runs.runs.find_running_set("slow") is None


async def test_firings_while_a_set_runs_fold_into_one_more_run_on_the_latest_commit() -> None:
    steps, gate = gate_steps(True, True, True, True)
    runs = Runs(steps)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)
    runs.tree.base = "c2"
    runs.runs.run("slow", "slow")
    runs.runs.run("slow", "slow")
    gate.set()

    await runs.ended(2)
    await settled()
    assert [commit for _, commit in runs.checkouts.made] == ["base", "c2"]
    assert len(runs.starts()) == 2
    assert steps.runs == ["Mutation tests", "Soak"] * 2


async def test_a_set_fired_after_its_run_ended_runs_again() -> None:
    runs = Runs(Steps(True, True, True, True))
    runs.runs.run("slow", "slow")
    await runs.ended()
    runs.runs.run("slow", "slow")
    await runs.ended(2)
    assert len(runs.starts()) == 2


async def test_a_firing_while_halted_runs_once_the_halt_lifts() -> None:
    runs = Runs(Steps(True, True))
    runs.halted = True
    runs.runs.run("slow", "slow")
    runs.runs.restart()
    await settled()
    assert runs.events == []

    runs.halted = False
    runs.runs.restart()
    await runs.ended()
    runs.runs.restart()
    await settled()
    assert len(runs.starts()) == 1


async def test_stopping_cancels_the_run_going_and_the_run_due_after_it() -> None:
    steps, _ = gate_steps(True)
    runs = Runs(steps)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)
    runs.runs.run("slow", "slow")

    await runs.runs.stop()
    await settled()
    assert runs.events[-3:] == [
        shown("cancelled", "pending"),
        Notice(message=word_set_cancelled("slow")),
        AgentExited(agent_id="set-slow", reason="killed"),
    ]
    assert len(runs.starts()) == 1
    assert runs.checkouts.dropped == [CHECKOUT]
    assert runs.runs.failures == {}


class UnwindingRuns(Runs):
    """Runs noting, with each event they publish, the exception unwinding as it is published."""

    def __init__(self, steps: StepRunner) -> None:
        self.unwinding: list[tuple[Event, type[BaseException] | None]] = []
        super().__init__(steps)

    async def publish(self, event: Event) -> None:
        raised = sys.exception()
        self.unwinding.append((event, None if raised is None else type(raised)))
        await super().publish(event)


async def test_a_cancelled_run_marks_its_step_cancelled_notes_it_then_exits_killed() -> None:
    steps, _ = gate_steps(True)
    runs = UnwindingRuns(steps)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)

    await runs.runs.stop()
    assert runs.unwinding[-3:] == [
        (shown("cancelled", "pending"), asyncio.CancelledError),
        (Notice(message=word_set_cancelled("slow")), asyncio.CancelledError),
        (AgentExited(agent_id="set-slow", reason="killed"), asyncio.CancelledError),
    ]


async def test_a_run_cancelled_after_a_failure_shows_no_output() -> None:
    steps = Steps(False, True)
    runs = Runs(steps)
    runs.runs.run("slow", "slow")
    await runs.ended()
    gate = asyncio.Event()
    steps.gate = gate
    runs.runs.run("slow", "slow")
    await eventually(lambda: len(steps.runs) == 2)

    await runs.runs.stop()
    assert runs.runs.panel == shown("cancelled", "pending")


async def test_cancelling_a_run_while_it_sets_up_leaves_its_steps_pending() -> None:
    steps, _ = gate_steps(True)
    tree = FakeTree()
    tree.setup = Setup(command=("uv", "sync"))
    runs = Runs(steps, tree=tree)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)

    await runs.runs.stop()
    assert steps.runs == ["setup"]
    assert runs.events[-3:] == [
        shown("pending", "pending"),
        Notice(message=word_set_cancelled("slow")),
        AgentExited(agent_id="set-slow", reason="killed"),
    ]


async def test_stopped_runs_start_again_as_their_trigger_fires() -> None:
    runs = Runs(Steps(True, True))
    await runs.runs.stop()
    runs.runs.run("slow", "slow")
    await runs.ended()
    assert runs.exits() == [AgentExited(agent_id="set-slow", reason="finished")]


async def test_cancelling_its_agent_stops_the_run_and_the_run_due_after_it() -> None:
    steps, _ = gate_steps(True)
    runs = Runs(steps, SLOW, FAST)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)
    runs.runs.run("slow", "slow")

    assert not runs.runs.cancel("set-fast")
    assert runs.runs.cancel("set-slow")
    await runs.ended()
    await settled()
    assert runs.exits() == [AgentExited(agent_id="set-slow", reason="killed")]
    assert not runs.runs.cancel("set-slow")


async def test_closed_runs_start_no_more() -> None:
    runs = Runs(Steps(True, True))
    await runs.runs.close()
    runs.runs.run("slow", "slow")
    await settled()
    assert runs.events == []


async def test_the_panel_shows_the_set_whose_run_showed_its_progress_last_until_released() -> None:
    steps, gate = gate_steps(True, True, True)
    runs = Runs(steps, SLOW, FAST)
    assert runs.runs.panel is None
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)
    assert runs.runs.panel == shown("running", "pending")

    runs.runs.run("fast", "fast")
    await eventually(lambda: len(steps.runs) == 2)
    panel = runs.runs.panel
    assert panel is not None and panel.title == "fast"
    assert runs.runs.agents == (
        RunningAgent(agent_id="set-slow", role="checker", task_id="startup", started_at=START),
        RunningAgent(
            agent_id="set-fast",
            role="checker",
            task_id="startup",
            started_at=START + timedelta(minutes=1),
        ),
    )

    runs.runs.release_panel()
    assert runs.runs.panel is None
    gate.set()
    await runs.ended(2)
    assert runs.runs.agents == ()
    assert runs.runs.panel is None


async def test_a_released_run_publishes_no_more_progress_and_its_output_in_its_notice() -> None:
    steps, gate = gate_steps(False)
    runs = Runs(steps)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)
    runs.runs.release_panel()
    published = len(runs.events)

    gate.set()
    await runs.ended()
    assert runs.events[published:] == [
        Notice(message=word_set_failed("slow", MUTATION.name, "1 test failed")),
        AgentExited(agent_id="set-slow", reason="finished"),
    ]
    assert runs.runs.panel is None
    assert runs.runs.failures.keys() == {"slow"}


async def test_a_run_failing_while_it_shows_keeps_its_output_in_its_notice_once_released() -> None:
    async def survived(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        return StepFailed("3 mutants survived")

    runs = Runs(survived)
    runs.runs.run("slow", "slow")
    await runs.ended()
    runs.runs.release_panel()

    assert runs.runs.panel is None
    assert runs.notices() == [
        "slow reported: Mutation tests failed. Its output ended:\n\n3 mutants survived"
    ]


async def test_a_run_starting_after_a_release_takes_the_panel_again() -> None:
    runs = Runs(Steps(True, True, True, True))
    runs.runs.run("slow", "slow")
    await runs.ended()
    runs.runs.release_panel()

    runs.runs.run("slow", "slow")
    await runs.ended(2)
    assert runs.runs.panel == shown("passed", "passed")
    assert runs.events[-2:] == [
        shown("passed", "passed"),
        AgentExited(agent_id="set-slow", reason="finished"),
    ]


def attributes(span: ReadableSpan) -> Mapping[str, Any]:
    return dict(span.attributes or {})


def children(traced: Traced, parent: ReadableSpan) -> list[str]:
    assert parent.context is not None
    steps = [
        span
        for span in traced.spans(SpanName.VERIFY_STEP)
        if span.parent is not None and span.parent.span_id == parent.context.span_id
    ]
    ordered = sorted(steps, key=lambda span: span.start_time or 0)
    return [str(attributes(span)["orbit.verify.step.name"]) for span in ordered]


async def test_a_run_is_a_root_span_naming_its_set_with_each_step_a_child() -> None:
    traced = Traced()
    runs = Runs(Steps(True, False), traced=traced)
    runs.runs.run("slow", "slow")
    await runs.ended()

    [span] = traced.spans(SpanName.CHECK_SET)
    assert span.parent is None
    assert attributes(span) == {
        "orbit.workspace.id": "ws",
        "orbit.verify.set": "slow",
        "orbit.verify.result": "failed",
        "orbit.verify.failed_step": "Soak",
    }
    assert children(traced, span) == ["Mutation tests", "Soak"]


async def test_a_run_cancelled_is_traced_as_cancelled() -> None:
    traced = Traced()
    steps, _ = gate_steps(True)
    runs = Runs(steps, traced=traced)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)
    await runs.runs.stop()

    [span] = traced.spans(SpanName.CHECK_SET)
    assert attributes(span)["orbit.verify.result"] == "cancelled"
    assert "orbit.verify.failed_step" not in attributes(span)


class SlotWatch:
    """A step runner playing ``steps`` that notes, as each step runs, how many check runs'
    slots ``slots`` has taken."""

    def __init__(self, steps: Steps, slots: CheckSlots) -> None:
        self.steps = steps
        self.slots = slots
        self.taken: list[int] = []

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.taken.append(self.slots.taken)
        return await self.steps(step, root, place)


@pytest.mark.parametrize("results", [(True, True, True), (True, False)], ids=["pass", "fail"])
async def test_a_run_holds_a_check_slot_from_its_setup_to_its_end(
    results: tuple[bool, ...],
) -> None:
    slots = CheckSlots(1)
    watch = SlotWatch(Steps(*results), slots)
    tree = FakeTree()
    tree.setup = Setup(command=("uv", "sync"))
    runs = Runs(watch, tree=tree, slots=slots)
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert watch.taken == [1] * len(results)
    assert slots.taken == 0


async def test_a_run_waits_in_line_for_a_check_slot_running_nothing_until_then() -> None:
    slots = CheckSlots(1)
    steps = Steps(True, True)
    runs = Runs(steps, slots=slots)
    await slots.acquire("other", "s")
    runs.runs.run("slow", "slow")
    await eventually(lambda: slots.waiting == 1)

    assert steps.runs == []
    slots.release()
    await runs.ended()
    assert steps.runs == [MUTATION.name, SOAK.name]
    assert slots.taken == 0


async def test_a_run_cancelled_gives_its_check_slot_back() -> None:
    steps, _ = gate_steps(True)
    slots = CheckSlots(1)
    runs = Runs(steps, slots=slots)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)
    await runs.runs.stop()

    assert slots.taken == 0


SECRET = "SECRET-MARKER"
HIDDEN = CheckSet("slow", (MUTATION, SOAK), visibility="hidden")


def leaked(events: list[Event]) -> list[Event]:
    return [event for event in events if SECRET in repr(event)]


async def test_a_hidden_sets_failure_shows_its_steps_but_withholds_its_output() -> None:
    runs = Runs(Steps(StepFailed(SECRET), True), HIDDEN)
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert shown("failed", "pending") in runs.events
    assert runs.runs.panel == shown("failed", "passed")
    assert runs.notices() == ["slow reported: Mutation tests failed. Its output is hidden."]
    assert leaked(runs.events) == []


@pytest.mark.parametrize(("check_set", "rank"), [(HIDDEN, "behind"), (SLOW, "ahead")])
async def test_a_hidden_sets_run_waits_for_memory_behind_coders_and_a_shown_sets_ahead(
    check_set: CheckSet, rank: MemoryRank
) -> None:
    runs = Runs(Steps(True, True), check_set)
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert runs.memory.ranks == [rank]


async def test_a_hidden_sets_finished_outcome_is_hidden() -> None:
    runs = Runs(Steps(StepFailed(SECRET), True), HIDDEN)
    runs.listens = True
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert runs.finished == [
        SetOutcome("slow", "base", (MUTATION.name, SECRET), visibility="hidden")
    ]
    assert runs.notices() == []


async def test_a_holding_hidden_set_is_heard_as_hidden() -> None:
    held = CheckSet("slow", (MUTATION, SOAK), "holds_merges", "hidden")
    runs = Runs(Steps(StepFailed(SECRET), True), held)
    runs.runs.run("slow", "slow")
    await runs.ended()

    [heard] = runs.heard
    assert heard.check_set == held
    assert leaked(runs.events) == []


async def test_a_run_started_shown_withholds_its_output_once_its_set_is_hidden() -> None:
    steps = Steps(StepFailed(SECRET))
    steps.gate = asyncio.Event()
    runs = Runs(steps)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)

    runs.runs.use_sets((HIDDEN,))
    steps.gate.set()
    await runs.ended()

    assert runs.runs.panel == shown("failed", "pending")
    assert runs.notices() == ["slow reported: Mutation tests failed. Its output is hidden."]
    assert leaked(runs.events) == []


async def test_a_run_started_hidden_withholds_its_output_though_its_set_is_shown_since() -> None:
    steps = Steps(StepFailed(SECRET), True)
    steps.gate = asyncio.Event()
    runs = Runs(steps, HIDDEN)
    runs.listens = True
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)

    runs.runs.use_sets((SLOW,))
    steps.gate.set()
    await runs.ended()

    assert runs.runs.panel == shown("failed", "passed")
    assert [outcome.visibility for outcome in runs.finished] == ["hidden"]
    assert leaked(runs.events) == []


async def test_a_shown_runs_output_leaves_the_panel_once_its_set_is_hidden() -> None:
    runs = Runs(Steps(StepFailed(SECRET)))
    runs.runs.run("slow", "slow")
    await runs.ended()

    runs.runs.use_sets((HIDDEN,))
    assert runs.runs.panel == shown("failed", "pending")


async def test_a_hidden_sets_failing_setup_withholds_its_output() -> None:
    tree = FakeTree()
    tree.setup = Setup(command=("uv", "sync"))
    runs = Runs(Steps(StepFailed(SECRET)), HIDDEN, tree=tree)
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert runs.notices() == ["slow reported: setup failed. Its output is hidden."]
    assert runs.runs.panel == shown("pending", "pending")
    assert leaked(runs.events) == []


async def test_a_hidden_sets_spans_carry_no_output() -> None:
    traced = Traced()
    runs = Runs(Steps(True, StepFailed(SECRET)), HIDDEN, traced=traced)
    runs.runs.run("slow", "slow")
    await runs.ended()

    [span] = traced.spans(SpanName.CHECK_SET)
    step_spans = traced.spans(SpanName.VERIFY_STEP)
    assert attributes(span)["orbit.verify.failed_step"] == SOAK.name
    assert len(step_spans) == 2
    assert [recorded for recorded in (span, *step_spans) if SECRET in recorded_text(recorded)] == []


def recorded_text(span: ReadableSpan) -> str:
    events = [(event.name, dict(event.attributes or {})) for event in span.events]
    return repr((attributes(span), events, span.status.description))


SMOKE = VerificationStep("Smoke", ("smoke",), "slow")
HIDDEN_THREE = CheckSet("slow", (SMOKE, MUTATION, SOAK), visibility="hidden")
HIDDEN_TARGET = f"{CHECKOUT}/{HIDDEN_FOLDER}"
SCENARIO = "def test_x():\n    assert made_up() == 42\n"


def hidden_binds(spec: ContainerSpec) -> list[BindMount]:
    return [bind for bind in spec.binds if bind.target == HIDDEN_TARGET]


def is_sealed(spec: ContainerSpec) -> bool:
    return (spec.network, spec.test_access, dict(spec.env)) == ("none", "none", {})


def set_up_tree() -> FakeTree:
    tree = FakeTree()
    tree.setup = Setup(command=("uv", "sync"))
    return tree


async def test_a_hidden_sets_steps_run_sealed_with_its_files_bound_read_only_after_setup() -> None:
    runs = Runs(Steps(True, True, True), HIDDEN, tree=set_up_tree())
    runs.hidden = {"test_x.py": SCENARIO}
    runs.runs.run("slow", "slow")
    await runs.ended()

    [(first, files), (second, _)] = runs.copies.hidden
    [(_, setup), *steps] = runs.runtime.started
    assert files == {"test_x.py": SCENARIO}
    assert runs.reads == [("slow", MUTATION.name), ("slow", SOAK.name)]
    assert (hidden_binds(setup), is_sealed(setup), dict(setup.env)) == ([], False, RUN_ENV)
    assert setup.test_access == "test-podman"
    assert [is_sealed(spec) for _, spec in steps] == [True, True]
    assert [hidden_binds(spec) for _, spec in steps] == [
        [BindMount(first, HIDDEN_TARGET, "read-only")],
        [BindMount(second, HIDDEN_TARGET, "read-only")],
    ]
    assert runs.checkouts.dropped == [first, second, CHECKOUT]


async def test_a_hidden_sets_setup_gets_the_kept_directory_but_its_sealed_steps_dont() -> None:
    runs = Runs(Steps(True, True, True), HIDDEN, tree=set_up_tree())
    runs.runs.run("slow", "slow")
    await runs.ended()

    [(_, setup), *steps] = runs.runtime.started
    kept = BindMount("/state/checkouts/ws/kept-slow", KEPT_TARGET, "writable")
    assert kept in setup.binds
    assert [[b for b in spec.binds if b.target == KEPT_TARGET] for _, spec in steps] == [[]] * 2


async def test_a_hidden_set_with_no_files_still_runs_every_step_sealed() -> None:
    runs = Runs(Steps(True, True), HIDDEN)
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert [files for _, files in runs.copies.hidden] == [{}, {}]
    assert [is_sealed(spec) for _, spec in runs.runtime.started] == [True, True]


async def test_every_hidden_step_runs_after_a_failure_and_each_failure_is_named() -> None:
    steps = Steps(StepFailed(SECRET), True, StepFailed(SECRET))
    held = CheckSet("slow", HIDDEN_THREE.steps, "holds_merges", "hidden")
    runs = Runs(steps, held)
    runs.runs.run("slow", "slow")
    await runs.ended()

    [heard] = runs.heard
    assert steps.runs == ["Smoke", "Mutation tests", "Soak"]
    assert heard.failures == (StepFailure(SMOKE, SECRET), StepFailure(SOAK, SECRET))
    assert heard.found == StepFailure(SMOKE, SECRET)
    assert leaked(runs.events) == []


def panel_statuses(events: list[Event]) -> list[tuple[StepStatus, ...]]:
    panels = [event for event in events if isinstance(event, VerificationChanged)]
    return [tuple(state.status for state in panel.steps) for panel in panels]


async def test_a_hidden_runs_notice_names_each_failed_step_and_shows_each_status() -> None:
    killed = StepKilled(SECRET)
    runs = Runs(Steps(StepFailed(SECRET), True, killed, killed, killed), HIDDEN_THREE)
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert runs.notices()[-1] == "slow reported: Smoke, Soak failed. Its output is hidden."
    progress = panel_statuses(runs.events)
    assert progress[-1] == ("failed", "passed", "failed")
    assert ("failed", "running", "pending") in progress
    assert leaked(runs.events) == []


async def test_a_shown_set_stops_at_its_first_failure_and_reads_no_hidden_files() -> None:
    steps = Steps(True, False, True)
    runs = Runs(steps, tree=set_up_tree())
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert steps.runs == ["setup", "Mutation tests"]
    assert (runs.reads, runs.copies.hidden) == ([], [])
    assert [is_sealed(spec) for _, spec in runs.runtime.started] == [False, False]
    assert [hidden_binds(spec) for _, spec in runs.runtime.started] == [[], []]


def unprepared_failures(check_set: CheckSet) -> tuple[StepFailure, ...]:
    reason = word_hidden_files_unprepared(check_set.name)
    return tuple(StepFailure(step, reason) for step in check_set.steps)


async def test_hidden_files_orbit_cannot_read_fail_every_step_unstarted() -> None:
    traced = Traced()
    held = CheckSet("slow", (MUTATION, SOAK), "holds_merges", "hidden")
    steps = Steps()
    runs = Runs(steps, held, traced=traced)
    runs.unread = HiddenFilesUnread("the store is locked")
    runs.runs.run("slow", "slow")
    await runs.ended()

    [heard] = runs.heard
    assert heard.failures == unprepared_failures(held)
    assert (steps.runs, runs.checkouts.workrooms) == ([], [])
    assert runs.runs.panel == shown("failed", "failed")
    [span] = traced.spans(SpanName.CHECK_SET)
    assert word_hidden_files_unprepared("slow") in recorded_text(span)


async def test_hidden_files_orbit_cannot_write_fail_every_step_and_drop_each_workroom() -> None:
    traced = Traced()
    steps = Steps()
    runs = Runs(steps, HIDDEN, traced=traced)
    runs.hidden = {"test_x.py": SECRET}
    runs.copies.hidden_failure = "disk full"
    runs.runs.run("slow", "slow")
    await runs.ended()

    workrooms = runs.checkouts.workrooms
    assert steps.runs == []
    assert len(workrooms) == 2 and set(workrooms) <= set(runs.checkouts.dropped)
    assert runs.notices() == ["slow reported: Mutation tests, Soak failed. Its output is hidden."]
    assert leaked(runs.events) == []
    [span] = traced.spans(SpanName.CHECK_SET)
    assert SECRET not in recorded_text(span)


class NoRoomRuns(Runs):
    """Runs whose checkouts can make no more once a hidden set's files are read."""

    async def read_hidden(self, name: str, step: VerificationStep) -> Mapping[str, str]:
        self.checkouts.make_failure = "disk full"
        return await super().read_hidden(name, step)


async def test_a_hidden_workroom_orbit_cannot_make_fails_every_step() -> None:
    runs = NoRoomRuns(Steps(), HIDDEN)
    runs.listens = True
    runs.runs.run("slow", "slow")
    await runs.ended()

    reason = word_hidden_files_unprepared("slow")
    assert runs.finished == [
        SetOutcome("slow", "base", (MUTATION.name, reason), visibility="hidden")
    ]


async def test_a_hidden_run_cancelled_while_a_step_runs_drops_its_workroom() -> None:
    steps, _ = gate_steps(True)
    runs = Runs(steps, HIDDEN)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)

    await runs.runs.stop()
    [workroom] = runs.checkouts.workrooms
    assert runs.checkouts.dropped == [workroom, CHECKOUT]


async def test_a_shown_run_its_set_is_hidden_during_finishes_unsealed_but_withheld() -> None:
    steps = Steps(StepFailed(SECRET), True)
    steps.gate = asyncio.Event()
    runs = Runs(steps)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)

    runs.runs.use_sets((HIDDEN,))
    steps.gate.set()
    await runs.ended()

    assert steps.runs == ["Mutation tests"]
    assert (runs.reads, runs.copies.hidden) == ([], [])
    assert [is_sealed(spec) for _, spec in runs.runtime.started] == [False]
    assert runs.notices() == ["slow reported: Mutation tests failed. Its output is hidden."]


async def test_a_refused_hidden_run_fails_every_step_making_no_workroom() -> None:
    steps = Steps()
    runs = RefusedRuns(steps, HIDDEN)
    runs.runs.run("slow", "slow")
    await runs.ended()

    assert (steps.runs, runs.checkouts.workrooms, runs.copies.hidden) == ([], [], [])
    assert runs.runs.panel == shown("failed", "failed")


class PerStepRuns(Runs):
    """Runs whose hidden files are each step's own, from :attr:`files` by the step's name; a step
    named in :attr:`unread_steps` has its files unread."""

    def __init__(self, steps: StepRunner, *sets: CheckSet) -> None:
        super().__init__(steps, *sets)
        self.files: dict[str, dict[str, str]] = {}
        self.unread_steps: set[str] = set()

    async def read_hidden(self, name: str, step: VerificationStep) -> Mapping[str, str]:
        self.reads.append((name, step.name))
        if step.name in self.unread_steps:
            raise HiddenFilesUnread("the store is locked")
        return self.files.get(step.name, {})


class FailingOnceCopies(FakeSpecCopies):
    """Spec copies whose first hidden write fails, as a full disk would."""

    def __init__(self) -> None:
        super().__init__()
        self.writes = 0

    async def write_hidden(self, directory: str, files: Mapping[str, str]) -> None:
        self.writes += 1
        if self.writes == 1:
            raise SpecCopyFailed("disk full")
        await super().write_hidden(directory, files)


class FailingOnceRuns(Runs):
    def make_copies(self) -> FakeSpecCopies:
        return FailingOnceCopies()


class DropsSeen:
    """A step runner passing every step, noting the workrooms dropped as each step starts."""

    def __init__(self) -> None:
        self.checkouts: FakeCheckouts | None = None
        self.seen: list[list[str]] = []

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        assert self.checkouts is not None
        self.seen.append(list(self.checkouts.dropped))
        return StepPassed("ok")


async def test_each_hidden_step_runs_sealed_with_only_its_own_files_dropped_after_it() -> None:
    steps = DropsSeen()
    runs = PerStepRuns(steps, HIDDEN)
    steps.checkouts = runs.checkouts
    runs.files = {MUTATION.name: {"test_x.py": "A"}, SOAK.name: {"test_x.py": "B"}}
    runs.runs.run("slow", "slow")
    await runs.ended()

    [(first, first_files), (second, second_files)] = runs.copies.hidden
    started = [spec for _, spec in runs.runtime.started]
    assert (first_files, second_files) == ({"test_x.py": "A"}, {"test_x.py": "B"})
    assert first != second
    assert [hidden_binds(spec) for spec in started] == [
        [BindMount(first, HIDDEN_TARGET, "read-only")],
        [BindMount(second, HIDDEN_TARGET, "read-only")],
    ]
    assert [is_sealed(spec) for spec in started] == [True, True]
    assert steps.seen == [[], [first]]
    assert runs.checkouts.dropped == [first, second, CHECKOUT]


async def test_a_step_whose_files_cant_be_read_fails_unstarted_and_the_next_still_runs() -> None:
    steps = Steps(True)
    runs = PerStepRuns(steps, HIDDEN)
    runs.unread_steps = {MUTATION.name}
    runs.runs.run("slow", "slow")
    await runs.ended()

    [result] = runs.results
    reason = word_hidden_files_unprepared("slow")
    assert steps.runs == [SOAK.name]
    assert result.failures == (StepFailure(MUTATION, reason),)
    assert result.verdicts == ((MUTATION.name, "unstarted"), (SOAK.name, "passed"))
    assert runs.runs.panel == shown("failed", "passed")


async def test_a_step_whose_files_cant_be_written_fails_unstarted_and_the_next_still_runs() -> None:
    steps = Steps(True)
    runs = FailingOnceRuns(steps, HIDDEN)
    runs.runs.run("slow", "slow")
    await runs.ended()

    [result] = runs.results
    reason = word_hidden_files_unprepared("slow")
    assert steps.runs == [SOAK.name]
    assert result.failures == (StepFailure(MUTATION, reason),)
    assert result.verdicts == ((MUTATION.name, "unstarted"), (SOAK.name, "passed"))
    assert len(runs.checkouts.workrooms) == 2
    assert set(runs.checkouts.workrooms) <= set(runs.checkouts.dropped)


async def test_each_step_that_ran_has_its_verdict_by_how_it_came_out() -> None:
    killed = StepKilled(SECRET)
    lint = VerificationStep("Lint", ("lint",), "slow")
    four = CheckSet("slow", (SMOKE, MUTATION, SOAK, lint), visibility="hidden")
    outcomes = (True, StepFailed(SECRET, 1), killed, killed, killed, StepFailed("no podman"))
    runs = Runs(Steps(*outcomes), four)
    runs.runs.run("slow", "slow")
    await runs.ended()

    [result] = runs.results
    assert result.verdicts == (
        (SMOKE.name, "passed"),
        (MUTATION.name, "failed"),
        (SOAK.name, "killed"),
        (lint.name, "unstarted"),
    )


async def test_a_shown_run_has_verdicts_for_the_steps_it_ran_alone() -> None:
    runs = Runs(Steps(StepFailed(SECRET, 1)))
    runs.runs.run("slow", "slow")
    await runs.ended()

    [result] = runs.results
    assert result.verdicts == ((MUTATION.name, "failed"),)


async def test_every_run_is_heard_as_it_ends_a_reporting_one_too() -> None:
    runs = Runs(Steps(True, True))
    runs.runs.run("slow", "nightly")
    await runs.ended()

    assert runs.heard == []
    assert runs.results == [
        SetResult(
            SLOW, "base", "nightly", verdicts=((MUTATION.name, "passed"), (SOAK.name, "passed"))
        )
    ]


async def test_a_failing_setup_runs_no_step_and_has_no_verdicts() -> None:
    runs = Runs(Steps(False), HIDDEN, tree=set_up_tree())
    runs.runs.run("slow", "slow")
    await runs.ended()

    [result] = runs.results
    assert (len(result.failures), result.verdicts) == (1, ())


async def test_the_due_set_is_the_one_given_last_while_a_run_waits_and_none_once_it_starts() -> (
    None
):
    steps, gate = gate_steps(True, True)
    runs = Runs(steps)
    runs.runs.run("slow", "slow")
    await eventually(lambda: steps.runs)
    assert runs.runs.find_due_set("slow") is None
    later = CheckSet("slow", (MUTATION,), "holds_merges")
    runs.runs.use_sets((later,))
    runs.runs.run("slow", "slow")

    assert runs.runs.find_due_set("slow") is later
    assert runs.runs.find_due_set("nightly") is None
    gate.set()
    await runs.ended(2)
    assert runs.runs.find_due_set("slow") is None
