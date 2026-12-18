"""Amounts of memory: one unit type that counts bytes, made from and read back in MB, ordered
and added, so no arithmetic mixes MB with bytes."""

import pytest

from orbit.agent.domain.memory import NO_MEMORY, Memory, convert_kibibytes, convert_megabytes


@pytest.mark.parametrize(("megabytes", "count"), [(0, 0), (1, 1_048_576), (512, 536_870_912)])
def test_an_amount_in_mb_counts_1024_squared_bytes_to_each(megabytes: int, count: int) -> None:
    assert convert_megabytes(megabytes) == Memory(bytes=count)
    assert convert_megabytes(megabytes).bytes == count


@pytest.mark.parametrize(
    ("count", "megabytes"), [(0, 0), (1_048_575, 0), (1_048_576, 1), (1_572_864, 1)]
)
def test_an_amount_reads_back_in_whole_mb_rounded_down(count: int, megabytes: int) -> None:
    assert Memory(bytes=count).megabytes == megabytes


def test_an_amount_in_kib_counts_1024_bytes_to_each() -> None:
    assert convert_kibibytes(3) == Memory(bytes=3072)


def test_amounts_are_ordered_by_size_whatever_unit_made_them() -> None:
    assert Memory(bytes=1_048_575) < convert_megabytes(1) < Memory(bytes=1_048_577)
    assert max(convert_megabytes(2), Memory(bytes=2_000_000)) == convert_megabytes(2)
    assert Memory(bytes=0) >= NO_MEMORY


def test_amounts_add_and_subtract_going_below_nothing_when_owed() -> None:
    two = convert_megabytes(2)
    one = convert_megabytes(1)

    assert one + one == two
    assert two - one == one
    assert one - two == -one
    assert -one < NO_MEMORY
