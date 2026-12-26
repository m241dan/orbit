from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from orbit.agent.domain.checks import VerificationSet
from orbit.agent.domain.config import LIMIT_KEYS, OrbitConfig
from orbit.agent.domain.layers import DEFAULT, PACKAGE, Layer
from orbit.agent.domain.mcp_servers import McpServer
from orbit.agent.domain.roles import ROLE_KEYS, Role, names_file, role_setting
from orbit.agent.domain.skills import SkillLibrary, SkillMapping
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import REVIEW_ROLES

MCP_KEY = "tools.mcp"

ROLE_CELL = "role"
TASK_CELL = "task"
REVIEWED_TASK_CELL = "reviewed task"
MAPPED_CELL = "mapped"
NEVER_CELL = "—"


@dataclass(frozen=True)
class Written:
    layer: Layer
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ConfigSources:
    config: OrbitConfig
    role_layers: Mapping[str, Mapping[str, Layer]]
    project: Written
    user: Written
    package_files: Mapping[str, str]
    trigger_layers: Mapping[str, Mapping[str, Layer]] = field(default_factory=dict)
    template_files: Mapping[str, str] = field(default_factory=dict)
    server_layers: Mapping[str, Mapping[str, Layer]] = field(default_factory=dict)


@dataclass(frozen=True)
class Instructions:
    text: str
    file: str | None

    @property
    def lines(self) -> int:
        return len(self.text.splitlines())


@dataclass(frozen=True)
class SkillFileText:
    text: str

    @property
    def lines(self) -> int:
        return len(self.text.splitlines())


@dataclass(frozen=True)
class Setting:
    value: Any
    layer: Layer


type ConfigReport = dict[str, Setting]


@dataclass(frozen=True)
class SkillMap:
    roles: tuple[str, ...]
    cells: Mapping[str, Mapping[str, str]]


class UnknownKey(LookupError):
    pass


def config_report(sources: ConfigSources, tables: Mapping[str, BaseModel]) -> ConfigReport:
    config, project = sources.config, sources.project
    report = _limits(config, project) | _roles(sources) | _triggers(sources)
    report |= _steps(config.verification.steps, project)
    report |= _verification_sets(config.verification.sets, project) | _setup(config, project)
    report |= _report_habitat(config, project) | _table("spec", config.spec, project)
    report |= _skills(config.skills, project) | _servers(sources)
    report |= _skill_files(config.skill_library)
    for name, table in tables.items():
        report |= _table(name, table, sources.user)
    return report


def subtree(report: ConfigReport, key: str) -> ConfigReport:
    """The settings of ``report`` at or under the dotted ``key``. Raises :class:`UnknownKey` when
    there are none."""
    parts = key_parts(key)
    found = {
        name: value for name, value in report.items() if key_parts(name)[: len(parts)] == parts
    }
    if not found:
        raise UnknownKey(f"No setting {key} in orbit's configuration.")
    return found


def key_parts(key: str) -> list[str]:
    if key.startswith("skill_files."):
        return key.split(".", 2)
    return key.split(".")


def _limits(config: OrbitConfig, project: Written) -> ConfigReport:
    return {
        key: Setting(getattr(config, key), _layer(key in project.data, project))
        for key in LIMIT_KEYS
    }


def _roles(sources: ConfigSources) -> ConfigReport:
    report: ConfigReport = {}
    for name in sources.config.roles:
        layers = sources.role_layers[name]
        for key in ROLE_KEYS:
            report[f"roles.{name}.{key}"] = Setting(_role_field(name, key, sources), layers[key])
    return report


def _role_field(name: str, key: str, sources: ConfigSources) -> Any:
    role = sources.config.roles[name]
    if key == MCP_KEY:
        return [grant.model_dump(mode="json") for grant in role.tools.mcp]
    if key != "instructions":
        return role_setting(role, key)
    given = _given_instructions(name, sources.role_layers[name][key], sources)
    return Instructions(role.instructions, given if names_file(given) else None)


def _given_instructions(name: str, layer: Layer, sources: ConfigSources) -> str:
    if layer == PACKAGE:
        return sources.package_files[name]
    written = sources.user if layer.name == "user" else sources.project
    given: str = written.data["roles"][name]["instructions"]
    return given


def _triggers(sources: ConfigSources) -> ConfigReport:
    return {
        f"triggers.{name}.{key}": Setting(
            _trigger_field(name, key, sources), sources.trigger_layers[name][key]
        )
        for name in sources.config.triggers
        for key in Trigger.model_fields
    }


def _trigger_field(name: str, key: str, sources: ConfigSources) -> Any:
    value = getattr(sources.config.triggers[name], key)
    if key != "prompt" or value is None:
        return value
    given = _given_prompt(name, sources.trigger_layers[name][key], sources)
    return Instructions(value, given if names_file(given) else None)


def _given_prompt(name: str, layer: Layer, sources: ConfigSources) -> str:
    if layer == PACKAGE:
        return sources.template_files.get(name, "")
    given: str = sources.project.data["triggers"][name]["prompt"]
    return given


def _steps(steps: tuple[VerificationStep, ...], project: Written) -> ConfigReport:
    layer = _layer(_sets(project.data, "verification", "steps"), project)
    if not steps:
        return {"verification.steps": Setting(steps, layer)}
    report: ConfigReport = {}
    for number, step in enumerate(steps, start=1):
        report[f"verification.steps.{number}.name"] = Setting(step.name, layer)
        report[f"verification.steps.{number}.command"] = Setting(step.command, layer)
        report[f"verification.steps.{number}.set"] = Setting(step.set, layer)
        report[f"verification.steps.{number}.narrows"] = Setting(step.narrows, layer)
    return report


def _verification_sets(sets: Mapping[str, VerificationSet], project: Written) -> ConfigReport:
    verification = project.data.get("verification", {})
    if not sets:
        return {"verification.sets": Setting({}, _layer("sets" in verification, project))}
    given = verification["sets"]
    return {
        f"verification.sets.{name}.{key}": Setting(
            getattr(table, key), _layer(_sets(given, name, key), project)
        )
        for name, table in sets.items()
        for key in VerificationSet.model_fields
    }


def _setup(config: OrbitConfig, project: Written) -> ConfigReport:
    if config.setup is None:
        return {"setup": Setting(None, DEFAULT)}
    return _table("setup", config.setup, project)


def _report_habitat(config: OrbitConfig, project: Written) -> ConfigReport:
    if config.habitat is None:
        return {"habitat": Setting(None, DEFAULT)}
    return _table("habitat", config.habitat, project)


def _skills(mappings: tuple[SkillMapping, ...], project: Written) -> ConfigReport:
    layer = _layer("skills" in project.data, project)
    if not mappings:
        return {"skills": Setting(mappings, layer)}
    report: ConfigReport = {}
    for number, mapping in enumerate(mappings, start=1):
        report[f"skills.{number}.paths"] = Setting(mapping.paths, layer)
        report[f"skills.{number}.use"] = Setting(mapping.use, layer)
    return report


def _servers(sources: ConfigSources) -> ConfigReport:
    servers = sources.config.mcp
    if not servers:
        return {"mcp": Setting({}, _layer("mcp" in sources.project.data, sources.project))}
    return {
        f"mcp.{name}.{key}": Setting(getattr(server, key), sources.server_layers[name][key])
        for name, server in servers.items()
        for key in McpServer.model_fields
    }


def _skill_files(library: SkillLibrary) -> ConfigReport:
    return {
        f"skill_files.{name}.{path}": Setting(SkillFileText(file.text), file.layer)
        for name, skill in library.skills.items()
        for path, file in sorted(skill.files.items())
    }


def _table(name: str, table: BaseModel, written: Written) -> ConfigReport:
    return {
        f"{name}.{key}": Setting(
            getattr(table, key), _layer(_sets(written.data, name, key), written)
        )
        for key in type(table).model_fields
    }


def _sets(data: Mapping[str, Any], table: str, key: str) -> bool:
    given = data.get(table)
    return isinstance(given, Mapping) and key in given


def _layer(given: bool, written: Written) -> Layer:
    return written.layer if given else DEFAULT


def skill_map(config: OrbitConfig) -> SkillMap:
    mapped = {name for mapping in config.skills for name in mapping.use}
    cells = {
        skill: {
            name: skill_cell(name, role, skill, mapped=skill in mapped)
            for name, role in config.roles.items()
        }
        for skill in config.skill_library.skills
    }
    return SkillMap(tuple(config.roles), cells)


def skill_cell(name: str, role: Role, skill: str, *, mapped: bool) -> str:
    if skill in role.skills:
        return ROLE_CELL
    if mapped:
        return MAPPED_CELL
    return NEVER_CELL if role.conversation else _task_cell(name)


def _task_cell(name: str) -> str:
    return REVIEWED_TASK_CELL if name in REVIEW_ROLES else TASK_CELL
