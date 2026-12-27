import os
import re

import pytest

WORKERS_VARIABLE = "PYTEST_XDIST_AUTO_NUM_WORKERS"


def read_worker_cap(cap_text: str | None) -> int | None:
    if cap_text is None or not re.fullmatch(r"[0-9]+", cap_text):
        return None
    cap = int(cap_text)
    return cap if cap > 0 else None


def cap_workers(numprocesses: int | str | None, cap_text: str | None) -> int | None:
    """The number of workers to run in place of ``numprocesses``, an explicit ``-n`` above the
    positive whole number ``cap_text`` holds, or None to leave ``numprocesses`` as given."""
    cap = read_worker_cap(cap_text)
    if cap is None or not isinstance(numprocesses, int):
        return None
    return cap if numprocesses > cap else None


def word_worker_cap(numprocesses: int, cap: int) -> str:
    return f"-n {numprocesses} capped at {cap} workers ({WORKERS_VARIABLE})."


def cap_explicit_workers(config: pytest.Config) -> None:
    numprocesses = config.option.numprocesses
    cap = cap_workers(numprocesses, os.environ.get(WORKERS_VARIABLE))
    if cap is None:
        return
    config.option.numprocesses = cap
    print(word_worker_cap(numprocesses, cap))
