"""An in-memory stand-in for the store of pairs of tasks, the workspaces served whose planner
proposes them, a pair proposed between two of them, what records a paired coder's calls, and a
pair's two coders asking and answering a question through peer mail."""

import asyncio
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, replace
from itertools import count
from typing import Any

from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.pair_landings import PairLandings
from orbit.agent.application.ports import ReadFailed, Reply, StorageFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.pairs import Contract, PeerMessage, TaskPair, TaskRef, VersionedPair
from orbit.agent.domain.storage_halt import StorageErrorKind
from orbit.agent.domain.tools import CHECK_PEER, SEND_TO_PEER
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import (
    PLANNER,
    AcceptTask,
    Command,
    CommandAccepted,
    CommandRefused,
    Event,
    PairState,
    RunTasks,
    SendMessage,
    TurnEndReason,
    TurnFinished,
)
from orbit.tracing import NoTelemetry, Telemetry
from tests.agent_fakes import (
    Call,
    FakeStore,
    Script,
    ScriptedLauncher,
    board_of,
    habitat_detecting_of,
    session_for,
)
from tests.connection_helpers import joined, received, say, until
from tests.habitat_fakes import SLICE_ID, FakeCheckouts
from tests.habitat_hosts import MIRROR, ON, tree_tracking
from tests.local_runtime import LocalRuntime
from tests.waiting import eventually


class FakePairStore:
    """Pairs, their contracts' versions and peer messages kept in memory; while ``failure`` is
    set, every save of a contract raises it, while ``read_failure`` is, every search for a
    workspace's pairs, while ``pair_failure`` is, every search for a task's pair, while
    ``mail_failure`` is, every listing or count of a task's unread mail, and while
    ``counted_failure`` is, every mail kept with its count, keeping neither, and while
    ``revision_failure`` is, every contract version kept with its count, keeping neither."""

    def __init__(self) -> None:
        self.pairs: dict[str, TaskPair] = {}
        self.contracts: dict[tuple[str, int], Contract] = {}
        self.messages: list[tuple[PeerMessage, bool]] = []
        self.failure: StorageFailed | None = None
        self.read_failure: ReadFailed | None = None
        self.mail_failure: ReadFailed | None = None
        self.pair_failure: ReadFailed | None = None
        self.counted_failure: StorageFailed | None = None
        self.revision_failure: StorageFailed | None = None

    async def save_pair(self, pair: TaskPair) -> None:
        self.pairs[pair.id] = pair

    async def load_pair(self, pair_id: str) -> TaskPair | None:
        return self.pairs.get(pair_id)

    async def find_pairs_of_workspace(
        self, workspace_id: str, states: Collection[PairState]
    ) -> list[TaskPair]:
        if self.read_failure is not None:
            raise self.read_failure
        return [pair for pair in self._find_pairs_of(workspace_id) if pair.state in states]

    async def find_versioned_pairs_of_workspace(self, workspace_id: str) -> list[VersionedPair]:
        if self.read_failure is not None:
            raise self.read_failure
        return [
            VersionedPair(pair, max(self._find_versions(pair.contract_id), default=None))
            for pair in self._find_pairs_of(workspace_id)
        ]

    def _find_pairs_of(self, workspace_id: str) -> list[TaskPair]:
        """The pairs with a side in, or owned by, the workspace ``workspace_id``."""
        return [
            pair
            for pair in self.pairs.values()
            if workspace_id
            in (pair.owner_workspace_id, pair.provider.workspace_id, pair.consumer.workspace_id)
        ]

    async def find_pair_of_task(self, task: TaskRef) -> TaskPair | None:
        if self.pair_failure is not None:
            raise self.pair_failure
        return next(
            (pair for pair in self.pairs.values() if task in (pair.provider, pair.consumer)), None
        )

    async def save_contract(self, contract: Contract) -> None:
        if self.failure is not None:
            raise self.failure
        self.contracts[(contract.id, contract.version)] = contract

    async def save_counted_contract(self, contract: Contract, pair: TaskPair) -> None:
        if self.revision_failure is not None:
            raise self.revision_failure
        self.contracts[(contract.id, contract.version)] = contract
        self.pairs[pair.id] = pair

    async def load_contract(self, contract_id: str, version: int) -> Contract | None:
        return self.contracts.get((contract_id, version))

    def _find_versions(self, contract_id: str) -> list[int]:
        """The versions of the contract ``contract_id`` kept."""
        return [version for kept_id, version in self.contracts if kept_id == contract_id]

    async def load_latest_contract(self, contract_id: str) -> Contract | None:
        versions = [kept for (kept_id, _), kept in self.contracts.items() if kept_id == contract_id]
        return max(versions, key=lambda contract: contract.version, default=None)

    async def add_peer_message(self, message: PeerMessage) -> None:
        self.messages.append((message, False))

    async def add_counted_message(self, message: PeerMessage, pair: TaskPair) -> None:
        if self.counted_failure is not None:
            raise self.counted_failure
        self.messages.append((message, False))
        self.pairs[pair.id] = pair

    async def list_unread_messages(self, task: TaskRef) -> list[PeerMessage]:
        if self.mail_failure is not None:
            raise self.mail_failure
        return [message for message, read in self.messages if message.to_task == task and not read]

    async def count_unread_messages(self, task: TaskRef) -> int:
        return len(await self.list_unread_messages(task))

    async def mark_messages_read(self, message_ids: list[str]) -> None:
        self.messages = [
            (message, read or message.id in message_ids) for message, read in self.messages
        ]


class UnkeptPairs(FakePairStore):
    """Pairs a plane doesn't keep: :func:`pairing` serves its sides keeping none."""


class HeldPairStore(FakePairStore):
    """Pairs kept in memory, where finding a task's pair first does ``meanwhile``, if set, as
    though something changed while the search was awaited."""

    def __init__(self) -> None:
        super().__init__()
        self.meanwhile: Callable[[], None] | None = None

    async def find_pair_of_task(self, task: TaskRef) -> TaskPair | None:
        if self.meanwhile is not None:
            self.meanwhile()
        return await super().find_pair_of_task(task)


class PausedPairStore(FakePairStore):
    """Pairs kept in memory, where the first search for a task's pair once ``gate`` is set finds
    the pair as it is then, sets ``held``, and answers only once the gate opens, as though the
    search's answer were in flight while the pair changed."""

    def __init__(self) -> None:
        super().__init__()
        self.gate: asyncio.Event | None = None
        self.held = asyncio.Event()

    async def find_pair_of_task(self, task: TaskRef) -> TaskPair | None:
        found = await super().find_pair_of_task(task)
        gate, self.gate = self.gate, None
        if gate is not None:
            self.held.set()
            await gate.wait()
        return found


class GatedPairStore(FakePairStore):
    """Pairs kept in memory, where loading a pair reads it and then waits, counted in
    ``waiting``, until ``gate`` opens before returning it, as a read still in flight would, so
    two callers can be held at the same point."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.waiting = 0

    async def load_pair(self, pair_id: str) -> TaskPair | None:
        loaded = await super().load_pair(pair_id)
        self.waiting += 1
        await self.gate.wait()
        return loaded


def has_landed_sides(landings: PairLandings, pair_id: str) -> bool:
    """Whether ``landings`` remembers a side of the pair ``pair_id`` as landed."""
    return pair_id in landings._landed


def remembers_pair(landings: PairLandings, pair_id: str) -> bool:
    """Whether ``landings`` keeps anything of the pair ``pair_id``: its landed sides or its
    check and landing's notes and holds."""
    return pair_id in landings._landed or pair_id in landings._reading


def failing_storage() -> StorageFailed:
    """The error a store whose disk is full raises."""
    return StorageFailed(
        "disk full", "/state/orbit.db", "disk I/O error", StorageErrorKind.DISK_FULL
    )


def habitat_of(workspace_id: str, *, proven: bool = True) -> HabitatRecord:
    """The habitat of ``workspace_id``, from its root Dockerfile, proven on :data:`SLICE_ID`
    unless not ``proven``, when it was never built."""
    found = start_habitat(workspace_id, HabitatOrigin("repository", "Dockerfile", None), ())
    return replace(found, state="proven", slice_digest=SLICE_ID) if proven else found


NO_TELEMETRY = NoTelemetry()
"""Telemetry recording nothing, for a plane given none."""


@dataclass(frozen=True)
class Side:
    """A workspace served: its ``host`` and the ``launcher`` its agents run through."""

    host: WorkspaceHost
    launcher: ScriptedLauncher


def side(
    workspace_id: str,
    *,
    habitat: HabitatRecord | None = None,
    habitats: HabitatSettings = ON,
    store: FakeStore | None = None,
    **options: Any,
) -> Side:
    """The workspace ``workspace_id``, at ``/src/<id>``, its tree tracking a root Dockerfile
    unless the ``options`` give one, keeping ``habitat`` as its habitat, proven unless given,
    with ``habitats`` on unless given, in ``store``, a new one unless given, its sessions
    ``<id>-1``, ``<id>-2`` and so on unless the ``options`` give their ``new_id``, and the
    ``options`` :func:`session_for` takes."""
    store = store or FakeStore()
    numbers = count(1)
    store.habitat_kept = habitat or habitat_of(workspace_id)
    defaults: dict[str, Any] = {
        "tree": tree_tracking("Dockerfile", "src/main.py"),
        "new_id": lambda: f"{workspace_id}-{next(numbers)}",
        "habitat_checkouts": HabitatCheckouts(FakeCheckouts(), MIRROR),
        "habitat_runtime": LocalRuntime(),
    }
    host, _, launcher = session_for(
        store=store,
        workspace_id=workspace_id,
        workspace=f"/src/{workspace_id}",
        habitats=habitats,
        **{**defaults, **options},
    )
    return Side(host, launcher)


@dataclass(frozen=True)
class Serves:
    """How a plane :func:`pairing` builds waits, with ``sleep``, and traces, with
    ``telemetry``."""

    sleep: Sleep = sleep_for
    telemetry: Telemetry = NO_TELEMETRY


SERVES = Serves()
"""A plane waiting for real and tracing nothing."""


async def serving(
    pairs: FakePairStore | None,
    *sides: Side,
    sleep: Sleep = sleep_for,
    telemetry: Telemetry = NO_TELEMETRY,
) -> ControlPlane:
    """A control plane serving ``sides``, keeping pairs in ``pairs``, if given, waiting with
    ``sleep`` and tracing with ``telemetry``; returned once started and each side's habitat
    detected."""
    parts = PlaneParts(pairs=pairs, sleep=sleep, telemetry=telemetry)
    plane = ControlPlane([each.host for each in sides], parts=parts)
    await plane.start()
    hosts = [each.host for each in sides]
    await eventually(lambda: not any(habitat_detecting_of(host).running for host in hosts), poll=0)
    return plane


CONTRACT: dict[str, Any] = {
    "text": "GET /items returns a list.",
    "files": {"api/openapi.yaml": "openapi: 3.1.0\n"},
    "services": [
        {
            "workspace": "this",
            "command": ["uv", "run", "serve"],
            "port": 8000,
            "ready": "http://localhost:8000/health",
        }
    ],
    "steps": [{"workspace": "other", "command": ["npm", "test"], "env": {"API": "8000"}}],
}
PROPOSAL: dict[str, Any] = {
    "other_workspace": "client",
    "contract": CONTRACT,
    "this_task": {"title": "Serve the items", "prompt": "Add GET /items."},
    "other_task": {"title": "List the items", "prompt": "Call GET /items."},
}


def proposes(
    replies: list[Reply], then: Callable[[], None] = lambda: None, **changes: Any
) -> Script:
    """A planner's turn proposing :data:`PROPOSAL` with ``changes``, its reply going to
    ``replies``, doing ``then`` before it ends."""

    async def turn(call: Call) -> Any:
        replies.append(await call("propose_paired_task", **{**PROPOSAL, **changes}))
        then()
        return "completed"

    return turn


@dataclass
class Pairing:
    """``api``, whose planner proposed, and ``client``, served together by ``plane`` keeping
    pairs in ``store``, each with a connection attached, the planner's ``replies`` and what
    reached each connection as it proposed."""

    api: Side
    client: Side
    store: FakePairStore
    api_connection: SessionConnection
    client_connection: SessionConnection
    replies: list[Reply]
    api_events: list[Event]
    client_events: list[Event]
    plane: ControlPlane

    @property
    def pair(self) -> TaskPair:
        """The one pair kept."""
        [kept] = self.store.pairs.values()
        return kept

    async def close(self) -> None:
        """Close the plane, which stops its pairs' checks and landings, then both hosts."""
        await self.plane.close()


def is_finished(event: Event) -> bool:
    """Whether ``event`` ends a turn."""
    return isinstance(event, TurnFinished)


async def pairing(
    *,
    client: Side | None = None,
    api: Side | None = None,
    store: FakePairStore | None = None,
    serves: Serves = SERVES,
    **changes: Any,
) -> Pairing:
    """``api``'s planner proposing :data:`PROPOSAL`, with ``changes``, to ``client``, by
    default both with proven habitats, served by a plane keeping pairs in ``store``, a new one
    unless given, none if it's :class:`UnkeptPairs`, waiting and tracing as ``serves`` says,
    once the turn has ended; a planner of ``api`` given its turns already takes
    those instead."""
    store = store or FakePairStore()
    replies: list[Reply] = []
    api = api or side("api")
    other = client or side("client")
    api.launcher.planner_turns = api.launcher.planner_turns or [proposes(replies, **changes)]
    kept = None if isinstance(store, UnkeptPairs) else store
    plane = await serving(kept, api, other, sleep=serves.sleep, telemetry=serves.telemetry)
    api_connection = await joined(plane, host=api.host, read=True)
    client_connection = await joined(plane, host=other.host, read=True)
    await say(api_connection, "plan", SendMessage(agent=PLANNER, text="Pair it."))
    api_events = await until(api_connection, is_finished)
    client_events = await received(client_connection)
    return Pairing(
        api,
        other,
        store,
        api_connection,
        client_connection,
        replies,
        api_events,
        client_events,
        plane,
    )


async def outcome_of(connection: SessionConnection, command: Command) -> Event:
    """The outcome of ``command`` sent on ``connection``."""
    await say(connection, "it", command)

    def answers(event: Event) -> bool:
        return isinstance(event, CommandAccepted | CommandRefused) and event.command_id == "it"

    return (await until(connection, answers))[-1]


WAIT = 5.0
"""How long a script waits for the other side, in seconds, before failing."""


@dataclass
class Played:
    """What a scripted coder's calls were answered with, in order, by tool."""

    replies: list[tuple[str, Reply]]

    def of(self, tool: str) -> list[Reply]:
        """The replies to the calls to ``tool``, in order."""
        return [reply for called, reply in self.replies if called == tool]


def recording(played: Played, call: Call) -> Callable[..., Awaitable[Reply]]:
    """``call``, recording each reply in ``played``."""

    async def record(tool: str, **arguments: Any) -> Reply:
        reply = await call(tool, **arguments)
        played.replies.append((tool, reply))
        return reply

    return record


async def wait_for(flag: asyncio.Event) -> None:
    """Wait for ``flag``, failing after :data:`WAIT`."""
    await asyncio.wait_for(flag.wait(), WAIT)


async def accept(paired: Pairing) -> None:
    """Accept the pair ``paired`` proposed, from the other side's board, and run both sides'
    tasks, so both coders start."""
    [theirs] = board_of(paired.client.host).tasks
    await outcome_of(paired.client_connection, AcceptTask(task_id=theirs.id))
    await eventually(lambda: paired.pair.state == "working")
    await outcome_of(paired.api_connection, RunTasks())
    await outcome_of(paired.client_connection, RunTasks())


QUESTION = "Does /v1/items page?"
ANSWER = "Yes, by cursor."


@dataclass
class Talk:
    """What tells the scripts of a pair's two coders when the other has done its part."""

    asked: asyncio.Event
    answered: asyncio.Event


def make_talk() -> Talk:
    """A talk neither side has done its part of yet."""
    return Talk(asyncio.Event(), asyncio.Event())


def asks(played: Played, talk: Talk, text: str = QUESTION) -> Script:
    """The provider's coder: it sends ``text``, waits for the answer, reads it and finishes."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        await calling(SEND_TO_PEER, text=text)
        talk.asked.set()
        await wait_for(talk.answered)
        await calling(CHECK_PEER)
        await calling("complete_task", summary="Served the items.")
        return "completed"

    return script


def answers(played: Played, talk: Talk) -> Script:
    """The consumer's coder: once asked, it's told mail waits, reads it, and answers."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        await wait_for(talk.asked)
        await calling("report_progress", note="Reading the API.")
        await calling(CHECK_PEER)
        await calling("report_progress", note="Answering.")
        await calling(SEND_TO_PEER, text=ANSWER)
        talk.answered.set()
        await calling("complete_task", summary="Listed the items.")
        return "completed"

    return script
