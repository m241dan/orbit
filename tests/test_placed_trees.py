from contextlib import ExitStack
from pathlib import Path

import pytest

from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.memory import MemorySizes, convert_megabytes
from orbit.agent.domain.storage import StorageSettings
from orbit.agent.external.built_in_roles import read_run_command_advice
from orbit.agent.external.cloner import Cloner
from orbit.agent.external.served_workspaces import Configuring, ServedWorkspaces
from orbit.agent.external.spec_copy_files import SpecCopyFiles
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.cli.backend import Backend, UserConfig, build_habitat_runtime, build_maker

FLAGS = Backend(None, None, None, False, False, new=False, name=None)

HELPER = """\
[roles.helper]
instructions = "roles/helper.md"
lane = "helper"
workspace = "snapshot"
merge = false
verify = false
"""

HELPING = """\
[triggers.helping]
on = "task_landed"
role = "helper"
prompt = "Help."
"""


@pytest.mark.parametrize(
    ("megabytes", "sizes"),
    [
        (
            (4096, 1024, 512),
            MemorySizes(convert_megabytes(4096), convert_megabytes(1024), convert_megabytes(512)),
        ),
        ((0, 0, 0), MemorySizes(None, None, None)),
        (
            (3000, 1500, 700),
            MemorySizes(convert_megabytes(3000), convert_megabytes(1500), convert_megabytes(700)),
        ),
    ],
)
async def test_run_containers_have_the_habitats_memory_sizes(
    store: SqliteStore,
    repo: Path,
    tmp_path: Path,
    megabytes: tuple[int, int, int],
    sizes: MemorySizes,
) -> None:
    pod, agent, reader = megabytes
    habitats = HabitatSettings(
        runner=f"unix://{tmp_path}/runner.sock",
        memory_mb=pod,
        agent_memory_mb=agent,
        reader_memory_mb=reader,
    )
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
    assert host._run_site.memory == sizes


async def test_the_configured_spec_folder_reaches_the_agents(
    store: SqliteStore, repo: Path, tmp_path: Path
) -> None:
    (repo / ".orbit").mkdir(exist_ok=True)
    (repo / ".orbit" / "config.toml").write_text('[spec]\nfolder = "checks"\n')
    habitats = HabitatSettings(runner=f"unix://{tmp_path}/runner.sock")
    user = UserConfig(tmp_path / "config", StorageSettings(), habitats)
    make = build_maker(FLAGS, user, build_habitat_runtime(habitats), pick_session=False)
    configuring = Configuring(user.directory, worktree=True)
    source = ServedWorkspaces(store, make, Cloner(tmp_path / "clones"), configuring=configuring)
    with ExitStack() as stack:
        stack.callback(source.let_go)
        host = await source.open(str(repo))
        await host.close()

    assert host.agents is not None and host.agents.mounts is not None
    assert host.agents.spec_folder == "checks"
    assert isinstance(host.agents.mounts._spec_copies, SpecCopyFiles)
    site = host._images.site
    assert site is not None
    assert site.spec_copies is host.agents.mounts._spec_copies


async def test_the_configured_scenario_slots_reach_the_scenario_lane(
    store: SqliteStore, repo: Path, tmp_path: Path
) -> None:
    (repo / ".orbit").mkdir(exist_ok=True)
    (repo / ".orbit" / "config.toml").write_text("scenario_slots = 3\n")
    habitats = HabitatSettings(runner=f"unix://{tmp_path}/runner.sock")
    user = UserConfig(tmp_path / "config", StorageSettings(), habitats)
    make = build_maker(FLAGS, user, build_habitat_runtime(habitats), pick_session=False)
    configuring = Configuring(user.directory, worktree=True)
    source = ServedWorkspaces(store, make, Cloner(tmp_path / "clones"), configuring=configuring)
    with ExitStack() as stack:
        stack.callback(source.let_go)
        host = await source.open(str(repo))
        await host.close()

    assert host.agents is not None and host.agents.scenario_slots == 3
    scenario, habitat = host._lanes.runner("scenario"), host._lanes.runner("habitat")
    assert scenario is not None and habitat is not None
    assert (scenario._work.slots, habitat._work.slots) == (3, 1)


async def test_the_shipped_run_command_advice_reaches_the_agents(
    store: SqliteStore, repo: Path, tmp_path: Path
) -> None:
    habitats = HabitatSettings(runner=f"unix://{tmp_path}/runner.sock")
    user = UserConfig(tmp_path / "config", StorageSettings(), habitats)
    make = build_maker(FLAGS, user, build_habitat_runtime(habitats), pick_session=False)
    configuring = Configuring(user.directory, worktree=True)
    source = ServedWorkspaces(store, make, Cloner(tmp_path / "clones"), configuring=configuring)
    with ExitStack() as stack:
        stack.callback(source.let_go)
        host = await source.open(str(repo))
        await host.close()

    assert host.agents is not None
    assert host.agents.run_command_advice == read_run_command_advice()


async def test_the_agents_load_checks_over_the_user_config(
    store: SqliteStore, repo: Path, tmp_path: Path
) -> None:
    habitats = HabitatSettings(runner=f"unix://{tmp_path}/runner.sock")
    user = UserConfig(tmp_path / "config", StorageSettings(), habitats)
    (user.directory / "roles").mkdir(parents=True)
    (user.directory / "config.toml").write_text(HELPER)
    (user.directory / "roles" / "helper.md").write_text("You help.\n")
    make = build_maker(FLAGS, user, build_habitat_runtime(habitats), pick_session=False)
    configuring = Configuring(user.directory, worktree=True)
    source = ServedWorkspaces(store, make, Cloner(tmp_path / "clones"), configuring=configuring)
    with ExitStack() as stack:
        stack.callback(source.let_go)
        host = await source.open(str(repo))
        await host.close()

    assert host.agents is not None
    checks = host.agents.load_checks(str(repo), HELPING)
    assert (checks.triggers["helping"].role, checks.skipped) == ("helper", ())
