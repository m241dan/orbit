from dataclasses import replace

import pytest
from pydantic import ValidationError

from orbit.agent.application.ports import StorageFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.roles import role_task
from orbit.agent.domain.scenario_judging import word_arbiter_prompt, word_scenario_fix
from orbit.agent.domain.scenarios import (
    ScenarioRefused,
    StoredScenario,
    ask_owner,
    retire_scenario,
)
from orbit.agent.domain.storage_halt import StorageErrorKind
from orbit.protocol import (
    ARBITER,
    CODER,
    INTERNAL,
    INVALID,
    NOT_ACTIVE,
    PLANNER_SCENARIO_AUTHOR,
    SCENARIO_FIX_ORIGIN,
    SCENARIO_ORIGIN,
    CommandAccepted,
    CommandRefused,
    Event,
    RetireScenarios,
    ScenarioChanged,
    TaskState,
)
from tests.agent_fakes import ROLES, FakeStore
from tests.attach_fakes import OPEN, outcome, stored, viewing
from tests.attach_fakes import workspace as host_over
from tests.connection_helpers import joined, received, say
from tests.scenario_helpers import SCENARIO as LATE_LOGIN

SCENARIO = replace(
    LATE_LOGIN,
    session_id=OPEN,
    title="Retry the upload",
    sentence="Given a dropped upload, when the user retries, then the file arrives.",
    interface="the upload endpoint",
    needs=("3",),
    author=PLANNER_SCENARIO_AUTHOR,
    approval="approved",
    writing="written",
)
SECOND = replace(SCENARIO, title="Resume the download")
QUESTION = "Does a retry count as a new upload?"
WORDS = "A retried upload never arrives; it should."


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


async def retire(host: WorkspaceHost, *ids: int) -> list[Event]:
    connection = await joined(host, "owner", read=True)
    await say(connection, "retire", RetireScenarios(scenario_ids=ids))
    return await received(connection)


def statuses(host: WorkspaceHost) -> list[str]:
    return [shown.status for shown in host.scenarios.snapshot]


def changes(events: list[Event]) -> list[ScenarioChanged]:
    return [event for event in events if isinstance(event, ScenarioChanged)]


def queue_work(
    host: WorkspaceHost, stored: StoredScenario, linked: StoredScenario | None = None
) -> tuple[str, str]:
    """Put an arbiter's task and a fix's task for ``stored`` on the board, pending, as judging
    queues them, linked to ``linked``, by default ``stored``, and return their ids."""
    board = host._board
    scenarios = ((linked or stored).id,)
    arbiter = role_task(ARBITER, ROLES[ARBITER], word_arbiter_prompt(stored, ()))
    fix = role_task(CODER, ROLES[CODER], word_scenario_fix(stored, WORDS, ()))
    return (
        board.add_triggered(arbiter, SCENARIO_ORIGIN, scenarios=scenarios),
        board.add_triggered(fix, SCENARIO_FIX_ORIGIN, scenarios=scenarios),
    )


def task_of(host: WorkspaceHost, task_id: str) -> TaskState:
    found = host._board.find(task_id)
    assert found is not None
    return found


async def test_retiring_two_scenarios_saves_both_retired_publishing_each_and_is_accepted() -> None:
    store = FakeStore()
    host = host_over(store)
    await host.scenarios.add(SCENARIO)
    await host.scenarios.add(SECOND)
    events = await retire(host, 1, 2)
    await host.close()

    assert outcome(events) == CommandAccepted(command_id="retire", disposition="handled")
    assert [(e.scenario_id, e.status) for e in changes(events)] == [
        (1, "retired"),
        (2, "retired"),
    ]
    assert [store.scenarios[n].status for n in (1, 2)] == ["retired", "retired"]


async def test_retiring_an_unknown_scenario_among_known_ones_changes_and_publishes_nothing() -> (
    None
):
    store = FakeStore()
    host = host_over(store)
    await host.scenarios.add(SCENARIO)
    events = await retire(host, 1, 9)
    await host.close()

    assert outcome(events) == CommandRefused(
        command_id="retire", code=INVALID, message="No scenario S9."
    )
    assert changes(events) == []
    assert (statuses(host), store.scenarios[1].status) == (["waiting"], "waiting")


async def test_retiring_a_scenario_already_retired_is_refused_changing_nothing() -> None:
    host = host_over(FakeStore())
    await host.scenarios.add(SCENARIO)
    await host.scenarios.add(SECOND)
    await host.scenarios.change(2, retire_scenario)
    events = await retire(host, 1, 2)
    await host.close()

    assert outcome(events) == CommandRefused(
        command_id="retire", code=INVALID, message="Scenario S2 is retired."
    )
    assert changes(events) == []
    assert statuses(host) == ["waiting", "retired"]


def test_retiring_no_scenario_is_refused_by_the_model() -> None:
    with pytest.raises(ValidationError):
        RetireScenarios(scenario_ids=())


async def test_a_read_only_views_retirement_is_refused_as_not_active() -> None:
    host = host_over(stored())
    await host.scenarios.add(SCENARIO)
    viewer = await viewing(host, "viewer")
    await say(viewer, "retire", RetireScenarios(scenario_ids=(1,)))
    refused = outcome(await received(viewer))
    await host.close()

    assert isinstance(refused, CommandRefused)
    assert refused.code == NOT_ACTIVE
    assert statuses(host) == ["waiting"]


async def test_a_save_failing_partway_keeps_those_retired_and_a_retry_names_the_rest() -> None:
    host = host_over(SecondUpdateFails())
    await host.scenarios.add(SCENARIO)
    await host.scenarios.add(SECOND)
    failed = await retire(host, 1, 2)
    kept = statuses(host)
    retried = await retire(host, 2)
    await host.close()

    refused = outcome(failed)
    assert isinstance(refused, CommandRefused)
    assert (refused.code, "disk full" in refused.message) == (INTERNAL, True)
    assert kept == ["retired", "waiting"]
    assert outcome(retried) == CommandAccepted(command_id="retire", disposition="handled")
    assert statuses(host) == ["retired", "retired"]


async def test_retiring_a_scenario_waiting_on_its_question_clears_the_question() -> None:
    host = host_over(FakeStore())
    await host.scenarios.add(SCENARIO)

    def ask(held: StoredScenario) -> StoredScenario | ScenarioRefused:
        return ask_owner(held, QUESTION)

    await host.scenarios.change(1, ask)
    events = await retire(host, 1)
    await host.close()

    assert [(e.status, e.question) for e in changes(events)] == [("retired", None)]


async def test_retiring_a_scenario_cancels_its_pending_arbiter_and_fix_and_no_others() -> None:
    host = host_over(FakeStore())
    first = await host.scenarios.add(replace(SCENARIO, status="failing"))
    second = await host.scenarios.add(replace(SECOND, status="failing"))
    assert isinstance(first, StoredScenario)
    assert isinstance(second, StoredScenario)
    arbiter, fix = queue_work(host, first)
    other_arbiter, other_fix = queue_work(host, second)
    await retire(host, first.id)
    await host.close()

    assert [(task_of(host, n).status, task_of(host, n).reason) for n in (arbiter, fix)] == [
        ("cancelled", "Cancelled: S1 was retired"),
        ("cancelled", "Cancelled: S1 was retired"),
    ]
    assert [task_of(host, n).status for n in (other_arbiter, other_fix)] == ["pending", "pending"]


async def test_retiring_a_scenario_cancels_the_work_linked_to_it_whatever_its_title() -> None:
    host = host_over(FakeStore())
    first = await host.scenarios.add(replace(SCENARIO, status="failing"))
    second = await host.scenarios.add(replace(SECOND, status="failing"))
    assert isinstance(first, StoredScenario)
    assert isinstance(second, StoredScenario)
    linked = queue_work(host, second, linked=first)
    titled = queue_work(host, first, linked=second)
    await retire(host, first.id)
    await host.close()

    assert [task_of(host, n).status for n in (*linked, *titled)] == [
        "cancelled",
        "cancelled",
        "pending",
        "pending",
    ]


async def test_retiring_a_scenario_has_auto_decide_its_goal_afresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = host_over(FakeStore())
    await host.scenarios.add(SCENARIO)
    noted: list[None] = []
    monkeypatch.setattr(host._autopilot, "note_scenarios", lambda: noted.append(None))
    await retire(host, 1)
    await host.close()

    assert noted == [None]
