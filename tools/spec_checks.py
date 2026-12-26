import shlex
import subprocess
import sys
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path

from orbit.agent.domain.proofs import SPEC_FOLDER, find_marker_path
from orbit.agent.domain.spec_folder import SpecCommands, list_spec_steps, read_spec_commands
from orbit.agent.domain.verification import VerificationStep

ROOT = Path(__file__).parent.parent
MARKER = find_marker_path(SPEC_FOLDER)
NO_SPEC_FOLDER = "No spec folder; nothing to run."

type Run = Callable[[Sequence[str]], int]


def run_in(root: Path, command: Sequence[str]) -> int:
    return subprocess.run(command, cwd=root, check=False).returncode


def read_marker(root: Path) -> SpecCommands | str | None:
    marker = root / MARKER
    if not marker.is_file():
        return None
    try:
        return read_spec_commands(marker.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        return f"{MARKER} isn't UTF-8."


def run_step(step: VerificationStep, run: Run) -> int:
    print(f"{step.name}: {shlex.join(step.command)}", flush=True)
    return run(step.command)


def run_steps(steps: Sequence[VerificationStep], run: Run) -> int:
    codes = (run_step(step, run) for step in steps)
    return next((code for code in codes if code != 0), 0)


def main(root: Path = ROOT, run: Run | None = None) -> int:
    commands = read_marker(root)
    if commands is None:
        print(NO_SPEC_FOLDER)
        return 0
    if isinstance(commands, str):
        print(commands, file=sys.stderr)
        return 1
    return run_steps(list_spec_steps(commands.commands), run or partial(run_in, root))


if __name__ == "__main__":
    raise SystemExit(main())
