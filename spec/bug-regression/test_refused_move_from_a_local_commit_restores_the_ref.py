import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.ports import TreeFailed
from orbit.agent.external.git_checkouts import CHECKOUT_REFS, GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from tests.git_repo import commit_file, git, git_identity, repo  # noqa: F401

pytestmark = pytest.mark.usefixtures("git_identity")


async def test_a_refused_move_of_a_checkout_at_a_local_commit_restores_the_ref_to_the_old_commit(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    state = tmp_path / "state"
    checkouts = GitCheckouts(state, lambda workspace_id: GitMirror(state, workspace_id, str(repo)))
    base = git(repo, "rev-parse", "HEAD")
    path = Path(await checkouts.make("ws1", base, "checkout-1"))
    commit_file(path, "local.txt", "the agent's own\n", "A commit only the checkout has.")
    local = git(path, "rev-parse", "HEAD")
    (path / "landed.txt").write_text("in the way\n")
    commit_file(repo, "landed.txt", "landed\n", "Land a task.")
    landed = git(repo, "rev-parse", "HEAD")

    with pytest.raises(TreeFailed, match="untracked working tree files would be overwritten"):
        await checkouts.move(str(path), landed)

    ref = git(state / "mirrors" / "ws1.git", "rev-parse", f"{CHECKOUT_REFS}checkout-1")
    assert git(path, "rev-parse", "HEAD") == local
    assert ref == base, f"the checkout never reached {landed}, yet its ref names {ref}"
