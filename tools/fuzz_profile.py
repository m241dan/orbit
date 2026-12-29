"""A pytest plugin for the fuzz round: the tests' example database in Hypothesis's storage
directory, and every test's database key as ``hypothesis fuzz`` makes it, so a normal run
replays the failing inputs fuzzing saved."""

import os
from collections.abc import Iterable, Mapping
from pathlib import Path

import pytest
from hypothesis import settings
from hypothesis.database import DirectoryBasedExampleDatabase

STORAGE_VARIABLE = "HYPOTHESIS_STORAGE_DIRECTORY"
EXAMPLES_FOLDER = "examples"
FUZZ_PROFILE = "orbit-fuzz"
NO_STORAGE = f"The fuzz round's plugin needs {STORAGE_VARIABLE}, the folder its examples live in."


def find_examples(environ: Mapping[str, str]) -> Path:
    storage = environ.get(STORAGE_VARIABLE)
    if not storage:
        raise pytest.UsageError(NO_STORAGE)
    return Path(storage) / EXAMPLES_FOLDER


def load_fuzz_profile(examples: Path) -> None:
    database = DirectoryBasedExampleDatabase(examples)
    settings.register_profile(FUZZ_PROFILE, parent=settings(), database=database, derandomize=False)
    settings.load_profile(FUZZ_PROFILE)


def set_database_keys(items: Iterable[pytest.Item]) -> None:
    for item in items:
        inner = getattr(getattr(item, "obj", None), "hypothesis", None)
        if inner is not None:
            inner.inner_test._hypothesis_internal_add_digest = item.nodeid.encode()


def pytest_configure(config: pytest.Config) -> None:
    load_fuzz_profile(find_examples(os.environ))


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    set_database_keys(items)
