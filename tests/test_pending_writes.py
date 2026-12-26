import asyncio

import pytest

from orbit.execution.pending import PendingWrites

BOUND = 5


async def test_a_reader_of_a_key_no_write_names_goes_on_at_once() -> None:
    writes = PendingWrites[str]()
    with writes.open() as name:
        name("5")
        async with asyncio.timeout(BOUND):
            await writes.wait_for(("6",))


async def test_a_reader_of_a_named_key_waits_until_the_write_closes() -> None:
    writes = PendingWrites[str]()
    with writes.open() as name:
        name("5")
        reader = asyncio.create_task(writes.wait_for(("6", "5")))
        await asyncio.sleep(0)
        assert not reader.done()
    async with asyncio.timeout(BOUND):
        await reader


async def test_a_write_that_fails_lets_its_readers_on_and_forgets_its_keys() -> None:
    writes = PendingWrites[str]()
    with pytest.raises(RuntimeError), writes.open() as name:
        name("5")
        reader = asyncio.create_task(writes.wait_for(("5",)))
        await asyncio.sleep(0)
        raise RuntimeError("store failed")
    async with asyncio.timeout(BOUND):
        await reader
        await writes.wait_for(("5",))


async def test_closing_one_write_leaves_another_writes_keys_pending() -> None:
    writes = PendingWrites[str]()
    with writes.open() as later:
        later("7")
        with writes.open() as name:
            name("5")
        reader = asyncio.create_task(writes.wait_for(("7",)))
        await asyncio.sleep(0)
        assert not reader.done()
    async with asyncio.timeout(BOUND):
        await reader
