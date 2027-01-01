import time
from datetime import timedelta

from orbit.agent.domain.proving import find_collection_errors

UNDERSCORES = 40_000
BOUND = timedelta(seconds=0.5)
BANNER = " ".join(("ERROR", "collecting"))


def test_collection_error_paths_read_a_long_underscore_line_in_linear_time() -> None:
    output = f"{BANNER} a{'_' * UNDERSCORES}b\n"
    started = time.perf_counter()
    paths = find_collection_errors(output)
    elapsed = timedelta(seconds=time.perf_counter() - started)
    assert elapsed < BOUND, f"find_collection_errors took {elapsed} on one hostile line"
    assert len(paths) == 1
