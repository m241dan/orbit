"""Which run each of the gateway's refusals came from: the addresses of the containers orbit
starts, noted as the runtime starts them and forgotten as it removes them, and each refusal
recorded as an ``orbit.egress.refused`` event naming its run."""

from dataclasses import replace

import pytest

from orbit.agent.application.egress_refusals import (
    AddressingRuntime,
    RunAddresses,
    build_refusal_reports,
    record_refused_host,
)
from orbit.agent.application.ports import RuntimeFailed, StartedContainer, StartedPod
from orbit.agent.domain.containers import WORKSPACE_LABEL, BuildSpec, ContainerSpec, RunNetwork
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.turn_specs import ROLE_LABEL, TASK_LABEL
from orbit.tracing import AttributeKey, SpanEventName, SpanName
from tests.habitat_fakes import Answer, FakeBuildRuntime
from tests.telemetry_helpers import Traced

TURN_LABELS = {WORKSPACE_LABEL: "w1", TASK_LABEL: "T7", ROLE_LABEL: "coder"}
TURN_SPEC = ContainerSpec("slice", "root", (), {}, RunNetwork("w1"), None, None, TURN_LABELS)
PLAN = RegistryPlan({"docker.io": ("m.example.com",)})


def test_a_noted_container_is_found_at_its_address_until_forgotten() -> None:
    addresses = RunAddresses()
    addresses.note(StartedContainer("c1", "10.213.1.2"), TURN_LABELS)

    found = addresses.find("10.213.1.2")
    addresses.forget("c1")
    addresses.forget("c1")

    assert (found, addresses.find("10.213.1.2")) == (TURN_LABELS, {})


def test_a_container_without_an_address_isnt_noted() -> None:
    addresses = RunAddresses()
    addresses.note(StartedContainer("c1"), TURN_LABELS)

    assert addresses.find("None") == {}


def test_forgetting_by_labels_forgets_only_those_carrying_them() -> None:
    addresses = RunAddresses()
    addresses.note(StartedContainer("c1", "10.213.1.2"), TURN_LABELS)
    addresses.note(StartedContainer("c2", "10.213.1.3"), {WORKSPACE_LABEL: "w2"})

    addresses.forget_labelled({WORKSPACE_LABEL: "w1"})

    assert (addresses.find("10.213.1.2"), addresses.find("10.213.1.3")) == (
        {},
        {WORKSPACE_LABEL: "w2"},
    )


async def test_the_runtime_notes_each_container_it_starts_and_forgets_each_it_stops() -> None:
    addresses = RunAddresses()
    runtime = AddressingRuntime(FakeBuildRuntime(), addresses)

    started = await runtime.start(TURN_SPEC)
    noted = addresses.find("10.213.1.2")
    await runtime.stop(started.container_id)

    assert started == StartedContainer("container-1", "10.213.1.2")
    assert (noted, addresses.find("10.213.1.2")) == (TURN_LABELS, {})


async def test_the_runtime_forgets_the_containers_it_prunes() -> None:
    addresses = RunAddresses()
    fake = FakeBuildRuntime()
    runtime = AddressingRuntime(fake, addresses)
    await runtime.start(TURN_SPEC)

    await runtime.prune({TASK_LABEL: "T7"})

    assert addresses.find("10.213.1.2") == {}
    assert fake.prunes == [{TASK_LABEL: "T7"}]


async def test_the_runtime_starts_and_stops_pods_as_its_runtime_does() -> None:
    fake = FakeBuildRuntime()
    runtime = AddressingRuntime(fake, RunAddresses())
    spec = replace(TURN_SPEC, network="none")

    started = await runtime.start_pod([spec, spec], {})
    await runtime.stop_pod(started.pod_id)

    assert started == StartedPod("pod-1", ("container-1", "container-2"))
    assert fake.stopped == ["container-1", "container-2"]


async def test_the_runtime_passes_everything_else_on() -> None:
    fake = FakeBuildRuntime()
    runtime = AddressingRuntime(fake, RunAddresses())
    await runtime.start(TURN_SPEC)
    lines: list[str] = []

    listed = await runtime.list_containers({})
    built = await runtime.build(BuildSpec("/ctx", "Dockerfile", None, {}), lines.append)
    sliced = await runtime.add_slice(built, "tools", {}, lines.append)
    removed = await runtime.remove_images("w1", ())
    await runtime.remove_network("w1")
    capacity = await runtime.find_capacity()
    url = await runtime.ensure_gateway(GatewayTarget("orbit", 1, "w1"))
    await runtime.configure_registries(PLAN)

    assert [info.id for info in listed] == ["container-1"]
    assert (built, sliced) == (fake.habitat_id, fake.slice_id)
    assert removed == frozenset()
    assert fake.removed_networks == ["w1"]
    assert capacity == fake.memory_capacity
    assert url == fake.gateway_url
    assert fake.registries == [PLAN]
    with pytest.raises(RuntimeFailed):
        await runtime.list_processes("container-1")
    with pytest.raises(RuntimeFailed):
        async with runtime.spawn("container-1", ["true"], "/", {}):
            pass


async def test_the_runtime_spawns_with_the_line_limit_it_is_given() -> None:
    fake = FakeBuildRuntime()
    fake.answers = lambda spawned: Answer(0)
    runtime = AddressingRuntime(fake, RunAddresses())

    async with runtime.spawn("container-1", ["true"], "/", {}, 4096) as process:
        await process.wait()

    assert [spawned.limit for spawned in fake.spawned] == [4096]


def test_a_refusal_from_a_known_run_is_an_event_naming_its_task() -> None:
    traced = Traced()
    addresses = RunAddresses()
    addresses.note(StartedContainer("c1", "10.213.1.2"), TURN_LABELS)

    record_refused_host(traced.telemetry, addresses, "10.213.1.2", "evil.example")

    [span] = traced.spans(SpanName.EGRESS_REFUSAL)
    [event] = span.events
    assert event.name == SpanEventName.EGRESS_REFUSED
    assert dict(event.attributes or {}) == {
        AttributeKey.WORKSPACE_ID: "w1",
        AttributeKey.TASK_ID: "T7",
        AttributeKey.ROLE: "coder",
        AttributeKey.EGRESS_HOST: "evil.example",
        AttributeKey.EGRESS_CLIENT: "10.213.1.2",
    }


def test_a_refusal_from_an_unknown_address_is_recorded_with_no_task() -> None:
    traced = Traced()
    reports = build_refusal_reports("tok", traced.telemetry, RunAddresses())

    reports.record("10.213.1.99", "evil.example")

    [span] = traced.spans(SpanName.EGRESS_REFUSAL)
    [event] = span.events
    assert reports.token == "tok"
    assert dict(event.attributes or {}) == {
        AttributeKey.EGRESS_HOST: "evil.example",
        AttributeKey.EGRESS_CLIENT: "10.213.1.99",
    }
