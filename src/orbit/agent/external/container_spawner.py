import contextlib
from collections.abc import AsyncIterator, Sequence

from orbit.agent.application.ports import (
    ContainerPlace,
    HabitatRuntime,
    ProcessReading,
    RunningProcess,
    RuntimeFailed,
    SpawnOptions,
)


class ContainerSpawner:
    def __init__(self, runtime: HabitatRuntime) -> None:
        self.runtime = runtime

    @contextlib.asynccontextmanager
    async def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AsyncIterator[RunningProcess]:
        """Raises :class:`OSError` with the runtime's message when ``command`` fails to start, as
        the block opens or, as the runner answers an unwatched exec only once it's waited on,
        inside it."""
        started = self.runtime.spawn(
            place.container_id,
            command,
            place.cwd,
            options.env,
            ProcessReading(options.limit, options.memory_watch),
        )
        async with contextlib.AsyncExitStack() as stack:
            try:
                process = await stack.enter_async_context(started)
            except RuntimeFailed as error:
                raise OSError(str(error)) from None
            try:
                yield process
            except RuntimeFailed as error:
                raise OSError(str(error)) from None
