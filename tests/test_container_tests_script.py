import os
import subprocess
from pathlib import Path

import pytest

READS = ["tools/container-tests.sh"]
SCRIPT = str(Path(__file__).parent.parent / "tools" / "container-tests.sh")
FAKE_UV = """#!/bin/sh
echo "$*" > "$CALLS"
exit "$STATUS"
"""
TEST_PODMAN = {
    "ORBIT_PODMAN_TESTS": "1",
    "ORBIT_PODMAN_USERNS_TESTS": "1",
    "ORBIT_TEST_CONTAINER_HOST": "unix:///run/test-podman.sock",
    "ORBIT_TEST_SCRATCH": "/scratch",
}
MODULES = ("tests/test_podman_real.py", "tests/test_runner_real.py")


def run_container_tests(
    tmp_path: Path, variables: dict[str, str], status: int = 0
) -> subprocess.CompletedProcess[str]:
    uv = tmp_path / "uv"
    uv.write_text(FAKE_UV)
    uv.chmod(0o755)
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "CALLS": str(tmp_path / "calls"),
        "STATUS": str(status),
        **variables,
    }
    return subprocess.run(
        ["sh", SCRIPT, *MODULES],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )


def test_with_the_test_podman_it_runs_every_podman_test_in_the_modules_given(
    tmp_path: Path,
) -> None:
    done = run_container_tests(tmp_path, TEST_PODMAN)
    assert done.returncode == 0
    assert (tmp_path / "calls").read_text() == (
        "run pytest -m podman --no-cov -n 4 -q tests/test_podman_real.py"
        " tests/test_runner_real.py\n"
    )


def test_it_exits_with_the_status_of_the_tests(tmp_path: Path) -> None:
    assert run_container_tests(tmp_path, TEST_PODMAN, status=3).returncode == 3


@pytest.mark.parametrize("variable", sorted(TEST_PODMAN))
@pytest.mark.parametrize("value", [None, ""])
def test_a_missing_or_empty_variable_fails_naming_it_without_running_the_tests(
    tmp_path: Path, variable: str, value: str | None
) -> None:
    variables = {
        name: setting
        for name, setting in {**TEST_PODMAN, variable: value}.items()
        if setting is not None
    }
    done = run_container_tests(tmp_path, variables)
    assert done.returncode == 1
    assert done.stderr.startswith("container-tests.sh: ")
    assert variable in done.stderr
    assert "test Podman isn't there" in done.stderr
    assert not (tmp_path / "calls").exists()


@pytest.mark.parametrize("flag", ["ORBIT_PODMAN_TESTS", "ORBIT_PODMAN_USERNS_TESTS"])
def test_a_flag_other_than_1_fails_naming_it(tmp_path: Path, flag: str) -> None:
    done = run_container_tests(tmp_path, {**TEST_PODMAN, flag: "true"})
    assert done.returncode == 1
    assert flag in done.stderr
    assert not (tmp_path / "calls").exists()


def test_every_missing_variable_is_named_at_once(tmp_path: Path) -> None:
    done = run_container_tests(tmp_path, {})
    assert done.returncode == 1
    assert all(variable in done.stderr for variable in TEST_PODMAN)
