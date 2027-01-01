from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.roles import RoleAvailability
from orbit.agent.domain.scenario_judging import (
    HIDDEN_FIX,
    NO_CODER_STOPPED,
    NO_VERDICT,
    NO_WORDS,
    NO_WRITER_STOPPED,
    NOT_ARBITER,
    QUOTED,
    VERDICTS,
    FixPolicy,
    JudgementStale,
    ScenarioJudgement,
    act_on_judged,
    count_arbiters,
    count_fix,
    decide_arbiter,
    decide_fix,
    find_arbiter_limit,
    find_fixed_scenario,
    find_quoted,
    find_scenario_plans,
    find_stale,
    is_failure_over,
    is_fixing,
    is_judging,
    is_retired_work,
    list_retired_work,
    read_judged_scenario,
    read_judgement,
    refuse_judging,
    refuse_quoting,
    reopen_fixed,
    word_arbiter_prompt,
    word_arbiters_capped,
    word_arbiters_stopped,
    word_dispute_unstaffed,
    word_fix_capped,
    word_fix_unstaffed,
    word_fixes_stopped,
    word_judged,
    word_judgement_stale,
    word_retired_work,
    word_scenario_fix,
)
from orbit.agent.domain.scenario_tools import NO_SCENARIO_ID
from orbit.agent.domain.scenario_writing import NO_PLAN_RECORD, REPAIRS_STOPPED
from orbit.agent.domain.scenarios import (
    ArbiterVerdict,
    LoadedScenario,
    ScenarioApproval,
    ScenarioFiles,
    ScenarioRefused,
    ScenarioStatus,
    ScenarioVerdict,
    StoredScenario,
)
from orbit.protocol import (
    ARBITER,
    CODER,
    SCENARIO_FIX_ORIGIN,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    TaskSpec,
    TaskState,
    TaskStatus,
)
from tests.scenario_helpers import SCENARIO

STAFFED = FixPolicy(3, "enabled")
FILE_LINE = "assert login(token).status == 'quartz-refused-41'"
OUTPUT_LINE = "AssertionError: expected quartz-refused-41"
FILES = ScenarioFiles({"test_login.py": f"def test_login():\n    {FILE_LINE}\n"}, ("pytest",))
WORDS = "A login with an expired token is let in; it should be refused."
RECORD = "docs/plans/00112-feature-hidden-scenarios.md"
NOW = datetime(2027, 1, 1, 9, 0, tzinfo=UTC)


def stored(
    status: ScenarioStatus = "failing",
    approval: ScenarioApproval = "approved",
    fix_attempts: int = 0,
    scenario_id: int = 1,
) -> StoredScenario:
    scenario = replace(SCENARIO, status=status, approval=approval, fix_attempts=fix_attempts)
    return StoredScenario(scenario_id, scenario)


def loaded(output: str | None = OUTPUT_LINE) -> LoadedScenario:
    return LoadedScenario(stored(), FILES, output)


def task(
    prompt: str,
    origin: str,
    role: str = CODER,
    status: TaskStatus = "pending",
    task_id: str = "9",
) -> TaskState:
    return TaskState(
        id=task_id, task=TaskSpec(prompt=prompt, role=role), status=status, origin=origin
    )


def linked(state: TaskState, *scenarios: int) -> TaskState:
    return state.model_copy(update={"scenarios": scenarios})


def test_a_judgement_reads_its_scenario_verdict_and_trimmed_words() -> None:
    arguments = {"scenario": 1, "verdict": "code", "words": f"  {WORDS}\n"}
    assert read_judgement(arguments) == ScenarioJudgement(1, "code", WORDS)


@pytest.mark.parametrize(
    ("arguments", "refusal"),
    [
        ({"scenario": 0, "verdict": "code", "words": WORDS}, NO_SCENARIO_ID),
        ({"id": 1, "verdict": "code", "words": WORDS}, NO_SCENARIO_ID),
        ({"scenario": 1, "verdict": "requirement", "words": WORDS}, NO_VERDICT),
        ({"scenario": 1, "words": WORDS}, NO_VERDICT),
        ({"scenario": 1, "verdict": "scenario", "words": " \n"}, NO_WORDS),
        ({"scenario": 1, "verdict": "scenario", "words": "x" * 2001}, NO_WORDS),
    ],
    ids=["no id", "id under another name", "unknown verdict", "no verdict", "blank", "too long"],
)
def test_a_judgement_missing_a_part_is_refused(arguments: dict[str, Any], refusal: str) -> None:
    assert read_judgement(arguments) == ArgumentsRefused(refusal)


def test_words_of_two_thousand_characters_are_taken() -> None:
    arguments = {"scenario": 1, "verdict": "scenario", "words": "x" * 2000}
    assert read_judgement(arguments) == ScenarioJudgement(1, "scenario", "x" * 2000)


def test_a_long_line_of_the_files_or_output_repeated_in_the_words_is_found_once() -> None:
    words = f"It fails: {FILE_LINE}, {OUTPUT_LINE} and {FILE_LINE} again."
    assert find_quoted(words, FILES.files, OUTPUT_LINE) == (FILE_LINE, OUTPUT_LINE)


def test_lines_under_sixteen_characters_besides_spaces_are_never_found() -> None:
    files = {"a.py": "x = 1 + 2 + 3 + 4 + 5\n\n   \nfifteen_chars_x\n"}
    assert find_quoted("x = 1 + 2 + 3 + 4 + 5 fifteen_chars_x", files, None) == ()


def test_a_line_of_sixteen_characters_is_found() -> None:
    assert find_quoted("say sixteen_chars_xy now", {"a.py": "sixteen_chars_xy"}, None) == (
        "sixteen_chars_xy",
    )


@pytest.mark.parametrize(
    "words",
    [f"The code broke: {FILE_LINE}", f"It printed {OUTPUT_LINE}"],
    ids=["a file's line", "the output's line"],
)
def test_words_repeating_the_files_or_output_are_refused(words: str) -> None:
    assert refuse_quoting(words, loaded()) == QUOTED


def test_words_reusing_only_the_sentence_and_interface_are_taken() -> None:
    sentence_file = ScenarioFiles(
        {"test_x.py": f'"""\n{SCENARIO.sentence}\n{SCENARIO.interface}\n"""\n'}, ("pytest",)
    )
    words = f"{SCENARIO.sentence} The {SCENARIO.interface} lets the user in."
    assert refuse_quoting(words, LoadedScenario(stored(), sentence_file, None)) is None


def test_words_of_behaviour_alone_are_taken() -> None:
    assert refuse_quoting(WORDS, loaded()) is None


ARBITER_HEAD = "Judge hidden scenario S1: A late login is refused"
FIX_HEAD = "Make S1's behaviour hold: A late login is refused"


@pytest.mark.parametrize(
    ("scenario", "tasks", "decided"),
    [
        (stored(), (), "queue"),
        (stored(approval="draft"), (), "unneeded"),
        (stored(status="passing"), (), "unneeded"),
        (stored(status="disputed"), (), "unneeded"),
        (stored(), (task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER),), "going"),
        (stored(), (task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER, "running"),), "going"),
        (stored(), (task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER, "completed"),), "queue"),
        (stored(), (task(ARBITER_HEAD, SCENARIO_ORIGIN),), "queue"),
        (stored(), (task(FIX_HEAD, SCENARIO_FIX_ORIGIN),), "going"),
        (stored(), (task(FIX_HEAD, SCENARIO_FIX_ORIGIN, status="running"),), "going"),
        (stored(), (task(FIX_HEAD, SCENARIO_FIX_ORIGIN, status="completed"),), "queue"),
        (stored(), (task(FIX_HEAD, "manual"),), "queue"),
        (stored(scenario_id=11), (task(FIX_HEAD, SCENARIO_FIX_ORIGIN),), "queue"),
    ],
    ids=[
        "approved and failing",
        "a draft",
        "passing",
        "disputed",
        "an arbiter pending",
        "an arbiter running",
        "an arbiter done",
        "a coder's task so titled",
        "a fix pending",
        "a fix running",
        "a fix landed",
        "a task so titled of another origin",
        "another scenario's fix",
    ],
)
def test_an_arbiter_is_queued_only_for_an_approved_failure_none_judges_or_fixes(
    scenario: StoredScenario, tasks: tuple[TaskState, ...], decided: str
) -> None:
    assert decide_arbiter(scenario, tasks, STAFFED, None, "enabled") == decided


def ended_arbiters(count: int, status: TaskStatus = "gave_up") -> tuple[TaskState, ...]:
    return tuple(
        task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER, status, str(number)) for number in range(count)
    )


@pytest.mark.parametrize(
    ("fixes", "ended", "decided"),
    [(0, 1, "queue"), (0, 2, "capped"), (3, 4, "queue"), (3, 5, "capped"), (3, 9, "capped")],
)
def test_arbiters_of_a_scenario_stop_at_its_fixes_and_two_spare(
    fixes: int, ended: int, decided: str
) -> None:
    policy = FixPolicy(fixes, "enabled")
    decided_now = decide_arbiter(stored(), ended_arbiters(ended), policy, None, "enabled")
    assert decided_now == decided


def test_a_capped_scenario_needing_no_arbiter_stays_unneeded() -> None:
    decided = decide_arbiter(
        stored(status="passing"), ended_arbiters(5), STAFFED, "code", "enabled"
    )
    assert decided == "unneeded"


def test_an_arbiter_going_holds_back_the_cap() -> None:
    tasks = (*ended_arbiters(5), task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER, task_id="x"))
    assert decide_arbiter(stored(), tasks, STAFFED, None, "enabled") == "going"


@pytest.mark.parametrize(
    ("fix_attempts", "policy", "unacted", "decided"),
    [
        (0, FixPolicy(3, "missing"), "code", "held"),
        (3, FixPolicy(3, "enabled"), "code", "held"),
        (0, FixPolicy(3, "enabled"), "code", "queue"),
        (2, FixPolicy(3, "enabled"), "code", "queue"),
        (3, FixPolicy(4, "enabled"), "code", "queue"),
        (0, FixPolicy(3, "missing"), "scenario", "queue"),
        (0, FixPolicy(3, "enabled"), "scenario", "queue"),
        (0, FixPolicy(3, "missing"), None, "queue"),
        (3, FixPolicy(3, "enabled"), None, "queue"),
    ],
    ids=[
        "code with no coder",
        "code past the fixes",
        "code with a coder enabled again",
        "code below the fixes",
        "code with the fixes raised",
        "a scenario verdict with no coder",
        "a scenario verdict with a writer",
        "no verdict with no coder",
        "no verdict past the fixes",
    ],
)
def test_an_unacted_code_verdict_holds_back_the_next_arbiter_until_a_fix_could_be_queued(
    fix_attempts: int, policy: FixPolicy, unacted: ArbiterVerdict | None, decided: str
) -> None:
    scenario = stored(fix_attempts=fix_attempts)
    tasks = ended_arbiters(1, "completed")
    assert decide_arbiter(scenario, tasks, policy, unacted, "enabled") == decided


@pytest.mark.parametrize(
    ("unacted", "writer", "decided"),
    [
        ("scenario", "missing", "held"),
        ("scenario", "enabled", "queue"),
        ("unclear", "missing", "queue"),
        (None, "missing", "queue"),
    ],
)
def test_an_unacted_scenario_verdict_holds_back_the_next_arbiter_while_no_writer_can_repair(
    unacted: ArbiterVerdict | None, writer: RoleAvailability, decided: str
) -> None:
    tasks = ended_arbiters(1, "completed")
    assert decide_arbiter(stored(), tasks, STAFFED, unacted, writer) == decided


def test_the_arbiter_cap_comes_before_a_held_verdict() -> None:
    held = decide_arbiter(stored(), ended_arbiters(5), FixPolicy(3, "missing"), "code", "enabled")
    assert held == "capped"


def test_the_arbiter_limit_is_the_fixes_and_two_spare() -> None:
    assert (find_arbiter_limit(0), find_arbiter_limit(4)) == (2, 6)


def test_arbiters_are_counted_settled_or_not_for_their_own_scenario_alone() -> None:
    tasks = (
        *ended_arbiters(2, "completed"),
        task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER, "running", "r"),
        task(ARBITER_HEAD.replace("S1", "S11"), SCENARIO_ORIGIN, ARBITER, task_id="o"),
        task(ARBITER_HEAD, SCENARIO_ORIGIN, CODER, task_id="c"),
        task(ARBITER_HEAD, "manual", ARBITER, task_id="m"),
    )
    assert count_arbiters(1, tasks) == 3


def test_the_arbiters_cap_notice_names_the_scenario_its_arbiters_and_sentence() -> None:
    assert word_arbiters_capped(stored(), 5) == (
        f"S1 still fails after 5 arbiters, so Orbit has stopped judging it: {SCENARIO.sentence}"
    )


def test_the_unstaffed_fix_notice_names_the_scenario_and_sentence() -> None:
    assert word_fix_unstaffed(stored()) == (
        f"S1 still fails, and no coder is enabled to fix it: {SCENARIO.sentence}"
    )


def test_the_unstaffed_dispute_notice_names_the_scenario_and_the_arbiters_words() -> None:
    assert word_dispute_unstaffed(stored(), "It binds to a private helper.") == (
        "The arbiter found S1 wrong, and no scenario writer is enabled to repair it:"
        " It binds to a private helper."
    )


@pytest.mark.parametrize(
    ("scenario", "tasks", "stale"),
    [
        (stored(), (), False),
        (stored(), (task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER, "running"),), False),
        (stored(), (task(FIX_HEAD, SCENARIO_FIX_ORIGIN, status="completed"),), False),
        (stored(scenario_id=11), (task(FIX_HEAD, SCENARIO_FIX_ORIGIN),), False),
        (stored(approval="draft"), (), True),
        (stored(status="passing"), (), True),
        (stored(status="waiting"), (), True),
        (stored(status="disputed"), (), True),
        (stored(), (task(FIX_HEAD, SCENARIO_FIX_ORIGIN),), True),
        (stored(), (task(FIX_HEAD, SCENARIO_FIX_ORIGIN, status="running"),), True),
    ],
    ids=[
        "approved and failing",
        "its own arbiter running",
        "a fix landed",
        "another scenario's fix",
        "a draft",
        "passing",
        "reset to waiting",
        "disputed",
        "a fix pending",
        "a fix running",
    ],
)
def test_a_verdict_is_acted_on_only_for_an_approved_failure_none_fixes(
    scenario: StoredScenario, tasks: tuple[TaskState, ...], stale: bool
) -> None:
    expected = JudgementStale(scenario.id) if stale else None
    assert find_stale(scenario, tasks) == expected


CODE_WRONG = ScenarioVerdict("code", WORDS)


def with_verdict(before: StoredScenario, verdict: ScenarioVerdict = CODE_WRONG) -> StoredScenario:
    return replace(before, scenario=replace(before.scenario, verdict=verdict))


def test_acting_on_a_verdict_changes_an_approved_failure_keeping_the_verdict() -> None:
    assert act_on_judged(stored(), (), CODE_WRONG, count_fix) == with_verdict(
        stored(fix_attempts=1)
    )


@pytest.mark.parametrize("kind", VERDICTS)
def test_acting_on_any_verdict_replaces_the_last_one_kept(kind: ArbiterVerdict) -> None:
    verdict = ScenarioVerdict(kind, "Newer words.")
    before = with_verdict(stored())

    assert act_on_judged(before, (), verdict, lambda held: held) == with_verdict(stored(), verdict)


def test_acting_on_a_verdict_on_a_passing_scenario_leaves_it_stale() -> None:
    assert act_on_judged(stored(status="passing"), (), CODE_WRONG, count_fix) == JudgementStale(1)


def test_acting_on_a_verdict_while_a_fix_is_pending_leaves_it_stale() -> None:
    tasks = (task(FIX_HEAD, SCENARIO_FIX_ORIGIN),)
    assert act_on_judged(stored(), tasks, CODE_WRONG, count_fix) == JudgementStale(1)


def test_acting_on_a_verdict_on_a_retired_scenario_is_refused() -> None:
    assert act_on_judged(stored(status="retired"), (), CODE_WRONG, count_fix) == ScenarioRefused(
        "Scenario S1 is retired."
    )


def test_a_verdict_whose_act_is_refused_keeps_nothing() -> None:
    refused = ScenarioRefused("No.")

    assert act_on_judged(stored(), (), CODE_WRONG, lambda _: refused) == refused


def test_a_stale_verdict_is_worded_by_its_scenario() -> None:
    assert word_judgement_stale(JudgementStale(4)) == (
        "S4 needs no verdict now: it isn't failing, or a fix for it is going."
    )


@pytest.mark.parametrize(
    ("prompt", "judged"),
    [
        ("Judge hidden scenario S1: A late login is refused\n\nSentence: x", 1),
        ("  Judge hidden scenario S12: x", 12),
        ("Judge hidden scenario S1:", 1),
        ("Judge hidden scenario S1 x", None),
        ("Judge hidden scenario 1: x", None),
        ("Judge hidden scenario Sx: x", None),
        ("Judge hidden scenario S-1: x", None),
        ("Make S1's behaviour hold: x", None),
        ("Fix it.\n\nJudge hidden scenario S1: x", None),
        ("x", None),
    ],
)
def test_the_judged_scenario_is_read_from_an_arbiters_title(
    prompt: str, judged: int | None
) -> None:
    assert read_judged_scenario(task(prompt, SCENARIO_ORIGIN, ARBITER)) == judged


@pytest.mark.parametrize(
    ("prompt", "scenario_id", "refusal"),
    [
        ("Judge hidden scenario S1: x", 1, None),
        ("Judge hidden scenario S1: x", 2, "This task judges S1 only, not S2."),
        ("Judge hidden scenario S12: x", 1, "This task judges S12 only, not S1."),
        ("Fix the login.", 1, NOT_ARBITER),
    ],
)
def test_an_arbiter_may_judge_only_the_scenario_its_title_names(
    prompt: str, scenario_id: int, refusal: str | None
) -> None:
    assert refuse_judging(task(prompt, SCENARIO_ORIGIN, ARBITER), scenario_id) == refusal


def test_an_arbiters_prompt_names_the_scenario_it_judges() -> None:
    prompt = word_arbiter_prompt(stored(scenario_id=7), ())
    assert read_judged_scenario(task(prompt, SCENARIO_ORIGIN, ARBITER)) == 7


def test_an_arbiter_linked_to_its_scenario_judges_it_whatever_its_title() -> None:
    arbiter = linked(task("Look at it", SCENARIO_ORIGIN, ARBITER), 4)
    assert read_judged_scenario(arbiter) == 4


def test_a_linked_arbiter_may_judge_only_its_scenario_not_the_one_its_title_names() -> None:
    arbiter = linked(task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER), 4)
    assert refuse_judging(arbiter, 1) == "This task judges S4 only, not S1."
    assert refuse_judging(arbiter, 4) is None


def test_a_linked_task_of_another_role_judges_nothing() -> None:
    writer = linked(task(ARBITER_HEAD, SCENARIO_ORIGIN, SCENARIO_WRITER), 1)
    assert refuse_judging(writer, 1) == NOT_ARBITER


def test_a_task_off_the_board_judges_nothing() -> None:
    assert refuse_judging(None, 1) == NOT_ARBITER


@pytest.mark.parametrize(
    ("state", "judging"),
    [
        (linked(task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER), 1), True),
        (linked(task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER), 2), False),
        (linked(task("Judge it", SCENARIO_ORIGIN, ARBITER), 1), True),
        (task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER), True),
        (linked(task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER, "completed"), 1), False),
        (linked(task(ARBITER_HEAD, SCENARIO_ORIGIN, CODER), 1), False),
    ],
    ids=[
        "linked to it",
        "titled for it but linked to another",
        "linked whatever its title",
        "saved before links, by its title",
        "linked but settled",
        "linked but not an arbiter",
    ],
)
def test_an_arbiter_judges_the_scenario_it_is_linked_to_or_titled_for_when_unlinked(
    state: TaskState, judging: bool
) -> None:
    assert is_judging(state, 1) is judging


@pytest.mark.parametrize(
    ("state", "fixing"),
    [
        (linked(task(FIX_HEAD, SCENARIO_FIX_ORIGIN), 1), True),
        (linked(task(FIX_HEAD, SCENARIO_FIX_ORIGIN), 2), False),
        (linked(task("Fix the login", SCENARIO_FIX_ORIGIN), 1), True),
        (task(FIX_HEAD, SCENARIO_FIX_ORIGIN), True),
        (linked(task(FIX_HEAD, "manual"), 1), False),
    ],
    ids=[
        "linked to it",
        "titled for it but linked to another",
        "linked whatever its title",
        "saved before links, by its title",
        "linked but of another origin",
    ],
)
def test_a_fix_fixes_the_scenario_it_is_linked_to_or_titled_for_when_unlinked(
    state: TaskState, fixing: bool
) -> None:
    assert is_fixing(state, 1) is fixing


def test_arbiters_linked_to_another_scenario_arent_counted_for_the_titled_one() -> None:
    tasks = (
        linked(task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER, "completed", "1"), 1),
        linked(task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER, "completed", "2"), 2),
        linked(task("Judge it", SCENARIO_ORIGIN, ARBITER, "gave_up", "3"), 1),
        task(ARBITER_HEAD, SCENARIO_ORIGIN, ARBITER, "gave_up", "4"),
    )
    assert count_arbiters(1, tasks) == 3


def test_a_linked_fix_names_its_scenario_whatever_its_title() -> None:
    fix = linked(task(FIX_HEAD, SCENARIO_FIX_ORIGIN, "completed"), 2)
    assert find_fixed_scenario(fix, (stored(), stored(scenario_id=2))) == 2


def test_retiring_a_scenario_cancels_its_linked_arbiters_and_fixes_alone() -> None:
    tasks = (
        linked(task("Judge it", SCENARIO_ORIGIN, role=ARBITER, task_id="1"), 1),
        linked(task("Fix it", SCENARIO_FIX_ORIGIN, task_id="2"), 1),
        linked(task(ARBITER_HEAD, SCENARIO_ORIGIN, role=ARBITER, task_id="3"), 2),
        linked(task(FIX_HEAD, SCENARIO_FIX_ORIGIN, task_id="4"), 2),
        task(FIX_HEAD, SCENARIO_FIX_ORIGIN, task_id="5"),
    )
    assert list_retired_work(1, tasks) == ("1", "2", "5")


FALLBACK_PROMPT = "Fix the failing checks of task 9: Unit tests failed"


def test_a_fallback_fix_of_a_scenarios_fix_task_isnt_fixing_the_scenario() -> None:
    board = TaskBoard()
    fix_id = board.add_triggered(TaskSpec(prompt=FIX_HEAD), SCENARIO_FIX_ORIGIN, scenarios=(1,))
    fallback_id = board.add(TaskSpec(prompt=FALLBACK_PROMPT), fixes=fix_id)
    fallback = board.get(fallback_id)
    assert (fallback.origin, fallback.scenarios) == (SCENARIO_FIX_ORIGIN, ())
    assert not is_fixing(fallback, 1)
    assert is_fixing(board.get(fix_id), 1)


def test_a_fallback_fix_whose_scenario_fix_task_was_removed_isnt_fixing_the_scenario() -> None:
    board = TaskBoard()
    fix_id = board.add_triggered(TaskSpec(prompt=FIX_HEAD), SCENARIO_FIX_ORIGIN, scenarios=(1,))
    fallback_id = board.add(TaskSpec(prompt=FALLBACK_PROMPT), fixes=fix_id)
    board.finish(fix_id, "unverified", NOW)
    board.remove(fix_id)
    fallback = board.get(fallback_id)
    assert fallback.fixes_removed == (fix_id,)
    assert not is_fixing(fallback, 1)
    assert list_retired_work(1, board.tasks) == ()


@pytest.mark.parametrize(
    ("fix_attempts", "limit", "decided"),
    [(0, 3, "queue"), (2, 3, "queue"), (3, 3, "capped"), (2, 2, "capped"), (5, 2, "capped")],
)
def test_a_fix_is_queued_until_its_attempts_reach_the_limit(
    fix_attempts: int, limit: int, decided: str
) -> None:
    assert decide_fix(stored(fix_attempts=fix_attempts), FixPolicy(limit, "enabled")) == decided


@pytest.mark.parametrize(
    ("fix_attempts", "decided"), [(0, "no_coder"), (2, "no_coder"), (3, "capped")]
)
def test_a_fix_with_no_coder_enabled_gets_no_coder_unless_capped(
    fix_attempts: int, decided: str
) -> None:
    policy = FixPolicy(3, "missing")
    assert decide_fix(stored(fix_attempts=fix_attempts), policy) == decided


def test_the_arbiters_prompt_names_the_scenario_its_line_and_plans_but_never_files_or_output() -> (
    None
):
    prompt = word_arbiter_prompt(stored(), (RECORD,))
    assert prompt == (
        f"{ARBITER_HEAD}\n\n"
        "A second run confirmed S1's failure. Call read_scenario with id 1 for its files, command"
        " and last output, read the code in your copy, and call judge_scenario with scenario 1 and"
        " your verdict.\n\n"
        f"Sentence: {SCENARIO.sentence}\n\n"
        f"Interface: {SCENARIO.interface}\n\n"
        f"Read the plan records:\n- {RECORD}"
    )


def test_the_fix_prompt_carries_the_sentence_interface_words_and_plans_by_behaviour() -> None:
    prompt = word_scenario_fix(stored(), WORDS, (RECORD,))
    assert prompt == (
        f"{FIX_HEAD}\n\n"
        f"Where\nRead the plan records:\n- {RECORD}\n\n"
        "Change\n"
        f"- Sentence: {SCENARIO.sentence}\n"
        f"- Interface: {SCENARIO.interface}\n"
        f"- What the code does wrong: {WORDS}\n"
        f"- {HIDDEN_FIX}\n\n"
        "Done\n- The behaviour holds as the sentence says, pinned by your tests."
    )


def test_a_fix_with_no_plan_record_points_at_the_plans_index() -> None:
    assert f"Where\n{NO_PLAN_RECORD}" in word_scenario_fix(stored(), WORDS, ())


def test_the_plans_are_those_the_needed_tasks_prompts_name() -> None:
    tasks = (
        task(f"Build it.\n\nWhere: {RECORD}", "planner", task_id="1"),
        task("Other.\n\nWhere: docs/plans/00001-other.md", "planner", task_id="2"),
    )
    assert find_scenario_plans(stored(), tasks) == (RECORD,)


def test_the_capped_notice_names_the_scenario_its_fixes_and_its_sentence() -> None:
    assert word_fix_capped(stored(fix_attempts=2)) == (
        f"S1 still fails after 2 fixes, so Orbit has stopped fixing it: {SCENARIO.sentence}"
    )


def test_the_judged_reply_names_the_scenario_and_verdict() -> None:
    assert word_judged(ScenarioJudgement(4, "scenario", WORDS)) == "Judged S4: scenario."


@pytest.mark.parametrize(
    ("state", "found"),
    [
        (task(FIX_HEAD, SCENARIO_FIX_ORIGIN, status="completed"), 1),
        (task("Make S11's behaviour hold: x", SCENARIO_FIX_ORIGIN, status="completed"), None),
        (task(FIX_HEAD, "manual", status="completed"), None),
    ],
    ids=["its fix", "an unheld scenario's fix", "a task so titled of another origin"],
)
def test_a_fix_task_names_its_scenario_among_those_held(
    state: TaskState, found: int | None
) -> None:
    assert find_fixed_scenario(state, (stored(), stored(scenario_id=2))) == found


def test_retiring_a_scenario_cancels_only_its_arbiters_and_fixes_still_pending() -> None:
    tasks = (
        task(ARBITER_HEAD, SCENARIO_ORIGIN, role=ARBITER, task_id="1"),
        task(FIX_HEAD, SCENARIO_FIX_ORIGIN, task_id="2"),
        task(ARBITER_HEAD, SCENARIO_ORIGIN, role=ARBITER, status="running", task_id="3"),
        task(FIX_HEAD, SCENARIO_FIX_ORIGIN, status="running", task_id="4"),
        task(FIX_HEAD, SCENARIO_FIX_ORIGIN, status="completed", task_id="5"),
        task("Make S11's behaviour hold: x", SCENARIO_FIX_ORIGIN, task_id="6"),
        task(FIX_HEAD, "manual", task_id="7"),
    )
    assert list_retired_work(1, tasks) == ("1", "2")


def cancelled(origin: str, reason: str, status: TaskStatus = "cancelled") -> TaskState:
    return task(FIX_HEAD, origin, status=status).model_copy(update={"reason": reason})


@pytest.mark.parametrize(
    ("state", "retired"),
    [
        (cancelled(SCENARIO_FIX_ORIGIN, "Cancelled: S4 was retired"), True),
        (cancelled(SCENARIO_ORIGIN, "Cancelled: S12 was retired"), True),
        (cancelled(SCENARIO_FIX_ORIGIN, "Cancelled: S4 was retired", "error"), False),
        (cancelled("manual", "Cancelled: S4 was retired"), False),
        (cancelled(SCENARIO_FIX_ORIGIN, "Interrupted"), False),
        (cancelled(SCENARIO_FIX_ORIGIN, "Cancelled: Sx was retired"), False),
        (cancelled(SCENARIO_FIX_ORIGIN, "Cancelled: S4 was retired."), False),
    ],
)
def test_only_scenario_work_cancelled_by_a_retirement_is_retired_work(
    state: TaskState, retired: bool
) -> None:
    assert is_retired_work(state) is retired


def test_work_cancelled_by_a_retirement_says_which_scenario() -> None:
    assert word_retired_work(4) == "Cancelled: S4 was retired"


@pytest.mark.parametrize(
    ("status", "reopened"),
    [("failing", "waiting"), ("passing", "passing"), ("disputed", "disputed")],
)
def test_a_landed_fix_leaves_only_a_failing_scenario_waiting(
    status: ScenarioStatus, reopened: ScenarioStatus
) -> None:
    assert reopen_fixed(stored(status=status)).scenario.status == reopened


@pytest.mark.parametrize(
    ("status", "approval", "over"),
    [
        ("failing", "approved", False),
        ("passing", "approved", True),
        ("waiting", "approved", True),
        ("disputed", "approved", True),
        ("retired", "approved", True),
        ("failing", "draft", True),
    ],
)
def test_a_failure_is_over_once_its_scenario_is_no_longer_approved_and_failing(
    status: ScenarioStatus, approval: ScenarioApproval, over: bool
) -> None:
    assert is_failure_over(stored(status=status, approval=approval)) is over


def test_counting_a_fix_adds_one_and_refuses_a_retired_scenario() -> None:
    assert count_fix(stored(fix_attempts=1)) == stored(fix_attempts=2)
    assert count_fix(stored(status="retired")) == ScenarioRefused("Scenario S1 is retired.")


def test_counting_a_fix_as_it_is_queued_clears_why_orbit_stopped_but_keeps_the_verdict() -> None:
    before = with_verdict(stored(fix_attempts=1))
    stopped = replace(before, scenario=replace(before.scenario, stopped=NO_CODER_STOPPED))

    assert count_fix(stopped) == with_verdict(stored(fix_attempts=2))


@pytest.mark.parametrize(
    ("stopped", "reason"),
    [
        (word_fixes_stopped(stored(fix_attempts=3)), "Orbit stopped fixing it after 3 fixes."),
        (word_arbiters_stopped(4), "Orbit stopped judging it after 4 arbiters."),
        (NO_CODER_STOPPED, "No coder is enabled to fix it."),
        (NO_WRITER_STOPPED, "No scenario writer is enabled to repair it."),
        (REPAIRS_STOPPED, "Orbit stopped repairing it after 3 tries to write it."),
    ],
    ids=["fixes", "arbiters", "no coder", "no writer", "repairs"],
)
def test_why_orbit_stopped_is_the_notices_sentence_without_the_scenario(
    stopped: str, reason: str
) -> None:
    assert stopped == reason
