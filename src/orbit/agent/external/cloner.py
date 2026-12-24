import asyncio
import codecs
import os
import re
import shutil
from collections import deque
from collections.abc import Callable
from pathlib import Path

from orbit.agent.application.ports import CloneFailed
from orbit.agent.domain.clones import clone_failure, clone_names, clone_progress
from orbit.agent.domain.prerequisites import GIT_MISSING_HINT
from orbit.agent.external.git import GitUnavailable, git
from orbit.agent.external.processes import spawned, start_failure
from orbit.protocol import WorkspaceCloning, clone_failure_message, clone_name
from orbit.wording import word_os_error

_KEPT_FAILURE_LINES = 20
_CHUNK = 4096


class Cloner:
    def __init__(self, clone_dir: Path) -> None:
        self.clone_dir = clone_dir

    async def clone(self, url: str, progress: Callable[[WorkspaceCloning], None]) -> str:
        """The path of a new clone of the repository at ``url``. Raises :class:`CloneFailed` with
        git's message if it fails; failed or cancelled, git and what it started are stopped and the
        directory removed before it returns."""
        directory = await asyncio.to_thread(self._claimed, url)
        try:
            await _cloned(url, directory, progress)
        except BaseException:
            await asyncio.to_thread(shutil.rmtree, directory, ignore_errors=True)
            raise
        return str(directory)

    async def remove(self, path: str) -> None:
        await asyncio.to_thread(shutil.rmtree, path, ignore_errors=True)

    def _claimed(self, url: str) -> Path:
        try:
            self.clone_dir.mkdir(parents=True, exist_ok=True)
            names = clone_names(clone_name(url))
            while True:
                directory = self.clone_dir / next(names)
                try:
                    directory.mkdir()
                except FileExistsError:
                    continue
                return directory
        except OSError as exc:
            message = f"couldn't make a directory in {self.clone_dir}: {word_os_error(exc)}"
            raise CloneFailed(clone_failure_message(url, message)) from None


async def _cloned(url: str, directory: Path, progress: Callable[[WorkspaceCloning], None]) -> None:
    command = ("git", "clone", "--progress", "--", url, str(directory))
    try:
        env = {
            **os.environ,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_SSH_COMMAND": await ssh_command(directory),
        }
        async with spawned(
            command,
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        ) as process:
            assert process.stderr is not None
            said = await _GitOutput(url, progress).read(process.stderr)
            status = await process.wait()
    except OSError as error:
        failure = start_failure(command, None, error, missing_hint=GIT_MISSING_HINT)
        raise CloneFailed(clone_failure_message(url, failure)) from None
    except GitUnavailable as error:
        raise CloneFailed(clone_failure_message(url, str(error))) from None
    if status != 0:
        raise CloneFailed(clone_failure(url, said))


async def ssh_command(cwd: Path) -> str:
    configured = os.environ.get("GIT_SSH_COMMAND")
    if configured is None:
        found = await git(cwd, "config", "--get", "core.sshCommand", stderr=False)
        configured = found.text if found.ok else "ssh"
    return f"{configured} -o BatchMode=yes"


class _GitOutput:
    def __init__(self, url: str, progress: Callable[[WorkspaceCloning], None]) -> None:
        self._url = url
        self._progress = progress
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._partial = ""
        self._last: WorkspaceCloning | None = None
        self._said: deque[str] = deque(maxlen=_KEPT_FAILURE_LINES)

    async def read(self, stream: asyncio.StreamReader) -> list[str]:
        while chunk := await stream.read(_CHUNK):
            *lines, self._partial = re.split(r"[\r\n]", self._partial + self._decoder.decode(chunk))
            for line in lines:
                self._line(line)
        self._line(self._partial + self._decoder.decode(b"", final=True))
        return list(self._said)

    def _line(self, line: str) -> None:
        noted = clone_progress(self._url, line)
        if noted is None:
            if line.strip():
                self._said.append(line.strip())
        elif noted != self._last:
            self._last = noted
            self._progress(noted)
