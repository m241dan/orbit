from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from orbit.agent.domain.habitat_waits import (
    HabitatNeed,
    HabitatWait,
    ask_habitat,
    find_failure,
    resume_for_recipe,
    resume_wait,
    word_asked_again,
    word_broken_wait,
    word_builder_need,
    word_rerun_prompt,
)
from orbit.agent.domain.habitats import HabitatRecord
from orbit.execution import ignore_awaited
from orbit.protocol import Event, Notice


@dataclass(frozen=True)
class WaitParts:
    record: Callable[[], HabitatRecord | None]
    post: Callable[[Event], None]
    changed: Callable[[], Awaitable[None]]
    ask_builder: Callable[[str], Awaitable[None]]
    write_recipe: Callable[[str, str], Awaitable[None]]


class HabitatWaits:
    """The session's wait for the habitat, which calls :attr:`resume` to start the work lane
    again once the habitat is proven anew for it."""

    def __init__(self, parts: WaitParts) -> None:
        self._parts = parts
        self._wait: HabitatWait | None = None
        self._noted_failure: str | None = None
        self.resume: Callable[[], Awaitable[None]] = ignore_awaited

    @property
    def wait(self) -> HabitatWait | None:
        return self._wait

    @property
    def needs(self) -> tuple[str, ...] | None:
        wait = self._wait
        return wait.needs if wait is not None and wait.state == "paused" else None

    def restore(self, wait: HabitatWait | None) -> None:
        self._wait = wait
        self._noted_failure = None

    def has_wait(self, task_id: str) -> bool:
        return self._wait is not None and self._wait.task_id == task_id

    def rerun_prompt(self, task_id: str, prompt: str) -> str | None:
        wait = self._wait
        if wait is None or wait.task_id != task_id:
            return None
        return word_rerun_prompt(prompt, wait.needs)

    async def prepare_rerun(self, task_id: str, root: str) -> None:
        """Write the recipe proven for task ``task_id``, if any, into its checkout at ``root``
        before it runs again for the habitat. Raises :class:`TreeFailed` when it can't be
        written, and :class:`ReadFailed` when the recipes kept can't be read."""
        if self.has_wait(task_id):
            await self._parts.write_recipe(task_id, root)

    async def see_recipe(self, task_id: str) -> None:
        """Rerun the task ``task_id`` the run pauses for, now a habitat is proven for its recipe."""
        wait = self._wait
        resumed = None if wait is None else resume_for_recipe(wait, task_id)
        if resumed is None:
            return
        self._wait = resumed
        await self._parts.changed()
        await self.resume()

    async def ask(self, task_id: str, need: HabitatNeed) -> None:
        record = self._parts.record()
        digest, proven_at = (
            (None, None) if record is None else (record.slice_digest, record.proven_at)
        )
        wait = ask_habitat(self._wait, task_id, need.needs, digest, proven_at)
        self._wait, self._noted_failure = wait, None
        await self._parts.changed()
        if wait.asks == 1 or need.rebase is not None:
            await self._parts.ask_builder(word_builder_need(task_id, need))
        else:
            self._parts.post(Notice(message=word_asked_again(task_id, need.needs)))

    async def settle(self, task_id: str) -> None:
        if self._wait is not None and self._wait.task_id == task_id:
            self._wait = None
            await self._parts.changed()

    async def cancel(self, task_id: str) -> bool:
        wait = self._wait
        if wait is None or wait.task_id != task_id:
            return False
        self._wait = None
        await self._parts.changed()
        return wait.state == "paused"

    async def recheck(self) -> None:
        record = self._parts.record()
        if record is not None:
            await self.see(record)

    async def see(self, record: HabitatRecord) -> None:
        wait = self._wait
        if wait is None:
            return
        resumed = resume_wait(wait, record)
        if resumed is not None:
            self._wait = resumed
            await self._parts.changed()
            await self.resume()
            return
        await self._note_failure(wait, record)

    async def _note_failure(self, wait: HabitatWait, record: HabitatRecord) -> None:
        failure = find_failure(wait, record)
        if failure is None or failure == self._noted_failure:
            return
        self._noted_failure = failure
        self._parts.post(Notice(message=word_broken_wait(failure)))
