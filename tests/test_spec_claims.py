import asyncio
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.ports import ReadFailed, TreeFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Claim, Verification, Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.check_reuse import (
    EMPTY_WINDOW,
    PROOFS_FRESH,
    CheckEntry,
    CheckRun,
    CheckWindow,
    Reuse,
)
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.habitat_waits import MissingTool
from orbit.agent.domain.proofs import OfferedCommand, Proof, StoredProof, list_offered_commands
from orbit.agent.domain.spec_folder import (
    SPEC_FOLDER_STEP,
    SPEC_SETTING_REFUSAL,
    build_spec_copy,
    word_claim_proofs_unread,
    word_config_syntax_refusal,
    word_spec_refusal,
)
from orbit.agent.domain.trees import GitFailed, NotTaken, Tree
from orbit.agent.domain.verification import (
    FallbackFixes,
    FixTarget,
    Killed,
    StepFailed,
    StepFailure,
    VerificationStep,
)
from orbit.agent.external.workspace import (
    list_changed_paths,
    open_workspace_files,
    write_workspace_tree,
)
from orbit.protocol import Event, Notice, TaskSpec, TurnEndReason
from tests.agent_fakes import (
    RUN_PLACE,
    Call,
    FakeStore,
    FakeTree,
    Script,
    Steps,
    build_desk,
    desk_of,
    host_verifier_of,
    local_step_images,
    session_for,
)
from tests.git_repo import git, repo

__all__ = ["repo"]

LINT = VerificationStep("Lint", ("lint",))
SPEC_TEST = "spec/bug-regression/test_x.py"
SPEC_TEXT = "def test_x():\n    assert x() == 1\n"
PROOF_TEST = "spec/bug-regression/test_parse.py"
PROOF = Proof(
    session_id="s1",
    batch="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={PROOF_TEST: "def test_parse():\n    assert parse('') == 3\n"},
    command=("uv", "run", "pytest", PROOF_TEST),
    place=None,
    note="",
    output="1 failed",
    at=datetime(2026, 3, 14, tzinfo=UTC),
)
PROOF_STEP = "Proof F1 of batch-1"
LOCAL_ENVIRONMENT = "digest:local"
CONFIG = "[verification]\nsteps = []\n"


def commit_all(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


@pytest.fixture
def specced(repo: Path) -> Path:
    (repo / "spec" / "bug-regression").mkdir(parents=True)
    (repo / SPEC_TEST).write_text(SPEC_TEXT)
    (repo / "spec" / "orbit.toml").write_text("[bug-regression]\n")
    (repo / ".orbit").mkdir()
    (repo / CONFIG_PATH).write_text(CONFIG)
    (repo / "src.py").write_text("x = 1\n")
    commit_all(repo, "spec")
    return repo


class Run:
    def __init__(self, root: Path, steps: Steps, tree: FakeTree | None = None) -> None:
        self.root = root
        self.steps = steps
        self.published: list[Event] = []
        self.tasks = Tasks(TaskBoard(), self.publish)
        self.task_id = self.tasks.board.add(TaskSpec(prompt="Fix parsing.", role="coder"))
        verification = Verification(
            steps,
            write_workspace_tree,
            changed_paths=list_changed_paths,
            open_tree_files=open_workspace_files,
        )
        self.verifier = Verifier(verification, lambda: (LINT,), self.tasks, self.publish, tree)
        self.verifier.images = local_step_images()

    async def publish(self, event: Event) -> None:
        self.published.append(event)

    @property
    def notices(self) -> list[str]:
        return [event.message for event in self.published if isinstance(event, Notice)]

    async def check(self, before: Tree, claim: Claim) -> StepFailure | Killed | MissingTool | None:
        return await self.verifier.check(self.task_id, before, str(self.root), claim)


async def carry(proofs: tuple[StoredProof, ...], task_id: str) -> tuple[StoredProof, ...]:
    return proofs


async def run_coder(
    run: Run, script: Script, proofs: tuple[StoredProof, ...] = (), spec_folder: str | None = None
) -> None:
    desk, _ = build_desk(run.publish, script, task_checks=(LINT,), spec_folder=spec_folder)
    desk.carried_proofs = lambda task_id: carry(proofs, task_id)
    before = await write_workspace_tree(run.root)
    agent_run = AgentRun(run.task_id, run.tasks, run.verifier, desk)
    await asyncio.wait_for(agent_run.run(before, str(run.root), place=RUN_PLACE), 10)


def claims_twice(
    root: Path, change: Callable[[], None], undo: Callable[[], None], replies: list[str]
) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        (root / "src.py").write_text("x = 2\n")
        change()
        replies.append((await call("complete_task", summary="Fixed")).text)
        undo()
        replies.append((await call("complete_task", summary="Fixed")).text)
        return "completed"

    return script


async def test_a_spec_file_changed_and_committed_through_git_is_refused_until_undone(
    specced: Path,
) -> None:
    run = Run(specced, Steps(True))

    def change() -> None:
        (specced / SPEC_TEST).write_text("def test_x():\n    pass\n")
        git(specced, "commit", "-q", "-m", "Loosen the spec", "--", SPEC_TEST)

    def undo() -> None:
        git(specced, "revert", "--no-edit", "HEAD")

    replies: list[str] = []
    await run_coder(run, claims_twice(specced, change, undo, replies))

    refused, passed = replies
    assert word_spec_refusal(SPEC_TEST) in refused
    assert "Fix the failed verification step: Spec folder" in refused
    assert "(Fix 1 of " in refused
    assert "run_check" not in refused
    assert passed.startswith("All verification steps passed.")
    assert run.steps.runs == [LINT.name]


async def test_a_change_to_the_spec_setting_is_refused(specced: Path) -> None:
    run = Run(specced, Steps(True))

    def change() -> None:
        (specced / CONFIG_PATH).write_text(f'{CONFIG}\n[spec]\nfolder = "checks"\n')

    def undo() -> None:
        (specced / CONFIG_PATH).write_text(CONFIG)

    replies: list[str] = []
    await run_coder(run, claims_twice(specced, change, undo, replies))

    refused, passed = replies
    assert SPEC_SETTING_REFUSAL in refused
    assert passed.startswith("All verification steps passed.")


async def test_a_coders_claim_guards_the_configured_spec_folder(specced: Path) -> None:
    run = Run(specced, Steps(True))
    (specced / "checks").mkdir()
    (specced / "checks" / "test_y.py").write_text("y = 1\n")
    commit_all(specced, "checks")

    def change() -> None:
        (specced / "checks" / "test_y.py").write_text("y = 2\n")

    def undo() -> None:
        (specced / "checks" / "test_y.py").write_text("y = 1\n")

    replies: list[str] = []
    await run_coder(run, claims_twice(specced, change, undo, replies), spec_folder="checks")

    refused, passed = replies
    assert word_spec_refusal("checks/test_y.py") in refused
    assert passed.startswith("All verification steps passed.")


async def test_another_change_to_the_config_goes_on(specced: Path) -> None:
    run = Run(specced, Steps(True))
    before = await write_workspace_tree(specced)
    (specced / CONFIG_PATH).write_text(f"fix_attempts = 2\n{CONFIG}")

    assert await run.check(before, Claim()) is None
    assert run.steps.runs == [LINT.name]


async def test_a_spec_file_deleted_from_the_work_is_refused(specced: Path) -> None:
    run = Run(specced, Steps(True))
    before = await write_workspace_tree(specced)
    (specced / SPEC_TEST).unlink()

    assert await run.check(before, Claim()) == StepFailure(
        SPEC_FOLDER_STEP, word_spec_refusal(SPEC_TEST)
    )
    assert run.steps.runs == []


async def test_a_spec_file_an_appeal_removed_deleted_from_the_work_goes_on(specced: Path) -> None:
    run = Run(specced, Steps(True))
    before = await write_workspace_tree(specced)
    (specced / SPEC_TEST).unlink()

    assert await run.check(before, Claim(agreed={SPEC_TEST: None})) is None
    assert run.steps.runs == [LINT.name]


async def test_a_spec_file_an_appeal_removed_left_as_it_was_goes_on(specced: Path) -> None:
    run = Run(specced, Steps(True))
    before = await write_workspace_tree(specced)
    (specced / SPEC_TEST).write_text(SPEC_TEXT + "\n")

    assert await run.check(before, Claim(agreed={SPEC_TEST: None})) is None


async def test_a_spec_file_an_appeal_removed_changed_in_the_work_is_refused(specced: Path) -> None:
    run = Run(specced, Steps(True))
    before = await write_workspace_tree(specced)
    (specced / SPEC_TEST).write_text("def test_x():\n    pass\n")

    found = await run.check(before, Claim(agreed={SPEC_TEST: None}))

    assert found == StepFailure(SPEC_FOLDER_STEP, word_spec_refusal(SPEC_TEST))


async def test_a_spec_file_an_appeal_changed_holding_its_agreed_text_goes_on(
    specced: Path,
) -> None:
    run = Run(specced, Steps(True))
    before = await write_workspace_tree(specced)
    changed = "def test_x():\n    assert parse('') == 3\n"
    (specced / SPEC_TEST).write_text(changed)

    assert await run.check(before, Claim(agreed={SPEC_TEST: changed})) is None
    assert await run.check(before, Claim(agreed={SPEC_TEST: "other"})) == StepFailure(
        SPEC_FOLDER_STEP,
        word_spec_refusal(SPEC_TEST),
    )


async def test_a_coders_claim_carries_the_changes_its_tasks_appeals_agreed(specced: Path) -> None:
    run = Run(specced, Steps(True))
    replies: list[str] = []

    async def deletes(call: Call) -> TurnEndReason:
        await call("get_task")
        (specced / SPEC_TEST).unlink()
        replies.append((await call("complete_task", summary="Fixed")).text)
        return "completed"

    desk, _ = build_desk(run.publish, deletes, task_checks=(LINT,))
    desk.agreed_changes = lambda task_id: {SPEC_TEST: None} if task_id == run.task_id else {}
    before = await write_workspace_tree(specced)
    agent_run = AgentRun(run.task_id, run.tasks, run.verifier, desk)
    await asyncio.wait_for(agent_run.run(before, str(specced), place=RUN_PLACE), 10)

    assert "passed" in replies[0]


async def test_a_spec_file_whose_name_isnt_utf8_is_refused(specced: Path) -> None:
    run = Run(specced, Steps(True))
    before = await write_workspace_tree(specced)
    (specced / "spec" / "bug-regression" / os.fsdecode(b"test_\xff.py")).write_text("x = 1\n")

    found = await run.check(before, Claim())

    assert found == StepFailure(
        SPEC_FOLDER_STEP, word_spec_refusal("spec/bug-regression/test_\ufffd.py")
    )
    assert run.steps.runs == []


async def test_a_carried_proofs_own_text_in_the_work_goes_on(repo: Path) -> None:
    run = Run(repo, Steps(True, True))
    before = await write_workspace_tree(repo)
    (repo / "spec" / "bug-regression").mkdir(parents=True)
    (repo / PROOF_TEST).write_text(PROOF.files[PROOF_TEST])
    git(repo, "add", "-f", PROOF_TEST)

    assert await run.check(before, Claim(proofs=(StoredProof(1, PROOF),))) is None
    assert run.steps.runs == [PROOF_STEP, LINT.name]


async def test_orbits_marker_in_the_work_beside_its_proof_goes_on(repo: Path) -> None:
    run = Run(repo, Steps(True, True))
    proof = replace(PROOF, folder_command=("uv", "run", "pytest", "spec/bug-regression"))
    before = await write_workspace_tree(repo)
    (repo / "spec" / "bug-regression").mkdir(parents=True)
    for path, text in build_spec_copy("spec", None, (StoredProof(1, proof),), (), {}).items():
        (repo / path).write_text(text or "")
    git(repo, "add", "-f", "spec")

    assert await run.check(before, Claim(proofs=(StoredProof(1, proof),))) is None


FOLDER_COMMAND = ("uv", "run", "pytest", "spec/bug-regression")
COMMAND_GIVER = StoredProof(1, replace(PROOF, finding="F0", folder_command=FOLDER_COMMAND))
COMMANDLESS = StoredProof(2, PROOF)


async def list_session() -> tuple[OfferedCommand, ...]:
    return list_offered_commands((COMMAND_GIVER, COMMANDLESS))


async def fail_session_read() -> tuple[OfferedCommand, ...]:
    raise ReadFailed("database is locked")


async def check_fix_carrying_commandless_proof(
    run: Run,
) -> StepFailure | Killed | MissingTool | None:
    start = await write_workspace_tree(run.root)
    (run.root / "spec" / "bug-regression").mkdir(parents=True)
    copy = build_spec_copy(
        "spec", None, (COMMANDLESS,), list_offered_commands((COMMAND_GIVER, COMMANDLESS)), {}
    )
    for path, text in copy.items():
        (run.root / path).write_text(text or "")
    git(run.root, "add", "-f", "spec")
    fix_id = run.tasks.board.add(TaskSpec(prompt="Fix the spec.", role="coder"), fixes=run.task_id)
    before = await write_workspace_tree(run.root)
    (run.root / "src.py").write_text("x = 3\n")
    claim = Claim(proofs=(COMMANDLESS,))
    fixing = FixTarget(SPEC_FOLDER_STEP.name, start)
    return await run.verifier.check(fix_id, before, str(run.root), claim, fixing)


async def test_a_fix_keeping_orbits_marker_from_a_session_proofs_command_goes_on(
    repo: Path,
) -> None:
    run = Run(repo, Steps(True, True))
    run.verifier.session_commands = list_session

    assert await check_fix_carrying_commandless_proof(run) is None


async def test_a_fix_whose_sessions_proofs_cant_be_read_is_refused_saying_so(repo: Path) -> None:
    run = Run(repo, Steps(True, True))
    run.verifier.session_commands = fail_session_read

    found = await check_fix_carrying_commandless_proof(run)

    assert found == StepFailure(SPEC_FOLDER_STEP, word_claim_proofs_unread("database is locked"))
    assert run.steps.runs == []


async def test_a_workspaces_claims_read_its_sessions_proofs() -> None:
    session, _, _ = session_for()
    desk = desk_of(session)
    assert desk is not None

    assert host_verifier_of(session).session_commands == desk.session_commands
    await session.close()


async def test_a_workspaces_desk_reads_its_sessions_offered_commands_and_newest_proofs() -> None:
    store = FakeStore()
    session_proof = replace(PROOF, session_id="session-1", folder_command=FOLDER_COMMAND)
    proof_id = await store.save_proof(session_proof)
    await store.save_proof(PROOF)
    session, _, _ = session_for(store=store)
    desk = desk_of(session)
    assert desk is not None

    offered = await desk.session_commands()
    newest = await desk.newest_proofs({("batch-1", "F1")})

    assert offered == [OfferedCommand(proof_id, "test", "confirmed", FOLDER_COMMAND)]
    assert newest == [StoredProof(proof_id, session_proof)]
    assert store.proof_reads == ["offered", "newest"]
    await session.close()


async def test_a_claim_leaving_the_spec_folder_alone_goes_on_without_session_proofs(
    repo: Path,
) -> None:
    run = Run(repo, Steps(True, True))
    run.verifier.session_commands = fail_session_read
    before = await write_workspace_tree(repo)
    (repo / "src.py").write_text("x = 2\n")

    assert await run.check(before, Claim(proofs=(COMMANDLESS,))) is None


async def test_a_claim_without_proofs_changing_a_spec_file_reads_no_session_proofs(
    specced: Path,
) -> None:
    run = Run(specced, Steps(True))
    run.verifier.session_commands = fail_session_read
    before = await write_workspace_tree(specced)
    (specced / SPEC_TEST).write_text("x = 2\n")

    assert await run.check(before, Claim()) == StepFailure(
        SPEC_FOLDER_STEP, word_spec_refusal(SPEC_TEST)
    )


async def test_a_new_spec_file_in_a_project_without_the_folder_is_refused_with_proofs(
    repo: Path,
) -> None:
    run = Run(repo, Steps(True))
    before = await write_workspace_tree(repo)
    (repo / "spec").mkdir()
    (repo / "spec" / "mine.py").write_text("x = 1\n")

    found = await run.check(before, Claim(proofs=(StoredProof(1, PROOF),)))

    assert found == StepFailure(SPEC_FOLDER_STEP, word_spec_refusal("spec/mine.py"))


async def test_a_spec_folder_is_left_alone_in_a_project_without_it_or_proofs(repo: Path) -> None:
    run = Run(repo, Steps(True))
    before = await write_workspace_tree(repo)
    (repo / "spec").mkdir()
    (repo / "spec" / "mine.py").write_text("x = 1\n")

    assert await run.check(before, Claim()) is None
    assert run.steps.runs == [LINT.name]


def configured(repo: Path) -> Path:
    (repo / ".orbit").mkdir()
    (repo / CONFIG_PATH).write_text(CONFIG)
    commit_all(repo, "Configure")
    return repo


async def test_a_spec_setting_change_is_refused_in_a_project_without_the_folder_or_proofs(
    repo: Path,
) -> None:
    run = Run(configured(repo), Steps(True))
    before = await write_workspace_tree(repo)
    (repo / CONFIG_PATH).write_text(f'{CONFIG}\n[spec]\nfolder = "checks"\n')

    assert await run.check(before, Claim()) == StepFailure(SPEC_FOLDER_STEP, SPEC_SETTING_REFUSAL)
    assert run.steps.runs == []


async def test_an_unparsable_config_is_refused_in_a_project_without_the_folder_or_proofs(
    repo: Path,
) -> None:
    run = Run(configured(repo), Steps(True))
    before = await write_workspace_tree(repo)
    (repo / CONFIG_PATH).write_text("not toml = = =\n")

    found = await run.check(before, Claim())

    error = "Expected '=' after a key in a key/value pair (at line 1, column 5)"
    assert found == StepFailure(SPEC_FOLDER_STEP, word_config_syntax_refusal(error))
    assert run.steps.runs == []


async def test_another_change_to_the_config_goes_on_in_a_project_without_the_folder(
    repo: Path,
) -> None:
    run = Run(configured(repo), Steps(True))
    before = await write_workspace_tree(repo)
    (repo / CONFIG_PATH).write_text(f"fix_attempts = 2\n{CONFIG}")

    assert await run.check(before, Claim()) is None
    assert run.steps.runs == [LINT.name]


async def test_the_configured_spec_folder_is_the_one_guarded(specced: Path) -> None:
    run = Run(specced, Steps(True))
    (specced / "checks").mkdir()
    (specced / "checks" / "test_y.py").write_text("y = 1\n")
    commit_all(specced, "checks")
    before = await write_workspace_tree(specced)
    (specced / "checks" / "test_y.py").write_text("y = 2\n")
    (specced / SPEC_TEST).write_text("changed\n")

    found = await run.check(before, Claim(spec_folder="checks"))

    assert found == StepFailure(SPEC_FOLDER_STEP, word_spec_refusal("checks/test_y.py"))


async def test_a_spec_folder_git_cant_diff_fails_the_check(specced: Path) -> None:
    async def list_nothing(root: str, before: str, after: str) -> GitFailed:
        return GitFailed()

    run = Run(specced, Steps(True))
    run.verifier.verification = replace(run.verifier.verification, changed_paths=list_nothing)
    before = await write_workspace_tree(specced)
    (specced / SPEC_TEST).write_text("changed\n")

    with pytest.raises(TreeFailed, match="couldn't list the paths the work changed"):
        await run.check(before, Claim())


async def test_work_replacing_the_config_with_a_submodule_is_refused(specced: Path) -> None:
    (specced / CONFIG_PATH).write_text(f'{CONFIG}\n[spec]\nfolder = "spec"\n')
    commit_all(specced, "Configure the spec folder")
    run = Run(specced, Steps(True))
    before = await write_workspace_tree(specced)
    start = git(specced, "rev-parse", "HEAD")
    (specced / CONFIG_PATH).unlink()
    (specced / CONFIG_PATH).mkdir()
    git(specced, "update-index", "--add", "--cacheinfo", f"160000,{start},{CONFIG_PATH}")

    assert await run.check(before, Claim()) == StepFailure(SPEC_FOLDER_STEP, SPEC_SETTING_REFUSAL)
    assert run.steps.runs == []


async def test_work_replacing_a_spec_file_with_a_submodule_is_refused(specced: Path) -> None:
    run = Run(specced, Steps(True))
    before = await write_workspace_tree(specced)
    start = git(specced, "rev-parse", "HEAD")
    (specced / SPEC_TEST).unlink()
    (specced / SPEC_TEST).mkdir()
    git(specced, "update-index", "--add", "--cacheinfo", f"160000,{start},{SPEC_TEST}")

    assert await run.check(before, Claim()) == StepFailure(
        SPEC_FOLDER_STEP, word_spec_refusal(SPEC_TEST)
    )
    assert run.steps.runs == []


async def check_fallback_fix(
    run: Run, fixing: FixTarget | None
) -> StepFailure | Killed | MissingTool | None:
    fix_id = run.tasks.board.add(TaskSpec(prompt="Fix the spec.", role="coder"), fixes=run.task_id)
    before = await write_workspace_tree(run.root)
    (run.root / "src.py").write_text("x = 3\n")
    return await run.verifier.check(fix_id, before, str(run.root), Claim(), fixing)


async def test_a_fallback_fix_keeping_its_fixed_tasks_spec_change_is_refused(
    specced: Path,
) -> None:
    run = Run(specced, Steps(True))
    start = await write_workspace_tree(specced)
    (specced / SPEC_TEST).write_text("def test_x():\n    pass\n")

    found = await check_fallback_fix(run, FixTarget(SPEC_FOLDER_STEP.name, start))

    assert found == StepFailure(SPEC_FOLDER_STEP, word_spec_refusal(SPEC_TEST))
    assert run.steps.runs == []


async def test_a_fallback_fix_keeping_its_fixed_tasks_spec_folder_deletion_is_refused(
    specced: Path,
) -> None:
    run = Run(specced, Steps(True))
    start = await write_workspace_tree(specced)
    shutil.rmtree(specced / "spec")

    found = await check_fallback_fix(run, FixTarget(SPEC_FOLDER_STEP.name, start))

    assert found == StepFailure(SPEC_FOLDER_STEP, word_spec_refusal(SPEC_TEST))
    assert run.steps.runs == []


async def test_a_fallback_fix_keeping_its_fixed_tasks_spec_setting_change_is_refused(
    specced: Path,
) -> None:
    run = Run(specced, Steps(True))
    start = await write_workspace_tree(specced)
    (specced / CONFIG_PATH).write_text(f'{CONFIG}\n[spec]\nfolder = "checks"\n')

    found = await check_fallback_fix(run, FixTarget(SPEC_FOLDER_STEP.name, start))

    assert found == StepFailure(SPEC_FOLDER_STEP, SPEC_SETTING_REFUSAL)


async def test_a_fallback_fix_undoing_its_fixed_tasks_spec_change_goes_on(specced: Path) -> None:
    run = Run(specced, Steps(True))
    start = await write_workspace_tree(specced)
    (specced / SPEC_TEST).write_text("def test_x():\n    pass\n")
    fix_id = run.tasks.board.add(TaskSpec(prompt="Fix the spec.", role="coder"), fixes=run.task_id)
    before = await write_workspace_tree(specced)
    (specced / SPEC_TEST).write_text(SPEC_TEXT)
    (specced / "src.py").write_text("x = 3\n")

    fixing = FixTarget(SPEC_FOLDER_STEP.name, start)
    assert await run.verifier.check(fix_id, before, str(specced), Claim(), fixing) is None
    assert run.steps.runs == [LINT.name]


@pytest.mark.parametrize("fixing", [None, FixTarget(SPEC_FOLDER_STEP.name, NotTaken())])
async def test_a_fix_whose_fixed_tasks_start_is_unknown_fails_the_check_in_a_specced_project(
    specced: Path, fixing: FixTarget | None
) -> None:
    run = Run(specced, Steps(True))

    with pytest.raises(TreeFailed, match="the task this fixes started from"):
        await check_fallback_fix(run, fixing)
    assert run.steps.runs == []


async def test_a_fix_whose_fixed_tasks_start_is_unknown_goes_on_without_a_spec_folder(
    repo: Path,
) -> None:
    run = Run(repo, Steps(True))
    (repo / "src.py").write_text("x = 1\n")
    commit_all(repo, "src")

    assert await check_fallback_fix(run, None) is None
    assert run.steps.runs == [LINT.name]


async def check_fix_changing(
    run: Run, fixing: FixTarget | None, change: Callable[[], object]
) -> StepFailure | Killed | MissingTool | None:
    fix_id = run.tasks.board.add(TaskSpec(prompt="Fix the pair.", role="coder"), fixes=run.task_id)
    before = await write_workspace_tree(run.root)
    change()
    return await run.verifier.check(fix_id, before, str(run.root), Claim(), fixing)


def park_work(root: Path) -> str:
    start = git(root, "rev-parse", "HEAD")
    (root / "src.py").write_text("x = 2\n")
    commit_all(root, "paired work")
    return start


def change_spec(root: Path) -> Callable[[], object]:
    return lambda: (root / SPEC_TEST).write_text("def test_x():\n    pass\n")


def change_src(root: Path) -> Callable[[], object]:
    return lambda: (root / "src.py").write_text("x = 3\n")


async def test_a_pair_fix_leaving_the_spec_folder_alone_goes_on_to_its_checks(
    specced: Path,
) -> None:
    run = Run(specced, Steps(True))
    fixing = FixTarget(None, park_work(specced))

    assert await check_fix_changing(run, fixing, change_src(specced)) is None
    assert run.steps.runs == [LINT.name]


async def test_a_pair_fix_changing_the_spec_folder_itself_is_refused(specced: Path) -> None:
    run = Run(specced, Steps(True))
    fixing = FixTarget(None, park_work(specced))

    found = await check_fix_changing(run, fixing, change_spec(specced))

    assert found == StepFailure(SPEC_FOLDER_STEP, word_spec_refusal(SPEC_TEST))
    assert run.steps.runs == []


def fix_pair_fix(start: str) -> FixTarget:
    fallbacks = FallbackFixes()
    fallbacks.record_pair_fix("2", start)
    fallbacks.record("3", "2", SPEC_FOLDER_STEP.name, "t2", "1")
    target = fallbacks.find_target("3")
    assert target is not None
    return target


async def test_a_fallback_fix_of_a_pair_fix_keeping_its_spec_change_is_refused(
    specced: Path,
) -> None:
    run = Run(specced, Steps(True))
    fixing = fix_pair_fix(park_work(specced))
    change_spec(specced)()

    found = await check_fix_changing(run, fixing, change_src(specced))

    assert found == StepFailure(SPEC_FOLDER_STEP, word_spec_refusal(SPEC_TEST))


async def test_a_fallback_fix_of_a_pair_fix_undoing_its_spec_change_goes_on(
    specced: Path,
) -> None:
    run = Run(specced, Steps(True))
    fixing = fix_pair_fix(park_work(specced))
    change_spec(specced)()

    def undo() -> None:
        (specced / SPEC_TEST).write_text(SPEC_TEXT)

    assert await check_fix_changing(run, fixing, undo) is None
    assert run.steps.runs == [LINT.name]


def lose_start(root: Path) -> Run:
    tree = FakeTree()
    tree.base = git(root, "rev-parse", "HEAD")
    return Run(root, Steps(True), tree)


LOST_STARTS = [None, FixTarget(SPEC_FOLDER_STEP.name, NotTaken())]


@pytest.mark.parametrize("fixing", LOST_STARTS)
async def test_a_fix_whose_start_was_lost_keeping_a_spec_change_is_refused_from_the_base(
    specced: Path, fixing: FixTarget | None
) -> None:
    run = lose_start(specced)
    change_spec(specced)()

    found = await check_fix_changing(run, fixing, change_src(specced))

    assert found == StepFailure(SPEC_FOLDER_STEP, word_spec_refusal(SPEC_TEST))
    assert run.steps.runs == []


@pytest.mark.parametrize("fixing", LOST_STARTS)
async def test_a_fix_whose_start_was_lost_leaving_the_spec_folder_alone_goes_on(
    specced: Path, fixing: FixTarget | None
) -> None:
    run = lose_start(specced)
    (specced / "src.py").write_text("x = 2\n")

    assert await check_fix_changing(run, fixing, change_src(specced)) is None
    assert run.steps.runs == [LINT.name]


MAIN_SPEC_TEST = "spec/bug-regression/test_main.py"
MAIN_SPEC_SETTING = f'{CONFIG}\n[spec]\nfolder = "spec"\n'


def add_main_spec_file(root: Path) -> None:
    (root / MAIN_SPEC_TEST).write_text("def test_main():\n    assert x() == 1\n")


def edit_main_spec_file(root: Path) -> None:
    (root / SPEC_TEST).write_text("def test_x():\n    assert x() == 2\n")


def set_main_spec_setting(root: Path) -> None:
    (root / CONFIG_PATH).write_text(MAIN_SPEC_SETTING)


def change_chain_spec(root: Path) -> None:
    change_spec(root)()


def leave_spec_alone(root: Path) -> None:
    (root / "src.py").write_text("x = 2\n")


@dataclass(frozen=True)
class Rebased:
    run: Run
    fixing: FixTarget
    tree: FakeTree


async def rebase_onto_main(
    root: Path, change_main: Callable[[Path], None], work: Callable[[Path], None]
) -> Rebased:
    start = await write_workspace_tree(root)
    change_main(root)
    commit_all(root, "main's change")
    tree = FakeTree()
    tree.base = git(root, "rev-parse", "HEAD")
    tree.caught_up = tree.base
    leave_spec_alone(root)
    work(root)
    commit_all(root, "the fixed task's work, rebased")
    return Rebased(Run(root, Steps(True), tree), FixTarget(LINT.name, start), tree)


MAIN_CHANGES = [add_main_spec_file, edit_main_spec_file, set_main_spec_setting]


@pytest.mark.parametrize("change_main", MAIN_CHANGES, ids=["added", "edited", "setting"])
async def test_a_fallback_fix_after_a_rebase_keeping_mains_spec_change_goes_on(
    specced: Path, change_main: Callable[[Path], None]
) -> None:
    rebased = await rebase_onto_main(specced, change_main, leave_spec_alone)

    assert await check_fix_changing(rebased.run, rebased.fixing, change_src(specced)) is None
    assert rebased.run.steps.runs == [LINT.name]


@pytest.mark.parametrize("change_main", MAIN_CHANGES, ids=["added", "edited", "setting"])
async def test_a_fallback_fix_after_a_rebase_keeping_its_chains_spec_change_is_refused(
    specced: Path, change_main: Callable[[Path], None]
) -> None:
    rebased = await rebase_onto_main(specced, change_main, change_chain_spec)

    found = await check_fix_changing(rebased.run, rebased.fixing, change_src(specced))

    assert found == StepFailure(SPEC_FOLDER_STEP, word_spec_refusal(SPEC_TEST))
    assert rebased.run.steps.runs == []


async def test_a_fallback_fix_after_a_rebase_keeping_its_chains_spec_setting_change_is_refused(
    specced: Path,
) -> None:
    def change_setting(root: Path) -> None:
        (root / CONFIG_PATH).write_text(f'{CONFIG}\n[spec]\nfolder = "checks"\n')

    rebased = await rebase_onto_main(specced, set_main_spec_setting, change_setting)

    found = await check_fix_changing(rebased.run, rebased.fixing, change_src(specced))

    assert found == StepFailure(SPEC_FOLDER_STEP, SPEC_SETTING_REFUSAL)


async def test_a_fallback_fix_after_a_rebase_undoing_its_chains_spec_change_goes_on(
    specced: Path,
) -> None:
    rebased = await rebase_onto_main(specced, add_main_spec_file, change_chain_spec)

    def undo() -> None:
        (specced / SPEC_TEST).write_text(SPEC_TEXT)

    assert await check_fix_changing(rebased.run, rebased.fixing, undo) is None
    assert rebased.run.steps.runs == [LINT.name]


def move_main(rebased: Rebased, change: Callable[[Path], None]) -> None:
    root = rebased.run.root
    git(root, "checkout", "-q", "-b", "main-moved")
    change(root)
    commit_all(root, "main moved on")
    rebased.tree.base = git(root, "rev-parse", "HEAD")
    git(root, "checkout", "-q", "-")


def add_later_spec_file(root: Path) -> None:
    (root / "spec" / "bug-regression" / "test_later.py").write_text("def test_later():\n")


def edit_main_spec_file_again(root: Path) -> None:
    (root / MAIN_SPEC_TEST).write_text("def test_main():\n    assert x() == 2\n")


def drop_main_spec_setting(root: Path) -> None:
    (root / CONFIG_PATH).write_text(CONFIG)


MAIN_MOVES = [
    (add_main_spec_file, add_later_spec_file),
    (add_main_spec_file, edit_main_spec_file_again),
    (set_main_spec_setting, drop_main_spec_setting),
]


@pytest.mark.parametrize(
    ("change_main", "move"), MAIN_MOVES, ids=["gained", "edited-again", "setting-again"]
)
async def test_a_fallback_fix_goes_on_when_main_changes_the_spec_folder_after_its_work_caught_up(
    specced: Path, change_main: Callable[[Path], None], move: Callable[[Path], None]
) -> None:
    rebased = await rebase_onto_main(specced, change_main, leave_spec_alone)
    move_main(rebased, move)

    assert await check_fix_changing(rebased.run, rebased.fixing, change_src(specced)) is None
    assert rebased.run.steps.runs == [LINT.name]


async def test_a_fallback_fix_editing_a_spec_file_main_changed_after_it_caught_up_is_refused(
    specced: Path,
) -> None:
    rebased = await rebase_onto_main(specced, add_main_spec_file, leave_spec_alone)
    move_main(rebased, edit_main_spec_file_again)

    def edit() -> None:
        (specced / MAIN_SPEC_TEST).write_text("def test_main():\n    pass\n")

    found = await check_fix_changing(rebased.run, rebased.fixing, edit)

    assert found == StepFailure(SPEC_FOLDER_STEP, word_spec_refusal(MAIN_SPEC_TEST))
    assert rebased.run.steps.runs == []


def fails_then_passes(root: Path, replies: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        (root / "src.py").write_text("x = 2\n")
        replies.append((await call("complete_task", summary="Fixed")).text)
        (root / "src.py").write_text("x = 3\n")
        replies.append((await call("complete_task", summary="Fixed")).text)
        return "completed"

    return script


async def test_a_failing_proof_goes_back_to_the_coder_and_then_the_checks_run_fresh(
    specced: Path,
) -> None:
    run = Run(specced, Steps(StepFailed("E   assert 2 == 3", 1), True, True))
    replies: list[str] = []

    await run_coder(run, fails_then_passes(specced, replies), (StoredProof(1, PROOF),))

    failed, passed = replies
    assert f"Fix the failed verification step: {PROOF_STEP}" in failed
    assert "uv run pytest spec/bug-regression/test_parse.py" in failed
    assert "E   assert 2 == 3" in failed
    assert "run_check" not in failed
    assert passed.startswith("All verification steps passed.")
    assert run.steps.runs == [PROOF_STEP, PROOF_STEP, LINT.name]
    assert run.notices == [PROOFS_FRESH, PROOFS_FRESH]


async def test_a_failing_task_check_offers_run_check_in_its_fix_in_a_specced_project(
    specced: Path,
) -> None:
    run = Run(specced, Steps(StepFailed("E501 line too long", 1), True))
    replies: list[str] = []

    await run_coder(run, fails_then_passes(specced, replies))

    failed, passed = replies
    assert f"Fix the failed verification step: {LINT.name}" in failed
    assert "run_check" in failed
    assert passed.startswith("All verification steps passed.")
    assert run.steps.runs == [LINT.name, LINT.name]


def passed_lint_at(tree: str) -> CheckWindow:
    run = CheckRun(LINT.name, LINT.command, "passed", tree, tree, LOCAL_ENVIRONMENT)
    entry = CheckEntry("call-1", LINT.name, 0, 0, "clear", run)
    return CheckWindow(position=1, in_flight=frozenset(), entries=(entry,))


async def test_a_task_without_proofs_keeps_reusing_its_checks_in_a_specced_project(
    specced: Path,
) -> None:
    run = Run(specced, Steps())
    before = await write_workspace_tree(specced)
    (specced / "src.py").write_text("x = 2\n")
    tree = await write_workspace_tree(specced)
    assert isinstance(tree, str)

    found = await run.check(before, Claim(reuse=Reuse(passed_lint_at(tree), LOCAL_ENVIRONMENT)))

    assert found is None
    assert run.steps.runs == []
    assert run.notices == ["Reused 1 of 1 check."]


async def test_a_task_carrying_proofs_reuses_none_of_its_passes(specced: Path) -> None:
    run = Run(specced, Steps(True, True))
    before = await write_workspace_tree(specced)
    (specced / "src.py").write_text("x = 2\n")
    tree = await write_workspace_tree(specced)
    assert isinstance(tree, str)
    reuse = Reuse(passed_lint_at(tree), LOCAL_ENVIRONMENT)

    found = await run.check(before, Claim(reuse=reuse, proofs=(StoredProof(1, PROOF),)))

    assert found is None
    assert run.steps.runs == [PROOF_STEP, LINT.name]
    assert run.notices == [PROOFS_FRESH]


async def test_a_task_carrying_proofs_is_verified_though_it_changed_nothing(
    specced: Path,
) -> None:
    run = Run(specced, Steps(True, True))
    before = await write_workspace_tree(specced)

    claim = Claim(reuse=Reuse(EMPTY_WINDOW, LOCAL_ENVIRONMENT), proofs=(StoredProof(1, PROOF),))

    assert await run.check(before, claim) is None
    assert run.steps.runs == [PROOF_STEP, LINT.name]


async def test_a_recheck_runs_the_proofs_without_reading_the_spec_folder(specced: Path) -> None:
    run = Run(specced, Steps(True, True))
    (specced / SPEC_TEST).write_text("changed\n")

    found = await run.check(NotTaken(), Claim(proofs=(StoredProof(1, PROOF),)))

    assert found is None
    assert run.steps.runs == [PROOF_STEP, LINT.name]
