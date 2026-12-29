import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from orbit.agent.domain.checks import Setup, TestPathEntry, VerificationConfig, VerificationSet
from orbit.agent.domain.config import LIMIT_KEYS, OrbitConfig, SpecConfig, load_config
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.mcp_servers import McpServer
from orbit.agent.domain.roles import ROLE_TABLES, Role, RoleTools, ServerGrant
from orbit.agent.domain.skills import SkillMapping
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.built_in_roles import read_built_in_roles, read_instruction_files
from orbit.agent.external.built_in_triggers import read_built_in_triggers, read_template_files
from orbit.agent.external.toml_comments import (
    choose_output_path,
    comment_out,
    describe_fields,
    describe_values,
    render_example_table,
    render_sections,
    render_setting_line,
    write_rendered,
)
from orbit.protocol import PLANNER

REFERENCE_PATH = Path("src/orbit/agent/external/reference/config.toml")

REFERENCE_WIDTH = 100

HEADER = (
    "orbit's project configuration, every setting commented out at its default.",
    "Uncomment the settings you change; the others keep their defaults.",
)

EXAMPLE_SET = "mutation"
EXAMPLE_STEP = VerificationStep("Mutation tests", ("uv", "run", "mutmut", "run"), set=EXAMPLE_SET)
EXAMPLE_NARROWING_STEP = VerificationStep(
    "Unit tests", ("uv", "run", "pytest"), paths=("src/**", "tests/**"), narrows=True
)
EXAMPLE_NARROWING_DESCRIPTION = (
    "A task check that runs only what the changes affect in a coder's run_check."
)
EXAMPLE_SET_FIELDS = VerificationSet(holds_merges=True, hidden=False, background=False)
EXAMPLE_TEST_PATHS_DESCRIPTION = (
    "Test files and the command running new ones, to check they fail before a fix."
)
EXAMPLE_TEST_PATHS = TestPathEntry(
    paths=("tests/**/test_*.py",), command=("uv", "run", "pytest", "-q")
)
EXAMPLE_SETUP = Setup(command=("uv", "sync"), watch=("uv.lock",))
EXAMPLE_HABITAT = HabitatConfig(
    dockerfile="deploy/Containerfile",
    target="toolchain",
    inputs=("tools/setup-worktree.sh",),
    allowed_hosts=("cdn.playwright.dev",),
    test_podman=False,
    check_tmp_mb=1024,
)
EXAMPLE_SPEC = SpecConfig(folder="orbit-spec")
EXAMPLE_ROLE = "license-reviewer"
EXAMPLE_ROLE_FIELDS = Role(
    instructions="roles/license-reviewer.md",
    verify=False,
    lane="licenses",
    workspace="snapshot",
    merge=False,
)
EXAMPLE_SKILLS = SkillMapping(paths=("src",), use=("application", "python"))
EXAMPLE_COMMAND_SERVER = McpServer(
    command=("github-mcp-server", "stdio"),
    env={"GITHUB_TOKEN": "$GITHUB_TOKEN"},
    shared=True,
    idle_minutes=10,
    timeout_seconds=300,
    approve=("create_issue",),
)
EXAMPLE_URL_SERVER = McpServer(
    url="http://127.0.0.1:3010/mcp", headers={"Authorization": "Bearer ${SEMGREP_TOKEN}"}
)
EXAMPLE_ROLE_SERVERS = RoleTools(
    mcp=(
        ServerGrant(server="semgrep"),
        ServerGrant(server="github", tools=("get_issue", "list_issues", "create_issue")),
    )
)

LATER_HEADING = "Coming in a later version of orbit; leave commented out until then."

LATER = (
    (
        "A model endpoint for the built-in harness, which a role's model names.",
        "[models.local-coder]",
        "The provider and model id, as LangChain reads them.",
        'model = "openai:qwen3-coder"',
        "The endpoint's URL, such as an OpenAI-compatible server's.",
        'base_url = "http://127.0.0.1:11434/v1"',
        "How many tokens the model's context holds.",
        "context_window = 32768",
    ),
)


def render_reference() -> str:
    roles = read_built_in_roles()
    files = read_instruction_files()
    templates = read_template_files()
    config = describe_fields(OrbitConfig)
    verification = describe_fields(VerificationConfig)
    sections = [
        comment_out(HEADER),
        _render_limits(load_config({}, roles), config),
        render_example_table(verification["steps"], "[[verification.steps]]", EXAMPLE_STEP),
        render_example_table(
            EXAMPLE_NARROWING_DESCRIPTION, "[[verification.steps]]", EXAMPLE_NARROWING_STEP
        ),
        render_example_table(
            verification["sets"], f"[verification.sets.{EXAMPLE_SET}]", EXAMPLE_SET_FIELDS
        ),
        render_example_table(
            EXAMPLE_TEST_PATHS_DESCRIPTION, "[[verification.test_paths]]", EXAMPLE_TEST_PATHS
        ),
        render_example_table(config["setup"], "[setup]", EXAMPLE_SETUP),
        render_example_table(config["habitat"], "[habitat]", EXAMPLE_HABITAT),
        render_example_table(config["spec"], "[spec]", EXAMPLE_SPEC),
        comment_out([config["roles"]]),
        *(
            section
            for name, role in roles.items()
            for section in _render_built_in_role(name, role, files[name])
        ),
        render_example_table(
            "A role of your own, which must set its instructions.",
            f"[roles.{EXAMPLE_ROLE}]",
            EXAMPLE_ROLE_FIELDS,
        ),
        comment_out([config["triggers"]]),
        *(
            _render_shipped_trigger(name, trigger, templates.get(name))
            for name, trigger in read_built_in_triggers().items()
        ),
        render_example_table(config["skills"], "[[skills]]", EXAMPLE_SKILLS),
        render_example_table(config["mcp"], "[mcp.github]", EXAMPLE_COMMAND_SERVER),
        render_example_table(
            "An MCP server that's already running.", "[mcp.semgrep]", EXAMPLE_URL_SERVER
        ),
        render_example_table(
            "The MCP servers a role's agents may use, in its tools table.",
            f"[roles.{EXAMPLE_ROLE}.tools]",
            EXAMPLE_ROLE_SERVERS,
        ),
        comment_out([LATER_HEADING]),
        *map(comment_out, LATER),
    ]
    return render_sections(sections)


def write_reference(path: Path) -> None:
    write_rendered(path, render_reference())


def _render_limits(defaults: OrbitConfig, descriptions: Mapping[str, str]) -> list[str]:
    return describe_values({key: getattr(defaults, key) for key in LIMIT_KEYS}, descriptions)


def _render_built_in_role(name: str, role: Role, file: str) -> list[list[str]]:
    descriptions = describe_fields(Role)
    values = role.model_dump(mode="json")
    left_out = {*ROLE_TABLES, *(() if name == PLANNER else ("depth",))}
    own = describe_values(
        {key: value for key, value in values.items() if key not in left_out},
        descriptions,
        lambda key, value: _render_role_field(f"roles.{name}", key, value, file),
    )
    tables = [
        [
            f"# {descriptions[key]}",
            f"# [roles.{name}.{key}]",
            *_render_role_table(f"roles.{name}.{key}", model, values[key]),
        ]
        for key, model in ROLE_TABLES.items()
    ]
    return [[f"# [roles.{name}]", *own], *tables]


def _render_role_table(table: str, model: type[BaseModel], values: Mapping[str, Any]) -> list[str]:
    return describe_values(
        values,
        describe_fields(model),
        lambda key, value: _render_role_field(table, key, value, ""),
    )


def _render_role_field(table: str, key: str, value: Any, file: str) -> str:
    if key == "instructions":
        return f"# instructions: orbit's own {file}"
    return fit_setting_line(table, key, value)


def _render_shipped_trigger(name: str, trigger: Trigger, file: str | None) -> list[str]:
    return [
        f"# [triggers.{name}]",
        *describe_values(
            trigger.model_dump(mode="json"),
            describe_fields(Trigger),
            lambda key, value: _render_trigger_field(key, value, file),
        ),
    ]


def _render_trigger_field(key: str, value: Any, file: str | None) -> str:
    if key == "prompt" and file is not None:
        return f"# prompt: orbit's own {file}"
    return render_setting_line(key, value)


def fit_setting_line(table: str, key: str, value: Any) -> str:
    line = render_setting_line(key, value)
    if len(line) <= REFERENCE_WIDTH or not isinstance(value, list):
        return line
    show = f"orbit config show {table}.{key}"
    return f"# {key}: {len(value)} of orbit's own; {show} lists them"


if __name__ == "__main__":
    write_reference(choose_output_path(sys.argv, REFERENCE_PATH))
