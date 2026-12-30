"""A pytest plugin for the fuzz round: the tests' example database in Hypothesis's storage
directory, and every test's database key as ``hypothesis fuzz`` makes it, so a normal run
replays the failing inputs fuzzing saved, recorded in the storage directory for the round."""

import os
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest
from hypothesis import settings
from hypothesis.database import DirectoryBasedExampleDatabase
from hypothesis.internal.reflection import function_digest

STORAGE_VARIABLE = "HYPOTHESIS_STORAGE_DIRECTORY"
EXAMPLES_FOLDER = "examples"
CURRENT_KEYS_FILE = "current-keys.txt"
FUZZ_PROFILE = "orbit-fuzz"
FUZZ_EXAMPLES = 100
NO_STORAGE = f"The fuzz round's plugin needs {STORAGE_VARIABLE}, the folder its examples live in."


def find_storage(environ: Mapping[str, str]) -> Path:
    storage = environ.get(STORAGE_VARIABLE)
    if not storage:
        raise pytest.UsageError(NO_STORAGE)
    return Path(storage)


def find_examples(environ: Mapping[str, str]) -> Path:
    return find_storage(environ) / EXAMPLES_FOLDER


def load_fuzz_profile(examples: Path) -> None:
    database = DirectoryBasedExampleDatabase(examples)
    settings.register_profile(
        FUZZ_PROFILE,
        parent=settings(),
        database=database,
        derandomize=False,
        max_examples=FUZZ_EXAMPLES,
    )
    settings.load_profile(FUZZ_PROFILE)


def find_hypothesis_handle(item: pytest.Item) -> Any:
    return getattr(getattr(item, "obj", None), "hypothesis", None)


def set_database_key(item: pytest.Item, handle: Any) -> bytes:
    handle.inner_test._hypothesis_internal_add_digest = item.nodeid.encode()
    return function_digest(handle.inner_test)


def list_database_keys(items: Iterable[pytest.Item]) -> tuple[bytes, ...]:
    """Key every property test by its node id, as ``hypothesis fuzz`` does, and return the keys."""
    handles = ((item, find_hypothesis_handle(item)) for item in items)
    return tuple(set_database_key(item, handle) for item, handle in handles if handle is not None)


def write_database_keys(path: Path, keys: Iterable[bytes]) -> None:
    path.write_text("".join(f"{key.hex()}\n" for key in keys), encoding="utf-8")


def pytest_configure(config: pytest.Config) -> None:
    load_fuzz_profile(find_examples(os.environ))


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    write_database_keys(find_storage(os.environ) / CURRENT_KEYS_FILE, list_database_keys(items))
