"""``deploy/import-state.sh``: it copies orbit's database from a state directory on the host into
the stack's ``orbit-state`` volume, setting the stack's own aside and stopping the stack's orbit
while it does."""

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "deploy" / "import-state.sh"
HELPER = ROOT / "deploy" / "start-runner.sh"

FAKE_COMPOSE = f"""#!{sys.executable}
import os, subprocess, sys
args = sys.argv[1:]
with open(os.environ["COMPOSE_LOG"], "a") as log:
    log.write("podman-compose " + " ".join(args).replace("\\n", "\\\\n") + "\\n")
if os.environ["COMPOSE_FAIL"] and os.environ["COMPOSE_FAIL"] in " ".join(args):
    sys.exit(1)
if args[:1] == ["run"] and "-c" in args:
    mounts = dict(
        reversed(args[at + 1].split(":", 1)) for at, arg in enumerate(args) if arg == "-v"
    )
    at = args.index("-c")
    script, given = args[at + 1], args[at + 2 :]
    environment = dict(os.environ, ORBIT_STATE_DIR=os.environ["VOLUME"])
    sys.exit(subprocess.run(["sh", "-c", script, *[mounts.get(arg, arg) for arg in given]],
                            env=environment).returncode)
"""
"""podman-compose, logging each command and failing those holding ``COMPOSE_FAIL``; a ``run`` of
a shell script runs it here, with each mount's target read as its source and the volume's state
directory as ``ORBIT_STATE_DIR``."""

FAKE_PODMAN = """#!/bin/sh
case " $* " in
    *" --filter label=io.podman.compose.project=$UP_IN "*) ;;
    *) exit 0 ;;
esac
case "$*" in
    ps*service=orbit) [ -n "$ORBIT_RUNNING" ] && printf '%s\\n' "$ORBIT_RUNNING" ;;
    ps*service=runner) [ -n "$RUNNER_RUNNING" ] && printf '%s\\n' "$RUNNER_RUNNING" ;;
esac
exit 0
"""
"""podman, listing the orbit container's id as running when ``ORBIT_RUNNING`` holds one, and the
runner's when ``RUNNER_RUNNING`` does, each only when asked for it in the compose project ``UP_IN``
names."""

FAKE_ORBIT = """#!/bin/sh
# orbit db backup --state-dir SOURCE TARGET
set -e
[ "$1 $2 $3" = "db backup --state-dir" ] || exit 64
cp "$4/orbit.db" "$5"
echo "Backed up orbit's database to $5."
"""
"""orbit, whose ``db backup`` copies the source's database to the target."""

TOOLS = ("dirname", "date", "mv", "cp")
"""The commands the script and its in-container step run besides podman, linked into the
sandbox so its ``PATH`` holds no real podman."""


@dataclass(frozen=True)
class ImportRun:
    """A run of ``import-state.sh``: its exit status and output, and the podman-compose commands it
    ran, one per line."""

    status: int
    output: str
    compose: list[str]


@dataclass(frozen=True)
class Sandbox:
    """A copy of ``deploy/`` with the import script and its runner helper, a home with a state
    directory holding an ``orbit.db``, the stack's state volume and stand-ins on a ``PATH`` of
    their own."""

    root: Path

    @property
    def deploy(self) -> Path:
        """The copy of ``deploy/``."""
        return self.root / "deploy"

    @property
    def host_state(self) -> Path:
        """The host's state directory, ``~/.local/state/orbit``."""
        return self.root / "home" / ".local" / "state" / "orbit"

    @property
    def volume(self) -> Path:
        """The state directory in the stack's ``orbit-state`` volume."""
        return self.root / "volume"


def install(directory: Path, name: str, script: str) -> None:
    """Put the stand-in ``script`` in ``directory`` as ``name``."""
    path = directory / name
    path.write_text(script)
    path.chmod(0o755)


@pytest.fixture
def sandbox(tmp_path: Path) -> Sandbox:
    """A sandbox whose host database reads ``host``, with an empty volume."""
    made = Sandbox(tmp_path)
    made.deploy.mkdir()
    shutil.copy2(SCRIPT, made.deploy / SCRIPT.name)
    shutil.copy2(HELPER, made.deploy / HELPER.name)
    made.host_state.mkdir(parents=True)
    (made.host_state / "orbit.db").write_text("host")
    made.volume.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in (*TOOLS, "sh"):
        found = shutil.which(tool)
        assert found is not None, tool
        (bin_dir / tool).symlink_to(found)
    install(bin_dir, "podman-compose", FAKE_COMPOSE)
    install(bin_dir, "podman", FAKE_PODMAN)
    install(bin_dir, "orbit", FAKE_ORBIT)
    return made


@dataclass(frozen=True)
class Stack:
    """What the stand-ins answer: the orbit container ``running`` and the runner's ``runner`` when
    each is an id, in the compose project ``up_in``, and podman-compose failing the commands that
    hold ``failing``, when given; ``project`` is ``COMPOSE_PROJECT_NAME``, unset when ``None``."""

    running: str = ""
    runner: str = "runner-id"
    failing: str = ""
    up_in: str = "deploy"
    project: str | None = None


STOPPED = Stack()
"""The stack's orbit stopped and its runner up, with nothing failing."""


def run_import(sandbox: Sandbox, *given: str, stack: Stack = STOPPED) -> ImportRun:
    """Run the import script in ``sandbox`` with ``given``, the stand-ins answering as ``stack``
    says."""
    log = sandbox.root / "compose.log"
    log.unlink(missing_ok=True)
    environment = {
        "HOME": str(sandbox.root / "home"),
        "PATH": str(sandbox.root / "bin"),
        "COMPOSE_LOG": str(log),
        "COMPOSE_FAIL": stack.failing,
        "ORBIT_RUNNING": stack.running,
        "RUNNER_RUNNING": stack.runner,
        "UP_IN": stack.up_in,
        "VOLUME": str(sandbox.volume),
    }
    environment |= {} if stack.project is None else {"COMPOSE_PROJECT_NAME": stack.project}
    bash = shutil.which("bash")
    assert bash is not None
    finished = subprocess.run(
        [bash, str(sandbox.deploy / SCRIPT.name), *given],
        cwd=sandbox.deploy,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return ImportRun(finished.returncode, finished.stdout + finished.stderr, calls)


def kept(volume: Path) -> list[str]:
    """The names of the databases set aside in ``volume``."""
    return sorted(path.name for path in volume.glob("orbit.db.before-import-*"))


def test_the_import_script_is_executable() -> None:
    assert os.access(SCRIPT, os.X_OK)


def test_import_copies_the_hosts_database_into_the_volume(sandbox: Sandbox) -> None:
    run = run_import(sandbox)
    assert run.status == 0, run.output
    assert (sandbox.volume / "orbit.db").read_text() == "host"


def test_import_backs_the_database_up_with_orbit_in_a_one_off_container(sandbox: Sandbox) -> None:
    run = run_import(sandbox)
    [call] = run.compose
    mount = f"-v {sandbox.host_state}:/import"
    assert call.startswith(f"podman-compose run --rm --no-deps {mount} --entrypoint sh orbit -c ")


def test_import_takes_the_state_directory_given(sandbox: Sandbox) -> None:
    other = sandbox.root / "elsewhere"
    other.mkdir()
    (other / "orbit.db").write_text("elsewhere")
    run = run_import(sandbox, str(other))
    assert run.status == 0, run.output
    assert (sandbox.volume / "orbit.db").read_text() == "elsewhere"


def test_import_takes_a_relative_state_directory_from_where_it_was_run(sandbox: Sandbox) -> None:
    run = run_import(sandbox, "../home/.local/state/orbit")
    assert run.status == 0, run.output
    assert f"-v {sandbox.host_state}:/import" in run.compose[0]


def test_import_sets_the_stacks_own_database_aside_rather_than_losing_it(sandbox: Sandbox) -> None:
    (sandbox.volume / "orbit.db").write_text("stack")
    (sandbox.volume / "orbit.db-wal").write_text("stack wal")
    run = run_import(sandbox)
    assert run.status == 0, run.output
    [database, wal] = kept(sandbox.volume)
    assert (sandbox.volume / database).read_text() == "stack"
    assert wal == f"{database}-wal"
    assert (sandbox.volume / wal).read_text() == "stack wal"
    assert not (sandbox.volume / "orbit.db-wal").exists()
    assert database in run.output


def test_import_sets_the_stacks_unsaved_events_aside_with_its_database(sandbox: Sandbox) -> None:
    (sandbox.volume / "orbit.db").write_text("stack")
    (sandbox.volume / "fallback").mkdir()
    (sandbox.volume / "fallback" / "events.jsonl").write_text("{}")
    run_import(sandbox)
    [database, fallback] = kept(sandbox.volume)
    assert fallback == f"{database}-fallback"
    assert (sandbox.volume / fallback / "events.jsonl").read_text() == "{}"
    assert not (sandbox.volume / "fallback").exists()


def test_import_into_an_empty_volume_sets_nothing_aside(sandbox: Sandbox) -> None:
    run_import(sandbox)
    assert kept(sandbox.volume) == []


def test_import_stops_the_stacks_orbit_while_it_runs_and_starts_it_again(sandbox: Sandbox) -> None:
    run = run_import(sandbox, stack=Stack(running="0123abcd"))
    assert run.status == 0, run.output
    assert run.compose[0] == "podman-compose stop orbit"
    assert run.compose[1].startswith("podman-compose run ")
    assert run.compose[2] == "podman-compose start orbit"


def test_import_leaves_a_stopped_orbit_stopped(sandbox: Sandbox) -> None:
    run = run_import(sandbox)
    assert not [call for call in run.compose if " stop " in f"{call} " or " start " in f"{call} "]
    assert "podman-compose up -d" in run.output


def test_import_starts_the_runner_before_the_one_off_run_when_it_isnt_up(
    sandbox: Sandbox,
) -> None:
    run = run_import(sandbox, stack=Stack(runner=""))
    assert run.status == 0, run.output
    assert run.compose[0] == "podman-compose up -d runner"
    assert run.compose[1].startswith("podman-compose run ")


def test_import_leaves_a_runner_already_up_alone(sandbox: Sandbox) -> None:
    run = run_import(sandbox)
    assert not [call for call in run.compose if call.startswith("podman-compose up")]


def test_import_starts_the_runner_when_it_is_up_only_in_another_project(
    sandbox: Sandbox,
) -> None:
    run = run_import(sandbox, stack=Stack(up_in="other"))
    assert run.status == 0, run.output
    assert run.compose[0] == "podman-compose up -d runner"


def test_import_finds_orbit_and_the_runner_in_the_compose_project_named(
    sandbox: Sandbox,
) -> None:
    run = run_import(sandbox, stack=Stack(running="0123abcd", up_in="mine", project="mine"))
    assert run.status == 0, run.output
    assert run.compose[0] == "podman-compose stop orbit"
    assert not [call for call in run.compose if call.startswith("podman-compose up")]


def test_import_starts_orbit_again_even_when_the_copy_fails(sandbox: Sandbox) -> None:
    run = run_import(sandbox, stack=Stack(running="0123abcd", failing="run --rm"))
    assert run.status != 0
    assert run.compose[-1] == "podman-compose start orbit"


def test_import_stops_without_a_database_in_the_state_directory(sandbox: Sandbox) -> None:
    (sandbox.host_state / "orbit.db").unlink()
    run = run_import(sandbox, stack=Stack(running="0123abcd"))
    assert run.status != 0
    assert str(sandbox.host_state / "orbit.db") in run.output
    assert run.compose == []


def test_import_stops_without_podman_compose(sandbox: Sandbox) -> None:
    (sandbox.root / "bin" / "podman-compose").unlink()
    run = run_import(sandbox)
    assert run.status != 0
    assert "podman-compose" in run.output


def test_import_says_sessions_follow_a_project_added_with_the_same_origin(sandbox: Sandbox) -> None:
    run = run_import(sandbox)
    assert "origin" in run.output
    assert "workspace picker" in run.output
    assert "docs/serving/container.md" in run.output
