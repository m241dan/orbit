from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.role_workspace import RunTask, place_for
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.merge_holds import HeldPiece
from orbit.agent.domain.mounts import SpecMount
from orbit.execution import ignore_awaited
from orbit.protocol import CODER
from tests.agent_fakes import FakeTree, desk_for
from tests.habitat_fakes import FakeSpecCopies

MARKER = "spec/orbit.toml"
TEST = "spec/bug-regression/test_parse.py"
BASE_TEXT = "def test_parse():\n    assert parse() == 3\n"
HELD_TEXT = "def test_parse():\n    assert parse() == 4\n"
WEAKENED_TEXT = "def test_parse():\n    assert True\n"


class SpecTree(FakeTree):
    """A coder tree tracking the marker and :data:`TEST` at each commit ``texts`` names."""

    def __init__(self, texts: dict[str, str], agent_commits: int) -> None:
        super().__init__()
        self.agent_commits = agent_commits
        self.tracked = {commit: [MARKER, TEST] for commit in (self.base, *texts)}
        self.files = {(self.base, MARKER): "[bug-regression]\n", (self.base, TEST): BASE_TEXT}
        for commit, text in texts.items():
            self.files |= {(commit, MARKER): "[bug-regression]\n", (commit, TEST): text}


async def mount_copy(desk: AgentDesk) -> str:
    async with place_for("worktree", desk, task=RunTask(CODER)):
        pass
    mounts = desk.agents.mounts
    assert mounts is not None
    copies = mounts._spec_copies
    assert isinstance(copies, FakeSpecCopies)
    mount: SpecMount = copies.written[-1][1]
    [held] = [tracked for tracked in mount.base if tracked.path == TEST]
    return held.data.decode()


async def test_a_coders_copy_reads_the_base_under_a_commit_the_agent_made_itself() -> None:
    desk = desk_for(ignore_awaited, tree=SpecTree({"c1": WEAKENED_TEXT}, agent_commits=1))

    assert await mount_copy(desk) == BASE_TEXT


async def test_a_coders_copy_reads_orbits_waiting_work_under_an_agents_commit_above() -> None:
    tree = SpecTree({"c1": HELD_TEXT, "c2": WEAKENED_TEXT}, agent_commits=1)
    desk = desk_for(ignore_awaited, tree=tree)
    await tree.prepare(False)
    await tree.commit("Add A.")
    desk.held_pieces = lambda: (HeldPiece(1, ("Subject of c1",)),)

    assert await mount_copy(desk) == HELD_TEXT


class ForgingTree(SpecTree):
    """A :class:`SpecTree` whose agent's commit reuses the subject of Orbit's commit beneath."""

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        listed = await super().list_commits(start, end)
        return [Commit(each.id, "Subject of c1") for each in listed]


async def test_a_coders_copy_leaves_out_an_agents_commit_reusing_the_held_subject() -> None:
    tree = ForgingTree({"c1": HELD_TEXT, "c2": WEAKENED_TEXT}, agent_commits=1)
    desk = desk_for(ignore_awaited, tree=tree)
    await tree.prepare(False)
    await tree.commit("Add A.")
    desk.held_pieces = lambda: (HeldPiece(1, ("Subject of c1",)),)

    assert await mount_copy(desk) == HELD_TEXT
