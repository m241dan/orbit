from collections.abc import Mapping, Sequence
from typing import get_args

from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.roles import Role
from orbit.agent.domain.runtimes import (
    UNCHECKED,
    Capabilities,
    ModelAliases,
    RuntimeRules,
    accepted,
    asks_beyond,
    known_models,
    knows_runtime,
    resolves,
    unknown_model,
    unknown_runtime,
)
from orbit.protocol import INVALID, Effort, Settings, WorkspaceLevel

WORKSPACE_LEVELS: tuple[WorkspaceLevel, ...] = get_args(WorkspaceLevel)

EFFORTS: tuple[Effort, ...] = get_args(Effort)


def runtime_roles(roles: Mapping[str, Role]) -> dict[str, tuple[str, ...]]:
    runtimes: dict[str, list[str]] = {}
    for name, role in roles.items():
        if role.enabled:
            runtimes.setdefault(role.runtime, []).append(name)
    return {runtime: tuple(names) for runtime, names in runtimes.items()}


def runtime_problems(roles: Mapping[str, Role], rules: RuntimeRules = UNCHECKED) -> list[str]:
    return [
        problem for name, role in roles.items() for problem in _role_problems(name, role, rules)
    ]


def _role_problems(name: str, role: Role, rules: RuntimeRules) -> list[str]:
    if not knows_runtime(role.runtime):
        return [unknown_runtime(f"roles.{name}.runtime", role.runtime)]
    problems = model_problems(f"roles.{name}.model", role, rules.models.get(role.runtime))
    can = rules.capabilities.get(role.runtime)
    if role.enabled and can is not None:
        problems += capability_problems(name, role, can)
    return problems


def model_problems(key: str, role: Role, models: ModelAliases | None) -> list[str]:
    if role.model is None or models is None or resolves(models, role.model):
        return []
    return [unknown_model(key, role.model, models)]


ASKS = ("tools.workspace", "tools.web", "effort", "conversation")


def capability_problems(
    name: str, role: Role, capabilities: Capabilities, fields: Sequence[str] = ASKS
) -> list[str]:
    found = {
        "tools.workspace": _workspace_ask(role.workspace_level, capabilities),
        "tools.web": _web_ask(role.web, capabilities.web),
        "effort": _level_ask("effort", role.effort, capabilities.effort, EFFORTS),
        "conversation": _conversation_ask(role.conversation, capabilities.resume),
    }
    asks = [ask for field in ASKS if field in fields for ask in found[field]]
    return [asks_beyond(name, role.runtime, request, supported) for request, supported in asks]


def _conversation_ask(conversation: bool, resume: bool) -> list[tuple[str, str]]:
    return (
        [("conversation = true", "doesn't support resume")] if conversation and not resume else []
    )


def _tools_asks(
    level: WorkspaceLevel, web: bool, capabilities: Capabilities
) -> list[tuple[str, str]]:
    return _workspace_ask(level, capabilities) + _web_ask(web, capabilities.web)


def _workspace_ask(level: WorkspaceLevel, capabilities: Capabilities) -> list[tuple[str, str]]:
    return _level_ask("workspace_level", level, capabilities.workspace_levels, WORKSPACE_LEVELS)


def _web_ask(web: bool, supported: bool) -> list[tuple[str, str]]:
    return [("web = true", "doesn't support web access")] if web and not supported else []


def _level_ask(
    setting: str, level: str | None, supported: frozenset[str], levels: Sequence[str]
) -> list[tuple[str, str]]:
    if level is None or level in supported:
        return []
    shown = [each for each in levels if each in supported]
    return [(f'{setting} "{level}"', accepted(setting, shown))]


def check_model(name: str, model: str | None, models: ModelAliases | None) -> None:
    """Raises :class:`Refused`, coded ``invalid``, unless ``models`` resolve ``model``; no model, or
    no ``models``, isn't refused."""
    if model is None or models is None or resolves(models, model):
        return
    raise Refused(INVALID, f"{name}'s model \"{model}\" doesn't resolve: {known_models(models)}.")


def check_settings(name: str, runtime: str, settings: Settings, capabilities: Capabilities) -> None:
    """Raises :class:`Refused`, coded ``invalid``, if ``settings`` ask for what ``capabilities``
    don't accept; an effort left unset isn't refused."""
    asks = _tools_asks(settings.workspace_level, settings.web, capabilities)
    asks += _level_ask("effort", settings.effort, capabilities.effort, EFFORTS)
    if asks:
        request, supported = asks[0]
        message = f"Role {name}'s runtime {runtime} {supported}, so it can't take {request}."
        raise Refused(INVALID, message)
