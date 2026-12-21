"""Settings for every test."""

import gc
import itertools
import logging
import os
import re
from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path

import pytest

from orbit.agent.domain.usage import UsageFetch, UsageUnavailable
from orbit.agent.external.directories import CONFIG_DIR_VARIABLE, STATE_DIR_VARIABLE
from orbit.agent.external.usage_api import UsageApi
from tests.local_runtime import LocalRuntime
from tests.stand_ins import stand_in
from tests.telemetry_helpers import close_every_traced

# The tab strip's underline slides for 0.3 s on each activation, and the pilot waits for it;
# tests check where it lands, not the slide. Set before Textual is imported, which reads it then.
os.environ.setdefault("TEXTUAL_ANIMATIONS", "none")

# The tests depend on nothing the machine sets: git finds an identity below every other config, so
# a repository's or a test's own still wins, and requests to the servers a test starts, on any
# address, go straight there rather than to the proxy a habitat's container names.
os.environ["GIT_CONFIG_SYSTEM"] = str(Path(__file__).parent / "fixtures" / "system.gitconfig")
for proxy_variable in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY"):
    os.environ.pop(proxy_variable, None)
    os.environ.pop(proxy_variable.lower(), None)

# Fixtures more than one test module uses.
pytest_plugins = [
    "tests.cli_fakes",
    "tests.git_repo",
    "tests.real_podman",
    "tests.store_views",
    "tests.tls_certs",
]


def pytest_xdist_auto_num_workers(config: pytest.Config) -> int | None:
    """Twice as many workers as CPUs for ``-n auto``, unless
    ``PYTEST_XDIST_AUTO_NUM_WORKERS`` sets the count; ``-n logical`` keeps xdist's count."""
    # Textual's pilot sleeps at least 20 ms after every key and pause until the app goes
    # idle, so a Textual test spends about half its time waiting; a second worker per CPU
    # computes meanwhile.
    if config.option.numprocesses == "logical":
        return None
    if os.environ.get("PYTEST_XDIST_AUTO_NUM_WORKERS"):
        return None
    return 2 * (os.process_cpu_count() or 1)


YOUNG_COLLECTION_THRESHOLD = 50_000
"""How many objects a test allocates, less those freed, between collections of the youngest
generation; Python's default of 2,000 collected every few keys a pilot pressed."""


@pytest.hookimpl(trylast=True)
def pytest_collection_finish(session: pytest.Session) -> None:
    """Have the garbage collector skip what collection built and collect less often."""
    # The modules and tests last the whole run, yet each full collection walked them all again:
    # about a sixth of a worker's time went to the collector. Frozen, they're never collected.
    gc.collect()
    gc.freeze()
    gc.set_threshold(YOUNG_COLLECTION_THRESHOLD, *gc.get_threshold()[1:])


OFFLINE = "offline in tests"
"""Why the usage limits the CLI fetches in tests are unavailable."""


class OfflineUsageApi(UsageApi):
    """The usage API, never fetching: a real fetch would use the login of whoever runs the
    tests, and the network."""

    async def __call__(self) -> UsageFetch:
        return UsageUnavailable(OFFLINE)


@pytest.fixture(autouse=True)
def offline_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have the CLI fetch its usage limits with :class:`OfflineUsageApi`."""
    monkeypatch.setattr("orbit.cli.backend.UsageApi", OfflineUsageApi)


@pytest.fixture(autouse=True)
def answering_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have the CLI reach its runner through :class:`LocalRuntime`, which answers as a runner
    does, so every command that runs agents starts; a test of the runner check puts the real
    client back."""
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: LocalRuntime())


@pytest.fixture(scope="session")
def stand_in_bin(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A directory holding a stand-in ``claude``."""
    directory = tmp_path_factory.mktemp("bin")
    stand_in(directory, "claude")
    return directory


@pytest.fixture(autouse=True)
def stand_in_claude(monkeypatch: pytest.MonkeyPatch, stand_in_bin: Path) -> None:
    """Put a stand-in ``claude`` first on PATH, so a turn that
    :class:`~tests.local_runtime.LocalRuntime` starts here, as a container's command, runs the
    stand-in whether or not whoever runs the tests has Claude Code. A test can still set PATH
    itself."""
    monkeypatch.setenv("PATH", f"{stand_in_bin}{os.pathsep}{os.environ.get('PATH', '')}")


_TMP_PATHS = itertools.count()
"""Numbers this process's tests' directories."""


@pytest.fixture
def tmp_path(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A new directory of the test's own, as pytest's ``tmp_path`` is, but numbered by a count:
    pytest's reads the whole base directory for the next free number, once for every test, and
    every test here has one."""
    name = re.sub(r"\W", "_", request.node.name)[:30]
    path = tmp_path_factory.getbasetemp() / f"{name}{next(_TMP_PATHS)}"
    path.mkdir()
    return path


@pytest.fixture(autouse=True)
def orbit_directories(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Point orbit's state and config directories, and the XDG homes they fall back to, into
    ``tmp_path``, so no test reads or writes the real user's. A test can still set or unset
    each variable itself."""
    monkeypatch.setenv(STATE_DIR_VARIABLE, str(tmp_path / "state"))
    monkeypatch.setenv(CONFIG_DIR_VARIABLE, str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))


@pytest.fixture(autouse=True)
def orbit_log_handlers() -> Iterator[None]:
    """Put back orbit's logger's handlers after each test, so the log lines of telemetry a test
    never closed don't reach the next."""
    logger = logging.getLogger("orbit")
    handlers = list(logger.handlers)
    yield
    logger.handlers[:] = handlers


@pytest.fixture(autouse=True)
def traced_closed() -> Iterator[None]:
    """Close the in-memory telemetry each test made once it ends, so its exporting threads
    don't reach the next, where a loop with another thread about is never told quiet."""
    yield
    close_every_traced()


@pytest.fixture
def state(tmp_path: Path) -> Path:
    """The state directory every test has, unless it sets its own."""
    return tmp_path / "state"


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    """The config directory every test has, unless it sets its own."""
    return tmp_path / "config"


@pytest.fixture
def token_file(config_dir: Path) -> Path:
    """The token file in the config directory."""
    path = config_dir / "token"
    path.parent.mkdir()
    path.write_text("the-token\n")
    return path


@pytest.fixture
def stack() -> ExitStack:
    """An exit stack for what a test serves."""
    return ExitStack()


@pytest.fixture
def no_git_identity(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Git configured with no identity beyond a repository's own config, on any machine: it
    doesn't make an email up from the machine's name, as it does where that name is a full
    one."""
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
"""An SSH that notes its pid, then hangs, as one waiting on a slow server."""


@pytest.fixture
def slow_ssh(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Have git's SSH hang; returns the file it notes its pid in."""
    script = tmp_path / "ssh.sh"
    script.write_text(SLOW_SSH)
    pidfile = tmp_path / "ssh.pid"
    monkeypatch.setenv("GIT_SSH_COMMAND", f"sh {script}")
    monkeypatch.setenv("ORBIT_TEST_PIDFILE", str(pidfile))
    return pidfile
