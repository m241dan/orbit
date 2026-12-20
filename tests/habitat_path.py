"""The habitat path the shared factories build tests' hosts, desks and backends on: every
container started through the local stand-in runtime, checkouts of the workspace's mirror that are
only names, and the workspace's habitat proven on the slice :data:`LOCAL_SLICE_ID`, so nothing
builds as a host opens unless a test asks for it. A test that names ``habitats`` itself builds
the rest itself too; given no habitat checkouts, its host is a plain directory's, whose work is
all refused.
"""

from collections.abc import Collection
from dataclasses import replace

from orbit.agent.domain.habitat_settings import HabitatConfig, HabitatSettings
from orbit.agent.domain.habitats import HabitatRecord, detect_habitat
from tests.local_runtime import LOCAL_SLICE_ID

LOCAL_HABITATS = HabitatSettings(tools_image="localhost/orbit-tools:test")
"""The habitats settings of the habitat path: every setting at its default but the tools
image."""

LOCAL_MIRROR = "/state/mirrors/local.git"
"""Where the habitat path's mirror of the workspace is."""

LOCAL_UPSTREAM = "127.0.0.1"
"""Where the habitat path's gateway reaches orbit's MCP host: this machine, where its runs run."""


def prove_habitat(
    workspace_id: str, config: HabitatConfig | None, files: Collection[str]
) -> HabitatRecord:
    """The habitat of the workspace ``workspace_id`` as its ``[habitat]`` table, ``config``, and
    ``files``, those tracked at its base, say, proven on :data:`LOCAL_SLICE_ID`, so detection
    finds it unchanged."""
    detected = detect_habitat(workspace_id, config, files, None)
    return replace(detected, state="proven", slice_digest=LOCAL_SLICE_ID)
