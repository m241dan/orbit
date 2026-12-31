import pytest

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.habitat_settings import (
    DEFAULT_MEMORY_SIZES,
    HabitatSettings,
    find_memory_gate,
    load_habitats,
)
from orbit.agent.domain.memory import (
    NO_MEMORY,
    Borrowing,
    GateRules,
    HeldMemory,
    HolderKind,
    Memory,
    MemoryGate,
    MemoryNeed,
    MemoryRank,
    PodRoom,
    TodaysLine,
    WaitingNeed,
    choose_borrowing,
    choose_gate_rules,
    convert_megabytes,
    find_gate_passing,
    find_placed,
    find_places_waited_for,
    is_gate_passing_at_once,
    is_pod_counted,
)

type Waiting = tuple[HolderKind, MemoryRank, int, Borrowing]

ROOMY = TodaysLine(convert_megabytes(65536))

ROOM = PodRoom(convert_megabytes(65536), convert_megabytes(4096), convert_megabytes(1024))

TIGHT = TodaysLine(convert_megabytes(4096))

SNUG = TodaysLine(convert_megabytes(8192))

SNUG_ROOM = PodRoom(convert_megabytes(12288), convert_megabytes(4096), convert_megabytes(1024))


def test_local_pods_are_unset_by_default() -> None:
    assert load_habitats({}).local_pods is None


def test_local_pods_are_read_into_the_memory_gate() -> None:
    settings = load_habitats({"habitats": {"local_pods": 2}})

    assert find_memory_gate(settings).local_pods == 2


@pytest.mark.parametrize("local_pods", [0, -1])
def test_local_pods_below_one_are_refused_naming_the_key(local_pods: int) -> None:
    with pytest.raises(ConfigError, match=r"habitats\.local_pods"):
        load_habitats({"habitats": {"local_pods": local_pods}})


@pytest.mark.parametrize(
    ("local_pods", "kind", "counted"),
    [(None, "pod", False), (1, "pod", True), (1, "agent", False), (1, "round", False)],
)
def test_only_pods_are_counted_and_only_while_local_pods_is_set(
    local_pods: int | None, kind: HolderKind, counted: bool
) -> None:
    gate = MemoryGate("as_today", DEFAULT_MEMORY_SIZES, local_pods)

    assert is_pod_counted(gate, kind) is counted


def test_the_gate_rules_carry_local_pods_beside_the_line() -> None:
    gate = find_memory_gate(HabitatSettings(local_pods=3, pod_commands=("w1",)))

    rules = choose_gate_rules(gate, _mb(9000))

    assert rules.local_pods == 3
    assert isinstance(rules.line, PodRoom)


@pytest.mark.parametrize(
    ("limit", "held", "borrowing"),
    [(4096, 0, "takes"), (4096, 1024, "borrows"), (0, 0, "borrows")],
)
def test_a_holder_borrows_when_its_asker_holds_memory_or_it_needs_none(
    limit: int, held: int, borrowing: Borrowing
) -> None:
    assert choose_borrowing(_mb(limit), _mb(held)) == borrowing


@pytest.mark.parametrize(
    ("local_pods", "running", "line", "placed"),
    [
        (None, 5, [("pod", "ahead", 1), ("pod", "ahead", 1)], (0, 1)),
        (1, 0, [("pod", "ahead", 1), ("pod", "ahead", 1)], (0,)),
        (1, 1, [("pod", "ahead", 1), ("agent", "ahead", 1), ("round", "last", 1)], (1, 2)),
        (2, 0, [("pod", "behind", 1), ("pod", "ahead", 1), ("pod", "ahead", 1)], (1, 2)),
        (3, 1, [("pod", "behind", 1), ("pod", "ahead", 1), ("pod", "ahead", 1)], (1, 2)),
        (1, 3, [("agent", "ahead", 1), ("pod", "ahead", 1)], (0,)),
    ],
)
def test_pods_get_the_free_places_first_come_first_served_by_rank(
    local_pods: int | None,
    running: int,
    line: list[tuple[HolderKind, MemoryRank, int]],
    placed: tuple[int, ...],
) -> None:
    needs = [MemoryNeed(_mb(megabytes), rank, kind) for kind, rank, megabytes in line]

    assert find_placed(local_pods, running, needs) == placed


@pytest.mark.parametrize(
    ("local_pods", "running", "line", "places"),
    [
        (1, 1, [("pod", "ahead", 4096)], (1,)),
        (
            2,
            0,
            [("pod", "ahead", 4096), ("pod", "ahead", 4096), ("pod", "ahead", 0)],
            (None, None, 2),
        ),
        (1, 0, [("pod", "ahead", 65536), ("agent", "ahead", 65536)], (None, None)),
        (None, 5, [("pod", "ahead", 65536), ("pod", "ahead", 4096)], (None, None)),
    ],
)
def test_a_waiter_left_without_a_place_waits_for_the_places_and_a_placed_one_for_memory(
    local_pods: int | None,
    running: int,
    line: list[tuple[HolderKind, MemoryRank, int]],
    places: tuple[int | None, ...],
) -> None:
    needs = [MemoryNeed(_mb(megabytes), rank, kind) for kind, rank, megabytes in line]

    assert find_places_waited_for(local_pods, running, needs) == places


POD: Waiting = ("pod", "ahead", 4096, "takes")

BORROWER: Waiting = ("pod", "ahead", 0, "borrows")

AGENT: Waiting = ("agent", "ahead", 1024, "takes")

ROUND: Waiting = ("round", "last", 4096, "takes")

BEHIND_BORROWER: Waiting = ("pod", "behind", 4096, "borrows")

TIGHT_FULL = HeldMemory(agents=convert_megabytes(4096))

ONE_POD_RUNNING = HeldMemory(pods=convert_megabytes(4096), pod_count=1)

BEHIND_AGENT: Waiting = ("agent", "behind", 1024, "takes")

SNUG_ROOM_AGENTS = HeldMemory(agents=convert_megabytes(4096))

ROOM_FULL = HeldMemory(
    agents=convert_megabytes(65536 - 4096), pods=convert_megabytes(4096), pod_count=1
)


@pytest.mark.parametrize(
    ("rules", "running", "line", "passing"),
    [
        (GateRules(ROOMY, None), 0, [POD, POD], (0, 1)),
        (GateRules(ROOMY, 1), 0, [POD, POD], (0,)),
        (GateRules(ROOMY, 1), 1, [POD], ()),
        (GateRules(ROOM, 1), 0, [POD, POD], (0,)),
        (GateRules(ROOMY, 1), 1, [BORROWER], ()),
        (GateRules(ROOMY, 1), 0, [BORROWER, POD], (0,)),
        (GateRules(ROOMY, 1), 0, [POD, BORROWER], (0,)),
        (GateRules(ROOMY, 1), 1, [POD, AGENT, ROUND], (1, 2)),
        (GateRules(ROOM, 1), 1, [POD, ("agent", "behind", 1024, "takes"), ROUND], (1, 2)),
        (GateRules(TIGHT, 2), 1, [BORROWER, POD], (0,)),
    ],
)
def test_a_pod_passes_only_while_fewer_than_local_pods_pods_run(
    rules: GateRules, running: int, line: list[Waiting], passing: tuple[int, ...]
) -> None:
    reserved = HeldMemory(pods=_mb(4096) if running else NO_MEMORY, pod_count=running)

    assert find_gate_passing(rules, reserved, _waiting(line)) == passing


def test_a_borrowing_pod_waits_for_a_place_like_any_other() -> None:
    borrowing = WaitingNeed(MemoryNeed(_mb(4096), "ahead", "pod"), "borrows")
    running = HeldMemory(pods=_mb(4096), pod_count=1)

    assert not is_gate_passing_at_once(GateRules(ROOMY, 1), running, [], borrowing)
    assert is_gate_passing_at_once(GateRules(ROOMY, 2), running, [], borrowing)
    assert is_gate_passing_at_once(GateRules(ROOMY, None), running, [], borrowing)


def test_a_borrowing_pod_passes_at_once_past_the_capacity_while_a_place_is_free() -> None:
    borrowing = WaitingNeed(MemoryNeed(_mb(4096), "ahead", "pod"), "borrows")
    full = HeldMemory(agents=_mb(8192))

    assert is_gate_passing_at_once(GateRules(TIGHT, 1), full, [], borrowing)


def test_a_borrowing_pod_arriving_waits_behind_an_earlier_pod_that_fits_for_the_last_place() -> (
    None
):
    earlier = _waiting([("pod", "ahead", 4096, "takes")])
    borrowing = WaitingNeed(MemoryNeed(_mb(4096), "ahead", "pod"), "borrows")
    roomy = HeldMemory(agents=_mb(4096))

    assert not is_gate_passing_at_once(GateRules(ROOMY, 1), roomy, earlier, borrowing)


@pytest.mark.parametrize(
    ("rules", "held", "line", "passing"),
    [
        (GateRules(TIGHT, 1), TIGHT_FULL, [POD, BORROWER], (1,)),
        (GateRules(TIGHT, 1), TIGHT_FULL, [POD, BEHIND_BORROWER], (1,)),
        (GateRules(TIGHT, 1), HeldMemory(), [POD, BORROWER], (0,)),
        (GateRules(TIGHT, 2), TIGHT_FULL, [POD, BORROWER, BORROWER], (1, 2)),
        (GateRules(TIGHT, 1), TIGHT_FULL, [POD, AGENT, BORROWER], (2,)),
        (GateRules(ROOM, 2), ROOM_FULL, [POD, BORROWER], (1,)),
        (GateRules(ROOM, 2), ONE_POD_RUNNING, [POD, BORROWER], (0,)),
        (GateRules(SNUG, 1), HeldMemory(), [POD, POD, AGENT], (0, 2)),
        (GateRules(SNUG, 1), HeldMemory(), [POD, POD, ROUND], (0, 2)),
        (GateRules(SNUG_ROOM, 1), SNUG_ROOM_AGENTS, [POD, POD, BEHIND_AGENT], (0, 2)),
    ],
)
def test_a_free_place_goes_only_to_a_pod_that_can_pass_on_memory(
    rules: GateRules, held: HeldMemory, line: list[Waiting], passing: tuple[int, ...]
) -> None:
    assert find_gate_passing(rules, held, _waiting(line)) == passing


@pytest.mark.parametrize(("kind", "rank"), [("agent", "ahead"), ("round", "last")])
def test_an_agent_or_a_round_passes_at_once_while_the_pods_places_are_taken(
    kind: HolderKind, rank: MemoryRank
) -> None:
    running = HeldMemory(pods=_mb(4096), pod_count=1)
    need = WaitingNeed(MemoryNeed(_mb(1024), rank, kind), "takes")

    assert is_gate_passing_at_once(GateRules(ROOMY, 1), running, _waiting([POD]), need)


def test_holding_a_pod_counts_it_and_giving_it_back_lets_its_place_go() -> None:
    held = HeldMemory().take("pod", _mb(0)).take("agent", _mb(1024)).take("round", _mb(4096))

    assert held.pod_count == 1
    assert held.give_back("pod", _mb(0)) == HeldMemory(agents=_mb(1024), rounds=_mb(4096))


def _waiting(line: list[Waiting]) -> list[WaitingNeed]:
    return [
        WaitingNeed(MemoryNeed(_mb(megabytes), rank, kind), borrowing)
        for kind, rank, megabytes, borrowing in line
    ]


def _mb(megabytes: int) -> Memory:
    return convert_megabytes(megabytes)
