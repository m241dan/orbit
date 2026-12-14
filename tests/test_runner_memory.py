"""The memory a runner can give containers: its own cgroup v2's ``memory.max`` when it sets a
limit, else the machine's ``MemTotal``."""

from pathlib import Path

import pytest

from orbit.agent.domain.runner_memory import find_cgroup_path, parse_mem_total, parse_memory_max
from orbit.agent.external.meminfo import read_memory_capacity

MEMINFO = """MemTotal:       16384000 kB
MemFree:         1203348 kB
MemAvailable:    8123456 kB
"""


@pytest.mark.parametrize(
    ("cgroup", "path"),
    [
        ("0::/user.slice/x\n", "/user.slice/x"),
        ("12:memory:/old\n0::/user.slice/x\n", "/user.slice/x"),
        ("0::/\n", "/"),
        ("12:memory:/old\n", None),
        ("", None),
    ],
)
def test_the_cgroup_path_is_the_v2_line_of_proc_self_cgroup(cgroup: str, path: str | None) -> None:
    assert find_cgroup_path(cgroup) == path


@pytest.mark.parametrize(
    ("memory_max", "megabytes"),
    [
        ("8589934592\n", 8192),
        ("8589934593", 8192),
        ("max\n", None),
        ("1024", None),
        ("-1", None),
        ("", None),
    ],
)
def test_a_memory_max_is_its_limit_in_mb_and_max_none(
    memory_max: str, megabytes: int | None
) -> None:
    assert parse_memory_max(memory_max) == megabytes


@pytest.mark.parametrize(
    ("meminfo", "megabytes"),
    [
        (MEMINFO, 16000),
        ("MemTotal: 16384000 kB\n", 16000),
        ("MemTotal: 512 kB\n", None),
        ("MemTotal: lots kB\n", None),
        ("MemFree: 1203348 kB\n", None),
        ("", None),
    ],
)
def test_the_mem_total_is_the_machines_memory_in_mb(meminfo: str, megabytes: int | None) -> None:
    assert parse_mem_total(meminfo) == megabytes


def write(root: Path, path: str, text: str) -> None:
    """Write ``text`` at ``path`` under ``root``, making its directories."""
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


def test_a_cgroup_with_a_limit_gives_its_limit(tmp_path: Path) -> None:
    write(tmp_path, "proc/self/cgroup", "0::/user.slice/x\n")
    write(tmp_path, "sys/fs/cgroup/user.slice/x/memory.max", "8589934592\n")
    write(tmp_path, "proc/meminfo", MEMINFO)

    assert read_memory_capacity(tmp_path) == 8192


def test_a_cgroup_without_a_limit_falls_back_to_the_machines_memory(tmp_path: Path) -> None:
    write(tmp_path, "proc/self/cgroup", "0::/user.slice/x\n")
    write(tmp_path, "sys/fs/cgroup/user.slice/x/memory.max", "max\n")
    write(tmp_path, "proc/meminfo", MEMINFO)

    assert read_memory_capacity(tmp_path) == 16000


def test_a_cgroup_with_no_memory_max_falls_back_to_the_machines_memory(tmp_path: Path) -> None:
    write(tmp_path, "proc/self/cgroup", "0::/\n")
    write(tmp_path, "proc/meminfo", MEMINFO)

    assert read_memory_capacity(tmp_path) == 16000


def test_without_a_cgroup_v2_the_machines_memory_is_given(tmp_path: Path) -> None:
    write(tmp_path, "proc/self/cgroup", "12:memory:/old\n")
    write(tmp_path, "proc/meminfo", MEMINFO)

    assert read_memory_capacity(tmp_path) == 16000


def test_with_neither_file_the_capacity_is_unknown(tmp_path: Path) -> None:
    assert read_memory_capacity(tmp_path) is None
