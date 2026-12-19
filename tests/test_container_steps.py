"""Running verification steps where the habitat says: on the host while habitats are off, else
each in a fresh container from the proven slice's digest, on the workspace's run network with
the variables sending its traffic through the gateway's proxy, stopped once it ends, or refused
while the habitat was never proven."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

import pytest

from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.ports import ContainerPlace, HostPlace, RuntimeFailed
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.containers import STARTED_BY_LABEL, BindMount, RunNetwork
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.step_images import (
    NOT_READY_MESSAGE,
    DigestSteps,
    HostSteps,
    StepsRefused,
)
from orbit.agent.domain.verification import StepFailed, StepPassed, VerificationStep
from orbit.tracing import Attributes, AttributeValue, NoSpan, SpanEventName, use_span
from tests.habitat_fakes import (
    FakeBuildRuntime,
    FakeCheckouts,
    GatedStartRuntime,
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


@dataclass(frozen=True, eq=False)
class EventSpan(NoSpan):
    """A span noting the ``events`` recorded on it, each by its name with its attributes."""

    events: list[tuple[str, dict[str, AttributeValue]]] = field(default_factory=list)

    def event(self, name: str, attributes: Attributes | None = None) -> None:
        self.events.append((name, dict(attributes or {})))


def images_of(runtime: FakeBuildRuntime, record: HabitatRecord | None = PROVEN) -> StepImages:
    """Step images starting containers through ``runtime`` for the workspace ``w1``, as the
    habitat ``record`` stands."""
    return StepImages(
        ContainerSite(RunSite(runtime), "w1", MIRROR, lambda: record, FakeCheckouts())
    )


def test_steps_run_on_the_host_without_a_site() -> None:
    assert StepImages().choose_image() == HostSteps()


def test_steps_containers_are_limited_as_their_site_says_and_none_on_the_host() -> None:
    assert images_of(FakeBuildRuntime()).memory == convert_megabytes(4096)
    assert StepImages().memory is None


def test_the_image_follows_the_habitat_record() -> None:
    runtime = FakeBuildRuntime()

    assert images_of(runtime).choose_image() == DigestSteps("sha256:a")
    assert images_of(runtime, None).choose_image() == StepsRefused(NOT_READY_MESSAGE)


async def test_a_host_step_runs_in_the_place_it_is_given() -> None:
    steps = PlacedSteps()

    outcome = await StepImages().make_runner(steps, HostSteps())(LINT, CHECKOUT, HostPlace())

    assert outcome == StepPassed("ok")
    assert steps.runs == [StepRun("Lint", CHECKOUT, HostPlace())]


async def test_each_step_runs_in_a_fresh_container_from_the_digest_stopped_once_it_ends() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    run = images_of(runtime).make_runner(steps, DigestSteps("sha256:a"))

    outcomes = [await run(step, CHECKOUT, HostPlace()) for step in (LINT, TESTS)]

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
        RunSite(runtime, orbit_id="chat-1"), "w1", MIRROR, lambda: PROVEN, FakeCheckouts()
    )
    run = StepImages(site).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    await run(LINT, CHECKOUT, HostPlace())

    [(_, spec)] = runtime.started
    assert spec.labels[STARTED_BY_LABEL] == "chat-1"


async def test_a_steps_container_is_a_checks_asking_for_its_sites_test_access() -> None:
    runtime = FakeBuildRuntime()
    site = ContainerSite(
        RunSite(runtime), "w1", MIRROR, lambda: PROVEN, FakeCheckouts(), test_access="test-podman"
    )
    run = StepImages(site).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    await run(LINT, CHECKOUT, HostPlace())

    [(_, spec)] = runtime.started
    assert (spec.kind, spec.test_access) == ("check", "test-podman")


async def test_a_steps_container_asks_for_no_test_podman_by_default() -> None:
    runtime = FakeBuildRuntime()
    run = images_of(runtime).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    await run(LINT, CHECKOUT, HostPlace())

    [(_, spec)] = runtime.started
    assert (spec.kind, spec.test_access) == ("check", "none")


async def test_a_set_up_step_mounts_its_checkout_writable() -> None:
    runtime = FakeBuildRuntime()
    run = images_of(runtime).make_runner(PlacedSteps(), DigestSteps("sha256:a"), "writable")

    await run(LINT, CHECKOUT, HostPlace())

    [(_, spec)] = runtime.started
    assert spec.binds[0] == BindMount(CHECKOUT, CHECKOUT, "writable")


async def test_a_step_whose_container_fails_to_start_fails_with_the_runtimes_message() -> None:
    runtime, steps = FakeBuildRuntime(start_failure="no such image"), PlacedSteps()
    run = images_of(runtime).make_runner(steps, DigestSteps("sha256:a"))

    assert await run(LINT, CHECKOUT, HostPlace()) == StepFailed("no such image")
    assert (steps.runs, runtime.stopped) == ([], [])


async def test_a_container_that_fails_to_stop_leaves_the_steps_outcome_and_is_recorded() -> None:
    runtime = FakeBuildRuntime(stop_failure="podman went away")
    run = images_of(runtime).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    with use_span(EventSpan("check")) as span:
        outcome = await run(LINT, CHECKOUT, HostPlace())

    assert outcome == StepPassed("ok")
    assert span.events == [(SpanEventName.HABITAT_CLEANUP_FAILED, {"error": "podman went away"})]


async def test_a_step_cancelled_as_its_container_starts_stops_the_container_started() -> None:
    runtime, steps = GatedStartRuntime(), PlacedSteps()
    run = images_of(runtime).make_runner(steps, DigestSteps("sha256:a"))
    running = asyncio.ensure_future(run(LINT, CHECKOUT, HostPlace()))
    await asyncio.wait_for(runtime.starting.wait(), 5)

    running.cancel()
    await asyncio.sleep(0)
    runtime.gate.set()

    with pytest.raises(asyncio.CancelledError):
        await running
    assert (steps.runs, runtime.stopped, runtime.running) == ([], ["container-1"], [])


async def test_refused_steps_fail_with_the_refusal_running_nothing() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    run = images_of(runtime, None).make_runner(steps, StepsRefused(NOT_READY_MESSAGE))

    assert await run(LINT, CHECKOUT, HostPlace()) == StepFailed(NOT_READY_MESSAGE)
    assert (steps.runs, runtime.started) == ([], [])


PROXIED = {"HTTPS_PROXY": "http://orbit-gateway-r1:3128", "NO_PROXY": "orbit-gateway-r1"}
"""Variables sending a step's traffic through a gateway's proxy."""


async def find_proxied_env() -> Mapping[str, str]:
    """:data:`PROXIED`, as a site finds them."""
    return PROXIED


async def test_a_step_container_runs_on_the_run_network_with_the_sites_proxy_variables() -> None:
    runtime = FakeBuildRuntime()
    site = ContainerSite(RunSite(runtime), "w1", MIRROR, lambda: PROVEN, FakeCheckouts())
    proxied = replace(site, find_env=find_proxied_env)
    run = StepImages(proxied).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    await run(LINT, CHECKOUT, HostPlace())

    [(_, spec)] = runtime.started
    assert (spec.network, dict(spec.env)) == (RunNetwork("w1"), PROXIED)


async def test_a_step_whose_gateway_fails_fails_with_the_runtimes_message() -> None:
    async def refuse_gateway() -> Mapping[str, str]:
        raise RuntimeFailed("no --gateway-image")

    runtime = FakeBuildRuntime()
    site = ContainerSite(RunSite(runtime), "w1", MIRROR, lambda: PROVEN, FakeCheckouts())
    run = StepImages(replace(site, find_env=refuse_gateway)).make_runner(
        PlacedSteps(), DigestSteps("sha256:a")
    )

    assert await run(LINT, CHECKOUT, HostPlace()) == StepFailed("no --gateway-image")
    assert runtime.started == []


async def test_runners_sharing_a_run_env_find_its_variables_once() -> None:
    asked: list[str] = []

    async def find_counted_env() -> Mapping[str, str]:
        asked.append("env")
        return PROXIED

    runtime = FakeBuildRuntime()
    site = ContainerSite(RunSite(runtime), "w1", MIRROR, lambda: PROVEN, FakeCheckouts())
    images = StepImages(replace(site, find_env=find_counted_env))
    env = images.make_run_env()
    set_up = images.make_runner(PlacedSteps(), DigestSteps("sha256:a"), "writable", env)
    check = images.make_runner(PlacedSteps(), DigestSteps("sha256:a"), env=env)

    await set_up(LINT, CHECKOUT, HostPlace())
    await check(TESTS, CHECKOUT, HostPlace())

    assert asked == ["env"]
    assert [dict(spec.env) for _, spec in runtime.started] == [PROXIED] * 2


async def test_a_run_on_the_host_has_no_variables() -> None:
    assert await StepImages().make_run_env().find() == {}
