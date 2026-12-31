import pytest

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import SetAside, TreeFailed
from orbit.agent.application.role_workspace import RunTask, enter_review_place, place_for
from orbit.agent.domain.merge_holds import HeldPiece
from orbit.agent.domain.mounts import SpecMount
from orbit.agent.domain.roles import Workspace
from orbit.agent.domain.spec_folder import TrackedFile
from orbit.execution import ignore_awaited
from orbit.protocol import CODER
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal
from tests.agent_fakes import NO_TREE, FakeTree, desk_for
from tests.habitat_fakes import FakeSpecCopies

REFUSAL = f"^{word_work_refusal(NOT_A_REPOSITORY)}$".replace(".", r"\.")


def desk_in_directory() -> AgentDesk:
    desk = desk_for(ignore_awaited, tree=NO_TREE)
    assert (desk.agents.tree, desk.agents.mounts) == (None, None)
    return desk


@pytest.mark.parametrize("where", ["worktree", "snapshot", "checkout", "none", "copy"])
async def test_in_a_plain_directory_no_place_is_made_for_a_run_whatever_its_workspace(
    where: Workspace,
) -> None:
    with pytest.raises(TreeFailed, match=REFUSAL):
        async with place_for(where, desk_in_directory()):
            pytest.fail("A place was made.")


@pytest.mark.parametrize("where", ["snapshot", "copy"])
async def test_in_a_plain_directory_no_place_is_made_for_a_review_of_a_commit(
    where: Workspace,
) -> None:
    with pytest.raises(TreeFailed, match=REFUSAL):
        async with enter_review_place(desk_in_directory(), where, "c1"):
            pytest.fail("A place was made.")


MARKER = "spec/orbit.toml"
MARKER_TEXT = "[bug-regression]\n"
TEST = "spec/bug-regression/test_parse.py"
BASE_TEXT = "def test_parse():\n    assert parse_with(OldGate()) == 3\n"
HELD_TEXT = "def test_parse():\n    assert parse_with(MemoryGate()) == 3\n"


class SettingAsideTree(FakeTree):
    """A coder tree whose base tracks the spec marker and :data:`TEST`, and each commit of which
    holds the test as :data:`HELD_TEXT`; setting commits aside takes them off its ``HEAD``, as git
    does."""

    def __init__(self) -> None:
        super().__init__()
        self._hold(self.base, BASE_TEXT)

    async def commit(self, message: str) -> bool:
        committed = await super().commit(message)
        self._hold(await self.head(), HELD_TEXT)
        return committed

    def _hold(self, commit: str, test_text: str) -> None:
        self.tracked[commit] = [MARKER, TEST]
        self.files |= {(commit, MARKER): MARKER_TEXT, (commit, TEST): test_text}

    async def set_aside(self, start: str, end: str) -> SetAside:
        aside = await super().set_aside(start, end)
        self.commits.clear()
        return aside


def list_spec_files(test_text: str) -> tuple[TrackedFile, ...]:
    return (
        TrackedFile(MARKER, "file", MARKER_TEXT.encode()),
        TrackedFile(TEST, "file", test_text.encode()),
    )


async def mount_coders_copy(desk: AgentDesk, where: Workspace = "worktree") -> SpecMount:
    async with place_for(where, desk, task=RunTask(CODER)):
        pass
    mounts = desk.agents.mounts
    assert mounts is not None
    copies = mounts._spec_copies
    assert isinstance(copies, FakeSpecCopies)
    _, mount = copies.written[-1]
    return mount


async def hold_work(tree: SettingAsideTree) -> AgentDesk:
    desk = desk_for(ignore_awaited, tree=tree)
    await tree.prepare(False)
    await tree.commit("Add A.")
    desk.held_pieces = lambda: (HeldPiece(1, ("Subject of c1",)),)
    return desk


async def test_a_coder_on_held_work_mounts_the_spec_folder_that_work_holds() -> None:
    desk = await hold_work(SettingAsideTree())

    mount = await mount_coders_copy(desk)

    assert mount.base == list_spec_files(HELD_TEXT)


async def test_a_coder_after_held_work_is_set_aside_mounts_the_bases_spec_folder() -> None:
    tree = SettingAsideTree()
    desk = await hold_work(tree)
    await tree.set_aside(tree.base, await tree.head())

    mount = await mount_coders_copy(desk)

    assert mount.base == list_spec_files(BASE_TEXT)


@pytest.mark.parametrize("where", ["worktree", "copy"])
async def test_a_coder_on_an_unheld_base_mounts_the_copy_of_the_base(where: Workspace) -> None:
    tree = SettingAsideTree()
    desk = desk_for(ignore_awaited, tree=tree)

    mount = await mount_coders_copy(desk, where)

    assert mount == SpecMount("spec", {}, "tracked", list_spec_files(BASE_TEXT))
