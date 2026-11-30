"""The workspace picker's rows, labels and hints."""

import pytest

from orbit.protocol import (
    Activity,
    AddWorkspace,
    AgentRef,
    RemoveWorkspace,
    SessionStateChanged,
    SessionSummary,
    WorkspaceCloning,
    WorkspaceEntry,
    looks_like_url,
)
from orbit.tui.view.common import kept_highlight, picker_hint
from orbit.tui.view.workspaces import (
    ADD_PATH,
    LIST_HINT,
    PATH_HINT,
    REMOVE_MESSAGE,
    START_BATCH,
    STARTUP_HINT,
    WORKSPACES_HINTS,
    add_command,
    added_workspace,
    agents_summary,
    clone_label,
    preselected,
    removal,
    remove_choices,
    remove_title,
    row_key,
    row_label,
    with_clone,
    with_states,
    without_clone,
    workspace_at,
    workspace_label,
    workspace_rows,
)

TODAY = SessionSummary(id="s", name="today", active=True)
EARLIER = SessionSummary(id="e", name="earlier")
A = WorkspaceEntry(id="a", label="repoA", path="/src/repoA", sessions=(EARLIER, TODAY))
B = WorkspaceEntry(id="b", label="repoB", path="/src/repoB", sessions=())
CLONE = WorkspaceEntry(id="c", label="proj", path="/srv/clones/proj", managed=True, sessions=())
CLONING = WorkspaceCloning(
    url="https://github.com/o/proj.git", name="proj", phase="Receiving objects"
)
# Another clone the server names as it does CLONING.
NAMESAKE = WorkspaceCloning(url="git@host:o/proj.git", name="proj", phase="Counting objects")


def test_rows_list_the_served_workspaces_then_adding_a_path() -> None:
    assert workspace_rows((A, B), "/src/repoA") == (A, B, START_BATCH, ADD_PATH)


def test_rows_list_the_clones_under_way_before_adding_a_path() -> None:
    assert workspace_rows((A,), "/src/repoA", (CLONING,)) == (A, CLONING, START_BATCH, ADD_PATH)


def test_rows_offer_to_add_the_repository_first_while_it_is_not_served() -> None:
    assert workspace_rows((A, B), "/src/repoC") == (
        AddWorkspace(path="/src/repoC"),
        A,
        B,
        START_BATCH,
        ADD_PATH,
    )


def test_rows_without_a_repository_offer_none_to_add() -> None:
    assert workspace_rows((A,), None) == (A, START_BATCH, ADD_PATH)


def test_the_workspace_at_the_repository_is_preselected() -> None:
    assert preselected((A, B, ADD_PATH), "/src/repoB") == 1


def test_without_one_at_the_repository_the_first_row_is_preselected() -> None:
    assert preselected((AddWorkspace(path="/src/repoC"), A, ADD_PATH), "/src/repoC") == 0
    assert preselected((A, B, ADD_PATH), None) == 0


def test_without_a_repository_a_workspace_without_a_path_is_not_preselected() -> None:
    pathless = WorkspaceEntry(id="p", label="local", path=None, sessions=())
    assert preselected((A, pathless, ADD_PATH), None) == 0


def test_the_workspace_at_a_repository_is_the_one_at_its_path() -> None:
    assert workspace_at((A, B), "/src/repoB") == B
    assert workspace_at((A, B), "/src/repoC") is None


def test_no_workspace_is_at_no_repository_even_one_without_a_path() -> None:
    pathless = WorkspaceEntry(id="p", label="local", path=None, sessions=())
    assert workspace_at((pathless, A), None) is None


def test_a_workspace_row_names_its_path_and_active_session_with_its_state() -> None:
    assert workspace_label(A) == "repoA · /src/repoA · today, idle"


def test_a_running_read_only_workspace_says_so() -> None:
    running = TODAY.model_copy(update={"state": "running"})
    entry = A.model_copy(update={"sessions": (running,), "read_only": True})
    assert workspace_label(entry) == "repoA · /src/repoA · today, running · read-only"


def test_a_workspace_without_a_path_or_active_session_shows_its_label() -> None:
    assert workspace_label(WorkspaceEntry(id="w", label="here", sessions=())) == "here"


def agent(workspace: str, role: str, number: int = 1) -> AgentRef:
    return AgentRef(
        workspace=workspace, session="s", agent_id=f"agent-{number}", role=role, task_id="t"
    )


def test_a_workspace_row_counts_its_running_agents_by_role() -> None:
    agents = (agent("a", "reviewer", 1), agent("a", "coder", 2), agent("a", "coder", 3))
    others = (agent("b", "planner"),)
    label = "repoA · /src/repoA · today, idle · 2 coders · 1 reviewer"
    assert workspace_label(A, (*agents, *others)) == label


def test_a_workspace_row_without_running_agents_has_no_agents_note() -> None:
    assert workspace_label(B, (agent("a", "coder"),)) == "repoB · /src/repoB"


@pytest.mark.parametrize(
    ("position", "note"), [(2, "waiting: 2nd"), (1, "waiting: next"), (None, "waiting")]
)
def test_a_workspace_row_says_where_its_active_session_waits_for_a_coder(
    position: int | None, note: str
) -> None:
    wait = Activity(kind="waiting_for_coder", position=position)
    waiting = TODAY.model_copy(update={"state": "running", "activity": (wait,)})
    entry = A.model_copy(update={"sessions": (waiting,), "read_only": True})
    label = f"repoA · /src/repoA · today, running · 1 coder · {note} · read-only"
    assert workspace_label(entry, (agent("a", "coder"),)) == label


def test_the_agents_summary_counts_one_role() -> None:
    assert agents_summary(("coder",)) == "1 coder"


def test_the_agents_summary_lists_roles_in_their_order() -> None:
    roles = ("planner", "reviewer", "coder", "coder")
    assert agents_summary(roles) == "2 coders · 1 reviewer · 1 planner"


def test_the_agents_summary_lists_every_built_in_role_then_others() -> None:
    roles = ("auditor", "planner", "style-reviewer", "reviewer", "coder")
    summary = "1 coder · 1 reviewer · 1 planner · 1 auditor · 1 style reviewer"
    assert agents_summary(roles) == summary


def test_the_agents_summary_of_none_is_empty() -> None:
    assert agents_summary(()) == ""


def test_row_labels() -> None:
    assert row_label(AddWorkspace(path="/src/repoC")) == "Add /src/repoC"
    assert row_label(B) == "repoB · /src/repoB"
    assert row_label(B, (agent("b", "coder"),)) == "repoB · /src/repoB · 1 coder"
    assert row_label(ADD_PATH) == "Add a path or URL…"
    assert row_label(START_BATCH) == "Start a batch from a file…"
    assert row_label(CLONING) == "Cloning proj… Receiving objects"


def test_a_clones_row_is_keyed_by_its_url() -> None:
    assert row_key(CLONING) == "cloning https://github.com/o/proj.git"


@pytest.mark.parametrize(
    "text",
    ["https://github.com/o/r", "git@github.com:o/r.git", "/srv/repo", "git@host:", "https://x y"],
)
def test_text_is_added_as_a_url_exactly_when_the_server_takes_it_as_one(text: str) -> None:
    expected = AddWorkspace(url=text) if looks_like_url(text) else AddWorkspace(path=text)
    assert add_command(text) == expected


def test_a_url_is_added_as_one() -> None:
    assert add_command("git@github.com:o/r.git") == AddWorkspace(url="git@github.com:o/r.git")


@pytest.mark.parametrize("text", ["/srv/repo", "git@host:", "https://x y"])
def test_a_path_or_partial_url_is_added_as_a_path(text: str) -> None:
    assert add_command(text) == AddWorkspace(path=text)


def test_a_clone_shows_how_far_through_its_phase_it_is() -> None:
    progress = CLONING.model_copy(update={"percent": 42})
    assert clone_label(progress) == "Cloning proj… 42%"


def test_a_clone_the_server_doesnt_name_shows_its_url() -> None:
    unnamed = CLONING.model_copy(update={"name": None})
    assert clone_label(unnamed) == "Cloning https://github.com/o/proj.git… Receiving objects"


def test_a_clones_progress_takes_the_place_of_its_last() -> None:
    other = WorkspaceCloning(url="git@host:o/other.git", phase="Counting objects")
    progress = CLONING.model_copy(update={"percent": 42})
    assert with_clone((CLONING, other), progress) == (progress, other)


def test_a_new_clones_progress_goes_after_the_others() -> None:
    other = WorkspaceCloning(url="git@host:o/other.git", phase="Counting objects")
    assert with_clone((CLONING,), other) == (CLONING, other)


def test_a_clone_served_drops_its_urls_row_alone() -> None:
    served = CLONING.model_copy(update={"workspace": "c"})
    assert with_clone((CLONING, NAMESAKE), served) == (NAMESAKE,)


def test_a_clone_served_that_has_no_row_adds_none() -> None:
    served = CLONING.model_copy(update={"workspace": "c"})
    assert with_clone((NAMESAKE,), served) == (NAMESAKE,)


def test_a_clone_failing_drops_its_urls_row_alone() -> None:
    assert without_clone((CLONING, NAMESAKE), CLONING.url) == (NAMESAKE,)


def test_removing_asks_about_the_workspace_by_its_label() -> None:
    assert remove_title(A) == "Stop serving repoA"
    assert REMOVE_MESSAGE.startswith("Its sessions can be kept")


def test_removing_offers_to_keep_or_delete_its_sessions_or_cancel() -> None:
    assert remove_choices(A) == ("Keep its sessions", "Delete its sessions too", "Cancel")


def test_removing_a_clone_names_the_directory_deleting_it_deletes() -> None:
    assert remove_choices(CLONE)[1] == (
        "Delete its sessions too, and its clone directory /srv/clones/proj"
    )


def test_each_choice_removes_keeping_or_deleting_its_sessions_or_nothing() -> None:
    assert removal(A, 0) == RemoveWorkspace(workspace="a")
    assert removal(A, 1) == RemoveWorkspace(workspace="a", purge=True)
    assert removal(A, 2) is None


def test_the_workspace_added_is_the_one_at_its_path() -> None:
    assert added_workspace((A, B), "/src/repoB") == B


def test_a_new_workspace_elsewhere_is_not_the_one_added() -> None:
    assert added_workspace((A, B), "/src/repoC/sub") is None


def test_no_workspace_is_added_until_one_is_listed() -> None:
    assert added_workspace((A,), "/src/repoB/sub") is None


def test_the_workspace_added_is_the_one_containing_the_path() -> None:
    assert added_workspace((B, A), "/src/repoA/sub") == A
    assert added_workspace((B, A), "/src/repoA/") == A


def test_the_deepest_workspace_containing_the_path_is_added() -> None:
    inner = WorkspaceEntry(id="i", label="inner", path="/src/repoA/inner", sessions=())
    assert added_workspace((A, inner), "/src/repoA/inner/sub") == inner


def test_a_sibling_with_a_longer_name_does_not_contain_the_path() -> None:
    sibling = WorkspaceEntry(id="ab", label="repoAB", path="/src/repoAB", sessions=())
    assert added_workspace((A, sibling), "/src/repoAB/sub") == sibling
    assert added_workspace((A,), "/src/repoAB") is None


def test_the_new_workspace_containing_the_path_is_added_over_another_new_one() -> None:
    assert added_workspace((A, B), "/src/repoB/sub") == B


def test_a_workspace_without_a_path_contains_none() -> None:
    pathless = WorkspaceEntry(id="p", label="local", path=None, sessions=())
    assert added_workspace((pathless,), "/src/repoA") is None


def test_dot_dot_in_the_path_leads_to_the_workspace_it_names() -> None:
    c = WorkspaceEntry(id="c", label="repoC", path="/src/repoC", sessions=())
    assert added_workspace((A, c), "/src/repoA/../repoC") == c
    assert added_workspace((A,), "/src/repoC/../repoA/sub") == A


def test_dot_in_the_path_is_ignored() -> None:
    assert added_workspace((B, A), "/src/./repoA/sub") == A
    assert added_workspace((B, A), "/src/repoA/./sub") == A


def test_dot_dot_out_of_a_workspace_served_does_not_match_it() -> None:
    assert added_workspace((A, B), "/src/repoA/../repoB") == B
    assert added_workspace((A,), "/src/repoA/../repoB") is None


def test_duplicate_slashes_in_the_path_are_collapsed() -> None:
    assert added_workspace((B, A), "/src//repoA") == A


def test_session_states_change_in_every_workspace() -> None:
    changed = SessionStateChanged(session="s", active=True, state="running", viewers=1)
    [a, b] = with_states((A, B), changed)
    assert a.sessions[1].state == "running" and a.sessions[0] == EARLIER
    assert b == B


def test_hints() -> None:
    assert picker_hint(WORKSPACES_HINTS, startup=False, box=None) == LIST_HINT
    assert picker_hint(WORKSPACES_HINTS, startup=True, box=None) == STARTUP_HINT
    assert PATH_HINT == "enter add · esc back"


def test_row_keys_tell_rows_apart_by_workspace_or_path() -> None:
    assert row_key(A) == row_key(A.model_copy(update={"sessions": ()})) == "a"
    assert row_key(AddWorkspace(path="/src/a")) == "add /src/a"
    assert row_key(ADD_PATH) is None
    assert row_key(START_BATCH) == "start batch"


def test_relisting_with_no_row_highlighted_highlights_none() -> None:
    keys = tuple(map(row_key, workspace_rows((A, B), None)))
    assert kept_highlight(keys, None, keys) is None


def test_relisting_without_the_last_workspace_highlighted_keeps_it_off_adding_a_path() -> None:
    shown = tuple(map(row_key, workspace_rows((A, B), None)))
    keys = tuple(map(row_key, workspace_rows((A,), None)))
    assert kept_highlight(shown, 1, keys) == 1


def test_a_workspace_row_says_where_its_active_sessions_checks_wait() -> None:
    wait = Activity(kind="waiting_for_checks", position=2)
    waiting = TODAY.model_copy(update={"state": "running", "activity": (wait,)})
    entry = A.model_copy(update={"sessions": (waiting,), "read_only": True})
    label = "repoA · /src/repoA · today, running · 1 coder · waiting: 2nd · read-only"
    assert workspace_label(entry, (agent("a", "coder"),)) == label


def test_a_workspace_row_says_its_active_session_waits_for_memory() -> None:
    wait = Activity(kind="waiting_for_memory", free_bytes=1, needed_bytes=2)
    waiting = TODAY.model_copy(update={"state": "running", "activity": (wait,)})
    entry = A.model_copy(update={"sessions": (waiting,)})
    label = "repoA · /src/repoA · today, running · 1 coder · waiting: memory"
    assert workspace_label(entry, (agent("a", "coder"),)) == label
