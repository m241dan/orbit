import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.verification import MAX_OUTPUT_CHARACTERS
from orbit.wording import counted, join_capped, strip_controls

FINDINGS_FOLDER = "findings"

MAX_FINDING_FILES = 200

MAX_FINDING_BYTES = 8 * 1024

MAX_LISTED_SKIPPED = 10

FINDING_SUFFIX = ".md"

_SECTION_BREAK = "\n\n"

MAX_FINDING_KEY_CHARACTERS = 64

_FINDING_KEY = re.compile(rf"[a-z0-9-]{{1,{MAX_FINDING_KEY_CHARACTERS}}}")

FindingsExtent = Literal["whole", "cut"]


@dataclass(frozen=True)
class FindingFile:
    key: str
    title: str
    text: str


@dataclass(frozen=True)
class FindingsRead:
    """``skipped`` names the entries left out, but for temporary ones; ``extent`` is ``cut``
    when the folder held more than :data:`MAX_FINDING_FILES` candidates, so only the first by
    name were read and a key beyond them isn't gone."""

    findings: tuple[FindingFile, ...]
    skipped: tuple[str, ...]
    extent: FindingsExtent


NO_FINDINGS = FindingsRead((), (), "whole")


@dataclass(frozen=True)
class FindingNames:
    names: tuple[str, ...]
    extent: FindingsExtent


def parse_finding_key(name: str) -> str | None:
    key = name.removesuffix(FINDING_SUFFIX)
    if key == name or _FINDING_KEY.fullmatch(key) is None:
        return None
    return key


def is_temporary_name(name: str) -> bool:
    return name.startswith(".")


def parse_finding(key: str, data: bytes) -> FindingFile | None:
    if len(data) > MAX_FINDING_BYTES:
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    title = text.split("\n", 1)[0].strip()
    return FindingFile(key, title, text) if title else None


def parse_named_finding(name: str, data: bytes) -> FindingFile | None:
    key = parse_finding_key(name)
    return None if key is None else parse_finding(key, data)


def choose_finding_names(names: Iterable[str]) -> FindingNames:
    candidates = sorted(name for name in names if not is_temporary_name(name))
    extent: FindingsExtent = "cut" if len(candidates) > MAX_FINDING_FILES else "whole"
    return FindingNames(tuple(candidates[:MAX_FINDING_FILES]), extent)


def collect_findings(
    read: Iterable[tuple[str, FindingFile | None]], extent: FindingsExtent
) -> FindingsRead:
    pairs = tuple(read)
    findings = sorted((each for _, each in pairs if each is not None), key=lambda each: each.key)
    skipped = sorted(name for name, each in pairs if each is None)
    return FindingsRead(tuple(findings), tuple(skipped), extent)


def word_findings_skipped(set_name: str, names: Sequence[str]) -> str:
    listed = join_capped([strip_controls(name) for name in names], MAX_LISTED_SKIPPED)
    return (
        f"Background test {set_name} wrote files Orbit skipped in its findings folder: {listed}. "
        f"Each finding is one plain file named <key>.md (lowercase letters, digits and dashes, "
        f"at most {MAX_FINDING_KEY_CHARACTERS}), at most {MAX_FINDING_BYTES // 1024} KB, "
        "starting with its title."
    )


def find_skipped_notice(
    set_name: str, skipped: tuple[str, ...], last_noted: tuple[str, ...]
) -> str | None:
    if not skipped or skipped == last_noted:
        return None
    return word_findings_skipped(set_name, skipped)


@dataclass(frozen=True)
class PendingReport:
    """``new`` are the findings to report now; ``gone`` the reported keys whose files are gone."""

    new: tuple[FindingFile, ...]
    gone: frozenset[str]


def word_findings_heading(set_name: str, count: int) -> str:
    return f"{set_name} found {counted(count, 'new problem')}."


def word_finding(finding: FindingFile) -> str:
    return f"### {strip_controls(finding.title)}\nFinding {finding.key}.\n\n{finding.text}"


def word_findings_report(set_name: str, findings: Sequence[FindingFile]) -> str:
    return _SECTION_BREAK.join(
        (word_findings_heading(set_name, len(findings)), *map(word_finding, findings))
    )


def choose_report(
    set_name: str, read: FindingsRead, reported: frozenset[str], limit: int
) -> PendingReport:
    """The first unreported finding is always in ``new``, even when its report alone is longer
    than :data:`MAX_OUTPUT_CHARACTERS`; ``gone`` is empty for a cut read."""
    unreported = sorted(
        (each for each in read.findings if each.key not in reported), key=lambda each: each.key
    )
    fitting = _count_fitting(set_name, unreported, limit)
    return PendingReport(tuple(unreported[:fitting]), _find_gone(read, reported))


def _count_fitting(set_name: str, findings: Sequence[FindingFile], limit: int) -> int:
    counts = range(min(limit, len(findings)), 1, -1)
    return next(
        (count for count in counts if _is_fitting(set_name, findings[:count])),
        min(1, len(findings)),
    )


def _is_fitting(set_name: str, findings: Sequence[FindingFile]) -> bool:
    return len(word_findings_report(set_name, findings)) <= MAX_OUTPUT_CHARACTERS


def _find_gone(read: FindingsRead, reported: frozenset[str]) -> frozenset[str]:
    if read.extent == "cut":
        return frozenset()
    return reported - frozenset(each.key for each in read.findings)
