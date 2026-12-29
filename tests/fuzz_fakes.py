from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from xml.sax.saxutils import quoteattr

from tests.mutation_fakes import FakeClock, Killed
from tools.background_round import CommandResult, Finished, TimedOut
from tools.fuzz_profile import STORAGE_VARIABLE
from tools.fuzz_round import RunCommand

JUNIT_OPTION = "--junitxml="
CURRENT_KEYS = "current-keys.txt"
PLANTED_TEST = "tests/test_planted.py::test_halve_never_raises"
PLANTED_MESSAGE = (
    "ValueError: planted\n"
    "Failing test case: test_halve_never_raises(\n"
    "    value=3,\n"
    ")\n"
    "Explanation:\n"
    "    This is the first line which was always and only run by failing test cases:\n"
    "        planted.py:3"
)


@dataclass(frozen=True)
class Case:
    file: str
    name: str
    classname: str = ""
    message: str | None = None
    details: str = ""


PLANTED_CASE = Case(
    "tests/test_planted.py",
    "test_halve_never_raises",
    "tests.test_planted",
    PLANTED_MESSAGE,
    "E   ValueError: planted",
)
PASSING_CASE = Case("tests/test_planted.py", "test_halve_never_raises", "tests.test_planted")


def word_case(case: Case) -> str:
    attributes = (
        f"classname={quoteattr(case.classname)} name={quoteattr(case.name)} "
        f'file={quoteattr(case.file)} line="3"'
    )
    if case.message is None:
        return f"<testcase {attributes} />"
    details = case.details.replace("&", "&amp;").replace("<", "&lt;")
    return (
        f"<testcase {attributes}><failure message={quoteattr(case.message)}>{details}"
        "</failure></testcase>"
    )


def word_results(cases: Sequence[Case]) -> str:
    body = "".join(word_case(case) for case in cases)
    return (
        '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests">'
        f'<testsuite name="pytest">{body}</testsuite></testsuites>'
    )


def write_keys(storage: Path, keys: Sequence[bytes]) -> None:
    (storage / CURRENT_KEYS).write_text("".join(f"{key.hex()}\n" for key in keys))


@dataclass(frozen=True)
class PlannedRun:
    cases: tuple[Case, ...]
    code: int = 0
    writes: bool = True
    keys: tuple[bytes, ...] | None = None


@dataclass
class FakeTools:
    """pytest and ``hypothesis fuzz`` for the fuzz round. Each pytest run writes the junit
    results of the next of ``runs``, the last repeating, records its ``keys`` as the plugin does
    when it has some, and exits with its code. ``fuzz`` is
    what fuzzing returns; left ``None``, it never ends, so it runs until its timeout, moving
    ``clock`` on by all of it, and is stopped. Each pytest run moves ``clock`` on by ``step``."""

    runs: Sequence[PlannedRun]
    clock: FakeClock = field(default_factory=FakeClock)
    step: timedelta = timedelta(seconds=1)
    fuzz: CommandResult | None = None
    commands: list[list[str]] = field(default_factory=list)
    timeouts: list[timedelta] = field(default_factory=list)
    environs: list[Mapping[str, str]] = field(default_factory=list)
    ended: list[timedelta] = field(default_factory=list)
    test_runs: int = 0

    def __call__(
        self, command: Sequence[str], cwd: Path, timeout: timedelta, environ: Mapping[str, str]
    ) -> CommandResult:
        self.commands.append(list(command))
        self.timeouts.append(timeout)
        self.environs.append(environ)
        result = self.run_tests(command, environ) if "pytest" in command else self.run_fuzz(timeout)
        self.ended.append(self.clock.now)
        return result

    def run_tests(self, command: Sequence[str], environ: Mapping[str, str]) -> CommandResult:
        planned = self.runs[min(self.test_runs, len(self.runs) - 1)]
        self.test_runs += 1
        self.clock.now += self.step
        if planned.writes:
            results = next(each for each in command if each.startswith(JUNIT_OPTION))
            Path(results.removeprefix(JUNIT_OPTION)).write_text(word_results(planned.cases))
        if planned.keys is not None:
            write_keys(Path(environ[STORAGE_VARIABLE]), planned.keys)
        return Finished(planned.code, "pytest's output\n")

    def run_fuzz(self, timeout: timedelta) -> CommandResult:
        if self.fuzz is not None:
            return self.fuzz
        self.clock.now += timeout
        return TimedOut()


def is_fuzzing(command: Sequence[str]) -> bool:
    return "fuzz" in command


def is_testing(command: Sequence[str]) -> bool:
    return "pytest" in command


@dataclass
class StopAtCommand:
    """A run port that passes commands on to ``run`` until the ``stop``-th command ``matches``
    picks, where it raises :class:`Killed` instead, as a round killed there would end."""

    run: RunCommand
    matches: Callable[[Sequence[str]], bool]
    stop: int = 1
    seen: int = 0

    def __call__(
        self, command: Sequence[str], cwd: Path, timeout: timedelta, environ: Mapping[str, str]
    ) -> CommandResult:
        if self.matches(command):
            self.seen += 1
            if self.seen == self.stop:
                raise Killed
        return self.run(command, cwd, timeout, environ)
