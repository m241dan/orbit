"""The layers orbit's configuration is resolved from, and the roles resolved across them."""

import pytest

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.layers import (
    DEFAULT,
    NO_USER_ROLES,
    PACKAGE,
    Layer,
    PersonalRoleError,
    PlannerFields,
    ProjectRoles,
    RoleFields,
    UserRoles,
    check_personal,
    load_user_roles,
    merge_roles,
    replaced_note,
    resolve_roles,
    with_runtime,
)
from orbit.agent.domain.roles import ROLE_KEYS, Role, RoleTools, built_in_roles
from orbit.agent.external.built_in_roles import read_built_in_roles
from orbit.protocol import BUILT_IN_ROLE_NAMES, PLANNER
from tests.agent_fakes import KNOWN_RULES

INSTRUCTIONS = {name: f"You are orbit's {name}." for name in BUILT_IN_ROLE_NAMES}
PACKAGE_ROLES = built_in_roles(read_built_in_roles(), INSTRUCTIONS)
USER = Layer("user", "/home/me/.config/orbit/config.toml")
PROJECT = Layer("project", "/src/app/.orbit/config.toml")
NO_PROJECT_ROLES = ProjectRoles(PROJECT)
HELPER = {
    "instructions": "You help.",
    "lane": "helper",
    "workspace": "snapshot",
    "merge": False,
    "verify": False,
}
"""A personal role's table: a helper in a lane of its own, on a snapshot."""


def user(data: dict[str, object]) -> UserRoles:
    """The user roles a user config holding ``data`` sets, beside the package's roles."""
    return load_user_roles(data, USER, PACKAGE_ROLES)


def project(roles: dict[str, object]) -> ProjectRoles:
    """The roles of a project file whose ``[roles]`` is ``roles``."""
    return ProjectRoles(PROJECT, roles)


# Layers


def test_a_layer_reads_as_its_name_then_its_file() -> None:
    assert (str(DEFAULT), str(PACKAGE)) == ("default", "package")
    assert str(USER) == "user /home/me/.config/orbit/config.toml"
    assert str(PROJECT) == "project /src/app/.orbit/config.toml"


# The user config's roles


def test_a_user_config_without_roles_sets_none_and_its_other_tables_are_ignored() -> None:
    assert user({"storage": {"tool_output_kb": 1}, "server": {"port": 1}}) == UserRoles(USER)


def test_the_user_configs_roles_table_sets_model_and_effort_for_every_role() -> None:
    roles = user({"roles": {"model": "haiku", "effort": "low"}})
    assert roles.every == RoleFields(model="haiku", effort="low")
    assert roles.named == {}


def test_a_user_configs_role_table_sets_that_roles_model_and_effort() -> None:
    roles = user({"roles": {"model": "haiku", "planner": {"model": "opus", "effort": "max"}}})
    assert roles.named == {PLANNER: PlannerFields(model="opus", effort="max")}
    assert roles.every == RoleFields(model="haiku")


@pytest.mark.parametrize(
    ("data", "key"),
    [
        ({"roles": {"configurator": {"model": "sonnet"}}}, "roles.configurator"),
        ({"triggers": {"configure-checks": {}}}, "triggers.configure-checks"),
        ({"triggers": {"set-up-verification": {}}}, "triggers.set-up-verification"),
    ],
)
def test_a_user_config_setting_a_removed_table_is_told_to_set_up_verification_with_the_planner(
    data: dict[str, object], key: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        user(data)
    assert str(raised.value) == f"{key} was removed: set up verification with the planner."


@pytest.mark.parametrize(
    ("roles", "key"),
    [
        ({"coder": {"verify": False}}, "roles.coder.verify"),
        ({"verify": False}, "roles.verify"),
        ({"coder": {"skills": ["code-style"]}}, "roles.coder.skills"),
        ({"skills": ["code-style"]}, "roles.skills"),
        ({"planner": {"verify": False}}, "roles.planner.verify"),
        ({"planner": {"depth": "product", "skills": ["x"]}}, "roles.planner.skills"),
    ],
)
def test_any_other_role_field_belongs_in_the_project_file(
    roles: dict[str, object], key: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        user({"roles": roles})
    assert str(raised.value) == (
        f"{key}: belongs in the project's .orbit/config.toml; the user config sets only a"
        " role's model, effort and runtime, and the planner's depth"
    )


@pytest.mark.parametrize(
    ("roles", "key"),
    [
        ({"effort": "extreme"}, "roles.effort"),
        ({"coder": {"effort": "ultracode"}}, "roles.coder.effort"),
        ({"planner": {"effort": "ultracode"}}, "roles.planner.effort"),
    ],
)
def test_an_effort_claude_doesnt_offer_is_refused_listing_those_it_does(
    roles: dict[str, object], key: str
) -> None:
    with pytest.raises(ConfigError, match=f"^{key}: ") as raised:
        user({"roles": roles})
    assert "'low', 'medium', 'high', 'xhigh' or 'max'" in str(raised.value)


def test_the_user_configs_roles_table_sets_the_runtime_for_every_role_and_for_one() -> None:
    roles = user({"roles": {"runtime": "claude", "planner": {"runtime": "claude"}}})
    assert roles.every == RoleFields(runtime="claude")
    assert roles.named == {PLANNER: PlannerFields(runtime="claude")}


@pytest.mark.parametrize(
    ("roles", "key"),
    [
        ({"runtime": "nope"}, "roles.runtime"),
        ({"coder": {"runtime": "nope"}}, "roles.coder.runtime"),
        ({"helper": {**HELPER, "runtime": "nope"}}, "roles.helper.runtime"),
    ],
)
def test_a_runtime_this_version_doesnt_know_is_refused_naming_the_key(
    roles: dict[str, object], key: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        user({"roles": roles})
    assert str(raised.value) == (
        f'{key} = "nope": this version of orbit knows the runtimes claude, kiro.'
    )


def test_each_unknown_runtime_in_the_user_config_is_named_on_a_line_of_its_own() -> None:
    with pytest.raises(ConfigError) as raised:
        user({"roles": {"runtime": "nope", "coder": {"runtime": "harness"}}})
    lines = str(raised.value).splitlines()
    assert [line.split(" = ", 1)[0] for line in lines] == ["roles.runtime", "roles.coder.runtime"]


@pytest.mark.parametrize(
    "roles",
    [{"coder": {"tool_access": "full"}}, {"helper": {**HELPER, "tool_access": "full"}}],
)
def test_the_user_configs_tool_access_on_a_role_is_refused_showing_the_new_form(
    roles: dict[str, object],
) -> None:
    with pytest.raises(ConfigError) as raised:
        user({"roles": roles})
    [name] = roles
    assert str(raised.value) == (
        f"roles.{name}.tool_access is gone; write [roles.{name}.tools]"
        ' workspace = "shell", web = true.'
    )


def test_a_personal_roles_tools_as_a_list_are_refused_showing_the_table() -> None:
    with pytest.raises(ConfigError) as raised:
        user({"roles": {"helper": {**HELPER, "tools": ["get_task"]}}})
    assert str(raised.value) == (
        'roles.helper.tools is now a table; write [roles.helper.tools] orbit = ["get_task"].'
    )


def test_a_personal_roles_tools_table_loads() -> None:
    helper = {**HELPER, "tools": {"workspace": "write", "web": False}}
    tools = user({"roles": {"helper": helper}}).personal["helper"].tools
    assert (tools.workspace, tools.web) == ("write", False)


def test_a_roles_value_that_isnt_a_table_is_refused() -> None:
    with pytest.raises(ConfigError, match=r"^roles: "):
        user({"roles": "everyone"})


def test_a_table_setting_more_than_model_and_effort_for_a_new_role_is_a_personal_role() -> None:
    roles = user({"roles": {"model": "haiku", "helper": HELPER}})
    assert roles.personal == {"helper": Role.model_validate(HELPER)}
    assert (roles.named, roles.every) == ({}, RoleFields(model="haiku"))


def test_a_personal_role_may_name_its_skills() -> None:
    roles = user({"roles": {"helper": {**HELPER, "skills": ["code-style", "house-rules"]}}})
    assert roles.personal["helper"].skills == ("code-style", "house-rules")


def test_a_table_setting_only_model_and_effort_for_a_new_role_isnt_a_personal_role() -> None:
    roles = user({"roles": {"docs-writer": {"model": "opus", "effort": "low"}}})
    assert roles.named == {"docs-writer": RoleFields(model="opus", effort="low")}
    assert roles.personal == {}


@pytest.mark.parametrize(
    ("helper", "problem"),
    [
        ({"lane": "helper"}, "roles.helper.instructions: Field required"),
        ({**HELPER, "colour": "red"}, "roles.helper.colour: Extra inputs are not permitted"),
        (
            {"instructions": "You help.", "workspace": "snapshot"},
            "roles.helper: verify = true needs merge = true",
        ),
        (
            {"instructions": "You help.", "verify": "sometimes"},
            "roles.helper.verify: Input should be a valid boolean",
        ),
    ],
)
def test_a_personal_role_is_held_to_a_roles_rules_naming_the_key(
    helper: dict[str, object], problem: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        user({"roles": {"helper": helper}})
    assert str(raised.value).startswith(problem)
    assert len(str(raised.value).splitlines()) == 1


ROLE_NAME_RULE = "a role's name is a plain name: letters, digits, - and _"


@pytest.mark.parametrize("fields", [HELPER, {"model": "opus"}])
def test_a_user_configs_role_table_whose_name_isnt_plain_is_refused_naming_its_key(
    fields: dict[str, object],
) -> None:
    with pytest.raises(ConfigError) as raised:
        user({"roles": {"qa.lead": fields}})
    assert str(raised.value) == f"roles.qa.lead: {ROLE_NAME_RULE}"


def test_a_user_configs_role_table_with_a_plain_name_loads() -> None:
    roles = user({"roles": {"qa_lead": HELPER, "qa-lead": {"model": "opus"}}})
    assert roles.personal == {"qa_lead": Role.model_validate(HELPER)}
    assert roles.named == {"qa-lead": RoleFields(model="opus")}


def test_every_problem_with_the_user_configs_roles_is_named_on_a_line_of_its_own() -> None:
    with pytest.raises(ConfigError) as raised:
        user({"roles": {"model": 3, "coder": {"lane": "b"}}})
    lines = str(raised.value).splitlines()
    assert [line.split(":", 1)[0] for line in lines] == ["roles.model", "roles.coder.lane"]


# The planner's depth in the user config


PLANNER_SAMPLE = {"model": "opus", "effort": "high", "runtime": "claude", "depth": "product"}
"""A valid value for each field the user config sets for the planner."""


def test_the_user_configs_planner_table_sets_the_planners_depth() -> None:
    roles = user({"roles": {PLANNER: {"model": "opus", "depth": "product"}}})
    assert roles.named == {PLANNER: PlannerFields(model="opus", depth="product")}


def test_a_user_config_setting_no_depth_leaves_the_planners_unset() -> None:
    planner = user({"roles": {PLANNER: {"model": "opus"}}}).named[PLANNER]
    assert isinstance(planner, PlannerFields) and planner.depth is None


def test_every_field_of_the_planners_model_is_accepted_in_its_user_config_table() -> None:
    assert PLANNER_SAMPLE.keys() == PlannerFields.model_fields.keys()
    roles = user({"roles": {PLANNER: PLANNER_SAMPLE}})
    assert roles.named == {PLANNER: PlannerFields.model_validate(PLANNER_SAMPLE)}


@pytest.mark.parametrize(
    ("roles", "key"),
    [
        ({"depth": "product"}, "roles.depth"),
        ({"coder": {"depth": "product"}}, "roles.coder.depth"),
        ({"docs-writer": {"model": "opus", "depth": "product"}}, "roles.docs-writer.depth"),
        ({"helper": {**HELPER, "depth": "product"}}, "roles.helper.depth"),
    ],
)
def test_a_depth_in_the_user_config_for_any_role_but_the_planner_is_refused(
    roles: dict[str, object], key: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        user({"roles": roles})
    assert str(raised.value) == f"{key}: depth applies only to the planner"


def test_a_personal_role_named_depth_isnt_a_misplaced_depth() -> None:
    assert user({"roles": {"depth": HELPER}}).personal == {"depth": Role.model_validate(HELPER)}


def test_each_misplaced_depth_is_named_on_a_line_of_its_own() -> None:
    with pytest.raises(ConfigError) as raised:
        user({"roles": {"depth": "product", "coder": {"depth": "technical"}}})
    lines = str(raised.value).splitlines()
    assert [line.split(":", 1)[0] for line in lines] == ["roles.depth", "roles.coder.depth"]


def test_a_depth_the_planner_doesnt_have_is_refused_listing_those_it_does() -> None:
    with pytest.raises(ConfigError, match=r"^roles\.planner\.depth: ") as raised:
        user({"roles": {PLANNER: {"depth": "deep"}}})
    assert "'technical', 'behaviour', 'product', 'auto' or 'autonomous'" in str(raised.value)


def test_the_users_planner_depth_applies_when_the_project_sets_none() -> None:
    resolved = resolve_roles(
        PACKAGE_ROLES, user({"roles": {PLANNER: {"depth": "product"}}}), NO_PROJECT_ROLES
    )
    assert resolved.roles[PLANNER].depth == "product"
    assert resolved.layers[PLANNER]["depth"] == USER


def test_the_users_planner_depth_wins_over_the_projects() -> None:
    resolved = resolve_roles(
        PACKAGE_ROLES,
        user({"roles": {PLANNER: {"model": "opus", "depth": "product"}}}),
        project({PLANNER: {"model": "sonnet", "depth": "technical"}}),
    )
    planner = resolved.roles[PLANNER]
    assert (planner.depth, resolved.layers[PLANNER]["depth"]) == ("product", USER)
    assert (planner.model, resolved.layers[PLANNER]["model"]) == ("sonnet", PROJECT)


def test_a_project_depth_the_planner_doesnt_have_is_refused_under_the_users_depth() -> None:
    with pytest.raises(ConfigError, match=r"^roles\.planner\.depth: ") as raised:
        resolve_roles(
            PACKAGE_ROLES,
            user({"roles": {PLANNER: {"depth": "product"}}}),
            project({PLANNER: {"depth": "deep"}}),
        )
    assert type(raised.value) is ConfigError
    assert "'technical', 'behaviour', 'product', 'auto' or 'autonomous'" in str(raised.value)


def test_a_project_planner_given_as_no_table_is_refused_as_before_under_the_users_depth() -> None:
    with pytest.raises(ConfigError, match=r"^roles\.planner: "):
        resolve_roles(
            PACKAGE_ROLES, user({"roles": {PLANNER: {"depth": "product"}}}), project({PLANNER: 3})
        )


def test_the_projects_planner_depth_applies_when_the_user_sets_none() -> None:
    resolved = resolve_roles(
        PACKAGE_ROLES,
        user({"roles": {PLANNER: {"model": "opus"}}}),
        project({PLANNER: {"depth": "technical"}}),
    )
    assert resolved.roles[PLANNER].depth == "technical"
    assert resolved.layers[PLANNER]["depth"] == PROJECT


# Resolving the roles


def test_without_user_or_project_roles_the_packages_roles_are_the_roles() -> None:
    assert resolve_roles(PACKAGE_ROLES, NO_USER_ROLES, NO_PROJECT_ROLES).roles == PACKAGE_ROLES


def test_a_field_the_package_sets_comes_from_it_and_any_other_from_the_defaults() -> None:
    layers = resolve_roles(PACKAGE_ROLES, NO_USER_ROLES, NO_PROJECT_ROLES).layers
    assert set(layers) == set(PACKAGE_ROLES)
    assert set(layers["coder"]) == set(ROLE_KEYS)
    assert layers["drift-reviewer"]["model"] == PACKAGE
    assert (layers["coder"]["model"], layers["coder"]["effort"]) == (DEFAULT, DEFAULT)
    tools = (layers["coder"]["tools.orbit"], layers["coder"]["tools.workspace"])
    assert tools == (PACKAGE, PACKAGE)


def test_each_field_of_a_roles_tools_is_merged_across_the_layers_on_its_own() -> None:
    resolved = resolve_roles(
        PACKAGE_ROLES, NO_USER_ROLES, project({"reviewer": {"tools": {"workspace": "none"}}})
    )
    reviewer = resolved.roles["reviewer"]
    shipped = PACKAGE_ROLES["reviewer"].tools
    assert reviewer.tools == RoleTools(orbit=shipped.orbit, workspace="none", web=shipped.web)
    layers = resolved.layers["reviewer"]
    assert (layers["tools.orbit"], layers["tools.workspace"]) == (PACKAGE, PROJECT)


def test_a_tools_field_a_role_leaves_to_its_default_comes_from_the_defaults() -> None:
    package = {"coder": Role(instructions="Code.", tools=RoleTools(workspace="shell"))}
    layers = resolve_roles(package, NO_USER_ROLES, NO_PROJECT_ROLES).layers["coder"]
    assert (layers["tools.workspace"], layers["tools.web"]) == (PACKAGE, DEFAULT)


def test_a_projects_tools_given_as_something_else_are_refused_as_given() -> None:
    with pytest.raises(ConfigError, match=r"^roles\.coder\.tools: Input should be a valid"):
        resolve_roles(PACKAGE_ROLES, NO_USER_ROLES, project({"coder": {"tools": "all"}}))


def test_a_projects_skills_replace_a_built_in_roles_whole() -> None:
    resolved = resolve_roles(
        PACKAGE_ROLES, NO_USER_ROLES, project({"reviewer": {"skills": ["code-style"]}})
    )
    assert resolved.roles["reviewer"].skills == ("code-style",)
    assert resolved.layers["reviewer"]["skills"] == PROJECT


def test_the_packages_roles_run_on_claude() -> None:
    resolved = resolve_roles(PACKAGE_ROLES, NO_USER_ROLES, NO_PROJECT_ROLES)
    assert {role.runtime for role in resolved.roles.values()} == {"claude"}
    assert {layers["runtime"] for layers in resolved.layers.values()} == {PACKAGE}


def test_the_users_runtime_for_every_role_is_every_roles_runtime() -> None:
    resolved = resolve_roles(
        PACKAGE_ROLES, user({"roles": {"runtime": "claude"}}), NO_PROJECT_ROLES
    )
    assert {role.runtime for role in resolved.roles.values()} == {"claude"}
    assert {layers["runtime"] for layers in resolved.layers.values()} == {USER}


def test_the_projects_runtime_for_a_role_wins_over_the_users_for_every_role() -> None:
    resolved = resolve_roles(
        PACKAGE_ROLES,
        user({"roles": {"runtime": "claude"}}),
        project({"coder": {"runtime": "claude"}}),
    )
    assert resolved.layers["coder"]["runtime"] == PROJECT
    assert resolved.layers["reviewer"]["runtime"] == USER


def test_a_project_role_on_a_runtime_this_version_doesnt_know_is_refused() -> None:
    with pytest.raises(ConfigError) as raised:
        resolve_roles(PACKAGE_ROLES, NO_USER_ROLES, project({"coder": {"runtime": "nope"}}))
    assert str(raised.value) == (
        'roles.coder.runtime = "nope": this version of orbit knows the runtimes claude, kiro.'
    )


def test_the_packages_roles_resolve_unchanged_against_claudes_capabilities() -> None:
    resolved = resolve_roles(PACKAGE_ROLES, NO_USER_ROLES, NO_PROJECT_ROLES, KNOWN_RULES)
    assert resolved.roles == PACKAGE_ROLES


@pytest.mark.usefixtures("limited_runtime")
def test_a_resolved_role_asking_for_what_its_runtime_cant_do_is_refused() -> None:
    every = user({"roles": {"effort": "high"}})
    on_lite = project({"reviewer": {"runtime": "lite"}})
    with pytest.raises(ConfigError) as raised:
        resolve_roles(PACKAGE_ROLES, every, on_lite, KNOWN_RULES)
    assert str(raised.value) == (
        'roles.reviewer asks for effort "high", but its runtime lite accepts no effort setting.'
    )


def test_the_user_configs_role_table_sets_that_roles_model() -> None:
    resolved = resolve_roles(
        PACKAGE_ROLES, user({"roles": {PLANNER: {"model": "opus"}}}), NO_PROJECT_ROLES
    )
    assert resolved.roles[PLANNER].model == "opus"
    assert resolved.layers[PLANNER]["model"] == USER
    assert resolved.roles["coder"].model is None


def test_the_projects_role_value_wins_over_the_users() -> None:
    resolved = resolve_roles(
        PACKAGE_ROLES,
        user({"roles": {PLANNER: {"model": "opus", "effort": "high"}}}),
        project({PLANNER: {"model": "sonnet"}}),
    )
    planner = resolved.roles[PLANNER]
    assert (planner.model, resolved.layers[PLANNER]["model"]) == ("sonnet", PROJECT)
    assert (planner.effort, resolved.layers[PLANNER]["effort"]) == ("high", USER)


def test_the_users_value_for_every_role_wins_over_the_packages() -> None:
    resolved = resolve_roles(PACKAGE_ROLES, user({"roles": {"model": "haiku"}}), NO_PROJECT_ROLES)
    assert {role.model for role in resolved.roles.values()} == {"haiku"}
    assert {layers["model"] for layers in resolved.layers.values()} == {USER}


def test_the_users_value_for_one_role_wins_over_the_users_value_for_every_role() -> None:
    roles = {"model": "haiku", "effort": "low", "drift-reviewer": {"model": "opus"}}
    resolved = resolve_roles(PACKAGE_ROLES, user({"roles": roles}), NO_PROJECT_ROLES)
    reviewer = resolved.roles["drift-reviewer"]
    assert (reviewer.model, reviewer.effort) == ("opus", "low")
    assert resolved.roles["reviewer"].model == "haiku"


def test_the_projects_role_value_wins_over_the_users_value_for_every_role() -> None:
    resolved = resolve_roles(
        PACKAGE_ROLES,
        user({"roles": {"model": "haiku"}}),
        project({"drift-reviewer": {"model": "opus"}}),
    )
    assert resolved.roles["drift-reviewer"].model == "opus"
    assert resolved.layers["drift-reviewer"]["model"] == PROJECT
    assert resolved.roles["coder"].model == "haiku"


def test_a_role_the_project_adds_takes_the_users_fields_after_the_packages_roles() -> None:
    writer = {"instructions": "Write docs.", "verify": False}
    resolved = resolve_roles(
        PACKAGE_ROLES, user({"roles": {"effort": "max"}}), project({"docs-writer": writer})
    )
    assert list(resolved.roles) == [*PACKAGE_ROLES, "docs-writer"]
    assert resolved.roles["docs-writer"] == Role(
        instructions="Write docs.", verify=False, effort="max"
    )
    layers = resolved.layers["docs-writer"]
    assert (layers["instructions"], layers["effort"], layers["tools.orbit"]) == (
        PROJECT,
        USER,
        DEFAULT,
    )


def test_a_personal_role_comes_after_the_packages_roles_and_before_the_projects() -> None:
    writer = {"instructions": "Write docs.", "verify": False}
    resolved = resolve_roles(
        PACKAGE_ROLES, user({"roles": {"helper": HELPER}}), project({"docs-writer": writer})
    )
    assert list(resolved.roles) == [*PACKAGE_ROLES, "helper", "docs-writer"]
    assert resolved.roles["helper"] == Role.model_validate(HELPER)
    layers = resolved.layers["helper"]
    assert (layers["instructions"], layers["lane"], layers["tools.orbit"]) == (USER, USER, DEFAULT)
    assert resolved.personal == {"helper"}
    assert resolved.replaced == ()


def test_a_personal_role_takes_the_users_fields_for_every_role_beneath_its_own() -> None:
    roles = {"model": "haiku", "effort": "low", "helper": {**HELPER, "effort": "max"}}
    resolved = resolve_roles(PACKAGE_ROLES, user({"roles": roles}), NO_PROJECT_ROLES)
    helper = resolved.roles["helper"]
    assert (helper.model, helper.effort) == ("haiku", "max")
    assert resolved.layers["helper"]["model"] == USER


def test_a_project_role_of_a_personal_roles_name_replaces_it_entirely() -> None:
    roles = {"effort": "low", "helper": {**HELPER, "model": "opus"}}
    resolved = resolve_roles(
        PACKAGE_ROLES, user({"roles": roles}), project({"helper": {"instructions": "Ours."}})
    )
    assert resolved.roles["helper"] == Role(instructions="Ours.", effort="low")
    assert resolved.layers["helper"]["instructions"] == PROJECT
    assert list(resolved.roles) == [*PACKAGE_ROLES, "helper"]
    assert (resolved.personal, resolved.replaced) == (frozenset(), ("helper",))


def test_the_notice_of_a_replaced_personal_role_names_it() -> None:
    assert replaced_note("helper") == (
        "The project's role helper replaces your personal role of that name."
    )


@pytest.mark.parametrize(
    ("helper", "problem"),
    [
        (
            {"instructions": "You help.", "lane": "helper"},
            'roles: the enabled roles with workspace = "worktree" must share one lane, but lane'
            " 'work' has coder and overview-writer and lane 'helper' has helper",
        ),
        (
            {**HELPER, "lane": "planner"},
            "roles: the conversational role 'planner' can't share its lane 'planner' with the task"
            " roles ['helper']",
        ),
    ],
)
def test_a_personal_role_breaking_a_rule_across_the_roles_is_a_personal_role_error(
    helper: dict[str, object], problem: str
) -> None:
    with pytest.raises(PersonalRoleError) as raised:
        resolve_roles(PACKAGE_ROLES, user({"roles": {"helper": helper}}), NO_PROJECT_ROLES)
    assert str(raised.value) == problem


def test_the_projects_own_clash_isnt_blamed_on_a_personal_role() -> None:
    clashing = {"instructions": "Audit.", "lane": "audit"}
    resolved = resolve_roles(
        PACKAGE_ROLES,
        user({"roles": {"helper": {"instructions": "You help.", "lane": "helper"}}}),
        project({"auditor": clashing}),
    )
    assert resolved.personal == {"helper"}


def test_a_role_only_the_user_config_names_isnt_a_role() -> None:
    resolved = resolve_roles(
        PACKAGE_ROLES, user({"roles": {"ghost": {"model": "opus"}}}), NO_PROJECT_ROLES
    )
    assert "ghost" not in resolved.roles


@pytest.mark.parametrize(
    ("roles", "message"),
    [
        ({"coder": {"tools": {"orbit": ["launch_rockets"]}}}, "roles.coder.tools.orbit: "),
        ({"coder": "everything"}, "roles.coder: "),
        ({"new": {"tools": {"orbit": ["get_task"]}}}, "roles.new.instructions: "),
        ({"qa.lead": {"instructions": "Lead."}}, f"roles.qa.lead: {ROLE_NAME_RULE}$"),
    ],
)
def test_an_invalid_project_role_is_refused_naming_it_and_the_field(
    roles: dict[str, object], message: str
) -> None:
    with pytest.raises(ConfigError, match=f"^{message}"):
        resolve_roles(PACKAGE_ROLES, user({"roles": {"model": "haiku"}}), project(roles))


# A run's runtime


def runtimes(user: UserRoles, project: ProjectRoles) -> dict[str, str]:
    """Each role's runtime, by name, as unvalidated merging resolves it from the package's
    roles, ``user`` and ``project``."""
    merged = merge_roles(PACKAGE_ROLES, user, project)
    return {name: table["runtime"] for name, table in merged.tables.items()}


def test_a_runs_runtime_is_every_roles_runtime_over_the_packages() -> None:
    resolved = runtimes(with_runtime(NO_USER_ROLES, "kiro"), NO_PROJECT_ROLES)
    assert set(resolved.values()) == {"kiro"}


def test_a_runs_runtime_wins_over_the_users_runtime_for_every_role() -> None:
    every = user({"roles": {"runtime": "claude", "effort": "low"}})
    run = with_runtime(every, "kiro")
    assert set(runtimes(run, NO_PROJECT_ROLES).values()) == {"kiro"}
    assert run.every.effort == "low"


def test_a_roles_own_runtime_wins_over_a_runs() -> None:
    own = user(
        {"roles": {"planner": {"runtime": "claude"}, "helper": {**HELPER, "runtime": "claude"}}}
    )
    resolved = runtimes(with_runtime(own, "kiro"), project({"coder": {"runtime": "claude"}}))
    assert [name for name, runtime in resolved.items() if runtime == "claude"] == [
        PLANNER,
        "coder",
        "helper",
    ]
    assert resolved["reviewer"] == "kiro"


def test_without_a_runs_runtime_the_users_roles_are_as_they_are() -> None:
    every = user({"roles": {"runtime": "claude"}})
    assert with_runtime(every, None) is every


# Merging the roles without validating them


def test_merged_roles_are_the_resolved_roles_tables_with_their_layers() -> None:
    roles = {"model": "haiku", "helper": HELPER}
    layers = (PACKAGE_ROLES, user({"roles": roles}), project({PLANNER: {"model": "opus"}}))
    merged, resolved = merge_roles(*layers), resolve_roles(*layers)
    assert {name: Role.model_validate(table) for name, table in merged.tables.items()} == (
        resolved.roles
    )
    assert merged.layers == resolved.layers
    assert (merged.personal, merged.replaced) == (resolved.personal, resolved.replaced)


def test_merged_roles_keep_an_invalid_project_role_as_given() -> None:
    roles: dict[str, object] = {"coder": {"tools": ["launch_rockets"]}, "new": "everything"}
    merged = merge_roles(PACKAGE_ROLES, NO_USER_ROLES, project(roles))
    assert merged.tables["coder"]["tools"] == ["launch_rockets"]
    assert merged.layers["coder"]["tools"] == PROJECT
    assert (merged.tables["new"], merged.layers["new"]) == ("everything", {})


def test_a_merged_personal_role_breaking_a_rule_across_the_roles_is_a_personal_role_error() -> None:
    helper = {"instructions": "You help.", "lane": "helper"}
    merged = merge_roles(PACKAGE_ROLES, user({"roles": {"helper": helper}}), NO_PROJECT_ROLES)
    with pytest.raises(PersonalRoleError, match=r"^roles: the enabled roles"):
        check_personal(merged)


def test_the_personal_roles_check_leaves_an_invalid_role_to_be_reported_with_the_rest() -> None:
    helper = {"instructions": "You help.", "lane": "helper"}
    merged = merge_roles(
        PACKAGE_ROLES,
        user({"roles": {"helper": helper}}),
        project({"coder": {"tools": {"orbit": ["launch_rockets"]}}}),
    )
    check_personal(merged)


TALKER: dict[str, object] = {
    "instructions": "Talk.",
    "conversation": True,
    "tools": {"orbit": ["propose_task"]},
    "verify": False,
    "workspace": "checkout",
    "lane": "talk",
}


def test_resolving_a_role_consulting_no_role_is_refused() -> None:
    roles = {"talker": {**TALKER, "consults": ["nobody"]}}
    with pytest.raises(PersonalRoleError, match=r"'talker'.*'nobody'"):
        resolve_roles(PACKAGE_ROLES, user({"roles": roles}), NO_PROJECT_ROLES)


def test_resolving_leaves_a_disabled_consulted_role_out() -> None:
    roles = {"talker": {**TALKER, "consults": ["planner"]}, "planner": {"enabled": False}}
    resolved = resolve_roles(PACKAGE_ROLES, NO_USER_ROLES, project(roles))
    assert resolved.roles["talker"].consults == ()


def test_resolving_leaves_a_disabled_consulted_task_role_out() -> None:
    roles = {"talker": {**TALKER, "consults": ["coder"]}, "coder": {"enabled": False}}
    resolved = resolve_roles(PACKAGE_ROLES, NO_USER_ROLES, project(roles))
    assert resolved.roles["talker"].consults == ()


def test_the_user_configs_mcp_table_is_kept_as_given_for_merging_the_servers() -> None:
    servers = {"github": {"command": ["/opt/bin/github-mcp"]}}
    assert load_user_roles({"mcp": servers}, USER, PACKAGE_ROLES).servers == servers
    assert load_user_roles({}, USER, PACKAGE_ROLES).servers == {}
