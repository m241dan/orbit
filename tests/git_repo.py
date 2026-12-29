import atexit
import functools
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from tests.waiting import eventually

_rmtree = shutil.rmtree


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def commit_file(cwd: Path, name: str, text: str, message: str) -> None:
    (cwd / name).write_text(text)
    git(cwd, "add", name)
    git(cwd, "commit", "-q", "-m", message)


@functools.cache
def _templates() -> Path:
    templates = Path(tempfile.mkdtemp(prefix="orbit-git-templates-"))
    atexit.register(_rmtree, templates, ignore_errors=True)
    root = templates / "work"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.com")
    for sample in (root / ".git" / "hooks").glob("*.sample"):
        sample.unlink()
    shutil.copytree(root / ".git", templates / "empty")
    commit_file(root, "a.txt", "one\n", "start")
    shutil.copytree(root / ".git", templates / "started")
    return templates


def init_repo(root: Path) -> Path:
    root.mkdir(exist_ok=True)
    shutil.copytree(_templates() / "empty", root / ".git")
    return root


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    shutil.copytree(_templates() / "started", root / ".git")
    (root / "a.txt").write_text("one\n")
    return root


def bare_repository(tmp_path: Path, name: str = "proj.git") -> Path:
    source = init_repo(tmp_path / "source")
    commit_file(source, "a.txt", "one\n", "start")
    bare = tmp_path / name
    git(tmp_path, "clone", "-q", "--bare", str(source), str(bare))
    return bare


def rmtree_stopping_partway(path: str | os.PathLike[str]) -> None:
    """``shutil.rmtree``, but for a repository: of that it deletes ``.git/HEAD`` and ``a.txt``,
    and then fails, as one a permission error stops partway would."""
    directory = Path(path)
    if not (directory / ".git").is_dir():
        _rmtree(directory)
        return
    (directory / ".git" / "HEAD").unlink()
    (directory / "a.txt").unlink()
    raise PermissionError("Permission denied")


async def started(pidfile: Path) -> int:
    await eventually(lambda: pidfile.exists() and pidfile.read_text().strip())
    return int(pidfile.read_text())


@pytest.fixture
def git_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{name}_NAME", "Orbit")
        monkeypatch.setenv(f"GIT_{name}_EMAIL", "orbit@example.com")


def clone_repository(tmp_path: Path) -> Path:
    clone = tmp_path / "clones" / "proj"
    git(tmp_path, "clone", "-q", str(bare_repository(tmp_path)), str(clone))
    git(clone, "config", "user.name", "Test")
    git(clone, "config", "user.email", "test@example.com")
    return clone
