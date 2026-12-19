"""The habitat path the shared factories build tests' hosts, desks and backends on: habitats
enabled, every container started through the local stand-in runtime, and the workspace's habitat
proven on the slice :data:`LOCAL_SLICE_ID`, so nothing builds as a host opens unless a test asks
for it.

A test opts out with ``habitats=HOST_PATH``, which runs agents and steps on the host as orbit did
before habitats. Only tests of the host path's own code do, each code the next step of plan 00088
deletes ("No host mode"), and tests that build no agents, which run nothing. Those still on it:

- The startup check, which the habitat's proof replaces: every test that runs it, with
  ``check_at_startup=True`` (``tests/test_startup_check.py``, ``tests/test_startup_trace.py``,
  ``tests/test_startup_triggers.py`` and the startup-check tests of ``test_agent``,
  ``test_autosave``, ``test_check_cap``, ``test_checks_reload_session``, ``test_connections``,
  ``test_disabled_roles``, ``test_handshake``, ``test_inherited_skills``, ``test_killed_steps``,
  ``test_landing``, ``test_memory_wait``, ``test_read_only``, ``test_session_state``,
  ``test_set_reports``, ``test_snapshot``, ``test_step_spawns``, ``test_storage_halt``,
  ``test_switch_state``, ``test_unverified_tasks`` and ``tests/session_builders.py``'s
  ``failing_startup``).
- Host steps: ``test_step_spawns``' and ``test_task_runs``' steps started through the host's
  spawner, and ``test_agent_run``'s step lacking a program.
- Roles' workspaces on the host, temporary directories, the user's checkout and snapshots of
  the coder's tree, where habitats make checkouts of the mirror: ``tests/test_workspace_runs.py``,
  ``tests/test_role_workspace.py``, ``tests/test_lane_runner.py``, ``test_run_mounts``' place
  with habitats off, and ``test_review_lane``'s tests of a review's snapshot of the tree.
- Habitats off itself: ``test_habitat_commands``' and ``test_habitat_confirmations``' refusals
  saying how to enable them, ``test_role_runs``' grant without the habitat's tools, and
  ``test_report_tools``' host with no store, which only habitats off runs without.

The CLI's own tests build their backends as ``orbit`` does, with habitats off unless the user
config enables them, as production does until the host path goes; they run no agents or steps.
"""

from collections.abc import Collection
from dataclasses import replace

from orbit.agent.domain.habitat_settings import HabitatConfig, HabitatSettings
from orbit.agent.domain.habitats import HabitatRecord, detect_habitat
from tests.local_runtime import LOCAL_SLICE_ID

LOCAL_HABITATS = HabitatSettings(enabled=True, tools_image="localhost/orbit-tools:test")
"""The habitats settings of the habitat path: enabled, every other setting at its default."""

HOST_PATH = HabitatSettings()
"""The habitats settings of a test that opts out of the habitat path: habitats off."""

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
