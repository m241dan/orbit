import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from tests.git_repo import git, init_repo
from tools.affected_tests import TestTree
from tools.background_round import (
    CommandResult,
    Finished,
)
from tools.mutation_round import (
    DOMAIN_MODULES_CONTRACT,
    MUTANTS_FOLDER,
    MUTMUT_RESULTS_SUFFIX,
    MUTMUT_RUN,
    RunCommand,
)

RULES_PATH = "src/orbit/agent/domain/rules.py"
RULES_MODULE = "orbit.agent.domain.rules"
RULES_TEST = "tests.test_rules"
RULES = "def is_adult(age: int) -> bool:\n    return age >= 18\n"
ADULT_MUTANT = f"{RULES_MODULE}.x_is_adult__mutmut_1"
ADULT_DIFF = (
    f"--- {RULES_PATH}\n+++ {RULES_PATH}\n@@ -1,2 +1,2 @@\n"
    " def is_adult(age: int) -> bool:\n-    return age >= 18\n+    return age > 18"
)
PACKAGE_INITS = (
    "src/orbit/__init__.py",
    "src/orbit/agent/__init__.py",
    "src/orbit/agent/domain/__init__.py",
    "tests/__init__.py",
)


def word_pyproject(domain_modules: Sequence[str]) -> str:
    modules = ", ".join(f'"{module}"' for module in domain_modules)
    return (
        f'[[tool.importlinter.contracts]]\nname = "{DOMAIN_MODULES_CONTRACT}"\n'
        f"source_modules = [{modules}]\n"
    )


PYPROJECT = word_pyproject(("orbit.agent.domain",))


class FakeClock:
    def __init__(self) -> None:
        self.now = timedelta(0)

    def __call__(self) -> timedelta:
        return self.now


@dataclass
class PlannedMutant:
    line: int
    diff: str
    codes: Sequence[int]


@dataclass
class FakeMutmut:
    """mutmut's process for one source file: ``run`` gives each mutant it runs its next planned
    exit code, the last repeating, and saves them as mutmut does; ``show`` prints its diff. A
    call whose index ``results`` holds returns that instead, and each call moves ``clock`` on by
    ``step``."""

    path: str
    mutants: dict[str, PlannedMutant]
    clock: FakeClock = field(default_factory=FakeClock)
    step: timedelta = timedelta(0)
    results: dict[int, CommandResult] = field(default_factory=dict)
    commands: list[list[str]] = field(default_factory=list)
    timeouts: list[timedelta] = field(default_factory=list)
    runs: dict[str, int] = field(default_factory=dict)
    codes: dict[str, int | None] = field(default_factory=dict)

    def __call__(self, command: Sequence[str], cwd: Path, timeout: timedelta) -> CommandResult:
        index = len(self.commands)
        self.commands.append(list(command[1:]))
        self.timeouts.append(timeout)
        self.clock.now += self.step
        if index in self.results:
            return self.results[index]
        if command[1] == "show":
            return Finished(0, f"# {command[2]}: survived\n{self.mutants[command[2]].diff}\n")
        self.run(cwd, command[1 + len(MUTMUT_RUN) :])
        return Finished(0, "")

    def run(self, stage: Path, names: Sequence[str]) -> None:
        unchecked = [name for name in self.mutants if self.codes.get(name) is None]
        for name in names or unchecked:
            planned = self.mutants[name].codes
            self.codes[name] = planned[min(self.runs.get(name, 0), len(planned) - 1)]
            self.runs[name] = self.runs.get(name, 0) + 1
        results = stage / MUTANTS_FOLDER / f"{self.path}{MUTMUT_RESULTS_SUFFIX}"
        results.parent.mkdir(parents=True, exist_ok=True)
        results.write_text(json.dumps(self.word_results()))

    def word_results(self) -> dict[str, object]:
        spans = {name: [each.line, 0, each.line, 1] for name, each in self.mutants.items()}
        codes = {name: self.codes.get(name) for name in self.mutants}
        return {"exit_code_by_key": codes, "source_span_by_key": spans}

    @property
    def run_count(self) -> int:
        return sum(1 for command in self.commands if command[0] == "run")


class Killed(Exception):
    pass


@dataclass
class StopAtRun:
    """A run port that passes commands on to ``run`` until the ``stop``-th ``mutmut run``, where
    it raises :class:`Killed` instead, as a round killed there would end."""

    run: RunCommand
    stop: int | None = None
    run_count: int = 0

    def __call__(self, command: Sequence[str], cwd: Path, timeout: timedelta) -> CommandResult:
        if command[1] == "run":
            self.run_count += 1
            if self.run_count == self.stop:
                raise Killed
        return self.run(command, cwd, timeout)


def make_tree(
    imports: dict[str, frozenset[str]], import_roots: dict[str, frozenset[str]] | None = None
) -> TestTree:
    return TestTree(
        imports=imports,
        import_roots=import_roots or {},
        test_modules=frozenset(module for module in imports if module.startswith("tests.test_")),
        reads={},
        spawners=frozenset(),
        starters={},
        driver_imports=frozenset(),
        plugins=frozenset(),
    )


RULES_TREE = make_tree({RULES_TEST: frozenset({RULES_MODULE})})


def write_files(root: Path, files: dict[str, str]) -> None:
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)


def commit_all(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


def make_project(root: Path, files: dict[str, str]) -> Path:
    init_repo(root)
    write_files(root, {**dict.fromkeys(PACKAGE_INITS, ""), "pyproject.toml": PYPROJECT, **files})
    commit_all(root, "start")
    return root
