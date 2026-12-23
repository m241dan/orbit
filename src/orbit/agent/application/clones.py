import asyncio
from collections.abc import Awaitable, Callable

from orbit.agent.application.failures import unexpected
from orbit.agent.application.ports import CloneFailed, Cloner
from orbit.agent.domain.clones import clone_served
from orbit.agent.domain.refusals import Refused, failed_to, reason
from orbit.execution.cancelling import stop_all
from orbit.protocol import (
    BUSY,
    GIT_FAILED,
    INTERNAL,
    ErrorOccurred,
    Event,
    clone_failure_message,
)


class Clones:
    def __init__(self, tell: Callable[[Event], None]) -> None:
        self._tell = tell
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def start(self, url: str, cloner: Cloner, serve: Callable[[str], Awaitable[str]]) -> None:
        """Have ``cloner`` clone the repository at ``url`` in the background, then ``serve`` it.
        Raises :class:`Refused`, coded ``busy``, while ``url`` is being cloned already."""
        if url in self._tasks:
            raise Refused(BUSY, f"Can't clone {url}: it's being cloned already.")
        self._tasks[url] = asyncio.create_task(self._clone(url, cloner, serve))

    async def _clone(
        self, url: str, cloner: Cloner, serve: Callable[[str], Awaitable[str]]
    ) -> None:
        try:
            workspace = await _served(await cloner.clone(url, self._tell), cloner, serve)
        except CloneFailed as exc:
            self._failed(url, GIT_FAILED, str(exc))
        except Refused as refusal:
            self._failed(url, refusal.code, clone_failure_message(url, reason(refusal)))
        except Exception as exc:
            why = failed_to("serve the clone", exc)
            self._failed(url, INTERNAL, unexpected(clone_failure_message(url, why), exc))
        else:
            self._tell(clone_served(url, workspace))
        finally:
            del self._tasks[url]

    def _failed(self, url: str, code: str, message: str) -> None:
        self._tell(ErrorOccurred(code=code, message=message, url=url))

    async def close(self) -> None:
        """Stop every clone under way, each removing what it cloned, and wait until they have."""
        await stop_all(self._tasks.values())


async def _served(path: str, cloner: Cloner, serve: Callable[[str], Awaitable[str]]) -> str:
    try:
        return await serve(path)
    except BaseException:
        await cloner.remove(path)
        raise
