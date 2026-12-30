from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from orbit.headless.exchange_progress import Failed
from orbit.headless.habitat_progress import (
    ATTACH_ID,
    BUILD_ID,
    CONFIRM_ID,
    FAILURE_LINES,
    MEMORY_ID,
    NO_HABITAT,
    NO_TURNS,
    Broken,
    BuildOutcome,
    Confirmed,
    ExitCode,
    Proven,
    WorkspaceHabitat,
    WorkspaceMemory,
    exit_code,
    find_named_workspaces,
    find_viewed_session,
    follow_build,
    make_confirmation,
    pick_confirmation,
    pick_memory_use,
    pick_snapshot,
    shorten_digest,
    word_confirming,
    word_habitats,
    word_memory_uses,
)
from orbit.protocol import (
    Catalog,
    CommandAccepted,
    CommandRefused,
    ConfirmHabitat,
    Event,
    HabitatAwaiting,
    HabitatChanged,
    HabitatProgress,
    HabitatState,
    HabitatStep,
    MemoryUse,
    RoleMemoryUse,
    SessionSummary,
    WorkspaceEntry,
)
from tests.overview_fakes import catalog, snapshot

DIGEST = "sha256:0123456789abcdef0123"
PROVEN_AT = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
EMPTY: dict[str, Any] = {"workspaces": (), "agents": (), "triggers": (), "lanes": ()}


def changed(state: HabitatState, workspace_id: str = "w1", **fields: Any) -> HabitatChanged:
    return HabitatChanged(
        workspace_id=workspace_id,
        state=state,
        source="repository",
        dockerfile_path="Dockerfile",
        **fields,
    )


def followed(events: Sequence[Event]) -> tuple[list[str], BuildOutcome | None]:
    lines: list[str] = []
    for event in events:
        step = follow_build(event, "w1")
        lines.extend(step.lines)
        if step.outcome is not None:
            return lines, step.outcome
    return lines, None


def test_a_build_proven_says_each_line_and_change_then_ends_with_exit_0() -> None:
    lines, outcome = followed(
        (
            HabitatProgress(workspace_id="w1", phase="build", line="step 1"),
            changed("proving"),
            HabitatProgress(workspace_id="w1", phase="prove", line="ok"),
            changed("proven", digest=DIGEST, proven_at=PROVEN_AT),
        )
    )

    assert lines == [
        "build: step 1",
        "Habitat proving.",
        "prove: ok",
        "Habitat proven: 0123456789ab.",
    ]
    assert outcome == Proven()
    assert exit_code(outcome) == 0


def test_a_build_broken_says_its_failure_and_ends_with_exit_1() -> None:
    lines, outcome = followed(
        (
            HabitatProgress(workspace_id="w1", phase="prove", line="Running Tests"),
            changed("broken", failure="Tests failed:\nexit 1"),
        )
    )

    assert lines == ["prove: Running Tests", "Habitat broken.", "  Tests failed:", "  exit 1"]
    assert outcome == Broken()
    assert exit_code(outcome) == 1


def test_a_build_refused_ends_failed_with_its_reason() -> None:
    refusal = CommandRefused(command_id=BUILD_ID, code="busy", message="Being\x1b built.")

    lines, outcome = followed((CommandAccepted(command_id="other"), refusal))

    assert lines == []
    assert outcome == Failed("Being built.")
    assert exit_code(Failed("no")) == ExitCode.FAILED


def test_another_workspaces_habitat_says_nothing_and_ends_nothing() -> None:
    lines, outcome = followed(
        (
            HabitatProgress(workspace_id="w2", phase="build", line="step 1"),
            changed("proven", workspace_id="w2"),
        )
    )

    assert (lines, outcome) == ([], None)


def test_a_catalog_still_listing_the_workspace_says_nothing_and_ends_nothing() -> None:
    entry = WorkspaceEntry(id="w1", label="project", path="/repo", sessions=())

    assert followed((Catalog(**{**EMPTY, "workspaces": (entry,)}),)) == ([], None)


def test_progress_and_failures_are_said_without_control_characters() -> None:
    lines, _ = followed(
        (
            HabitatProgress(workspace_id="w1", phase="build", line="\x1b[31mred"),
            changed("broken", failure="\x1b[1mbad"),
        )
    )

    assert lines == ["build: [31mred", "Habitat broken.", "  [1mbad"]


def test_the_snapshot_is_picked_and_its_refusal_fails() -> None:
    shown = catalog()
    viewed = snapshot()

    assert pick_snapshot(viewed) == viewed
    assert pick_snapshot(CommandRefused(command_id=ATTACH_ID, code="x", message="no")) == Failed(
        "no"
    )
    assert pick_snapshot(shown) is None


def entry(workspace_id: str, path: str | None, *sessions: SessionSummary) -> WorkspaceEntry:
    return WorkspaceEntry(
        id=workspace_id, label=f"label-{workspace_id}", path=path, sessions=sessions
    )


ONE = entry("w1", "/code/one")
TWO = entry("w2", "/code/two")


def test_every_workspace_is_shown_unless_one_is_named_by_id_or_path() -> None:
    assert find_named_workspaces((ONE, TWO), None) == (ONE, TWO)
    assert find_named_workspaces((ONE, TWO), "w2") == (TWO,)
    assert find_named_workspaces((ONE, TWO), "/code/one") == (ONE,)


def test_a_workspace_not_served_fails_naming_it() -> None:
    assert find_named_workspaces((ONE,), "/code/\x1bthree") == Failed(
        "No workspace /code/three is served by the orbit serve running here."
    )


def test_a_workspace_is_viewed_through_its_open_session_else_its_first() -> None:
    saved = SessionSummary(id="s1", name="saved", active=False)
    open_one = SessionSummary(id="s2", name="open", active=True)

    assert find_viewed_session(entry("w1", None, saved, open_one)) == "s2"
    assert find_viewed_session(entry("w1", None, saved)) == "s1"
    assert find_viewed_session(entry("w1", None)) is None


def test_a_digest_is_said_without_its_algorithm_and_cut_short() -> None:
    assert shorten_digest(DIGEST) == "0123456789ab"
    assert shorten_digest("abc") == "abc"


def test_a_proven_habitat_says_each_of_its_details() -> None:
    habitat = changed("proven", target="dev", digest=DIGEST, proven_at=PROVEN_AT)

    assert word_habitats((WorkspaceHabitat(ONE, habitat),), UTC) == (
        "/code/one",
        "  state: proven",
        "  source: repository",
        "  dockerfile: Dockerfile, target dev",
        "  digest: 0123456789ab",
        "  proven: 2026-12-13 12:00",
    )


def test_a_broken_habitat_says_the_last_lines_of_its_failure() -> None:
    failure = "\n".join(f"line {number}" for number in range(15))
    habitat = changed("broken", failure=failure)

    lines = word_habitats((WorkspaceHabitat(ONE, habitat),), UTC)

    assert lines[:4] == (
        "/code/one",
        "  state: broken",
        "  source: repository",
        "  dockerfile: Dockerfile, last stage",
    )
    assert lines[4] == "  failure:"
    assert lines[5:] == tuple(f"    line {number}" for number in range(15 - FAILURE_LINES, 15))


def test_a_workspace_without_a_habitat_or_path_says_so_by_its_label() -> None:
    no_dockerfile = HabitatChanged(workspace_id="w2", state="none", source="repository")

    lines = word_habitats(
        (WorkspaceHabitat(entry("w1", None), None), WorkspaceHabitat(TWO, no_dockerfile)), UTC
    )

    assert lines == (
        "label-w1",
        f"  {NO_HABITAT}",
        "/code/two",
        "  state: none",
        "  source: repository",
        "  dockerfile: none",
    )


AWAITING = HabitatAwaiting(
    dockerfile_path="Containerfile",
    target="dev",
    verify=(HabitatStep(name="Tests", command=("uv", "run", "pytest")),),
    allowed_hosts=("pypi.org", "x.org"),
    notes="Adds uv.\nPinned.",
)


def test_a_change_awaiting_confirmation_says_its_new_hosts_and_steps_and_how_to_confirm() -> None:
    habitat = changed("none", awaiting=AWAITING)

    lines = word_habitats((WorkspaceHabitat(ONE, habitat),), UTC)

    assert lines[-2:] == (
        "  awaiting confirmation: new hosts pypi.org, x.org; verify steps Tests (uv run pytest)",
        "    confirm it with orbit habitat confirm",
    )


def test_a_change_awaiting_with_nothing_of_a_kind_says_none_of_it() -> None:
    habitat = changed("none", awaiting=HabitatAwaiting(dockerfile_path="Containerfile"))

    lines = word_habitats((WorkspaceHabitat(ONE, habitat),), UTC)

    assert lines[-2] == "  awaiting confirmation: new hosts none; verify steps none"


def test_confirming_says_the_change_its_dockerfile_and_its_notes() -> None:
    assert word_confirming(AWAITING) == (
        "Confirming the waiting habitat change to Containerfile, target dev:",
        "  new hosts pypi.org, x.org; verify steps Tests (uv run pytest)",
        "notes:",
        "  Adds uv.",
        "  Pinned.",
    )
    bare = HabitatAwaiting(dockerfile_path="Containerfile", allowed_hosts=("x.org",))
    assert word_confirming(bare) == (
        "Confirming the waiting habitat change to Containerfile, last stage:",
        "  new hosts x.org; verify steps none",
    )


def test_the_confirmation_names_exactly_what_awaits_and_nothing_when_nothing_does() -> None:
    assert make_confirmation("w1", AWAITING) == ConfirmHabitat(
        workspace_id="w1", verify=AWAITING.verify, allowed_hosts=AWAITING.allowed_hosts
    )
    assert make_confirmation("w1", HabitatAwaiting(dockerfile_path="C")) == ConfirmHabitat(
        workspace_id="w1"
    )
    assert make_confirmation("w1", None) == ConfirmHabitat(workspace_id="w1")


def test_the_confirmations_answer_is_picked_and_its_refusal_fails() -> None:
    refusal = CommandRefused(command_id=CONFIRM_ID, code="invalid", message="Nothing\x1b waits.")

    assert pick_confirmation(CommandAccepted(command_id=CONFIRM_ID)) == Confirmed()
    assert pick_confirmation(refusal) == Failed("Nothing waits.")
    assert pick_confirmation(CommandAccepted(command_id=BUILD_ID)) is None


CODER = RoleMemoryUse(role="coder", turns=12, typical_mb=640, highest_mb=980, held_mb=1024, kills=1)
REVIEWER = RoleMemoryUse(role="reviewer", turns=3, typical_mb=210, highest_mb=260, kills=0)


def memory_of(path: str | None, *roles: RoleMemoryUse) -> WorkspaceMemory:
    entry = WorkspaceEntry(id="w1", label="project", path=path, sessions=())
    return WorkspaceMemory(entry, MemoryUse(workspace_id="w1", roles=roles))


def test_each_roles_memory_is_a_row_of_a_table_aligned_under_its_headings() -> None:
    assert word_memory_uses([memory_of("/code/project", CODER, REVIEWER)]) == (
        "/code/project",
        "  role      turns  typical  highest      held  kills",
        "  coder        12   640 MB   980 MB   1024 MB      1",
        "  reviewer      3   210 MB   260 MB  no limit      0",
    )


def test_a_workspace_with_no_turns_says_so_under_its_label_when_it_has_no_path() -> None:
    assert word_memory_uses([memory_of(None), memory_of("/code/other", REVIEWER)]) == (
        "project",
        f"  {NO_TURNS}",
        "/code/other",
        "  role      turns  typical  highest      held  kills",
        "  reviewer      3   210 MB   260 MB  no limit      0",
    )


def test_a_roles_control_characters_are_left_out_of_its_row() -> None:
    [_, _, row] = word_memory_uses(
        [memory_of("/p", CODER.model_copy(update={"role": "co\x1bder"}))]
    )

    assert row.startswith("  coder ")


def test_the_memory_use_of_the_workspace_asked_is_picked_and_its_refusal_fails() -> None:
    use = MemoryUse(workspace_id="w1")
    refusal = CommandRefused(command_id=MEMORY_ID, code="unknown", message="No\x1b workspace.")

    assert pick_memory_use(use, "w1") == use
    assert pick_memory_use(MemoryUse(workspace_id="w2"), "w1") is None
    assert pick_memory_use(refusal, "w1") == Failed("No workspace.")
    assert pick_memory_use(CommandAccepted(command_id=MEMORY_ID), "w1") is None
