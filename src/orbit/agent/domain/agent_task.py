from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, assert_never

from orbit.agent.domain.habitat_proposals import (
    ProposalKept,
    ProposalLanded,
    ProposalLandedUnsaved,
)
from orbit.agent.domain.habitat_waits import NEED_PENDING
from orbit.agent.domain.memory import MEMORY_RESTARTS, AfterMemoryKill
from orbit.agent.domain.peer_mail import Pairing, word_pair_brief
from orbit.agent.domain.proofs import Proof, word_carried_proofs
from orbit.agent.domain.scenario_writing import INTERFACE_CHANGE, find_phase_lines
from orbit.agent.domain.scenarios import StoredScenario
from orbit.agent.domain.tool_arguments import read_text
from orbit.agent.domain.tools import (
    ATTACH_PROOF,
    CANNOT_PROVE,
    CHECK_MY_WORK,
    COMPLETE_TASK,
    JUDGE_SCENARIO,
    PROPOSE_HABITAT,
    REFER_APPEAL,
    REPAIR_PROOF,
    ProverJob,
)
from orbit.agent.domain.verification import (
    VerificationStep,
    fix_prompt,
    step_list,
    word_kill,
)
from orbit.protocol import AgentExitReason, TaskSpec
from orbit.wording import ELLIPSIS, keep_head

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
    "appealed",
    "unchecked",
]

TaskEnd = Literal["claim", "proposal", "proof", "judgement"]

SelfCheck = Literal["offered", "withheld"]

ScenarioCheck = Literal["hidden", "none"]

NeedHold = Literal["unasked", "held"]

ExitOutcome = Literal["verify", "crashed", "unfetched", "settled", "unproposed"]

FINISHED: frozenset[Phase] = frozenset(
    {"done", "fallback", "gave_up", "crashed", "proposed", "habitat", "appealed", "unchecked"}
)


def choose_after_memory_kill(phase: Phase, kills: int) -> AfterMemoryKill:
    return "resume" if phase not in FINISHED and kills <= MEMORY_RESTARTS else "fail"


STOP = "End your turn now."

CLAIM_RESTARTED = (
    "You ran out of memory and were restarted before orbit finished checking your work; call"
    " complete_task again once it's ready."
)

REFUSALS: dict[Phase, str] = {
    "assigned": "Call get_task first.",
    "verifying": "Orbit is already verifying your work; wait for that reply.",
    "done": "This task is finished. " + STOP,
    "fallback": "This task is finished. " + STOP,
    "gave_up": "This task is finished. " + STOP,
    "crashed": "This task is finished. " + STOP,
    "proposed": "This task is finished. " + STOP,
    "habitat": "This task waits for the habitat. " + STOP,
    "appealed": "This task waits for the answer to its appeal. " + STOP,
    "unchecked": "Orbit keeps your work to check it again. " + STOP,
}
NO_STEPS = "No verification steps are configured."
NO_SUGGESTIONS = "Orbit isn't taking suggestions."
NO_FINDINGS = "Orbit isn't taking findings."
NO_DISMISSALS = "Orbit isn't taking dismissals."
NO_VERDICTS = "Orbit isn't taking verdicts."
NO_PROOFS = "Orbit isn't taking proofs."


def word_unknown_step(names: Sequence[str]) -> str:
    return f"No step by that name; the steps are: {step_list(names)}."


@dataclass(frozen=True)
class Limits:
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
    verify: bool
    reply: str | None = None


@dataclass(frozen=True)
class CallAccepted:
    text: str


@dataclass(frozen=True)
class CallRefused:
    text: str


CallAnswer = CallAccepted | CallRefused


def read_give_up_reason(arguments: Mapping[str, Any]) -> str:
    return read_text(arguments, "reason")


MAX_PROGRESS_NOTE_CHARACTERS = 200


def read_progress_note(arguments: Mapping[str, Any]) -> str:
    return keep_head(read_text(arguments, "note").strip(), MAX_PROGRESS_NOTE_CHARACTERS, ELLIPSIS)


_FINISHING: dict[TaskEnd, str] = {
    "claim": (
        "When you have finished, call complete_task with a one-line summary of what you did;"
        " orbit then verifies your work and replies."
    ),
    "proposal": (
        "When you have finished, call propose_habitat; orbit then builds and proves your proposal"
        " and replies. The task is done only once a proposal lands."
    ),
    "proof": (
        "When your proof is ready, call attach_proof; orbit runs it at the reviewed commit and"
        " replies, and the task is done once a proof is confirmed. If you can't reproduce the"
        " finding, call cannot_prove with its id and the reason."
    ),
    "judgement": (
        "When you have decided, call judge_scenario with the scenario's id, your verdict and your"
        " words; that ends the task."
    ),
}

REPAIR_FINISHING = (
    "When the test is repaired, call repair_proof; orbit confirms the new version and replies, and"
    " the task is done once it's confirmed. If the repair would change what the test means, call"
    " refer_appeal with the appeal and why."
)


SELF_CHECK_SENTENCE = (
    " Before that last run_check, call check_my_work and go through what it returns."
)


HIDDEN_SCENARIOS_SENTENCE = (
    "Hidden scenarios check this task's behaviour through the interface its plan declares: build"
    " to the scenario sentences in your Done part. If you change a declared interface, add a line"
    f' to your complete_task summary starting "{INTERFACE_CHANGE}" and saying what changed.'
)


def find_scenario_check(scenarios: Sequence[StoredScenario], task_id: str) -> ScenarioCheck:
    """Whether hidden scenarios check the task ``task_id``: some scenario of ``scenarios`` that
    isn't retired names it in its needs."""
    return "hidden" if find_phase_lines(scenarios, (task_id,)) else "none"


@dataclass(frozen=True)
class TaskFinish:
    end: TaskEnd = "claim"
    self_check: SelfCheck = "withheld"
    proof: ProverJob = "finding"


CLAIM_WITHOUT_SELF_CHECK = TaskFinish()


_ENDING_TOOLS: tuple[tuple[TaskEnd, frozenset[str]], ...] = (
    ("proposal", frozenset({PROPOSE_HABITAT})),
    ("proof", frozenset({ATTACH_PROOF, CANNOT_PROVE, REPAIR_PROOF, REFER_APPEAL})),
    ("judgement", frozenset({JUDGE_SCENARIO})),
)


def choose_task_end(tools: Collection[str]) -> TaskEnd:
    """How a task granted ``tools`` ends: a claim when it may call ``complete_task``, else by the
    first of its ending tools it's granted, else a claim."""
    if COMPLETE_TASK in tools:
        return "claim"
    ends = (end for end, ending in _ENDING_TOOLS if not ending.isdisjoint(tools))
    return next(ends, "claim")


def choose_proof_job(tools: Collection[str]) -> ProverJob:
    """What a prover granted ``tools`` hands in: a repair, when it may repair and not prove."""
    repairs = REPAIR_PROOF in tools and ATTACH_PROOF not in tools
    return "repair" if repairs else "finding"


def _word_finishing(finish: TaskFinish) -> str:
    if finish.end == "proof" and finish.proof == "repair":
        return REPAIR_FINISHING
    return _FINISHING[finish.end]


def choose_self_check(tools: Collection[str]) -> SelfCheck:
    return "offered" if CHECK_MY_WORK in tools else "withheld"


def task_brief(
    task: TaskSpec,
    steps: Sequence[str] = (),
    max_checks: int = 0,
    pairing: Pairing | None = None,
    finish: TaskFinish = CLAIM_WITHOUT_SELF_CHECK,
) -> str:
    brief = (
        f"{task.prompt}\n\n{_word_finishing(finish)} If you can't do the task, call give_up with"
        " the reason."
    )
    if steps:
        brief += f"\n\nOrbit verifies your work with these checks, in order: {step_list(steps)}."
        if max_checks:
            brief += (
                " While you work, run single checks with run_check, naming one; you have"
                f" {max_checks} runs in all. As the last call before complete_task, run run_check"
                " with no step: it runs every check verification would run, in order, as one run,"
                " and orbit then counts those passes and doesn't run those checks again."
            )
            if finish.self_check == "offered":
                brief += SELF_CHECK_SENTENCE
    if pairing is not None:
        brief += f"\n\n{word_pair_brief(pairing.contract, pairing.side)}"
    return brief


def add_scenario_check(brief: str, scenarios: ScenarioCheck) -> str:
    return f"{brief}\n\n{HIDDEN_SCENARIOS_SENTENCE}" if scenarios == "hidden" else brief


def add_carried_proofs(task: TaskSpec, carried: Sequence[Proof]) -> TaskSpec:
    if not carried:
        return task
    return task.model_copy(update={"prompt": f"{task.prompt}\n\n{word_carried_proofs(carried)}"})


class AgentTask:
    def __init__(
        self,
        task: TaskSpec,
        limits: Limits,
        finish: TaskFinish = CLAIM_WITHOUT_SELF_CHECK,
    ) -> None:
        self.task = task
        self.finish = finish
        self.limits = limits
        self.phase: Phase = "assigned"
        self.alive = True
        self.attempt = 0
        self.checks = 0
        self.proposals = 0
        self.need: NeedHold = "unasked"
        self.summaries: list[str] = []

    def get_task(
        self,
        steps: Sequence[str] = (),
        can_check: bool = False,
        pairing: Pairing | None = None,
        carried: Sequence[Proof] = (),
        scenarios: ScenarioCheck = "none",
    ) -> str:
        if self.phase == "assigned":
            self.phase = "working"
        max_checks = self.limits.max_checks if can_check else 0
        task = add_carried_proofs(self.task, carried)
        brief = task_brief(task, steps, max_checks, pairing, self.finish)
        return add_scenario_check(brief, scenarios)

    def claim_done(self, summary: str) -> Claim:
        if self.phase != "working":
            return Claim(verify=False, reply=REFUSALS[self.phase])
        self.phase = "verifying"
        self.summaries.append(summary)
        return Claim(verify=True)

    def drop_claim(self) -> str:
        """Take back the claim being verified, the agent restarted before it was checked."""
        assert self.phase == "verifying"
        self.phase = "working"
        self.summaries.pop()
        return CLAIM_RESTARTED

    def passed(self) -> str:
        self.phase = "done"
        return "All verification steps passed. " + STOP

    def failed(self, step: VerificationStep, output: str, can_check: bool = False) -> str:
        if not self.alive or self.attempt >= self.limits.max_attempts:
            self.phase = "fallback"
            return (
                f"Verification still fails at {step.name!r}; another agent will take over. {STOP}"
            )
        self.phase = "working"
        self.attempt += 1
        then = (
            "Run that step with run_check once you've fixed it, then run run_check with no step and"
            if can_check
            else "Then"
        )
        return (
            f"{fix_prompt(step, output)}\n\n{then} call complete_task again."
            f" (Fix {self.attempt} of {self.limits.max_attempts}.)"
        )

    def fail_killed(self, step: VerificationStep) -> str:
        self.phase = "fallback"
        return f"{word_kill(step)}; the task is marked failed and your work is kept. {STOP}"

    def exited(self, reason: AgentExitReason) -> ExitOutcome:
        self.alive = False
        if self.phase == "assigned":
            return "unfetched"
        if self.phase != "working":
            return "settled"
        if reason == "crashed":
            self.phase = "crashed"
            return "crashed"
        if self.finish.end in ("proposal", "proof", "judgement"):
            return "unproposed"
        self.phase = "verifying"
        return "verify"

    def give_up(self, reason: str) -> CallAnswer:
        if self.phase != "working":
            return CallRefused(REFUSALS[self.phase])
        self.phase = "gave_up"
        return CallAccepted(f"Understood; the task is marked as given up. {STOP}")

    def end_given_up(self) -> bool:
        if self.phase not in ("assigned", "working"):
            return False
        self.phase = "gave_up"
        return True

    def ask_habitat(self, reply: str) -> CallAnswer:
        if self.phase != "working":
            return CallRefused(REFUSALS[self.phase])
        self.phase = "habitat"
        return CallAccepted(reply)

    def start_need(self) -> str | None:
        """Hold a ``needs_habitat`` call while orbit asks the forge smith, returning ``None``,
        unless the agent can't ask now; then why not."""
        if self.phase != "working":
            return REFUSALS[self.phase]
        if self.need == "held":
            return NEED_PENDING
        self.need = "held"
        return None

    def end_need(self) -> None:
        self.need = "unasked"

    def wait_for_tool(self, reply: str) -> str:
        self.phase = "habitat"
        return reply

    def propose(self) -> CallAnswer:
        if self.phase != "working":
            return CallRefused(REFUSALS[self.phase])
        self.phase = "proposed"
        self.proposals += 1
        return CallAccepted(f"Orbit takes on your proposal from here. {STOP}")

    def refuse_unproven(self) -> str | None:
        return None if self.phase == "working" else REFUSALS[self.phase]

    def end_unproven(self, reply: str) -> CallAnswer:
        refusal = self.refuse_unproven()
        if refusal is not None:
            return CallRefused(refusal)
        self.phase = "done"
        return CallAccepted(f"{reply} {STOP}")

    def start_proof(self) -> str | None:
        """Move to verifying while orbit confirms a proof, returning ``None``, unless the agent
        can't attach one now; then why not."""
        refusal = self.refuse_unproven()
        if refusal is None:
            self.phase = "verifying"
        return refusal

    def drop_proof(self) -> None:
        if self.phase == "verifying":
            self.phase = "working"

    def start_judgement(self) -> str | None:
        """Move to verifying while orbit acts on a judgement, returning ``None``, unless the
        agent can't judge now; then why not."""
        return self.start_proof()

    def drop_judgement(self) -> None:
        self.drop_proof()

    def end_judged(self, reply: str) -> str:
        return self.confirm_proof(reply)

    def start_appeal(self) -> str | None:
        """Move to verifying while orbit opens an appeal, returning ``None``, unless the agent
        can't appeal now; then why not."""
        return self.start_proof()

    def drop_appeal(self) -> None:
        self.drop_proof()

    def end_appealed(self, reply: str) -> str:
        self.phase = "appealed"
        return reply

    def keep_unchecked(self, reply: str) -> str:
        self.phase = "unchecked"
        return reply

    def confirm_proof(self, reply: str) -> str:
        self.phase = "done"
        return f"{reply} {STOP}"

    def drop_proposal(self) -> None:
        self.phase = "working"
        self.proposals -= 1

    @property
    def last_proposal(self) -> bool:
        return self.proposals >= self.limits.max_proposals

    def retry_proposal(self, failure: str) -> str:
        self.phase = "working"
        return (
            f"{failure}\n\nFix it, then call propose_habitat again."
            f" (Attempt {self.proposals + 1} of {self.limits.max_proposals}.)"
        )

    def land_proposal(self, landed: ProposalLanded | ProposalLandedUnsaved | ProposalKept) -> str:
        self.phase = "done"
        match landed:
            case ProposalLanded():
                return f"Orbit proved your habitat and landed it. {STOP}"
            case ProposalLandedUnsaved(failure=failure):
                return f"Orbit proved your habitat and landed it. {failure} {STOP}"
            case ProposalKept(task_id=task_id):
                return (
                    f"Orbit proved your habitat and gave it to task {task_id}, which asked for"
                    f" it; it lands with that task's change. {STOP}"
                )
            case unexpected:
                assert_never(unexpected)

    def break_proposal(self, failure: str) -> str:
        self.phase = "gave_up"
        return f"{failure}\n\nThat was the last attempt; the habitat is broken. {STOP}"

    def request_check(self) -> str | None:
        """Count a check run and return ``None`` if the agent may run one now, else why not."""
        if self.phase != "working":
            return REFUSALS[self.phase]
        if self.checks >= self.limits.max_checks:
            return f"You have used all {self.limits.max_checks} checks; call complete_task."
        self.checks += 1
        return None
