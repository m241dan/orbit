from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.domain.proofs import (
    MAX_LANDED_SUBJECTS,
    CoderFirst,
    Proof,
    ProofFailed,
    ProofKind,
    ProofPrerun,
    ProofsFirst,
    ProofsPassed,
    ProofUnrun,
    RoleVerification,
    RunKind,
    RunStart,
    StoredProof,
    build_proof_steps,
    choose_run_start,
    classify_prerun,
    find_carrying_tasks,
    find_earliest_commit,
    find_kind_folder,
    find_spec_candidates,
    find_spec_folder,
    name_proof_step,
    word_carried_proofs,
    word_landed_since,
    word_landed_unlisted,
    word_proofs_unread,
)
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.protocol import TaskSpec, TaskState

TEST_PROOF = Proof(
    session_id="s1",
    review="batch-1",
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
    assert find_spec_candidates(configured) == candidates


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
    candidates = find_spec_candidates(configured)
    listed = frozenset(path for path in tracked if path.split("/")[0] in candidates)

    assert find_spec_folder(listed, configured) == find_spec_folder(frozenset(tracked), configured)


@pytest.mark.parametrize(
    ("kind", "folder"), [("test", "orbit-spec/bug-regression"), ("rule", "orbit-spec/lint")]
)
def test_each_kind_of_proof_has_its_own_folder_in_the_spec_folder(
    kind: ProofKind, folder: str
) -> None:
    assert find_kind_folder("orbit-spec", kind) == folder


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
        ((StepFailed("habitat isn't ready"),), ProofUnrun(FIRST.name, "habitat isn't ready")),
    ],
    ids=["all pass", "one fails", "killed", "unstarted"],
)
def test_proofs_run_before_a_fix_pass_only_when_every_one_passes(
    outcomes: tuple[StepOutcome, ...], verdict: ProofPrerun
) -> None:
    runs = tuple(zip((FIRST, SECOND), outcomes, strict=False))
    assert classify_prerun(runs) == verdict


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
        "and 1 more",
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
    assert word_proofs_unread("disk gone") == (
        "Orbit couldn't read the session's other proofs: disk gone"
    )
