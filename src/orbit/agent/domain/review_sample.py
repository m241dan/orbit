from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from orbit.agent.domain.mapped_paths import is_mapped_code

type Choose = Callable[[Sequence[str], int], Sequence[str]]


@dataclass(frozen=True)
class Draw:
    size: int
    choose: Choose


def sample_files(
    tracked: Collection[str],
    mapped_paths: Collection[str],
    changed: Collection[str],
    sampled: Mapping[str, int],
    draw: Draw,
) -> tuple[str, ...]:
    unchanged = set(tracked) - set(changed)
    eligible = sorted(path for path in unchanged if is_mapped_code(path, mapped_paths))
    return tuple(sorted(draw_in_rotation(eligible, sampled, draw)))


def with_sample(
    sampled: Mapping[str, int], sample: Collection[str], tracked: Collection[str], number: int
) -> dict[str, int]:
    still = set(tracked)
    kept = {path: last for path, last in sampled.items() if path in still}
    return kept | dict.fromkeys(sample, number)


def draw_in_rotation(eligible: Sequence[str], sampled: Mapping[str, int], draw: Draw) -> list[str]:
    drawn: list[str] = []
    for standing in _standings(eligible, sampled):
        wanted = min(draw.size - len(drawn), len(standing))
        if wanted <= 0:
            break
        drawn += draw.choose(standing, wanted)
    return drawn


def _standings(eligible: Sequence[str], sampled: Mapping[str, int]) -> list[list[str]]:
    groups: dict[tuple[bool, int], list[str]] = {}
    for path in eligible:
        groups.setdefault((path in sampled, sampled.get(path, 0)), []).append(path)
    return [groups[standing] for standing in sorted(groups)]
