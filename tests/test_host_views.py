from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

from orbit.agent.application.host_views import (
    ActivityParts,
    CatalogEntries,
    EntryParts,
    SessionActivity,
    SessionSnapshots,
    SnapshotParts,
)
from orbit.agent.application.outbox import PairsRead, Shown, Transcript
from orbit.agent.application.settings import SessionSettings
from orbit.agent.application.views import WorkspaceView
from orbit.agent.domain.activity import Activity, CheckPlace
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.catalog import NO_WORKSPACE_LABEL, agent_entries
from orbit.agent.domain.role_spend import RoleSpend
from orbit.agent.domain.roles import Role
from orbit.agent.domain.skills import SkillMapping
from orbit.agent.domain.verification import StepProgress
from orbit.execution import ignore_change
from orbit.protocol import (
    BUGS_REVIEWER,
    CODER,
    DRAFT_SCENARIO,
    EXPERIMENTER,
    INTERNAL,
    PLANNER,
    PLANNER_LANE,
    PLANNER_SCENARIO_AUTHOR,
    WAITING_SCENARIO,
    WORK_LANE,
    ApprovalRequested,
    BusyLane,
    ErrorOccurred,
    EventEnvelope,
    Notice,
    ReviewStatus,
    RunningAgent,
    ScenarioChanged,
    SessionRef,
    SessionStateChanged,
    SessionSummary,
    Settings,
    Snapshot,
    StepState,
    TaskSpec,
    ToolCallHeld,
    Usage,
    VerificationChanged,
    WorkspaceEntry,
    with_state,
)
from tests.agent_fakes import ROLES, lanes_for

OPEN = "session-1"
WORKSPACE = "workspace-1"
LAST_ACTIVE = datetime(2026, 10, 31, 9, 0, tzinfo=UTC)
LINT = StepState(name="lint")
TESTS = StepState(name="tests")
SET_AGENT = RunningAgent(agent_id="mutation", role="checker", task_id="startup")
CODER_AGENT = RunningAgent(agent_id="agent-1", role=CODER, task_id="1")
ROUND_AGENT = RunningAgent(agent_id="background-fuzz", role="checker", task_id="startup")
APPROVAL = ApprovalRequested(
    consultation=1, asker=PLANNER, consultant=EXPERIMENTER, title="Try it.", asked=6
)
CALL = ToolCallHeld(
    call=1,
    agent_id="agent-1",
    role="coder",
    server="github",
    tool="github__create_issue",
    arguments={"title": "Flaky test"},
)
OPEN_STATE = SessionStateChanged(session=OPEN, active=True, state="idle", viewers=2)


@dataclass
class FakeTurns:
    running: bool = False


@dataclass
class FakeWork:
    current: str | None = None
    waiting_for_coder: int | None = None
    coders_busy: int | None = None


@dataclass
class FakeCheckWait:
    places: tuple[CheckPlace, ...] = ()
    busy: int = 0


@dataclass
class FakeReviews:
    running: bool = False
    reviewing: tuple[str, ...] | None = None
    task: str | None = None
    status: ReviewStatus = field(default_factory=lambda: ReviewStatus(paused=False, open_batches=0))


@dataclass
class FakeRunner:
    running: bool = False
    current: str | None = None


@dataclass(frozen=True)
class FakeHeldCalls:
    waiting: tuple[ToolCallHeld, ...] = ()


@dataclass
class FakeSeats:
    names: tuple[str, ...] = (PLANNER,)
    answering: tuple[str, ...] = ()
    approvals: tuple[ApprovalRequested, ...] = ()
    lanes_busy: dict[BusyLane, bool] = field(default_factory=dict)

    def busy(self) -> dict[BusyLane, bool]:
        return self.lanes_busy


@dataclass
class FakeSets:
    panel: VerificationChanged | None = None
    agents: tuple[RunningAgent, ...] = ()


@dataclass
class FakeVerifier:
    progress: StepProgress = field(default_factory=StepProgress)


@dataclass
class FakeDesk:
    running: tuple[RunningAgent, ...] = ()


@dataclass
class FakeSwitcher:
    spend: RoleSpend = field(default_factory=RoleSpend)
    asked: list[datetime | None] = field(default_factory=list)

    def summary(self, last_active: datetime | None) -> SessionSummary:
        self.asked.append(last_active)
        return SessionSummary(id=OPEN, name="open", last_active=last_active)


@dataclass
class FakeStates:
    states: dict[str, SessionStateChanged] = field(default_factory=lambda: {OPEN: OPEN_STATE})
    joining: list[bool] = field(default_factory=list)

    def current(self, *, joining: bool = False) -> dict[str, SessionStateChanged]:
        self.joining.append(joining)
        return self.states

    def of(self, session_id: str) -> SessionStateChanged:
        return self.states[session_id]


class FakeViews:
    async def read_pairs(self) -> PairsRead:
        return PairsRead()

    def read_workspace(self) -> WorkspaceView:
        return WorkspaceView(
            model_choices=(),
            model_ids={},
            storage_halt=None,
            read_only=False,
            ownership_offered=False,
            open_session=SessionRef(id=OPEN, name="open"),
            habitat=None,
        )


@dataclass
class FakeRoster:
    roles: Mapping[str, Role] = field(default_factory=lambda: ROLES)
    personal: frozenset[str] = frozenset()
    usage_unknown: frozenset[str] = frozenset()
    skill_mappings: tuple[SkillMapping, ...] = ()


@dataclass
class Held:
    turns: FakeTurns = field(default_factory=FakeTurns)
    work: FakeWork = field(default_factory=FakeWork)
    lane: FakeReviews | None = None
    runners: tuple[FakeRunner, ...] = ()
    seats: FakeSeats = field(default_factory=FakeSeats)
    sets: FakeSets | None = None
    checks: FakeCheckWait | None = None
    verifier: FakeVerifier = field(default_factory=FakeVerifier)
    desk: FakeDesk = field(default_factory=FakeDesk)
    switcher: FakeSwitcher = field(default_factory=FakeSwitcher)
    states: FakeStates = field(default_factory=FakeStates)
    board: TaskBoard = field(default_factory=TaskBoard)
    settings: SessionSettings = field(default_factory=lambda: SessionSettings(Settings()))
    transcript: Transcript = field(default_factory=Transcript)
    read: list[str] = field(default_factory=list)
    while_read: Callable[[], None] = ignore_change
    workspace: str | None = None
    read_only: bool = False
    managed: bool = False
    roster: FakeRoster = field(default_factory=lambda: FakeRoster({}))
    tool_calls: FakeHeldCalls = field(default_factory=lambda: FakeHeldCalls())
    scenarios: tuple[ScenarioChanged, ...] = ()
    background_test_agents: tuple[RunningAgent, ...] = ()

    def activity(self) -> Activity:
        parts = ActivityParts(
            self.turns, self.work, self.lane, self.runners, self.seats, self.checks
        )
        return SessionActivity(parts).now()

    async def read_transcript(self, session_id: str) -> Transcript:
        self.read.append(session_id)
        self.while_read()
        return self.transcript

    async def shown(self) -> Shown:
        return await SessionSnapshots(self.snapshot_parts()).snapshot(LAST_ACTIVE)

    async def snapshot(self) -> Snapshot:
        return (await self.shown()).snapshot

    def snapshot_parts(self) -> SnapshotParts:
        return SnapshotParts(
            lambda: OPEN,
            self.read_transcript,
            self.switcher,
            self.settings,
            self.seats,
            self.board,
            self.turns,
            lanes_for(),
            self.lane,
            self.verifier,
            self.desk,
            self.states,
            FakeViews(),
            self.tool_calls,
            lambda: self.scenarios,
            lambda: self.background_test_agents,
            self.sets,
        )

    def entry(self, *sessions: SessionSummary) -> WorkspaceEntry:
        parts = EntryParts(
            WORKSPACE,
            self.workspace,
            self.managed,
            lambda: self.read_only,
            self.states,
            lambda: self.roster,
            self.seats,
        )
        return CatalogEntries(parts).entry(sessions)


def entry_of(**fields: object) -> WorkspaceEntry:
    empty = WorkspaceEntry(id=WORKSPACE, label=NO_WORKSPACE_LABEL, sessions=())
    return empty.model_copy(update=fields)


def test_with_nothing_running_the_session_is_idle() -> None:
    activity = Held().activity()
    assert (activity, activity.running) == (Activity(), False)


def test_a_task_run_shows_its_task_and_where_it_waits_for_a_coder() -> None:
    work = FakeWork(current="3", waiting_for_coder=2, coders_busy=4)
    activity = Held(turns=FakeTurns(running=True), work=work).activity()
    assert activity == Activity(tasks=True, task_id="3", waiting_for_coder=2, coders_busy=4)
    assert activity.running


def test_a_task_run_shows_where_its_checks_wait_for_a_slot() -> None:
    work = FakeWork(current="3")
    places = (CheckPlace("3", 1),)
    checks = FakeCheckWait(places=places, busy=2)
    activity = Held(turns=FakeTurns(running=True), work=work, checks=checks).activity()
    assert activity == Activity(tasks=True, task_id="3", waiting_for_checks=places, checks_busy=2)


def test_the_checks_of_a_task_beside_the_work_lanes_show_waiting_for_that_task() -> None:
    work = FakeWork(current="3")
    places = (CheckPlace("5", 2),)
    checks = FakeCheckWait(places=places, busy=1)
    activity = Held(turns=FakeTurns(running=True), work=work, checks=checks).activity()
    assert activity == Activity(tasks=True, task_id="3", waiting_for_checks=places, checks_busy=1)


def test_checks_not_waiting_show_no_wait() -> None:
    work = FakeWork(current="3")
    checks = FakeCheckWait(busy=2)
    activity = Held(turns=FakeTurns(running=True), work=work, checks=checks).activity()
    assert activity == Activity(tasks=True, task_id="3")


def test_a_review_shows_the_tasks_it_reviews() -> None:
    activity = Held(lane=FakeReviews(running=True, reviewing=("1", "2"))).activity()
    assert activity == Activity(review=True, reviewing=("1", "2"))


def test_the_lane_tasks_are_the_review_lanes_then_those_of_the_lanes_running() -> None:
    runners = (FakeRunner(running=True, current="5"), FakeRunner(current="6"), FakeRunner(True))
    activity = Held(lane=FakeReviews(task="4"), runners=runners).activity()
    assert activity == Activity(lane_tasks=("4", "5"))


def test_the_roles_answering_show() -> None:
    held = Held(seats=FakeSeats(answering=(PLANNER,)))
    assert held.activity() == Activity(answering=(PLANNER,))


async def test_a_sets_steps_show_under_its_title_while_it_has_the_panel() -> None:
    panel = VerificationChanged(steps=(LINT,), title="Mutation tests")
    held = Held(sets=FakeSets(panel=panel), verifier=FakeVerifier(StepProgress((TESTS,))))
    snapshot = await held.snapshot()
    assert (snapshot.steps, snapshot.steps_title) == ((LINT,), "Mutation tests")


async def test_the_steps_verifying_tasks_show_untitled_otherwise() -> None:
    held = Held(sets=FakeSets(), verifier=FakeVerifier(StepProgress((TESTS,))))
    snapshot = await held.snapshot()
    assert (snapshot.steps, snapshot.steps_title) == ((TESTS,), "")


async def test_no_steps_show_without_verification() -> None:
    snapshot = await Held().snapshot()
    assert (snapshot.steps, snapshot.steps_title) == ((), "")


async def test_the_agents_running_are_listed_the_sets_runs_first() -> None:
    held = Held(sets=FakeSets(agents=(SET_AGENT,)), desk=FakeDesk((CODER_AGENT,)))
    assert (await held.snapshot()).agents == (SET_AGENT, CODER_AGENT)


async def test_background_rounds_are_listed_after_the_sets_runs_and_before_the_desks() -> None:
    held = Held(
        sets=FakeSets(agents=(SET_AGENT,)),
        desk=FakeDesk((CODER_AGENT,)),
        background_test_agents=(ROUND_AGENT,),
    )
    assert (await held.snapshot()).agents == (SET_AGENT, ROUND_AGENT, CODER_AGENT)


async def test_the_desks_agents_alone_are_listed_while_no_set_runs() -> None:
    held = Held(sets=FakeSets(), desk=FakeDesk((CODER_AGENT,)))
    assert (await held.snapshot()).agents == (CODER_AGENT,)


async def test_without_agents_only_the_sets_runs_can_be_listed() -> None:
    assert (await Held(sets=FakeSets(agents=(SET_AGENT,))).snapshot()).agents == (SET_AGENT,)
    assert (await Held().snapshot()).agents == ()


async def test_each_lane_shows_whether_its_busy_by_name() -> None:
    seats = FakeSeats(lanes_busy={PLANNER_LANE: True})
    snapshot = await Held(turns=FakeTurns(running=True), seats=seats).snapshot()
    assert snapshot.busy == {WORK_LANE: True, PLANNER_LANE: True}


async def test_the_snapshot_shows_the_review_status_only_with_a_review_lane() -> None:
    status = ReviewStatus(paused=True, open_batches=2)
    assert (await Held(lane=FakeReviews(status=status)).snapshot()).review == status
    assert (await Held().snapshot()).review is None


async def test_the_snapshot_holds_the_open_sessions_own_parts() -> None:
    held = Held(
        seats=FakeSeats(names=(PLANNER, EXPERIMENTER), approvals=(APPROVAL,)),
        tool_calls=FakeHeldCalls((CALL,)),
    )
    held.settings.update(Settings(model="sonnet"), EXPERIMENTER)
    held.board.add(TaskSpec(prompt="Add a flag.", settings=Settings()))
    snapshot = await held.snapshot()
    assert snapshot.session == SessionSummary(id=OPEN, name="open", last_active=LAST_ACTIVE)
    assert held.switcher.asked == [LAST_ACTIVE]
    assert snapshot.role_settings == {PLANNER: Settings(), EXPERIMENTER: Settings(model="sonnet")}
    assert (snapshot.tasks, snapshot.approvals) == (held.board.tasks, (APPROVAL,))
    assert snapshot.tool_calls == (CALL,)
    assert snapshot.viewers == 2


async def test_the_snapshot_holds_the_open_sessions_scenarios() -> None:
    scenario = ScenarioChanged(
        scenario_id=1,
        title="A late login is refused",
        sentence="Given an expired token, when a user logs in, then the login is refused.",
        author=PLANNER_SCENARIO_AUTHOR,
        approval=DRAFT_SCENARIO,
        status=WAITING_SCENARIO,
        needs=("3",),
    )
    assert (await Held(scenarios=(scenario,)).snapshot()).scenarios == (scenario,)


async def test_the_snapshot_holds_what_the_session_spent_by_role_and_by_asker() -> None:
    cost = Usage(cost_usd=1.5)
    spend = RoleSpend().charged(EXPERIMENTER, cost, PLANNER)
    snapshot = await Held(switcher=FakeSwitcher(spend=spend)).snapshot()
    assert snapshot.role_spent == {EXPERIMENTER: cost}
    assert snapshot.caused_spent == {PLANNER: {EXPERIMENTER: cost}}


async def test_the_snapshot_holds_the_open_sessions_latest_events_and_why_it_has_none() -> None:
    events = (EventEnvelope(seq=1, session=OPEN, payload=Notice(message="hi")),)
    error = ErrorOccurred(code=INTERNAL, message="The log couldn't be read.")
    held = Held(transcript=Transcript(events, error))
    shown = await held.shown()
    assert (shown.snapshot.transcript, shown.error, held.read) == (events, error, [OPEN])


async def test_the_state_shown_is_as_it_stands_once_the_transcript_is_read() -> None:
    held = Held()

    def starting() -> None:
        held.turns.running = True

    held.while_read = starting
    assert (await held.snapshot()).busy[WORK_LANE]


def test_the_entry_holds_the_sessions_in_the_states_a_connection_joining_sees() -> None:
    held = Held()
    summary = SessionSummary(id=OPEN, name="open")
    entry = held.entry(summary)
    assert entry == entry_of(sessions=(with_state(summary, OPEN_STATE),))
    assert held.states.joining == [True]


def test_the_entry_names_the_workspace_by_its_directory_and_says_how_its_held() -> None:
    entry = Held(workspace="/repos/orbit", read_only=True, managed=True).entry()
    assert entry == entry_of(label="orbit", path="/repos/orbit", read_only=True, managed=True)


def test_a_workspace_without_a_directory_has_the_default_label() -> None:
    assert Held().entry() == entry_of(label=NO_WORKSPACE_LABEL)


def test_the_entry_lists_the_agents_enabled_roles_those_with_a_seat_conversational() -> None:
    reviewer = ROLES["reviewer"].model_copy(update={"enabled": False})
    roster = FakeRoster(
        {**ROLES, "reviewer": reviewer}, frozenset({CODER}), frozenset({EXPERIMENTER})
    )
    seats = FakeSeats(names=(PLANNER, EXPERIMENTER))
    entry = Held(roster=roster, seats=seats).entry()
    expected = agent_entries(roster.roles, (PLANNER, EXPERIMENTER), {CODER}, {EXPERIMENTER})
    assert entry == entry_of(agents=expected)
    assert "reviewer" not in [agent.name for agent in entry.agents]


def test_each_agent_entry_carries_its_roles_skills() -> None:
    entry = Held(roster=FakeRoster()).entry()
    [bugs] = [agent for agent in entry.agents if agent.name == BUGS_REVIEWER]
    assert bugs.skills == ("code-style", "review-bugs")


def test_the_entry_carries_the_skills_the_project_maps_in_order_each_once() -> None:
    mappings = (
        SkillMapping(paths=("src",), use=("application", "python")),
        SkillMapping(paths=("native",), use=("python", "cpp")),
    )
    entry = Held(roster=FakeRoster(skill_mappings=mappings)).entry()
    assert entry.mapped_skills == ("application", "python", "cpp")


def test_a_project_without_mappings_maps_no_skills() -> None:
    assert Held(roster=FakeRoster()).entry().mapped_skills == ()


def test_a_workspace_without_agents_maps_no_skills() -> None:
    assert Held().entry().mapped_skills == ()
