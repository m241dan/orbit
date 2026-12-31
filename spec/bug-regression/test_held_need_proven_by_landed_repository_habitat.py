import asyncio
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from orbit.agent.application.habitat_waits import HabitatWaits, WaitParts
from orbit.agent.domain.habitat_waits import HabitatNeed, NeedRefused
from orbit.agent.domain.habitats import HabitatRecord
from orbit.execution import ignore_change

NEED = HabitatNeed(("protoc",), "It compiles .proto files.")

BROKEN = HabitatRecord(
    workspace_id="w1",
    source="repository",
    dockerfile_path="Dockerfile",
    target=None,
    base_digest="sha256:base",
    habitat_digest="sha256:old",
    slice_digest="sha256:old-slice",
    inputs={},
    verify=(),
    allowed_hosts=(),
    state="broken",
    built_at_commit="0123abcd",
    proven_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
    last_failure="the rebuild failed",
)

PROVEN_WITH_PROTOC = replace(
    BROKEN,
    habitat_digest="sha256:new",
    slice_digest="sha256:new-slice",
    state="proven",
    built_at_commit="4567cdef",
    proven_at=datetime(2026, 12, 31, 9, 0, tzinfo=UTC),
    last_failure=None,
)


@dataclass
class Habitat:
    record: HabitatRecord = BROKEN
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
        return "Done: the habitat is fixed and has protoc."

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


async def test_a_held_need_whose_builder_landed_the_repository_habitat_is_not_refused() -> None:
    habitat = Habitat()
    waits = habitat.waits()

    async with waits.hold("1", NEED) as held:
        habitat.record = PROVEN_WITH_PROTOC
        await waits.see(PROVEN_WITH_PROTOC)
        habitat.ended.set()
        ending = await asyncio.wait_for(held.end(), timeout=5)

    assert not isinstance(ending, NeedRefused), ending
