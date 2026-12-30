from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path

import pytest
from hypothesis import settings
from hypothesis.database import DirectoryBasedExampleDatabase
from hypothesis.internal.reflection import function_digest

from tests.fuzz_fakes import PASSING_CASE, FakeTools, PlannedRun
from tools.background_round import CommandResult
from tools.fuzz_profile import STORAGE_VARIABLE
from tools.fuzz_round import REAL_PORTS, main

ENVIRON = {"ORBIT_BACKGROUND_SECONDS": "100", "PYTHONPATH": "/lib"}
CURRENT_KEYS = "current-keys.txt"
SAVED_KEYS = b".hypothesis-keys"
DIGEST_BYTES = 48
CURRENT_DIGEST = b"c" * DIGEST_BYTES
GONE_KEY = b"g" * DIGEST_BYTES + b".hypofuzz.corpus"
CURRENT_SUBKEYS = (CURRENT_DIGEST, CURRENT_DIGEST + b".secondary", CURRENT_DIGEST + b".pareto")
VALUE_BYTES = 8 * 1024 * 1024
GONE_VALUES = 9


@dataclass
class RecordingKeys:
    """A run port that passes commands on to ``tools`` and, after each pytest run, records
    ``keys`` in the storage folder as the round's plugin does."""

    tools: FakeTools
    keys: Sequence[bytes]

    def __call__(
        self, command: Sequence[str], cwd: Path, timeout: timedelta, environ: Mapping[str, str]
    ) -> CommandResult:
        result = self.tools(command, cwd, timeout, environ)
        if "pytest" in command:
            lines = "".join(f"{key.hex()}\n" for key in self.keys)
            (Path(environ[STORAGE_VARIABLE]) / CURRENT_KEYS).write_text(lines)
        return result


@pytest.fixture
def root(tmp_path: Path) -> Path:
    tests = tmp_path / "project" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_planted.py").write_text("from hypothesis import given\n")
    return tmp_path / "project"


@pytest.fixture
def current_profile() -> Iterator[None]:
    profile = settings.get_current_profile_name()
    yield
    settings.load_profile(profile)


def measure_bytes(folder: Path) -> int:
    return sum(file.stat().st_size for file in folder.rglob("*") if file.is_file())


def test_a_round_past_the_default_size_keeps_only_what_current_tests_saved(
    root: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    database = DirectoryBasedExampleDatabase(kept / "fuzz" / "examples")
    for index, key in enumerate(CURRENT_SUBKEYS):
        database.save(key, bytes([index]) * 64)
    for index in range(GONE_VALUES):
        database.save(GONE_KEY, bytes([index]) * VALUE_BYTES)
    tools = FakeTools([PlannedRun((PASSING_CASE,))])
    run = RecordingKeys(tools, (CURRENT_DIGEST,))
    ports = replace(REAL_PORTS, run=run, clock=tools.clock, python="python", hypothesis="hyp")
    assert main([str(kept)], ENVIRON, root, ports) == 75
    left = {key: list(database.fetch(key)) for key in (*CURRENT_SUBKEYS, GONE_KEY)}
    expected = {key: [bytes([index]) * 64] for index, key in enumerate(CURRENT_SUBKEYS)}
    assert left == expected | {GONE_KEY: []}
    assert measure_bytes(kept / "fuzz" / "examples") < VALUE_BYTES


FAILING_TESTS = """
from hypothesis import given, strategies as st


@given(st.integers())
def test_fails(value):
    assert value < 10


@given(st.integers())
def test_passes(value):
    pass
"""


def run_plugin(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, storage: Path, tests: str
) -> pytest.RunResult:
    monkeypatch.setenv(STORAGE_VARIABLE, str(storage))
    pytester.makeini("[pytest]\nasyncio_default_fixture_loop_scope = function\n")
    pytester.makepyfile(test_inner=tests)
    return pytester.runpytest_inprocess("-p", "tools.fuzz_profile", "-p", "no:cacheprovider")


def read_recorded_keys(storage: Path) -> list[bytes]:
    recorded = storage / CURRENT_KEYS
    lines = recorded.read_text().splitlines() if recorded.exists() else []
    return [bytes.fromhex(line) for line in lines]


def read_saved_digests(storage: Path) -> set[bytes]:
    saved = DirectoryBasedExampleDatabase(storage / "examples").fetch(SAVED_KEYS)
    return {key[:DIGEST_BYTES] for key in saved}


PARAMETRIZED_FAILING_TESTS = """
import pytest
from hypothesis import given, strategies as st


@pytest.mark.parametrize("case", [1, 2, 3])
@given(st.integers())
def test_fails(case, value):
    assert value < 10
"""


@pytest.mark.usefixtures("current_profile")
def test_a_run_with_the_plugin_records_each_parametrized_case_s_own_key(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result = run_plugin(pytester, monkeypatch, tmp_path, PARAMETRIZED_FAILING_TESTS)
    result.assert_outcomes(failed=3)
    current = read_recorded_keys(tmp_path)
    saved = read_saved_digests(tmp_path)
    assert (len(set(current)), len(saved)) == (3, 3)
    assert saved <= set(current)


MIXED_TESTS = """
from hypothesis import given, strategies as st


@given(st.integers())
def test_property(value):
    pass


def test_plain():
    pass
"""


@pytest.mark.usefixtures("current_profile")
def test_a_run_with_the_plugin_records_no_key_for_a_plain_test_beside_a_property_test(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result = run_plugin(pytester, monkeypatch, tmp_path, MIXED_TESTS)
    result.assert_outcomes(passed=2)
    items, _ = pytester.inline_genitems("test_inner.py")
    inner = items[0].obj.hypothesis.inner_test  # type: ignore[attr-defined]
    inner._hypothesis_internal_add_digest = items[0].nodeid.encode()
    assert read_recorded_keys(tmp_path) == [function_digest(inner)]


@pytest.mark.usefixtures("current_profile")
def test_a_run_with_the_plugin_records_the_keys_hypothesis_saves_its_inputs_under(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result = run_plugin(pytester, monkeypatch, tmp_path, FAILING_TESTS)
    result.assert_outcomes(passed=1, failed=1)
    current = set(read_recorded_keys(tmp_path))
    saved = read_saved_digests(tmp_path)
    assert (len(current), len(saved) > 0) == (2, True)
    assert saved <= current
