from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from orbit.agent.domain.scenario_writing import find_interface_changes
from orbit.agent.domain.summary_lines import find_concerns


@dataclass(frozen=True)
class SummaryNotes:
    interface_changes: tuple[str, ...] = ()
    concerns: tuple[str, ...] = ()


NO_SUMMARY_NOTES: Final = SummaryNotes()


def find_summary_notes(summaries: Sequence[str]) -> SummaryNotes:
    return SummaryNotes(find_interface_changes("\n".join(summaries)), find_concerns(summaries))
