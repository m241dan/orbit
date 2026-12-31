from dataclasses import replace

import pytest

from orbit.agent.domain.containers import (
    STARTED_BY_LABEL,
    WORKSPACE_LABEL,
    BindMount,
    RunNetwork,
)
from orbit.agent.domain.habitat_proofs import ProofMounts, StepRun
from orbit.agent.domain.habitats import HabitatOrigin, start_habitat
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.step_images import (
    REFUSED_ENVIRONMENT,
    DigestSteps,
    PodAccess,
    StepImage,
    StepsRefused,
    add_step_binds,
    build_hidden_image,
    build_image_spec,
    build_step_spec,
    build_variant_image,
    choose_step_image,
    find_environment,
    find_setup_mark,
    find_variant_source,
    strip_command_access,
)
from orbit.protocol.habitats import HABITAT_NOT_READY, word_work_refusal

FRESH = start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ())


SEEDED = {"ORBIT_SCENARIO_SEED": "11"}


def test_steps_are_refused_without_a_habitat_record() -> None:
    assert choose_step_image(None) == StepsRefused(word_work_refusal(HABITAT_NOT_READY))


def test_steps_are_refused_while_the_habitat_was_never_proven() -> None:
    assert choose_step_image(replace(FRESH, state="building")) == StepsRefused(
        word_work_refusal(HABITAT_NOT_READY)
    )


def test_steps_run_from_the_proven_slice_digest() -> None:
    record = replace(FRESH, state="proven", slice_digest="sha256:a")

    assert choose_step_image(record) == DigestSteps("sha256:a")


def test_steps_run_from_the_last_proven_digest_while_the_habitat_is_rebuilt() -> None:
    record = replace(FRESH, state="stale", slice_digest="sha256:a")

    assert choose_step_image(record) == DigestSteps("sha256:a")


def test_each_image_has_its_own_environment() -> None:
    assert [
        find_environment(DigestSteps("sha256:a")),
        find_environment(StepsRefused(word_work_refusal(HABITAT_NOT_READY))),
    ] == ["digest:sha256:a", REFUSED_ENVIRONMENT]


def test_a_step_container_runs_mapped_from_the_digest_with_the_checkout_and_mirror() -> None:
    mounts = ProofMounts("/c/coder", "/m/w1.git", "overlay")
    proxied = {"HTTPS_PROXY": "http://orbit-gateway-r1:3128", "NO_PROXY": "orbit-gateway-r1"}
    run = StepRun("w1", "chat-0123456789abcdef", convert_megabytes(4096), proxied)
    spec = build_step_spec(run, "sha256:a", mounts)

    assert (spec.image, spec.identity, spec.network) == ("sha256:a", "mapped", RunNetwork("w1"))
    assert spec.binds == (
        BindMount("/c/coder", "/c/coder", "overlay"),
        BindMount("/m/w1.git", "/m/w1.git", "read-only"),
    )
    assert (dict(spec.env), dict(spec.labels)) == (
        proxied,
        {WORKSPACE_LABEL: "w1", STARTED_BY_LABEL: "chat-0123456789abcdef"},
    )
    assert spec.memory == convert_megabytes(4096)


def test_a_step_container_keeps_the_in_memory_tmp_of_its_run() -> None:
    mounts = ProofMounts("/c/coder", "/m/w1.git", "overlay")
    run = StepRun("w1", "chat-0123456789abcdef", None, tmp_size=convert_megabytes(512))

    spec = build_step_spec(run, "sha256:a", mounts, (CONTRACT_BIND,))

    assert spec.tmp_size == convert_megabytes(512)


CONTRACT_BIND = BindMount("/state/contracts/c1/2", "/work/.orbit-contract", "read-only")


def test_steps_from_a_digest_gain_the_binds_added_after_their_own() -> None:
    other = BindMount("/x", "/y", "read-only")
    image = add_step_binds(DigestSteps("sha256:a", (other,)), (CONTRACT_BIND,))

    assert image == DigestSteps("sha256:a", (other, CONTRACT_BIND))
    assert find_environment(image) == "digest:sha256:a"


def test_steps_refused_or_given_no_binds_are_left_as_they_are() -> None:
    refused = StepsRefused(word_work_refusal(HABITAT_NOT_READY))
    assert add_step_binds(refused, (CONTRACT_BIND,)) == refused
    assert add_step_binds(DigestSteps("sha256:a"), ()) == DigestSteps("sha256:a")


def test_a_step_container_mounts_its_extra_binds_after_the_checkout_and_mirror() -> None:
    mounts = ProofMounts("/c/coder", "/m/w1.git", "overlay")
    run = StepRun("w1", "chat-0123456789abcdef", None, {})

    spec = build_step_spec(run, "sha256:a", mounts, (CONTRACT_BIND,))

    assert spec.binds == (
        BindMount("/c/coder", "/c/coder", "overlay"),
        BindMount("/m/w1.git", "/m/w1.git", "read-only"),
        CONTRACT_BIND,
    )


SPEC_BIND = BindMount("/state/spec-copy-1", "/c/coder/spec", "read-only")
PROXIED = {"HTTPS_PROXY": "http://orbit-gateway-r1:3128"}


def test_a_shared_image_runs_on_the_run_network_with_its_variables_and_test_podman() -> None:
    mounts = ProofMounts("/c/coder", "/m/w1.git", "overlay")
    run = StepRun("w1", "chat-0123456789abcdef", None, PROXIED, "test-podman")

    spec = build_image_spec(run, DigestSteps("sha256:a", (SPEC_BIND,)), mounts)

    assert (spec.network, spec.test_access, dict(spec.env)) == (
        RunNetwork("w1"),
        "test-podman",
        PROXIED,
    )
    assert spec.binds[-1] == SPEC_BIND


def test_a_sealed_image_runs_with_no_network_no_test_podman_and_no_variables() -> None:
    mounts = ProofMounts("/c/coder", "/m/w1.git", "overlay")
    run = StepRun("w1", "chat-0123456789abcdef", None, PROXIED, "test-podman")
    image = build_variant_image(DigestSteps("sha256:a"), "/c/coder", "spec", "/state/hidden-1")

    spec = build_image_spec(run, image, mounts)

    assert (spec.network, spec.test_access, dict(spec.env)) == ("none", "none", {})
    assert spec.binds[-1] == BindMount("/state/hidden-1", "/c/coder/spec", "read-only")


def test_a_sealed_hidden_image_runs_with_its_own_variables_alone() -> None:
    mounts = ProofMounts("/c/coder", "/m/w1.git", "overlay")
    run = StepRun("w1", "chat-0123456789abcdef", None, PROXIED, "test-podman")
    hidden = build_hidden_image(DigestSteps("sha256:a"), "/c/coder", "/state/hidden-set-1")
    image = replace(hidden, variables=SEEDED)

    spec = build_image_spec(run, image, mounts)

    assert (spec.network, spec.test_access, dict(spec.env)) == ("none", "none", SEEDED)


def test_a_variants_copy_takes_the_place_of_the_spec_copys_bind_keeping_the_others() -> None:
    image = DigestSteps("sha256:a", (CONTRACT_BIND, SPEC_BIND))

    sealed = build_variant_image(image, "/c/coder", "spec", "/state/hidden-1")

    assert sealed == DigestSteps(
        "sha256:a",
        (CONTRACT_BIND, BindMount("/state/hidden-1", "/c/coder/spec", "read-only")),
        "sealed",
    )


def test_a_hidden_image_is_sealed_with_its_directory_bound_read_only_over_the_hidden_folder() -> (
    None
):
    stale = BindMount("/state/old", "/c/coder/.orbit-hidden", "writable")
    image = DigestSteps("sha256:a", (CONTRACT_BIND, stale))

    sealed = build_hidden_image(image, "/c/coder", "/state/hidden-set-1")

    assert sealed == DigestSteps(
        "sha256:a",
        (CONTRACT_BIND, BindMount("/state/hidden-set-1", "/c/coder/.orbit-hidden", "read-only")),
        "sealed",
    )


def test_a_variants_source_is_the_folder_bound_over_the_checkouts_else_the_checkouts() -> None:
    assert find_variant_source(DigestSteps("sha256:a", (SPEC_BIND,)), "/c/coder", "spec") == (
        "/state/spec-copy-1"
    )
    assert find_variant_source(DigestSteps("sha256:a", (CONTRACT_BIND,)), "/c/coder", "spec") == (
        "/c/coder/spec"
    )


@pytest.mark.parametrize(
    "access",
    [
        PodAccess("test-podman", convert_megabytes(512)),
        PodAccess("test-podman", None),
        PodAccess("none", convert_megabytes(64)),
        PodAccess("none", None),
    ],
)
def test_a_command_gets_no_test_podman_and_no_tmp_size_whatever_its_pods_checks_get(
    access: PodAccess,
) -> None:
    assert strip_command_access(access) == PodAccess("none", None)


@pytest.mark.parametrize(
    ("work", "mark"),
    [
        (DigestSteps("sha256:slice"), None),
        (DigestSteps("sha256:slice-protoc"), "sha256:slice-protoc"),
        (StepsRefused("Not ready."), None),
    ],
)
def test_a_setups_mark_names_its_image_only_where_it_isnt_the_workspaces_own(
    work: StepImage, mark: str | None
) -> None:
    assert find_setup_mark(work, DigestSteps("sha256:slice")) == mark
