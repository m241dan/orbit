__all__ = ["ignore_awaited", "ignore_change"]


def ignore_change(*_: object) -> None: ...


async def ignore_awaited(*_: object) -> None: ...
