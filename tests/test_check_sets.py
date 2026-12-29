from typing import Any

import pytest
from pydantic import TypeAdapter

from orbit.agent.domain.checks import VerificationSet
from orbit.agent.domain.config import OrbitConfig, Package, load_layered
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.roles import built_in_roles
from orbit.agent.domain.triggers import verification_state
from orbit.agent.domain.verification import (
    CheckSet,
    SetVisibility,
    VerificationStep,
    choose_visibility,
    withhold_output,
    word_fix_report,
    word_hidden_files_unprepared,
    word_run_failure,
    word_run_report,
    word_set_cancelled,
    word_set_failed,
    word_set_report,
    word_set_unrunnable,
)
from orbit.agent.external.built_in_roles import read_built_in_roles
from orbit.agent.external.built_in_triggers import read_built_in_triggers
from orbit.protocol import BUILT_IN_ROLE_NAMES

INSTRUCTIONS = {name: f"You are orbit's {name}." for name in BUILT_IN_ROLE_NAMES}
ROLES = built_in_roles(read_built_in_roles(), INSTRUCTIONS)
SHIPPED = read_built_in_triggers()
A = {"name": "A", "command": ["a"]}
B = {"name": "B", "command": ["b"]}
C = {"name": "C", "command": ["c"], "set": "slow"}
SLOW_CHECK = {"on": "commits", "checks": "slow"}


def loaded(data: dict[str, Any]) -> OrbitConfig:
    return load_layered(data, Package(ROLES, SHIPPED)).config


def with_steps(*steps: dict[str, Any], **data: Any) -> OrbitConfig:
    return loaded({"verification": {"steps": list(steps)}, "triggers": {"slow": SLOW_CHECK}} | data)


def refusal(data: dict[str, Any]) -> str:
    with pytest.raises(ConfigError) as raised:
        loaded(data)
    return str(raised.value)


def test_a_step_is_in_no_set_unless_it_names_one() -> None:
    assert VerificationStep("A", ("a",)).set is None
    assert with_steps(A, C).verification.steps[1] == VerificationStep("C", ("c",), set="slow")


def test_the_task_checks_are_the_steps_in_no_set_in_order() -> None:
    verification = with_steps(A, C, B).verification
    assert verification.task_checks == (
        VerificationStep("A", ("a",)),
        VerificationStep("B", ("b",)),
    )


def test_without_a_set_anywhere_the_task_checks_are_every_step() -> None:
    verification = loaded({"verification": {"steps": [A, B]}}).verification
    assert verification.task_checks == verification.steps
    assert verification.set_names == ()


def test_the_set_names_are_those_steps_are_in_each_once_in_order() -> None:
    fast = {"name": "D", "command": ["d"], "set": "fast"}
    slower = C | {"name": "E"}
    triggers = {"slow": SLOW_CHECK, "fast": {"on": "commits", "checks": "fast"}}
    config = with_steps(C, A, fast, slower, triggers=triggers)
    assert config.verification.set_names == ("slow", "fast")


def test_with_only_steps_in_sets_verification_is_missing() -> None:
    assert verification_state(with_steps(C).verification.task_checks) == "missing"


def test_a_step_has_a_description_of_its_set() -> None:
    properties = TypeAdapter(VerificationStep).json_schema()["properties"]
    assert properties["set"]["description"] == (
        "The named set it's in; left out, it's one of the task checks every task runs."
    )


def test_a_sets_table_says_whether_it_holds_merges() -> None:
    config = with_steps(verification={"steps": [A, C], "sets": {"slow": {}}})
    assert config.verification.sets == {"slow": VerificationSet()}
    assert not config.verification.sets["slow"].holds_merges
    held = {"steps": [A, C], "sets": {"slow": {"holds_merges": True}}}
    assert with_steps(verification=held).verification.sets == {
        "slow": VerificationSet(holds_merges=True)
    }


def test_without_sets_tables_there_are_none() -> None:
    assert with_steps(A, C).verification.sets == {}


def test_each_set_has_its_steps_in_order_and_reports_without_a_table() -> None:
    d = {"name": "D", "command": ["d"], "set": "nightly"}
    e = {"name": "E", "command": ["e"], "set": "slow"}
    triggers = {"slow": SLOW_CHECK, "nightly": {"on": "commits", "checks": "nightly"}}
    sets = with_steps(A, C, d, e, triggers=triggers).verification.check_sets
    assert sets == (
        CheckSet(
            "slow", (VerificationStep("C", ("c",), "slow"), VerificationStep("E", ("e",), "slow"))
        ),
        CheckSet("nightly", (VerificationStep("D", ("d",), "nightly"),), "reports"),
    )


def test_a_set_whose_table_holds_merges_holds_them() -> None:
    held = {"steps": [A, C], "sets": {"slow": {"holds_merges": True}}}
    [slow] = with_steps(verification=held).verification.check_sets
    assert slow.effect == "holds_merges"


def test_a_set_whose_table_is_hidden_is_hidden() -> None:
    hidden = {"steps": [A, C], "sets": {"slow": {"hidden": True}}}
    [slow] = with_steps(verification=hidden).verification.check_sets
    assert (slow.visibility, slow.effect) == ("hidden", "reports")


def test_a_hidden_set_that_holds_merges_holds_them() -> None:
    held = {"steps": [A, C], "sets": {"slow": {"hidden": True, "holds_merges": True}}}
    [slow] = with_steps(verification=held).verification.check_sets
    assert (slow.visibility, slow.effect) == ("hidden", "holds_merges")


@pytest.mark.parametrize("table", [None, {}, {"hidden": False}])
def test_a_set_is_shown_unless_its_table_hides_it(table: dict[str, Any] | None) -> None:
    sets = {} if table is None else {"slow": table}
    [slow] = with_steps(verification={"steps": [A, C], "sets": sets}).verification.check_sets
    assert slow.visibility == "shown"


def test_hidden_has_its_description() -> None:
    assert VerificationSet.model_fields["hidden"].description == (
        "Whether its steps' output is kept from every agent, the panel, notices and events;"
        " Orbit shows only which step failed."
    )


def test_a_hidden_sets_failure_names_only_its_step() -> None:
    assert word_run_failure("hidden", "slow", ["Soak"], "SECRET-MARKER") == (
        "slow reported: Soak failed. Its output is hidden."
    )


def test_a_hidden_sets_failure_names_each_failed_step_in_order() -> None:
    assert word_run_failure("hidden", "slow", ["Smoke", "Soak"], "SECRET-MARKER") == (
        "slow reported: Smoke, Soak failed. Its output is hidden."
    )


def test_hidden_files_orbit_couldnt_prepare_are_worded_by_the_sets_name() -> None:
    assert word_hidden_files_unprepared("slow") == "Orbit couldn't prepare slow's hidden files."


def test_a_shown_sets_failure_quotes_its_output_as_before() -> None:
    assert word_run_failure("shown", "slow", ["Soak"], "3 failed") == word_set_failed(
        "slow", "Soak", "3 failed"
    )


def test_a_hidden_sets_report_names_only_its_step() -> None:
    assert (
        word_run_report("hidden", "Soak", "SECRET-MARKER") == "Soak failed. Its output is hidden."
    )
    assert word_run_report("shown", "Soak", "3 failed") == word_set_report("Soak", "3 failed")


def test_a_hidden_steps_fix_report_asks_for_the_behaviour_without_its_command_or_output() -> None:
    step = VerificationStep("Soak", ("secret-command",), "slow")
    assert word_fix_report("hidden", step, "SECRET-MARKER") == (
        "The hidden step Soak failed. Its command's output isn't shown to you: fix the behaviour"
        " the step checks, without weakening any check."
    )


def test_a_shown_steps_fix_report_quotes_its_command_and_output() -> None:
    report = word_fix_report("shown", VerificationStep("Soak", ("soak",), "slow"), "3 failed")
    assert report == "This command failed and must pass:\n    soak\n\nIts output:\n\n3 failed"


@pytest.mark.parametrize(
    ("visibilities", "chosen"),
    [((), "shown"), (("shown", "shown"), "shown"), (("shown", "hidden"), "hidden")],
)
def test_a_run_is_hidden_if_any_of_its_visibilities_is(
    visibilities: tuple[SetVisibility, ...], chosen: SetVisibility
) -> None:
    assert choose_visibility(*visibilities) == chosen


def test_hidden_output_is_withheld_and_shown_output_kept() -> None:
    assert (withhold_output("hidden", "x"), withhold_output("shown", "x")) == ("", "x")


def test_without_a_set_anywhere_there_are_no_check_sets() -> None:
    assert with_steps(A, B, triggers={}).verification.check_sets == ()


def test_a_reporting_sets_failure_quotes_its_outputs_last_lines() -> None:
    output = "\n".join(f"line {number}" for number in range(1, 13)) + "\n\n"
    tail = "\n".join(f"line {number}" for number in range(3, 13))
    assert word_set_failed("slow", "Mutation tests", output) == (
        f"slow reported: Mutation tests failed. Its output ended:\n\n{tail}"
    )


def test_a_reporting_sets_failure_quotes_its_output_trimmed() -> None:
    assert word_set_failed("slow", "Soak", "  \n 3 mutants survived \n") == (
        "slow reported: Soak failed. Its output ended:\n\n3 mutants survived"
    )


def test_a_reporting_sets_failure_without_output_says_so() -> None:
    assert word_set_failed("slow", "Soak", " \n ") == "slow reported: Soak failed, with no output"


def test_a_cancelled_sets_note_names_it() -> None:
    assert word_set_cancelled("slow") == "slow cancelled."


def test_an_unrunnable_sets_note_names_it_and_why() -> None:
    assert word_set_unrunnable("slow", "git worktree add failed") == (
        "slow couldn't run: git worktree add failed"
    )


PROGRESS = "run\r10%\r20%\r30%\r40%\r50%\r60%\r70%\r80%\r90%\r100%\r\nform\x0cfeed\nFAILED x\n"


def test_a_reporting_sets_failure_splits_its_output_only_at_newlines() -> None:
    assert word_set_failed("slow", "Mutation tests", PROGRESS) == (
        "slow reported: Mutation tests failed. Its output ended:\n\n"
        "run\r10%\r20%\r30%\r40%\r50%\r60%\r70%\r80%\r90%\r100%\nform\x0cfeed\nFAILED x"
    )


def test_holds_merges_has_its_description() -> None:
    assert VerificationSet.model_fields["holds_merges"].description == (
        "Whether its failure holds merges until a fix lands; otherwise it only reports."
    )


@pytest.mark.parametrize(
    ("verification", "problem"),
    [
        (
            {"steps": [A, C], "sets": {"none": {}}},
            'verification.sets.none: no step is in it; a step joins it with set = "none".',
        ),
        (
            {"steps": [A, C | {"set": "task-checks"}]},
            "verification.steps.2.set: task-checks names the steps in no set; a set takes"
            " another name.",
        ),
        (
            {"steps": [A], "sets": {"task-checks": {}}},
            "verification.sets.task-checks: task-checks names the steps in no set; a set takes"
            " another name.",
        ),
        (
            {"steps": [A, C | {"set": "scenarios"}]},
            "verification.steps.2.set: scenarios is Orbit's own set of hidden scenarios; a set"
            " takes another name.",
        ),
        (
            {"steps": [A], "sets": {"scenarios": {}}},
            "verification.sets.scenarios: scenarios is Orbit's own set of hidden scenarios; a set"
            " takes another name.",
        ),
        (
            {"steps": [C | {"set": "slow.er"}]},
            "verification.steps.1.set: a set's name is a plain name: letters, digits, - and _",
        ),
        (
            {"steps": [A, C], "sets": {"slow": {"holds_merges": "often"}}},
            "verification.sets.slow.holds_merges: Input should be a valid boolean, unable to"
            " interpret input",
        ),
    ],
)
def test_a_bad_set_is_refused_naming_its_setting(
    verification: dict[str, Any], problem: str
) -> None:
    assert refusal({"verification": verification}) == problem


def test_each_set_no_step_is_in_is_refused_on_a_line_of_its_own() -> None:
    sets: dict[str, Any] = {"none": {}, "slow": {}, "other": {}}
    assert refusal({"verification": {"steps": [A, C], "sets": sets}}) == (
        'verification.sets.none: no step is in it; a step joins it with set = "none".\n'
        'verification.sets.other: no step is in it; a step joins it with set = "other".'
    )


def test_a_trigger_runs_a_set() -> None:
    config = with_steps(A, C, triggers={"slow": SLOW_CHECK})
    assert config.triggers["slow"].checks == "slow"


@pytest.mark.parametrize("checks", ["task-checks", "gate"])
def test_a_trigger_naming_the_task_checks_is_refused_as_removed(checks: str) -> None:
    manual = {"on": "manual", "checks": checks, "manual": True, "label": "Check"}
    data = {"verification": {"steps": [A, C]}, "triggers": {"slow": SLOW_CHECK, "check": manual}}
    assert refusal(data) == (
        f'triggers.check.checks = "{checks}" was removed: every task runs the task checks, and'
        " the habitat's proof runs them when the habitat is built; delete this trigger from your"
        " config.toml."
    )


@pytest.mark.parametrize(
    ("steps", "problem"),
    [
        (
            [A, C],
            "triggers.nope.checks: nope isn't a set a step is in; the sets are slow.",
        ),
        (
            [A],
            "triggers.nope.checks: nope isn't a set a step is in; no step is in a set.",
        ),
    ],
)
def test_a_trigger_naming_a_set_no_step_is_in_is_refused(
    steps: list[dict[str, Any]], problem: str
) -> None:
    triggers = {"slow": SLOW_CHECK, "nope": {"on": "commits", "checks": "nope"}}
    data = {"verification": {"steps": steps}, "triggers": triggers}
    assert problem in refusal(data).splitlines()


def test_a_set_no_trigger_runs_is_noted() -> None:
    config = with_steps(A, C, triggers={})
    assert config.notes == ("The set slow has no trigger, so it never runs.",)


def test_a_set_only_a_disabled_trigger_runs_is_noted() -> None:
    config = with_steps(A, C, triggers={"slow": SLOW_CHECK | {"enabled": False}})
    assert config.notes == ("The set slow has no trigger, so it never runs.",)


def test_a_set_a_trigger_runs_isnt_noted() -> None:
    assert with_steps(A, C).notes == ()


def test_the_task_checks_need_no_trigger_of_their_own() -> None:
    assert loaded({"verification": {"steps": [A]}}).notes == ()


@pytest.mark.parametrize(
    ("sets", "background"),
    [
        ({"slow": {"background": True}}, "on"),
        ({"slow": {"background": False}}, "off"),
        ({"slow": {}}, "none"),
        ({}, "none"),
    ],
)
def test_a_sets_background_switch_reaches_its_check_set(
    sets: dict[str, Any], background: str
) -> None:
    verification = {"steps": [A, C], "sets": sets}
    [slow] = loaded({"verification": verification}).verification.check_sets
    assert slow.background == background


def test_background_has_its_description() -> None:
    assert VerificationSet.model_fields["background"].description == (
        "Whether the set runs as a background test while the project is in use: true on,"
        " false a background set that's off; left out, an ordinary set a trigger runs."
    )


HIDDEN_BACKGROUND = (
    "verification.sets.slow.background: a background set's findings are shown to reviewers and"
    " coders, so it can't be hidden."
)
HOLDING_BACKGROUND = (
    "verification.sets.slow.background: a background set only reports, so it can't hold merges."
)


@pytest.mark.parametrize(
    ("table", "problem"),
    [
        ({"background": True, "hidden": True}, HIDDEN_BACKGROUND),
        ({"background": False, "hidden": True}, HIDDEN_BACKGROUND),
        ({"background": True, "holds_merges": True}, HOLDING_BACKGROUND),
        (
            {"background": True, "hidden": True, "holds_merges": True},
            f"{HIDDEN_BACKGROUND}\n{HOLDING_BACKGROUND}",
        ),
    ],
)
def test_a_background_set_that_is_hidden_or_holds_merges_is_refused(
    table: dict[str, Any], problem: str
) -> None:
    assert refusal({"verification": {"steps": [A, C], "sets": {"slow": table}}}) == problem


def test_a_background_set_thats_off_may_hold_merges() -> None:
    table = {"background": False, "holds_merges": True}
    [slow] = loaded(
        {"verification": {"steps": [A, C], "sets": {"slow": table}}}
    ).verification.check_sets
    assert (slow.background, slow.effect) == ("off", "holds_merges")


def test_each_background_problem_is_refused_beside_an_unused_table() -> None:
    sets = {"none": {}, "slow": {"background": False, "hidden": True}}
    assert refusal({"verification": {"steps": [A, C], "sets": sets}}) == (
        'verification.sets.none: no step is in it; a step joins it with set = "none".\n'
        f"{HIDDEN_BACKGROUND}"
    )


@pytest.mark.parametrize("background", [True, False])
def test_a_trigger_running_a_background_set_is_refused(background: bool) -> None:
    verification = {"steps": [A, C], "sets": {"slow": {"background": background}}}
    nightly = {"on": "commits", "checks": "slow"}
    assert refusal({"verification": verification, "triggers": {"nightly": nightly}}) == (
        "triggers.nightly.checks: slow is a background set, which runs without a trigger."
    )


@pytest.mark.parametrize("background", [True, False])
def test_a_background_set_with_no_trigger_isnt_noted(background: bool) -> None:
    verification = {"steps": [A, C], "sets": {"slow": {"background": background}}}
    assert loaded({"verification": verification}).notes == ()
