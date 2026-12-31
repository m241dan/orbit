import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.role_workspace import RunTask, place_for
from orbit.agent.domain.mounts import SpecMount
from orbit.agent.domain.spec_folder import TrackedFile
from orbit.execution import ignore_awaited
from orbit.protocol import CODER
from tests.agent_fakes import FakeTree, desk_for
from tests.habitat_fakes import FakeSpecCopies

MARKER = "spec/orbit.toml"
MARKER_TEXT = "[bug-regression]\n"
TEST = "spec/bug-regression/test_parse.py"
BASE_TEXT = "def test_parse():\n    assert parse() == 3\n"
WEAKENED_TEXT = "def test_parse():\n    assert True\n"


class AgentCommittedTree(FakeTree):
    """A coder tree whose base tracks the marker and :data:`TEST`, carrying one commit the agent
    made itself, not Orbit, that weakens the test."""

    def __init__(self) -> None:
        super().__init__()
        self._hold(self.base, BASE_TEXT)
        self.agent_commits = 1
        self._hold("c1", WEAKENED_TEXT)

    def _hold(self, commit: str, test_text: str) -> None:
        self.tracked[commit] = [MARKER, TEST]
        self.files |= {(commit, MARKER): MARKER_TEXT, (commit, TEST): test_text}


async def mount_coders_copy(desk: AgentDesk) -> SpecMount:
    async with place_for("worktree", desk, task=RunTask(CODER)):
        pass
    mounts = desk.agents.mounts
    assert mounts is not None
    copies = mounts._spec_copies
    assert isinstance(copies, FakeSpecCopies)
    _, mount = copies.written[-1]
    return mount


def find_test_text(mount: SpecMount) -> str:
    [held] = [tracked for tracked in mount.base if tracked.path == TEST]
    return held.data.decode()


async def test_a_commit_the_agent_made_itself_stays_out_of_orbits_spec_copy() -> None:
    tree = AgentCommittedTree()
    desk = desk_for(ignore_awaited, tree=tree)

    mount = await mount_coders_copy(desk)

    assert tree.commits == []
    assert find_test_text(mount) == BASE_TEXT
    assert mount.base == (
        TrackedFile(MARKER, "file", MARKER_TEXT.encode()),
        TrackedFile(TEST, "file", BASE_TEXT.encode()),
    )
