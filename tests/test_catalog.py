"""The CatalogState keeping the one copy of the latest catalog that both pickers read."""

from textual.app import App

from orbit.protocol import (
    AgentEntry,
    Attach,
    BatchChanged,
    BatchDeleted,
    Catalog,
    SessionStateChanged,
    SessionSummary,
    WorkspaceEntry,
)
from orbit.tui.sessions import SessionsHost
from orbit.tui.view.catalog import CatalogState
from orbit.tui.view.outcomes import Awaited
from orbit.tui.view.place import Place
from orbit.tui.view.session_picker import SessionChange, SessionChoice
from orbit.tui.view.workspace_list import Served, WorkspaceList
from orbit.tui.workspaces import WorkspacesHost
from tests.batch_fakes import progress, summary

NOW = SessionSummary(id="now", name="today", current=True, active=True, viewers=1)
OLD = SessionSummary(id="old", name="auth rework")
FAR = SessionSummary(id="far", name="elsewhere", active=True)
RUNNING = SessionStateChanged(session="now", active=True, state="running", viewers=1)
SECURITY = AgentEntry(name="security", label="security", conversational=False)
TWO = Catalog(
    workspaces=(
        WorkspaceEntry(
            id="w1",
            label="one",
            sessions=(NOW, OLD),
            agents=(SECURITY,),
            mapped_skills=("python", "layers"),
        ),
        WorkspaceEntry(id="w2", label="two", sessions=(FAR, NOW)),
    ),
    agents=(SECURITY,),
    triggers=(),
    lanes=(),
)
FIRST = summary("first", progress("/code/one"))
SECOND = summary("second", progress("/code/two"))
KEEPING = TWO.model_copy(update={"batches": (FIRST, SECOND)})


def test_it_lists_nothing_before_a_catalog() -> None:
    state = CatalogState()
    assert (state.workspaces, state.sessions("w1"), state.agents("w1")) == ((), (), ())


def test_a_catalog_lists_its_workspaces_and_each_ones_sessions() -> None:
    state = CatalogState()
    state.follow(TWO)
    assert state.workspaces == TWO.workspaces
    assert state.sessions("w2") == (FAR, NOW)
    assert state.sessions("gone") == ()
    assert state.sessions(None) == ()


def test_each_workspace_keeps_its_own_agents_through_state_changes() -> None:
    state = CatalogState()
    state.follow(TWO)
    state.follow_state(RUNNING)
    assert state.agents("w1") == (SECURITY,)
    assert state.agents("w2") == ()
    assert state.agents("gone") == state.agents(None) == ()


def test_each_workspace_gives_the_skills_its_project_maps() -> None:
    state = CatalogState()
    state.follow(TWO)
    assert state.mapped_skills("w1") == ("python", "layers")
    assert state.mapped_skills("w2") == ()
    assert state.mapped_skills("gone") == state.mapped_skills(None) == ()


def test_a_state_change_applies_to_its_session_in_every_workspace_alone() -> None:
    state = CatalogState()
    state.follow(TWO)
    state.follow_state(RUNNING)
    assert [summary.state for summary in state.sessions("w1")] == ["running", OLD.state]
    assert [summary.state for summary in state.sessions("w2")] == [FAR.state, "running"]
    assert state.sessions("w1")[1] == OLD
    assert state.sessions("w2")[0] == FAR


def test_a_later_catalog_replaces_the_states_noted() -> None:
    state = CatalogState()
    state.follow(TWO)
    state.follow_state(RUNNING)
    state.follow(TWO)
    assert state.workspaces == TWO.workspaces


async def _send(command: SessionChoice | SessionChange, awaited: Awaited) -> bool:
    return True


async def _change(command: object, awaited: object) -> None:
    """Send nothing."""


async def _chosen(workspace: str | Attach, startup: bool) -> None:
    """Pick nothing."""


def test_both_hosts_report_the_state_the_one_holder_notes() -> None:
    app = App[None]()
    state = CatalogState()
    sessions = Place(SessionsHost(app.push_screen, _send), _send, state)
    workspaces = WorkspaceList(
        WorkspacesHost(app.push_screen, _change), _change, _chosen, Served(state)
    )
    state.follow(TWO)
    sessions.follow()
    workspaces.follow()
    state.follow_state(RUNNING)
    sessions.follow_state()
    workspaces.follow()
    assert sessions.attached_session is not None
    assert sessions.attached_session.state == "running"
    assert workspaces.workspaces[0].sessions[0].state == "running"
    assert workspaces.workspaces is state.workspaces
    assert sessions.sessions == state.sessions("w1")


def test_a_catalog_lists_every_batch_it_carries_in_its_order() -> None:
    state = CatalogState()
    state.follow(KEEPING)
    assert state.batches == (FIRST, SECOND)


def test_a_new_batch_changed_goes_after_those_kept() -> None:
    state = CatalogState()
    state.follow(KEEPING)
    third = summary("third", progress("/code/three"))
    state.follow_batches(BatchChanged(batch=third))
    assert state.batches == (FIRST, SECOND, third)


def test_a_batch_changed_replaces_the_one_of_its_name_in_place() -> None:
    state = CatalogState()
    state.follow(KEEPING)
    stopped = FIRST.model_copy(update={"state": "stopped"})
    state.follow_batches(BatchChanged(batch=stopped))
    assert state.batches == (stopped, SECOND)


def test_a_batch_deleted_goes_and_the_others_keep_their_order() -> None:
    state = CatalogState()
    third = summary("third", progress("/code/three"))
    state.follow(TWO.model_copy(update={"batches": (FIRST, SECOND, third)}))
    state.follow_batches(BatchDeleted(name="second"))
    assert state.batches == (FIRST, third)
