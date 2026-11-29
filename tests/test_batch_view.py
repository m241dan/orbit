"""The batches in the workspace picker and the batch view, without the screens showing them: their
rows, the workspaces they hide, and the batch view following the batches and opening a
repository's batch session."""

from typing import cast

from orbit.protocol import Attach, SessionSummary, WorkspaceEntry
from orbit.protocol.batches import (
    BatchFileError,
    BatchProblem,
    RepoProgress,
    RepoState,
    name_batch_session,
)
from orbit.tui.view.batches import NOT_STARTED, BatchList, find_batch_session, word_repo
from orbit.tui.view.workspaces import (
    ADD_PATH,
    START_BATCH,
    find_batched_workspaces,
    row_key,
    row_label,
    word_batch,
    word_file_error,
    workspace_rows,
)
from tests.batch_view_fakes import STAGES, BatchView, batch, held, progress

SWEEP_SESSION = SessionSummary(id="s1", name=name_batch_session("bug-sweep"))
TODAY = SessionSummary(id="t1", name="today", active=True)
W1 = WorkspaceEntry(id="W1", label="one", path="/src/one", sessions=(TODAY, SWEEP_SESSION))
W2 = WorkspaceEntry(id="W2", label="two", path="/src/two", sessions=(TODAY,))
W3 = WorkspaceEntry(id="W3", label="three", path="/src/three", sessions=())
HUB = WorkspaceEntry(id="H", label="hub", path="/src/hub", sessions=())
RUNNING_ONE = progress("/src/one", "running", "W1", stage=1, phase=3)
QUEUED_TWO = progress("/src/two", "queued")
SWEEP = batch((RUNNING_ONE, QUEUED_TWO))


def counted(**states: int) -> list[RepoProgress]:
    """Repositories in each of ``states``, as many as each says."""
    return [
        progress(f"/src/{state}{index}", cast(RepoState, state))
        for state, count in states.items()
        for index in range(count)
    ]


def test_a_batch_row_counts_done_running_and_stuck_leaving_out_zero_counts() -> None:
    repos = counted(done=37, running=4, stuck=2, queued=57)
    assert str(word_batch(batch(repos))) == (
        "Batch bug-sweep · running · 37/100 done · 4 running · 2 stuck"
    )


def test_a_batch_row_counts_failed_cloning_and_waiting_and_says_its_state() -> None:
    repos = counted(done=1, cloning=1, waiting=2, failed=1)
    assert str(word_batch(batch(repos, state="stopped"))) == (
        "Batch bug-sweep · stopped · 1/5 done · 1 running · 2 waiting · 1 failed"
    )
    assert str(word_batch(batch(counted(done=2), state="finished"))).startswith(
        "Batch bug-sweep · finished · 2/2 done"
    )


def test_a_batch_row_shows_brackets_and_drops_control_characters() -> None:
    label = word_batch(batch(counted(done=1), name="[b]sweep\x1b"))
    assert label.plain == "Batch [b]sweep · running · 1/1 done"
    assert label.spans == []


def test_a_batch_file_problem_drops_control_characters() -> None:
    problem = BatchProblem(severity="error", message="Stage [WIP]\x1b[2J Map has no done.")
    error = BatchFileError(kind="invalid", problems=(problem,))
    assert word_file_error(error) == "error: Stage [WIP][2J Map has no done."


def test_the_workspaces_a_batch_holds_are_its_served_repositories_and_its_hub() -> None:
    sweep = batch((RUNNING_ONE, QUEUED_TWO), hub="/src/hub/")
    assert find_batched_workspaces((sweep,), (W1, W2, W3, HUB)) == {"W1", "H"}


def test_a_hub_not_served_holds_no_workspace() -> None:
    sweep = batch((QUEUED_TWO,), hub="/src/elsewhere")
    assert find_batched_workspaces((sweep,), (W1, W2)) == set()


def test_the_picker_lists_batches_after_the_clones_hiding_their_workspaces() -> None:
    sweep = batch((RUNNING_ONE, progress("/src/two", "running", "W2")))
    rows = workspace_rows((W1, W2, W3), "/src/one", (), (sweep,))
    assert rows == (W3, sweep, START_BATCH, ADD_PATH)


def test_a_batch_row_has_its_own_key_and_label() -> None:
    assert row_key(SWEEP) == "batch bug-sweep"
    assert str(row_label(SWEEP)) == "Batch bug-sweep · running · 0/2 done · 1 running"


def test_a_repository_row_names_its_workspace_stage_state_and_phase() -> None:
    label = word_repo(RUNNING_ONE, STAGES, (W1,))
    assert str(label) == "one · stage 2/2 Find bugs · running · phase 3"


def test_a_repository_not_served_shows_its_entry_without_a_phase() -> None:
    assert str(word_repo(QUEUED_TWO, STAGES, (W1,))) == "/src/two · stage 1/2 Map · queued"


def test_a_repository_row_gives_the_reason_it_is_stuck_failed_or_waiting() -> None:
    stuck = held("/src/one", "stuck", "the planner planned nothing more", "W1")
    failed = held("/src/x", "failed", "not a git repository")
    done = held("/src/one", "done", "ignored", "W1").model_copy(update={"stage": 2})
    assert str(word_repo(stuck, STAGES, (W1,))) == (
        "one · stage 1/2 Map · stuck: the planner planned nothing more"
    )
    assert str(word_repo(failed, STAGES, ())) == (
        "/src/x · stage 1/2 Map · failed: not a git repository"
    )
    assert str(word_repo(done, STAGES, (W1,))) == "one · stage 2/2 Find bugs · done"


def test_a_repository_row_of_a_batch_without_stages_says_so_plainly() -> None:
    assert str(word_repo(QUEUED_TWO, (), ())) == "/src/two · stage 0/0 · queued"


def test_a_repository_row_shows_brackets_as_written() -> None:
    label = word_repo(progress("/src/[b]x", "queued"), STAGES, ())
    assert label.plain.startswith("/src/[b]x")
    assert label.spans == []


def test_the_batch_session_is_found_in_the_repository_s_workspace() -> None:
    assert find_batch_session(RUNNING_ONE, "bug-sweep", (W1,)) == Attach(
        workspace="W1", session="s1"
    )


def test_a_repository_without_a_workspace_or_batch_session_has_none() -> None:
    assert find_batch_session(QUEUED_TWO, "bug-sweep", (W1, W2)) is None
    assert find_batch_session(progress("/src/two", "running", "W2"), "bug-sweep", (W2,)) is None
    assert find_batch_session(RUNNING_ONE, "other", (W1,)) is None


def test_the_batch_view_lists_its_title_and_a_row_per_repository() -> None:
    listed = BatchList(BatchView(), "bug-sweep", (SWEEP,), (W1, W2))
    assert str(listed.title) == "Batch bug-sweep · running · 0/2 done · 1 running"
    assert listed.keys == ("/src/one", "/src/two")
    assert [str(label) for label in listed.labels] == [
        "one · stage 2/2 Find bugs · running · phase 3",
        "/src/two · stage 1/2 Map · queued",
    ]


def test_the_batch_view_updates_a_row_in_place_keeping_the_highlight() -> None:
    view = BatchView()
    listed = BatchList(view, "bug-sweep", (SWEEP,), (W1, W2))
    view.highlighted = 1
    stuck = held("/src/two", "stuck", "depth changed", "W2")
    listed.show((batch((RUNNING_ONE, stuck)),), (W1, W2))
    assert view.rows[1] == "two · stage 1/2 Map · stuck: depth changed"
    assert view.title == "Batch bug-sweep · running · 0/2 done · 1 running · 1 stuck"
    assert view.highlighted == 1


def test_the_batch_view_shows_nothing_before_it_is_mounted() -> None:
    view = BatchView(mounted=False)
    listed = BatchList(view, "bug-sweep", (SWEEP,), (W1,))
    listed.show((SWEEP,), (W1,))
    assert view.rows == []
    assert view.dismissed == []


def test_the_batch_view_goes_back_once_its_batch_is_gone() -> None:
    view = BatchView()
    listed = BatchList(view, "bug-sweep", (SWEEP,), (W1,))
    listed.show((), (W1,))
    assert view.dismissed == [None]
    assert listed.keys == ()
    assert listed.labels == ()
    assert str(listed.title) == ""


def test_picking_a_running_repository_closes_with_its_batch_session() -> None:
    view = BatchView()
    BatchList(view, "bug-sweep", (SWEEP,), (W1, W2)).choose(0)
    assert view.dismissed == [Attach(workspace="W1", session="s1")]


def test_picking_a_queued_repository_says_it_is_not_started_yet() -> None:
    view = BatchView()
    BatchList(view, "bug-sweep", (SWEEP,), (W1, W2)).choose(1)
    assert view.note == NOT_STARTED == "Not started yet."
    assert view.dismissed == []


def test_going_back_closes_with_nothing() -> None:
    view = BatchView()
    BatchList(view, "bug-sweep", (SWEEP,), ()).back()
    assert view.dismissed == [None]


def test_the_batch_view_picks_up_a_workspace_served_while_it_is_open() -> None:
    view = BatchView()
    sweep = batch((RUNNING_ONE, progress("/src/two", "running", "W2")))
    listed = BatchList(view, "bug-sweep", (sweep,), (W1,))
    served = W2.model_copy(
        update={"sessions": (TODAY, SessionSummary(id="s2", name=SWEEP_SESSION.name))}
    )
    listed.show((sweep,), (W1, served))
    assert view.rows[1] == "two · stage 1/2 Map · running"
    listed.choose(1)
    assert view.dismissed == [Attach(workspace="W2", session="s2")]
