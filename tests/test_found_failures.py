from collections.abc import Mapping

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
    word_kill,
    word_retry,
)
from orbit.protocol import AgentExited, Event, Notice
from tests.agent_fakes import FakeTree, Steps, Ticks, trace_as
from tests.habitat_fakes import FakeCheckouts, FakeSpecCopies
from tests.habitat_path import LOCAL_MIRROR, prove_habitat
from tests.local_runtime import LocalRuntime
from tests.waiting import eventually

SMOKE = VerificationStep("Smoke", ("smoke",), "slow")
MUTATION = VerificationStep("Mutation tests", ("mutmut", "run"), "slow")
SOAK = VerificationStep("Soak", ("soak",), "slow")
REPORTING = CheckSet("slow", (SMOKE, MUTATION, SOAK), visibility="hidden")
HOLDING = CheckSet("slow", (SMOKE, SOAK), "holds_merges", "hidden")
SECRET = "SECRET-MARKER"
KILLED = StepKilled(SECRET)


async def find_run_env() -> Mapping[str, str]:
    return {}


def build_images() -> StepImages:
    record = prove_habitat("ws", None, ("Dockerfile",))
    run = RunSite(LocalRuntime(), addresses=RunAddresses())
    return StepImages(
        ContainerSite(
            run,
            "ws",
            LOCAL_MIRROR,
            lambda: record,
            FakeCheckouts(),
            find_run_env,
            "test-podman",
            spec_copies=FakeSpecCopies(),
        )
    )


class HiddenRuns:
    """Runs of ``check_set`` with ``steps``, each heard by its hold and by a listening trigger."""

    def __init__(self, steps: Steps, check_set: CheckSet) -> None:
        self.events: list[Event] = []
        self.heard: list[SetResult] = []
        self.finished: list[SetOutcome] = []
        slots = CheckSlots()
        site = SetSite(
            FakeTree(),
            steps,
            self.publish,
            lambda: False,
            self.hear,
            self.finish,
            CheckSeat(lambda: slots, "ws", lambda: BACKGROUND),
            build_images(),
            self.read_hidden,
            self.end,
            clock=Ticks(),
        )
        self.runs = SetRuns((check_set,), site, trace_as(SetTracing))

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def read_hidden(self, name: str, step: VerificationStep) -> Mapping[str, str]:
        return {}

    async def hear(self, result: SetResult) -> None:
        self.heard.append(result)

    async def end(self, result: SetResult) -> None:
        pass

    async def finish(self, outcome: SetOutcome) -> bool:
        self.finished.append(outcome)
        return True

    def notices(self) -> list[str]:
        return [event.message for event in self.events if isinstance(event, Notice)]

    async def run(self) -> None:
        self.runs.run("slow", "nightly")
        await eventually(lambda: any(isinstance(e, AgentExited) for e in self.events))


async def test_a_hidden_runs_real_failure_after_a_kill_raises_set_finished_naming_it() -> None:
    runs = HiddenRuns(Steps(KILLED, KILLED, KILLED, True, StepFailed(SECRET)), REPORTING)
    await runs.run()

    assert runs.finished == [SetOutcome("slow", "base", (SOAK.name, SECRET), visibility="hidden")]
    assert runs.runs.failures == {"slow": StepFailure(SOAK, SECRET)}
    assert runs.notices() == [word_retry(SMOKE, 1), word_retry(SMOKE, 2)]


async def test_a_hidden_holds_hears_the_real_failure_after_a_kill() -> None:
    runs = HiddenRuns(Steps(KILLED, KILLED, KILLED, StepFailed(SECRET)), HOLDING)
    await runs.run()

    [heard] = runs.heard
    assert heard.failure == StepFailure(SOAK, SECRET)
    assert [outcome.failed for outcome in runs.finished] == [(SOAK.name, SECRET)]


async def test_a_hidden_run_whose_every_failure_is_a_kill_raises_nothing_and_names_them() -> None:
    runs = HiddenRuns(Steps(*(KILLED,) * 3, True, *(KILLED,) * 3), REPORTING)
    await runs.run()

    assert runs.finished == []
    assert runs.notices()[-1] == "slow reported: Smoke, Soak failed. Its output is hidden."
    assert runs.runs.failures == {"slow": StepFailure(SMOKE, word_kill(SMOKE))}
