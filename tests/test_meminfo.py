"""The memory available, read from ``/proc/meminfo``'s ``MemAvailable`` line, and whether a run
waits at the memory gate."""

from pathlib import Path

import pytest

from orbit.agent.domain.memory import (
    Memory,
    convert_gigabytes,
    convert_to_shown_memory,
    is_short_of_memory,
    parse_available_memory,
)
from orbit.agent.external.meminfo import read_available_memory
from orbit.wording import word_gigabytes

SAMPLE = """MemTotal:       16318412 kB
MemFree:         1203348 kB
MemAvailable:    8123456 kB
Buffers:          412312 kB
"""


def test_the_memory_available_is_read_from_meminfo_in_bytes(tmp_path: Path) -> None:
    meminfo = tmp_path / "meminfo"
    meminfo.write_text(SAMPLE)

    assert read_available_memory(meminfo) == Memory(bytes=8123456 * 1024)


def test_a_missing_meminfo_reads_as_unknown(tmp_path: Path) -> None:
    assert read_available_memory(tmp_path / "meminfo") is None


def test_meminfo_without_its_available_line_reads_as_unknown(tmp_path: Path) -> None:
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal:       16318412 kB\nMemFree:         1203348 kB\n")

    assert read_available_memory(meminfo) is None


@pytest.mark.parametrize(
    "text",
    ["MemAvailable: lots kB\n", "MemAvailable: 12 MB\n", "XMemAvailable: 12 kB\n", ""],
)
def test_an_unparsable_available_line_reads_as_unknown(text: str) -> None:
    assert parse_available_memory(text) is None


@pytest.mark.parametrize(
    ("free", "needed", "waits"),
    [
        (1, 2, True),
        (2, 2, False),
        (3, 2, False),
        (None, 2, False),
        (1, None, False),
        (None, None, False),
    ],
)
def test_a_run_waits_only_while_less_is_known_free_than_a_gate_needs(
    free: int | None, needed: int | None, waits: bool
) -> None:
    assert is_short_of_memory(_in_bytes(free), _in_bytes(needed)) is waits


@pytest.mark.parametrize(
    ("gigabytes", "count"), [(2, 2_000_000_000), (0.5, 500_000_000), (0, 0), (None, None)]
)
def test_a_gate_in_gb_counts_in_bytes(gigabytes: float | None, count: int | None) -> None:
    assert convert_gigabytes(gigabytes) == _in_bytes(count)


@pytest.mark.parametrize(
    ("free", "shown"),
    [
        (0, 0),
        (1_200_000_000, 1_200_000_000),
        (1_234_567_890, 1_200_000_000),
        (1_170_001_024, 1_200_000_000),
        (1_260_000_000, 1_300_000_000),
        (49_999_999, 0),
    ],
)
def test_free_memory_is_rounded_to_the_tenth_of_a_gb_it_is_shown_to(free: int, shown: int) -> None:
    shown_memory = convert_to_shown_memory(Memory(bytes=free))
    assert shown_memory == Memory(bytes=shown)
    assert word_gigabytes(shown_memory.bytes) == word_gigabytes(free)


def _in_bytes(count: int | None) -> Memory | None:
    """``count`` bytes of memory; none for none."""
    return None if count is None else Memory(bytes=count)
