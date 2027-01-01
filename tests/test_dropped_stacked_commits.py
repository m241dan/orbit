import pytest

from orbit.agent.application.ports import Merge
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.merge_holds import HeldPiece, Hold, find_stacked_commits, title_fix
from orbit.protocol import TurnEndReason
from tests.agent_fakes import (
    LINT,
    Call,
    FakeStore,
    Script,
    checking,
    claims_done,
    session_for,
    start,
)
from tests.merge_hold_helpers import (
    FAILED,
    NO_REVIEW,
    STRESS,
    LandingTree,
    Seen,
    SetSteps,
    parts_of,
)
from tests.waiting import eventually

KEPT_WITH_NO_FIX_TO_QUEUE = Hold("stress", "base", "Stress tests", FAILED, 3)


def history(*subjects: str) -> tuple[Commit, ...]:
    return tuple(Commit(subject.lower(), subject) for subject in subjects)


def piece(*subjects: str) -> HeldPiece:
    return HeldPiece(len(subjects), subjects)


A = HeldPiece(2, ("A1", "A2"))

SURVIVING_CASES = [
    (history("A1", "B1", "F1"), (A, piece("B1"), piece("F1")), ("a1", "b1", "f1")),
    (history("A2", "A1", "B1"), (A, piece("B1")), ("a1", "b1")),
    (history("X1", "Y1"), (A, piece("B1")), (None, None)),
]


@pytest.mark.parametrize(("commits", "pieces", "found"), SURVIVING_CASES)
def test_a_rebase_dropping_a_commit_still_names_each_piece_by_its_last_surviving_commit(
    commits: tuple[Commit, ...], pieces: tuple[HeldPiece, ...], found: tuple[str | None, ...]
) -> None:
    assert find_stacked_commits(commits, pieces) == found


ABOVE_CASES = [
    (history("A1", "F1", "B1"), (A, piece("B1"), piece("F1")), ("a1", None, "f1")),
    ((*history("A1", "F1"), Commit("a2", "A2")), (A, piece("F1")), ("a1", "f1")),
    (
        (Commit("t1", "Tidy"), Commit("x", "Other"), Commit("t2", "Tidy")),
        (piece("Tidy", "Lost"), piece("F1")),
        ("t1", None),
    ),
]


@pytest.mark.parametrize(("commits", "pieces", "found"), ABOVE_CASES)
def test_a_commit_above_the_landings_own_piece_is_never_named_for_a_waiting_one_once_dropped(
    commits: tuple[Commit, ...], pieces: tuple[HeldPiece, ...], found: tuple[str | None, ...]
) -> None:
    assert find_stacked_commits(commits, pieces) == found


class DroppingTree(LandingTree):
    """A :class:`LandingTree` whose landing drops the commit ``c1``, as a rebase drops a commit
    whose patch is already upstream."""

    def __init__(self) -> None:
        super().__init__()
        self.dropped: frozenset[str] = frozenset()

    async def integrate(self) -> Merge:
        self.dropped = frozenset({"c1"})
        return await super().integrate()

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        commits = await super().list_commits(start, end)
        return [commit for commit in commits if commit.id not in self.dropped]


def commits_itself(tree: LandingTree) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        tree.agent_commits += 1
        await call("complete_task", summary="done")
        return "completed"

    return script


async def test_a_rebase_dropping_a_commit_of_the_first_waiting_piece_still_lands_the_second() -> (
    None
):
    store = FakeStore()
    store.holds = (KEPT_WITH_NO_FIX_TO_QUEUE,)
    tree = DroppingTree()
    session, _, _ = session_for(
        commits_itself(tree),
        claims_done,
        claims_done,
        verification=checking((LINT,), SetSteps(stress=[True])),
        sets=(STRESS,),
        tree=tree,
        store=store,
        triggers=NO_REVIEW,
    )
    seen = Seen(session)
    _, holds = parts_of(session)
    await eventually(lambda: holds.held)
    await start(session, "Add A.", "Add B.", title_fix("stress"))
    await eventually(lambda: not holds.held)
    seen.close()
    await session.close()
    assert seen.merged() == [("1", "c2"), ("2", "c3"), ("3", "c4")]
