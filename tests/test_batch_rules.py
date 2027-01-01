import pytest

from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.domain.batches import (
    NOT_REPOSITORY,
    NOT_SERVED,
    OWNED,
    SESSION_BUSY,
    START_FAILED,
    Hold,
    Open,
    can_free_waiting,
    choose_opening,
    end_stage,
    fail_start,
    find_add_failure,
    free_start,
    hold_repo,
    is_relaunched,
    is_waiting,
    mark,
    mark_served,
    move_repo,
    pick_freed,
    pick_starts,
    pick_waiting,
    put_repo,
    refuse_opening,
    word_outcome,
    word_stage_message,
)
from orbit.protocol import (
    AUTO_DONE,
    AUTO_NOTHING_LANDED,
    AUTO_PHASE_CAP,
    AUTO_PLANNED_NOTHING,
    AUTO_PLANNER_FAILED,
    AUTO_SCENARIOS_STUCK,
    BUSY,
    UNKNOWN,
    ActivateSession,
    AutoEnded,
    CommandAccepted,
    CommandRefused,
    Event,
    NewSession,
    OwnershipTaken,
    SessionState,
    SessionStateChanged,
    SessionSummary,
    WorkspaceEntry,
)
from orbit.protocol.batches import BatchState, BatchSummary, RepoProgress, RepoState
from tests.batch_fakes import STAGES, progress, summary


def batch(*repos: RepoProgress, parallel: int = 2, state: BatchState = "running") -> BatchSummary:
    made = summary("bug-sweep", *repos)
    return made.model_copy(
        update={"state": state, "spec": made.spec.model_copy(update={"parallel": parallel})}
    )


def entries(repos: tuple[RepoProgress, ...]) -> list[str]:
    return [repo.repo for repo in repos]


@pytest.mark.parametrize(
    ("states", "starting", "picked"),
    [
        (("queued", "queued", "queued"), (), ["/a", "/b"]),
        (("running", "queued", "queued"), (), ["/b"]),
        (("waiting", "cloning", "queued"), (), []),
        (("queued", "queued", "queued"), ("/a",), ["/b"]),
        (("stuck", "done", "queued"), (), ["/c"]),
        (("failed", "queued", "queued"), (), ["/b", "/c"]),
    ],
)
def test_the_places_left_free_are_filled_in_list_order(
    states: tuple[RepoState, ...], starting: tuple[str, ...], picked: list[str]
) -> None:
    repos = tuple(progress(f"/{name}", state) for name, state in zip("abc", states, strict=True))
    assert entries(pick_starts(batch(*repos), starting)) == picked


def test_a_repository_picked_up_again_goes_to_the_front_of_the_line() -> None:
    repos = (progress("/a"), progress("/b"), progress("/c", stage=1))
    assert entries(pick_starts(batch(*repos, parallel=2), ())) == ["/c", "/a"]


@pytest.mark.parametrize("state", ["stopped", "finished"])
def test_a_batch_not_running_starts_nothing(state: BatchState) -> None:
    assert pick_starts(batch(progress("/a"), state=state), ()) == ()


@pytest.mark.parametrize(
    ("before", "outcome", "after"),
    [
        (progress("/a", "running"), AUTO_DONE, progress("/a", "running", stage=1)),
        (progress("/a", "running", stage=1), AUTO_DONE, progress("/a", "done", stage=1, phase=4)),
        (
            progress("/a", "running"),
            AUTO_NOTHING_LANDED,
            progress("/a", "stuck", "a phase landed nothing", phase=4),
        ),
        (progress("/a", "stuck", "x"), AUTO_DONE, progress("/a", "queued", stage=1)),
        (
            progress("/a", "stuck", "x", stage=1),
            AUTO_DONE,
            progress("/a", "done", stage=1, phase=4),
        ),
        (
            progress("/a", "stuck", "x"),
            AUTO_PHASE_CAP,
            progress("/a", "stuck", word_outcome(AUTO_PHASE_CAP), phase=4),
        ),
        (progress("/a", "waiting", OWNED), AUTO_DONE, progress("/a", "waiting", OWNED)),
        (progress("/a", "done", stage=1), AUTO_DONE, progress("/a", "done", stage=1)),
    ],
)
def test_auto_ending_a_stage_moves_the_repository_on(
    before: RepoProgress, outcome: str, after: RepoProgress
) -> None:
    assert end_stage(before, outcome, 4, len(STAGES)) == after


@pytest.mark.parametrize(
    ("outcome", "words"),
    [
        (AUTO_PHASE_CAP, "auto reached its phase cap without a message from you"),
        (AUTO_NOTHING_LANDED, "a phase landed nothing"),
        (AUTO_PLANNED_NOTHING, "the planner planned nothing more"),
        (AUTO_SCENARIOS_STUCK, "approved scenarios couldn't pass"),
        (AUTO_PLANNER_FAILED, "the planner's turn failed"),
        ("depth_changed", "auto stopped: depth_changed"),
    ],
)
def test_each_way_auto_stops_short_is_put_in_words(outcome: str, words: str) -> None:
    assert word_outcome(outcome) == words


def test_an_outcome_with_a_reason_is_worded_with_it() -> None:
    words = word_outcome(AUTO_PLANNER_FAILED, "It crashed.")
    assert words == "the planner's turn failed: It crashed."


def test_a_failed_planner_marks_its_running_repository_stuck_with_the_error() -> None:
    moved = end_stage(progress("/a", "running"), AUTO_PLANNER_FAILED, 1, len(STAGES), "Boom.")
    assert moved == progress("/a", "stuck", "the planner's turn failed: Boom.", phase=1)


def test_a_stage_message_is_its_goal_then_its_definition_of_done() -> None:
    assert word_stage_message(STAGES[0]) == (
        "Survey the repository.\n\nDefinition of done: A bundle describes it."
    )


@pytest.mark.parametrize(
    ("before", "states", "after"),
    [
        ("running", ("done", "stuck"), "finished"),
        ("running", ("done", "running"), "running"),
        ("finished", ("queued", "stuck"), "running"),
        ("finished", ("done", "failed"), "finished"),
        ("stopped", ("done", "failed"), "stopped"),
        ("stopped", ("queued", "failed"), "stopped"),
    ],
)
def test_a_batch_is_finished_once_every_repository_is_settled(
    before: BatchState, states: tuple[RepoState, RepoState], after: BatchState
) -> None:
    kept = batch(progress("/a", "running"), progress("/b", states[1]), state=before)
    moved = put_repo(kept, progress("/a", states[0]))
    assert (moved.state, [repo.state for repo in moved.repos]) == (after, list(states))


def test_moving_a_repository_the_batch_doesnt_list_changes_nothing() -> None:
    kept = batch(progress("/a"))
    assert move_repo(kept, "/b", lambda repo: repo.model_copy(update={"state": "done"})) == kept


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        ("cloning", ""),
        ("running", ""),
        ("failed", "clone failed"),
        ("waiting", SESSION_BUSY),
        ("stuck", NOT_SERVED),
    ],
)
def test_marking_a_repository_sets_its_state_and_reason_and_keeps_the_rest(
    state: RepoState, reason: str
) -> None:
    served = RepoProgress(
        repo="/a", workspace_id="one", stage=1, state="queued", reason="before", phase=2, added=True
    )
    assert mark(served, state, reason) == served.model_copy(
        update={"state": state, "reason": reason}
    )


def test_marking_a_repository_without_a_reason_clears_its_reason() -> None:
    assert mark(progress("/a", "stuck", "before"), "running").reason == ""


def test_a_repository_the_batch_added_stays_added() -> None:
    added = mark_served(progress("/a"), "one", added=True)
    assert mark_served(added, "one", added=False).added


def _session(name: str, *, active: bool = False, state: SessionState = "idle") -> SessionSummary:
    return SessionSummary(id=name.replace(" ", "-"), name=name, active=active, state=state)


def _workspace(*sessions: SessionSummary, read_only: bool = False) -> WorkspaceEntry:
    return WorkspaceEntry(id="one", label="one", read_only=read_only, sessions=sessions)


@pytest.mark.parametrize(
    ("workspace", "opening"),
    [
        (None, Hold("stuck", NOT_SERVED)),
        (_workspace(_session("today", active=True), read_only=True), Hold("waiting", OWNED)),
        (
            _workspace(_session("today", active=True, state="running")),
            Hold("waiting", SESSION_BUSY),
        ),
        (_workspace(_session("today")), Hold("waiting", SESSION_BUSY)),
        (
            _workspace(_session("batch: bug-sweep", active=True, state="running")),
            Open("batch:-bug-sweep", None),
        ),
        (
            _workspace(_session("today", active=True)),
            Open("today", NewSession(name="batch: bug-sweep")),
        ),
        (
            _workspace(_session("today", active=True), _session("batch: bug-sweep")),
            Open("today", ActivateSession(session="batch:-bug-sweep")),
        ),
    ],
)
def test_a_batch_session_is_opened_once_the_workspace_lets_it(
    workspace: WorkspaceEntry | None, opening: Hold | Open
) -> None:
    assert choose_opening(workspace, "bug-sweep") == opening


@pytest.mark.parametrize(
    ("hold", "state"), [(Hold("waiting", OWNED), "waiting"), (Hold("stuck", NOT_SERVED), "stuck")]
)
def test_a_hold_puts_the_repository_in_its_state_for_its_reason(hold: Hold, state: str) -> None:
    held = hold_repo(progress("/a"), hold)
    assert (held.state, held.reason) == (state, hold.reason)


@pytest.mark.parametrize(
    ("code", "after"),
    [
        (BUSY, progress("/a", "waiting", SESSION_BUSY)),
        (UNKNOWN, progress("/a", "stuck", "No session gone.")),
    ],
)
def test_a_refused_opening_waits_while_busy_else_is_stuck(code: str, after: RepoProgress) -> None:
    assert refuse_opening(progress("/a"), code, "No session gone.") == after


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (progress("/a", "cloning"), progress("/a", "failed", "gone")),
        (
            mark_served(progress("/a", "cloning"), "one", added=True),
            mark_served(progress("/a"), "one", added=True),
        ),
        (progress("/a", "running", stage=1), progress("/a", "stuck", "gone", stage=1)),
        (progress("/a", "waiting", SESSION_BUSY), progress("/a")),
        (progress("/a"), progress("/a")),
        (progress("/a", "stuck", "x"), progress("/a", "stuck", "x")),
    ],
)
def test_a_start_failing_partway_frees_the_place_it_took(
    before: RepoProgress, after: RepoProgress
) -> None:
    assert fail_start(before, "gone") == after


def test_a_start_failing_without_a_message_says_it_failed() -> None:
    assert fail_start(progress("/a", "running"), "") == progress("/a", "stuck", START_FAILED)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (progress("/a", "cloning"), progress("/a", "failed", "gone")),
        (progress("/a", "running"), progress("/a", "stuck", "gone")),
        (progress("/a", "waiting", SESSION_BUSY), progress("/a")),
        (progress("/a"), None),
        (progress("/a", "done", stage=1), None),
        (progress("/a", "stuck", "x"), None),
        (progress("/a", "failed", "x"), None),
    ],
)
def test_a_failed_start_frees_a_place_only_for_a_repository_in_flight(
    before: RepoProgress, after: RepoProgress | None
) -> None:
    assert free_start(before, "gone") == after


def _changed(*, active: bool, state: SessionState) -> SessionStateChanged:
    return SessionStateChanged(session="today", active=active, state=state, viewers=0)


@pytest.mark.parametrize(
    ("event", "frees"),
    [
        (_changed(active=False, state="idle"), False),
        (_changed(active=True, state="idle"), True),
        (_changed(active=True, state="running"), False),
        (OwnershipTaken(), True),
        (AutoEnded(outcome=AUTO_DONE, phases=1, summary=""), False),
    ],
)
def test_only_the_open_session_going_idle_or_a_takeover_frees_a_waiting_repository(
    event: Event, frees: bool
) -> None:
    assert can_free_waiting(event) == frees


def _served(repo: RepoProgress, workspace_id: str) -> RepoProgress:
    return repo.model_copy(update={"workspace_id": workspace_id})


def test_the_repositories_waiting_in_a_workspace_are_picked_to_start_again() -> None:
    repos = (
        _served(progress("/a", "waiting", SESSION_BUSY), "one"),
        _served(progress("/b", "waiting", OWNED), "two"),
        _served(progress("/c", "running"), "one"),
        progress("/d", "waiting", SESSION_BUSY),
        _served(progress("/e", "waiting", OWNED), "one"),
    )
    assert entries(pick_waiting(batch(*repos), "one")) == ["/a", "/e"]


@pytest.mark.parametrize("state", ["stopped", "finished"])
def test_a_batch_not_running_picks_none_waiting(state: BatchState) -> None:
    waiting = _served(progress("/a", "waiting", SESSION_BUSY), "one")
    assert pick_waiting(batch(waiting, state=state), "one") == ()


@pytest.mark.parametrize(
    ("repo", "state", "waits"),
    [
        (_served(progress("/a", "waiting", SESSION_BUSY), "one"), "running", True),
        (progress("/a", "waiting", SESSION_BUSY), "running", False),
        (_served(progress("/a", "running"), "one"), "running", False),
        (_served(progress("/a", "waiting", SESSION_BUSY), "one"), "stopped", False),
    ],
)
def test_a_repository_waits_only_when_served_waiting_in_a_running_batch(
    repo: RepoProgress, state: BatchState, waits: bool
) -> None:
    assert is_waiting(batch(repo, state=state), repo) == waits


@pytest.mark.parametrize(
    ("repo", "starting", "freed"),
    [
        (_served(progress("/a", "running"), "one"), ("/a",), ["/a"]),
        (progress("/a", "cloning"), ("/a",), ["/a"]),
        (_served(progress("/a", "running"), "two"), ("/a",), []),
        (_served(progress("/a", "running"), "one"), (), []),
    ],
)
def test_a_freed_workspace_may_affect_the_repositories_being_started_in_it_or_unserved(
    repo: RepoProgress, starting: tuple[str, ...], freed: list[str]
) -> None:
    assert list(pick_freed(batch(repo), starting, "one")) == freed


_REPOSITORY = PathFacts(kind="repository", resolved="/src/one")
_PLAIN = PathFacts(kind="not_repository", resolved="/src/one")
_REFUSED = CommandRefused(command_id="add", code=UNKNOWN, message="Can't add /src/one.")


@pytest.mark.parametrize(
    ("answer", "workspace_id", "facts", "failure"),
    [
        (_REFUSED, None, _REPOSITORY, "Can't add /src/one."),
        (CommandAccepted(command_id="add"), None, _REPOSITORY, NOT_SERVED),
        (CommandAccepted(command_id="add"), "one", _PLAIN, NOT_REPOSITORY),
        (CommandAccepted(command_id="add"), "one", _REPOSITORY, None),
    ],
)
def test_adding_a_path_fails_when_refused_not_served_or_not_a_repository(
    answer: CommandAccepted | CommandRefused,
    workspace_id: str | None,
    facts: PathFacts,
    failure: str | None,
) -> None:
    assert find_add_failure(answer, workspace_id, facts) == failure


@pytest.mark.parametrize(
    ("moved", "relaunched"),
    [
        (progress("/a", "running", stage=1), True),
        (progress("/a", "done", stage=1), False),
        (progress("/a", "stuck", "x"), False),
        (progress("/a", "queued", stage=1), False),
    ],
)
def test_a_repository_an_ending_leaves_running_starts_its_next_stage(
    moved: RepoProgress, relaunched: bool
) -> None:
    assert is_relaunched(moved) == relaunched
