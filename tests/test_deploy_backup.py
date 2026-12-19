"""``deploy/backup.sh``: it backs the stack up into a new dated folder of its own, orbit's database
safely while orbit runs and each other volume whole, with the stores stopped while theirs are
written, keeping only the newest few backups once a new one has succeeded."""

import os
import shutil
import stat
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "deploy" / "backup.sh"
HELPER = ROOT / "deploy" / "start-runner.sh"

FAKE_COMPOSE = f"""#!{sys.executable}
import os, sys
args = sys.argv[1:]
with open(os.environ["BACKUP_LOG"], "a") as log:
    log.write("podman-compose " + " ".join(args) + "\\n")
if os.environ["FAIL"] and os.environ["FAIL"] in " ".join(args):
    sys.exit(1)
if args[:1] == ["run"] and args[-3:] == ["db", "backup", "/backup/orbit.db"]:
    mounts = dict(
        reversed(args[at + 1].split(":", 1)) for at, arg in enumerate(args) if arg == "-v"
    )
    with open(os.path.join(os.environ["VOLUME"], "orbit.db")) as store:
        with open(os.path.join(mounts["/backup"], "orbit.db"), "w") as backup:
            backup.write(store.read())
"""
"""podman-compose, logging each command and failing those holding ``FAIL``; a ``run`` of
``orbit db backup /backup/orbit.db`` copies the volume's database into the folder mounted at
``/backup``."""

FAKE_PODMAN = f"""#!{sys.executable}
import os, sys
args = sys.argv[1:]
with open(os.environ["BACKUP_LOG"], "a") as log:
    log.write("podman " + " ".join(args) + "\\n")
if os.environ["FAIL"] and os.environ["FAIL"] in " ".join(args):
    sys.exit(1)
if args[:1] == ["ps"]:
    filters = {{args[at + 1] for at, arg in enumerate(args) if arg == "--filter"}}
    service = next(a.rsplit("=", 1)[1] for a in filters if a.startswith("label=com.docker"))
    project = "label=io.podman.compose.project=" + os.environ["UP_IN"]
    if project in filters and service in os.environ["RUNNING"].split():
        print("id-" + service)
elif args[:2] == ["volume", "exists"]:
    sys.exit(0 if args[2] in os.environ["EXISTING"].split() else 1)
elif args[:2] == ["volume", "export"]:
    print("tar of " + args[2])
"""
"""podman, logging each command and failing those holding ``FAIL``: ``ps`` lists the container of
each service named in ``RUNNING`` only when asked for it in the compose project ``UP_IN`` names, by
both labels, a volume exists when ``EXISTING`` names it, and ``volume export``
prints a stand-in for the volume's tar on stdout."""

TOOLS = ("dirname", "date", "mkdir", "tar", "sh", "rm")
"""The commands the script runs besides podman, linked into the sandbox so its ``PATH`` holds no
real podman."""

ALL_VOLUMES = (
    "claude-login",
    "kiro-login",
    "kiro-home",
    "orbit-homes",
    "grafana-data",
    "loki-data",
    "tempo-data",
    "prometheus-data",
)
STORES = ("grafana", "loki", "tempo", "prometheus")


@dataclass(frozen=True)
class BackupRun:
    """A run of ``backup.sh``: its exit status and output, and the podman and podman-compose
    commands it ran, in order."""

    status: int
    output: str
    commands: list[str]


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    """A copy of ``deploy/`` with the backup script, its runner helper, and the files setup.sh
    writes, a home, the stack's state volume holding an ``orbit.db``, and stand-ins on a ``PATH``
    of their own."""
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    shutil.copy2(SCRIPT, deploy / SCRIPT.name)
    shutil.copy2(HELPER, deploy / HELPER.name)
    (deploy / "orbit-config").mkdir()
    (deploy / "orbit-config" / "token").write_text("t0ken")
    (deploy / ".env").write_text("UID=1000\n")
    (deploy / "grafana.env").write_text("GF_SECURITY_ADMIN_PASSWORD=x\n")
    (tmp_path / "home").mkdir()
    (tmp_path / "volume").mkdir()
    (tmp_path / "volume" / "orbit.db").write_text("store")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in TOOLS:
        found = shutil.which(tool)
        assert found is not None, tool
        (bin_dir / tool).symlink_to(found)
    for name, script in (("podman-compose", FAKE_COMPOSE), ("podman", FAKE_PODMAN)):
        (bin_dir / name).write_text(script)
        (bin_dir / name).chmod(0o755)
    return tmp_path


@dataclass(frozen=True)
class Stack:
    """What the stand-ins answer: the services ``running`` up and the stack's ``volumes`` there, in
    the compose project ``up_in``, and the commands holding ``failing`` failing, when it's given;
    ``keep`` is ``KEEP_BACKUPS`` and ``project`` is ``COMPOSE_PROJECT_NAME``, each unset when
    ``None``."""

    running: tuple[str, ...] = (*STORES, "runner")
    volumes: tuple[str, ...] = ALL_VOLUMES
    failing: str = ""
    keep: str | None = None
    up_in: str = "deploy"
    project: str | None = None


UP = Stack()
"""The whole stack up, with every volume there and nothing failing."""


def run_backup(sandbox: Path, *given: str, stack: Stack = UP, cwd: Path | None = None) -> BackupRun:
    """Run the backup script in ``sandbox`` with ``given``, from ``cwd`` (the copy of ``deploy/``
    by default), the stand-ins answering as ``stack`` says."""
    log = sandbox / "backup.log"
    log.unlink(missing_ok=True)
    environment = {
        "HOME": str(sandbox / "home"),
        "PATH": str(sandbox / "bin"),
        "BACKUP_LOG": str(log),
        "FAIL": stack.failing,
        "RUNNING": " ".join(stack.running),
        "UP_IN": stack.up_in,
        "EXISTING": " ".join(f"{stack.up_in}_{volume}" for volume in stack.volumes),
        "VOLUME": str(sandbox / "volume"),
    }
    environment |= {} if stack.keep is None else {"KEEP_BACKUPS": stack.keep}
    environment |= {} if stack.project is None else {"COMPOSE_PROJECT_NAME": stack.project}
    bash = shutil.which("bash")
    assert bash is not None
    finished = subprocess.run(
        [bash, str(sandbox / "deploy" / SCRIPT.name), *given],
        cwd=cwd or sandbox / "deploy",
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    commands = log.read_text().splitlines() if log.exists() else []
    return BackupRun(finished.returncode, finished.stdout + finished.stderr, commands)


def find_backup(backups: Path) -> Path:
    """The one backup folder in ``backups``."""
    [made] = list(backups.iterdir())
    return made


def test_the_script_is_executable() -> None:
    assert os.access(SCRIPT, os.X_OK)


def test_a_backup_holds_the_database_each_volume_and_the_config(sandbox: Path) -> None:
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    backup = find_backup(sandbox / "home" / "orbit-backups")
    assert (backup / "orbit.db").read_text() == "store"
    for volume in ALL_VOLUMES:
        assert (backup / f"{volume}.tar").read_text() == f"tar of deploy_{volume}\n"
    with tarfile.open(backup / "config.tar") as config:
        assert set(config.getnames()) >= {"orbit-config/token", ".env", "grafana.env"}
    assert str(backup) in run.output


def test_the_volumes_orbit_rebuilds_are_left_out_of_a_backup(sandbox: Path) -> None:
    rebuildable = ("orbit-checkouts", "orbit-mirrors", "orbit-contracts", "runner-storage")
    run = run_backup(sandbox, stack=Stack(volumes=(*ALL_VOLUMES, *rebuildable)))
    assert run.status == 0, run.output
    backup = find_backup(sandbox / "home" / "orbit-backups")
    assert not [volume for volume in rebuildable if (backup / f"{volume}.tar").exists()]
    assert not [command for command in run.commands if any(v in command for v in rebuildable)]


def test_a_backup_is_readable_by_you_alone_and_named_by_its_time(sandbox: Path) -> None:
    run_backup(sandbox)
    backup = find_backup(sandbox / "home" / "orbit-backups")
    assert stat.S_IMODE(backup.stat().st_mode) == 0o700
    # Logins, keys and the store inside are private too, whatever the folder's copied into.
    assert {stat.S_IMODE(path.stat().st_mode) for path in backup.iterdir()} == {0o600}
    assert len(backup.name) == len("20261128T120000")
    assert backup.name[8] == "T"


def test_orbits_database_is_backed_up_with_orbit_in_a_one_off_container(sandbox: Path) -> None:
    run = run_backup(sandbox)
    [orbit] = [c for c in run.commands if c.startswith("podman-compose run")]
    assert "--rm --no-deps" in orbit
    assert orbit.endswith("--entrypoint orbit orbit db backup /backup/orbit.db")
    assert "orbit-state" not in " ".join(run.commands)  # Its database is the backup's orbit.db.


def test_the_runner_is_started_before_the_one_off_run_when_it_isnt_up(sandbox: Path) -> None:
    run = run_backup(sandbox, stack=Stack(running=()))
    assert run.status == 0, run.output
    up = run.commands.index("podman-compose up -d runner")
    [orbit] = [at for at, c in enumerate(run.commands) if c.startswith("podman-compose run")]
    assert up < orbit


def test_a_runner_already_up_is_left_alone(sandbox: Path) -> None:
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    assert not [c for c in run.commands if c.startswith("podman-compose up")]


def test_a_runner_up_in_another_project_doesnt_stop_the_runner_starting(sandbox: Path) -> None:
    run = run_backup(sandbox, stack=Stack(up_in="other"))
    assert run.status == 0, run.output
    assert "podman-compose up -d runner" in run.commands


def test_a_runner_already_up_in_the_compose_project_named_is_left_alone(sandbox: Path) -> None:
    run = run_backup(sandbox, stack=Stack(up_in="mine", project="mine"))
    assert run.status == 0, run.output
    assert not [c for c in run.commands if c.startswith("podman-compose up")]
    assert "podman-compose stop grafana loki tempo prometheus" in run.commands
    assert "podman volume export mine_loki-data" in run.commands


def test_the_backup_goes_into_the_folder_given_from_where_it_was_run(sandbox: Path) -> None:
    run = run_backup(sandbox, "kept", cwd=sandbox / "home")
    assert run.status == 0, run.output
    assert (find_backup(sandbox / "home" / "kept") / "orbit.db").exists()


def test_the_running_stores_stop_while_their_volumes_export_and_start_again(
    sandbox: Path,
) -> None:
    run = run_backup(sandbox, stack=Stack(running=("loki", "tempo")))
    stop = run.commands.index("podman-compose stop loki tempo")
    exports = [at for at, c in enumerate(run.commands) if c.startswith("podman volume export")]
    start = run.commands.index("podman-compose start loki tempo")
    assert stop < min(exports) and max(exports) < start


def test_a_stopped_stack_stays_stopped(sandbox: Path) -> None:
    run = run_backup(sandbox, stack=Stack(running=()))
    assert run.status == 0, run.output
    assert not [
        c for c in run.commands if c.startswith(("podman-compose stop", "podman-compose start"))
    ]


def test_the_stores_start_again_even_when_an_export_fails(sandbox: Path) -> None:
    run = run_backup(sandbox, stack=Stack(failing="export deploy_loki-data"))
    assert run.status != 0
    assert run.commands[-1] == "podman-compose start grafana loki tempo prometheus"


def test_a_volume_the_stack_never_made_is_skipped_and_said(sandbox: Path) -> None:
    run = run_backup(
        sandbox, stack=Stack(volumes=tuple(v for v in ALL_VOLUMES if v != "kiro-login"))
    )
    assert run.status == 0, run.output
    assert not (find_backup(sandbox / "home" / "orbit-backups") / "kiro-login.tar").exists()
    assert "deploy_kiro-login" in run.output


def test_a_config_without_grafana_env_is_backed_up_without_it(sandbox: Path) -> None:
    (sandbox / "deploy" / "grafana.env").unlink()
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    with tarfile.open(find_backup(sandbox / "home" / "orbit-backups") / "config.tar") as config:
        assert "grafana.env" not in config.getnames()


def test_a_failed_database_backup_stops_the_backup_before_touching_the_stores(
    sandbox: Path,
) -> None:
    run = run_backup(sandbox, stack=Stack(failing="db backup"))
    assert run.status != 0
    assert not [c for c in run.commands if "stop" in c or "export" in c]


def test_without_podman_compose_it_says_so_and_writes_nothing(sandbox: Path) -> None:
    (sandbox / "bin" / "podman-compose").unlink()
    run = run_backup(sandbox)
    assert run.status != 0
    assert "podman-compose isn't installed" in run.output
    assert not (sandbox / "home" / "orbit-backups").exists()


OLD_BACKUPS = ("20200101T000000", "20200102T000000", "20200103T000000", "20200104T000000")
"""Earlier backups' folders, oldest first, all older than any backup a run makes."""


def make_old_backups(backups: Path) -> None:
    """Make ``OLD_BACKUPS`` in ``backups``, each holding a file, beside a folder of another name."""
    for name in (*OLD_BACKUPS, "notes"):
        (backups / name).mkdir(parents=True)
        (backups / name / "orbit.db").write_text(name)


def test_a_successful_backup_keeps_only_the_newest_backups(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    make_old_backups(backups)
    run = run_backup(sandbox, stack=Stack(keep="2"))
    assert run.status == 0, run.output
    names = sorted(path.name for path in backups.iterdir())
    assert names[:1] == [OLD_BACKUPS[-1]] and names[-1] == "notes" and len(names) == 3
    assert (backups / names[1] / "config.tar").exists()


def test_seven_backups_are_kept_by_default(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    for day in range(1, 10):
        (backups / f"202001{day:02}T000000").mkdir(parents=True)
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    assert sorted(path.name for path in backups.iterdir())[0] == "20200104T000000"
    assert len(list(backups.iterdir())) == 7


def test_a_zero_padded_keep_counts_in_decimal(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    for day in range(1, 10):
        (backups / f"202001{day:02}T000000").mkdir(parents=True)
    run = run_backup(sandbox, stack=Stack(keep="08"))
    assert run.status == 0, run.output
    assert sorted(path.name for path in backups.iterdir())[0] == "20200103T000000"
    assert len(list(backups.iterdir())) == 8


def test_keeping_zero_backups_keeps_them_all(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    make_old_backups(backups)
    run = run_backup(sandbox, stack=Stack(keep="0"))
    assert run.status == 0, run.output
    assert len(list(backups.iterdir())) == len(OLD_BACKUPS) + 2


def test_a_failed_export_prunes_no_backup(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    make_old_backups(backups)
    run = run_backup(sandbox, stack=Stack(failing="export deploy_loki-data", keep="1"))
    assert run.status != 0
    assert {*OLD_BACKUPS, "notes"} <= {path.name for path in backups.iterdir()}


def test_pruning_leaves_symlinks_and_what_they_point_to(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    target = sandbox / "elsewhere"
    target.mkdir()
    (target / "orbit.db").write_text("keep me")
    backups.mkdir()
    (backups / "20200101T000000").symlink_to(target)
    run = run_backup(sandbox, stack=Stack(keep="1"))
    assert run.status == 0, run.output
    assert (backups / "20200101T000000").is_symlink()
    assert (target / "orbit.db").read_text() == "keep me"


@pytest.mark.parametrize("keep", ["-1", "two", "3x"])
def test_a_keep_that_isnt_a_count_is_refused_before_backing_up(sandbox: Path, keep: str) -> None:
    run = run_backup(sandbox, stack=Stack(keep=keep))
    assert run.status != 0
    assert "KEEP_BACKUPS" in run.output
    assert not run.commands
