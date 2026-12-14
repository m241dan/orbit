"""The mounts a run's role workspace chooses: the coder's checkout writable, a checkout at the
commit read-only or writable, none, and the planner's uploads beside them."""

import pytest

from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.mounts import (
    CODER,
    NO_CHECKOUT_WORKDIR,
    UPLOADS_TARGET,
    CheckoutMount,
    Mount,
    MountPaths,
    MountPlace,
    UploadsMount,
    choose_mounts,
    name_checkout,
    place_mounts,
)
from orbit.agent.domain.roles import Workspace

UPLOADS = UploadsMount("ws1", UPLOADS_TARGET)
MIRROR = "/state/mirrors/ws1.git"
FOLDER = "/src/app/.orbit/uploads"
CODERS = "/state/checkouts/ws1/coder"
SNAPSHOT = "/state/checkouts/ws1/snapshot-1"
MIRROR_BIND = BindMount(MIRROR, MIRROR, "read-only")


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


@pytest.mark.parametrize(
    ("mounts", "paths", "place"),
    [
        ((), MountPaths((), MIRROR, None), MountPlace(NO_CHECKOUT_WORKDIR, ())),
        (
            (CheckoutMount("ws1", "abc", CODER, "writable"),),
            MountPaths((CODERS,), MIRROR, None),
            MountPlace(CODERS, (BindMount(CODERS, CODERS, "writable"), MIRROR_BIND)),
        ),
        (
            (CheckoutMount("ws1", "abc", "snapshot", "read-only"),),
            MountPaths((SNAPSHOT,), MIRROR, None),
            MountPlace(SNAPSHOT, (BindMount(SNAPSHOT, SNAPSHOT, "read-only"), MIRROR_BIND)),
        ),
        (
            (UPLOADS,),
            MountPaths((), MIRROR, FOLDER),
            MountPlace(NO_CHECKOUT_WORKDIR, (BindMount(FOLDER, UPLOADS_TARGET, "read-only"),)),
        ),
        (
            (CheckoutMount("ws1", "abc", "snapshot", "read-only"), UPLOADS),
            MountPaths((SNAPSHOT,), MIRROR, FOLDER),
            MountPlace(
                SNAPSHOT,
                (
                    BindMount(SNAPSHOT, SNAPSHOT, "read-only"),
                    MIRROR_BIND,
                    BindMount(FOLDER, UPLOADS_TARGET, "read-only"),
                ),
            ),
        ),
    ],
)
def test_mounts_made_at_their_paths_give_their_workdir_and_binds(
    mounts: tuple[Mount, ...], paths: MountPaths, place: MountPlace
) -> None:
    assert place_mounts(mounts, paths) == place


def test_an_uploads_mount_binds_nothing_while_the_folder_isnt_found() -> None:
    assert place_mounts((UPLOADS,), MountPaths((), MIRROR, None)) == MountPlace(
        NO_CHECKOUT_WORKDIR, ()
    )


def test_a_runs_checkout_is_named_for_its_target_and_numbered() -> None:
    assert name_checkout("snapshot", 3) == "snapshot-3"
