"""The rules for purging a workspace: what deleting a clone would lose, refusing then or while
another orbit owns it, and what forgetting one says it deleted."""

import pytest

from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.purging import (
    Purged,
    PurgeLosses,
    check_purgeable,
    word_checkout_losses,
    word_clone_losses,
    word_forgotten,
    word_owned_refusal,
    word_unchecked_checkout,
    word_unchecked_clone,
)
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.workspaces import RegisteredWorkspace
from orbit.protocol import INVALID


def test_a_clean_clone_loses_nothing() -> None:
    assert word_clone_losses(0, 0, [("main", 0)], 0) == []


def test_each_kind_of_loss_is_a_line_counted_in_words() -> None:
    assert word_clone_losses(1, 1, [("main", 1)], 0) == [
        "uncommitted changes to 1 file",
        "1 stash",
        "1 commit on main not on its remote",
    ]
    assert word_clone_losses(2, 3, [("main", 0), ("fix", 4)], 0) == [
        "uncommitted changes to 2 files",
        "3 stashes",
        "4 commits on fix not on its remote",
    ]


def test_commits_on_a_detached_head_are_a_line_counted_in_words() -> None:
    assert word_clone_losses(0, 0, [], 1) == ["1 commit on a detached HEAD not on its remote"]
    assert word_clone_losses(0, 0, [("main", 2)], 3) == [
        "2 commits on main not on its remote",
        "3 commits on a detached HEAD not on its remote",
    ]


def test_a_clone_that_cant_be_checked_may_lose_anything() -> None:
    assert word_unchecked_clone("not a git repository") == [
        "whatever it holds, which can't be checked: not a git repository"
    ]


def test_a_clean_coder_checkout_loses_nothing() -> None:
    assert word_checkout_losses(0, 0, "orbit/coder", 0, "repository") == []


def test_each_kind_of_checkout_loss_is_a_line_naming_the_coders_checkout() -> None:
    assert word_checkout_losses(2, 1, "orbit/coder", 3, "repository") == [
        "uncommitted changes to 2 files in the coder's checkout",
        "1 stash in the coder's checkout",
        "3 commits on orbit/coder in the coder's checkout not in the repository",
    ]


def test_checkout_commits_counted_against_the_mirror_say_so() -> None:
    assert word_checkout_losses(0, 2, "orbit/coder", 1, "mirror") == [
        "2 stashes in the coder's checkout",
        "1 commit on orbit/coder in the coder's checkout not in its mirror",
    ]


def test_a_coder_checkout_that_cant_be_checked_may_lose_anything() -> None:
    assert word_unchecked_checkout("bad config") == [
        "whatever the coder's checkout holds, which can't be checked: bad config"
    ]


CLONE = RegisteredWorkspace("w", "/c/proj", served=False, managed=True)
PROJECT = RegisteredWorkspace("w", "/src/proj", served=False, managed=False)


def test_a_clone_losing_nothing_may_be_purged() -> None:
    check_purgeable(CLONE, PurgeLosses())


STASH = "1 stash in the coder's checkout"


@pytest.mark.parametrize(
    ("workspace", "losses", "expected"),
    [
        (CLONE, PurgeLosses(checkouts=(STASH,)), f"deleting its checkouts would lose {STASH}"),
        (
            CLONE,
            PurgeLosses(clone=("1 stash", "1 commit on main not on its remote")),
            "deleting its clone would lose 1 stash; 1 commit on main not on its remote",
        ),
        (
            CLONE,
            PurgeLosses(clone=("1 stash",), checkouts=(STASH,)),
            f"deleting its clone would lose 1 stash; deleting its checkouts would lose {STASH}",
        ),
        (PROJECT, PurgeLosses(checkouts=(STASH,)), f"deleting its checkouts would lose {STASH}"),
    ],
)
def test_a_workspace_that_would_lose_work_is_refused_naming_each_part_holding_it(
    workspace: RegisteredWorkspace, losses: PurgeLosses, expected: str
) -> None:
    with pytest.raises(Refused) as refusal:
        check_purgeable(workspace, losses)
    assert refusal.value.code == INVALID
    assert refusal.value.message == f"Can't purge {workspace.path}: {expected}."


def test_a_workspace_another_orbit_owns_is_refused_naming_the_owner() -> None:
    assert word_owned_refusal("/c/proj", WorkspaceOwner(pid=42)) == (
        "Can't purge /c/proj: an orbit-tui chat, pid 42 owns its repository."
    )
    assert word_owned_refusal("/c/proj", WorkspaceOwner(pid=42, url="http://host:8000")) == (
        "Can't purge /c/proj: an orbit serve at http://host:8000 owns its repository."
    )


def test_a_workspace_whose_owner_cant_be_read_is_refused_as_another_orbits() -> None:
    assert word_owned_refusal("/c/proj", WorkspaceOwner()) == (
        "Can't purge /c/proj: another orbit owns its repository."
    )


WORKSPACE = RegisteredWorkspace("w", "/src/old", served=False, managed=False)


@pytest.mark.parametrize(
    ("sessions", "fallback_files", "uploads", "clone", "expected"),
    [
        (3, 0, 0, None, "3 sessions and 0 fallback files"),
        (1, 2, 0, None, "1 session and 2 fallback files"),
        (0, 0, 1, None, "0 sessions, 0 fallback files and 1 upload"),
        (2, 1, 2, None, "2 sessions, 1 fallback file and 2 uploads"),
        (1, 0, 0, "/clones/old", "1 session, 0 fallback files and its clone /clones/old"),
        (
            2,
            0,
            3,
            "/clones/old",
            "2 sessions, 0 fallback files, 3 uploads and its clone /clones/old",
        ),
    ],
)
def test_forgetting_names_what_was_deleted_uploads_only_when_some(
    sessions: int, fallback_files: int, uploads: int, clone: str | None, expected: str
) -> None:
    purged = Purged(WORKSPACE, sessions, fallback_files, uploads, clone)
    assert word_forgotten(purged) == f"Forgot /src/old: deleted {expected}."
