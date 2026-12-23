import asyncio
import os
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from orbit.agent.application.ports import TreeFailed
from orbit.agent.domain.prerequisites import GIT_MISSING_HINT
from orbit.agent.external.processes import run_first_to_kill, spawned, start_failure


class GitUnavailable(TreeFailed):
    """Raised when git can't be started: it's missing, or the directory to run it in can't be
    entered."""


@dataclass(frozen=True)
class GitResult:
    status: int
    output: bytes
    errors: bytes = b""

    @property
    def ok(self) -> bool:
        return self.status == 0

    @property
    def text(self) -> str:
        return self.output.decode(errors="replace").strip()

    @property
    def message(self) -> str:
        errors = self.errors.decode(errors="replace").strip()
        return "\n".join(part for part in (errors, self.text) if part)


async def git(
    cwd: Path | str,
    *args: str,
    stderr: bool = True,
    feed: bytes | None = None,
    env: Mapping[str, str] | None = None,
) -> GitResult:
    """Run ``git args`` in ``cwd``, dropping its stderr when ``stderr`` is false; if cancelled,
    git is killed before this returns. Raises :class:`GitUnavailable` when git can't be started."""
    try:
        async with spawned(
            ("git", *args),
            cwd=cwd,
            stdin=asyncio.subprocess.DEVNULL if feed is None else asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE if stderr else asyncio.subprocess.DEVNULL,
            env=None if env is None else {**os.environ, **env},
        ) as process:
            output, errors = await process.communicate(feed)
    except OSError as error:
        raise _unavailable(cwd, args, error) from error
    assert process.returncode is not None
    return GitResult(process.returncode, output, errors or b"")


def git_sync(cwd: Path | str, *args: str, stderr: bool = True) -> GitResult:
    """:func:`git`, blocking. Raises :class:`GitUnavailable` when git can't be started."""
    try:
        result = run_first_to_kill(
            ("git", *args),
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if stderr else subprocess.DEVNULL,
        )
    except OSError as error:
        raise _unavailable(cwd, args, error) from error
    return GitResult(result.returncode, result.stdout, result.stderr or b"")


def _unavailable(cwd: Path | str, args: tuple[str, ...], error: OSError) -> GitUnavailable:
    return GitUnavailable(start_failure(("git", *args), cwd, error, missing_hint=GIT_MISSING_HINT))
