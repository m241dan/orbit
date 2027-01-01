from typing import Any

import pytest

from orbit.agent.domain.config import (
    SUPER_REVIEW_EVERY_MOVING,
    LayeredConfig,
    OrbitConfig,
    Package,
    load_config,
    load_layered,
)
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.layers import DEFAULT, PACKAGE, Layer, load_user_roles
from orbit.agent.domain.roles import built_in_roles
from orbit.agent.domain.triggers import Trigger, check_triggers
from orbit.agent.external.built_in_roles import read_built_in_roles
from orbit.agent.external.built_in_triggers import read_built_in_triggers
from orbit.protocol import BUILT_IN_ROLE_NAMES, SUPER_REVIEW

INSTRUCTIONS = {name: f"You are orbit's {name}." for name in BUILT_IN_ROLE_NAMES}
ROLES = built_in_roles(read_built_in_roles(), INSTRUCTIONS)
SHIPPED = read_built_in_triggers()
PATH = "/src/app/.orbit/config.toml"
PROJECT = Layer("project", PATH)
NIGHTLY = {"on": "task_finished", "role": "coder", "prompt": "Tidy up"}
ROLE_NAMES = ", ".join(BUILT_IN_ROLE_NAMES)
LENS_TRIGGERS = tuple(
    f"{lens}-review" for lens in ("fit", "bugs", "tests", "logic", "security", "performance")
)
LENSES_OFF = {name: {"enabled": False} for name in LENS_TRIGGERS}
REVIEWS = {
    "on": "task_landed",
    "role": "reviewer",
    "prompt": "Review it.",
    "guards": ["review-rounds"],
}


def layered(data: dict[str, Any]) -> LayeredConfig:
    return load_layered(data, Package(ROLES, SHIPPED), path=PATH)


def loaded(data: dict[str, Any]) -> OrbitConfig:
    return layered(data).config


def refusal(triggers: dict[str, Any], **data: Any) -> str:
    with pytest.raises(ConfigError) as raised:
        loaded({"triggers": triggers, **data})
    return str(raised.value)


def test_a_project_with_no_step_in_a_set_runs_orbits_scenarios_set_from_any_trigger() -> None:
    config = loaded(
        {
            "verification": {"steps": [{"name": "Lint", "command": ["ruff", "check"]}]},
            "triggers": {"again": {"on": "task_landed", "checks": "scenarios"}},
        }
    )
    assert config.verification.set_names == ()
    assert [name for name, t in config.triggers.items() if t.checks == "scenarios"] == [
        "scenarios",
        "scenario-saved",
        "again",
    ]


def test_without_a_projects_triggers_they_are_the_packages_from_the_package() -> None:
    result = layered({})
    assert result.config.triggers == SHIPPED
    assert list(result.config.triggers) == [
        *LENS_TRIGGERS,
        "prove",
        "merge-pass",
        "super-merge-pass",
        "super-review",
        "knowledge-review",
        "knowledge-sweep",
        "lessons",
        "super-fix-review",
        "overview",
        "scenarios",
        "scenario-saved",
    ]
    review = result.trigger_layers["bugs-review"]
    assert (review["on"], review["role"], review["prompt"], review["guards"]) == (PACKAGE,) * 4
    assert (review["every"], review["manual"], review["enabled"]) == (DEFAULT,) * 3


def test_a_project_overrides_only_the_fields_it_sets() -> None:
    result = layered({"triggers": {SUPER_REVIEW: {"every": 5}}})
    assert result.config.triggers[SUPER_REVIEW] == SHIPPED[SUPER_REVIEW].model_copy(
        update={"every": 5}
    )
    assert result.trigger_layers[SUPER_REVIEW]["every"] == PROJECT
    assert result.trigger_layers[SUPER_REVIEW]["label"] == PACKAGE


def test_a_project_replaces_a_shipped_prompt_whole() -> None:
    config = loaded({"triggers": {"bugs-review": {"prompt": "Review {commit}."}}})
    assert config.triggers["bugs-review"].prompt == "Review {commit}."


def test_a_project_adds_its_own_trigger_after_the_shipped_ones() -> None:
    result = layered({"triggers": {"nightly": NIGHTLY}})
    assert list(result.config.triggers)[-1] == "nightly"
    assert result.config.triggers["nightly"] == Trigger(
        on="task_finished", role="coder", prompt="Tidy up"
    )
    assert result.trigger_layers["nightly"]["role"] == PROJECT
    assert result.trigger_layers["nightly"]["guards"] == DEFAULT


def test_a_project_can_disable_a_shipped_trigger() -> None:
    triggers = loaded({"triggers": {"bugs-review": {"enabled": False}}}).triggers
    assert not triggers["bugs-review"].enabled


def test_a_project_trigger_loads_without_the_packages_too() -> None:
    config = load_config({"triggers": {"nightly": NIGHTLY}}, ROLES)
    assert list(config.triggers) == ["nightly"]


def test_a_trigger_for_a_disabled_role_is_valid() -> None:
    config = loaded({"roles": {"coder": {"enabled": False}}, "triggers": {"nightly": NIGHTLY}})
    assert config.triggers["nightly"].role == "coder"


def test_a_trigger_taking_a_disabled_roles_tasks_is_valid() -> None:
    nightly = NIGHTLY | {"when": {"role": ["coder", "planner"]}}
    config = loaded({"roles": {"coder": {"enabled": False}}, "triggers": {"nightly": nightly}})
    assert config.triggers["nightly"].when == {"role": ("coder", "planner")}


def test_a_trigger_for_a_projects_own_role_is_valid() -> None:
    tidier = {"instructions": "Tidy.", "lane": "tidy", "workspace": "snapshot", "verify": False}
    nightly = NIGHTLY | {"role": "tidier"}
    config = loaded({"roles": {"tidier": tidier}, "triggers": {"nightly": nightly}})
    assert config.triggers["nightly"].role == "tidier"


@pytest.mark.parametrize(
    ("trigger", "problem"),
    [
        (
            NIGHTLY | {"on": "someday"},
            "triggers.nightly.on: someday isn't an event; the events are session_started,"
            " task_landed, task_finished, commits, manual, reviews_finished, findings_reported,"
            " set_finished, scenario_saved, schedule.",
        ),
        (
            NIGHTLY | {"role": []},
            "triggers.nightly.role: a list of roles names at least one.",
        ),
        (
            NIGHTLY | {"guards": ["weekly"]},
            "triggers.nightly.guards: weekly isn't a guard; the guards are review-rounds,"
            " raised-finding, suggestions-pending, not-queued, dedupe, code-changed,"
            " bundle-present, checks-configured, scenario-ready.",
        ),
        (
            NIGHTLY | {"when": {"branch": "main"}},
            "triggers.nightly.when: branch isn't a field of task_finished; its fields are role,"
            " origin, status.",
        ),
        (
            NIGHTLY | {"on": "session_started", "when": {"verification": "missng"}},
            "triggers.nightly.when: missng isn't a value of verification; its values are"
            " configured, missing.",
        ),
        (
            NIGHTLY | {"on": "session_started", "when": {"verification": "off"}},
            'triggers.nightly.when.verification = "off" was removed: set up verification with'
            " the planner.",
        ),
        (
            NIGHTLY | {"prompt": "Tidy {diff}"},
            "triggers.nightly.prompt: {diff} isn't a variable of task_finished; its variables are"
            " {trigger}.",
        ),
        (NIGHTLY | {"every": 3}, 'triggers.nightly.every: every = 3 needs on = "commits".'),
        (NIGHTLY | {"manual": True}, "triggers.nightly.label: manual = true needs a label."),
        (
            NIGHTLY | {"on": "commits", "paths": ["src/**"]},
            'triggers.nightly.paths: paths needs on = "task_landed".',
        ),
        (
            NIGHTLY | {"on": "task_landed", "paths": []},
            "triggers.nightly.paths: a list of paths names at least one glob.",
        ),
        (NIGHTLY | {"on": "schedule"}, "triggers.nightly.cron: a schedule trigger needs cron."),
        (
            NIGHTLY | {"on": "task_landed", "cron": "0 3 * * *"},
            'triggers.nightly.cron: cron needs on = "schedule".',
        ),
        (
            NIGHTLY | {"on": "schedule", "cron": "nope"},
            'triggers.nightly.cron: cron = "nope" isn\'t a cron expression: Wrong number of'
            " fields.",
        ),
    ],
)
def test_an_invalid_trigger_is_refused_naming_it_its_field_and_the_value(
    trigger: dict[str, Any], problem: str
) -> None:
    assert refusal({"nightly": trigger}) == problem


@pytest.mark.parametrize(
    ("trigger", "problem"),
    [
        (
            NIGHTLY | {"role": "tidier"},
            f"triggers.nightly.role: tidier isn't a role; the roles are {ROLE_NAMES}.",
        ),
        (
            NIGHTLY | {"role": ("coder", "nobody", "tidier")},
            f"triggers.nightly.role: nobody isn't a role; the roles are {ROLE_NAMES}.\n"
            f"triggers.nightly.role: tidier isn't a role; the roles are {ROLE_NAMES}.",
        ),
        (
            NIGHTLY | {"when": {"role": ("coder", "tidier")}},
            f"triggers.nightly.when: tidier isn't a role; the roles are {ROLE_NAMES}.",
        ),
    ],
)
def test_checking_triggers_refuses_a_role_that_isnt_one(
    trigger: dict[str, Any], problem: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        check_triggers({"nightly": Trigger.model_validate(trigger)}, BUILT_IN_ROLE_NAMES)
    assert str(raised.value) == problem


def skipped(what: str) -> str:
    return (
        f".orbit/config.toml: Orbit doesn't know {what}, so it's skipped. Check the spelling, or"
        " update Orbit if a newer version added it."
    )


def test_a_new_trigger_without_an_event_is_skipped_with_a_warning() -> None:
    config = loaded({"triggers": {"made-up": {"role": "coder", "prompt": "Go"}}})
    assert "made-up" not in config.triggers
    assert config.skipped == (skipped("triggers.made-up"),)
    assert config.triggers == SHIPPED


def test_a_new_trigger_with_an_event_is_the_projects_own() -> None:
    config = loaded({"triggers": {"made-up": NIGHTLY}})
    assert config.triggers["made-up"].prompt == "Tidy up"
    assert config.skipped == ()


def test_a_skipped_triggers_unknown_key_gives_no_warning_of_its_own() -> None:
    config = loaded({"triggers": {"made-up": {"role": "coder", "colour": 1}}})
    assert config.skipped == (skipped("triggers.made-up"),)


def test_a_shipped_trigger_without_an_event_is_the_shipped_one_changed() -> None:
    config = loaded({"triggers": {SUPER_REVIEW: {"every": 4}}})
    assert config.triggers[SUPER_REVIEW].every == 4
    assert config.skipped == ()


@pytest.mark.parametrize(
    ("role", "kept"),
    [
        (["coder", "made-up", "reviewer"], ("coder", "reviewer")),
        (["made-up", "coder"], ("coder",)),
    ],
)
def test_an_unknown_role_in_a_triggers_list_is_dropped_with_a_warning(
    role: list[str], kept: tuple[str, ...]
) -> None:
    config = loaded({"triggers": {"nightly": NIGHTLY | {"role": role}}})
    assert config.triggers["nightly"].role == kept
    assert config.skipped == (skipped('"made-up" in triggers.nightly.role'),)


def test_each_unknown_role_in_a_triggers_list_gets_its_own_warning() -> None:
    config = loaded({"triggers": {"nightly": NIGHTLY | {"role": ["nobody", "coder", "tidier"]}}})
    assert config.triggers["nightly"].role == ("coder",)
    assert config.skipped == (
        skipped('"nobody" in triggers.nightly.role'),
        skipped('"tidier" in triggers.nightly.role'),
    )


@pytest.mark.parametrize("role", ["made-up", ["made-up"], ["made-up", "nobody"]])
def test_a_new_trigger_naming_only_unknown_roles_is_skipped(role: object) -> None:
    config = loaded({"triggers": {"nightly": NIGHTLY | {"role": role}}})
    assert "nightly" not in config.triggers
    assert skipped('"made-up" in triggers.nightly.role') in config.skipped
    assert skipped("triggers.nightly") not in config.skipped


def test_a_shipped_trigger_naming_only_an_unknown_role_runs_as_shipped() -> None:
    config = loaded({"triggers": {SUPER_REVIEW: {"role": "made-up", "every": 4}}})
    assert config.triggers[SUPER_REVIEW] == SHIPPED[SUPER_REVIEW]
    assert config.skipped == (skipped(f'"made-up" in triggers.{SUPER_REVIEW}.role'),)


def test_a_trigger_whose_only_when_role_is_unknown_is_skipped_whole() -> None:
    config = loaded({"triggers": {"nightly": NIGHTLY | {"when": {"role": "made-up"}}}})
    assert "nightly" not in config.triggers
    assert config.skipped == (skipped('"made-up" in triggers.nightly.when.role'),)


def test_a_shipped_trigger_whose_only_when_role_is_unknown_runs_as_shipped() -> None:
    shipped = next(name for name, trigger in SHIPPED.items() if trigger.role is not None)
    config = loaded({"triggers": {shipped: {"when": {"role": ["made-up"]}, "enabled": False}}})
    assert config.triggers[shipped] == SHIPPED[shipped]


def test_an_unknown_when_role_beside_a_known_one_is_dropped_alone() -> None:
    when = {"role": ["made-up", "coder"], "status": "done"}
    config = loaded({"triggers": {"nightly": NIGHTLY | {"when": when}}})
    assert config.triggers["nightly"].when == {"role": ("coder",), "status": "done"}
    assert config.skipped == (skipped('"made-up" in triggers.nightly.when.role'),)


def test_a_known_role_written_as_a_string_stays_a_string() -> None:
    nightly = NIGHTLY | {"when": {"role": "reviewer"}}
    config = loaded({"triggers": {"nightly": nightly}})
    assert config.triggers["nightly"].role == "coder"
    assert config.triggers["nightly"].when == {"role": "reviewer"}
    assert config.skipped == ()


def test_a_trigger_may_name_a_project_role_that_wasnt_skipped() -> None:
    tidier = {"instructions": "Tidy.", "lane": "tidy", "workspace": "snapshot", "verify": False}
    data = {"roles": {"tidier": tidier, "made-up": {"model": "opus"}}}
    nightly = NIGHTLY | {"role": ["tidier", "made-up"]}
    config = loaded({**data, "triggers": {"nightly": nightly}})
    assert config.triggers["nightly"].role == ("tidier",)
    assert config.skipped == (
        skipped("roles.made-up"),
        skipped('"made-up" in triggers.nightly.role'),
    )


def test_a_trigger_may_name_a_personal_role() -> None:
    helper = {"instructions": "Help.", "lane": "help", "workspace": "snapshot", "verify": False}
    user = load_user_roles({"roles": {"helper": helper}}, Layer("user"), ROLES)
    nightly = NIGHTLY | {"role": "helper"}
    config = load_layered({"triggers": {"nightly": nightly}}, Package(ROLES, SHIPPED), user).config
    assert config.triggers["nightly"].role == "helper"
    assert config.skipped == ()


def test_a_trigger_listing_roles_loads_with_them_in_order() -> None:
    config = loaded({"triggers": {"nightly": NIGHTLY | {"role": ["reviewer", "coder"]}}})
    assert config.triggers["nightly"].roles == ("reviewer", "coder")


def test_a_trigger_on_missing_verification_loads() -> None:
    hello = NIGHTLY | {"on": "session_started", "when": {"verification": "missing"}}
    config = loaded({"triggers": {"hello": hello}})
    assert config.triggers["hello"].when == {"verification": "missing"}


def test_a_shipped_super_review_overridden_with_one_role_queues_for_it_alone() -> None:
    config = loaded({"triggers": {SUPER_REVIEW: {"role": "drift-reviewer"}}})
    assert config.triggers[SUPER_REVIEW].roles == ("drift-reviewer",)


def test_an_override_that_breaks_a_shipped_trigger_is_refused() -> None:
    assert refusal({"bugs-review": {"on": "task_finished"}}) == (
        "triggers.bugs-review.prompt: {title} isn't a variable of task_finished; its variables"
        " are {trigger}.\n"
        "triggers.bugs-review.prompt: {missing} isn't a variable of task_finished; its variables"
        " are {trigger}.\n"
        "triggers.bugs-review.prompt: {concerns} isn't a variable of task_finished; its variables"
        " are {trigger}.\n"
        "triggers.bugs-review.prompt: {queued} isn't a variable of task_finished; its variables"
        " are {trigger}.\n"
        "triggers.bugs-review.prompt: {landed_since} isn't a variable of task_finished; its"
        " variables are {trigger}.\n"
        "triggers.bugs-review.prompt: {own_findings} isn't a variable of task_finished; its"
        " variables are {trigger}.\n"
        "triggers.bugs-review.prompt: {test_changes} isn't a variable of task_finished; its"
        " variables are {trigger}.\n"
        "triggers.bugs-review.prompt: {diff} isn't a variable of task_finished; its variables are"
        " {trigger}.\n"
        'triggers.bugs-review.guards: review-rounds needs on = "task_landed".\n'
        'triggers.bugs-review.guards: code-changed needs on = "task_landed".'
    )


def test_review_rounds_off_a_landing_is_refused() -> None:
    mine = REVIEWS | {"on": "task_finished"}
    assert refusal({**LENSES_OFF, "mine": mine}) == (
        'triggers.mine.guards: review-rounds needs on = "task_landed".'
    )


def test_raised_finding_without_review_rounds_is_refused() -> None:
    mine = REVIEWS | {"guards": ["raised-finding"]}
    assert refusal({**LENSES_OFF, "mine": mine}) == (
        'triggers.mine.guards: raised-finding needs review-rounds and on = "task_landed".'
    )


def test_review_rounds_on_two_enabled_triggers_of_other_roles_loads() -> None:
    bugs = NIGHTLY | {"on": "task_landed", "guards": ["review-rounds"]}
    tests = bugs | {"prompt": "Test {commit}."}
    config = loaded({"triggers": {"bugs": bugs, "tests": tests}})
    guarded = [name for name, t in config.triggers.items() if "review-rounds" in t.guards]
    assert guarded == [*LENS_TRIGGERS, "super-fix-review", "bugs", "tests"]


def test_review_rounds_moves_to_a_trigger_of_your_own_with_the_lens_reviews_disabled() -> None:
    config = loaded({"triggers": {**LENSES_OFF, "mine": REVIEWS}})
    assert config.triggers["mine"].guards == ("review-rounds",)
    assert not any(config.triggers[name].enabled for name in LENS_TRIGGERS)


def test_a_disabled_second_review_rounds_trigger_loads() -> None:
    config = loaded({"triggers": {"spare": REVIEWS | {"enabled": False}}})
    assert not config.triggers["spare"].enabled


def test_the_lens_review_for_a_disabled_lens_reviewer_still_loads() -> None:
    config = loaded({"roles": {"bugs-reviewer": {"enabled": False}}})
    assert config.triggers["bugs-review"] == SHIPPED["bugs-review"]


def test_a_triggers_table_that_isnt_one_is_refused() -> None:
    with pytest.raises(ConfigError, match=r"^triggers: Input should be a valid dictionary"):
        loaded({"triggers": 5})
    assert refusal({"nightly": 5}).startswith("triggers.nightly: Input should be a valid")


def test_a_triggers_name_is_a_plain_name() -> None:
    assert refusal({"a.b": NIGHTLY}) == (
        "triggers.a.b: a trigger's name is a plain name: letters, digits, - and _"
    )


def test_a_triggers_tab_is_a_plain_name() -> None:
    assert refusal({"nightly": {**NIGHTLY, "tab": "a b"}}) == (
        "triggers.nightly.tab: a tab is a plain name: letters, digits, - and _"
    )


def test_a_project_sets_a_triggers_tab() -> None:
    assert (
        loaded({"triggers": {"nightly": {**NIGHTLY, "tab": "tidy"}}}).triggers["nightly"].tab
        == "tidy"
    )


def test_a_triggers_place_other_than_next_or_end_is_refused() -> None:
    assert refusal({"merge-pass": {"place": "soon"}}) == (
        'triggers.merge-pass.place: must be "next" or "end".'
    )


def test_a_project_trigger_without_a_place_files_at_the_end() -> None:
    assert loaded({"triggers": {"nightly": NIGHTLY}}).triggers["nightly"].place == "end"


def test_a_place_on_a_trigger_whose_role_cant_suggest_loads() -> None:
    config = loaded({"triggers": {"nightly": {**NIGHTLY, "place": "next"}}})
    assert config.triggers["nightly"].place == "next"


def test_the_reviews_share_the_review_tab_and_the_whole_reviews_their_own() -> None:
    tabs = {name: trigger.tab for name, trigger in SHIPPED.items() if trigger.tab is not None}
    assert tabs == {
        **dict.fromkeys(LENS_TRIGGERS, "review"),
        "prove": "review",
        "merge-pass": "review",
        "super-merge-pass": "super-review",
        "super-review": "super-review",
        "knowledge-review": "knowledge-review",
        "knowledge-sweep": "knowledge-review",
        "lessons": "lessons",
        "super-fix-review": "review",
        "overview": "overview",
    }


def test_no_shipped_trigger_fires_on_a_schedule() -> None:
    assert [name for name, trigger in SHIPPED.items() if trigger.on == "schedule"] == []


def test_a_projects_nightly_schedule_loads_with_its_cron() -> None:
    nightly = NIGHTLY | {"on": "schedule", "cron": "0 3 * * *"}
    config = loaded({"triggers": {"nightly": nightly}})
    assert config.triggers["nightly"].cron == "0 3 * * *"


def test_no_shipped_trigger_narrows_itself_by_paths() -> None:
    assert [name for name, trigger in SHIPPED.items() if trigger.paths is not None] == []


def test_a_project_narrows_the_security_review_by_paths() -> None:
    paths = ["src/**/external/**", "pyproject.toml"]
    config = loaded({"triggers": {"security-review": {"paths": paths}}})
    assert config.triggers["security-review"].paths == tuple(paths)


def test_the_user_config_cant_set_triggers() -> None:
    with pytest.raises(ConfigError) as raised:
        load_user_roles({"triggers": {"x": NIGHTLY}}, Layer("user"), ROLES)
    assert str(raised.value) == (
        "triggers: belongs in the project's .orbit/config.toml; the user config sets only a"
        " role's model, effort and runtime, and the planner's depth"
    )


def test_super_review_every_alone_is_the_super_reviews_every_with_a_notice() -> None:
    result = layered({"super_review_every": 7})
    assert result.config.triggers[SUPER_REVIEW].every == 7
    assert result.trigger_layers[SUPER_REVIEW]["every"] == PROJECT
    assert result.config.notes == (SUPER_REVIEW_EVERY_MOVING,)


def test_the_super_reviews_own_every_wins_over_super_review_every_with_the_notice() -> None:
    config = loaded({"super_review_every": 7, "triggers": {SUPER_REVIEW: {"every": 5}}})
    assert config.triggers[SUPER_REVIEW].every == 5
    assert config.notes == (SUPER_REVIEW_EVERY_MOVING,)


def test_the_notice_says_where_super_review_every_is_moving() -> None:
    assert SUPER_REVIEW_EVERY_MOVING == (
        "super_review_every is moving to [triggers.super-review] every; set it there."
    )


def test_without_super_review_every_there_is_no_notice() -> None:
    config = loaded({})
    assert config.notes == ()
    assert config.triggers[SUPER_REVIEW].every == 10


def test_without_a_super_review_trigger_super_review_every_still_loads_with_the_notice() -> None:
    config = load_config({"super_review_every": 4}, ROLES)
    assert config.triggers == {}
    assert config.notes == (SUPER_REVIEW_EVERY_MOVING,)
