from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from functools import reduce
from typing import Literal, assert_never, get_args

from orbit.agent.domain.verification import SetVisibility
from orbit.protocol import ARBITER, SCENARIO_WRITER, WaitingWork
from orbit.protocol.models import WorkspaceLevel

_BYTES_PER_MEGABYTE = 1024 * 1024

_BYTES_PER_KIBIBYTE = 1024


@dataclass(frozen=True, order=True)
class Memory:
    bytes: int

    @property
    def megabytes(self) -> int:
        return self.bytes // _BYTES_PER_MEGABYTE

    def __add__(self, other: Memory) -> Memory:
        return Memory(bytes=self.bytes + other.bytes)

    def __sub__(self, other: Memory) -> Memory:
        return Memory(bytes=self.bytes - other.bytes)

    def __neg__(self) -> Memory:
        return Memory(bytes=-self.bytes)


NO_MEMORY = Memory(bytes=0)


def convert_kibibytes(kibibytes: int) -> Memory:
    return Memory(bytes=kibibytes * _BYTES_PER_KIBIBYTE)


def convert_megabytes(megabytes: int) -> Memory:
    return Memory(bytes=megabytes * _BYTES_PER_MEGABYTE)


@dataclass(frozen=True)
class MemorySizes:
    pod: Memory | None
    agent: Memory | None
    reader: Memory | None


def choose_turn_memory(level: WorkspaceLevel, sizes: MemorySizes) -> Memory | None:
    match level:
        case "none" | "read":
            return sizes.reader
        case "write":
            return sizes.agent
        case "shell":
            return sizes.pod
        case _:
            assert_never(level)


def name_memory_setting(level: WorkspaceLevel) -> str:
    match level:
        case "none" | "read":
            return "reader_memory_mb"
        case "write":
            return "agent_memory_mb"
        case "shell":
            return "memory_mb"
        case _:
            assert_never(level)


def word_memory_kill(level: WorkspaceLevel, sizes: MemorySizes) -> str:
    limit = choose_turn_memory(level, sizes)
    if limit is None:
        return "The machine ran out of memory, and the agent was stopped."
    return (
        f"The agent ran out of its {limit.megabytes} MB of memory and was stopped."
        f" Raise {name_memory_setting(level)} under [habitats] in Orbit's config.toml"
        " to give it more."
    )


def word_resume_failure(level: WorkspaceLevel, sizes: MemorySizes, reason: str) -> str:
    return (
        f"{word_memory_kill(level, sizes)} Orbit couldn't resume it after it ran out of memory:"
        f" {reason}"
    )


def word_memory_restart(agent_id: str) -> str:
    return f"{agent_id} ran out of memory and was restarted, its conversation and files kept."


AfterMemoryKill = Literal["resume", "fail"]

MEMORY_RESTARTS = 1


@dataclass(frozen=True)
class MemoryWait:
    task_id: str | None
    free: Memory
    needed: Memory
    work: WaitingWork | None = None
    pod_places: int | None = None


MemoryRank = Literal["ahead", "behind", "last"]

MEMORY_RANKS: tuple[MemoryRank, ...] = get_args(MemoryRank)

SeatedWork = Literal[
    "verify",
    "proof",
    "proof_variant",
    "tree_setup",
    "habitat_proof",
    "pair_integration",
    "command",
]

HolderKind = Literal["agent", "pod", "round"]

Lending = Literal["lends", "lends_nothing"]

MemoryLine = Literal["as_today", "pod_room"]

Borrowing = Literal["borrows", "takes"]

MemoryStart = Literal["in_line", "at_once"]

BEHIND_ROLES = frozenset({SCENARIO_WRITER, ARBITER})


@dataclass(frozen=True)
class MemoryNeed:
    limit: Memory
    rank: MemoryRank
    kind: HolderKind


@dataclass(frozen=True)
class MemoryHolding:
    rank: MemoryRank
    kind: HolderKind
    lending: Lending
    work: WaitingWork | None = None
    start: MemoryStart = "in_line"


@dataclass(frozen=True)
class WaitingNeed:
    need: MemoryNeed
    borrowing: Borrowing
    start: MemoryStart = "in_line"


@dataclass(frozen=True)
class HeldMemory:
    agents: Memory = NO_MEMORY
    pods: Memory = NO_MEMORY
    rounds: Memory = NO_MEMORY
    pod_count: int = 0

    @property
    def total(self) -> Memory:
        return self.agents + self.pods + self.rounds

    def add(self, kind: HolderKind, memory: Memory) -> HeldMemory:
        match kind:
            case "agent":
                return replace(self, agents=self.agents + memory)
            case "pod":
                return replace(self, pods=self.pods + memory)
            case "round":
                return replace(self, rounds=self.rounds + memory)
            case _:
                assert_never(kind)

    def take(self, kind: HolderKind, memory: Memory) -> HeldMemory:
        held = self.add(kind, memory)
        return replace(held, pod_count=held.pod_count + _count_pods(kind))

    def give_back(self, kind: HolderKind, memory: Memory) -> HeldMemory:
        held = self.add(kind, -memory)
        return replace(held, pod_count=held.pod_count - _count_pods(kind))


def _count_pods(kind: HolderKind) -> int:
    return 1 if kind == "pod" else 0


@dataclass(frozen=True)
class MemoryGate:
    line: MemoryLine
    sizes: MemorySizes
    local_pods: int | None


@dataclass(frozen=True)
class TodaysLine:
    capacity: Memory


@dataclass(frozen=True)
class PodRoom:
    capacity: Memory
    pod: Memory
    agent: Memory


type LineRules = TodaysLine | PodRoom


@dataclass(frozen=True)
class GateRules:
    line: LineRules
    local_pods: int | None


def choose_memory_line(pod_commands: Collection[str]) -> MemoryLine:
    return "pod_room" if pod_commands else "as_today"


def choose_line_rules(gate: MemoryGate, capacity: Memory) -> LineRules:
    match gate.line:
        case "as_today":
            return TodaysLine(capacity)
        case "pod_room":
            pod, agent = gate.sizes.pod or NO_MEMORY, gate.sizes.agent or NO_MEMORY
            return PodRoom(capacity, pod, agent)
        case _:
            assert_never(gate.line)


def choose_gate_rules(gate: MemoryGate, capacity: Memory) -> GateRules:
    return GateRules(choose_line_rules(gate, capacity), gate.local_pods)


def is_pod_counted(gate: MemoryGate, kind: HolderKind) -> bool:
    return kind == "pod" and gate.local_pods is not None


def choose_borrowing(limit: Memory, held: Memory) -> Borrowing:
    return "borrows" if held > NO_MEMORY or limit == NO_MEMORY else "takes"


def choose_lending(line: MemoryLine, lending: Lending) -> Lending:
    return lending if line == "pod_room" else "lends"


def choose_turn_lending(level: WorkspaceLevel) -> Lending:
    return "lends" if level == "shell" else "lends_nothing"


def choose_turn_rank(role: str) -> MemoryRank:
    return "behind" if role in BEHIND_ROLES else "ahead"


def choose_set_rank(visibility: SetVisibility) -> MemoryRank:
    return "behind" if visibility == "hidden" else "ahead"


def choose_work_rank(work: SeatedWork) -> MemoryRank:
    match work:
        case (
            "verify"
            | "proof"
            | "proof_variant"
            | "tree_setup"
            | "habitat_proof"
            | "pair_integration"
            | "command"
        ):
            return "ahead"
        case _:
            assert_never(work)


def can_take_memory(capacity: Memory, reserved: Memory, needed: Memory) -> bool:
    return capacity - reserved >= needed or (reserved == NO_MEMORY and needed > capacity)


def count_passing(capacity: Memory, reserved: Memory, line: Sequence[Memory]) -> int:
    if not line or not can_take_memory(capacity, reserved, line[0]):
        return 0
    return 1 + count_passing(capacity, reserved + line[0], line[1:])


def count_borrowed(needed: Memory, lent: Memory) -> Memory:
    return min(needed, max(lent, NO_MEMORY))


def count_pod_memory(limits: Iterable[Memory | None]) -> Memory | None:
    held = [limit for limit in limits if limit is not None]
    return sum(held, NO_MEMORY) if held else None


def find_passing(capacity: Memory, reserved: Memory, line: Sequence[MemoryNeed]) -> tuple[int, ...]:
    return _find_passing_from(capacity, reserved, line, MEMORY_RANKS)


def _find_passing_from(
    capacity: Memory, reserved: Memory, line: Sequence[MemoryNeed], ranks: Sequence[MemoryRank]
) -> tuple[int, ...]:
    if not ranks:
        return ()
    ranked = _find_ranked(line, ranks[0])
    passing = ranked[: count_passing(capacity, reserved, [line[at].limit for at in ranked])]
    if len(passing) < len(ranked):
        return passing
    taken = sum((line[at].limit for at in ranked), reserved)
    return (*ranked, *_find_passing_from(capacity, taken, line, ranks[1:]))


def _find_ranked(line: Sequence[MemoryNeed], rank: MemoryRank) -> tuple[int, ...]:
    return tuple(at for at, need in enumerate(line) if need.rank == rank)


def is_passing_at_once(
    capacity: Memory, reserved: Memory, line: Sequence[MemoryNeed], need: MemoryNeed, held: Memory
) -> bool:
    return is_line_passing_at_once(
        TodaysLine(capacity), HeldMemory(pods=reserved), line, need, held
    )


def is_line_passing_at_once(
    rules: LineRules,
    reserved: HeldMemory,
    line: Sequence[MemoryNeed],
    need: MemoryNeed,
    held: Memory,
) -> bool:
    waiting = WaitingNeed(need, choose_borrowing(need.limit, held))
    taking = [WaitingNeed(each, "takes") for each in line]
    return is_gate_passing_at_once(GateRules(rules, None), reserved, taking, waiting)


def find_line_passing(
    rules: LineRules, reserved: HeldMemory, line: Sequence[MemoryNeed]
) -> tuple[int, ...]:
    match rules:
        case TodaysLine(capacity):
            return find_passing(capacity, reserved.total, line)
        case PodRoom():
            return find_room_passing(rules, reserved, line)
        case _:
            assert_never(rules)


def find_room_passing(
    room: PodRoom, reserved: HeldMemory, line: Sequence[MemoryNeed]
) -> tuple[int, ...]:
    return _find_room_passing_from(room, reserved, line, MEMORY_RANKS)


type _Waiting = Sequence[tuple[int, MemoryNeed]]

type _CanStart = Callable[[PodRoom, HeldMemory, Memory], bool]


@dataclass(frozen=True)
class _Passed:
    at: tuple[int, ...]
    reserved: HeldMemory


def _find_room_passing_from(
    room: PodRoom, reserved: HeldMemory, line: Sequence[MemoryNeed], ranks: Sequence[MemoryRank]
) -> tuple[int, ...]:
    if not ranks:
        return ()
    ranked = [(at, line[at]) for at in _find_ranked(line, ranks[0])]
    passed = _pass_rank(room, reserved, ranked)
    if len(passed.at) < len(ranked):
        return passed.at
    return (*passed.at, *_find_room_passing_from(room, passed.reserved, line, ranks[1:]))


def _pass_rank(room: PodRoom, reserved: HeldMemory, ranked: _Waiting) -> _Passed:
    agents, pods, rounds = (_find_kind(ranked, kind) for kind in ("agent", "pod", "round"))
    passed_agents = _pass_in_order(room, reserved, agents, _can_agent_start)
    agents_wait = len(passed_agents.at) < len(agents)
    passed_pods = (
        _pass_in_order(room, passed_agents.reserved, pods[:1], _can_lone_pod_start)
        if agents_wait
        else _pass_in_order(room, passed_agents.reserved, pods, _can_pod_start)
    )
    if agents_wait or len(passed_pods.at) < len(pods):
        return _Passed((*passed_agents.at, *passed_pods.at), passed_pods.reserved)
    passed_rounds = _pass_in_order(room, passed_pods.reserved, rounds, _can_round_start)
    return _Passed((*passed_agents.at, *passed_pods.at, *passed_rounds.at), passed_rounds.reserved)


def _find_kind(ranked: _Waiting, kind: HolderKind) -> _Waiting:
    return [(at, need) for at, need in ranked if need.kind == kind]


def _pass_in_order(
    room: PodRoom, reserved: HeldMemory, waiting: _Waiting, can_start: _CanStart
) -> _Passed:
    if not waiting or not can_start(room, reserved, waiting[0][1].limit):
        return _Passed((), reserved)
    at, need = waiting[0]
    rest = _pass_in_order(room, reserved.add(need.kind, need.limit), waiting[1:], can_start)
    return _Passed((at, *rest.at), rest.reserved)


def _can_agent_start(room: PodRoom, reserved: HeldMemory, needed: Memory) -> bool:
    return reserved.agents == NO_MEMORY or (
        _can_fit(room, reserved, needed) and _can_keep_pod_room(room, reserved, needed)
    )


def _can_pod_start(room: PodRoom, reserved: HeldMemory, needed: Memory) -> bool:
    return _can_lone_pod_start(room, reserved, needed) or _can_fit(room, reserved, needed)


def _can_lone_pod_start(room: PodRoom, reserved: HeldMemory, needed: Memory) -> bool:
    return reserved.pods == NO_MEMORY


def _can_round_start(room: PodRoom, reserved: HeldMemory, needed: Memory) -> bool:
    return can_take_memory(room.capacity, reserved.total, needed) and (
        _can_keep_pod_room(room, reserved, needed)
        or _is_lone_round_on_small_runner(room, reserved, needed)
    )


def _can_fit(room: PodRoom, reserved: HeldMemory, needed: Memory) -> bool:
    return room.capacity - reserved.total >= needed


def _can_keep_pod_room(room: PodRoom, reserved: HeldMemory, needed: Memory) -> bool:
    return room.capacity - reserved.agents - reserved.rounds - needed >= room.pod


def _is_lone_round_on_small_runner(room: PodRoom, reserved: HeldMemory, needed: Memory) -> bool:
    return reserved.rounds == NO_MEMORY and room.capacity < room.agent + room.pod + needed


def find_gate_passing(
    rules: GateRules, reserved: HeldMemory, line: Sequence[WaitingNeed]
) -> tuple[int, ...]:
    can_pass = _find_passing_among(rules.line, reserved, line, tuple(range(len(line))))
    if rules.local_pods is None:
        return can_pass
    placed = _place_passing(rules.local_pods, reserved.pod_count, line, can_pass)
    return _find_passing_among(rules.line, reserved, line, placed)


def _place_passing(
    local_pods: int, pod_count: int, line: Sequence[WaitingNeed], can_pass: Sequence[int]
) -> tuple[int, ...]:
    passing = sorted(can_pass)
    placed = frozenset(
        passing[at] for at in find_placed(local_pods, pod_count, [line[at].need for at in passing])
    )
    return tuple(at for at, each in enumerate(line) if each.need.kind != "pod" or at in placed)


def _find_passing_among(
    rules: LineRules, reserved: HeldMemory, line: Sequence[WaitingNeed], placed: Sequence[int]
) -> tuple[int, ...]:
    borrowers, takers = _split_starting(line, placed)
    lent = reduce(
        lambda held, at: held.take(line[at].need.kind, line[at].need.limit), borrowers, reserved
    )
    passing = find_line_passing(rules, lent, [line[at].need for at in takers])
    return (*borrowers, *(takers[at] for at in passing))


def _split_starting(
    line: Sequence[WaitingNeed], placed: Sequence[int]
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    starting = tuple(at for at in placed if is_starting_at_once(line[at]))
    return starting, tuple(at for at in placed if at not in starting)


def is_starting_at_once(waiting: WaitingNeed) -> bool:
    """Whether ``waiting`` starts whatever the line holds: it borrows its asker's memory, or its
    holder says it starts at once, past the capacity."""
    return waiting.borrowing == "borrows" or waiting.start == "at_once"


def is_gate_passing_at_once(
    rules: GateRules, reserved: HeldMemory, line: Sequence[WaitingNeed], waiting: WaitingNeed
) -> bool:
    return len(line) in find_gate_passing(rules, reserved, [*line, waiting])


def find_placed(
    local_pods: int | None, pod_count: int, line: Sequence[MemoryNeed]
) -> tuple[int, ...]:
    if local_pods is None:
        return tuple(range(len(line)))
    unplaced = frozenset(_find_pods_by_rank(line)[max(local_pods - pod_count, 0) :])
    return tuple(at for at in range(len(line)) if at not in unplaced)


def _find_pods_by_rank(line: Sequence[MemoryNeed]) -> tuple[int, ...]:
    ranked = (at for rank in MEMORY_RANKS for at in _find_ranked(line, rank))
    return tuple(at for at in ranked if line[at].kind == "pod")


def find_places_waited_for(
    local_pods: int | None, pod_count: int, line: Sequence[MemoryNeed]
) -> tuple[int | None, ...]:
    placed = frozenset(find_placed(local_pods, pod_count, line))
    return tuple(None if at in placed else local_pods for at in range(len(line)))
