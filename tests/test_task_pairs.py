"""Paired tasks across two workspaces one control plane serves: the planner of ``api`` proposes a
pair with ``client``, a draft on each board, kept with its contract and told to both; accepting
or removing either draft does the same to both; the refusals of a proposal; and ``EditContract``
on a draft pair, and refused once it works."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from orbit.agent import ControlPlane
from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.ports import ReadFailed, Reply
from orbit.agent.application.task_pairs import PairSide
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.pair_proposals import (
    HABITAT_UNPROVEN,
    HABITATS_OFF,
    NO_OPEN_SESSION,
    NOT_SERVED,
    PAIRS_UNAVAILABLE,
    SAME_WORKSPACE,
    word_other_side_refusal,
    word_proposal_refusal,
)
from orbit.agent.domain.pairs import TaskPair, TaskRef
from orbit.agent.domain.roles import disabled_note
from orbit.agent.domain.run_images import refuse_unready
from orbit.protocol import (
    CODER,
    INTERNAL,
    INVALID,
    NOT_CONFIGURED,
    PAIRED_ORIGIN,
    PLANNER,
    PLANNER_ORIGIN,
    UNKNOWN,
    AcceptTask,
    Command,
    CommandAccepted,
    CommandRefused,
    ContractChanged,
    ContractService,
    ContractStep,
    EditContract,
    ErrorOccurred,
    Event,
    NewSession,
    Notice,
    PairChanged,
    RemoveTask,
    SendMessage,
    Snapshot,
    TaskSpec,
    TurnFinished,
)
from orbit.protocol.pairs import (
    CONTRACT_INVALID,
    PAIR_NOT_DRAFT,
    UNKNOWN_PAIR,
    word_contract_edit_refusal,
)
from tests.agent_fakes import (
    HELLO,
    ROLES,
    Call,
    FakeStore,
    Script,
    attach_to,
    board_of,
    connect,
    of_type,
)
from tests.connection_helpers import joined, received, say, until
from tests.habitat_hosts import detection_of
from tests.pair_fakes import (
    FakePairStore,
    HeldPairStore,
    Side,
    failing_storage,
    habitat_of,
    serving,
    side,
)
from tests.session_builders import EARLIER, saved
from tests.waiting import eventually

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
EDITED = EditContract(
    pair_id="unset",
    text="GET /items returns a page.",
    services=(
        ContractService(
            workspace="api",
            command=("uv", "run", "serve"),
            port=8000,
            ready="http://localhost:8000/health",
        ),
    ),
    steps=(ContractStep(workspace="client", command=("npm", "test")),),
)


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
        await self.api.host.close()
        await self.client.host.close()


def _finished(event: Event) -> bool:
    return isinstance(event, TurnFinished)


async def pairing(
    *,
    client: Side | None = None,
    api: Side | None = None,
    store: FakePairStore | None = None,
    keeps_pairs: bool = True,
    **changes: Any,
) -> Pairing:
    """``api``'s planner proposing :data:`PROPOSAL`, with ``changes``, to ``client``, by
    default both with proven habitats, once the turn has ended; a planner of ``api`` given its
    turns already takes those instead."""
    store = store or FakePairStore()
    replies: list[Reply] = []
    api = api or side("api")
    other = client or side("client")
    api.launcher.planner_turns = api.launcher.planner_turns or [proposes(replies, **changes)]
    plane = await serving(store if keeps_pairs else None, api, other)
    api_connection = await joined(plane, host=api.host, read=True)
    client_connection = await joined(plane, host=other.host, read=True)
    await say(api_connection, "plan", SendMessage(agent=PLANNER, text="Pair it."))
    api_events = await until(api_connection, _finished)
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


def pairs_changed(events: list[Event]) -> list[PairChanged]:
    return [event for event in events if isinstance(event, PairChanged)]


async def test_a_proposal_drafts_a_task_on_each_board_keeps_the_pair_and_tells_both() -> None:
    paired = await pairing()

    [mine] = board_of(paired.api.host).tasks
    [theirs] = board_of(paired.client.host).tasks
    assert (mine.status, mine.origin, mine.proposed_by, mine.task.role) == (
        "draft",
        PLANNER_ORIGIN,
        PLANNER,
        CODER,
    )
    assert (theirs.status, theirs.origin, theirs.proposed_by) == ("draft", PAIRED_ORIGIN, None)
    assert mine.task.prompt == "Serve the items\n\nAdd GET /items."
    assert theirs.task.prompt == "List the items\n\nCall GET /items."
    pair = paired.pair
    assert (pair.state, pair.owner_workspace_id) == ("draft", "api")
    assert (pair.provider, pair.consumer) == (
        TaskRef("api", "api-1", mine.id),
        TaskRef("client", "client-1", theirs.id),
    )
    [contract] = paired.store.contracts.values()
    assert (contract.version, contract.text) == (1, CONTRACT["text"])
    assert [service.workspace_id for service in contract.services] == ["api"]
    assert [step.workspace_id for step in contract.steps] == ["client"]
    told = PairChanged(
        pair_id=pair.id,
        state="draft",
        provider_task=mine.id,
        provider_workspace="api",
        consumer_task=theirs.id,
        consumer_workspace="client",
    )
    assert pairs_changed(paired.api_events) == [told]
    assert pairs_changed(paired.client_events) == [told]
    [reply] = paired.replies
    assert not reply.is_error
    assert pair.id in reply.text
    await paired.close()


async def test_the_other_side_named_by_path_can_provide() -> None:
    paired = await pairing(other_workspace="/src/client", provider="other")

    assert paired.pair.provider.workspace_id == "client"
    assert paired.pair.consumer.workspace_id == "api"
    await paired.close()


async def test_accepting_the_other_sides_draft_accepts_both_and_the_pair_works() -> None:
    paired = await pairing()
    [theirs] = board_of(paired.client.host).tasks

    outcome = await outcome_of(paired.client_connection, AcceptTask(task_id=theirs.id))
    await eventually(lambda: paired.pair.state == "working")

    assert isinstance(outcome, CommandAccepted)
    await eventually(
        lambda: [t.status for t in board_of(paired.api.host).tasks] == ["pending"], poll=0
    )
    assert [t.status for t in board_of(paired.client.host).tasks] == ["pending"]
    told = await until(paired.api_connection, lambda event: isinstance(event, PairChanged))
    assert pairs_changed(told)[-1].state == "working"
    await paired.close()


async def test_removing_the_proposers_draft_removes_both_and_gives_the_pair_up() -> None:
    paired = await pairing()
    [mine] = board_of(paired.api.host).tasks

    outcome = await outcome_of(paired.api_connection, RemoveTask(task_id=mine.id))
    await eventually(lambda: paired.pair.state == "given_up")

    assert isinstance(outcome, CommandAccepted)
    await eventually(lambda: board_of(paired.client.host).tasks == (), poll=0)
    assert board_of(paired.api.host).tasks == ()
    told = await until(paired.client_connection, lambda event: isinstance(event, PairChanged))
    assert pairs_changed(told)[-1].state == "given_up"
    await paired.close()


def removes_its_draft(host_side: Side, replies: list[Reply]) -> Script:
    """A planner's turn removing its one draft on ``host_side``'s board, its reply going to
    ``replies``."""

    async def turn(call: Call) -> Any:
        [mine] = board_of(host_side.host).tasks
        replies.append(await call("remove_draft", task_id=mine.id))
        return "completed"

    return turn


async def test_the_planner_removing_its_paired_draft_removes_both_and_gives_the_pair_up() -> None:
    replies: list[Reply] = []
    api = side("api")
    api.launcher.planner_turns = [proposes(replies), removes_its_draft(api, replies)]
    paired = await pairing(api=api)

    await say(paired.api_connection, "drop", SendMessage(agent=PLANNER, text="Drop it."))
    await until(paired.api_connection, _finished)

    assert not replies[-1].is_error
    assert board_of(paired.api.host).tasks == ()
    await eventually(lambda: board_of(paired.client.host).tasks == (), poll=0)
    assert paired.pair.state == "given_up"
    told = await until(paired.client_connection, lambda event: isinstance(event, PairChanged))
    assert pairs_changed(told)[-1].state == "given_up"
    await paired.close()


async def a_new_session_with_a_draft(host_side: Side, connection: SessionConnection) -> str:
    """The id of a draft of orbit's own added to a new session ``connection`` opens in
    ``host_side``'s workspace."""
    assert isinstance(await outcome_of(connection, NewSession()), CommandAccepted)
    side = host_side.host.make_pair_side()
    assert isinstance(side, PairSide)
    return await side.tasks.change(
        lambda board: board.add_draft(TaskSpec(prompt="Unrelated."), None)
    )


def coders_launched(host_side: Side) -> int:
    """How many coders ``host_side``'s workspace has launched."""
    return sum(launch.agent.role == CODER for launch in host_side.launcher.launches)


async def test_accepting_after_the_other_side_opened_a_new_session_leaves_its_draft() -> None:
    paired = await pairing()
    [mine] = board_of(paired.api.host).tasks
    unrelated = await a_new_session_with_a_draft(paired.client, paired.client_connection)
    assert unrelated == paired.pair.consumer.task_id

    outcome = await outcome_of(paired.api_connection, AcceptTask(task_id=mine.id))
    await eventually(lambda: paired.pair.state == "working")

    assert isinstance(outcome, CommandAccepted)
    assert [(t.id, t.status) for t in board_of(paired.client.host).tasks] == [(unrelated, "draft")]
    assert coders_launched(paired.client) == 0
    await paired.close()


async def test_removing_after_the_other_side_opened_a_new_session_leaves_its_draft() -> None:
    paired = await pairing()
    [mine] = board_of(paired.api.host).tasks
    unrelated = await a_new_session_with_a_draft(paired.client, paired.client_connection)

    outcome = await outcome_of(paired.api_connection, RemoveTask(task_id=mine.id))
    await eventually(lambda: paired.pair.state == "given_up")

    assert isinstance(outcome, CommandAccepted)
    assert [(t.id, t.status) for t in board_of(paired.client.host).tasks] == [(unrelated, "draft")]
    await paired.close()


async def test_a_task_of_the_owners_new_session_with_the_drafts_id_isnt_the_pairs() -> None:
    paired = await pairing()
    [theirs] = board_of(paired.client.host).tasks
    same_id = await a_new_session_with_a_draft(paired.api, paired.api_connection)
    assert same_id == paired.pair.provider.task_id

    outcome = await outcome_of(paired.api_connection, AcceptTask(task_id=same_id))

    assert isinstance(outcome, CommandAccepted)
    assert paired.pair.state == "draft"
    assert [(t.id, t.status) for t in board_of(paired.client.host).tasks] == [(theirs.id, "draft")]
    await paired.close()


def disable_coder(host_side: Side) -> None:
    """Disable the coder of ``host_side``'s workspace from now on."""
    desk = host_side.host._desk
    assert desk is not None
    desk.use_role(CODER, ROLES[CODER].model_copy(update={"enabled": False}))


def assert_both_drafts(paired: Pairing) -> None:
    """Fail unless both sides' tasks are still drafts, the pair a draft, and no coder ran."""
    assert [t.status for t in board_of(paired.api.host).tasks] == ["draft"]
    assert [t.status for t in board_of(paired.client.host).tasks] == ["draft"]
    assert paired.pair.state == "draft"
    assert (coders_launched(paired.api), coders_launched(paired.client)) == (0, 0)


async def test_accepting_while_the_other_sides_coder_is_disabled_is_refused_naming_it() -> None:
    paired = await pairing()
    disable_coder(paired.client)
    [mine] = board_of(paired.api.host).tasks

    outcome = await outcome_of(paired.api_connection, AcceptTask(task_id=mine.id))

    assert isinstance(outcome, CommandRefused)
    assert (outcome.code, outcome.message) == (
        NOT_CONFIGURED,
        word_other_side_refusal("client", disabled_note(CODER)),
    )
    assert_both_drafts(paired)
    await paired.close()


async def test_accepting_while_the_other_sides_habitat_isnt_ready_is_refused_naming_it() -> None:
    paired = await pairing()
    await detection_of(paired.client.host).show(habitat_of("client", proven=False))
    [theirs] = board_of(paired.client.host).tasks
    [mine] = board_of(paired.api.host).tasks

    outcome = await outcome_of(paired.api_connection, AcceptTask(task_id=mine.id))

    assert isinstance(outcome, CommandRefused)
    unready = refuse_unready()
    assert (outcome.code, outcome.message) == (
        unready.code,
        word_other_side_refusal("client", unready.message),
    )
    assert_both_drafts(paired)
    assert [t.id for t in board_of(paired.client.host).tasks] == [theirs.id]
    await paired.close()


async def test_the_auto_depth_accepting_meets_the_other_sides_refusal_leaving_both() -> None:
    auto = {**ROLES, PLANNER: ROLES[PLANNER].model_copy(update={"depth": "auto"})}

    api = side("api", roles=auto)
    client = side("client")
    api.launcher.planner_turns = [proposes([], then=lambda: disable_coder(client))]

    paired = await pairing(api=api, client=client)

    told = await until(paired.api_connection, lambda event: isinstance(event, Notice))

    [notice] = [event for event in told if isinstance(event, Notice)]
    assert notice.message == word_other_side_refusal("client", disabled_note(CODER))
    assert_both_drafts(paired)
    await paired.close()


async def accepted_as_the_other_sides_coder_is_disabled() -> tuple[Pairing, list[Event]]:
    """``api``'s draft of the pair accepted, ``client``'s coder disabled after the first check of
    its gates but before its draft is accepted, and what reached ``api``'s connection up to the
    command's outcome."""
    store = HeldPairStore()
    paired = await pairing(store=store)
    [mine] = board_of(paired.api.host).tasks

    def disable_once_accepted() -> None:
        if board_of(paired.api.host).get(mine.id).status != "draft":
            disable_coder(paired.client)

    store.meanwhile = disable_once_accepted
    await say(paired.api_connection, "it", AcceptTask(task_id=mine.id))
    told = await until(paired.api_connection, of_type(CommandAccepted))
    store.meanwhile = None
    return paired, told


async def test_a_late_refusal_works_the_pair_leaving_the_other_draft_and_telling_why() -> None:
    paired, api_told = await accepted_as_the_other_sides_coder_is_disabled()

    client_told = await until(paired.client_connection, of_type(PairChanged))

    assert pairs_changed(api_told)[-1].state == "working"
    assert pairs_changed(client_told)[-1].state == "working"
    assert api_told[-2] == ErrorOccurred(
        code=NOT_CONFIGURED, message=word_other_side_refusal("client", disabled_note(CODER))
    )
    assert [t.status for t in board_of(paired.client.host).tasks] == ["draft"]
    assert coders_launched(paired.client) == 0
    await paired.close()


async def test_after_a_late_refusal_the_contract_cant_be_edited() -> None:
    paired, _ = await accepted_as_the_other_sides_coder_is_disabled()

    edit = EDITED.model_copy(update={"pair_id": paired.pair.id})
    outcome = await outcome_of(paired.client_connection, edit)

    assert outcome == CommandRefused(
        command_id="it", code=INVALID, message=word_contract_edit_refusal(PAIR_NOT_DRAFT)
    )
    await paired.close()


async def test_after_a_late_refusal_a_new_session_on_the_other_side_leaves_the_pair_working() -> (
    None
):
    paired, _ = await accepted_as_the_other_sides_coder_is_disabled()

    await a_new_session_with_a_draft(paired.client, paired.client_connection)
    snapshot = await snapshot_of(paired.plane, paired.client)

    assert paired.pair.state == "working"
    assert [pair.state for pair in snapshot.pairs] == ["working"]
    await paired.close()


async def test_after_a_late_refusal_accepting_the_other_draft_later_accepts_it() -> None:
    paired, _ = await accepted_as_the_other_sides_coder_is_disabled()
    desk = paired.client.host._desk
    assert desk is not None
    desk.use_role(CODER, ROLES[CODER])
    [theirs] = board_of(paired.client.host).tasks

    outcome = await outcome_of(paired.client_connection, AcceptTask(task_id=theirs.id))

    assert isinstance(outcome, CommandAccepted)
    assert [t.status for t in board_of(paired.client.host).tasks] == ["pending"]
    assert paired.pair.state == "working"
    await paired.close()


async def test_a_workspace_not_served_is_refused_and_nothing_is_drafted() -> None:
    paired = await pairing(other_workspace="nope")

    assert paired.replies == [Reply(word_proposal_refusal(NOT_SERVED, "nope"), is_error=True)]
    assert board_of(paired.api.host).tasks == ()
    assert paired.store.pairs == {}
    await paired.close()


async def test_the_proposers_own_workspace_is_refused() -> None:
    paired = await pairing(other_workspace="/src/api")

    assert paired.replies == [
        Reply(word_proposal_refusal(SAME_WORKSPACE, "/src/api"), is_error=True)
    ]
    await paired.close()


async def test_a_side_whose_habitat_isnt_proven_is_refused() -> None:
    unproven = side("client", habitat=habitat_of("client", proven=False))

    paired = await pairing(client=unproven)

    assert paired.replies == [
        Reply(word_proposal_refusal(HABITAT_UNPROVEN, "client"), is_error=True)
    ]
    assert board_of(paired.client.host).tasks == ()
    await paired.close()


async def test_a_proposer_whose_own_habitat_isnt_proven_is_refused() -> None:
    unproven = side("api", habitat=habitat_of("api", proven=False))

    paired = await pairing(api=unproven)

    assert paired.replies == [Reply(word_proposal_refusal(HABITAT_UNPROVEN, "api"), is_error=True)]
    assert board_of(paired.api.host).tasks == ()
    assert board_of(paired.client.host).tasks == ()
    await paired.close()


async def test_a_closing_side_has_no_open_session_and_is_refused() -> None:
    store, replies = FakePairStore(), list[Reply]()
    api, client = side("api"), side("client")
    api.launcher.planner_turns = [proposes(replies)]
    plane = await serving(store, api, client)
    connection = await joined(plane, host=api.host, read=True)
    await client.host.close()

    await say(connection, "plan", SendMessage(agent=PLANNER, text="Pair it."))
    await until(connection, _finished)

    assert replies == [Reply(word_proposal_refusal(NO_OPEN_SESSION, "client"), is_error=True)]
    await api.host.close()


async def test_with_habitats_off_the_planner_has_no_paired_tool_and_a_call_is_refused() -> None:
    off = HabitatSettings()
    paired = await pairing(api=side("api", habitats=off), client=side("client", habitats=off))

    [launch, *_] = paired.api.launcher.launches
    assert "propose_paired_task" not in launch.tools
    assert "propose_task" in launch.tools
    assert paired.replies == [Reply(word_proposal_refusal(HABITATS_OFF, "api"), is_error=True)]
    await paired.close()


async def test_an_invalid_contract_is_refused_saying_where() -> None:
    bad = {**CONTRACT, "services": [{**CONTRACT["services"][0], "port": 0}]}

    paired = await pairing(contract=bad)

    [reply] = paired.replies
    assert reply.is_error
    assert reply.text.startswith("The contract isn't valid: services.1.port: ")
    assert board_of(paired.api.host).tasks == ()
    await paired.close()


async def test_a_task_without_a_title_is_refused_naming_it() -> None:
    paired = await pairing(other_task={"prompt": "Call it."})

    assert paired.replies == [Reply("other_task: A task needs a title.", is_error=True)]
    await paired.close()


async def test_a_disabled_coder_on_the_other_side_is_refused() -> None:
    disabled = {**ROLES, CODER: ROLES[CODER].model_copy(update={"enabled": False})}

    paired = await pairing(client=side("client", roles=disabled))

    [reply] = paired.replies
    assert reply.is_error
    assert CODER in reply.text
    assert board_of(paired.api.host).tasks == ()
    await paired.close()


async def test_a_store_that_fails_leaves_neither_draft() -> None:
    store = FakePairStore()
    store.failure = failing_storage()

    paired = await pairing(store=store)

    [reply] = paired.replies
    assert (reply.is_error, reply.text.startswith("Couldn't keep the pair: ")) == (True, True)
    assert board_of(paired.api.host).tasks == ()
    assert board_of(paired.client.host).tasks == ()
    await paired.close()


async def test_without_a_store_of_pairs_a_proposal_is_refused() -> None:
    paired = await pairing(keeps_pairs=False)

    assert paired.replies == [Reply(PAIRS_UNAVAILABLE, is_error=True)]
    await paired.close()


async def test_editing_a_draft_pairs_contract_makes_version_two_and_tells_both() -> None:
    paired = await pairing()
    pair = paired.pair

    outcome = await outcome_of(
        paired.api_connection, EDITED.model_copy(update={"pair_id": pair.id})
    )

    assert isinstance(outcome, CommandAccepted)
    edited = paired.store.contracts[(pair.contract_id, 2)]
    assert edited.text == "GET /items returns a page."
    assert edited.files == {}
    told = await until(paired.client_connection, lambda event: isinstance(event, PairChanged))
    [changed] = [event for event in told if isinstance(event, ContractChanged)]
    assert (changed.pair_id, changed.version) == (pair.id, 2)
    assert "+GET /items returns a page." in changed.diff
    assert "/dev/null" in changed.diff  # Its file was removed.
    assert pairs_changed(told)[-1].contract_version == 2
    await paired.close()


async def test_editing_a_working_pairs_contract_is_refused() -> None:
    paired = await pairing()
    [mine] = board_of(paired.api.host).tasks
    await outcome_of(paired.api_connection, AcceptTask(task_id=mine.id))
    await eventually(lambda: paired.pair.state == "working")

    edit = EDITED.model_copy(update={"pair_id": paired.pair.id})
    outcome = await outcome_of(paired.api_connection, edit)

    assert outcome == CommandRefused(
        command_id="it", code=INVALID, message=word_contract_edit_refusal(PAIR_NOT_DRAFT)
    )
    assert len(paired.store.contracts) == 1
    await paired.close()


async def test_editing_an_unknown_pairs_contract_is_refused_as_unknown() -> None:
    paired = await pairing()

    outcome = await outcome_of(paired.api_connection, EDITED.model_copy(update={"pair_id": "x"}))

    assert outcome == CommandRefused(
        command_id="it", code=UNKNOWN, message=word_contract_edit_refusal(UNKNOWN_PAIR)
    )
    await paired.close()


async def test_editing_without_a_store_of_pairs_is_refused_as_an_unknown_pair() -> None:
    paired = await pairing(keeps_pairs=False)

    outcome = await outcome_of(paired.api_connection, EDITED.model_copy(update={"pair_id": "x"}))

    assert outcome == CommandRefused(
        command_id="it", code=UNKNOWN, message=word_contract_edit_refusal(UNKNOWN_PAIR)
    )
    await paired.close()


async def test_editing_into_an_invalid_contract_is_refused_saying_where() -> None:
    paired = await pairing()
    step = ContractStep(workspace="third", command=("make",))
    edit = EDITED.model_copy(update={"pair_id": paired.pair.id, "steps": (step,)})

    outcome = await outcome_of(paired.api_connection, edit)

    reason = "steps.1.workspace: 'third' isn't either workspace of the pair"
    assert outcome == CommandRefused(
        command_id="it", code=INVALID, message=word_contract_edit_refusal(CONTRACT_INVALID, reason)
    )
    await paired.close()


async def snapshot_of(plane: ControlPlane, host_side: Side) -> Snapshot:
    """The snapshot a connection newly attaching to ``host_side``'s open session gets."""
    connection = await joined(plane, "late", host=host_side.host)
    [*_, snapshot] = await until(connection, of_type(Snapshot))
    assert isinstance(snapshot, Snapshot)
    return snapshot


async def test_a_connection_attaching_to_either_side_gets_the_draft_pair_in_its_snapshot() -> None:
    paired = await pairing()
    [told] = pairs_changed(paired.api_events)

    api_snapshot = await snapshot_of(paired.plane, paired.api)
    client_snapshot = await snapshot_of(paired.plane, paired.client)

    assert told.state == "draft"
    assert api_snapshot.pairs == (told,)
    assert client_snapshot.pairs == (told,)
    await paired.close()


async def test_a_snapshot_carries_the_pairs_latest_contract_version() -> None:
    paired = await pairing()
    edit = EDITED.model_copy(update={"pair_id": paired.pair.id})
    await outcome_of(paired.api_connection, edit)

    snapshot = await snapshot_of(paired.plane, paired.client)

    assert [(pair.state, pair.contract_version) for pair in snapshot.pairs] == [("draft", 2)]
    await paired.close()


async def test_a_snapshot_after_accepting_shows_the_pair_working() -> None:
    paired = await pairing()
    [theirs] = board_of(paired.client.host).tasks
    await outcome_of(paired.client_connection, AcceptTask(task_id=theirs.id))
    await eventually(lambda: paired.pair.state == "working")

    snapshot = await snapshot_of(paired.plane, paired.api)

    assert [pair.state for pair in snapshot.pairs] == ["working"]
    await paired.close()


async def test_a_snapshot_after_removing_shows_the_pair_given_up() -> None:
    paired = await pairing()
    [mine] = board_of(paired.api.host).tasks
    await outcome_of(paired.api_connection, RemoveTask(task_id=mine.id))
    await eventually(lambda: paired.pair.state == "given_up")

    snapshot = await snapshot_of(paired.plane, paired.client)

    assert [pair.state for pair in snapshot.pairs] == ["given_up"]
    await paired.close()


async def test_a_workspace_with_no_pairs_gets_none_in_its_snapshot() -> None:
    api, client = side("api"), side("client")
    plane = await serving(FakePairStore(), api, client)

    snapshot = await snapshot_of(plane, api)

    assert snapshot.pairs == ()
    await api.host.close()
    await client.host.close()


async def test_a_pair_between_two_other_workspaces_isnt_in_the_snapshot() -> None:
    store = FakePairStore()
    api, client, third = side("api"), side("client"), side("third")
    plane = await serving(store, api, client, third)
    await store.save_pair(
        TaskPair(
            "p1",
            "api",
            TaskRef("api", "api-1", "1"),
            TaskRef("client", "client-1", "1"),
            "c1",
            "draft",
            0,
            0,
        )
    )

    third_snapshot = await snapshot_of(plane, third)
    api_snapshot = await snapshot_of(plane, api)

    assert third_snapshot.pairs == ()
    assert [pair.pair_id for pair in api_snapshot.pairs] == ["p1"]
    for each in (api, client, third):
        await each.host.close()


async def test_viewing_a_saved_session_of_a_side_shows_the_pair_as_it_stands() -> None:
    paired = await pairing()
    edit = EDITED.model_copy(update={"pair_id": paired.pair.id})
    await outcome_of(paired.api_connection, edit)
    told = await until(paired.client_connection, lambda event: isinstance(event, PairChanged))
    await outcome_of(paired.client_connection, NewSession())
    connection = connect(paired.plane)
    await say(connection, "late", HELLO)

    await say(connection, "late-attach", attach_to(paired.client.host, "client-1"))
    [*_, snapshot] = await until(connection, of_type(Snapshot))

    assert isinstance(snapshot, Snapshot)
    assert (snapshot.session.id, snapshot.active) == ("client-1", False)
    assert snapshot.pairs == (pairs_changed(told)[-1],)
    assert [(pair.state, pair.contract_version) for pair in snapshot.pairs] == [("draft", 2)]
    await paired.close()


UNREAD_PAIRS = ErrorOccurred(
    code=INTERNAL,
    message="The pairs of tasks couldn't be read, so none are shown: database is locked",
)


def after_snapshot(events: list[Event]) -> list[Event]:
    """The events after the first snapshot in ``events``, and that snapshot first."""
    at = next(i for i, event in enumerate(events) if isinstance(event, Snapshot))
    return events[at:]


async def test_attaching_while_pairs_cant_be_read_gets_the_snapshot_then_says_why() -> None:
    paired = await pairing()
    paired.store.read_failure = ReadFailed("database is locked")

    connection = await joined(paired.plane, "late", host=paired.api.host)
    snapshot, *then = after_snapshot(await until(connection, of_type(ErrorOccurred)))

    assert isinstance(snapshot, Snapshot)
    assert (snapshot.pairs, then) == ((), [UNREAD_PAIRS])
    await paired.close()


async def test_viewing_a_saved_session_while_pairs_cant_be_read_says_why() -> None:
    store = FakePairStore()
    kept = FakeStore()
    kept.saved = [saved("auth")]
    api, client = side("api", store=kept), side("client")
    plane = await serving(store, api, client)
    store.read_failure = ReadFailed("database is locked")
    connection = connect(plane)
    await say(connection, "late", HELLO)

    await say(connection, "late-attach", attach_to(api.host, "auth"))
    snapshot, *then = after_snapshot(await until(connection, of_type(ErrorOccurred)))

    assert isinstance(snapshot, Snapshot)
    assert (snapshot.session.id, snapshot.pairs, then) == ("auth", (), [UNREAD_PAIRS])
    await api.host.close()
    await client.host.close()


UNREAD_EVENTS = ErrorOccurred(
    code=INTERNAL,
    message="The conversation's events couldn't be read, so none are shown: database is locked",
)


async def unreadable(session_id: str) -> None:
    """Fail to read the recent events of the session ``session_id``."""
    raise ReadFailed("database is locked")


async def test_attaching_while_events_and_pairs_cant_be_read_says_why_in_order() -> None:
    kept = FakeStore()
    paired = await pairing(api=side("api", store=kept))
    paired.store.read_failure = ReadFailed("database is locked")
    kept.on_recent = unreadable

    connection = await joined(paired.plane, "late", host=paired.api.host)
    snapshot, *then = after_snapshot(await until(connection, lambda event: event == UNREAD_PAIRS))

    assert isinstance(snapshot, Snapshot)
    assert then == [UNREAD_EVENTS, UNREAD_PAIRS]
    await paired.close()


async def test_viewing_a_saved_session_while_events_and_pairs_cant_be_read_says_why_in_order() -> (
    None
):
    store = FakePairStore()
    kept = FakeStore()
    kept.saved = [saved("auth", last_active=EARLIER), saved("latest")]
    api, client = side("api", store=kept), side("client")
    plane = await serving(store, api, client)
    store.read_failure = ReadFailed("database is locked")
    kept.on_recent = unreadable
    connection = connect(plane)
    await say(connection, "late", HELLO)

    await say(connection, "late-attach", attach_to(api.host, "auth"))
    snapshot, *then = after_snapshot(await until(connection, lambda event: event == UNREAD_PAIRS))

    assert isinstance(snapshot, Snapshot)
    assert (snapshot.session.id, snapshot.active) == ("auth", False)
    assert then == [UNREAD_EVENTS, UNREAD_PAIRS]
    await api.host.close()
    await client.host.close()


async def test_attaching_while_pairs_can_be_read_says_nothing_of_them() -> None:
    paired = await pairing()

    connection = await joined(paired.plane, "late", host=paired.api.host)
    events = await until(connection, of_type(Snapshot))
    events += await received(connection)

    assert not any(isinstance(event, ErrorOccurred) for event in events)
    await paired.close()
