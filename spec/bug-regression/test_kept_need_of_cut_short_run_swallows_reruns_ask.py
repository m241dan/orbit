from dataclasses import dataclass, field

from orbit.agent.application.habitat_waits import HabitatWaits, WaitParts
from orbit.agent.domain.habitat_waits import HabitatNeed, HabitatWait
from orbit.execution import ignore_change

HELD_NEED = HabitatNeed(("protoc",), "It compiles .proto files.")
RERUN_NEED = HabitatNeed(("cmake",), "It builds the C++ code.")


@dataclass
class Builder:
    asked: list[str] = field(default_factory=list)

    async def changed(self) -> None:
        return None

    async def ask(self, need: str) -> None:
        self.asked.append(need)

    async def ask_anew(self, need: str) -> str | None:
        return "2"

    async def write(self, task_id: str, root: str) -> tuple[str, ...]:
        return ("Dockerfile",)

    async def end(self, task_id: str) -> str:
        return "blocked"

    def waits(self) -> HabitatWaits:
        return HabitatWaits(
            WaitParts(
                ignore_change,
                ignore_change,
                self.changed,
                self.ask,
                self.write,
                self.ask_anew,
                self.end,
            )
        )


async def test_a_cut_short_runs_kept_need_doesnt_swallow_its_reruns_ask() -> None:
    builder = Builder()
    waits = builder.waits()
    async with waits.hold("1", HELD_NEED) as held:
        await held.keep()
    await waits.see_recipe("1")
    rerunning = waits.wait

    await waits.ask("1", RERUN_NEED)

    assert rerunning is not None and rerunning.state == "rerunning"
    assert waits.wait == HabitatWait("1", RERUN_NEED.needs, 2)
    assert waits.needs == RERUN_NEED.needs
