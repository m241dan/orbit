from pathlib import Path

import pytest

from orbit.agent.application.landing import (
    HabitatGuard,
    Lander,
    LandingRead,
    LandingRefusals,
    Rechecks,
    Refusal,
    RefuseChanges,
)
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.merge_holds import HeldPiece
from orbit.agent.domain.proofs import SPEC_MARKER
from orbit.agent.domain.spec_folder import (
    SPEC_SETTING_REFUSAL,
    SpecChange,
    refuse_spec_change,
    word_spec_refusal,
)
from orbit.agent.external.checkout_tree import CheckoutCoderTree
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import SET_ASIDE_REFS, GitCoderTree
from orbit.execution import ignore_change
from tests.agent_fakes import RecheckBinds
from tests.git_repo import commit_file, git
from tests.keeper_fakes import Published

pytestmark = pytest.mark.usefixtures("git_identity")


async def refuse_spec_changes(change: LandingRead) -> str | None:
    return refuse_spec_change(change.spec, None, (), (), {})


async def prepare_spec_tree(repo: Path, state: Path) -> tuple[CheckoutCoderTree, Path]:
    (repo / "spec").mkdir()
    commit_file(repo, f"spec/{SPEC_MARKER}", "[lint]\n", "Add the spec folder")
    mirror = GitMirror(state, "ws1", str(repo))
    checkouts = GitCheckouts(state, lambda _: mirror)
    tree = CheckoutCoderTree(GitCoderTree(str(repo)), mirror, checkouts, "ws1")
    return tree, Path(await tree.prepare(keep=False))


def spec_lander(tree: CheckoutCoderTree) -> Lander:
    refusals = LandingRefusals(refuse_spec_changes, None, "unguarded")
    return Lander(tree, Rechecks(None, RecheckBinds(), ignore_change), Published(), refusals)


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

    landed = await spec_lander(tree).land_stacked(
        str(path), [("1", HeldPiece(1, ("Add a broken name",)))]
    )

    assert landed.failure == Refusal(word_spec_refusal("spec/a\nb"))
    assert await tree.head() == start
    assert git(repo, "rev-parse", "main") == start
    assert len(list_set_aside(repo)) == 1


SPEC_CONFIG = '[spec]\nfolder = "spec"\n'


async def prepare_config_tree(repo: Path, state: Path) -> tuple[CheckoutCoderTree, Path]:
    (repo / ".orbit").mkdir()
    commit_file(repo, CONFIG_PATH, SPEC_CONFIG, "Configure the spec folder")
    return await prepare_spec_tree(repo, state)


def config_lander(tree: CheckoutCoderTree, habitat: HabitatGuard, refuse: RefuseChanges) -> Lander:
    return Lander(
        tree,
        Rechecks(None, RecheckBinds(), ignore_change),
        Published(),
        LandingRefusals(refuse, None, habitat),
    )


@pytest.mark.parametrize("habitat", ["unguarded", "guarded"])
async def test_a_landing_replacing_the_config_with_a_submodule_is_refused_and_set_aside(
    repo: Path, state: Path, habitat: HabitatGuard
) -> None:
    tree, path = await prepare_config_tree(repo, state)
    start = await tree.head()
    (path / CONFIG_PATH).unlink()
    (path / CONFIG_PATH).mkdir()
    git(path, "update-index", "--add", "--cacheinfo", f"160000,{start},{CONFIG_PATH}")

    lander = config_lander(tree, habitat, refuse_spec_changes)
    landed = await lander.land("1", "Swap the config", str(path), start)

    assert landed.failure == Refusal(SPEC_SETTING_REFUSAL)
    assert await tree.head() == start
    assert git(repo, "rev-parse", "main") == start
    assert len(list_set_aside(repo)) == 1


@pytest.mark.parametrize("habitat", ["unguarded", "guarded"])
async def test_a_landing_changing_the_config_reaches_the_refusal_with_both_texts(
    repo: Path, state: Path, habitat: HabitatGuard
) -> None:
    tree, path = await prepare_config_tree(repo, state)
    start = await tree.head()
    (path / CONFIG_PATH).write_text('[spec]\nfolder = "mine"\n')
    seen: list[SpecChange] = []

    async def refuse_seen(change: LandingRead) -> str | None:
        seen.append(change.spec)
        return await refuse_spec_changes(change)

    landed = await config_lander(tree, habitat, refuse_seen).land(
        "1", "Move the spec folder", str(path), start
    )

    assert landed.failure == Refusal(SPEC_SETTING_REFUSAL)
    assert {(c.files.config_before, c.files.config_after) for c in seen} == {
        (SPEC_CONFIG.strip(), '[spec]\nfolder = "mine"')
    }
