from dataclasses import dataclass
from functools import partial, reduce

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from orbit.agent.domain.habitat_settings import HabitatSettings, find_memory_gate
from orbit.agent.domain.memory import (
    MEMORY_RANKS,
    NO_MEMORY,
    GateRules,
    HeldMemory,
    HolderKind,
    Lending,
    Memory,
    MemoryGate,
    MemoryLine,
    MemoryNeed,
    MemoryRank,
    MemorySizes,
    MemoryStart,
    PodRoom,
    SharedLine,
    WaitingNeed,
    choose_lending,
    choose_line_rules,
    choose_memory_line,
    choose_turn_lending,
    choose_work_rank,
    convert_megabytes,
    find_gate_passing,
    find_line_passing,
    find_passing,
    is_gate_passing_at_once,
)
from orbit.protocol.models import WorkspaceLevel

ROOMY = PodRoom(convert_megabytes(16384), convert_megabytes(4096), convert_megabytes(1024))

SMALL = PodRoom(convert_megabytes(8192), convert_megabytes(4096), convert_megabytes(1024))

type Waiting = tuple[HolderKind, MemoryRank, int]


@pytest.mark.parametrize(
    ("pod_commands", "line"), [((), "shared"), (("w1",), "pod_room"), (("w1", "w2"), "pod_room")]
)
def test_the_line_keeps_pod_room_once_any_workspace_runs_pod_commands(
    pod_commands: tuple[str, ...], line: MemoryLine
) -> None:
    assert choose_memory_line(pod_commands) == line


def test_an_unknown_workspace_in_pod_commands_still_keeps_pod_room() -> None:
    settings = HabitatSettings.model_validate({"pod_commands": ["no-such-workspace"]})

    assert find_memory_gate(settings).line == "pod_room"


def test_the_settings_gate_carries_the_memory_sizes() -> None:
    settings = HabitatSettings(memory_mb=2048, agent_memory_mb=700, pod_commands=("w1",))

    rules = choose_line_rules(find_memory_gate(settings), convert_megabytes(9000))

    assert rules == PodRoom(convert_megabytes(9000), _mb(2048), _mb(700))


def test_the_shared_line_ignores_the_sizes() -> None:
    gate = MemoryGate("shared", MemorySizes(_mb(1), _mb(1), _mb(1)), None)

    assert choose_line_rules(gate, _mb(8192)) == SharedLine(_mb(8192))


def test_unlimited_sizes_keep_no_room() -> None:
    gate = MemoryGate("pod_room", MemorySizes(None, None, None), None)

    assert choose_line_rules(gate, _mb(8192)) == PodRoom(_mb(8192), NO_MEMORY, NO_MEMORY)


@pytest.mark.parametrize(
    ("line", "lending", "lent"),
    [
        ("shared", "lends", "lends"),
        ("shared", "lends_nothing", "lends"),
        ("pod_room", "lends", "lends"),
        ("pod_room", "lends_nothing", "lends_nothing"),
    ],
)
def test_a_holder_lends_nothing_only_on_the_pod_room_line(
    line: MemoryLine, lending: Lending, lent: Lending
) -> None:
    assert choose_lending(line, lending) == lent


@pytest.mark.parametrize(
    ("level", "lending"),
    [("none", "lends_nothing"), ("read", "lends_nothing"), ("write", "lends_nothing"),
     ("shell", "lends")],
)  # fmt: skip
def test_only_a_shell_turn_lends_to_its_checks(level: WorkspaceLevel, lending: Lending) -> None:
    assert choose_turn_lending(level) == lending


def test_a_command_is_ranked_ahead_whatever_its_agents_rank() -> None:
    assert choose_work_rank("command") == "ahead"


@pytest.mark.parametrize(
    ("held", "line", "passing"),
    [
        ((4096, 0, 0), [("agent", "ahead", 1024)], ()),
        ((1024, 2048, 0), [("agent", "ahead", 2048)], (0,)),
        ((2048, 4096, 0), [("agent", "ahead", 1024)], (0,)),
        ((1024, 4096, 0), [("pod", "ahead", 3072), ("agent", "ahead", 3072)], (1,)),
        ((6144, 0, 0), [("agent", "ahead", 1024), ("pod", "ahead", 4096)], (1,)),
        ((6144, 0, 0), [("agent", "ahead", 1024), ("pod", "ahead", 1024), ("pod", "ahead", 1024)],
         (1,)),
        ((4096, 2048, 0), [("agent", "ahead", 1024), ("pod", "ahead", 1024)], ()),
        ((0, 8192, 0), [("agent", "ahead", 1024)], (0,)),
        ((8192, 0, 0), [("pod", "ahead", 4096)], (0,)),
        ((0, 4096, 0), [("agent", "ahead", 9000), ("agent", "ahead", 1024)], (0,)),
        ((0, 0, 0), [("pod", "ahead", 4096), ("pod", "ahead", 4096), ("pod", "ahead", 4096)],
         (0, 1)),
        ((6144, 0, 0), [("agent", "behind", 1024), ("pod", "behind", 1024)], (1,)),
        ((6144, 0, 0), [("agent", "ahead", 1024), ("pod", "behind", 1024)], ()),
        ((0, 0, 0), [("agent", "behind", 1024), ("pod", "ahead", 1024)], (1, 0)),
    ],
)  # fmt: skip
def test_agents_go_before_pods_keeping_one_pods_room_and_one_of_each_always_runs(
    held: tuple[int, int, int], line: list[Waiting], passing: tuple[int, ...]
) -> None:
    assert find_line_passing(SMALL, _held(*held), _needs(line)) == passing


@pytest.mark.parametrize(
    ("held", "line", "passing"),
    [
        ((8192, 0, 0), [("round", "last", 4096)], (0,)),
        ((9216, 0, 0), [("round", "last", 4096)], ()),
        ((4096, 8192, 0), [("round", "last", 4096)], (0,)),
        ((0, 0, 8192), [("round", "last", 4096)], (0,)),
        ((0, 0, 8192), [("round", "last", 4096), ("round", "last", 1024)], (0,)),
        ((1024, 0, 0), [("agent", "ahead", 16384), ("round", "last", 1024)], ()),
        ((0, 12288, 0), [("pod", "ahead", 8192), ("round", "last", 1024)], ()),
        ((0, 0, 0), [("round", "last", 20000)], (0,)),
        ((0, 1, 0), [("round", "last", 20000)], ()),
        ((8192, 0, 0), [("agent", "last", 5000), ("round", "last", 1024)], ()),
        ((0, 14336, 0), [("pod", "last", 4096), ("round", "last", 1024)], ()),
    ],
)
def test_a_round_waits_behind_agents_and_pods_and_never_takes_the_pods_room(
    held: tuple[int, int, int], line: list[Waiting], passing: tuple[int, ...]
) -> None:
    assert find_line_passing(ROOMY, _held(*held), _needs(line)) == passing


@pytest.mark.parametrize(
    ("held", "line", "passing"),
    [
        ((1024, 0, 0), [("round", "last", 4096)], (0,)),
        ((1024, 0, 0), [("round", "last", 4096), ("round", "last", 1024)], (0,)),
        ((1024, 0, 4096), [("round", "last", 1024)], ()),
        ((4096, 0, 0), [("round", "last", 4096)], (0,)),
        ((6144, 0, 0), [("round", "last", 4096)], ()),
    ],
)
def test_on_a_runner_too_small_for_one_of_each_one_round_starts_when_it_fits(
    held: tuple[int, int, int], line: list[Waiting], passing: tuple[int, ...]
) -> None:
    assert find_line_passing(SMALL, _held(*held), _needs(line)) == passing


def test_a_pod_arriving_while_a_round_runs_on_a_small_runner_starts_at_once() -> None:
    waiting = WaitingNeed(MemoryNeed(_mb(4096), "ahead", "pod"), "takes")

    assert is_gate_passing_at_once(GateRules(SMALL, None), _held(1024, 0, 4096), [], waiting)


def test_a_pod_borrowing_its_agents_memory_starts_at_once_on_the_pod_room_line() -> None:
    rules, held = GateRules(SMALL, None), _held(8192, 4096, 0)
    line = [WaitingNeed(each, "takes") for each in _needs([("agent", "ahead", 1024)])]
    need = MemoryNeed(_mb(4096), "ahead", "pod")

    assert not is_gate_passing_at_once(rules, held, line, WaitingNeed(need, "takes"))
    assert is_gate_passing_at_once(rules, held, line, WaitingNeed(need, "borrows"))


@pytest.mark.parametrize(("local_pods", "passes"), [(None, True), (2, True), (1, False)])
def test_a_pod_with_pod_room_waits_on_the_pod_room_line_once_every_local_pod_place_is_taken(
    local_pods: int | None, passes: bool
) -> None:
    held = HeldMemory(agents=_mb(1024), pods=_mb(4096), pod_count=1)
    waiting = WaitingNeed(MemoryNeed(_mb(4096), "ahead", "pod"), "takes")

    assert is_gate_passing_at_once(GateRules(ROOMY, local_pods), held, [], waiting) is passes


needs_shared = st.lists(
    st.builds(
        MemoryNeed,
        st.integers(0, 12000).map(convert_megabytes),
        st.sampled_from(MEMORY_RANKS),
        st.sampled_from(("agent", "pod", "round")),
    ),
    max_size=8,
)


@given(needs_shared, st.integers(0, 12000), st.integers(0, 12000))
def test_the_shared_line_passes_exactly_what_find_passing_does(
    line: list[MemoryNeed], capacity: int, reserved: int
) -> None:
    held = HeldMemory(agents=_mb(reserved))

    assert find_line_passing(SharedLine(_mb(capacity)), held, line) == find_passing(
        _mb(capacity), _mb(reserved), line
    )


@dataclass(frozen=True)
class Arrival:
    kind: HolderKind
    rank: MemoryRank
    megabytes: int


@dataclass(frozen=True)
class Runner:
    """A runner of ``room``, running at most ``local_pods`` pods at once, its holders arriving
    in order, one a step, and at each of those steps the running one ``leaving`` picks leaving
    first, if any; after the last arrival, one running leaves each step."""

    room: PodRoom
    local_pods: int | None
    arrivals: tuple[Arrival, ...]
    leaving: tuple[int | None, ...]


def _arrival(room: PodRoom) -> st.SearchStrategy[Arrival]:
    agent = st.builds(
        Arrival,
        st.just("agent"),
        st.sampled_from(("ahead", "behind")),
        st.integers(1, room.agent.megabytes),
    )
    pod = st.builds(
        Arrival,
        st.just("pod"),
        st.sampled_from(("ahead", "behind")),
        st.sampled_from((room.pod.megabytes, 2 * room.pod.megabytes)),
    )
    background = st.builds(Arrival, st.just("round"), st.just("last"), st.just(room.pod.megabytes))
    return st.one_of(agent, pod, background)  # fmt: skip


@st.composite
def runners(draw: st.DrawFn, roomy: bool) -> Runner:
    agent = draw(st.integers(256, 2048))
    pod = draw(st.integers(1024, 4096))
    least = agent + 2 * pod
    capacity = draw(st.integers(least, least + 8192) if roomy else st.integers(512, least - 1))
    room = PodRoom(_mb(capacity), _mb(pod), _mb(agent))
    arrivals = draw(st.lists(_arrival(room), min_size=1, max_size=10))
    picks = st.one_of(st.none(), st.integers(0, 20))
    leaving = draw(st.lists(picks, min_size=len(arrivals), max_size=len(arrivals)))
    local_pods = draw(st.none() | st.integers(1, 3))
    return Runner(room, local_pods, tuple(arrivals), tuple(leaving))


@dataclass(frozen=True)
class Moment:
    line: tuple[int, ...]
    running: tuple[int, ...]
    started: frozenset[int]
    rooms: tuple[bool, ...]
    pods: tuple[int, ...]


def simulate(runner: Runner) -> Moment:
    """Run ``runner`` until every holder has had the chance to leave twice over, noting after each
    admission whether the memory not held by pods still has a pod's room, or one agent runs
    alone, and how many pods run."""
    steps = range(3 * len(runner.arrivals))
    return reduce(partial(_step, runner), steps, Moment((), (), frozenset(), (), ()))


def _step(runner: Runner, moment: Moment, step: int) -> Moment:
    arrivals = runner.arrivals
    joined = (*moment.line, step) if step < len(arrivals) else moment.line
    running = _leave(runner, moment.running, step)
    needs = [WaitingNeed(_need(arrivals[at]), "takes") for at in joined]
    rules = GateRules(runner.room, runner.local_pods)
    admitted = tuple(
        joined[at] for at in find_gate_passing(rules, _held_by(arrivals, running), needs)
    )
    now = (*running, *admitted)
    return Moment(
        tuple(at for at in joined if at not in admitted),
        now,
        moment.started | frozenset(admitted),
        (*moment.rooms, _keeps_room(runner.room, arrivals, now)),
        (*moment.pods, _count_pods(arrivals, now)),
    )


def _leave(runner: Runner, running: tuple[int, ...], step: int) -> tuple[int, ...]:
    pick = runner.leaving[step] if step < len(runner.leaving) else step
    if pick is None or not running:
        return running
    gone = pick % len(running)
    return (*running[:gone], *running[gone + 1 :])


@given(runners(roomy=True))
def test_every_holder_starts_in_the_end_on_a_roomy_runner(runner: Runner) -> None:
    assert simulate(runner).started == frozenset(range(len(runner.arrivals)))


@given(runners(roomy=False))
def test_every_holder_starts_in_the_end_on_a_small_runner(runner: Runner) -> None:
    assert simulate(runner).started == frozenset(range(len(runner.arrivals)))


@given(runners(roomy=True))
def test_agents_and_rounds_never_take_the_last_pods_room_unless_one_agent_runs_alone(
    runner: Runner,
) -> None:
    assert all(simulate(runner).rooms)


@given(st.booleans().flatmap(lambda roomy: runners(roomy=roomy)))
@example(
    Runner(
        PodRoom(convert_megabytes(2304), convert_megabytes(1024), convert_megabytes(256)),
        1,
        (Arrival("pod", "ahead", 1024), Arrival("pod", "ahead", 1024)),
        (None, None),
    )
)
def test_no_more_pods_than_local_pods_ever_run_at_once(runner: Runner) -> None:
    pods = simulate(runner).pods

    assert runner.local_pods is None or max(pods) <= runner.local_pods


@given(runners(roomy=False), st.sampled_from(MEMORY_RANKS))
def test_a_runner_smaller_than_one_of_each_still_runs_one_agent_and_one_pod(
    runner: Runner, rank: MemoryRank
) -> None:
    line = [MemoryNeed(runner.room.agent, rank, "agent"), MemoryNeed(runner.room.pod, rank, "pod")]

    assert find_line_passing(runner.room, HeldMemory(), line) == (0, 1)


@given(runners(roomy=False), st.integers(0, 8192), st.integers(0, 8192))
def test_a_pod_starts_at_once_while_a_round_runs_and_no_pod_does(
    runner: Runner, agents: int, rounds: int
) -> None:
    held = HeldMemory(agents=_mb(agents), rounds=_mb(rounds + 1))
    waiting = WaitingNeed(MemoryNeed(runner.room.pod, "ahead", "pod"), "takes")

    assert is_gate_passing_at_once(GateRules(runner.room, None), held, [], waiting)


def _keeps_room(room: PodRoom, arrivals: tuple[Arrival, ...], running: tuple[int, ...]) -> bool:
    held = _held_by(arrivals, running)
    agents = sum(1 for at in running if arrivals[at].kind == "agent")
    return room.capacity - held.agents - held.rounds >= room.pod or agents == 1


def _count_pods(arrivals: tuple[Arrival, ...], running: tuple[int, ...]) -> int:
    return sum(1 for at in running if arrivals[at].kind == "pod")


def _held_by(arrivals: tuple[Arrival, ...], running: tuple[int, ...]) -> HeldMemory:
    return reduce(
        lambda held, at: held.take(arrivals[at].kind, _mb(arrivals[at].megabytes)),
        running,
        HeldMemory(),
    )


def _need(arrival: Arrival) -> MemoryNeed:
    return MemoryNeed(_mb(arrival.megabytes), arrival.rank, arrival.kind)


def _needs(line: list[Waiting]) -> list[MemoryNeed]:
    return [MemoryNeed(_mb(megabytes), rank, kind) for kind, rank, megabytes in line]


def _held(agents: int, pods: int, rounds: int) -> HeldMemory:
    return HeldMemory(_mb(agents), _mb(pods), _mb(rounds))


def _mb(megabytes: int) -> Memory:
    return convert_megabytes(megabytes)


@pytest.mark.parametrize(
    ("start", "passing"), [("in_line", ()), ("at_once", (0,))], ids=["in line", "at once"]
)
def test_an_agent_starting_at_once_passes_past_the_capacity_while_one_in_line_waits(
    start: MemoryStart, passing: tuple[int, ...]
) -> None:
    rules = GateRules(SMALL, None)
    held = HeldMemory(agents=convert_megabytes(8192))
    need = MemoryNeed(convert_megabytes(1024), "ahead", "agent")

    assert find_gate_passing(rules, held, [WaitingNeed(need, "takes", start)]) == passing


def test_an_agent_starting_at_once_takes_its_memory_before_those_in_line() -> None:
    rules = GateRules(SMALL, None)
    held = HeldMemory(agents=convert_megabytes(1024))
    need = MemoryNeed(convert_megabytes(4096), "ahead", "agent")
    line = [WaitingNeed(need, "takes"), WaitingNeed(need, "takes", "at_once")]

    assert find_gate_passing(rules, held, line) == (1,)
