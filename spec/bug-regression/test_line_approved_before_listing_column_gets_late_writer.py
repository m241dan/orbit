from dataclasses import replace

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.scenarios import Scenario
from orbit.agent.domain.sessions import SessionRecord
from orbit.protocol import SCENARIO_WRITER, TaskState
from tests.agent_fakes import FakeStore, Ticks, host_for
from tests.attach_fakes import EARLIER, OPEN, WHEN
from tests.scenario_helpers import SCENARIO
from tests.server_fakes import TASK

NEED = TaskState(id="1", task=TASK, status="completed")


def list_writers(host: WorkspaceHost) -> list[TaskState]:
    return [state for state in host._board.tasks if state.task.role == SCENARIO_WRITER]


async def test_a_line_approved_before_the_listing_column_gets_a_writer_on_open() -> None:
    store = FakeStore()
    store.saved.append(
        SessionRecord(
            id=EARLIER, name="old work", created=WHEN, last_active=WHEN, tasks=(NEED,), last_task=1
        )
    )
    stored_before_upgrade: Scenario = replace(SCENARIO, session_id=EARLIER, approval="approved")
    assert stored_before_upgrade.listing == "unlisted"
    await store.add_scenario(stored_before_upgrade)
    host = host_for(store=store, clock=Ticks(), new_id=lambda: OPEN)

    await host.open_latest()
    await host.close()

    writers = list_writers(host)
    assert [writer.task.prompt.split("\n")[0] for writer in writers] == [
        "Write hidden scenarios S1"
    ]
