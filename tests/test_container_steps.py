import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import replace

import pytest

from orbit.agent.application.container_steps import (
    AddedVariables,
    CheckoutSteps,
    ContainerSite,
    SetUpCheckout,
    SetupUnpassed,
    SetUpWork,
    StepImages,
)
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.ports import ContainerPlace, RunStep, RuntimeFailed
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.containers import STARTED_BY_LABEL, BindMount, RunNetwork
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.mounts import KEPT_TARGET
from orbit.agent.domain.proofs import HiddenVariant, word_hidden_failure, word_hidden_unprepared
from orbit.agent.domain.step_images import (
    DigestSteps,
    StepImage,
    StepsRefused,
)
from orbit.agent.domain.verification import (
    CHANGED_SINCE_VARIABLE,
    StepFailed,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.protocol.habitats import HABITAT_NOT_READY, NOT_A_REPOSITORY, word_work_refusal
from orbit.tracing import AttributeKey, SpanEventName, use_span
from tests.habitat_fakes import (
    EventSpan,
    FakeBuildRuntime,
    FakeCheckouts,
    FakeSpecCopies,
    GatedStartRuntime,
    ModeRuns,
    PlacedSteps,
    StepRun,
)

MIRROR = "/state/mirrors/w1.git"
CHECKOUT = "/state/checkouts/w1/coder"
LINT = VerificationStep(name="Lint", command=("ruff", "check"))
TESTS = VerificationStep(name="Tests", command=("pytest",))
PROVEN = replace(
    start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ()),
    state="proven",
    slice_digest="sha256:a",
)


def images_of(runtime: FakeBuildRuntime, record: HabitatRecord | None = PROVEN) -> StepImages:
    return StepImages(
        ContainerSite(
            RunSite(runtime, addresses=RunAddresses()),
            "w1",
            MIRROR,
            lambda: record,
            FakeCheckouts(),
        )
    )


def test_steps_are_refused_without_a_site_as_outside_a_git_repository() -> None:
    assert StepImages().choose_image() == StepsRefused(word_work_refusal(NOT_A_REPOSITORY))


def test_command_images_without_a_site_refuse_as_outside_a_git_repository() -> None:
    images = StepImages().make_command_images()

    assert images.choose_image() == StepsRefused(word_work_refusal(NOT_A_REPOSITORY))


def test_steps_containers_are_limited_as_their_site_says_and_none_without_one() -> None:
    assert images_of(FakeBuildRuntime()).memory == convert_megabytes(4096)
    assert StepImages().memory is None


def test_the_image_follows_the_habitat_record() -> None:
    runtime = FakeBuildRuntime()

    assert images_of(runtime).choose_image() == DigestSteps("sha256:a")
    assert images_of(runtime, None).choose_image() == StepsRefused(
        word_work_refusal(HABITAT_NOT_READY)
    )


async def test_each_step_runs_in_a_fresh_container_from_the_digest_stopped_once_it_ends() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    run = images_of(runtime).make_runner(steps, DigestSteps("sha256:a"))

    outcomes = [await run(step, CHECKOUT) for step in (LINT, TESTS)]

    assert outcomes == [StepPassed("ok"), StepPassed("ok")]
    assert steps.runs == [
        StepRun("Lint", CHECKOUT, ContainerPlace("container-1", CHECKOUT)),
        StepRun("Tests", CHECKOUT, ContainerPlace("container-2", CHECKOUT)),
    ]
    assert [(spec.image, spec.identity) for _, spec in runtime.started] == [
        ("sha256:a", "mapped"),
        ("sha256:a", "mapped"),
    ]
    assert {spec.binds for _, spec in runtime.started} == {
        (BindMount(CHECKOUT, CHECKOUT, "overlay"), BindMount(MIRROR, MIRROR, "read-only"))
    }
    assert runtime.stopped == ["container-1", "container-2"]


async def test_a_steps_container_is_labelled_as_a_run_of_its_sites_orbit() -> None:
    runtime = FakeBuildRuntime()
    site = ContainerSite(
        RunSite(runtime, orbit_id="chat-1", addresses=RunAddresses()),
        "w1",
        MIRROR,
        lambda: PROVEN,
        FakeCheckouts(),
    )
    run = StepImages(site).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    await run(LINT, CHECKOUT)

    [(_, spec)] = runtime.started
    assert spec.labels[STARTED_BY_LABEL] == "chat-1"


async def test_a_steps_container_is_a_checks_asking_for_its_sites_test_access() -> None:
    runtime = FakeBuildRuntime()
    site = ContainerSite(
        RunSite(runtime, addresses=RunAddresses()),
        "w1",
        MIRROR,
        lambda: PROVEN,
        FakeCheckouts(),
        test_access="test-podman",
    )
    run = StepImages(site).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    await run(LINT, CHECKOUT)

    [(_, spec)] = runtime.started
    assert (spec.kind, spec.test_access) == ("check", "test-podman")


async def test_a_steps_container_asks_for_no_test_podman_by_default() -> None:
    runtime = FakeBuildRuntime()
    run = images_of(runtime).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    await run(LINT, CHECKOUT)

    [(_, spec)] = runtime.started
    assert (spec.kind, spec.test_access) == ("check", "none")


async def test_a_steps_container_has_the_in_memory_tmp_its_site_gives() -> None:
    runtime = FakeBuildRuntime()
    site = ContainerSite(
        RunSite(runtime, addresses=RunAddresses()),
        "w1",
        MIRROR,
        lambda: PROVEN,
        FakeCheckouts(),
        tmp_size=convert_megabytes(512),
    )
    run = StepImages(site).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    await run(LINT, CHECKOUT)
    await run(LINT, CHECKOUT)

    assert [spec.tmp_size for _, spec in runtime.started] == [convert_megabytes(512)] * 2


async def test_a_steps_container_has_no_in_memory_tmp_by_default() -> None:
    runtime = FakeBuildRuntime()
    run = images_of(runtime).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    await run(LINT, CHECKOUT)

    [(_, spec)] = runtime.started
    assert spec.tmp_size is None


async def test_a_set_up_step_mounts_its_checkout_writable() -> None:
    runtime = FakeBuildRuntime()
    run = images_of(runtime).make_runner(PlacedSteps(), DigestSteps("sha256:a"), "writable")

    await run(LINT, CHECKOUT)

    [(_, spec)] = runtime.started
    assert spec.binds[0] == BindMount(CHECKOUT, CHECKOUT, "writable")


async def test_a_step_whose_container_fails_to_start_fails_with_the_runtimes_message() -> None:
    runtime, steps = FakeBuildRuntime(start_failure="no such image"), PlacedSteps()
    run = images_of(runtime).make_runner(steps, DigestSteps("sha256:a"))

    assert await run(LINT, CHECKOUT) == StepFailed("no such image")
    assert (steps.runs, runtime.stopped) == ([], [])


async def test_a_container_that_fails_to_stop_leaves_the_steps_outcome_and_is_recorded() -> None:
    runtime = FakeBuildRuntime(stop_failure="podman went away")
    run = images_of(runtime).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    with use_span(EventSpan("check")) as span:
        outcome = await run(LINT, CHECKOUT)

    assert outcome == StepPassed("ok")
    assert span.events == [
        (SpanEventName.HABITAT_CLEANUP_FAILED, {AttributeKey.ERROR_MESSAGE: "podman went away"})
    ]


async def test_a_step_cancelled_as_its_container_starts_stops_the_container_started() -> None:
    runtime, steps = GatedStartRuntime(), PlacedSteps()
    run = images_of(runtime).make_runner(steps, DigestSteps("sha256:a"))
    running = asyncio.ensure_future(run(LINT, CHECKOUT))
    await asyncio.wait_for(runtime.starting.wait(), 5)

    running.cancel()
    await asyncio.sleep(0)
    runtime.gate.set()

    with pytest.raises(asyncio.CancelledError):
        await running
    assert (steps.runs, runtime.stopped, runtime.running) == ([], ["container-1"], [])


async def test_refused_steps_fail_with_the_refusal_running_nothing() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    run = images_of(runtime, None).make_runner(
        steps, StepsRefused(word_work_refusal(HABITAT_NOT_READY))
    )

    assert await run(LINT, CHECKOUT) == StepFailed(word_work_refusal(HABITAT_NOT_READY))
    assert (steps.runs, runtime.started) == ([], [])


PROXIED = {"HTTPS_PROXY": "http://orbit-gateway-r1:3128", "NO_PROXY": "orbit-gateway-r1"}


async def find_proxied_env() -> Mapping[str, str]:
    return PROXIED


async def test_a_step_container_runs_on_the_run_network_with_the_sites_proxy_variables() -> None:
    runtime = FakeBuildRuntime()
    site = ContainerSite(
        RunSite(runtime, addresses=RunAddresses()), "w1", MIRROR, lambda: PROVEN, FakeCheckouts()
    )
    proxied = replace(site, find_env=find_proxied_env)
    run = StepImages(proxied).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    await run(LINT, CHECKOUT)

    [(_, spec)] = runtime.started
    assert (spec.network, dict(spec.env)) == (RunNetwork("w1"), PROXIED)


async def test_a_step_whose_gateway_fails_fails_with_the_runtimes_message() -> None:
    async def refuse_gateway() -> Mapping[str, str]:
        raise RuntimeFailed("no --gateway-image")

    runtime = FakeBuildRuntime()
    site = ContainerSite(
        RunSite(runtime, addresses=RunAddresses()), "w1", MIRROR, lambda: PROVEN, FakeCheckouts()
    )
    run = StepImages(replace(site, find_env=refuse_gateway)).make_runner(
        PlacedSteps(), DigestSteps("sha256:a")
    )

    assert await run(LINT, CHECKOUT) == StepFailed("no --gateway-image")
    assert runtime.started == []


async def test_runners_sharing_a_run_env_find_its_variables_once() -> None:
    asked: list[str] = []

    async def find_counted_env() -> Mapping[str, str]:
        asked.append("env")
        return PROXIED

    runtime = FakeBuildRuntime()
    site = ContainerSite(
        RunSite(runtime, addresses=RunAddresses()), "w1", MIRROR, lambda: PROVEN, FakeCheckouts()
    )
    images = StepImages(replace(site, find_env=find_counted_env))
    env = images.make_run_env()
    set_up = images.make_runner(PlacedSteps(), DigestSteps("sha256:a"), "writable", env)
    check = images.make_runner(PlacedSteps(), DigestSteps("sha256:a"), env=env)

    await set_up(LINT, CHECKOUT)
    await check(TESTS, CHECKOUT)

    assert asked == ["env"]
    assert [dict(spec.env) for _, spec in runtime.started] == [PROXIED] * 2


async def test_a_run_without_a_site_has_no_variables() -> None:
    assert await StepImages().make_run_env().find() == {}


async def test_a_step_told_what_changed_since_gets_it_beside_the_sites_variables() -> None:
    runtime = FakeBuildRuntime()
    site = ContainerSite(
        RunSite(runtime, addresses=RunAddresses()), "w1", MIRROR, lambda: PROVEN, FakeCheckouts()
    )
    run = StepImages(replace(site, find_env=find_proxied_env)).make_runner(
        PlacedSteps(), DigestSteps("sha256:a"), added=AddedVariables(changed_since="tree-1")
    )

    await run(LINT, CHECKOUT)

    [(_, spec)] = runtime.started
    assert dict(spec.env) == {**PROXIED, CHANGED_SINCE_VARIABLE: "tree-1"}


BACKGROUND_ADDED = AddedVariables(changed_since="tree-1", others={"X": "1"})


async def test_a_sealed_step_gets_its_images_variables_alone_and_none_of_the_added() -> None:
    runtime = FakeBuildRuntime()
    sealed = DigestSteps("sha256:a", (), "sealed", {"V": "v"})
    run = images_of(runtime).make_runner(PlacedSteps(), sealed, added=BACKGROUND_ADDED)

    await run(LINT, CHECKOUT)

    [(_, spec)] = runtime.started
    assert dict(spec.env) == {"V": "v"}


async def test_an_unsealed_step_gets_the_other_added_variables_beside_what_changed_since() -> None:
    runtime = FakeBuildRuntime()
    run = images_of(runtime).make_runner(
        PlacedSteps(), DigestSteps("sha256:a"), added=BACKGROUND_ADDED
    )

    await run(LINT, CHECKOUT)

    [(_, spec)] = runtime.started
    assert dict(spec.env) == {"X": "1", CHANGED_SINCE_VARIABLE: "tree-1"}


async def test_a_step_told_nothing_changed_since_gets_no_such_variable() -> None:
    runtime = FakeBuildRuntime()
    run = images_of(runtime).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    await run(LINT, CHECKOUT)

    [(_, spec)] = runtime.started
    assert CHANGED_SINCE_VARIABLE not in spec.env


VARIANT = HiddenVariant(
    "F1",
    "spec",
    {"spec/bug-regression/test_edge.py": "assert False\n"},
    ("spec/bug-regression/test_a.py",),
)
VARIANT_STEP = VerificationStep(name="Hidden variant of F1", command=("pytest", "spec"))


class VariantSite:
    """Step images over a proven habitat whose variants' copies :attr:`spec_copies` writes in
    :attr:`checkouts`' workrooms, their containers started by :attr:`runtime`."""

    def __init__(self) -> None:
        self.runtime = FakeBuildRuntime()
        self.checkouts = FakeCheckouts()
        self.spec_copies = FakeSpecCopies()
        site = ContainerSite(
            RunSite(self.runtime, addresses=RunAddresses()),
            "w1",
            MIRROR,
            lambda: PROVEN,
            self.checkouts,
            test_access="test-podman",
            spec_copies=self.spec_copies,
        )
        self.images = StepImages(site)

    def run(self, steps: PlacedSteps, image: StepImage) -> RunStep:
        shared = self.images.make_runner(steps, image)
        return self.images.add_variants(shared, steps, image, {VARIANT_STEP.name: VARIANT})


async def test_steps_the_variants_dont_name_run_shared() -> None:
    site, steps = VariantSite(), PlacedSteps()

    outcome = await site.run(steps, DigestSteps("sha256:a"))(LINT, CHECKOUT)

    assert outcome == StepPassed("ok")
    [(_, spec)] = site.runtime.started
    assert (spec.network, spec.test_access) == (RunNetwork("w1"), "test-podman")
    assert site.spec_copies.variants == []


async def test_a_variants_step_runs_sealed_over_its_copy_and_drops_it() -> None:
    site = VariantSite()
    steps = PlacedSteps(
        {VARIANT_STEP.name: StepFailed("FAILED spec/bug-regression/test_edge.py", 1)}
    )

    outcome = await site.run(steps, DigestSteps("sha256:a"))(VARIANT_STEP, CHECKOUT)

    assert outcome == StepFailed(word_hidden_failure("F1"), 1)
    [copy] = site.checkouts.workrooms
    assert site.spec_copies.variants == [(copy, f"{CHECKOUT}/spec", VARIANT)]
    [(_, spec)] = site.runtime.started
    assert (spec.network, spec.test_access, dict(spec.env)) == ("none", "none", {})
    assert BindMount(copy, f"{CHECKOUT}/spec", "read-only") in spec.binds
    assert site.checkouts.dropped == [copy]


async def test_a_variants_step_runs_without_the_kept_directory() -> None:
    site = VariantSite()
    kept = BindMount("/state/checkouts/w1/kept-slow", KEPT_TARGET, "writable")
    image = DigestSteps("sha256:a", (kept,))

    await site.run(PlacedSteps(), image)(VARIANT_STEP, CHECKOUT)

    [(_, spec)] = site.runtime.started
    assert [bind for bind in spec.binds if bind.target == KEPT_TARGET] == []


async def test_a_variant_whose_copy_cant_be_written_fails_its_step_unstarted() -> None:
    site = VariantSite()
    site.spec_copies.variant_failure = "No space left on spec/bug-regression/test_edge.py"

    outcome = await site.run(PlacedSteps(), DigestSteps("sha256:a"))(VARIANT_STEP, CHECKOUT)

    assert outcome == StepFailed(word_hidden_unprepared("F1"))
    assert site.runtime.started == []
    assert site.checkouts.dropped == site.checkouts.workrooms


async def test_a_variant_whose_copy_cant_be_made_fails_its_step_unstarted() -> None:
    site = VariantSite()
    site.checkouts.make_failure = "git broke"

    outcome = await site.run(PlacedSteps(), DigestSteps("sha256:a"))(VARIANT_STEP, CHECKOUT)

    assert outcome == StepFailed(word_hidden_unprepared("F1"))


async def test_a_variants_step_from_refused_steps_is_refused_making_no_copy() -> None:
    site = VariantSite()
    refused = StepsRefused(word_work_refusal(HABITAT_NOT_READY))

    outcome = await site.run(PlacedSteps(), refused)(VARIANT_STEP, CHECKOUT)

    assert outcome == StepFailed(word_work_refusal(HABITAT_NOT_READY))
    assert site.checkouts.workrooms == []


async def test_a_site_given_no_spec_copies_fails_a_variants_step_unstarted() -> None:
    runtime, checkouts = FakeBuildRuntime(), FakeCheckouts()
    site = ContainerSite(
        RunSite(runtime, addresses=RunAddresses()), "w1", MIRROR, lambda: PROVEN, checkouts
    )
    images, steps = StepImages(site), PlacedSteps()
    shared = images.make_runner(steps, DigestSteps("sha256:a"))
    run = images.add_variants(shared, steps, DigestSteps("sha256:a"), {VARIANT_STEP.name: VARIANT})

    assert await run(VARIANT_STEP, CHECKOUT) == StepFailed(word_hidden_unprepared("F1"))
    assert runtime.started == []
    assert checkouts.dropped == checkouts.workrooms


SETUP = Setup(command=("uv", "sync"))
KEPT = BindMount("/state/checkouts/w1/kept-slow", KEPT_TARGET, "writable")


async def run_steps_through(steps: CheckoutSteps) -> tuple[StepOutcome, ...]:
    runner = steps.make_runner(steps.image)
    return (await runner(LINT, steps.root), await runner(TESTS, steps.root))


def set_up_in(setup: Setup | None, kept: str | None = None) -> SetUpCheckout:
    return SetUpCheckout(DigestSteps("sha256:a"), "abc", "set-slow", kept, setup)


async def test_a_set_up_run_runs_the_setup_alone_writable_before_the_steps_overlay() -> None:
    runs = ModeRuns()

    ran = await images_of(FakeBuildRuntime()).run_set_up(
        set_up_in(SETUP), SetUpWork(runs, run_steps_through)
    )

    assert ran == (StepPassed("ok"), StepPassed("ok"))
    root = "/state/checkouts/w1/set-slow"
    assert [(run.name, run.mode, run.root) for run in runs.runs] == [
        ("setup", "writable", root),
        ("Lint", "overlay", root),
        ("Tests", "overlay", root),
    ]


async def test_a_failing_setup_stops_the_set_up_run_with_its_outcome() -> None:
    runs = ModeRuns({"setup": StepFailed("no lockfile")})

    ran = await images_of(FakeBuildRuntime()).run_set_up(
        set_up_in(SETUP), SetUpWork(runs, run_steps_through)
    )

    assert ran == SetupUnpassed(VerificationStep("setup", SETUP.command), StepFailed("no lockfile"))
    assert [run.name for run in runs.runs] == ["setup"]


async def test_a_set_up_run_without_a_setup_runs_only_the_steps_overlay() -> None:
    runs = ModeRuns()

    await images_of(FakeBuildRuntime()).run_set_up(
        set_up_in(None), SetUpWork(runs, run_steps_through)
    )

    assert [(run.name, run.mode) for run in runs.runs] == [
        ("Lint", "overlay"),
        ("Tests", "overlay"),
    ]


async def test_a_set_up_run_binds_the_kept_directory_it_names() -> None:
    runs = ModeRuns()

    await images_of(FakeBuildRuntime()).run_set_up(
        set_up_in(SETUP, "kept-slow"), SetUpWork(runs, run_steps_through)
    )

    assert [run.image for run in runs.runs] == [DigestSteps("sha256:a", (KEPT,))] * 3


async def test_a_set_up_run_naming_no_kept_directory_binds_none() -> None:
    runs = ModeRuns()

    await images_of(FakeBuildRuntime()).run_set_up(
        set_up_in(SETUP), SetUpWork(runs, run_steps_through)
    )

    assert [run.image for run in runs.runs] == [DigestSteps("sha256:a")] * 3


async def test_a_set_up_run_enters_its_work_around_the_setup_and_steps_in_the_checkout() -> None:
    runs, entered = ModeRuns(), list[str]()

    @asynccontextmanager
    async def enter(root: str) -> AsyncIterator[None]:
        entered.append(f"in {root}")
        yield
        entered.append(f"out after {len(runs.runs)} runs")

    await images_of(FakeBuildRuntime()).run_set_up(
        set_up_in(SETUP), SetUpWork(runs, run_steps_through, enter)
    )

    assert entered == ["in /state/checkouts/w1/set-slow", "out after 3 runs"]


async def test_a_set_up_run_drops_its_checkout_however_it_ends() -> None:
    checkouts = FakeCheckouts()
    images = StepImages(
        ContainerSite(
            RunSite(FakeBuildRuntime(), addresses=RunAddresses()),
            "w1",
            MIRROR,
            lambda: PROVEN,
            checkouts,
        )
    )

    await images.run_set_up(
        set_up_in(SETUP), SetUpWork(ModeRuns({"setup": StepFailed("no")}), run_steps_through)
    )

    assert checkouts.made == [("/state/checkouts/w1/set-slow", "abc")]
    assert checkouts.dropped == ["/state/checkouts/w1/set-slow"]
