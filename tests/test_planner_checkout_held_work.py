from collections.abc import Mapping
from pathlib import Path

import pytest

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.planner import PlannerChat
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.workspace_host import UNREGISTERED_WORKSPACE
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.merge_holds import HeldPiece, Hold
from orbit.agent.domain.roles import Role
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.execution import ignore_awaited
from orbit.protocol import EXPERIMENTER, PLANNER, SendMessage, Settings, TurnEndReason
from tests.agent_fakes import (
    LINT,
    ROLES,
    Call,
    FakeStore,
    FakeTree,
    Script,
    ScriptedLauncher,
    board_of,
    build_desk,
    chats,
    checking,
    claims_done,
    greeted,
    send,
    session_for,
    start,
)
from tests.git_repo import commit_file, git
from tests.merge_hold_helpers import NO_REVIEW, STRESS, SetSteps, parts_of
from tests.waiting import eventually

pytestmark = pytest.mark.usefixtures("git_identity")

SETTINGS = Settings()
HELD = "held.txt"
HELD_TEXT = "held\n"
HELD_SUBJECT = "Add the held file."
OWN = "own.txt"
LANDED = "landed.txt"


class HeldTree(FakeTree):
    """A coder tree over the git repository at ``repo``: its base is :attr:`base`, and its head
    :attr:`tip` once work is published, else the base."""

    def __init__(self, repo: Path) -> None:
        super().__init__()
        self.repo = repo
        self.base = git(repo, "rev-parse", "HEAD")
        self.tip: str | None = None

    async def head(self) -> str:
        return self.tip or self.base

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        listed = git(self.repo, "log", "--reverse", "--format=%H %s", f"{start}..{end}")
        return [Commit(*line.split(" ", 1)) for line in listed.splitlines()]


def publish_held(repo: Path, tree: HeldTree, desk: AgentDesk) -> None:
    """Commit the held file as Orbit's waiting work on ``refs/orbit/coder``, off the base."""
    commit_file(repo, HELD, HELD_TEXT, HELD_SUBJECT)
    tree.tip = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/orbit/coder", tree.tip)
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    desk.held_pieces = lambda: (HeldPiece(1, (HELD_SUBJECT,)),)


def land_held(repo: Path, tree: HeldTree, desk: AgentDesk) -> None:
    assert tree.tip is not None
    git(repo, "reset", "-q", "--hard", tree.tip)
    tree.base = tree.tip
    desk.held_pieces = lambda: ()


def build_chat(
    repo: Path, state: Path, role: str = PLANNER, roles: Mapping[str, Role] = ROLES
) -> tuple[PlannerChat, AgentDesk, ScriptedLauncher, HeldTree]:
    mirror = GitMirror(state, UNREGISTERED_WORKSPACE, str(repo))
    tree = HeldTree(repo)
    checkouts = HabitatCheckouts(GitCheckouts(state, lambda _: mirror), str(mirror.path))
    desk, launcher = build_desk(ignore_awaited, roles=roles, tree=tree, habitat_checkouts=checkouts)
    chat = PlannerChat(desk, Tasks(TaskBoard(), ignore_awaited), lambda: ("Ruff lint",), role)
    return chat, desk, launcher, tree


def list_planner_prompts(launcher: ScriptedLauncher) -> list[str]:
    return [launch.prompt for launch in launcher.launches if launch.agent.role == PLANNER]


def read_in(launcher: ScriptedLauncher, name: str) -> str | None:
    found = Path(launcher.launches[-1].cwd) / name
    return found.read_text() if found.exists() else None


def reads(launcher: ScriptedLauncher, name: str, seen: list[str | None]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        seen.append(read_in(launcher, name))
        return "completed"

    return script


async def test_the_planners_next_turn_reads_the_work_held_behind_a_merge_hold(
    repo: Path, state: Path
) -> None:
    chat, desk, launcher, tree = build_chat(repo, state)
    seen: list[str | None] = []
    launcher.planner_turns = [reads(launcher, HELD, seen)] * 2
    await chat.answer("Plan.", SETTINGS)
    publish_held(repo, tree, desk)

    await chat.answer("Review the phase.", SETTINGS)
    await chat.close()

    assert seen == [None, HELD_TEXT]


async def test_a_conversation_opened_during_a_hold_reads_the_held_work_on_its_first_turn(
    repo: Path, state: Path
) -> None:
    chat, desk, launcher, tree = build_chat(repo, state)
    seen: list[str | None] = []
    launcher.planner_turns = [reads(launcher, HELD, seen)]
    publish_held(repo, tree, desk)

    await chat.answer("Plan.", SETTINGS)
    await chat.close()

    assert seen == [HELD_TEXT]


async def test_the_held_file_is_still_there_once_the_hold_lifts_and_the_work_lands(
    repo: Path, state: Path
) -> None:
    chat, desk, launcher, tree = build_chat(repo, state)
    seen: list[str | None] = []
    launcher.planner_turns = [reads(launcher, HELD, seen)] * 2
    publish_held(repo, tree, desk)
    await chat.answer("Plan.", SETTINGS)
    land_held(repo, tree, desk)

    await chat.answer("Review the phase.", SETTINGS)
    await chat.close()

    assert seen == [HELD_TEXT, HELD_TEXT]


async def test_the_next_turn_reads_a_base_the_owner_moved_with_nothing_waiting(
    repo: Path, state: Path
) -> None:
    chat, _, launcher, tree = build_chat(repo, state)
    seen: list[str | None] = []
    launcher.planner_turns = [reads(launcher, LANDED, seen)] * 2
    await chat.answer("Plan.", SETTINGS)
    commit_file(repo, LANDED, "owner's\n", "The owner's own commit.")
    tree.base = git(repo, "rev-parse", "HEAD")

    await chat.answer("Review the phase.", SETTINGS)
    await chat.close()

    assert seen == [None, "owner's\n"]


async def test_work_waiting_behind_the_owners_commit_is_read_without_it(
    repo: Path, state: Path
) -> None:
    chat, desk, launcher, tree = build_chat(repo, state)
    seen: list[tuple[str | None, str | None]] = []

    async def script(call: Call) -> TurnEndReason:
        seen.append((read_in(launcher, HELD), read_in(launcher, LANDED)))
        return "completed"

    launcher.planner_turns = [script] * 2
    await chat.answer("Plan.", SETTINGS)
    publish_held(repo, tree, desk)
    commit_file(repo, LANDED, "owner's\n", "The owner's own commit.")
    tree.base = git(repo, "rev-parse", "HEAD")
    tree.tip = git(repo, "rev-parse", "refs/orbit/coder")

    await chat.answer("Review the phase.", SETTINGS)
    await chat.close()

    assert seen == [(None, None), (HELD_TEXT, None)]


COPY_ROLE = ROLES[PLANNER].model_copy(
    update={"consults": (), "instructions": "Try.", "workspace": "copy"}
)


async def test_the_experimenters_own_changes_in_its_copy_survive_its_next_turn(
    repo: Path, state: Path
) -> None:
    roles = {**ROLES, EXPERIMENTER: COPY_ROLE}
    chat, _, launcher, tree = build_chat(repo, state, EXPERIMENTER, roles)
    seen: list[tuple[str | None, str | None]] = []

    async def experiments(call: Call) -> TurnEndReason:
        (Path(launcher.launches[-1].cwd) / OWN).write_text("mine\n")
        return "completed"

    async def looks(call: Call) -> TurnEndReason:
        seen.append((read_in(launcher, OWN), read_in(launcher, LANDED)))
        return "completed"

    launcher.planner_turns = [experiments, looks]
    await chat.answer("Try it.", SETTINGS)
    commit_file(repo, LANDED, "landed\n", "Land a task.")
    tree.base = git(repo, "rev-parse", "HEAD")

    await chat.answer("Try more.", SETTINGS)
    await chat.close()

    assert seen == [("mine\n", None)]


async def test_a_planner_turn_during_a_merge_hold_names_the_task_waiting_to_merge() -> None:
    store = FakeStore()
    store.holds = (Hold("stress", "base", "Stress tests", "2 stress tests failed", 1),)
    session, _, launcher = session_for(
        claims_done,
        store=store,
        verification=checking((LINT,), SetSteps(stress=[True])),
        sets=(STRESS,),
        triggers=NO_REVIEW,
    )
    launcher.planner_turns = [chats]
    _, holds = parts_of(session)
    await greeted(session)
    await eventually(lambda: holds.held)
    await start(session, "Add the widget.")
    await eventually(lambda: board_of(session).get("1").status == "completed")

    await send(session, SendMessage(agent=PLANNER, text="How is it going?"))
    await eventually(lambda: bool(list_planner_prompts(launcher)))
    await session.close()

    [prompt] = list_planner_prompts(launcher)
    assert "not landed yet: task 1, Add the widget." in prompt
