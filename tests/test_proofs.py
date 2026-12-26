from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.domain.proofs import (
    Proof,
    ProofKind,
    ProofRecordState,
    StoredProof,
    find_carrying_tasks,
    find_filed_proofs,
    find_kind_folder,
    find_spec_folder,
    word_carried_proofs,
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


def stored(proof_id: int, proof: Proof, state: ProofRecordState = "confirmed") -> StoredProof:
    return StoredProof(id=proof_id, proof=replace(proof, state=state))


def test_the_filed_proofs_are_the_confirmed_ones_of_the_review_and_findings_named() -> None:
    kept = [
        stored(1, TEST_PROOF),
        stored(2, RULE_PROOF),
        stored(3, replace(TEST_PROOF, review="batch-2")),
        stored(4, TEST_PROOF, "retired"),
        stored(5, replace(TEST_PROOF, finding="F3")),
    ]

    assert find_filed_proofs(kept, "batch-1", ("F1", "F3")) == (kept[0], kept[4])


def test_carried_proofs_are_worded_with_their_files_and_command_and_a_rules_place() -> None:
    assert word_carried_proofs((TEST_PROOF, RULE_PROOF)) == (
        "This task carries proofs that must pass before it lands; Orbit runs them and they're"
        " read-only:\n"
        "- F1 (test): spec/bug-regression/test_parse.py,"
        " run with uv run pytest spec/bug-regression/test_parse.py\n"
        "- F2 (rule): spec/lint/no_eval.yml, spec/lint/bad.py,"
        " run with semgrep --config spec/lint/no_eval.yml, flagging src/app.py"
    )
