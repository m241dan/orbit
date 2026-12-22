"""A working pair's contract changed across two workspaces one control plane serves: a paired
coder asks the owning planner for a change, which reaches it in a turn of its own and its owner
as a notice; the planner's ``revise_contract`` makes the next version, each side told its diff
once and briefed on it; and the revision reaching ``contract_revisions`` escalates the pair,
giving both sides' tasks up and stopping their agents."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from orbit.agent.application.ports import ContractFilesFailed, ReadFailed, Reply
from orbit.agent.application.run_mounts import RunMounts
from orbit.agent.application.task_pairs import PairSide
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.contract_changes import (
    CHANGE_REQUESTED,
    ESCALATED_REASON,
    NO_CHANGE,
    PAIR_ESCALATED,
    PAIR_NOT_LIVE,
    UNKNOWN_PAIR,
    EscalationEnds,
    word_escalated,
    word_escalation_notice,
    word_revised,
    word_revision_refusal,
)
from orbit.agent.domain.pair_proposals import PAIRS_UNAVAILABLE
from orbit.agent.domain.pairs import Contract, TaskRef, diff_contracts
from orbit.agent.domain.peer_mail import word_mail_waiting
from orbit.agent.domain.tools import REQUEST_CONTRACT_CHANGE, REVISE_CONTRACT, SEND_TO_PEER
from orbit.protocol import (
    INTERNAL,
    PLANNER,
    AgentExited,
    ContractChanged,
    ErrorOccurred,
    Event,
    Notice,
    PairChanged,
    PeerMessageSent,
    SendMessage,
    TurnEndReason,
)
from tests.agent_fakes import (
    Call,
    FakeStore,
    Script,
    ScriptedLauncher,
    Steps,
    board_of,
    verified,
)
from tests.connection_helpers import say
from tests.habitat_fakes import FakeCheckouts
from tests.pair_fakes import (
    WAIT,
    FakePairStore,
    Pairing,
    Played,
    Side,
    UnkeptPairs,
    accept,
    pairing,
    proposes,
    recording,
    serving,
    side,
    wait_for,
)
from tests.waiting import eventually

CHANGE = "Page the items by cursor."
REASON = "The list is too long."
V2: dict[str, Any] = {
    "text": "GET /items returns a page.",
    "files": {"api/openapi.yaml": "openapi: 3.1.1\n"},
}
V3: dict[str, Any] = {"text": "GET /items returns a page of 50."}
V4: dict[str, Any] = {"text": "GET /items returns a page of 20."}
BOTH = EscalationEnds("given_up", "given_up")
BRIEF_GRACE = 0.01
"""How long, in seconds, an agent that works on until it's stopped is given to exit."""


@dataclass
class Stages:
    """What tells the scripts how far the pair has got: the provider has its task, the
    contract was revised, and each side has seen the revision."""

    started: asyncio.Event = field(default_factory=asyncio.Event)
    revised: asyncio.Event = field(default_factory=asyncio.Event)
    api_seen: asyncio.Event = field(default_factory=asyncio.Event)
    client_seen: asyncio.Event = field(default_factory=asyncio.Event)


async def hold() -> TurnEndReason:
    """Wait until orbit stops the agent."""
    await asyncio.Event().wait()
    return "completed"


def sees_revision(played: Played, stages: Stages, seen: asyncio.Event, call: Call) -> Script:
    """The rest of a coder's script, once it has its task: once revised, it reports twice and
    fetches its task again, then works on until stopped."""

    async def script(_: Call) -> TurnEndReason:
        calling = recording(played, call)
        await wait_for(stages.revised)
        await calling("report_progress", note="Seen.")
        await calling("report_progress", note="Again.")
        await calling("get_task")
        seen.set()
        return await hold()

    return script


def provides(played: Played, stages: Stages) -> Script:
    """The provider's coder: it fetches its task, then sees the revision."""

    async def script(call: Call) -> TurnEndReason:
        await recording(played, call)("get_task")
        stages.started.set()
        return await sees_revision(played, stages, stages.api_seen, call)(call)

    return script


def mails_then_provides(played: Played, stages: Stages) -> Script:
    """The provider's coder: it fetches its task and mails the other side, then sees the
    revision."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        await calling(SEND_TO_PEER, text="Items are listed.")
        stages.started.set()
        return await sees_revision(played, stages, stages.api_seen, call)(call)

    return script


def asks_for_change(played: Played, stages: Stages) -> Script:
    """The consumer's coder: once the provider has its task, it asks for a change, then sees
    the revision."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        await wait_for(stages.started)
        await calling(REQUEST_CONTRACT_CHANGE, change=CHANGE, reason=REASON)
        return await sees_revision(played, stages, stages.client_seen, call)(call)

    return script


@dataclass
class Planner:
    """The owning planner's revisions: the ``replies`` to them, the ``prompts`` of its turns,
    the ``launcher`` its turns run through and the ``store`` keeping the one pair."""

    replies: list[Reply]
    prompts: list[str]
    launcher: ScriptedLauncher
    store: FakePairStore


def revises(
    planner: Planner, *contracts: dict[str, Any], then: Callable[[], None] = lambda: None
) -> Script:
    """A ``planner``'s turn revising the one pair's contract to each of ``contracts`` in turn,
    its prompt and its replies kept, doing ``then`` before it ends."""

    async def turn(call: Call) -> TurnEndReason:
        launches = planner.launcher.launches
        [*_, launch] = [each for each in launches if each.agent.role == PLANNER]
        planner.prompts.append(launch.prompt)
        [pair] = planner.store.pairs.values()
        for contract in contracts:
            planner.replies.append(await call(REVISE_CONTRACT, pair_id=pair.id, **contract))
        then()
        return "completed"

    return turn


def logged(store: FakeStore) -> list[Event]:
    """The events logged in ``store``."""
    return [envelope.payload for envelope in store.logged]


def word_request(paired: Pairing) -> str:
    """What the planner and its owner hear of the consumer's request."""
    pair = paired.pair
    return (
        f"The consumer side (task {pair.consumer.task_id} in workspace 'client') asks to change"
        f" the contract of pair {pair.id} (version 1): {CHANGE} Because: The list is too long."
        " Answer with revise_contract, or tell the owner."
    )


@dataclass
class Revising:
    """A pair whose consumer asked for a change: the pair, both coders' calls, the planner's
    revisions' replies and its prompts, and both workspaces' stores."""

    paired: Pairing
    api_played: Played
    client_played: Played
    revised: list[Reply]
    prompts: list[str]
    api_store: FakeStore
    client_store: FakeStore


async def revising(
    *later: tuple[dict[str, Any], ...],
    provider: Callable[[Played, Stages], Script] = provides,
    **options: Any,
) -> Revising:
    """``api``'s planner proposing a pair to ``client``, its coder playing ``provider``, the
    consumer's coder asking for a change once both coders have their tasks, and the planner
    revising the contract to :data:`V2` in the turn the request starts; then, for each of
    ``later``, a turn revising it to each contract there, as the user asks; returned once both
    coders have seen the first revision. The ``options`` go to both
    sides."""
    stages, store = Stages(), FakePairStore()
    api_store, client_store = FakeStore(), FakeStore()
    api = side("api", store=api_store, **options)
    client = side("client", store=client_store, **options)
    planner = Planner([], [], api.launcher, store)
    api.launcher.planner_turns = [
        proposes([]),
        revises(planner, V2, then=stages.revised.set),
        *(revises(planner, *contracts) for contracts in later),
    ]
    api_played, client_played = Played([]), Played([])
    api.launcher.scripts = [provider(api_played, stages)]
    client.launcher.scripts = [asks_for_change(client_played, stages)]
    paired = await pairing(api=api, client=client, store=store)
    await accept(paired)
    await wait_for(stages.api_seen)
    await wait_for(stages.client_seen)
    return Revising(
        paired, api_played, client_played, planner.replies, planner.prompts, api_store, client_store
    )


def of_kind[E: Event](store: FakeStore, kind: type[E]) -> list[E]:
    """The events of ``kind`` logged in ``store``."""
    return [event for event in logged(store) if isinstance(event, kind)]


def both(run: Revising) -> tuple[FakeStore, FakeStore]:
    """The stores of ``run``'s two workspaces."""
    return (run.api_store, run.client_store)


async def test_a_requested_change_reaches_the_planner_in_a_turn_and_its_owner() -> None:
    run = await revising()
    paired = run.paired

    assert run.client_played.of(REQUEST_CONTRACT_CHANGE) == [Reply(CHANGE_REQUESTED)]
    words = word_request(paired)
    [(message, _)] = [kept for kept in paired.store.messages if kept[0].kind == "contract_request"]
    assert (message.text, message.to_task) == (words, TaskRef("api", "", ""))
    assert run.prompts[0].endswith(words)
    assert Notice(message=words) in logged(run.api_store)
    assert Notice(message=words) not in logged(run.client_store)
    for kept in both(run):
        sent = of_kind(kept, PeerMessageSent)
        assert [(e.kind, e.text) for e in sent] == [("contract_request", words)]
    await paired.close()


async def test_each_side_is_told_the_revisions_diff_once_and_briefed_on_it() -> None:
    run = await revising()
    pair, contracts = run.paired.pair, run.paired.store.contracts
    v1, v2 = contracts[(pair.contract_id, 1)], contracts[(pair.contract_id, 2)]

    assert run.revised == [Reply(word_revised(v2))]
    told = f"Noted.\n\nThe contract changed to version 2:\n{diff_contracts(v1, v2)}".rstrip()
    for played in (run.api_played, run.client_played):
        assert [reply.text for reply in played.of("report_progress")] == [told, "Noted."]
        first, again = played.of("get_task")
        assert "version 1" in first.text
        assert f"version 2:\n\n{V2['text']}" in again.text
    await run.paired.close()


async def test_the_mail_line_comes_before_the_contract_line() -> None:
    run = await revising(provider=mails_then_provides)
    pair, contracts = run.paired.pair, run.paired.store.contracts
    diff = diff_contracts(contracts[(pair.contract_id, 1)], contracts[(pair.contract_id, 2)])

    told = run.client_played.of("report_progress")[0].text
    mail, change = f"\n\n{word_mail_waiting(1)}", "\n\nThe contract changed to version 2:\n"
    assert told == f"Noted.{mail}{change}{diff}".rstrip()
    await run.paired.close()


async def test_both_workspaces_hear_of_the_revision() -> None:
    run = await revising()
    pair, contracts = run.paired.pair, run.paired.store.contracts
    diff = diff_contracts(contracts[(pair.contract_id, 1)], contracts[(pair.contract_id, 2)])

    assert (pair.state, pair.revisions_used) == ("working", 1)
    for kept in both(run):
        assert [(e.version, e.diff) for e in of_kind(kept, ContractChanged)] == [(2, diff)]
        assert of_kind(kept, PairChanged)[-1].revisions_used == 1
    await run.paired.close()


def coder_tasks(paired: Pairing) -> list[tuple[str, str]]:
    """The status and full reason of each side's task, the provider's first."""
    pair = paired.pair
    sides = ((paired.api, pair.provider), (paired.client, pair.consumer))
    states = [board_of(each.host).get(ref.task_id) for each, ref in sides]
    return [(state.status, state.reason_detail) for state in states]


async def escalating() -> Revising:
    """A pair revised to :data:`V2` as its consumer asked, then, as the user asks, to
    :data:`V3`, then twice more, the first escalating it; returned once both sides' tasks are
    given up."""
    run = await revising((V3, V4, V4), exit_grace=BRIEF_GRACE)
    paired = run.paired
    await say(paired.api_connection, "again", SendMessage(agent=PLANNER, text="Revise it."))
    await eventually(lambda: len(run.revised) == 4, timeout=WAIT)
    gave_up = ("gave_up", ESCALATED_REASON)
    await eventually(lambda: coder_tasks(paired) == [gave_up, gave_up], timeout=WAIT)
    return run


async def test_the_revision_reaching_the_limit_escalates_the_pair_unapplied() -> None:
    run = await escalating()
    pair, store = run.paired.pair, run.paired.store

    v3 = store.contracts[(pair.contract_id, 3)]
    refusal = word_revision_refusal(PAIR_ESCALATED, pair.id)
    assert run.revised[1:] == [
        Reply(word_revised(v3)),
        Reply(word_escalated(pair, BOTH), is_error=True),
        Reply(refusal, is_error=True),
    ]
    assert (pair.state, pair.revisions_used) == ("escalated", 2)
    assert max(version for _, version in store.contracts) == 3
    await run.paired.close()


async def test_an_escalation_stops_both_sides_and_tells_both_workspaces() -> None:
    run = await escalating()
    pair = run.paired.pair

    notice = Notice(message=word_escalation_notice(pair, BOTH))
    for kept in both(run):
        assert notice in logged(kept)
        changed = of_kind(kept, PairChanged)[-1]
        assert (changed.state, changed.contract_version) == ("escalated", 3)
        assert [e.version for e in of_kind(kept, ContractChanged)] == [2, 3]
        assert "killed" in [e.reason for e in of_kind(kept, AgentExited)]
    await run.paired.close()


def revises_unknown_and_draft(replies: list[Reply], store: FakePairStore) -> Script:
    """A planner's turn proposing a pair, then revising a pair there's none of, and then the
    draft it proposed."""

    async def turn(call: Call) -> TurnEndReason:
        await proposes([])(call)
        replies.append(await call(REVISE_CONTRACT, pair_id="nope", text="New."))
        [pair] = store.pairs.values()
        replies.append(await call(REVISE_CONTRACT, pair_id=pair.id, text="New."))
        return "completed"

    return turn


async def test_revising_an_unknown_or_a_draft_pair_is_refused() -> None:
    replies: list[Reply] = []
    store = FakePairStore()
    api = side("api")
    api.launcher.planner_turns = [revises_unknown_and_draft(replies, store)]
    paired = await pairing(api=api, store=store)

    pair = paired.pair
    assert replies == [
        Reply(word_revision_refusal(UNKNOWN_PAIR, "nope"), is_error=True),
        Reply(word_revision_refusal(PAIR_NOT_LIVE, pair.id), is_error=True),
    ]
    assert (pair.state, pair.revisions_used) == ("draft", 0)
    assert len(store.contracts) == 1
    await paired.close()


async def test_the_other_sides_planner_cant_revise_the_pair() -> None:
    replies: list[Reply] = []
    store = FakePairStore()
    paired = await pairing(store=store)
    pair_id = paired.pair.id

    async def revises_theirs(call: Call) -> TurnEndReason:
        replies.append(await call(REVISE_CONTRACT, pair_id=pair_id, text="New."))
        return "completed"

    paired.client.launcher.planner_turns = [revises_theirs]
    await say(paired.client_connection, "plan", SendMessage(agent=PLANNER, text="Revise it."))
    await eventually(lambda: replies, timeout=WAIT)

    assert replies == [Reply(word_revision_refusal(UNKNOWN_PAIR, pair_id), is_error=True)]
    await paired.close()


def claims_done_then_holds(played: Played, asked: asyncio.Event) -> Script:
    """A coder that claims its work done once the other side has its task, then works on
    until stopped."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        await wait_for(asked)
        await calling("complete_task", summary="Served the items.")
        return await hold()

    return script


def asks_then_holds(played: Played, asked: asyncio.Event, steps: Steps) -> Script:
    """A coder that asks for a change once the other side's verification has started, then
    works on until stopped."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        asked.set()
        await eventually(lambda: steps.runs, timeout=WAIT)
        await calling(REQUEST_CONTRACT_CHANGE, change=CHANGE, reason=REASON)
        return await hold()

    return script


async def test_a_side_orbit_is_verifying_as_the_pair_escalates_finishes_its_verification() -> None:
    steps = Steps(True)
    steps.gate = asyncio.Event()
    asked, revised = asyncio.Event(), list[Reply]()
    store = FakePairStore()
    one, api_store = Limits(contract_revisions=1), FakeStore()
    api = side(
        "api",
        limits=one,
        verification=verified(steps),
        store=api_store,
        exit_grace=BRIEF_GRACE,
    )
    client = side("client", limits=one, exit_grace=BRIEF_GRACE)
    api_played, client_played = Played([]), Played([])
    api.launcher.scripts = [claims_done_then_holds(api_played, asked)]
    client.launcher.scripts = [asks_then_holds(client_played, asked, steps)]
    api.launcher.planner_turns = [
        proposes([]),
        revises(Planner(revised, [], api.launcher, store), V2, then=lambda: _open(steps)),
    ]
    paired = await pairing(api=api, client=client, store=store)

    await accept(paired)
    await eventually(
        lambda: (
            [status for status, _ in coder_tasks(paired)]
            == [
                "completed",
                "gave_up",
            ]
        ),
        timeout=WAIT,
    )

    ends = EscalationEnds("verifying", "given_up")
    assert paired.pair.state == "escalated"
    assert revised == [Reply(word_escalated(paired.pair, ends), is_error=True)]
    notice = Notice(message=word_escalation_notice(paired.pair, ends))
    assert notice in logged(api_store)
    await paired.close()


def _open(steps: Steps) -> None:
    """Let ``steps``' held run go on."""
    assert steps.gate is not None
    steps.gate.set()


def renews_while_unreadable(played: Played, store: FakePairStore) -> Script:
    """A coder that reports progress while its pair can't be read, then gives up."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        store.pair_failure = ReadFailed("disk I/O error")
        await calling("report_progress", note="Working.")
        store.pair_failure = None
        await calling("give_up", reason="Done.")
        return "completed"

    return script


async def test_a_reply_while_the_pair_cant_be_read_goes_on_as_last_known() -> None:
    played, store = Played([]), FakePairStore()
    api = side("api")
    api.launcher.scripts = [renews_while_unreadable(played, store)]
    paired = await pairing(api=api, store=store)

    await accept(paired)
    await eventually(lambda: len(played.of("give_up")) == 1, timeout=WAIT)

    assert played.of("report_progress") == [Reply("Noted.")]
    await paired.close()


async def test_revising_where_no_control_plane_keeps_pairs_is_refused() -> None:
    replies: list[Reply] = []

    async def revises_none(call: Call) -> TurnEndReason:
        replies.append(await call(REVISE_CONTRACT, pair_id="p1", text="New."))
        return "completed"

    api = side("api")
    api.launcher.planner_turns = [revises_none]
    paired = await pairing(api=api, store=UnkeptPairs())

    assert replies == [Reply(PAIRS_UNAVAILABLE, is_error=True)]
    await paired.close()


def writing_contracts(
    store: FakeStore, failure: ContractFilesFailed | None = None
) -> tuple[Side, list[Contract]]:
    """The workspace ``api``, in ``store``, its runs' mounts writing contracts' files into the
    list returned, or raising ``failure``, if given."""
    written: list[Contract] = []

    async def write(contract: Contract) -> str:
        if failure is not None:
            raise failure
        written.append(contract)
        return f"/state/contracts/{contract.id}/{contract.version}"

    async def no_uploads() -> str | None:
        return None

    mounts = RunMounts("api", FakeCheckouts(), "/state/mirrors/api.git", no_uploads, write)
    return side("api", store=store, mounts=mounts), written


async def test_a_sides_contract_files_are_written_where_its_runs_mount_them() -> None:
    api, written = writing_contracts(FakeStore())
    plane = await serving(None, api)
    found = api.host.make_pair_side()
    assert isinstance(found, PairSide)
    contract = Contract("c1", "p1", 2, "New.", {"a.txt": "a"}, (), ())

    await found.write_contract(contract)

    assert written == [contract]
    await plane.close()


async def test_contract_files_that_cant_be_written_are_reported() -> None:
    store = FakeStore()
    api, _ = writing_contracts(store, ContractFilesFailed("disk full"))
    plane = await serving(None, api)
    found = api.host.make_pair_side()
    assert isinstance(found, PairSide)

    await found.write_contract(Contract("c1", "p1", 2, "New.", {}, (), ()))

    await eventually(lambda: ErrorOccurred(code=INTERNAL, message="disk full") in logged(store))
    await plane.close()


def asks_for_nothing(played: Played) -> Script:
    """A coder that asks for a change without saying what, then gives up."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        await calling(REQUEST_CONTRACT_CHANGE, change=" ", reason=REASON)
        await calling("give_up", reason="Nothing to ask.")
        return "completed"

    return script


async def test_a_request_without_a_change_is_refused_and_not_sent() -> None:
    played = Played([])
    api = side("api")
    api.launcher.scripts = [asks_for_nothing(played)]
    paired = await pairing(api=api)

    await accept(paired)
    await eventually(lambda: len(played.of("give_up")) == 1, timeout=WAIT)

    assert played.of(REQUEST_CONTRACT_CHANGE) == [Reply(NO_CHANGE, is_error=True)]
    assert paired.store.messages == []
    await paired.close()
