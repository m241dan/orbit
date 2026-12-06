"""The catalog's trigger entries: a workspace's enabled triggers with their tabs and roles, the
built-in ones the user fires, as their configured triggers would fire by hand, and each trigger
listed once across the workspaces served."""

import pytest

from orbit.agent.domain.catalog import (
    TRIGGERS,
    catalog,
    check_trigger_roles,
    trigger_entries,
    trigger_names,
)
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.roles import Role
from orbit.agent.domain.triggers import Trigger
from orbit.protocol import (
    DRIFT_REVIEWER,
    KNOWLEDGE_REVIEW,
    KNOWLEDGE_REVIEWER,
    KNOWLEDGE_SWEEP,
    NOT_CONFIGURED,
    OVERVIEW,
    OVERVIEW_WRITER,
    SUPER_LENS_REVIEWERS,
    SUPER_REVIEW,
    TriggerEntry,
)
from tests.agent_fakes import ROLES, SHIPPED_TRIGGERS

TIDY = Trigger(on="task_finished", role="coder", prompt="Tidy up", tab="tidying")
"""A project's trigger whose agents share the ``tidying`` tab."""

BROWSER = Trigger(
    on="manual", role="coder", prompt="Run the browser tests", manual=True, label="Browser tests"
)
"""A project's trigger the user fires by hand, as ``Browser tests``."""

ARCH = "arch-reviewer"
"""A project's own reviewer, which a project may give the super review instead of its lenses."""

ARCH_SUPER = SHIPPED_TRIGGERS[SUPER_REVIEW].model_copy(update={"role": ARCH})
"""The shipped super review overridden to queue a task for :data:`ARCH` alone."""


def roles_with(*disabled: str, arch: bool = True) -> dict[str, Role]:
    """The built-in roles and :data:`ARCH`, enabled if ``arch``, with those ``disabled``."""
    roles = {**ROLES, ARCH: ROLES[DRIFT_REVIEWER].model_copy(update={"enabled": arch})}
    return {
        name: role.model_copy(update={"enabled": role.enabled and name not in disabled})
        for name, role in roles.items()
    }


def test_each_enabled_trigger_is_listed_with_its_tab_and_roles() -> None:
    entries = trigger_entries({"tidy": TIDY}, ROLES)
    assert entries[0] == TriggerEntry(
        name="tidy", label="tidy", manual=False, tab="tidying", roles=("coder",)
    )


def test_a_built_in_trigger_left_unconfigured_is_not_offered() -> None:
    assert [entry.name for entry in trigger_entries({"tidy": TIDY}, ROLES)] == ["tidy"]
    assert trigger_names({"tidy": TIDY}, ROLES) == ()


def test_a_built_in_trigger_running_a_set_follows_the_workspaces_own_as_the_built_in() -> None:
    checks = Trigger(on="manual", checks="slow")
    entries = trigger_entries({"tidy": TIDY, SUPER_REVIEW: checks}, ROLES)
    assert entries[1:] == TRIGGERS[:1]


def test_a_shipped_built_in_trigger_is_manual_and_keeps_its_tab() -> None:
    entries = {entry.name: entry for entry in trigger_entries(SHIPPED_TRIGGERS, ROLES)}
    assert (entries[SUPER_REVIEW].manual, entries[SUPER_REVIEW].tab) == (True, "super-review")
    assert entries["bugs-review"].manual is False


def test_disabled_triggers_and_those_running_checks_are_left_out() -> None:
    off = TIDY.model_copy(update={"enabled": False})
    checks = Trigger(on="session_started", checks="task-checks")
    assert trigger_entries({"tidy": off, "check": checks}, ROLES) == ()


def test_a_trigger_named_in_two_workspaces_is_listed_as_the_first_has_it() -> None:
    other = TriggerEntry(name="tidy", label="tidy", manual=False)
    listed = catalog((), (), (*trigger_entries({"tidy": TIDY}, ROLES), other), (), ())
    assert [(entry.name, entry.tab) for entry in listed.triggers] == [("tidy", "tidying")]


def test_the_shipped_built_in_triggers_are_offered_with_their_roles_enabled() -> None:
    names = trigger_names(SHIPPED_TRIGGERS, ROLES)
    assert names == (SUPER_REVIEW, KNOWLEDGE_REVIEW, KNOWLEDGE_SWEEP, OVERVIEW)


def test_the_shipped_knowledge_triggers_are_manual_with_their_labels_and_tab() -> None:
    entries = {entry.name: entry for entry in trigger_entries(SHIPPED_TRIGGERS, ROLES)}
    assert [
        (entries[name].manual, entries[name].label, entries[name].tab)
        for name in (KNOWLEDGE_REVIEW, KNOWLEDGE_SWEEP)
    ] == [
        (True, "Knowledge review", "knowledge-review"),
        (True, "Knowledge sweep", "knowledge-review"),
    ]


def test_the_knowledge_triggers_are_not_offered_with_the_knowledge_reviewer_disabled() -> None:
    names = trigger_names(SHIPPED_TRIGGERS, roles_with(KNOWLEDGE_REVIEWER))
    assert names == (SUPER_REVIEW, OVERVIEW)


def test_the_super_review_is_offered_while_any_of_its_lenses_is_enabled() -> None:
    names = trigger_names(SHIPPED_TRIGGERS, roles_with(*SUPER_LENS_REVIEWERS[1:]))
    assert SUPER_REVIEW in names


def test_the_super_review_is_not_offered_with_all_its_lenses_disabled() -> None:
    names = trigger_names(SHIPPED_TRIGGERS, roles_with(*SUPER_LENS_REVIEWERS))
    assert names == (KNOWLEDGE_REVIEW, KNOWLEDGE_SWEEP, OVERVIEW)


def test_a_super_review_overridden_to_an_enabled_role_is_offered_without_its_lenses() -> None:
    triggers = {**SHIPPED_TRIGGERS, SUPER_REVIEW: ARCH_SUPER}
    roles = roles_with(*SUPER_LENS_REVIEWERS)
    assert SUPER_REVIEW in trigger_names(triggers, roles)
    entries = {entry.name: entry for entry in trigger_entries(triggers, roles)}
    assert (entries[SUPER_REVIEW].manual, entries[SUPER_REVIEW].roles) == (True, (ARCH,))


def test_a_super_review_overridden_to_a_disabled_role_is_not_offered_beside_its_lenses() -> None:
    triggers = {**SHIPPED_TRIGGERS, SUPER_REVIEW: ARCH_SUPER}
    roles = roles_with(arch=False)
    assert SUPER_REVIEW not in trigger_names(triggers, roles)
    assert SUPER_REVIEW not in [entry.name for entry in trigger_entries(triggers, roles)]


def test_a_disabled_built_in_trigger_is_not_offered() -> None:
    off = SHIPPED_TRIGGERS[SUPER_REVIEW].model_copy(update={"enabled": False})
    names = trigger_names({**SHIPPED_TRIGGERS, SUPER_REVIEW: off}, ROLES)
    assert names == (KNOWLEDGE_REVIEW, KNOWLEDGE_SWEEP, OVERVIEW)


def test_the_shipped_overview_is_manual_as_update_overview_in_its_own_tab() -> None:
    entries = {entry.name: entry for entry in trigger_entries(SHIPPED_TRIGGERS, ROLES)}
    assert entries[OVERVIEW] == TriggerEntry(
        name=OVERVIEW,
        label="Update overview",
        manual=True,
        tab="overview",
        roles=(OVERVIEW_WRITER,),
    )


def test_the_overview_is_not_offered_with_the_overview_writer_disabled() -> None:
    roles = roles_with(OVERVIEW_WRITER)
    assert OVERVIEW not in trigger_names(SHIPPED_TRIGGERS, roles)
    assert OVERVIEW not in [entry.name for entry in trigger_entries(SHIPPED_TRIGGERS, roles)]


def test_the_overview_with_its_writer_disabled_is_refused_as_not_configured() -> None:
    with pytest.raises(Refused) as refused:
        check_trigger_roles(SHIPPED_TRIGGERS, roles_with(OVERVIEW_WRITER), OVERVIEW)
    assert refused.value.code == NOT_CONFIGURED
    assert str(refused.value) == "The overview-writer role is disabled in this project's config."


def test_a_manual_trigger_whose_roles_are_all_disabled_is_refused_naming_each() -> None:
    both = SHIPPED_TRIGGERS[OVERVIEW].model_copy(update={"role": (OVERVIEW_WRITER, "coder")})
    triggers = {**SHIPPED_TRIGGERS, OVERVIEW: both}
    with pytest.raises(Refused) as refused:
        check_trigger_roles(triggers, roles_with(OVERVIEW_WRITER, "coder"), OVERVIEW)
    assert str(refused.value) == (
        "The overview-writer and coder roles are disabled in this project's config."
    )


def test_the_overview_moved_off_manual_with_its_writer_disabled_is_refused_as_not_configured() -> (
    None
):
    moved = SHIPPED_TRIGGERS[OVERVIEW].model_copy(update={"on": "commits", "every": 20})
    with pytest.raises(Refused) as refused:
        check_trigger_roles({OVERVIEW: moved}, roles_with(OVERVIEW_WRITER), OVERVIEW)
    assert refused.value.code == NOT_CONFIGURED


@pytest.mark.parametrize(
    ("name", "triggers", "disabled"),
    [
        (OVERVIEW, SHIPPED_TRIGGERS, ()),
        (OVERVIEW, {}, (OVERVIEW_WRITER,)),
        (
            OVERVIEW,
            {OVERVIEW: SHIPPED_TRIGGERS[OVERVIEW].model_copy(update={"enabled": False})},
            (OVERVIEW_WRITER,),
        ),
        (OVERVIEW, {OVERVIEW: Trigger(on="manual", checks="task-checks")}, ()),
        (SUPER_REVIEW, SHIPPED_TRIGGERS, SUPER_LENS_REVIEWERS),
        (
            SUPER_REVIEW,
            {SUPER_REVIEW: SHIPPED_TRIGGERS[SUPER_REVIEW].model_copy(update={"on": "manual"})},
            SUPER_LENS_REVIEWERS,
        ),
        ("tidy", {"tidy": TIDY.model_copy(update={"on": "manual"})}, ("coder",)),
        ("browser", {"browser": BROWSER}, ()),
    ],
    ids=[
        "writer enabled",
        "no overview trigger",
        "trigger disabled",
        "no roles",
        "a review's",
        "a review's on manual",
        "not manual",
        "manual with its role enabled",
    ],
)
def test_a_trigger_is_left_to_be_refused_as_unknown_unless_its_manual_roles_are_disabled(
    name: str, triggers: dict[str, Trigger], disabled: tuple[str, ...]
) -> None:
    check_trigger_roles(triggers, roles_with(*disabled), name)


def test_a_projects_manual_trigger_is_offered_as_manual_under_its_label() -> None:
    assert trigger_names({**SHIPPED_TRIGGERS, "browser": BROWSER}, ROLES)[-1] == "browser"
    assert trigger_entries({"browser": BROWSER}, ROLES) == (
        TriggerEntry(name="browser", label="Browser tests", manual=True, roles=("coder",)),
    )


def test_a_projects_trigger_without_manual_is_listed_but_not_manual() -> None:
    plain = BROWSER.model_copy(update={"manual": False})
    assert trigger_names({"browser": plain}, ROLES) == ()
    assert trigger_entries({"browser": plain}, ROLES)[0].manual is False


def test_a_projects_disabled_manual_trigger_is_not_offered() -> None:
    off = BROWSER.model_copy(update={"enabled": False})
    assert trigger_names({"browser": off}, ROLES) == ()
    assert trigger_entries({"browser": off}, ROLES) == ()


def test_a_projects_manual_trigger_with_its_roles_disabled_is_not_offered() -> None:
    assert trigger_names({"browser": BROWSER}, roles_with("coder")) == ()
    assert trigger_entries({"browser": BROWSER}, roles_with("coder")) == ()


def test_a_projects_manual_trigger_running_a_set_is_offered_as_manual() -> None:
    slow = Trigger(on="manual", checks="slow", manual=True, label="Slow checks")
    assert trigger_entries({"slow": slow}, ROLES) == (
        TriggerEntry(name="slow", label="Slow checks", manual=True),
    )


def test_a_projects_manual_trigger_with_its_roles_disabled_is_refused_as_not_configured() -> None:
    with pytest.raises(Refused) as refused:
        check_trigger_roles({"browser": BROWSER}, roles_with("coder"), "browser")
    assert refused.value.code == NOT_CONFIGURED
    assert str(refused.value) == "The coder role is disabled in this project's config."
