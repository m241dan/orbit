import sys
from collections.abc import Mapping
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.set_runs import SetResult, SetRuns, SetSite
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import (
    CheckSet,
    StepFailed,
    StepFailure,
    StepKilled,
    VerificationStep,
)
from orbit.protocol import AgentExited, Event
from tests.agent_fakes import FakeTree, Steps, Ticks, trace_as
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.habitat_fakes import FakeCheckouts, FakeSpecCopies
from tests.habitat_path import LOCAL_MIRROR, prove_habitat
from tests.local_runtime import LocalRuntime
from tests.waiting import eventually

MUTATION = VerificationStep("Mutation tests", ("mutmut", "run"), "slow")
SOAK = VerificationStep("Soak", ("soak",), "slow")
REASON = "2 soak checks failed"


async def find_run_env() -> Mapping[str, str]:
    return {}


class HiddenRuns:
    def __init__(self, steps: Steps, check_set: CheckSet) -> None:
        self.events: list[Event] = []
        self.heard: list[SetResult] = []
        self.finished: list[SetOutcome] = []
        record = prove_habitat("ws", None, ("Dockerfile",))
        run = RunSite(LocalRuntime(), addresses=RunAddresses())
        container_site = ContainerSite(
            run,
            "ws",
            LOCAL_MIRROR,
            lambda: record,
            FakeCheckouts(),
            find_run_env,
            "test-podman",
            spec_copies=FakeSpecCopies(),
        )
        slots = CheckSlots()
        site = SetSite(
            FakeTree(),
            steps,
            self.publish,
            lambda: False,
            self.hear,
            self.finish,
            CheckSeat(lambda: slots, "ws", lambda: BACKGROUND),
            StepImages(container_site),
            self.read_hidden,
            self.end,
            clock=Ticks(),
        )
        self.runs = SetRuns((check_set,), site, trace_as(SetTracing))

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def read_hidden(self, name: str, step: str) -> Mapping[str, str]:
        return {}

    async def end(self, result: SetResult) -> None:
        pass

    async def hear(self, result: SetResult) -> None:
        self.heard.append(result)

    async def finish(self, outcome: SetOutcome) -> bool:
        self.finished.append(outcome)
        return True

    async def ended(self) -> None:
        await eventually(lambda: any(isinstance(e, AgentExited) for e in self.events))


async def test_a_hidden_step_killed_every_time_keeps_the_later_steps_real_failure() -> None:
    killed = StepKilled("Killed")
    steps = Steps(killed, killed, killed, StepFailed(REASON))
    held = CheckSet("slow", (MUTATION, SOAK), "holds_merges", "hidden")
    runs = HiddenRuns(steps, held)
    runs.runs.run("slow", "nightly")
    await runs.ended()

    [heard] = runs.heard
    assert heard.failures[1] == StepFailure(SOAK, REASON)
    assert [outcome.failed for outcome in runs.finished] == [(SOAK.name, REASON)]
    assert heard.failure == StepFailure(SOAK, REASON)
