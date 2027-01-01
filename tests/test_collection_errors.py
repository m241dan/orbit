import time
from datetime import timedelta

from orbit.agent.domain.proving import find_collection_errors

COLLECTING = " ".join(("ERROR", "collecting"))
LINEAR_BOUND = timedelta(seconds=0.5)


def time_collection_errors(output: str) -> tuple[list[str], timedelta]:
    started = time.perf_counter()
    paths = find_collection_errors(output)
    return paths, timedelta(seconds=time.perf_counter() - started)


def test_a_collection_error_line_with_a_long_underscore_run_is_read_in_linear_time() -> None:
    paths, elapsed = time_collection_errors(f"{COLLECTING} a{'_' * 40_000}b\n")
    assert elapsed < LINEAR_BOUND
    assert len(paths) == 1


def test_a_collection_error_banner_with_a_long_spaced_tail_is_read_in_linear_time() -> None:
    output = f"collecting ...\n___ {COLLECTING} spec/x/test_a.py{' _' * 20_000}x\nE   no\n"
    paths, elapsed = time_collection_errors(output)
    assert elapsed < LINEAR_BOUND
    assert len(paths) == 1


def test_a_collection_error_banner_is_named_without_its_underscores() -> None:
    assert find_collection_errors(f"___ {COLLECTING} spec/x/test_a.py _ __\n") == [
        "spec/x/test_a.py"
    ]


def test_a_collection_error_line_without_a_path_names_nothing() -> None:
    assert find_collection_errors(f"___ {COLLECTING} \x1b __\n{COLLECTING} \n") == []


def test_a_collection_error_path_is_named_without_its_c0_controls() -> None:
    output = f"{COLLECTING} spec/x/te\x1bst_a.py\r\n"
    assert find_collection_errors(output) == ["spec/x/test_a.py"]


def test_a_collection_error_path_is_named_without_its_c1_controls_or_leading_space() -> None:
    output = f"{COLLECTING} \tspec/x/te\x9bst_a.py\n"
    assert find_collection_errors(output) == ["spec/x/test_a.py"]
