import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

import pytest

from orbit.agent.application.habitat_waits import HabitatWaits, WaitParts
from orbit.agent.domain.habitat_waits import (
    BUILDER_DONE_UNPROVEN,
    BuilderDone,
    BuilderEnding,
    BuilderFailed,
    HabitatNeed,
    NeedEnding,
    NeedProven,
    NeedRefused,
    word_builder_ending,
)
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.execution import ignore_awaited, ignore_change

NEED = HabitatNeed(("protoc",), "It compiles .proto files.")

HELD_PROVEN = replace(
    start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ()),
    state="proven",
    slice_digest="sha256:old-slice",
    proven_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
)
REPROVEN = replace(HELD_PROVEN, proven_at=datetime(2026, 12, 31, 9, 0, tzinfo=UTC))
PROVEN_ANEW = replace(REPROVEN, slice_digest="sha256:new-slice")

DONE = BuilderDone()


@dataclass
class Builder:
    """The parts of a wait for the habitat whose forge smith's task ends once :attr:`ended` is
    set, as :attr:`ending`."""

    habitat: HabitatRecord = HELD_PROVEN
    ending: BuilderEnding = DONE
    ended: asyncio.Event = field(default_factory=asyncio.Event)

    def record(self) -> HabitatRecord:
        return self.habitat

    async def ask_anew(self, need: str) -> str | None:
        return "2"

    async def write(self, task_id: str, root: str) -> tuple[str, ...]:
        return ()

    async def end(self, task_id: str) -> BuilderEnding:
        await self.ended.wait()
        return self.ending

    def waits(self) -> HabitatWaits:
        return HabitatWaits(
            WaitParts(
                self.record,
                ignore_change,
                ignore_awaited,
                ignore_awaited,
                self.write,
                self.ask_anew,
                self.end,
            )
        )


async def settle_soon(end: Callable[[], Awaitable[NeedEnding]]) -> NeedEnding | None:
    ending = asyncio.ensure_future(end())
    for _ in range(20):
        await asyncio.sleep(0)
    settled = ending.result() if ending.done() else None
    ending.cancel()
    return settled


@pytest.mark.parametrize("seen", [PROVEN_ANEW, REPROVEN], ids=["new-slice", "reproven"])
async def test_a_habitat_proven_anew_while_the_builder_works_leaves_a_held_need_unsettled(
    seen: HabitatRecord,
) -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        builder.habitat = seen
        await waits.see(seen)

        assert await settle_soon(held.end) is None


async def test_a_recheck_while_the_builder_works_leaves_a_held_need_unsettled() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        builder.habitat = PROVEN_ANEW
        await waits.recheck()

        assert await settle_soon(held.end) is None


async def test_a_habitat_proven_anew_then_the_builder_ending_ends_a_held_need_proven() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        await waits.see(PROVEN_ANEW)
        ending = asyncio.create_task(held.end())
        builder.ended.set()

        assert await ending == NeedProven()


async def test_the_builder_done_with_no_habitat_proven_anew_refuses_the_held_need() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        await waits.see(HELD_PROVEN)
        ending = asyncio.create_task(held.end())
        builder.ended.set()

        assert await ending == NeedRefused(BUILDER_DONE_UNPROVEN)


@pytest.mark.parametrize(
    "failed",
    [BuilderFailed("No apk has protoc."), BuilderFailed(word_builder_ending(None))],
    ids=["failed", "removed"],
)
async def test_the_builder_failing_after_a_habitat_proven_anew_refuses_with_its_reason(
    failed: BuilderFailed,
) -> None:
    builder = Builder(ending=failed)
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        builder.habitat = PROVEN_ANEW
        await waits.see(PROVEN_ANEW)
        ending = asyncio.create_task(held.end())
        builder.ended.set()

        assert await ending == NeedRefused(failed.reason)


async def test_the_builder_done_ends_a_held_need_by_the_habitat_as_it_stands_then() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        builder.habitat = PROVEN_ANEW
        builder.ended.set()

        assert await held.end() == NeedProven()


async def test_a_habitat_proven_anew_then_broken_before_the_builder_is_done_refuses() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        await waits.see(PROVEN_ANEW)
        broken = replace(PROVEN_ANEW, state="broken", last_failure="the rebuild failed")
        builder.habitat = broken
        await waits.see(broken)
        builder.ended.set()

        assert await held.end() == NeedRefused(BUILDER_DONE_UNPROVEN)
