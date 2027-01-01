from orbit.agent.domain.commits import Commit
from orbit.agent.domain.merge_holds import HeldPiece, find_stacked_commits


def test_a_piece_whose_commit_the_rebase_kept_is_still_named_when_another_piece_lost_one() -> None:
    commits = (Commit("a1", "A1"), Commit("b1", "B1"), Commit("f1", "F1"))
    pieces = (HeldPiece(2, ("A1", "A2")), HeldPiece(1, ("B1",)), HeldPiece(1, ("F1",)))
    found = find_stacked_commits(commits, pieces)
    assert found[1:] == ("b1", "f1")
