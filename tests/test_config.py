import re
import tomllib
from collections.abc import Callable, Iterable
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.checks import Setup, TestPathEntry, VerificationConfig, VerificationSet
from orbit.agent.domain.config import (
    LayeredConfig,
    OrbitConfig,
    Package,
    load_config,
    load_layered,
)
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.layers import (
    DEFAULT,
    NO_USER_ROLES,
    PACKAGE,
    Layer,
    PersonalRoleError,
    UserConfigError,
    UserRoles,
    load_user_roles,
)
from orbit.agent.domain.reviews import ReviewLimits
from orbit.agent.domain.roles import (
    RETIRED_ROLES,
    Role,
    RoleTools,
    ServerGrant,
    built_in_roles,
)
from orbit.agent.domain.runtimes import CLAUDE, RuntimeRules
from orbit.agent.domain.skills import SkillMapping
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.built_in_roles import read_built_in_roles
from orbit.agent.external.built_in_triggers import read_built_in_triggers
from orbit.protocol import (
    BUILT_IN_ROLE_NAMES,
    KNOWLEDGE_REVIEWERS,
    LENS_REVIEWERS,
    LESSONS_WRITER,
    PLANNER,
    PROVER,
    SUPER_LENS_REVIEWERS,
    Settings,
)
from orbit.wording import join_in_words
from tests.agent_fakes import CLAUDE_MODELS, EVERYTHING, KNOWN_RULES, LIMITED_RUNTIME

INSTRUCTIONS = {name: f"You are orbit's {name}." for name in BUILT_IN_ROLE_NAMES}
BUILT_IN_ROLES = built_in_roles(read_built_in_roles(), INSTRUCTIONS)

BUILT_IN_TRIGGERS = read_built_in_triggers()

_SETTING_NAMES = sorted(
    {
        *OrbitConfig.model_fields,
        *Role.model_fields,
        *Trigger.model_fields,
        *VerificationConfig.model_fields,
        *VerificationSet.model_fields,
        *Setup.model_fields,
        *TestPathEntry.model_fields,
        *BUILT_IN_ROLE_NAMES,
        *BUILT_IN_TRIGGERS,
        "name",
        "command",
        "servers",
        "url",
    }
)

_TOML_KEYS = st.sampled_from(_SETTING_NAMES) | st.text(max_size=8)

_TOML_SCALARS = st.one_of(
    st.text(max_size=12),
    st.integers(min_value=-(2**63), max_value=2**63 - 1),
    st.floats(),
    st.booleans(),
    st.dates(),
    st.datetimes(),
    st.times(),
)

_TOML_VALUES = st.recursive(
    _TOML_SCALARS,
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(_TOML_KEYS, children, max_size=4)
    ),
    max_leaves=16,
)


def build_fields(fields: Iterable[str]) -> st.SearchStrategy[dict[str, Any]]:
    return st.dictionaries(st.sampled_from(sorted(fields)) | _TOML_KEYS, _TOML_VALUES, max_size=4)


def build_named_tables(
    names: Iterable[str], fields: Iterable[str]
) -> st.SearchStrategy[dict[str, Any]]:
    tables = build_fields(fields) | _TOML_VALUES
    return st.dictionaries(st.sampled_from(sorted(names)) | _TOML_KEYS, tables, max_size=3)


_KNOWN_TABLES = st.fixed_dictionaries(
    {},
    optional={
        "roles": build_named_tables(BUILT_IN_ROLE_NAMES, Role.model_fields),
        "triggers": build_named_tables(BUILT_IN_TRIGGERS, Trigger.model_fields),
        "verification": build_fields(VerificationConfig.model_fields),
        "setup": build_fields(Setup.model_fields),
        "fix_attempts": _TOML_VALUES,
    },
)

_TOML_DOCUMENTS = st.dictionaries(_TOML_KEYS, _TOML_VALUES, max_size=5) | _KNOWN_TABLES


def test_defaults_without_a_file() -> None:
    config = load_config({}, BUILT_IN_ROLES)
    assert config == OrbitConfig(roles=BUILT_IN_ROLES)
    assert config.roles == BUILT_IN_ROLES
    assert (config.fix_attempts, config.review_rounds, config.super_review_every) == (5, 3, 10)
    assert (config.review_suggestions, config.super_review_suggestions) == (5, 10)
    assert config.super_review_sample == 10
    assert config.fallback_fixes == 3
    assert config.habitat_attempts == 3
    assert config.contract_revisions == 3
    assert config.verification.steps == ()


def test_the_configs_limits_default_to_the_domains() -> None:
    config = OrbitConfig(roles=BUILT_IN_ROLES)
    assert config.limits == Limits()
    assert config.review_limits == ReviewLimits()


def test_the_configs_habitat_attempts_are_its_limits_proposals() -> None:
    config = OrbitConfig(roles=BUILT_IN_ROLES, habitat_attempts=5)
    assert config.limits.max_proposals == 5


def test_the_configs_contract_revisions_are_its_limits() -> None:
    config = OrbitConfig(roles=BUILT_IN_ROLES, contract_revisions=2)
    assert config.limits.contract_revisions == 2


def test_a_file_overrides_settings_and_role_fields() -> None:
    config = load_config(
        {
            "fix_attempts": 2,
            "fallback_fixes": 4,
            "habitat_attempts": 5,
            "contract_revisions": 1,
            "roles": {"coder": {"model": "sonnet", "timeout_minutes": 30}},
        },
        BUILT_IN_ROLES,
    )
    assert (config.fix_attempts, config.fallback_fixes, config.habitat_attempts) == (2, 4, 5)
    assert config.contract_revisions == 1
    coder = config.roles["coder"]
    assert (coder.model, coder.timeout_minutes) == ("sonnet", 30)
    assert coder.instructions == BUILT_IN_ROLES["coder"].instructions
    assert config.roles["reviewer"] == BUILT_IN_ROLES["reviewer"]


def test_a_file_sets_the_scenario_slots_which_default_to_one() -> None:
    assert load_config({"scenario_slots": 2}, BUILT_IN_ROLES).scenario_slots == 2
    assert load_config({}, BUILT_IN_ROLES).scenario_slots == 1


def test_no_scenario_slots_are_refused() -> None:
    with pytest.raises(ConfigError, match="scenario_slots"):
        load_config({"scenario_slots": 0}, BUILT_IN_ROLES)


def test_a_file_sets_the_proofs_per_review_which_may_be_zero_and_default_to_ten() -> None:
    assert load_config({"proofs_per_review": 2}, BUILT_IN_ROLES).review_limits.proofs == 2
    assert load_config({"proofs_per_review": 0}, BUILT_IN_ROLES).review_limits.proofs == 0
    assert load_config({}, BUILT_IN_ROLES).review_limits.proofs == 10


def test_a_file_sets_the_super_review_sample_which_may_be_zero() -> None:
    assert load_config({"super_review_sample": 3}, BUILT_IN_ROLES).review_limits.super_sample == 3
    assert load_config({"super_review_sample": 0}, BUILT_IN_ROLES).review_limits.super_sample == 0


def test_the_built_in_roles_are_the_ones_given() -> None:
    reviewer = Role(instructions="Review.", tools=RoleTools(orbit=("get_task",)))
    assert load_config({}, {"reviewer": reviewer}).roles == {"reviewer": reviewer}


def test_a_file_can_add_a_role() -> None:
    config = load_config(
        {
            "roles": {
                "docs-writer": {
                    "instructions": "Write docs.",
                    "tools": {"orbit": ["get_task", "complete_task"]},
                    "verify": False,
                }
            }
        },
        BUILT_IN_ROLES,
    )
    writer = config.roles["docs-writer"]
    assert writer == Role(
        instructions="Write docs.",
        tools=RoleTools(orbit=("get_task", "complete_task")),
        verify=False,
    )
    assert (writer.workspace_level, writer.web) == ("read", True)


def test_a_file_lists_verification_steps_in_order() -> None:
    config = load_config(
        {
            "verification": {
                "steps": [
                    {"name": "Lint", "command": ["ruff", "check"]},
                    {"name": "Tests", "command": ["pytest"]},
                ]
            }
        },
        BUILT_IN_ROLES,
    )
    assert config.verification.steps == (
        VerificationStep(name="Lint", command=("ruff", "check")),
        VerificationStep(name="Tests", command=("pytest",)),
    )


def test_without_a_setup_table_there_is_no_setup() -> None:
    assert load_config({}, BUILT_IN_ROLES).setup is None


def test_setup_watches_nothing_unless_told() -> None:
    config = load_config({"setup": {"command": ["make", "deps"]}}, BUILT_IN_ROLES)
    assert config.setup == Setup(command=("make", "deps"), watch=())


def test_setup_lists_the_files_it_watches() -> None:
    config = load_config(
        {"setup": {"command": ["uv", "sync"], "watch": ["uv.lock", "a/b.txt"]}}, BUILT_IN_ROLES
    )
    assert config.setup == Setup(command=("uv", "sync"), watch=("uv.lock", "a/b.txt"))


def test_without_a_spec_table_the_spec_folder_is_unset() -> None:
    assert load_config({}, BUILT_IN_ROLES).spec.folder is None


def test_a_spec_table_names_the_spec_folder() -> None:
    config = load_config({"spec": {"folder": "checks"}}, BUILT_IN_ROLES)
    assert config.spec.folder == "checks"


def test_without_a_habitat_table_there_is_no_habitat() -> None:
    assert load_config({}, BUILT_IN_ROLES).habitat is None


def test_a_habitat_table_is_read() -> None:
    config = load_config(
        {"habitat": {"dockerfile": "Dockerfile.dev", "inputs": ["tools/x.sh"]}}, BUILT_IN_ROLES
    )
    assert config.habitat == HabitatConfig(dockerfile="Dockerfile.dev", inputs=("tools/x.sh",))


def test_a_habitat_tables_check_tmp_mb_is_read() -> None:
    config = load_config({"habitat": {"check_tmp_mb": 1024}}, BUILT_IN_ROLES)
    assert config.habitat == HabitatConfig(check_tmp_mb=1024)


def test_without_skills_tables_no_paths_are_mapped_to_skills() -> None:
    assert load_config({}, BUILT_IN_ROLES).skills == ()


def test_a_file_maps_paths_to_skills_entry_by_entry() -> None:
    config = load_config(
        {
            "skills": [
                {"paths": ["src", "noxfile.py"], "use": ["python"]},
                {"paths": ["docs"], "use": ["application", "code-style"]},
            ]
        },
        BUILT_IN_ROLES,
    )
    assert config.skills == (
        SkillMapping(paths=("src", "noxfile.py"), use=("python",)),
        SkillMapping(paths=("docs",), use=("application", "code-style")),
    )


def test_test_paths_reach_the_checks_in_the_order_given() -> None:
    data = {
        "verification": {
            "test_paths": [
                {"paths": ["tests/**/test_*.py"], "command": ["uv", "run", "pytest", "-q"]},
                {"paths": ["web/**/*.test.ts"], "command": ["npx", "vitest", "run"]},
            ]
        }
    }
    assert load_config(data, BUILT_IN_ROLES).checks.test_paths == (
        TestPathEntry(paths=("tests/**/test_*.py",), command=("uv", "run", "pytest", "-q")),
        TestPathEntry(paths=("web/**/*.test.ts",), command=("npx", "vitest", "run")),
    )


def test_no_test_paths_are_set_by_default() -> None:
    assert load_config({}, BUILT_IN_ROLES).checks.test_paths == ()


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"fix_attempts": 0}, "fix_attempts"),
        ({"max_checks": 0}, "max_checks"),
        ({"fallback_fixes": 0}, "fallback_fixes"),
        ({"habitat_attempts": 0}, "habitat_attempts"),
        ({"contract_revisions": 0}, "contract_revisions"),
        ({"super_review_sample": -1}, "super_review_sample"),
        ({"proofs_per_review": -1}, "proofs_per_review"),
        ({"habitat": {"check_tmp_mb": 0}}, "habitat.check_tmp_mb"),
        ({"habitat": {"check_tmp_mb": -5}}, "habitat.check_tmp_mb"),
        ({"habitat": {"check_tmp_mb": "512"}}, "habitat.check_tmp_mb"),
        ({"habitat": {"check_tmp_mb": 512.0}}, "habitat.check_tmp_mb"),
        ({"roles": "everyone"}, "roles"),
        ({"roles": {"coder": {"tools": {"orbit": ["launch_rockets"]}}}}, "launch_rockets"),
        ({"roles": {"coder": {"tools": {"workspace": "all"}}}}, "roles.coder.tools.workspace"),
        ({"roles": {"new": {"instructions": ""}}}, "roles.new.instructions"),
        ({"roles": {"coder": {"timeout_minutes": 0}}}, "timeout_minutes"),
        ({"verification": {"steps": [{"name": "", "command": ["x"]}]}}, "step 1 has no name"),
        ({"verification": {"steps": [{"name": "a", "command": []}]}}, "step 1 has no command"),
        ({"verification": {"steps": [{"name": "  ", "command": ["x"]}]}}, "step 1 has no name"),
        ({"verification": {"steps": [{"name": "a", "command": [""]}]}}, "step 1 has no program"),
        (
            {"verification": {"steps": [{"name": "a", "command": ["  ", "x"]}]}},
            "step 1 has no program",
        ),
        ({"verification": {"steps": [{"name": "a"}]}}, "verification.steps.1.command"),
        (
            {"verification": {"test_paths": [{"paths": [], "command": ["pytest"]}]}},
            "verification.test_paths.1.paths",
        ),
        (
            {"verification": {"test_paths": [{"paths": ["tests/**"], "command": []}]}},
            "verification.test_paths.1.command",
        ),
        (
            {"verification": {"test_paths": [{"paths": ["tests/**"], "command": [" "]}]}},
            "verification.test_paths.1.command",
        ),
        (
            {"verification": {"test_paths": [{"paths": ["./tests/**"], "command": ["pytest"]}]}},
            "verification.test_paths.1.paths",
        ),
        (
            {
                "verification": {
                    "steps": [
                        {"name": "a", "command": ["x"]},
                        {"name": "b", "command": ["y"]},
                        {"name": "a", "command": ["z"]},
                    ]
                }
            },
            "step 3 has the same name as step 1",
        ),
        ({"setup": {}}, "setup.command"),
        ({"setup": {"command": []}}, "setup.command"),
        ({"setup": {"command": ["uv"], "watch": ["/etc/passwd"]}}, "relative"),
        ({"setup": {"command": ["uv"], "watch": ["../uv.lock"]}}, "relative"),
        ({"setup": {"command": ["uv"], "watch": [""]}}, "relative"),
        ({"habitat": {"dockerfile": "/etc/x"}}, "habitat.dockerfile"),
        ({"habitat": {"dockerfile": "../x"}}, "habitat.dockerfile"),
        ({"habitat": {"inputs": ["a/../b"]}}, "habitat.inputs"),
        ({"habitat": {"allowed_hosts": ["https://x.com"]}}, "habitat.allowed_hosts"),
        ({"habitat": {"allowed_hosts": ["x.com:443"]}}, "habitat.allowed_hosts"),
        ({"habitat": {"allowed_hosts": ["x.com/a"]}}, "habitat.allowed_hosts"),
        ({"habitat": {"target": ""}}, "habitat.target"),
        ({"spec": {"folder": "a/b"}}, "spec.folder"),
        ({"spec": {"folder": ""}}, "spec.folder"),
        ({"spec": {"folder": ".."}}, "spec.folder"),
        ({"spec": {"folder": "."}}, "spec.folder"),
        ({"spec": {"folder": ".git"}}, "spec.folder"),
        ({"skills": [{"paths": [], "use": ["python"]}]}, "skills.1.paths"),
        ({"skills": [{"paths": ["src"], "use": []}]}, "skills.1.use"),
        ({"skills": {"paths": ["src"], "use": ["python"]}}, "skills"),
    ],
)
def test_mistakes_are_reported_readably(data: dict[str, object], message: str) -> None:
    with pytest.raises(ConfigError) as raised:
        load_config(data, BUILT_IN_ROLES)
    assert message in str(raised.value)
    assert "\n" not in str(raised.value).split(":", 1)[0]


@pytest.mark.parametrize(
    ("data", "where"),
    [
        ({"setup": {"command": ["uv", 1]}}, "setup.command.2"),
        (
            {"verification": {"steps": [{"name": "a", "command": ["x", 1]}]}},
            "verification.steps.1.command.2",
        ),
        (
            {
                "skills": [
                    {"paths": ["src"], "use": ["python"]},
                    {"paths": ["src"], "use": ["go", 3]},
                ]
            },
            "skills.2.use.2",
        ),
    ],
)
def test_a_position_in_a_list_is_counted_from_1(data: dict[str, object], where: str) -> None:
    with pytest.raises(ConfigError) as raised:
        load_config(data, BUILT_IN_ROLES)
    assert str(raised.value) == f"{where}: Input should be a valid string"


@pytest.mark.parametrize(
    ("roles", "where"),
    [
        ({"coder": {"tools": {"orbit": ["launch_rockets"]}}}, "roles.coder.tools.orbit"),
        ({"coder": "everything"}, "roles.coder"),
        ({"x": {"instructions": "Do it.", "lane": "b"}}, "roles"),
    ],
)
def test_a_role_problem_and_another_problem_are_refused_together_each_on_its_own_line(
    roles: dict[str, object], where: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"fix_attempts": 0, "roles": roles}, BUILT_IN_ROLES)
    lines = str(raised.value).splitlines()
    assert [line.split(":", 1)[0] for line in lines] == ["fix_attempts", where]


@pytest.mark.parametrize("tools", [["complete_task"], ["propose_task"]])
def test_a_task_role_without_get_task_is_refused(tools: list[str]) -> None:
    roles = {"new": {"instructions": "x", "tools": {"orbit": tools}}}
    with pytest.raises(ConfigError, match=r"new.*a task role needs get_task in its tools.orbit"):
        load_config({"roles": roles}, BUILT_IN_ROLES)


def test_a_task_role_with_get_task_loads() -> None:
    roles = {"new": {"instructions": "x", "tools": {"orbit": ["get_task"]}}}
    config = load_config({"roles": roles}, BUILT_IN_ROLES)
    assert config.roles["new"].tools.orbit == ("get_task",)


def custom(**fields: object) -> dict[str, object]:
    return {"roles": {"x": {"instructions": "Do it.", **fields}}}


def talker(**fields: object) -> dict[str, object]:
    conversational: dict[str, object] = {
        "conversation": True,
        "tools": {"orbit": ["propose_task"]},
        "verify": False,
        "workspace": "checkout",
        "lane": "talk",
    }
    return custom(**(conversational | fields))


def test_a_custom_role_gets_the_coders_lane_workspace_and_merging() -> None:
    role = load_config(custom(), BUILT_IN_ROLES).roles["x"]
    assert (role.lane, role.workspace) == ("work", "worktree")
    assert (role.merge, role.verify, role.conversation, role.enabled) == (True, True, False, True)


def test_an_unverified_custom_role_still_loads_without_merging() -> None:
    role = load_config(custom(verify=False), BUILT_IN_ROLES).roles["x"]
    assert (role.verify, role.merge) == (False, False)


def test_a_file_overrides_a_built_in_roles_lane_and_enabling() -> None:
    roles = {"reviewer": {"lane": "audit", "enabled": False}}
    reviewer = load_config({"roles": roles}, BUILT_IN_ROLES).roles["reviewer"]
    assert (reviewer.lane, reviewer.enabled) == ("audit", False)
    assert reviewer.workspace == BUILT_IN_ROLES["reviewer"].workspace


def test_a_built_in_role_turned_unverified_without_setting_merge_stops_merging() -> None:
    coder = load_config({"roles": {"coder": {"verify": False}}}, BUILT_IN_ROLES).roles["coder"]
    assert (coder.merge, coder.verify) == (False, False)


def test_a_built_in_role_moved_off_the_worktree_without_setting_merge_stops_merging() -> None:
    roles = {"coder": {"workspace": "snapshot", "verify": False}}
    assert load_config({"roles": roles}, BUILT_IN_ROLES).roles["coder"].merge is False


def test_a_verified_built_in_role_moved_off_the_worktree_is_refused_as_it_cant_merge() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": {"coder": {"workspace": "snapshot"}}}, BUILT_IN_ROLES)
    assert str(raised.value) == "roles.coder: verify = true needs merge = true"


def test_a_built_in_role_set_to_merge_unverified_is_refused() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": {"coder": {"verify": False, "merge": True}}}, BUILT_IN_ROLES)
    assert str(raised.value) == "roles.coder: merge = true needs verify = true"


@pytest.mark.parametrize(("name", "merges"), [("coder", True), ("reviewer", False)])
def test_a_built_in_role_whose_verify_and_workspace_are_left_alone_keeps_its_merge(
    name: str, merges: bool
) -> None:
    layered = load_layered({"roles": {name: {"model": "sonnet"}}}, Package(BUILT_IN_ROLES))
    assert layered.config.roles[name].merge is merges
    assert layered.role_layers[name]["merge"] == PACKAGE


def test_a_built_in_roles_merge_worked_out_afresh_is_the_defaults() -> None:
    layered = load_layered({"roles": {"coder": {"verify": False}}}, Package(BUILT_IN_ROLES))
    assert layered.role_layers["coder"]["merge"] == DEFAULT
    assert layered.role_layers["coder"]["verify"] == Layer("project")


def test_a_conversational_custom_role_loads_in_a_lane_of_its_own() -> None:
    role = load_config(talker(), BUILT_IN_ROLES).roles["x"]
    assert (role.conversation, role.merge, role.lane) == (True, False, "talk")


def test_conversational_roles_can_share_a_lane() -> None:
    assert load_config(talker(lane="planner"), BUILT_IN_ROLES).roles["x"].lane == "planner"


@pytest.mark.parametrize(
    ("data", "rule"),
    [
        (custom(merge=True, workspace="snapshot"), 'merge = true needs workspace = "worktree"'),
        (custom(verify=False, merge=True), "merge = true needs verify = true"),
        (custom(verify=True, merge=False), "verify = true needs merge = true"),
        (
            custom(workspace="checkout", tools={"workspace": "shell"}),
            'workspace = "checkout" can\'t have the workspace level "shell"',
        ),
        (
            talker(tools={"orbit": ["get_task", "propose_task"]}),
            "conversation = true needs get_task left out of its tools.orbit",
        ),
        (talker(merge=True), "conversation = true needs merge = false"),
        (talker(verify=True), "conversation = true needs verify = false"),
        (
            talker(workspace="worktree"),
            'conversation = true needs a workspace other than "worktree"',
        ),
    ],
)
def test_a_role_whose_fields_dont_go_together_is_refused_naming_it_and_the_rule(
    data: dict[str, object], rule: str
) -> None:
    with pytest.raises(ConfigError, match=r"^roles\.x: ") as raised:
        load_config(data, BUILT_IN_ROLES)
    assert rule in str(raised.value)


def test_a_role_breaking_several_rules_is_refused_naming_each() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config(talker(verify=True, workspace="worktree", merge=False), BUILT_IN_ROLES)
    assert str(raised.value) == (
        "roles.x: verify = true needs merge = true; conversation = true needs verify = false;"
        ' conversation = true needs a workspace other than "worktree"'
    )


@pytest.mark.parametrize("lane", ["my lane", "", "work/2", "élan"])
def test_a_lane_that_isnt_a_plain_name_is_refused(lane: str) -> None:
    with pytest.raises(ConfigError, match=r"^roles\.x\.lane: .*a lane is a plain name"):
        load_config(custom(lane=lane), BUILT_IN_ROLES)


ROLE_NAME_RULE = "a role's name is a plain name: letters, digits, - and _"


@pytest.mark.parametrize(
    ("name", "key"), [("qa.lead", "roles.qa.lead"), ("qa lead", "roles.qa lead")]
)
def test_a_role_name_that_isnt_a_plain_name_is_refused_naming_its_key(name: str, key: str) -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": {name: {"instructions": "Lead."}}}, BUILT_IN_ROLES)
    assert str(raised.value) == f"{key}: {ROLE_NAME_RULE}"


def test_a_badly_named_role_is_refused_with_its_other_problems() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": {"qa.lead": {"instructions": ""}}}, BUILT_IN_ROLES)
    lines = str(raised.value).splitlines()
    assert lines == [
        f"roles.qa.lead: {ROLE_NAME_RULE}",
        "roles.qa.lead.instructions: String should have at least 1 character",
    ]


@pytest.mark.parametrize("name", ["qa-lead", "qa_lead", "QA2"])
def test_a_role_with_a_plain_name_loads(name: str) -> None:
    roles = load_config({"roles": {name: {"instructions": "Lead."}}}, BUILT_IN_ROLES).roles
    assert roles[name].instructions == "Lead."


def test_a_conversational_role_sharing_its_lane_with_task_roles_is_refused_naming_them() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config(talker(lane="review"), BUILT_IN_ROLES)
    task_roles = [
        "reviewer",
        *LENS_REVIEWERS,
        *SUPER_LENS_REVIEWERS,
        *KNOWLEDGE_REVIEWERS,
        PROVER,
        LESSONS_WRITER,
    ]
    assert str(raised.value) == (
        "roles: the conversational role 'x' can't share its lane 'review' with the task roles"
        f" {task_roles}"
    )


def test_a_task_role_in_the_planners_lane_is_refused_naming_both() -> None:
    reader = custom(lane="planner", workspace="snapshot", verify=False)
    with pytest.raises(ConfigError, match=r"'planner' can't share its lane 'planner'.*\['x'\]$"):
        load_config(reader, BUILT_IN_ROLES)


def test_worktree_roles_in_more_than_one_lane_are_refused_naming_them_and_their_lanes() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config(custom(lane="b"), BUILT_IN_ROLES)
    assert str(raised.value) == (
        'roles: the enabled roles with workspace = "worktree" must share one lane, but'
        " lane 'work' has coder and overview-writer and lane 'b' has x"
    )


def test_the_coder_moved_to_another_lane_without_the_overview_writer_is_refused() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": {"coder": {"lane": "b"}}}, BUILT_IN_ROLES)
    assert str(raised.value) == (
        'roles: the enabled roles with workspace = "worktree" must share one lane, but'
        " lane 'b' has coder and lane 'work' has overview-writer"
    )


@pytest.mark.parametrize(
    "disabled",
    [
        {"x": {"instructions": "Do it.", "lane": "b", "enabled": False}},
        {
            "x": {"instructions": "Do it.", "lane": "b"},
            "coder": {"enabled": False},
            "overview-writer": {"enabled": False},
        },
    ],
)
def test_a_disabled_worktree_role_can_be_in_a_lane_of_its_own(
    disabled: dict[str, dict[str, object]],
) -> None:
    assert load_config({"roles": disabled}, BUILT_IN_ROLES).roles["x"].lane == "b"


def test_worktree_roles_sharing_a_lane_other_than_work_load() -> None:
    roles = {
        "x": {"instructions": "Do it.", "lane": "b"},
        "coder": {"lane": "b"},
        "overview-writer": {"lane": "b"},
    }
    assert load_config({"roles": roles}, BUILT_IN_ROLES).roles["coder"].lane == "b"


LENSES = list(LENS_REVIEWERS)

SUPERS = [*SUPER_LENS_REVIEWERS, *KNOWLEDGE_REVIEWERS]

BUT_DRIFT = ["reviewer", *LENSES, *SUPERS[:1], *SUPERS[2:]]


@pytest.mark.parametrize(
    ("roles", "lanes"),
    [
        (
            {"drift-reviewer": {"lane": "audit"}},
            f"lane 'review' has {join_in_words(BUT_DRIFT)} and lane 'audit' has drift-reviewer",
        ),
        (
            {"drift-reviewer": {"lane": "work"}},
            f"lane 'review' has {join_in_words(BUT_DRIFT)} and lane 'work' has drift-reviewer",
        ),
        (
            {"reviewer": {"lane": "work"}},
            f"lane 'work' has reviewer and lane 'review' has {join_in_words([*LENSES, *SUPERS])}",
        ),
        (
            {"bugs-reviewer": {"lane": "audit"}},
            f"lane 'review' has {join_in_words(['reviewer', *LENSES[:1], *LENSES[2:], *SUPERS])}"
            " and lane 'audit' has bugs-reviewer",
        ),
    ],
)
def test_review_roles_in_different_lanes_are_refused_naming_them_and_their_lanes(
    roles: dict[str, dict[str, object]], lanes: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": roles}, BUILT_IN_ROLES)
    assert str(raised.value) == f"roles: the enabled review roles must share one lane, but {lanes}"


@pytest.mark.parametrize("disabled", ["reviewer", "drift-reviewer", "bugs-reviewer"])
@pytest.mark.parametrize("lane", ["audit", "work"])
def test_a_disabled_review_role_can_be_in_another_lane_than_the_others(
    disabled: str, lane: str
) -> None:
    roles = {disabled: {"lane": lane, "enabled": False}}
    config = load_config({"roles": roles}, BUILT_IN_ROLES)
    assert config.roles[disabled].lane == lane
    assert not config.roles[disabled].enabled


@pytest.mark.parametrize("lane", ["audit", "work"])
def test_review_roles_sharing_a_lane_other_than_review_load(lane: str) -> None:
    roles = {name: {"lane": lane} for name in ("reviewer", *LENSES, *SUPERS)}
    assert load_config({"roles": roles}, BUILT_IN_ROLES).roles["reviewer"].lane == lane


@pytest.mark.parametrize("fields", [{"model": "sonnet"}, {}])
def test_a_project_setting_anything_for_the_super_reviewer_is_told_what_it_became(
    fields: dict[str, object],
) -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": {"super-reviewer": fields}}, BUILT_IN_ROLES)
    assert str(raised.value) == (
        "super-reviewer is now style-reviewer, drift-reviewer and scaling-reviewer."
    )


PLANNER_SETS_UP = "set up verification with the planner."
PROOF_CHECKS = (
    "the habitat's proof runs the setup and the task checks now; delete this trigger from your"
    " config.toml."
)
TASK_CHECKS_RUN = (
    "every task runs the task checks, and the habitat's proof runs them when the habitat is"
    " built; delete this trigger from your config.toml."
)

ON_STARTUP_FAILURE = {"on": "startup_check_failed", "role": "coder", "prompt": "Fix {step}"}

REMOVED = [
    (
        {"roles": {"configurator": {"model": "sonnet"}}},
        f"roles.configurator was removed: {PLANNER_SETS_UP}",
    ),
    (
        {"triggers": {"configure-checks": {"enabled": False}}},
        f"triggers.configure-checks was removed: {PLANNER_SETS_UP}",
    ),
    (
        {"triggers": {"set-up-verification": {}}},
        f"triggers.set-up-verification was removed: {PLANNER_SETS_UP}",
    ),
    (
        {"triggers": {"startup-check": {"enabled": False}}},
        f"triggers.startup-check was removed: {PROOF_CHECKS}",
    ),
    (
        {"triggers": {"startup-fix": {"draft": False}}},
        f"triggers.startup-fix was removed: {PROOF_CHECKS}",
    ),
    (
        {"triggers": {"mend": ON_STARTUP_FAILURE}},
        f'triggers.mend.on = "startup_check_failed" was removed: {PROOF_CHECKS}',
    ),
    (
        {"triggers": {"at-open": {"on": "session_started", "checks": "task-checks"}}},
        f'triggers.at-open.checks = "task-checks" was removed: {TASK_CHECKS_RUN}',
    ),
    (
        {"triggers": {"at-open": {"on": "manual", "checks": "gate", "label": "Check"}}},
        f'triggers.at-open.checks = "gate" was removed: {TASK_CHECKS_RUN}',
    ),
]


@pytest.mark.parametrize(("data", "message"), REMOVED)
def test_a_project_setting_something_removed_is_told_what_replaced_it(
    data: dict[str, object], message: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        load_config(data, BUILT_IN_ROLES)
    assert str(raised.value) == message


def test_each_removed_value_of_each_trigger_is_named_on_a_line_of_its_own() -> None:
    triggers = {
        "mend": ON_STARTUP_FAILURE,
        "odd": 3,
        "also": ON_STARTUP_FAILURE | {"on": ["x"], "checks": 3},
        "again": {"checks": "gate", "on": "startup_check_failed"},
        "at-open": {"on": "session_started", "checks": "task-checks"},
    }
    with pytest.raises(ConfigError) as raised:
        load_config({"triggers": triggers}, BUILT_IN_ROLES)
    assert str(raised.value).splitlines() == [
        f'triggers.mend.on = "startup_check_failed" was removed: {PROOF_CHECKS}',
        f'triggers.again.checks = "gate" was removed: {TASK_CHECKS_RUN}',
        f'triggers.again.on = "startup_check_failed" was removed: {PROOF_CHECKS}',
        f'triggers.at-open.checks = "task-checks" was removed: {TASK_CHECKS_RUN}',
    ]


def test_a_removed_value_under_another_key_of_a_trigger_is_not_named_as_removed() -> None:
    swapped = {"on": "gate", "role": "coder", "prompt": "startup_check_failed", "tab": "gate"}
    with pytest.raises(ConfigError) as raised:
        load_config({"triggers": {"x": swapped}}, BUILT_IN_ROLES)
    assert "was removed" not in str(raised.value)
    assert str(raised.value).startswith("triggers.x.on: gate isn't an event;")


def test_each_removed_table_a_project_sets_is_named_on_a_line_of_its_own() -> None:
    data: dict[str, object] = {"roles": {"configurator": {}}, "triggers": {"configure-checks": {}}}
    with pytest.raises(ConfigError) as raised:
        load_config(data, BUILT_IN_ROLES)
    assert str(raised.value) == (
        "roles.configurator was removed: set up verification with the planner.\n"
        "triggers.configure-checks was removed: set up verification with the planner."
    )


def test_an_invalid_field_isnt_also_reported_as_the_merge_default_it_stopped() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config(custom(verify="sometimes"), BUILT_IN_ROLES)
    assert str(raised.value).startswith("roles.x.verify: ")
    assert "merge" not in str(raised.value)


def test_a_file_sets_a_roles_effort() -> None:
    roles = {"reviewer": {"effort": "high"}}
    assert load_config({"roles": roles}, BUILT_IN_ROLES).roles["reviewer"].effort == "high"


@pytest.mark.parametrize("effort", ["ultracode", "extreme"])
def test_an_effort_claude_doesnt_offer_is_refused_listing_those_it_does(effort: str) -> None:
    with pytest.raises(ConfigError, match=r"^roles\.reviewer\.effort: ") as raised:
        load_config({"roles": {"reviewer": {"effort": effort}}}, BUILT_IN_ROLES)
    assert "'low', 'medium', 'high', 'xhigh' or 'max'" in str(raised.value)


def test_the_planner_has_no_depth_unless_a_file_sets_one() -> None:
    assert load_config({}, BUILT_IN_ROLES).roles[PLANNER].depth is None


@pytest.mark.parametrize("depth", ["technical", "behaviour", "product", "auto"])
def test_a_file_sets_the_planners_depth(depth: str) -> None:
    roles = {PLANNER: {"depth": depth}}
    assert load_config({"roles": roles}, BUILT_IN_ROLES).roles[PLANNER].depth == depth


def test_a_depth_orbit_doesnt_know_is_refused_listing_those_it_does() -> None:
    with pytest.raises(ConfigError, match=r"^roles\.planner\.depth: ") as raised:
        load_config({"roles": {PLANNER: {"depth": "deep"}}}, BUILT_IN_ROLES)
    assert "'technical', 'behaviour', 'product', 'auto' or 'autonomous'" in str(raised.value)


def test_a_depth_orbit_doesnt_know_is_refused_when_the_users_depth_would_replace_it() -> None:
    user = load_user_roles({"roles": {PLANNER: {"depth": "product"}}}, USER, BUILT_IN_ROLES)
    with pytest.raises(ConfigError, match=r"^roles\.planner\.depth: ") as raised:
        load_layered({"roles": {PLANNER: {"depth": "deep"}}}, Package(BUILT_IN_ROLES), user)
    assert not isinstance(raised.value, UserConfigError)
    assert "'technical', 'behaviour', 'product', 'auto' or 'autonomous'" in str(raised.value)


def test_a_project_planner_given_as_no_table_is_refused_as_before_under_the_users_depth() -> None:
    user = load_user_roles({"roles": {PLANNER: {"depth": "product"}}}, USER, BUILT_IN_ROLES)
    with pytest.raises(ConfigError, match=r"^roles\.planner: "):
        load_layered({"roles": {PLANNER: 3}}, Package(BUILT_IN_ROLES), user)


def test_the_users_depth_is_in_effect_over_a_valid_project_depth() -> None:
    user = load_user_roles({"roles": {PLANNER: {"depth": "product"}}}, USER, BUILT_IN_ROLES)
    data = {"roles": {PLANNER: {"depth": "technical"}}}
    layered = load_layered(data, Package(BUILT_IN_ROLES), user)
    assert layered.config.roles[PLANNER].depth == "product"
    assert layered.role_layers[PLANNER]["depth"] == USER


def test_a_depth_on_a_built_in_role_but_the_planner_is_refused() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": {"coder": {"depth": "product"}}}, BUILT_IN_ROLES)
    assert str(raised.value) == (
        "roles: the role 'coder' can't set depth: depth applies only to the planner"
    )


def test_a_depth_on_a_projects_own_role_is_refused() -> None:
    reader = custom(lane="x", workspace="snapshot", verify=False, depth="technical")
    with pytest.raises(ConfigError, match=r"the role 'x' can't set depth: depth applies only to"):
        load_config(reader, BUILT_IN_ROLES)


USER = Layer("user", "/home/me/.config/orbit/config.toml")
HELPER = {
    "instructions": "You help.",
    "lane": "helper",
    "workspace": "snapshot",
    "merge": False,
    "verify": False,
}


def personal(**roles: object) -> UserRoles:
    return load_user_roles({"roles": roles}, USER, BUILT_IN_ROLES)


def test_a_personal_role_is_a_role_marked_personal() -> None:
    config = load_config({}, BUILT_IN_ROLES, personal(helper=HELPER))
    assert config.roles["helper"] == Role.model_validate(HELPER)
    assert config.personal == {"helper"}
    assert config.notes == ()


def test_a_project_role_replacing_a_personal_one_is_noted() -> None:
    config = load_config(custom(), BUILT_IN_ROLES, personal(x=HELPER))
    assert config.roles["x"].lane == "work"
    assert config.personal == frozenset()
    assert config.notes == ("The project's role x replaces your personal role of that name.",)


def test_a_personal_role_breaking_a_rule_across_the_roles_is_a_personal_role_error() -> None:
    helper = {"instructions": "You help.", "lane": "helper"}
    with pytest.raises(PersonalRoleError, match=r"^roles: the enabled roles"):
        load_config({}, BUILT_IN_ROLES, personal(helper=helper))


def test_the_projects_own_clash_beside_a_personal_role_is_the_projects() -> None:
    helper = {"instructions": "You help.", "lane": "helper"}
    with pytest.raises(ConfigError) as raised:
        load_config(custom(lane="b"), BUILT_IN_ROLES, personal(helper=helper))
    assert not isinstance(raised.value, PersonalRoleError)
    assert "lane 'b' has x" in str(raised.value)


MINE = {**HELPER, "depth": "product"}


def test_a_user_config_giving_a_personal_role_a_depth_is_refused_naming_its_key() -> None:
    with pytest.raises(ConfigError, match=r"^roles\.mine\.depth: depth applies only to"):
        personal(mine=MINE)


def test_a_personal_role_setting_a_depth_is_a_personal_role_error() -> None:
    user = UserRoles(USER, personal={"mine": Role.model_validate(MINE)})
    with pytest.raises(PersonalRoleError) as raised:
        load_config({}, BUILT_IN_ROLES, user)
    assert str(raised.value) == (
        "roles: the role 'mine' can't set depth: depth applies only to the planner"
    )


def test_a_project_role_setting_a_depth_is_the_projects_to_fix() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": {"coder": {"depth": "product"}}}, BUILT_IN_ROLES)
    assert not isinstance(raised.value, PersonalRoleError)
    assert "the role 'coder' can't set depth" in str(raised.value)


def test_a_project_roles_depth_beside_a_personal_role_is_the_projects_to_fix() -> None:
    data = {"roles": {"coder": {"depth": "product"}}}
    with pytest.raises(ConfigError) as raised:
        load_config(data, BUILT_IN_ROLES, personal(helper=HELPER))
    assert not isinstance(raised.value, PersonalRoleError)
    assert "the role 'coder' can't set depth" in str(raised.value)


def test_a_project_role_problem_beside_a_personal_role_is_refused_with_the_rest() -> None:
    roles = {"coder": {"tools": {"workspace": "all"}}}
    with pytest.raises(ConfigError) as raised:
        load_config({"fix_attempts": 0, "roles": roles}, BUILT_IN_ROLES, personal(helper=HELPER))
    assert not isinstance(raised.value, PersonalRoleError)
    lines = str(raised.value).splitlines()
    assert [line.split(":", 1)[0] for line in lines] == [
        "fix_attempts",
        "roles.coder.tools.workspace",
    ]


@pytest.mark.parametrize(
    ("roles", "message"),
    [
        ({"coder": {"tools": {"orbit": ["launch_rockets"]}}}, "roles.coder.tools.orbit: "),
        ({"coder": {"tools": "all"}}, "roles.coder.tools: Input should be a valid"),
        ({"coder": "everything"}, "roles.coder: "),
        ({"new": {"instructions": ""}}, "roles.new.instructions: "),
        ({"qa.lead": {"instructions": "Lead."}}, r"roles\.qa\.lead: a role's name is a plain name"),
    ],
)
def test_an_invalid_project_role_is_refused_naming_it_and_the_field_over_the_users_fields(
    roles: dict[str, object], message: str
) -> None:
    user = load_user_roles({"roles": {"model": "haiku"}}, USER, BUILT_IN_ROLES)
    with pytest.raises(ConfigError, match=f"^{message}") as raised:
        load_layered({"roles": roles}, Package(BUILT_IN_ROLES), user)
    assert not isinstance(raised.value, UserConfigError)


def test_a_project_roles_suggestions_other_than_queued_or_draft_are_refused_naming_both() -> None:
    roles = {"reviewer": {"suggestions": "sometimes"}}
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": roles}, BUILT_IN_ROLES)
    assert str(raised.value) == ("roles.reviewer.suggestions: Input should be 'queued' or 'draft'")


def test_a_project_role_may_draft_its_suggestions() -> None:
    roles = load_config({"roles": {"reviewer": {"suggestions": "draft"}}}, BUILT_IN_ROLES).roles
    assert roles["reviewer"].suggestions == "draft"


def test_a_layered_config_is_the_config_with_the_layer_each_role_field_came_from() -> None:
    user = personal(planner={"model": "opus"})
    data = {"fix_attempts": 2, "roles": {"coder": {"model": "sonnet"}}}
    path = "/src/app/.orbit/config.toml"
    layered = load_layered(data, Package(BUILT_IN_ROLES), user, path)
    assert layered.config == load_config(data, BUILT_IN_ROLES, user, path)
    assert layered.role_layers["coder"]["model"] == Layer("project", path)
    assert layered.role_layers["planner"]["model"] == USER
    assert layered.role_layers["coder"]["tools.orbit"] == PACKAGE


UNKNOWN_RUNTIME = (
    'roles.coder.runtime = "nope": this version of orbit knows the runtimes claude, kiro.'
)


def test_every_role_runs_on_claude_unless_it_says_otherwise() -> None:
    config = load_config(custom(), BUILT_IN_ROLES)
    assert {role.runtime for role in config.roles.values()} == {"claude"}


def test_a_role_on_claude_loads() -> None:
    config = load_config(tomllib.loads('[roles.coder]\nruntime = "claude"'), BUILT_IN_ROLES)
    assert config.roles["coder"].runtime == "claude"


def test_a_projects_provable_setting_reaches_its_role() -> None:
    config = load_config(tomllib.loads("[roles.fit-reviewer]\nprovable = true"), BUILT_IN_ROLES)
    assert config.roles["fit-reviewer"].provable


def test_a_role_on_a_runtime_this_version_doesnt_know_is_refused_naming_it() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config(tomllib.loads('[roles.coder]\nruntime = "nope"'), BUILT_IN_ROLES)
    assert str(raised.value) == UNKNOWN_RUNTIME


def test_each_role_on_a_runtime_this_version_doesnt_know_is_named_on_a_line_of_its_own() -> None:
    roles = {"coder": {"runtime": "nope"}, "x": {"instructions": "Do x.", "runtime": "harness"}}
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": roles}, BUILT_IN_ROLES)
    assert str(raised.value).splitlines() == [
        UNKNOWN_RUNTIME,
        'roles.x.runtime = "harness": this version of orbit knows the runtimes claude, kiro.',
    ]


def test_a_layered_config_records_where_each_roles_runtime_came_from() -> None:
    user = load_user_roles({"roles": {"runtime": "claude"}}, USER, BUILT_IN_ROLES)
    data = {"roles": {"coder": {"runtime": "claude"}}}
    layered = load_layered(data, Package(BUILT_IN_ROLES), user, "/src/app/.orbit/config.toml")
    assert layered.role_layers["coder"]["runtime"] == Layer(
        "project", "/src/app/.orbit/config.toml"
    )
    assert layered.role_layers["reviewer"]["runtime"] == USER


def on_lite(name: str, **fields: object) -> dict[str, object]:
    return {"roles": {name: {"runtime": LIMITED_RUNTIME, **fields}}}


def refusal(data: dict[str, object], user: UserRoles = NO_USER_ROLES) -> str:
    with pytest.raises(ConfigError) as raised:
        load_config(data, BUILT_IN_ROLES, user, rules=KNOWN_RULES)
    return str(raised.value)


@pytest.mark.usefixtures("limited_runtime")
def test_a_role_asking_for_effort_its_runtime_takes_none_of_is_refused() -> None:
    assert refusal(on_lite("reviewer", effort="max")) == (
        'roles.reviewer asks for effort "max", but its runtime lite accepts no effort setting.'
    )


@pytest.mark.usefixtures("limited_runtime")
def test_a_role_asking_for_tool_access_its_runtime_doesnt_take_is_refused_listing_it() -> None:
    assert refusal(on_lite("coder")) == (
        'roles.coder asks for workspace_level "shell", but its runtime lite accepts only'
        ' workspace_level "read".'
    )


@pytest.mark.usefixtures("limited_runtime")
def test_a_conversational_role_on_a_runtime_that_cant_resume_is_refused() -> None:
    assert refusal(on_lite("planner")) == (
        "roles.planner asks for conversation = true, but its runtime lite doesn't support resume."
    )


@pytest.mark.usefixtures("limited_runtime")
def test_the_user_configs_effort_for_every_role_is_held_to_each_roles_runtime() -> None:
    every = load_user_roles({"roles": {"effort": "low"}}, USER, BUILT_IN_ROLES)
    assert refusal(on_lite("reviewer"), every) == (
        'roles.reviewer asks for effort "low", but its runtime lite accepts no effort setting.'
    )


@pytest.mark.usefixtures("limited_runtime")
def test_each_role_asking_beyond_its_runtime_is_named_on_a_line_of_its_own() -> None:
    data: dict[str, object] = {
        "roles": {"planner": {"runtime": LIMITED_RUNTIME}, "coder": {"runtime": LIMITED_RUNTIME}}
    }
    assert [line.split(" asks")[0] for line in refusal(data).splitlines()] == [
        "roles.planner",
        "roles.coder",
    ]


@pytest.mark.usefixtures("limited_runtime")
def test_a_role_on_a_runtime_without_usage_loads() -> None:
    config = load_config(on_lite("reviewer"), BUILT_IN_ROLES, rules=KNOWN_RULES)
    assert config.roles["reviewer"].runtime == LIMITED_RUNTIME


@pytest.mark.usefixtures("limited_runtime")
def test_a_disabled_role_asking_beyond_its_runtime_loads() -> None:
    data = on_lite("coder", effort="max", enabled=False)
    config = load_config(data, BUILT_IN_ROLES, rules=KNOWN_RULES)
    assert not config.roles["coder"].enabled


def test_on_claude_every_valid_configuration_loads_as_it_did() -> None:
    data = {
        "roles": {
            "planner": {"effort": "low", "tools": {"workspace": "none", "web": False}},
            "coder": {"effort": "max", "tools": {"workspace": "write"}},
            "reviewer": {
                "effort": "xhigh",
                "tools": {"workspace": "shell"},
                "workspace": "snapshot",
            },
        }
    }
    claude = RuntimeRules({CLAUDE: EVERYTHING}, {CLAUDE: CLAUDE_MODELS})
    assert (
        load_config(data, BUILT_IN_ROLES, rules=claude).roles
        == load_config(data, BUILT_IN_ROLES).roles
    )
    assert load_config({}, BUILT_IN_ROLES, rules=claude).roles == BUILT_IN_ROLES


CLAUDES_ALIASES = (
    "the runtime claude takes the aliases fable, opus, sonnet, haiku or a full id starting with"
    ' "claude-"'
)


def test_a_roles_model_its_runtime_doesnt_take_is_refused_listing_the_aliases() -> None:
    data: dict[str, object] = {"roles": {"reviewer": {"model": "sonet"}}}
    assert refusal(data) == f'roles.reviewer.model = "sonet": {CLAUDES_ALIASES}.'


def test_a_roles_full_model_id_loads_as_it_is() -> None:
    data = {"roles": {"reviewer": {"model": "claude-sonnet-5-5"}}}
    config = load_config(data, BUILT_IN_ROLES, rules=KNOWN_RULES)
    assert config.roles["reviewer"].model == "claude-sonnet-5-5"


def test_the_user_configs_model_for_every_role_is_refused_once_as_written() -> None:
    every = load_user_roles({"roles": {"model": "sonet"}}, USER, BUILT_IN_ROLES)
    assert refusal({"roles": {"coder": {"model": "opus"}}}, every).splitlines() == [
        f'roles.model = "sonet": {CLAUDES_ALIASES}.'
    ]


def test_a_config_has_the_models_each_runtime_takes() -> None:
    assert load_config({}, BUILT_IN_ROLES, rules=KNOWN_RULES).models == {CLAUDE: CLAUDE_MODELS}
    assert load_config({}, BUILT_IN_ROLES).models == {}


GITHUB_PROJECT = """\
[mcp.github]
command = ["github-mcp-server", "stdio"]
env = { GITHUB_TOKEN = "$GITHUB_TOKEN" }

[mcp.semgrep]
url = "http://127.0.0.1:3010/mcp"

[roles.coder.tools]
mcp = [{ server = "github", tools = ["get_issue"] }]
"""
PROJECT_PATH = "/src/app/.orbit/config.toml"


def with_servers(project: str, user: str = "") -> LayeredConfig:
    user_roles = load_user_roles(tomllib.loads(user), USER, BUILT_IN_ROLES)
    return load_layered(tomllib.loads(project), Package(BUILT_IN_ROLES), user_roles, PROJECT_PATH)


def test_a_projects_mcp_servers_and_a_roles_use_of_them_load() -> None:
    layered = with_servers(GITHUB_PROJECT)
    github = layered.config.mcp["github"]
    assert github.command == ("github-mcp-server", "stdio")
    assert github.env == {"GITHUB_TOKEN": "$GITHUB_TOKEN"}
    assert layered.config.roles["coder"].tools.mcp == (
        ServerGrant(server="github", tools=("get_issue",)),
    )
    assert layered.server_layers["github"]["command"] == Layer("project", PROJECT_PATH)
    assert layered.role_layers["coder"]["tools.mcp"] == Layer("project", PROJECT_PATH)


def test_a_role_without_mcp_servers_is_as_it_was() -> None:
    config = with_servers(GITHUB_PROJECT).config
    assert config.roles["reviewer"] == BUILT_IN_ROLES["reviewer"]
    assert load_config({}, BUILT_IN_ROLES).mcp == {}


def test_a_role_naming_a_server_alone_may_use_all_its_tools() -> None:
    project = GITHUB_PROJECT.replace(
        '[{ server = "github", tools = ["get_issue"] }]', '["semgrep"]'
    )
    assert with_servers(project).config.roles["coder"].tools.mcp == (ServerGrant(server="semgrep"),)


@pytest.mark.parametrize(
    ("mcp", "message"),
    [
        ('["nope"]', "roles.coder.tools.mcp: nope isn't a declared MCP server"),
        ('["github", "github"]', "roles.coder.tools.mcp: Value error, github is listed more"),
        ('[{ server = "github", tools = [] }]', "roles.coder.tools.mcp.1.tools: Value error"),
    ],
)
def test_a_roles_wrong_mcp_servers_are_refused_naming_the_role(mcp: str, message: str) -> None:
    project = GITHUB_PROJECT.replace('[{ server = "github", tools = ["get_issue"] }]', mcp)
    with pytest.raises(ConfigError) as raised:
        with_servers(project)
    assert str(raised.value).startswith(message)


def test_approving_a_tool_the_only_role_allowing_its_server_doesnt_list_is_refused() -> None:
    project = GITHUB_PROJECT.replace("[mcp.semgrep]", 'approve = ["create_issue"]\n\n[mcp.semgrep]')
    with pytest.raises(ConfigError, match=r"^mcp\.github\.approve: create_issue isn't"):
        with_servers(project)


def test_the_users_command_replaces_the_projects_from_the_user_layer() -> None:
    user = '[mcp.github]\ncommand = ["/opt/bin/github-mcp", "stdio"]'
    layered = with_servers(GITHUB_PROJECT, user)
    assert layered.config.mcp["github"].command == ("/opt/bin/github-mcp", "stdio")
    assert layered.server_layers["github"]["command"] == USER
    assert layered.server_layers["github"]["env"] == Layer("project", PROJECT_PATH)


def test_the_users_command_over_a_project_url_with_headers_loads_without_them() -> None:
    headers = 'headers = { Authorization = "Bearer ${SEMGREP_TOKEN}" }'
    project = GITHUB_PROJECT.replace("[roles.coder.tools]", f"{headers}\n\n[roles.coder.tools]")
    layered = with_servers(project, '[mcp.semgrep]\ncommand = ["semgrep", "mcp"]')
    semgrep = layered.config.mcp["semgrep"]
    assert (semgrep.command, semgrep.url, semgrep.headers) == (("semgrep", "mcp"), None, {})
    assert layered.server_layers["semgrep"]["headers"] == USER


def test_the_users_headers_over_a_command_are_its_fault() -> None:
    with pytest.raises(UserConfigError) as raised:
        with_servers(GITHUB_PROJECT, '[mcp.github]\nheaders = { A = "1" }')
    assert str(raised.value) == "mcp.github.headers: headers go with a url, not a command"


def test_a_projects_headers_with_a_command_are_its_fault() -> None:
    project = GITHUB_PROJECT.replace(
        '"$GITHUB_TOKEN" }', '"$GITHUB_TOKEN" }\nheaders = { A = "1" }'
    )
    with pytest.raises(ConfigError) as raised:
        with_servers(project)
    assert not isinstance(raised.value, UserConfigError)
    assert str(raised.value).startswith("mcp.github: headers go with a url, not a command")


def test_a_project_server_at_a_plain_http_url_elsewhere_fails_to_load() -> None:
    project = GITHUB_PROJECT.replace("http://127.0.0.1:3010/mcp", "http://example.com/mcp")
    with pytest.raises(ConfigError) as raised:
        with_servers(project)
    assert str(raised.value).startswith(
        "mcp.semgrep: url must use https unless it's on this machine."
    )


def test_a_project_server_at_a_plain_http_url_on_this_machine_loads() -> None:
    assert with_servers(GITHUB_PROJECT).config.mcp["semgrep"].url == "http://127.0.0.1:3010/mcp"


def test_the_user_config_adding_a_server_is_its_fault() -> None:
    with pytest.raises(UserConfigError) as raised:
        with_servers(GITHUB_PROJECT, '[mcp.other]\ncommand = ["other-mcp"]')
    assert str(raised.value) == (
        "mcp.other: the user config can't add servers; declare it in .orbit/config.toml."
    )


def test_a_personal_role_naming_a_server_the_project_lacks_is_the_user_configs_fault() -> None:
    user = '[roles.helper]\ninstructions = "Help."\nlane = "helper"\nworkspace = "snapshot"\n'
    user += 'merge = false\nverify = false\n\n[roles.helper.tools]\nmcp = ["jira"]'
    with pytest.raises(UserConfigError, match=r"^roles\.helper\.tools\.mcp: jira isn't"):
        with_servers(GITHUB_PROJECT, user)


def test_a_roles_tools_table_loads() -> None:
    toml = '[roles.coder.tools]\norbit = ["get_task", "complete_task"]\nweb = false'
    tools = load_config(tomllib.loads(toml), BUILT_IN_ROLES).roles["coder"].tools
    assert tools == RoleTools(orbit=("get_task", "complete_task"), workspace="shell", web=False)


def test_a_project_setting_only_a_roles_workspace_keeps_its_orbit_tools_and_web() -> None:
    toml = '[roles.reviewer.tools]\nworkspace = "none"'
    layered = load_layered(tomllib.loads(toml), Package(BUILT_IN_ROLES))
    reviewer, shipped = layered.config.roles["reviewer"], BUILT_IN_ROLES["reviewer"]
    assert reviewer.tools == shipped.tools.model_copy(update={"workspace": "none"})
    assert reviewer.settings == Settings(workspace_level="none", web=True)
    layers = layered.role_layers["reviewer"]
    assert (layers["tools.orbit"], layers["tools.web"]) == (PACKAGE, PACKAGE)
    assert layers["tools.workspace"] == Layer("project")


def test_a_project_file_setting_a_roles_tool_access_is_refused_showing_the_new_form() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config(tomllib.loads('[roles.coder]\ntool_access = "full"'), BUILT_IN_ROLES)
    assert str(raised.value) == (
        "roles.coder.tool_access is gone; write [roles.coder.tools]"
        ' workspace = "shell", web = true.'
    )


def test_a_project_file_setting_a_roles_tools_as_a_list_is_refused_showing_the_table() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config(tomllib.loads('[roles.coder]\ntools = ["get_task"]'), BUILT_IN_ROLES)
    assert str(raised.value) == (
        'roles.coder.tools is now a table; write [roles.coder.tools] orbit = ["get_task"].'
    )


def test_a_project_files_old_tools_are_refused_ahead_of_its_other_problems() -> None:
    data = {"fix_attempts": 0, "roles": {"reviewer": {"tool_access": "off"}, "coder": "x"}}
    with pytest.raises(ConfigError) as raised:
        load_config(data, BUILT_IN_ROLES)
    assert str(raised.value).splitlines() == [
        'roles.reviewer.tool_access is gone; write [roles.reviewer.tools] workspace = "none",'
        " web = false."
    ]


def test_a_project_role_that_isnt_a_table_keeps_its_error() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": {"coder": "harness"}}, BUILT_IN_ROLES)
    assert str(raised.value).startswith("roles.coder: Input should be a valid dictionary")


def test_a_roles_tools_naming_read_skill_are_refused() -> None:
    toml = '[roles.coder.tools]\norbit = ["get_task", "complete_task", "read_skill"]'
    message = "read_skill comes with every role; leave it out of tools."
    with pytest.raises(
        ConfigError, match=f"^roles\\.coder\\.tools\\.orbit: .*{re.escape(message)}"
    ):
        load_config(tomllib.loads(toml), BUILT_IN_ROLES)


def test_a_roles_tools_naming_the_removed_propose_checks_are_refused_as_unknown() -> None:
    toml = '[roles.coder.tools]\norbit = ["get_task", "propose_checks"]'
    with pytest.raises(
        ConfigError, match=r"^roles\.coder\.tools\.orbit: .*unknown tools \['propose_checks'\]"
    ):
        load_config(tomllib.loads(toml), BUILT_IN_ROLES)


def test_a_conversational_role_without_propose_task_or_get_task_loads() -> None:
    role = load_config(talker(tools={"orbit": ["report_progress"]}), BUILT_IN_ROLES).roles["x"]
    assert role.tools.orbit == ("report_progress",)


def test_a_conversational_role_with_only_get_task_is_refused() -> None:
    with pytest.raises(ConfigError, match="get_task left out"):
        load_config(talker(tools={"orbit": ["get_task"]}), BUILT_IN_ROLES)


def test_consultation_fields_default_to_none_and_six() -> None:
    role = load_config(custom(), BUILT_IN_ROLES).roles["x"]
    assert (role.consults, role.consult_limit_per_hour) == ((), 6)


def test_a_roles_skills_default_to_none() -> None:
    assert load_config(custom(), BUILT_IN_ROLES).roles["x"].skills == ()


def test_a_roles_skills_are_taken_in_order() -> None:
    role = load_config(custom(skills=["security", "code-style"]), BUILT_IN_ROLES).roles["x"]
    assert role.skills == ("security", "code-style")


def test_a_negative_consult_limit_is_refused() -> None:
    with pytest.raises(ConfigError, match=r"^roles\.x\."):
        load_config(custom(consult_limit_per_hour=-1), BUILT_IN_ROLES)


def test_a_project_file_setting_a_roles_copy_ttl_is_refused_as_removed() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config(custom(copy_ttl_hours=12), BUILT_IN_ROLES)
    assert str(raised.value) == (
        "roles.x.copy_ttl_hours was removed: a role's copy is dropped as its conversation ends;"
        " delete this setting from your config.toml."
    )


def test_a_project_files_old_tools_and_removed_fields_are_each_named() -> None:
    roles = {"coder": {"tool_access": "off", "copy_ttl_hours": 1}}
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": roles}, BUILT_IN_ROLES)
    assert [line.split(" ")[0] for line in str(raised.value).splitlines()] == [
        "roles.coder.tool_access",
        "roles.coder.copy_ttl_hours",
    ]


def test_a_conversational_role_may_consult_the_planner() -> None:
    role = load_config(talker(consults=["planner"]), BUILT_IN_ROLES).roles["x"]
    assert role.consults == ("planner",)


def test_consults_on_a_task_role_is_refused() -> None:
    roles = {"coder": {"consults": ["planner"]}}
    with pytest.raises(ConfigError, match=r"^roles\.coder: consults needs conversation = true$"):
        load_config({"roles": roles}, BUILT_IN_ROLES)


def test_consulting_anything_but_another_conversational_role_is_refused() -> None:
    with pytest.raises(ConfigError, match=r"'x'.*'coder'"):
        load_config(talker(consults=["coder"]), BUILT_IN_ROLES)


def test_an_unknown_role_a_project_role_consults_is_dropped_with_a_warning() -> None:
    config = load_config(talker(consults=["made-up", "planner"]), BUILT_IN_ROLES)
    assert config.roles["x"].consults == ("planner",)
    assert config.skipped == (skipped('"made-up" in roles.x.consults'),)


def test_a_project_role_consulting_only_unknown_roles_consults_none() -> None:
    config = load_config(talker(consults=["made-up"]), BUILT_IN_ROLES)
    assert config.roles["x"].consults == ()
    assert "consult" not in config.roles["x"].granted_tools
    assert config.skipped == (skipped('"made-up" in roles.x.consults'),)


def test_a_project_table_of_orbits_role_drops_an_unknown_role_it_consults() -> None:
    config = load_config({"roles": {"planner": {"consults": ["made-up"]}}}, BUILT_IN_ROLES)
    assert config.roles["planner"].consults == ()
    assert config.skipped == (skipped('"made-up" in roles.planner.consults'),)


def test_a_project_role_may_consult_a_personal_role() -> None:
    helper = cast(dict[str, object], talker(lane="help")["roles"])["x"]
    data = talker(consults=["helper"])
    config = load_config(data, BUILT_IN_ROLES, personal(helper=helper))
    assert config.roles["x"].consults == ("helper",)
    assert config.skipped == ()


def test_a_project_role_may_not_consult_a_skipped_role() -> None:
    data = talker(consults=["made-up"])
    roles = cast(dict[str, object], data["roles"])
    config = load_config({"roles": {**roles, "made-up": {"model": "opus"}}}, BUILT_IN_ROLES)
    assert config.roles["x"].consults == ()
    assert config.skipped == (
        skipped("roles.made-up"),
        skipped('"made-up" in roles.x.consults'),
    )


def test_a_role_consulting_itself_is_refused_once_without_a_cycle() -> None:
    with pytest.raises(ConfigError) as error:
        load_config(talker(consults=["x"]), BUILT_IN_ROLES)
    assert str(error.value) == (
        "roles: the role 'x' can't consult 'x', which isn't another conversational role"
    )


def with_planner(data: dict[str, object], **fields: object) -> dict[str, object]:
    roles = cast(dict[str, object], data["roles"])
    return {"roles": {**roles, "planner": fields}}


def test_disabling_the_experimenter_takes_it_out_of_the_planners_consults() -> None:
    config = load_config({"roles": {"experimenter": {"enabled": False}}}, BUILT_IN_ROLES)
    planner = config.roles["planner"]
    assert planner.enabled and planner.consults == ()
    assert "propose_task" in planner.granted_tools
    assert "consult" not in planner.granted_tools


def test_disabling_the_planner_and_experimenter_loads() -> None:
    disabled = {"enabled": False}
    data = {"roles": {"planner": disabled, "experimenter": disabled}}
    config = load_config(data, BUILT_IN_ROLES)
    assert not config.roles["planner"].enabled
    assert not config.roles["experimenter"].enabled


def test_a_role_consults_only_the_enabled_roles_it_names() -> None:
    data = with_planner(talker(consults=["planner", "experimenter"]), enabled=False)
    config = load_config(data, BUILT_IN_ROLES)
    assert config.roles["x"].consults == ("experimenter",)


def test_a_disabled_roles_consults_are_not_checked() -> None:
    data = talker(consults=["nobody"], enabled=False)
    assert not load_config(data, BUILT_IN_ROLES).roles["x"].enabled


def test_a_role_consulting_a_disabled_task_role_loads_without_it() -> None:
    data = talker(consults=["coder", "planner"])
    roles = cast(dict[str, object], data["roles"])
    roles["coder"] = {"enabled": False}
    assert load_config(data, BUILT_IN_ROLES).roles["x"].consults == ("planner",)


def test_a_personal_role_consulting_a_disabled_task_role_loads() -> None:
    table = cast(dict[str, object], talker(consults=["coder"])["roles"])["x"]
    data = {"roles": {"coder": {"enabled": False}}}
    assert load_config(data, BUILT_IN_ROLES, personal(x=table)).roles["x"].consults == ()


def test_layered_roles_leave_a_disabled_role_out_of_consults() -> None:
    layered = load_layered({"roles": {"experimenter": {"enabled": False}}}, Package(BUILT_IN_ROLES))
    assert layered.config.roles["planner"].consults == ()


def test_roles_consulting_each_other_are_refused_naming_the_cycle() -> None:
    data = with_planner(talker(consults=["planner"]), consults=["x"])
    with pytest.raises(ConfigError, match=r"consults cycle.*'planner' -> 'x' -> 'planner'"):
        load_config(data, BUILT_IN_ROLES)


def test_a_longer_consults_cycle_is_refused_naming_every_role() -> None:
    data = talker(consults=["y"])
    roles = cast(dict[str, dict[str, object]], data["roles"])
    roles["y"] = {**roles["x"], "consults": ["z"]}
    roles["z"] = {**roles["x"], "consults": ["x"]}
    with pytest.raises(ConfigError, match=r"consults cycle: 'x' -> 'y' -> 'z' -> 'x'"):
        load_config(data, BUILT_IN_ROLES)


def test_a_personal_role_consulting_no_role_is_a_personal_role_error() -> None:
    table = cast(dict[str, object], talker(consults=["nobody"])["roles"])["x"]
    with pytest.raises(PersonalRoleError, match=r"'x'.*'nobody'"):
        load_config({}, BUILT_IN_ROLES, personal(x=table))


def test_a_project_role_consulting_a_task_role_isnt_blamed_on_the_user_config() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config(talker(consults=["coder"]), BUILT_IN_ROLES)
    assert not isinstance(raised.value, PersonalRoleError)


def test_the_consults_clash_doesnt_ask_for_an_enabled_role() -> None:
    table = cast(dict[str, object], talker(consults=["nobody"])["roles"])["x"]
    with pytest.raises(PersonalRoleError) as raised:
        load_config({}, BUILT_IN_ROLES, personal(x=table))
    assert "enabled" not in str(raised.value)


def skipped(key: str) -> str:
    return (
        f".orbit/config.toml: Orbit doesn't know {key}, so it's skipped. Check the spelling, or"
        " update Orbit if a newer version added it."
    )


def load_shipped(toml: str) -> OrbitConfig:
    package = Package(BUILT_IN_ROLES, read_built_in_triggers())
    return load_layered(tomllib.loads(toml), package).config


STEP = '[[verification.steps]]\nname = "lint"\ncommand = ["ruff"]\n'
GITHUB = '[mcp.github]\ncommand = ["github-mcp-server"]\n'


@pytest.mark.parametrize(
    ("toml", "key", "applied"),
    [
        ("fix_attempts = 2\nnew_setting = 1", "new_setting", lambda c: c.fix_attempts == 2),
        (
            '[verification]\nnew_setting = 1\nsteps = [{ name = "lint", command = ["ruff"] }]',
            "verification.new_setting",
            lambda c: c.verification.steps[0].name == "lint",
        ),
        (
            f'{STEP}\n[[verification.steps]]\nname = "tests"\ncommand = ["pytest"]\nrun = "x"',
            "verification.steps.2.run",
            lambda c: c.verification.steps[1].command == ("pytest",),
        ),
        (
            '[[verification.test_paths]]\npaths = ["tests/**"]\ncommand = ["pytest"]\nonly = 1',
            "verification.test_paths.1.only",
            lambda c: c.verification.test_paths[0].command == ("pytest",),
        ),
        (
            f'{STEP}set = "bench"\n\n[verification.sets.bench]\nholds_merges = true\nevery = 1',
            "verification.sets.bench.every",
            lambda c: c.verification.sets["bench"].holds_merges,
        ),
        (
            '[setup]\ncommand = ["uv", "sync"]\nrun = "x"',
            "setup.run",
            lambda c: c.setup is not None and c.setup.command == ("uv", "sync"),
        ),
        (
            '[habitat]\ntarget = "dev"\nfoo = 1',
            "habitat.foo",
            lambda c: c.habitat is not None and c.habitat.target == "dev",
        ),
        (
            '[spec]\nfolder = "proofs"\nsurprise = 1',
            "spec.surprise",
            lambda c: c.spec.folder == "proofs",
        ),
        (
            '[[skills]]\npaths = ["src"]\nuse = ["python"]\npath = "src"',
            "skills.1.path",
            lambda c: c.skills == (SkillMapping(paths=("src",), use=("python",)),),
        ),
        (
            '[roles.coder]\nmodel = "sonnet"\ncolour = "red"',
            "roles.coder.colour",
            lambda c: c.roles["coder"].model == "sonnet",
        ),
        (
            '[roles.coder.tools]\nweb = false\ntols = ["x"]',
            "roles.coder.tools.tols",
            lambda c: not c.roles["coder"].tools.web,
        ),
        (
            "[triggers.super-review]\nevery = 4\ncolour = 1",
            "triggers.super-review.colour",
            lambda c: c.triggers["super-review"].every == 4,
        ),
    ],
)
def test_an_unknown_key_in_any_table_is_skipped_with_a_warning_and_the_rest_applies(
    toml: str, key: str, applied: Callable[[OrbitConfig], bool]
) -> None:
    config = load_shipped(toml)
    assert config.skipped == (skipped(key),)
    assert applied(config)


def held(key: str, server: str) -> str:
    return f"{skipped(key)} Every call to {server} waits for your approval until this is fixed."


SEMGREP = '[mcp.semgrep]\nurl = "http://127.0.0.1:3010/mcp"\napprove = ["scan"]\n'


def test_a_misspelled_approve_holds_every_call_to_its_server() -> None:
    config = load_shipped(f'{GITHUB}aprove = ["create_issue"]\n')
    assert config.mcp["github"].approve is True
    assert config.skipped == (held("mcp.github.aprove", "github"),)


def test_an_unknown_key_beside_approve_false_holds_every_call() -> None:
    config = load_shipped(f'{GITHUB}approve = false\ncolour = "red"\n')
    assert config.mcp["github"].approve is True
    assert config.mcp["github"].command == ("github-mcp-server",)
    assert config.skipped == (held("mcp.github.colour", "github"),)


def test_each_skipped_key_of_a_held_server_carries_the_held_sentence() -> None:
    config = load_shipped(f'{GITHUB}colour = "red"\nshape = 1\n')
    assert config.skipped == (
        held("mcp.github.colour", "github"),
        held("mcp.github.shape", "github"),
    )


def test_a_misspelled_key_in_a_roles_grant_holds_every_call_to_the_server() -> None:
    grant = '[roles.coder.tools]\nmcp = ["semgrep", { server = "github", tols = ["get_issue"] }]'
    config = load_shipped(f"{GITHUB}\n{SEMGREP}\n{grant}")
    assert config.mcp["github"].approve is True
    assert config.roles["coder"].tools.mcp[1] == ServerGrant(server="github")
    assert config.skipped == (held("roles.coder.tools.mcp.2.tols", "github"),)


def test_a_server_no_skipped_key_concerns_keeps_its_approve() -> None:
    grant = '[roles.coder.tools]\nmcp = ["semgrep", "github"]'
    config = load_shipped(f'{GITHUB}colour = "red"\n\n{SEMGREP}\n{grant}')
    assert config.mcp["github"].approve is True
    assert config.mcp["semgrep"].approve == ("scan",)


def test_an_unknown_key_outside_the_servers_and_grants_holds_no_server() -> None:
    grant = '[roles.coder.tools]\nmcp = ["github"]\ntols = 1'
    config = load_shipped(f"colour = 1\n{GITHUB}approve = false\n\n{grant}")
    assert config.mcp["github"].approve is False
    assert config.skipped == (skipped("roles.coder.tools.tols"), skipped("colour"))


def test_a_grant_of_an_undeclared_server_with_an_unknown_key_is_refused_as_before() -> None:
    grant = '[roles.coder.tools]\nmcp = [{ server = "nope", tols = ["x"] }]'
    with pytest.raises(ConfigError, match=r"^roles\.coder\.tools\.mcp: nope isn't a declared"):
        load_shipped(grant)


def test_an_unknown_key_beside_a_bad_value_is_refused_for_the_bad_value() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"fix_attempts": 0, "colour": "red"}, BUILT_IN_ROLES)
    assert str(raised.value) == (
        f"fix_attempts: Input should be greater than or equal to 1\n{skipped('colour')}"
    )


def test_runtimes_in_the_project_file_are_skipped_and_never_applied() -> None:
    toml = '[runtimes.claude]\nmodels = ["made-up"]\n\n[roles.coder]\nmodel = "opus"'
    config = load_config(tomllib.loads(toml), BUILT_IN_ROLES, rules=KNOWN_RULES)
    assert config.skipped == (skipped("runtimes"),)
    assert config.models == {CLAUDE: CLAUDE_MODELS}


def test_models_in_the_project_file_are_skipped_with_a_warning() -> None:
    config = load_config(tomllib.loads('[models.local]\nmodel = "qwen"'), BUILT_IN_ROLES)
    assert config.skipped == (skipped("models"),)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (
            {"colour": 1, "roles": {"configurator": {"model": "opus"}}},
            "roles.configurator was removed: set up verification with the planner.",
        ),
        (
            {"colour": 1, "roles": {"reviewer": {"tool_access": "off", "colour": 1}}},
            "roles.reviewer.tool_access is gone",
        ),
    ],
)
def test_removed_settings_are_refused_ahead_of_skipping(
    data: dict[str, object], message: str
) -> None:
    with pytest.raises(ConfigError, match=f"^{re.escape(message)}"):
        load_config(data, BUILT_IN_ROLES)


def test_a_retired_role_is_refused_ahead_of_skipping() -> None:
    retired = next(iter(RETIRED_ROLES))
    with pytest.raises(ConfigError) as raised:
        load_config({"colour": 1, "roles": {retired: {}}}, BUILT_IN_ROLES)
    assert str(raised.value) == RETIRED_ROLES[retired]


def test_two_unknown_keys_give_two_warnings_in_the_order_found() -> None:
    config = load_config({"colour": 1, "spec": {"surprise": 1}, "shape": 2}, BUILT_IN_ROLES)
    assert config.skipped == (skipped("spec.surprise"), skipped("colour"), skipped("shape"))


def test_a_file_of_known_settings_skips_nothing() -> None:
    assert load_config({"fix_attempts": 2}, BUILT_IN_ROLES).skipped == ()


@pytest.mark.parametrize("key", ["personal", "notices", "notes", "skipped"])
def test_a_project_file_cant_mark_roles_personal_or_add_notes(key: str) -> None:
    config = load_config({key: ["coder"]}, BUILT_IN_ROLES)
    assert config.personal == frozenset()
    assert config.notes == ()
    assert config.skipped == (skipped(key),)


def test_the_notes_are_the_replaced_roles_then_the_unrun_sets_apart_from_the_skip_warnings() -> (
    None
):
    data = {
        "colour": 1,
        "roles": {"x": {"instructions": "Do it."}},
        "verification": {"steps": [{"name": "C", "command": ["c"], "set": "slow"}]},
    }
    config = load_config(data, BUILT_IN_ROLES, personal(x=HELPER))
    assert config.skipped == (skipped("colour"),)
    assert config.notes == (
        "The project's role x replaces your personal role of that name.",
        "The set slow has no trigger, so it never runs.",
    )


def test_a_project_role_that_isnt_a_table_is_refused_after_skipping() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"colour": 1, "roles": "coder"}, BUILT_IN_ROLES)
    assert str(raised.value) == f"roles: Input should be a valid dictionary\n{skipped('colour')}"


def test_an_unknown_key_in_a_personal_role_is_refused_as_before() -> None:
    with pytest.raises(ConfigError) as raised:
        personal(helper={"instructions": "Help.", "colour": "red"})
    assert str(raised.value) == "roles.helper.colour: Extra inputs are not permitted"


def test_a_refused_file_names_the_keys_it_skipped() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"skills": [{"pathz": ["src"], "use": ["python"]}]}, BUILT_IN_ROLES)
    assert str(raised.value) == f"skills.1.paths: Field required\n{skipped('skills.1.pathz')}"


@pytest.mark.parametrize(
    ("toml", "key"),
    [
        (
            '[[verification.steps]]\nname = "tests"\ncomand = ["pytest"]',
            "verification.steps.1.comand",
        ),
        ('[setup]\ncomand = ["uv", "sync"]', "setup.comand"),
        ('colour = 1\n[roles.coder]\nconsults = ["planner"]', "colour"),
    ],
)
def test_each_refusal_after_skipping_names_the_skipped_key(toml: str, key: str) -> None:
    with pytest.raises(ConfigError) as raised:
        load_shipped(toml)
    assert str(raised.value).endswith(f"\n{skipped(key)}")


def test_an_unknown_role_table_without_instructions_is_skipped_with_a_warning() -> None:
    config = load_shipped('[roles.made-up]\nmodel = "opus"')
    assert "made-up" not in config.roles
    assert config.skipped == (skipped("roles.made-up"),)


def test_an_unknown_role_table_with_instructions_is_the_projects_own() -> None:
    config = load_shipped('[roles.made-up]\nmodel = "opus"\ninstructions = "Do it."')
    assert config.roles["made-up"].model == "opus"
    assert config.skipped == ()


def test_a_skipped_role_tables_unknown_key_gives_no_warning_and_holds_no_server() -> None:
    grant = '[roles.made-up.tools]\nmcp = [{ server = "github", tols = ["get_issue"] }]'
    config = load_shipped(f"{GITHUB}approve = false\n\n[roles.made-up]\ncolour = 1\n{grant}")
    assert config.skipped == (skipped("roles.made-up"),)
    assert config.mcp["github"].approve is False


def test_a_table_of_orbits_role_without_instructions_is_never_skipped() -> None:
    config = load_shipped('[roles.coder]\nmodel = "opus"')
    assert config.roles["coder"].model == "opus"
    assert config.skipped == ()


def test_a_project_table_of_a_personal_role_without_instructions_is_refused_not_skipped() -> None:
    with pytest.raises(ConfigError, match=r"^roles\.x\.instructions: Field required$"):
        load_config({"roles": {"x": {"model": "opus"}}}, BUILT_IN_ROLES, personal(x=HELPER))


def test_a_bad_value_in_a_projects_own_role_is_still_refused() -> None:
    with pytest.raises(ConfigError, match=r"^roles\.made-up\.lane: "):
        load_config({"roles": {"made-up": {"instructions": "Go.", "lane": 1}}}, BUILT_IN_ROLES)


def test_a_retired_role_without_instructions_is_refused_not_skipped() -> None:
    retired = next(iter(RETIRED_ROLES))
    with pytest.raises(ConfigError) as raised:
        load_config({"roles": {retired: {"model": "opus"}}}, BUILT_IN_ROLES)
    assert str(raised.value) == RETIRED_ROLES[retired]


def test_the_warnings_are_the_skipped_tables_then_the_keys_then_the_role_names() -> None:
    data = talker(consults=["nobody"])
    roles = cast(dict[str, object], data["roles"])
    config = load_config(
        {"colour": 1, "roles": {**roles, "made-up": {"model": "opus"}}}, BUILT_IN_ROLES
    )
    assert config.skipped == (
        skipped("roles.made-up"),
        skipped("colour"),
        skipped('"nobody" in roles.x.consults'),
    )


def test_a_refused_file_names_every_skipped_key_in_order() -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"colour": 1, "fix_attempts": 0, "shape": 2}, BUILT_IN_ROLES)
    assert str(raised.value).splitlines()[1:] == [skipped("colour"), skipped("shape")]


def test_a_personal_role_refusal_beside_a_skipped_key_is_unchanged() -> None:
    helper = {"instructions": "You help.", "lane": "helper"}
    with pytest.raises(PersonalRoleError) as raised:
        load_config({"colour": 1}, BUILT_IN_ROLES, personal(helper=helper))
    assert "Orbit doesn't know" not in str(raised.value)


def test_a_users_server_refusal_beside_a_skipped_key_is_unchanged() -> None:
    with pytest.raises(UserConfigError) as raised:
        with_servers(f"colour = 1\n{GITHUB_PROJECT}", '[mcp.github]\nheaders = { A = "1" }')
    assert str(raised.value) == "mcp.github.headers: headers go with a url, not a command"


@settings(database=None, max_examples=50)
@given(_TOML_DOCUMENTS)
def test_any_toml_document_loads_as_a_config_or_raises_a_config_error(
    data: dict[str, Any],
) -> None:
    try:
        layered = load_layered(data, Package(BUILT_IN_ROLES, BUILT_IN_TRIGGERS))
    except ConfigError:
        return
    assert isinstance(layered.config, OrbitConfig)
