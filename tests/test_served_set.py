import asyncio

import pytest

from orbit.agent.application.check_slots import CheckSlots
from orbit.agent.application.clones import Clones
from orbit.agent.application.coder_slots import CoderSlots
from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane
from orbit.agent.application.served_set import ServedParts, ServedSet
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.refusals import STOPPING, Refused
from orbit.protocol import INVALID, AddWorkspace, Event, RemoveWorkspace
from tests.agent_fakes import PLANE_PARTS
from tests.plane_fakes import FakeSource


def _untold(event: Event) -> None: ...


def _unserved(host: WorkspaceHost) -> None: ...


async def _unbegun(host: WorkspaceHost) -> None: ...


def _undetached(connection: SessionConnection) -> None: ...


async def _unchanged(connection: SessionConnection | None) -> None: ...


def _closing_parts(source: FakeSource, changing: asyncio.Lock) -> ServedParts:
    return ServedParts(
        hosts={},
        workspaces=source,
        changing=changing,
        closing=lambda: True,
        coders=CoderSlots(),
        checks=CheckSlots(),
        clones=Clones(_untold),
        browsing=None,
        serve=_unserved,
        begin=_unbegun,
        detach=_undetached,
        changed=_unchanged,
        totals_changed=lambda: None,
    )


@pytest.mark.parametrize(
    "command",
    [AddWorkspace(path="/src/c"), RemoveWorkspace(workspace="c")],
    ids=["add", "remove"],
)
async def test_a_change_refused_once_closing_leaves_the_lock_free(
    command: AddWorkspace | RemoveWorkspace,
) -> None:
    source, changing = FakeSource(), asyncio.Lock()
    served = ServedSet(_closing_parts(source, changing))

    with pytest.raises(Refused) as refused:
        await served.change(command, ControlPlane(parts=PLANE_PARTS).connect())

    assert (refused.value.code, str(refused.value)) == (INVALID, STOPPING)
    assert not changing.locked() and source.opened == []


async def test_a_clone_refused_once_closing_starts_no_clone() -> None:
    source = FakeSource()
    served = ServedSet(_closing_parts(source, asyncio.Lock()))

    with pytest.raises(Refused):
        await served.change(
            AddWorkspace(url="https://example.com/r.git"), ControlPlane(parts=PLANE_PARTS).connect()
        )
    await asyncio.sleep(0)

    assert source.cloning == []
