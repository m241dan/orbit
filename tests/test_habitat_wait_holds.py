import asyncio
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from orbit.agent.application.habitat_waits import HabitatWaits, WaitParts
from orbit.agent.domain.habitat_waits import (
    BuilderDone,
    BuilderEnding,
    BuilderFailed,
    HabitatNeed,
    HabitatWait,
    NeedPaused,
    NeedProven,
    NeedRefused,
    word_asked_again,
)
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.protocol import Event, Notice

NEED = HabitatNeed(("protoc",), "It compiles .proto files.")
OTHER_NEED = HabitatNeed(("cmake",), "It builds the C++ code.")
REBASE_NEED = HabitatNeed(("the recipe rebased",), "The base's recipe moved.", "the recipe")

BROKEN = replace(
    start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ()),
    state="broken",
    slice_digest="sha256:old-slice",
    proven_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
    last_failure="the rebuild failed",
)
PROVEN_ANEW = replace(
    BROKEN,
    state="proven",
    slice_digest="sha256:new-slice",
    proven_at=datetime(2026, 12, 31, 9, 0, tzinfo=UTC),
    last_failure=None,
)

BLOCKED = BuilderFailed("blocked")


@dataclass
class Builder:
    """The parts of a wait for the habitat, noting each builder asked and each change, the
    builder's task ``builder`` ending once :attr:`ended` is set, as :attr:`ending`."""

    builder: str | None = "2"
    asked: list[str] = field(default_factory=list)
    anew: list[str] = field(default_factory=list)
    changes: int = 0
    written: list[tuple[str, str]] = field(default_factory=list)
    recipe: tuple[str, ...] = ("Dockerfile",)
    ended: asyncio.Event = field(default_factory=asyncio.Event)
    ending: BuilderEnding = BLOCKED
    habitat: HabitatRecord | None = None
    notices: list[Notice] = field(default_factory=list)

    def record(self) -> HabitatRecord | None:
        return self.habitat

    async def changed(self) -> None:
        self.changes += 1

    def post(self, event: Event) -> None:
        if isinstance(event, Notice):
            self.notices.append(event)

    async def ask(self, need: str) -> None:
        self.asked.append(need)

    async def ask_anew(self, need: str) -> str | None:
        self.anew.append(need)
        return self.builder

    async def write(self, task_id: str, root: str) -> tuple[str, ...]:
        self.written.append((task_id, root))
        return self.recipe

    async def end(self, task_id: str) -> BuilderEnding:
        await self.ended.wait()
        return self.ending

    def waits(self) -> HabitatWaits:
        return HabitatWaits(
            WaitParts(
                self.record,
                self.post,
                self.changed,
                self.ask,
                self.write,
                self.ask_anew,
                self.end,
            )
        )


async def test_a_held_need_is_the_wait_kept_while_the_run_isnt_paused() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED):
        held = (waits.wait, waits.needs, waits.asking)

    assert held == (HabitatWait("1", ("protoc",), 1), None, "asking")
    assert (waits.wait, waits.asking, builder.changes) == (None, "not_asking", 2)
    assert len(builder.anew) == 1 and builder.asked == []


async def test_a_held_need_ends_with_its_first_ending_only() -> None:
    waits = Builder().waits()

    async with waits.hold("1", NEED) as held:
        waits.pause_held()
        await waits.see_recipe("1")

        assert await held.end() == NeedPaused()


async def test_a_recipe_proven_for_the_held_task_ends_it_proven() -> None:
    waits = Builder().waits()

    async with waits.hold("1", NEED) as held:
        await waits.see_recipe("9")
        await waits.see_recipe("1")

        assert await held.end() == NeedProven()


async def test_the_forge_smiths_task_ending_ends_it_with_its_reason() -> None:
    builder = Builder()
    builder.ended.set()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        assert await held.end() == NeedRefused("blocked")


async def test_without_a_forge_smith_a_held_need_pauses_at_once() -> None:
    waits = Builder(builder=None).waits()

    async with waits.hold("1", NEED) as held:
        assert await held.end() == NeedPaused()


async def test_a_kept_need_is_the_runs_pause_and_the_lanes_ask_doesnt_ask_again() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        await held.keep()
    await waits.ask("1", NEED)

    assert waits.wait == HabitatWait("1", ("protoc",), 1)
    assert waits.needs == ("protoc",)
    assert (len(builder.anew), builder.asked) == (1, [])


async def test_a_kept_needs_rerun_asking_a_rebase_asks_the_builder_again() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        await held.keep()
    await waits.see_recipe("1")
    await waits.ask("1", REBASE_NEED)

    assert waits.wait == HabitatWait("1", REBASE_NEED.needs, 2)
    assert len(builder.asked) == 1


async def test_a_kept_needs_rerun_asking_a_tool_tells_the_owner_it_asked_again() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        await held.keep()
    await waits.see_recipe("1")
    await waits.ask("1", OTHER_NEED)

    assert waits.wait == HabitatWait("1", OTHER_NEED.needs, 2)
    assert [notice.message for notice in builder.notices] == [
        word_asked_again("1", OTHER_NEED.needs)
    ]


async def test_a_kept_needs_rerun_for_its_recipe_lets_the_same_need_ask_again() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        await held.keep()
    await waits.see_recipe("1")
    await waits.ask("1", NEED)

    assert waits.wait == HabitatWait("1", NEED.needs, 2)
    assert len(builder.notices) == 1


async def test_a_kept_needs_rerun_on_a_habitat_proven_anew_lets_the_same_need_ask_again() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        await held.keep()
    await waits.see(PROVEN_ANEW)
    await waits.ask("1", NEED)

    assert waits.wait == HabitatWait("1", NEED.needs, 2)
    assert len(builder.notices) == 1


async def test_a_kept_need_lets_an_ask_for_another_need_ask() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        await held.keep()
    await waits.ask("1", OTHER_NEED)

    assert waits.wait == HabitatWait("1", OTHER_NEED.needs, 2)
    assert len(builder.notices) == 1


async def test_a_kept_need_settled_or_cancelled_lets_the_next_ask_ask_again() -> None:
    builder = Builder()
    waits = builder.waits()

    for let_go in (waits.settle, waits.cancel):
        async with waits.hold("1", NEED) as held:
            await held.keep()
        await let_go("1")
        await waits.ask("1", NEED)
        await waits.settle("1")

    assert (len(builder.anew), len(builder.asked), waits.wait) == (2, 2, None)


async def test_a_restored_wait_forgets_the_kept_need() -> None:
    builder = Builder()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        await held.keep()
    waits.restore(None)
    await waits.ask("1", NEED)

    assert len(builder.asked) == 1


async def test_the_forge_smiths_copy_gets_the_held_tasks_recipe_only_while_held() -> None:
    builder = Builder()
    waits = builder.waits()

    await waits.prepare_builder_copy("/copy-1")
    async with waits.hold("1", NEED) as held:
        await waits.prepare_builder_copy("/copy-2")
        assert await held.write_recipe("/work") == ("Dockerfile",)

    assert builder.written == [("1", "/copy-2"), ("1", "/work")]


async def test_a_tree_readied_for_the_waiting_task_gets_its_recipe_only_while_armed() -> None:
    builder = Builder()
    waits = builder.waits()
    await waits.ask("1", NEED)

    assert await waits.prepare_tree("/work") is None
    with waits.arm_tree("1"):
        assert await waits.prepare_tree("/work") == "1"
    assert await waits.prepare_tree("/work") is None

    assert builder.written == [("1", "/work")]


async def test_a_tree_readied_for_a_waiting_task_with_no_recipe_kept_names_none() -> None:
    builder = Builder(recipe=())
    waits = builder.waits()
    await waits.ask("1", NEED)

    with waits.arm_tree("1"):
        assert await waits.prepare_tree("/work") is None

    assert builder.written == [("1", "/work")]


async def test_a_tree_readied_for_a_task_that_isnt_waiting_gets_no_recipe() -> None:
    builder = Builder()
    waits = builder.waits()
    await waits.ask("1", NEED)

    with waits.arm_tree("2"):
        assert await waits.prepare_tree("/work") is None

    assert builder.written == []


async def test_a_habitat_proven_anew_while_a_need_is_held_ends_it_proven() -> None:
    builder = Builder(habitat=BROKEN, ending=BuilderDone())
    builder.ended.set()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        builder.habitat = PROVEN_ANEW
        await waits.see(PROVEN_ANEW)

        assert await held.end() == NeedProven()


async def test_a_recheck_finding_the_habitat_proven_anew_ends_a_held_need_proven() -> None:
    builder = Builder(habitat=replace(BROKEN, state="stale"), ending=BuilderDone())
    builder.ended.set()
    waits = builder.waits()

    async with waits.hold("1", NEED) as held:
        builder.habitat = PROVEN_ANEW
        await waits.recheck()

        assert await held.end() == NeedProven()
