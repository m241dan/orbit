"""Stand-in for the ``podman`` CLI, driven by a JSON scenario file.

Usage: python fake_podman.py SCENARIO.json SUBCOMMAND [args...]

The scenario maps a subcommand (``run``, ``exec``, ``rm``, ``ps``) to its answer,
``{"stdout": str, "stderr": str, "exit": int, "hang": bool}``, each part optional; a subcommand
the scenario leaves out prints nothing and exits 0. ``exec`` prints its stdin rather than
``stdout``, which only one not ``--interactive``, as a listing of processes is, prints after
it; with ``"hang": true``, an interactive one (``--interactive``, as a command run
is, rather than the ``exec`` that delivers a signal) reads nothing and sleeps instead. With
``"local": true``, ``exec`` runs its command here, the host standing in for the container: an
interactive one starts in a session of its own after ``"delay"`` seconds, outliving this client
as a server-side exec session does, and the client exits as it does; any other runs to its end.
``build`` writes its answer's ``"iid"``, when given, to the ``--iidfile`` it's handed. An
``exec`` not run locally, once its stdin ends, appends ``{"argv": [...], "stdin": str}`` to
``SCENARIO.json.stdin``.
Each run appends ``{"argv": [...], "env": {...}, "group": int, "live_groups": [...]}`` to
``SCENARIO.json.calls``, ``env`` holding the variables in ``RECORDED_ENV`` that are set,
``group`` this run's process group and ``live_groups`` the groups of earlier runs that still
have a process, and for a ``build`` also ``"dockerfile"``, the text of its ``--file``; a local
interactive ``exec`` appends it once its command is started, the others first.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

RECORDED_ENV = ("PODMAN_USERNS", "CONTAINER_HOST")


# Starts the command after ``$0`` seconds, as a server-side exec session may.
DELAYED = 'sleep "$0"; exec "$@"'

EXEC_OPTIONS_WITH_VALUES = ("--workdir", "--env")


def is_group_live(group: int) -> bool:
    """Whether process group ``group`` still has a process."""
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    return True


def read_groups(calls_path: Path) -> set[int]:
    """The process groups of the runs recorded in ``calls_path``; none when there are none."""
    if not calls_path.exists():
        return set()
    return {json.loads(line)["group"] for line in calls_path.read_text().splitlines()}


def record_call(scenario_path: Path, extra: dict[str, object] | None = None) -> None:
    """Append this run's arguments, recorded variables and process group, the earlier runs'
    groups still live, and ``extra``, to the scenario's calls."""
    calls_path = Path(f"{scenario_path}.calls")
    env = {name: os.environ[name] for name in RECORDED_ENV if name in os.environ}
    record = {
        "argv": sys.argv[2:],
        "env": env,
        "group": os.getpgrp(),
        "live_groups": sorted(filter(is_group_live, read_groups(calls_path))),
        **(extra or {}),
    }
    with open(calls_path, "a") as calls:
        calls.write(json.dumps(record) + "\n")


def find_command(arguments: list[str]) -> list[str]:
    """The command an ``exec``'s ``arguments``, those after ``exec``, run: what follows the
    options and the container."""
    if arguments[0] == "--interactive":
        return find_command(arguments[1:])
    if arguments[0] in EXEC_OPTIONS_WITH_VALUES:
        return find_command(arguments[2:])
    return arguments[1:]


def run_locally(scenario_path: Path, answer: dict[str, object]) -> int:
    """Run the ``exec``'s command here, as the scenario's ``local`` answer says, and return its
    exit status."""
    command = find_command(sys.argv[3:])
    if "--interactive" not in sys.argv:
        record_call(scenario_path)
        return subprocess.run(command).returncode
    delayed = ["sh", "-c", DELAYED, str(answer.get("delay", 0)), *command]
    started = subprocess.Popen(delayed, start_new_session=True)
    record_call(scenario_path)
    return started.wait()


def answer_exec(scenario_path: Path, answer: dict[str, object]) -> None:
    """Print the stdin of an ``exec`` not run locally, having hung first if ``answer`` says so,
    and record it once it ends; then, for one not interactive, its answer's ``stdout``."""
    if "--interactive" in sys.argv and answer.get("hang"):
        time.sleep(60)
    received = bytearray()
    while chunk := os.read(sys.stdin.fileno(), 65536):
        sys.stdout.buffer.write(chunk)
        received += chunk
    record = {"argv": sys.argv[2:], "stdin": received.decode(errors="replace")}
    with open(f"{scenario_path}.stdin", "a") as stdins:
        stdins.write(json.dumps(record) + "\n")
    if "--interactive" not in sys.argv:
        sys.stdout.write(str(answer.get("stdout", "")))


def option_value(name: str) -> str | None:
    """The value given to the option ``name`` among this run's arguments, if it's given."""
    arguments = sys.argv[3:]
    return arguments[arguments.index(name) + 1] if name in arguments else None


def answer_build(scenario_path: Path, answer: dict[str, object]) -> None:
    """Record a ``build`` with the text of its Dockerfile, and write its answer's image id to
    its ``--iidfile``."""
    dockerfile = option_value("--file")
    text = Path(dockerfile).read_text() if dockerfile and Path(dockerfile).exists() else None
    record_call(scenario_path, {"dockerfile": text})
    image_id_file = option_value("--iidfile")
    if image_id_file and "iid" in answer:
        Path(image_id_file).write_text(str(answer["iid"]))


def main() -> int:
    scenario_path = Path(sys.argv[1])
    subcommand = sys.argv[2]
    answer = json.loads(scenario_path.read_text()).get(subcommand, {})
    if subcommand == "exec" and answer.get("local"):
        return run_locally(scenario_path, answer)
    if subcommand == "build":
        answer_build(scenario_path, answer)
    else:
        record_call(scenario_path)
    if subcommand == "exec":
        answer_exec(scenario_path, answer)
    else:
        sys.stdout.write(answer.get("stdout", ""))
    sys.stdout.flush()
    sys.stderr.write(answer.get("stderr", ""))
    return int(answer.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main())
