from dataclasses import replace

import pytest

from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.mounts import (
    AGENT_IDENTITY,
    CODER,
    CONTRACT_TARGET,
    NO_CHECKOUT_WORKDIR,
    UPLOADS_TARGET,
    CheckoutMount,
    ContractMount,
    Handed,
    Mount,
    MountPaths,
    MountPlace,
    RunHolding,
    RunKey,
    RunShape,
    SpecCopy,
    SpecMount,
    UploadsMount,
    choose_conversation_binds,
    choose_dead_orbits,
    choose_mounts,
    choose_review_checkout,
    choose_state_binds,
    choose_turn_binds,
    find_check_binds,
    find_contract_binds,
    find_conversation_keeping,
    find_conversation_root,
    find_handed_folders,
    find_identity_root,
    find_leftover_excludes,
    find_run_conversation_root,
    find_run_conversations,
    find_run_folder,
    find_run_hold,
    find_spec_binds,
    find_state_layout,
    is_following_coder,
    is_reclaimable_orbit,
    is_run_key_valid,
    name_checkout,
    place_mounts,
)
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.roles import Workspace
from orbit.protocol import CODER as CODER_ROLE
from orbit.protocol import EXPERIMENTER, PLANNER, PROVER
from tests.agent_fakes import ROLES

UPLOADS = UploadsMount("ws1", UPLOADS_TARGET)
MIRROR = "/state/mirrors/ws1.git"
FOLDER = "/src/app/.orbit/uploads"
CODERS = "/state/checkouts/ws1/coder"
SNAPSHOT = "/state/checkouts/ws1/snapshot-1"
MIRROR_BIND = BindMount(MIRROR, MIRROR, "read-only")
WORKROOM = "/tmp/orbit-agent-1"
WORKROOM_BIND = BindMount(WORKROOM, NO_CHECKOUT_WORKDIR, "writable")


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


@pytest.mark.parametrize(
    ("workspace", "kind"),
    [
        ("copy", "copy"),
        ("snapshot", "snapshot"),
        ("worktree", "snapshot"),
        ("checkout", "snapshot"),
        ("none", "snapshot"),
    ],
)
def test_a_review_of_a_commit_gets_a_copy_only_when_its_roles_workspace_is_a_copy(
    workspace: Workspace, kind: Workspace
) -> None:
    assert choose_review_checkout(workspace) == kind


@pytest.mark.parametrize(
    ("kind", "shape", "following"),
    [
        ("checkout", "conversation", True),
        ("checkout", "task-run", False),
        ("copy", "conversation", False),
        ("copy", "task-run", False),
        ("snapshot", "conversation", False),
        ("snapshot", "task-run", False),
        ("worktree", "conversation", False),
        ("worktree", "task-run", False),
        ("none", "conversation", False),
        ("none", "task-run", False),
    ],
)
def test_only_a_conversations_read_only_checkout_follows_the_coders_committed_work(
    kind: Workspace, shape: RunShape, following: bool
) -> None:
    assert is_following_coder(kind, shape) is following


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
        ((), MountPaths((), MIRROR, None, None), MountPlace(NO_CHECKOUT_WORKDIR, ())),
        (
            (CheckoutMount("ws1", "abc", CODER, "writable"),),
            MountPaths((CODERS,), MIRROR, None, None),
            MountPlace(CODERS, (BindMount(CODERS, CODERS, "writable"), MIRROR_BIND)),
        ),
        (
            (CheckoutMount("ws1", "abc", "snapshot", "read-only"),),
            MountPaths((SNAPSHOT,), MIRROR, None, None),
            MountPlace(SNAPSHOT, (BindMount(SNAPSHOT, SNAPSHOT, "read-only"), MIRROR_BIND)),
        ),
        (
            (UPLOADS,),
            MountPaths((), MIRROR, FOLDER, None),
            MountPlace(NO_CHECKOUT_WORKDIR, (BindMount(FOLDER, UPLOADS_TARGET, "read-only"),)),
        ),
        (
            (CheckoutMount("ws1", "abc", "snapshot", "read-only"), UPLOADS),
            MountPaths((SNAPSHOT,), MIRROR, FOLDER, None),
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
    assert place_mounts((UPLOADS,), MountPaths((), MIRROR, None, None)) == MountPlace(
        NO_CHECKOUT_WORKDIR, ()
    )


def test_a_run_with_no_checkout_works_in_its_temporary_directory_bound_writable() -> None:
    assert place_mounts((), MountPaths((), MIRROR, None, WORKROOM)) == MountPlace(
        NO_CHECKOUT_WORKDIR, (WORKROOM_BIND,)
    )


def test_a_run_with_no_checkout_binds_the_uploads_beneath_its_temporary_directory() -> None:
    assert place_mounts((UPLOADS,), MountPaths((), MIRROR, FOLDER, WORKROOM)) == MountPlace(
        NO_CHECKOUT_WORKDIR, (WORKROOM_BIND, BindMount(FOLDER, UPLOADS_TARGET, "read-only"))
    )


CONTRACT = Contract("c1", "p1", 2, "GET /items.", {}, (), ())
CONTRACT_DIRECTORY = "/state/contracts/c1/2"
CONTRACT_BIND = BindMount(CONTRACT_DIRECTORY, CONTRACT_TARGET, "read-only")


def test_a_paired_coder_mounts_its_contract_after_its_checkout() -> None:
    assert choose_mounts("worktree", "abc", "ws1", "other-run", Handed(CONTRACT)) == (
        CheckoutMount("ws1", "abc", CODER, "writable"),
        ContractMount(CONTRACT, CONTRACT_TARGET),
    )


def test_a_contracts_directory_is_bound_read_only_at_the_contract_target() -> None:
    mounts = choose_mounts("worktree", "abc", "ws1", "other-run", Handed(CONTRACT))
    paths = MountPaths((CODERS,), MIRROR, None, None, CONTRACT_DIRECTORY)

    place = place_mounts(mounts, paths)

    assert place.binds == (BindMount(CODERS, CODERS, "writable"), MIRROR_BIND, CONTRACT_BIND)
    assert find_contract_binds(place.binds) == (CONTRACT_BIND,)


def test_the_folders_handed_to_a_run_are_its_uploads_and_its_contract() -> None:
    mounts = (*choose_mounts("snapshot", "abc", "ws1", "conversational-planner", Handed(CONTRACT)),)
    paths = MountPaths((CODERS,), MIRROR, FOLDER, None, CONTRACT_DIRECTORY)

    place = place_mounts(mounts, paths)

    assert find_handed_folders(place.binds) == (UPLOADS_TARGET, CONTRACT_TARGET)
    assert find_handed_folders((MIRROR_BIND, WORKROOM_BIND)) == ()


def test_a_contract_mount_binds_nothing_while_its_directory_isnt_made() -> None:
    mounts = (ContractMount(CONTRACT, CONTRACT_TARGET),)

    place = place_mounts(mounts, MountPaths((), MIRROR, None, WORKROOM))

    assert place.binds == (WORKROOM_BIND,)
    assert find_contract_binds(place.binds) == ()


SPEC_FILE = "spec/bug-regression/test_parse.py"
SPEC_COPY = SpecCopy(CODER_ROLE, "spec", {SPEC_FILE: "def test_parse(): ...\n"}, "excluded")
SPEC_DIRECTORY = "/state/checkouts/ws1/spec-copy-2"
SPEC_BIND = BindMount(SPEC_DIRECTORY, f"{CODERS}/spec", "read-only")


def test_a_coder_carrying_a_proof_mounts_orbits_copy_of_the_spec_folder() -> None:
    assert choose_mounts("worktree", "abc", "ws1", "other-run", Handed(spec=SPEC_COPY)) == (
        CheckoutMount("ws1", "abc", CODER, "writable"),
        SpecMount("spec", SPEC_COPY.files, "excluded"),
    )


def test_orbits_copy_is_bound_read_only_over_the_folder_after_the_checkout() -> None:
    mounts = choose_mounts("worktree", "abc", "ws1", "other-run", Handed(CONTRACT, SPEC_COPY))
    paths = MountPaths((CODERS,), MIRROR, None, None, CONTRACT_DIRECTORY, SPEC_DIRECTORY)

    place = place_mounts(mounts, paths)

    checkout = BindMount(CODERS, CODERS, "writable")
    assert place.binds == (checkout, MIRROR_BIND, CONTRACT_BIND, SPEC_BIND)
    assert find_spec_binds(place.binds) == (SPEC_BIND,)
    assert find_check_binds(place.binds) == (CONTRACT_BIND, SPEC_BIND)
    assert find_handed_folders(place.binds) == (CONTRACT_TARGET,)


def test_a_configured_folders_copy_is_bound_over_that_folder() -> None:
    spec = SpecCopy(
        CODER_ROLE, "checks", {"checks/lint/flag.py": "x = []\n", SPEC_FILE: "x\n"}, "tracked"
    )
    mounts = choose_mounts("copy", "abc", "ws1", "other-run", Handed(spec=spec))

    place = place_mounts(mounts, MountPaths((CODERS,), MIRROR, None, None, None, SPEC_DIRECTORY))

    assert mounts[-1] == SpecMount("checks", {"checks/lint/flag.py": "x = []\n"}, "tracked")
    assert place.binds[-1] == BindMount(SPEC_DIRECTORY, f"{CODERS}/checks", "read-only")


@pytest.mark.parametrize(
    ("kind", "spec"),
    [
        ("worktree", SpecCopy(CODER_ROLE, "spec", {}, "excluded")),
        ("worktree", SpecCopy(CODER_ROLE, "spec", {"src/app.py": "x\n"}, "excluded")),
        ("copy", SpecCopy(PROVER, "spec", SPEC_COPY.files, "excluded")),
        ("copy", SpecCopy(EXPERIMENTER, "spec", SPEC_COPY.files, "excluded")),
        ("snapshot", SPEC_COPY),
        ("checkout", SPEC_COPY),
        ("none", SPEC_COPY),
    ],
    ids=[
        "no files",
        "none in the folder",
        "prover",
        "experimenter",
        "snapshot",
        "checkout",
        "none",
    ],
)
def test_a_run_mounts_no_copy_without_files_a_writable_checkout_or_a_lasting_one(
    kind: Workspace, spec: SpecCopy
) -> None:
    mounts = choose_mounts(kind, "abc", "ws1", "other-run", Handed(spec=spec))
    assert not [mount for mount in mounts if isinstance(mount, SpecMount)]


def test_a_spec_mount_binds_nothing_while_its_copy_isnt_written() -> None:
    mounts = choose_mounts("worktree", "abc", "ws1", "other-run", Handed(spec=SPEC_COPY))

    place = place_mounts(mounts, MountPaths((CODERS,), MIRROR, None, None))

    assert find_spec_binds(place.binds) == ()


def test_a_spec_mount_binds_nothing_without_a_checkout_to_lie_in() -> None:
    mounts = (SpecMount("spec", SPEC_COPY.files, "excluded"),)

    place = place_mounts(mounts, MountPaths((), MIRROR, None, WORKROOM, None, SPEC_DIRECTORY))

    assert place.binds == (WORKROOM_BIND,)


def test_binds_of_a_run_without_a_copy_hold_no_spec_bind() -> None:
    binds = (WORKROOM_BIND, MIRROR_BIND, BindMount(FOLDER, UPLOADS_TARGET, "read-only"))
    assert find_spec_binds(binds) == ()


def test_a_runs_checkout_is_named_for_its_target_and_numbered() -> None:
    assert name_checkout("snapshot", 3) == "snapshot-3"


ROOT = "/state/homes/orbit-agent"
HOME = "/home/orbit-agent"


def test_an_identitys_root_is_under_the_state_directorys_homes() -> None:
    assert find_identity_root("/state", AGENT_IDENTITY) == ROOT


@pytest.mark.parametrize(
    ("runtime", "binds"),
    [
        (
            "claude",
            (
                BindMount(
                    f"{ROOT}/claude/.credentials.json",
                    f"{HOME}/.claude/.credentials.json",
                    "writable",
                ),
            ),
        ),
        (
            "kiro",
            (
                *(
                    BindMount(
                        f"{ROOT}/kiro/kiro-cli-db/{name}",
                        f"{HOME}/.local/share/kiro-cli/{name}",
                        "writable",
                    )
                    for name in ("data.sqlite3", "data.sqlite3-wal", "data.sqlite3-shm")
                ),
            ),
        ),
        ("unknown", ()),
    ],
)
def test_each_runtime_binds_only_its_login_from_its_state(
    runtime: str, binds: tuple[BindMount, ...]
) -> None:
    assert choose_state_binds(ROOT, runtime, HOME) == binds


def test_kiro_never_binds_its_data_directory_whole() -> None:
    targets = {bind.target for bind in choose_state_binds(ROOT, "kiro", HOME)}

    assert f"{HOME}/.local/share/kiro-cli" not in targets
    assert f"{HOME}/.local/share" not in targets


@pytest.mark.parametrize("runtime", ["claude", "kiro"])
def test_every_bind_source_is_made_and_the_login_is_the_last_seed(runtime: str) -> None:
    layout = find_state_layout(runtime)

    assert {path.source for path in layout.logins} <= {*layout.directories, *layout.placeholders}
    assert {seed.target for seed in layout.seeds} <= set(layout.placeholders)
    assert layout.seeds[-1].target == layout.login


@pytest.mark.parametrize(
    ("runtime", "left_out"),
    [
        ("claude", [()]),
        ("kiro", [("history", "conversations", "conversations_v2")]),
        ("unknown", []),
    ],
)
def test_only_kiros_seed_leaves_out_the_owners_history_tables(
    runtime: str, left_out: list[tuple[str, ...]]
) -> None:
    assert [seed.left_out_tables for seed in find_state_layout(runtime).seeds] == left_out


@pytest.mark.parametrize(
    ("runtime", "binds"),
    [
        ("claude", (BindMount("/r/projects", f"{HOME}/.claude/projects", "writable"),)),
        (
            "kiro",
            (
                BindMount("/r/sessions", f"{HOME}/.kiro/sessions", "writable"),
                BindMount("/r/session-index", f"{HOME}/.kiro/session-index", "writable"),
            ),
        ),
        ("unknown", ()),
    ],
)
def test_each_runtime_binds_its_conversations_from_the_folder_given(
    runtime: str, binds: tuple[BindMount, ...]
) -> None:
    assert choose_conversation_binds("/r", runtime, HOME) == binds


@pytest.mark.parametrize("runtime", ["claude", "kiro"])
def test_no_runtime_makes_its_conversations_in_its_shared_state(runtime: str) -> None:
    layout = find_state_layout(runtime)

    conversations = {path.source for path in layout.conversations}
    assert conversations.isdisjoint({*layout.directories, *layout.placeholders})
    assert conversations.isdisjoint(path.source for path in layout.logins)


def test_a_conversation_folder_is_under_the_identity_by_workspace_role_and_runtime() -> None:
    assert (
        find_conversation_root(ROOT, "ws1", PLANNER, "claude")
        == f"{ROOT}/conversations/ws1/planner/claude"
    )


RUN = RunKey("serve-1", "ws1", "agent-1")


def test_a_runs_folder_is_under_the_identitys_runs_by_orbit_workspace_run_and_runtime() -> None:
    assert find_run_conversations(ROOT, "serve-1") == f"{ROOT}/runs/serve-1"
    assert find_run_folder(ROOT, RUN) == f"{ROOT}/runs/serve-1/ws1/agent-1"
    assert (
        find_run_conversation_root(ROOT, RUN, "claude") == f"{ROOT}/runs/serve-1/ws1/agent-1/claude"
    )


def test_run_conversation_folders_differ_by_orbit_run_and_workspace_and_from_kept_ones() -> None:
    run = find_run_conversation_root(ROOT, RUN, "claude")

    assert run != find_run_conversation_root(ROOT, replace(RUN, orbit_id="chat-1"), "claude")
    assert run != find_run_conversation_root(ROOT, replace(RUN, run_id="agent-2"), "claude")
    assert run != find_run_conversation_root(ROOT, replace(RUN, workspace_id="ws2"), "claude")
    assert run != find_conversation_root(ROOT, "ws1", "agent-1", "claude")


@pytest.mark.parametrize(
    ("run", "valid"),
    [
        (RUN, True),
        (replace(RUN, orbit_id=""), False),
        (replace(RUN, orbit_id=".."), False),
        (replace(RUN, workspace_id="a/b"), False),
        (replace(RUN, run_id="../x"), False),
    ],
)
def test_a_run_key_is_valid_only_when_its_orbit_workspace_and_run_are_each_one_segment(
    run: RunKey, valid: bool
) -> None:
    assert is_run_key_valid(run) is valid


def test_conversation_folders_differ_by_role_and_workspace_and_repeat_for_the_same() -> None:
    planner = find_conversation_root(ROOT, "ws1", PLANNER, "claude")

    assert planner != find_conversation_root(ROOT, "ws1", "experimenter", "claude")
    assert planner != find_conversation_root(ROOT, "ws2", PLANNER, "claude")
    assert planner == find_conversation_root(ROOT, "ws1", PLANNER, "claude")


def test_a_task_role_keeps_its_conversation_for_its_run_and_a_conversational_one_for_good() -> None:
    keepings = {name: find_conversation_keeping(role) for name, role in ROLES.items()}

    kept = {name for name, keeping in keepings.items() if keeping == "kept"}
    assert kept == {PLANNER, "experimenter"}
    assert {"coder", "lessons-writer"} <= keepings.keys() - kept
    assert all(keepings[name] == "run" for name, role in ROLES.items() if not role.conversation)


@pytest.mark.parametrize("suggestions", ["queued", "draft"])
@pytest.mark.parametrize(("name", "keeping"), [("coder", "run"), (PLANNER, "kept")])
def test_a_roles_suggestions_dont_change_what_becomes_of_its_conversation(
    suggestions: str, name: str, keeping: str
) -> None:
    role = ROLES[name].model_copy(update={"suggestions": suggestions})

    assert find_conversation_keeping(role) == keeping


PLACE_BINDS = (WORKROOM_BIND, MIRROR_BIND)

CLAUDE_LOGINS = (
    BindMount("/i/claude/.credentials.json", f"{HOME}/.claude/.credentials.json", "writable"),
)

KIRO_LOGINS = tuple(
    BindMount(f"/i/kiro/kiro-cli-db/{name}", f"{HOME}/.local/share/kiro-cli/{name}", "writable")
    for name in ("data.sqlite3", "data.sqlite3-wal", "data.sqlite3-shm")
)

CLAUDE_CONVERSATIONS = (BindMount("/c/projects", f"{HOME}/.claude/projects", "writable"),)

KIRO_CONVERSATIONS = (
    BindMount("/c/sessions", f"{HOME}/.kiro/sessions", "writable"),
    BindMount("/c/session-index", f"{HOME}/.kiro/session-index", "writable"),
)


@pytest.mark.parametrize(
    ("runtime", "conversation_root", "binds"),
    [
        ("claude", "/c", (*PLACE_BINDS, *CLAUDE_LOGINS, *CLAUDE_CONVERSATIONS)),
        ("kiro", "/c", (*PLACE_BINDS, *KIRO_LOGINS, *KIRO_CONVERSATIONS)),
    ],
)
def test_a_turn_binds_its_place_then_its_logins_then_its_conversation(
    runtime: str, conversation_root: str, binds: tuple[BindMount, ...]
) -> None:
    assert choose_turn_binds(PLACE_BINDS, "/i", runtime, conversation_root) == binds


def test_a_run_in_the_coders_kept_checkout_clears_what_an_earlier_copy_may_have_left() -> None:
    mounts = choose_mounts("worktree", "abc", "ws1", "other-run")
    assert find_leftover_excludes(mounts, None) == ("/spec/", "/orbit-spec/")


def test_the_leftovers_cleared_are_the_configured_folders() -> None:
    mounts = choose_mounts("worktree", "abc", "ws1", "other-run")
    assert find_leftover_excludes(mounts, "checks") == ("/checks/",)


@pytest.mark.parametrize("kind", ["copy", "snapshot", "checkout", "none"])
def test_a_run_without_the_coders_checkout_clears_nothing(kind: Workspace) -> None:
    mounts = choose_mounts(kind, "abc", "ws1", "other-run")
    assert find_leftover_excludes(mounts, None) == ()


def test_an_orbits_run_hold_is_under_the_identitys_run_holds_by_orbit() -> None:
    assert find_run_hold(ROOT, "chat-1") == f"{ROOT}/run-holds/chat-1"


@pytest.mark.parametrize(
    ("orbit_id", "reclaimable"),
    [
        ("chat-3f2a9c0b1d4e5f60", True),
        ("chat-killedreader", True),
        ("serve-3f2a9c0b1d4e5f60", False),
        ("orbit", False),
        ("chatty", False),
        (".chat-1.purging", False),
        ("chat-a/b", False),
        ("..", False),
    ],
)
def test_only_a_chats_runs_are_reclaimable(orbit_id: str, reclaimable: bool) -> None:
    assert is_reclaimable_orbit(orbit_id) is reclaimable


@pytest.mark.parametrize(
    ("holdings", "dead"),
    [
        ({}, ()),
        ({"chat-1": "free"}, ("chat-1",)),
        ({"chat-1": "held"}, ()),
        ({"serve-1": "free", "orbit": "free"}, ()),
        ({"chat-2": "free", "chat-1": "free", "chat-3": "held"}, ("chat-1", "chat-2")),
    ],
)
def test_a_chats_runs_are_dead_once_no_process_holds_them(
    holdings: dict[str, RunHolding], dead: tuple[str, ...]
) -> None:
    assert choose_dead_orbits(holdings) == dead
