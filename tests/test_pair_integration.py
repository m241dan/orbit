import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any, Literal

import pytest
from opentelemetry.trace import StatusCode

from orbit.agent.application.check_slots import BACKGROUND, UNCAPPED, CheckSeat, CheckSlots
from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.integration_pod import IntegrationPod, PodSide
from orbit.agent.application.pair_landings import (
    IntegrationRefused,
    LandingParts,
    PairLandings,
)
from orbit.agent.application.pair_parking import PairParking, PodParts
from orbit.agent.application.ports import (
    ContainerPlace,
    ContractFilesFailed,
    ReadFailed,
    StorageFailed,
    TreeFailed,
)
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.task_pairs import PairSide, TaskPairs
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.application.workspace_pairs import NO_WORKSPACE_PAIRS
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.domain.memory import (
    NO_MEMORY,
    Memory,
    MemoryGate,
    MemoryRank,
    MemoryWait,
    convert_megabytes,
)
from orbit.agent.domain.pair_integration import (
    LANDING_CONFLICT,
    LANDING_HALTED,
    LANDING_HELD,
    LANDING_REBASING,
    PAIR_JOB_RETRY_DELAYS,
    POD_START,
    IntegrationFailed,
    Rebase,
    build_step_command,
    is_mended_by_fix,
    is_pair_over,
    move_pair,
    name_step,
    start_integrating,
    word_integration_fix,
    word_landing_failed,
    word_landing_fix,
    word_no_pod_side,
    word_pair_job_failed,
    word_pair_job_given_up,
    word_pairs_not_reopened,
    word_side_gone,
)
from orbit.agent.domain.pairs import (
    Contract,
    IntegrationService,
    IntegrationStep,
    TaskPair,
    TaskRef,
)
from orbit.agent.domain.peer_mail import Pairing
from orbit.agent.domain.verification import (
    StepFailed,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.execution import ignore_awaited, ignore_change
from orbit.execution.sleeping import Sleep
from orbit.protocol import Event, Notice, PairState
from orbit.tracing import (
    AttributeKey,
    Attributes,
    NoSpan,
    NoTelemetry,
    Span,
    SpanName,
    Telemetry,
    use_span,
)
from tests.agent_fakes import (
    NO_TREE,
    ROLES,
    FakeTree,
    beside_for,
    checking,
    desk_for,
    refuse_nothing,
    session_for,
)
from tests.habitat_fakes import (
    Answer,
    FakeBuildRuntime,
    FakeCheckouts,
    PlacedSteps,
    Spawned,
)
from tests.loop_quiet import quiet_within
from tests.memory_fakes import POD_ROOM_GATE, TODAYS_GATE, as_pod, as_turn
from tests.pair_fakes import (
    FakePairStore,
    GatedPairStore,
    failing_storage,
    find_no_side,
    habitat_of,
    has_landed_sides,
    landings_in,
    remembers_pair,
)
from tests.pair_pods import GatedProbes, answering, is_probe, no_wait
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

API = TaskRef("api", "s1", "1")
CLIENT = TaskRef("client", "s1", "7")
SERVICE = IntegrationService("api", ("serve",), 8000, "http://localhost:8000/health")
STEP = IntegrationStep("client", ("npm", "test"), {})
CONTRACT = Contract("k1", "p1", 1, "GET /items.", {}, (SERVICE,), (STEP,))
PAIR = TaskPair("p1", "api", API, CLIENT, "k1", "working", 0, 0)
ESCALATED = TaskPair("p2", "api", TaskRef("api", "s1", "2"), CLIENT, "k2", "escalated", 0, 0)
SPEC = ContainerSpec("sha256:slice", "root", (), {}, "none", None, {})


@dataclass(frozen=True, eq=False)
class ErrorSpan(NoSpan):
    errors: list[str] = field(default_factory=list)

    def error(self, message: str, exception: BaseException | None = None) -> None:
        self.errors.append(message)


@dataclass(frozen=True, eq=False)
class EndedErrorSpan(ErrorSpan):
    ended: asyncio.Event = field(default_factory=asyncio.Event)

    def end(self) -> None:
        self.ended.set()


class ErrorTelemetry(NoTelemetry):
    def __init__(self) -> None:
        self.started: list[EndedErrorSpan] = []

    def start(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> EndedErrorSpan:
        span = EndedErrorSpan(name)
        self.started.append(span)
        return span


class CommandSteps:
    def __init__(self) -> None:
        self.ran: list[tuple[tuple[str, ...], str, ContainerPlace]] = []

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.ran.append((step.command, root, place))
        return StepPassed("ok")


def pod_sides(runtime: FakeBuildRuntime, run_step: CommandSteps) -> list[PodSide]:
    return [PodSide(name, runtime, SPEC, f"/work/{name}", run_step) for name in ("api", "client")]


def test_a_steps_variables_are_set_through_env_after_a_double_dash() -> None:
    step = IntegrationStep("client", ("npm", "test"), {"API": "8000", "-u": "x"})

    assert build_step_command(step) == ("env", "--", "API=8000", "-u=x", "npm", "test")
    assert build_step_command(STEP) == ("npm", "test")


def test_a_pair_integrates_only_while_it_works_and_both_sides_are_parked() -> None:
    assert start_integrating(PAIR, (True, False)) is None
    assert start_integrating(replace(PAIR, state="landing"), (True, True)) is None
    integrating = start_integrating(PAIR, (True, True))
    assert integrating is not None
    assert integrating.state == "integrating"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("integrating", "working"),
        ("integrating", "ready"),
        ("ready", "landing"),
        ("ready", "working"),
        ("landing", "landed"),
        ("landing", "integrating"),
        ("landing", "working"),
    ],
)
def test_a_pairs_check_and_landing_move_it_on_as_they_go(
    before: PairState, after: PairState
) -> None:
    assert move_pair(replace(PAIR, state=before), after) == replace(PAIR, state=after)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("escalated", "working"),
        ("escalated", "ready"),
        ("escalated", "landed"),
        ("landed", "working"),
        ("landed", "integrating"),
        ("working", "ready"),
        ("integrating", "landed"),
    ],
)
def test_a_pairs_check_and_landing_move_it_nowhere_they_dont_lead(
    before: PairState, after: PairState
) -> None:
    assert move_pair(replace(PAIR, state=before), after) is None


@pytest.mark.parametrize(
    ("state", "over"),
    [
        ("landed", True),
        ("given_up", True),
        ("escalated", True),
        ("draft", False),
        ("working", False),
        ("integrating", False),
        ("ready", False),
        ("landing", False),
    ],
)
def test_a_pair_is_over_once_landed_given_up_or_escalated(state: PairState, over: bool) -> None:
    assert is_pair_over(replace(PAIR, state=state)) is over


def test_a_failure_before_any_step_ran_names_no_workspace() -> None:
    failed = IntegrationFailed(POD_START, None, "no runtime")

    assert word_integration_fix(failed, "api").startswith(
        "The integration check failed at the pod's start: no runtime\n\n"
    )


def test_a_side_not_served_and_one_without_contained_steps_say_which() -> None:
    assert word_side_gone("api") == "api isn't served with the pair's session open."
    assert word_no_pod_side("api") == "api runs no steps in containers from a proven habitat."
    assert word_landing_failed("api", "conflict") == (
        "The paired work in api didn't land, so the pair works on: conflict"
    )


def test_only_a_landing_refused_for_no_halt_hold_or_recipe_rebase_needs_a_fix() -> None:
    assert not is_mended_by_fix(LANDING_HALTED)
    assert not is_mended_by_fix(LANDING_HELD)
    assert not is_mended_by_fix(LANDING_REBASING)
    assert is_mended_by_fix(LANDING_CONFLICT)
    assert word_landing_fix("conflict").startswith("The paired work didn't land: conflict\n\n")


async def test_mail_with_no_pairs_hears_of_nothing_parked() -> None:
    pairing = Pairing(PAIR, API, "provider", CONTRACT)

    await NO_WORKSPACE_PAIRS.note_parked(pairing)


async def test_a_pod_that_cant_start_fails_the_check_before_any_service() -> None:
    runtime = FakeBuildRuntime(start_failure="podman is gone")

    failed = await IntegrationPod(runtime, {}, no_wait).run(
        pod_sides(runtime, CommandSteps()), CONTRACT
    )

    assert failed == IntegrationFailed(POD_START, None, "podman is gone")


async def test_a_pod_that_cant_be_removed_is_recorded_on_the_span_after_the_check() -> None:
    runtime, steps, span = FakeBuildRuntime(stop_failure="busy"), CommandSteps(), ErrorSpan("check")
    runtime.answers = answering()

    with use_span(span):
        failed = await IntegrationPod(runtime, {}, no_wait).run(pod_sides(runtime, steps), CONTRACT)

    assert failed is None
    assert span.errors == ["Couldn't remove the integration pod: busy"]
    [(command, root, _)] = steps.ran
    assert (command, root) == (("npm", "test"), "/work/client")


async def test_a_service_that_exits_before_it_is_ready_fails_the_check_with_its_output() -> None:
    runtime = FakeBuildRuntime()

    def exits(spawned: Spawned) -> Answer:
        return Answer(3, "port in use")

    runtime.answers = exits

    failed = await IntegrationPod(runtime, {}, no_wait).run(
        pod_sides(runtime, CommandSteps()), CONTRACT
    )

    assert failed == IntegrationFailed(
        "service serve", "api", "It exited with status 3 before it was ready:\nport in use"
    )
    assert runtime.stopped_pods == ["pod-1"]


async def test_a_service_the_runtime_cant_spawn_fails_the_check_naming_it() -> None:
    runtime = FakeBuildRuntime()

    failed = await IntegrationPod(runtime, {}, no_wait).run(
        pod_sides(runtime, CommandSteps()), CONTRACT
    )

    assert failed == IntegrationFailed("service serve", "api", "the fake runtime runs no commands")


async def test_a_check_cancelled_while_it_waits_for_a_service_still_removes_its_pod() -> None:
    runtime = GatedProbes()
    check = asyncio.create_task(
        IntegrationPod(runtime, {}, no_wait).run(pod_sides(runtime, CommandSteps()), CONTRACT)
    )
    await eventually(lambda: any(is_probe(each) for each in runtime.spawned))

    check.cancel()

    with pytest.raises(asyncio.CancelledError):
        await check
    assert runtime.stopped_pods == ["pod-1"]


async def test_a_check_cancelled_again_while_its_pod_is_removed_still_removes_it() -> None:
    runtime = GatedProbes()
    runtime.stop_gate.clear()
    check = asyncio.create_task(
        IntegrationPod(runtime, {}, no_wait).run(pod_sides(runtime, CommandSteps()), CONTRACT)
    )
    await eventually(lambda: any(is_probe(each) for each in runtime.spawned))
    check.cancel()
    await eventually(lambda: runtime.stopping == ["pod-1"])

    check.cancel()
    runtime.stop_gate.set()

    with pytest.raises(asyncio.CancelledError):
        await check
    assert runtime.stopped_pods == ["pod-1"]


class FakeLane:
    """Each landing, fix and place is noted, and each scripted list (:attr:`reasons`,
    :attr:`rebases`, :attr:`failures`, :attr:`pod_failures`) answers the next call in turn; a rebase
    waits for :attr:`gate` while it's set."""

    def __init__(self, workspace_id: str, runtime: FakeBuildRuntime, *parked: str) -> None:
        self.workspace_id = workspace_id
        self.runtime = runtime
        self.parked = set(parked)
        self.reasons: list[str | None] = []
        self.rebases: list[Rebase] = []
        self.refusal: str | None = None
        self.landed: list[str] = []
        self.fixes: list[tuple[str, str]] = []
        self.on_land: Callable[[], None] = ignore_change
        self.failures: list[TreeFailed] = []
        self.pod_failures: list[TreeFailed] = []
        self.gate: asyncio.Event | None = None
        self.on_refuse: Callable[[], Awaitable[None]] | None = None
        self.refused_work: Literal["kept", "dropped"] = "kept"
        self.steps = PlacedSteps()
        self.seat: CheckSeat | None = UNCAPPED

    def is_parked(self, task_id: str) -> bool:
        return task_id in self.parked

    def find_pod_seat(self) -> CheckSeat | None:
        return self.seat

    @asynccontextmanager
    async def enter_pod_side(self, task_id: str, contract: Contract) -> AsyncIterator[PodSide]:
        if self.pod_failures:
            raise self.pod_failures.pop(0)
        if self.refusal is not None:
            raise IntegrationRefused(self.workspace_id, self.refusal)
        name = self.workspace_id
        yield PodSide(name, self.runtime, SPEC, f"/work/{name}", self.steps)

    async def rebase(self, task_id: str) -> Rebase:
        if self.gate is not None:
            await self.gate.wait()
        return self.rebases.pop(0) if self.rebases else "unmoved"

    async def land(self, task_id: str) -> str | None:
        if self.failures:
            raise self.failures.pop(0)
        reason = self.reasons.pop(0) if self.reasons else None
        if reason is None:
            self.parked.discard(task_id)
            self.landed.append(task_id)
            self.on_land()
        else:
            await self._refuse(task_id)
        return reason

    async def _refuse(self, task_id: str) -> None:
        if self.refused_work == "dropped":
            self.parked.discard(task_id)
        if self.on_refuse is not None:
            await self.on_refuse()

    async def queue_fix(self, task_id: str, prompt: str) -> None:
        self.fixes.append((task_id, prompt))


@dataclass
class Landings:
    """Each publish sets ``publishing``, then waits for ``published`` to be set."""

    landings: PairLandings
    store: FakePairStore
    api: FakeLane
    client: FakeLane
    served: dict[str, FakeLane]
    states: list[str]
    events: list[Event]
    publishing: asyncio.Event
    published: asyncio.Event
    pair: TaskPair = PAIR

    @property
    def state(self) -> str:
        return self.store.pairs[self.pair.id].state

    async def note_both_parked(self) -> None:
        await self.landings.note_parked(self.pair.provider)
        await self.landings.note_parked(self.pair.consumer)

    async def park(self) -> None:
        """Note both sides parked, and wait for the pair to settle."""
        await self.note_both_parked()
        await eventually(
            lambda: self.state in ("working", "landed") and self.states[-1] != "integrating"
        )


async def landings_of(
    store: FakePairStore | None = None,
    sleep: Sleep = no_wait,
    telemetry: Telemetry | None = None,
    pair: TaskPair = PAIR,
) -> Landings:
    store, runtime = store or FakePairStore(), FakeBuildRuntime()
    runtime.answers = answering()
    await store.save_pair(pair)
    await store.save_contract(CONTRACT)
    api = FakeLane("api", runtime, pair.provider.task_id)
    client = FakeLane("client", runtime, pair.consumer.task_id)
    served = {"api": api, "client": client}
    states: list[str] = []
    events: list[Event] = []
    publishing, published = asyncio.Event(), asyncio.Event()
    published.set()

    async def tell(pair: TaskPair) -> None:
        states.append(pair.state)

    async def publish(pair: TaskPair, event: Event) -> None:
        events.append(event)
        publishing.set()
        await published.wait()

    parts = LandingParts(sleep, telemetry or NoTelemetry())
    landings = PairLandings(store, lambda ref: served.get(ref.workspace_id), tell, publish, parts)
    return Landings(
        landings, store, api, client, served, states, events, publishing, published, pair
    )


async def test_a_pair_with_one_side_parked_waits_for_the_other() -> None:
    landed = await landings_of()
    landed.client.parked.clear()

    await landed.landings.note_parked(API)
    await landed.landings.note_parked(TaskRef("api", "s1", "unpaired"))

    assert landed.states == []
    await landed.landings.close()


async def test_a_pair_passing_its_check_lands_provider_then_consumer() -> None:
    landed = await landings_of()

    await landed.park()

    assert landed.states == ["integrating", "ready", "landing", "landed"]
    assert (landed.api.landed, landed.client.landed) == (["1"], ["7"])


async def test_a_pair_landed_end_to_end_remembers_none_of_its_sides_as_landed() -> None:
    landed = await landings_of()

    await landed.park()

    assert landed.state == "landed"
    assert not has_landed_sides(landed.landings, PAIR.id)


async def test_a_side_refusing_its_place_in_the_pod_gives_both_sides_a_fix() -> None:
    landed = await landings_of()
    landed.client.refusal = "client runs no steps in containers."

    await landed.park()

    assert landed.states == ["integrating", "working"]
    [(task, prompt)] = landed.api.fixes
    assert task == "1"
    assert prompt.startswith(
        "The integration check failed at the pod's start, run in client (the other side): "
        "client runs no steps in containers."
    )
    assert len(landed.client.fixes) == 1


async def test_a_provider_that_doesnt_land_sends_the_pair_back_to_working_saying_why() -> None:
    landed = await landings_of()
    landed.api.reasons = [LANDING_HELD]

    await landed.park()

    assert landed.states[-1] == "working"
    assert landed.events == [Notice(message=word_landing_failed("api", LANDING_HELD))]
    assert landed.client.landed == []
    assert landed.api.fixes == landed.client.fixes == []


async def test_a_consumer_conflicting_on_its_moved_base_gets_a_fix_and_the_pair_works_on() -> None:
    landed = await landings_of()
    landed.client.rebases = ["conflict"]

    await landed.park()

    assert landed.states[-1] == "working"
    assert landed.events == [Notice(message=word_landing_failed("client", LANDING_CONFLICT))]
    assert landed.api.landed == ["1"]
    assert landed.client.fixes == [("7", word_landing_fix(LANDING_CONFLICT))]
    assert landed.api.fixes == []


async def test_a_side_refused_for_a_fix_mended_reason_with_no_work_parked_gets_no_fix() -> None:
    landed = await landings_of()
    landed.client.reasons = [LANDING_CONFLICT]
    landed.client.refused_work = "dropped"

    await landed.park()

    assert landed.states[-1] == "working"
    assert landed.events == [Notice(message=word_landing_failed("client", LANDING_CONFLICT))]
    assert landed.client.fixes == []


async def test_a_side_whose_workspace_is_no_longer_served_is_told_and_gets_no_fix() -> None:
    landed = await landings_of()
    reported: list[dict[str, Any]] = []
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(lambda _, context: reported.append(context))

    def close_client() -> None:
        del landed.served["client"]

    landed.api.on_land = close_client

    await landed.park()
    await landed.landings.close()

    loop.set_exception_handler(None)
    assert landed.states[-1] == "working"
    assert landed.events == [
        Notice(message=word_landing_failed("client", word_side_gone("client")))
    ]
    assert landed.client.fixes == []
    assert reported == []


async def test_a_consumer_failing_its_check_again_gets_a_fix_once_the_provider_landed() -> None:
    landed = await landings_of()
    landed.client.rebases = ["rebased"]

    def close_api() -> None:
        del landed.served["api"]

    landed.api.on_land = close_api

    await landed.park()

    assert landed.states == ["integrating", "ready", "landing", "integrating", "working"]
    [(task, prompt)] = landed.client.fixes
    assert task == "7"
    assert prompt.startswith("The integration check failed at the pod's start, run in api")
    assert landed.api.fixes == []


async def test_a_pair_whose_consumer_didnt_land_lands_it_alone_once_it_parks_again() -> None:
    landed = await landings_of()
    landed.client.reasons = [LANDING_HALTED]
    await landed.park()
    assert landed.api.landed == ["1"]
    assert has_landed_sides(landed.landings, PAIR.id)

    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: landed.state == "landed")

    assert landed.api.landed == ["1"]
    assert landed.client.landed == ["7"]
    assert not has_landed_sides(landed.landings, PAIR.id)


async def test_a_provider_landed_before_its_consumers_conflict_isnt_landed_again() -> None:
    landed = await landings_of()
    landed.client.rebases = ["conflict"]
    await landed.park()

    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: landed.state == "landed")

    assert (landed.api.landed, landed.client.landed) == (["1"], ["7"])


async def test_a_pair_escalated_while_working_after_its_provider_landed_forgets_it() -> None:
    landed = await landings_of()
    landed.client.reasons = [LANDING_HALTED]
    await landed.park()
    await landed.store.save_pair(replace(PAIR, state="escalated"))

    await landed.landings.note_parked(CLIENT)

    assert landed.state == "escalated"
    assert not has_landed_sides(landed.landings, PAIR.id)
    await landed.landings.close()


async def test_a_pair_refused_landing_for_a_hold_then_escalated_keeps_nothing_of_it() -> None:
    landed = await landings_of()
    landed.client.reasons = [LANDING_HELD]
    await landed.park()
    await landed.store.save_pair(replace(PAIR, state="escalated"))

    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)

    assert landed.state == "escalated"
    assert (landed.api.landed, landed.client.landed) == (["1"], [])
    assert not remembers_pair(landed.landings, PAIR.id)
    await landed.landings.close()


@pytest.mark.parametrize("reason", [LANDING_HELD, LANDING_HALTED])
async def test_a_pair_noted_parked_while_its_refused_landing_is_told_lands(reason: str) -> None:
    landed = await landings_of()
    landed.api.reasons = [reason]
    landed.published.clear()
    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(landed.publishing.is_set)

    await landed.landings.note_parked(API)
    landed.published.set()
    await eventually(lambda: landed.state == "landed")

    assert (landed.api.landed, landed.client.landed) == (["1"], ["7"])
    assert landed.api.fixes == landed.client.fixes == []


async def test_noting_a_side_parked_while_its_pairs_job_runs_leaves_the_pair_as_it_is() -> None:
    landed = await landings_of()
    landed.api.reasons = [LANDING_HELD]
    landed.published.clear()
    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(landed.publishing.is_set)
    told = list(landed.states)

    await landed.landings.note_parked(CLIENT)

    assert landed.state == "working"
    assert landed.states == told
    landed.published.set()
    await landed.landings.close()


async def test_a_pair_noted_parked_before_its_refused_landing_sends_it_to_working_lands() -> None:
    landed = await landings_of()
    landed.api.reasons = [LANDING_HELD]

    async def lift() -> None:
        await landed.landings.note_parked(API)

    landed.api.on_refuse = lift

    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: landed.state == "landed")

    assert landed.states == [
        *("integrating", "ready", "landing", "working"),
        *("integrating", "ready", "landing", "landed"),
    ]
    assert (landed.api.landed, landed.client.landed) == (["1"], ["7"])


async def test_a_pair_noted_parked_while_its_conflicting_landing_is_refused_waits_for_a_fix() -> (
    None
):
    landed = await landings_of()
    landed.client.reasons = [LANDING_CONFLICT]

    async def release() -> None:
        await landed.landings.note_parked(API)

    landed.client.on_refuse = release

    await landed.park()
    await landed.landings.close()

    assert landed.state == "working"
    assert landed.states == ["integrating", "ready", "landing", "working"]
    assert landed.client.fixes == [("7", word_landing_fix(LANDING_CONFLICT))]


async def test_a_pair_refused_landing_for_a_hold_with_no_side_noted_parked_works_on() -> None:
    landed = await landings_of()
    landed.api.reasons = [LANDING_HELD, LANDING_HELD]

    await landed.park()
    await landed.landings.close()

    assert landed.states == ["integrating", "ready", "landing", "working"]
    assert landed.api.reasons == [LANDING_HELD]


async def test_a_pair_noted_parked_as_its_held_landings_job_ends_integrates_and_lands() -> None:
    landed = await landings_of()
    landed.api.reasons = [LANDING_HELD]
    noting: list[asyncio.Task[None]] = []

    async def lift() -> None:
        noting.append(asyncio.create_task(landed.landings.note_parked(API)))

    landed.api.on_refuse = lift

    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: landed.state == "landed")

    assert landed.states == [
        *("integrating", "ready", "landing", "working"),
        *("integrating", "ready", "landing", "landed"),
    ]
    assert (landed.api.landed, landed.client.landed) == (["1"], ["7"])
    await asyncio.gather(*noting)


class Sleeps:
    """Waits out none of each duration, noting it, and lets others run once, or, while :attr:`gate`
    is set, waits for it."""

    def __init__(self) -> None:
        self.durations: list[timedelta] = []
        self.gate: asyncio.Event | None = None

    async def __call__(self, duration: timedelta) -> None:
        self.durations.append(duration)
        await (asyncio.sleep(0) if self.gate is None else self.gate.wait())


GIT_FAILED = TreeFailed("git merge failed")


async def test_a_landing_failing_in_git_once_works_on_telling_both_then_integrates_and_lands() -> (
    None
):
    sleeps = Sleeps()
    landed = await landings_of(sleep=sleeps)
    landed.api.failures = [GIT_FAILED]

    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: landed.state == "landed")

    assert landed.states == [
        *("integrating", "ready", "landing", "working"),
        *("integrating", "ready", "landing", "landed"),
    ]
    assert landed.events == [Notice(message=word_pair_job_failed("git merge failed"))]
    assert sleeps.durations == [PAIR_JOB_RETRY_DELAYS[0]]
    assert (landed.api.landed, landed.client.landed) == (["1"], ["7"])


async def test_a_landing_failing_every_time_works_on_after_its_last_retry_telling_both() -> None:
    sleeps = Sleeps()
    landed = await landings_of(sleep=sleeps)
    tries = len(PAIR_JOB_RETRY_DELAYS) + 1
    landed.api.failures = [GIT_FAILED] * (tries + 1)

    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    assert await quiet_within(1.0)

    assert landed.state == "working"
    assert landed.states.count("integrating") == tries
    assert landed.events == [
        *[Notice(message=word_pair_job_failed("git merge failed"))] * (tries - 1),
        Notice(message=word_pair_job_given_up("git merge failed", tries)),
    ]
    assert sleeps.durations == list(PAIR_JOB_RETRY_DELAYS)
    assert landed.api.parked == {"1"}
    assert landed.api.landed == landed.client.landed == []


async def test_a_pair_whose_sides_work_is_parked_no_more_after_the_backoff_isnt_integrated() -> (
    None
):
    sleeps = Sleeps()
    sleeps.gate = asyncio.Event()
    landed = await landings_of(sleep=sleeps)
    landed.api.failures = [GIT_FAILED]
    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: sleeps.durations)

    landed.client.parked.clear()
    sleeps.gate.set()
    assert await quiet_within(1.0)

    assert landed.states == ["integrating", "ready", "landing", "working"]


async def test_a_pair_escalated_while_its_failing_landing_runs_isnt_integrated_again() -> None:
    sleeps = Sleeps()
    landed = await landings_of(sleep=sleeps)
    landed.client.gate = asyncio.Event()
    landed.client.failures = [GIT_FAILED]
    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: landed.state == "landing")

    await landed.store.save_pair(replace(PAIR, state="escalated"))
    landed.client.gate.set()
    assert await quiet_within(1.0)

    assert landed.state == "escalated"
    assert (sleeps.durations, landed.events) == ([], [])
    assert landed.states.count("integrating") == 1


async def test_closing_the_landings_during_a_retrys_backoff_starts_no_check() -> None:
    sleeps = Sleeps()
    sleeps.gate = asyncio.Event()
    landed = await landings_of(sleep=sleeps)
    landed.api.failures = [GIT_FAILED]
    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: sleeps.durations)

    await landed.landings.close()
    sleeps.gate.set()
    assert await quiet_within(1.0)

    assert landed.states == ["integrating", "ready", "landing", "working"]


class ArmedSleeps(Sleeps):
    """The first backoff calls ``arm`` first."""

    def __init__(self, arm: Callable[[], None]) -> None:
        super().__init__()
        self.arm = arm

    async def __call__(self, duration: timedelta) -> None:
        if not self.durations:
            self.arm()
        await super().__call__(duration)


class PairUnloaded(FakePairStore):
    """Each load raises the next of :attr:`load_failures`."""

    def __init__(self) -> None:
        super().__init__()
        self.load_failures: list[ReadFailed] = []

    async def load_pair(self, pair_id: str) -> TaskPair | None:
        if self.load_failures:
            raise self.load_failures.pop(0)
        return await super().load_pair(pair_id)


LOCKED = ReadFailed("database is locked")


async def test_a_retry_whose_store_fails_to_load_once_checks_again_later_and_lands() -> None:
    store = PairUnloaded()
    sleeps = ArmedSleeps(lambda: store.load_failures.append(LOCKED))
    landed = await landings_of(store, sleeps)
    landed.api.failures = [GIT_FAILED]

    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: landed.state == "landed")

    assert landed.states == [
        *("integrating", "ready", "landing", "working"),
        *("integrating", "ready", "landing", "landed"),
    ]
    assert landed.events == [
        Notice(message=word_pair_job_failed("git merge failed")),
        Notice(message=word_pair_job_failed("database is locked")),
    ]
    assert sleeps.durations == list(PAIR_JOB_RETRY_DELAYS[:2])
    assert (landed.api.landed, landed.client.landed) == (["1"], ["7"])


async def test_a_retry_whose_store_fails_to_save_once_checks_again_later_and_lands() -> None:
    store = IntegratingUnsaved()
    sleeps = ArmedSleeps(lambda: store.integrating_failures.append(failing_storage()))
    landed = await landings_of(store, sleeps)
    landed.api.failures = [GIT_FAILED]

    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: landed.state == "landed")

    assert landed.states == [
        *("integrating", "ready", "landing", "working"),
        *("integrating", "ready", "landing", "landed"),
    ]
    assert landed.events == [
        Notice(message=word_pair_job_failed("git merge failed")),
        Notice(message=word_pair_job_failed("disk full")),
    ]
    assert sleeps.durations == list(PAIR_JOB_RETRY_DELAYS[:2])


async def test_a_retry_whose_store_fails_to_save_every_time_works_on_telling_both() -> None:
    store = IntegratingUnsaved()
    sleeps = ArmedSleeps(lambda: store.integrating_failures.extend([failing_storage()] * 10))
    landed = await landings_of(store, sleeps)
    tries = len(PAIR_JOB_RETRY_DELAYS) + 1
    landed.api.failures = [GIT_FAILED]

    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    assert await quiet_within(1.0)

    assert landed.state == "working"
    assert landed.events == [
        Notice(message=word_pair_job_failed("git merge failed")),
        *[Notice(message=word_pair_job_failed("disk full"))] * (tries - 2),
        Notice(message=word_pair_job_given_up("disk full", tries)),
    ]
    assert sleeps.durations == list(PAIR_JOB_RETRY_DELAYS)
    assert landed.api.parked == {"1"}


async def test_a_retry_whose_store_keeps_failing_ends_its_job_recording_it_on_its_span() -> None:
    telemetry, store = ErrorTelemetry(), PairUnloaded()
    sleeps = ArmedSleeps(lambda: store.load_failures.extend([LOCKED] * 10))
    landed = await landings_of(store, sleeps, telemetry)
    landed.api.failures = [GIT_FAILED]
    reported: list[dict[str, Any]] = []
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(lambda _, context: reported.append(context))

    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    assert await quiet_within(1.0)

    loop.set_exception_handler(None)
    assert reported == []
    assert landed.state == "working"
    assert landed.events == [Notice(message=word_pair_job_failed("git merge failed"))]
    assert sleeps.durations == [PAIR_JOB_RETRY_DELAYS[0]]
    [span] = telemetry.started
    assert span.ended.is_set()
    tries = len(PAIR_JOB_RETRY_DELAYS) + 1
    assert span.errors == [
        word_pair_job_failed("git merge failed"),
        *[word_pair_job_failed("database is locked")] * (tries - 2),
        *[word_pair_job_given_up("database is locked", tries)] * 2,
    ]


class ContractUnread(FakePairStore):
    """The latest contract can't be read the first time it's asked for."""

    def __init__(self) -> None:
        super().__init__()
        self.read_failures = [ReadFailed("database is locked")]

    async def load_latest_contract(self, contract_id: str) -> Contract | None:
        if self.read_failures:
            raise self.read_failures.pop(0)
        return await super().load_latest_contract(contract_id)


async def test_a_check_failing_in_the_store_works_on_telling_both_and_keeps_the_work_parked() -> (
    None
):
    sleeps = Sleeps()
    sleeps.gate = asyncio.Event()
    landed = await landings_of(ContractUnread(), sleeps)

    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: sleeps.durations)
    await landed.landings.close()

    assert landed.state == "working"
    assert landed.events == [Notice(message=word_pair_job_failed("database is locked"))]
    assert (landed.api.parked, landed.client.parked) == ({"1"}, {"7"})
    assert landed.api.landed == landed.client.landed == []


class IntegratingUnsaved(FakePairStore):
    """Each save as integrating raises the next of :attr:`integrating_failures`."""

    def __init__(self) -> None:
        super().__init__()
        self.integrating_failures: list[StorageFailed] = []

    async def save_pair(self, pair: TaskPair) -> None:
        if pair.state == "integrating" and self.integrating_failures:
            raise self.integrating_failures.pop(0)
        await super().save_pair(pair)


async def fail_integrating_again(sleep: Sleep) -> Landings:
    store = IntegratingUnsaved()
    landed = await landings_of(store, sleep)
    landed.api.reasons = [LANDING_HELD]
    landed.published.clear()
    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(landed.publishing.is_set)

    await landed.landings.note_parked(API)
    store.integrating_failures = [failing_storage()]
    landed.published.set()
    return landed


async def test_a_pair_failing_in_the_store_as_it_integrates_again_works_on_telling_both() -> None:
    sleeps = Sleeps()
    sleeps.gate = asyncio.Event()
    reported: list[dict[str, Any]] = []
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(lambda _, context: reported.append(context))
    landed = await fail_integrating_again(sleeps)
    await eventually(lambda: sleeps.durations)
    landed.client.parked.clear()
    sleeps.gate.set()
    assert await quiet_within(1.0)
    await landed.landings.close()

    loop.set_exception_handler(None)
    assert landed.state == "working"
    assert landed.events == [
        Notice(message=word_landing_failed("api", LANDING_HELD)),
        Notice(message=word_pair_job_failed("disk full")),
    ]
    assert reported == []


async def test_a_pair_failing_in_the_store_once_as_it_integrates_again_lands_after_a_backoff() -> (
    None
):
    sleeps = Sleeps()
    landed = await fail_integrating_again(sleeps)

    await eventually(lambda: landed.state == "landed")

    assert sleeps.durations == [PAIR_JOB_RETRY_DELAYS[0]]
    assert (landed.api.landed, landed.client.landed) == (["1"], ["7"])


async def test_a_pair_job_whose_check_fails_in_git_records_the_failure_on_its_own_span() -> None:
    traced = Traced()
    landed = await landings_of(telemetry=traced.telemetry)
    landed.api.pod_failures = [GIT_FAILED]

    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: landed.state == "landed")
    await landed.landings.close()

    [span] = traced.spans(SpanName.PAIR_INTEGRATION)
    assert span.end_time is not None
    assert dict(span.attributes or {}) == {AttributeKey.PAIR_ID: PAIR.id}
    assert span.status.status_code is StatusCode.ERROR
    assert span.status.description == word_pair_job_failed("git merge failed")
    assert [event.name for event in span.events] == ["exception"]


async def test_a_pair_job_that_lands_cleanly_ends_its_own_trace_with_no_error() -> None:
    traced = Traced()
    landed = await landings_of(telemetry=traced.telemetry)

    with traced.telemetry.span(SpanName.COMMAND):
        await landed.park()
    await landed.landings.close()

    [span] = traced.spans(SpanName.PAIR_INTEGRATION)
    assert span.parent is None
    assert dict(span.attributes or {}) == {AttributeKey.PAIR_ID: PAIR.id}
    assert span.status.status_code is StatusCode.UNSET


async def test_reopening_pairs_the_store_cant_read_records_the_failure_on_its_own_span() -> None:
    traced = Traced()
    landed = await landings_of()
    landed.store.read_failure = ReadFailed("database is locked")
    parts = LandingParts(no_wait, traced.telemetry)
    pairs = TaskPairs(landed.store, find_no_side, parts=parts)

    await pairs.reopen(["api", "client"])

    [span] = traced.spans(SpanName.PAIR_REOPEN)
    assert span.status.status_code is StatusCode.ERROR
    assert span.status.description == word_pairs_not_reopened("database is locked")


async def test_a_pair_a_restart_left_integrating_works_again_and_lands() -> None:
    landed = await landings_of()
    integrating = replace(PAIR, state="integrating")
    await landed.store.save_pair(integrating)

    await landed.landings.reopen([integrating, ESCALATED])
    await eventually(lambda: landed.state == "landed")

    assert landed.states == ["working", "integrating", "ready", "landing", "landed"]
    assert (landed.api.landed, landed.client.landed) == (["1"], ["7"])
    assert ESCALATED.id not in landed.store.pairs


async def test_a_pair_a_restart_left_landing_lands_only_the_side_still_parked() -> None:
    landed = await landings_of()
    landed.api.parked.clear()
    await landed.store.save_pair(replace(PAIR, state="landing"))

    await landed.landings.reopen(landed.store.pairs.values())
    await eventually(lambda: landed.state == "landed")

    assert (landed.api.landed, landed.client.landed) == ([], ["7"])


async def test_a_pair_a_restart_left_with_no_work_parked_only_works_again() -> None:
    landed = await landings_of()
    landed.api.parked.clear()
    landed.client.parked.clear()
    await landed.store.save_pair(replace(PAIR, state="ready"))

    await landed.landings.reopen(landed.store.pairs.values())

    assert landed.states == ["working"]
    await landed.landings.close()


async def test_reopening_leaves_a_pair_whose_check_and_landing_run_here_alone() -> None:
    landed = await landings_of()
    landed.client.gate = asyncio.Event()
    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: landed.state == "landing")

    await landed.landings.reopen(landed.store.pairs.values())
    landed.client.gate.set()
    await eventually(lambda: landed.state == "landed")

    assert "working" not in landed.states


async def test_closing_the_landings_mid_check_removes_the_checks_pod() -> None:
    landed = await landings_of()
    runtime = GatedProbes()
    landed.api.runtime = landed.client.runtime = runtime
    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: any(is_probe(each) for each in runtime.spawned))

    await landed.landings.close()

    assert runtime.stopped_pods == ["pod-1"]
    assert landed.api.landed == landed.client.landed == []


def pairs_over(landed: Landings) -> TaskPairs:
    def find_side(workspace_id: str) -> PairSide:
        tasks = Tasks(TaskBoard(), ignore_awaited)
        lane = landed.served.get(workspace_id)
        side = PairSide(workspace_id, "s1", None, "proven", tasks, ignore_awaited, ROLES, *IDLE)
        return replace(side, lane=lane)

    return TaskPairs(landed.store, find_side, parts=LandingParts(no_wait))


IDLE = (ignore_change, refuse_nothing)

REVISION = {"pair_id": PAIR.id, "text": "GET /items, paged."}


async def escalate_while_checking(failure: StepFailed | None) -> Landings:
    landed = await landings_of()
    pairs = pairs_over(landed)
    landed.client.steps.gate = asyncio.Event()
    await pairs.note_parked(API)
    await pairs.note_parked(CLIENT)
    await eventually(lambda: landed.client.steps.runs)

    await pairs.revise(PAIR.owner_workspace_id, REVISION, 1)
    if failure is not None:
        landed.client.steps.outcomes[name_step(1, STEP)] = failure
    landed.client.steps.gate.set()

    assert await quiet_within(1.0)
    return landed


async def test_a_pair_escalated_while_its_check_runs_gets_no_fix_when_the_check_fails() -> None:
    landed = await escalate_while_checking(StepFailed("2 tests failed"))

    assert landed.state == "escalated"
    assert landed.api.fixes == landed.client.fixes == []
    assert "working" not in landed.states


async def test_a_pair_escalated_while_its_check_runs_lands_nothing_when_the_check_passes() -> None:
    landed = await escalate_while_checking(None)

    assert landed.state == "escalated"
    assert landed.api.landed == landed.client.landed == []
    assert "ready" not in landed.states


@pytest.mark.parametrize(
    ("rebases", "failure"),
    [(["conflict"], None), (["rebased"], None), ([], TreeFailed("git merge failed"))],
)
async def test_a_pair_escalated_while_its_consumer_lands_is_moved_no_further(
    rebases: list[Rebase], failure: TreeFailed | None
) -> None:
    landed = await landings_of()
    landed.client.gate = asyncio.Event()
    landed.client.rebases = rebases
    landed.client.failures = [] if failure is None else [failure]
    await landed.landings.note_parked(API)
    await landed.landings.note_parked(CLIENT)
    await eventually(lambda: landed.state == "landing")

    await landed.store.save_pair(replace(PAIR, state="escalated"))
    landed.client.gate.set()

    assert await quiet_within(1.0)
    assert landed.state == "escalated"
    assert (landed.client.landed, landed.client.fixes, landed.events) == ([], [], [])
    assert landed.api.landed == ["1"]
    assert not has_landed_sides(landed.landings, PAIR.id)


async def test_a_pair_escalated_by_a_revision_after_only_its_provider_landed_forgets_it() -> None:
    landed = await landings_of()
    landed.client.reasons = [LANDING_HALTED]
    pairs = pairs_over(landed)
    await pairs.note_parked(API)
    await pairs.note_parked(CLIENT)
    await eventually(lambda: landed.api.landed == ["1"] and landed.state == "working")
    assert await quiet_within(1.0)
    assert has_landed_sides(landings_in(pairs), PAIR.id)

    await pairs.revise(PAIR.owner_workspace_id, REVISION, 1)

    assert landed.state == "escalated"
    assert not has_landed_sides(landings_in(pairs), PAIR.id)
    await pairs.close()


async def test_a_revision_racing_a_move_of_its_pair_keeps_its_count() -> None:
    store = GatedPairStore()
    landed = await landings_of(store)
    pairs = pairs_over(landed)
    revising = asyncio.create_task(pairs.revise(PAIR.owner_workspace_id, REVISION, 3))
    await eventually(lambda: store.waiting == 1)
    parking = [asyncio.create_task(pairs.note_parked(ref)) for ref in (API, CLIENT)]
    assert await quiet_within(1.0)

    store.gate.set()
    await asyncio.gather(revising, *parking)
    await eventually(lambda: landed.state == "landed")

    assert store.pairs[PAIR.id].revisions_used == 1


def lane_of(tree: FakeTree) -> WorkLane:
    tasks = Tasks(TaskBoard(), ignore_awaited)
    desk = desk_for(ignore_awaited, tree=tree)
    verifier = Verifier(
        checking((), PlacedSteps()).verification, lambda: (), tasks, ignore_awaited, tree
    )
    return WorkLane(desk, tasks, verifier, beside_for(desk, tasks))


async def test_a_side_without_contained_steps_takes_no_place_in_a_pod() -> None:
    parking = PairParking("api", lane_of(FakeTree()), None, ignore_change)

    with pytest.raises(IntegrationRefused) as refused:
        async with parking.enter_pod_side("1", CONTRACT):
            pass

    assert (refused.value.workspace_id, refused.value.reason) == ("api", word_no_pod_side("api"))


async def test_a_side_whose_contract_files_cant_be_written_takes_no_place_in_a_pod() -> None:
    tree = FakeTree()
    site = ContainerSite(
        RunSite(FakeBuildRuntime(), addresses=RunAddresses()),
        "api",
        "/m",
        lambda: habitat_of("api"),
        FakeCheckouts(),
    )

    async def fail_writing(contract: Contract) -> str:
        raise ContractFilesFailed("disk full")

    parts = PodParts(tree, StepImages(site), UNCAPPED, fail_writing, PlacedSteps())
    parking = PairParking("api", lane_of(tree), parts, ignore_change)

    with pytest.raises(IntegrationRefused) as refused:
        async with parking.enter_pod_side("1", CONTRACT):
            pass

    assert refused.value.reason == "disk full"
    assert tree.copied == []
    await asyncio.sleep(0)


LIMIT = convert_megabytes(512)


@dataclass(frozen=True)
class Seated:
    parking: PairParking
    seat: CheckSeat
    slots: CheckSlots
    memory: ContainerMemory
    images: StepImages


def seated() -> Seated:
    tree = FakeTree()
    site = ContainerSite(
        RunSite(FakeBuildRuntime(), addresses=RunAddresses()),
        "api",
        "/m",
        lambda: habitat_of("api"),
        FakeCheckouts(),
    )

    async def write(contract: Contract) -> str:
        return "/state/contracts/k1/1"

    async def find_capacity() -> Memory:
        return LIMIT

    slots, memory, images = (
        CheckSlots(1),
        ContainerMemory(TODAYS_GATE, find_capacity),
        StepImages(site),
    )
    seat = CheckSeat(
        lambda: slots, "api", lambda: BACKGROUND, containers=lambda: memory, limit=LIMIT
    )
    parts = PodParts(tree, images, seat, write, PlacedSteps())
    parking = PairParking("api", lane_of(tree), parts, ignore_change)
    return Seated(parking, seat, slots, memory, images)


async def test_a_pair_parkings_pod_seat_is_its_parts_seat_and_none_without_parts() -> None:
    side = seated()

    assert side.parking.find_pod_seat() == side.seat
    assert PairParking("api", lane_of(FakeTree()), None, ignore_change).find_pod_seat() is None


async def pass_whole_capacity(side: Seated) -> None:
    async with asyncio.timeout(5), side.seat.hold("ahead"):
        pass


async def test_a_side_in_a_pod_holds_its_image_until_it_leaves_taking_no_slot_or_memory() -> None:
    side = seated()

    async with side.parking.enter_pod_side("1", CONTRACT):
        await pass_whole_capacity(side)
        assert side.slots.taken == 0
        assert side.images.held

    assert side.images.held == frozenset()


async def test_a_side_leaving_a_pod_by_an_error_frees_its_image() -> None:
    side = seated()

    with pytest.raises(RuntimeError):
        async with side.parking.enter_pod_side("1", CONTRACT):
            raise RuntimeError("the check broke")

    assert side.images.held == frozenset()


POD_LIMIT = convert_megabytes(4096)

PLENTY = convert_megabytes(65536)


@dataclass(frozen=True)
class Place:
    slots: CheckSlots
    memory: ContainerMemory
    capacity: Memory


def place_for(max_checks: int, capacity: Memory, gate: MemoryGate = TODAYS_GATE) -> Place:
    async def find_capacity() -> Memory:
        return capacity

    return Place(CheckSlots(max_checks), ContainerMemory(gate, find_capacity), capacity)


def seat_pair(landed: Landings, place: Place) -> Landings:
    for lane in (landed.api, landed.client):
        lane.seat = CheckSeat(
            lambda: place.slots,
            lane.workspace_id,
            lambda: "s1",
            containers=lambda: place.memory,
            limit=POD_LIMIT,
        )
    return landed


SECOND_PAIR = replace(
    PAIR, provider=TaskRef("api", "s1", "2"), consumer=TaskRef("client", "s1", "8")
)


async def seated_pair(place: Place, pair: TaskPair = PAIR) -> Landings:
    return seat_pair(await landings_of(pair=pair), place)


async def seated_pairs(place: Place) -> tuple[Landings, Landings]:
    return await seated_pair(place), await seated_pair(place, SECOND_PAIR)


async def start_checks(*pairs: Landings) -> None:
    for landed in pairs:
        await landed.note_both_parked()


async def assert_place_free(place: Place) -> None:
    assert place.slots.taken == 0
    async with (
        asyncio.timeout(5),
        place.memory.hold("probe", "s9", None, place.capacity, as_pod("ahead")),
    ):
        pass


def gate_pod(landed: Landings) -> asyncio.Event:
    gate = asyncio.Event()
    landed.client.steps.gate = gate
    return gate


def is_in_pod(landed: Landings) -> bool:
    return bool(landed.client.steps.runs)


def fixed_as_failed(landed: Landings, workspace_id: str, reason: str) -> list[tuple[str, str]]:
    failed = IntegrationFailed(POD_START, workspace_id, reason)
    return [(landed.pair.provider.task_id, word_integration_fix(failed, "api"))]


async def test_a_pair_with_one_check_slot_finishes_its_check_and_lands() -> None:
    landed = await seated_pair(place_for(1, PLENTY))

    await landed.park()

    assert landed.state == "landed"


async def test_two_pairs_with_two_check_slots_both_finish_their_checks() -> None:
    place = place_for(2, PLENTY)
    first, second = await seated_pairs(place)
    gates = [gate_pod(first), gate_pod(second)]

    await start_checks(first, second)
    await eventually(lambda: is_in_pod(first) and is_in_pod(second))
    assert place.slots.taken == 2
    for gate in gates:
        gate.set()

    await eventually(lambda: first.state == second.state == "landed")


async def test_two_pairs_with_memory_for_two_containers_finish_one_after_the_other() -> None:
    place = place_for(0, POD_LIMIT + POD_LIMIT)
    first, second = await seated_pairs(place)
    gate = gate_pod(first)

    await start_checks(first, second)
    await eventually(lambda: is_in_pod(first) and place.memory.find_waits("api", "s1"))
    assert not is_in_pod(second)
    gate.set()

    await eventually(lambda: first.state == second.state == "landed")


async def test_a_pair_needing_more_than_the_whole_capacity_runs_alone() -> None:
    landed = await seated_pair(place_for(1, convert_megabytes(6144)))

    await landed.park()

    assert landed.state == "landed"


async def test_a_pair_finishes_as_one_pod_on_the_pod_room_line_while_agents_fill_the_runner() -> (
    None
):
    place = place_for(1, POD_LIMIT + POD_LIMIT, POD_ROOM_GATE)
    landed = await seated_pair(place)
    gate = gate_pod(landed)

    async with place.memory.hold("coder", "s9", "c1", place.capacity, as_turn("ahead")):
        await start_checks(landed)
        await eventually(lambda: is_in_pod(landed))
        assert place.slots.taken == 1
        late_pod = asyncio.create_task(hold_until_cancelled(place, "ahead"))
        await eventually(lambda: place.memory.find_waits("writer", "s9"))
        gate.set()
        await eventually(lambda: landed.state == "landed")
        late_pod.cancel()
        await asyncio.gather(late_pod, return_exceptions=True)
    assert place.memory.find_waits("writer", "s9") == ()
    await assert_place_free(place)


async def test_a_pair_finishes_as_one_of_one_local_pod_and_frees_its_place() -> None:
    place = place_for(1, PLENTY, replace(TODAYS_GATE, local_pods=1))
    landed = await seated_pair(place)
    gate = gate_pod(landed)

    await start_checks(landed)
    await eventually(lambda: is_in_pod(landed))
    late_pod = asyncio.create_task(hold_until_cancelled(place, "ahead"))
    await eventually(lambda: place.memory.find_waits("writer", "s9"))
    gate.set()
    await eventually(lambda: landed.state == "landed")

    await eventually(lambda: place.memory.find_waits("writer", "s9") == ())
    late_pod.cancel()
    await asyncio.gather(late_pod, return_exceptions=True)
    await assert_place_free(place)


@asynccontextmanager
async def occupied(place: Place) -> AsyncIterator[None]:
    async with place.memory.hold("other", "s9", None, place.capacity, as_pod("ahead")):
        yield


async def test_a_pair_waiting_for_memory_holds_no_slot_and_waits_as_its_provider() -> None:
    place = place_for(1, POD_LIMIT + POD_LIMIT)
    landed = await seated_pair(place)

    async with occupied(place):
        await start_checks(landed)
        await eventually(lambda: place.memory.find_waits("api", "s1"))

        assert (place.slots.taken, place.slots.waiting) == (0, 0)
        assert place.slots.find_askers("api", "s1") == ()
        assert place.memory.find_waits("api", "s1") == (
            MemoryWait("1", NO_MEMORY, POD_LIMIT + POD_LIMIT),
        )
        assert place.memory.find_waits("client", "s1") == ()
        await landed.landings.close()


async def hold_until_cancelled(place: Place, rank: MemoryRank) -> None:
    async with place.memory.hold("writer", "s9", "w1", POD_LIMIT, as_pod(rank)):
        await asyncio.Event().wait()


async def test_a_pair_waits_ahead_of_a_scenario_writer_that_came_first_as_one_hold() -> None:
    place = place_for(1, POD_LIMIT + POD_LIMIT)
    landed = await seated_pair(place)
    gate = gate_pod(landed)

    async with occupied(place):
        writer = asyncio.create_task(hold_until_cancelled(place, "behind"))
        await eventually(lambda: place.memory.find_waits("writer", "s9"))
        await start_checks(landed)
        await eventually(lambda: place.memory.find_waits("api", "s1"))

    await eventually(lambda: is_in_pod(landed))
    assert place.memory.find_waits("writer", "s9") == (MemoryWait("w1", NO_MEMORY, POD_LIMIT),)
    gate.set()
    await eventually(lambda: landed.state == "landed")
    await eventually(lambda: place.memory.find_waits("writer", "s9") == ())
    writer.cancel()
    with pytest.raises(asyncio.CancelledError):
        await writer


async def test_a_pair_cancelled_while_it_waits_for_its_place_gives_back_everything() -> None:
    place = place_for(1, POD_LIMIT + POD_LIMIT)
    landed = await seated_pair(place)

    async with occupied(place):
        await start_checks(landed)
        await eventually(lambda: place.memory.find_waits("api", "s1"))
        await landed.landings.close()

    await assert_place_free(place)


async def test_a_pair_cancelled_while_its_pod_runs_gives_back_everything() -> None:
    place = place_for(1, POD_LIMIT + POD_LIMIT)
    landed = await seated_pair(place)
    gate_pod(landed)

    await start_checks(landed)
    await eventually(lambda: is_in_pod(landed))
    assert place.slots.taken == 1
    await landed.landings.close()

    await assert_place_free(place)


async def test_a_pair_cancelled_while_it_waits_ends_cancelled_staying_where_it_was() -> None:
    place = place_for(1, POD_LIMIT + POD_LIMIT)
    landed = await seated_pair(place)

    async with occupied(place):
        await start_checks(landed)
        await eventually(lambda: place.memory.find_waits("api", "s1"))
        await landed.landings.close()

    assert landed.state == "integrating"
    assert landed.api.fixes == landed.client.fixes == []


async def test_a_pair_whose_providers_wait_is_dropped_is_refused_as_the_provider_gone() -> None:
    place = place_for(1, POD_LIMIT + POD_LIMIT)
    landed = await seated_pair(place)

    async with occupied(place):
        await start_checks(landed)
        await eventually(lambda: place.memory.find_waits("api", "s1"))
        place.slots.drop("api")
        place.memory.drop("api")
        await eventually(lambda: landed.state == "working")

    assert landed.api.fixes == fixed_as_failed(landed, "api", word_side_gone("api"))
    assert len(landed.client.fixes) == 1
    await assert_place_free(place)


async def test_a_pair_whose_providers_slot_wait_is_dropped_is_refused_too() -> None:
    place = place_for(1, PLENTY)
    first, second = await seated_pairs(place)
    gate = gate_pod(first)

    await start_checks(first, second)
    await eventually(lambda: is_in_pod(first) and place.slots.waiting == 1)
    place.slots.drop("api")
    await eventually(lambda: second.state == "working")
    gate.set()
    await eventually(lambda: first.state == "landed")

    assert second.api.fixes == fixed_as_failed(second, "api", word_side_gone("api"))
    await assert_place_free(place)


async def test_a_pair_whose_consumer_goes_while_it_waits_is_refused_once_granted() -> None:
    place = place_for(1, POD_LIMIT + POD_LIMIT)
    landed = await seated_pair(place)

    async with occupied(place):
        await start_checks(landed)
        await eventually(lambda: place.memory.find_waits("api", "s1"))
        del landed.served["client"]
    await eventually(lambda: landed.state == "working")

    assert landed.api.fixes == fixed_as_failed(landed, "client", word_side_gone("client"))
    await assert_place_free(place)


@pytest.mark.parametrize("side", ["api", "client"])
async def test_a_side_without_a_pod_seat_refuses_the_check_before_any_place_is_taken(
    side: str,
) -> None:
    place = place_for(1, POD_LIMIT + POD_LIMIT)
    landed = await seated_pair(place)
    landed.served[side].seat = None

    async with occupied(place):
        await landed.park()

    assert landed.state == "working"
    assert landed.api.fixes == fixed_as_failed(landed, side, word_no_pod_side(side))
    assert place.slots.taken == 0


async def test_a_pair_with_one_side_unlimited_waits_for_the_other_sides_memory() -> None:
    place = place_for(1, POD_LIMIT + POD_LIMIT)
    landed = await seated_pair(place)
    seat = landed.client.seat
    assert seat is not None
    landed.client.seat = replace(seat, limit=None)

    async with occupied(place):
        await start_checks(landed)
        await eventually(lambda: place.memory.find_waits("api", "s1"))
        [wait] = place.memory.find_waits("api", "s1")
        assert wait.needed == POD_LIMIT
        await landed.landings.close()


async def test_a_pair_with_neither_side_limited_holds_no_memory() -> None:
    place = place_for(1, POD_LIMIT + POD_LIMIT)
    landed = await seated_pair(place)
    for lane in (landed.api, landed.client):
        seat = lane.seat
        assert seat is not None
        lane.seat = replace(seat, limit=None)

    async with occupied(place):
        await landed.park()

    assert landed.state == "landed"


def parked_side(
    runtime: FakeBuildRuntime, workspace_id: str, dress: Callable[[ContainerSite], ContainerSite]
) -> PairParking:
    tree = FakeTree()
    site = ContainerSite(
        RunSite(runtime, addresses=RunAddresses()),
        workspace_id,
        "/m",
        lambda: habitat_of(workspace_id),
        FakeCheckouts(),
    )

    async def write(contract: Contract) -> str:
        return f"/state/contracts/k1/{workspace_id}"

    parts = PodParts(tree, StepImages(dress(site)), UNCAPPED, write, PlacedSteps())
    return PairParking(workspace_id, lane_of(tree), parts, ignore_change)


async def start_pod_specs(dress: Callable[[ContainerSite], ContainerSite]) -> list[ContainerSpec]:
    runtime = FakeBuildRuntime()
    runtime.answers = answering()
    api, client = (parked_side(runtime, name, dress) for name in ("api", "client"))
    async with (
        api.enter_pod_side("1", CONTRACT) as provider,
        client.enter_pod_side("7", CONTRACT) as consumer,
    ):
        failed = await IntegrationPod(runtime, {}, no_wait).run([provider, consumer], CONTRACT)
    assert failed is None
    return [spec for _, spec in runtime.started]


async def test_a_checks_pod_containers_get_the_test_podman_their_sites_ask_for() -> None:
    specs = await start_pod_specs(lambda site: replace(site, test_access="test-podman"))

    assert len(specs) == 2
    assert all((spec.kind, spec.test_access) == ("check", "test-podman") for spec in specs)


async def test_a_checks_pod_containers_get_no_test_podman_by_default() -> None:
    specs = await start_pod_specs(lambda site: site)

    assert len(specs) == 2
    assert all((spec.kind, spec.test_access) == ("check", "none") for spec in specs)


async def test_a_checks_pod_containers_get_the_in_memory_tmp_their_sites_give() -> None:
    specs = await start_pod_specs(lambda site: replace(site, tmp_size=convert_megabytes(512)))

    assert [spec.tmp_size for spec in specs] == [convert_megabytes(512)] * 2


async def test_a_checks_pod_containers_get_no_in_memory_tmp_by_default() -> None:
    specs = await start_pod_specs(lambda site: site)

    assert [spec.tmp_size for spec in specs] == [None, None]


def test_a_plain_directorys_workspace_has_no_lane_for_its_pairs() -> None:
    host, _, _ = session_for(tree=NO_TREE)

    side = host.make_pair_side()

    assert isinstance(side, PairSide)
    assert side.lane is None
