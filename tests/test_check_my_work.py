import asyncio
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.ports import ChangedPaths, ReadBundle, TreeFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.domain.agent_task import SELF_CHECK_SENTENCE
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.self_check import (
    CONCEPTS_HEADING,
    DIFF_FAILED,
    LESSONS_HEADING,
    NO_LISTING,
    NO_UNCHANGED_CONCEPTS,
    TREE_UNWRITTEN,
)
from orbit.agent.domain.skills import Skill, SkillLibrary
from orbit.agent.domain.trees import GitFailed, ListedPaths, Tree, WrittenTree
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.workspace import (
    list_changed_paths,
    read_tree_bundle,
    write_workspace_tree,
)
from orbit.execution import ignore_awaited
from orbit.protocol import Event, TaskSpec, TurnEndReason
from tests.agent_fakes import RUN_PLACE, Call, Script, Steps, build_desk, local_step_images
from tests.git_repo import git, repo

__all__ = ["repo"]

INDEX = "---\ntype: index\ntitle: Docs\n---\n"
PARSING = "---\ntype: concept\ntitle: Parsing\ncovers:\n  - src/a.py\n---\n\n# Parsing\n"
PARSING_LINE = "- docs/parsing.md (Parsing)"

LESSONS = "1. **weak_test**: would each test fail?\n"
LIBRARY = SkillLibrary(
    skills={"lessons": Skill(name="lessons", description="d", body=LESSONS, files={})}
)

LINT = VerificationStep("Lint", ("lint",))


@pytest.fixture
def documented(repo: Path) -> Path:
    (repo / "docs").mkdir()
    (repo / "src").mkdir()
    (repo / "docs" / "index.md").write_text(INDEX)
    (repo / "docs" / "parsing.md").write_text(PARSING)
    (repo / "src" / "a.py").write_text("one = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "docs")
    return repo


def checks_twice(root: Path, replies: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        (root / "src" / "a.py").write_text("one = 2\n")
        replies.append((await call("check_my_work")).text)
        (root / "docs" / "parsing.md").write_text(f"{PARSING}\nParsing reads one.\n")
        replies.append((await call("check_my_work")).text)
        return "completed"

    return script


async def run_task(
    root: Path,
    script: Script,
    verification: Verification | None,
    role: str = "coder",
    library: SkillLibrary = LIBRARY,
) -> list[Event]:
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    tasks = Tasks(TaskBoard(), publish)
    task_id = tasks.board.add(TaskSpec(prompt="Change parsing.", role=role))
    verifier = None
    if verification is not None:
        verifier = Verifier(verification, lambda: (LINT,), tasks, publish)
        verifier.images = local_step_images()
    desk, _ = build_desk(
        publish, script, reviewers=(script,), task_checks=(LINT,), skill_library=library
    )
    before: Tree = await write_workspace_tree(root)
    agent_run = AgentRun(task_id, tasks, verifier, desk)
    await asyncio.wait_for(agent_run.run(before, str(root), place=RUN_PLACE), 10)
    return published


def git_verification(
    changed_paths: ChangedPaths | None = list_changed_paths,
    read_bundle: ReadBundle | None = read_tree_bundle,
) -> Verification:
    return Verification(
        Steps(True),
        write_workspace_tree,
        changed_paths=changed_paths,
        read_bundle=read_bundle,
    )


async def test_check_my_work_names_a_concept_covering_a_changed_file_until_it_changes_too(
    documented: Path,
) -> None:
    replies: list[str] = []
    await run_task(documented, checks_twice(documented, replies), git_verification())

    first, second = replies
    assert first == (
        f"{LESSONS_HEADING}\n\n{LESSONS.strip()}\n\n{CONCEPTS_HEADING}\n{PARSING_LINE}"
    )
    assert second == f"{LESSONS_HEADING}\n\n{LESSONS.strip()}\n\n{NO_UNCHANGED_CONCEPTS}"


async def test_check_my_work_without_a_lessons_skill_gives_the_concepts_alone(
    documented: Path,
) -> None:
    replies: list[str] = []
    script = checks_twice(documented, replies)
    await run_task(documented, script, git_verification(), library=SkillLibrary())

    assert replies[0] == f"{CONCEPTS_HEADING}\n{PARSING_LINE}"


async def failing_paths(root: str, before: str, after: str) -> ListedPaths:
    return GitFailed()


async def test_check_my_work_says_it_couldnt_list_the_changes_and_still_gives_the_lessons(
    documented: Path,
) -> None:
    replies: list[str] = []
    verification = git_verification(changed_paths=failing_paths)
    await run_task(documented, checks_twice(documented, replies), verification)

    assert replies[0] == (
        f"{LESSONS_HEADING}\n\n{LESSONS.strip()}\n\nOrbit couldn't list your changes: {DIFF_FAILED}"
    )


async def unwritable_tree(root: str) -> WrittenTree:
    return GitFailed()


async def test_check_my_work_says_it_couldnt_list_the_changes_when_git_cant_write_the_tree(
    documented: Path,
) -> None:
    replies: list[str] = []
    verification = replace(git_verification(), write_tree=unwritable_tree)
    await run_task(documented, checks_twice(documented, replies), verification)

    assert replies[0].endswith(f"Orbit couldn't list your changes: {TREE_UNWRITTEN}")


async def unreadable_bundle(root: str, tree: str) -> Mapping[str, str]:
    raise TreeFailed("git ls-tree failed: bad tree")


async def test_check_my_work_says_why_it_couldnt_read_the_bundle(documented: Path) -> None:
    replies: list[str] = []
    verification = git_verification(read_bundle=unreadable_bundle)
    await run_task(documented, checks_twice(documented, replies), verification)

    assert replies[0].endswith("Orbit couldn't list your changes: git ls-tree failed: bad tree")


async def test_check_my_work_without_the_ports_to_list_changes_says_so(documented: Path) -> None:
    replies: list[str] = []
    verification = git_verification(read_bundle=None)
    await run_task(documented, checks_twice(documented, replies), verification)

    assert replies[0].endswith(f"Orbit couldn't list your changes: {NO_LISTING}")


async def test_check_my_work_in_a_tree_without_a_bundle_gives_the_lessons_alone(
    repo: Path,
) -> None:
    (repo / "src").mkdir()
    (repo / "docs").mkdir()
    (repo / "docs" / "parsing.md").write_text(PARSING)
    replies: list[str] = []
    await run_task(repo, checks_twice(repo, replies), git_verification())

    assert replies[0] == f"{LESSONS_HEADING}\n\n{LESSONS.strip()}"


def asks_task_and_checks(replies: list[str], *, is_error: list[bool]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        replies.append((await call("get_task")).text)
        reply = await call("check_my_work")
        replies.append(reply.text)
        is_error.append(reply.is_error)
        return "completed"

    return script


async def test_a_coders_brief_asks_it_to_check_its_work_before_the_last_run(
    documented: Path,
) -> None:
    replies: list[str] = []
    script = asks_task_and_checks(replies, is_error=[])
    await run_task(documented, script, git_verification())

    assert replies[0].endswith(
        " Before that last run_check, call check_my_work and go through what it returns."
    )


async def test_a_coders_replaced_prompt_still_asks_it_to_check_its_work(documented: Path) -> None:
    replies: list[str] = []
    script = asks_task_and_checks(replies, is_error=[])
    tasks = Tasks(TaskBoard(), ignore_awaited)
    task_id = tasks.board.add(TaskSpec(prompt="Change parsing.", role="coder"))
    verifier = Verifier(git_verification(), lambda: (LINT,), tasks, ignore_awaited)
    verifier.images = local_step_images()
    desk, _ = build_desk(
        ignore_awaited, script, reviewers=(script,), task_checks=(LINT,), skill_library=LIBRARY
    )
    before: Tree = await write_workspace_tree(documented)
    agent_run = AgentRun(task_id, tasks, verifier, desk)
    agent_run.replace_prompt("Rerun.")
    await asyncio.wait_for(agent_run.run(before, str(documented), place=RUN_PLACE), 10)

    assert replies[0].startswith("Rerun.")
    assert SELF_CHECK_SENTENCE in replies[0]


async def test_a_role_without_check_my_work_is_refused_it_and_told_nothing_of_it(
    documented: Path,
) -> None:
    replies: list[str] = []
    is_error: list[bool] = []
    script = asks_task_and_checks(replies, is_error=is_error)
    await run_task(documented, script, git_verification(), role="reviewer")

    brief, refusal = replies
    assert "check_my_work" not in brief
    assert refusal == "Your role (reviewer) can't use check_my_work."
    assert is_error == [True]


async def test_check_my_work_without_a_verifier_says_it_couldnt_list_the_changes(
    documented: Path,
) -> None:
    replies: list[str] = []
    await run_task(documented, checks_twice(documented, replies), None)

    assert replies[0].endswith(f"Orbit couldn't list your changes: {NO_LISTING}")
