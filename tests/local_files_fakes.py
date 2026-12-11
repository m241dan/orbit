"""The files on the TUI's machine, as the prompt's ``@`` tokens find them, held in memory."""

import asyncio
import base64
from collections.abc import Sequence

from orbit.tui.view.attaching import FileUnreadable


class MemoryFiles:
    """Files in memory: each path's ``contents``, the ``folders``' entries, and the
    ``unreadable`` paths, which have a size but can't be read. Reading sets ``reading`` and
    waits for ``gate``, open until a test clears it to hold a read mid-flight."""

    def __init__(self) -> None:
        self.contents: dict[str, bytes] = {}
        self.folders: dict[str, tuple[str, ...]] = {}
        self.unreadable: set[str] = set()
        self.reading = asyncio.Event()
        self.gate = asyncio.Event()
        self.gate.set()

    async def find_sizes(self, paths: Sequence[str]) -> dict[str, int | None]:
        return {path: self._find_size(path) for path in paths}

    def _find_size(self, path: str) -> int | None:
        content = self.contents.get(path)
        return None if content is None else len(content)

    async def read_encoded(self, path: str) -> str:
        self.reading.set()
        await self.gate.wait()
        content = self.contents.get(path)
        if content is None or path in self.unreadable:
            raise FileUnreadable(f"{path}: Permission denied")
        return base64.b64encode(content).decode("ascii")

    async def list_names(self, folder: str) -> tuple[str, ...]:
        return self.folders.get(folder, ())
