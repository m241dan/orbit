import subprocess
from pathlib import Path

from orbit.agent.domain.weakened_tests import find_weakened_tests
from orbit.agent.external.git_tree import GitCoderTree

TEST_PATH = "tests/test_café.py"


def run_git(root: Path, *args: str) -> str:
    identity = ("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false")
    done = subprocess.run(
        ["git", *identity, *args], cwd=root, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def commit_tests(root: Path, body: str, message: str) -> str:
    (root / TEST_PATH).write_text(body)
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "-m", message)
    return run_git(root, "rev-parse", "HEAD")


async def test_a_deleted_test_in_a_file_git_quotes_is_found_weakened(tmp_path: Path) -> None:
    run_git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "tests").mkdir()
    commit_tests(tmp_path, "def test_one():\n    assert 1\n\ndef test_two():\n    assert 2\n", "a")
    weakening = commit_tests(tmp_path, "def test_one():\n    assert 1\n", "b")

    patches = await GitCoderTree(str(tmp_path)).read_patches([weakening])
    weakened = find_weakened_tests(patches, ["tests/**"], None)

    assert weakened.deleted == (TEST_PATH,)
