"""A served workspace's agents housed in its habitat as the CLI wires them: their run site's
containers limited to the memory ``[habitats] memory_mb`` says."""

from contextlib import ExitStack
from pathlib import Path

import pytest

from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.storage import StorageSettings
from orbit.agent.external.cloner import Cloner
from orbit.agent.external.served_workspaces import Configuring, ServedWorkspaces
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.cli.backend import Backend, UserConfig, build_habitat_runtime, build_maker

FLAGS = Backend(None, None, None, False, False, new=False, name=None)


@pytest.mark.parametrize(
    ("memory_mb", "limit"),
    [(4096, convert_megabytes(4096)), (0, None), (2048, convert_megabytes(2048))],
)
async def test_run_containers_have_the_habitats_memory_limit(
    store: SqliteStore, repo: Path, tmp_path: Path, memory_mb: int, limit: Memory | None
) -> None:
    habitats = HabitatSettings(runner=f"unix://{tmp_path}/runner.sock", memory_mb=memory_mb)
    user = UserConfig(tmp_path / "config", StorageSettings(), habitats)
    make = build_maker(FLAGS, user, build_habitat_runtime(habitats), pick_session=False)
    configuring = Configuring(user.directory, worktree=True)
    source = ServedWorkspaces(store, make, Cloner(tmp_path / "clones"), configuring=configuring)
    with ExitStack() as stack:
        stack.callback(source.let_go)
        host = await source.open(str(repo))
        await host.close()

    assert host.agents is not None and host.agents.containers is not None
    assert host._run_site is not None
    assert host._run_site.memory == limit
