import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from orbit.agent.domain.config_errors import ConfigError, load_section
from orbit.protocol import DEFAULT_RUNTIME, Effort, WorkspaceLevel
from orbit.protocol.attachments import AttachmentKind
from orbit.wording import join_in_words

CLAUDE = DEFAULT_RUNTIME

KIRO = "kiro"

RUNTIME_NAMES = (CLAUDE, KIRO)


def knows_runtime(runtime: str) -> bool:
    return runtime in RUNTIME_NAMES


def known_runtimes() -> str:
    return f"this version of orbit knows the runtimes {', '.join(RUNTIME_NAMES)}."


def unknown_runtime(key: str, runtime: str) -> str:
    return f'{key} = "{runtime}": {known_runtimes()}'


@dataclass(frozen=True)
class RuntimeDescription:
    name: str
    executable: str


def word_missing_program(program: str, executable: str) -> str:
    """The question asking whether ``program``, run as ``executable``, is in the habitat's tools
    image, naming ``executable`` beside ``program`` only when the two differ."""
    named = program if program == executable else f"{program} ({executable})"
    return f"Is {named} in the habitat's tools image ([habitats] tools_image)?"


def describe_missing_executable(description: RuntimeDescription) -> str:
    return word_missing_program(f"the {description.name} CLI", description.executable)


def not_running(runtime: str) -> str:
    return f"the runtime {runtime} isn't running in this session; restart orbit to use it"


def asks_beyond(role: str, runtime: str, request: str, supported: str) -> str:
    return f"roles.{role} asks for {request}, but its runtime {runtime} {supported}."


def accepted(setting: str, levels: Sequence[str]) -> str:
    if not levels:
        return f"accepts no {setting} setting"
    listed = join_in_words([f'"{level}"' for level in levels], conjunction="or")
    return f"accepts only {setting} {listed}"


FailureKind = Literal["usage_limit", "api_unavailable"]


@dataclass(frozen=True)
class Capabilities:
    resume: bool
    usage: bool
    max_turns: bool
    workspace_levels: frozenset[WorkspaceLevel]
    web: bool
    effort: frozenset[Effort]
    attachments: frozenset[AttachmentKind]


@dataclass(frozen=True)
class Failure:
    kind: FailureKind
    resets_at: datetime | None = None
    retry: timedelta | None = None


@dataclass(frozen=True)
class FullIdRule:
    pattern: str
    described: str

    def matches(self, model: str) -> bool:
        return re.fullmatch(self.pattern, model, re.DOTALL) is not None


def starting_with(prefix: str) -> FullIdRule:
    return FullIdRule(f"{re.escape(prefix)}.*", f'starting with "{prefix}"')


@dataclass(frozen=True)
class ModelAliases:
    runtime: str
    aliases: Mapping[str, str]
    full_id: FullIdRule


class UnknownModel(ValueError):
    def __init__(self, model: str, models: ModelAliases) -> None:
        super().__init__(f'The model "{model}" doesn\'t resolve: {known_models(models)}.')
        self.model = model
        self.models = models


def known_models(models: ModelAliases) -> str:
    full = f"a full id {models.full_id.described}"
    if not models.aliases:
        return f"the runtime {models.runtime} takes {full}"
    listed = ", ".join(models.aliases)
    return f"the runtime {models.runtime} takes the aliases {listed} or {full}"


def unknown_model(key: str, model: str, models: ModelAliases) -> str:
    return f'{key} = "{model}": {known_models(models)}.'


def resolves(models: ModelAliases, model: str) -> bool:
    return model in models.aliases or models.full_id.matches(model)


def resolve_model(models: ModelAliases, model: str) -> str:
    """Raises :class:`UnknownModel`, listing the aliases, if ``model`` is neither an alias nor a
    full id."""
    if not resolves(models, model):
        raise UnknownModel(model, models)
    return models.aliases.get(model, model)


@dataclass(frozen=True)
class RuntimeRules:
    """A runtime missing from either mapping isn't checked for it."""

    capabilities: Mapping[str, Capabilities] = field(default_factory=dict)
    models: Mapping[str, ModelAliases] = field(default_factory=dict)


UNCHECKED = RuntimeRules()

ModelName = Annotated[str, StringConstraints(min_length=1)]


class _RuntimeTable(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    models: dict[ModelName, ModelName] = {}


def load_model_tables(data: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Raises :class:`ConfigError` naming each key that's invalid, or each runtime this version of
    orbit doesn't know."""
    tables = load_section(data, "runtimes", dict[str, _RuntimeTable])
    unknown = [f"runtimes.{name}: {known_runtimes()}" for name in tables if not knows_runtime(name)]
    if unknown:
        raise ConfigError("\n".join(unknown))
    return {name: dict(table.models) for name, table in tables.items()}


def model_aliases(
    package: Mapping[str, Mapping[str, str]],
    user: Mapping[str, Mapping[str, str]],
    full_ids: Mapping[str, FullIdRule],
) -> dict[str, ModelAliases]:
    return {
        name: ModelAliases(name, {**package.get(name, {}), **user.get(name, {})}, rule)
        for name, rule in full_ids.items()
    }
