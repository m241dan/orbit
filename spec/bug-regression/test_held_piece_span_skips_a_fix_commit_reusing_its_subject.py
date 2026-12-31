from orbit.agent.domain.commits import Commit
from orbit.agent.domain.merge_holds import HeldPiece, find_piece_span


def test_a_held_piece_spans_only_its_own_commit_when_a_fix_commit_above_reuses_its_subject() -> (
    None
):
    commits = (Commit("w1", "S"), Commit("f1", "S"))

    assert find_piece_span(commits, "base", (HeldPiece(1, ("S",)),), 0) == ("base", "w1")
