import shutil
import subprocess
from pathlib import Path

READS = ["deploy/*.sh"]
DEPLOY = Path(__file__).resolve().parent.parent / "deploy"

FAKE_PODMAN = """#!/bin/sh
PROJECT=label=io.podman.compose.project=mine
printf 'podman %s\\n' "$*" >> "$START_LOG"
case "$*" in
    "ps -q --filter $PROJECT --filter label=com.docker.compose.service=runner")
        if [ -f "$START_UP" ]; then printf 'r1\\n'; fi ;;
esac
"""
"""podman, logging each call: compose project ``mine``'s runner is ``r1`` once the file
``START_UP`` exists."""

FAKE_COMPOSE = """#!/bin/sh
printf 'podman-compose %s\\n' "$*" >> "$START_LOG"
[ "$*" != "up -d runner" ] || touch "$START_UP"
"""
"""podman-compose, logging each call; ``up -d runner`` makes the file ``START_UP``."""

TOOLS = ("grep", "tail", "tr", "touch")


def start_downed_runner(tmp_path: Path, env_file: str) -> list[str]:
    """Source ``start-runner.sh`` from a ``deploy/`` with ``env_file`` as its ``.env`` and run
    ``start_runner mine`` with the runner down; return the calls it made."""
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    for script in DEPLOY.glob("*.sh"):
        shutil.copy2(script, deploy / script.name)
    (deploy / ".env").write_text(env_file)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in (("podman", FAKE_PODMAN), ("podman-compose", FAKE_COMPOSE)):
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    for tool in TOOLS:
        found = shutil.which(tool)
        assert found is not None, tool
        (bin_dir / tool).symlink_to(found)
    log = tmp_path / "start.log"
    log.touch()
    bash = shutil.which("bash")
    assert bash is not None
    finished = subprocess.run(
        [bash, "-c", "set -euo pipefail; . ./start-runner.sh; start_runner mine"],
        cwd=deploy,
        env={"PATH": str(bin_dir), "START_LOG": str(log), "START_UP": str(tmp_path / "up")},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert finished.returncode == 0, finished.stdout + finished.stderr
    return log.read_text().splitlines()


def test_start_runner_limits_the_runner_it_starts_to_4096_processes(tmp_path: Path) -> None:
    calls = start_downed_runner(tmp_path, "UID=1000\n")
    started = calls.index("podman-compose up -d runner")
    assert [call for call in calls if call.startswith("podman update ")] == [
        "podman update --pids-limit 4096 r1"
    ]
    assert calls.index("podman update --pids-limit 4096 r1") > started


def test_start_runner_limits_the_runner_to_orbit_runner_pids_in_env(tmp_path: Path) -> None:
    calls = start_downed_runner(tmp_path, "ORBIT_RUNNER_PIDS=6000\n")
    assert [call for call in calls if call.startswith("podman update ")] == [
        "podman update --pids-limit 6000 r1"
    ]
