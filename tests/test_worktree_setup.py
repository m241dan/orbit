"""The script that sets a worktree of orbit up for its checks."""

from pathlib import Path

SETUP = (Path(__file__).parent.parent / "tools" / "setup-worktree.sh").read_text()


def test_setup_compiles_what_the_checks_import_since_their_overlay_drops_it() -> None:
    lines = SETUP.splitlines()
    assert "uv sync --frozen --compile-bytecode" in lines
    assert "uv run --frozen python -m compileall -q src tests" in lines
