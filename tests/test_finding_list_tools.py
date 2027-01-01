from datetime import UTC, datetime, timedelta

from orbit.agent.application.finding_list import build_finding_list_tools
from orbit.agent.application.keeper import NewSessions, SessionKeeper
from orbit.agent.application.ports import Reply, StoreFailed, TreeFailed
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.reviews import (
    CommitReview,
    Concern,
    ReviewJob,
    list_findings_by_task,
    start_review_group,
)
from orbit.agent.domain.sessions import SessionRecord
from orbit.protocol import (
    INTERNAL,
    PLANNER_ORIGIN,
    REVIEW_ORIGIN,
    FindingState,
    TaskSpec,
    TaskState,
    TurnEndReason,
)
from tests.agent_fakes import (
    ROLES,
    SURVEYOR,
    SURVEYOR_ROLE,
    Call,
    FakeHalt,
    FakeStore,
    FakeTree,
    Ticks,
    run,
    session_for,
    with_orbit_tools,
)
from tests.keeper_fakes import Published

WHEN = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)
OPEN = "session-1"
SAVED = "earlier"


def reviewed_tasks(started_at: datetime, kind: str, prompt: str) -> tuple[TaskState, ...]:
    return (
        TaskState(
            id="1",
            task=TaskSpec(prompt="Add it"),
            status="completed",
            origin=PLANNER_ORIGIN,
            commit="1234567890",
            ended_at=started_at,
        ),
        TaskState(
            id="2",
            task=TaskSpec(prompt="Review it", role="tests-reviewer"),
            status="completed",
            origin=REVIEW_ORIGIN,
            reviewed=("1",),
            started_at=started_at,
            findings=(FindingState(id="F1", title="No test", lens="tests", kind=kind, task="3"),),
        ),
        TaskState(id="3", task=TaskSpec(prompt=prompt), status="pending"),
    )


SAVED_TASKS = reviewed_tasks(WHEN, "weak_test", "Make it fail")
OPEN_TASKS = reviewed_tasks(LATER, "missed_user", "Change the callers")

SAVED_ENTRY = (
    f"{SAVED} · task 2 · F1 · No test · tests · weak_test · undecided · commit 1234567\n"
    "Filed as task 3:\n    Make it fail"
)
OPEN_ENTRY = (
    f"{OPEN} · task 2 · F1 · No test · tests · missed_user · undecided · commit 1234567\n"
    "Filed as task 3:\n    Change the callers"
)
UNKNOWN_COMMIT = "No task in this workspace landed as fedcba9, and git knows no commit fedcba9."
OPEN_ONLY = "Saved sessions couldn't be read, so this covers the open session only."


def store_with_saved() -> FakeStore:
    store = FakeStore()
    store.saved.append(
        SessionRecord(id=SAVED, name="old", created=WHEN, last_active=WHEN, tasks=SAVED_TASKS)
    )
    return store


def tools_over(store: FakeStore) -> tuple[TaskBoard, SessionKeeper, Published]:
    board = TaskBoard()
    board.restore(OPEN_TASKS)
    published = Published()
    keeper = SessionKeeper(store, published, FakeHalt(), NewSessions(Ticks(), lambda: OPEN))
    return board, keeper, published


async def list_findings(
    board: TaskBoard, keeper: SessionKeeper, tree: FakeTree | None = None, **arguments: str
) -> Reply:
    tools = build_finding_list_tools(board, keeper, FakeTree() if tree is None else tree)
    return await tools["list_findings"](arguments)


async def test_findings_are_read_from_the_open_session_and_every_saved_one() -> None:
    board, keeper, _ = tools_over(store_with_saved())
    reply = await list_findings(board, keeper)
    assert not reply.is_error
    assert reply.text.endswith(f"\n\n{OPEN_ENTRY}\n{SAVED_ENTRY}\n\nFindings: page 1 of 1.")
    assert reply.text.startswith("Planned commits: 2\n")
    assert OPEN_ONLY not in reply.text


async def test_the_open_sessions_saved_record_is_read_from_its_board_instead() -> None:
    store = store_with_saved()
    store.saved.append(
        SessionRecord(id=OPEN, name="today", created=WHEN, last_active=WHEN, tasks=SAVED_TASKS)
    )
    board, keeper, _ = tools_over(store)
    reply = await list_findings(board, keeper)
    assert reply.text.endswith(f"\n\n{OPEN_ENTRY}\n{SAVED_ENTRY}\n\nFindings: page 1 of 1.")


async def test_when_the_sessions_cant_be_listed_the_reply_covers_the_open_session_and_says_so() -> (
    None
):
    store = store_with_saved()
    store.list_failure = StoreFailed("The store is gone.")
    board, keeper, published = tools_over(store)
    reply = await list_findings(board, keeper)
    assert f"\n{OPEN_ONLY}\n\n{OPEN_ENTRY}\n\nFindings: page 1 of 1." in reply.text
    assert SAVED not in reply.text
    assert published.codes == [INTERNAL]


async def test_when_a_saved_session_cant_be_read_the_reply_covers_the_open_session() -> None:
    store = store_with_saved()
    store.broken["broken"] = "Not JSON."
    board, keeper, _ = tools_over(store)
    reply = await list_findings(board, keeper)
    assert f"\n{OPEN_ONLY}\n\n{OPEN_ENTRY}\n\nFindings: page 1 of 1." in reply.text


async def test_calling_it_twice_gives_the_same_answer_and_changes_no_task() -> None:
    store = store_with_saved()
    board, keeper, _ = tools_over(store)
    saved_before = list(store.saved)
    first = await list_findings(board, keeper)
    second = await list_findings(board, keeper)
    assert first == second
    assert board.tasks == OPEN_TASKS
    assert store.saved == saved_before


async def test_an_unknown_kind_and_an_unknown_commit_are_refused() -> None:
    board, keeper, _ = tools_over(store_with_saved())
    kind = await list_findings(board, keeper, kind="typo")
    since = await list_findings(board, keeper, since="fedcba9")
    assert kind.is_error and kind.text.endswith("not 'typo'.")
    assert since == Reply(UNKNOWN_COMMIT, is_error=True)


async def test_a_commit_no_task_landed_as_counts_from_when_git_says_it_was_committed() -> None:
    board, keeper, _ = tools_over(store_with_saved())
    tree = FakeTree()
    tree.commit_times["fedcba9"] = WHEN + timedelta(hours=1)
    reply = await list_findings(board, keeper, tree, since="fedcba9")
    assert reply.text.startswith("Planned commits: 1\n")
    assert reply.text.endswith(f"\n\n{OPEN_ENTRY}\n\nFindings: page 1 of 1.")


async def test_a_landing_commit_is_found_without_asking_git() -> None:
    board, keeper, _ = tools_over(store_with_saved())
    tree = FakeTree()
    tree.failures["find_commit_time"] = TreeFailed("git is gone")
    reply = await list_findings(board, keeper, tree, since="1234567")
    assert not reply.is_error
    assert "find_commit_time" in tree.failures


async def test_a_name_that_isnt_a_commit_is_refused_without_asking_git() -> None:
    board, keeper, _ = tools_over(store_with_saved())
    tree = FakeTree()
    tree.failures["find_commit_time"] = TreeFailed("git is gone")
    reply = await list_findings(board, keeper, tree, since="HEAD~1")
    assert reply == Reply(
        "No task in this workspace landed as HEAD~1, and git knows no commit HEAD~1.",
        is_error=True,
    )


async def test_without_a_git_tree_a_commit_no_task_landed_as_is_refused() -> None:
    board, keeper, _ = tools_over(store_with_saved())
    tool = build_finding_list_tools(board, keeper, None)["list_findings"]
    assert await tool({"since": "fedcba9"}) == Reply(UNKNOWN_COMMIT, is_error=True)


async def test_when_git_cant_look_the_commit_up_the_call_is_refused_with_why() -> None:
    board, keeper, _ = tools_over(store_with_saved())
    tree = FakeTree()
    tree.failures["find_commit_time"] = TreeFailed("git show failed: broken")
    reply = await list_findings(board, keeper, tree, since="fedcba9")
    assert reply == Reply("Couldn't look fedcba9 up in git: git show failed: broken", is_error=True)


async def test_a_project_role_granted_list_findings_reads_the_saved_sessions_findings() -> None:
    heard: list[Reply] = []

    async def surveys(call: Call) -> TurnEndReason:
        await call("get_task")
        heard.append(await call("list_findings", kind="weak_test"))
        return "completed"

    surveyor = with_orbit_tools(SURVEYOR_ROLE, (*SURVEYOR_ROLE.tools.orbit, "list_findings"))
    session, _, _ = session_for(
        surveys, roles={**ROLES, SURVEYOR: surveyor}, store=store_with_saved()
    )
    await run(session, TaskSpec(prompt="Survey the findings.", role=SURVEYOR))
    await session.close()
    [reply] = heard
    assert reply.text.startswith("Planned commits: 1\n")
    assert reply.text.endswith(f"\n\n{SAVED_ENTRY}\n\nFindings: page 1 of 1.")


async def test_a_role_without_list_findings_is_refused_it() -> None:
    heard: list[Reply] = []

    async def codes(call: Call) -> TurnEndReason:
        await call("get_task")
        heard.append(await call("list_findings"))
        return "completed"

    session, _, _ = session_for(codes, store=store_with_saved())
    await run(session, TaskSpec(prompt="Add a flag."))
    await session.close()
    assert heard == [Reply("Your role (coder) can't use list_findings.", is_error=True)]


RECENT = "recent"
RECENT_LANDING = "abcdef0123"


def store_with_recent_landing() -> FakeStore:
    store = store_with_saved()
    landed_at = WHEN + timedelta(hours=1)
    landing = TaskState(
        id="1",
        task=TaskSpec(prompt="Add it"),
        status="completed",
        commit=RECENT_LANDING,
        ended_at=landed_at,
    )
    store.saved.append(
        SessionRecord(
            id=RECENT,
            name="new",
            created=landed_at,
            last_active=landed_at + timedelta(minutes=30),
            tasks=(landing,),
        )
    )
    return store


async def test_a_since_in_a_recent_session_reads_only_the_sessions_active_after_it() -> None:
    store = store_with_recent_landing()
    board, keeper, _ = tools_over(store)
    reply = await list_findings(board, keeper, since=RECENT_LANDING[:7])
    assert reply.text.startswith("Planned commits: 1\n")
    assert reply.text.endswith(f"\n\n{OPEN_ENTRY}\n\nFindings: page 1 of 1.")
    assert OPEN_ONLY not in reply.text
    assert store.task_states_listed == [RECENT]


async def test_a_since_git_knows_reads_only_the_sessions_active_after_its_commit() -> None:
    store = store_with_recent_landing()
    board, keeper, _ = tools_over(store)
    tree = FakeTree()
    tree.commit_times["fedcba9"] = WHEN - timedelta(hours=1)
    reply = await list_findings(board, keeper, tree, since="fedcba9")
    assert reply.text.endswith(f"\n\n{OPEN_ENTRY}\n{SAVED_ENTRY}\n\nFindings: page 1 of 1.")
    assert store.task_states_listed == [SAVED, RECENT]


async def test_without_since_every_saved_session_is_read() -> None:
    store = store_with_recent_landing()
    board, keeper, _ = tools_over(store)
    await list_findings(board, keeper)
    assert store.task_states_listed == [SAVED, RECENT]


async def test_when_landings_cant_be_listed_a_since_counts_from_the_open_session_alone() -> None:
    store = store_with_saved()
    store.list_failure = StoreFailed("The store is gone.")
    board, keeper, published = tools_over(store)
    reply = await list_findings(board, keeper, since="1234567")
    assert reply.text.startswith("Planned commits: 0\n")
    assert reply.text.endswith(f"\n{OPEN_ONLY}\n\nNo findings yet.")
    assert published.codes == [INTERNAL]


async def test_with_an_unreadable_session_in_the_window_a_since_the_open_one_lacks_is_refused() -> (
    None
):
    store = store_with_recent_landing()
    store.broken["broken"] = "Not JSON."
    board, keeper, _ = tools_over(store)
    reply = await list_findings(board, keeper, since=RECENT_LANDING[:7])
    assert reply == Reply(
        "No task in this workspace landed as abcdef0, and git knows no commit abcdef0.",
        is_error=True,
    )


async def test_a_since_lists_the_concern_of_a_coder_running_when_that_commit_landed() -> None:
    store = store_with_recent_landing()
    landed_at = WHEN + timedelta(hours=1)
    job = ReviewJob(
        commits=("fedcba9876",),
        round=1,
        kind=CommitReview(reviewed=("2",), concerns=(Concern("2", "retries aren't bounded"),)),
    )
    coder = TaskState(
        id="2",
        task=TaskSpec(prompt="Bound it"),
        status="completed",
        origin=PLANNER_ORIGIN,
        commit="fedcba9876",
        started_at=landed_at - timedelta(minutes=10),
        ended_at=landed_at + timedelta(minutes=10),
        findings=list_findings_by_task(start_review_group(job))["2"],
    )
    recent = store.saved[-1]
    store.saved[-1] = recent.model_copy(update={"tasks": (*recent.tasks, coder)})
    board, keeper, _ = tools_over(store)
    reply = await list_findings(board, keeper, since=RECENT_LANDING[:7])
    assert reply.text.startswith("Planned commits: 2\n")
    assert "\nCoders' concerns: 1\n\n" in reply.text
    assert (
        f"{RECENT} · task 2 · F1 · retries aren't bounded · coder · no kind · undecided"
        " · commit fedcba9" in reply.text
    )
