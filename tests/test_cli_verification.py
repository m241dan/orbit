from orbit.agent.domain.config import OrbitConfig
from orbit.agent.external.workspace import (
    list_changed_paths,
    open_workspace_files,
    read_tree_bundle,
    write_workspace_tree,
)
from orbit.cli.backend import _verification
from tests.spawner_fakes import HereSpawner


def test_the_cli_wires_verification_to_the_workspace_adapters() -> None:
    verification = _verification(OrbitConfig(roles={}), HereSpawner())

    assert verification.write_tree is write_workspace_tree
    assert verification.changed_paths is list_changed_paths
    assert verification.read_bundle is read_tree_bundle
    assert verification.open_tree_files is open_workspace_files


def test_the_cli_gives_verification_the_configured_fallback_fixes() -> None:
    verification = _verification(OrbitConfig(roles={}, fallback_fixes=3), HereSpawner())

    assert verification.fallback_fixes == 3
