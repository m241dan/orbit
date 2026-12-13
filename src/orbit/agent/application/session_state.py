"""Each session's state as connections see it: whether it's the open one, whether it's running
and what's in progress in it, until when, why and on which runtime its run is paused, or what
the habitat is to gain while it waits for it, what it
spent by role, the holds on merges and the work waiting for them, and how many connections view
it, published whenever any of these changes; and telling when the open session is idle."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from orbit.agent.application.connection import Connections
from orbit.agent.domain.activity import Activity, reported
from orbit.agent.domain.habitat_waits import HabitatPaused, RunPause
from orbit.agent.domain.role_spend import RoleSpend
from orbit.agent.domain.usage_limits import Paused
from orbit.protocol import PAUSED_FOR_HABITAT, Event, MergeHold, SessionStateChanged

_PauseFields = tuple[datetime | None, str | None, str | None, tuple[str, ...]]
"""Until when a run is paused, why, on which runtime and what the habitat is to gain."""


def _stay_put() -> None:
    """Do nothing as the session is idle."""


@dataclass(frozen=True)
class StateParts:
    """What the state of the sessions is read from: the ``open_session``'s id, the ``activity``
    in progress there, the ``connections`` viewing the sessions, ``post``, which publishes an
    event without blocking, how its run is ``paused``, if it is, what it spent by role
    (``spend``), the ``holds`` on merges, the tasks whose work is ``waiting`` for them to
    lift, and ``idle``, told whenever the open session is checked and found idle with no work
    waiting."""

    open_session: Callable[[], str]
    activity: Callable[[], Activity]
    connections: Connections
    post: Callable[[Event], None]
    paused: Callable[[], RunPause | None]
    spend: Callable[[], RoleSpend]
    holds: Callable[[], tuple[MergeHold, ...]]
    waiting: Callable[[], tuple[str, ...]]
    idle: Callable[[], None] = _stay_put


def _unviewed(session_id: str) -> SessionStateChanged:
    """The state of the session ``session_id`` that isn't open and no connection views, with
    its spend by role unknown here."""
    return SessionStateChanged(session=session_id, active=False, state="idle", viewers=0)


def _open(session_id: str, viewers: int, parts: StateParts) -> SessionStateChanged:
    """The state of the open session ``session_id``, which ``viewers`` connections view, with
    the activity in progress, the pause, the spend by role, the holds on merges and the work
    waiting for them that ``parts`` say."""
    activity, paused, spend = parts.activity(), parts.paused(), parts.spend()
    until, reason, runtime, needs = _pause_fields(paused)
    return SessionStateChanged(
        session=session_id,
        active=True,
        state="running" if activity.running else "idle",
        viewers=viewers,
        activity=reported(activity),
        paused_until=until,
        paused_for=reason,
        paused_runtime=runtime,
        paused_needs=needs,
        role_spent=spend.by_role,
        caused_spent=spend.caused,
        merge_holds=parts.holds(),
        waiting_to_merge=parts.waiting(),
    )


def _pause_fields(paused: RunPause | None) -> _PauseFields:
    """How a session's state says its run is ``paused``: until when, why, on which runtime and
    what the habitat is to gain, each none or empty where it doesn't apply."""
    if isinstance(paused, Paused):
        return paused.until, paused.reason, paused.runtime, ()
    if isinstance(paused, HabitatPaused):
        return None, PAUSED_FOR_HABITAT, None, paused.needs
    return None, None, None, ()


class SessionStates:
    """Publishes ``SessionStateChanged`` for a session in ``parts`` whenever whether it's the
    open one, whether it's running, what's in progress in it, how its run is paused, what it
    spent by role, the holds on merges, the work waiting for them, or how many connections view
    it changes: the open session, and those
    connections view, and any that was and no longer is either."""

    def __init__(self, parts: StateParts) -> None:
        self._parts = parts
        self._last = self.current()  # As last published, or as it was to begin with.

    def current(self, *, joining: bool = False) -> dict[str, SessionStateChanged]:
        """The state now of the open session, last, and of those connections view before it, by
        id, counting, if ``joining``, the connection whose ``Hello`` is being answered among the
        open session's viewers."""
        parts = self._parts
        open_id = parts.open_session()
        viewed = parts.connections.viewed(joining=joining)
        states = {
            session_id: _unviewed(session_id).model_copy(update={"viewers": viewers})
            for session_id, viewers in viewed.items()
            if session_id != open_id
        }
        states[open_id] = _open(open_id, viewed[open_id], parts)
        return states

    def of(self, session_id: str) -> SessionStateChanged:
        """The state now of the session ``session_id``, counting the connection whose command
        is being answered among its viewers if it views it."""
        return self.current(joining=True).get(session_id) or _unviewed(session_id)

    def check(self) -> None:
        """Publish the state of each session whose state changed since it was last published:
        first those no longer open nor viewed, then those viewed, then the open session; then
        tell ``idle`` if the open session is idle with no work waiting on a merge hold."""
        now = self.current()
        last, self._last = self._last, now
        left = [_unviewed(session_id) for session_id in last if session_id not in now]
        for state in (*left, *now.values()):
            if last.get(state.session) != state:
                self._parts.post(state)
        self._tell_idle(now[self._parts.open_session()])

    def _tell_idle(self, opened: SessionStateChanged) -> None:
        """Tell ``idle`` if the open session, ``opened``, is idle with no work waiting on a merge
        hold."""
        if opened.state == "idle" and not opened.waiting_to_merge:
            self._parts.idle()
