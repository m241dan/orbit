import logging
from collections.abc import Awaitable

from orbit.agent.application.ports import Publish, StoreFailed
from orbit.agent.domain.refusals import Refused, failed_to, reason
from orbit.protocol import INTERNAL, ErrorOccurred

logger = logging.getLogger(__name__)


def unexpected(message: str, exc: BaseException) -> str:
    """``message``, for a caller that publishes it in an event; ``exc`` is logged with its
    traceback, marked ``reported`` as the event tells the user."""
    logger.error("%s", message, exc_info=exc, extra={"reported": True})
    return message


def log_unexpected(message: str, exc: BaseException) -> None:
    """Log ``message`` with ``exc``'s traceback, for a caller that publishes no event saying so."""
    logger.error(message, exc_info=exc)


def command_failure(command: object, exc: Exception) -> tuple[str, str]:
    if isinstance(exc, Refused):
        return exc.code, reason(exc)
    return INTERNAL, unexpected(failed_to(f"handle {type(command).__name__}", exc), exc)


async def outcome[T](call: Awaitable[T]) -> T | StoreFailed:
    try:
        return await call
    except StoreFailed as exc:
        return exc


class ReportedOnce:
    """Calls to the store whose first failure since the last that worked is published with
    ``publish`` as an error coded ``code``."""

    def __init__(self, publish: Publish, code: str) -> None:
        self._publish = publish
        self._code = code
        self._failing = False

    async def attempt(self, call: Awaitable[None]) -> bool:
        return not isinstance(await self._checked(call), StoreFailed)

    async def value[T](self, call: Awaitable[T]) -> T | None:
        result = await self._checked(call)
        return None if isinstance(result, StoreFailed) else result

    async def _checked[T](self, call: Awaitable[T]) -> T | StoreFailed:
        result = await outcome(call)
        if not isinstance(result, StoreFailed):
            self._failing = False
            return result
        if not self._failing:
            self._failing = True
            await self._publish(ErrorOccurred(code=self._code, message=str(result)))
        return result
