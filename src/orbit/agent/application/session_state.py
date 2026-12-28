from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from orbit.agent.application.connection import Connections
from orbit.agent.domain.activity import Activity, is_idle_but_for, reported
from orbit.agent.domain.habitat_waits import HabitatPaused, RunPause
from orbit.agent.domain.role_spend import RoleSpend
from orbit.agent.domain.usage_limits import Paused
from orbit.protocol import PAUSED_FOR_HABITAT, Event, MergeHold, SessionStateChanged

_PauseFields = tuple[datetime | None, str | None, str | None, tuple[str, ...]]


@dataclass(frozen=True)
class StateParts:
    open_session: Callable[[], str]
    activity: Callable[[], Activity]
    connections: Connections
    post: Callable[[Event], None]
    paused: Callable[[], RunPause | None]
    spend: Callable[[], RoleSpend]
    holds: Callable[[], tuple[MergeHold, ...]]
    waiting: Callable[[], tuple[str, ...]]
    idle: Callable[[], None]
    background: Callable[[str], bool]


def _unviewed(session_id: str) -> SessionStateChanged:
    return SessionStateChanged(session=session_id, active=False, state="idle", viewers=0)


def _open(session_id: str, viewers: int, parts: StateParts) -> SessionStateChanged:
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
    if isinstance(paused, Paused):
        return paused.until, paused.reason, paused.runtime, ()
    if isinstance(paused, HabitatPaused):
        return None, PAUSED_FOR_HABITAT, None, paused.needs
    return None, None, None, ()


class SessionStates:
    def __init__(self, parts: StateParts) -> None:
        self._parts = parts
        self._last = self.current()

    def current(self, *, joining: bool = False) -> dict[str, SessionStateChanged]:
        """The state now of each session by id, the open session's last, counting, if ``joining``,
        the connection whose ``Hello`` is being answered among the open session's viewers."""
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
        return self.current(joining=True).get(session_id) or _unviewed(session_id)

    def check(self) -> None:
        """Publish the state of each session that changed since it was last published: first those
        no longer open nor viewed, then those viewed, then the open session; then tell ``idle`` if
        the open session is idle but for the lane tasks in the ``background``, with no work waiting
        on a merge hold."""
        now = self.current()
        last, self._last = self._last, now
        left = [_unviewed(session_id) for session_id in last if session_id not in now]
        for state in (*left, *now.values()):
            if last.get(state.session) != state:
                self._parts.post(state)
        self._tell_idle(now[self._parts.open_session()])

    def _tell_idle(self, opened: SessionStateChanged) -> None:
        parts = self._parts
        if is_idle_but_for(parts.activity(), parts.background) and not opened.waiting_to_merge:
            parts.idle()
