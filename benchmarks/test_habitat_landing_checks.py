"""How long a coder's landing takes to check its habitat in a large repository.

Run with ``uv run pytest benchmarks -n 0 --benchmark-only``: in a real git repository tracking
``FILES`` files, a landing changes ``CHANGED`` source files and none of the habitat's inputs;
the benchmark times the landing's refusal check, which asks git of the Dockerfiles, the config
and the files changed, and the rebuild check that follows it, which needs no listing of the
tree, so both take time in proportion to the change rather than to the repository.
"""

import asyncio
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.habitat_rebuilds import HabitatRebuilds, RebuildParts
from orbit.agent.application.landing import Lander
from orbit.agent.domain.habitats import HabitatOrigin, ProvenBuild, prove, start_habitat
from orbit.agent.external.git_tree import GitCoderTree
from orbit.protocol import Event

FILES = 20_000
CHANGED = 5
DIRECTORIES = 200
INPUTS = ("Dockerfile", "uv.lock")
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def _git(root: Path, *args: str, feed: str | None = None) -> str:
    """What git prints running ``args`` in ``root``, reading ``feed``, stripped."""
    result = subprocess.run(
        ["git", *args], cwd=root, input=feed, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def _commit(root: Path, entries: Sequence[str], parents: Sequence[str]) -> str:
    """A commit of the index ``entries``, ``git update-index --index-info`` lines, over
    ``parents``, made the tip of ``main``."""
    _git(root, "update-index", "--index-info", feed="".join(f"{line}\n" for line in entries))
    tree = _git(root, "write-tree")
    parent_args = [arg for parent in parents for arg in ("-p", parent)]
    commit = _git(root, "commit-tree", tree, *parent_args, "-m", "Commit")
    _git(root, "update-ref", "refs/heads/main", commit)
    return commit


def _repository(root: Path) -> tuple[str, str]:
    """``root`` made a repository tracking ``FILES`` files, the habitat's inputs among them,
    and the commits before and after a landing that changed ``CHANGED`` of its sources."""
    _git(root, "init", "-q", "-b", "main")
    blob = _git(root, "hash-object", "-w", "--stdin", feed="text\n")
    changed_blob = _git(root, "hash-object", "-w", "--stdin", feed="changed\n")
    sources = [f"src/package_{n % DIRECTORIES}/module_{n}.py" for n in range(FILES - len(INPUTS))]
    before = _commit(root, [f"100644 {blob}\t{path}" for path in (*INPUTS, *sources)], ())
    landed = [f"100644 {changed_blob}\t{path}" for path in sources[:CHANGED]]
    return before, _commit(root, landed, (before,))


class _LandedTree(GitCoderTree):
    """A git tree whose coder's head is the base's, as once its landing reached it."""

    async def head(self) -> str:
        return await self.base_commit()


def _unused(*args: Any) -> None:
    """Stands in for the builder's runtime, checkouts and steps, which no landing here, as it
    changes no input, ever reaches."""


class _NoStore:
    """A store keeping nothing: the habitat's record is only saved here, never read back."""

    async def save_habitat(self, record: object) -> None:
        """Keeps nothing."""


_STORE: Any = _NoStore()


async def _ignored(event: Event) -> None:
    """Drops ``event``: nothing here reads what's published."""


async def _rebuilds(tree: GitCoderTree, built_at: str) -> tuple[HabitatRebuilds, HabitatDetection]:
    """The rebuilds of a habitat built from the root ``Dockerfile``, proven at ``built_at``, and
    the detection owning its record."""
    detection = HabitatDetection(DetectionParts("w1", None, tree, _STORE, _ignored))
    record = start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ())
    inputs = {path: "proven" for path in INPUTS}
    await detection.change(
        prove(record, ProvenBuild("habitat", "slice", built_at, inputs, ()), NOW)
    )
    site = BuilderSite(_unused, "tools", _unused, "/mirror", tree, _unused, _unused)
    parts = BuilderParts("w1", site, detection, None, tuple, _STORE, _unused, lambda: NOW)
    return HabitatRebuilds(RebuildParts(detection, HabitatBuilder(parts), tree, None)), detection


async def _check_landing(lander: Lander, rebuilds: HabitatRebuilds, before: str) -> None:
    """Check a landing from ``before`` as the work lane does: its refusal, then its rebuild."""
    assert await lander._find_refusal(before) is None
    await rebuilds.check(before)


def test_checking_a_landing_in_a_large_repository(
    benchmark: BenchmarkFixture, tmp_path: Path
) -> None:
    before, _ = _repository(tmp_path)
    tree = _LandedTree(str(tmp_path))
    rebuilds, detection = asyncio.run(_rebuilds(tree, before))
    lander = Lander(tree, None, _ignored, rebuilds.refuse_changes)

    benchmark(lambda: asyncio.run(_check_landing(lander, rebuilds, before)))

    # Its inputs' recorded blob ids are made up, so a listing would have marked it stale.
    assert detection.record is not None
    assert detection.record.state == "proven"
