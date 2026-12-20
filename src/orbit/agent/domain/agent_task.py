"""One agent's work on one task: what orbit replies to it, and when the work gets verified.

The agent asks for its task, works, and claims it's done. Orbit verifies the claim; a failure
goes back to the same agent to fix, up to a limit, after which the task falls back to a fresh
agent. An agent that exits without claiming done is taken to have finished, unless its process
ended in an error, or it was to end its task by proposing a habitat, either of which fails the
task.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, assert_never

from orbit.agent.domain.habitat_proposals import ProposalLanded, ProposalLandedUnsaved
from orbit.agent.domain.peer_mail import Pairing, word_pair_brief
from orbit.agent.domain.tool_arguments import read_text
from orbit.agent.domain.tools import COMPLETE_TASK, PROPOSE_HABITAT
from orbit.agent.domain.verification import (
    VerificationStep,
    describe_kill,
    fix_prompt,
    step_list,
)
from orbit.protocol import AgentExitReason, TaskSpec

Phase = Literal[
    "assigned",
    "working",
    "verifying",
    "done",
    "fallback",
    "gave_up",
    "crashed",
    "proposed",
    "habitat",
]
"""Where the agent's work stands.

``assigned``: started, hasn't asked for the task yet. ``working``: has it. ``verifying``: claimed
it's done, and the checks are running. ``done``: the checks passed. ``fallback``: they failed with
no fixes left to ask of this agent, so another one takes over, or a step was killed every time it
ran, which fails the task. ``gave_up``: the agent said it can't. ``crashed``: its process ended
in an error while it worked, which fails the task, as a crash isn't a claim of done.
``proposed``: the habitat builder proposed a habitat, which orbit, not the agent, takes on.
``habitat``: the agent asked for what the habitat lacks, so the task waits for it, to run again.
"""

TaskEnd = Literal["claim", "proposal"]
"""How an agent ends its task: ``claim``, by claiming it's done, or ``proposal``, by proposing a
habitat, which orbit lands."""

ExitOutcome = Literal["verify", "crashed", "unfetched", "settled", "unproposed"]
"""What becomes of an agent's work once its process ends.

``verify``: it was working and didn't crash, so its work is verified as if claimed done.
``crashed``: it crashed while working, so the task ends in error unverified. ``unfetched``: it
never asked for its task, which fails it. ``settled``: its work was already past working, so
nothing more is done. ``unproposed``: it was to end its task by proposing, and stopped with no
proposal landed, which fails the task, as there's no work of its to verify.
"""

FINISHED: frozenset[Phase] = frozenset(
    {"done", "fallback", "gave_up", "crashed", "proposed", "habitat"}
)

STOP = "End your turn now."
REFUSALS: dict[Phase, str] = {
    "assigned": "Call get_task first.",
    "verifying": "Orbit is already verifying your work; wait for that reply.",
    "done": "This task is finished. " + STOP,
    "fallback": "This task is finished. " + STOP,
    "gave_up": "This task is finished. " + STOP,
    "crashed": "This task is finished. " + STOP,
    "proposed": "This task is finished. " + STOP,
    "habitat": "This task waits for the habitat. " + STOP,
}
NO_STEPS = "No verification steps are configured."
NO_SUGGESTIONS = "Orbit isn't taking suggestions."
NO_FINDINGS = "Orbit isn't taking findings."
NO_DISMISSALS = "Orbit isn't taking dismissals."


def visible_steps(
    steps: Sequence[VerificationStep], *, verify: bool
) -> tuple[VerificationStep, ...]:
    """The configured ``steps`` an agent is told of and may run: all of them if its work is
    verified (``verify``), else none, since no step will verify it."""
    return tuple(steps) if verify else ()


def unknown_step(names: Sequence[str]) -> str:
    """The refusal of a check run naming no step, listing the step ``names`` there are."""
    return f"No step by that name; the steps are: {step_list(names)}."


@dataclass(frozen=True)
class Limits:
    """How much one agent may ask of orbit on one task.

    ``max_attempts``: fixes asked of it before falling back to a fresh agent.
    ``max_checks``: verification steps it may run itself before claiming done.
    ``max_proposals``: habitats the builder may propose before the habitat is broken.
    ``contract_revisions``: changes a paired task's contract may have; the one that reaches it
    escalates the pair.
    """

    max_attempts: int = 5
    max_checks: int = 20
    max_proposals: int = 3
    contract_revisions: int = 3

    def __post_init__(self) -> None:
        limits = (self.max_attempts, self.max_checks, self.max_proposals, self.contract_revisions)
        if min(limits) < 1:
            raise ValueError("Limits must be at least 1.")


@dataclass(frozen=True)
class Claim:
    """The answer to a claim that the task is done: verify it, or reply with ``reply``."""

    verify: bool
    reply: str | None = None


@dataclass(frozen=True)
class CallAccepted:
    """A call orbit took on, answered with ``text``."""

    text: str


@dataclass(frozen=True)
class CallRefused:
    """A call orbit refused, answered with ``text``."""

    text: str


CallAnswer = CallAccepted | CallRefused
"""Whether orbit took on a call that ends the agent's work, and the reply saying so."""


def read_give_up_reason(arguments: Mapping[str, Any]) -> str:
    """Why the agent gives up its task, as ``arguments`` say; empty when they don't."""
    return read_text(arguments, "reason")


def read_progress_note(arguments: Mapping[str, Any]) -> str:
    """The progress note the agent reports with ``arguments``, as given; empty when they give
    none."""
    return read_text(arguments, "note")


_FINISHING: dict[TaskEnd, str] = {
    "claim": (
        "When you have finished, call complete_task with a one-line summary of what you did;"
        " orbit then verifies your work and replies."
    ),
    "proposal": (
        "When you have finished, call propose_habitat; orbit then builds and proves your proposal"
        " and replies. The task is done only once a proposal lands."
    ),
}
"""What an agent is told of finishing its task, by how it ends it."""


def choose_task_end(tools: Collection[str]) -> TaskEnd:
    """How an agent that may call ``tools`` ends its task: by proposing only when it can propose
    a habitat and can't claim the task done."""
    proposes = PROPOSE_HABITAT in tools and COMPLETE_TASK not in tools
    return "proposal" if proposes else "claim"


def task_brief(
    task: TaskSpec,
    steps: Sequence[str] = (),
    max_checks: int = 0,
    pairing: Pairing | None = None,
    end: TaskEnd = "claim",
) -> str:
    """The reply to ``get_task``: the task, the verification ``steps`` its work must pass, and
    how to report back, as it's to ``end``. With ``max_checks``, the agent may run that many
    steps itself; with a ``pairing``, its task's place in a working pair, it ends with
    :func:`word_pair_brief`."""
    brief = (
        f"{task.prompt}\n\n{_FINISHING[end]} If you can't do the task, call give_up with the"
        " reason."
    )
    if steps:
        brief += f"\n\nOrbit verifies your work with these checks, in order: {step_list(steps)}."
        if max_checks:
            brief += (
                " Before calling complete_task, run each of them with run_check, naming it; you"
                f" have {max_checks} runs in all. Run them in the listed order as the last thing"
                " before complete_task, with no other tool calls in between: orbit then counts"
                " those passes and doesn't run those checks again."
            )
    if pairing is not None:
        brief += f"\n\n{word_pair_brief(pairing.contract, pairing.side)}"
    return brief


class AgentTask:
    """The state of one agent working on ``task``, which it's to ``end`` so, driven by what the
    agent asks for."""

    def __init__(self, task: TaskSpec, limits: Limits, end: TaskEnd = "claim") -> None:
        self.task = task
        self.end = end
        self.limits = limits
        self.phase: Phase = "assigned"
        self.alive = True
        self.attempt = 0
        self.checks = 0
        self.proposals = 0  # Habitats proposed and taken on by orbit.
        self.summaries: list[str] = []  # One per claim orbit accepted, in order.

    def get_task(
        self, steps: Sequence[str] = (), can_check: bool = False, pairing: Pairing | None = None
    ) -> str:
        """The task, naming the verification ``steps`` its work must pass, whether the agent
        ``can_check`` them itself, and, for a paired task, its ``pairing``."""
        if self.phase == "assigned":
            self.phase = "working"
        max_checks = self.limits.max_checks if can_check else 0
        return task_brief(self.task, steps, max_checks, pairing, self.end)

    def claim_done(self, summary: str) -> Claim:
        if self.phase != "working":
            return Claim(verify=False, reply=REFUSALS[self.phase])
        self.phase = "verifying"
        self.summaries.append(summary)
        return Claim(verify=True)

    def passed(self) -> str:
        self.phase = "done"
        return "All verification steps passed. " + STOP

    def failed(self, step: VerificationStep, output: str, can_check: bool = False) -> str:
        """The checks failed at ``step``: ask this agent for a fix, or fall back. An agent that
        ``can_check`` is asked to run the step itself before claiming done again."""
        if not self.alive or self.attempt >= self.limits.max_attempts:
            self.phase = "fallback"
            return (
                f"Verification still fails at {step.name!r}; another agent will take over. {STOP}"
            )
        self.phase = "working"
        self.attempt += 1
        then = "Run that step with run_check once you've fixed it, then" if can_check else "Then"
        return (
            f"{fix_prompt(step, output)}\n\n{then} call complete_task again."
            f" (Fix {self.attempt} of {self.limits.max_attempts}.)"
        )

    def fail_killed(self, step: VerificationStep) -> str:
        """The checks' ``step`` was killed every time it ran: the machine's failure, not the
        work's, so no fix is asked for and the task fails."""
        self.phase = "fallback"
        return f"{describe_kill(step)}; the task is marked failed and your work is kept. {STOP}"

    def exited(self, reason: AgentExitReason) -> ExitOutcome:
        """What becomes of the work now the agent's process ended, as ``reason`` says: verify it
        if the agent was working and didn't crash, as a crash ends the task in error, and as
        does stopping when it was to end the task by proposing."""
        self.alive = False
        if self.phase == "assigned":
            return "unfetched"
        if self.phase != "working":
            return "settled"
        if reason == "crashed":
            self.phase = "crashed"
            return "crashed"
        if self.end == "proposal":
            return "unproposed"
        self.phase = "verifying"
        return "verify"

    def give_up(self, reason: str) -> CallAnswer:
        """Give the task up, taking the work to ``gave_up``: accepted while ``working``, else
        refused by phase, the phase unchanged."""
        if self.phase != "working":
            return CallRefused(REFUSALS[self.phase])
        self.phase = "gave_up"
        return CallAccepted(f"Understood; the task is marked as given up. {STOP}")

    def end_given_up(self) -> bool:
        """Give the task up as orbit decides, not the agent, taking the work to ``gave_up``
        from ``assigned`` or ``working``; returns whether it did, the phase unchanged in any
        other, as while orbit verifies the work."""
        if self.phase not in ("assigned", "working"):
            return False
        self.phase = "gave_up"
        return True

    def ask_habitat(self, reply: str) -> CallAnswer:
        """End the agent's work asking for what the habitat lacks, taking it to ``habitat``,
        answered with ``reply``: accepted while ``working``, else refused by phase, the phase
        unchanged."""
        if self.phase != "working":
            return CallRefused(REFUSALS[self.phase])
        self.phase = "habitat"
        return CallAccepted(reply)

    def wait_for_tool(self, reply: str) -> str:
        """The checks failed for want of a program, which the agent is taken to have asked the
        habitat for: the work goes to ``habitat``, the agent told ``reply``."""
        self.phase = "habitat"
        return reply

    def propose(self) -> CallAnswer:
        """End the agent's turn with a habitat proposal, taking the work to ``proposed``:
        accepted while ``working``, else refused by phase, the phase unchanged."""
        if self.phase != "working":
            return CallRefused(REFUSALS[self.phase])
        self.phase = "proposed"
        self.proposals += 1
        return CallAccepted(f"Orbit takes on your proposal from here. {STOP}")

    def drop_proposal(self) -> None:
        """The proposal taken on was never taken, the run over first: back to ``working``, as
        if it hadn't been made."""
        self.phase = "working"
        self.proposals -= 1

    @property
    def last_proposal(self) -> bool:
        """Whether the proposal taken on is the last the agent may make."""
        return self.proposals >= self.limits.max_proposals

    def retry_proposal(self, failure: str) -> str:
        """The proposal failed as ``failure`` says: back to work on another, the reply asking
        for it."""
        self.phase = "working"
        return (
            f"{failure}\n\nFix it, then call propose_habitat again."
            f" (Attempt {self.proposals + 1} of {self.limits.max_proposals}.)"
        )

    def land_proposal(self, landed: ProposalLanded | ProposalLandedUnsaved) -> str:
        """The proposal was proven and landed, as ``landed`` says, its record saved or not:
        the task is done."""
        self.phase = "done"
        match landed:
            case ProposalLanded():
                return f"Orbit proved your habitat and landed it. {STOP}"
            case ProposalLandedUnsaved(failure=failure):
                return f"Orbit proved your habitat and landed it. {failure} {STOP}"
            case unexpected:
                assert_never(unexpected)

    def break_proposal(self, failure: str) -> str:
        """The last proposal failed as ``failure`` says: the task is given up."""
        self.phase = "gave_up"
        return f"{failure}\n\nThat was the last attempt; the habitat is broken. {STOP}"

    def request_check(self) -> str | None:
        """Whether the agent may run a verification step now; ``None`` if so, else why not."""
        if self.phase != "working":
            return REFUSALS[self.phase]
        if self.checks >= self.limits.max_checks:
            return f"You have used all {self.limits.max_checks} checks; call complete_task."
        self.checks += 1
        return None
