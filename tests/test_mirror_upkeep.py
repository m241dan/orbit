import pytest

from orbit.agent.domain.mirror_upkeep import ObjectCounts, UpkeepThresholds, is_upkeep_due

THRESHOLDS = UpkeepThresholds(loose=10, packs=3)


@pytest.mark.parametrize(
    ("counts", "due"),
    [
        (ObjectCounts(loose=9, packs=2), False),
        (ObjectCounts(loose=10, packs=2), False),
        (ObjectCounts(loose=11, packs=2), True),
        (ObjectCounts(loose=9, packs=3), False),
        (ObjectCounts(loose=9, packs=4), True),
        (ObjectCounts(loose=10, packs=3), False),
        (ObjectCounts(loose=11, packs=4), True),
    ],
)
def test_upkeep_is_due_only_when_a_count_passes_its_threshold(
    counts: ObjectCounts, due: bool
) -> None:
    assert is_upkeep_due(counts, THRESHOLDS) is due


def test_the_default_thresholds_are_gits_own_automatic_gc_limits() -> None:
    assert UpkeepThresholds() == UpkeepThresholds(loose=6700, packs=50)
