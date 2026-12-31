import asyncio
import subprocess
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.habitat_rebuilds import HabitatRebuilds, RebuildParts
from orbit.agent.application.landing import (
    Lander,
    LandingRead,
    LandingRefusals,
    RecheckHold,
    Rechecks,
)
from orbit.agent.application.ports import CoderTree
from orbit.agent.domain.habitats import HabitatOrigin, ProvenBuild, prove, start_habitat
from orbit.agent.domain.merge_holds import Beneath
from orbit.agent.external.git_tree import GitCoderTree
from orbit.execution import ignore_awaited, ignore_change

FILES = 20_000
CHANGED = 5
DIRECTORIES = 200
INPUTS = ("Dockerfile", "uv.lock")
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def _run_git(root: Path, *args: str, feed: str | None = None) -> str:
    result = subprocess.run(
        ["git", *args], cwd=root, input=feed, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def _commit(root: Path, entries: Sequence[str], parents: Sequence[str]) -> str:
    _run_git(root, "update-index", "--index-info", feed="".join(f"{line}\n" for line in entries))
    tree = _run_git(root, "write-tree")
    parent_args = [arg for parent in parents for arg in ("-p", parent)]
    commit = _run_git(root, "commit-tree", tree, *parent_args, "-m", "Commit")
    _run_git(root, "update-ref", "refs/heads/main", commit)
    return commit


def _make_repository(root: Path) -> tuple[str, str]:
    _run_git(root, "init", "-q", "-b", "main")
    _run_git(root, "config", "user.name", "Bench")
    _run_git(root, "config", "user.email", "bench@example.com")
    blob = _run_git(root, "hash-object", "-w", "--stdin", feed="text\n")
    changed_blob = _run_git(root, "hash-object", "-w", "--stdin", feed="changed\n")
    sources = [f"src/package_{n % DIRECTORIES}/module_{n}.py" for n in range(FILES - len(INPUTS))]
    before = _commit(root, [f"100644 {blob}\t{path}" for path in (*INPUTS, *sources)], ())
    landed = [f"100644 {changed_blob}\t{path}" for path in sources[:CHANGED]]
    return before, _commit(root, landed, (before,))


class _LandedTree(GitCoderTree):
    head = GitCoderTree.base_commit


class _NoStore:
    async def save_habitat(self, record: object) -> None: ...


_STORE: Any = _NoStore()
_UNTOUCHED: Any = object()


async def _make_rebuilds(
    tree: CoderTree, built_at: str
) -> tuple[HabitatRebuilds, HabitatDetection]:
    detection = HabitatDetection(DetectionParts("w1", None, tree, _STORE, ignore_awaited))
    record = start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ())
    inputs = {path: "proven" for path in INPUTS}
    await detection.change(
        prove(record, ProvenBuild("habitat", "slice", built_at, inputs, ()), NOW)
    )
    site = BuilderSite(
        _UNTOUCHED,
        "tools",
        _UNTOUCHED,
        "/mirror",
        tree,
        _UNTOUCHED,
        _UNTOUCHED,
    )
    parts = BuilderParts("w1", site, detection, None, tuple, _STORE, ignore_change, lambda: NOW)
    return HabitatRebuilds(
        RebuildParts(detection, HabitatBuilder(parts), tree, None, recipes=None)
    ), detection


@asynccontextmanager
async def _enter_no_binds(checkout: str, beneath: Beneath) -> AsyncIterator[RecheckHold]:
    yield RecheckHold((), ())


def _make_refusals(rebuilds: HabitatRebuilds) -> LandingRefusals:
    async def refuse(change: LandingRead) -> str | None:
        return await rebuilds.refuse_changes(change, ())

    return LandingRefusals(refuse, None, "guarded")


async def _check_landing(lander: Lander, rebuilds: HabitatRebuilds, before: str) -> None:
    assert await lander._refuse_landing(before) is None
    await rebuilds.check(before)


def test_checking_a_landing_in_a_large_repository(
    benchmark: BenchmarkFixture, tmp_path: Path
) -> None:
    before, _ = _make_repository(tmp_path)
    tree = cast(CoderTree, _LandedTree(str(tmp_path)))
    rebuilds, detection = asyncio.run(_make_rebuilds(tree, before))
    lander = Lander(
        tree,
        Rechecks(None, _enter_no_binds, ignore_change),
        ignore_awaited,
        _make_refusals(rebuilds),
    )

    benchmark(lambda: asyncio.run(_check_landing(lander, rebuilds, before)))

    assert detection.record is not None
    assert detection.record.state == "proven"
