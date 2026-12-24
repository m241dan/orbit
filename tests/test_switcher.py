import asyncio
from datetime import UTC, datetime
from itertools import count

import pytest

from orbit.agent.application.conversation_seats import ConversationSeats
from orbit.agent.application.keeper import NewSessions, SessionKeeper
from orbit.agent.application.outbox import Shown
from orbit.agent.application.settings import SessionSettings
from orbit.agent.application.switcher import SessionSwitcher, SwitchParts
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.tool_call_approvals import ToolCall, ToolCallApprovals
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.domain.activity import TASKS_RUNNING, Activity
from orbit.agent.domain.autopilot import NO_AUTO
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.reviews import LaneSnapshot, PlannerSnapshot
from orbit.agent.domain.sessions import (
    SavedAutopilot,
    SavedParked,
    SavedWaiting,
    SessionRecord,
    load_autopilot,
)
from orbit.protocol import (
    BUSY,
    PLANNER,
    ActivateSession,
    Catalog,
    DeleteSession,
    Event,
    NewSession,
    RenameSession,
    SessionSummary,
    Settings,
    Snapshot,
    TaskSpec,
    TaskState,
    ToolCallDecided,
    Usage,
    WorkspaceEntry,
)
from tests.agent_fakes import (
    FakeAutoHolder,
    FakeHalt,
    FakeStore,
    Ticks,
    beside_for,
    desk_for,
    seat_hooks_for,
    stepless,
)
from tests.connection_helpers import emptied
from tests.session_builders import on_claude
from tests.waiting import eventually

EARLIER = datetime(2026, 10, 15, 9, 0, tzinfo=UTC)
REVIEWS = LaneSnapshot(planner=PlannerSnapshot(paused=True))


class Held:
    def __init__(self, settings: Settings) -> None:
        self.owned = SessionSettings(settings)
        self.activity = Activity()
        self.switches: list[bool] = []
        self.snapshots: list[datetime | None] = []
        self.catalogs: list[tuple[SessionSummary, ...]] = []
        self.decided: list[Event] = []
        self.tool_calls = ToolCallApprovals(self.decided.append, nothing)
        self.autopilot = FakeAutoHolder()

    @property
    def settings(self) -> Settings:
        return self.owned.current

    async def snapshot(self, last_active: datetime | None) -> Shown:
        self.snapshots.append(last_active)
        snapshot = Snapshot(
            session=SessionSummary(id="snapshot", name="snapshot"),
            settings=self.settings,
            model_choices=(),
            busy={},
            tasks=(),
            steps=(),
            review=None,
            agents=(),
        )
        return Shown(snapshot)

    def entry(self, sessions: tuple[SessionSummary, ...]) -> WorkspaceEntry:
        self.catalogs.append(sessions)
        return WorkspaceEntry(id="workspace", label="workspace", sessions=sessions)


def in_catalog(entry: WorkspaceEntry) -> Catalog:
    return Catalog(workspaces=(entry,), agents=(), triggers=(), lanes=())


async def nothing() -> None:
    return None


def switcher_for(
    store: FakeStore,
    held: Held,
    *,
    picking: bool = False,
    pinned: tuple[str, ...] = (),
) -> tuple[SessionSwitcher, asyncio.Queue[Event], Tasks]:
    """A switcher of a session saved in ``store``, with a work lane that runs nothing."""
    events: asyncio.Queue[Event] = asyncio.Queue()
    ids = (f"session-{n}" for n in count(1))
    keeper = SessionKeeper(store, events.put, FakeHalt(), NewSessions(Ticks(), lambda: next(ids)))
    tasks = Tasks(TaskBoard(), events.put)
    desk = desk_for(events.put)
    seats = ConversationSeats(desk, tasks, events, seat_hooks_for(use=keeper.use))
    work = WorkLane(desk, tasks, stepless(tasks), beside_for(desk, tasks))
    parts = SwitchParts(
        keeper,
        tasks,
        seats,
        None,
        work,
        lambda: held.activity,
        held.snapshot,
        held.entry,
        lambda entry: events.put(in_catalog(entry)),
        held.switches.append,
        held.tool_calls,
        held.autopilot,
    )
    held.owned = SessionSettings(held.owned.given, pinned)
    return SessionSwitcher(parts, held.owned, events, picking), events, tasks


def saved(**fields: object) -> SessionRecord:
    record = SessionRecord(id="auth", name="auth", created=EARLIER, last_active=EARLIER)
    return record.model_copy(update=fields)


async def test_switching_is_refused_while_tasks_run() -> None:
    held = Held(Settings())
    held.activity = Activity(tasks=True)
    switcher, events, _ = switcher_for(FakeStore(), held)
    with pytest.raises(Refused) as refused:
        await switcher.activate(NewSession(name="other"))
    assert (refused.value.code, str(refused.value)) == (BUSY, TASKS_RUNNING)
    assert emptied(events) == []


async def test_activating_the_open_session_does_nothing() -> None:
    held = Held(Settings())
    switcher, events, _ = switcher_for(FakeStore(), held)
    await switcher.activate(ActivateSession(session="session-1"))
    assert emptied(events) == []
    assert held.switches == []


async def test_a_switch_says_a_session_left_unsaved_isnt_kept() -> None:
    held = Held(Settings())
    switcher, _, _ = switcher_for(FakeStore(), held)
    await switcher.activate(NewSession(name="other"))
    assert held.switches == [False]


async def test_a_switch_says_a_saved_session_left_is_kept() -> None:
    held = Held(Settings())
    switcher, _, tasks = switcher_for(FakeStore(), held)
    await tasks.change(lambda board: board.add(TaskSpec(prompt="Add a flag.")))
    await switcher.save()
    await switcher.activate(NewSession(name="other"))
    assert held.switches == [True]


async def test_a_switch_while_picking_says_the_session_left_isnt_kept() -> None:
    held = Held(Settings())
    switcher, _, tasks = switcher_for(FakeStore(), held, picking=True)
    await tasks.change(lambda board: board.add(TaskSpec(prompt="Add a flag.")))
    await switcher.save()
    await switcher.activate(NewSession(name="other"))
    assert held.switches == [False]


async def test_a_switch_publishes_only_a_catalog_then_a_snapshot() -> None:
    held = Held(Settings())
    switcher, events, _ = switcher_for(FakeStore(), held)
    await switcher.activate(NewSession(name="other"))
    kinds = [type(e) for e in emptied(events)]
    assert kinds == [Catalog, Snapshot]
    assert held.snapshots == [None]


async def test_the_catalog_after_a_new_session_lists_it_before_the_saved_ones() -> None:
    store = FakeStore()
    store.saved = [saved()]
    held = Held(Settings())
    switcher, _, _ = switcher_for(store, held)
    await switcher.activate(NewSession(name="other"))
    [sessions] = held.catalogs
    assert [(s.name, s.current) for s in sessions] == [("other", True), ("auth", False)]


async def test_the_catalog_after_opening_a_session_lists_it_as_saved() -> None:
    store = FakeStore()
    store.saved = [saved()]
    held = Held(Settings())
    switcher, _, _ = switcher_for(store, held)
    await switcher.activate(ActivateSession(session="auth"))
    [sessions] = held.catalogs
    assert [(s.name, s.current, s.last_active) for s in sessions] == [("auth", True, EARLIER)]


async def test_an_accepted_rename_publishes_a_catalog() -> None:
    held = Held(Settings())
    switcher, events, _ = switcher_for(FakeStore(), held)
    await switcher.change_saved(RenameSession(session_id="session-1", name="auth"))
    assert [type(e) for e in emptied(events)] == [Catalog]
    assert [s.name for s in held.catalogs[0]] == ["auth"]


async def test_an_accepted_delete_publishes_a_catalog_without_the_session() -> None:
    store = FakeStore()
    store.saved = [saved()]
    held = Held(Settings())
    switcher, events, _ = switcher_for(store, held)
    await switcher.change_saved(DeleteSession(session_id="auth"))
    assert [type(e) for e in emptied(events)] == [Catalog]
    assert [s.id for s in held.catalogs[0]] == ["session-1"]


async def test_a_refused_rename_publishes_no_catalog() -> None:
    held = Held(Settings())
    switcher, events, _ = switcher_for(FakeStore(), held)
    with pytest.raises(Refused):
        await switcher.change_saved(RenameSession(session_id="session-1", name=" "))
    assert emptied(events) == []
    assert held.catalogs == []


async def test_an_opened_sessions_snapshot_is_as_it_was_last_active() -> None:
    store = FakeStore()
    store.saved = [saved()]
    held = Held(Settings())
    switcher, _, _ = switcher_for(store, held)
    await switcher.activate(ActivateSession(session="auth"))
    assert held.snapshots == [EARLIER]


async def test_the_summary_is_of_the_session_open_as_current() -> None:
    switcher, _, tasks = switcher_for(FakeStore(), Held(Settings()))
    await tasks.change(lambda board: board.add(TaskSpec(prompt="Fix it.")))
    switcher.spent = Usage(cost_usd=2.0)
    summary = switcher.summary()
    assert (summary.id, summary.current, summary.last_active) == ("session-1", True, None)
    assert summary.counts == {"pending": 1} and summary.usage == Usage(cost_usd=2.0)


async def test_an_opened_sessions_summary_has_what_it_spent() -> None:
    store = FakeStore()
    store.saved = [saved(spent=Usage(cost_usd=1.5))]
    switcher, _, _ = switcher_for(store, Held(Settings()))
    await switcher.activate(ActivateSession(session="auth"))
    summary = switcher.summary(EARLIER)
    assert (summary.id, summary.last_active) == ("auth", EARLIER)
    assert summary.usage == Usage(cost_usd=1.5)


async def test_a_new_session_keeps_the_settings_and_has_spent_nothing() -> None:
    held = Held(Settings(model="opus"))
    switcher, _, _ = switcher_for(FakeStore(), held)
    switcher.spent = Usage(cost_usd=2.0)
    await switcher.activate(NewSession())
    assert held.settings == Settings(model="opus")
    assert switcher.contents().spent == Usage()


async def test_an_opened_session_keeps_the_pinned_settings_as_given() -> None:
    store = FakeStore()
    store.saved = [saved(role_settings={PLANNER: Settings(model="sonnet", tool_access="full")})]
    held = Held(Settings(model="opus", tool_access="restricted"))
    switcher, _, _ = switcher_for(store, held, pinned=("model",))
    await switcher.activate(ActivateSession(session="auth"))
    assert held.settings == Settings(model="opus", tool_access="full")


async def test_without_a_review_lane_the_opened_reviews_are_saved_back() -> None:
    store = FakeStore()
    store.saved = [saved(reviews=REVIEWS, spent=Usage(cost_usd=1.5))]
    switcher, _, _ = switcher_for(store, Held(Settings()))
    await switcher.activate(ActivateSession(session="auth"))
    contents = switcher.contents()
    assert contents.reviews == REVIEWS and contents.spent == Usage(cost_usd=1.5)


async def test_without_a_work_lane_the_opened_work_waiting_is_saved_back() -> None:
    done = TaskState(id="1", task=TaskSpec(prompt="Add A."), status="completed")
    waiting = (SavedWaiting(state=done, count=2),)
    store = FakeStore()
    store.saved = [saved(tasks=(done,), waiting=waiting)]
    switcher, _, _ = switcher_for(store, Held(Settings()))
    await switcher.activate(ActivateSession(session="auth"))
    assert switcher.contents().waiting == waiting


PARKED = SavedParked(
    task_id="1",
    pair_id="p1",
    state=TaskState(id="1", task=TaskSpec(prompt="Add A."), status="completed"),
    start="a1",
    tip="a2",
    base="b1",
    subjects=("Add A",),
    ref="refs/orbit/set-aside/a2",
)


async def test_the_opened_paired_work_parked_is_saved_back() -> None:
    store = FakeStore()
    store.saved = [saved(tasks=(PARKED.state,), parked=(PARKED,))]
    switcher, _, _ = switcher_for(store, Held(Settings()))
    await switcher.activate(ActivateSession(session="auth"))
    assert switcher.contents().parked == (PARKED,)


async def test_tasks_added_before_a_session_is_picked_carry_over() -> None:
    store = FakeStore()
    store.saved = [saved()]
    switcher, _, tasks = switcher_for(store, Held(Settings()), picking=True)
    await tasks.change(lambda board: board.add(TaskSpec(prompt="Fix it.")))
    await switcher.activate(ActivateSession(session="auth"))
    assert [t.task.prompt for t in tasks.board.tasks] == ["Fix it."]


async def test_once_the_user_stays_added_tasks_dont_carry_over() -> None:
    store = FakeStore()
    store.saved = [saved()]
    switcher, _, tasks = switcher_for(store, Held(Settings()), picking=True)
    await tasks.change(lambda board: board.add(TaskSpec(prompt="Fix it.")))
    switcher.stay()
    await switcher.activate(ActivateSession(session="auth"))
    assert tasks.board.tasks == ()


async def test_an_opened_session_numbers_its_agents_calls_on_from_its_own() -> None:
    store = FakeStore()
    store.saved = [saved(last_tool_call=5)]
    held = Held(Settings())
    switcher, _, _ = switcher_for(store, held)
    await switcher.activate(ActivateSession(session="auth"))
    assert switcher.contents().last_tool_call == 5
    await switcher.activate(NewSession(name="other"))
    assert switcher.contents().last_tool_call == 0


async def test_switching_declines_the_agents_calls_held() -> None:
    held = Held(Settings())
    switcher, _, _ = switcher_for(FakeStore(), held)
    call = ToolCall("agent-1", "coder", "github", "github__create_issue", {})
    asked = asyncio.ensure_future(held.tool_calls.ask(call, lambda ruling: None))
    await eventually(lambda: held.tool_calls.waiting)
    await switcher.activate(NewSession(name="other"))
    assert await asked == "declined"
    assert held.decided[-1] == ToolCallDecided(call=1, decision="declined")


async def test_contents_hold_the_board_and_settings() -> None:
    held = Held(Settings(model="opus"))
    switcher, _, tasks = switcher_for(FakeStore(), held)
    await tasks.change(lambda board: board.add(TaskSpec(prompt="Fix it.")))
    contents = switcher.contents()
    assert contents.role_settings == {PLANNER: Settings(model="opus")}
    assert [t.task.prompt for t in contents.tasks] == ["Fix it."]


async def test_an_opened_sessions_conversations_and_settings_are_saved_back() -> None:
    store = FakeStore()
    architects = Settings(model="haiku")
    conversations = {PLANNER: on_claude("c1"), "architect": on_claude("c2")}
    store.saved = [saved(conversations=conversations, role_settings={"architect": architects})]
    switcher, _, _ = switcher_for(store, Held(Settings(model="opus")))
    await switcher.activate(ActivateSession(session="auth"))
    contents = switcher.contents()
    assert contents.conversations == conversations
    assert contents.role_settings == {PLANNER: Settings(model="opus"), "architect": architects}


async def test_an_opened_session_restores_its_autopilot_and_task_numbers() -> None:
    store = FakeStore()
    store.saved = [saved(last_task=7, autopilot=SavedAutopilot(finished=2, in_a_row=1))]
    held = Held(Settings())
    switcher, _, tasks = switcher_for(store, held)
    await switcher.activate(ActivateSession(session="auth"))
    assert held.autopilot.restored == [
        load_autopilot(saved(autopilot=SavedAutopilot(finished=2, in_a_row=1)))
    ]
    assert tasks.board.last_id == 7


async def test_a_new_session_restores_no_autopilot_and_numbers_tasks_from_nothing() -> None:
    store = FakeStore()
    store.saved = [saved(last_task=7, autopilot=SavedAutopilot(finished=2))]
    held = Held(Settings())
    switcher, _, tasks = switcher_for(store, held)
    await switcher.activate(ActivateSession(session="auth"))
    await switcher.activate(NewSession(name="other"))
    assert held.autopilot.restored[-1] == NO_AUTO
    assert (tasks.board.last_id, switcher.contents().reviews) == (0, None)
