from collections.abc import Callable, Sequence
from dataclasses import dataclass

from orbit.agent.application.ports import (
    ChangedPaths,
    CoderTree,
    OpenTreeFiles,
    Publish,
    TreeFailed,
    TreeFiles,
    WorkFiles,
)
from orbit.agent.application.proof_runs import Checkout, ProofRuns
from orbit.agent.application.spec_change import read_spec_folder
from orbit.agent.domain.checks import TestPathEntry
from orbit.agent.domain.fails_before import (
    FAILS_BEFORE_STEP,
    NO_SKIPS_NOTED,
    TestRun,
    build_test_step,
    choose_missing_test,
    list_added_paths,
    list_new_tests,
    refuse_fails_before,
    take_skip,
    word_fails_before_unstarted,
)
from orbit.agent.domain.proofs import StoredProof
from orbit.agent.domain.proving import ImagesRefused, RunsUnstarted, SetupFailed
from orbit.agent.domain.step_images import StepImage
from orbit.agent.domain.trees import ComparedTrees, GitFailed, NotTaken
from orbit.agent.domain.verification import StepFailure
from orbit.protocol import Notice
from orbit.tracing import current_span
from orbit.tracing.names import AttributeKey, SpanEventName

FAILS_BEFORE_PREFIX = "fails-before-"

WORK_HEAD = "HEAD"

ADDED_UNLISTED = "git couldn't list the files the work added, to run its new tests before it"


@dataclass(frozen=True)
class FailsBeforeSite:
    """The new tests run through ``runs``, at the commit a task's own work starts on, which
    ``work_start`` gives by the task's id, recorded as its run started, on top of any work waiting
    to merge, and moved by its landing; or else the commit the work in ``tree`` sits on, when none
    is recorded, the recorded one is no longer beneath the work's ``HEAD``, or the base has moved
    past it. The files ``test_paths`` names now count, outside the spec folder ``spec_folder`` as
    configured. The work is read through ``changed_paths`` and ``open_tree_files``, and a skip is
    noted at ``publish``."""

    tree: CoderTree
    work_start: Callable[[str], str | None]
    runs: ProofRuns
    changed_paths: ChangedPaths
    open_tree_files: OpenTreeFiles
    test_paths: Callable[[], tuple[TestPathEntry, ...]]
    spec_folder: str | None
    publish: Publish


def name_fails_before_checkout(task_id: str) -> str:
    return f"{FAILS_BEFORE_PREFIX}{task_id}"


class FailsBefore:
    """A fix's own new tests, alone, run in a fresh checkout at the commit its own work starts on,
    the code before the fix, work waiting to merge beneath it included, where each must fail on
    an assertion. Without ``test_paths`` the check is skipped, noted once per task; when the runs
    can't start, it's skipped, noted each time."""

    def __init__(self, site: FailsBeforeSite) -> None:
        self._site = site
        self._noted = NO_SKIPS_NOTED

    async def check(
        self, task_id: str, root: str, after: str, proofs: Sequence[StoredProof], image: StepImage
    ) -> StepFailure | None:
        """Why task ``task_id``, carrying ``proofs``, whose work at ``root`` Orbit wrote as the
        tree ``after``, goes back, or none, its new tests run from ``image``. The caller holds a
        check slot and the image throughout. Raises :class:`TreeFailed` when git can't read the
        work or the commit it sits on."""
        if not proofs:
            return None
        entries = self._site.test_paths()
        if not entries:
            await self._note_skip(task_id)
            return None
        files = self._site.open_tree_files(root)
        commit = await self._find_start(task_id, files)
        runs = await self._list_runs(files, root, ComparedTrees(commit, after), entries)
        if not runs:
            missing = choose_missing_test({stored.proof.kind for stored in proofs})
            return None if missing is None else StepFailure(FAILS_BEFORE_STEP, missing)
        tests = await _read_tests(files, after, runs)
        checkout = Checkout(name_fails_before_checkout(task_id), commit)
        return await self._run(image, checkout, tests, runs)

    async def _find_start(self, task_id: str, files: WorkFiles) -> str:
        start = self._site.work_start(task_id)
        if start is None or not await files.is_ancestor(start, WORK_HEAD):
            return await self._site.tree.find_work_base()
        if await files.is_ancestor(WORK_HEAD, start):
            return start
        base = await self._site.tree.find_work_base()
        return start if await files.is_ancestor(base, start) else base

    async def _note_skip(self, task_id: str) -> None:
        noting = take_skip(self._noted, task_id)
        self._noted = noting.noted
        if noting.notice is not None:
            await self._site.publish(Notice(message=noting.notice))

    async def _note_unstarted(self, unstarted: RunsUnstarted) -> None:
        notice = word_fails_before_unstarted(unstarted)
        current_span().event(SpanEventName.FAILS_BEFORE_UNRUN, {AttributeKey.ERROR_MESSAGE: notice})
        await self._site.publish(Notice(message=notice))

    async def _list_runs(
        self,
        files: TreeFiles,
        root: str,
        trees: ComparedTrees,
        entries: tuple[TestPathEntry, ...],
    ) -> tuple[TestRun, ...]:
        changed = await self._site.changed_paths(root, trees.before, trees.after)
        if isinstance(changed, GitFailed | NotTaken):
            raise TreeFailed(ADDED_UNLISTED)
        before = await files.find_tracked(trees.before, changed)
        now = await files.find_tracked(trees.after, changed)
        added = list_added_paths(changed, before, now)
        at = await read_spec_folder(files, self._site.spec_folder, trees.before)
        return list_new_tests(added, entries, at.folder)

    async def _run(
        self,
        image: StepImage,
        checkout: Checkout,
        tests: dict[str, str],
        runs: tuple[TestRun, ...],
    ) -> StepFailure | None:
        steps = tuple(build_test_step(run) for run in runs)
        ran = await self._site.runs.run_held(image, checkout, tests, steps)
        if isinstance(ran, ImagesRefused | SetupFailed):
            await self._note_unstarted(ran)
            return None
        refused = refuse_fails_before(runs, ran.outcomes)
        return None if refused is None else StepFailure(FAILS_BEFORE_STEP, refused)


async def _read_tests(files: TreeFiles, after: str, runs: tuple[TestRun, ...]) -> dict[str, str]:
    return dict(await files.read_blobs(after, [path for run in runs for path in run.files]))
