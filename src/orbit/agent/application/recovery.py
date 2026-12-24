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
    """Import every fallback file ``parked`` finds into ``log``, then delete it. Raises
    :class:`RecoveryFailed` for the first file that can't be read, imported or deleted, leaving
    it."""
    return [await _recover(parked, log, file) for file in await parked.parked()]


async def _recover(parked: ParkedEvents, log: SessionStore, file: ParkedFile) -> Recovered:
    try:
        envelopes = sorted(await parked.read(file), key=lambda envelope: envelope.seq)
        added = await log.append(file.session_id, envelopes) if envelopes else 0
        await parked.delete(file)
    except StoreFailed as error:
        raise RecoveryFailed(file.path, str(error)) from error
    return Recovered(file.path, added)
