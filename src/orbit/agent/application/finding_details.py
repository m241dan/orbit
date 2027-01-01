from collections.abc import Callable, Mapping

from orbit.agent.application.ports import ReadFailed, SessionStore, StoreFailed
from orbit.agent.domain.finding_details import (
    FindingDetail,
    FindingDetailKey,
    list_finding_details,
    list_pending_details,
    show_kept_finding,
    word_finding_unread,
    word_unknown_finding,
)
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.reviews import ReviewGroup
from orbit.protocol import INTERNAL, INVALID, FindingShown, ShowFinding
from orbit.tracing import AttributeKey, SpanEventName, current_span


class FindingDetails:
    """Each finding's body and proof note kept in ``store`` for the session ``session_id`` names,
    since a review forgets them once it's over."""

    def __init__(self, store: SessionStore, session_id: Callable[[], str]) -> None:
        self._store = store
        self._session_id = session_id
        self._saved: Mapping[FindingDetailKey, FindingDetail] = {}
        self._pending: Mapping[FindingDetailKey, FindingDetail] = {}

    async def keep(self, groups: Mapping[str, ReviewGroup]) -> None:
        """Save the details of the findings of ``groups``, by batch, that changed since they were
        last saved, in one write. A save that fails is noted on the span current, never raised,
        and tried again at the next keep, even once its group is gone."""
        details = list_finding_details(self._session_id(), groups)
        pending = list_pending_details(self._pending, self._saved, details)
        if pending:
            try:
                await self._store.save_finding_details(tuple(pending.values()))
            except StoreFailed as error:
                _note_unsaved(error)
                self._pending = pending
                return
        self._saved = details
        self._pending = {}


async def show_stored_finding(
    store: SessionStore, session_id: str, command: ShowFinding
) -> FindingShown:
    """The finding ``command`` names of the session ``session_id`` as ``ShowFinding`` shows it,
    read from ``store``. Raises :class:`Refused` as ``invalid`` when the store keeps no such
    finding, and as ``internal`` when it can't read it."""
    task_id, finding = command.task_id, command.finding
    try:
        kept = await store.load_finding(session_id, task_id, finding)
    except ReadFailed as error:
        raise Refused(INTERNAL, word_finding_unread(task_id, finding, str(error))) from error
    if kept is None:
        raise Refused(INVALID, word_unknown_finding(task_id, finding))
    return show_kept_finding(kept)


def _note_unsaved(error: StoreFailed) -> None:
    current_span().event(
        SpanEventName.FINDING_DETAILS_UNSAVED, {AttributeKey.ERROR_MESSAGE: str(error)}
    )
