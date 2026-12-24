from collections.abc import Iterator, Sequence
from importlib.resources.abc import Traversable
from os import PathLike
from typing import IO, Any


class BrokenTraversable(Traversable):
    """A folder of ``entries``, or a file when ``entries`` is None, that raises ``error`` when
    listed or read: whichever it is asked for."""

    def __init__(
        self, name: str, error: OSError, entries: Sequence[Traversable] | None = None
    ) -> None:
        self._name = name
        self._error = error
        self._entries = entries

    @property
    def name(self) -> str:
        return self._name

    def is_dir(self) -> bool:
        return self._entries is not None

    def is_file(self) -> bool:
        return self._entries is None

    def iterdir(self) -> Iterator[Traversable]:
        if self._entries is None:
            raise self._error
        return iter(self._entries)

    def read_bytes(self) -> bytes:
        raise self._error

    def read_text(self, encoding: str | None = None) -> str:
        raise self._error

    def joinpath(self, *descendants: str | PathLike[str]) -> Traversable:
        raise self._error

    def open(self, mode: str = "r", *args: Any, **kwargs: Any) -> IO[Any]:
        raise self._error

    def __str__(self) -> str:
        return self._name
