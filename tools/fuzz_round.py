import hashlib
import os
import re
import shutil
import signal
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import assert_never
from xml.etree import ElementTree

from hypothesis.database import DirectoryBasedExampleDatabase

from orbit.agent.domain.background_findings import (
    FINDINGS_FOLDER,
    MAX_FINDING_BYTES,
    parse_finding_key,
)
from orbit.agent.domain.background_tests import BACKGROUND_SECONDS_VARIABLE, MORE_EXIT
from orbit.wording import CUT_MARK, keep_head_bytes

ROOT = Path(__file__).parent.parent
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools.background_round import (  # noqa: E402
    BAD_BUDGET,
    BROKEN_EXIT,
    Broken,
    Clock,
    CommandResult,
    Finished,
    Stopping,
    TimedOut,
    delete_findings,
    find_kept,
    make_key,
    parse_budget,
    read_monotonic,
    run_process,
    word_broken,
    write_finding,
)
from tools.fuzz_profile import CURRENT_KEYS_FILE, EXAMPLES_FOLDER, STORAGE_VARIABLE  # noqa: E402

FUZZ_FOLDER = "fuzz"
RESULTS_FILE = "results.xml"
TESTS_FOLDER = "tests"
TEST_FILES = "test_*.py"
PLUGIN = "tools.fuzz_profile"
PYTHONPATH_VARIABLE = "PYTHONPATH"
PYTEST_OPTIONS = ("-p", PLUGIN, "-p", "no:cacheprovider", "--numprocesses=0")
RUN_OPTIONS = ("-q", "-m", "hypothesis", "-o", "junit_family=xunit1")
FUZZ_OPTIONS = ("fuzz", "--numprocesses", "1", "--no-dashboard", "--")
RAN_EXITS = frozenset({0, 1})
TERMINATE = Stopping(signal.SIGTERM, timedelta(seconds=3))
LAST_RUN_SHARE = 5
MAX_LAST_RUN = timedelta(minutes=5)
TRACEBACK_LINES_KEPT = 40
MAX_EXAMPLES_BYTES = 64 * 1024 * 1024
FRESH_EXAMPLES = ".examples.fresh"
STALE_EXAMPLES = ".examples.stale"
SAVED_KEYS = DirectoryBasedExampleDatabase._metakeys_name
DIGEST_BYTES = hashlib.sha384().digest_size
DIGEST_LINE = re.compile(rf"[0-9a-f]{{{2 * DIGEST_BYTES}}}")
PROPERTY_IMPORT = re.compile(r"^(?:from|import) hypothesis\b", re.MULTILINE)
ERROR_NAME = re.compile(r"([A-Za-z_][\w.]*)(?::.*)?")
ARGUMENT_LINE = re.compile(r" {4}(\w+)=(\S.*),")
FAILING_MARK = "Failing test case: "
SELF_ARGUMENT = "self"
ASSERTION_ERROR = "AssertionError"
EVERY_TEST_FAILING = "Found a failing input for every test!"
NO_PROPERTY_TESTS = "No property-based tests to fuzz: no file under tests/ imports hypothesis."
TESTS_TOO_SLOW = "The property-based tests didn't finish within the round's time."
NO_FAILING_INPUT = "Hypothesis named no failing input; the traceback shows how the test failed."
UNREADABLE_RESULTS = "pytest's results couldn't be read: {reason}"


@dataclass(frozen=True)
class Failure:
    test: str
    error: str
    message: str
    details: str


@dataclass(frozen=True)
class Fuzzed:
    failing: int


@dataclass(frozen=True)
class Ran:
    output: str


type RoundOutcome = Fuzzed | Broken
type TestsOutcome = Ran | Broken
type RunCommand = Callable[[Sequence[str], Path, timedelta, Mapping[str, str]], CommandResult]


def is_property_test(text: str) -> bool:
    return PROPERTY_IMPORT.search(text) is not None


def find_last_run_reserve(budget: timedelta) -> timedelta:
    return min(budget / LAST_RUN_SHARE, MAX_LAST_RUN)


def build_environ(environ: Mapping[str, str], storage: Path, plugin_root: Path) -> dict[str, str]:
    paths = (str(plugin_root), *filter(None, (environ.get(PYTHONPATH_VARIABLE),)))
    return {
        **environ,
        STORAGE_VARIABLE: str(storage),
        PYTHONPATH_VARIABLE: os.pathsep.join(paths),
    }


def name_test(case: ElementTree.Element) -> str | None:
    file, name = case.get("file"), case.get("name")
    if not file or not name:
        return None
    module = file.removesuffix(".py").replace("/", ".")
    classes = (case.get("classname") or "").removeprefix(module).split(".")
    return "::".join(part for part in (file, *classes, name) if part)


def name_error(message: str) -> str:
    found = ERROR_NAME.fullmatch(next(iter(message.splitlines()), ""))
    return found[1] if found else ASSERTION_ERROR


def read_failure(case: ElementTree.Element) -> Failure | None:
    test, failed = name_test(case), case.find("failure")
    if test is None or failed is None:
        return None
    message = failed.get("message", "")
    return Failure(test, name_error(message), message, failed.text or "")


def parse_failures(text: str) -> tuple[Failure, ...]:
    cases = ElementTree.fromstring(text).iter("testcase")
    return tuple(failure for case in cases if (failure := read_failure(case)) is not None)


def find_mark_line(lines: Sequence[str]) -> int:
    marked = (index for index, line in enumerate(lines) if line.startswith(FAILING_MARK))
    return next(marked, len(lines))


def find_failing_call(message: str) -> str | None:
    lines = message.splitlines()
    start = find_mark_line(lines)
    if start == len(lines):
        return None
    first = lines[start].removeprefix(FAILING_MARK)
    if not first.endswith("("):
        return first
    rest = lines[start + 1 :]
    if ")" not in rest:
        return None
    return "\n".join((first, *rest[: rest.index(")")], ")"))


def is_self_line(line: str) -> bool:
    return line.startswith(f"    {SELF_ARGUMENT}=")


def list_argument_lines(inner: str) -> list[str]:
    return [line for line in inner.split("\n") if line and not is_self_line(line)]


def word_arguments(arguments: Sequence[re.Match[str] | None]) -> str:
    return ", ".join(f"{each[1]}={each[2]}" for each in arguments if each)


def word_example(call: str) -> str:
    inner = call.partition("(")[2].removesuffix(")")
    if "\n" not in inner:
        return f"@example({inner})"
    lines = list_argument_lines(inner)
    arguments = [ARGUMENT_LINE.fullmatch(line) for line in lines]
    if all(arguments):
        return f"@example({word_arguments(arguments)})"
    return "@example(\n" + "\n".join(lines) + "\n)"


def word_error(message: str) -> str:
    lines = message.splitlines()
    return "\n".join(lines[: find_mark_line(lines)]) or "(no message)"


def word_input(call: str | None) -> tuple[str, ...]:
    if call is None:
        return (NO_FAILING_INPUT,)
    return (
        f"The failing input:\n\n```python\n{call}\n```",
        "Add this line to the test's decorators, beside its `@given`, with `example` imported "
        "from `hypothesis`, so the ordinary tests try that input every time:\n\n"
        f"```python\n{word_example(call)}\n```",
    )


def word_traceback(details: str) -> str:
    kept = "\n".join(details.splitlines()[-TRACEBACK_LINES_KEPT:])
    return f"The traceback's end:\n\n```text\n{kept}\n```"


def word_finding(failure: Failure) -> str:
    sections = (
        f"Failing input: {failure.test}",
        f"`{failure.test}` fails with {failure.error} on an input Hypothesis found.",
        f"The error:\n\n```text\n{word_error(failure.message)}\n```",
        *word_input(find_failing_call(failure.message)),
        word_traceback(failure.details),
    )
    return keep_head_bytes("\n\n".join(sections) + "\n", MAX_FINDING_BYTES, CUT_MARK)


def key_failure(failure: Failure) -> str:
    return make_key(failure.test, (failure.error,))


def choose_findings(failures: Sequence[Failure]) -> dict[str, str]:
    return {key_failure(failure): word_finding(failure) for failure in reversed(failures)}


def list_fixed_findings(existing: Iterable[str], current: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(sorted(key for key in existing if key not in current))


def parse_current_keys(text: str) -> frozenset[bytes]:
    return frozenset(
        bytes.fromhex(line) for line in text.splitlines() if DIGEST_LINE.fullmatch(line)
    )


def choose_kept_keys(saved: Iterable[bytes], current: frozenset[bytes]) -> tuple[bytes, ...]:
    return tuple(sorted({key for key in saved if key[:DIGEST_BYTES] in current}))


def word_outcome(outcome: RoundOutcome) -> str:
    match outcome:
        case Fuzzed(failing=0):
            return "Fuzzed the property-based tests: no failing inputs; the next round carries on."
        case Fuzzed(failing=failing):
            return f"Fuzzed the property-based tests: {failing} failing; the next round carries on."
        case Broken(reason=reason, output=output):
            return word_broken(reason, output)
        case _:
            assert_never(outcome)


def find_exit_code(outcome: RoundOutcome) -> int:
    match outcome:
        case Fuzzed():
            return MORE_EXIT
        case Broken():
            return BROKEN_EXIT
        case _:
            assert_never(outcome)


def judge_tests(result: CommandResult) -> TestsOutcome:
    match result:
        case TimedOut():
            return Broken(TESTS_TOO_SLOW)
        case Finished(code=code, output=output) if code in RAN_EXITS:
            return Ran(output)
        case Finished(code=code, output=output):
            return Broken(f"pytest exited {code}.", output)
        case _:
            assert_never(result)


def judge_fuzz(result: CommandResult) -> Broken | None:
    match result:
        case TimedOut():
            return None
        case Finished(output=output) if EVERY_TEST_FAILING in output:
            return None
        case Finished(code=code, output=output):
            return Broken(f"hypothesis fuzz exited {code}.", output)
        case _:
            assert_never(result)


def run_command(
    command: Sequence[str], cwd: Path, timeout: timedelta, environ: Mapping[str, str]
) -> CommandResult:
    return run_process(command, cwd, timeout, environ, TERMINATE)


def list_property_tests(root: Path) -> tuple[str, ...]:
    files = sorted((root / TESTS_FOLDER).rglob(TEST_FILES))
    return tuple(
        file.relative_to(root).as_posix()
        for file in files
        if is_property_test(file.read_text(encoding="utf-8", errors="replace"))
    )


def list_finding_keys(folder: Path) -> tuple[str, ...]:
    names = (file.name for file in folder.iterdir()) if folder.is_dir() else ()
    return tuple(key for name in names if (key := parse_finding_key(name)) is not None)


def measure_bytes(folder: Path) -> int:
    return sum(file.stat().st_size for file in folder.rglob("*") if file.is_file())


def read_current_keys(path: Path) -> frozenset[bytes]:
    try:
        return parse_current_keys(path.read_text(encoding="utf-8", errors="replace"))
    except FileNotFoundError:
        return frozenset()


def copy_examples(source: Path, target: Path, keys: Iterable[bytes]) -> None:
    old, new = DirectoryBasedExampleDatabase(source), DirectoryBasedExampleDatabase(target)
    target.mkdir()
    for key in keys:
        for value in old.fetch(key):
            new.save(key, value)


def settle_examples(storage: Path) -> None:
    """Finish or undo a swap of ``storage``'s examples a killed round left partway, so the
    examples are whole before the round starts."""
    examples, stale = storage / EXAMPLES_FOLDER, storage / STALE_EXAMPLES
    if stale.is_dir() and not examples.exists():
        stale.rename(examples)
    shutil.rmtree(stale, ignore_errors=True)
    shutil.rmtree(storage / FRESH_EXAMPLES, ignore_errors=True)


def find_hypothesis() -> str:
    return str(Path(sys.executable).with_name("hypothesis"))


@dataclass(frozen=True)
class Ports:
    run: RunCommand
    clock: Clock
    python: str
    hypothesis: str


@dataclass(frozen=True)
class Round:
    root: Path
    kept: Path
    ports: Ports
    environ: Mapping[str, str]
    deadline: timedelta
    fuzz_end: timedelta
    tests: tuple[str, ...]
    max_examples_bytes: int

    @property
    def storage(self) -> Path:
        return self.kept / FUZZ_FOLDER

    @property
    def examples(self) -> Path:
        return self.storage / EXAMPLES_FOLDER

    @property
    def current_keys(self) -> Path:
        return self.storage / CURRENT_KEYS_FILE

    @property
    def results(self) -> Path:
        return self.storage / RESULTS_FILE

    @property
    def findings(self) -> Path:
        return self.kept / FINDINGS_FOLDER


REAL_PORTS = Ports(
    run=run_command, clock=read_monotonic, python=sys.executable, hypothesis=find_hypothesis()
)


def read_results(round_: Round) -> tuple[Failure, ...] | Broken:
    try:
        return parse_failures(round_.results.read_text(encoding="utf-8"))
    except (OSError, ElementTree.ParseError) as error:
        return Broken(UNREADABLE_RESULTS.format(reason=error))


def record_findings(round_: Round, failures: Sequence[Failure]) -> Fuzzed:
    current = choose_findings(failures)
    for key, text in current.items():
        write_finding(round_.findings, key, text)
    delete_findings(
        round_.findings, list_fixed_findings(list_finding_keys(round_.findings), current)
    )
    return Fuzzed(len(current))


def run_tests(round_: Round, until: timedelta) -> RoundOutcome:
    round_.results.unlink(missing_ok=True)
    round_.current_keys.unlink(missing_ok=True)
    command = [
        round_.ports.python,
        "-m",
        "pytest",
        *PYTEST_OPTIONS,
        *RUN_OPTIONS,
        f"--junitxml={round_.results}",
        *round_.tests,
    ]
    timeout = until - round_.ports.clock()
    ran = judge_tests(round_.ports.run(command, round_.root, timeout, round_.environ))
    if isinstance(ran, Broken):
        return ran
    failures = read_results(round_)
    if isinstance(failures, Broken):
        return Broken(failures.reason, ran.output)
    return record_findings(round_, failures)


def fuzz_tests(round_: Round) -> Broken | None:
    timeout = round_.fuzz_end - round_.ports.clock() - TERMINATE.grace
    if timeout <= timedelta(0):
        return None
    command = [round_.ports.hypothesis, *FUZZ_OPTIONS, *PYTEST_OPTIONS, *round_.tests]
    return judge_fuzz(round_.ports.run(command, round_.root, timeout, round_.environ))


def compact_examples(round_: Round) -> None:
    if measure_bytes(round_.examples) <= round_.max_examples_bytes:
        return
    saved = DirectoryBasedExampleDatabase(round_.examples).fetch(SAVED_KEYS)
    keys = choose_kept_keys(saved, read_current_keys(round_.current_keys))
    fresh, stale = round_.storage / FRESH_EXAMPLES, round_.storage / STALE_EXAMPLES
    copy_examples(round_.examples, fresh, keys)
    round_.examples.rename(stale)
    fresh.rename(round_.examples)
    shutil.rmtree(stale)


def run_round(round_: Round) -> RoundOutcome:
    first = run_tests(round_, round_.fuzz_end)
    if isinstance(first, Broken):
        return first
    fuzzed = fuzz_tests(round_)
    if fuzzed is not None:
        return fuzzed
    last = run_tests(round_, round_.deadline)
    if isinstance(last, Fuzzed):
        compact_examples(round_)
    return last


@dataclass(frozen=True)
class Limits:
    budget: timedelta
    max_examples_bytes: int


def start_round(
    root: Path, kept: Path, ports: Ports, environ: Mapping[str, str], limits: Limits
) -> RoundOutcome:
    tests = list_property_tests(root)
    if not tests:
        return Broken(NO_PROPERTY_TESTS)
    storage = kept / FUZZ_FOLDER
    storage.mkdir(parents=True, exist_ok=True)
    settle_examples(storage)
    deadline = ports.clock() + limits.budget
    return run_round(
        Round(
            root=root,
            kept=kept,
            ports=ports,
            environ=build_environ(environ, storage, ROOT),
            deadline=deadline,
            fuzz_end=deadline - find_last_run_reserve(limits.budget),
            tests=tests,
            max_examples_bytes=limits.max_examples_bytes,
        )
    )


def main(
    arguments: Sequence[str] = sys.argv[1:],
    environ: Mapping[str, str] = os.environ,
    root: Path = ROOT,
    ports: Ports = REAL_PORTS,
    max_examples_bytes: int = MAX_EXAMPLES_BYTES,
) -> int:
    budget = parse_budget(environ.get(BACKGROUND_SECONDS_VARIABLE))
    if budget is None:
        print(BAD_BUDGET, flush=True)
        return BROKEN_EXIT
    limits = Limits(budget, max_examples_bytes)
    outcome = start_round(root, find_kept(arguments), ports, environ, limits)
    print(word_outcome(outcome), flush=True)
    return find_exit_code(outcome)


if __name__ == "__main__":
    raise SystemExit(main())
