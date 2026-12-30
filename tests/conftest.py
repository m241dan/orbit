import gc
import itertools
import logging
import os
import re
from collections.abc import Generator, Iterator
from contextlib import ExitStack
from pathlib import Path

import pytest
from hypothesis import settings

from orbit.agent.domain.usage import UsageFetch, UsageUnavailable
from orbit.agent.external.directories import CONFIG_DIR_VARIABLE, STATE_DIR_VARIABLE
from orbit.agent.external.usage_api import UsageApi
from tests.local_runtime import LocalRuntime
from tests.stand_ins import stand_in
from tests.telemetry_helpers import close_every_traced
from tests.tmp_paths import PHASE_OUTCOMES, clear_tmp_path
from tests.worker_cap import cap_explicit_workers


def _ignore_what_the_machine_sets() -> None:
    os.environ["GIT_CONFIG_SYSTEM"] = str(Path(__file__).parent / "fixtures" / "system.gitconfig")
    for proxy_variable in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY"):
        os.environ.pop(proxy_variable, None)
        os.environ.pop(proxy_variable.lower(), None)


_ignore_what_the_machine_sets()

TESTS_PROFILE = "orbit-tests"
"""The Hypothesis profile the tests run under: no example database, so a run never replays
examples an earlier one saved, and a few examples per property, so each stays a quick check. The
fuzz round's plugin, ``tools/fuzz_profile.py``, loads its own over it."""

TESTS_EXAMPLES = 25
"""How many examples each property-based test tries in an ordinary run; the fuzz round runs them
for longer."""

settings.register_profile(
    TESTS_PROFILE, parent=settings(), database=None, max_examples=TESTS_EXAMPLES
)
settings.load_profile(TESTS_PROFILE)

pytest_plugins = [
    "pytester",
    "tests.certs_helpers",
    "tests.cli_fakes",
    "tests.git_repo",
    "tests.real_podman",
    "tests.store_views",
    "tests.tls_certs",
]


WORKERS_PER_CPU = 2
"""How many workers ``-n auto`` starts per CPU: Textual's pilot sleeps at least 20 ms after every
key and pause until the app goes idle, so a Textual test spends about half its time waiting, and a
second worker per CPU computes meanwhile."""


def pytest_xdist_auto_num_workers(config: pytest.Config) -> int | None:
    if config.option.numprocesses == "logical":
        return None
    if os.environ.get("PYTEST_XDIST_AUTO_NUM_WORKERS"):
        return None
    return WORKERS_PER_CPU * (os.process_cpu_count() or 1)


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config: pytest.Config) -> None:
    cap_explicit_workers(config)


YOUNG_COLLECTION_THRESHOLD = 50_000
"""How many objects a test allocates, less those freed, between collections of the youngest
generation; Python's default of 2,000 collected every few keys a pilot pressed."""


@pytest.hookimpl(trylast=True)
def pytest_collection_finish(session: pytest.Session) -> None:
    gc.collect()
    gc.freeze()
    gc.set_threshold(YOUNG_COLLECTION_THRESHOLD, *gc.get_threshold()[1:])


OFFLINE = "offline in tests"


class OfflineUsageApi(UsageApi):
    async def __call__(self) -> UsageFetch:
        return UsageUnavailable(OFFLINE)


@pytest.fixture(autouse=True)
def offline_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("orbit.cli.backend.UsageApi", OfflineUsageApi)


@pytest.fixture(autouse=True)
def answering_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have the CLI reach its runner through :class:`LocalRuntime`, so every command that runs
    agents starts; a test of the runner check puts the real client back."""
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: LocalRuntime())


@pytest.fixture(scope="session")
def stand_in_bin(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("bin")
    stand_in(directory, "claude")
    return directory


@pytest.fixture(autouse=True)
def stand_in_claude(monkeypatch: pytest.MonkeyPatch, stand_in_bin: Path) -> None:
    """Put a stand-in ``claude`` first on PATH, so a turn :class:`~tests.local_runtime.LocalRuntime`
    starts here runs it; a test can still set PATH itself."""
    monkeypatch.setenv("PATH", f"{stand_in_bin}{os.pathsep}{os.environ.get('PATH', '')}")


_TMP_PATHS = itertools.count()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(
    item: pytest.Item,
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    item.stash.setdefault(PHASE_OUTCOMES, []).append(report.passed)
    return report


@pytest.fixture
def tmp_path(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Path]:
    name = re.sub(r"\W", "_", request.node.name)[:30]
    path = tmp_path_factory.getbasetemp() / f"{name}{next(_TMP_PATHS)}"
    path.mkdir()
    yield path
    retention_policy = str(request.config.getini("tmp_path_retention_policy"))
    clear_tmp_path(path, retention_policy, request.node.stash.get(PHASE_OUTCOMES, []))


@pytest.fixture(autouse=True)
def orbit_directories(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(STATE_DIR_VARIABLE, str(tmp_path / "state"))
    monkeypatch.setenv(CONFIG_DIR_VARIABLE, str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))


@pytest.fixture(autouse=True)
def orbit_log_handlers() -> Iterator[None]:
    logger = logging.getLogger("orbit")
    handlers = list(logger.handlers)
    yield
    logger.handlers[:] = handlers


@pytest.fixture(autouse=True)
def traced_closed() -> Iterator[None]:
    yield
    close_every_traced()


@pytest.fixture
def state(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    return tmp_path / "config"


@pytest.fixture
def token_file(config_dir: Path) -> Path:
    path = config_dir / "token"
    path.parent.mkdir()
    path.write_text("the-token\n")
    return path


@pytest.fixture
def stack() -> ExitStack:
    return ExitStack()


@pytest.fixture
def no_git_identity(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    empty = tmp_path / "empty-gitconfig"
    empty.write_text("[user]\n\tuseConfigOnly = true\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(empty))
    monkeypatch.setenv("EMAIL", "")
    for name in ("AUTHOR", "COMMITTER"):
        for part in ("NAME", "EMAIL"):
            monkeypatch.delenv(f"GIT_{name}_{part}", raising=False)


SLOW_SSH = 'echo $$ > "$ORBIT_TEST_PIDFILE"\nexec sleep 30\n'


@pytest.fixture
def slow_ssh(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Have git's SSH hang; returns the file it notes its pid in."""
    script = tmp_path / "ssh.sh"
    script.write_text(SLOW_SSH)
    pidfile = tmp_path / "ssh.pid"
    monkeypatch.setenv("GIT_SSH_COMMAND", f"sh {script}")
    monkeypatch.setenv("ORBIT_TEST_PIDFILE", str(pidfile))
    return pidfile


@pytest.fixture
def unwritable(tmp_path: Path) -> Iterator[Path]:
    state = tmp_path / "state"
    state.mkdir()
    state.chmod(0o500)
    yield state
    state.chmod(0o700)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    return root
