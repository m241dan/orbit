from typing import Any

import pytest

from orbit.agent.domain.checks import ConfiguredChecks, build_checks_values
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.layers import DEFAULT, PACKAGE, Layer
from orbit.agent.domain.machine import Machine
from orbit.agent.domain.proving import build_finding_values
from orbit.agent.domain.reviews import (
    DIFF_HELD,
    BatchReview,
    CommitReview,
    Finding,
    JobKind,
    KnowledgeReview,
    MergeBriefing,
    OwnReview,
    ReviewJob,
    SuperReview,
    finished_values,
    review_values,
)
from orbit.agent.domain.template_variables import DIFF, TASK, TASK_SKILLS, TRIGGER
from orbit.agent.domain.triggers import (
    COMMITS,
    EVENT_NAMES,
    EVENTS,
    FINDINGS_REPORTED,
    GUARD_NAMES,
    MANUAL,
    REVIEWS_FINISHED,
    SESSION_STARTED,
    SET_FINISHED,
    TASK_LANDED,
    WHEN_VALUES,
    SetOutcome,
    Trigger,
    TriggerEvent,
    check_triggers,
    find_template_variables,
    is_review_trigger,
    load_built_in_triggers,
    merge_triggers,
    narrow_to_raised,
    render_held_prompt,
    render_template,
    set_finished_event,
    set_finished_values,
    trigger_place,
    trigger_tab,
)
from orbit.agent.domain.verification import MAX_OUTPUT_CHARACTERS, trim_output
from orbit.protocol import (
    BUILT_IN_ROLE_NAMES,
    KNOWLEDGE_REVIEW,
    KNOWLEDGE_SWEEP,
    LESSONS,
    OVERVIEW,
    SUPER_REVIEW,
)
from tests.agent_fakes import SHIPPED_TRIGGERS

PROJECT = Layer("project", "/src/app/.orbit/config.toml")
ROLES = ("coder", "reviewer")
REVIEW = Trigger(
    on="task_landed", role="reviewer", prompt="Review {commit}", guards=("review-rounds",)
)
SETS = ("slow",)
CHECK = Trigger(on="session_started", when={"verification": "configured"}, checks="slow")
PACKAGE_TRIGGERS = {"review": REVIEW, "check": CHECK}


def loaded(fields: dict[str, Any]) -> Trigger:
    return load_built_in_triggers({"triggers": {"x": fields}})["x"]


def problems(**fields: Any) -> str:
    with pytest.raises(ConfigError) as raised:
        check_triggers({"x": Trigger(**fields)}, ROLES, SETS)
    return str(raised.value)


def test_the_events_are_the_records_with_their_when_fields() -> None:
    assert EVENT_NAMES == (
        "session_started",
        "task_landed",
        "task_finished",
        "commits",
        "manual",
        "reviews_finished",
        "findings_reported",
        "set_finished",
        "scenario_saved",
        "schedule",
    )
    assert {name: event.fields for name, event in EVENTS.items()} == {
        "session_started": ("verification",),
        "task_landed": ("role", "origin", "review"),
        "task_finished": ("role", "origin", "status"),
        "commits": ("role", "origin"),
        "manual": (),
        "reviews_finished": ("findings", "review"),
        "findings_reported": ("review",),
        "set_finished": ("set", "status"),
        "scenario_saved": (),
        "schedule": (),
    }


def test_verification_findings_and_review_have_values_fixed_by_orbit_on_each_event() -> None:
    assert WHEN_VALUES == {
        "session_started": {"verification": ("configured", "missing")},
        "task_landed": {"review": ("commit", "batch")},
        "reviews_finished": {
            "findings": ("some", "none"),
            "review": ("commit", "batch", "super", "set"),
        },
        "findings_reported": {"review": ("commit", "batch", "super", "set")},
        "set_finished": {"status": ("passed", "failed")},
    }


def test_every_event_gives_its_trigger_and_its_own_variables() -> None:
    assert {name: event.variables for name, event in EVENTS.items()} == {
        "session_started": ("trigger", "checks"),
        "task_landed": (
            "trigger",
            "commit",
            "task",
            "title",
            "diff",
            "missing",
            "concerns",
            "cap",
            "queued",
            "landed_since",
            "own_findings",
            "test_changes",
            "task_skills",
        ),
        "task_finished": ("trigger",),
        "commits": (
            "trigger",
            "commit",
            "cap",
            "queued",
            "since_commits",
            "changed_files",
            "last_commit",
            "last_run",
            "sample",
            "touched_concepts",
            "concept_sample",
            "all_concepts",
        ),
        "manual": ("trigger", "checks"),
        "reviews_finished": (
            "trigger",
            "title",
            "commit",
            "findings",
            "cap",
            "queued",
            "landed_since",
            "messages",
        ),
        "findings_reported": (
            "trigger",
            "finding",
            "title",
            "body",
            "lens",
            "severity",
            "kind",
            "commit",
            "spec",
        ),
        "set_finished": ("trigger", "set", "status", "commit", "output"),
        "scenario_saved": ("trigger",),
        "schedule": ("trigger",),
    }


def _job(kind: JobKind) -> ReviewJob:
    return ReviewJob(commits=("1a2b3c4d5e",), round=0, kind=kind)


@pytest.mark.parametrize("kind", [SuperReview(), KnowledgeReview(), OwnReview(LESSONS)])
def test_a_whole_reviews_values_and_its_trigger_fill_every_commits_variable(
    kind: JobKind,
) -> None:
    filled = {*review_values(_job(kind), 3, ()), TRIGGER}
    assert filled == set(EVENTS[COMMITS].variables)


@pytest.mark.parametrize("kind", [CommitReview(), BatchReview("batch-1")])
def test_a_landing_reviews_values_and_its_callers_fill_every_task_landed_variable(
    kind: JobKind,
) -> None:
    filled = {*review_values(_job(kind), 3, ()), TRIGGER, DIFF, TASK, TASK_SKILLS}
    assert filled == set(EVENTS[TASK_LANDED].variables)


def test_a_finished_reviews_values_and_its_trigger_fill_every_reviews_finished_variable() -> None:
    filled = {*finished_values(_job(CommitReview()), (), 3, MergeBriefing()), TRIGGER}
    assert filled == set(EVENTS[REVIEWS_FINISHED].variables)


def test_a_findings_values_and_its_trigger_fill_every_findings_reported_variable() -> None:
    finding = Finding("f1", "bugs", "Off by one", "The loop stops early.", "blocking")
    filled = {*build_finding_values(finding, "1a2b3c4d5e", "spec"), TRIGGER}
    assert filled == set(EVENTS[FINDINGS_REPORTED].variables)


def test_a_finished_sets_values_and_its_trigger_fill_every_set_finished_variable() -> None:
    filled = {
        *set_finished_values(SetOutcome("slow", "1a2b3c4d5e", ("Tests", "1 failed"))),
        TRIGGER,
    }
    assert filled == set(EVENTS[SET_FINISHED].variables)


@pytest.mark.parametrize("event", [SESSION_STARTED, MANUAL])
def test_the_checks_values_and_their_trigger_fill_every_variable_of_events_given_checks(
    event: str,
) -> None:
    filled = {*build_checks_values(ConfiguredChecks(), Machine()), TRIGGER}
    assert filled == set(EVENTS[event].variables)


def test_set_finished_gives_a_passing_runs_set_status_and_commit_and_no_output() -> None:
    outcome = SetOutcome("mutation", "1a2b3c4d5e")
    assert set_finished_event(outcome) == TriggerEvent(
        "set_finished", {"set": "mutation", "status": "passed"}
    )
    assert set_finished_values(outcome) == {
        "set": "mutation",
        "status": "passed",
        "commit": "1a2b3c4",
        "output": "",
    }


def test_set_finished_gives_a_failing_runs_step_and_output_as_its_output() -> None:
    outcome = SetOutcome("mutation", "1a2b3c4d5e", ("Mutation tests", "  3 survived \n"))
    assert set_finished_event(outcome).fields == {"set": "mutation", "status": "failed"}
    assert set_finished_values(outcome)["output"] == (
        "Mutation tests failed. Its output:\n\n3 survived"
    )


def test_set_finished_gives_a_reported_runs_report_as_its_output_and_fails_it() -> None:
    outcome = SetOutcome("fuzz", "1a2b3c4d5e", report="fuzz found 1 new problem.\n\n### A")
    assert set_finished_event(outcome).fields == {"set": "fuzz", "status": "failed"}
    assert set_finished_values(outcome)["output"] == "fuzz found 1 new problem.\n\n### A"


def test_a_failing_runs_output_says_when_there_was_none() -> None:
    outcome = SetOutcome("mutation", "1a2b3c4", ("Mutation tests", " \n"))
    assert set_finished_values(outcome)["output"] == "Mutation tests failed, with no output."


def test_a_failing_runs_output_is_trimmed_as_the_panel_trims_it() -> None:
    long = "x" * (MAX_OUTPUT_CHARACTERS + 100)
    outcome = SetOutcome("mutation", "1a2b3c4", ("Mutation tests", long))
    output = set_finished_values(outcome)["output"]
    assert output == f"Mutation tests failed. Its output:\n\n{trim_output(long)}"


def test_the_guards_are_the_records() -> None:
    assert GUARD_NAMES == (
        "review-rounds",
        "raised-finding",
        "suggestions-pending",
        "not-queued",
        "dedupe",
        "code-changed",
        "bundle-present",
        "checks-configured",
        "scenario-ready",
    )


def test_a_trigger_leaves_out_what_it_doesnt_need() -> None:
    trigger = Trigger(on="task_finished", role="coder", prompt="Tidy up")
    assert trigger.when == {}
    assert trigger.guards == ()
    assert (trigger.every, trigger.checks, trigger.label) == (None, None, None)
    assert (trigger.manual, trigger.draft, trigger.enabled) == (False, False, True)


def test_when_takes_a_value_or_a_list_of_values() -> None:
    trigger = loaded(
        {"on": "commits", "role": "coder", "prompt": "Go", "when": {"origin": ["manual"]}}
    )
    assert trigger.when == {"origin": ("manual",)}
    assert loaded({"on": "task_landed", "checks": "slow", "when": {"role": "coder"}}).when == {
        "role": "coder"
    }


def test_every_field_has_a_description() -> None:
    assert all(field.description for field in Trigger.model_fields.values())


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        (
            {"on": "landed"},
            "triggers.x.on: landed isn't an event; the events are session_started, task_landed,"
            " task_finished, commits, manual, reviews_finished, findings_reported, set_finished,"
            " scenario_saved, schedule.",
        ),
        (
            {"on": "commits", "guards": ["review-rounds", "nightly"]},
            "triggers.x.guards: nightly isn't a guard; the guards are review-rounds,"
            " raised-finding, suggestions-pending, not-queued, dedupe, code-changed,"
            " bundle-present, checks-configured, scenario-ready.",
        ),
        ({"on": "commits", "every": 0}, "triggers.x.every: Input should be greater than 0"),
        ({"on": "commits", "colour": "red"}, "triggers.x.colour: Extra inputs are not permitted"),
        ({"on": "commits", "checks": 3}, "triggers.x.checks: Input should be a valid string"),
    ],
)
def test_a_trigger_is_refused_naming_its_field_and_value(
    fields: dict[str, Any], problem: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        loaded(fields)
    assert str(raised.value) == problem


def test_a_triggers_name_is_a_plain_name() -> None:
    with pytest.raises(ConfigError) as raised:
        load_built_in_triggers({"triggers": {"a.b": {"on": "manual"}}})
    assert str(raised.value) == (
        "triggers.a.b: a trigger's name is a plain name: letters, digits, - and _"
    )


@pytest.mark.parametrize(
    ("name", "reviews"),
    [
        (SUPER_REVIEW, True),
        (KNOWLEDGE_REVIEW, True),
        (KNOWLEDGE_SWEEP, True),
        (LESSONS, True),
        (OVERVIEW, False),
        ("review", False),
    ],
)
def test_only_the_whole_review_triggers_are_review_triggers(name: str, reviews: bool) -> None:
    assert is_review_trigger(name) is reviews


def test_a_tasks_tab_is_that_of_the_trigger_its_origin_names() -> None:
    tabbed = {"review": REVIEW.model_copy(update={"tab": "review"}), "check": CHECK}
    assert trigger_tab(tabbed, "review", "reviewer") == "review"


def test_a_task_has_no_tab_when_its_origin_names_no_trigger_or_one_without() -> None:
    assert (
        trigger_tab(PACKAGE_TRIGGERS, "planner", "planner"),
        trigger_tab(PACKAGE_TRIGGERS, "check", "coder"),
    ) == (None, None)


def test_a_merge_pass_fix_coder_has_no_tab_but_the_merge_pass_reviewer_has_its_triggers() -> None:
    assert (
        trigger_tab(SHIPPED_TRIGGERS, "merge-pass", "coder"),
        trigger_tab(SHIPPED_TRIGGERS, "merge-pass", "reviewer"),
    ) == (None, "review")


def test_a_suggestions_place_is_that_of_the_trigger_its_merge_pass_origin_names() -> None:
    placed = {"review": REVIEW.model_copy(update={"place": "next"}), "check": CHECK}
    assert (trigger_place(placed, "review"), trigger_place(placed, "check")) == ("next", "end")


def test_a_suggestions_place_is_the_end_when_its_origin_names_no_trigger() -> None:
    assert trigger_place(PACKAGE_TRIGGERS, "planner") == "end"


def test_the_merge_pass_files_next_and_the_super_merge_pass_at_the_end() -> None:
    assert (
        trigger_place(SHIPPED_TRIGGERS, "merge-pass"),
        trigger_place(SHIPPED_TRIGGERS, "super-merge-pass"),
    ) == ("next", "end")


def test_the_package_keeps_its_triggers_in_order() -> None:
    data = {
        "triggers": {
            "b": {"on": "manual", "role": "coder", "prompt": "b.md"},
            "a": {"on": "commits", "checks": "slow"},
        }
    }
    assert list(load_built_in_triggers(data)) == ["b", "a"]


def test_valid_triggers_pass() -> None:
    check_triggers(PACKAGE_TRIGGERS, ROLES, SETS)


GO = {"role": "coder", "prompt": "Go"}
RUN = {"checks": "slow"}
RUN_SCENARIOS = {"checks": "scenarios"}
BY_HAND = {"on": "manual", "manual": True}
OPENED = {"on": "session_started", **RUN}
NOT_A_ROLE = "isn't a role; the roles are coder, reviewer."
OFF_REMOVED = 'when.verification = "off" was removed: set up verification with the planner.'
STATES = "isn't a value of verification; its values are configured, missing."
STATUSES = "isn't a value of status; its values are passed, failed."
SET_VARIABLES = (
    "isn't a variable of set_finished; its variables are {trigger}, {set}, {status}, {commit},"
    " {output}."
)
NEEDS_LANDING = 'guards: review-rounds needs on = "task_landed".'
NEEDS_ROUNDS = 'guards: raised-finding needs review-rounds and on = "task_landed".'
NEEDS_ROLE = "guards: raised-finding needs a role; a trigger running a set has none."
RAISED = ("review-rounds", "raised-finding")
NEEDS_SCENARIO_EVENT = 'guards: scenario-ready needs on = "task_landed" or "scenario_saved".'


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ({**GO, "role": "tidier"}, f"role: tidier {NOT_A_ROLE}"),
        ({**GO, "role": ("reviewer", "coder", "reviewer")}, "role: reviewer is listed twice."),
        ({**GO, "role": ("coder", "coder", "coder")}, "role: coder is listed 3 times."),
        ({}, "role: a trigger needs a role, or checks naming a set."),
        ({**GO, **RUN}, "checks: a trigger has a role or checks, not both."),
        ({"role": "coder"}, "prompt: a trigger with a role needs a prompt."),
        ({**RUN, "prompt": "Go"}, "prompt: checks queues no task, so it takes no prompt."),
        (
            {**GO, "prompt": "Look at {diff} for {trigger}"},
            "prompt: {diff} isn't a variable of task_finished; its variables are {trigger}.",
        ),
        ({**GO, "on": "set_finished", "prompt": "{diff}"}, f"prompt: {{diff}} {SET_VARIABLES}"),
        (
            {"on": "task_landed", **RUN, "when": {"status": "done"}},
            "when: status isn't a field of task_landed; its fields are role, origin, review.",
        ),
        (
            {**BY_HAND, "label": "C", **RUN, "when": {"role": "x"}},
            "when: role isn't a field of manual; it has none.",
        ),
        ({**OPENED, "when": {"verification": "missng"}}, f"when: missng {STATES}"),
        ({**OPENED, "when": {"verification": "off"}}, OFF_REMOVED),
        ({**OPENED, "when": {"verification": ("missing", "off")}}, OFF_REMOVED),
        ({"on": "set_finished", **RUN, "when": {"status": "off"}}, f"when: off {STATUSES}"),
        ({"on": "set_finished", **RUN, "when": {"status": "maybe"}}, f"when: maybe {STATUSES}"),
        (
            {"on": "task_landed", **RUN, "when": {"review": "nothing"}},
            "when: nothing isn't a value of review; its values are commit, batch.",
        ),
        ({"on": "task_landed", **RUN, "when": {"role": "codr"}}, f"when: codr {NOT_A_ROLE}"),
        (
            {"on": "task_landed", **RUN, "when": {"role": ("coder", "codr")}},
            f"when: codr {NOT_A_ROLE}",
        ),
        ({"on": "task_landed", **GO, "every": 5}, 'every: every = 5 needs on = "commits".'),
        ({**BY_HAND, **GO}, "label: manual = true needs a label."),
        ({**BY_HAND, **GO, "label": ""}, "label: manual = true needs a label."),
        ({"on": "commits", **GO, "paths": ("src/**",)}, 'paths: paths needs on = "task_landed".'),
        (
            {"on": "task_landed", **GO, "paths": ()},
            "paths: a list of paths names at least one glob.",
        ),
        ({**GO, "guards": ("review-rounds",)}, NEEDS_LANDING),
        ({"on": "commits", **GO, "guards": ("review-rounds",)}, NEEDS_LANDING),
        ({**GO, "guards": ("review-rounds",), "enabled": False}, NEEDS_LANDING),
        (
            {"on": "commits", **GO, "guards": ("code-changed",)},
            'guards: code-changed needs on = "task_landed".',
        ),
        (
            {"on": "task_landed", **GO, "guards": ("bundle-present",)},
            'guards: bundle-present needs on = "commits".',
        ),
        ({"on": "task_landed", **GO, "guards": ("raised-finding",)}, NEEDS_ROUNDS),
        ({"on": "commits", **GO, "guards": ("scenario-ready",)}, NEEDS_SCENARIO_EVENT),
        ({**RUN, "guards": ("scenario-ready",)}, NEEDS_SCENARIO_EVENT),
        (
            {"on": "scenario_saved", **GO, "prompt": "{commit}"},
            "prompt: {commit} isn't a variable of scenario_saved; its variables are {trigger}.",
        ),
        (
            {"on": "scenario_saved", **RUN, "when": {"review": "commit"}},
            "when: review isn't a field of scenario_saved; it has none.",
        ),
        ({"on": "task_landed", **RUN, "guards": RAISED}, NEEDS_ROLE),
    ],
)
def test_a_trigger_with_one_problem_is_refused_naming_it(
    fields: dict[str, Any], problem: str
) -> None:
    assert problems(**{"on": "task_finished", **fields}) == f"triggers.x.{problem}"


@pytest.mark.parametrize(
    ("fields", "found"),
    [
        (
            {**GO, "role": ("tidier", "coder", "tidier")},
            [f"role: tidier {NOT_A_ROLE}", "role: tidier is listed twice."],
        ),
        (
            {**OPENED, "when": {"verification": ("off", "missng")}},
            [OFF_REMOVED, f"when: missng {STATES}"],
        ),
        (
            {**GO, "on": "set_finished", "prompt": "{a} {b} {a} {set}"},
            [f"prompt: {{a}} {SET_VARIABLES}", f"prompt: {{b}} {SET_VARIABLES}"],
        ),
        (
            {**GO, "when": {"step": "Lint"}, "guards": ("review-rounds",), "every": 2},
            [
                "when: step isn't a field of task_finished; its fields are role, origin, status.",
                NEEDS_LANDING,
                'every: every = 2 needs on = "commits".',
            ],
        ),
        ({**GO, "guards": RAISED}, [NEEDS_LANDING, NEEDS_ROUNDS]),
    ],
)
def test_each_problem_of_a_trigger_is_named_once_on_its_own_line_in_order(
    fields: dict[str, Any], found: list[str]
) -> None:
    message = problems(**{"on": "task_finished", **fields})
    assert message.splitlines() == [f"triggers.x.{problem}" for problem in found]


def test_a_list_of_distinct_roles_passes_and_keeps_its_order() -> None:
    trigger = Trigger(on="task_finished", role=("reviewer", "coder"), prompt="Go")
    check_triggers({"x": trigger}, ROLES)
    assert trigger.roles == ("reviewer", "coder")


def test_a_trigger_runs_a_set_a_step_is_in() -> None:
    check_triggers({"slow": Trigger(on="commits", checks="slow")}, ROLES, ("slow", "fast"))


@pytest.mark.parametrize("on", ["task_landed", "scenario_saved"])
def test_a_trigger_running_orbits_scenarios_set_passes_with_no_step_in_a_set(on: str) -> None:
    guarded = Trigger.model_validate({"on": on, **RUN_SCENARIOS, "guards": ["scenario-ready"]})
    check_triggers({"x": guarded}, ROLES)


def test_a_trigger_running_a_set_no_step_is_in_is_refused_naming_the_sets() -> None:
    with pytest.raises(ConfigError) as raised:
        check_triggers({"x": Trigger(on="commits", checks="slwo")}, ROLES, ("slow", "fast"))
    assert str(raised.value) == (
        "triggers.x.checks: slwo isn't a set a step is in; the sets are slow, fast."
    )


def test_a_trigger_running_a_set_without_sets_is_refused_saying_there_are_none() -> None:
    with pytest.raises(ConfigError) as raised:
        check_triggers({"x": Trigger(on="commits", checks="slow")}, ROLES)
    assert str(raised.value) == (
        "triggers.x.checks: slow isn't a set a step is in; no step is in a set."
    )


@pytest.mark.parametrize("checks", ["task-checks", "gate"])
def test_a_trigger_built_naming_the_task_checks_is_refused_as_naming_no_set(checks: str) -> None:
    assert loaded({"on": "session_started", "checks": checks}).checks == checks
    assert problems(on="session_started", checks=checks) == (
        f"triggers.x.checks: {checks} isn't a set a step is in; the sets are slow."
    )


def test_a_landing_review_of_the_super_review_is_refused_though_reviews_finished_takes_it() -> None:
    assert problems(on="task_landed", checks="slow", when={"review": "super"}) == (
        "triggers.x.when: super isn't a value of review; its values are commit, batch."
    )
    check_triggers(
        {"x": Trigger(on="reviews_finished", checks="slow", when={"review": "super"})},
        ROLES,
        SETS,
    )


def test_a_set_finished_trigger_may_name_any_set_and_either_status() -> None:
    when: dict[str, str | tuple[str, ...]] = {
        "set": "renamed-long-ago",
        "status": ("passed", "failed"),
    }
    prompt = "{trigger}: {set} {status} at {commit}.\n\n{output}"
    check_triggers({"x": Trigger(on="set_finished", role="coder", prompt=prompt, when=when)}, ROLES)


@pytest.mark.parametrize("review", ["commit", "batch", ("commit", "batch")])
def test_each_landing_review_is_taken(review: str | tuple[str, ...]) -> None:
    trigger = Trigger(on="task_landed", checks="slow", when={"review": review})
    check_triggers({"x": trigger}, ROLES, SETS)


@pytest.mark.parametrize(
    "when",
    [
        {"verification": "configured"},
        {"verification": "missing"},
        {"verification": ("configured", "missing")},
    ],
)
def test_each_verification_state_is_taken(when: dict[str, Any]) -> None:
    check_triggers({"x": Trigger(on="session_started", checks="slow", when=when)}, ROLES, SETS)


def test_the_roles_are_taken_in_when() -> None:
    when: dict[str, str | tuple[str, ...]] = {
        "role": ("coder", "reviewer"),
        "origin": "anyone",
        "status": "whatever",
    }
    check_triggers({"x": Trigger(on="task_finished", checks="slow", when=when)}, ROLES, SETS)


def test_each_unknown_value_in_when_is_refused_after_the_other_problems() -> None:
    trigger = Trigger(
        on="task_landed",
        role="nope",
        prompt="{nope}",
        when={"role": ("codr", "coder", "revewer"), "status": "done"},
    )
    with pytest.raises(ConfigError) as raised:
        check_triggers({"x": trigger}, ROLES)
    assert str(raised.value).splitlines() == [
        "triggers.x.role: nope isn't a role; the roles are coder, reviewer.",
        "triggers.x.prompt: {nope} isn't a variable of task_landed; its variables are {trigger},"
        " {commit}, {task}, {title}, {diff}, {missing}, {concerns}, {cap}, {queued},"
        " {landed_since}, {own_findings}, {test_changes}, {task_skills}.",
        "triggers.x.when: codr isn't a role; the roles are coder, reviewer.",
        "triggers.x.when: revewer isn't a role; the roles are coder, reviewer.",
        "triggers.x.when: status isn't a field of task_landed; its fields are role, origin,"
        " review.",
    ]


def built_in_problems(name: str, **fields: Any) -> list[str]:
    with pytest.raises(ConfigError) as raised:
        check_triggers({name: Trigger(**fields)}, ROLES)
    return str(raised.value).splitlines()


def test_the_overview_on_commits_using_a_variable_manual_doesnt_give_is_refused() -> None:
    fields = {"on": "commits", "every": 20, "role": "coder", "prompt": "Update {changed_files}"}
    assert built_in_problems(OVERVIEW, **fields) == [
        "triggers.overview.prompt: {changed_files} isn't a variable of manual, the event"
        " overview fires with by hand; the variables both commits and manual give are"
        " {trigger}."
    ]


def test_the_overview_on_commits_using_checks_is_refused_as_commits_doesnt_give_it() -> None:
    fields = {"on": "commits", "every": 20, "role": "coder", "prompt": "Update {checks}"}
    assert built_in_problems(OVERVIEW, **fields) == [
        "triggers.overview.prompt: {checks} isn't a variable of commits; its variables are"
        " {trigger}, {commit}, {cap}, {queued}, {since_commits}, {changed_files}, {last_commit},"
        " {last_run}, {sample}, {touched_concepts}, {concept_sample}, {all_concepts}."
    ]


def test_the_super_review_on_manual_using_checks_is_refused_as_commits_doesnt_give_it() -> None:
    fields = {"on": "manual", "label": "Super review", "role": "coder", "prompt": "Go {checks}"}
    assert built_in_problems(SUPER_REVIEW, **fields) == [
        "triggers.super-review.prompt: {checks} isn't a variable of commits, the event"
        " super-review fires with by hand; the variables both manual and commits give are"
        " {trigger}."
    ]


@pytest.mark.parametrize("name", [SUPER_REVIEW, KNOWLEDGE_REVIEW, KNOWLEDGE_SWEEP, LESSONS])
def test_a_review_trigger_on_manual_using_a_commits_variable_is_refused(name: str) -> None:
    fields = {"on": "manual", "label": "Review", "role": "coder", "prompt": "Go {commit}"}
    assert built_in_problems(name, **fields) == [
        f"triggers.{name}.prompt: {{commit}} isn't a variable of manual; its variables are"
        " {trigger}, {checks}."
    ]


def test_the_overview_on_commits_using_only_trigger_passes() -> None:
    overview = Trigger(on="commits", every=20, role="coder", prompt="Update the {trigger}")
    check_triggers({OVERVIEW: overview}, ROLES)


def test_a_trigger_of_its_own_is_checked_against_its_event_alone() -> None:
    triggers = {
        "nightly": Trigger(on="commits", every=5, role="coder", prompt="Read {changed_files}"),
        "audit": Trigger(on="manual", label="Audit", role="coder", prompt="Audit {checks}"),
    }
    check_triggers(triggers, ROLES)


def test_a_manual_trigger_of_its_own_using_a_variable_manual_doesnt_give_is_refused() -> None:
    fields = {
        "on": "commits",
        "every": 5,
        "manual": True,
        "label": "X",
        "role": "coder",
        "prompt": "Look at {commit}",
    }
    assert built_in_problems("x", **fields) == [
        "triggers.x.prompt: {commit} isn't a variable of manual, the event x fires with by"
        " hand; the variables both commits and manual give are {trigger}."
    ]


def test_a_projects_commits_trigger_using_last_commit_loads() -> None:
    since = Trigger(on="commits", every=5, role="coder", prompt="Read since {last_commit}")
    check_triggers({"audit": since}, ROLES)


def test_a_trigger_on_another_event_using_last_commit_is_refused() -> None:
    fields = {"on": "task_landed", "role": "coder", "prompt": "Read since {last_commit}"}
    [problem] = built_in_problems("audit", **fields)
    assert problem.startswith(
        "triggers.audit.prompt: {last_commit} isn't a variable of task_landed; its variables are"
    )


def test_the_lessons_trigger_fired_by_hand_may_use_the_commits_variables() -> None:
    lessons = Trigger(
        on="commits",
        every=10,
        manual=True,
        label="Lessons",
        role="coder",
        prompt="{commit} {last_commit} {since_commits} {queued}",
    )
    check_triggers({LESSONS: lessons}, ROLES)


def test_a_trigger_of_its_own_without_manual_may_use_its_events_variables() -> None:
    triggers = {"x": Trigger(on="commits", every=5, role="coder", prompt="Look at {commit}")}
    check_triggers(triggers, ROLES)


def test_a_manual_trigger_of_its_own_on_manual_may_use_manuals_variables() -> None:
    audit = Trigger(
        on="manual", manual=True, label="Audit", role="coder", prompt="Audit {checks} {trigger}"
    )
    check_triggers({"audit": audit}, ROLES)


def test_the_shipped_built_in_triggers_pass_under_their_default_events() -> None:
    names = (SUPER_REVIEW, KNOWLEDGE_REVIEW, KNOWLEDGE_SWEEP, LESSONS, OVERVIEW)
    check_triggers({name: SHIPPED_TRIGGERS[name] for name in names}, BUILT_IN_ROLE_NAMES)


def unmatchable(glob: str) -> str:
    return (
        f'triggers.x.paths: "{glob}" can never match a git path, which neither starts nor ends'
        ' with "/" and has no empty, "." or ".." part; write a directory as "dir/**".'
    )


@pytest.mark.parametrize(
    "glob", ["src/external/", "/pyproject.toml", "./src/**", "src//a.py", "src/../x"]
)
def test_paths_globs_that_can_never_match_a_git_path_are_refused(glob: str) -> None:
    assert problems(on="task_landed", role="coder", prompt="Go", paths=(glob,)) == (
        unmatchable(glob)
    )


def test_paths_globs_git_paths_can_match_pass() -> None:
    globs = ("src/**/external/**", "pyproject.toml", "**/conftest.py")
    landing = Trigger(on="task_landed", role="coder", prompt="Go", paths=globs)
    check_triggers({"x": landing}, ROLES)
    assert landing.paths == globs


def test_only_the_paths_globs_that_can_never_match_are_refused() -> None:
    paths = ("src/**", "src/external/")
    assert problems(on="task_landed", role="coder", prompt="Go", paths=paths) == (
        unmatchable("src/external/")
    )


def test_paths_on_a_landing_pass() -> None:
    landing = Trigger(on="task_landed", role="coder", prompt="Go", paths=("pyproject.toml",))
    check_triggers({"x": landing}, ROLES)
    assert landing.paths == ("pyproject.toml",)


def test_every_problem_of_every_trigger_is_named_on_a_line_of_its_own() -> None:
    triggers = {
        "a": Trigger(on="task_landed", role="nope", prompt="Go"),
        "b": Trigger(on="commits", role="coder", prompt="Go", manual=True),
    }
    with pytest.raises(ConfigError) as raised:
        check_triggers(triggers, ROLES)
    assert str(raised.value).splitlines() == [
        "triggers.a.role: nope isn't a role; the roles are coder, reviewer.",
        "triggers.b.label: manual = true needs a label.",
    ]


def test_bundle_present_on_commits_is_taken() -> None:
    trigger = Trigger(on="commits", role="reviewer", prompt="Go", guards=("bundle-present",))
    check_triggers({"x": trigger}, ROLES)


def test_code_changed_on_a_landing_is_taken() -> None:
    check_triggers({"x": REVIEW.model_copy(update={"guards": ("code-changed",)})}, ROLES)


def test_review_rounds_on_a_landing_takes_any_role() -> None:
    coder = REVIEW.model_copy(update={"role": "coder"})
    check_triggers({"x": coder}, ROLES)


def test_review_rounds_may_guard_several_enabled_triggers() -> None:
    coder = REVIEW.model_copy(update={"role": "coder"})
    check_triggers({"review": REVIEW, "check": CHECK, "again": REVIEW, "more": coder}, ROLES, SETS)


def test_raised_finding_with_review_rounds_on_a_landing_role_trigger_loads() -> None:
    narrowed = REVIEW.model_copy(update={"guards": ("review-rounds", "raised-finding")})
    check_triggers({"x": narrowed}, ROLES)


def test_without_a_projects_triggers_the_packages_are_merged_from_the_package() -> None:
    merged = merge_triggers(PACKAGE_TRIGGERS, PROJECT, {})
    assert {name: Trigger(**table) for name, table in merged.tables.items()} == PACKAGE_TRIGGERS
    assert merged.layers["review"]["on"] == PACKAGE
    assert merged.layers["review"]["guards"] == PACKAGE
    assert merged.layers["review"]["every"] == DEFAULT
    assert set(merged.layers["review"]) == set(Trigger.model_fields)


def test_a_project_overrides_only_the_fields_it_sets() -> None:
    merged = merge_triggers(PACKAGE_TRIGGERS, PROJECT, {"review": {"enabled": False}})
    assert Trigger(**merged.tables["review"]) == REVIEW.model_copy(update={"enabled": False})
    assert merged.layers["review"]["enabled"] == PROJECT
    assert merged.layers["review"]["prompt"] == PACKAGE


def test_a_project_adds_its_own_triggers_after_the_packages() -> None:
    nightly = {"on": "task_finished", "role": "coder", "prompt": "Tidy up"}
    merged = merge_triggers(PACKAGE_TRIGGERS, PROJECT, {"nightly": nightly, "check": {}})
    assert list(merged.tables) == ["review", "check", "nightly"]
    assert merged.tables["nightly"] == nightly
    assert merged.layers["nightly"]["role"] == PROJECT
    assert merged.layers["nightly"]["guards"] == DEFAULT


def test_what_isnt_a_table_is_left_as_it_is_for_validation_to_refuse() -> None:
    assert merge_triggers(PACKAGE_TRIGGERS, PROJECT, 5).tables == 5
    assert merge_triggers(PACKAGE_TRIGGERS, PROJECT, {"review": 5}).tables["review"] == 5


def test_a_templates_variables_are_its_names_in_braces_each_once() -> None:
    assert find_template_variables("{a} and {b_c}, {a}; {Not} {not one} {}") == ("a", "b_c")


def test_rendering_puts_each_value_in_its_variables_place() -> None:
    assert render_template("Review {commit}: {title}", {"commit": "abc", "title": "T"}) == (
        "Review abc: T"
    )


def test_rendering_drops_a_paragraph_left_empty() -> None:
    template = "Title\n\n{missing}\n\nCap {cap}\n\n{queued}"
    assert render_template(template, {"missing": "", "cap": "5", "queued": " \n"}) == (
        "Title\n\nCap 5"
    )


def test_a_value_of_several_paragraphs_stays_whole() -> None:
    assert render_template("A\n\n{diff}", {"diff": "x\n\n\n\ny"}) == "A\n\nx\n\n\n\ny"


def test_braces_in_values_and_other_braces_are_left_as_they_are() -> None:
    assert render_template("{a} {B} {}", {"a": "{b}"}) == "{b} {B} {}"


def test_a_held_prompt_quotes_diff_held_in_place_of_the_diff_its_values_give() -> None:
    values = {"commit": "abc", "diff": "a changed line"}
    assert render_held_prompt("Review {commit}.\n\n{diff}", values) == (
        f"Review abc.\n\n{DIFF_HELD}"
    )


def test_a_held_prompt_quotes_diff_held_when_its_values_give_no_diff() -> None:
    assert render_held_prompt("{diff}", {}) == DIFF_HELD


def test_narrowing_to_the_raised_keeps_each_trigger_queuing_for_one_for_those_alone() -> None:
    lenses = Trigger(on="task_landed", role=("style-reviewer", "drift-reviewer"), prompt="Go")
    other = Trigger(on="task_landed", role="tests-reviewer", prompt="Go")
    narrowed = narrow_to_raised(
        {"lenses": lenses, "other": other, "check": CHECK}, ("drift-reviewer", "fit-reviewer")
    )
    assert {name: trigger.roles for name, trigger in narrowed.items()} == {
        "lenses": ("drift-reviewer",)
    }
