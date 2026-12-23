from collections.abc import Collection
from dataclasses import replace

from orbit.agent.domain.habitat_settings import HabitatConfig, HabitatSettings
from orbit.agent.domain.habitats import HabitatRecord, detect_habitat
from tests.local_runtime import LOCAL_SLICE_ID

LOCAL_HABITATS = HabitatSettings(tools_image="localhost/orbit-tools:test")

LOCAL_MIRROR = "/state/mirrors/local.git"

LOCAL_UPSTREAM = "127.0.0.1"
"""Where the habitat path's gateway reaches orbit's MCP host: this machine, where its runs run."""


def prove_habitat(
    workspace_id: str, config: HabitatConfig | None, files: Collection[str]
) -> HabitatRecord:
    detected = detect_habitat(workspace_id, config, files, None)
    return replace(detected, state="proven", slice_digest=LOCAL_SLICE_ID)
