"""Snapshot files pinning program output byte for byte, regenerated only on purpose.

When help text or a tool's description changes deliberately, regenerate the snapshots with
``ORBIT_REGENERATE_SNAPSHOTS=1 uv run pytest tests/test_cli_help.py tests/test_mcp_host.py``
and commit the files it writes."""

import os
from pathlib import Path

SNAPSHOTS = Path(__file__).parent / "fixtures" / "snapshots"
"""Where the snapshot files live."""

REGENERATE = "ORBIT_REGENERATE_SNAPSHOTS"
"""The environment variable that, set to 1, writes the snapshots instead of comparing them."""

STALE = (
    "{name} no longer matches the program's output. If the change is deliberate, run "
    "`ORBIT_REGENERATE_SNAPSHOTS=1 uv run pytest tests/test_cli_help.py tests/test_mcp_host.py` "
    "and commit the regenerated file; otherwise undo the change."
)
"""What a mismatch says, with the snapshot's ``name``."""


def check_snapshot(name: str, actual: str) -> None:
    """Fail unless ``actual`` is byte for byte the snapshot file ``name``, or write it there when
    regenerating."""
    path = SNAPSHOTS / name
    if os.environ.get(REGENERATE) == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(actual.encode())
        return
    assert path.read_bytes() == actual.encode(), STALE.format(
        name=f"tests/fixtures/snapshots/{name}"
    )
