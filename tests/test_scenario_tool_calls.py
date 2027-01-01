import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import CopyChanges, Reply, TreeFailed
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.scenario_tools import (
    ScenarioCopies,
    ScenarioHeard,
    ScenarioProposals,
    ScenarioTools,
)
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.proving import MAX_PROOF_BYTES
from orbit.agent.domain.roles import Role, Workspace
from orbit.agent.domain.scenario_history import ScenarioStep
from orbit.agent.domain.scenario_tools import (
    MAX_LIVE_SCENARIOS,
    NO_WITHOUT,
    ScenarioProposal,
    ScenarioSave,
)
from orbit.agent.domain.scenarios import (
    Scenario,
    ScenarioFiles,
    StoredScenario,
    retire_scenario,
)
from orbit.agent.domain.tools import GET_TASK, GIVE_UP, REPORT_PROGRESS, SCENARIO_TOOLS
from orbit.agent.domain.trees import NotTaken
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.execution import ignore_awaited
from orbit.protocol import (
    CODER,
    SCENARIO_WRITER,
    Event,
    ScenarioChanged,
    TaskChanged,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import (
    ROLES,
    Call,
    FakeStore,
    FakeTree,
    build_desk,
    session_for,
    with_orbit_tools,
)
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR
from tests.scenario_helpers import SCENARIO as LATE_LOGIN
from tests.telemetry_helpers import Traced

SESSION = "session-1"
UNHEARD = ScenarioHeard(ignore_awaited, ignore_awaited)
WRITER = "writer"
COPY = "/state/checkouts/ws/copy-1"
WRITER_TASK = "9"
AT = datetime(2026, 12, 28, 9, 30, tzinfo=UTC)
FILE_MARKER = "file-marker-5c1e"
SENTENCE_MARKER = "sentence-marker-77ab"
COMMAND_MARKER = "command-marker-0f3d"

PROPOSAL: dict[str, Any] = {
    "title": "A late login is refused",
    "sentence": "Given an expired token, When a user logs in, Then the login is refused.",
    "needs": ["1"],
    "interface": "POST /login",
    "without": "a user whose token ran out still logs in",
}

SAVE: dict[str, Any] = {
    "id": 1,
    "files": [".orbit-hidden/test_x.py"],
    "command": ["uv", "run", "pytest", ".orbit-hidden/test_x.py"],
}

SAVED = ScenarioSave(
    1, (".orbit-hidden/test_x.py",), ("uv", "run", "pytest", ".orbit-hidden/test_x.py")
)

TEST_TEXT = "def test_x() -> None:\n    assert True\n"

SCENARIO = replace(
    LATE_LOGIN,
    session_id=SESSION,
    sentence="Given an expired token, When a user logs in, Then the login is refused.",
    interface="POST /login",
    at=AT,
)
PROPOSED = replace(SCENARIO, without=PROPOSAL["without"])


def make_writer_role(workspace: Workspace = "copy") -> Role:
    tools = (GET_TASK, REPORT_PROGRESS, GIVE_UP, *SCENARIO_TOOLS)
    return with_orbit_tools(ROLES[CODER], tools, workspace=workspace)


@dataclass
class Writing:
    """What a writer's run is given: the ``calls`` it makes after fetching its task, the
    ``store`` and ``checkouts`` behind its tools, the scenarios ``held`` before it starts, its
    ``role`` and whether it gets the tools at all, ``wired``."""

    calls: Sequence[tuple[str, dict[str, Any]]]
    store: FakeStore = field(default_factory=FakeStore)
    checkouts: FakeCheckouts = field(default_factory=FakeCheckouts)
    held: Sequence[Scenario] = ()
    role: str = WRITER
    workspace: Workspace = "copy"
    wired: bool = True
    traced: Traced | None = None


@dataclass(frozen=True)
class Written:
    replies: list[str]
    errors: list[bool]
    published: list[Event]
    scenarios: Scenarios
    saves: int
    proposals: int
    board: TaskBoard


async def write(writing: Writing) -> Written:
    replies: list[str] = []
    errors: list[bool] = []
    published: list[Event] = []
    saves: list[None] = []
    proposals: list[None] = []

    async def publish(event: Event) -> None:
        published.append(event)

    async def hear_saved() -> None:
        saves.append(None)

    async def hear_proposed() -> None:
        proposals.append(None)

    async def script(call: Call) -> TurnEndReason:
        await call(GET_TASK)
        for tool, arguments in writing.calls:
            reply = await call(tool, **arguments)
            replies.append(reply.text)
            errors.append(reply.is_error)
        await call(GIVE_UP, reason="done")
        return "completed"

    scenarios = Scenarios(writing.store, publish)
    await scenarios.open(SESSION)
    for scenario in writing.held:
        await scenarios.add(scenario)
    published.clear()
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="Write the scenarios.", role=writing.role))
    writer = make_writer_role(writing.workspace)
    roles = {**ROLES, WRITER: writer, SCENARIO_WRITER: writer}
    telemetry = {} if writing.traced is None else {"telemetry": writing.traced.telemetry}
    desk, launcher = build_desk(publish, script, roles=roles, **telemetry)
    launcher.writers.append(script)
    copies = ScenarioCopies(FakeTree(), writing.checkouts)
    heard = ScenarioHeard(hear_proposed, hear_saved)
    tools = ScenarioTools(scenarios, lambda: SESSION, lambda: AT, copies, heard)
    desk.scenario_tools = tools if writing.wired else None
    run = AgentRun(task_id, Tasks(board, publish), None, desk)
    place = RunPlace(COPY, COPY, ())
    await asyncio.wait_for(run.run(NotTaken(), COPY, place=place), 5)
    return Written(replies, errors, published, scenarios, len(saves), len(proposals), board)


def find_changes(published: Sequence[Event]) -> list[ScenarioChanged]:
    return [event for event in published if isinstance(event, ScenarioChanged)]


def hold_test_file(text: str = TEST_TEXT) -> FakeCheckouts:
    checkouts = FakeCheckouts()
    checkouts.copy_changes[COPY] = {".orbit-hidden/test_x.py": text}
    return checkouts


async def test_a_proposal_is_stored_as_a_waiting_draft_by_the_calling_role() -> None:
    store = FakeStore()
    written = await write(Writing([("propose_scenario", PROPOSAL)], store=store))
    assert written.replies == [
        "Proposed S1: A late login is refused. It counts once the owner approves its title."
    ]
    assert store.scenarios == {1: replace(PROPOSED, author=WRITER)}
    [changed] = find_changes(written.published)
    assert (changed.scenario_id, changed.approval, changed.status) == (1, "draft", "waiting")
    assert (changed.without, changed.adds) == (PROPOSAL["without"], None)
    assert written.proposals == 1


def find_task_changes(published: Sequence[Event]) -> list[TaskChanged]:
    return [event for event in published if isinstance(event, TaskChanged)]


async def test_a_scenario_writers_proposals_are_added_to_its_tasks_scenarios_and_sent() -> None:
    calls = [("propose_scenario", {**PROPOSAL, "title": f"Case {n}"}) for n in range(2)]
    written = await write(Writing(calls, role=SCENARIO_WRITER))
    [writer] = written.board.tasks
    assert writer.scenarios == (1, 2)
    linked = [event.task.scenarios for event in find_task_changes(written.published)]
    assert [scenarios for scenarios in linked if scenarios] == [(1,), (1, 2)]


async def test_a_refused_proposal_adds_nothing_to_the_writers_task() -> None:
    calls = [("propose_scenario", {**PROPOSAL, "needs": ["7"]})]
    written = await write(Writing(calls, role=SCENARIO_WRITER))
    assert written.board.tasks[0].scenarios == ()


async def test_a_proposal_of_another_role_changes_no_task() -> None:
    written = await write(Writing([("propose_scenario", PROPOSAL)]))
    assert written.board.tasks[0].scenarios == ()
    assert all(not event.task.scenarios for event in find_task_changes(written.published))


async def test_a_proposal_with_without_and_adds_stores_both_and_sends_them() -> None:
    store = FakeStore()
    adds = "a token expires at the second it names"
    written = await write(Writing([("propose_scenario", {**PROPOSAL, "adds": adds})], store))
    assert store.scenarios == {1: replace(PROPOSED, author=WRITER, adds=adds)}
    [changed] = find_changes(written.published)
    assert (changed.without, changed.adds) == (PROPOSAL["without"], adds)


async def test_a_proposal_without_a_without_line_is_refused_stored_and_counted_never() -> None:
    store = FakeStore()
    unexplained = {key: value for key, value in PROPOSAL.items() if key != "without"}
    calls = [("propose_scenario", unexplained)] + [
        ("propose_scenario", {**PROPOSAL, "title": f"Case {n}"}) for n in range(30)
    ]
    written = await write(Writing(calls, store=store))
    assert (written.replies[0], written.errors) == (NO_WITHOUT, [True] + [False] * 30)
    assert (len(store.scenarios), written.proposals) == (30, 30)


async def test_a_proposal_needing_a_task_not_on_the_board_is_refused_naming_it() -> None:
    store = FakeStore()
    calls = [("propose_scenario", {**PROPOSAL, "needs": ["1", "7"]})]
    written = await write(Writing(calls, store=store))
    assert written.replies == ["Task 7 isn't on the board; needs names its tasks."]
    assert (written.errors, store.scenarios) == ([True], {})


async def test_the_thirty_first_proposal_of_a_run_is_refused() -> None:
    store = FakeStore()
    calls = [("propose_scenario", {**PROPOSAL, "title": f"Case {n}"}) for n in range(31)]
    written = await write(Writing(calls, store=store))
    assert written.replies[-1] == "A task proposes at most 30 scenarios."
    assert written.errors == [False] * 30 + [True]
    assert len(store.scenarios) == 30


class FailingFirstAdd(FakeStore):
    """A store whose first add of a scenario fails as the database's would."""

    def __init__(self) -> None:
        super().__init__()
        self.adds = 0

    async def add_scenario(self, scenario: Scenario, steps: Sequence[ScenarioStep] = ()) -> int:
        self.adds += 1
        self.scenario_failure = "disk full" if self.adds == 1 else None
        return await super().add_scenario(scenario, steps)


async def test_a_proposal_the_store_fails_is_refused_with_nothing_published() -> None:
    store = FakeStore()
    store.scenario_failure = "disk full"
    written = await write(Writing([("propose_scenario", PROPOSAL)], store=store))
    assert written.replies == ["Orbit couldn't save the scenario: disk full"]
    assert (written.errors, store.scenarios, find_changes(written.published)) == ([True], {}, [])


async def test_a_proposal_the_store_fails_isnt_counted_against_the_runs_limit() -> None:
    store = FailingFirstAdd()
    calls = [("propose_scenario", {**PROPOSAL, "title": f"Case {n}"}) for n in range(31)]
    written = await write(Writing(calls, store=store))
    assert written.errors == [True] + [False] * 30
    assert len(store.scenarios) == 30


async def test_saving_reads_the_files_from_the_copy_keyed_inside_the_hidden_folder() -> None:
    store = FakeStore()
    checkouts = hold_test_file()
    written = await write(Writing([("save_scenario", SAVE)], store, checkouts, (SCENARIO,)))
    assert written.replies == [
        "Saved S1: 1 file. It runs once it's written and the tasks it needs have landed."
    ]
    saved = store.scenarios[1]
    assert store.scenario_files[1] == ScenarioFiles(
        {"test_x.py": TEST_TEXT}, ("uv", "run", "pytest", ".orbit-hidden/test_x.py")
    )
    assert (saved.write_attempts, saved.status, saved.writing) == (1, "waiting", "written")
    assert checkouts.asked == [(COPY, (".orbit-hidden/test_x.py",))]
    assert len(find_changes(written.published)) == 1
    assert written.saves == 1


@pytest.mark.parametrize(
    ("checkouts", "reply"),
    [
        (FakeCheckouts(), ".orbit-hidden/test_x.py isn't among your copy's new files."),
        (
            hold_test_file("x" * (MAX_PROOF_BYTES + 100_000)),
            "Your scenario's files hold 362 KB, over the 262 KB a scenario may hold.",
        ),
    ],
)
async def test_saving_files_the_copy_cant_give_is_refused_with_nothing_stored(
    checkouts: FakeCheckouts, reply: str
) -> None:
    store = FakeStore()
    written = await write(Writing([("save_scenario", SAVE)], store, checkouts, (SCENARIO,)))
    assert (written.replies, written.errors) == ([reply], [True])
    assert store.scenarios == {1: SCENARIO}
    assert find_changes(written.published) == []


async def test_saving_files_git_cant_read_is_refused_with_nothing_stored() -> None:
    store = FakeStore()
    checkouts = hold_test_file()
    checkouts.read_failure = "test_x.py isn't a regular file of the tree's own."
    written = await write(Writing([("save_scenario", SAVE)], store, checkouts, (SCENARIO,)))
    assert written.replies == [
        f"Git failed reading your scenario's files: {checkouts.read_failure}"
    ]
    assert store.scenarios == {1: SCENARIO}


async def test_saving_another_sessions_scenario_is_refused_with_nothing_stored() -> None:
    store = FakeStore()
    other = replace(SCENARIO, session_id="session-0")
    await store.add_scenario(other)
    written = await write(Writing([("save_scenario", SAVE)], store, hold_test_file()))
    assert (written.replies, written.errors) == (["No scenario S1."], [True])
    assert store.scenarios == {1: other}
    assert written.saves == 0


async def test_saving_when_the_store_fails_leaves_the_row_and_publishes_nothing() -> None:
    store = FakeStore()
    await store.add_scenario(SCENARIO)
    store.scenario_failure = "disk full"
    written = await write(Writing([("save_scenario", SAVE)], store, hold_test_file()))
    assert written.replies[0].startswith("Orbit couldn't save S1: ")
    assert written.errors == [True]
    assert store.scenarios == {1: SCENARIO}
    assert find_changes(written.published) == []
    assert written.scenarios.stored == (StoredScenario(1, SCENARIO),)


async def test_saving_a_retired_scenario_is_refused_with_the_transitions_reason() -> None:
    store = FakeStore()
    retired = retire_scenario(StoredScenario(1, SCENARIO)).scenario
    written = await write(Writing([("save_scenario", SAVE)], store, hold_test_file(), (retired,)))
    assert (written.replies, written.errors) == (["Scenario S1 is retired."], [True])
    assert store.scenarios == {1: retired}


async def test_a_proposal_starts_its_history_with_the_author_at_the_time_proposed() -> None:
    store = FakeStore()
    await write(Writing([("propose_scenario", PROPOSAL)], store=store))
    assert store.scenario_steps[1] == (ScenarioStep(AT, "proposed", None, WRITER),)


async def test_a_save_adds_a_written_step_naming_the_writers_task() -> None:
    store = FakeStore()
    written = await write(Writing([("save_scenario", SAVE)], store, hold_test_file(), (SCENARIO,)))
    [task] = written.board.tasks
    assert store.scenario_steps[1][-1] == ScenarioStep(AT, "written", task.id, None)


async def test_a_save_the_store_fails_adds_no_written_step() -> None:
    store = FakeStore()
    tools = await open_tools(store, hold_test_file())
    store.scenario_failure = "disk full"
    reply = await tools.save(SAVED, COPY, WRITER_TASK)
    assert reply.is_error
    assert store.scenario_steps[1] == (ScenarioStep(AT, "proposed", None, SCENARIO.author),)


async def test_an_agent_with_no_copy_cant_save_a_scenarios_files() -> None:
    store = FakeStore()
    writing = Writing([("save_scenario", SAVE)], store, hold_test_file(), (SCENARIO,))
    written = await write(replace(writing, workspace="worktree"))
    assert written.replies == ["Only an agent working in a copy can save a scenario's files."]
    assert store.scenarios == {1: SCENARIO}


async def test_tools_with_no_copies_to_read_refuse_saving() -> None:
    scenarios = Scenarios(FakeStore(), ignore_awaited)
    await scenarios.open(SESSION)
    await scenarios.add(SCENARIO)
    tools = ScenarioTools(scenarios, lambda: SESSION, lambda: AT, None, UNHEARD)
    reply = await tools.save(SAVED, COPY, WRITER_TASK)
    assert reply.text == "Only an agent working in a copy can save a scenario's files."
    assert reply.is_error


async def test_listing_shows_each_scenario_with_its_state() -> None:
    second = replace(SCENARIO, title="A fresh login is let in", approval="approved")
    written = await write(Writing([("list_scenarios", {})], held=(SCENARIO, second)))
    assert written.replies == [
        "S1 [draft, waiting] A late login is refused (needs 1)\n"
        "S2 [approved, waiting] A fresh login is let in (needs 1)"
    ]


async def hold_saved(store: FakeStore) -> None:
    await store.add_scenario(SCENARIO)
    files = ScenarioFiles({"test_x.py": TEST_TEXT}, tuple(SAVE["command"]))
    await store.save_scenario_files(StoredScenario(1, SCENARIO), files)


async def test_reading_a_scenario_gives_its_command_and_files_from_the_store() -> None:
    store = FakeStore()
    await hold_saved(store)
    written = await write(Writing([("read_scenario", {"id": 1})], store))
    [text] = written.replies
    assert "Command: uv run pytest .orbit-hidden/test_x.py" in text
    assert text.endswith(f"## .orbit-hidden/test_x.py\n\n{TEST_TEXT}")


async def test_reading_a_scenario_the_store_cant_read_is_refused_naming_it() -> None:
    store = FakeStore()
    await hold_saved(store)
    scenarios = Scenarios(store, ignore_awaited)
    await scenarios.open(SESSION)
    store.scenario_read_failure = "database locked"
    tools = ScenarioTools(scenarios, lambda: SESSION, lambda: AT, None, UNHEARD)
    reply = await tools.read(1)
    assert (reply.text, reply.is_error) == ("Orbit couldn't read S1: database locked", True)


async def test_a_proposal_past_the_sessions_live_cap_is_refused_with_its_wording() -> None:
    store = FakeStore()
    for _ in range(MAX_LIVE_SCENARIOS):
        await store.add_scenario(SCENARIO)
    written = await write(Writing([("propose_scenario", PROPOSAL)], store))
    assert written.replies == [
        f"A session keeps at most {MAX_LIVE_SCENARIOS} scenarios that aren't retired;"
        " retire one before proposing another."
    ]
    assert (written.errors, len(store.scenarios)) == ([True], MAX_LIVE_SCENARIOS)
    assert find_changes(written.published) == []
    assert written.proposals == 0


async def test_a_proposal_refused_at_the_live_cap_isnt_counted_against_the_runs_limit() -> None:
    store = FakeStore()
    for _ in range(MAX_LIVE_SCENARIOS):
        await store.add_scenario(SCENARIO)
    scenarios = Scenarios(store, ignore_awaited)
    await scenarios.open(SESSION)
    tools = ScenarioTools(scenarios, lambda: SESSION, lambda: AT, None, UNHEARD)
    proposals = ScenarioProposals()
    refused = await proposals.propose(tools, PROPOSAL, ["1"], WRITER, ignore_awaited)
    await scenarios.change(1, retire_scenario)
    accepted = await proposals.propose(tools, PROPOSAL, ["1"], WRITER, ignore_awaited)
    assert (refused.is_error, accepted.is_error) == (True, False)


async def test_badly_named_saves_and_reads_are_refused_before_the_tools() -> None:
    store = FakeStore()
    checkouts = hold_test_file()
    calls = [
        ("save_scenario", {**SAVE, "files": ["tests/test_x.py"]}),
        ("read_scenario", {"id": "S1"}),
    ]
    written = await write(Writing(calls, store, checkouts, (SCENARIO,)))
    assert written.replies == [
        "tests/test_x.py isn't under .orbit-hidden/; write the scenario's files there.",
        "Name the scenario by its id, such as 1.",
    ]
    assert (written.errors, checkouts.asked, store.scenarios) == ([True, True], [], {1: SCENARIO})


async def test_reading_an_unknown_scenario_is_refused() -> None:
    written = await write(Writing([("read_scenario", {"id": 4})], held=(SCENARIO,)))
    assert (written.replies, written.errors) == (["No scenario S4."], [True])


async def test_a_role_not_granted_the_tools_is_refused_each() -> None:
    calls: list[tuple[str, dict[str, Any]]] = [(tool, {}) for tool in SCENARIO_TOOLS]
    written = await write(Writing(calls, role=CODER, held=(SCENARIO,)))
    assert written.replies == [f"Your role (coder) can't use {tool}." for tool in SCENARIO_TOOLS]


async def test_a_desk_without_scenario_tools_refuses_each() -> None:
    calls = [
        ("propose_scenario", PROPOSAL),
        ("save_scenario", SAVE),
        ("list_scenarios", {}),
        ("read_scenario", {"id": 1}),
    ]
    written = await write(Writing(calls, wired=False))
    assert written.replies == ["Orbit isn't keeping scenarios in this workspace."] * 4


async def test_no_span_of_the_calls_carries_a_files_sentence_or_commands_text() -> None:
    traced = Traced()
    sentence = f"Given {SENTENCE_MARKER}, When a user logs in, Then the login is refused."
    save = {**SAVE, "command": ["uv", "run", COMMAND_MARKER]}
    calls = [
        ("propose_scenario", {**PROPOSAL, "sentence": sentence}),
        ("save_scenario", save),
        ("list_scenarios", {}),
        ("read_scenario", {"id": 1}),
    ]
    written = await write(Writing(calls, checkouts=hold_test_file(FILE_MARKER), traced=traced))
    assert written.errors == [False] * 4
    assert FILE_MARKER in written.replies[-1]
    traced.close()
    spans = "\n".join(span.to_json() for span in traced.exporter.get_finished_spans())
    assert "orbit.scenario.outcome" in spans
    assert [
        marker for marker in (FILE_MARKER, SENTENCE_MARKER, COMMAND_MARKER) if marker in spans
    ] == []


def read_scenario_attributes(span: ReadableSpan) -> tuple[object, object]:
    attributes = span.attributes or {}
    return attributes.get("orbit.scenario.id"), attributes.get("orbit.scenario.outcome")


async def test_each_calls_span_records_the_scenario_and_outcome() -> None:
    traced = Traced()
    calls = [
        ("propose_scenario", PROPOSAL),
        ("save_scenario", SAVE),
        ("read_scenario", {"id": 9}),
        ("list_scenarios", {}),
    ]
    await write(Writing(calls, checkouts=hold_test_file(), traced=traced))
    requests = sorted(traced.spans("orbit.agent.request"), key=lambda span: span.start_time or 0)
    recorded = [read_scenario_attributes(span) for span in requests]
    assert recorded == [
        (None, None),
        (1, "proposed"),
        (1, "saved"),
        (9, "unknown"),
        (None, "listed"),
        (None, None),
    ]


def fail_store() -> FakeStore:
    store = FakeStore()
    store.scenario_failure = "disk full"
    return store


def fail_reading() -> FakeCheckouts:
    checkouts = hold_test_file()
    checkouts.read_failure = "test_x.py isn't a regular file of the tree's own."
    return checkouts


def save_with_no_copy() -> Writing:
    return Writing(
        [("save_scenario", SAVE)], FakeStore(), hold_test_file(), (SCENARIO,), workspace="worktree"
    )


def save_retired() -> Writing:
    retired = retire_scenario(StoredScenario(1, SCENARIO)).scenario
    return Writing([("save_scenario", SAVE)], FakeStore(), hold_test_file(), (retired,))


def save_into_failing_store() -> Writing:
    store = fail_store()
    store.scenarios[1] = SCENARIO
    store.last_scenario_id = 1
    return Writing([("save_scenario", SAVE)], store, hold_test_file())


def propose_past_the_live_cap() -> Writing:
    store = FakeStore()
    store.scenarios = dict.fromkeys(range(1, MAX_LIVE_SCENARIOS + 1), SCENARIO)
    store.last_scenario_id = MAX_LIVE_SCENARIOS
    return Writing([("propose_scenario", PROPOSAL)], store)


def save_with(checkouts: FakeCheckouts) -> Writing:
    return Writing([("save_scenario", SAVE)], FakeStore(), checkouts, (SCENARIO,))


@pytest.mark.parametrize(
    ("writing", "recorded"),
    [
        (
            lambda: Writing([("propose_scenario", {**PROPOSAL, "needs": ["1", "7"]})]),
            (None, "refused"),
        ),
        (save_with_no_copy, (1, "refused")),
        (lambda: save_with(fail_reading()), (1, "unread")),
        (lambda: save_with(FakeCheckouts()), (1, "refused")),
        (lambda: save_with(hold_test_file("x" * (MAX_PROOF_BYTES + 1))), (1, "refused")),
        (save_into_failing_store, (1, "unsaved")),
        (lambda: Writing([("propose_scenario", PROPOSAL)], fail_store()), (None, "unsaved")),
        (save_retired, (1, "refused")),
        (propose_past_the_live_cap, (None, "refused")),
    ],
    ids=[
        "badly-argued-proposal",
        "save-with-no-copy",
        "save-git-cant-read",
        "save-missing-file",
        "save-oversized-file",
        "save-store-fails",
        "proposal-store-fails",
        "save-retired",
        "proposal-past-the-live-cap",
    ],
)
async def test_each_failing_calls_span_records_the_scenario_and_failure(
    writing: Callable[[], Writing], recorded: tuple[object, object]
) -> None:
    traced = Traced()
    written = await write(replace(writing(), traced=traced))
    requests = sorted(traced.spans("orbit.agent.request"), key=lambda span: span.start_time or 0)
    assert written.errors == [True]
    assert written.saves == 0
    assert [read_scenario_attributes(span) for span in requests] == [
        (None, None),
        recorded,
        (None, None),
    ]


async def test_a_host_built_desks_tools_reach_the_sessions_scenarios() -> None:
    checkouts = FakeCheckouts()
    checkouts.copy_changes[COPY] = {".orbit-hidden/test_x.py": TEST_TEXT}
    store = FakeStore()
    host, _, _ = session_for(
        tree=FakeTree(),
        store=store,
        habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR),
        clock=lambda: AT,
    )
    host.start_background()
    tools = host._desk.scenario_tools
    assert tools is not None
    proposal = ScenarioProposal(SCENARIO.title, SCENARIO.sentence, ("1",), SCENARIO.interface)
    proposed = await tools.propose(proposal, WRITER)
    saved = await tools.save(SAVED, COPY, WRITER_TASK)
    titles = [shown.title for shown in host.scenarios.snapshot]
    await host.close()

    assert not proposed.is_error and not saved.is_error
    assert titles == [SCENARIO.title]
    assert store.scenario_files[1].files == {"test_x.py": TEST_TEXT}
    assert store.scenarios[1].session_id == SESSION
    assert store.scenarios[1].at == AT


@pytest.mark.usefixtures("git_identity")
async def test_a_symlink_in_the_hidden_folder_is_never_followed_out_of_the_copy(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    checkouts = GitCheckouts(state, lambda workspace_id: GitMirror(state, workspace_id, str(repo)))
    copy = Path(await checkouts.make("ws1", "main", "copy-1"))
    secret = tmp_path / "secret.txt"
    secret.write_text(FILE_MARKER)
    (copy / ".orbit-hidden").mkdir()
    (copy / ".orbit-hidden" / "test_x.py").symlink_to(secret)
    (copy / ".orbit-hidden" / "out").symlink_to(tmp_path, target_is_directory=True)
    tree = FakeTree()
    tree.base = "main"
    copies = ScenarioCopies(tree, checkouts)

    with pytest.raises(TreeFailed) as failed:
        await copies.read(str(copy), [".orbit-hidden/test_x.py"])
    through_folder = await copies.read(str(copy), [".orbit-hidden/out/secret.txt"])

    assert FILE_MARKER not in str(failed.value)
    assert isinstance(through_folder, CopyChanges)
    assert through_folder.files == {}


async def open_tools(
    store: FakeStore, checkouts: FakeCheckouts | None, held: Sequence[Scenario] = (SCENARIO,)
) -> ScenarioTools:
    scenarios = Scenarios(store, ignore_awaited)
    await scenarios.open(SESSION)
    for scenario in held:
        await scenarios.add(scenario)
    copies = None if checkouts is None else ScenarioCopies(FakeTree(), checkouts)
    return ScenarioTools(scenarios, lambda: SESSION, lambda: AT, copies, UNHEARD)


async def call_traced(call: Callable[[], Awaitable[Reply]]) -> tuple[str, bool, object]:
    traced = Traced()
    with traced.telemetry.span("call"):
        reply = await call()
    [span] = traced.spans("call")
    return reply.text, reply.is_error, read_scenario_attributes(span)[1]


async def test_reading_an_unknown_scenario_replies_an_error_recorded_unknown() -> None:
    tools = await open_tools(FakeStore(), None)
    called = await call_traced(lambda: tools.read(4))
    assert called == ("No scenario S4.", True, "unknown")


async def test_reading_a_scenario_the_store_cant_read_replies_an_error_recorded_unread() -> None:
    store = FakeStore()
    tools = await open_tools(store, None)
    store.scenario_read_failure = "database locked"
    called = await call_traced(lambda: tools.read(1))
    assert called == ("Orbit couldn't read S1: database locked", True, "unread")


async def test_saving_an_unknown_scenario_replies_an_error_recorded_unknown() -> None:
    tools = await open_tools(FakeStore(), hold_test_file(), held=())
    called = await call_traced(lambda: tools.save(SAVED, COPY, WRITER_TASK))
    assert called == ("No scenario S1.", True, "unknown")


async def test_saving_files_git_cant_read_replies_an_error_recorded_unread() -> None:
    tools = await open_tools(FakeStore(), fail_reading())
    called = await call_traced(lambda: tools.save(SAVED, COPY, WRITER_TASK))
    reply = f"Git failed reading your scenario's files: {fail_reading().read_failure}"
    assert called == (reply, True, "unread")


async def test_saving_when_the_store_fails_replies_an_error_recorded_unsaved() -> None:
    store = FakeStore()
    tools = await open_tools(store, hold_test_file())
    store.scenario_failure = "disk full"
    called = await call_traced(lambda: tools.save(SAVED, COPY, WRITER_TASK))
    assert called == ("Orbit couldn't save S1: disk full", True, "unsaved")


@pytest.mark.parametrize(
    ("checkouts", "held", "reply"),
    [
        (None, (SCENARIO,), "Only an agent working in a copy can save a scenario's files."),
        (
            FakeCheckouts(),
            (SCENARIO,),
            ".orbit-hidden/test_x.py isn't among your copy's new files.",
        ),
        (
            hold_test_file("x" * (MAX_PROOF_BYTES + 100_000)),
            (SCENARIO,),
            "Your scenario's files hold 362 KB, over the 262 KB a scenario may hold.",
        ),
        (
            hold_test_file(),
            (retire_scenario(StoredScenario(1, SCENARIO)).scenario,),
            "Scenario S1 is retired.",
        ),
    ],
    ids=["no-copies", "missing-file", "oversized-file", "retired"],
)
async def test_a_refused_save_replies_an_error_recorded_refused(
    checkouts: FakeCheckouts | None, held: Sequence[Scenario], reply: str
) -> None:
    tools = await open_tools(FakeStore(), checkouts, held)
    called = await call_traced(lambda: tools.save(SAVED, COPY, WRITER_TASK))
    assert called == (reply, True, "refused")
