import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import settings
from hypothesis.database import DirectoryBasedExampleDatabase

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.fuzz_profile import CURRENT_KEYS_FILE, STORAGE_VARIABLE

pytest_plugins = ["pytester"]

DIGEST_BYTES = 48
SAVED_KEYS = b".hypothesis-keys"

PARAMETRIZED_FAILING_TEST = """
import pytest
from hypothesis import given, strategies as st


@pytest.mark.parametrize("mode", ["a", "b"])
@given(st.integers())
def test_fails(mode, value):
    assert value < 10
"""


@pytest.fixture
def current_profile() -> Iterator[None]:
    profile = settings.get_current_profile_name()
    yield
    settings.load_profile(profile)


@pytest.mark.usefixtures("current_profile")
def test_every_parametrized_case_saves_its_inputs_under_a_recorded_key(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(STORAGE_VARIABLE, str(tmp_path))
    pytester.makeini("[pytest]\nasyncio_default_fixture_loop_scope = function\n")
    pytester.makepyfile(test_inner=PARAMETRIZED_FAILING_TEST)
    result = pytester.runpytest_inprocess("-p", "tools.fuzz_profile", "-p", "no:cacheprovider")
    result.assert_outcomes(failed=2)
    current = {bytes.fromhex(line) for line in (tmp_path / CURRENT_KEYS_FILE).read_text().split()}
    saved = list(DirectoryBasedExampleDatabase(tmp_path / "examples").fetch(SAVED_KEYS))
    saved_digests = {key[:DIGEST_BYTES] for key in saved}
    assert len(saved_digests) == 2
    assert saved_digests <= current
