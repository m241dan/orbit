from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.recipes import list_recipe_carriers
from orbit.protocol import TaskSpec
from tests.task_clocks import NOW

CODEC = TaskSpec(prompt="Add the protobuf codec.")
FIX = TaskSpec(prompt="Fix the lint.")


def chain_of_three() -> TaskBoard:
    board = TaskBoard()
    root = board.add(CODEC)
    board.finish(root, "unverified", NOW)
    fix = board.add(FIX, fixes=root)
    board.finish(fix, "unverified", NOW)
    board.add(FIX, fixes=fix)
    return board


def test_a_fix_still_carries_the_images_of_its_removed_root() -> None:
    board = TaskBoard()
    root = board.add(CODEC)
    board.finish(root, "unverified", NOW)
    fix = board.add(FIX, fixes=root)
    board.remove(root)
    assert list_recipe_carriers((fix,), board.find) == {fix, root}


def test_a_fix_of_a_fix_still_carries_the_images_of_its_removed_root() -> None:
    board = chain_of_three()
    board.remove("1")
    assert list_recipe_carriers(("3",), board.find) == {"3", "2", "1"}


def test_a_fix_of_a_fix_still_carries_the_images_of_its_removed_root_and_middle() -> None:
    board = chain_of_three()
    board.remove("2")
    board.remove("1")
    assert list_recipe_carriers(("3",), board.find) == {"3", "2", "1"}


def test_a_fix_of_a_fix_carries_the_root_its_removed_middle_carried_once_removed() -> None:
    board = chain_of_three()
    board.remove("1")
    board.remove("2")
    assert list_recipe_carriers(("3",), board.find) == {"3", "2", "1"}
