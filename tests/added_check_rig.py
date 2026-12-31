import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

from orbit.agent.application.ports import ContainerPlace, Reply
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.verification import StepFailed, StepOutcome, StepPassed, VerificationStep
from orbit.protocol import TurnEndReason
from tests.agent_fakes import Call, FakeTree, Script
from tests.habitat_fakes import FakeCheckouts

SMOKE = VerificationStep("Smoke", ("smoke",))
TYPES = VerificationStep("Types", ("mypy", "src"))
SOAK = VerificationStep("Soak", ("soak",), set="nightly")


def write_config(*steps: VerificationStep) -> str:
    """A project config whose ``[[verification.steps]]`` are ``steps``, in order."""
    return "".join(_write_step(step) for step in steps)


def _write_step(step: VerificationStep) -> str:
    in_set = "" if step.set is None else f"set = {json.dumps(step.set)}\n"
    return (
        "[[verification.steps]]\n"
        f"name = {json.dumps(step.name)}\n"
        f"command = {json.dumps(list(step.command))}\n"
        f"{in_set}"
    )


class NamedSteps:
    """A step runner failing the steps whose commands are in ``failing`` once each has passed
    ``passes_first`` times, and passing the rest, noting each run's name and command in
    :attr:`runs`."""

    def __init__(self, failing: Collection[tuple[str, ...]] = (), passes_first: int = 0) -> None:
        self.failing = set(failing)
        self.passes_first = passes_first
        self.runs: list[tuple[str, tuple[str, ...]]] = []

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        earlier = self.runs.count((step.name, step.command))
        self.runs.append((step.name, step.command))
        if step.command in self.failing and earlier >= self.passes_first:
            return StepFailed(f"{step.name} failed", exit_status=1)
        return StepPassed(f"{step.name} passed")

    @property
    def names(self) -> list[str]:
        return [name for name, _ in self.runs]


@dataclass
class Replies:
    """The text of each reply a script got, by the tool called, in order."""

    texts: list[tuple[str, str]] = field(default_factory=list)

    def note(self, tool: str, reply: Reply) -> None:
        self.texts.append((tool, reply.text))

    def of(self, tool: str) -> list[str]:
        return [text for called, text in self.texts if called == tool]


def writes_config(
    checkouts: FakeCheckouts,
    text: str | None,
    replies: Replies,
    checks: Sequence[str | None] = (),
) -> Script:
    """A coder whose work writes ``text`` as its project config, unless it's ``None``, then
    calls ``run_check`` for each of ``checks``, ``None`` asking for a whole pass, and claims the
    task done, noting each reply."""

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        if text is not None:
            checkouts.copy_changes[FakeTree.path] = {CONFIG_PATH: text}
        for step in checks:
            asked = {} if step is None else {"step": step}
            replies.note("run_check", await call("run_check", **asked))
        replies.note("complete_task", await call("complete_task", summary="Add a check"))
        return "completed"

    return script
