"""The work lane's wait for the habitat, one owner per session: a coder's task that asked for
what the habitat lacks waits, pausing the work lane, until the habitat is proven with a new
slice, then reruns, its tree kept and its prompt saying what changed.

Its first ask asks the builder, adding the needs to its task queued or running, or queuing one;
a second ask from the same task keeps the lane paused for the owner, with a notice, asking the
builder nothing, until the habitat is proven again, as the owner's rebuild proves it. A habitat
that breaks meanwhile keeps it paused, with the builder's failure in a notice. Removing the
waiting task drops the wait, and its rerun ending drops it too. The wait is saved with the
session, and taken on again as it opens, still paused, then held against the habitat as it
stands, which may have changed while another session was open."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from orbit.agent.domain.habitat_waits import (
    HabitatNeed,
    HabitatWait,
    ask_habitat,
    find_failure,
    resume_wait,
    word_asked_again,
    word_broken_wait,
    word_builder_need,
    word_rerun_prompt,
)
from orbit.agent.domain.habitats import HabitatRecord
from orbit.protocol import Event, Notice


async def _do_nothing() -> None:
    """Do nothing."""


@dataclass(frozen=True)
class WaitParts:
    """What the wait uses: the habitat's ``record`` now, if detected, what ``post``\\s its
    notices, what saves the session and publishes its pause as it ``changed``, and what asks the
    builder for a need (``ask_builder``)."""

    record: Callable[[], HabitatRecord | None]
    post: Callable[[Event], None]
    changed: Callable[[], Awaitable[None]]
    ask_builder: Callable[[str], Awaitable[None]]


class HabitatWaits:
    """The session's wait for the habitat, kept with the parts in ``parts``; :attr:`resume` is
    what starts the work lane again once the wait lifts, as the habitat changes or its task is
    removed."""

    def __init__(self, parts: WaitParts) -> None:
        self._parts = parts
        self._wait: HabitatWait | None = None
        self._noted: str | None = None  # The habitat's failure last noted, while paused.
        self.resume: Callable[[], Awaitable[None]] = _do_nothing

    @property
    def wait(self) -> HabitatWait | None:
        """The wait, paused or rerunning its task; none while no task waits."""
        return self._wait

    @property
    def needs(self) -> tuple[str, ...] | None:
        """What the work lane waits for the habitat to gain while it's paused for it; none
        while it isn't."""
        wait = self._wait
        return wait.needs if wait is not None and wait.state == "paused" else None

    def restore(self, wait: HabitatWait | None) -> None:
        """Take on ``wait``, the one the session opened saved, if any, in place of the one of
        the session left."""
        self._wait = wait
        self._noted = None

    def has_wait(self, task_id: str) -> bool:
        """Whether task ``task_id`` waited for the habitat, so its rerun keeps its tree."""
        return self._wait is not None and self._wait.task_id == task_id

    def rerun_prompt(self, task_id: str, prompt: str) -> str | None:
        """``prompt``, task ``task_id``'s, as its rerun gets it, saying what the habitat now
        has; none if the task didn't wait for it."""
        wait = self._wait
        if wait is None or wait.task_id != task_id:
            return None
        return word_rerun_prompt(prompt, wait.needs)

    async def ask(self, task_id: str, need: HabitatNeed) -> None:
        """Have task ``task_id`` wait for the habitat to gain ``need``'s
        needs, pausing the work lane: on its first ask, asking the builder; on another, putting
        it in front of the owner."""
        record = self._parts.record()
        digest, proven_at = (
            (None, None) if record is None else (record.slice_digest, record.proven_at)
        )
        wait = ask_habitat(self._wait, task_id, need.needs, digest, proven_at)
        self._wait, self._noted = wait, None
        await self._parts.changed()
        if wait.asks == 1:
            await self._parts.ask_builder(word_builder_need(task_id, need))
        else:
            self._parts.post(Notice(message=word_asked_again(task_id, need.needs)))

    async def settle(self, task_id: str) -> None:
        """Drop the wait of task ``task_id``, whose rerun ended without asking again, if it's
        that task's."""
        if self._wait is not None and self._wait.task_id == task_id:
            self._wait = None
            await self._parts.changed()

    async def cancel(self, task_id: str) -> bool:
        """Drop the wait of task ``task_id``, removed, lifting the pause, if it's that task's;
        returns whether it was paused for it."""
        wait = self._wait
        if wait is None or wait.task_id != task_id:
            return False
        self._wait = None
        await self._parts.changed()
        return wait.state == "paused"

    async def recheck(self) -> None:
        """Act on the habitat as it stands now, if detected, as :meth:`see` does: the wait
        restored as a session opens may have missed its change while another session was open,
        or orbit was stopped."""
        record = self._parts.record()
        if record is not None:
            await self.see(record)

    async def see(self, record: HabitatRecord) -> None:
        """Act on the habitat now standing as ``record``: rerun the waiting task once it's
        proven anew, with a new slice or, after a second ask, again, starting the lane; or note
        the builder's failure once it breaks, staying paused."""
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
        """Note the habitat's failure, as ``record`` has it, while ``wait`` is paused, unless
        it's noted already."""
        failure = find_failure(wait, record)
        if failure is None or failure == self._noted:
            return
        self._noted = failure
        self._parts.post(Notice(message=word_broken_wait(failure)))
