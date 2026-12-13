"""Starting commands in a habitat's containers through its runtime, and on the host otherwise."""

import contextlib
from collections.abc import AsyncIterator, Sequence

from orbit.agent.application.ports import (
    ContainerPlace,
    HabitatRuntime,
    Place,
    RunningProcess,
    RuntimeFailed,
    Spawner,
    SpawnOptions,
)


class ContainerSpawner:
    """Starts a command in a container through ``runtime``, and one on the host through
    ``host``."""

    def __init__(self, runtime: HabitatRuntime, host: Spawner) -> None:
        self.runtime = runtime
        self.host = host

    def spawn(
        self, command: Sequence[str], place: Place, options: SpawnOptions
    ) -> contextlib.AbstractAsyncContextManager[RunningProcess]:
        """``command`` started in ``place`` as :class:`~orbit.agent.application.ports.Spawner`
        says: in a container in its directory with ``options``' environment, its streams piped;
        else on the host.

        Raises ``OSError`` when the program can't start, or, with its message, when the runtime
        doesn't answer to start it in a container or refuses it once it's waited on.
        """
        if isinstance(place, ContainerPlace):
            return self._spawn_in(place, command, options)
        return self.host.spawn(command, place, options)

    @contextlib.asynccontextmanager
    async def _spawn_in(
        self, place: ContainerPlace, command: Sequence[str], options: SpawnOptions
    ) -> AsyncIterator[RunningProcess]:
        """``command`` running in the container ``place`` names, with ``options``' environment.

        Raises ``OSError`` with the runtime's message when it fails to start it, whether as the
        block opens or, as the runner answers an exec only once it's waited on, inside it.
        """
        started = self.runtime.spawn(place.container_id, command, place.cwd, options.env)
        async with contextlib.AsyncExitStack() as stack:
            try:
                process = await stack.enter_async_context(started)
            except RuntimeFailed as error:
                raise OSError(str(error)) from None
            try:
                yield process
            except RuntimeFailed as error:
                raise OSError(str(error)) from None
