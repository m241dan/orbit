import asyncio
from collections.abc import Mapping

import pytest

from orbit.agent.application.cleanups import enter_container
from orbit.agent.application.egress_refusals import (
    RunAddresses,
    build_refusal_reports,
    record_refused_host,
)
from orbit.agent.application.ports import StartedContainer
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.containers import WORKSPACE_LABEL, ContainerSpec, RunNetwork
from orbit.agent.domain.turn_specs import ROLE_LABEL, TASK_LABEL
from orbit.tracing import AttributeKey, SpanEventName, SpanName
from tests.habitat_fakes import FakeBuildRuntime
from tests.telemetry_helpers import Traced

TURN_LABELS = {WORKSPACE_LABEL: "w1", TASK_LABEL: "T7", ROLE_LABEL: "coder"}
TURN_SPEC = ContainerSpec("slice", "root", (), {}, RunNetwork("w1"), None, TURN_LABELS)
WAIT = 5.0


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


class AddressWatchingRuntime(FakeBuildRuntime):
    def __init__(self, addresses: RunAddresses) -> None:
        super().__init__()
        self.addresses = addresses
        self.seen_at_stop: list[Mapping[str, str]] = []

    async def stop(self, container_id: str) -> None:
        self.seen_at_stop.append(self.addresses.find("10.213.1.2"))
        await super().stop(container_id)


def watch_addresses() -> tuple[RunSite, AddressWatchingRuntime]:
    addresses = RunAddresses()
    runtime = AddressWatchingRuntime(addresses)
    return RunSite(runtime, addresses=addresses), runtime


async def test_a_run_containers_address_is_noted_while_it_runs_and_names_its_run() -> None:
    traced = Traced()
    site, _ = watch_addresses()

    async with enter_container(site, TURN_SPEC):
        record_refused_host(traced.telemetry, site.addresses, "10.213.1.2", "evil.example")

    [span] = traced.spans(SpanName.EGRESS_REFUSAL)
    assert span.attributes is not None
    assert (span.attributes[AttributeKey.TASK_ID], span.attributes[AttributeKey.ROLE]) == (
        "T7",
        "coder",
    )


async def test_a_run_containers_address_is_forgotten_before_it_is_stopped() -> None:
    site, runtime = watch_addresses()

    async with enter_container(site, TURN_SPEC):
        pass

    assert runtime.seen_at_stop == [{}]
    assert runtime.stopped == ["container-1"]


async def test_a_cancelled_run_forgets_its_address_before_its_container_is_stopped() -> None:
    site, runtime = watch_addresses()
    running = asyncio.Event()

    async def run() -> None:
        async with enter_container(site, TURN_SPEC):
            running.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(run())
    await asyncio.wait_for(running.wait(), WAIT)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert runtime.seen_at_stop == [{}]
    assert runtime.stopped == ["container-1"]


async def test_each_run_site_notes_only_its_own_containers() -> None:
    runtime = FakeBuildRuntime()
    first, second = (
        RunSite(runtime, addresses=RunAddresses()),
        RunSite(runtime, addresses=RunAddresses()),
    )

    async with enter_container(first, TURN_SPEC):
        found = (first.addresses.find("10.213.1.2"), second.addresses.find("10.213.1.2"))

    assert found == (TURN_LABELS, {})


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
