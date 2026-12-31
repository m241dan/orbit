import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import assert_never

from orbit.agent.domain.habitat_waits import (
    BuilderEnding,
    CoderAsking,
    HabitatNeed,
    HabitatWait,
    NeedEnding,
    NeedPaused,
    NeedProven,
    Renewal,
    ask_habitat,
    choose_builder_ending,
    choose_need_ask,
    find_failure,
    is_proven_anew,
    resume_for_recipe,
    resume_wait,
    word_asked_again,
    word_broken_wait,
    word_builder_need,
    word_rerun_prompt,
)
from orbit.agent.domain.habitats import HabitatRecord
from orbit.execution import ignore_awaited
from orbit.execution.cancelling import waited_out
from orbit.execution.racing import run_unless
from orbit.protocol import Event, Notice


@dataclass(frozen=True)
class WaitParts:
    """``ask_builder`` asks the forge smith for a paused run; ``ask_anew`` asks it for a running
    coder, returning the id of the task it'll work in, or none when no forge smith can be asked;
    ``builder_end`` waits for that task to end, returning how it ended; ``write_recipe`` writes a
    task's proven recipe into a checkout, returning the paths written, and raises
    :class:`TreeFailed` when it can't be written or the recipes kept can't be read."""

    record: Callable[[], HabitatRecord | None]
    post: Callable[[Event], None]
    changed: Callable[[], Awaitable[None]]
    ask_builder: Callable[[str], Awaitable[None]]
    write_recipe: Callable[[str, str], Awaitable[tuple[str, ...]]]
    ask_anew: Callable[[str], Awaitable[str | None]]
    builder_end: Callable[[str], Awaitable[BuilderEnding]]


class _Held:
    def __init__(self, task_id: str, need: HabitatNeed, wait: HabitatWait) -> None:
        self.task_id = task_id
        self.need = need
        self.wait = wait
        self.renewal: Renewal = "unrenewed"
        self.ending: asyncio.Future[NeedEnding] = asyncio.get_running_loop().create_future()

    def settle(self, ending: NeedEnding) -> None:
        if not self.ending.done():
            self.ending.set_result(ending)


class _HeldNeed:
    def __init__(
        self,
        parts: WaitParts,
        held: _Held,
        builder: str | None,
        keep: Callable[[_Held], Awaitable[None]],
    ) -> None:
        self._parts = parts
        self._held = held
        self._builder = builder
        self._keep = keep

    async def end(self) -> NeedEnding:
        if self._builder is None:
            return NeedPaused()
        await run_unless(_wait_for(self._held.ending), self._watch(self._builder))
        return self._held.ending.result()

    async def _watch(self, builder: str) -> None:
        ended = await self._parts.builder_end(builder)
        held = self._held
        held.settle(choose_builder_ending(held.wait, held.renewal, self._parts.record(), ended))

    async def keep(self) -> None:
        await self._keep(self._held)

    async def write_recipe(self, root: str) -> tuple[str, ...]:
        return await self._parts.write_recipe(self._held.task_id, root)


async def _wait_for(ending: asyncio.Future[NeedEnding]) -> NeedEnding:
    return await asyncio.shield(ending)


class HabitatWaits:
    """The session's wait for the habitat, which calls :attr:`resume` to start the work lane
    again once the habitat is proven anew for it."""

    def __init__(self, parts: WaitParts) -> None:
        self._parts = parts
        self._wait: HabitatWait | None = None
        self._held: _Held | None = None
        self._kept: tuple[str, HabitatNeed] | None = None
        self._noted_failure: str | None = None
        self._readying: str | None = None
        self.resume: Callable[[], Awaitable[None]] = ignore_awaited

    @property
    def wait(self) -> HabitatWait | None:
        """The wait the session keeps: the one a held need would pause with while a running
        coder's call holds it, else the run's own."""
        return self._wait if self._held is None else self._held.wait

    @property
    def asking(self) -> CoderAsking:
        return "not_asking" if self._held is None else "asking"

    @asynccontextmanager
    async def hold(self, task_id: str, need: HabitatNeed) -> AsyncIterator[_HeldNeed]:
        """Hold task ``task_id``'s ``need`` while its running coder's call waits, asking the
        forge smith for it; let go of it on the way out, unless it was kept."""
        held = _Held(task_id, need, self._ask_again(task_id, need))
        self._held = held
        try:
            await self._parts.changed()
            builder = await self._parts.ask_anew(word_builder_need(task_id, need))
            yield _HeldNeed(self._parts, held, builder, self._keep)
        finally:
            await waited_out(self._let_go(held))

    async def _let_go(self, held: _Held) -> None:
        if self._held is held:
            self._held = None
            await self._parts.changed()

    async def _keep(self, held: _Held) -> None:
        self._wait, self._held, self._kept = held.wait, None, (held.task_id, held.need)
        self._noted_failure = None
        await self._parts.changed()

    def pause_held(self) -> None:
        """End the need a running coder's call holds, if any, into the run's pause, as the
        forge smith's proposal waits for the owner or its recipe can't be kept."""
        if self._held is not None:
            self._held.settle(NeedPaused())

    async def prepare_builder_copy(self, root: str) -> None:
        """Write the recipe proven for the task whose running coder's call holds a need, if any,
        into the forge smith's copy at ``root``. Raises as ``write_recipe`` does."""
        held = self._held
        if held is not None:
            await self._parts.write_recipe(held.task_id, root)

    @property
    def needs(self) -> tuple[str, ...] | None:
        wait = self._wait
        return wait.needs if wait is not None and wait.state == "paused" else None

    def restore(self, wait: HabitatWait | None) -> None:
        self._wait = wait
        self._kept = None
        self._noted_failure = None

    def has_wait(self, task_id: str) -> bool:
        return self._wait is not None and self._wait.task_id == task_id

    def rerun_prompt(self, task_id: str, prompt: str) -> str | None:
        wait = self._wait
        if wait is None or wait.task_id != task_id:
            return None
        return word_rerun_prompt(prompt, wait.needs)

    async def prepare_rerun(self, task_id: str, root: str) -> tuple[str, ...]:
        """Write the recipe proven for task ``task_id``, if any, into its checkout at ``root``
        before it runs again for the habitat, returning the paths written. Raises as
        ``write_recipe`` does."""
        if not self.has_wait(task_id):
            return ()
        return await self._parts.write_recipe(task_id, root)

    @contextmanager
    def arm_tree(self, task_id: str) -> Iterator[None]:
        """Have :meth:`prepare_tree` ready the coder's tree for task ``task_id`` while held; the
        caller holds the tree, so no other run readies it meanwhile."""
        self._readying = task_id
        try:
            yield
        finally:
            self._readying = None

    async def prepare_tree(self, root: str) -> str | None:
        """Write the recipe proven for the task :meth:`arm_tree` readies the coder's tree for, if
        any, into the tree at ``root`` before its setup runs, returning that task's id once a
        recipe is written. Raises as :meth:`prepare_rerun` does."""
        task_id = self._readying
        if task_id is None or not await self.prepare_rerun(task_id, root):
            return None
        return task_id

    async def see_recipe(self, task_id: str) -> None:
        """End the need of the task ``task_id`` a running coder's call holds, or rerun the task
        the run pauses for, now a habitat is proven for its recipe."""
        held = self._held
        if held is not None and held.task_id == task_id:
            held.settle(NeedProven())
            return
        wait = self._wait
        resumed = None if wait is None else resume_for_recipe(wait, task_id)
        if resumed is None:
            return
        self._wait, self._kept = resumed, None
        await self._parts.changed()
        await self.resume()

    async def ask(self, task_id: str, need: HabitatNeed) -> None:
        kept, self._kept = self._kept, None
        if kept == (task_id, need):
            return
        wait = self._ask_again(task_id, need)
        self._wait, self._noted_failure = wait, None
        await self._parts.changed()
        ask = choose_need_ask(wait, need)
        match ask:
            case "ask_builder":
                await self._parts.ask_builder(word_builder_need(task_id, need))
            case "notify_again":
                self._parts.post(Notice(message=word_asked_again(task_id, need.needs)))
            case unexpected:
                assert_never(unexpected)

    def _ask_again(self, task_id: str, need: HabitatNeed) -> HabitatWait:
        record = self._parts.record()
        digest, proven_at = (
            (None, None) if record is None else (record.slice_digest, record.proven_at)
        )
        return ask_habitat(self._wait, task_id, need.needs, digest, proven_at)

    async def settle(self, task_id: str) -> None:
        self._forget_kept(task_id)
        if self._wait is not None and self._wait.task_id == task_id:
            self._wait = None
            await self._parts.changed()

    async def cancel(self, task_id: str) -> bool:
        self._forget_kept(task_id)
        wait = self._wait
        if wait is None or wait.task_id != task_id:
            return False
        self._wait = None
        await self._parts.changed()
        return wait.state == "paused"

    def _forget_kept(self, task_id: str) -> None:
        if self._kept is not None and self._kept[0] == task_id:
            self._kept = None

    async def recheck(self) -> None:
        record = self._parts.record()
        if record is not None:
            await self.see(record)

    async def see(self, record: HabitatRecord) -> None:
        """Note on the need a running coder's call holds that ``record`` is the habitat proven
        anew for it, to end it proven once its forge smith's task ends, and rerun the run's
        paused wait once it is for that one."""
        held = self._held
        if held is not None and is_proven_anew(held.wait, record):
            held.renewal = "renewed"
        wait = self._wait
        if wait is None:
            return
        resumed = resume_wait(wait, record)
        if resumed is not None:
            self._wait, self._kept = resumed, None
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
