import contextlib
from asyncio import StreamReader
from collections.abc import AsyncIterator, Mapping, Sequence

from orbit.agent.application.ports import (
    PLAIN_READING,
    ProcessInput,
    ProcessReading,
    RunningProcess,
    RuntimeFailed,
    SpawnOptions,
)
from orbit.agent.domain.cgroup_memory import ProcessEnding
from orbit.agent.domain.stray_processes import ProcessIdentity, ProcessScan, is_scanned
from tests.habitat_fakes import FakeBuildRuntime, Spawned
from tests.spawner_fakes import spawn_running_here


class FailingProcess:
    """A started ``process`` whose runtime refuses it once it's waited on: waiting on it or
    talking to it raises :class:`RuntimeFailed` with ``failure``, as a runner refusing an exec
    after accepting the request does."""

    def __init__(self, process: RunningProcess, failure: str) -> None:
        self.process = process
        self.failure = failure

    @property
    def stdin(self) -> ProcessInput | None:
        return self.process.stdin

    @property
    def stdout(self) -> StreamReader | None:
        return self.process.stdout

    @property
    def stderr(self) -> StreamReader | None:
        return self.process.stderr

    @property
    def returncode(self) -> int | None:
        return self.process.returncode

    @property
    def ending(self) -> ProcessEnding:
        return self.process.ending

    async def wait(self) -> int:
        raise RuntimeFailed(self.failure)

    async def communicate(self) -> tuple[bytes, bytes]:
        raise RuntimeFailed(self.failure)

    def send_signal(self, signal: int) -> None:
        self.process.send_signal(signal)


class FakeHabitatRuntime(FakeBuildRuntime):
    """A :class:`FakeBuildRuntime` that notes each command it's asked to start in
    :attr:`spawned`, then starts it here, or, given a ``failure``, raises :class:`RuntimeFailed`;
    given a ``running_failure``, the process it yields is a :class:`FailingProcess`, noted in
    :attr:`processes`; each process it yields ends as ``ending`` says. Each container's processes
    are listed as the next of its ``scans`` says, raising for :data:`UNSCANNED` and for a
    container it has no scans for."""

    def __init__(
        self,
        failure: str | None = None,
        running_failure: str | None = None,
        scans: Mapping[str, Sequence[ProcessScan]] | None = None,
        ending: ProcessEnding = "exited",
    ) -> None:
        super().__init__()
        self.ending: ProcessEnding = ending
        self.failure = failure
        self.running_failure = running_failure
        self.processes: list[RunningProcess] = []
        self.scans = {container_id: list(each) for container_id, each in (scans or {}).items()}
        self.scanned: list[str] = []

    @contextlib.asynccontextmanager
    async def spawn(
        self,
        container_id: str,
        command: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        reading: ProcessReading = PLAIN_READING,
    ) -> AsyncIterator[RunningProcess]:
        self.spawned.append(
            Spawned(
                container_id, tuple(command), cwd, dict(env), reading.limit, reading.memory_watch
            )
        )
        if self.failure is not None:
            raise RuntimeFailed(self.failure)
        options = SpawnOptions(
            cwd=".", env=env, stdin=-1, stdout=-1, stderr=-1, limit=reading.limit
        )
        async with spawn_running_here(command, options, self.ending) as process:
            yielded = (
                process
                if self.running_failure is None
                else FailingProcess(process, self.running_failure)
            )
            self.processes.append(yielded)
            yield yielded

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        self.scanned.append(container_id)
        scans = self.scans.get(container_id)
        if not scans:
            raise RuntimeFailed(f"no container {container_id}")
        scan = scans.pop(0)
        if not is_scanned(scan):
            raise RuntimeFailed("the runner couldn't list the processes")
        return scan
