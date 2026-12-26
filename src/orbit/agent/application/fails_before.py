from collections.abc import Callable, Sequence
from dataclasses import dataclass

from orbit.agent.application.ports import (
    ChangedPaths,
    CoderTree,
    OpenTreeFiles,
    Publish,
    TreeFailed,
    TreeFiles,
)
from orbit.agent.application.proof_runs import ProofRuns
from orbit.agent.domain.checks import TestPathEntry
from orbit.agent.domain.fails_before import (
    FAILS_BEFORE_STEP,
    NO_SKIPS_NOTED,
    TestRun,
    build_test_step,
    choose_missing_test,
    find_fails_before_refusal,
    list_new_tests,
    take_skip,
    word_fails_before_unrun,
)
from orbit.agent.domain.proofs import StoredProof, find_spec_candidates, find_spec_folder
from orbit.agent.domain.proving import ImagesRefused, RunsUnstarted, SetupFailed
from orbit.agent.domain.step_images import StepImage
from orbit.agent.domain.trees import GitFailed, NotTaken
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import Notice
from orbit.tracing import current_span
from orbit.tracing.names import SpanEventName

FAILS_BEFORE_PREFIX = "fails-before-"

ADDED_UNLISTED = "git couldn't list the files the work added, to run its new tests before it"

Failure = tuple[VerificationStep, str]


@dataclass(frozen=True)
class FailsBeforeSite:
    """The new tests run through ``runs``, at the commit the work in ``tree`` sits on, with the
    files ``test_paths`` names now, outside the spec folder ``spec_folder`` as configured; the
    work is read through ``changed_paths`` and ``open_tree_files``, and a skip is noted at
    ``publish``."""

    tree: CoderTree
    runs: ProofRuns
    changed_paths: ChangedPaths
    open_tree_files: OpenTreeFiles
    test_paths: Callable[[], tuple[TestPathEntry, ...]]
    spec_folder: str | None
    publish: Publish


def name_fails_before_checkout(task_id: str) -> str:
    return f"{FAILS_BEFORE_PREFIX}{task_id}"


class FailsBefore:
    """A fix's own new tests, alone, run in a fresh checkout at the commit its work sits on, the
    code before the fix, where each must fail on an assertion. Without ``test_paths`` the check is
    skipped, noted once per task; when the runs can't start, it's skipped, noted each time."""

    def __init__(self, site: FailsBeforeSite) -> None:
        self._site = site
        self._noted = NO_SKIPS_NOTED

    async def check(
        self, task_id: str, root: str, after: str, proofs: Sequence[StoredProof], image: StepImage
    ) -> Failure | None:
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
        commit = await self._site.tree.find_work_base()
        files = self._site.open_tree_files(root)
        runs = await self._list_runs(files, root, (commit, after), entries)
        if not runs:
            missing = choose_missing_test({stored.proof.kind for stored in proofs})
            return None if missing is None else (FAILS_BEFORE_STEP, missing)
        tests = await _read_tests(files, after, runs)
        return await self._run(image, (task_id, commit), tests, runs)

    async def _note_skip(self, task_id: str) -> None:
        noting = take_skip(self._noted, task_id)
        self._noted = noting.noted
        if noting.notice is not None:
            await self._site.publish(Notice(message=noting.notice))

    async def _note_unrun(self, unstarted: RunsUnstarted) -> None:
        notice = word_fails_before_unrun(unstarted)
        current_span().event(SpanEventName.FAILS_BEFORE_UNRUN, {"error": notice})
        await self._site.publish(Notice(message=notice))

    async def _list_runs(
        self,
        files: TreeFiles,
        root: str,
        trees: tuple[str, str],
        entries: tuple[TestPathEntry, ...],
    ) -> tuple[TestRun, ...]:
        commit, after = trees
        changed = await self._site.changed_paths(root, commit, after)
        if isinstance(changed, GitFailed | NotTaken):
            raise TreeFailed(ADDED_UNLISTED)
        before = await files.find_tracked(commit, changed)
        now = await files.find_tracked(after, changed)
        added = [path for path in changed if path in now and path not in before]
        listed = await files.list_tracked_under(
            commit, find_spec_candidates(self._site.spec_folder)
        )
        return list_new_tests(added, entries, find_spec_folder(listed, self._site.spec_folder))

    async def _run(
        self,
        image: StepImage,
        at: tuple[str, str],
        tests: dict[str, str],
        runs: tuple[TestRun, ...],
    ) -> Failure | None:
        task_id, commit = at
        steps = tuple(build_test_step(run) for run in runs)
        checkout = (name_fails_before_checkout(task_id), commit)
        ran = await self._site.runs.run_held(image, checkout, tests, steps)
        if isinstance(ran, ImagesRefused | SetupFailed):
            await self._note_unrun(ran)
            return None
        refused = find_fails_before_refusal(runs, ran.outcomes)
        return None if refused is None else (FAILS_BEFORE_STEP, refused)


async def _read_tests(files: TreeFiles, after: str, runs: tuple[TestRun, ...]) -> dict[str, str]:
    return dict(await files.read_blobs(after, [path for run in runs for path in run.files]))
