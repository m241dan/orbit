"""The image each role's run starts from while habitats are on, and the refusal of work before
a repository's habitat is proven."""

from dataclasses import replace

import pytest

from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.run_images import (
    BootstrapRun,
    HabitatNotReady,
    check_habitat_ready,
    choose_kept_images,
    choose_run_image,
    choose_run_start,
    is_exempt_trigger,
    refuse_unready,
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
)

BOOTSTRAP = "sha256:bootstrap"
DIGEST = "sha256:slice"
NONE = start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ())
"""A habitat never built."""
PROVEN = replace(NONE, state="proven", slice_digest=DIGEST)
STALE = replace(PROVEN, state="stale")
BUILDER = Trigger(on="manual", role=(PLANNER, HABITAT_BUILDER), prompt="Write it.", manual=True)
"""A trigger queuing only the exempt roles' tasks."""


@pytest.mark.parametrize(
    ("role", "record", "image"),
    [
        (HABITAT_BUILDER, NONE, BOOTSTRAP),
        (HABITAT_BUILDER, PROVEN, BOOTSTRAP),
        (HABITAT_BUILDER, None, BOOTSTRAP),
        (PLANNER, NONE, BOOTSTRAP),
        (PLANNER, None, BOOTSTRAP),
        (PLANNER, PROVEN, DIGEST),
        (CODER, NONE, HabitatNotReady()),
        (CODER, None, HabitatNotReady()),
        (CODER, replace(NONE, state="building"), HabitatNotReady()),
        (CODER, PROVEN, DIGEST),
        (CODER, STALE, DIGEST),
        (CODER, replace(PROVEN, state="building"), DIGEST),
        (REVIEWER, NONE, HabitatNotReady()),
    ],
)
def test_each_role_runs_from_the_image_its_habitat_allows(
    role: str, record: HabitatRecord | None, image: str | HabitatNotReady
) -> None:
    assert choose_run_image(role, record, BOOTSTRAP) == image


@pytest.mark.parametrize("role", [PLANNER, HABITAT_BUILDER])
def test_the_exempt_roles_are_ready_without_a_proven_habitat(role: str) -> None:
    assert check_habitat_ready(role, NONE) is None


def test_any_role_but_the_exempt_ones_waits_for_a_proven_habitat() -> None:
    assert check_habitat_ready(None, NONE) == HabitatNotReady()


def test_any_role_is_ready_once_the_habitat_has_a_proven_slice() -> None:
    assert check_habitat_ready(None, STALE) is None


def test_work_before_a_proven_habitat_is_refused_as_not_configured_with_its_wording() -> None:
    refusal = refuse_unready()
    assert (refusal.code, refusal.message) == (
        NOT_CONFIGURED,
        "This repository has no proven habitat yet; build one first.",
    )


@pytest.mark.parametrize(
    ("name", "trigger", "exempt"),
    [
        ("habitat", None, False),
        ("habitat", BUILDER, True),
        ("habitat", BUILDER.model_copy(update={"checks": "task-checks"}), False),
        ("habitat", BUILDER.model_copy(update={"role": (PLANNER, CODER)}), False),
        (SUPER_REVIEW, BUILDER, False),
    ],
)
def test_a_trigger_is_exempt_only_queuing_the_exempt_roles_without_checks_or_a_review(
    name: str, trigger: Trigger | None, exempt: bool
) -> None:
    assert is_exempt_trigger(name, trigger) is exempt


@pytest.mark.parametrize(
    ("role", "record", "start"),
    [
        (HABITAT_BUILDER, PROVEN, BootstrapRun()),
        (PLANNER, NONE, BootstrapRun()),
        (PLANNER, PROVEN, DIGEST),
        (CODER, NONE, HabitatNotReady()),
    ],
)
def test_a_run_starts_from_the_bootstrap_slice_before_it_is_built(
    role: str, record: HabitatRecord | None, start: str | BootstrapRun | HabitatNotReady
) -> None:
    assert choose_run_start(role, record) == start


HABITAT = "sha256:habitat"
BUILT = replace(PROVEN, habitat_digest=HABITAT)
"""A habitat proven on its image and slice."""


SUPERSEDED = "sha256:superseded"
"""A slice a rebuild superseded that a run still starts its steps from."""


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
    assert choose_kept_images(record, bootstrap_slices, ()) == keep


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
    assert choose_kept_images(record, (BOOTSTRAP,), held) == keep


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
    assert isinstance(choose_run_image(CODER, record, BOOTSTRAP), HabitatNotReady) == isinstance(
        choose_step_image(record), StepsRefused
    )
