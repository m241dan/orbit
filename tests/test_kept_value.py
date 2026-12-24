import asyncio

from orbit.agent.application.kept_value import KeptValue
from orbit.agent.application.ports import StoreFailed
from orbit.agent.domain.storage_halt import FailedWrite
from tests.agent_fakes import FakeHalt
from tests.waiting import take_a_while


class Saves:
    """Saves values in memory, ``saved`` oldest first, each taking a while; while ``failure`` is
    set, saving fails with it."""

    def __init__(self) -> None:
        self.saved: list[int] = []
        self.saving = 0
        self.most_at_once = 0
        self.failure: str | None = None

    async def save(self, value: int) -> None:
        if self.failure is not None:
            raise StoreFailed(self.failure)
        self.saving += 1
        self.most_at_once = max(self.most_at_once, self.saving)
        await take_a_while()
        self.saving -= 1
        self.saved.append(value)


def kept_for(saves: Saves, saved: int | None = 0) -> tuple[KeptValue[int], FakeHalt]:
    halt = FakeHalt()
    kept = KeptValue(FailedWrite.REVIEW_COUNT, saves.save, halt)
    if saved is not None:
        kept.mark_saved(saved)
    return kept, halt


async def test_a_changed_value_is_saved_and_an_unchanged_one_is_not() -> None:
    saves = Saves()
    kept, _ = kept_for(saves)
    await kept.save(0)
    await kept.save(1)
    await kept.save(1)
    assert saves.saved == [1] and kept.saved == 1


async def test_nothing_is_saved_before_a_value_is_marked_saved() -> None:
    saves = Saves()
    kept, halt = kept_for(saves, saved=None)
    await kept.save(1)
    assert await kept.retry() is None
    assert saves.saved == [] and halt.failures == []


async def test_nothing_is_saved_once_forgotten_until_marked_saved_again() -> None:
    saves = Saves()
    kept, _ = kept_for(saves)
    kept.forget()
    await kept.save(1)
    kept.mark_saved(2)
    await kept.save(3)
    assert saves.saved == [3]


async def test_a_save_that_fails_halts_and_is_retried_after_resume() -> None:
    saves = Saves()
    saves.failure = "disk full"
    kept, halt = kept_for(saves)
    await kept.save(1)
    assert halt.failures == [(FailedWrite.REVIEW_COUNT, "disk full")]
    saves.failure = None

    assert await kept.retry() is None
    assert await kept.retry() is None
    assert saves.saved == [1]


async def test_a_retry_that_fails_returns_its_error() -> None:
    saves = Saves()
    saves.failure = "disk full"
    kept, halt = kept_for(saves)
    await kept.save(1)

    error = await kept.retry()
    assert isinstance(error, StoreFailed) and str(error) == "disk full"
    assert len(halt.failures) == 1


async def test_two_values_set_during_a_halt_save_only_the_last() -> None:
    saves = Saves()
    saves.failure = "disk full"
    kept, halt = kept_for(saves)
    await kept.save(1)
    saves.failure = None
    await kept.save(2)
    await kept.save(3)
    assert saves.saved == []

    assert await kept.retry() is None
    assert saves.saved == [3] and len(halt.failures) == 1


async def test_retrying_before_any_save_saves_nothing() -> None:
    saves = Saves()
    kept, _ = kept_for(saves)
    assert await kept.retry() is None
    assert saves.saved == []


async def test_concurrent_sets_are_saved_one_at_a_time_the_newest_last() -> None:
    saves = Saves()
    kept, _ = kept_for(saves)
    await asyncio.gather(kept.save(1), kept.save(2), kept.retry())
    assert saves.most_at_once == 1
    assert saves.saved == [1, 2] and kept.saved == 2
