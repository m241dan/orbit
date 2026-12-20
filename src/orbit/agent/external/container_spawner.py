"""Starting commands in a habitat's containers through its runtime."""

import contextlib
from collections.abc import AsyncIterator, Sequence

from orbit.agent.application.ports import (
    ContainerPlace,
    HabitatRuntime,
    RunningProcess,
    RuntimeFailed,
    SpawnOptions,
)


class ContainerSpawner:
    """Starts a command in a container through ``runtime``."""

    def __init__(self, runtime: HabitatRuntime) -> None:
        self.runtime = runtime

    @contextlib.asynccontextmanager
    async def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AsyncIterator[RunningProcess]:
        """``command`` started in ``place`` as :class:`~orbit.agent.application.ports.Spawner`
        says: in the container ``place`` names, in its directory, with ``options``'
        environment, its streams piped and reading lines of up to its limit.

        Raises ``OSError`` with the runtime's message when it fails to start it, whether as the
        block opens or, as the runner answers an exec only once it's waited on, inside it.
        """
        started = self.runtime.spawn(
            place.container_id, command, place.cwd, options.env, options.limit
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
