"""A habitat builder's proposals taken end to end in real repositories: checked against the
files its copy changed, built and proven from a checkout of the base on paper, landed on the base
as one commit by fast-forward, retried, broken, held for the owner, or blocked from landing."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.habitat_proposals import (
    BuilderQueue,
    HabitatProposals,
    ProposalParts,
)
from orbit.agent.application.habitat_rebuilds import HabitatRebuilds, RebuildParts
from orbit.agent.application.outcomes import Outcome
from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.habitat_proposals import HabitatProposal
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.checkout_tree import CheckoutCoderTree
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import LANDED_REF, GitCoderTree
from orbit.protocol import HABITAT_BUILDER, Event, TaskSpec, TurnEndReason
from tests.agent_fakes import ROLES, Call, FakeStore, Script, agents_for, step_outcome
from tests.git_repo import commit_file, git, init_repo
from tests.habitat_fakes import HABITAT_ID, SLICE_ID, FakeBuildRuntime, PlacedSteps

TESTS = VerificationStep("Tests", ("pytest",))
NOTES = "A wolfi base with pytest.\nPinned to the lockfile."
PROPOSAL: dict[str, Any] = {"dockerfile_path": "Containerfile", "notes": NOTES}
LANDING = "Update the habitat: A wolfi base with pytest."
WOLFI = "FROM cgr.dev/chainguard/wolfi-base\n"


async def publish_nothing(event: Event) -> None:
    """Publish ``event`` to no one."""


def post_nothing(event: Event) -> None:
    """Post ``event`` to no one."""


@dataclass
class Rig:
    """A workspace ``w1`` over the repository ``repo``, its agents' ``tree`` a checkout of its
    mirror, its habitat detected by ``detection``, built by ``builder`` through ``runtime``,
    proven by ``steps`` in checkouts ``checkouts`` makes, its proposals taken by
    ``proposals``, on the board of ``tasks``, its record kept in ``store``."""

    repo: Path
    tree: CheckoutCoderTree
    checkouts: GitCheckouts
    detection: HabitatDetection
    builder: HabitatBuilder
    proposals: HabitatProposals
    runtime: FakeBuildRuntime
    steps: PlacedSteps
    tasks: Tasks
    store: FakeStore

    @property
    def record(self) -> HabitatRecord:
        """The habitat's record."""
        record = self.detection.record
        assert record is not None
        return record

    def head(self) -> str:
        """The base branch's latest commit."""
        return git(self.repo, "rev-parse", "main")


async def make_rig(tmp_path: Path, files: dict[str, str] | None = None) -> Rig:
    """A rig over a repository at ``tmp_path`` whose first commit holds ``files``, by path,
    and a README, its habitat detected."""
    repo = init_repo(tmp_path / "repo")
    for name, text in (files or {}).items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
        git(repo, "add", name)
    commit_file(repo, "README.md", "# Project\n", "Start")
    return await open_rig(repo, tmp_path / "state", FakeStore(workspace_id="w1"), None)


async def open_rig(repo: Path, state: Path, store: FakeStore, config: HabitatConfig | None) -> Rig:
    """A rig over ``repo``, its state in ``state``, its habitat's record kept in ``store`` and
    detected with the project's ``[habitat]`` table, ``config``."""
    mirror = GitMirror(state, "w1", str(repo))
    checkouts = GitCheckouts(state, lambda _: mirror)
    tree = CheckoutCoderTree(GitCoderTree(str(repo)), mirror, checkouts, "w1")
    detection = HabitatDetection(DetectionParts("w1", config, tree, store, publish_nothing))
    await detection.detect()
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    numbered = NumberedCheckouts(checkouts, "w1")
    site = BuilderSite(RunSite(runtime), "tools", numbered, str(mirror.path), tree, steps, UNCAPPED)
    clock: Callable[[], datetime] = lambda: datetime(2026, 12, 13, tzinfo=UTC)  # noqa: E731
    builder = HabitatBuilder(
        BuilderParts("w1", site, detection, config, lambda: (TESTS,), store, post_nothing, clock)
    )
    tasks = Tasks(TaskBoard(), publish_nothing)
    parts = ProposalParts(
        "w1", detection, builder, tree, numbered, config, lambda: (TESTS,), clock, publish_nothing
    )
    proposals = HabitatProposals(parts, BuilderQueue(tasks, lambda: ROLES, lambda role: None))
    return Rig(repo, tree, checkouts, detection, builder, proposals, runtime, steps, tasks, store)


Turn = Callable[[Call, Path], Awaitable[TurnEndReason]]
"""A builder's turns, calling orbit, in its copy."""


async def run_builder(rig: Rig, turns: Turn) -> Outcome:
    """How a habitat builder's task ended, its agent playing ``turns`` in a copy of the base, a
    checkout of the mirror as a contained run's is."""
    copy = Path(await rig.checkouts.make("w1", await rig.tree.base_commit(), "copy-1"))
    task_id = rig.tasks.board.add(TaskSpec(prompt="Write the habitat.", role=HABITAT_BUILDER))

    async def script(call: Call) -> TurnEndReason:
        return await turns(call, copy)

    scripts: tuple[Script, ...] = (script,)
    agents, _ = agents_for(*scripts, tree=rig.tree)
    desk = AgentDesk(agents, publish_nothing)
    desk.take_proposal = rig.proposals.take
    try:
        return await asyncio.wait_for(
            AgentRun(task_id, rig.tasks, None, desk).run(None, str(copy)), 30
        )
    finally:
        await rig.checkouts.drop(str(copy))


def write(copy: Path, name: str, text: str) -> None:
    """Write ``text`` to ``name`` in ``copy``, making its directory."""
    (copy / name).parent.mkdir(parents=True, exist_ok=True)
    (copy / name).write_text(text)


def landed_files(repo: Path) -> list[str]:
    """The files the base's latest commit changed."""
    return git(repo, "show", "--name-only", "--format=", "main").splitlines()


async def test_a_proposal_failing_its_proof_then_passing_lands_as_one_proven_commit(
    tmp_path: Path,
) -> None:
    rig = await make_rig(tmp_path)
    start = rig.head()
    rig.steps.outcomes["Tests"] = step_outcome(False, "pytest: not found")
    replies: list[str] = []

    async def builds(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, "Containerfile", WOLFI)
        replies.append((await call("propose_habitat", **PROPOSAL)).text)
        rig.steps.outcomes.clear()
        write(copy, "Containerfile", WOLFI + "RUN apk add py3-pytest\n")
        replies.append((await call("propose_habitat", **PROPOSAL)).text)
        return "completed"

    outcome = await run_builder(rig, builds)

    assert replies[0].startswith("Tests failed:\npytest: not found")
    assert replies[0].endswith("(Attempt 2 of 3.)")
    assert replies[1] == "Orbit proved your habitat and landed it. End your turn now."
    assert outcome.status == "completed"
    assert git(rig.repo, "log", "--format=%s", f"{start}..main").splitlines() == [LANDING]
    assert landed_files(rig.repo) == ["Containerfile"]
    assert (rig.repo / "Containerfile").read_text().endswith("py3-pytest\n")
    record = rig.record
    assert (record.state, record.source, record.dockerfile_path) == (
        "proven",
        "builder",
        "Containerfile",
    )
    assert (record.habitat_digest, record.slice_digest) == (HABITAT_ID, SLICE_ID)
    assert record.built_at_commit == rig.head()
    assert record.inputs == {"Containerfile": git(rig.repo, "rev-parse", "main:Containerfile")}
    assert len(rig.runtime.builds) == 2
    assert set(rig.runtime.images) == {HABITAT_ID, SLICE_ID}
    rebuilds = HabitatRebuilds(RebuildParts(rig.detection, rig.builder, rig.tree, None))
    await rebuilds.check(start)
    assert (len(rig.runtime.builds), rig.builder.activity) == (2, "idle")


@pytest.mark.parametrize(
    ("dockerfile", "config"),
    [
        ("Containerfile", None),
        ("docker/Dockerfile", HabitatConfig(dockerfile="docker/Dockerfile", target="dev")),
    ],
)
async def test_a_landed_proposal_stays_proven_when_the_workspace_opens_again(
    tmp_path: Path, dockerfile: str, config: HabitatConfig | None
) -> None:
    rig = await make_rig(tmp_path)
    target = None if config is None else config.target
    table = "" if config is None else f'[habitat]\ndockerfile = "{dockerfile}"\ntarget = "dev"\n'
    replies: list[str] = []

    async def builds(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, dockerfile, WOLFI)
        if table:
            write(copy, ".orbit/config.toml", table)
        proposal = {"dockerfile_path": dockerfile, "target": target, "notes": NOTES}
        replies.append((await call("propose_habitat", **proposal)).text)
        return "completed"

    await run_builder(rig, builds)
    landed = rig.record
    reopened = await open_rig(rig.repo, tmp_path / "state", rig.store, config)
    await reopened.proposals.open()

    assert replies == ["Orbit proved your habitat and landed it. End your turn now."]
    assert reopened.record == landed
    assert (landed.state, landed.source, landed.dockerfile_path, landed.target) == (
        "proven",
        "builder",
        dockerfile,
        target,
    )
    assert (landed.habitat_digest, landed.slice_digest) == (HABITAT_ID, SLICE_ID)
    assert reopened.tasks.board.tasks == ()
    assert reopened.runtime.builds == []


async def test_three_failing_proposals_break_the_habitat_and_give_the_task_up(
    tmp_path: Path,
) -> None:
    rig = await make_rig(tmp_path)
    start = rig.head()
    rig.runtime.build_failure = "no such image"
    replies: list[str] = []

    async def fails(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, "Containerfile", "FROM nowhere\n")
        for _ in range(3):
            replies.append((await call("propose_habitat", **PROPOSAL)).text)
        return "completed"

    outcome = await run_builder(rig, fails)

    assert [reply.endswith(f"(Attempt {n} of 3.)") for n, reply in enumerate(replies, 2)] == [
        True,
        True,
        False,
    ]
    assert replies[2].endswith(
        "That was the last attempt; the habitat is broken. End your turn now."
    )
    assert (outcome.status, outcome.reason) == ("gave_up", "Gave up: Build failed:")
    assert rig.record.state == "broken"
    assert rig.record.last_failure == "Build failed:\nno such image"
    assert (rig.head(), len(rig.runtime.builds)) == (start, 3)


async def test_a_proposal_failing_its_proof_has_its_images_removed(tmp_path: Path) -> None:
    rig = await make_rig(tmp_path)
    rig.steps.outcomes["Tests"] = step_outcome(False, "pytest: not found")
    replies: list[str] = []

    async def proposes(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, "Containerfile", WOLFI)
        replies.append((await call("propose_habitat", **PROPOSAL)).text)
        return "completed"

    await run_builder(rig, proposes)

    assert replies[0].startswith("Tests failed:")
    assert (len(rig.runtime.builds), rig.runtime.images) == (1, {})


async def test_a_proposal_git_fails_to_collect_has_its_images_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = await make_rig(tmp_path)

    async def fail_to_collect(checkout: str, message: str) -> str | None:
        raise TreeFailed("index.lock exists")

    monkeypatch.setattr(rig.checkouts, "collect", fail_to_collect)
    replies: list[str] = []

    async def proposes(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, "Containerfile", WOLFI)
        replies.append((await call("propose_habitat", **PROPOSAL)).text)
        return "completed"

    await run_builder(rig, proposes)

    assert replies[0].startswith("Git failed with your proposal: index.lock exists")
    assert (len(rig.runtime.builds), rig.runtime.images) == (1, {})


async def test_a_landing_whose_record_cant_be_saved_settles_with_the_proven_record_unsaved(
    tmp_path: Path,
) -> None:
    rig = await make_rig(tmp_path)
    start = rig.head()
    before = rig.store.habitat_kept
    rig.store.habitat_failure = "disk full"
    replies: list[str] = []

    async def proposes(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, "Containerfile", WOLFI)
        replies.append((await call("propose_habitat", **PROPOSAL)).text)
        return "completed"

    outcome = await run_builder(rig, proposes)

    assert replies == [
        "Orbit proved your habitat and landed it. Orbit couldn't save the habitat's record, so"
        " it holds only until orbit opens the workspace again: disk full End your turn now."
    ]
    assert outcome.status == "completed"
    assert git(rig.repo, "log", "--format=%s", f"{start}..main").splitlines() == [LANDING]
    record = rig.record
    assert (record.state, record.dockerfile_path, record.built_at_commit) == (
        "proven",
        "Containerfile",
        rig.head(),
    )
    assert rig.store.habitat_kept == before


async def test_a_last_failing_proposal_whose_record_cant_be_saved_breaks_the_habitat_unsaved(
    tmp_path: Path,
) -> None:
    rig = await make_rig(tmp_path)
    before = rig.store.habitat_kept
    rig.runtime.build_failure = "no such image"
    rig.store.habitat_failure = "disk full"
    replies: list[str] = []

    async def fails(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, "Containerfile", "FROM nowhere\n")
        for _ in range(3):
            replies.append((await call("propose_habitat", **PROPOSAL)).text)
        return "completed"

    outcome = await run_builder(rig, fails)

    assert replies[2].endswith(
        "That was the last attempt; the habitat is broken. End your turn now."
    )
    assert outcome.status == "gave_up"
    assert (rig.record.state, rig.record.last_failure) == (
        "broken",
        "Build failed:\nno such image",
    )
    assert rig.store.habitat_kept == before


async def test_a_proposal_changing_another_file_is_refused_then_landed_without_it(
    tmp_path: Path,
) -> None:
    rig = await make_rig(tmp_path)
    replies: list[str] = []

    async def strays(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, "Containerfile", WOLFI)
        write(copy, "src/a.py", "print('hi')\n")
        replies.append((await call("propose_habitat", **PROPOSAL)).text)
        (copy / "src" / "a.py").unlink()
        replies.append((await call("propose_habitat", **PROPOSAL)).text)
        return "completed"

    outcome = await run_builder(rig, strays)

    assert replies[0] == (
        "Orbit refused your proposal: Only the habitat Dockerfile (Containerfile), .dockerignore"
        " and .orbit/config.toml may change; you changed src/a.py.\n\nFix it, then call"
        " propose_habitat again. (Attempt 2 of 3.)"
    )
    assert rig.runtime.builds[0].context.endswith("proposal-1")
    assert outcome.status == "completed"
    assert landed_files(rig.repo) == ["Containerfile"]


@pytest.mark.parametrize(
    ("config", "key"),
    [
        ("[habitat]\ntest_podman = true\n", "habitat.test_podman"),
        ('[habitat]\nallowed_hosts = ["pypi.org"]\n', "habitat.allowed_hosts"),
    ],
)
async def test_a_proposal_changing_a_guarded_config_key_is_refused_naming_it(
    tmp_path: Path, config: str, key: str
) -> None:
    rig = await make_rig(tmp_path)
    replies: list[str] = []

    async def configures(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, "Containerfile", WOLFI)
        write(copy, ".orbit/config.toml", config)
        replies.append((await call("propose_habitat", **PROPOSAL)).text)
        await call("give_up", reason="the owner must change it")
        return "completed"

    outcome = await run_builder(rig, configures)

    assert f"you changed {key}." in replies[0]
    assert (outcome.status, rig.runtime.builds) == ("gave_up", [])


async def test_a_proposal_made_before_the_base_changed_the_config_lands_both_changes(
    tmp_path: Path,
) -> None:
    rig = await make_rig(
        tmp_path, {"Containerfile": WOLFI, ".orbit/config.toml": "fix_attempts = 2\n"}
    )
    replies: list[str] = []

    async def targets(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        commit_file(rig.repo, ".orbit/config.toml", "fix_attempts = 5\n", "A coder lands")
        write(copy, "Containerfile", f"{WOLFI}FROM wolfi-base AS dev\n")
        write(copy, ".orbit/config.toml", 'fix_attempts = 2\n\n[habitat]\ntarget = "dev"\n')
        proposal = {**PROPOSAL, "target": "dev"}
        replies.append((await call("propose_habitat", **proposal)).text)
        return "completed"

    outcome = await run_builder(rig, targets)

    assert replies == ["Orbit proved your habitat and landed it. End your turn now."]
    assert outcome.status == "completed"
    assert (rig.repo / ".orbit/config.toml").read_text() == (
        'fix_attempts = 5\n[habitat]\ntarget = "dev"\n'
    )
    assert rig.record.target == "dev"


async def test_a_proposal_changing_a_dockerfile_the_base_changed_since_is_refused(
    tmp_path: Path,
) -> None:
    rig = await make_rig(tmp_path, {"Containerfile": WOLFI})
    replies: list[str] = []

    async def overwrites(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        commit_file(rig.repo, "Containerfile", f"{WOLFI}RUN apk add git\n", "A coder lands")
        write(copy, "Containerfile", f"{WOLFI}RUN apk add py3-pytest\n")
        replies.append((await call("propose_habitat", **PROPOSAL)).text)
        await call("give_up", reason="the base moved")
        return "completed"

    outcome = await run_builder(rig, overwrites)

    assert replies[0].startswith(
        "Orbit refused your proposal: The base changed Containerfile since your copy was made"
        f" from it; merge the base's latest commit, {rig.head()[:12]}, into your copy"
    )
    assert (outcome.status, rig.runtime.builds) == ("gave_up", [])
    assert (rig.repo / "Containerfile").read_text().endswith("RUN apk add git\n")


async def test_a_copy_that_merged_the_moved_base_as_orbit_asked_then_lands(
    tmp_path: Path,
) -> None:
    rig = await make_rig(tmp_path, {"Containerfile": WOLFI})
    replies: list[str] = []

    async def merges(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        commit_file(rig.repo, "src.py", "print('hi')\n", "A coder lands code")
        commit_file(rig.repo, "Containerfile", f"{WOLFI}RUN apk add git\n", "And a package")
        write(copy, "Containerfile", f"{WOLFI}RUN apk add py3-pytest\n")
        replies.append((await call("propose_habitat", **PROPOSAL)).text)
        git(copy, "checkout", "-q", "Containerfile")
        git(copy, "fetch", "-q", "origin")
        git(copy, "merge", "-q", "--ff-only", "origin/main")
        write(copy, "Containerfile", f"{WOLFI}RUN apk add git py3-pytest\n")
        replies.append((await call("propose_habitat", **PROPOSAL)).text)
        return "completed"

    outcome = await run_builder(rig, merges)

    assert "merge the base's latest commit" in replies[0]
    assert replies[1] == "Orbit proved your habitat and landed it. End your turn now."
    assert outcome.status == "completed"
    assert landed_files(rig.repo) == ["Containerfile"]


async def test_a_builder_that_stops_without_a_landed_habitat_fails_its_task(
    tmp_path: Path,
) -> None:
    rig = await make_rig(tmp_path)

    async def stops(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, "Containerfile", WOLFI)
        return "completed"

    outcome = await run_builder(rig, stops)

    assert outcome.status == "error"
    assert outcome.reason == "Error: The agent stopped before finishing its task"
    assert rig.runtime.builds == []


async def test_a_proposal_pointing_the_habitat_at_a_new_dev_dockerfile_lands(
    tmp_path: Path,
) -> None:
    rig = await make_rig(tmp_path, {"Dockerfile": "FROM prod\n", ".dockerignore": "dist\n"})

    async def adds_dev(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, "dev.Dockerfile", WOLFI)
        write(copy, ".orbit/config.toml", '[habitat]\ndockerfile = "dev.Dockerfile"\n')
        (copy / ".dockerignore").unlink()
        reply = await call("propose_habitat", **PROPOSAL | {"dockerfile_path": "dev.Dockerfile"})
        assert "landed" in reply.text
        return "completed"

    outcome = await run_builder(rig, adds_dev)

    assert outcome.status == "completed"
    assert landed_files(rig.repo) == [".dockerignore", ".orbit/config.toml", "dev.Dockerfile"]
    assert not (rig.repo / ".dockerignore").exists()
    assert rig.runtime.builds[0].dockerfile == "dev.Dockerfile"
    assert (rig.record.state, rig.record.dockerfile_path) == ("proven", "dev.Dockerfile")


async def test_a_proposal_with_a_new_host_is_held_for_the_owner_and_not_built(
    tmp_path: Path,
) -> None:
    rig = await make_rig(tmp_path)

    async def needs_host(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, "Containerfile", WOLFI)
        await call("propose_habitat", **PROPOSAL | {"allowed_hosts": ["pypi.org"]})
        return "completed"

    outcome = await run_builder(rig, needs_host)

    assert rig.proposals.awaiting == HabitatProposal(
        "Containerfile", None, (), ("pypi.org",), NOTES
    )
    assert rig.runtime.builds == []
    assert (outcome.status, outcome.reason) == (
        "unverified",
        "Not landed: Your proposal waits for the owner to confirm its new hosts or verify steps.",
    )
    assert rig.record.state == "none"


async def test_a_users_checkout_blocking_the_landing_ends_the_task_with_the_record_unchanged(
    tmp_path: Path,
) -> None:
    rig = await make_rig(tmp_path)
    start = rig.head()
    before = rig.record
    (rig.repo / "Containerfile").write_text("FROM mine\n")  # Untracked, in the user's way.

    async def proposes(call: Call, copy: Path) -> TurnEndReason:
        await call("get_task")
        write(copy, "Containerfile", WOLFI)
        await call("propose_habitat", **PROPOSAL)
        return "completed"

    outcome = await run_builder(rig, proposes)

    assert outcome.status == "unverified"
    assert outcome.reason.startswith("Not landed: The proven habitat couldn't land: error: The")
    assert outcome.detail.endswith(f"The commit waits on {LANDED_REF}.")
    assert (rig.head(), rig.record) == (start, before)
    assert git(rig.repo, "log", "--format=%s", "-1", LANDED_REF) == LANDING
    assert (rig.repo / "Containerfile").read_text() == "FROM mine\n"


async def test_the_worktree_tree_lands_no_checkouts_commits(tmp_path: Path) -> None:
    repo = init_repo(tmp_path / "repo")
    commit_file(repo, "a.txt", "a\n", "Start")

    with pytest.raises(TreeFailed, match="lands no checkout's commits"):
        await GitCoderTree(str(repo)).land(str(tmp_path / "checkout"), "HEAD")


async def committed_checkout(rig: Rig, name: str) -> tuple[str, str]:
    """A checkout ``name`` of the base holding a new commit, and that commit."""
    checkout = await rig.checkouts.make("w1", rig.head(), name)
    write(Path(checkout), "Containerfile", WOLFI)
    commit = await rig.checkouts.collect(checkout, LANDING)
    assert commit is not None
    return checkout, commit


async def test_landing_a_commit_the_base_has_moved_past_is_blocked(tmp_path: Path) -> None:
    rig = await make_rig(tmp_path)
    checkout, commit = await committed_checkout(rig, "proposal-1")
    commit_file(rig.repo, "c.txt", "c\n", "Moves the base on")

    merge = await rig.tree.land(checkout, commit)

    assert merge.result == "blocked"
    assert merge.detail == (
        f"main has moved on since {commit[:12]} was made from it. The commit waits on {LANDED_REF}."
    )


async def test_landing_a_commit_the_base_has_already_merges_without_moving_it(
    tmp_path: Path,
) -> None:
    rig = await make_rig(tmp_path)
    checkout, commit = await committed_checkout(rig, "proposal-1")
    assert (await rig.tree.land(checkout, commit)).result == "merged"

    again = await rig.tree.land(checkout, commit)

    assert (again.result, rig.head()) == ("merged", commit)


async def test_landing_on_a_detached_head_moves_nothing(tmp_path: Path) -> None:
    rig = await make_rig(tmp_path)
    checkout, commit = await committed_checkout(rig, "proposal-1")
    git(rig.repo, "checkout", "-q", "--detach")

    merge = await rig.tree.land(checkout, commit)

    assert merge.result == "detached"
    assert merge.detail.endswith(f"The commit waits on {LANDED_REF}.")
