"""Building, slicing and proving a workspace's habitat as it opens with habitats on: the
record's states published in order, the proof run in fresh containers mounting a checkout as
setup and checks need, the proof stored, every container stopped and checkout dropped however
the build ends, and the proof doing what the startup check once did."""

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from orbit.agent.api import PlaneParts, WorkspaceHost
from orbit.agent.application.check_slots import BACKGROUND, UNCAPPED, CheckSeat, CheckSlots
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.ports import (
    ContainerPlace,
    RuntimeFailed,
    StoreFailed,
    TreeFailed,
)
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.containers import STARTED_BY_LABEL, BindMount, BuildSpec, RunNetwork
from orbit.agent.domain.habitat_proofs import NO_TASK_CHECKS
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.verification import (
    StepFailed,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.execution.sleeping import Sleep
from orbit.headless.batch_progress import CLOSED, Failed
from orbit.headless.habitat_progress import Broken, BuildOutcome, follow_build
from orbit.headless.habitat_run import build_habitat
from orbit.protocol import ErrorOccurred, Event, HabitatProgress, HabitatState
from orbit.protocol.habitats import (
    HABITAT_BUILD_RUNNING,
    NO_HABITAT_DOCKERFILE,
    word_habitat_refusal,
)
from orbit.tracing import AttributeKey, SpanEventName, SpanName
from tests.agent_fakes import (
    FakeStore,
    FakeTree,
    Stop,
    builds_habitat,
    control_plane,
    events_until,
    greeted,
    habitat_building,
    habitat_detecting_of,
    habitat_shown,
    served,
    until_marked,
)
from tests.batch_runner_fakes import HeldSleeps
from tests.habitat_fakes import (
    BUILD_LINES,
    HABITAT_ID,
    SLICE_ID,
    SLICE_LINES,
    FakeBuildRuntime,
    FakeCheckouts,
    GatedStartRuntime,
    PlacedSteps,
    SliceAsked,
    StepRun,
)
from tests.habitat_hosts import (
    LINT,
    MIRROR,
    ON,
    TESTS,
    TRACKED,
    built,
    opening,
    states,
    tree_tracking,
)
from tests.loop_quiet import quiet_within
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

BUILD_CHECKOUT = "/state/checkouts/w1/build-1"
PROOF_CHECKOUT = "/state/checkouts/w1/proof-2"


def progress(events: Sequence[Event]) -> list[tuple[str, str]]:
    return [(event.phase, event.line) for event in events if isinstance(event, HabitatProgress)]


def kept(store: FakeStore) -> HabitatRecord:
    record = store.habitat_kept
    assert record is not None
    return record


def detected(parts: BuilderParts) -> HabitatRecord:
    record = parts.detection.record
    assert record is not None
    return record


async def quiet(builder: HabitatBuilder) -> None:
    """Wait for ``builder``'s background to go quiet, its builds ended."""
    await eventually(lambda: builder.activity == "idle", poll=0)


async def build_quietly(builder: HabitatBuilder) -> None:
    """Start a build with ``builder`` and wait for its background to go quiet."""
    builder.start("asked")
    await quiet(builder)


async def asked_and_built(session: WorkspaceHost) -> None:
    """Ask ``session`` to build its habitat, as the owner does, and wait for the build to end."""
    session.build_habitat()
    await eventually(lambda: not habitat_building(session), poll=0)


async def test_a_new_habitat_is_built_sliced_and_proven_as_its_workspace_opens() -> None:
    session, store, _ = opening(FakeBuildRuntime(), PlacedSteps())

    events = await built(session)

    assert states(events) == ["none", "building", "proving", "proven"]
    record = kept(store)
    assert (record.habitat_digest, record.slice_digest) == (HABITAT_ID, SLICE_ID)
    assert record.built_at_commit == FakeTree.base
    assert record.inputs == {
        path: f"blob:base:{path}" for path in ("Dockerfile", "uv.lock", "pyproject.toml")
    }
    assert record.verify == ()
    assert record.proven_at is not None and record.last_failure is None
    [proof] = store.proofs_kept
    assert (proof.digest, proof.commit, proof.outcome) == (SLICE_ID, FakeTree.base, "passed")
    await session.close()


async def test_a_build_sends_each_phases_lines_as_progress() -> None:
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps())

    events = await built(session)

    assert progress(events) == [
        *(("build", line) for line in BUILD_LINES),
        *(("slice", line) for line in SLICE_LINES),
        ("prove", "Running setup"),
        ("prove", "ok"),
        ("prove", "Running Lint"),
        ("prove", "ok"),
        ("prove", "Running Tests"),
        ("prove", "ok"),
    ]
    await session.close()


async def test_the_build_runs_in_a_checkout_at_the_base_with_the_dockerfile_and_target() -> None:
    runtime = FakeBuildRuntime()
    session, _, checkouts = opening(runtime, PlacedSteps())

    await built(session)

    [build] = runtime.builds
    assert (build.context, build.dockerfile, build.target) == (BUILD_CHECKOUT, "Dockerfile", None)
    assert build.labels == {"orbit.workspace": "w1"}
    assert runtime.slices == [SliceAsked(HABITAT_ID, "localhost/tools:test", build.labels)]
    assert checkouts.made == [(BUILD_CHECKOUT, "base"), (PROOF_CHECKOUT, "base")]
    assert dropped_builds(checkouts) == [BUILD_CHECKOUT, PROOF_CHECKOUT]
    await session.close()


async def test_setup_mounts_the_checkout_writable_and_each_check_as_an_overlay() -> None:
    runtime = FakeBuildRuntime()
    session, _, _ = opening(runtime, PlacedSteps())

    await built(session)

    mirror = BindMount(MIRROR, MIRROR, "read-only")
    assert [spec.binds for _, spec in runtime.started] == [
        (BindMount(PROOF_CHECKOUT, PROOF_CHECKOUT, mode), mirror)
        for mode in ("writable", "overlay", "overlay")
    ]
    await session.close()


async def test_proof_containers_are_labelled_as_runs_of_the_hosts_orbit() -> None:
    runtime = FakeBuildRuntime()
    session, _, _ = opening(runtime, PlacedSteps(), orbit_id="serve-1")

    await built(session)

    assert {spec.labels[STARTED_BY_LABEL] for _, spec in runtime.started} == {"serve-1"}
    await session.close()


async def test_proof_containers_run_the_slice_as_root_on_the_run_network() -> None:
    runtime = FakeBuildRuntime()
    session, _, _ = opening(runtime, PlacedSteps())

    await built(session)

    specs = {(spec.image, spec.user, spec.network) for _, spec in runtime.started}
    assert specs == {(SLICE_ID, "0:0", RunNetwork("w1"))}
    # Reaching the internet through the gateway's proxy alone, as its variables say.
    assert all("HTTPS_PROXY" in spec.env for _, spec in runtime.started)
    await session.close()


@pytest.mark.parametrize(("memory_mb", "limit"), [(4096, convert_megabytes(4096)), (0, None)])
async def test_proof_containers_have_the_habitats_memory_limit(
    memory_mb: int, limit: Memory | None
) -> None:
    runtime = FakeBuildRuntime()
    session, _, _ = opening(
        runtime, PlacedSteps(), habitats=ON.model_copy(update={"memory_mb": memory_mb})
    )

    await built(session)

    assert {spec.memory for _, spec in runtime.started} == {limit}
    await session.close()


async def test_each_step_runs_in_its_own_container_in_the_checkout_then_its_stopped() -> None:
    runtime = FakeBuildRuntime()
    steps = PlacedSteps()
    session, _, _ = opening(runtime, steps)

    await built(session)

    names = ["container-1", "container-2", "container-3"]
    places = [ContainerPlace(name, PROOF_CHECKOUT) for name in names]
    assert [run.place for run in steps.runs] == places
    assert [run.root for run in steps.runs] == [PROOF_CHECKOUT] * 3
    assert runtime.stopped == names
    await session.close()


async def test_without_setup_every_check_mounts_the_checkout_as_an_overlay() -> None:
    runtime = FakeBuildRuntime()
    tree = tree_tracking(*TRACKED, setup=None)
    session, store, _ = opening(runtime, PlacedSteps(), tree=tree)

    await built(session)

    assert [spec.binds[0].mode for _, spec in runtime.started] == ["overlay", "overlay"]
    assert kept(store).verify == ()
    await session.close()


async def test_a_check_that_fails_breaks_the_habitat_and_runs_no_later_step() -> None:
    runtime = FakeBuildRuntime()
    steps = PlacedSteps({"Lint": StepFailed("sh: foo: not found")})
    session, store, checkouts = opening(runtime, steps)

    events = await built(session)

    assert states(events) == ["none", "building", "proving", "broken"]
    record = kept(store)
    assert record.last_failure == "Lint failed:\nsh: foo: not found"
    assert (record.habitat_digest, record.slice_digest, record.proven_at) == (None, None, None)
    assert [run.name for run in steps.runs] == ["setup", "Lint"]
    assert runtime.running == []
    assert dropped_builds(checkouts) == [BUILD_CHECKOUT, PROOF_CHECKOUT]
    [proof] = store.proofs_kept
    assert (proof.outcome, proof.output) == ("failed", "Lint failed:\nsh: foo: not found")
    await session.close()


async def test_a_broken_build_keeps_the_digests_of_its_last_proven_one() -> None:
    steps = PlacedSteps()
    session, store, _ = opening(FakeBuildRuntime(), steps)
    await built(session)
    proven = kept(store)
    steps.outcomes["Tests"] = StepFailed("1 failed")

    await asked_and_built(session)

    record = kept(store)
    assert record.state == "broken"
    assert (record.habitat_digest, record.slice_digest) == (HABITAT_ID, SLICE_ID)
    assert record.proven_at == proven.proven_at
    await session.close()


async def test_without_task_checks_the_habitat_breaks_starting_no_proof_container() -> None:
    runtime = FakeBuildRuntime()
    session, store, _ = opening(runtime, PlacedSteps(), checks=())

    events = await built(session)

    assert states(events)[-1] == "broken"
    assert kept(store).last_failure == NO_TASK_CHECKS
    assert runtime.started == []
    await session.close()


async def test_a_runner_that_doesnt_answer_breaks_the_habitat_with_its_message() -> None:
    message = "orbit runner isn't answering at /run/orbit/runner.sock"
    runtime = FakeBuildRuntime(build_failure=message)
    session, store, checkouts = opening(runtime, PlacedSteps())

    events = await built(session)

    assert states(events) == ["none", "building", "broken"]
    assert kept(store).last_failure == f"Build failed:\n{message}"
    assert runtime.slices == [] and runtime.started == []
    assert dropped_builds(checkouts) == [BUILD_CHECKOUT]
    assert store.proofs_kept == []
    await session.close()


async def test_a_tree_that_fails_at_the_base_breaks_the_build() -> None:
    tree = tree_tracking(*TRACKED)
    session, store, _ = opening(FakeBuildRuntime(), PlacedSteps(), tree=tree)
    await until_marked(session)
    await eventually(lambda: not habitat_detecting_of(session).running, poll=0)
    await eventually(lambda: not habitat_building(session), poll=0)
    tree.failures["base_commit"] = TreeFailed("git rev-parse failed")

    await asked_and_built(session)

    assert kept(store).last_failure == "Build failed:\ngit rev-parse failed"
    await session.close()


async def test_cancelling_mid_proof_stops_the_container_and_drops_the_checkout() -> None:
    runtime = FakeBuildRuntime()
    steps = PlacedSteps()
    steps.gate = asyncio.Event()
    session, _, checkouts = opening(runtime, steps)
    await until_marked(session)
    await eventually(lambda: len(steps.runs) == 1)
    assert runtime.running == ["container-1"]

    await session.close()

    assert runtime.running == []
    assert dropped_builds(checkouts) == [BUILD_CHECKOUT, PROOF_CHECKOUT]


async def test_a_proof_cancelled_as_its_container_starts_stops_the_container_started() -> None:
    runtime, steps = GatedStartRuntime(), PlacedSteps()
    session, _, checkouts = opening(runtime, steps)
    await until_marked(session)
    await asyncio.wait_for(runtime.starting.wait(), 5)

    closing = asyncio.create_task(session.close())
    await quiet_within(1)
    runtime.gate.set()
    await closing

    assert (steps.runs, runtime.stopped, runtime.running) == ([], ["container-1"], [])
    assert dropped_builds(checkouts) == [BUILD_CHECKOUT, PROOF_CHECKOUT]


async def test_a_build_asked_for_while_one_runs_is_refused() -> None:
    steps = PlacedSteps()
    steps.gate = asyncio.Event()
    session, _, _ = opening(FakeBuildRuntime(), steps)
    await until_marked(session)
    await eventually(lambda: len(steps.runs) == 1)
    builder = session._builder
    assert builder is not None and builder.activity == "building"

    with pytest.raises(Refused) as refusal:
        session.build_habitat()

    assert refusal.value.message == word_habitat_refusal(HABITAT_BUILD_RUNNING)
    steps.gate.set()
    await session.close()


async def test_a_habitat_without_a_dockerfile_isnt_built() -> None:
    runtime = FakeBuildRuntime()
    tree = tree_tracking("src/main.py")
    session, _, _ = opening(runtime, PlacedSteps(), tree=tree)

    events = await built(session)

    with pytest.raises(Refused) as refusal:
        session.build_habitat()

    assert states(events) == ["none"]
    assert refusal.value.message == word_habitat_refusal(NO_HABITAT_DOCKERFILE)
    assert runtime.builds == []
    await session.close()


async def test_a_proven_habitat_isnt_built_again_as_its_workspace_opens() -> None:
    runtime = FakeBuildRuntime()
    session, store, _ = opening(runtime, PlacedSteps())
    await built(session)
    await session.close()
    again, _, _ = opening(runtime, PlacedSteps(), store=store)

    await built(again)

    assert len(runtime.builds) == 1
    await again.close()


async def test_a_checkout_left_by_an_earlier_orbit_is_dropped_before_its_name_is_used() -> None:
    session, _, checkouts = opening(FakeBuildRuntime(), PlacedSteps())
    checkouts.left["build-1"] = "/state/checkouts/w1/build-1"

    await built(session)

    assert dropped_builds(checkouts) == [BUILD_CHECKOUT, BUILD_CHECKOUT, PROOF_CHECKOUT]
    await session.close()


async def test_each_build_is_traced_with_its_reason_phases_and_digests() -> None:
    traced = Traced()
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps(), telemetry=traced.telemetry)

    await built(session)
    await session.close()

    [span] = traced.spans(SpanName.HABITAT_BUILD)
    assert span.parent is None
    assert dict(span.attributes or {}) == {
        AttributeKey.WORKSPACE_ID: "w1",
        AttributeKey.HABITAT_BUILD_REASON: "opened",
        AttributeKey.HABITAT_BUILD_OUTCOME: "passed",
        AttributeKey.HABITAT_SLICE_OUTCOME: "passed",
        AttributeKey.HABITAT_PROOF_OUTCOME: "passed",
        AttributeKey.HABITAT_DIGEST: HABITAT_ID,
        AttributeKey.HABITAT_SLICE_DIGEST: SLICE_ID,
        AttributeKey.HABITAT_STATE: "proven",
    }


async def test_a_failing_phase_is_traced_as_failed() -> None:
    traced = Traced()
    runtime = FakeBuildRuntime(build_failure="no space left")
    session, _, _ = opening(runtime, PlacedSteps(), telemetry=traced.telemetry)

    await built(session)
    await session.close()

    [span] = traced.spans(SpanName.HABITAT_BUILD)
    attributes = dict(span.attributes or {})
    assert attributes[AttributeKey.HABITAT_BUILD_OUTCOME] == "failed"
    assert attributes[AttributeKey.HABITAT_STATE] == "broken"
    assert AttributeKey.HABITAT_SLICE_OUTCOME not in attributes


def dropped_builds(checkouts: FakeCheckouts) -> list[str]:
    """The checkouts dropped among ``checkouts`` but the agents' own: the builds' and the
    proofs', as the builder's task, started once a build breaks, drops its turn's too if it
    got as far as making one."""
    return [path for path in checkouts.dropped if "/copy-" not in path]


def cleanup_errors(traced: Traced) -> list[object]:
    """The errors of the cleanups that failed, as the build's span records them."""
    [span] = traced.spans(SpanName.HABITAT_BUILD)
    return [
        (event.attributes or {}).get("error")
        for event in span.events
        if event.name == SpanEventName.HABITAT_CLEANUP_FAILED
    ]


async def test_a_container_that_wont_stop_leaves_a_passing_proof_proven() -> None:
    traced = Traced()
    runtime = FakeBuildRuntime(stop_failure="podman stop timed out")
    session, store, _ = opening(runtime, PlacedSteps(), telemetry=traced.telemetry)

    events = await built(session)
    await session.close()

    assert states(events) == ["none", "building", "proving", "proven"]
    [proof] = store.proofs_kept
    assert proof.outcome == "passed"
    assert cleanup_errors(traced) == ["podman stop timed out"] * 3
    [span] = traced.spans(SpanName.HABITAT_BUILD)
    assert span.status.description is None


async def test_a_failing_step_keeps_its_failure_when_its_container_wont_stop() -> None:
    runtime = FakeBuildRuntime(stop_failure="podman stop timed out")
    steps = PlacedSteps({"Lint": StepFailed("sh: foo: not found")})
    session, store, _ = opening(runtime, steps)

    events = await built(session)

    assert kept(store).last_failure == "Lint failed:\nsh: foo: not found"
    assert ("prove", "sh: foo: not found") in progress(events)
    await session.close()


async def test_a_build_checkout_that_wont_drop_leaves_the_habitat_to_slice_and_prove() -> None:
    traced = Traced()
    runtime = FakeBuildRuntime()
    checkouts = FakeCheckouts(drop_failure="rm: permission denied")
    session, store, _ = opening(
        runtime, PlacedSteps(), checkouts=checkouts, telemetry=traced.telemetry
    )

    events = await built(session)
    await session.close()

    assert states(events) == ["none", "building", "proving", "proven"]
    assert len(runtime.slices) == 1
    assert [proof.outcome for proof in store.proofs_kept] == ["passed"]
    assert dropped_builds(checkouts) == [BUILD_CHECKOUT, PROOF_CHECKOUT]
    assert cleanup_errors(traced) == ["rm: permission denied"] * 2


async def test_a_slice_that_fails_breaks_the_habitat_starting_no_proof() -> None:
    traced = Traced()
    runtime = FakeBuildRuntime(slice_failure="no such image")
    session, store, checkouts = opening(runtime, PlacedSteps(), telemetry=traced.telemetry)

    events = await built(session)
    await session.close()

    assert states(events) == ["none", "building", "broken"]
    assert kept(store).last_failure == "Slice failed:\nno such image"
    assert runtime.started == [] and store.proofs_kept == []
    assert dropped_builds(checkouts) == [BUILD_CHECKOUT]
    [span] = traced.spans(SpanName.HABITAT_BUILD)
    assert dict(span.attributes or {})[AttributeKey.HABITAT_SLICE_OUTCOME] == "failed"


async def test_a_container_that_wont_start_breaks_the_habitat_storing_a_failed_proof() -> None:
    runtime = FakeBuildRuntime(start_failure="image not known")
    session, store, checkouts = opening(runtime, PlacedSteps())

    events = await built(session)

    assert states(events)[-1] == "broken"
    assert kept(store).last_failure == "Proof failed:\nimage not known"
    [proof] = store.proofs_kept
    assert (proof.outcome, proof.output) == ("failed", "Proof failed:\nimage not known")
    assert dropped_builds(checkouts) == [BUILD_CHECKOUT, PROOF_CHECKOUT]
    assert runtime.running == []
    await session.close()


class FailingProofStore(FakeStore):
    """A store that can't store a habitat proof."""

    async def save_habitat_proof(self, proof: Any) -> int:
        raise StoreFailed("disk full")


async def test_a_store_that_fails_ends_the_build_recording_the_failure() -> None:
    traced = Traced()
    store = FailingProofStore()
    session, _, checkouts = opening(
        FakeBuildRuntime(), PlacedSteps(), store=store, telemetry=traced.telemetry
    )

    events = await built(session)
    await session.close()

    assert states(events) == ["none", "building", "proving", "broken"]
    assert dropped_builds(checkouts) == [BUILD_CHECKOUT, PROOF_CHECKOUT]
    [span] = traced.spans(SpanName.HABITAT_BUILD)
    assert "disk full" in (span.status.description or "")


class FailingRecordStore(FakeStore):
    """A store that can't save a habitat record in one of the states ``failing``."""

    def __init__(self, *failing: HabitatState) -> None:
        super().__init__()
        self.failing = failing

    async def save_habitat(self, record: HabitatRecord) -> None:
        if record.state in self.failing:
            raise StoreFailed("read-only")
        await super().save_habitat(record)


async def followed_to_the_end(session: WorkspaceHost) -> tuple[list[str], BuildOutcome]:
    """The lines ``orbit habitat build`` says following ``session``'s build of ``w1``'s
    habitat, and how it ends; fails if it doesn't end within two seconds."""
    await greeted(session)
    events = await events_until(
        session,
        Stop("build ended", lambda event: follow_build(event, "w1").outcome is not None),
        timeout=2,
    )
    steps = [follow_build(event, "w1") for event in events]
    outcome = steps[-1].outcome
    assert outcome is not None
    return [line for step in steps for line in step.lines], outcome


async def test_a_build_whose_first_record_cant_be_saved_ends_broken_saying_why() -> None:
    traced = Traced()
    store = FailingRecordStore("building")
    session, _, _ = opening(
        FakeBuildRuntime(), PlacedSteps(), store=store, telemetry=traced.telemetry
    )

    lines, outcome = await followed_to_the_end(session)
    await eventually(lambda: not habitat_building(session), poll=0)
    await session.close()

    assert outcome == Broken()
    assert lines[-2:] == ["Habitat broken.", "  The habitat's build couldn't be saved: read-only"]
    assert kept(store).state == "none"
    [span] = traced.spans(SpanName.HABITAT_BUILD)
    assert "read-only" in (span.status.description or "")


async def test_a_build_whose_last_record_cant_be_saved_ends_broken_after_proving() -> None:
    store = FailingRecordStore("proven")
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps(), store=store)

    lines, outcome = await followed_to_the_end(session)
    await eventually(lambda: not habitat_building(session), poll=0)
    shown = habitat_shown(session)
    await session.close()

    assert outcome == Broken()
    assert "Habitat proving." in lines
    assert lines[-1] == "  The habitat's build couldn't be saved: read-only"
    assert kept(store).state == "proving"
    assert shown is not None and shown.state == "broken"


async def test_without_a_runtime_or_checkouts_habitats_on_build_nothing() -> None:
    without_runtime, _, _ = opening(FakeBuildRuntime(), PlacedSteps(), habitat_runtime=None)
    without_checkouts, _, _ = opening(FakeBuildRuntime(), PlacedSteps(), habitat_checkouts=None)

    assert not builds_habitat(without_runtime)
    assert not builds_habitat(without_checkouts)
    await without_runtime.close()
    await without_checkouts.close()


class Clock:
    """A clock that tells the time it's set to."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class ChattyRuntime(FakeBuildRuntime):
    """A runtime whose builds print ten lines 10 ms apart on ``clock``, then fail."""

    def __init__(self, clock: Clock) -> None:
        super().__init__()
        self.clock = clock

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        for number in range(10):
            on_line(f"line {number}")
            self.clock.now += timedelta(milliseconds=10)
        raise RuntimeFailed("stopped here")


async def test_ten_lines_within_half_a_second_send_the_first_and_the_last() -> None:
    clock = Clock()
    posted: list[Event] = []
    tree = tree_tracking(*TRACKED)
    detection = HabitatDetection(DetectionParts("w1", None, tree, FakeStore(), publish_nothing))
    await detection.detect()
    site = BuilderSite(
        RunSite(ChattyRuntime(clock)),
        "tools",
        NumberedCheckouts(FakeCheckouts(), "w1"),
        MIRROR,
        tree,
        PlacedSteps(),
        UNCAPPED,
    )
    parts = BuilderParts(
        "w1", site, detection, None, lambda: (LINT,), FakeStore(), posted.append, clock
    )

    await build_quietly(HabitatBuilder(parts))

    assert progress(posted) == [("build", "line 0"), ("build", "line 9")]


class ClockSleeps:
    """Sleeps that move ``clock`` on by the length of time asked for, noted in ``slept``, and
    end on the event loop's next turn."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.slept: list[timedelta] = []

    async def sleep(self, duration: timedelta) -> None:
        self.slept.append(duration)
        self.clock.now += duration
        await asyncio.sleep(0)


async def sleep_forever(duration: timedelta) -> None:
    """Never wake."""
    await asyncio.Event().wait()


class QuietRuntime(FakeBuildRuntime):
    """A runtime whose builds print ``A``, then ``B`` 100 ms later on ``clock``, then work
    quietly until :attr:`done` is set, failing with ``failure`` if given."""

    def __init__(self, clock: Clock, failure: str | None = None) -> None:
        super().__init__()
        self.clock = clock
        self.failure = failure
        self.quiet = asyncio.Event()
        self.done = asyncio.Event()

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        on_line("A")
        self.clock.now += timedelta(milliseconds=100)
        on_line("B")
        self.quiet.set()
        await self.done.wait()
        if self.failure is not None:
            raise RuntimeFailed(self.failure)
        return HABITAT_ID


class DrivenRuntime(FakeBuildRuntime):
    """A runtime whose builds print each line put on :attr:`lines`, noting it in
    :attr:`printed`, until ``None`` is put there."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: asyncio.Queue[str | None] = asyncio.Queue()
        self.printed: list[str] = []

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        while (line := await self.lines.get()) is not None:
            on_line(line)
            self.printed.append(line)
        return HABITAT_ID


class LintHeld(PlacedSteps):
    """Placed steps whose ``Lint`` run waits for :attr:`lint_gate` first."""

    def __init__(self) -> None:
        super().__init__()
        self.lint_gate = asyncio.Event()

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step.name == LINT.name:
            self.runs.append(StepRun(step.name, root, place))
            await self.lint_gate.wait()
            return StepPassed("linted")
        return await super().__call__(step, root, place)


async def parts_of(
    runtime: FakeBuildRuntime,
    steps: PlacedSteps,
    posted: list[Event],
    clock: Clock,
    sleep: Sleep,
) -> BuilderParts:
    """The parts of a builder for ``w1`` building with ``runtime``, proving with ``steps`` and
    ``LINT``, posting to ``posted``, throttled by ``clock`` and waiting with ``sleep``."""
    tree = tree_tracking(*TRACKED)
    detection = HabitatDetection(DetectionParts("w1", None, tree, FakeStore(), publish_nothing))
    await detection.detect()
    site = BuilderSite(
        RunSite(runtime),
        "tools",
        NumberedCheckouts(FakeCheckouts(), "w1"),
        MIRROR,
        tree,
        steps,
        UNCAPPED,
    )
    return BuilderParts(
        "w1", site, detection, None, lambda: (LINT,), FakeStore(), posted.append, clock, sleep=sleep
    )


async def builder_of(
    runtime: FakeBuildRuntime,
    steps: PlacedSteps,
    posted: list[Event],
    clock: Clock,
    sleep: Sleep,
) -> HabitatBuilder:
    """A builder made of the parts :func:`parts_of` gives for the same arguments."""
    return HabitatBuilder(await parts_of(runtime, steps, posted, clock, sleep))


async def test_a_held_line_is_posted_once_the_interval_passes_and_not_again_as_its_phase_ends() -> (
    None
):
    clock = Clock()
    sleeps = ClockSleeps(clock)
    posted: list[Event] = []
    runtime = QuietRuntime(clock)
    builder = await builder_of(runtime, PlacedSteps(), posted, clock, sleeps.sleep)
    builder.start("asked")

    await eventually(lambda: ("build", "B") in progress(posted), poll=0)
    assert progress(posted) == [("build", "A"), ("build", "B")]
    assert sleeps.slept == [timedelta(milliseconds=400)]
    runtime.done.set()
    await quiet(builder)

    assert [line for phase, line in progress(posted) if phase == "build"] == ["A", "B"]


async def test_a_held_line_newer_than_the_timer_is_posted_once_its_own_interval_passes() -> None:
    clock = Clock()
    start = clock.now
    sleeps = HeldSleeps()
    posted: list[Event] = []
    runtime = DrivenRuntime()
    builder = await builder_of(runtime, PlacedSteps(), posted, clock, sleeps.sleep)
    builder.start("asked")

    async def print_at(milliseconds: int, line: str) -> None:
        clock.now = start + timedelta(milliseconds=milliseconds)
        await runtime.lines.put(line)
        await eventually(lambda: runtime.printed[-1:] == [line], poll=0)

    await print_at(0, "A")
    await print_at(100, "B")
    await eventually(lambda: sleeps.asleep.is_set(), poll=0)
    await print_at(500, "C")
    await print_at(600, "D")
    await sleeps.wake()
    await eventually(lambda: len(sleeps.slept) == 2, poll=0)

    assert progress(posted) == [("build", "A"), ("build", "C")]
    assert sleeps.slept == [timedelta(milliseconds=400), timedelta(milliseconds=400)]
    clock.now = start + timedelta(seconds=1)
    await sleeps.wake()
    await eventually(lambda: ("build", "D") in progress(posted), poll=0)
    await runtime.lines.put(None)
    await quiet(builder)

    assert [line for phase, line in progress(posted) if phase == "build"] == ["A", "C", "D"]


async def test_a_proof_steps_running_line_is_posted_while_it_runs() -> None:
    clock = Clock()
    posted: list[Event] = []
    steps = LintHeld()
    builder = await builder_of(FakeBuildRuntime(), steps, posted, clock, ClockSleeps(clock).sleep)
    builder.start("asked")

    await eventually(lambda: [run.name for run in steps.runs] == ["setup", "Lint"], poll=0)
    await eventually(lambda: ("prove", "Running Lint") in progress(posted), poll=0)
    steps.lint_gate.set()
    await quiet(builder)

    assert progress(posted)[-2:] == [
        ("prove", "Running Lint"),
        ("prove", "linted"),
    ]


async def test_a_build_that_ends_or_fails_leaves_no_timer_running() -> None:
    before = asyncio.all_tasks()
    for failure in (None, "stopped here"):
        clock = Clock()
        runtime = QuietRuntime(clock, failure)
        builder = await builder_of(runtime, PlacedSteps(), [], clock, sleep_forever)
        builder.start("asked")
        await runtime.quiet.wait()
        runtime.done.set()

        await quiet(builder)

        assert asyncio.all_tasks() == before


async def test_a_build_stopped_by_closing_leaves_no_timer_running() -> None:
    before = asyncio.all_tasks()
    clock = Clock()
    runtime = QuietRuntime(clock)
    builder = await builder_of(runtime, PlacedSteps(), [], clock, sleep_forever)
    builder.start("asked")
    await runtime.quiet.wait()

    await builder.close()

    assert builder.activity == "idle"
    assert asyncio.all_tasks() == before


async def test_opening_a_habitat_due_to_be_built_starts_one_build_in_the_background() -> None:
    clock = Clock()
    runtime = FakeBuildRuntime()
    builder = await builder_of(runtime, PlacedSteps(), [], clock, sleep_forever)

    await builder.open()

    assert builder.activity == "building"
    await eventually(lambda: builder.activity == "idle", poll=0)
    assert len(runtime.builds) == 1
    await builder.close()


async def test_builds_started_while_one_runs_queue_one_more_run_after_it() -> None:
    clock, steps, traced = Clock(), PlacedSteps(), Traced()
    steps.gate = asyncio.Event()
    runtime = FakeBuildRuntime()
    parts = replace(
        await parts_of(runtime, steps, [], clock, sleep_forever), telemetry=traced.telemetry
    )
    builder = HabitatBuilder(parts)
    builder.start("asked")
    await eventually(lambda: len(steps.runs) == 1, poll=0)

    builder.start("first")
    builder.start("newest")
    steps.gate.set()
    await quiet(builder)

    assert len(runtime.builds) == 2
    reasons = [
        dict(span.attributes or {})[AttributeKey.HABITAT_BUILD_REASON]
        for span in traced.spans(SpanName.HABITAT_BUILD)
    ]
    assert reasons == ["asked", "newest"]
    assert detected(parts).state == "proven"
    await builder.close()


async def test_closing_the_builder_stops_its_running_build_and_starts_none_after() -> None:
    clock, steps = Clock(), PlacedSteps()
    steps.gate = asyncio.Event()
    runtime = FakeBuildRuntime()
    builder = await builder_of(runtime, steps, [], clock, sleep_forever)
    builder.start("asked")
    await eventually(lambda: len(steps.runs) == 1, poll=0)

    await builder.close()
    builder.start("again")

    assert runtime.running == []
    assert builder.activity == "idle"
    assert len(runtime.builds) == 1


class CrashingRuntime(FakeBuildRuntime):
    """A runtime whose builds fail with an error nothing expects."""

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        raise ValueError("bug")


async def test_a_build_that_crashes_posts_the_crash() -> None:
    posted: list[Event] = []
    builder = await builder_of(CrashingRuntime(), PlacedSteps(), posted, Clock(), sleep_forever)

    builder.start("asked")
    await eventually(lambda: builder.activity == "idle", poll=0)

    [crash] = [event for event in posted if isinstance(event, ErrorOccurred)]
    assert "habitat build" in crash.message
    await builder.close()


async def test_a_builder_without_a_store_proves_the_habitat_storing_no_proof() -> None:
    tree = tree_tracking(*TRACKED)
    detection = HabitatDetection(DetectionParts("w1", None, tree, FakeStore(), publish_nothing))
    await detection.detect()
    site = BuilderSite(
        RunSite(FakeBuildRuntime()),
        "tools",
        NumberedCheckouts(FakeCheckouts(), "w1"),
        MIRROR,
        tree,
        PlacedSteps(),
        UNCAPPED,
    )
    parts = BuilderParts(
        "w1", site, detection, None, lambda: (LINT,), FakeStore(), lambda event: None, Clock()
    )

    await build_quietly(HabitatBuilder(parts))

    assert detected(parts).state == "proven"


async def test_a_proof_of_several_steps_finds_its_variables_once_after_the_builds() -> None:
    asked: list[str] = []

    async def find_counted_env() -> Mapping[str, str]:
        asked.append("env")
        return {"HTTPS_PROXY": "http://orbit-gateway-fake:3128"}

    runtime = FakeBuildRuntime()
    clock = Clock()
    parts = await parts_of(runtime, PlacedSteps(), [], clock, sleep_forever)
    site = replace(parts.site, find_env=find_counted_env)
    proving = replace(parts, site=site, task_checks=lambda: (LINT, TESTS))

    await build_quietly(HabitatBuilder(proving))

    assert detected(proving).state == "proven"
    assert (asked, len(runtime.started)) == (["env", "env"], 3)
    assert {spec.env["HTTPS_PROXY"] for _, spec in runtime.started} == {
        "http://orbit-gateway-fake:3128"
    }


@dataclass(frozen=True)
class RecordingSeat(CheckSeat):
    """A seat at uncapped slots noting in :attr:`log` each time it's held and released."""

    log: list[str] = field(default_factory=list)

    @asynccontextmanager
    async def hold(self, asker: str | None = None) -> AsyncIterator[None]:
        """Hold a slot for the block, as :meth:`CheckSeat.hold` does, noting it."""
        async with super().hold(asker):
            self.log.append("held")
            try:
                yield
            finally:
                self.log.append("released")


class SeatWatchingSteps(PlacedSteps):
    """Placed steps noting in ``seat``'s log each step's name as it runs."""

    def __init__(self, seat: RecordingSeat, outcomes: Mapping[str, StepOutcome]) -> None:
        super().__init__(outcomes)
        self.seat = seat

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.seat.log.append(step.name)
        return await super().__call__(step, root, place)


def seat_recording() -> RecordingSeat:
    """A recording seat at slots of its own, without a cap."""
    slots = CheckSlots()
    return RecordingSeat(lambda: slots, "w1", lambda: BACKGROUND)


async def test_the_proof_holds_its_check_slot_while_every_step_runs_and_releases_it() -> None:
    failed = StepFailed("no")
    for outcomes, ran in (({}, ["setup", "Lint"]), ({"setup": failed}, ["setup"])):
        seat = seat_recording()
        tree = tree_tracking(*TRACKED)
        detection = HabitatDetection(DetectionParts("w1", None, tree, FakeStore(), publish_nothing))
        await detection.detect()
        steps = SeatWatchingSteps(seat, outcomes)
        site = BuilderSite(
            RunSite(FakeBuildRuntime()),
            "tools",
            NumberedCheckouts(FakeCheckouts(), "w1"),
            MIRROR,
            tree,
            steps,
            seat,
        )
        parts = BuilderParts(
            "w1", site, detection, None, lambda: (LINT,), FakeStore(), lambda event: None, Clock()
        )

        await build_quietly(HabitatBuilder(parts))

        assert seat.log == ["held", *ran, "released"]


async def test_the_proof_waits_for_a_check_slot_taken_elsewhere_before_running_a_step() -> None:
    steps = PlacedSteps()
    session, store, _ = opening(FakeBuildRuntime(), steps)
    control_plane(session).cap_checks(1)
    other = CheckSeat(lambda: session.check_slots, "w2", lambda: BACKGROUND)
    assert await other.acquire()

    await until_marked(session)
    await eventually(lambda: session.check_slots.waiting == 1, poll=0)

    assert steps.runs == []
    other.release()
    await eventually(lambda: not habitat_building(session), poll=0)
    assert [run.name for run in steps.runs] == ["setup", "Lint", "Tests"]
    assert kept(store).state == "proven"
    await session.close()


async def test_the_proof_waits_for_its_containers_memory_before_running_a_step() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    runtime.memory_capacity = convert_megabytes(4096)
    session, store, _ = opening(runtime, steps)
    served(session, parts=PlaneParts(container_capacity=runtime.find_capacity))
    other = session.container_memory.hold("w2", BACKGROUND, None, convert_megabytes(4096))
    await other.__aenter__()

    await until_marked(session)
    await eventually(lambda: session.container_memory.find_waits("w1", BACKGROUND) != (), poll=0)

    assert steps.runs == []
    await other.__aexit__(None, None, None)
    await eventually(lambda: not habitat_building(session), poll=0)
    assert [run.name for run in steps.runs] == ["setup", "Lint", "Tests"]
    assert kept(store).state == "proven"
    await session.close()


async def publish_nothing(event: Event) -> None:
    """Publish ``event`` to no one."""


async def test_orbit_stopping_mid_build_ends_its_follower_saying_the_connection_closed() -> None:
    runtime = FakeBuildRuntime()
    steps = PlacedSteps()
    session, _, _ = opening(runtime, steps)
    await built(session)
    steps.gate = asyncio.Event()
    plane = control_plane(session)
    lines: list[str] = []
    following = asyncio.create_task(
        build_habitat(plane.connect(), None, "orbit-habitat test", "w1", lines.append)
    )
    await eventually(lambda: len(steps.runs) == 4)

    await plane.close()

    outcome = await asyncio.wait_for(following, 2)
    assert outcome == Failed(CLOSED)
    assert lines[0].startswith("Habitat building")
    assert not habitat_building(session)
    assert runtime.running == []
