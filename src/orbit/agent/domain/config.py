"""Orbit's configuration: the limits, roles, triggers, verification steps and their sets, setup,
habitat, skills by path and MCP servers a project file sets over the user config's role fields,
personal roles and server overrides and the package's roles and triggers."""

from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from pydantic_core import PydanticCustomError

from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.checks import ConfiguredChecks, Setup, VerificationConfig, check_sets
from orbit.agent.domain.config_errors import ConfigError, refuse_removed_tables, validation_problems
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.layers import (
    NO_USER_ROLES,
    Layer,
    MergedRoles,
    ProjectRoles,
    RoleFields,
    SharedRuntimeError,
    UserConfigError,
    UserRoles,
    check_personal,
    merge_roles,
    replaced_note,
    runs_on_shared_runtime,
)
from orbit.agent.domain.mcp_servers import (
    McpServer,
    ServerName,
    check_role_servers,
    merge_servers,
)
from orbit.agent.domain.reviews import ReviewLimits
from orbit.agent.domain.role_lanes import role_clashes, with_enabled_consults
from orbit.agent.domain.role_runtimes import (
    ASKS,
    capability_problems,
    model_problems,
    runtime_problems,
)
from orbit.agent.domain.roles import (
    RETIRED_ROLES,
    Role,
    RoleName,
    find_depth_problems,
    list_removed_fields,
    old_tools_problems,
)
from orbit.agent.domain.runtimes import (
    UNCHECKED,
    ModelAliases,
    RuntimeRules,
)
from orbit.agent.domain.skills import SkillLibrary, SkillMapping
from orbit.agent.domain.triggers import (
    Trigger,
    TriggerName,
    check_triggers,
    merge_triggers,
    note_unrun_sets,
    refuse_removed_values,
)
from orbit.agent.domain.verification import MAX_FALLBACK_FIXES
from orbit.protocol import SUPER_REVIEW


class _Config(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


_LIMITS = Limits()
_REVIEW_LIMITS = ReviewLimits()
_SUPER_REVIEW_EVERY = 10
"""The shipped super-review trigger's ``every``, which ``super_review_every`` stands in for."""


class _FileConfig(_Config):
    """Orbit's settings, as a project file sets them, each field with its description.

    ``super_review_every`` stands in for the super-review trigger's ``every`` when the trigger
    doesn't set its own.
    """

    fix_attempts: int = Field(
        default=_LIMITS.max_attempts,
        ge=1,
        description="In-session fixes asked of the same agent before its task falls back.",
    )
    habitat_attempts: int = Field(
        default=3,
        ge=1,
        description=(
            "How many proposals the habitat builder may make for one task before the habitat is"
            " broken."
        ),
    )
    contract_revisions: int = Field(
        default=3,
        ge=1,
        description=(
            "Changes a paired task's contract may have; the one that reaches it escalates the pair."
        ),
    )
    max_checks: int = Field(
        default=_LIMITS.max_checks,
        ge=1,
        description="Verification steps an agent may run itself before claiming done.",
    )
    fallback_fixes: int = Field(
        default=MAX_FALLBACK_FIXES,
        ge=1,
        description="Fresh-agent fix tasks one task's chain may queue for each failing step.",
    )
    review_rounds: int = Field(
        default=_REVIEW_LIMITS.rounds,
        ge=1,
        description="Rounds of review-suggested work after which review pauses.",
    )
    review_slots: int = Field(
        default=_REVIEW_LIMITS.slots,
        gt=0,
        description="Review-lane tasks that run at once: lens and super reviews, merge passes.",
    )
    super_review_every: int = Field(
        default=_SUPER_REVIEW_EVERY,
        ge=1,
        description="Commits between super reviews; moving to [triggers.super-review] every.",
    )
    review_suggestions: int = Field(
        default=_REVIEW_LIMITS.suggestions, ge=1, description="Tasks one review may suggest."
    )
    lens_findings: int = Field(
        default=_REVIEW_LIMITS.lens_findings,
        gt=0,
        description="Findings one lens may report in one review.",
    )
    super_review_suggestions: int = Field(
        default=_REVIEW_LIMITS.super_suggestions,
        ge=1,
        description="Tasks one super review may suggest.",
    )
    super_review_sample: int = Field(
        default=_REVIEW_LIMITS.super_sample,
        ge=0,
        description=(
            "Code files a super review reads besides those changed since the last one; 0, none."
        ),
    )
    knowledge_review_sample: int = Field(
        default=_REVIEW_LIMITS.knowledge_sample,
        ge=0,
        description=(
            "Concepts a knowledge review reads besides those the changes touched; 0, none."
        ),
    )
    roles: dict[RoleName, Role] = Field(
        description="The roles agents work in, by name: the built-in ones, and your own."
    )
    triggers: dict[TriggerName, Trigger] = Field(
        default_factory=dict,
        description=(
            "The triggers that turn events into tasks or check runs, by name: the shipped ones,"
            " and your own."
        ),
    )
    verification: VerificationConfig = Field(
        default=VerificationConfig(), description="How tasks and the project are verified."
    )
    setup: Setup | None = Field(
        default=None, description="How the coder's worktree is set up; with none, nothing is."
    )
    habitat: HabitatConfig | None = Field(
        default=None,
        description="The container image the project's work will run in, built from its own"
        " Dockerfile.",
    )
    skills: tuple[SkillMapping, ...] = Field(
        default=(),
        description=(
            "Skills for the code under some paths, given to every agent along with its role's."
        ),
    )
    mcp: dict[ServerName, McpServer] = Field(
        default_factory=dict,
        description=(
            "The MCP servers roles may use, by name, which orbit proxies through its own."
        ),
    )

    @field_validator("roles")
    @classmethod
    def _lanes_apart(cls, roles: dict[str, Role]) -> dict[str, Role]:
        clashes = role_clashes(roles) + find_depth_problems(roles)
        if clashes:
            raise PydanticCustomError("role_lanes", "; ".join(clashes))
        return with_enabled_consults(roles)

    @property
    def limits(self) -> Limits:
        return Limits(
            max_attempts=self.fix_attempts,
            max_checks=self.max_checks,
            max_proposals=self.habitat_attempts,
            contract_revisions=self.contract_revisions,
        )

    @property
    def review_limits(self) -> ReviewLimits:
        return ReviewLimits(
            rounds=self.review_rounds,
            suggestions=self.review_suggestions,
            lens_findings=self.lens_findings,
            super_suggestions=self.super_review_suggestions,
            super_sample=self.super_review_sample,
            knowledge_sample=self.knowledge_review_sample,
            slots=self.review_slots,
        )


LATER_TABLES = ("models",)
"""The top-level tables of a later version of orbit's settings."""

LATER_VERSION = (
    "isn't supported by this version of orbit yet; it's in the reference config for a later"
    " version. Leave it commented out."
)
"""Why a setting of a later version of orbit is refused, after the setting's name."""

LIMIT_KEYS = tuple(
    key
    for key in _FileConfig.model_fields
    if key not in {"roles", "triggers", "verification", "setup", "habitat", "skills", "mcp"}
)
"""The keys of the limits a project file sets, in order."""

SUPER_REVIEW_EVERY_MOVING = (
    "super_review_every is moving to [triggers.super-review] every; set it there."
)
"""The startup notice that the project file sets ``super_review_every``, an alias for a version
of the super-review trigger's ``every``."""


class OrbitConfig(_FileConfig):
    """Orbit's configuration in effect: the settings a project file sets, with the names
    of the roles that are ``personal``, defined whole in the user config, the ``notices`` the
    user is told as its workspace starts, the ``models`` each runtime takes, by name, which its
    roles' models were held to, and the ``skill_library``, the skills its agents can be given,
    which the loader reads."""

    personal: frozenset[str] = frozenset()
    notices: tuple[str, ...] = ()
    models: dict[str, ModelAliases] = {}
    skill_library: SkillLibrary = SkillLibrary()

    @property
    def checks(self) -> ConfiguredChecks:
        """The checks it sets: its task checks, named sets, setup and triggers."""
        verification = self.verification
        return ConfiguredChecks(
            verification.task_checks, verification.check_sets, self.setup, self.triggers
        )


@dataclass(frozen=True)
class Package:
    """What orbit ships that a configuration is resolved over: its ``roles`` and its
    ``triggers``, each by name, in order, the triggers' prompts as their templates' text."""

    roles: Mapping[str, Role]
    triggers: Mapping[str, Trigger] = field(default_factory=dict)


def load_config(
    data: dict[str, Any],
    built_in: Mapping[str, Role],
    user: UserRoles = NO_USER_ROLES,
    path: str | None = None,
    rules: RuntimeRules = UNCHECKED,
) -> OrbitConfig:
    """The configuration ``data`` (the contents of the project file at ``path``, if known)
    describes over the role fields and personal roles ``user`` sets and the defaults, whose
    roles are ``built_in``, with no triggers but those ``data`` sets, as :func:`load_layered`
    loads it.
    """
    return load_layered(data, Package(built_in), user, path, rules).config


@dataclass(frozen=True)
class LayeredConfig:
    """Orbit's ``config`` in effect, with the layer each of its roles' fields came from,
    ``role_layers``, by role and field name, each of its triggers' fields, ``trigger_layers``,
    by trigger and field name, and each of its MCP servers' fields, ``server_layers``, by server
    and field name."""

    config: OrbitConfig
    role_layers: Mapping[str, Mapping[str, Layer]]
    trigger_layers: Mapping[str, Mapping[str, Layer]] = field(default_factory=dict)
    server_layers: Mapping[str, Mapping[str, Layer]] = field(default_factory=dict)


def load_layered(
    data: dict[str, Any],
    package: Package,
    user: UserRoles = NO_USER_ROLES,
    path: str | None = None,
    rules: RuntimeRules = UNCHECKED,
) -> LayeredConfig:
    """The configuration ``data`` (the contents of the project file at ``path``, if known)
    describes over the role fields and personal roles ``user`` sets and the ``package``'s roles
    and triggers, with a notice for each personal role a project role replaces, and the models
    each runtime takes, as ``rules`` say; with the layer each of its roles' and triggers' fields
    came from.

    A role it names that's built in keeps the fields it doesn't set; any other role is new. Each
    role's fields are resolved as :func:`~orbit.agent.domain.layers.merge_roles` says; each
    role's model is held to the models its runtime takes, and each enabled role to what its
    runtime can do, as ``rules`` say by runtime. A trigger it names that the package has keeps
    the fields it doesn't set; any other trigger is new, after the package's (see
    :func:`~orbit.agent.domain.triggers.merge_triggers`). ``super_review_every``, if it sets it,
    is the super-review trigger's ``every`` unless that trigger sets its own, with a notice that
    it's moving there. Each set a step is in that no enabled trigger runs has a notice too. Each
    MCP server it declares takes the fields the user config overrides (see
    :func:`~orbit.agent.domain.mcp_servers.merge_servers`).

    Raises :class:`ConfigError` naming the first setting of a later version of orbit ``data`` sets,
    if any, ahead of anything else, then each removed table it sets, such as
    ``[roles.configurator]`` (see :func:`~orbit.agent.domain.config_errors.refuse_removed_tables`),
    then each value one of its triggers sets that orbit no longer takes, such as an event it no
    longer raises (see :func:`~orbit.agent.domain.triggers.refuse_removed_values`),
    then saying what became of a built-in role it sets that orbit no longer ships (see
    :data:`~orbit.agent.domain.roles.RETIRED_ROLES`), then showing the new form of each role's
    tools it gives the old way (see
    :func:`~orbit.agent.domain.roles.old_tools_problems`) and naming each field a role sets
    that orbit no longer takes (see
    :func:`~orbit.agent.domain.roles.list_removed_fields`); otherwise naming each
    problem if it's invalid, as it is when a set's table is for a set no step is in (see
    :func:`~orbit.agent.domain.checks.check_sets`), a trigger breaks a rule of
    :func:`~orbit.agent.domain.triggers.check_triggers`, its sets those a step is in, a role's
    runtime is one this version of orbit doesn't know, doesn't take its model or can't do what the
    role asks (see :func:`~orbit.agent.domain.role_runtimes.runtime_problems`), or a role names an
    MCP server it doesn't declare (see
    :func:`~orbit.agent.domain.mcp_servers.check_role_servers`), a :class:`PersonalRoleError` if
    the personal roles are at fault, and a :class:`UserConfigError` if a model the user config
    sets isn't one its role's runtime takes, a personal role names an MCP server the project
    doesn't declare, or its server overrides are invalid or add a server, after the project's
    problems but for those of its server overrides.
    """
    _refuse_later_settings(data)
    refuse_removed_tables(data)
    refuse_removed_values(data.get("triggers"))
    roles = data.get("roles", {})
    if not isinstance(roles, dict):
        return LayeredConfig(_validated(data), {})  # Refused: the roles aren't a table.
    _refuse_retired_roles(roles)
    if outdated := [*old_tools_problems(roles), *list_removed_fields(roles)]:
        raise ConfigError("\n".join(outdated))
    project = Layer("project", path)
    merged = merge_roles(package.roles, user, ProjectRoles(project, roles))
    check_personal(merged)
    triggers = merge_triggers(package.triggers, project, data.get("triggers", {}))
    servers = merge_servers(data.get("mcp", {}), project, user)
    notices = tuple(replaced_note(name) for name in merged.replaced) + _alias_notices(data)
    tables = {**data, "roles": merged.tables, "triggers": triggers.tables, "mcp": servers.tables}
    validated = _validated(tables, merged.personal, notices, rules.models)
    config, trigger_layers = _with_alias(validated, data, triggers.layers, project)
    check_sets(config.verification)
    check_triggers(config.triggers, config.roles, config.verification.set_names)
    _check_runtimes(config, merged, user, rules)
    check_role_servers(config.mcp, config.roles, _users_servers(merged, user))
    return LayeredConfig(_with_set_notices(config), merged.layers, trigger_layers, servers.layers)


def _users_servers(merged: MergedRoles, user: UserRoles) -> frozenset[str]:
    """The names of the ``merged`` roles whose MCP servers the ``user`` config gives: personal
    roles' that the project doesn't change."""
    return frozenset(
        name for name, layers in merged.layers.items() if layers.get("tools.mcp") == user.layer
    )


def _with_set_notices(config: OrbitConfig) -> OrbitConfig:
    """``config`` with a notice after its others for each set its steps are in that none of its
    enabled triggers runs."""
    unrun = note_unrun_sets(config.triggers, config.verification.set_names)
    return config.model_copy(update={"notices": (*config.notices, *unrun)})


def _alias_notices(data: dict[str, Any]) -> tuple[str, ...]:
    """The notice that ``super_review_every`` is moving, if ``data``, the project file's
    contents, sets it; none otherwise."""
    return (SUPER_REVIEW_EVERY_MOVING,) if "super_review_every" in data else ()


def _with_alias(
    config: OrbitConfig,
    data: dict[str, Any],
    layers: dict[str, dict[str, Layer]],
    project: Layer,
) -> tuple[OrbitConfig, dict[str, dict[str, Layer]]]:
    """``config`` with ``super_review_every`` as its super-review trigger's ``every``, if
    ``data``, the contents of the file in ``project``, sets it and that trigger doesn't set its
    own there, as ``layers`` say by trigger and field, and ``layers`` with ``every`` from the
    file; both as they are otherwise."""
    trigger = config.triggers.get(SUPER_REVIEW)
    if (
        trigger is None
        or "super_review_every" not in data
        or layers[SUPER_REVIEW]["every"] == project
    ):
        return config, layers
    aliased = trigger.model_copy(update={"every": config.super_review_every})
    triggers = {**config.triggers, SUPER_REVIEW: aliased}
    every = {**layers, SUPER_REVIEW: {**layers[SUPER_REVIEW], "every": project}}
    return config.model_copy(update={"triggers": triggers}), every


def _check_runtimes(
    config: OrbitConfig, merged: MergedRoles, user: UserRoles, rules: RuntimeRules
) -> None:
    """Raise as :func:`load_layered` does if ``config``'s roles, ``merged`` across the layers
    with the ``user``'s, ask for what their runtimes don't take or can't do, as ``rules`` say:
    :class:`ConfigError` for the project's part, then :class:`UserConfigError` for the user
    config's."""
    users = _users_models(merged, user)
    asks = _users_asks(merged, user)
    project_set = {
        name: _projects_part(name, role, users, asks) for name, role in config.roles.items()
    }
    _check_projects_roles(config.roles, project_set, asks, rules)
    shared = {
        name for name, layers in merged.layers.items() if runs_on_shared_runtime(name, user, layers)
    }
    _check_users_roles(config.roles, users, asks, rules, shared)


def _projects_part(
    name: str, role: Role, users: Mapping[str, str], asks: Mapping[str, tuple[str, ...]]
) -> Role:
    """Role ``name``, ``role``, as the project answers for it: without the model if the user
    config answers for it, among ``users``, and disabled if the user config answers for any of
    what it asks of its runtime, among ``asks``."""
    # Only the runtime check sees this copy, where being disabled skips what the role asks for;
    # the project's part of what such a role asks is checked on its own.
    update: dict[str, Any] = {"model": None} if name in users else {}
    return role.model_copy(update={**update, "enabled": False} if name in asks else update)


def _check_projects_roles(
    roles: Mapping[str, Role],
    project_set: Mapping[str, Role],
    asks: Mapping[str, tuple[str, ...]],
    rules: RuntimeRules,
) -> None:
    """Raise :class:`ConfigError` naming each of the ``project_set`` roles refused for its
    runtime, as ``rules`` say, then what each role in ``asks`` asks for among ``roles`` in the
    fields the project answers for that its runtime can't do, on a line of its own, if any."""
    problems = runtime_problems(project_set, rules) + [
        problem
        for name, fields in asks.items()
        for problem in _ask_problems(name, roles[name], rules, _others(fields))
    ]
    if problems:
        raise ConfigError("\n".join(problems))


def _others(fields: tuple[str, ...]) -> tuple[str, ...]:
    """The fields asking for what a runtime may not do that aren't among ``fields``."""
    return tuple(field for field in ASKS if field not in fields)


def _users_models(merged: MergedRoles, user: UserRoles) -> dict[str, str]:
    """The ``merged`` roles whose model the ``user`` config answers for, each with the key it's
    named under: those it sets the model of, under ``roles.model`` for the all-roles model or
    ``roles.<name>.model``, and those it sets the runtime of whose model the project doesn't
    set, under ``roles.<name>.model``."""
    return {
        name: _users_model_key(name, user)
        if layers.get("model") == user.layer
        else f"roles.{name}.model"
        for name, layers in merged.layers.items()
        if layers.get("model") == user.layer
        or (layers.get("runtime") == user.layer and not _project_sets(layers, ("model",)))
    }


def _users_asks(merged: MergedRoles, user: UserRoles) -> dict[str, tuple[str, ...]]:
    """The ``merged`` roles whose runtime the ``user`` config sets, each with the fields asking
    for what it may not do that the project doesn't set, for those with any."""
    owned = {
        name: _unset_asks(layers)
        for name, layers in merged.layers.items()
        if layers.get("runtime") == user.layer
    }
    return {name: fields for name, fields in owned.items() if fields}


def _unset_asks(layers: Mapping[str, Layer]) -> tuple[str, ...]:
    """The fields asking for what a runtime may not do that the project doesn't set, as
    ``layers`` say by field."""
    return tuple(field for field in ASKS if not _project_sets(layers, (field,)))


def _project_sets(layers: Mapping[str, Layer], fields: tuple[str, ...]) -> bool:
    """Whether the project sets any of ``fields``, as ``layers`` say by field."""
    return any(field in layers and layers[field].name == "project" for field in fields)


def _users_model_key(name: str, user: UserRoles) -> str:
    """The key the ``user`` config sets role ``name``'s model under."""
    own = user.personal.get(name) or user.named.get(name, RoleFields())
    return f"roles.{name}.model" if own.model is not None else "roles.model"


def _check_users_roles(
    roles: Mapping[str, Role],
    users: Mapping[str, str],
    asks: Mapping[str, tuple[str, ...]],
    rules: RuntimeRules,
    shared: Collection[str] = (),
) -> None:
    """Raise :class:`UserConfigError` naming each model the user config answers for, under its
    key in ``users``, that the runtime of its role among ``roles`` doesn't take, and what each
    role in ``asks`` asks for in its fields there that its runtime can't do, as ``rules`` say,
    once each, on a line of its own, if any: a :class:`SharedRuntimeError` if any of those roles
    is among ``shared``, those running on the user config's runtime for every role."""
    by_role = _users_problems(roles, users, asks, rules)
    problems = dict.fromkeys(problem for _, found in by_role for problem in found)
    if not problems:
        return
    raise _users_error(by_role, shared)("\n".join(problems))


def _users_error(
    by_role: list[tuple[str, list[str]]], shared: Collection[str]
) -> type[UserConfigError]:
    """The error for the roles ``by_role`` refuses: :class:`SharedRuntimeError` if any of them
    is among ``shared``, and :class:`UserConfigError` otherwise."""
    on_shared = any(found and name in shared for name, found in by_role)
    return SharedRuntimeError if on_shared else UserConfigError


def _users_problems(
    roles: Mapping[str, Role],
    users: Mapping[str, str],
    asks: Mapping[str, tuple[str, ...]],
    rules: RuntimeRules,
) -> list[tuple[str, list[str]]]:
    """Each role :func:`_check_users_roles` checks, with why it's refused, if it is."""
    by_role = [(name, _model_problem(key, roles[name], rules)) for name, key in users.items()]
    return by_role + [
        (name, _ask_problems(name, roles[name], rules, asks[name])) for name in sorted(asks)
    ]


def _model_problem(key: str, role: Role, rules: RuntimeRules) -> list[str]:
    """Why ``role``'s model, set under ``key``, is refused, as
    :func:`~orbit.agent.domain.role_runtimes.model_problems` says with the models ``rules`` say its
    runtime takes."""
    return model_problems(key, role, rules.models.get(role.runtime))


def _ask_problems(name: str, role: Role, rules: RuntimeRules, fields: tuple[str, ...]) -> list[str]:
    """What role ``name``, ``role``, asks for in its ``fields`` that its runtime can't do, as
    :func:`~orbit.agent.domain.role_runtimes.capability_problems` says, if it's enabled and
    ``rules`` say what its runtime can do; nothing otherwise."""
    can = rules.capabilities.get(role.runtime)
    if not role.enabled or can is None:
        return []
    return capability_problems(name, role, can, fields)


def _refuse_later_settings(data: dict[str, Any]) -> None:
    """Raise :class:`ConfigError` naming the first setting of a later version of orbit that
    ``data`` sets, if it sets one."""
    setting = next(_later_settings(data), None)
    if setting is not None:
        raise ConfigError(f"{setting} {LATER_VERSION}")


def _refuse_retired_roles(roles: Mapping[str, object]) -> None:
    """Raise :class:`ConfigError` saying what became of each role of :data:`RETIRED_ROLES` the
    project file's ``roles`` table sets anything for, on a line of its own, if it sets one."""
    retired = [why for name, why in RETIRED_ROLES.items() if name in roles]
    if retired:
        raise ConfigError("\n".join(retired))


def _later_settings(data: dict[str, Any]) -> Iterator[str]:
    """The settings of a later version of orbit ``data`` sets, in order, each named as the
    reference config names it: its :data:`LATER_TABLES`."""
    return (_table_name(key, value) for key, value in data.items() if key in LATER_TABLES)


def _table_name(key: str, value: object) -> str:
    """The later version's top-level ``key``, set to ``value``, named by its first table,
    ``[key.<name>]``, or as ``[key]`` if it has none."""
    if not isinstance(value, dict):
        return f"[{key}]"
    names = [name for name, table in value.items() if isinstance(table, dict)]
    return f"[{key}.{names[0]}]" if names else f"[{key}]"


def _validated(
    data: dict[str, Any],
    personal: frozenset[str] = frozenset(),
    notices: tuple[str, ...] = (),
    models: Mapping[str, ModelAliases] = UNCHECKED.models,
) -> OrbitConfig:
    """The configuration ``data`` describes, its roles resolved, with the names of those that
    are ``personal``, the ``notices`` to tell the user and the ``models`` each runtime takes.
    Raises :class:`ConfigError` if it's invalid."""
    try:
        settings = _FileConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(validation_problems(exc)) from None
    return OrbitConfig(**dict(settings), personal=personal, notices=notices, models=dict(models))
