from pathlib import Path

import pytest

from orbit.agent.application.landing import Lander, LandingRefusals, Refusal
from orbit.agent.domain.habitats import LandingChange
from orbit.agent.domain.proofs import SPEC_MARKER
from orbit.agent.domain.spec_folder import refuse_spec_change, word_spec_refusal
from orbit.agent.external.checkout_tree import CheckoutCoderTree
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import SET_ASIDE_REFS, GitCoderTree
from tests.agent_fakes import RecheckBinds
from tests.git_repo import commit_file, git
from tests.keeper_fakes import Published

pytestmark = pytest.mark.usefixtures("git_identity")


async def refuse_spec_changes(change: LandingChange) -> str | None:
    return refuse_spec_change(change, None, ())


async def prepare_spec_tree(repo: Path, state: Path) -> tuple[CheckoutCoderTree, Path]:
    (repo / "spec").mkdir()
    commit_file(repo, f"spec/{SPEC_MARKER}", "[lint]\n", "Add the spec folder")
    mirror = GitMirror(state, "ws1", str(repo))
    checkouts = GitCheckouts(state, lambda _: mirror)
    tree = CheckoutCoderTree(GitCoderTree(str(repo)), mirror, checkouts, "ws1")
    return tree, Path(await tree.prepare(keep=False))


def spec_lander(tree: CheckoutCoderTree) -> Lander:
    refusals = LandingRefusals(refuse_spec_changes, None, "unguarded")
    return Lander(tree, None, Published(), refusals, RecheckBinds())


def list_set_aside(repo: Path) -> list[str]:
    return git(repo, "for-each-ref", "--format=%(refname)", SET_ASIDE_REFS).splitlines()


async def test_a_landing_adding_a_submodule_under_spec_is_refused_and_set_aside(
    repo: Path, state: Path
) -> None:
    tree, path = await prepare_spec_tree(repo, state)
    start = await tree.head()
    (path / "spec" / "sub").mkdir()
    git(path, "update-index", "--add", "--cacheinfo", f"160000,{start},spec/sub")

    landed = await spec_lander(tree).land("1", "Add a submodule", str(path), start)

    assert landed.failure == Refusal(word_spec_refusal("spec/sub"))
    assert await tree.head() == start
    assert git(repo, "rev-parse", "main") == start
    assert len(list_set_aside(repo)) == 1


async def test_stacked_work_adding_a_name_with_a_line_break_under_spec_is_refused(
    repo: Path, state: Path
) -> None:
    tree, path = await prepare_spec_tree(repo, state)
    start = await tree.head()
    (path / "spec" / "a\nb").write_text("broken\n")
    await tree.commit("Add a broken name")

    landed = await spec_lander(tree).land_stacked(str(path), [("1", ("Add a broken name",))])

    assert landed.failure == Refusal(word_spec_refusal("spec/a\nb"))
    assert await tree.head() == start
    assert git(repo, "rev-parse", "main") == start
    assert len(list_set_aside(repo)) == 1
