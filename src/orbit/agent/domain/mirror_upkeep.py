from dataclasses import dataclass

MAX_LOOSE_OBJECTS = 6700
MAX_PACKS = 50


@dataclass(frozen=True)
class ObjectCounts:
    loose: int
    packs: int


@dataclass(frozen=True)
class UpkeepThresholds:
    """The most loose objects and packs a mirror keeps before its objects are packed together;
    the defaults are git's own, ``gc.auto`` and ``gc.autoPackLimit``."""

    loose: int = MAX_LOOSE_OBJECTS
    packs: int = MAX_PACKS


def is_upkeep_due(counts: ObjectCounts, thresholds: UpkeepThresholds) -> bool:
    return counts.loose > thresholds.loose or counts.packs > thresholds.packs
