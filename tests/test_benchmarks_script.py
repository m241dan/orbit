import os
import subprocess
from pathlib import Path

READS = ["tools/benchmarks.sh"]
SCRIPT = str(Path(__file__).parent.parent / "tools" / "benchmarks.sh")
FAKE_UV = """#!/bin/sh
echo "$*" >> "$CALLS"
for argument in "$@"; do
    case $argument in --benchmark-json=*) echo timings > "${argument#*=}" ;; esac
done
exit "$STATUS"
"""


def run_benchmarks(tmp_path: Path, status: int = 0) -> tuple[int, str]:
    """The script's exit status, keeping in ``tmp_path / "kept"``, and the arguments ``uv`` got."""
    uv, calls = tmp_path / "uv", tmp_path / "calls"
    uv.write_text(FAKE_UV)
    uv.chmod(0o755)
    calls.unlink(missing_ok=True)
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "CALLS": str(calls),
        "STATUS": str(status),
    }
    done = subprocess.run(
        ["sh", SCRIPT, str(tmp_path / "kept")],
        env=env,
        capture_output=True,
        check=False,
        timeout=20,
    )
    return done.returncode, calls.read_text()


def test_the_first_run_saves_a_baseline_and_passes(tmp_path: Path) -> None:
    status, call = run_benchmarks(tmp_path)
    assert status == 0
    assert "--benchmark-compare" not in call
    assert [path.name for path in (tmp_path / "kept").iterdir()] == ["benchmarks.json"]


def test_a_later_run_fails_on_a_mean_a_tenth_slower_than_the_baseline(tmp_path: Path) -> None:
    run_benchmarks(tmp_path)
    status, call = run_benchmarks(tmp_path, status=1)
    assert status == 1
    assert f"--benchmark-compare={tmp_path}/kept/benchmarks.json" in call
    assert "--benchmark-compare-fail=mean:10%" in call


def test_a_first_run_that_fails_leaves_no_baseline(tmp_path: Path) -> None:
    status, _ = run_benchmarks(tmp_path, status=1)
    assert status == 1
    assert not (tmp_path / "kept" / "benchmarks.json").exists()
