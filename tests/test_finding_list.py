from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from orbit.agent.domain.finding_list import (
    FindingQuery,
    NotLanded,
    SessionReach,
    SessionTasks,
    collect_landings,
    find_landed_since,
    is_commit_name,
    read_finding_query,
    refuse_unknown_commit,
    word_finding_page,
)
from orbit.agent.domain.paging import NO_PAGE
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import FINDING_KINDS_IN_WORDS
from orbit.protocol import (
    PLANNER_ORIGIN,
    REVIEW_ORIGIN,
    FindingOutcome,
    FindingState,
    TaskSpec,
    TaskState,
)
from orbit.wording import CUT_MARK

START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def at(minutes: int) -> datetime:
    return START + timedelta(minutes=minutes)


def landed(task_id: str, commit: str, ended: int, origin: str = PLANNER_ORIGIN) -> TaskState:
    return TaskState(
        id=task_id,
        task=TaskSpec(prompt=f"Land {task_id}"),
        status="completed",
        origin=origin,
        commit=commit,
        ended_at=at(ended),
    )


def review(
    task_id: str, started: int | None, findings: Sequence[FindingState], reviewed: Sequence[str]
) -> TaskState:
    return TaskState(
        id=task_id,
        task=TaskSpec(prompt="Review it", role="tests-reviewer"),
        status="completed",
        origin=REVIEW_ORIGIN,
        reviewed=tuple(reviewed),
        findings=tuple(findings),
        started_at=None if started is None else at(started),
    )


def filed(task_id: str, prompt: str) -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt=prompt), status="pending")


def finding(
    finding_id: str,
    kind: str | None,
    task: str | None = None,
    outcome: FindingOutcome = "filed",
) -> FindingState:
    return FindingState(
        id=finding_id,
        title=f"Title {finding_id}",
        lens="tests",
        kind=kind,
        task=task,
        outcome=outcome,
    )


OLD_SESSION: SessionTasks = (
    "s-old",
    (
        landed("1", "aaaaaaa1111", ended=10),
        review(
            "2", 20, (finding("F1", "missed_user", task="3"), finding("F2", None)), reviewed=("1",)
        ),
        filed("3", "Fix the users\n\nChange every caller."),
    ),
)

NEW_SESSION: SessionTasks = (
    "s-new",
    (
        landed("1", "bbbbbbb2222", ended=30),
        review("2", 40, (finding("F1", "weak_test", task="3"),), reviewed=("1",)),
        filed("3", "Make the test fail"),
    ),
)

TWO_SESSIONS = (NEW_SESSION, OLD_SESSION)


def page_of(
    sessions: Sequence[SessionTasks],
    reach: SessionReach = "every_session",
    **arguments: Any,
) -> str:
    query = read_finding_query(arguments)
    assert isinstance(query, FindingQuery)
    cutoff = find_landed_since(collect_landings(sessions), query.since)
    assert cutoff is None or isinstance(cutoff, datetime)
    return word_finding_page(sessions, query, reach, cutoff)


def refusal_of(sessions: Sequence[SessionTasks], **arguments: Any) -> str:
    query = read_finding_query(arguments)
    refused = (
        query
        if isinstance(query, ArgumentsRefused)
        else find_landed_since(collect_landings(sessions), query.since)
    )
    assert isinstance(refused, ArgumentsRefused)
    return refused.text


def word_rate(count: int, planned: int) -> str:
    return "—" if planned == 0 else f"{count / planned:.2f}"


def counts_with(planned: int, **kinds: int) -> str:
    names = (
        "unhandled_failure",
        "untested_wiring",
        "misplaced_rule",
        "missed_user",
        "stale_docs",
        "weak_test",
        "duplicate_rule",
        "unchecked_input",
        "other",
    )
    lines = (
        f"{name}: {count} ({word_rate(count, planned)} per planned commit)"
        for name, count in ((name, kinds.get(name, 0)) for name in names)
    )
    unkinded = kinds.get("unkinded", 0)
    concerns = kinds.get("concerns", 0)
    return "\n".join(
        (
            f"Planned commits: {planned}",
            *lines,
            f"No kind (reported before kinds were kept): {unkinded}",
            f"Coders' concerns: {concerns}",
        )
    )


def test_findings_from_every_session_are_listed_newest_first_with_their_filed_prompts() -> None:
    assert page_of(TWO_SESSIONS) == (
        f"{counts_with(2, missed_user=1, weak_test=1, unkinded=1)}\n\n"
        "s-new · task 2 · F1 · Title F1 · tests · weak_test · filed · commit bbbbbbb\n"
        "Filed as task 3:\n"
        "    Make the test fail\n"
        "s-old · task 2 · F1 · Title F1 · tests · missed_user · filed · commit aaaaaaa\n"
        "Filed as task 3:\n"
        "    Fix the users\n"
        "\n"
        "    Change every caller.\n"
        "s-old · task 2 · F2 · Title F2 · tests · no kind · filed · commit aaaaaaa\n"
        "\n"
        "Findings: page 1 of 1."
    )


def test_a_finding_without_a_kind_is_counted_apart_from_every_kind() -> None:
    session: SessionTasks = ("s", (review("1", 5, (finding("F1", None),), reviewed=()),))
    page = page_of((session,))
    assert page.startswith(f"{counts_with(0, unkinded=1)}\n\n")
    assert "s · task 1 · F1 · Title F1 · tests · no kind · filed · commit —" in page


def test_counts_give_each_kind_per_planned_commit() -> None:
    tasks = (
        *(landed(str(n), f"{n}abcdef", ended=n) for n in range(1, 5)),
        landed("5", "5abcdef", ended=5, origin="manual"),
        review("6", 10, (finding("F1", "missed_user"), finding("F2", "missed_user")), ("1",)),
    )
    page = page_of((("s", tasks),))
    assert "Planned commits: 4\n" in page
    assert "\nmissed_user: 2 (0.50 per planned commit)\n" in page
    assert "\nweak_test: 0 (0.00 per planned commit)\n" in page


def test_without_planned_commits_the_rate_is_a_dash() -> None:
    session: SessionTasks = ("s", (review("1", 5, (finding("F1", "missed_user"),), ()),))
    assert "\nmissed_user: 1 (— per planned commit)\n" in page_of((session,))


def test_a_kind_lists_only_its_findings_while_the_counts_cover_every_kind() -> None:
    page = page_of(TWO_SESSIONS, kind="weak_test")
    assert page == (
        f"{counts_with(2, missed_user=1, weak_test=1, unkinded=1)}\n\n"
        "s-new · task 2 · F1 · Title F1 · tests · weak_test · filed · commit bbbbbbb\n"
        "Filed as task 3:\n"
        "    Make the test fail\n"
        "\n"
        "Findings: page 1 of 1."
    )


def test_a_kind_with_no_findings_says_so_under_the_counts() -> None:
    page = page_of(TWO_SESSIONS, kind="stale_docs")
    assert page.endswith("\n\nNo stale_docs findings yet.")


def test_no_findings_at_all_reads_no_findings_yet_under_the_counts() -> None:
    assert page_of((("s", ()),)) == f"{counts_with(0)}\n\nNo findings yet."


def test_since_keeps_reviews_started_and_planned_commits_landed_after_that_commit() -> None:
    later = ("s-later", (landed("1", "ccccccc", ended=50),))
    page = page_of((*TWO_SESSIONS, later), since="bbbb")
    assert page == (
        f"{counts_with(1, weak_test=1)}\n\n"
        "s-new · task 2 · F1 · Title F1 · tests · weak_test · filed · commit bbbbbbb\n"
        "Filed as task 3:\n"
        "    Make the test fail\n"
        "\n"
        "Findings: page 1 of 1."
    )


def test_since_leaves_out_tasks_without_the_times_it_needs() -> None:
    untimed = (
        "s",
        (
            landed("1", "ccccccc", ended=1),
            landed("2", "ddddddd", ended=2).model_copy(update={"ended_at": None}),
            review("3", None, (finding("F1", "other"),), ()),
        ),
    )
    page = page_of((untimed,), since="ccc")
    assert page == f"{counts_with(0)}\n\nNo findings yet."


def test_since_refuses_a_prefix_of_more_than_one_landing_commit() -> None:
    sessions = (*TWO_SESSIONS, ("s-third", (landed("1", "abbbbbb", ended=50),)))
    assert refusal_of(sessions, since="a") == "a matches more than one commit; give more of it."


def test_since_no_task_landed_as_is_left_for_git_to_look_up() -> None:
    assert find_landed_since(collect_landings(TWO_SESSIONS), "abc1234") == NotLanded("abc1234")


def test_an_unknown_commit_is_refused_naming_it() -> None:
    assert refuse_unknown_commit("abc1234") == ArgumentsRefused(
        "No task in this workspace landed as abc1234, and git knows no commit abc1234."
    )


@pytest.mark.parametrize(
    ("since", "named"),
    [
        ("abcd", True),
        ("ABCDEF0123456789", True),
        ("a" * 64, True),
        ("abc", False),
        ("a" * 65, False),
        ("HEAD", False),
        ("-abcd", False),
        ("abcd~1", False),
    ],
)
def test_only_hexadecimal_commit_names_are_for_git_to_look_up(since: str, named: bool) -> None:
    assert is_commit_name(since) is named


def test_a_cutoff_from_git_keeps_reviews_started_after_it() -> None:
    query = read_finding_query({"since": "fedcba9"})
    assert isinstance(query, FindingQuery)
    page = word_finding_page(TWO_SESSIONS, query, "every_session", at(35))
    assert page.startswith(f"{counts_with(0, weak_test=1)}\n\ns-new · task 2 · F1 ·")


def test_a_commit_two_tasks_landed_as_counts_from_the_later_one() -> None:
    twice = ("s-twice", (landed("1", "bbbbbbb2222", ended=45),))
    page = page_of((*TWO_SESSIONS, twice), since="bbbbbbb")
    assert page == f"{counts_with(0)}\n\nNo findings yet."


def test_an_unknown_kind_is_refused_listing_the_kinds() -> None:
    assert refusal_of(TWO_SESSIONS, kind="typo") == (
        f"A finding's kind is one of {FINDING_KINDS_IN_WORDS}, not 'typo'."
    )


@pytest.mark.parametrize("page", [0, "2", True])
def test_a_bad_page_is_refused_as_list_tasks_refuses_it(page: object) -> None:
    assert refusal_of(TWO_SESSIONS, page=page) == NO_PAGE


def test_a_filed_prompt_over_1000_characters_is_cut_with_the_mark() -> None:
    long_prompt = "x" * 1200
    session: SessionTasks = (
        "s",
        (review("1", 5, (finding("F1", "other", task="2"),), ()), filed("2", long_prompt)),
    )
    cut = "x" * (1000 - len(CUT_MARK)) + CUT_MARK
    expected = "\n".join(f"    {line}" for line in cut.split("\n"))
    assert f"Filed as task 2:\n{expected}\n\nFindings" in page_of((session,))


def test_a_filed_task_from_another_session_is_not_shown() -> None:
    session: SessionTasks = ("s", (review("1", 5, (finding("F1", "other", task="9"),), ()),))
    assert "Filed as task" not in page_of((session, ("t", (filed("9", "Elsewhere"),))))


def test_a_whole_codebase_reviews_findings_show_no_commit() -> None:
    session: SessionTasks = ("s", (review("1", 5, (finding("F1", "other"),), reviewed=()),))
    assert "s · task 1 · F1 · Title F1 · tests · other · filed · commit —" in page_of((session,))


def test_the_reviewed_commit_is_the_first_reviewed_task_that_has_one() -> None:
    tasks = (
        filed("1", "Not landed"),
        landed("2", "2222222abc", ended=2),
        landed("3", "3333333abc", ended=3),
        review("4", 5, (finding("F1", "other"),), reviewed=("9", "1", "2", "3")),
    )
    assert "· commit 2222222\n" in page_of((("s", tasks),))


def test_reviews_without_a_start_time_sort_last() -> None:
    tasks = (
        review("1", None, (finding("F1", "other"),), ()),
        review("2", 5, (finding("F1", "other"),), ()),
    )
    page = page_of((("s", tasks),))
    assert page.index("s · task 2 ·") < page.index("s · task 1 ·")


def test_the_open_session_alone_is_said_under_the_counts() -> None:
    page = page_of((NEW_SESSION,), reach="open_session_only")
    assert page.startswith(
        f"{counts_with(1, weak_test=1)}\n"
        "Saved sessions couldn't be read, so this covers the open session only.\n\n"
    )


def many_findings(count: int) -> tuple[SessionTasks, ...]:
    findings = tuple(finding(f"F{n}", "other") for n in range(1, count + 1))
    return (("s", (review("1", 5, findings, ()),)),)


def test_25_findings_give_20_on_page_one_with_a_footer_naming_the_next_call() -> None:
    page = page_of(many_findings(25), kind="other")
    entries = [line for line in page.split("\n") if line.startswith("s · task 1 ·")]
    assert len(entries) == 20
    assert entries[0].startswith("s · task 1 · F1 ·")
    assert entries[-1].startswith("s · task 1 · F20 ·")
    assert page.endswith(
        '\n\nFindings: page 1 of 2; list_findings(kind="other", page=2) shows the next 20.'
    )


def test_page_two_of_25_findings_gives_the_last_5_after_the_counts() -> None:
    page = page_of(many_findings(25), page=2)
    entries = [line for line in page.split("\n") if line.startswith("s · task 1 ·")]
    assert page.startswith(f"{counts_with(0, other=25)}\n\n")
    assert [entry.split(" · ")[2] for entry in entries] == ["F21", "F22", "F23", "F24", "F25"]
    assert page.endswith("\n\nFindings: page 2 of 2.")


def test_the_footer_names_since_when_it_was_given() -> None:
    sessions = (("s", (landed("0", "abcdef0", ended=1), *many_findings(21)[0][1])),)
    page = page_of(sessions, since="abc")
    assert page.endswith('list_findings(since="abc", page=2) shows the next 20.')


@pytest.mark.parametrize(
    ("sessions", "page", "text"),
    [
        (many_findings(25), 3, "There are only 2 pages of findings."),
        (many_findings(5), 2, "There is only 1 page of findings."),
        ((), 2, "There are no findings yet."),
    ],
)
def test_a_page_past_the_end_is_refused_as_list_tasks_refuses_it(
    sessions: Sequence[SessionTasks], page: int, text: str
) -> None:
    assert page_of(sessions, page=page) == text


def test_a_kind_past_the_end_names_the_kind() -> None:
    assert page_of(TWO_SESSIONS, kind="stale_docs", page=2) == (
        "There are no stale_docs findings yet."
    )
