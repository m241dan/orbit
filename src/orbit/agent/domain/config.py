from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from pydantic_core import PydanticCustomError

from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.checks import ConfiguredChecks, Setup, VerificationConfig, check_sets
from orbit.agent.domain.config_errors import (
    ConfigError,
    dotted,
    refuse_removed_tables,
    validation_problems,
)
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
from orbit.agent.domain.skipped_settings import (
    Kept,
    SettingPath,
    drop_settings,
    drop_unknown_roles,
    find_held_server,
    find_unknown_keys,
    hold_servers,
    skip_unknown_tables,
    word_held_calls,
    word_skipped,
)
from orbit.agent.domain.spec_folder import check_spec_folder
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


class SpecConfig(_Config):
    folder: str | None = Field(
        default=None,
        description=(
            "The folder at the project's top level that holds Orbit's proofs; unset, spec, or"
            " orbit-spec when the project has a spec folder of its own."
        ),
    )

    @field_validator("folder")
    @classmethod
    def _check_folder(cls, folder: str | None) -> str | None:
        return None if folder is None else check_spec_folder(folder)


class _FileConfig(_Config):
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
        description=(
            "Fresh-agent fix tasks queued for each failing step of a task's chain, for each merge"
            " hold, and for a hidden scenario before the owner is told it still fails."
        ),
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
    scenario_slots: int = Field(
        default=1, gt=0, description="How many scenario writers run at once, in their own lane."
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
    proofs_per_review: int = Field(
        default=_REVIEW_LIMITS.proofs,
        ge=0,
        description="Findings of one review a prover reproduces before the merge pass; 0, none.",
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
    spec: SpecConfig = Field(
        default=SpecConfig(), description="Where the project keeps the proofs Orbit runs."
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
            proofs=self.proofs_per_review,
            super_suggestions=self.super_review_suggestions,
            super_sample=self.super_review_sample,
            knowledge_sample=self.knowledge_review_sample,
            slots=self.review_slots,
        )


LIMIT_KEYS = tuple(
    key
    for key in _FileConfig.model_fields
    if key not in {"roles", "triggers", "verification", "setup", "habitat", "skills", "mcp", "spec"}
)

SUPER_REVIEW_EVERY_MOVING = (
    "super_review_every is moving to [triggers.super-review] every; set it there."
)


class OrbitConfig(_FileConfig):
    personal: frozenset[str] = frozenset()
    skipped: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    models: dict[str, ModelAliases] = {}
    skill_library: SkillLibrary = SkillLibrary()

    @property
    def checks(self) -> ConfiguredChecks:
        verification = self.verification
        return ConfiguredChecks(
            verification.task_checks,
            verification.check_sets,
            self.setup,
            self.triggers,
            verification.test_paths,
            self.skipped,
        )


@dataclass(frozen=True)
class Package:
    """What orbit ships that a configuration is resolved over: its ``roles`` and ``triggers``, by
    name, in order, the triggers' prompts as their templates' text."""

    roles: Mapping[str, Role]
    triggers: Mapping[str, Trigger] = field(default_factory=dict)


def load_config(
    data: dict[str, Any],
    built_in: Mapping[str, Role],
    user: UserRoles = NO_USER_ROLES,
    path: str | None = None,
    rules: RuntimeRules = UNCHECKED,
) -> OrbitConfig:
    """The configuration ``data`` describes over ``user``'s roles and the ``built_in`` ones, with
    no triggers but those ``data`` sets. Raises as :func:`load_layered` does."""
    return load_layered(data, Package(built_in), user, path, rules).config


@dataclass(frozen=True)
class LayeredConfig:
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
    """The configuration ``data``, the project file at ``path``, describes over ``user``'s roles
    and the ``package``'s, with the layer each role's, trigger's and server's field came from.

    Skips each role table of ``data`` for a role neither the ``package`` nor ``user`` has and
    without instructions, each trigger table for a trigger the ``package`` doesn't ship and
    without an event, each key no setting has, and each unknown role a project role consults or
    a trigger names, with a warning in ``skipped``.
    Raises :class:`ConfigError` when ``data`` sets a removed or a retired setting, or is invalid,
    naming every key it skipped after the problems;
    :class:`PersonalRoleError` when the personal roles are at fault; and
    :class:`UserConfigError` when the user config's models, personal roles' servers or server
    overrides are.
    """
    _refuse_outdated(data)
    kept = _skip_unknown(data, package, user)
    known, skipped = kept.value, kept.skipped
    with _name_skipped(skipped):
        roles = known.get("roles", {})
        if not isinstance(roles, dict):
            return LayeredConfig(_validated(known, skipped=skipped), {})
        project = Layer("project", path)
        merged = merge_roles(package.roles, user, ProjectRoles(project, roles))
        check_personal(merged)
        triggers = merge_triggers(package.triggers, project, known.get("triggers", {}))
        servers = merge_servers(known.get("mcp", {}), project, user)
        replaced = tuple(replaced_note(name) for name in merged.replaced)
        notes = replaced + _alias_notices(known)
        tables = {
            **known,
            "roles": merged.tables,
            "triggers": triggers.tables,
            "mcp": servers.tables,
        }
        validated = _validated(tables, merged.personal, notes, rules.models, skipped)
        config, trigger_layers = _with_alias(validated, known, triggers.layers, project)
        check_sets(config.verification)
        check_triggers(
            config.triggers,
            config.roles,
            config.verification.set_names,
            config.verification.background_set_names,
        )
        _check_runtimes(config, merged, user, rules)
        check_role_servers(config.mcp, config.roles, _users_servers(merged, user))
        return LayeredConfig(
            _with_set_notices(config), merged.layers, trigger_layers, servers.layers
        )


@contextmanager
def _name_skipped(skipped: tuple[str, ...]) -> Iterator[None]:
    try:
        yield
    except UserConfigError:
        raise
    except ConfigError as exc:
        raise ConfigError("\n".join((str(exc), *skipped))) from None


def _refuse_outdated(data: dict[str, Any]) -> None:
    refuse_removed_tables(data)
    refuse_removed_values(data.get("triggers"))
    roles = data.get("roles", {})
    if not isinstance(roles, dict):
        return
    _refuse_retired_roles(roles)
    if outdated := [*old_tools_problems(roles), *list_removed_fields(roles)]:
        raise ConfigError("\n".join(outdated))


def _skip_unknown(data: dict[str, Any], package: Package, user: UserRoles) -> Kept[dict[str, Any]]:
    others = {*package.roles, *user.personal}
    tables = skip_unknown_tables(data, others, package.triggers)
    unknown = _find_unknown_keys(tables.value)
    held = hold_servers(drop_settings(tables.value, unknown), unknown)
    keys = tuple(_word_skipped(tables.value, key) for key in unknown)
    named = drop_unknown_roles(held, others)
    return Kept(named.value, tables.skipped + keys + named.skipped)


def _find_unknown_keys(data: dict[str, Any]) -> tuple[SettingPath, ...]:
    try:
        _FileConfig.model_validate(data)
    except ValidationError as exc:
        return find_unknown_keys(exc.errors())
    return ()


def _word_skipped(data: dict[str, Any], key: SettingPath) -> str:
    warning = word_skipped(dotted(key))
    server = find_held_server(data, key)
    return warning if server is None else f"{warning} {word_held_calls(server)}"


def _users_servers(merged: MergedRoles, user: UserRoles) -> frozenset[str]:
    return frozenset(
        name for name, layers in merged.layers.items() if layers.get("tools.mcp") == user.layer
    )


def _with_set_notices(config: OrbitConfig) -> OrbitConfig:
    verification = config.verification
    unrun = note_unrun_sets(
        config.triggers, verification.set_names, verification.background_set_names
    )
    return config.model_copy(update={"notes": (*config.notes, *unrun)})


def _alias_notices(data: dict[str, Any]) -> tuple[str, ...]:
    return (SUPER_REVIEW_EVERY_MOVING,) if "super_review_every" in data else ()


def _with_alias(
    config: OrbitConfig,
    data: dict[str, Any],
    layers: dict[str, dict[str, Layer]],
    project: Layer,
) -> tuple[OrbitConfig, dict[str, dict[str, Layer]]]:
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
    update: dict[str, Any] = {"model": None} if name in users else {}
    return role.model_copy(update={**update, "enabled": False} if name in asks else update)


def _check_projects_roles(
    roles: Mapping[str, Role],
    project_set: Mapping[str, Role],
    asks: Mapping[str, tuple[str, ...]],
    rules: RuntimeRules,
) -> None:
    problems = runtime_problems(project_set, rules) + [
        problem
        for name, fields in asks.items()
        for problem in _ask_problems(name, roles[name], rules, _others(fields))
    ]
    if problems:
        raise ConfigError("\n".join(problems))


def _others(fields: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(field for field in ASKS if field not in fields)


def _users_models(merged: MergedRoles, user: UserRoles) -> dict[str, str]:
    return {
        name: _users_model_key(name, user)
        if layers.get("model") == user.layer
        else f"roles.{name}.model"
        for name, layers in merged.layers.items()
        if layers.get("model") == user.layer
        or (layers.get("runtime") == user.layer and not _project_sets(layers, ("model",)))
    }


def _users_asks(merged: MergedRoles, user: UserRoles) -> dict[str, tuple[str, ...]]:
    owned = {
        name: _unset_asks(layers)
        for name, layers in merged.layers.items()
        if layers.get("runtime") == user.layer
    }
    return {name: fields for name, fields in owned.items() if fields}


def _unset_asks(layers: Mapping[str, Layer]) -> tuple[str, ...]:
    return tuple(field for field in ASKS if not _project_sets(layers, (field,)))


def _project_sets(layers: Mapping[str, Layer], fields: tuple[str, ...]) -> bool:
    return any(field in layers and layers[field].name == "project" for field in fields)


def _users_model_key(name: str, user: UserRoles) -> str:
    own = user.personal.get(name) or user.named.get(name, RoleFields())
    return f"roles.{name}.model" if own.model is not None else "roles.model"


def _check_users_roles(
    roles: Mapping[str, Role],
    users: Mapping[str, str],
    asks: Mapping[str, tuple[str, ...]],
    rules: RuntimeRules,
    shared: Collection[str] = (),
) -> None:
    by_role = _users_problems(roles, users, asks, rules)
    problems = dict.fromkeys(problem for _, found in by_role for problem in found)
    if not problems:
        return
    raise _users_error(by_role, shared)("\n".join(problems))


def _users_error(
    by_role: list[tuple[str, list[str]]], shared: Collection[str]
) -> type[UserConfigError]:
    on_shared = any(found and name in shared for name, found in by_role)
    return SharedRuntimeError if on_shared else UserConfigError


def _users_problems(
    roles: Mapping[str, Role],
    users: Mapping[str, str],
    asks: Mapping[str, tuple[str, ...]],
    rules: RuntimeRules,
) -> list[tuple[str, list[str]]]:
    by_role = [(name, _model_problem(key, roles[name], rules)) for name, key in users.items()]
    return by_role + [
        (name, _ask_problems(name, roles[name], rules, asks[name])) for name in sorted(asks)
    ]


def _model_problem(key: str, role: Role, rules: RuntimeRules) -> list[str]:
    return model_problems(key, role, rules.models.get(role.runtime))


def _ask_problems(name: str, role: Role, rules: RuntimeRules, fields: tuple[str, ...]) -> list[str]:
    can = rules.capabilities.get(role.runtime)
    if not role.enabled or can is None:
        return []
    return capability_problems(name, role, can, fields)


def _refuse_retired_roles(roles: Mapping[str, object]) -> None:
    retired = [why for name, why in RETIRED_ROLES.items() if name in roles]
    if retired:
        raise ConfigError("\n".join(retired))


def _validated(
    data: dict[str, Any],
    personal: frozenset[str] = frozenset(),
    notes: tuple[str, ...] = (),
    models: Mapping[str, ModelAliases] = UNCHECKED.models,
    skipped: tuple[str, ...] = (),
) -> OrbitConfig:
    try:
        settings = _FileConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(validation_problems(exc)) from None
    return OrbitConfig(
        **dict(settings),
        personal=personal,
        skipped=skipped,
        notes=notes,
        models=dict(models),
    )
