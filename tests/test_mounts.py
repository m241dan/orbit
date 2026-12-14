"""The mounts a run's role workspace chooses: the coder's checkout writable, a checkout at the
commit read-only or writable, none, and the planner's uploads beside them."""

import pytest

from orbit.agent.domain.mounts import (
    CODER,
    UPLOADS_TARGET,
    CheckoutMount,
    Mount,
    UploadsMount,
    choose_mounts,
)
from orbit.agent.domain.roles import Workspace

UPLOADS = UploadsMount("ws1", UPLOADS_TARGET)


@pytest.mark.parametrize(
    ("kind", "mounts"),
    [
        ("worktree", (CheckoutMount("ws1", "abc", CODER, "writable"),)),
        ("snapshot", (CheckoutMount("ws1", "abc", "snapshot", "read-only"),)),
        ("copy", (CheckoutMount("ws1", "abc", "copy", "writable"),)),
        ("checkout", (CheckoutMount("ws1", "abc", "checkout", "read-only"),)),
        ("none", ()),
    ],
)
def test_each_workspace_kind_chooses_its_checkout_and_mode(
    kind: Workspace, mounts: tuple[Mount, ...]
) -> None:
    assert choose_mounts(kind, "abc", "ws1", "other-run") == mounts


def test_the_planner_in_a_checkout_reads_it_and_its_uploads() -> None:
    assert choose_mounts("checkout", "abc", "ws1", "conversational-planner") == (
        CheckoutMount("ws1", "abc", "checkout", "read-only"),
        UPLOADS,
    )


def test_the_planner_working_in_none_still_reads_its_uploads() -> None:
    assert choose_mounts("none", "abc", "ws1", "conversational-planner") == (UPLOADS,)


def test_the_uploads_are_mounted_beside_the_containers_work() -> None:
    assert UPLOADS_TARGET == "/work/.orbit-uploads"
