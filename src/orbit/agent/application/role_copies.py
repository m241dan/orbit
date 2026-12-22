"""The copies an earlier orbit left for the conversational roles working in a copy, which worked
in directories on the machine then: one for each such role's conversation, recorded in its
session, and removed on a reset, once its role's copy TTL has passed since the conversation's
last turn, or once no session records it. Orbit makes none any more, as such a role's
conversation works in a checkout of the mirror, in a container."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from orbit.agent.application.ports import (
    CoderTree,
    Copies,
    Publish,
    ReadFailed,
    SessionStore,
    TreeFailed,
)
from orbit.agent.domain.copies import expired_roles, unrecorded
from orbit.agent.domain.roles import Role
from orbit.agent.domain.sessions import SavedCopy, SessionRecord, Unreadable
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import GIT_FAILED, ErrorOccurred

CHECK_EVERY = timedelta(hours=1)
"""How often the copies are checked for removal while orbit runs."""

Clock = Callable[[], datetime]
"""What tells the time."""

Recorded = Mapping[str, SavedCopy]
"""A session's copies, by role."""


class TreeCopies:
    """The copies in ``tree``'s copies' folder, listed and removed by the tree."""

    def __init__(self, tree: CoderTree) -> None:
        self._tree = tree

    async def remove(self, path: str) -> None:
        await self._tree.drop_copy(path)

    async def leftovers(self) -> list[str]:
        return await self._tree.copies()


@dataclass(frozen=True)
class OtherCopies:
    """The copies recorded in the other saved sessions that could be read, and whether every
    session could be, so that no copy unaccounted for is recorded in one."""

    recorded: tuple[Recorded, ...] = ()
    complete: bool = True


async def saved_copies(store: SessionStore | None, open_id: str) -> OtherCopies:
    """The copies recorded in the sessions saved in ``store`` but the open one, ``open_id``:
    none, completely, without a store, as there are no others; none, incompletely, when the
    sessions can't be listed; and those of the readable ones, incompletely if any can't be."""
    if store is None:
        return OtherCopies()
    try:
        stored = await store.sessions()
    except ReadFailed:
        return OtherCopies(complete=False)
    return _copies_of([saved.record for saved in stored if saved.id != open_id])


def _copies_of(others: Sequence[SessionRecord | Unreadable]) -> OtherCopies:
    """The copies recorded in ``others``, complete if every one of them could be read."""
    records = [record for record in others if isinstance(record, SessionRecord)]
    return OtherCopies(tuple(record.copies for record in records), len(records) == len(others))


def copy_ttls(roles: Mapping[str, Role]) -> dict[str, float]:
    """How long each of ``roles`` keeps its copy, in hours, by role."""
    return {name: role.copy_ttl_hours for name, role in roles.items()}


async def removed(copies: Copies, path: str, publish: Publish) -> None:
    """Remove the copy at ``path`` from ``copies``, publishing why with ``publish`` if it can't
    be."""
    try:
        await copies.remove(path)
    except TreeFailed as exc:
        message = f"The copy at {path} couldn't be removed and is left over: {exc}"
        await publish(ErrorOccurred(code=GIT_FAILED, message=message))


async def _nothing_changed() -> None:
    """Save nothing."""


class RoleCopies:
    """The copies the open session records for its conversational roles, by role, listed and
    removed by ``copies``, their age told by ``clock``; failures to remove one are published
    with ``publish``, and :attr:`changed` is awaited once copies are removed by age, to save the
    session."""

    def __init__(self, copies: Copies, clock: Clock, publish: Publish) -> None:
        self._copies = copies
        self._clock = clock
        self._publish = publish
        self._held: dict[str, SavedCopy] = {}
        self.changed: Callable[[], Awaitable[None]] = _nothing_changed

    @property
    def held(self) -> dict[str, SavedCopy]:
        """The session's copies, by role, to save."""
        return dict(self._held)

    def replace(self, held: Recorded) -> None:
        """Hold ``held``, the copies of a session switched to, in place of the session left's,
        which stay where they are, recorded in it."""
        self._held = dict(held)

    async def drop(self, role: str) -> None:
        """Remove role ``role``'s copy, if it has one, with its conversation."""
        saved = self._held.pop(role, None)
        if saved is not None:
            await self._remove(saved.path)

    async def expire(self, ttls: Mapping[str, float]) -> None:
        """Remove the copies whose role's TTL in ``ttls``, in hours, has passed since their
        conversation's last turn, saving the session if any were."""
        roles = expired_roles(self._held, ttls, self._clock())
        for role in roles:
            await self._remove(self._held.pop(role).path)
        if roles:
            await self.changed()

    async def sweep(self, others: OtherCopies, ttls: Mapping[str, float]) -> None:
        """Remove the copies past their TTL in ``ttls``: this session's, and those recorded in
        the ``others`` sessions that are still there, which keep their records until they next
        take a turn; then those left over that no session records, if every session's records
        were read."""
        await self.expire(ttls)
        leftovers = await self._leftovers()
        await self._expire_others(others.recorded, ttls, set(leftovers))
        if not others.complete:
            return
        for path in unrecorded(leftovers, [self._held, *others.recorded]):
            await self._remove(path)

    async def _expire_others(
        self, others: Sequence[Recorded], ttls: Mapping[str, float], present: set[str]
    ) -> None:
        """Remove the copies recorded in ``others`` past their TTL in ``ttls`` that are still
        ``present``: one already removed, as an earlier sweep does, is left alone."""
        now = self._clock()
        for recorded in others:
            for role in expired_roles(recorded, ttls, now):
                if recorded[role].path in present:
                    await self._remove(recorded[role].path)

    async def keep(
        self,
        others: Callable[[], Awaitable[OtherCopies]],
        ttls: Callable[[], Mapping[str, float]],
        every: timedelta = CHECK_EVERY,
        sleep: Sleep = sleep_for,
    ) -> None:
        """Sweep the copies, as :meth:`sweep` does, with the copies of the ``others`` sessions
        and the ``ttls`` now, then remove this session's past their TTL ``every`` so long, waited
        out with ``sleep``, until cancelled."""
        await self.sweep(await others(), ttls())
        while True:
            await sleep(every)
            await self.expire(ttls())

    async def _leftovers(self) -> list[str]:
        """The copies there are; none when they can't be listed, publishing why."""
        try:
            return await self._copies.leftovers()
        except TreeFailed as exc:
            message = f"Couldn't list the copies: {exc}"
            await self._publish(ErrorOccurred(code=GIT_FAILED, message=message))
            return []

    async def _remove(self, path: str) -> None:
        await removed(self._copies, path, self._publish)
