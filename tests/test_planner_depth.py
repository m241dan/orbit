"""The planner's depth: the text of the depth in effect follows the planner's instructions in
every turn's launch, whatever its instructions are, and no other role is told one; the session
picks one over its role's, saving it, and the planner hears of a change with its next prompt."""

import asyncio
from collections.abc import Mapping
from typing import Any

import pytest

from orbit.agent.api import WorkspaceHost
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import AgentLaunch, Reply, ResumeFailed
from orbit.agent.domain.roles import Role, word_depth_note
from orbit.agent.domain.sessions import SavedConversation, SavedDepthNotes, SessionRecord
from orbit.agent.domain.verification import steps_note
from orbit.agent.external.built_in_roles import read_planner_depths
from orbit.protocol import (
    NOT_ACTIVE,
    PLANNER,
    REVIEWER,
    ActivateSession,
    Attach,
    Command,
    CommandAccepted,
    CommandRefused,
    ConversationReset,
    Event,
    PlannerDepth,
    PlannerDepthChanged,
    ResetConversation,
    SendMessage,
    SetPlannerDepth,
    Settings,
    Snapshot,
    TurnEndReason,
    TurnStarted,
    UpdateSettings,
)
from tests.agent_fakes import (
    OWNER,
    ROLES,
    WORKSPACE,
    Call,
    FakeStore,
    ScriptedLauncher,
    agents_for,
    chats,
    claims_done,
    events_until,
    gated_planner,
    of_type,
    plan,
    run,
    send,
    session_for,
    snapshot_of,
    until_idle,
)
from tests.attach_fakes import outcome, snapshot_in, stored, viewing, workspace
from tests.connection_helpers import joined, received, say
from tests.session_builders import last_of, on_claude, opened, saved, store_with

DEPTHS: Mapping[PlannerDepth, str] = {
    "technical": "## Depth: technical\n\nAsk about the design too.",
    "behaviour": "## Depth: behaviour\n\nAsk as above.",
    "product": "## Depth: product\n\nAsk about the top level only.",
    "auto": "## Depth: auto\n\nAsk only what done is.",
    "autonomous": "## Depth: autonomous\n\nAsk nothing.",
}
"""Stand-in texts for each of the planner's depths."""


class Unanswered:
    """A run that answers no call."""

    async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply:
        raise AssertionError(f"{tool} wasn't expected")


async def ignore(event: Event) -> None:
    """Publish ``event`` nowhere."""


def planner_at(depth: PlannerDepth | None, **fields: object) -> dict[str, Role]:
    """:data:`ROLES` with the planner at ``depth``, with ``fields`` changed too."""
    planner = ROLES[PLANNER].model_copy(update={"depth": depth, **fields})
    return {**ROLES, PLANNER: planner}


async def planner_launch(roles: Mapping[str, Role] = ROLES) -> AgentLaunch:
    """How the planner, in ``roles``, is launched for its first turn, told :data:`DEPTHS`."""
    session, _, launcher = session_for(roles=roles, planner_depths=DEPTHS)
    launcher.planner_turns = [chats]
    await plan(session, "Plan.")
    await session.close()
    [launch] = launcher.launches
    return launch


async def test_a_planner_with_no_depth_is_told_the_behaviour_depth_last() -> None:
    launch = await planner_launch()
    assert launch.instructions == f"You are orbit's planner.\n\n{DEPTHS['behaviour']}"


@pytest.mark.parametrize("depth", ["technical", "product", "auto", "autonomous"])
async def test_a_planner_given_a_depth_is_told_that_depth_last(depth: PlannerDepth) -> None:
    launch = await planner_launch(planner_at(depth))
    assert launch.instructions == f"You are orbit's planner.\n\n{DEPTHS[depth]}"


async def test_a_planner_with_its_projects_instructions_is_still_told_its_depth() -> None:
    launch = await planner_launch(planner_at("product", instructions="Plan our way."))
    assert launch.instructions == f"Plan our way.\n\n{DEPTHS['product']}"


async def test_the_shipped_depth_follows_the_planners_skills() -> None:
    session, _, launcher = session_for(planner_depths=read_planner_depths())
    launcher.planner_turns = [chats]
    await plan(session, "Plan.")
    await session.close()
    [launch] = launcher.launches
    assert launch.instructions.endswith(
        "\n\n## Depth: behaviour\n\nThe user has chosen behaviour depth: interrogate as above."
    )


async def reset(session: WorkspaceHost) -> list[Event]:
    """The events from asking to reset the planner of ``session`` until it's reset."""
    await send(session, ResetConversation(agent=PLANNER))
    return await events_until(session, of_type(ConversationReset))


async def test_a_reset_takes_the_depth_the_project_sets_now() -> None:
    reread = planner_at("technical")[PLANNER]
    session, _, launcher = session_for(planner_depths=DEPTHS, planner_role=lambda: reread)
    launcher.planner_turns = [chats, chats]
    await plan(session, "Plan.")
    await reset(session)
    await plan(session, "Plan again.")
    await session.close()
    first, fresh = launcher.launches
    assert first.instructions.endswith(DEPTHS["behaviour"])
    assert fresh.instructions.endswith(DEPTHS["technical"])


async def test_a_coder_is_told_no_depth() -> None:
    session, _, launcher = session_for(claims_done, planner_depths=DEPTHS)
    await asyncio.wait_for(run(session), 5)
    await session.close()
    [launch] = launcher.launches
    assert launch.instructions == "You are orbit's coder."


async def test_a_reviewer_is_told_no_depth() -> None:
    agents, _ = agents_for(planner_depths=DEPTHS)
    desk = AgentDesk(agents, ignore)
    reviewer = desk.open(Unanswered(), REVIEWER, "1")
    launch = await desk.launch(reviewer, "Review.", Settings(), ".")
    await desk.stop()
    assert launch.instructions == "You are orbit's reviewer."


def picking_session(
    roles: Mapping[str, Role] | None = None, **options: Any
) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """A session whose planner's role sets the technical depth, unless ``roles`` say otherwise,
    told :data:`DEPTHS`, chatting through every turn; ``options`` go to :func:`session_for`."""
    session, _, launcher = session_for(
        roles=planner_at("technical") if roles is None else roles,
        planner_depths=DEPTHS,
        **options,
    )
    launcher.planner_turns = [chats] * 4
    return session, launcher


async def pick(session: WorkspaceHost, depth: PlannerDepth | None) -> list[Event]:
    """The events from picking ``depth`` for the planner of ``session`` until it's accepted."""
    await send(session, SetPlannerDepth(depth=depth))
    return await events_until(session, of_type(CommandAccepted))


def prompts(launcher: ScriptedLauncher) -> list[str]:
    """What each turn ``launcher`` launched was prompted with, but the first, in order."""
    return [launch.prompt for launch in launcher.launches[1:]]


async def test_picking_a_depth_publishes_it_saves_it_and_the_next_turn_asks_at_it() -> None:
    store = FakeStore()
    session, launcher = picking_session(store=store)
    await plan(session, "Plan.")
    events = await pick(session, "product")
    picked = store.last.planner_depth
    await plan(session, "Go on.")
    await session.close()
    assert PlannerDepthChanged(depth="product", in_effect="product", default="technical") in events
    assert picked == "product"
    assert launcher.launches[-1].instructions.endswith(DEPTHS["product"])


async def test_picking_the_autonomous_depth_is_accepted_and_the_next_turn_is_told_it() -> None:
    session, launcher = picking_session()
    await plan(session, "Plan.")
    events = await pick(session, "autonomous")
    await plan(session, "Go on.")
    await session.close()
    assert (
        PlannerDepthChanged(depth="autonomous", in_effect="autonomous", default="technical")
        in events
    )
    assert (
        launcher.launches[-1].instructions == f"You are orbit's planner.\n\n{DEPTHS['autonomous']}"
    )


async def test_picking_the_auto_depth_is_accepted_and_the_next_turn_is_told_it() -> None:
    session, launcher = picking_session()
    await plan(session, "Plan.")
    events = await pick(session, "auto")
    await plan(session, "Go on.")
    await session.close()
    assert PlannerDepthChanged(depth="auto", in_effect="auto", default="technical") in events
    assert launcher.launches[-1].instructions == f"You are orbit's planner.\n\n{DEPTHS['auto']}"


async def test_the_prompt_after_a_change_carries_its_note_first_and_the_one_after_none() -> None:
    session, launcher = picking_session()
    await plan(session, "Plan.")
    await pick(session, "product")
    await plan(session, "Go on.")
    await plan(session, "And then.")
    await session.close()
    note = word_depth_note("technical", "product")
    assert prompts(launcher) == [f"{note}\n\nGo on.", "And then."]


async def test_a_change_made_as_the_planner_answers_is_heard_only_with_the_next_prompt() -> None:
    gate = asyncio.Event()
    session, launcher = picking_session()
    launcher.planner_turns = [chats, gated_planner(gate), chats]
    await plan(session, "Plan.")
    await send(session, SendMessage(agent=PLANNER, text="Go on."))
    await events_until(session, of_type(TurnStarted))
    events = await pick(session, "product")
    gate.set()
    await until_idle(session, None)
    await plan(session, "And then.")
    await session.close()
    assert PlannerDepthChanged(depth="product", in_effect="product", default="technical") in events
    note = word_depth_note("technical", "product")
    assert prompts(launcher) == ["Go on.", f"{note}\n\nAnd then."]


@pytest.mark.parametrize(
    ("picks", "heard"),
    [
        (("product", "behaviour"), f"{word_depth_note('technical', 'behaviour')}\n\nGo on."),
        (("product", "technical"), "Go on."),
    ],
    ids=["to another depth", "back to the depth last heard"],
)
async def test_changes_before_a_prompt_leave_one_note_from_the_depth_last_heard(
    picks: tuple[PlannerDepth, ...], heard: str
) -> None:
    session, launcher = picking_session()
    await plan(session, "Plan.")
    for depth in picks:
        await pick(session, depth)
    await plan(session, "Go on.")
    await session.close()
    assert prompts(launcher) == [heard]


def tell(session: WorkspaceHost, note: str) -> None:
    """Have the planner of ``session`` hear ``note`` with its next prompt, as orbit tells it of
    a record that moved."""
    session._seats.tell(note)


async def test_a_depth_note_keeps_its_place_among_the_others_as_it_changes() -> None:
    session, launcher = picking_session()
    await plan(session, "Plan.")
    tell(session, "First.")
    await pick(session, "product")
    tell(session, "Last.")
    await pick(session, "behaviour")
    await plan(session, "Go on.")
    await session.close()
    note = word_depth_note("technical", "behaviour")
    assert prompts(launcher) == [f"First.\n\n{note}\n\nLast.\n\nGo on."]


async def test_a_depth_picked_before_the_first_prompt_is_asked_at_without_a_note() -> None:
    session, launcher = picking_session()
    await pick(session, "product")
    await plan(session, "Plan.")
    await session.close()
    [launch] = launcher.launches
    assert "changed your depth" not in launch.prompt
    assert launch.instructions.endswith(DEPTHS["product"])


async def test_picking_the_depth_in_effect_publishes_it_but_queues_no_note() -> None:
    session, launcher = picking_session(ROLES)
    await plan(session, "Plan.")
    events = await pick(session, "behaviour")
    await plan(session, "Go on.")
    await session.close()
    assert (
        PlannerDepthChanged(depth="behaviour", in_effect="behaviour", default="behaviour") in events
    )
    assert prompts(launcher) == ["Go on."]


async def test_picking_no_depth_returns_to_the_roles_saying_which_it_is() -> None:
    session, _ = picking_session()
    await pick(session, "product")
    events = await pick(session, None)
    await session.close()
    assert PlannerDepthChanged(depth=None, in_effect="technical", default="technical") in events


def reported_depth(snapshot: Snapshot) -> tuple[PlannerDepth | None, PlannerDepth, PlannerDepth]:
    """The planner's depth as ``snapshot`` reports it: the pick, the depth in effect, and its
    role's."""
    return (
        snapshot.planner_depth,
        snapshot.planner_depth_in_effect,
        snapshot.planner_depth_default,
    )


async def test_the_snapshot_carries_the_depth_picked_the_one_in_effect_and_the_roles() -> None:
    session, _ = picking_session()
    unpicked = await snapshot_of(session)
    await pick(session, "product")
    picked = await snapshot_of(session)
    await session.close()
    assert reported_depth(unpicked) == (None, "technical", "technical")
    assert reported_depth(picked) == ("product", "product", "technical")


async def test_the_snapshot_carries_the_roles_depth_as_a_reset_reads_it_again() -> None:
    reread = planner_at("product")[PLANNER]
    session, _ = picking_session(planner_role=lambda: reread)
    await plan(session, "Plan.")
    await pick(session, "behaviour")
    before = await snapshot_of(session)
    await reset_events(session)
    after = await snapshot_of(session)
    await session.close()
    assert reported_depth(before) == ("behaviour", "behaviour", "technical")
    assert reported_depth(after) == ("behaviour", "behaviour", "product")


async def opened_after(
    record: SessionRecord, picks: tuple[PlannerDepth, ...]
) -> tuple[Snapshot, AgentLaunch]:
    """The snapshot of a host whose planner's role sets the technical depth, that makes
    ``picks`` and then opens ``record``, and how its planner is launched for the next turn."""
    session, launcher = picking_session(store=store_with(record), new_id=lambda: "new")
    for depth in picks:
        await pick(session, depth)
    events = await opened(session, ActivateSession(session=record.id))
    await plan(session, "Go on.")
    await session.close()
    return last_of(Snapshot, events), launcher.launches[-1]


async def test_an_opened_session_asks_at_its_saved_depth() -> None:
    snapshot, launch = await opened_after(saved("auth", planner_depth="product"), ())
    assert reported_depth(snapshot) == ("product", "product", "technical")
    assert launch.instructions.endswith(DEPTHS["product"])


async def test_an_opened_session_saved_without_a_depth_drops_the_depth_picked_before() -> None:
    snapshot, launch = await opened_after(saved("auth"), ("product",))
    assert reported_depth(snapshot) == (None, "technical", "technical")
    assert launch.instructions.endswith(DEPTHS["technical"])


async def test_a_saved_sessions_view_shows_its_saved_depth() -> None:
    store = stored()
    store.saved[0] = store.saved[0].model_copy(update={"planner_depth": "technical"})
    session = workspace(store)
    viewer = await viewing_events(session)
    await session.close()
    snapshot = snapshot_in(viewer)
    assert reported_depth(snapshot) == ("technical", "technical", "behaviour")


async def test_a_saved_sessions_view_shows_its_roles_depth_as_the_default() -> None:
    store = stored()
    store.saved[0] = store.saved[0].model_copy(update={"planner_depth": "technical"})
    session, _ = picking_session(planner_at("product"), store=store)
    viewer = await viewing_events(session)
    await session.close()
    snapshot = snapshot_in(viewer)
    assert reported_depth(snapshot) == ("technical", "technical", "product")


async def viewing_events(session: WorkspaceHost) -> list[Event]:
    """What a connection attaching to the saved session ``earlier`` of ``session`` reads."""
    connection = await joined(session, "viewer", read=True)
    await say(connection, "attach", Attach(workspace=WORKSPACE, session="earlier"))
    return await received(connection)


async def reset_events(session: WorkspaceHost) -> list[Event]:
    """The events from resetting the planner of ``session`` until the reset is accepted."""
    await send(session, ResetConversation(agent=PLANNER))
    return await events_until(session, of_type(CommandAccepted))


async def test_a_reset_keeps_the_depth_picked_and_publishes_it_after_the_reset() -> None:
    reread = planner_at("product")[PLANNER]
    session, launcher = picking_session(planner_role=lambda: reread)
    await plan(session, "Plan.")
    await pick(session, "behaviour")
    events = await reset_events(session)
    await plan(session, "Plan again.")
    await session.close()
    changed = PlannerDepthChanged(depth="behaviour", in_effect="behaviour", default="product")
    assert events[-3:] == [ConversationReset(agent=PLANNER), changed, events[-1]]
    assert launcher.launches[-1].instructions.endswith(DEPTHS["behaviour"])
    assert "changed your depth" not in launcher.launches[-1].prompt


async def test_a_reset_without_a_pick_publishes_the_depth_the_project_sets_now() -> None:
    reread = planner_at("product")[PLANNER]
    session, _ = picking_session(planner_role=lambda: reread)
    await plan(session, "Plan.")
    events = await reset_events(session)
    await session.close()
    assert PlannerDepthChanged(depth=None, in_effect="product", default="product") in events


@pytest.mark.parametrize(
    "options",
    [{"roles": planner_at("technical", enabled=False)}, {"owner": OWNER}],
    ids=["disabled planner", "read-only orbit"],
)
async def test_a_depth_is_picked_where_the_planners_settings_are_set(
    options: dict[str, Any],
) -> None:
    session, _ = picking_session(**options)
    await send(session, UpdateSettings(settings=Settings(model="haiku")))
    settings_outcome = (await events_until(session, of_type(CommandAccepted)))[-1]
    events = await pick(session, "product")
    await session.close()
    assert settings_outcome == events[-1] == CommandAccepted(command_id="command")
    assert PlannerDepthChanged(depth="product", in_effect="product", default="technical") in events


@pytest.mark.parametrize(
    "command", [SetPlannerDepth(depth="product"), UpdateSettings(settings=Settings())]
)
async def test_a_view_of_a_saved_session_refuses_a_depth_as_it_does_settings(
    command: Command,
) -> None:
    session = workspace(stored())
    viewer = await viewing(session, "viewer")
    await say(viewer, "pick", command)
    events = await received(viewer)
    await session.close()
    refusal = outcome(events)
    assert isinstance(refusal, CommandRefused) and refusal.code == NOT_ACTIVE


async def saved_after(picks: tuple[PlannerDepth, ...], prompted: bool = True) -> SessionRecord:
    """What a session at the behaviour depth saves after a prompt, if ``prompted``, then
    ``picks``."""
    store = FakeStore()
    session, _ = picking_session(ROLES, store=store)
    if prompted:
        await plan(session, "Plan.")
    for depth in picks:
        await pick(session, depth)
    await session.close()
    return store.last


async def prompt_restored(record: SessionRecord, picks: tuple[PlannerDepth, ...]) -> str:
    """What the first prompt of a new host that opens ``record`` and then makes ``picks`` is,
    after the note of its steps."""
    session, launcher = picking_session(ROLES, store=store_with(record), new_id=lambda: "new")
    await opened(session, ActivateSession(session=record.id))
    for depth in picks:
        await pick(session, depth)
    await plan(session, "Go on.")
    await session.close()
    return launcher.launches[-1].prompt.removeprefix(f"{steps_note(())}\n\n")


async def test_a_change_after_a_restore_is_heard_from_the_depth_last_heard() -> None:
    record = await saved_after(())
    prompt = await prompt_restored(record, ("product",))
    assert prompt == f"{word_depth_note('behaviour', 'product')}\n\nGo on."


async def test_a_change_back_after_a_restore_drops_the_saved_depth_note() -> None:
    record = await saved_after(("product",))
    prompt = await prompt_restored(record, ("behaviour",))
    assert record.planner_notes == (word_depth_note("behaviour", "product"),)
    assert prompt == "Go on."


async def test_a_change_after_a_restore_replaces_the_saved_depth_note_in_its_place() -> None:
    record = await saved_after(("product",))
    noted = record.model_copy(update={"planner_notes": ("First.", *record.planner_notes, "Last.")})
    prompt = await prompt_restored(noted, ("technical",))
    note = word_depth_note("behaviour", "technical")
    assert prompt == f"First.\n\n{note}\n\nLast.\n\nGo on."


def reword_depth_note(heard: PlannerDepth, depth: PlannerDepth) -> str:
    """The note of a change of the planner's depth from ``heard`` to ``depth``, worded otherwise
    than :func:`word_depth_note` does."""
    return f"Depth: {heard} to {depth}."


def reword_depth_notes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have every note of a change to the planner's depth worded otherwise from now on, as a
    rewording after a session was saved would."""
    monkeypatch.setattr("orbit.agent.domain.depth_notes.word_depth_note", reword_depth_note)
    monkeypatch.setattr("orbit.agent.domain.sessions.word_depth_note", reword_depth_note)


async def test_a_session_saves_its_pending_depth_note_marked_with_the_depth_last_heard() -> None:
    record = await saved_after(("product",))
    note = word_depth_note("behaviour", "product")
    assert record.planner_depth_notes == SavedDepthNotes(heard="behaviour", pending=note)


async def test_a_restored_session_saves_its_notes_and_what_its_planner_heard_as_restored() -> None:
    record = await noted_record(on_claude("saved-1"))
    store = store_with(record)
    session, _ = picking_session(ROLES, store=store, new_id=lambda: "new")
    await opened(session, ActivateSession(session=record.id))
    await pick(session, "product")
    await session.close()
    assert store.last.planner_notes == record.planner_notes
    assert store.last.planner_depth_notes == record.planner_depth_notes


@pytest.mark.parametrize(
    ("depth", "heard"),
    [("behaviour", "First.\n\nLast.\n\nGo on."), ("technical", None)],
    ids=["back to the depth heard", "to another depth"],
)
async def test_a_restored_depth_note_is_found_however_depth_notes_are_worded_now(
    monkeypatch: pytest.MonkeyPatch, depth: PlannerDepth, heard: str | None
) -> None:
    record = await noted_record(on_claude("saved-1"))
    reword_depth_notes(monkeypatch)
    prompt = await prompt_restored(record, (depth,))
    assert prompt == (heard or "First.\n\nDepth: behaviour to technical.\n\nLast.\n\nGo on.")


async def test_a_restored_session_never_prompted_is_told_no_depth_change() -> None:
    prompt = await prompt_restored(saved("auth"), ("product",))
    assert prompt == "Go on."


ON_KIRO = SavedConversation(runtime="kiro", handle="conversation-k")
"""A conversation saved from another runtime than the planner's role runs on, Claude."""

PICKED_AFTER = pytest.mark.parametrize(
    "depth", ["behaviour", "product", "technical"], ids=["the old one", "the same", "a third"]
)
"""Each depth picked after opening a session saved at product from behaviour."""


async def noted_record(conversation: SavedConversation | None) -> SessionRecord:
    """What a session at the behaviour depth saves after a prompt and a pick of product, with
    notes around its depth note and ``conversation``, if any, as the planner's."""
    record = await saved_after(("product",))
    conversations = {} if conversation is None else {PLANNER: conversation}
    notes = ("First.", *record.planner_notes, "Last.")
    return record.model_copy(update={"planner_notes": notes, "conversations": conversations})


async def prompt_fresh(record: SessionRecord, depth: PlannerDepth) -> str:
    """What the first prompt of a new host that opens ``record``, picks ``depth`` and, if its
    conversation is from another runtime, resets it, is, after the note of its steps."""
    store = store_with(record)
    session, launcher = picking_session(ROLES, store=store, new_id=lambda: "new")
    await opened(session, ActivateSession(session=record.id))
    await pick(session, depth)
    if record.conversations:
        await reset_events(session)
    await plan(session, "Go on.")
    await session.close()
    return launcher.launches[-1].prompt.removeprefix(f"{steps_note(())}\n\n")


@PICKED_AFTER
async def test_a_fresh_conversation_hears_the_saved_notes_but_no_depth_note(
    depth: PlannerDepth,
) -> None:
    prompt = await prompt_fresh(await noted_record(None), depth)
    assert prompt == "First.\n\nLast.\n\nGo on."


async def test_a_fresh_conversation_drops_the_saved_depth_note_however_they_are_worded_now(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = await noted_record(None)
    reword_depth_notes(monkeypatch)
    prompt = await prompt_fresh(record, "product")
    assert prompt == "First.\n\nLast.\n\nGo on."


@PICKED_AFTER
async def test_a_conversation_started_after_one_from_another_runtime_hears_no_depth_note(
    depth: PlannerDepth,
) -> None:
    prompt = await prompt_fresh(await noted_record(ON_KIRO), depth)
    assert "changed your depth" not in prompt
    assert prompt.endswith("Go on.")


async def test_a_conversation_from_another_runtime_saves_its_depth_note_as_it_was() -> None:
    record = await noted_record(ON_KIRO)
    store = store_with(record)
    session, _ = picking_session(ROLES, store=store, new_id=lambda: "new")
    await opened(session, ActivateSession(session=record.id))
    await pick(session, "technical")
    await session.close()
    assert store.last.planner_notes == record.planner_notes


async def resume_lost(call: Call) -> TurnEndReason:
    raise ResumeFailed("No conversation found with session ID: saved-1")


@pytest.mark.parametrize(
    ("depth", "heard"),
    [
        ("product", "And then."),
        ("technical", f"{word_depth_note('product', 'technical')}\n\nAnd then."),
    ],
    ids=["back to the depth in effect", "to another depth"],
)
async def test_a_conversation_started_as_the_saved_one_cannot_resume_hears_no_depth_note(
    depth: PlannerDepth, heard: str
) -> None:
    record = await noted_record(on_claude("saved-1"))
    session, launcher = picking_session(ROLES, store=store_with(record), new_id=lambda: "new")
    launcher.planner_turns = [resume_lost, chats, chats]
    await opened(session, ActivateSession(session=record.id))
    await plan(session, "Go on.")
    await pick(session, depth)
    await plan(session, "And then.")
    await session.close()
    assert prompts(launcher) == [f"{steps_note(())}\n\nFirst.\n\nLast.\n\nGo on.", heard]


async def test_a_conversation_that_cannot_resume_drops_the_depth_note_however_worded_now(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = await noted_record(on_claude("saved-1"))
    reword_depth_notes(monkeypatch)
    session, launcher = picking_session(ROLES, store=store_with(record), new_id=lambda: "new")
    launcher.planner_turns = [resume_lost, chats]
    await opened(session, ActivateSession(session=record.id))
    await plan(session, "Go on.")
    await session.close()
    assert prompts(launcher) == [f"{steps_note(())}\n\nFirst.\n\nLast.\n\nGo on."]
