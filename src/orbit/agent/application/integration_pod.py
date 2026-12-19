"""A pair's integration check: a pod with no route out, one container per side, where the
contract's services start, each waited on until its ``ready`` URL answers, polled from inside the
pod, and its steps then run in order, each in its side's container; the pod is removed however
the check ends, cancelled too."""

import asyncio
from collections.abc import Mapping, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass

from orbit.agent.application.ports import (
    ContainerPlace,
    HabitatRuntime,
    RunningProcess,
    RuntimeFailed,
    StepRunner,
)
from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.domain.pair_integration import (
    POD_START,
    READY_POLL,
    READY_TRIES,
    IntegrationFailed,
    build_ready_probe,
    build_step_command,
    name_service,
    name_step,
    word_not_ready,
    word_service_exit,
)
from orbit.agent.domain.pairs import Contract, IntegrationService, IntegrationStep
from orbit.agent.domain.verification import StepPassed, VerificationStep
from orbit.execution.cancelling import shielded
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.tracing import current_span


@dataclass(frozen=True)
class PodSide:
    """A side's place in its pair's integration pod: the workspace ``workspace_id``'s container,
    started from ``spec`` through its ``runtime``, its parked work's checkout at ``checkout``,
    where its commands run, and its steps run by ``run_step``."""

    workspace_id: str
    runtime: HabitatRuntime
    spec: ContainerSpec
    checkout: str
    run_step: StepRunner


@dataclass(frozen=True)
class _Started:
    """A side's container started in the pod: ``container_id``, of ``side``."""

    side: PodSide
    container_id: str


class IntegrationPod:
    """Runs a pair's integration check in a pod ``runtime`` starts labelled ``labels``, waiting
    with ``sleep`` between asking whether a service is ready."""

    def __init__(
        self, runtime: HabitatRuntime, labels: Mapping[str, str], sleep: Sleep = sleep_for
    ) -> None:
        self._runtime = runtime
        self._labels = labels
        self._sleep = sleep

    async def run(self, sides: Sequence[PodSide], contract: Contract) -> IntegrationFailed | None:
        """Run ``contract``'s integration check in a pod of a container per one of ``sides``:
        its services, each in its workspace's container, kept running and waited on until
        ready, then its steps, in order; returns where it failed, none if it passed. The pod is
        removed however it ends; its removal failing is recorded on the span current."""
        try:
            pod = await self._runtime.start_pod([side.spec for side in sides], self._labels)
        except RuntimeFailed as error:
            return IntegrationFailed(POD_START, None, str(error))
        try:
            started = {
                side.workspace_id: _Started(side, container_id)
                for side, container_id in zip(sides, pod.container_ids, strict=True)
            }
            return await self._check(started, contract)
        finally:
            await shielded(asyncio.ensure_future(self._stop(pod.pod_id)))

    async def _stop(self, pod_id: str) -> None:
        """Remove the pod ``pod_id``, a failure recorded on the span current."""
        try:
            await self._runtime.stop_pod(pod_id)
        except RuntimeFailed as error:
            current_span().error(f"Couldn't remove the integration pod: {error}", error)

    async def _check(
        self, started: Mapping[str, _Started], contract: Contract
    ) -> IntegrationFailed | None:
        """Where ``contract``'s check failed in the containers ``started``, by workspace, its
        services left running until it ends; none if it passed."""
        async with AsyncExitStack() as services:
            for service in contract.services:
                failed = await self._start_service(services, started[service.workspace_id], service)
                if failed is not None:
                    return failed
            for number, step in enumerate(contract.steps, start=1):
                failed = await self._run_step(started[step.workspace_id], number, step)
                if failed is not None:
                    return failed
        return None

    async def _start_service(
        self, services: AsyncExitStack, started: _Started, service: IntegrationService
    ) -> IntegrationFailed | None:
        """Start ``service`` in ``started``'s container, kept running in ``services``, and wait
        until it's ready; returns why it failed, none once it's ready."""
        name = name_service(service)
        workspace = started.side.workspace_id
        spawn = self._runtime.spawn(
            started.container_id, service.command, started.side.checkout, {}
        )
        try:
            process = await services.enter_async_context(spawn)
            ready = await self._wait_ready(started, service, process)
        except RuntimeFailed as error:
            return IntegrationFailed(name, workspace, str(error))
        return None if ready is None else IntegrationFailed(name, workspace, ready)

    async def _wait_ready(
        self, started: _Started, service: IntegrationService, process: RunningProcess
    ) -> str | None:
        """Ask whether ``service``, running as ``process``, is ready, from ``started``'s
        container, every :data:`READY_POLL` until it is; returns why it never was: it exited,
        or didn't answer in :data:`READY_TRIES` asks; none once it's ready."""
        for _ in range(READY_TRIES):
            if process.returncode is not None:
                output, errors = await process.communicate()
                text = (output + errors).decode(errors="replace")
                return word_service_exit(process.returncode, text)
            if await self._is_ready(started, service):
                return None
            await self._sleep(READY_POLL)
        return word_not_ready(service)

    async def _is_ready(self, started: _Started, service: IntegrationService) -> bool:
        """Whether ``service``'s ``ready`` URL answers 2xx, asked once in ``started``'s
        container."""
        probe = build_ready_probe(service.ready)
        spawn = self._runtime.spawn(started.container_id, probe, started.side.checkout, {})
        async with spawn as process:
            await process.communicate()
        return process.returncode == 0

    async def _run_step(
        self, started: _Started, number: int, step: IntegrationStep
    ) -> IntegrationFailed | None:
        """Run ``step``, the check's ``number``th, in ``started``'s container through its side's
        step runner; returns why it failed, none if it passed."""
        side = started.side
        name = name_step(number, step)
        verification = VerificationStep(name=name, command=build_step_command(step))
        place = ContainerPlace(started.container_id, side.checkout)
        outcome = await side.run_step(verification, side.checkout, place)
        if isinstance(outcome, StepPassed):
            return None
        return IntegrationFailed(name, side.workspace_id, outcome.output)
