from dataclasses import replace

import pytest
from pydantic import ValidationError

from orbit.agent.application.ports import StorageFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.scenarios import (
    ScenarioFiles,
    StoredScenario,
    approve_scenario,
    retire_scenario,
)
from orbit.agent.domain.storage_halt import StorageErrorKind
from orbit.protocol import (
    INTERNAL,
    INVALID,
    NOT_ACTIVE,
    OWNER_APPROVAL,
    PLANNER_SCENARIO_AUTHOR,
    STANDING_APPROVAL,
    ApproveScenarios,
    CommandAccepted,
    CommandRefused,
    Event,
    ScenarioChanged,
)
from tests.agent_fakes import FakeStore
from tests.attach_fakes import OPEN, outcome, stored, viewing
from tests.attach_fakes import workspace as host_over
from tests.connection_helpers import joined, received, say
from tests.scenario_helpers import SCENARIO as LATE_LOGIN
from tests.scenario_helpers import add_written_scenario

SCENARIO = replace(
    LATE_LOGIN,
    session_id=OPEN,
    title="Retry the upload",
    sentence="Given a dropped upload, when the user retries, then the file arrives.",
    interface="the upload endpoint",
    needs=("3",),
    author=PLANNER_SCENARIO_AUTHOR,
)
WRITTEN = ScenarioFiles(
    {".orbit-hidden/test_upload.py": "assert True\n"}, ("pytest", ".orbit-hidden/test_upload.py")
)
SECOND = replace(SCENARIO, title="Resume the download")


class SecondUpdateFails(FakeStore):
    """A store whose second update of a scenario fails, and every other works."""

    def __init__(self) -> None:
        super().__init__()
        self.updates = 0

    async def update_scenario(self, stored: StoredScenario) -> bool:
        self.updates += 1
        if self.updates == 2:
            raise StorageFailed("disk full", "orbit.db", "disk full", StorageErrorKind.UNKNOWN)
        return await super().update_scenario(stored)


async def approve(host: WorkspaceHost, *ids: int) -> list[Event]:
    connection = await joined(host, "owner", read=True)
    await say(connection, "approve", ApproveScenarios(scenario_ids=ids))
    return await received(connection)


def approvals(host: WorkspaceHost) -> list[str]:
    return [shown.approval for shown in host.scenarios.snapshot]


def changes(events: list[Event]) -> list[ScenarioChanged]:
    return [event for event in events if isinstance(event, ScenarioChanged)]


async def test_approving_two_drafts_approves_both_publishing_each_and_is_accepted() -> None:
    host = host_over(FakeStore())
    await host.scenarios.add(SCENARIO)
    await host.scenarios.add(SECOND)
    events = await approve(host, 1, 2)
    await host.close()

    assert outcome(events) == CommandAccepted(command_id="approve", disposition="handled")
    assert [(e.scenario_id, e.approval) for e in changes(events)] == [
        (1, "approved"),
        (2, "approved"),
    ]
    assert approvals(host) == ["approved", "approved"]


async def test_approving_keeps_the_status_attempts_files_and_command() -> None:
    store = FakeStore()
    host = host_over(store)
    added = await add_written_scenario(host.scenarios, SCENARIO, WRITTEN)
    await approve(host, added.id)
    await host.close()

    assert store.scenarios[added.id] == replace(
        SCENARIO,
        write_attempts=1,
        writing="written",
        approval="approved",
        listing="on_time",
        approved_by=OWNER_APPROVAL,
    )
    assert store.scenario_files[added.id] == WRITTEN


async def test_a_standing_approval_and_an_owners_each_say_who_approved() -> None:
    store = FakeStore()
    host = host_over(store)
    await host.scenarios.add(SCENARIO)
    await host.scenarios.add(SECOND)
    connection = await joined(host, "owner", read=True)
    await say(connection, "standing", ApproveScenarios(scenario_ids=(1,), standing=True))
    standing = await received(connection)
    await say(connection, "owner", ApproveScenarios(scenario_ids=(2,)))
    owned = await received(connection)
    await host.close()

    assert [(e.scenario_id, e.approved_by) for e in changes(standing)] == [(1, STANDING_APPROVAL)]
    assert [(e.scenario_id, e.approved_by) for e in changes(owned)] == [(2, OWNER_APPROVAL)]
    assert [store.scenarios[1].approved_by, store.scenarios[2].approved_by] == [
        STANDING_APPROVAL,
        OWNER_APPROVAL,
    ]


async def test_approving_an_approved_scenario_is_accepted_publishing_nothing() -> None:
    host = host_over(FakeStore())
    await host.scenarios.add(SCENARIO)
    await host.scenarios.change(1, approve_scenario)
    connection = await joined(host, "owner", read=True)
    await say(connection, "approve", ApproveScenarios(scenario_ids=(1,), standing=True))
    events = await received(connection)
    await host.close()

    assert outcome(events) == CommandAccepted(command_id="approve", disposition="handled")
    assert changes(events) == []
    assert [shown.approved_by for shown in host.scenarios.snapshot] == [OWNER_APPROVAL]


async def test_approving_an_unknown_scenario_is_refused_changing_nothing() -> None:
    host = host_over(FakeStore())
    await host.scenarios.add(SCENARIO)
    events = await approve(host, 1, 9)
    await host.close()

    assert outcome(events) == CommandRefused(
        command_id="approve", code=INVALID, message="No scenario S9."
    )
    assert changes(events) == []
    assert approvals(host) == ["draft"]


async def test_approving_a_retired_scenario_is_refused_changing_nothing() -> None:
    host = host_over(FakeStore())
    await host.scenarios.add(SCENARIO)
    await host.scenarios.add(SECOND)
    await host.scenarios.change(2, retire_scenario)
    events = await approve(host, 1, 2)
    await host.close()

    assert outcome(events) == CommandRefused(
        command_id="approve", code=INVALID, message="Scenario S2 is retired."
    )
    assert approvals(host) == ["draft", "draft"]


def test_approving_no_scenario_is_refused_by_the_model() -> None:
    with pytest.raises(ValidationError):
        ApproveScenarios(scenario_ids=())


async def test_a_read_only_views_approval_is_refused_as_not_active() -> None:
    host = host_over(stored())
    await host.scenarios.add(SCENARIO)
    viewer = await viewing(host, "viewer")
    await say(viewer, "approve", ApproveScenarios(scenario_ids=(1,)))
    refused = outcome(await received(viewer))
    await host.close()

    assert isinstance(refused, CommandRefused)
    assert refused.code == NOT_ACTIVE
    assert approvals(host) == ["draft"]


async def test_a_save_failing_partway_keeps_those_approved_and_a_retry_approves_the_rest() -> None:
    host = host_over(SecondUpdateFails())
    await host.scenarios.add(SCENARIO)
    await host.scenarios.add(SECOND)
    failed = await approve(host, 1, 2)
    kept = approvals(host)
    retried = await approve(host, 1, 2)
    await host.close()

    refused = outcome(failed)
    assert isinstance(refused, CommandRefused)
    assert (refused.code, "disk full" in refused.message) == (INTERNAL, True)
    assert kept == ["approved", "draft"]
    assert outcome(retried) == CommandAccepted(command_id="approve", disposition="handled")
    assert [e.scenario_id for e in changes(retried)] == [2]
    assert approvals(host) == ["approved", "approved"]
