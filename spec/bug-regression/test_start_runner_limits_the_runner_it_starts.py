import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
START_RUNNER = ROOT / "deploy" / "start-runner.sh"

PODMAN_STAND_IN = """#!/bin/sh
PROJECT=label=io.podman.compose.project=deploy
printf 'podman %s\\n' "$*" >> "$STAND_IN_LOG"
case "$*" in
    "ps -q --filter $PROJECT --filter label=com.docker.compose.service=runner")
        if [ -f "$STAND_IN_UP" ]; then printf 'r1\\n'; fi ;;
esac
"""

COMPOSE_STAND_IN = """#!/bin/sh
printf 'podman-compose %s\\n' "$*" >> "$STAND_IN_LOG"
case "$*" in
    "up -d runner") touch "$STAND_IN_UP" ;;
esac
"""


def run_start_runner(tmp_path: Path) -> list[str]:
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    for script in (ROOT / "deploy").glob("*.sh"):
        shutil.copy2(script, deploy / script.name)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in (("podman", PODMAN_STAND_IN), ("podman-compose", COMPOSE_STAND_IN)):
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    for tool in ("dirname", "grep", "tail", "tr", "touch"):
        found = shutil.which(tool)
        assert found is not None, tool
        (bin_dir / tool).symlink_to(found)
    log = tmp_path / "calls.log"
    log.touch()
    bash = shutil.which("bash")
    assert bash is not None
    subprocess.run(
        [bash, "-c", f". ./{START_RUNNER.name} && start_runner deploy"],
        cwd=deploy,
        env={
            "PATH": str(bin_dir),
            "STAND_IN_LOG": str(log),
            "STAND_IN_UP": str(tmp_path / "up"),
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return log.read_text().splitlines()


def test_start_runner_sets_the_process_limit_of_the_runner_it_starts(tmp_path: Path) -> None:
    calls = run_start_runner(tmp_path)
    assert "podman-compose up -d runner" in calls
    started = calls.index("podman-compose up -d runner")
    assert "podman update --pids-limit 4096 r1" in calls[started + 1 :]
