from dataclasses import dataclass

from orbit.agent.application.ports import ParkedEvents, ParkedFile, SessionStore, StoreFailed


class RecoveryFailed(Exception):
    def __init__(self, path: str, reason: str) -> None:
        super().__init__(f"Couldn't recover the events parked in {path}: {reason}")


@dataclass(frozen=True)
class Recovered:
    path: str
    count: int


async def recover_parked(parked: ParkedEvents, log: SessionStore) -> list[Recovered]:
    """Import every fallback file ``parked`` finds into ``log``, then delete it; a legacy file is
    left alone unless ``log`` has its session. Raises :class:`RecoveryFailed` for the first file
    that can't be read, imported or deleted, leaving it, or when the sessions can't be listed."""
    files = await parked.parked()
    owned = await _owned(log, [file for file in files if file.legacy])
    return [
        await _recover(parked, log, file)
        for file in files
        if not file.legacy or file.session_id in owned
    ]


async def _owned(log: SessionStore, legacy: list[ParkedFile]) -> set[str]:
    if not legacy:
        return set()
    try:
        return {session.id for session in await log.sessions()}
    except StoreFailed as error:
        raise RecoveryFailed(legacy[0].path, str(error)) from error


async def _recover(parked: ParkedEvents, log: SessionStore, file: ParkedFile) -> Recovered:
    try:
        envelopes = sorted(await parked.read(file), key=lambda envelope: envelope.seq)
        added = await log.append(file.session_id, envelopes) if envelopes else 0
        await parked.delete(file)
    except StoreFailed as error:
        raise RecoveryFailed(file.path, str(error)) from error
    return Recovered(file.path, added)
