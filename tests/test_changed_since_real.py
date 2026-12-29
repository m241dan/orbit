from pathlib import Path

import pytest

from orbit.agent.application.container_steps import AddedVariables, ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.step_images import DigestSteps
from orbit.agent.domain.verification import StepPassed, VerificationStep
from orbit.agent.external.checks import build_step_runner
from orbit.agent.external.container_spawner import ContainerSpawner
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.workspace import write_workspace_tree
from tests.git_repo import commit_file, init_repo
from tests.podman_rigs import BUILD_WAIT, runner_for
from tests.real_podman import PodmanRun, needs_podman

pytestmark = [pytest.mark.podman, needs_podman, pytest.mark.timeout(BUILD_WAIT)]

LISTS_CHANGES = VerificationStep(
    "Lists changes", ("sh", "-c", 'git diff --name-only "$ORBIT_CHANGED_SINCE"'), narrows=True
)


def find_no_record() -> HabitatRecord | None:
    return None


async def test_a_step_reads_what_changed_since_a_tree_written_in_its_checkout(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    repository = init_repo(scratch_dir / "repo")
    commit_file(repository, "a.txt", "one\n", "Add a")
    commit_file(repository, "b.txt", "one\n", "Add b")
    state = scratch_dir / "state"
    mirror = GitMirror(state, "w1", str(repository))
    checkouts = GitCheckouts(state, lambda _: mirror)
    checkout = await checkouts.make("w1", "main", "coder")
    start = await write_workspace_tree(checkout)
    assert isinstance(start, str)
    (Path(checkout) / "b.txt").write_text("two\n")

    async with runner_for(test_podman, scratch_dir) as rig:
        site = ContainerSite(
            RunSite(rig.client, addresses=RunAddresses()),
            "w1",
            str(mirror.path),
            find_no_record,
            checkouts,
        )
        run_step = build_step_runner(ContainerSpawner(rig.client))
        runner = StepImages(site).make_runner(
            run_step, DigestSteps(rig.digest), added=AddedVariables(changed_since=start)
        )
        outcome = await runner(LISTS_CHANGES, checkout)

    assert isinstance(outcome, StepPassed), outcome
    assert outcome.output.split() == ["b.txt"]
