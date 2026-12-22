"""Roles agents work in: built-in defaults a project file can change, and the tasks orbit
queues in them.

The built-in roles aren't kept here: whoever builds them passes in the contents of their
``roles.toml`` and the instructions it names.

A role says what an agent is told about its job, the skills it gets, what it may use (its
``[roles.<name>.tools]`` table: which of orbit's tools it may call, what it may do in its
workspace, whether it has the web and the MCP servers it may use, whose declarations are checked
once they're read), whether its claims of being done are verified, how long it
may take and the runtime it runs on; whether the skills it names exist is checked once they're
read. Its model, workspace level, web access and effort are the defaults for tasks orbit queues in
that role; a task the user
queues keeps its own settings, but one without an effort runs with its role's. It also says
which lane runs it, where it works, whether you talk to it, whether its work merges and whether
it's enabled, which are checked here role by role. Where a role works decides whether its tasks
take a coder's slot, and the work asked of a disabled role is refused. Only the planner may set a
depth, how deep its questions go.
"""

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
"""Where an agent in a role works: the coder's separate worktree, which can merge; a read-only
snapshot of the base commit; the user's checkout, read in place; an empty temporary directory;
or a writable copy of the base commit, set up, which never merges."""

EDITING_LEVELS: frozenset[WorkspaceLevel] = frozenset({"write", "shell"})
"""The workspace levels at which an agent can edit its workspace's files."""


def edits_files(level: WorkspaceLevel) -> bool:
    """Whether an agent at workspace ``level`` can edit its workspace's files."""
    return level in EDITING_LEVELS


REMOVED_FIELDS: Mapping[str, str] = {
    "copy_ttl_hours": (
        "a role's copy is dropped as its conversation ends; delete this setting from your"
        " config.toml."
    )
}
"""The fields a role no longer takes, by name, each with what a config setting it is told
instead: a copy's time to live went with the copies kept past their conversations."""

RETIRED_ROLES: Mapping[str, str] = {
    "super-reviewer": "super-reviewer is now style-reviewer, drift-reviewer and scaling-reviewer."
}
"""The built-in roles orbit no longer ships, by name, each with what a project file that sets
anything under its table is told, and the roles it became."""

PLAIN_NAME = re.compile(r"[A-Za-z0-9_-]+")
"""What a lane's or a role's name is made of."""


def check_plain(kind: str, subject: str) -> AfterValidator:
    """The check that refuses a name unless it's a plain name, as an error of ``kind`` saying
    that ``subject``, such as "a role's name", is one."""

    def check(name: str) -> str:
        if not PLAIN_NAME.fullmatch(name):
            raise PydanticCustomError(kind, f"{subject} is a plain name: letters, digits, - and _")
        return name

    return AfterValidator(check)


RoleName = Annotated[str, check_plain("role_name", "a role's name")]
"""A role's name, a plain name as a lane's is, since a role's settings are keyed by it between
dots, as in ``roles.coder.model``."""


class _Config(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _can_merge(fields: dict[str, Any]) -> bool:
    """Whether a role with the validated ``fields`` can merge its work: it's verified, in a
    worktree. A role that leaves ``merge`` out merges if it can, so an unverified one still
    loads; a verified one that can't is refused, as its checked work would vanish."""
    verify: bool = fields["verify"]
    return verify and fields["workspace"] == "worktree"


_GRANTED_APART = {
    READ_SKILL: f"{READ_SKILL} comes with every role; leave it out of tools.",
    CONSULT: f"{CONSULT} comes with consults, not tools",
    FETCH_PAGE: f"{FETCH_PAGE} comes with web; leave it out of tools.",
}
"""Why a role's tools may not name each tool orbit grants apart from them, by the tool."""


def _find_granted_apart(tools: tuple[str, ...]) -> str | None:
    """Why ``tools`` may not name the first tool orbit grants apart from them, if they name
    one."""
    return next((why for tool, why in _GRANTED_APART.items() if tool in tools), None)


def _refuse_granted(tools: tuple[str, ...]) -> None:
    """Raises ``ValueError`` if ``tools`` names a tool orbit grants every role, or grants through
    another one."""
    granted = _find_granted_apart(tools)
    if granted is not None:
        raise ValueError(granted)
    drafts = [tool for tool in tools if tool in DRAFT_TOOLS]
    if drafts:
        raise ValueError(f"{drafts[0]} comes with {PROPOSE_TASK}; list that instead.")


def _grant_table(item: object) -> object:
    """A role's ``tools.mcp`` entry ``item`` as a table: a server's name alone is all its
    tools."""
    return {"server": item} if isinstance(item, str) else item


class ServerGrant(_Config):
    """An MCP server a role's agents may use: the ``server``, by its name in ``[mcp.<name>]``,
    and the ``tools`` of its they may call, by the server's names for them; all of them if
    ``None``. Written back, it's the server's name alone if it allows every tool, as a file may
    give it."""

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
"""A role's ``tools.mcp`` entry: a server's name, or a table of its ``server`` and ``tools``."""


class RoleTools(_Config):
    """What a role's agents may use: the ``orbit`` tools they may call, what they may do in their
    ``workspace``, whether they have the ``web``, and the ``mcp`` servers they may use. Each field
    is merged across the layers on its own, as a role's other fields are."""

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
"""What the planner's depth sets, as each place it can be set describes it, before what applies
when it's unset."""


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
    verify: bool = Field(
        default=True, description="Whether its agents' claims of being done are verified."
    )
    timeout_minutes: float | None = Field(
        default=None, gt=0, description="How long its agents may take, in minutes; unset, no limit."
    )
    lane: str = Field(
        default="work",
        description="The lane that runs its agents, a plain name; a lane runs one task at a time.",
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
        """Whether a task in this role takes one of the coders' slots a control plane shares
        across its workspaces: it works in the coder's worktree."""
        return self.workspace == "worktree"

    @property
    def granted_tools(self) -> tuple[str, ...]:
        """The orbit tools its agents may call: its tools, the draft tools when it proposes
        tasks, ``consult`` when it consults anyone, ``fetch_page`` when it has the web, and
        ``read_skill``, which every role has."""
        drafts = DRAFT_TOOLS if PROPOSE_TASK in self.tools.orbit else ()
        consult = (CONSULT,) if self.consults else ()
        fetch = (FETCH_PAGE,) if self.web else ()
        return (*self.tools.orbit, *drafts, *consult, *fetch, READ_SKILL)

    @property
    def runs_checks(self) -> bool:
        """Whether an agent in this role can run verification steps itself."""
        return RUN_CHECK in self.tools.orbit

    @property
    def proposes_tasks(self) -> bool:
        """Whether an agent in this role proposes tasks, so it's told the skills it can give
        them."""
        return PROPOSE_TASK in self.tools.orbit

    @property
    def timeout_seconds(self) -> float | None:
        """How long an agent in this role may take, in seconds; none for no limit."""
        return None if self.timeout_minutes is None else self.timeout_minutes * 60

    @property
    def workspace_level(self) -> WorkspaceLevel:
        """The workspace level its tools give its agents."""
        return self.tools.workspace

    @property
    def web(self) -> bool:
        """Whether its tools give its agents web access."""
        return self.tools.web

    @property
    def settings(self) -> Settings:
        """The settings of a task orbit queues in this role."""
        return Settings(
            model=self.model,
            workspace_level=self.workspace_level,
            web=self.web,
            effort=self.effort,
        )

    def launch_settings(self, settings: Settings) -> Settings:
        """``settings`` as an agent in this role runs with them: with the role's effort when they
        set none."""
        return settings.model_copy(update={"effort": settings.effort or self.effort})


ROLE_TABLES: Mapping[str, type[BaseModel]] = {"tools": RoleTools}
"""A role's fields that are tables of their own, by name; each of their fields is merged across
the layers, and reported, on its own."""


def _keys_of(field: str) -> list[str]:
    """The keys role ``field`` is set and reported under: its own, or each of its table's fields
    under it, dotted, if it's one of :data:`ROLE_TABLES`."""
    table = ROLE_TABLES.get(field)
    return [field] if table is None else [f"{field}.{key}" for key in table.model_fields]


ROLE_KEYS: tuple[str, ...] = tuple(key for field in Role.model_fields for key in _keys_of(field))
"""The keys of a role's settings, in order, such as ``model`` and ``tools.workspace``."""


def role_setting(role: Role, key: str) -> Any:
    """The value of ``role``'s setting ``key``, one of :data:`ROLE_KEYS`."""
    value: Any = role
    for part in key.split("."):
        value = getattr(value, part)
    return value


def old_tools_problems(roles: Mapping[str, object]) -> list[str]:
    """Why each role table among ``roles``, a config file's, that gives its tools the old way is
    refused, a line per problem in order, each showing the new form: it sets ``tool_access``, or
    ``tools`` as a list."""
    return [
        problem
        for name, fields in roles.items()
        if isinstance(fields, Mapping)
        for problem in _old_tools(name, fields)
    ]


def list_removed_fields(roles: Mapping[str, object]) -> list[str]:
    """Why each role table among ``roles``, a config file's, that sets a field of
    :data:`REMOVED_FIELDS` is refused, a line per field in order, as
    :func:`~orbit.agent.domain.config_errors.removal_error` says."""
    return [
        removal_error(f"roles.{name}.{field}", instead)
        for name, fields in roles.items()
        if isinstance(fields, Mapping)
        for field, instead in REMOVED_FIELDS.items()
        if field in fields
    ]


def _old_tools(name: str, fields: Mapping[str, object]) -> Iterator[str]:
    """Why role ``name``'s table of ``fields`` is refused for giving its tools the old way, a
    line per problem."""
    if "tool_access" in fields:
        levels = _levels_of(fields["tool_access"])
        yield f"roles.{name}.tool_access is gone; write [roles.{name}.tools] {levels}."
    tools = fields.get("tools")
    if isinstance(tools, list):
        orbit = tomlkit.item(tools).as_string()
        yield f"roles.{name}.tools is now a table; write [roles.{name}.tools] orbit = {orbit}."


def _levels_of(access: object) -> str:
    """The ``workspace`` and ``web`` settings tool access ``access`` meant, or what they take if
    it isn't tool access."""
    levels = levels_of_tool_access(access)
    if levels is None:
        return 'workspace = "none", "read", "write" or "shell", and web = true or false'
    level, web = levels
    return f'workspace = "{level}", web = {str(web).lower()}'


def _unmet(rule: str, needs: Mapping[str, bool]) -> list[str]:
    """``rule`` followed by each of ``needs`` that isn't met."""
    return [f"{rule} {need}" for need, met in needs.items() if not met]


def _merge_problems(role: Role) -> list[str]:
    """What a merging ``role`` lacks to merge: a worktree to merge from, and verified work."""
    if not role.merge:
        return []
    needs = {'workspace = "worktree"': role.workspace == "worktree", "verify = true": role.verify}
    return _unmet("merge = true needs", needs)


def _verify_problems(role: Role) -> list[str]:
    """Why ``role``'s verified work would go nowhere, if it would: work checked but not merged
    vanishes once it's put aside."""
    if role.verify and not role.merge:
        return ["verify = true needs merge = true"]
    return []


def _checkout_problems(role: Role) -> list[str]:
    """Why ``role`` can't work in the user's checkout, if it can't: at a workspace level that
    edits files it could edit the user's tree."""
    if role.workspace == "checkout" and edits_files(role.workspace_level):
        level = role.workspace_level
        return [f'workspace = "checkout" can\'t have the workspace level "{level}"']
    return []


def _conversation_problems(role: Role) -> list[str]:
    """What a conversational ``role`` breaks: it plans rather than taking tasks, and leaves the
    worktree and merging to the roles that do."""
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
    """What a task ``role`` breaks: it needs get_task to fetch its work, and consults no one."""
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
"""Why a depth on any role but the planner is refused."""


def find_depth_problems(roles: Mapping[str, Role]) -> list[str]:
    """Why each of ``roles`` but the planner that sets a depth is refused, naming it: depth
    applies only to the planner."""
    return [
        f"the role {name!r} can't set depth: {ONLY_THE_PLANNER}"
        for name, role in roles.items()
        if role.depth is not None and name != PLANNER
    ]


def resolve_depth(picked: PlannerDepth | None, role: Role | None) -> PlannerDepth:
    """The depth the planner, in ``role``, if it has one, asks at: the one ``picked``, else its
    role's, else :data:`DEFAULT_PLANNER_DEPTH`."""
    return picked or (role.depth if role else None) or DEFAULT_PLANNER_DEPTH


def word_depth_note(heard: PlannerDepth, depth: PlannerDepth) -> str:
    """What the planner is told as its depth changes from ``heard``, the one it last heard, to
    ``depth``."""
    return (
        f"The user changed your depth from {heard} to {depth}: from now on, ask as the Depth "
        "section of your instructions says. Decisions already made stand."
    )


def disabled_roles(roles: Mapping[str, Role]) -> frozenset[str]:
    """The names of the roles among ``roles`` that are disabled, whose work is refused."""
    return frozenset(name for name, role in roles.items() if not role.enabled)


def enabled_roles(roles: Mapping[str, Role]) -> dict[str, Role]:
    """The roles among ``roles`` that aren't disabled, by name, in their order."""
    disabled = disabled_roles(roles)
    return {name: role for name, role in roles.items() if name not in disabled}


def disabled_note(name: str) -> str:
    """Why the work asked of role ``name`` is refused: it's disabled."""
    return f"{name} is disabled in this project's configuration."


def check_enabled(roles: Mapping[str, Role], name: str) -> None:
    """Refuse the work asked of role ``name`` if it's disabled among ``roles``; a role they
    don't have isn't.

    Raises :class:`Refused`, coded ``not_configured``, naming the role.
    """
    if name in disabled_roles(roles):
        raise Refused(NOT_CONFIGURED, disabled_note(name))


def role_task(role_name: str, role: Role, prompt: str, skills: tuple[str, ...] = ()) -> TaskSpec:
    """A task orbit queues for ``role`` (named ``role_name``), with its settings, naming the
    ``skills`` its agent gets beyond its role's, none unless given."""
    return TaskSpec(prompt=prompt, settings=role.settings, role=role_name, skills=skills)


def names_file(instructions: str) -> bool:
    """Whether a role's ``instructions``, as a file gives them, name the Markdown file whose
    text they are: they're one line ending in ``.md``."""
    return "\n" not in instructions and instructions.endswith(".md")


class _BuiltInRoles(_Config):
    roles: dict[str, Role]


def load_built_in_roles(data: dict[str, Any]) -> dict[str, Role]:
    """The built-in roles ``data`` (``roles.toml``'s contents) describes, in order, each told the
    name of its Markdown file.

    Raises :class:`ConfigError`, naming the role and field, if a role is invalid, or naming the
    roles, if any built-in ones have no table or a table isn't for a built-in role.
    """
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
    """The built-in ``roles``, each told ``instructions[its name]`` instead.

    Raises :class:`ConfigError`, naming them, if any have no instructions.
    """
    missing = [name for name in BUILT_IN_ROLE_NAMES if not instructions.get(name, "").strip()]
    if missing:
        raise ConfigError(f"no instructions for the built-in roles {missing}")
    return {
        name: roles[name].model_copy(update={"instructions": instructions[name]})
        for name in BUILT_IN_ROLE_NAMES
    }
