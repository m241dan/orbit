"""The planner's seat: its turns, its conversation across switches and resets, and its close."""

import asyncio
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from dataclasses import dataclass, field

import pytest

from orbit.agent.api import ConfigError, Role
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.planner_seat import (
    NO_PLANNER_MESSAGE,
    NOTHING_TO_RESET,
    PLANNER_BUSY_RESET,
    ROLE_KEPT,
    PlannerSeat,
    SeatHooks,
    SeatLanes,
    SeatParts,
    TurnSource,
    WaitingTurn,
)
from orbit.agent.application.ports import PlannerRoleReader
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.autopilot import EndedTurn
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.roles import disabled_note
from orbit.agent.domain.runtimes import CLAUDE, Failure, not_running
from orbit.agent.domain.sessions import SavedConversation, runtime_changed_message
from orbit.agent.domain.uploads import AttachedPath
from orbit.agent.domain.usage_limits import RuntimeStop
from orbit.protocol import (
    BUSY,
    EXPERIMENTER,
    INVALID,
    NOT_CONFIGURED,
    PLANNER,
    STORAGE_FAILED,
    AgentExited,
    BusyChanged,
    ConversationReset,
    ErrorOccurred,
    Event,
    Notice,
    Settings,
    TurnEndReason,
    TurnFinished,
)
from orbit.tracing import current_span
from tests.agent_fakes import (
    ROLES,
    ScriptedLauncher,
    agents_for,
    chats,
    gated_planner,
    hangs,
    proposes_two,
)
from tests.session_builders import on_claude
from tests.waiting import eventually

HALTED_MESSAGE = "The session is halted."
LIMIT = "You've hit your session limit · resets 6pm (UTC)"

EXITED = AgentExited(agent_id="agent-1", reason="finished")


@dataclass
class Seated:
    """A seat, the events it publishes, and what it asked of its session, the turns it said
    ``ended`` among them; each save in turn first does the first of ``saving`` left, as a switch
    from another connection may."""

    seat: PlannerSeat
    events: asyncio.Queue[Event]
    launcher: ScriptedLauncher
    desk: AgentDesk | None = None
    calls: list[str] = field(default_factory=list)
    saving: list[Callable[[], None]] = field(default_factory=list)
    ended: list[EndedTurn] = field(default_factory=list)

    def published(self) -> list[Event]:
        """The events published since last asked."""
        events: list[Event] = []
        while not self.events.empty():
            events.append(self.events.get_nowait())
        return events

    async def turn_ended(self) -> None:
        """Wait for the planner's turn, and the report of its end, to finish."""
        turn = self.seat.turn
        assert turn is not None
        await asyncio.wait({turn})
        await asyncio.sleep(0)


@dataclass(frozen=True)
class Exits:
    """How the first agents' exits go as they're published: the first ``replacing`` replace the
    seat's planner, as a switch or reset does, and the first ``failed`` then fail to be
    published."""

    replacing: int = 0
    failed: int = 0


QUIET_EXITS = Exits()
"""Exits that all go as they should."""


def seated(
    roles: Mapping[str, Role] | None = ROLES,
    planner_role: PlannerRoleReader | None = None,
    halts: bool = False,
    exits: Exits = QUIET_EXITS,
    role: str = PLANNER,
) -> Seated:
    """The seat of the planner, or the conversational ``role``, with agents in ``roles``, or none
    if None, whose planner role reads again with ``planner_role``, whose session halts as it's
    saved if ``halts``, and whose first agents' exits go as ``exits`` says."""
    events: asyncio.Queue[Event] = asyncio.Queue()
    agents, launcher = agents_for(roles=roles or {}, planner_role=planner_role)
    replacing, failed = exits.replacing, exits.failed

    async def publish(event: Event) -> None:
        nonlocal failed, replacing
        if isinstance(event, AgentExited) and replacing:
            replacing -= 1
            seat.replace(None)
        if isinstance(event, AgentExited) and failed:
            failed -= 1
            raise RuntimeError(f"Publishing {event.agent_id}'s exit failed.")
        await events.put(event)

    desk = AgentDesk(agents, publish) if roles is not None else None
    calls: list[str] = []
    saving: list[Callable[[], None]] = []

    halted = False

    async def save() -> None:
        nonlocal halted
        calls.append("save")
        if saving:
            saving.pop(0)()
        halted = halts

    def check() -> None:
        if halted:
            raise Refused(STORAGE_FAILED, HALTED_MESSAGE)

    ended: list[EndedTurn] = []

    async def end(turn: EndedTurn) -> None:
        calls.append("ended")
        ended.append(turn)

    hooks = SeatHooks(save, lambda: calls.append("use"), lambda: (), check, ended=end)
    seat = PlannerSeat(SeatParts(desk, Tasks(TaskBoard(), events.put), events, hooks), role)
    return Seated(seat, events, launcher, desk, calls, saving, ended)


async def answered(seated: Seated) -> list[Event]:
    """The events of a turn of the planner on a prompt, which plays ``chats``."""
    seated.launcher.planner_turns = [chats]
    await seated.seat.submit("Plan.", Settings())
    await seated.turn_ended()
    return seated.published()


async def test_submitting_without_a_planner_is_refused_and_frees_the_prompt() -> None:
    seated_ = seated(roles=None)
    with pytest.raises(Refused) as refused:
        await seated_.seat.submit("Plan.", Settings())
    assert (refused.value.code, str(refused.value)) == (NOT_CONFIGURED, NO_PLANNER_MESSAGE)
    assert seated_.published() == [BusyChanged(busy=False, lane="planner")]
    assert seated_.calls == []


async def test_a_planner_role_is_needed_too() -> None:
    seated_ = seated(roles={"coder": ROLES["coder"]})
    with pytest.raises(Refused, match=NO_PLANNER_MESSAGE):
        await seated_.seat.submit("Plan.", Settings())


async def test_a_turn_marks_the_session_used_and_saves_before_and_after() -> None:
    seated_ = seated()
    events = await answered(seated_)
    assert seated_.calls == ["use", "save", "save", "ended"]
    assert events[0] == BusyChanged(busy=True, lane="planner")
    assert isinstance(events[-2], TurnFinished)
    assert events[-1] == BusyChanged(busy=False, lane="planner")


async def test_a_submit_whose_save_halts_the_session_is_refused_and_starts_no_turn() -> None:
    seated_ = seated(halts=True)
    seated_.launcher.planner_turns = [chats]
    with pytest.raises(Refused) as refused:
        await seated_.seat.submit("Plan.", Settings())
    assert (refused.value.code, str(refused.value)) == (STORAGE_FAILED, HALTED_MESSAGE)
    assert seated_.seat.turn is None
    assert seated_.launcher.launches == []


async def test_the_conversation_is_known_once_a_turn_starts_it() -> None:
    seated_ = seated()
    assert seated_.seat.conversation is None
    await answered(seated_)
    assert seated_.seat.conversation == on_claude("conversation-agent-1")


async def test_a_turn_runs_until_cancelled() -> None:
    seated_ = seated()
    seated_.launcher.planner_turns = [hangs]
    await seated_.seat.submit("Plan.", Settings())
    assert seated_.seat.running
    seated_.seat.cancel()
    await seated_.turn_ended()
    assert not seated_.seat.running


async def test_stopping_the_turn_waits_for_it_to_end() -> None:
    seated_ = seated()
    seated_.launcher.planner_turns = [hangs]
    await seated_.seat.submit("Plan.", Settings())
    await eventually(lambda: seated_.launcher.launches, poll=0)
    await seated_.seat.stop_turn()
    turn = seated_.seat.turn
    assert turn is not None and turn.done()


async def test_a_replaced_planner_is_closed_only_once_the_retired_are() -> None:
    seated_ = seated()
    await answered(seated_)
    seated_.seat.replace(None)
    assert seated_.published() == []
    await seated_.seat.close_retired()
    assert seated_.published() == [EXITED]
    assert seated_.seat.conversation is None


async def test_a_retired_planner_failing_to_close_leaves_none_of_the_others_open() -> None:
    seated_ = seated(exits=Exits(failed=1))
    await answered(seated_)
    seated_.seat.replace(None)
    await answered(seated_)
    seated_.seat.replace(None)
    with pytest.raises(RuntimeError, match="Publishing agent-2's exit failed"):
        await seated_.seat.close_retired()
    assert seated_.published() == [EXITED]


async def test_a_planner_retired_while_the_retired_close_is_closed_too() -> None:
    seated_ = seated(exits=Exits(replacing=1))
    await answered(seated_)
    seated_.seat.replace(None)
    await answered(seated_)
    await seated_.seat.close_retired()
    assert seated_.published() == [EXITED, AgentExited(agent_id="agent-2", reason="finished")]


async def test_a_retired_planner_failing_to_close_leaves_none_retired_meanwhile_open() -> None:
    seated_ = seated(exits=Exits(replacing=1, failed=1))
    await answered(seated_)
    seated_.seat.replace(None)
    await answered(seated_)
    with pytest.raises(RuntimeError, match="Publishing agent-1's exit failed"):
        await seated_.seat.close_retired()
    assert seated_.published() == [AgentExited(agent_id="agent-2", reason="finished")]


async def test_a_replacing_planner_carries_on_the_conversation_given() -> None:
    seated_ = seated()
    seated_.seat.replace(on_claude("conversation-x"))
    assert seated_.seat.conversation == on_claude("conversation-x")
    await answered(seated_)
    assert seated_.launcher.resumed == ["conversation-x"]


async def test_without_a_planner_the_conversation_given_is_kept_to_save() -> None:
    seated_ = seated(roles=None)
    seated_.seat.replace(on_claude("conversation-x"))
    assert seated_.seat.conversation == on_claude("conversation-x")
    seated_.seat.replace(None)
    assert seated_.seat.conversation is None


ON_KIRO = SavedConversation(runtime="kiro", handle="conversation-k")
"""A conversation saved from another runtime than the planner's role runs on, Claude."""


async def test_a_conversation_from_another_runtime_is_kept_to_save_but_not_carried_on() -> None:
    seated_ = seated()
    seated_.seat.replace(ON_KIRO)
    assert seated_.seat.conversation == ON_KIRO
    seated_.seat.replace(None)
    assert seated_.seat.conversation is None


async def test_a_conversation_from_another_runtime_refuses_turns_and_frees_the_prompt() -> None:
    seated_ = seated()
    seated_.seat.replace(ON_KIRO)
    with pytest.raises(Refused) as refused:
        await seated_.seat.submit("Plan.", Settings())
    message = runtime_changed_message(PLANNER, "kiro", "claude")
    assert (refused.value.code, str(refused.value)) == (INVALID, message)
    assert seated_.published() == [BusyChanged(busy=False, lane="planner")]
    assert (seated_.calls, seated_.launcher.launches, seated_.seat.turn) == ([], [], None)


async def test_a_planner_disabled_as_a_submit_saves_refuses_it() -> None:
    seated_ = seated()
    desk = seated_.desk
    assert desk is not None

    def disable() -> None:
        desk.use_role(PLANNER, ROLES[PLANNER].model_copy(update={"enabled": False}))
        seated_.seat.replace(None)

    seated_.saving.append(disable)
    seated_.launcher.planner_turns = [chats]
    with pytest.raises(Refused) as refused:
        await seated_.seat.submit("Plan.", Settings())
    assert (refused.value.code, str(refused.value)) == (NOT_CONFIGURED, disabled_note(PLANNER))
    assert seated_.published() == [BusyChanged(busy=False, lane="planner")]
    assert (seated_.launcher.launches, seated_.seat.turn) == ([], None)


async def test_a_conversation_from_another_runtime_opened_as_a_submit_saves_refuses_it() -> None:
    seated_ = seated()
    seated_.saving.append(lambda: seated_.seat.replace(ON_KIRO))
    seated_.launcher.planner_turns = [chats]
    with pytest.raises(Refused) as refused:
        await seated_.seat.submit("Plan.", Settings())
    message = runtime_changed_message(PLANNER, "kiro", "claude")
    assert (refused.value.code, str(refused.value)) == (INVALID, message)
    assert seated_.published() == [BusyChanged(busy=False, lane="planner")]
    assert (seated_.launcher.launches, seated_.seat.turn) == ([], None)


async def test_resetting_a_conversation_from_another_runtime_lets_the_next_turn_start_one() -> None:
    seated_ = seated()
    seated_.seat.replace(ON_KIRO)
    await seated_.seat.reset()
    assert seated_.published() == [ConversationReset(agent=PLANNER)]
    assert seated_.calls == ["save"]
    assert seated_.seat.conversation is None
    await answered(seated_)
    assert seated_.launcher.resumed == [None]
    assert seated_.seat.conversation == on_claude("conversation-agent-1")


async def test_a_reset_drops_a_waiting_carry_on_but_starts_a_delivered_message() -> None:
    seated_ = seated()
    seated_.seat.replace(ON_KIRO)
    seated_.launcher.planner_turns = [chats, chats]
    seated_.seat.carry_on("Carry on.")
    seated_.seat.deliver("The reply.", current_span())
    await seated_.seat.reset()
    await seated_.turn_ended()
    [launch] = seated_.launcher.launches
    assert launch.prompt.endswith("The reply.")
    assert "Carry on." not in launch.prompt
    assert not seated_.seat.running


async def test_a_reset_starts_the_turns_in_its_line_but_a_carry_on_in_their_places() -> None:
    seated_ = seated()
    seated_.seat.replace(ON_KIRO)
    seated_.launcher.planner_turns = [chats, chats]
    positions: list[int] = []
    answers: list[TurnEndReason] = []

    async def answer(reason: TurnEndReason, reply: str, interruption: str | None) -> None:
        answers.append(reason)

    span = current_span()
    seated_.seat.carry_on("Carry on.")
    seated_.seat.wait(
        WaitingTurn(
            "Check X",
            Settings(),
            lambda: nullcontext(span),
            answered=answer,
            placed=positions.append,
            source="consultation",
        )
    )
    await seated_.seat.reset()
    await seated_.turn_ended()
    [launch] = seated_.launcher.launches
    assert launch.prompt.endswith("Check X")
    assert "Carry on." not in launch.prompt
    assert positions[-1] == 1
    assert answers == ["completed"]


@dataclass
class Sharing:
    """The planner's seat and an experimenter's sharing its lane, the planner's every save
    waiting for ``saved`` once it sets ``saving``, and the turns the planner said ``ended``."""

    planner: PlannerSeat
    experimenter: PlannerSeat
    launcher: ScriptedLauncher
    saving: asyncio.Event = field(default_factory=asyncio.Event)
    saved: asyncio.Event = field(default_factory=asyncio.Event)
    ended: list[EndedTurn] = field(default_factory=list)


def sharing() -> Sharing:
    """The seats of the planner and an experimenter in its lane, the lane's freeing advancing
    the planner's, as its session's lanes do."""
    roles = {**ROLES, EXPERIMENTER: ROLES[PLANNER]}
    agents, launcher = agents_for(roles=roles)
    events: asyncio.Queue[Event] = asyncio.Queue()
    desk = AgentDesk(agents, events.put)
    lanes = SeatLanes(events.put_nowait, lambda lane: shared.planner.advance())

    async def save() -> None:
        shared.saving.set()
        await shared.saved.wait()

    async def end(turn: EndedTurn) -> None:
        shared.ended.append(turn)

    async def unsaved() -> None:
        pass

    def unused() -> None:
        pass

    planner_hooks = SeatHooks(save, unused, lambda: (), unused, ended=end)
    experimenter_hooks = SeatHooks(unsaved, unused, lambda: (), unused)
    tasks = Tasks(TaskBoard(), events.put)
    planner = PlannerSeat(SeatParts(desk, tasks, events, planner_hooks, lanes))
    experimenter = PlannerSeat(
        SeatParts(desk, tasks, events, experimenter_hooks, lanes), EXPERIMENTER
    )
    shared = Sharing(planner, experimenter, launcher)
    return shared


async def test_a_carry_on_waiting_isnt_started_by_the_lane_freeing_as_a_reset_saves() -> None:
    shared = sharing()
    shared.planner.replace(ON_KIRO)
    gate = asyncio.Event()
    shared.launcher.planner_turns = [gated_planner(gate), chats]  # The second if it carried on.
    await shared.experimenter.submit("Try X.", Settings())
    shared.planner.carry_on("Carry on.")
    resetting = asyncio.create_task(shared.planner.reset())
    await asyncio.wait_for(shared.saving.wait(), timeout=5)
    gate.set()
    experimenting = shared.experimenter.turn
    assert experimenting is not None
    await asyncio.wait({experimenting})
    await asyncio.sleep(0)
    shared.saved.set()
    await asyncio.wait_for(resetting, timeout=5)
    assert shared.planner.turn is None
    assert not any("Carry on." in launch.prompt for launch in shared.launcher.launches)
    assert shared.ended == []


async def test_dropping_carry_ons_keeps_the_other_waiting_turns_in_order() -> None:
    seated_ = seated()
    gate = asyncio.Event()
    seated_.launcher.planner_turns = [gated_planner(gate), chats, chats]
    await seated_.seat.submit("Plan.", Settings())
    span = current_span()
    waiting: tuple[tuple[str, TurnSource], ...] = (
        ("Check X", "consultation"),
        ("Carry on.", "carry_on"),
        ("Check Y", "consultation"),
        ("Carry on again.", "carry_on"),
    )
    for text, source in waiting:
        seated_.seat.wait(WaitingTurn(text, Settings(), lambda: nullcontext(span), source=source))
    assert seated_.seat.drop_carry_ons()
    assert not seated_.seat.drop_carry_ons()
    gate.set()
    for _ in range(3):
        await seated_.turn_ended()
        seated_.seat.advance()  # As its session's lanes do, once the lane is free.
    assert [launch.prompt.rsplit("\n", 1)[-1] for launch in seated_.launcher.launches] == [
        "Plan.",
        "Check X",
        "Check Y",
    ]
    assert not seated_.seat.running


@dataclass
class Attaching:
    """What stores a message's one file, as text at ``path``, noting whether it was
    ``discarded``."""

    path: str
    discarded: bool = False

    async def store(self) -> tuple[AttachedPath, ...]:
        return (AttachedPath(self.path, "text"),)

    async def discard(self) -> None:
        self.discarded = True


async def test_messages_waiting_in_line_each_keep_the_files_stored_for_them() -> None:
    seated_ = seated()
    gate = asyncio.Event()
    seated_.launcher.planner_turns = [gated_planner(gate), chats, chats, chats]
    await seated_.seat.submit("Plan.", Settings())
    span = current_span()
    seated_.seat.wait(WaitingTurn("Check X", Settings(), lambda: nullcontext(span)))
    second, third = Attaching(".orbit/uploads/a.md"), Attaching(".orbit/uploads/b.md")
    await seated_.seat.submit("Second.", Settings(), second)
    await seated_.seat.submit("Third.", Settings(), third)
    gate.set()
    for _ in range(3):
        await seated_.turn_ended()
        seated_.seat.advance()  # As its session's lanes do, once the lane is free.
    await seated_.turn_ended()
    prompts = [launch.prompt for launch in seated_.launcher.launches]
    assert prompts[2:] == [
        "Attached: .orbit/uploads/a.md (text)\n\nSecond.",
        "Attached: .orbit/uploads/b.md (text)\n\nThird.",
    ]
    assert not (second.discarded or third.discarded)


async def test_a_message_started_at_once_keeps_the_files_stored_for_it() -> None:
    seated_ = seated()
    seated_.launcher.planner_turns = [chats]
    files = Attaching(".orbit/uploads/a.md")
    await seated_.seat.submit("Plan.", Settings(), files)
    await seated_.turn_ended()
    assert seated_.launcher.launches[0].prompt.startswith("Attached: .orbit/uploads/a.md (text)")
    assert not files.discarded


async def test_a_planner_switched_away_as_a_submit_saves_has_its_stored_files_discarded() -> None:
    seated_ = seated()
    seated_.saving.append(lambda: seated_.seat.replace(ON_KIRO))
    files = Attaching(".orbit/uploads/a.md")
    with pytest.raises(Refused) as refused:
        await seated_.seat.submit("Plan.", Settings(), files)
    message = runtime_changed_message(PLANNER, "kiro", "claude")
    assert (refused.value.code, str(refused.value)) == (INVALID, message)
    assert files.discarded
    assert (seated_.launcher.launches, seated_.seat.turn) == ([], None)


async def test_a_reset_ends_the_conversation_and_saves() -> None:
    seated_ = seated()
    await answered(seated_)
    seated_.calls.clear()
    await seated_.seat.reset()
    assert seated_.published() == [EXITED, ConversationReset(agent=PLANNER)]
    assert seated_.calls == ["save"]
    assert seated_.seat.conversation is None


async def test_a_reset_needs_a_planner() -> None:
    seated_ = seated(roles=None)
    with pytest.raises(Refused) as refused:
        await seated_.seat.reset()
    assert (refused.value.code, str(refused.value)) == (NOT_CONFIGURED, NO_PLANNER_MESSAGE)
    assert seated_.published() == []


async def test_a_reset_is_refused_while_the_planner_answers() -> None:
    seated_ = seated()
    seated_.launcher.planner_turns = [hangs]
    await seated_.seat.submit("Plan.", Settings())
    seated_.published()
    with pytest.raises(Refused) as refused:
        await seated_.seat.reset()
    assert (refused.value.code, str(refused.value)) == (BUSY, PLANNER_BUSY_RESET)
    assert seated_.published() == []
    await seated_.seat.stop_turn()


async def test_a_reset_before_the_first_turn_has_nothing_to_reset() -> None:
    seated_ = seated()
    await seated_.seat.reset()
    assert seated_.published() == [Notice(message=NOTHING_TO_RESET)]


async def test_a_reset_with_an_invalid_config_keeps_the_role_and_says_why() -> None:
    seated_ = seated(planner_role=lambda: ConfigError("bad tools"))
    await answered(seated_)
    await seated_.seat.reset()
    assert seated_.published() == [
        ErrorOccurred(code=INVALID, message=f"{ROLE_KEPT}: bad tools"),
        EXITED,
        ConversationReset(agent=PLANNER),
    ]


async def test_a_reset_onto_a_runtime_without_a_launcher_keeps_the_role() -> None:
    on_kiro = ROLES[PLANNER].model_copy(update={"runtime": "kiro"})
    seated_ = seated(planner_role=lambda: on_kiro)
    await answered(seated_)
    await seated_.seat.reset()
    assert seated_.published() == [
        ErrorOccurred(code=INVALID, message=f"{ROLE_KEPT}: {not_running('kiro')}"),
        EXITED,
        ConversationReset(agent=PLANNER),
    ]
    assert await answered(seated_)


async def test_a_reset_onto_a_runtime_with_a_launcher_adopts_the_role() -> None:
    renamed = ROLES[PLANNER].model_copy(update={"instructions": "Plan anew."})
    seated_ = seated(planner_role=lambda: renamed)
    await answered(seated_)
    await seated_.seat.reset()
    assert seated_.published() == [EXITED, ConversationReset(agent=PLANNER)]
    assert seated_.desk is not None
    assert seated_.desk.agents.roles[PLANNER] == renamed


async def test_closing_ends_the_planners_conversation() -> None:
    seated_ = seated()
    await answered(seated_)
    await seated_.seat.close()
    assert seated_.published() == [EXITED]


async def test_closing_without_a_planner_does_nothing() -> None:
    seated_ = seated(roles=None)
    await seated_.seat.close()
    assert seated_.published() == []


ARCHITECT = "architect"
ARCHITECTS = {**ROLES, ARCHITECT: ROLES[PLANNER].model_copy(update={"lane": "design"})}
"""The roles, with an architect in conversation, answering in its own lane."""


def test_a_seat_runs_its_turns_in_its_roles_lane_or_the_planners_without_one() -> None:
    assert seated(ARCHITECTS, role=ARCHITECT).seat.lane == "design"
    assert seated(roles=None).seat.lane == "planner"


async def test_another_roles_seat_answers_in_its_lane_and_names_itself() -> None:
    seated_ = seated(ARCHITECTS, role=ARCHITECT)
    seated_.launcher.planner_turns = [hangs]
    await seated_.seat.submit("Design.", Settings())
    assert seated_.published()[0] == BusyChanged(busy=True, lane="design")
    with pytest.raises(Refused, match="The architect is already answering"):
        await seated_.seat.submit("More.", Settings())
    with pytest.raises(Refused, match="The architect is answering; press ctrl"):
        await seated_.seat.reset()
    await seated_.seat.stop_turn()


async def test_another_roles_seat_has_nothing_to_reset_before_its_first_turn() -> None:
    seated_ = seated(ARCHITECTS, role=ARCHITECT)
    await seated_.seat.reset()
    assert seated_.published() == [Notice(message="The architect has no conversation to reset.")]


async def test_resetting_another_roles_seat_keeps_its_role_as_it_is() -> None:
    seated_ = seated(ARCHITECTS, planner_role=lambda: ConfigError("bad tools"), role=ARCHITECT)
    await answered(seated_)
    await seated_.seat.reset()
    assert seated_.published() == [EXITED, ConversationReset(agent=ARCHITECT)]


async def test_a_disabled_roles_seat_refuses_its_work_naming_it() -> None:
    muted = ROLES[PLANNER].model_copy(update={"lane": "design", "enabled": False})
    seated_ = seated({**ROLES, ARCHITECT: muted}, role=ARCHITECT)
    with pytest.raises(Refused, match="architect is disabled in this project's configuration"):
        await seated_.seat.submit("Design.", Settings())
    assert seated_.published() == [BusyChanged(busy=False, lane="design")]


async def test_a_message_delivered_to_an_idle_seat_starts_a_turn_on_its_roles_settings() -> None:
    seated_ = seated()
    seated_.launcher.planner_turns = [chats]
    seated_.seat.deliver("The reply.", current_span())
    await seated_.turn_ended()
    [launch] = seated_.launcher.launches
    assert launch.prompt.endswith("The reply.")
    assert launch.settings.effort is None


async def test_a_turn_answering_a_message_says_once_saved_how_it_ended_and_what_it_proposed() -> (
    None
):
    seated_ = seated()
    seated_.launcher.planner_turns = [proposes_two]
    await seated_.seat.submit("Plan.", Settings())
    await seated_.turn_ended()
    assert seated_.ended == [EndedTurn(PLANNER, "completed", ("1", "2"), runtime=CLAUDE)]


async def test_a_message_waiting_its_turn_says_how_its_turn_ended() -> None:
    seated_ = seated()
    gate = asyncio.Event()
    seated_.launcher.planner_turns = [gated_planner(gate), proposes_two]
    seated_.seat.deliver("The reply.", current_span())
    await seated_.seat.submit("Plan.", Settings())
    gate.set()
    await seated_.turn_ended()
    seated_.seat.advance()  # As its session's lanes do, once the lane is free.
    await seated_.turn_ended()
    hearing, waited = (
        EndedTurn(PLANNER, "completed", (), runtime=CLAUDE),
        EndedTurn(PLANNER, "completed", ("1", "2"), runtime=CLAUDE),
    )
    assert seated_.ended == [hearing, waited]


async def test_a_turn_hearing_delivered_messages_says_how_it_ended_and_what_it_proposed() -> None:
    seated_ = seated()
    seated_.launcher.planner_turns = [proposes_two]
    seated_.seat.deliver("The reply.", current_span())
    await seated_.turn_ended()
    assert seated_.ended == [EndedTurn(PLANNER, "completed", ("1", "2"), runtime=CLAUDE)]


async def test_a_turn_answering_a_consultation_says_nothing_of_its_end() -> None:
    seated_ = seated()
    seated_.launcher.planner_turns = [proposes_two]
    span = current_span()
    seated_.seat.wait(WaitingTurn("Check X", Settings(), lambda: nullcontext(span)))
    await seated_.turn_ended()
    assert seated_.ended == []


async def test_a_turn_carrying_on_hears_its_note_and_says_how_it_ended() -> None:
    seated_ = seated()
    seated_.launcher.planner_turns = [proposes_two]
    seated_.seat.carry_on("Carry on.")
    await seated_.turn_ended()
    [launch] = seated_.launcher.launches
    assert launch.prompt.endswith("Carry on.")
    assert seated_.ended == [EndedTurn(PLANNER, "completed", ("1", "2"), runtime=CLAUDE)]


async def test_a_turn_cut_off_by_the_usage_limit_says_so_with_its_error() -> None:
    seated_ = seated()
    seated_.launcher.planner_turns = [chats]
    seated_.launcher.planner_errors = [LIMIT]
    await seated_.seat.submit("Plan.", Settings())
    await seated_.turn_ended()
    stop = RuntimeStop(CLAUDE, Failure("usage_limit"), "Claude")
    assert seated_.ended == [EndedTurn(PLANNER, "error", (), stop, LIMIT, CLAUDE)]


async def test_a_carry_on_waiting_in_the_line_is_pending_until_the_line_is_dropped() -> None:
    seated_ = seated()
    gate = asyncio.Event()
    seated_.launcher.planner_turns = [gated_planner(gate)]
    await seated_.seat.submit("Plan.", Settings())
    assert not seated_.seat.carrying_on
    seated_.seat.carry_on("Carry on.")
    assert seated_.seat.carrying_on
    seated_.seat.drop_waiting()
    assert not seated_.seat.carrying_on
    gate.set()
    await seated_.turn_ended()


async def test_a_carry_on_turn_is_pending_while_it_runs() -> None:
    seated_ = seated()
    gate = asyncio.Event()
    seated_.launcher.planner_turns = [gated_planner(gate)]
    seated_.seat.carry_on("Carry on.")
    assert seated_.seat.running and seated_.seat.carrying_on
    gate.set()
    await seated_.turn_ended()
    assert not seated_.seat.carrying_on
