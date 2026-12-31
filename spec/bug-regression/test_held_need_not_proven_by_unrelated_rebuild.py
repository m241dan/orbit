import asyncio
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from orbit.agent.application.habitat_waits import HabitatWaits, WaitParts
from orbit.agent.domain.habitat_waits import HabitatNeed, NeedProven
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.execution import ignore_change

NEED = HabitatNeed(("protoc",), "It compiles .proto files.")

HELD_AT = replace(
    start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ()),
    state="proven",
    slice_digest="sha256:old-slice",
    proven_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
)
PROVEN_BY_ANOTHER_LANDING = replace(
    HELD_AT,
    slice_digest="sha256:other-landing-slice",
    proven_at=datetime(2026, 12, 31, 9, 0, tzinfo=UTC),
)


@dataclass
class Habitat:
    record: HabitatRecord = HELD_AT
    ended: asyncio.Event = field(default_factory=asyncio.Event)

    def read(self) -> HabitatRecord:
        return self.record

    async def changed(self) -> None:
        return None

    async def ask(self, need: str) -> None:
        return None

    async def ask_anew(self, need: str) -> str | None:
        return "2"

    async def write(self, task_id: str, root: str) -> tuple[str, ...]:
        return ()

    async def end(self, task_id: str) -> str:
        await self.ended.wait()
        return "blocked: no protoc yet"

    def waits(self) -> HabitatWaits:
        return HabitatWaits(
            WaitParts(
                self.read,
                ignore_change,
                self.changed,
                self.ask,
                self.write,
                self.ask_anew,
                self.end,
            )
        )


async def test_a_held_need_isnt_proven_by_a_rebuild_while_its_builder_still_works() -> None:
    habitat = Habitat()
    waits = habitat.waits()

    async with waits.hold("1", NEED) as held:
        habitat.record = PROVEN_BY_ANOTHER_LANDING
        await waits.see(PROVEN_BY_ANOTHER_LANDING)
        ending = asyncio.create_task(held.end())
        for _ in range(20):
            await asyncio.sleep(0)
        settled = ending.result() if ending.done() else None
        ending.cancel()

    assert not isinstance(settled, NeedProven), settled
