import re
from collections import Counter
from collections.abc import Iterator, Mapping
from typing import Annotated, Any, Literal, Self, get_args

import tomlkit
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic_core import PydanticCustomError

from orbit.agent.domain.config_errors import ConfigError, removal_error, validation_problems
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.tools import (
    COMPLETE_TASK,
    CONSULT,
    DRAFT_TOOLS,
    FETCH_PAGE,
    GET_TASK,
    GIVE_UP,
    ORBIT_TOOLS,
    PROPOSE_TASK,
    READ_SKILL,
    REPORT_PROGRESS,
    RUN_CHECK,
    RUN_COMMAND,
)
from orbit.protocol import (
    BUILT_IN_ROLE_NAMES,
    DEFAULT_PLANNER_DEPTH,
    DEFAULT_RUNTIME,
    NOT_CONFIGURED,
    PLANNER,
    Effort,
    PlannerDepth,
    Settings,
    TaskSpec,
    WorkspaceLevel,
    levels_of_tool_access,
)
from orbit.wording import join_in_words

Workspace = Literal["worktree", "snapshot", "checkout", "none", "copy"]

SuggestionMode = Literal["queued", "draft"]

EDITING_LEVELS: frozenset[WorkspaceLevel] = frozenset({"write", "shell"})


def edits_files(level: WorkspaceLevel) -> bool:
    return level in EDITING_LEVELS


REMOVED_FIELDS: Mapping[str, str] = {
    "copy_ttl_hours": (
        "a role's copy is dropped as its conversation ends; delete this setting from your"
        " config.toml."
    )
}

RETIRED_ROLES: Mapping[str, str] = {
    "super-reviewer": "super-reviewer is now style-reviewer, drift-reviewer and scaling-reviewer."
}

PLAIN_NAME = re.compile(r"[A-Za-z0-9_-]+")


def check_plain(kind: str, subject: str) -> AfterValidator:
    def check(name: str) -> str:
        if not PLAIN_NAME.fullmatch(name):
            raise PydanticCustomError(kind, f"{subject} is a plain name: letters, digits, - and _")
        return name

    return AfterValidator(check)


RoleName = Annotated[str, check_plain("role_name", "a role's name")]


class _Config(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _can_merge(fields: dict[str, Any]) -> bool:
    verify: bool = fields["verify"]
    return verify and fields["workspace"] == "worktree"


_GRANTED_APART = {
    READ_SKILL: f"{READ_SKILL} comes with every role; leave it out of tools.",
    CONSULT: f"{CONSULT} comes with consults, not tools",
    FETCH_PAGE: f"{FETCH_PAGE} comes with web; leave it out of tools.",
    RUN_COMMAND: (
        f'{RUN_COMMAND} comes with workspace = "shell" in a workspace [habitats] pod_commands'
        " lists; leave it out of tools."
    ),
}


def _find_granted_apart(tools: tuple[str, ...]) -> str | None:
    return next((why for tool, why in _GRANTED_APART.items() if tool in tools), None)


def _refuse_granted(tools: tuple[str, ...]) -> None:
    granted = _find_granted_apart(tools)
    if granted is not None:
        raise ValueError(granted)
    drafts = [tool for tool in tools if tool in DRAFT_TOOLS]
    if drafts:
        raise ValueError(f"{drafts[0]} comes with {PROPOSE_TASK}; list that instead.")


def _grant_table(item: object) -> object:
    return {"server": item} if isinstance(item, str) else item


class ServerGrant(_Config):
    server: str
    tools: tuple[str, ...] | None = None

    @field_validator("tools")
    @classmethod
    def _names_a_tool(cls, tools: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if tools == ():
            raise ValueError("a server's tools name at least one; leave tools out for all of them")
        return tools

    @model_serializer
    def _as_written(self) -> str | dict[str, Any]:
        if self.tools is None:
            return self.server
        return {"server": self.server, "tools": self.tools}


RoleServer = Annotated[ServerGrant, BeforeValidator(_grant_table)]


class RoleTools(_Config):
    orbit: tuple[str, ...] = Field(
        default=(GET_TASK, COMPLETE_TASK, REPORT_PROGRESS, GIVE_UP),
        description="The orbit tools its agents may call.",
    )
    workspace: WorkspaceLevel = Field(
        default="read",
        description=(
            'What its agents may do in their workspace: "none", "read", "write" or "shell".'
        ),
    )
    web: bool = Field(default=True, description="Whether its agents may search and fetch the web.")
    mcp: tuple[RoleServer, ...] = Field(
        default=(),
        description=(
            "The MCP servers its agents may use: a name for all its tools, or { server, tools }."
        ),
    )

    @field_validator("mcp")
    @classmethod
    def _servers_once(cls, grants: tuple[ServerGrant, ...]) -> tuple[ServerGrant, ...]:
        listed = Counter(grant.server for grant in grants)
        repeated = [server for server, count in listed.items() if count > 1]
        if repeated:
            raise ValueError(f"{repeated[0]} is listed more than once; list each server once.")
        return grants

    @field_validator("orbit")
    @classmethod
    def _known_tools(cls, tools: tuple[str, ...]) -> tuple[str, ...]:
        unknown = [tool for tool in tools if tool not in ORBIT_TOOLS]
        if unknown:
            raise ValueError(f"unknown tools {unknown}; orbit's tools are {list(ORBIT_TOOLS)}")
        _refuse_granted(tools)
        return tools


DEPTH_DESCRIPTION = "Its depth: " + join_in_words(
    [f'"{depth}"' for depth in get_args(PlannerDepth)], conjunction="or"
)


class Role(_Config):
    instructions: str = Field(
        min_length=1,
        description=(
            "What its agents are told about their job: the text, or a Markdown file under .orbit/"
            " it names."
        ),
    )
    model: str | None = Field(
        default=None,
        description=(
            "Its tasks' model, an alias such as"
            ' "opus" or a full id;'
            " unset, the user config's, else the CLI's."
        ),
    )
    blocking_findings: bool = Field(
        default=False,
        description="Whether its agents may report a finding as blocking with report_finding.",
    )
    provable: bool = Field(
        default=False,
        description="Whether a prover reproduces its agents' findings before the merge pass.",
    )
    verify: bool = Field(
        default=True, description="Whether its agents' claims of being done are verified."
    )
    timeout_minutes: float | None = Field(
        default=None,
        gt=0,
        description=(
            "How long its agents may take, in minutes, not counting their turns' waits for"
            " memory; unset, no limit."
        ),
    )
    lane: str = Field(
        default="work",
        description=(
            "The lane that runs its agents, a plain name; a lane runs one task at a time, but"
            " the review and scenario lanes run as many as their slots allow."
        ),
    )
    workspace: Workspace = Field(
        default="worktree",
        description=(
            'Where its agents work: "worktree", "snapshot", "checkout", "none" or "copy".'
        ),
    )
    conversation: bool = Field(
        default=False,
        description="Whether you talk to it, as you do the planner, rather than it taking tasks.",
    )
    merge: bool = Field(
        default_factory=_can_merge, description="Whether its finished work is committed and merged."
    )
    enabled: bool = Field(default=True, description="Whether it runs at all.")
    effort: Effort | None = Field(
        default=None,
        description=(
            'Its effort: "low", "medium", "high", "xhigh" or "max";'
            " unset, the user config's, else the CLI's."
        ),
    )
    depth: PlannerDepth | None = Field(
        default=None, description=f'{DEPTH_DESCRIPTION}; unset, "{DEFAULT_PLANNER_DEPTH}".'
    )
    runtime: str = Field(
        default=DEFAULT_RUNTIME,
        description=(
            'The runtime its agents run on: "claude" or "kiro".'
            ' Left out, the user config\'s, else "claude".'
        ),
    )
    consults: tuple[str, ...] = Field(
        default=(),
        description="The other conversational roles a conversational role may consult, by name.",
    )
    consult_limit_per_hour: int = Field(
        default=6, ge=0, description="Consultations it may start in an hour; 0, no limit."
    )
    suggestions: SuggestionMode = Field(
        default="queued",
        description=(
            "What becomes of its agents' suggest_task suggestions:"
            ' "queued", run in turn, or "draft", for you to accept.'
        ),
    )
    skills: tuple[str, ...] = Field(
        default=(),
        description=(
            "The skills its agents get, by name: orbit's own, or the project's in .orbit/skills/."
        ),
    )
    tools: RoleTools = Field(
        default=RoleTools(),
        description=(
            "What its agents may use: orbit's tools, their workspace, the web and MCP servers."
        ),
    )

    @field_validator("lane")
    @classmethod
    def _plain_lane(cls, lane: str) -> str:
        if not PLAIN_NAME.fullmatch(lane):
            raise ValueError("a lane is a plain name: letters, digits, - and _")
        return lane

    @model_validator(mode="after")
    def _fields_agree(self) -> Self:
        problems = (
            _merge_problems(self)
            + _verify_problems(self)
            + _checkout_problems(self)
            + _conversation_problems(self)
            + _task_problems(self)
        )
        if problems:
            raise PydanticCustomError("role_rules", "; ".join(problems))
        return self

    @property
    def takes_coder_slot(self) -> bool:
        return self.workspace == "worktree"

    @property
    def granted_tools(self) -> tuple[str, ...]:
        drafts = DRAFT_TOOLS if PROPOSE_TASK in self.tools.orbit else ()
        consult = (CONSULT,) if self.consults else ()
        fetch = (FETCH_PAGE,) if self.web else ()
        return (*self.tools.orbit, *drafts, *consult, *fetch, READ_SKILL)

    @property
    def runs_checks(self) -> bool:
        return RUN_CHECK in self.tools.orbit

    @property
    def proposes_tasks(self) -> bool:
        return PROPOSE_TASK in self.tools.orbit

    @property
    def workspace_level(self) -> WorkspaceLevel:
        return self.tools.workspace

    @property
    def web(self) -> bool:
        return self.tools.web

    @property
    def settings(self) -> Settings:
        return Settings(
            model=self.model,
            workspace_level=self.workspace_level,
            web=self.web,
            effort=self.effort,
        )

    def launch_settings(self, settings: Settings) -> Settings:
        return settings.model_copy(update={"effort": settings.effort or self.effort})


ROLE_TABLES: Mapping[str, type[BaseModel]] = {"tools": RoleTools}


def _keys_of(field: str) -> list[str]:
    table = ROLE_TABLES.get(field)
    return [field] if table is None else [f"{field}.{key}" for key in table.model_fields]


ROLE_KEYS: tuple[str, ...] = tuple(key for field in Role.model_fields for key in _keys_of(field))


def role_setting(role: Role, key: str) -> Any:
    value: Any = role
    for part in key.split("."):
        value = getattr(value, part)
    return value


def old_tools_problems(roles: Mapping[str, object]) -> list[str]:
    return [
        problem
        for name, fields in roles.items()
        if isinstance(fields, Mapping)
        for problem in _old_tools(name, fields)
    ]


def list_removed_fields(roles: Mapping[str, object]) -> list[str]:
    return [
        removal_error(f"roles.{name}.{field}", instead)
        for name, fields in roles.items()
        if isinstance(fields, Mapping)
        for field, instead in REMOVED_FIELDS.items()
        if field in fields
    ]


def _old_tools(name: str, fields: Mapping[str, object]) -> Iterator[str]:
    if "tool_access" in fields:
        levels = _levels_of(fields["tool_access"])
        yield f"roles.{name}.tool_access is gone; write [roles.{name}.tools] {levels}."
    tools = fields.get("tools")
    if isinstance(tools, list):
        orbit = tomlkit.item(tools).as_string()
        yield f"roles.{name}.tools is now a table; write [roles.{name}.tools] orbit = {orbit}."


def _levels_of(access: object) -> str:
    levels = levels_of_tool_access(access)
    if levels is None:
        return 'workspace = "none", "read", "write" or "shell", and web = true or false'
    level, web = levels
    return f'workspace = "{level}", web = {str(web).lower()}'


def _unmet(rule: str, needs: Mapping[str, bool]) -> list[str]:
    return [f"{rule} {need}" for need, met in needs.items() if not met]


def _merge_problems(role: Role) -> list[str]:
    if not role.merge:
        return []
    needs = {'workspace = "worktree"': role.workspace == "worktree", "verify = true": role.verify}
    return _unmet("merge = true needs", needs)


def _verify_problems(role: Role) -> list[str]:
    if role.verify and not role.merge:
        return ["verify = true needs merge = true"]
    return []


def _checkout_problems(role: Role) -> list[str]:
    if role.workspace == "checkout" and edits_files(role.workspace_level):
        level = role.workspace_level
        return [f'workspace = "checkout" can\'t have the workspace level "{level}"']
    return []


def _conversation_problems(role: Role) -> list[str]:
    if not role.conversation:
        return []
    needs = {
        "get_task left out of its tools.orbit": GET_TASK not in role.tools.orbit,
        "merge = false": not role.merge,
        "verify = false": not role.verify,
        'a workspace other than "worktree"': role.workspace != "worktree",
    }
    return _unmet("conversation = true needs", needs)


def _task_problems(role: Role) -> list[str]:
    if role.conversation:
        return []
    problems = (
        []
        if GET_TASK in role.tools.orbit
        else ["a task role needs get_task in its tools.orbit to fetch its task"]
    )
    if role.consults:
        problems.append("consults needs conversation = true")
    return problems


ONLY_THE_PLANNER = "depth applies only to the planner"


def find_depth_problems(roles: Mapping[str, Role]) -> list[str]:
    return [
        f"the role {name!r} can't set depth: {ONLY_THE_PLANNER}"
        for name, role in roles.items()
        if role.depth is not None and name != PLANNER
    ]


def resolve_depth(picked: PlannerDepth | None, role: Role | None) -> PlannerDepth:
    return picked or (role.depth if role else None) or DEFAULT_PLANNER_DEPTH


def word_depth_note(heard: PlannerDepth, depth: PlannerDepth) -> str:
    return (
        f"The user changed your depth from {heard} to {depth}: from now on, ask as the Depth "
        "section of your instructions says. Decisions already made stand."
    )


type RoleAvailability = Literal["enabled", "missing"]


def find_enabled_role(roles: Mapping[str, Role], name: str) -> Role | None:
    role = roles.get(name)
    return role if role is not None and role.enabled else None


def read_availability(role: Role | None) -> RoleAvailability:
    return "missing" if role is None else "enabled"


def disabled_roles(roles: Mapping[str, Role]) -> frozenset[str]:
    return frozenset(name for name, role in roles.items() if not role.enabled)


def enabled_roles(roles: Mapping[str, Role]) -> dict[str, Role]:
    disabled = disabled_roles(roles)
    return {name: role for name, role in roles.items() if name not in disabled}


def disabled_note(name: str) -> str:
    return f"{name} is disabled in this project's configuration."


def check_enabled(roles: Mapping[str, Role], name: str) -> None:
    """Raises :class:`Refused`, coded ``not_configured``, if role ``name`` is disabled among
    ``roles``; a role they don't have isn't."""
    if name in disabled_roles(roles):
        raise Refused(NOT_CONFIGURED, disabled_note(name))


def role_task(role_name: str, role: Role, prompt: str, skills: tuple[str, ...] = ()) -> TaskSpec:
    return TaskSpec(prompt=prompt, settings=role.settings, role=role_name, skills=skills)


def fill_task_settings(task: TaskSpec, role: Role | None) -> TaskSpec:
    if role is None or "settings" in task.model_fields_set:
        return task
    return task.model_copy(update={"settings": role.settings})


def names_file(instructions: str) -> bool:
    return "\n" not in instructions and instructions.endswith(".md")


class _BuiltInRoles(_Config):
    roles: dict[str, Role]


def load_built_in_roles(data: dict[str, Any]) -> dict[str, Role]:
    """Raises :class:`ConfigError`, naming the role and field, if a role is invalid, or naming the
    roles, if any built-in ones have no table or a table isn't for a built-in role."""
    try:
        roles = _BuiltInRoles.model_validate(data).roles
    except ValidationError as exc:
        raise ConfigError(validation_problems(exc)) from None
    if missing := set(BUILT_IN_ROLE_NAMES) - set(roles):
        raise ConfigError(f"roles: no table for the built-in roles {sorted(missing)}")
    if unknown := set(roles) - set(BUILT_IN_ROLE_NAMES):
        raise ConfigError(f"roles: {sorted(unknown)} aren't built-in roles")
    return {name: roles[name] for name in BUILT_IN_ROLE_NAMES}


def built_in_roles(roles: Mapping[str, Role], instructions: Mapping[str, str]) -> dict[str, Role]:
    """Raises :class:`ConfigError`, naming them, if any of ``roles`` have no ``instructions``."""
    missing = [name for name in BUILT_IN_ROLE_NAMES if not instructions.get(name, "").strip()]
    if missing:
        raise ConfigError(f"no instructions for the built-in roles {missing}")
    return {
        name: roles[name].model_copy(update={"instructions": instructions[name]})
        for name in BUILT_IN_ROLE_NAMES
    }
