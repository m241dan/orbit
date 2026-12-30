from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.domain.proofs import (
    MAX_LANDED_SUBJECTS,
    CoderFirst,
    HiddenVariant,
    Proof,
    ProofFailed,
    ProofFiling,
    ProofKind,
    ProofPrerun,
    ProofsFirst,
    ProofsPassed,
    ProofStepFailed,
    ProofStepKilled,
    ProofStepPassed,
    ProofStepResult,
    ProofStepUnstarted,
    ProofUnstarted,
    RoleVerification,
    RunKind,
    RunStart,
    StoredProof,
    build_kind_folder,
    build_proof_steps,
    choose_run_start,
    classify_prerun,
    classify_proof_step,
    classify_step,
    find_carrying_tasks,
    find_earliest_commit,
    find_hidden_variant,
    find_spec_folder,
    hide_variant_outcome,
    is_filed_proof,
    judge_steps,
    list_hidden_variants,
    list_spec_candidates,
    name_hidden_step,
    name_proof_step,
    word_carried_proofs,
    word_hidden_unprepared,
    word_landed_since,
    word_landed_unlisted,
    word_prover_proofs_unread,
)
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    StepVerdict,
    Verdicts,
    VerificationStep,
)
from orbit.protocol import TaskSpec, TaskState

TEST_PROOF = Proof(
    session_id="s1",
    batch="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={"spec/bug-regression/test_parse.py": "def test_parse(): ...\n"},
    command=("uv", "run", "pytest", "spec/bug-regression/test_parse.py"),
    place=None,
    note="parse drops the last line",
    output="E   assert 2 == 3",
    at=datetime(2026, 3, 14, tzinfo=UTC),
)
RULE_PROOF = replace(
    TEST_PROOF,
    finding="F2",
    kind="rule",
    files={"spec/lint/no_eval.yml": "rule\n", "spec/lint/bad.py": "eval(x)\n"},
    command=("semgrep", "--config", "spec/lint/no_eval.yml"),
    place="src/app.py",
)


@pytest.mark.parametrize(
    ("batch", "filed"), [("batch-1", True), ("batch-2", False)], ids=["same", "other"]
)
def test_a_proof_is_filed_only_by_a_filing_of_its_own_batch(batch: str, filed: bool) -> None:
    filing = ProofFiling(session_id="s1", batch=batch, findings=("F1",), task="5")

    assert is_filed_proof(TEST_PROOF, filing) is filed


@pytest.mark.parametrize(
    ("tracked", "configured", "folder"),
    [
        ((), None, "spec"),
        (("src/app.py", "specs/a.rb", "tests/spec/b.py"), None, "spec"),
        (("src/app.py", "spec/foo_spec.rb"), None, "orbit-spec"),
        (("spec/orbit.toml", "spec/lint/no_eval.yml"), None, "spec"),
        (("spec/foo_spec.rb",), "checks", "checks"),
        ((), "checks", "checks"),
    ],
)
def test_the_spec_folder_is_spec_unless_another_tool_owns_it_or_one_is_configured(
    tracked: tuple[str, ...], configured: str | None, folder: str
) -> None:
    assert find_spec_folder(frozenset(tracked), configured) == folder


@pytest.mark.parametrize(
    ("configured", "candidates"), [(None, ("spec", "orbit-spec")), ("checks", ("checks",))]
)
def test_the_spec_folder_is_chosen_among_the_candidates(
    configured: str | None, candidates: tuple[str, ...]
) -> None:
    assert list_spec_candidates(configured) == candidates


@pytest.mark.parametrize(
    "tracked",
    [
        ("src/app.py", "spec/foo_spec.rb"),
        ("spec/orbit.toml", "orbit-spec/a.py", "src/app.py"),
        ("specs/a.rb", "tests/spec/b.py"),
    ],
)
@pytest.mark.parametrize("configured", [None, "checks"])
def test_the_candidates_files_alone_choose_the_folder_the_whole_tree_does(
    tracked: tuple[str, ...], configured: str | None
) -> None:
    candidates = list_spec_candidates(configured)
    listed = frozenset(path for path in tracked if path.split("/")[0] in candidates)

    assert find_spec_folder(listed, configured) == find_spec_folder(frozenset(tracked), configured)


@pytest.mark.parametrize(
    ("kind", "folder"), [("test", "orbit-spec/bug-regression"), ("rule", "orbit-spec/lint")]
)
def test_each_kind_of_proof_has_its_own_folder_in_the_spec_folder(
    kind: ProofKind, folder: str
) -> None:
    assert build_kind_folder("orbit-spec", kind) == folder


def chain(*links: tuple[str, str | None]) -> dict[str, TaskState]:
    return {
        task_id: TaskState(id=task_id, task=TaskSpec(prompt="Fix it."), fixes=fixes)
        for task_id, fixes in links
    }


@pytest.mark.parametrize(
    ("tasks", "carrying"),
    [
        (chain(("7", None)), ("7",)),
        (chain(("7", "6"), ("6", "5"), ("5", None)), ("7", "6", "5")),
        (chain(("7", "6"), ("6", "7")), ("7", "6")),
        (chain(("7", "7")), ("7",)),
        (chain(("7", "6"), ("6", "5")), ("7", "6")),
        (chain(), ()),
    ],
    ids=["no fixes", "a chain", "a cycle", "fixing itself", "a missing task", "missing itself"],
)
def test_a_task_carries_the_proofs_of_every_task_up_its_fixes_chain(
    tasks: dict[str, TaskState], carrying: tuple[str, ...]
) -> None:
    assert find_carrying_tasks("7", tasks.get) == carrying


def test_carried_proofs_are_worded_with_their_files_and_command_and_a_rules_place() -> None:
    assert word_carried_proofs((TEST_PROOF, RULE_PROOF)) == (
        "This task carries proofs that must pass before it lands; Orbit runs them and they're"
        " read-only:\n"
        "- F1 (test): spec/bug-regression/test_parse.py,"
        " run with uv run pytest spec/bug-regression/test_parse.py\n"
        "- F2 (rule): spec/lint/no_eval.yml, spec/lint/bad.py,"
        " run with semgrep --config spec/lint/no_eval.yml, flagging src/app.py"
    )


def test_each_proof_becomes_a_step_named_for_its_finding_and_review_running_its_command() -> None:
    steps = build_proof_steps((StoredProof(1, TEST_PROOF), StoredProof(2, RULE_PROOF)))

    assert steps == (
        VerificationStep("Proof F1 of batch-1", TEST_PROOF.command),
        VerificationStep("Proof F2 of batch-1", RULE_PROOF.command),
    )


def test_a_rules_step_runs_its_command_over_the_whole_project() -> None:
    [step] = build_proof_steps((StoredProof(2, RULE_PROOF),))

    assert step.command == ("semgrep", "--config", "spec/lint/no_eval.yml")


def test_a_proof_carried_twice_runs_once() -> None:
    stored = StoredProof(1, TEST_PROOF)

    assert build_proof_steps((stored, stored)) == (
        VerificationStep(name_proof_step(TEST_PROOF), TEST_PROOF.command),
    )


FIRST = VerificationStep("Proof F1 of batch-1", TEST_PROOF.command)
SECOND = VerificationStep("Proof F2 of batch-1", RULE_PROOF.command)


@pytest.mark.parametrize(
    ("outcomes", "verdict"),
    [
        ((StepPassed("ok"), StepPassed("ok")), ProofsPassed()),
        ((StepPassed("ok"), StepFailed("1 failed", 1)), ProofFailed(SECOND.name)),
        ((StepKilled("killed"),), ProofFailed(FIRST.name)),
        ((StepFailed("habitat isn't ready"),), ProofUnstarted(FIRST.name, "habitat isn't ready")),
        ((StepKilled("killed"), StepFailed("no image")), ProofFailed(FIRST.name)),
    ],
    ids=["all pass", "one fails", "killed", "unstarted", "first unpassed decides"],
)
def test_proofs_run_before_a_fix_pass_only_when_every_one_passes(
    outcomes: tuple[StepOutcome, ...], verdict: ProofPrerun
) -> None:
    runs = tuple(zip((FIRST, SECOND), outcomes, strict=False))
    assert classify_prerun(runs) == verdict


@pytest.mark.parametrize(
    ("outcome", "result"),
    [
        (StepPassed("ok"), ProofStepPassed()),
        (StepFailed("1 failed", 1), ProofStepFailed(1)),
        (StepFailed("error", 2), ProofStepFailed(2)),
        (StepKilled("killed"), ProofStepKilled()),
        (StepFailed("habitat isn't ready"), ProofStepUnstarted()),
    ],
    ids=["passed", "failed with 1", "failed with 2", "killed", "failed with no exit status"],
)
def test_a_proof_step_is_classified_by_how_it_ended(
    outcome: StepOutcome, result: ProofStepResult
) -> None:
    assert classify_proof_step(outcome) == result


@pytest.mark.parametrize(
    ("outcome", "verdict"),
    [
        (StepPassed("ok"), "passed"),
        (StepFailed("1 failed", 1), "failed"),
        (StepKilled("killed"), "killed"),
        (StepFailed("habitat isn't ready"), "unstarted"),
    ],
    ids=["passed", "failed with 1", "killed", "failed with no exit status"],
)
def test_a_step_has_its_verdict_by_how_it_ended(outcome: StepOutcome, verdict: StepVerdict) -> None:
    assert classify_step(outcome) == verdict


def judged_steps(*names: str) -> tuple[VerificationStep, ...]:
    return tuple(VerificationStep(name, (name,)) for name in names)


@pytest.mark.parametrize(
    ("steps", "outcomes", "verdicts"),
    [
        (judged_steps(), (), ()),
        (judged_steps("a"), (StepPassed("ok"),), (("a", "passed"),)),
        (judged_steps("a"), (StepFailed("1 failed", 1),), (("a", "failed"),)),
        (judged_steps("a"), (StepKilled("killed"),), (("a", "killed"),)),
        (judged_steps("a"), (StepFailed("habitat isn't ready"),), (("a", "unstarted"),)),
        (
            judged_steps("a", "b", "c"),
            (StepPassed("ok"), StepFailed("1 failed", 1), StepKilled("killed")),
            (("a", "passed"), ("b", "failed"), ("c", "killed")),
        ),
        (judged_steps("a", "b"), (StepFailed("1 failed", 1),), (("a", "failed"),)),
    ],
    ids=["none", "passed", "failed", "killed", "unstarted", "in order", "steps past the outcomes"],
)
def test_each_step_is_judged_by_its_own_outcome_in_order(
    steps: tuple[VerificationStep, ...], outcomes: tuple[StepOutcome, ...], verdicts: Verdicts
) -> None:
    assert judge_steps(steps, outcomes) == verdicts


CARRIED = (StoredProof(1, TEST_PROOF),)


@pytest.mark.parametrize(
    ("kind", "verification", "proofs", "start"),
    [
        ("fresh", "verified", CARRIED, ProofsFirst(CARRIED)),
        ("fresh", "verified", (), CoderFirst()),
        ("fresh", "unverified", CARRIED, CoderFirst()),
        ("fresh", "unverified", (), CoderFirst()),
        ("keeping", "verified", CARRIED, CoderFirst()),
        ("keeping", "verified", (), CoderFirst()),
        ("keeping", "unverified", CARRIED, CoderFirst()),
        ("keeping", "unverified", (), CoderFirst()),
    ],
)
def test_only_a_fresh_run_of_a_verified_role_with_proofs_tries_them_before_its_coder(
    kind: RunKind,
    verification: RoleVerification,
    proofs: tuple[StoredProof, ...],
    start: RunStart,
) -> None:
    assert choose_run_start(kind, verification, proofs) == start


def test_the_earliest_proof_is_the_one_confirmed_first() -> None:
    later = replace(TEST_PROOF, commit="c2", at=datetime(2026, 3, 15, tzinfo=UTC))
    proofs = (StoredProof(1, later), StoredProof(2, TEST_PROOF))
    assert find_earliest_commit(proofs) == "c1"


def test_the_commits_landed_since_are_listed_up_to_the_limit_then_counted() -> None:
    subjects = [f"Add {number}" for number in range(MAX_LANDED_SUBJECTS + 1)]
    assert word_landed_since("1a2b3c4d5e", subjects[:2]) == (
        "Landed since 1a2b3c4, the commit its proofs were made at:\n- Add 0\n- Add 1"
    )
    assert word_landed_since("1a2b3c4d5e", subjects).splitlines()[-2:] == [
        f"- Add {MAX_LANDED_SUBJECTS - 1}",
        "- and 1 more",
    ]
    assert len(word_landed_since("c1", subjects[:-1]).splitlines()) == MAX_LANDED_SUBJECTS + 1


def test_nothing_landed_since_or_git_failing_to_list_it_is_said() -> None:
    assert word_landed_since("1a2b3c4d5e", ()) == (
        "Nothing landed since 1a2b3c4, the commit its proofs were made at."
    )
    assert word_landed_unlisted("1a2b3c4d5e", "bad object") == (
        "Orbit couldn't list the commits landed since 1a2b3c4, the commit its proofs were made"
        " at: bad object"
    )


def test_the_sessions_other_proofs_failing_to_read_are_said_with_the_error() -> None:
    assert word_prover_proofs_unread("disk gone") == (
        "Orbit couldn't read the session's other proofs: disk gone"
    )


VARIANT_PATH = "spec/bug-regression/test_parse_edge.py"
HIDDEN_PROOF = replace(TEST_PROOF, hidden={VARIANT_PATH: "def test_edge(): ...\n"})


def test_a_proof_with_a_hidden_variant_is_followed_by_its_variants_step() -> None:
    steps = build_proof_steps((StoredProof(1, HIDDEN_PROOF), StoredProof(2, RULE_PROOF)))

    assert steps == (
        VerificationStep("Proof F1 of batch-1", TEST_PROOF.command),
        VerificationStep("Hidden variant of F1", TEST_PROOF.command),
        VerificationStep("Proof F2 of batch-1", RULE_PROOF.command),
    )


def test_each_hidden_variant_is_found_by_its_steps_name() -> None:
    variants = list_hidden_variants((StoredProof(1, HIDDEN_PROOF), StoredProof(2, RULE_PROOF)))

    assert variants == {
        name_hidden_step("F1"): HiddenVariant(
            "F1", "spec", HIDDEN_PROOF.hidden, ("spec/bug-regression/test_parse.py",)
        )
    }


def test_a_variant_lies_in_the_spec_folder_its_files_are_in() -> None:
    proof = replace(HIDDEN_PROOF, hidden={"orbit-spec/bug-regression/test_edge.py": ""})

    assert find_hidden_variant(proof).folder == "orbit-spec"


FAILS = "A hidden variant of F1's proof fails: your fix may only handle the proof's own case."


@pytest.mark.parametrize(
    ("outcome", "hidden"),
    [
        (StepPassed(f"1 passed in {VARIANT_PATH}"), StepPassed("")),
        (StepFailed(f"FAILED {VARIANT_PATH}::test_edge", 1), StepFailed(FAILS, 1)),
        (StepFailed(f"ERROR {VARIANT_PATH}", 2), StepFailed(FAILS, 2)),
        (StepKilled(f"killed in {VARIANT_PATH}"), StepKilled("")),
        (
            StepFailed("pytest isn't installed", None, "pytest"),
            StepFailed("pytest isn't installed", None, "pytest"),
        ),
    ],
)
def test_a_variants_outcome_keeps_nothing_of_its_output(
    outcome: StepOutcome, hidden: StepOutcome
) -> None:
    assert hide_variant_outcome(outcome, "F1") == hidden


def test_an_unprepared_variant_is_worded_with_its_finding() -> None:
    assert word_hidden_unprepared("F1") == (
        "Orbit couldn't prepare the hidden variant of F1's proof to run."
    )


def test_carried_proofs_name_none_of_a_hidden_variants_files() -> None:
    words = word_carried_proofs([HIDDEN_PROOF])

    assert VARIANT_PATH not in words
    assert "test_parse_edge" not in words
