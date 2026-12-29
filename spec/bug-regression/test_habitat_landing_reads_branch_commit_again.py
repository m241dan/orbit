from collections.abc import Iterator

import pytest

from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.verifier import Verification
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.background_tests import Working
from orbit.protocol import HabitatChanged
from tests.agent_fakes import ROOMY_HABITAT, STEP, claims_done, of_type, session_for
from tests.background_fakes import HeldBackground, background_set
from tests.conftest import (  # noqa: F401
    offline_usage,
    orbit_directories,
    stand_in_bin,
    stand_in_claude,
    tmp_path,
    traced_closed,
)
from tests.connection_helpers import joined, until
from tests.loop_quiet import quiet_within
from tests.telemetry_helpers import close_every_traced
from tests.waiting import eventually


@pytest.fixture(autouse=True)
def earlier_telemetry_closed() -> Iterator[None]:
    close_every_traced()
    yield


def count_reads(host: WorkspaceHost, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    reads: list[str] = []

    async def read() -> str:
        reads.append(host.workspace_id)
        return "A"

    monkeypatch.setattr(host, "find_branch_commit", read)
    return reads


async def test_a_habitat_change_from_a_landed_proposal_reads_the_branch_commit_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground("Mutation", "Fuzz")
    host, _, _ = session_for(
        claims_done,
        verification=Verification(steps),
        sets=(background_set("mutation"), background_set("fuzz")),
        task_checks=(STEP,),
        workspace="/src/a",
        workspace_id="a",
    )
    monkeypatch.setattr(host, "find_use_state", Working)
    reads = count_reads(host, monkeypatch)
    plane = ControlPlane((host,), workspaces=None, parts=PlaneParts(habitat=ROOMY_HABITAT))
    await plane.start()
    await eventually(lambda: len(steps.started) == 2)
    connection = await joined(plane, host=host)
    assert await quiet_within(1)
    before = len(reads)

    host.publish(
        HabitatChanged(workspace_id="a", state="proven", source="builder", digest="sha256:b")
    )
    await until(connection, of_type(HabitatChanged))
    assert await quiet_within(1)
    after = len(reads)
    await plane.close()

    assert after > before
