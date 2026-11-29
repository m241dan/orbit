"""Starting a running batch's name again on a control plane: the batch runner starts what the
update adds, as many at once as its new ``parallel``, and a repository in a stage finishes the
text it was sent, taking the new text at its next stage."""

import asyncio

from orbit.agent.domain.batch_file import PathFacts
from orbit.headless.batch_progress import tell_start_outcome, word_accepted
from orbit.protocol import AddWorkspace
from orbit.protocol.batches import BatchSpec, BatchSummary, StageSpec
from tests.batch_fakes import STAGES
from tests.batch_runner_fakes import AgentSource, Running


def spec(*repos: str, parallel: int = 4, stages: tuple[StageSpec, ...] = STAGES) -> BatchSpec:
    """The batch ``bug-sweep`` over ``repos``, ``parallel`` at once, in ``stages``."""
    return BatchSpec(name="bug-sweep", repos=repos, parallel=parallel, stages=stages)


def states(batch: BatchSummary) -> list[str]:
    return [progress.state for progress in batch.repos]


def repos(batch: BatchSummary) -> list[str]:
    return [progress.repo for progress in batch.repos]


def message(stage: StageSpec) -> str:
    """What the planner is given for ``stage``."""
    return f"{stage.goal}\n\nDefinition of done: {stage.done}"


class HeldFactsSource(AgentSource):
    """An :class:`AgentSource` whose read of what's at ``held`` sets ``reading`` and waits for
    ``release``."""

    def __init__(self, held: str) -> None:
        super().__init__()
        self.held = held
        self.reading = asyncio.Event()
        self.release = asyncio.Event()

    async def read_path_facts(self, path: str) -> PathFacts:
        if path == self.held:
            self.reading.set()
            await self.release.wait()
        return await super().read_path_facts(path)


async def _launched(source: AgentSource, workspace_id: str, count: int = 1) -> None:
    """Wait until the planner of ``workspace_id`` was launched ``count`` times."""
    while len(source.launchers[workspace_id].launches) < count:
        await asyncio.sleep(0.01)  # fixed wait: polls the launcher, which tells no one.


async def test_a_running_repository_finishes_its_stage_text_and_takes_the_new_next_one() -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(_launched(source, "one"), 5)
    first = STAGES[0].model_copy(update={"goal": "Survey it again."})
    second = STAGES[1].model_copy(update={"goal": "Find every bug."})

    await running.start(spec("/src/one", stages=(first, second)))
    await running.until(lambda batch: batch.spec.stages == (first, second))
    await running.end_auto("one")
    await running.until(lambda batch: batch.repos[0].stage == 1)
    await asyncio.wait_for(_launched(source, "one", 2), 5)
    await running.close()

    launches = source.launchers["one"].launches
    assert message(STAGES[0]) in launches[0].prompt
    assert message(second) in launches[1].prompt


async def test_an_entry_added_runs_and_a_larger_parallel_starts_more_at_once() -> None:
    running = Running(AgentSource())
    await running.begin()
    await running.start(spec("/src/one", "/src/two", parallel=1))
    await running.until(lambda batch: states(batch) == ["running", "queued"])

    await running.start(spec("/src/one", "/src/two", "/src/three", parallel=3))
    batch = await running.until(lambda batch: states(batch) == ["running"] * 3)
    await running.close()

    assert [progress.repo for progress in batch.repos] == ["/src/one", "/src/two", "/src/three"]


async def test_a_repository_mid_start_is_kept_by_an_update_that_omits_it() -> None:
    running = Running(AgentSource())
    await running.begin()
    held = running.hold_after(AddWorkspace)
    await running.start(spec("/src/one"))
    before = await running.until(lambda batch: states(batch) == ["queued"])
    await asyncio.wait_for(held.sent.wait(), 5)
    update = spec("/src/two")

    await running.start(update)
    after = await running.until(lambda batch: "/src/two" in repos(batch))
    held.release.set()
    await running.close()

    assert [(each.repo, each.state) for each in after.repos] == [
        ("/src/one", "queued"),
        ("/src/two", "queued"),
    ]
    outcome = tell_start_outcome(before, after, update)
    assert word_accepted(update, outcome) == (
        "Updated batch bug-sweep: 1 added, 0 dropped, 1 kept though removed (already started)."
    )


async def test_a_repository_launched_while_an_update_reads_its_paths_is_kept() -> None:
    source = HeldFactsSource("/src/three")
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one", "/src/two", parallel=1, stages=STAGES[:1]))
    await running.until(lambda batch: states(batch) == ["running", "queued"])
    await asyncio.wait_for(_launched(source, "one"), 5)
    held = running.hold_after(AddWorkspace)

    update = asyncio.create_task(
        running.start(spec("/src/one", "/src/three", parallel=1, stages=STAGES[:1]))
    )
    await asyncio.wait_for(source.reading.wait(), 5)
    await running.end_auto("one")
    await asyncio.wait_for(held.sent.wait(), 5)
    source.release.set()
    await asyncio.wait_for(update, 5)
    after = await running.until(lambda batch: "/src/three" in repos(batch))
    held.release.set()
    await running.close()

    assert repos(after) == ["/src/one", "/src/two", "/src/three"]
