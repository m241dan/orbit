from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from orbit.agent.domain.agent_task import (
    CLAIM_RESTARTED,
    HIDDEN_SCENARIOS_SENTENCE,
    MAX_PROGRESS_NOTE_CHARACTERS,
    NO_STEPS,
    NO_SUGGESTIONS,
    REFUSALS,
    STOP,
    AgentTask,
    CallAccepted,
    CallRefused,
    ExitOutcome,
    Limits,
    Phase,
    SelfCheck,
    TaskEnd,
    TaskFinish,
    choose_self_check,
    choose_task_end,
    find_scenario_check,
    read_progress_note,
    task_brief,
    word_unknown_step,
)
from orbit.agent.domain.habitat_proposals import ProposalLanded, ProposalLandedUnsaved
from orbit.agent.domain.habitat_waits import NEED_PENDING
from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.scenarios import (
    Scenario,
    StoredScenario,
    retire_scenario,
)
from orbit.agent.domain.verification import VerificationStep
from orbit.execution import ignore_change
from orbit.protocol import PLANNER_SCENARIO_AUTHOR, AgentExitReason, TaskSpec
from orbit.wording import ELLIPSIS

STEP = VerificationStep(name="Unit tests", command=("pytest",))


def working(limits: Limits | None = None) -> AgentTask:
    agent_task = AgentTask(TaskSpec(prompt="Add a flag."), limits or Limits())
    agent_task.get_task()
    return agent_task


def verifying(limits: Limits | None = None) -> AgentTask:
    agent_task = working(limits)
    assert agent_task.claim_done("added it").verify
    return agent_task


@pytest.mark.parametrize(
    ("note", "expected"),
    [
        ("  reading the CLI\n", "reading the CLI"),
        ("x" * MAX_PROGRESS_NOTE_CHARACTERS, "x" * MAX_PROGRESS_NOTE_CHARACTERS),
        (
            "x" * (MAX_PROGRESS_NOTE_CHARACTERS + 1),
            "x" * (MAX_PROGRESS_NOTE_CHARACTERS - 1) + ELLIPSIS,
        ),
    ],
    ids=["padded", "at the limit", "one over"],
)
def test_a_progress_note_is_stripped_and_cut_short_at_the_limit(note: str, expected: str) -> None:
    assert read_progress_note({"note": note}) == expected


def test_starts_assigned() -> None:
    assert AgentTask(TaskSpec(prompt="x"), Limits()).phase == "assigned"


def test_hands_out_its_prompt_and_starts_working() -> None:
    agent_task = AgentTask(TaskSpec(prompt="Add a flag."), Limits())
    brief = agent_task.get_task()
    assert "Add a flag." in brief and "complete_task" in brief and "give_up" in brief
    assert agent_task.phase == "working"


def test_without_steps_the_brief_names_no_checks() -> None:
    brief = AgentTask(TaskSpec(prompt="Add a flag."), Limits()).get_task()
    assert "checks" not in brief and "run_check" not in brief


def test_the_brief_names_the_checks_and_how_many_the_agent_may_run() -> None:
    agent_task = AgentTask(TaskSpec(prompt="Add a flag."), Limits(max_checks=7))
    brief = agent_task.get_task(("Ruff lint", "Unit tests, full coverage"), can_check=True)
    assert (
        "Orbit verifies your work with these checks, in order:"
        " `Ruff lint`, `Unit tests, full coverage`." in brief
    )
    assert "run single checks with run_check, naming one" in brief and "7 runs in all" in brief


REUSE_SENTENCE = (
    " As the last call before complete_task, run run_check with no step: it runs every check"
    " verification would run, in order, as one run, and orbit then counts those passes and"
    " doesn't run those checks again."
)


def test_the_brief_asks_for_a_no_step_run_check_last_after_the_run_count() -> None:
    brief = task_brief(TaskSpec(prompt="Add a flag."), ("Ruff lint",), max_checks=7)
    assert brief.endswith(f"you have 7 runs in all.{REUSE_SENTENCE}")
    assert "Run them in the listed order" not in brief


def test_the_brief_with_checks_but_no_budget_only_names_the_checks() -> None:
    brief = task_brief(TaskSpec(prompt="Add a flag."), ("Ruff lint",), max_checks=0)
    assert brief.endswith("Orbit verifies your work with these checks, in order: `Ruff lint`.")


def test_the_brief_asks_for_no_ordered_checks_when_the_agent_may_not_run_them() -> None:
    brief = task_brief(TaskSpec(prompt="Add a flag."), ("Ruff lint",), max_checks=0)
    assert REUSE_SENTENCE not in brief


def test_the_brief_asks_for_no_ordered_checks_without_steps() -> None:
    brief = task_brief(TaskSpec(prompt="Add a flag."), (), max_checks=7)
    assert REUSE_SENTENCE not in brief


SELF_CHECK_SENTENCE = (
    " Before that last run_check, call check_my_work and go through what it returns."
)

OFFERED = TaskFinish(self_check="offered")


def test_the_brief_of_an_agent_with_check_my_work_asks_for_it_before_the_last_run() -> None:
    brief = task_brief(TaskSpec(prompt="Add a flag."), ("Ruff lint",), 7, None, OFFERED)
    assert brief.endswith(f"you have 7 runs in all.{REUSE_SENTENCE}{SELF_CHECK_SENTENCE}")


@pytest.mark.parametrize(("steps", "max_checks"), [(("Ruff lint",), 0), ((), 7)])
def test_the_brief_asks_for_check_my_work_only_with_checks_to_run(
    steps: tuple[str, ...], max_checks: int
) -> None:
    brief = task_brief(TaskSpec(prompt="Add a flag."), steps, max_checks, None, OFFERED)
    assert "check_my_work" not in brief


def test_an_agent_task_offered_the_self_check_asks_for_it_in_its_brief() -> None:
    agent_task = AgentTask(
        TaskSpec(prompt="Add a flag."), Limits(max_checks=7), TaskFinish("claim", "offered")
    )
    assert agent_task.get_task(("Ruff lint",), can_check=True).endswith(SELF_CHECK_SENTENCE)


@pytest.mark.parametrize(
    ("tools", "self_check"),
    [
        (("get_task", "run_check", "check_my_work"), "offered"),
        (("get_task", "run_check"), "withheld"),
    ],
)
def test_only_an_agent_granted_check_my_work_is_offered_the_self_check(
    tools: tuple[str, ...], self_check: SelfCheck
) -> None:
    assert choose_self_check(tools) == self_check


def test_an_agent_without_run_check_is_told_the_checks_but_not_to_run_them() -> None:
    brief = AgentTask(TaskSpec(prompt="Add a flag."), Limits()).get_task(("Unit tests",))
    assert "Unit tests" in brief and "run_check" not in brief


def test_asking_again_hands_out_the_same_task_without_changing_phase() -> None:
    agent_task = verifying()
    assert "Add a flag." in agent_task.get_task()
    assert agent_task.phase == "verifying"


def test_claiming_done_starts_verification_and_keeps_the_summary() -> None:
    agent_task = working()
    claim = agent_task.claim_done("added the --fast flag")
    assert claim.verify and claim.reply is None
    assert agent_task.phase == "verifying"
    assert agent_task.summaries == ["added the --fast flag"]


def test_claiming_done_before_getting_the_task_is_refused() -> None:
    agent_task = AgentTask(TaskSpec(prompt="x"), Limits())
    claim = agent_task.claim_done("done")
    assert not claim.verify
    assert claim.reply is not None and "get_task" in claim.reply
    assert agent_task.phase == "assigned"


def test_a_second_claim_while_verifying_is_refused() -> None:
    agent_task = verifying()
    claim = agent_task.claim_done("done again")
    assert not claim.verify
    assert claim.reply is not None and "already" in claim.reply
    assert agent_task.summaries == ["added it"]


def test_claiming_done_after_finishing_is_refused() -> None:
    agent_task = verifying()
    agent_task.passed()
    claim = agent_task.claim_done("again")
    assert not claim.verify and claim.reply is not None and "finished" in claim.reply


def test_passing_finishes_and_tells_the_agent_to_stop() -> None:
    agent_task = verifying()
    assert "End your turn" in agent_task.passed()
    assert agent_task.phase == "done"


def test_failing_asks_for_a_fix_in_the_same_session() -> None:
    agent_task = verifying(Limits(max_attempts=5))
    reply = agent_task.failed(STEP, "1 failed")
    assert agent_task.phase == "working"
    assert agent_task.attempt == 1
    assert "Unit tests" in reply and "1 failed" in reply
    assert "Then call complete_task again." in reply and "1 of 5" in reply
    assert "run_check" not in reply


def test_an_agent_with_run_check_is_asked_to_run_the_failed_step_before_claiming() -> None:
    reply = verifying().failed(STEP, "1 failed", can_check=True)
    assert (
        "Run that step with run_check once you've fixed it, then run run_check with no step and"
        " call complete_task again." in reply
    )


def test_failing_after_the_last_attempt_falls_back() -> None:
    agent_task = verifying(Limits(max_attempts=1))
    agent_task.failed(STEP, "1 failed")
    assert agent_task.claim_done("fixed").verify
    reply = agent_task.failed(STEP, "still failing")
    assert agent_task.phase == "fallback"
    assert agent_task.attempt == 1
    assert "End your turn" in reply


def test_exiting_while_working_counts_as_claiming_done() -> None:
    agent_task = working()
    assert agent_task.exited("finished") == "verify"
    assert agent_task.phase == "verifying"
    assert not agent_task.alive
    assert agent_task.summaries == []


def habitat_builder() -> AgentTask:
    agent_task = AgentTask(TaskSpec(prompt="Write the habitat."), Limits(), TaskFinish("proposal"))
    agent_task.get_task()
    return agent_task


def test_the_brief_of_a_proposer_asks_for_a_proposal_not_a_claim() -> None:
    brief = AgentTask(TaskSpec(prompt="Write it."), Limits(), TaskFinish("proposal")).get_task()
    assert "call propose_habitat" in brief and "give_up" in brief
    assert "complete_task" not in brief


@pytest.mark.parametrize("reason", ["finished", "killed"])
def test_a_proposer_stopping_without_landing_one_isnt_taken_to_have_finished(
    reason: AgentExitReason,
) -> None:
    agent_task = habitat_builder()
    assert agent_task.exited(reason) == "unproposed"
    assert agent_task.phase == "working"
    assert not agent_task.alive


def test_a_proposer_crashing_ends_the_task_as_any_crash_does() -> None:
    assert habitat_builder().exited("crashed") == "crashed"


@pytest.mark.parametrize(
    ("tools", "ending"),
    [
        (("get_task", "complete_task"), "claim"),
        (("get_task", "propose_habitat"), "proposal"),
        (("get_task", "complete_task", "propose_habitat"), "claim"),
        (("get_task",), "claim"),
        (("get_task", "cannot_prove"), "proof"),
        (("get_task", "complete_task", "cannot_prove"), "claim"),
        (("get_task", "propose_habitat", "cannot_prove"), "proposal"),
        (("get_task", "attach_proof"), "proof"),
        (("get_task", "attach_proof", "cannot_prove"), "proof"),
        (("get_task", "complete_task", "attach_proof"), "claim"),
        (("get_task", "read_scenario", "judge_scenario"), "judgement"),
        (("get_task", "complete_task", "judge_scenario"), "claim"),
    ],
)
def test_an_agent_ends_its_task_by_proposing_only_when_thats_its_one_way(
    tools: tuple[str, ...], ending: TaskEnd
) -> None:
    assert choose_task_end(tools) == ending


def arbiter() -> AgentTask:
    agent_task = AgentTask(TaskSpec(prompt="Judge S1."), Limits(), TaskFinish("judgement"))
    agent_task.get_task()
    return agent_task


def test_the_brief_of_an_arbiter_ends_with_how_to_judge() -> None:
    brief = AgentTask(TaskSpec(prompt="Judge S1."), Limits(), TaskFinish("judgement")).get_task()
    assert brief == (
        "Judge S1.\n\nWhen you have decided, call judge_scenario with the scenario's id, your"
        " verdict and your words; that ends the task. If you can't do the task, call give_up with"
        " the reason."
    )


def test_judging_verifies_while_orbit_acts_then_ends_the_task() -> None:
    agent_task = arbiter()
    assert agent_task.start_judgement() is None
    assert agent_task.start_judgement() == REFUSALS["verifying"]
    assert agent_task.end_judged("Judged S1: code.") == "Judged S1: code. End your turn now."
    assert agent_task.phase == "done"


def test_a_refused_judgement_leaves_the_arbiter_working() -> None:
    agent_task = arbiter()
    agent_task.start_judgement()
    agent_task.drop_judgement()
    assert agent_task.phase == "working"


def test_an_arbiter_exiting_without_judging_isnt_verified() -> None:
    assert arbiter().exited("finished") == "unproposed"


def prover() -> AgentTask:
    agent_task = AgentTask(TaskSpec(prompt="Prove F2."), Limits(), TaskFinish("proof"))
    agent_task.get_task()
    return agent_task


def test_the_brief_of_a_prover_ends_with_how_to_attach_a_proof_or_say_it_cant_prove_it() -> None:
    brief = AgentTask(TaskSpec(prompt="Prove F2."), Limits(), TaskFinish("proof")).get_task()
    assert brief == (
        "Prove F2.\n\nWhen your proof is ready, call attach_proof; orbit runs it at the reviewed"
        " commit and replies, and the task is done once a proof is confirmed. If you can't"
        " reproduce the finding, call cannot_prove with its id and the reason. If you can't do"
        " the task, call give_up with the reason."
    )


def test_attaching_a_proof_while_working_verifies_while_orbit_confirms_it() -> None:
    agent_task = prover()
    assert agent_task.start_proof() is None
    assert agent_task.phase == "verifying"
    assert agent_task.start_proof() == REFUSALS["verifying"]


def test_a_proof_orbit_confirms_finishes_the_task_and_ends_the_turn() -> None:
    agent_task = prover()
    agent_task.start_proof()
    assert agent_task.confirm_proof("Orbit confirmed your proof: F2 is proven.") == (
        "Orbit confirmed your proof: F2 is proven. " + STOP
    )
    assert agent_task.phase == "done"


def test_a_proof_orbit_refuses_leaves_the_prover_working() -> None:
    agent_task = prover()
    agent_task.start_proof()
    agent_task.drop_proof()
    assert agent_task.phase == "working"


def test_dropping_a_proof_after_the_task_finished_leaves_it_finished() -> None:
    agent_task = prover()
    agent_task.give_up("No way in.")
    agent_task.drop_proof()
    assert agent_task.phase == "gave_up"


@pytest.mark.parametrize("phase", ["assigned", "done", "gave_up", "crashed"])
def test_attaching_a_proof_outside_work_is_refused_by_phase(phase: Phase) -> None:
    agent_task = in_phase(phase)
    assert agent_task.start_proof() == REFUSALS[phase]
    assert agent_task.phase == phase


@pytest.mark.parametrize("reason", ["finished", "killed"])
def test_a_prover_stopping_without_saying_it_cant_prove_ends_as_a_proposer_would(
    reason: AgentExitReason,
) -> None:
    agent_task = prover()
    assert agent_task.exited(reason) == "unproposed"
    assert agent_task.phase == "working"


def test_saying_it_cant_prove_while_working_finishes_the_task_and_ends_the_turn() -> None:
    agent_task = prover()
    assert agent_task.refuse_unproven() is None
    assert agent_task.end_unproven("Noted: F2 stays unproven.") == CallAccepted(
        "Noted: F2 stays unproven. " + STOP
    )
    assert agent_task.phase == "done"


@pytest.mark.parametrize("phase", ["assigned", "verifying", "done", "gave_up", "crashed"])
def test_saying_it_cant_prove_outside_work_is_refused_by_phase(phase: Phase) -> None:
    agent_task = in_phase(phase)
    assert agent_task.refuse_unproven() == REFUSALS[phase]
    assert agent_task.end_unproven("Noted.") == CallRefused(REFUSALS[phase])
    assert agent_task.phase == phase


def test_crashing_while_working_ends_the_task_without_verifying_it() -> None:
    agent_task = working()
    assert agent_task.exited("crashed") == "crashed"
    assert agent_task.phase == "crashed"
    assert not agent_task.alive


def test_being_killed_while_working_still_counts_as_claiming_done() -> None:
    agent_task = working()
    assert agent_task.exited("killed") == "verify"
    assert agent_task.phase == "verifying"


def test_crashing_after_verification_passed_leaves_the_task_done() -> None:
    agent_task = verifying()
    agent_task.passed()
    assert agent_task.exited("crashed") == "settled"
    assert agent_task.phase == "done"


def test_crashing_before_getting_the_task_leaves_it_assigned() -> None:
    agent_task = AgentTask(TaskSpec(prompt="x"), Limits())
    assert agent_task.exited("crashed") == "unfetched"
    assert agent_task.phase == "assigned"


def test_a_crashed_task_refuses_further_calls() -> None:
    agent_task = working()
    agent_task.exited("crashed")
    assert agent_task.request_check() == "This task is finished. End your turn now."


def test_exiting_before_getting_the_task_needs_no_verification() -> None:
    agent_task = AgentTask(TaskSpec(prompt="x"), Limits())
    assert agent_task.exited("finished") == "unfetched"
    assert agent_task.phase == "assigned"


@pytest.mark.parametrize("finish", ["passed", "verifying"])
def test_exiting_while_verifying_or_after_needs_no_new_verification(finish: str) -> None:
    agent_task = verifying()
    if finish == "passed":
        agent_task.passed()
    assert agent_task.exited("finished") == "settled"


PHASE_STEPS: dict[Phase, Callable[[AgentTask], object]] = {
    "assigned": ignore_change,
    "working": lambda agent_task: agent_task.get_task(),
    "verifying": lambda agent_task: (agent_task.get_task(), agent_task.claim_done("added it")),
    "done": lambda agent_task: (
        agent_task.get_task(),
        agent_task.claim_done("added it"),
        agent_task.passed(),
    ),
    "fallback": lambda agent_task: (
        agent_task.get_task(),
        agent_task.claim_done("added it"),
        agent_task.fail_killed(STEP),
    ),
    "gave_up": lambda agent_task: (agent_task.get_task(), agent_task.give_up("can't")),
    "crashed": lambda agent_task: (agent_task.get_task(), agent_task.exited("crashed")),
    "proposed": lambda agent_task: (agent_task.get_task(), agent_task.propose()),
}


def in_phase(phase: Phase) -> AgentTask:
    agent_task = AgentTask(TaskSpec(prompt="Add a flag."), Limits())
    PHASE_STEPS[phase](agent_task)
    assert agent_task.phase == phase
    return agent_task


@pytest.mark.parametrize(
    ("phase", "reason", "outcome"),
    [
        ("assigned", "finished", "unfetched"),
        ("assigned", "killed", "unfetched"),
        ("assigned", "crashed", "unfetched"),
        ("working", "finished", "verify"),
        ("working", "killed", "verify"),
        ("working", "crashed", "crashed"),
        ("verifying", "finished", "settled"),
        ("verifying", "killed", "settled"),
        ("verifying", "crashed", "settled"),
        ("done", "finished", "settled"),
        ("done", "killed", "settled"),
        ("done", "crashed", "settled"),
        ("fallback", "finished", "settled"),
        ("fallback", "killed", "settled"),
        ("fallback", "crashed", "settled"),
        ("gave_up", "finished", "settled"),
        ("gave_up", "killed", "settled"),
        ("gave_up", "crashed", "settled"),
        ("crashed", "finished", "settled"),
        ("crashed", "killed", "settled"),
        ("crashed", "crashed", "settled"),
    ],
)
def test_exiting_names_what_becomes_of_the_work_in_each_phase(
    phase: Phase, reason: AgentExitReason, outcome: ExitOutcome
) -> None:
    agent_task = in_phase(phase)
    assert agent_task.exited(reason) == outcome
    assert not agent_task.alive


def test_a_failure_after_the_agent_exited_falls_back_even_with_attempts_left() -> None:
    agent_task = verifying(Limits(max_attempts=5))
    agent_task.exited("finished")
    agent_task.failed(STEP, "1 failed")
    assert agent_task.phase == "fallback"
    assert agent_task.attempt == 0


def test_a_pass_after_the_agent_exited_still_finishes() -> None:
    agent_task = verifying()
    agent_task.exited("finished")
    agent_task.passed()
    assert agent_task.phase == "done"


def test_giving_up_while_working_is_accepted_and_ends_the_task() -> None:
    agent_task = working()
    answer = agent_task.give_up("the spec contradicts itself")
    assert answer == CallAccepted("Understood; the task is marked as given up. " + STOP)
    assert agent_task.phase == "gave_up"


REFUSED_PHASES: list[Phase] = [
    "assigned",
    "verifying",
    "done",
    "fallback",
    "gave_up",
    "crashed",
    "proposed",
]


@pytest.mark.parametrize("phase", REFUSED_PHASES)
def test_giving_up_outside_work_is_refused_by_phase(phase: Phase) -> None:
    agent_task = in_phase(phase)
    assert agent_task.give_up("no") == CallRefused(REFUSALS[phase])
    assert agent_task.phase == phase


def test_checks_are_allowed_while_working_up_to_the_limit() -> None:
    agent_task = working(Limits(max_checks=2))
    assert agent_task.request_check() is None
    assert agent_task.request_check() is None
    refusal = agent_task.request_check()
    assert refusal is not None and "2" in refusal


def test_checks_are_refused_unless_working() -> None:
    assigned = AgentTask(TaskSpec(prompt="x"), Limits())
    refusal = assigned.request_check()
    assert refusal is not None and "get_task" in refusal
    busy = verifying().request_check()
    assert busy is not None and "already" in busy


def test_limits_default_to_five_attempts_and_twenty_checks() -> None:
    assert Limits() == Limits(max_attempts=5, max_checks=20)


def test_limits_must_be_positive() -> None:
    with pytest.raises(ValueError):
        Limits(max_attempts=0)
    with pytest.raises(ValueError):
        Limits(max_checks=0)
    with pytest.raises(ValueError):
        Limits(max_proposals=0)


def test_checking_once_finished_is_refused_by_phase() -> None:
    finished = verifying()
    finished.passed()
    assert "finished" in (finished.request_check() or "")
    assert finished.phase == "done"


def test_a_proposal_while_working_is_taken_on_and_ends_the_turn() -> None:
    agent_task = working()
    answer = agent_task.propose()
    assert answer == CallAccepted("Orbit takes on your proposal from here. " + STOP)
    assert (agent_task.phase, agent_task.proposals) == ("proposed", 1)


def test_a_dropped_proposal_goes_back_to_work_as_if_never_made() -> None:
    agent_task = working()
    agent_task.propose()
    agent_task.drop_proposal()
    assert (agent_task.phase, agent_task.proposals) == ("working", 0)


@pytest.mark.parametrize(
    ("phase", "reply"),
    [
        ("assigned", "Call get_task first."),
        ("verifying", "Orbit is already verifying your work; wait for that reply."),
        ("done", "This task is finished. " + STOP),
        ("fallback", "This task is finished. " + STOP),
        ("gave_up", "This task is finished. " + STOP),
        ("crashed", "This task is finished. " + STOP),
        ("proposed", "This task is finished. " + STOP),
    ],
)
def test_a_proposal_outside_work_is_refused_by_phase(phase: Phase, reply: str) -> None:
    agent_task = in_phase(phase)
    proposals = agent_task.proposals
    assert agent_task.propose() == CallRefused(reply)
    assert (agent_task.phase, agent_task.proposals) == (phase, proposals)


def proposing(max_proposals: int, retries: int) -> AgentTask:
    agent_task = working(Limits(max_proposals=max_proposals))
    for _ in range(retries):
        agent_task.propose()
        agent_task.retry_proposal("The build failed.")
    agent_task.propose()
    return agent_task


@pytest.mark.parametrize(
    ("max_proposals", "retries", "last"),
    [(1, 0, True), (2, 0, False), (2, 1, True), (3, 1, False), (3, 2, True)],
)
def test_the_last_proposal_is_the_one_reaching_max_proposals(
    max_proposals: int, retries: int, last: bool
) -> None:
    assert proposing(max_proposals, retries).last_proposal is last


@pytest.mark.parametrize(
    ("max_proposals", "retries", "attempt"),
    [(2, 0, "(Attempt 2 of 2.)"), (3, 0, "(Attempt 2 of 3.)"), (3, 1, "(Attempt 3 of 3.)")],
)
def test_a_failed_proposal_goes_back_to_work_naming_the_next_attempt(
    max_proposals: int, retries: int, attempt: str
) -> None:
    agent_task = proposing(max_proposals, retries)
    reply = agent_task.retry_proposal("The build failed.")
    assert reply == f"The build failed.\n\nFix it, then call propose_habitat again. {attempt}"
    assert agent_task.phase == "working"


@pytest.mark.parametrize(("max_proposals", "retries"), [(1, 0), (2, 1)])
def test_a_failed_last_proposal_breaks_the_habitat_and_gives_the_task_up(
    max_proposals: int, retries: int
) -> None:
    agent_task = proposing(max_proposals, retries)
    reply = agent_task.break_proposal("The build failed.")
    assert reply == (
        "The build failed.\n\nThat was the last attempt; the habitat is broken. " + STOP
    )
    assert agent_task.phase == "gave_up"


@pytest.mark.parametrize(
    ("max_proposals", "retries", "landed", "reply"),
    [
        (1, 0, ProposalLanded("abc"), "Orbit proved your habitat and landed it. " + STOP),
        (2, 0, ProposalLanded("abc"), "Orbit proved your habitat and landed it. " + STOP),
        (
            2,
            1,
            ProposalLandedUnsaved("abc", "The record couldn't be saved."),
            "Orbit proved your habitat and landed it. The record couldn't be saved. " + STOP,
        ),
    ],
)
def test_a_landed_proposal_finishes_the_task(
    max_proposals: int,
    retries: int,
    landed: ProposalLanded | ProposalLandedUnsaved,
    reply: str,
) -> None:
    agent_task = proposing(max_proposals, retries)
    assert agent_task.land_proposal(landed) == reply
    assert agent_task.phase == "done"


def test_a_claim_taken_back_leaves_the_task_working_without_its_summary() -> None:
    agent_task = verifying()
    agent_task.failed(STEP, "1 failed")
    agent_task.claim_done("fixed the test")

    reply = agent_task.drop_claim()

    assert reply == CLAIM_RESTARTED and "complete_task" in reply
    assert agent_task.phase == "working"
    assert agent_task.summaries == ["added it"]
    assert agent_task.claim_done("fixed it again").verify


def test_every_accepted_claim_keeps_its_summary() -> None:
    agent_task = verifying()
    agent_task.failed(STEP, "1 failed")
    agent_task.claim_done("fixed the test")
    assert agent_task.summaries == ["added it", "fixed the test"]


def test_the_refusals_for_what_orbit_isnt_offering() -> None:
    assert NO_STEPS == "No verification steps are configured."
    assert NO_SUGGESTIONS == "Orbit isn't taking suggestions."


def test_an_unknown_step_is_refused_with_the_steps_there_are() -> None:
    assert word_unknown_step(("Ruff lint", "Unit tests")) == (
        "No step by that name; the steps are: `Ruff lint`, `Unit tests`."
    )


@pytest.mark.parametrize("fetched", [False, True])
def test_orbit_ends_assigned_or_working_work_given_up(fetched: bool) -> None:
    agent_task = AgentTask(TaskSpec(prompt="x"), Limits())
    if fetched:
        agent_task.get_task()

    assert agent_task.end_given_up()
    assert agent_task.phase == "gave_up"


def test_orbit_leaves_work_it_verifies_as_it_is() -> None:
    agent_task = AgentTask(TaskSpec(prompt="x"), Limits())
    agent_task.get_task()
    agent_task.claim_done("done")

    assert not agent_task.end_given_up()
    assert agent_task.phase == "verifying"


def test_contract_revisions_must_be_at_least_one() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        Limits(contract_revisions=0)


CARRIED = Proof(
    session_id="s1",
    batch="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={"spec/bug-regression/test_parse.py": "def test_parse(): ...\n"},
    command=("pytest", "spec/bug-regression/test_parse.py"),
    place=None,
    note="secret note",
    output="secret output",
    at=datetime(2026, 3, 14, tzinfo=UTC),
)


def test_a_task_carrying_proofs_lists_them_after_its_prompt_without_note_or_output() -> None:
    brief = AgentTask(TaskSpec(prompt="Add a flag."), Limits()).get_task(carried=(CARRIED,))

    assert brief.startswith(
        "Add a flag.\n\nThis task carries proofs that must pass before it lands; Orbit runs them"
        " and they're read-only:\n- F1 (test): spec/bug-regression/test_parse.py, run with pytest"
        " spec/bug-regression/test_parse.py\n\n"
    )
    assert "secret" not in brief


def test_a_task_carrying_no_proofs_gets_the_brief_of_its_prompt() -> None:
    task = TaskSpec(prompt="Add a flag.")

    assert AgentTask(task, Limits()).get_task(("Lint",), carried=()) == task_brief(task, ("Lint",))


LOGIN_SCENARIO = StoredScenario(
    1,
    Scenario(
        session_id="session-1",
        title="A late login is refused",
        sentence="Given an expired token, When a user logs in, Then the login is refused.",
        interface="POST /login",
        needs=("2", "3"),
        author=PLANNER_SCENARIO_AUTHOR,
        at=datetime(2026, 12, 28, tzinfo=UTC),
    ),
)


def test_hidden_scenarios_check_a_task_a_live_scenario_needs() -> None:
    assert find_scenario_check((LOGIN_SCENARIO,), "3") == "hidden"


def test_no_hidden_scenario_checks_a_task_no_scenario_needs() -> None:
    assert find_scenario_check((LOGIN_SCENARIO,), "4") == "none"
    assert find_scenario_check((), "3") == "none"


def test_a_retired_scenario_checks_no_task() -> None:
    assert find_scenario_check((retire_scenario(LOGIN_SCENARIO),), "3") == "none"


def test_a_brief_hidden_scenarios_check_ends_with_the_sentence_saying_so() -> None:
    agent_task = AgentTask(TaskSpec(prompt="Add a flag."), Limits())
    brief = agent_task.get_task(("Lint",), can_check=True, scenarios="hidden")

    assert brief.endswith(f"\n\n{HIDDEN_SCENARIOS_SENTENCE}")
    assert HIDDEN_SCENARIOS_SENTENCE == (
        "Hidden scenarios check this task's behaviour through the interface its plan declares:"
        " build to the scenario sentences in your Done part. If you change a declared interface,"
        ' add a line to your complete_task summary starting "Interface changed:" and saying what'
        " changed."
    )


def test_a_brief_no_hidden_scenario_checks_is_as_before() -> None:
    task = TaskSpec(prompt="Add a flag.")

    brief = AgentTask(task, Limits()).get_task(("Lint",), scenarios="none")

    assert brief == task_brief(task, ("Lint",))


def test_a_held_need_refuses_a_second_until_it_ends() -> None:
    agent_task = working()

    assert agent_task.start_need() is None
    assert agent_task.start_need() == NEED_PENDING
    agent_task.end_need()
    assert agent_task.start_need() is None
    assert agent_task.phase == "working"


def test_a_need_is_refused_once_the_task_isnt_working() -> None:
    agent_task = AgentTask(TaskSpec(prompt="Add a flag."), Limits())

    assert agent_task.start_need() == REFUSALS["assigned"]
