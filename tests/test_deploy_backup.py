import os
import shutil
import stat
import subprocess
import sys
import tarfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

READS = ["deploy/*.sh"]
ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "deploy" / "backup.sh"
HELPERS = (ROOT / "deploy" / "start-runner.sh", ROOT / "deploy" / "process-limits.sh")

FAKE_COMPOSE = f"""#!{sys.executable} -IS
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
"""podman-compose, logging each command and failing those holding ``FAIL``; a ``run`` of ``orbit db
backup /backup/orbit.db`` copies the volume's database into ``/backup``."""

FAKE_PODMAN = """#!/bin/sh
printf 'podman %s\\n' "$*" >> "$BACKUP_LOG"
case "$*" in
    *"$FAIL"*) [ -n "$FAIL" ] && exit 1 ;;
esac
case "$*" in
    ps*)
        case " $* " in
            *" --filter label=io.podman.compose.project=$UP_IN "*) ;;
            *) exit 0 ;;
        esac
        for service in $RUNNING; do
            case " $* " in
                *" --filter label=com.docker.compose.service=$service "*) echo "id-$service" ;;
            esac
        done ;;
    "volume exists "*)
        case " $EXISTING " in
            *" $3 "*) ;;
            *) exit 1 ;;
        esac ;;
    "volume export "*) echo "tar of $3" ;;
esac
exit 0
"""
"""podman, logging each command and failing those holding ``FAIL``: ``ps`` lists each service
``RUNNING`` names for the compose project ``UP_IN`` names, and a volume exists when ``EXISTING``
names it."""

TOOLS = ("dirname", "date", "mkdir", "tar", "sh", "rm", "cmp", "ln", "mv", "grep", "tail", "tr")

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
    status: int
    output: str
    commands: list[str]


def build_sandbox(root: Path) -> Path:
    deploy = root / "deploy"
    deploy.mkdir()
    shutil.copy2(SCRIPT, deploy / SCRIPT.name)
    for helper in HELPERS:
        shutil.copy2(helper, deploy / helper.name)
    (deploy / "orbit-config").mkdir()
    (deploy / "orbit-config" / "token").write_text("t0ken")
    (deploy / ".env").write_text("UID=1000\n")
    (deploy / "grafana.env").write_text("GF_SECURITY_ADMIN_PASSWORD=x\n")
    (root / "home").mkdir()
    (root / "volume").mkdir()
    (root / "volume" / "orbit.db").write_text("store")
    bin_dir = root / "bin"
    bin_dir.mkdir()
    for tool in TOOLS:
        found = shutil.which(tool)
        assert found is not None, tool
        (bin_dir / tool).symlink_to(found)
    for name, script in (("podman-compose", FAKE_COMPOSE), ("podman", FAKE_PODMAN)):
        (bin_dir / name).write_text(script)
        (bin_dir / name).chmod(0o755)
    return root


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    return build_sandbox(tmp_path)


@dataclass(frozen=True)
class Stack:
    running: tuple[str, ...] = (*STORES, "runner")
    volumes: tuple[str, ...] = ALL_VOLUMES
    failing: str = ""
    keep: str | None = None
    up_in: str = "deploy"
    project: str | None = None


UP = Stack()


def run_backup(sandbox: Path, *given: str, stack: Stack = UP, cwd: Path | None = None) -> BackupRun:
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
    [made] = list(backups.iterdir())
    return made


@dataclass(frozen=True)
class MadeBackup:
    run: BackupRun
    folder: Path


@pytest.fixture(scope="module")
def made_backup(tmp_path_factory: pytest.TempPathFactory) -> MadeBackup:
    """One backup of a running stack for the tests that only read what it did."""
    root = build_sandbox(tmp_path_factory.mktemp("made-backup"))
    run = run_backup(root)
    assert run.status == 0, run.output
    return MadeBackup(run, find_backup(root / "home" / "orbit-backups"))


def test_a_backup_holds_the_database_each_volume_and_the_config(made_backup: MadeBackup) -> None:
    backup = made_backup.folder
    assert (backup / "orbit.db").read_text() == "store"
    for volume in ALL_VOLUMES:
        assert (backup / f"{volume}.tar").read_text() == f"tar of deploy_{volume}\n"
    with tarfile.open(backup / "config.tar") as config:
        assert set(config.getnames()) >= {"orbit-config/token", ".env", "grafana.env"}
    assert str(backup) in made_backup.run.output


def test_the_volumes_orbit_rebuilds_are_left_out_of_a_backup(sandbox: Path) -> None:
    rebuildable = ("orbit-checkouts", "orbit-mirrors", "orbit-contracts", "runner-storage")
    run = run_backup(sandbox, stack=Stack(volumes=(*ALL_VOLUMES, *rebuildable)))
    assert run.status == 0, run.output
    backup = find_backup(sandbox / "home" / "orbit-backups")
    assert not [volume for volume in rebuildable if (backup / f"{volume}.tar").exists()]
    assert not [command for command in run.commands if any(v in command for v in rebuildable)]


def test_a_backup_is_readable_by_you_alone_and_named_by_its_time(made_backup: MadeBackup) -> None:
    backup = made_backup.folder
    assert stat.S_IMODE(backup.stat().st_mode) == 0o700
    assert {stat.S_IMODE(path.stat().st_mode) for path in backup.iterdir()} == {0o600}
    assert len(backup.name) == len("20261128T120000")
    assert backup.name[8] == "T"


def test_orbits_database_is_backed_up_with_orbit_in_a_one_off_container(
    made_backup: MadeBackup,
) -> None:
    commands = made_backup.run.commands
    [orbit] = [c for c in commands if c.startswith("podman-compose run")]
    assert "--rm --no-deps" in orbit
    assert orbit.endswith("--entrypoint orbit orbit db backup /backup/orbit.db")
    assert "orbit-state" not in " ".join(commands)


def test_the_runner_is_started_before_the_one_off_run_when_it_isnt_up(sandbox: Path) -> None:
    run = run_backup(sandbox, stack=Stack(running=()))
    assert run.status == 0, run.output
    up = run.commands.index("podman-compose up -d runner")
    [orbit] = [at for at, c in enumerate(run.commands) if c.startswith("podman-compose run")]
    assert up < orbit


def test_a_runner_already_up_is_left_alone(made_backup: MadeBackup) -> None:
    assert not [c for c in made_backup.run.commands if c.startswith("podman-compose up")]
    assert not [c for c in made_backup.run.commands if c.startswith("podman update")]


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


def make_old_backups(backups: Path) -> None:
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


LOKI = "loki-data.tar"
LOKI_BYTES = "tar of deploy_loki-data\n"


def make_earlier(backups: Path, name: str, files: dict[str, str]) -> Path:
    folder = backups / name
    folder.mkdir(mode=0o700, parents=True)
    for file_name, text in files.items():
        (folder / file_name).write_text(text)
        (folder / file_name).chmod(0o600)
    return folder


def list_contents(folder: Path) -> dict[str, tuple[bytes, int]]:
    return {
        str(path.relative_to(folder)): (path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def find_new_backup(backups: Path, earlier: set[str]) -> Path:
    [made] = [path for path in backups.iterdir() if path.name not in earlier]
    return made


def fail_tool(sandbox: Path, tool: str) -> None:
    (sandbox / "bin" / tool).unlink()
    (sandbox / "bin" / tool).write_text("#!/bin/sh\nexit 1\n")
    (sandbox / "bin" / tool).chmod(0o755)


def test_an_unchanged_volume_tar_is_shared_with_the_earlier_backup(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    earlier = make_earlier(backups, "20200101T000000", {LOKI: LOKI_BYTES, "orbit.db": "old"})
    before = list_contents(earlier)
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    backup = find_new_backup(backups, {earlier.name})
    assert os.path.samefile(backup / LOKI, earlier / LOKI)
    assert (backup / LOKI).read_text() == LOKI_BYTES
    assert list_contents(earlier) == before
    assert f"Shared {LOKI} with the earlier backup {earlier}, as it hasn't changed." in run.output
    assert not (backup / f".{LOKI}.sharing").exists()


def test_a_changed_volume_tar_is_stored_in_full(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    earlier = make_earlier(backups, "20200101T000000", {LOKI: "older bytes\n"})
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    backup = find_new_backup(backups, {earlier.name})
    assert not os.path.samefile(backup / LOKI, earlier / LOKI)
    assert (backup / LOKI).read_text() == LOKI_BYTES
    assert (earlier / LOKI).read_text() == "older bytes\n"
    assert f"Shared {LOKI}" not in run.output


@pytest.mark.parametrize("tool", ["ln", "mv"])
def test_a_tar_that_cant_be_linked_is_kept_in_full(sandbox: Path, tool: str) -> None:
    backups = sandbox / "home" / "orbit-backups"
    earlier = make_earlier(backups, "20200101T000000", {LOKI: LOKI_BYTES})
    fail_tool(sandbox, tool)
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    backup = find_new_backup(backups, {earlier.name})
    assert not os.path.samefile(backup / LOKI, earlier / LOKI)
    assert (backup / LOKI).read_text() == LOKI_BYTES
    assert (
        f"Kept {LOKI} in full, as it couldn't be linked to the earlier backup {earlier}."
        in run.output
    )
    assert not (backup / f".{LOKI}.sharing").exists()


def test_the_newest_earlier_backup_holding_the_tar_is_shared_with(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    older = make_earlier(backups, "20200101T000000", {LOKI: LOKI_BYTES})
    newest = make_earlier(backups, "20200102T000000", {"orbit.db": "old"})
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    backup = find_new_backup(backups, {older.name, newest.name})
    assert os.path.samefile(backup / LOKI, older / LOKI)
    assert f"Shared {LOKI} with the earlier backup {older}," in run.output


def test_only_the_newest_earlier_tar_is_compared(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    older = make_earlier(backups, "20200101T000000", {LOKI: LOKI_BYTES})
    newest = make_earlier(backups, "20200102T000000", {LOKI: "older bytes\n"})
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    backup = find_new_backup(backups, {older.name, newest.name})
    assert not os.path.samefile(backup / LOKI, older / LOKI)
    assert (backup / LOKI).stat().st_nlink == 1
    assert f"Shared {LOKI}" not in run.output


def test_a_folder_named_after_the_new_backup_isnt_shared_with(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    future = make_earlier(backups, "29991231T000000", {LOKI: LOKI_BYTES})
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    backup = find_new_backup(backups, {future.name})
    assert (backup / LOKI).stat().st_nlink == 1
    assert "Shared" not in run.output


def test_the_older_folder_is_shared_with_over_one_named_after_the_new_backup(
    sandbox: Path,
) -> None:
    backups = sandbox / "home" / "orbit-backups"
    older = make_earlier(backups, "20200101T000000", {LOKI: LOKI_BYTES})
    future = make_earlier(backups, "29991231T000000", {LOKI: LOKI_BYTES})
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    backup = find_new_backup(backups, {older.name, future.name})
    assert os.path.samefile(backup / LOKI, older / LOKI)
    assert not os.path.samefile(backup / LOKI, future / LOKI)
    assert f"Shared {LOKI} with the earlier backup {older}, as it hasn't changed." in run.output


def make_symlinked_folder(backups: Path, sandbox: Path) -> None:
    target = make_earlier(sandbox, "elsewhere", {LOKI: LOKI_BYTES})
    backups.mkdir()
    (backups / "20200101T000000").symlink_to(target)


def make_undated_folder(backups: Path, sandbox: Path) -> None:
    make_earlier(backups, "notes", {LOKI: LOKI_BYTES})


def make_symlinked_tar(backups: Path, sandbox: Path) -> None:
    target = make_earlier(sandbox, "elsewhere", {LOKI: LOKI_BYTES})
    folder = make_earlier(backups, "20200101T000000", {})
    (folder / LOKI).symlink_to(target / LOKI)


@pytest.mark.parametrize("make", [make_symlinked_folder, make_undated_folder, make_symlinked_tar])
def test_a_tar_outside_a_real_dated_folder_or_behind_a_symlink_isnt_shared(
    sandbox: Path, make: Callable[[Path, Path], None]
) -> None:
    backups = sandbox / "home" / "orbit-backups"
    make(backups, sandbox)
    earlier = {path.name for path in backups.iterdir()}
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    backup = find_new_backup(backups, earlier)
    assert (backup / LOKI).stat().st_nlink == 1
    assert "Shared" not in run.output


def test_a_shared_tar_outlives_the_pruned_backup_it_was_shared_with(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    earlier = make_earlier(backups, "20200101T000000", {LOKI: LOKI_BYTES})
    run = run_backup(sandbox, stack=Stack(keep="1"))
    assert run.status == 0, run.output
    assert not earlier.exists()
    backup = find_backup(backups)
    assert (backup / LOKI).read_text() == LOKI_BYTES
    assert f"Shared {LOKI}" in run.output


def test_a_first_backup_shares_nothing(sandbox: Path) -> None:
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    assert "Shared" not in run.output
    backup = find_backup(sandbox / "home" / "orbit-backups")
    assert {(backup / f"{volume}.tar").stat().st_nlink for volume in ALL_VOLUMES} == {1}
    assert all((backup / f"{volume}.tar").is_file() for volume in ALL_VOLUMES)


def log_cmp(sandbox: Path) -> None:
    found = shutil.which("cmp")
    assert found is not None
    (sandbox / "bin" / "cmp").unlink()
    (sandbox / "bin" / "cmp").write_text(
        f'#!/bin/sh\nprintf \'cmp %s\\n\' "$*" >> "$BACKUP_LOG"\nexec {found} "$@"\n'
    )
    (sandbox / "bin" / "cmp").chmod(0o755)


def test_tars_are_shared_only_after_the_stores_start_again(sandbox: Path) -> None:
    make_earlier(sandbox / "home" / "orbit-backups", "20200101T000000", {LOKI: LOKI_BYTES})
    log_cmp(sandbox)
    run = run_backup(sandbox)
    assert run.status == 0, run.output
    start = run.commands.index("podman-compose start grafana loki tempo prometheus")
    compares = [at for at, c in enumerate(run.commands) if c.startswith("cmp ")]
    assert compares and start < min(compares)


def test_a_failed_export_shares_nothing(sandbox: Path) -> None:
    backups = sandbox / "home" / "orbit-backups"
    earlier = make_earlier(
        backups, "20200101T000000", {"claude-login.tar": "tar of deploy_claude-login\n"}
    )
    log_cmp(sandbox)
    run = run_backup(sandbox, stack=Stack(failing="export deploy_loki-data", keep="1"))
    assert run.status != 0
    assert not [c for c in run.commands if c.startswith("cmp ")]
    assert "Shared" not in run.output
    assert earlier.exists()
