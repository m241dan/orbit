import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.ports import RoundEnd
from orbit.agent.domain.background_findings import (
    NO_FINDINGS,
    FindingsRead,
    word_findings_skipped,
)
from orbit.agent.domain.background_tests import RESTART_GAP
from tests.background_fakes import START, Runs, background_set, started
from tests.telemetry_helpers import close_every_traced

SKIPPING_BAD = FindingsRead((), ("Bad.md",), "whole")


@pytest.fixture(autouse=True)
def earlier_telemetry_closed() -> Iterator[None]:
    close_every_traced()
    yield
    close_every_traced()


async def run_round(runs: Runs) -> None:
    await runs.going(1)
    going = runs.rounds.going[0]
    going.begin("A", START)
    going.end(RoundEnd("more", "A"))
    await runs.settle()


async def run_round_after_gap(runs: Runs) -> None:
    runs.clock.move_on(RESTART_GAP)
    runs.sleep.wake()
    await run_round(runs)


async def test_skipped_names_that_come_back_after_a_clean_read_are_noted_again() -> None:
    runs = Runs()
    workspace = runs.add("a", background_set("fuzz"))
    workspace.findings = SKIPPING_BAD

    async with started(runs):
        await run_round(runs)
        workspace.findings = NO_FINDINGS
        await run_round_after_gap(runs)
        workspace.findings = SKIPPING_BAD
        await run_round_after_gap(runs)

    assert workspace.findings_reads == ["fuzz", "fuzz", "fuzz"]
    notice = word_findings_skipped("fuzz", ("Bad.md",))
    assert workspace.notes == [notice, notice]
