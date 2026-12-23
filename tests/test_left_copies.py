"""The copies an earlier orbit left in the tree's copies' folder, as one that stopped amid a
pair's integration checks does: the orbit owning the repository drops them as it starts, a
read-only one leaves them, and a failure to list or drop one is said, the host starting all the
same."""

from typing import Any

from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.protocol import GIT_FAILED, ErrorOccurred, Event
from tests.agent_fakes import (
    OWNER,
    FakeLock,
    FakeTree,
    copy_dropping_of,
    session_for,
    until_marked,
)
from tests.waiting import eventually

LEFT = ["/repo/.git/orbit/copies/copy-a", "/repo/.git/orbit/copies/copy-b"]
"""The copies an earlier orbit left."""


def leaving(*left: str) -> FakeTree:
    """A tree in whose copies' folder an earlier orbit left the copies ``left``."""
    tree = FakeTree()
    tree.copies_left = list(left)
    return tree


def starting(tree: FakeTree, **parts: Any) -> WorkspaceHost:
    """A host whose agents work in ``tree``; ``parts`` go to it."""
    session, _, _ = session_for(tree=tree, **parts)
    return session


async def started(session: WorkspaceHost) -> list[Event]:
    """The events ``session`` publishes as a frontend attaches, once its start-up removal of
    the copies left has ended."""
    events = await until_marked(session)
    await eventually(lambda: not copy_dropping_of(session).running, poll=0)
    return events + await until_marked(session)


def errors(events: list[Event]) -> list[ErrorOccurred]:
    return [event for event in events if isinstance(event, ErrorOccurred)]


async def test_the_owner_drops_the_copies_left_as_it_starts() -> None:
    tree = leaving(*LEFT)
    session = starting(tree)
    events = await started(session)
    assert tree.copies_dropped == LEFT
    assert errors(events) == []
    await session.close()


async def test_a_read_only_orbit_leaves_the_copies_left_to_the_owner() -> None:
    tree = leaving(*LEFT)
    session = starting(tree, owner=OWNER, lock=FakeLock())
    await started(session)
    assert tree.copies_dropped == []
    await session.close()


async def test_copies_that_cant_be_listed_are_said_and_the_host_starts() -> None:
    tree = leaving(*LEFT)
    tree.failures["copies"] = TreeFailed("permission denied")
    session = starting(tree)
    events = await started(session)
    said = ErrorOccurred(code=GIT_FAILED, message="Couldn't list the copies: permission denied")
    assert errors(events) == [said]
    assert tree.copies_dropped == []
    await session.close()


async def test_a_copy_that_cant_be_dropped_is_said_and_the_others_are_dropped() -> None:
    tree = leaving(*LEFT)
    tree.failures["drop_copy"] = TreeFailed("locked")
    session = starting(tree)
    events = await started(session)
    message = f"The copy at {LEFT[0]} couldn't be removed and is left over: locked"
    assert errors(events) == [ErrorOccurred(code=GIT_FAILED, message=message)]
    assert tree.copies_dropped == [LEFT[1]]
    await session.close()
