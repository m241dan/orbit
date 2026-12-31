from pathlib import Path

import pytest

from orbit.agent.application.work_checks import WorkCheckReader
from orbit.agent.domain.added_checks import AddedChecks
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from tests.added_check_rig import write_config
from tests.agent_fakes import load_project_checks
from tests.git_repo import git, git_identity, init_repo

pytestmark = pytest.mark.usefixtures(git_identity.__name__)

OLD = VerificationStep("Old", ("legacy-tool",))
TESTS = VerificationStep("Tests", ("pytest",))
TESTS_EDITED = VerificationStep("Tests", ("pytest", "-x"))
DOCS = VerificationStep("Docs", ("mkdocs", "build"))


class MovedBaseTree:
    """A coder tree whose base branch has moved on to ``base``."""

    setup = None
    branch = "orbit/task-1"

    def __init__(self, repo: Path) -> None:
        self.repo = repo

    async def base_commit(self) -> str:
        return git(self.repo, "rev-parse", "HEAD")

    async def find_work_base(self) -> str:
        return git(self.repo, "rev-parse", "HEAD")


def commit_config(repo: Path, text: str, message: str) -> None:
    (repo / CONFIG_PATH).parent.mkdir(parents=True, exist_ok=True)
    (repo / CONFIG_PATH).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


async def test_a_claim_after_the_base_changed_its_checks_adds_only_the_works_own_step(
    tmp_path: Path,
) -> None:
    repo, state = init_repo(tmp_path / "repo"), tmp_path / "state"
    commit_config(repo, write_config(OLD, TESTS), "base X")
    started = git(repo, "rev-parse", "HEAD")
    checkouts = GitCheckouts(state, lambda workspace_id: GitMirror(state, workspace_id, str(repo)))
    copy = Path(await checkouts.make("ws1", started, "copy-1"))

    commit_config(repo, write_config(TESTS_EDITED), "task B drops Old and edits Tests")
    base_now = load_project_checks(str(repo), write_config(TESTS_EDITED))
    (copy / CONFIG_PATH).write_text(write_config(OLD, TESTS, DOCS))

    reader = WorkCheckReader(
        MovedBaseTree(repo),  # type: ignore[arg-type]
        checkouts,
        load_project_checks,
        lambda: base_now,
    )
    work = await reader.read(str(copy))

    assert work == AddedChecks((DOCS,), ())
