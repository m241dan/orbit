"""Stand-in for the ``podman`` CLI, driven by a JSON scenario file.

Usage: python fake_podman.py SCENARIO.json SUBCOMMAND [args...]

The scenario maps a subcommand (``run``, ``exec``, ``rm``, ``ps``) to its answer,
``{"stdout": str, "stderr": str, "exit": int, "hang": bool}``, each part optional; a subcommand
the scenario leaves out prints nothing and exits 0. ``exec`` prints its stdin rather than
``stdout``; with ``"hang": true``, an interactive one (``--interactive``, as a command run
is, rather than the ``exec`` that delivers a signal) reads nothing and sleeps instead. Each
run first appends ``{"argv": [...], "env": {...}}`` to ``SCENARIO.json.calls``, ``env``
holding the variables in ``RECORDED_ENV`` that are set.
"""

import json
import os
import shutil
import sys
import time
from pathlib import Path

RECORDED_ENV = ("PODMAN_USERNS", "CONTAINER_HOST")


def record_call(scenario_path: Path) -> None:
    """Append this run's arguments and recorded variables to the scenario's calls."""
    env = {name: os.environ[name] for name in RECORDED_ENV if name in os.environ}
    record = {"argv": sys.argv[2:], "env": env}
    with open(f"{scenario_path}.calls", "a") as calls:
        calls.write(json.dumps(record) + "\n")


def main() -> int:
    scenario_path = Path(sys.argv[1])
    subcommand = sys.argv[2]
    answer = json.loads(scenario_path.read_text()).get(subcommand, {})
    record_call(scenario_path)
    if subcommand == "exec" and "--interactive" in sys.argv and answer.get("hang"):
        time.sleep(60)
    if subcommand == "exec":
        shutil.copyfileobj(sys.stdin.buffer, sys.stdout.buffer)
    else:
        sys.stdout.write(answer.get("stdout", ""))
    sys.stdout.flush()
    sys.stderr.write(answer.get("stderr", ""))
    return int(answer.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main())
