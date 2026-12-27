import subprocess
from pathlib import Path

from orbit.agent.domain.weakened_tests import find_weakened_tests
from orbit.agent.external.git_tree import GitCoderTree

BEFORE = "def test_one():\n    assert 1\n\n\ndef test_two():\n    assert 2\n"

AFTER = "def test_one():\n    assert 1\n"


def run_git(cwd: Path, *args: str) -> str:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    done = subprocess.run(
        ["git", *identity, *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return done.stdout


def commit_tests(root: Path, text: str, message: str) -> str:
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests" / "test_a.py").write_text(text)
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "-m", message)
    return run_git(root, "rev-parse", "HEAD").strip()


async def test_a_batch_deleting_a_test_is_flagged_when_the_repo_sets_diff_noprefix(
    tmp_path: Path,
) -> None:
    run_git(tmp_path, "init", "-q", "-b", "main")
    run_git(tmp_path, "config", "diff.noprefix", "true")
    commit_tests(tmp_path, BEFORE, "Add tests")
    commit = commit_tests(tmp_path, AFTER, "Drop a test")
    patches = await GitCoderTree(str(tmp_path)).read_patches([commit])
    weakened = find_weakened_tests(patches, ["tests/**"], None)
    assert weakened.deleted == ("tests/test_a.py",)
