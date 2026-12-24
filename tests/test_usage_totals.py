from datetime import UTC, datetime, timedelta

from orbit.agent.domain.usage_totals import (
    DayTotals,
    SpendTotals,
    UsageRow,
    UsageTotalsData,
    add_usage_row,
    keep_counted_fields,
    reset_today,
    subtract_usage,
    usage_totals,
)
from orbit.protocol import Usage

MIDNIGHT = datetime(2026, 10, 22, tzinfo=UTC)


def test_a_rows_usage_keeps_only_tokens_and_cost() -> None:
    usage = Usage(
        input_tokens=1,
        output_tokens=2,
        cache_creation_input_tokens=3,
        cache_read_input_tokens=4,
        cost_usd=0.5,
        credits=0.25,
        turns=6,
        duration_ms=7,
    )
    assert keep_counted_fields(usage) == Usage(
        input_tokens=1,
        output_tokens=2,
        cache_creation_input_tokens=3,
        cache_read_input_tokens=4,
        cost_usd=0.5,
        credits=0.25,
    )


def test_subtracting_usage_leaves_what_the_record_spent_beyond_the_rows_never_below_zero() -> None:
    spent = Usage(input_tokens=300, output_tokens=50, cost_usd=2.0, credits=1.5, turns=5)
    recorded = Usage(input_tokens=100, output_tokens=80, cost_usd=0.5, credits=0.5)
    assert subtract_usage(spent, recorded) == Usage(input_tokens=200, cost_usd=1.5, credits=1.0)


def test_totals_count_today_the_rows_given_and_lifetime_every_row_and_earlier_spend() -> None:
    totals = usage_totals(
        today={"w1": Usage(input_tokens=10)},
        recorded={
            ("w1", "s1"): Usage(input_tokens=30),
            ("w1", "gone"): Usage(input_tokens=5),
            ("w2", "s2"): Usage(output_tokens=7),
        },
        spent={("w1", "s1"): Usage(input_tokens=100), ("w3", "old"): Usage(cost_usd=1.0)},
    )
    assert totals.workspaces == {
        "w1": SpendTotals(Usage(input_tokens=10), Usage(input_tokens=105)),
        "w2": SpendTotals(Usage(), Usage(output_tokens=7)),
        "w3": SpendTotals(Usage(), Usage(cost_usd=1.0)),
    }
    assert totals.total == SpendTotals(
        Usage(input_tokens=10), Usage(input_tokens=105, output_tokens=7, cost_usd=1.0)
    )


def test_with_nothing_recorded_nor_spent_the_totals_are_zero() -> None:
    totals = usage_totals({}, {}, {})
    assert (totals.workspaces, totals.total) == ({}, SpendTotals())


def known_totals() -> DayTotals:
    return DayTotals(
        MIDNIGHT,
        UsageTotalsData(
            {
                "w1": SpendTotals(Usage(input_tokens=1), Usage(input_tokens=10)),
                "w3": SpendTotals(Usage(), Usage(cost_usd=1.0)),
            },
            SpendTotals(Usage(input_tokens=1), Usage(input_tokens=10, cost_usd=1.0)),
        ),
    )


def usage_row(workspace_id: str, usage: Usage, at: datetime) -> UsageRow:
    return UsageRow(workspace_id, "s1", "coder", None, usage, at)


def test_a_row_of_today_adds_to_its_workspaces_today_and_lifetime_and_the_total() -> None:
    added = add_usage_row(known_totals(), usage_row("w1", Usage(input_tokens=5), MIDNIGHT))
    assert added.totals.workspaces == {
        "w1": SpendTotals(Usage(input_tokens=6), Usage(input_tokens=15)),
        "w3": SpendTotals(Usage(), Usage(cost_usd=1.0)),
    }
    assert added.totals.total == SpendTotals(
        Usage(input_tokens=6), Usage(input_tokens=15, cost_usd=1.0)
    )
    assert added.day == MIDNIGHT


def test_a_row_of_a_workspace_not_yet_counted_adds_it_in_order() -> None:
    added = add_usage_row(known_totals(), usage_row("w2", Usage(credits=0.5), MIDNIGHT))
    assert list(added.totals.workspaces) == ["w1", "w2", "w3"]
    assert added.totals.workspaces["w2"] == SpendTotals(Usage(credits=0.5), Usage(credits=0.5))


def test_a_row_from_before_the_day_adds_to_lifetime_alone() -> None:
    before = MIDNIGHT - timedelta(microseconds=1)
    added = add_usage_row(known_totals(), usage_row("w1", Usage(input_tokens=5), before))
    assert added.totals.workspaces["w1"] == SpendTotals(
        Usage(input_tokens=1), Usage(input_tokens=15)
    )
    assert added.totals.total.today == Usage(input_tokens=1)


def test_rolling_over_to_a_new_day_empties_today_and_keeps_lifetime() -> None:
    tomorrow = MIDNIGHT + timedelta(days=1)
    rolled = reset_today(known_totals(), tomorrow)
    assert rolled == DayTotals(
        tomorrow,
        UsageTotalsData(
            {
                "w1": SpendTotals(Usage(), Usage(input_tokens=10)),
                "w3": SpendTotals(Usage(), Usage(cost_usd=1.0)),
            },
            SpendTotals(Usage(), Usage(input_tokens=10, cost_usd=1.0)),
        ),
    )


def test_rolling_over_to_the_same_day_keeps_the_totals() -> None:
    known = known_totals()
    assert reset_today(known, MIDNIGHT) is known
