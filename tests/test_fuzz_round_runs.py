import os
import subprocess
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from hypothesis import settings
from hypothesis.database import DirectoryBasedExampleDatabase
from hypothesis.internal.reflection import function_digest

from tests.conftest import TESTS_EXAMPLES, TESTS_PROFILE
from tests.fuzz_fakes import (
    PASSING_CASE,
    PLANTED_CASE,
    FakeTools,
    PlannedRun,
    StopAtCommand,
    is_fuzzing,
)
from tests.mutation_fakes import Killed
from tools.affected_tests import ROOT
from tools.background_round import BAD_BUDGET, CommandResult, Finished, TimedOut, make_key
from tools.fuzz_profile import (
    FUZZ_EXAMPLES,
    FUZZ_PROFILE,
    NO_STORAGE,
    STORAGE_VARIABLE,
    find_examples,
    list_database_keys,
    load_fuzz_profile,
)
from tools.fuzz_round import (
    FUZZ_OPTIONS,
    NO_PROPERTY_TESTS,
    PYTEST_OPTIONS,
    REAL_PORTS,
    TERMINATE,
    TESTS_TOO_SLOW,
    Ports,
    RunCommand,
    main,
    run_command,
)

ENVIRON = {"ORBIT_BACKGROUND_SECONDS": "100", "PYTHONPATH": "/lib"}
BUDGET = timedelta(seconds=100)
PLANTED_KEY = make_key("tests/test_planted.py::test_halve_never_raises", ("ValueError",))
PLANTED_FINDING = f"{PLANTED_KEY}.md"
PROPERTY_TEST = "from hypothesis import given\n"
TESTS_RUN = ["python", "-m", "pytest", *PYTEST_OPTIONS, "-q", "-m", "hypothesis"]
FUZZING = ["hyp", *FUZZ_OPTIONS, *PYTEST_OPTIONS, "tests/test_planted.py"]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    tests = tmp_path / "project" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_planted.py").write_text(PROPERTY_TEST)
    (tests / "test_plain.py").write_text("def test_a() -> None:\n    pass\n")
    (tests / "helpers.py").write_text(PROPERTY_TEST)
    return tmp_path / "project"


def make_ports(run: RunCommand, tools: FakeTools) -> Ports:
    return replace(REAL_PORTS, run=run, clock=tools.clock, python="python", hypothesis="hyp")


def run_fake_round(root: Path, kept: Path, tools: FakeTools, run: RunCommand | None = None) -> int:
    return main([str(kept)], ENVIRON, root, make_ports(run or tools, tools))


def read_findings(kept: Path) -> dict[str, str]:
    return {file.name: file.read_text() for file in sorted((kept / "findings").iterdir())}


def test_a_round_runs_the_tests_then_fuzzes_them_then_runs_them_again(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    kept = tmp_path / "kept"
    tools = FakeTools([PlannedRun((PASSING_CASE,))])
    assert run_fake_round(root, kept, tools) == 75
    tests_run = [
        *TESTS_RUN,
        "-o",
        "junit_family=xunit1",
        f"--junitxml={kept / 'fuzz' / 'results.xml'}",
        "tests/test_planted.py",
    ]
    assert tools.commands == [tests_run, FUZZING, tests_run]
    assert capsys.readouterr().out == (
        "Fuzzed the property-based tests: no failing inputs; the next round carries on.\n"
    )


def test_the_tools_keep_hypothesis_s_storage_in_the_kept_folder_and_find_the_plugin(
    root: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    tools = FakeTools([PlannedRun((PASSING_CASE,))])
    run_fake_round(root, kept, tools)
    assert {environ[STORAGE_VARIABLE] for environ in tools.environs} == {str(kept / "fuzz")}
    assert {environ["PYTHONPATH"] for environ in tools.environs} == {f"{ROOT}{os.pathsep}/lib"}
    assert (kept / "fuzz").is_dir()


def test_fuzzing_that_never_ends_is_stopped_in_time_for_the_last_run(
    root: Path, tmp_path: Path
) -> None:
    tools = FakeTools([PlannedRun((PASSING_CASE,))])
    run_fake_round(root, tmp_path / "kept", tools)
    reserve = BUDGET / 5
    assert tools.timeouts[1] == BUDGET - reserve - tools.step - TERMINATE.grace
    assert tools.ended[1] + TERMINATE.grace == BUDGET - reserve
    assert tools.timeouts[2] == reserve + TERMINATE.grace
    assert tools.ended[2] <= BUDGET


def test_a_test_failing_in_the_last_run_is_written_as_its_finding(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    kept = tmp_path / "kept"
    tools = FakeTools([PlannedRun((PASSING_CASE,)), PlannedRun((PLANTED_CASE,), code=1)])
    assert run_fake_round(root, kept, tools) == 75
    findings = read_findings(kept)
    assert list(findings) == [PLANTED_FINDING]
    assert "\n@example(value=3)\n" in findings[PLANTED_FINDING]
    assert capsys.readouterr().out.startswith("Fuzzed the property-based tests: 1 failing;")


def test_a_test_failing_on_a_saved_input_is_written_before_fuzzing(
    root: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    tools = FakeTools([PlannedRun((PLANTED_CASE,), code=1)])
    with pytest.raises(Killed):
        run_fake_round(root, kept, tools, StopAtCommand(tools, is_fuzzing))
    assert list(read_findings(kept)) == [PLANTED_FINDING]


def test_a_finding_is_deleted_once_its_test_passes_and_other_files_are_left(
    root: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    run_fake_round(root, kept, FakeTools([PlannedRun((PLANTED_CASE,), code=1)]))
    (kept / "findings" / ".other.md.tmp").write_text("half written")
    (kept / "findings" / "notes.txt").write_text("not a finding")
    run_fake_round(root, kept, FakeTools([PlannedRun((PLANTED_CASE,), code=1), PlannedRun(())]))
    assert list(read_findings(kept)) == [".other.md.tmp", "notes.txt"]


def test_a_finding_still_failing_is_rewritten_in_place(root: Path, tmp_path: Path) -> None:
    kept = tmp_path / "kept"
    run_fake_round(root, kept, FakeTools([PlannedRun((PLANTED_CASE,), code=1)]))
    first = read_findings(kept)
    run_fake_round(root, kept, FakeTools([PlannedRun((PLANTED_CASE,), code=1)]))
    assert read_findings(kept) == first


def test_pytest_failing_to_run_breaks_the_round_before_fuzzing(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tools = FakeTools([PlannedRun((), code=4)])
    assert run_fake_round(root, tmp_path / "kept", tools) == 1
    assert [command[0] for command in tools.commands] == ["python"]
    assert capsys.readouterr().out == "pytest exited 4.\npytest's output\n"


def test_tests_past_the_round_s_time_break_the_round(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tools = FakeTools([PlannedRun(())])

    def run_slowly(
        command: Sequence[str], cwd: Path, timeout: timedelta, environ: Mapping[str, str]
    ) -> CommandResult:
        return TimedOut()

    assert run_fake_round(root, tmp_path / "kept", tools, run_slowly) == 1
    assert capsys.readouterr().out == f"{TESTS_TOO_SLOW}\n"


def test_results_pytest_didn_t_write_break_the_round(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tools = FakeTools([PlannedRun((), writes=False)])
    assert run_fake_round(root, tmp_path / "kept", tools) == 1
    assert capsys.readouterr().out.startswith("pytest's results couldn't be read: ")


def test_results_that_aren_t_xml_break_the_round(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    kept = tmp_path / "kept"
    tools = FakeTools([PlannedRun((), writes=False)])

    def write_garbage(
        command: Sequence[str], cwd: Path, timeout: timedelta, environ: Mapping[str, str]
    ) -> CommandResult:
        (kept / "fuzz" / "results.xml").write_text("<testsuites")
        return tools(command, cwd, timeout, environ)

    assert run_fake_round(root, kept, tools, write_garbage) == 1
    assert capsys.readouterr().out.startswith("pytest's results couldn't be read: ")


def test_results_left_by_an_earlier_run_are_never_read_again(root: Path, tmp_path: Path) -> None:
    kept = tmp_path / "kept"
    run_fake_round(root, kept, FakeTools([PlannedRun((PLANTED_CASE,), code=1)]))
    tools = FakeTools([PlannedRun((), writes=False)])
    assert run_fake_round(root, kept, tools) == 1
    assert list(read_findings(kept)) == [PLANTED_FINDING]


def test_fuzzing_that_breaks_breaks_the_round_without_a_last_run(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tools = FakeTools([PlannedRun(())], fuzz=Finished(2, "Error: no tests"))
    assert run_fake_round(root, tmp_path / "kept", tools) == 1
    assert tools.commands[1:] == [FUZZING]
    assert capsys.readouterr().out == "hypothesis fuzz exited 2.\nError: no tests\n"


def test_fuzzing_that_ends_with_every_test_failing_goes_on_to_the_last_run(
    root: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    ended = Finished(1, "Found a failing input for every test!\n")
    tools = FakeTools([PlannedRun(()), PlannedRun((PLANTED_CASE,), code=1)], fuzz=ended)
    assert run_fake_round(root, kept, tools) == 75
    assert len(tools.commands) == 3
    assert list(read_findings(kept)) == [PLANTED_FINDING]


def test_a_round_with_no_time_left_to_fuzz_runs_the_tests_again_without_fuzzing(
    root: Path, tmp_path: Path
) -> None:
    tools = FakeTools([PlannedRun(())], step=BUDGET - BUDGET / 5 - TERMINATE.grace)
    assert run_fake_round(root, tmp_path / "kept", tools) == 75
    assert [command[0] for command in tools.commands] == ["python", "python"]


def test_a_project_with_no_property_based_tests_breaks_the_round(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tools = FakeTools([PlannedRun(())])
    assert run_fake_round(tmp_path, tmp_path / "kept", tools) == 1
    assert tools.commands == []
    assert capsys.readouterr().out == f"{NO_PROPERTY_TESTS}\n"


@pytest.mark.parametrize("budget", [None, "", "ten", "0"])
def test_a_round_with_no_length_breaks_saying_so(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], budget: str | None
) -> None:
    environ = {} if budget is None else {"ORBIT_BACKGROUND_SECONDS": budget}
    tools = FakeTools([PlannedRun(())])
    assert main([str(tmp_path / "kept")], environ, root, make_ports(tools, tools)) == 1
    assert tools.commands == []
    assert capsys.readouterr().out == f"{BAD_BUDGET}\n"


def test_a_command_runs_with_the_environment_it_is_given(tmp_path: Path) -> None:
    command = [sys.executable, "-c", "import os; print(os.environ['FUZZ_TEST'])"]
    environ = {"FUZZ_TEST": "given"}
    assert run_command(command, tmp_path, timedelta(seconds=30), environ) == Finished(0, "given\n")


def test_a_command_that_never_ends_is_terminated_at_its_timeout(tmp_path: Path) -> None:
    command = [sys.executable, "-c", "import time; time.sleep(60)"]
    timeout = timedelta(seconds=0.5)
    assert run_command(command, tmp_path, timeout, dict(os.environ)) == TimedOut()


def test_the_script_starts_from_the_checkout_and_says_when_its_round_has_no_length() -> None:
    environ = {key: value for key, value in os.environ.items() if key != "ORBIT_BACKGROUND_SECONDS"}
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "fuzz_round.py")],
        cwd=ROOT,
        env=environ,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode, result.stdout) == (1, f"{BAD_BUDGET}\n")


def test_the_plugin_finds_the_examples_in_hypothesis_s_storage_folder() -> None:
    assert find_examples({STORAGE_VARIABLE: "/kept/fuzz"}) == Path("/kept/fuzz/examples")


@pytest.mark.parametrize("environ", [{}, {STORAGE_VARIABLE: ""}])
def test_the_plugin_refuses_to_run_without_a_storage_folder(environ: dict[str, str]) -> None:
    with pytest.raises(pytest.UsageError, match=NO_STORAGE):
        find_examples(environ)


@pytest.fixture
def current_profile() -> Iterator[None]:
    profile = settings.get_current_profile_name()
    yield
    settings.load_profile(profile)


@pytest.mark.usefixtures("current_profile")
def test_the_plugin_s_profile_saves_examples_in_the_folder_it_names(tmp_path: Path) -> None:
    load_fuzz_profile(tmp_path / "examples")
    assert settings.get_current_profile_name() == FUZZ_PROFILE
    assert settings().database == DirectoryBasedExampleDatabase(tmp_path / "examples")
    assert settings().derandomize is False
    assert settings().max_examples == FUZZ_EXAMPLES != TESTS_EXAMPLES


def test_the_plugin_keys_every_property_test_by_its_node_as_fuzzing_does(
    pytester: pytest.Pytester,
) -> None:
    pytester.makeini("[pytest]\nasyncio_default_fixture_loop_scope = function\n")
    items = pytester.getitems(
        "from hypothesis import given, strategies as st\n"
        "@given(st.integers())\n"
        "def test_a(value):\n"
        "    pass\n"
        "def test_b():\n"
        "    pass\n"
    )
    keys = list_database_keys(items)
    keyed = items[0].obj.hypothesis.inner_test  # type: ignore[attr-defined]
    assert keyed._hypothesis_internal_add_digest == items[0].nodeid.encode()
    assert keys == (function_digest(keyed),)
    assert not hasattr(items[1].obj, "hypothesis")  # type: ignore[attr-defined]


INNER_TESTS = """
from pathlib import Path

from hypothesis import given, settings, strategies as st
from hypothesis.database import DirectoryBasedExampleDatabase
from hypothesis.internal.reflection import function_digest


@given(st.integers())
def test_a(value):
    examples = Path({storage!r}) / "examples"
    assert settings().database == DirectoryBasedExampleDatabase(examples)
    assert settings().max_examples == {fuzz_examples}
    assert test_a.hypothesis.inner_test._hypothesis_internal_add_digest == b"test_inner.py::test_a"
"""


@pytest.mark.usefixtures("current_profile")
def test_a_run_with_the_plugin_saves_examples_in_the_storage_folder_keyed_by_node(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(STORAGE_VARIABLE, str(tmp_path))
    pytester.makeini("[pytest]\nasyncio_default_fixture_loop_scope = function\n")
    pytester.makepyfile(
        test_inner=INNER_TESTS.format(storage=str(tmp_path), fuzz_examples=FUZZ_EXAMPLES)
    )
    result = pytester.runpytest_inprocess("-p", "tools.fuzz_profile", "-p", "no:cacheprovider")
    result.assert_outcomes(passed=1)


INNER_CONFTEST = """
from hypothesis import settings

settings.register_profile("inner-tests", parent=settings(), database=None, max_examples=3)
settings.load_profile("inner-tests")
"""


@pytest.mark.usefixtures("current_profile")
def test_the_plugin_s_profile_wins_over_a_conftest_s_database_and_example_count(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(STORAGE_VARIABLE, str(tmp_path))
    pytester.makeini("[pytest]\nasyncio_default_fixture_loop_scope = function\n")
    pytester.makeconftest(INNER_CONFTEST)
    pytester.makepyfile(
        test_inner=INNER_TESTS.format(storage=str(tmp_path), fuzz_examples=FUZZ_EXAMPLES)
    )
    result = pytester.runpytest_inprocess("-p", "tools.fuzz_profile", "-p", "no:cacheprovider")
    result.assert_outcomes(passed=1)


def test_an_ordinary_run_uses_the_tests_profile_with_no_example_database_and_few_examples() -> None:
    assert settings().database is None
    assert settings().max_examples == TESTS_EXAMPLES
    assert settings.get_current_profile_name() == TESTS_PROFILE


CURRENT_DIGEST = b"c" * 48
GONE_DIGEST = b"g" * 48
CURRENT_KEYS = (
    CURRENT_DIGEST,
    CURRENT_DIGEST + b".secondary",
    CURRENT_DIGEST + b".hypofuzz.corpus",
)
SMALL_LIMIT = 4096


def fill_examples(kept: Path) -> DirectoryBasedExampleDatabase:
    database = DirectoryBasedExampleDatabase(kept / "fuzz" / "examples")
    for index, key in enumerate(CURRENT_KEYS):
        database.save(key, bytes([index]) * 100)
    for index in range(4):
        database.save(GONE_DIGEST + b".secondary", bytes([index]) * 1024)
    return database


def read_files(folder: Path) -> dict[str, bytes]:
    return {
        file.relative_to(folder).as_posix(): file.read_bytes()
        for file in folder.rglob("*")
        if file.is_file()
    }


def measure_folder(folder: Path) -> int:
    return sum(len(data) for data in read_files(folder).values())


def run_limited_round(root: Path, kept: Path, tools: FakeTools, limit: int = SMALL_LIMIT) -> int:
    return main([str(kept)], ENVIRON, root, make_ports(tools, tools), limit)


def test_a_round_past_the_size_drops_only_the_saved_inputs_of_tests_that_are_gone(
    root: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    database = fill_examples(kept)
    before = measure_folder(kept / "fuzz" / "examples")
    tools = FakeTools([PlannedRun((PASSING_CASE,), keys=(CURRENT_DIGEST,))])
    assert run_limited_round(root, kept, tools) == 75
    kept_values = {key: sorted(database.fetch(key)) for key in CURRENT_KEYS}
    assert kept_values == {key: [bytes([index]) * 100] for index, key in enumerate(CURRENT_KEYS)}
    assert list(database.fetch(GONE_DIGEST + b".secondary")) == []
    assert measure_folder(kept / "fuzz" / "examples") < before
    assert sorted(path.name for path in (kept / "fuzz").iterdir()) == [
        "current-keys.txt",
        "examples",
        "results.xml",
    ]


def test_a_round_below_the_size_leaves_the_saved_inputs_unchanged(
    root: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    fill_examples(kept)
    before = read_files(kept / "fuzz" / "examples")
    limit = measure_folder(kept / "fuzz" / "examples")
    tools = FakeTools([PlannedRun((PASSING_CASE,), keys=(CURRENT_DIGEST,))])
    assert run_limited_round(root, kept, tools, limit) == 75
    assert read_files(kept / "fuzz" / "examples") == before


def test_a_round_whose_last_run_breaks_leaves_the_saved_inputs_unchanged(
    root: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    fill_examples(kept)
    before = read_files(kept / "fuzz" / "examples")
    runs = [PlannedRun((PASSING_CASE,), keys=(CURRENT_DIGEST,)), PlannedRun((), code=4)]
    assert run_limited_round(root, kept, FakeTools(runs)) == 1
    assert read_files(kept / "fuzz" / "examples") == before


def test_a_round_whose_fuzzing_breaks_leaves_the_saved_inputs_unchanged(
    root: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    fill_examples(kept)
    before = read_files(kept / "fuzz" / "examples")
    runs = [PlannedRun((PASSING_CASE,), keys=(CURRENT_DIGEST,))]
    tools = FakeTools(runs, fuzz=Finished(2, "Error: no tests"))
    assert run_limited_round(root, kept, tools) == 1
    assert read_files(kept / "fuzz" / "examples") == before


def test_the_keys_an_earlier_run_recorded_are_never_read_again(root: Path, tmp_path: Path) -> None:
    kept = tmp_path / "kept"
    database = fill_examples(kept)
    (kept / "fuzz" / "current-keys.txt").write_text(f"{GONE_DIGEST.hex()}\n")
    assert run_limited_round(root, kept, FakeTools([PlannedRun((PASSING_CASE,))])) == 75
    assert list(database.fetch(GONE_DIGEST + b".secondary")) == []


def test_a_swap_killed_between_its_renames_is_undone_before_the_next_round(
    root: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    fill_examples(kept)
    before = read_files(kept / "fuzz" / "examples")
    (kept / "fuzz" / "examples").rename(kept / "fuzz" / ".examples.stale")
    (kept / "fuzz" / ".examples.fresh").mkdir()
    tools = FakeTools([PlannedRun((PASSING_CASE,), keys=(CURRENT_DIGEST,))])
    assert run_limited_round(root, kept, tools, 10**9) == 75
    assert read_files(kept / "fuzz" / "examples") == before
    assert sorted(path.name for path in (kept / "fuzz").iterdir()) == [
        "current-keys.txt",
        "examples",
        "results.xml",
    ]


def test_a_swap_killed_after_its_renames_keeps_the_fresh_examples(
    root: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    fill_examples(kept)
    before = read_files(kept / "fuzz" / "examples")
    (kept / "fuzz" / ".examples.stale" / "old").mkdir(parents=True)
    tools = FakeTools([PlannedRun((PASSING_CASE,), keys=(CURRENT_DIGEST,))])
    assert run_limited_round(root, kept, tools, 10**9) == 75
    assert read_files(kept / "fuzz" / "examples") == before
    assert not (kept / "fuzz" / ".examples.stale").exists()
