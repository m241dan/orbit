"""The lookups the server and its frontends share: the workspace with an id, a workspace's session
of a name, and the batch session of a batch's repository."""

import pytest

from orbit.protocol import SessionSummary, WorkspaceEntry, find_session_named, find_workspace
from orbit.protocol.batches import RepoProgress, find_batch_session, name_batch_session

SWEEP = SessionSummary(id="s1", name=name_batch_session("bug-sweep"))
TODAY = SessionSummary(id="t1", name="today", active=True)
W1 = WorkspaceEntry(id="W1", label="one", sessions=(TODAY, SWEEP))
W2 = WorkspaceEntry(id="W2", label="two", sessions=(TODAY,))
WORKSPACES = (W1, W2)


@pytest.mark.parametrize(
    ("workspace_id", "expected"),
    [("W2", W2), ("W9", None), (None, None)],
    ids=["listed", "unlisted", "none"],
)
def test_a_workspace_is_found_by_its_id_only_when_listed(
    workspace_id: str | None, expected: WorkspaceEntry | None
) -> None:
    assert find_workspace(WORKSPACES, workspace_id) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [("today", TODAY), ("other", None)],
    ids=["present", "absent"],
)
def test_a_session_is_found_by_its_name_only_when_the_workspace_keeps_it(
    name: str, expected: SessionSummary | None
) -> None:
    assert find_session_named(W1, name) == expected


@pytest.mark.parametrize(
    ("workspace_id", "expected"),
    [(None, None), ("W2", None), ("W1", SWEEP)],
    ids=["no workspace", "without the session", "with the session"],
)
def test_a_batch_session_is_found_once_served_and_kept(
    workspace_id: str | None, expected: SessionSummary | None
) -> None:
    progress = RepoProgress(
        repo="/src/one", workspace_id=workspace_id, stage=0, state="running", reason="", phase=0
    )
    assert find_batch_session(WORKSPACES, progress, "bug-sweep") == expected
