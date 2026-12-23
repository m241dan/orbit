from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator
from pydantic_core import ErrorDetails

from orbit.agent.domain.config_errors import (
    ConfigError,
    dotted,
    refuse_removed_tables,
)
from orbit.agent.domain.role_lanes import role_clashes, with_enabled_consults
from orbit.agent.domain.roles import (
    DEPTH_DESCRIPTION,
    ONLY_THE_PLANNER,
    ROLE_KEYS,
    ROLE_TABLES,
    Role,
    RoleName,
    find_depth_problems,
    list_removed_fields,
    old_tools_problems,
)
from orbit.agent.domain.runtimes import knows_runtime, unknown_runtime
from orbit.protocol import PLANNER, Effort, PlannerDepth

LayerName = Literal["default", "package", "user", "project"]

BELONGS_IN_PROJECT = (
    "belongs in the project's .orbit/config.toml; the user config sets only a role's model,"
    " effort and runtime, and the planner's depth"
)

_DEPTH: TypeAdapter[PlannerDepth] = TypeAdapter(PlannerDepth)

PROJECT_TABLES = ("skills", "triggers")


@dataclass(frozen=True)
class Layer:
    name: LayerName
    path: str | None = None

    def __str__(self) -> str:
        return self.name if self.path is None else f"{self.name} {self.path}"


DEFAULT = Layer("default")

PACKAGE = Layer("package")


class RoleFields(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model: str | None = Field(
        default=None, description="The model the role's agents run, an alias or a full id."
    )
    effort: Effort | None = Field(
        default=None, description="How hard the role's agents think, as its runtime takes it."
    )
    runtime: str | None = Field(
        default=None, description="The runtime the role's agents run on, such as claude or kiro."
    )


class PlannerFields(RoleFields):
    depth: PlannerDepth | None = Field(
        default=None, description=f"{DEPTH_DESCRIPTION}; over the project's."
    )


MACHINE_FIELDS = frozenset(RoleFields.model_fields)

MERGING_NEEDS = frozenset({"verify", "workspace"})


@dataclass(frozen=True)
class UserRoles:
    layer: Layer
    every: RoleFields = field(default_factory=RoleFields)
    named: Mapping[str, RoleFields] = field(default_factory=dict)
    personal: Mapping[str, Role] = field(default_factory=dict)
    servers: object = field(default_factory=dict)


NO_USER_ROLES = UserRoles(Layer("user"))


@dataclass(frozen=True)
class ProjectRoles:
    layer: Layer
    roles: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MergedRoles:
    tables: dict[str, Any]
    layers: dict[str, dict[str, Layer]]
    personal: frozenset[str]
    replaced: tuple[str, ...]


class UserConfigError(ConfigError):
    """The user config is at fault; the caller names the file."""


class SharedRuntimeError(UserConfigError):
    pass


class PersonalRoleError(UserConfigError):
    pass


class _UserConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    roles: dict[str, Any] = {}


class _UserRoles(BaseModel):
    model_config = ConfigDict(frozen=True)

    every: RoleFields
    named: dict[RoleName, RoleFields]
    planner: dict[str, PlannerFields]
    personal: dict[RoleName, Role]


def load_user_roles(data: dict[str, Any], layer: Layer, built_in: Collection[str]) -> UserRoles:
    """Raises :class:`ConfigError` naming each key at fault when ``data``, the user config's
    contents, sets a removed table, a project's table or an invalid role field."""
    refuse_removed_tables(data)
    _refuse_project_tables(data)
    given = _roles_table(data)
    if outdated := [*old_tools_problems(given), *list_removed_fields(given)]:
        raise ConfigError("\n".join(outdated))
    if misplaced := _misplaced_depths(given):
        raise ConfigError("\n".join(misplaced))
    try:
        table = _UserConfig.model_validate(data).roles
        roles = _UserRoles.model_validate(_sorted(table, built_in))
    except ValidationError as exc:
        raise ConfigError(_user_role_problems(exc)) from None
    named = {**roles.named, **roles.planner}
    user = UserRoles(layer, roles.every, named, roles.personal, data.get("mcp", {}))
    if problems := _unknown_runtimes(user):
        raise ConfigError("\n".join(problems))
    return user


def _refuse_project_tables(data: dict[str, Any]) -> None:
    project_tables = [table for table in PROJECT_TABLES if table in data]
    if project_tables:
        raise ConfigError(f"{project_tables[0]}: {BELONGS_IN_PROJECT}")


def _roles_table(data: dict[str, Any]) -> dict[str, Any]:
    roles = data.get("roles", {})
    return roles if isinstance(roles, dict) else {}


def _misplaced_depths(table: dict[str, Any]) -> list[str]:
    every = [] if isinstance(table.get("depth", {}), dict) else ["roles.depth"]
    named = [f"roles.{name}.depth" for name in _tables_with_depth(table) if name != PLANNER]
    return [f"{key}: {ONLY_THE_PLANNER}" for key in every + named]


def _tables_with_depth(table: dict[str, Any]) -> list[str]:
    return [
        name for name, fields in table.items() if isinstance(fields, dict) and "depth" in fields
    ]


def _unknown_runtimes(roles: UserRoles) -> list[str]:
    given = {"roles.runtime": roles.every.runtime}
    given |= {f"roles.{name}.runtime": fields.runtime for name, fields in roles.named.items()}
    given |= {f"roles.{name}.runtime": role.runtime for name, role in roles.personal.items()}
    return [
        unknown_runtime(key, runtime)
        for key, runtime in given.items()
        if runtime is not None and not knows_runtime(runtime)
    ]


def with_runtime(user: UserRoles, runtime: str | None) -> UserRoles:
    if runtime is None:
        return user
    return replace(user, every=user.every.model_copy(update={"runtime": runtime}))


def runs_on_shared_runtime(name: str, user: UserRoles, layers: Mapping[str, Layer]) -> bool:
    return layers.get("runtime") == user.layer and "runtime" not in _users_own(name, user)


def _sorted(table: dict[str, Any], built_in: Collection[str]) -> dict[str, dict[str, Any]]:
    every = {key: value for key, value in table.items() if not isinstance(value, dict)}
    tables = {key: value for key, value in table.items() if isinstance(value, dict)}
    return {"every": every, **_role_tables(tables, built_in)}


def _role_tables(
    tables: dict[str, dict[str, Any]], built_in: Collection[str]
) -> dict[str, dict[str, Any]]:
    personal = {name: fields for name, fields in tables.items() if _defines(name, fields, built_in)}
    named = {name: fields for name, fields in tables.items() if name not in personal}
    return {**_planner_apart(named), "personal": personal}


def _planner_apart(named: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    others = {name: fields for name, fields in named.items() if name != PLANNER}
    planner = {name: fields for name, fields in named.items() if name == PLANNER}
    return {"named": others, "planner": planner}


def _defines(name: str, fields: dict[str, Any], built_in: Collection[str]) -> bool:
    return name not in built_in and not fields.keys() <= _user_fields(name).model_fields.keys()


def _user_fields(name: str) -> type[RoleFields]:
    return PlannerFields if name == PLANNER else RoleFields


def _user_role_problems(error: ValidationError) -> str:
    problems = []
    for problem in error.errors():
        if problem["type"] == "default_factory_not_called":
            continue
        table, *rest = problem["loc"]
        problems.append(f"{dotted(('roles', *rest))}: {_why(problem, table)}")
    return "\n".join(problems)


def _why(problem: ErrorDetails, table: int | str) -> str:
    if problem["type"] == "extra_forbidden" and table != "personal":
        return BELONGS_IN_PROJECT
    return problem["msg"]


class _Roles(BaseModel):
    model_config = ConfigDict(frozen=True)

    roles: dict[RoleName, Role]

    @field_validator("roles")
    @classmethod
    def _consulting_enabled(cls, roles: dict[str, Role]) -> dict[str, Role]:
        return with_enabled_consults(roles)


def merge_roles(package: Mapping[str, Role], user: UserRoles, project: ProjectRoles) -> MergedRoles:
    """The roles of every layer, each field the most specific layer's, the ``user``'s planner
    depth over the ``project``'s, left unvalidated.

    Raises :class:`ConfigError` naming ``roles.planner.depth`` when the ``project`` gives the
    planner a depth it doesn't have that the ``user``'s depth hides.
    """
    _check_hidden_depth(user, project)
    effective, replaced = _personal_in_effect(user, project)
    personal = effective.personal
    names = [*package, *personal, *(name for name in project.roles if name not in package)]
    tables: dict[str, Any] = {}
    layers: dict[str, dict[str, Layer]] = {}
    for name in names:
        tables[name], layers[name] = _resolved(name, package.get(name), effective, project)
    return MergedRoles(tables, layers, frozenset(personal), replaced)


def check_personal(merged: MergedRoles) -> None:
    """Raises :class:`PersonalRoleError` when the personal roles among the ``merged`` ones break a
    rule across the roles the others keep; an invalid role is left for the caller to report."""
    try:
        roles = _Roles.model_validate({"roles": merged.tables}).roles
    except ValidationError:
        return
    _check_personal(roles, merged.personal)


def replaced_note(name: str) -> str:
    return f"The project's role {name} replaces your personal role of that name."


def _check_hidden_depth(user: UserRoles, project: ProjectRoles) -> None:
    given = project.roles.get(PLANNER, {})
    if _planners_depth(user) is None or not isinstance(given, dict) or "depth" not in given:
        return
    try:
        _DEPTH.validate_python(given["depth"])
    except ValidationError as exc:
        problems = [f"roles.{PLANNER}.depth: {problem['msg']}" for problem in exc.errors()]
        raise ConfigError("\n".join(problems)) from None


def _personal_in_effect(
    user: UserRoles, project: ProjectRoles
) -> tuple[UserRoles, tuple[str, ...]]:
    replaced = tuple(name for name in user.personal if name in project.roles)
    personal = {name: role for name, role in user.personal.items() if name not in replaced}
    return replace(user, personal=personal), replaced


def _check_personal(roles: Mapping[str, Role], personal: Collection[str]) -> None:
    problems = _role_problems(roles)
    others = {name: role for name, role in roles.items() if name not in personal}
    if problems and not _role_problems(others):
        raise PersonalRoleError(f"roles: {'; '.join(problems)}")


def _role_problems(roles: Mapping[str, Role]) -> list[str]:
    return role_clashes(roles) + find_depth_problems(roles)


def _resolved(
    name: str, built_in: Role | None, user: UserRoles, project: ProjectRoles
) -> tuple[Any, dict[str, Layer]]:
    given = project.roles.get(name, {})
    if not isinstance(given, dict):
        return given, {}
    fields: dict[str, Any] = {} if built_in is None else _flat(built_in.model_dump())
    layers = dict.fromkeys(ROLE_KEYS, DEFAULT)
    for layer, values in _layered(name, built_in, user, project.layer, given):
        flat = _flat(values)
        fields |= flat
        layers |= dict.fromkeys(flat, layer)
    return _merging_worked_out(_nested(fields), layers, given)


def _flat(fields: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for field_name, given in fields.items()
        for key, value in _split_table(field_name, given)
    }


def _split_table(name: str, value: Any) -> list[tuple[str, Any]]:
    if name in ROLE_TABLES and isinstance(value, dict):
        return [(f"{name}.{key}", each) for key, each in value.items()]
    return [(name, value)]


def _nested(flat: Mapping[str, Any]) -> dict[str, Any]:
    plain = {key: value for key, value in flat.items() if "." not in key}
    tables = {table: _table_fields(flat, table) for table in ROLE_TABLES}
    return {**{table: fields for table, fields in tables.items() if fields}, **plain}


def _table_fields(flat: Mapping[str, Any], table: str) -> dict[str, Any]:
    prefix = f"{table}."
    return {
        key.removeprefix(prefix): value for key, value in flat.items() if key.startswith(prefix)
    }


def _merging_worked_out(
    fields: dict[str, Any], layers: dict[str, Layer], given: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Layer]]:
    if "merge" in given or given.keys().isdisjoint(MERGING_NEEDS):
        return fields, layers
    worked_out = {key: value for key, value in fields.items() if key != "merge"}
    return worked_out, layers | {"merge": DEFAULT}


def _layered(
    name: str, built_in: Role | None, user: UserRoles, project: Layer, given: dict[str, Any]
) -> list[tuple[Layer, dict[str, Any]]]:
    package = {} if built_in is None else _fields_set(built_in)
    return [
        (PACKAGE, package),
        (user.layer, user.every.model_dump(exclude_none=True)),
        (user.layer, _users_own(name, user)),
        (project, given),
        (user.layer, _users_depth(name, user)),
    ]


def _users_depth(name: str, user: UserRoles) -> dict[str, Any]:
    depth = _planners_depth(user)
    return {"depth": depth} if name == PLANNER and depth is not None else {}


def _planners_depth(user: UserRoles) -> PlannerDepth | None:
    planner = user.named.get(PLANNER)
    return planner.depth if isinstance(planner, PlannerFields) else None


def _users_own(name: str, user: UserRoles) -> dict[str, Any]:
    personal = user.personal.get(name)
    if personal is not None:
        return _fields_set(personal)
    own = user.named.get(name, RoleFields())
    return own.model_dump(include=set(MACHINE_FIELDS), exclude_none=True)


def _fields_set(role: Role) -> dict[str, Any]:
    return role.model_dump(exclude_unset=True)
