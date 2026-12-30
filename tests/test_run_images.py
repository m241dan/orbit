from dataclasses import replace

import pytest

from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.run_images import (
    BootstrapRun,
    DetectionPhase,
    RefusedRun,
    WorkspaceKind,
    check_habitat_ready,
    check_role_work,
    choose_kept_images,
    choose_run_start,
    is_exempt_trigger,
    refuse_work,
    refuse_workspace_work,
)
from orbit.agent.domain.step_images import StepsRefused, choose_step_image
from orbit.agent.domain.triggers import Trigger
from orbit.protocol import (
    CODER,
    HABITAT_BUILDER,
    NOT_CONFIGURED,
    PLANNER,
    REVIEWER,
    SUPER_REVIEW,
    WorkspaceLevel,
)
from orbit.protocol.habitats import HABITAT_NOT_READY, NOT_A_REPOSITORY, WorkRefusal
from tests.agent_fakes import ROLES, refuse_nothing

BOOTSTRAP = "sha256:bootstrap"
DIGEST = "sha256:slice"
NONE = start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ())
PROVEN = replace(NONE, state="proven", slice_digest=DIGEST)
STALE = replace(PROVEN, state="stale")
BROKEN = replace(PROVEN, state="broken", last_failure="Tests failed.")
BUILDER = Trigger(on="manual", role=(PLANNER, HABITAT_BUILDER), prompt="Write it.", manual=True)


@pytest.mark.parametrize("role", [PLANNER, HABITAT_BUILDER])
def test_the_exempt_roles_are_ready_without_a_proven_habitat(role: str) -> None:
    assert check_habitat_ready(role, NONE) is None


def test_any_role_but_the_exempt_ones_waits_for_a_proven_habitat() -> None:
    assert check_habitat_ready(None, NONE) == HABITAT_NOT_READY


def test_any_role_is_ready_once_the_habitat_has_a_proven_slice() -> None:
    assert check_habitat_ready(None, STALE) is None


def test_work_before_a_proven_habitat_is_refused_as_not_configured_with_its_wording() -> None:
    refusal = refuse_work(HABITAT_NOT_READY)
    assert (refusal.code, refusal.message) == (
        NOT_CONFIGURED,
        "This repository has no proven habitat yet; build one first.",
    )


def test_work_in_a_plain_directory_is_refused_as_not_configured_saying_to_run_git_init() -> None:
    refusal = refuse_work(NOT_A_REPOSITORY)
    assert (refusal.code, refusal.message) == (
        NOT_CONFIGURED,
        "Orbit runs agents only in git repositories; run git init here.",
    )


ROLE_CASES = (None, CODER, PLANNER, HABITAT_BUILDER)
RECORD_CASES = (None, NONE, STALE)
PHASES = tuple(DetectionPhase)
STARTED = (DetectionPhase.DETECTING, DetectionPhase.DETECTED)


def expect_refusal(
    role: str | None,
    record: HabitatRecord | None,
    workspace: WorkspaceKind,
    phase: DetectionPhase,
) -> WorkRefusal | None:
    if workspace == "directory":
        return NOT_A_REPOSITORY
    if phase is DetectionPhase.NOT_STARTED or role in (PLANNER, HABITAT_BUILDER):
        return None
    return None if record is STALE else HABITAT_NOT_READY


@pytest.mark.parametrize("phase", PHASES)
@pytest.mark.parametrize("workspace", ["repository", "directory"])
@pytest.mark.parametrize("record", RECORD_CASES)
@pytest.mark.parametrize("role", ROLE_CASES)
def test_work_is_refused_as_the_table_of_workspace_phase_role_and_record_says(
    role: str | None,
    record: HabitatRecord | None,
    workspace: WorkspaceKind,
    phase: DetectionPhase,
) -> None:
    assert refuse_workspace_work(role, record, workspace, phase) == expect_refusal(
        role, record, workspace, phase
    )


@pytest.mark.parametrize("phase", PHASES)
@pytest.mark.parametrize("role", ROLE_CASES)
def test_work_in_a_plain_directory_is_refused_for_every_role_before_detection_starts_even(
    role: str | None, phase: DetectionPhase
) -> None:
    assert refuse_workspace_work(role, PROVEN, "directory", phase) == NOT_A_REPOSITORY


@pytest.mark.parametrize("record", [None, NONE, PROVEN])
@pytest.mark.parametrize("role", ROLE_CASES)
def test_work_in_a_repository_is_never_refused_before_the_habitats_detection_starts(
    role: str | None, record: HabitatRecord | None
) -> None:
    assert refuse_workspace_work(role, record, "repository", DetectionPhase.NOT_STARTED) is None


@pytest.mark.parametrize("phase", STARTED)
@pytest.mark.parametrize(
    ("role", "record", "refusal"),
    [
        (None, None, HABITAT_NOT_READY),
        (CODER, NONE, HABITAT_NOT_READY),
        (CODER, BROKEN, None),
        (PLANNER, NONE, None),
        (HABITAT_BUILDER, None, None),
        (None, PROVEN, None),
    ],
)
def test_work_in_a_repository_is_refused_once_detection_starts_until_a_slice_is_proven(
    phase: DetectionPhase,
    role: str | None,
    record: HabitatRecord | None,
    refusal: WorkRefusal | None,
) -> None:
    assert refuse_workspace_work(role, record, "repository", phase) == refusal


def test_role_work_given_a_refusal_is_refused_with_its_wording() -> None:
    with pytest.raises(Refused) as raised:
        check_role_work(ROLES, CODER, lambda _: NOT_A_REPOSITORY)
    expected = refuse_work(NOT_A_REPOSITORY)
    assert (raised.value.code, raised.value.message) == (expected.code, expected.message)


def test_role_work_given_no_refusal_is_accepted() -> None:
    check_role_work(ROLES, CODER, refuse_nothing)


@pytest.mark.parametrize(
    ("name", "trigger", "exempt"),
    [
        ("habitat", None, False),
        ("habitat", BUILDER, True),
        ("habitat", BUILDER.model_copy(update={"checks": "slow"}), False),
        ("habitat", BUILDER.model_copy(update={"role": (PLANNER, CODER)}), False),
        (SUPER_REVIEW, BUILDER, False),
    ],
)
def test_a_trigger_is_exempt_only_queuing_the_exempt_roles_without_checks_or_a_review(
    name: str, trigger: Trigger | None, exempt: bool
) -> None:
    assert is_exempt_trigger(name, trigger) is exempt


@pytest.mark.parametrize(
    ("role", "level", "record", "start"),
    [
        (HABITAT_BUILDER, "shell", NONE, BootstrapRun()),
        (HABITAT_BUILDER, "shell", PROVEN, BootstrapRun()),
        (HABITAT_BUILDER, "shell", None, BootstrapRun()),
        (HABITAT_BUILDER, "read", PROVEN, BootstrapRun()),
        (HABITAT_BUILDER, "none", None, BootstrapRun()),
        (PLANNER, "read", NONE, BootstrapRun()),
        (PLANNER, "read", None, BootstrapRun()),
        (PLANNER, "read", PROVEN, BootstrapRun()),
        (PLANNER, "read", BROKEN, BootstrapRun()),
        (PLANNER, "shell", NONE, BootstrapRun()),
        (PLANNER, "shell", PROVEN, DIGEST),
        (CODER, "shell", NONE, RefusedRun(HABITAT_NOT_READY)),
        (CODER, "shell", None, RefusedRun(HABITAT_NOT_READY)),
        (CODER, "shell", replace(NONE, state="building"), RefusedRun(HABITAT_NOT_READY)),
        (CODER, "shell", PROVEN, DIGEST),
        (CODER, "shell", STALE, DIGEST),
        (CODER, "shell", BROKEN, DIGEST),
        (CODER, "shell", replace(PROVEN, state="building"), DIGEST),
        (CODER, "write", PROVEN, BootstrapRun()),
        (CODER, "write", NONE, RefusedRun(HABITAT_NOT_READY)),
        (CODER, "none", PROVEN, BootstrapRun()),
        (REVIEWER, "read", NONE, RefusedRun(HABITAT_NOT_READY)),
        (REVIEWER, "read", None, RefusedRun(HABITAT_NOT_READY)),
        (REVIEWER, "read", PROVEN, BootstrapRun()),
        (REVIEWER, "read", STALE, BootstrapRun()),
        (REVIEWER, "shell", PROVEN, DIGEST),
    ],
)
def test_only_shell_level_roles_start_from_the_slice_their_habitat_allows(
    role: str,
    level: WorkspaceLevel,
    record: HabitatRecord | None,
    start: str | BootstrapRun | RefusedRun,
) -> None:
    assert choose_run_start(role, level, record) == start


HABITAT = "sha256:habitat"
BUILT = replace(PROVEN, habitat_digest=HABITAT)


SUPERSEDED = "sha256:superseded"


@pytest.mark.parametrize(
    ("record", "bootstrap_slices", "keep"),
    [
        (BUILT, (), {HABITAT, DIGEST}),
        (replace(BUILT, state="broken", last_failure="Tests failed."), (), {HABITAT, DIGEST}),
        (replace(BUILT, state="stale"), (), {HABITAT, DIGEST}),
        (replace(BUILT, state="building"), (), {HABITAT, DIGEST}),
        (NONE, (), set()),
        (None, (), set()),
        (None, (BOOTSTRAP,), {BOOTSTRAP}),
        (BUILT, (BOOTSTRAP, "sha256:other"), {HABITAT, DIGEST, BOOTSTRAP, "sha256:other"}),
    ],
)
def test_image_removal_keeps_the_last_proven_images_and_the_bootstrap_slices(
    record: HabitatRecord | None, bootstrap_slices: tuple[str, ...], keep: set[str]
) -> None:
    assert choose_kept_images(record, bootstrap_slices, (), ()) == keep


@pytest.mark.parametrize(
    ("record", "held", "keep"),
    [
        (BUILT, (), {HABITAT, DIGEST, BOOTSTRAP}),
        (BUILT, (SUPERSEDED,), {HABITAT, DIGEST, BOOTSTRAP, SUPERSEDED}),
        (BUILT, (DIGEST,), {HABITAT, DIGEST, BOOTSTRAP}),
        (None, (SUPERSEDED,), {BOOTSTRAP, SUPERSEDED}),
    ],
)
def test_image_removal_keeps_the_digests_runs_hold(
    record: HabitatRecord | None, held: tuple[str, ...], keep: set[str]
) -> None:
    assert choose_kept_images(record, (BOOTSTRAP,), held, ()) == keep


@pytest.mark.parametrize(
    "record",
    [
        None,
        NONE,
        replace(NONE, state="building"),
        replace(NONE, state="broken", last_failure="Tests failed."),
        PROVEN,
        STALE,
        replace(PROVEN, state="broken", last_failure="Tests failed."),
    ],
)
def test_a_roles_work_is_refused_exactly_when_its_steps_are(
    record: HabitatRecord | None,
) -> None:
    assert isinstance(choose_run_start(CODER, "shell", record), RefusedRun) == isinstance(
        choose_step_image(record), StepsRefused
    )


def test_image_removal_keeps_the_images_proven_for_tasks_recipes() -> None:
    recipes = ("sha256:recipe-habitat", "sha256:recipe-slice")

    assert choose_kept_images(BUILT, (), (), recipes) == {HABITAT, DIGEST, *recipes}
