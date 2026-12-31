from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import tomlkit
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from orbit.agent.domain.checks import CONFIG_PATH, check_relative_paths, check_steps
from orbit.agent.domain.config_errors import dotted, validation_problems
from orbit.agent.domain.egress import is_allowed, list_egress
from orbit.agent.domain.habitat_settings import (
    ConfigNotToml,
    HabitatConfig,
    HabitatSettings,
    HabitatTable,
    check_host_names,
    read_habitat_table,
)
from orbit.agent.domain.habitats import HabitatRecord, find_dockerfile
from orbit.agent.domain.skipped_settings import drop_settings, find_unknown_keys
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import HabitatAwaiting, HabitatStep, extract_title
from orbit.protocol.habitats import CONFIRMATION_DIFFERS, NOTHING_AWAITING, ConfirmRefusal
from orbit.wording import CUT_MARK, keep_head

MAX_NOTES_CHARACTERS = 4000


@dataclass(frozen=True)
class HabitatProposal:
    dockerfile_path: str
    target: str | None
    verify: tuple[VerificationStep, ...]
    allowed_hosts: tuple[str, ...]
    notes: str


@dataclass(frozen=True)
class ProposalRefused:
    argument: str
    reason: str


class _ProposedStep(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    command: tuple[str, ...]


class _Proposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    dockerfile_path: str
    target: str | None = Field(default=None, min_length=1)
    verify: tuple[_ProposedStep, ...] = ()
    allowed_hosts: tuple[str, ...] = ()
    notes: str = ""

    @field_validator("dockerfile_path")
    @classmethod
    def _check_dockerfile(cls, path: str) -> str:
        return check_relative_paths((path,))[0]

    @field_validator("verify")
    @classmethod
    def _check_verify(cls, steps: tuple[_ProposedStep, ...]) -> tuple[_ProposedStep, ...]:
        check_steps(_make_steps(steps))
        return steps

    @field_validator("allowed_hosts")
    @classmethod
    def _check_hosts(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        return check_host_names(hosts)


def _make_steps(steps: tuple[_ProposedStep, ...]) -> tuple[VerificationStep, ...]:
    return tuple(VerificationStep(step.name, step.command) for step in steps)


def read_habitat_proposal(arguments: Mapping[str, Any]) -> HabitatProposal | ProposalRefused:
    try:
        proposal = _Proposal.model_validate(dict(arguments))
    except ValidationError as exc:
        return _refuse(exc)
    return HabitatProposal(
        dockerfile_path=proposal.dockerfile_path,
        target=proposal.target,
        verify=_make_steps(proposal.verify),
        allowed_hosts=proposal.allowed_hosts,
        notes=keep_head(proposal.notes.strip(), MAX_NOTES_CHARACTERS, CUT_MARK),
    )


def word_invalid_proposal(refused: ProposalRefused) -> str:
    return f"Proposal refused: {refused.reason}"


def _refuse(error: ValidationError) -> ProposalRefused:
    problem = error.errors()[0]
    location = problem["loc"]
    return ProposalRefused(str(location[0]), f"{dotted(location)}: {problem['msg']}")


DOCKERIGNORE = ".dockerignore"

PROPOSED_KEYS = frozenset({"habitat.dockerfile", "habitat.target", "habitat.inputs"})


@dataclass(frozen=True)
class ProposalFiles:
    files: Mapping[str, str | None] = field(hash=False)


def check_proposal_files(
    changed: Mapping[str, str | None],
    proposal: HabitatProposal,
    config_before: str | None,
    config_after: str | None,
    tracked: Collection[str] = (),
) -> ProposalFiles | ProposalRefused:
    refused = (
        _check_paths(changed, proposal.dockerfile_path)
        or _check_config(config_before, config_after)
        or _check_dockerfile_present(changed, proposal.dockerfile_path, tracked)
        or _check_found_again(changed, proposal, config_after, tracked)
    )
    return refused or ProposalFiles(dict(changed))


def _check_paths(changed: Mapping[str, str | None], dockerfile: str) -> ProposalRefused | None:
    allowed = {dockerfile, DOCKERIGNORE, CONFIG_PATH}
    others = sorted(path for path in changed if path not in allowed)
    if not others:
        return None
    return ProposalRefused(
        "files",
        f"Only the habitat Dockerfile ({dockerfile}), {DOCKERIGNORE} and {CONFIG_PATH} may"
        f" change; you changed {', '.join(others)}.",
    )


def _check_config(before: str | None, after: str | None) -> ProposalRefused | None:
    keys = find_config_changes(before, after)
    if isinstance(keys, ProposalRefused):
        return keys
    refused_keys = [key for key in keys if key not in PROPOSED_KEYS]
    if not refused_keys:
        return None
    return ProposalRefused(
        "config",
        f"In {CONFIG_PATH} only [habitat]'s dockerfile, target and inputs may change; you"
        f" changed {', '.join(refused_keys)}.",
    )


def _check_dockerfile_present(
    changed: Mapping[str, str | None], dockerfile: str, tracked: Collection[str]
) -> ProposalRefused | None:
    present = changed[dockerfile] is not None if dockerfile in changed else dockerfile in tracked
    if present:
        return None
    return ProposalRefused(
        "dockerfile_path", f"{dockerfile} isn't in the repository, nor among the files you changed."
    )


def _check_found_again(
    changed: Mapping[str, str | None],
    proposal: HabitatProposal,
    config_after: str | None,
    tracked: Collection[str],
) -> ProposalRefused | None:
    config = _read_habitat_table(config_after)
    if isinstance(config, ProposalRefused):
        return config
    found = find_dockerfile(_list_files_after(changed, tracked), config.dockerfile)
    return _check_dockerfile_found(proposal, found) or _check_target_found(proposal, config)


def _read_habitat_table(config: str | None) -> HabitatConfig | ProposalRefused:
    habitat = read_habitat_table(config)
    if isinstance(habitat, ConfigNotToml):
        return _refuse_not_toml(habitat)
    table = habitat.table if isinstance(habitat, HabitatTable) else habitat.value
    try:
        return HabitatConfig.model_validate(_drop_unknown_keys(table))
    except ValidationError as exc:
        return ProposalRefused(
            "config", f"[habitat] in {CONFIG_PATH} is invalid: {validation_problems(exc)}"
        )


def _drop_unknown_keys(table: object) -> object:
    if not isinstance(table, dict):
        return table
    try:
        HabitatConfig.model_validate(table)
    except ValidationError as exc:
        return drop_settings(table, find_unknown_keys(exc.errors()))
    return table


def _list_files_after(changed: Mapping[str, str | None], tracked: Collection[str]) -> set[str]:
    kept = {path for path in tracked if path not in changed}
    return kept | {path for path, text in changed.items() if text is not None}


def _check_dockerfile_found(proposal: HabitatProposal, found: str | None) -> ProposalRefused | None:
    if found == proposal.dockerfile_path:
        return None
    return ProposalRefused(
        "config",
        f"[habitat] dockerfile in {CONFIG_PATH} must name {proposal.dockerfile_path}, so orbit"
        f" finds your Dockerfile when the workspace opens again; it finds {found or 'none'}.",
    )


def _check_target_found(proposal: HabitatProposal, config: HabitatConfig) -> ProposalRefused | None:
    if config.target == proposal.target:
        return None
    return ProposalRefused(
        "config",
        f"[habitat] target in {CONFIG_PATH} must be {proposal.target or 'unset'}, as your"
        " proposal's is, so orbit builds the same stage when the workspace opens again; it's"
        f" {config.target or 'unset'}.",
    )


def find_config_changes(before: str | None, after: str | None) -> list[str] | ProposalRefused:
    tables = _parse_configs(before, after)
    if isinstance(tables, ProposalRefused):
        return tables
    old, new = tables
    return [".".join(path) for path in _diff_tables(old, new, ())]


def _parse_configs(*configs: str | None) -> list[dict[str, Any]] | ProposalRefused:
    documents = [_read_document(config) for config in configs]
    tables = [document for document in documents if isinstance(document, dict)]
    return tables if len(tables) == len(documents) else _take_refused(documents)


def _take_refused(documents: Sequence[object]) -> ProposalRefused:
    return next(document for document in documents if isinstance(document, ProposalRefused))


def _read_document(config: str | None) -> dict[str, Any] | ProposalRefused:
    habitat = read_habitat_table(config)
    return _refuse_not_toml(habitat) if isinstance(habitat, ConfigNotToml) else habitat.document


def _refuse_not_toml(config: ConfigNotToml) -> ProposalRefused:
    return ProposalRefused("config", f"{CONFIG_PATH} isn't valid TOML: {config.error}")


type _KeyPath = tuple[str, ...]


def _diff_tables(
    old: Mapping[str, object], new: Mapping[str, object], prefix: _KeyPath
) -> list[_KeyPath]:
    return [
        key
        for name in sorted(old.keys() | new.keys())
        for key in _diff_values(old.get(name), new.get(name), (*prefix, name))
    ]


def _diff_values(old: object, new: object, key: _KeyPath) -> list[_KeyPath]:
    if old == new:
        return []
    if isinstance(old, dict | None) and isinstance(new, dict | None):
        return _diff_tables(old or {}, new or {}, key)
    return [key]


@dataclass(frozen=True)
class ProposalBases:
    base_commit: str
    start: Mapping[str, str | None] = field(hash=False)
    base: Mapping[str, str | None] = field(hash=False)


def rebase_proposal_files(
    changed: Mapping[str, str | None], bases: ProposalBases
) -> dict[str, str | None] | ProposalRefused:
    """The files ``changed`` as they land on the base ``bases`` describes, the config merged key
    by key; or refused, naming each file and key the base changed differently, so none of the
    base's changes is reverted."""
    moved = _find_moved(changed, bases)
    if moved:
        return _refuse_moved("files", ", ".join(moved), bases.base_commit)
    if CONFIG_PATH not in changed or not _has_moved(bases, CONFIG_PATH):
        return dict(changed)
    return _rebase_config(changed, bases)


def _refuse_moved(argument: str, what: str, base_commit: str) -> ProposalRefused:
    return ProposalRefused(
        argument,
        f"The base changed {what} since your copy was made from it; merge the base's latest"
        f" commit, {base_commit[:12]}, into your copy, then propose again.",
    )


def _rebase_config(
    changed: Mapping[str, str | None], bases: ProposalBases
) -> dict[str, str | None] | ProposalRefused:
    configs = (bases.start.get(CONFIG_PATH), changed[CONFIG_PATH], bases.base.get(CONFIG_PATH))
    config = _check_config_moved(*configs, bases.base_commit) or merge_config(*configs)
    if isinstance(config, ProposalRefused):
        return config
    return {**changed, CONFIG_PATH: config}


def _check_config_moved(
    start: str | None, copy: str | None, base: str | None, base_commit: str
) -> ProposalRefused | None:
    tables = _parse_configs(start, copy, base)
    if isinstance(tables, ProposalRefused):
        return tables
    old, new, latest = tables
    moved = [
        ".".join(path)
        for path in _diff_tables(old, new, ())
        if _find_value(latest, path) not in (_find_value(old, path), _find_value(new, path))
    ]
    if not moved:
        return None
    return _refuse_moved("config", f"{', '.join(moved)} in {CONFIG_PATH}", base_commit)


def _find_value(value: object, path: _KeyPath) -> object:
    if not path:
        return value
    return _find_value(value.get(path[0]) if isinstance(value, dict) else None, path[1:])


def _find_moved(changed: Mapping[str, str | None], bases: ProposalBases) -> list[str]:
    return [
        path
        for path, text in sorted(changed.items())
        if path != CONFIG_PATH and _has_moved(bases, path) and _strip(text) != bases.base.get(path)
    ]


def _has_moved(bases: ProposalBases, path: str) -> bool:
    return bases.start.get(path) != bases.base.get(path)


def _strip(text: str | None) -> str | None:
    return None if text is None else text.strip()


def merge_config(start: str | None, copy: str | None, base: str | None) -> str | ProposalRefused:
    tables = _parse_configs(start, copy, base)
    if isinstance(tables, ProposalRefused):
        return tables
    old, new, _ = tables
    merged = tomlkit.parse(base or "")
    for path in _diff_tables(old, new, ()):
        carry_key(merged, path, new)
    text = merged.as_string()
    return text if not text or text.endswith("\n") else f"{text}\n"


def carry_key(document: tomlkit.TOMLDocument, path: _KeyPath, source: Mapping[str, Any]) -> None:
    *tables, name = path
    container: Any = document
    found: Any = source
    for table in tables:
        if not isinstance(container.get(table), dict):
            container[table] = tomlkit.table()
        container = container[table]
        found = found.get(table) or {}
    if name in found:
        container[name] = found[name]
    else:
        container.pop(name, None)


def check_mirror_hosts(
    proposal: HabitatProposal, settings: HabitatSettings
) -> ProposalRefused | None:
    if settings.network != "mirrors-only":
        return None
    mirrors = list_egress(settings.mirror_hosts)
    outside = [host for host in proposal.allowed_hosts if not is_allowed(mirrors, host)]
    if not outside:
        return None
    return ProposalRefused(
        "allowed_hosts",
        "Only mirror hosts can be allowed while the network is mirrors-only:"
        f" {', '.join(outside)}.",
    )


Confirmation = Literal["confirm", "build"]


def choose_confirmation(
    proposal: HabitatProposal, record: HabitatRecord, task_checks: Sequence[VerificationStep]
) -> Confirmation:
    new_hosts = not set(proposal.allowed_hosts) <= set(record.allowed_hosts)
    new_steps = not task_checks and bool(proposal.verify) and proposal.verify != record.verify
    return "confirm" if new_hosts or new_steps else "build"


def find_new_hosts(proposal: HabitatProposal, record: HabitatRecord) -> tuple[str, ...]:
    return tuple(host for host in proposal.allowed_hosts if host not in record.allowed_hosts)


def find_new_steps(
    proposal: HabitatProposal, record: HabitatRecord
) -> tuple[VerificationStep, ...]:
    return () if proposal.verify == record.verify else proposal.verify


def show_awaiting(proposal: HabitatProposal, record: HabitatRecord) -> HabitatAwaiting:
    return HabitatAwaiting(
        dockerfile_path=proposal.dockerfile_path,
        target=proposal.target,
        verify=tuple(
            HabitatStep(name=step.name, command=step.command)
            for step in find_new_steps(proposal, record)
        ),
        allowed_hosts=find_new_hosts(proposal, record),
        notes=proposal.notes,
    )


def check_confirmation(
    awaiting: HabitatAwaiting | None,
    verify: Sequence[HabitatStep] | None,
    allowed_hosts: Sequence[str] | None,
) -> ConfirmRefusal | None:
    if awaiting is None:
        return NOTHING_AWAITING
    same_steps = tuple(verify or ()) == awaiting.verify
    same_hosts = set(allowed_hosts or ()) == set(awaiting.allowed_hosts)
    return None if same_steps and same_hosts else CONFIRMATION_DIFFERS


def confirm_record(record: HabitatRecord, proposal: HabitatProposal) -> HabitatRecord:
    return replace(
        record,
        allowed_hosts=(*record.allowed_hosts, *find_new_hosts(proposal, record)),
        verify=proposal.verify or record.verify,
    )


def restore_unconfirmed(record: HabitatRecord, unconfirmed: HabitatRecord) -> HabitatRecord:
    return replace(record, allowed_hosts=unconfirmed.allowed_hosts, verify=unconfirmed.verify)


def propose_record(record: HabitatRecord, proposal: HabitatProposal) -> HabitatRecord:
    return replace(
        record,
        source="builder",
        dockerfile_path=proposal.dockerfile_path,
        target=proposal.target,
    )


def word_landing(proposal: HabitatProposal) -> str:
    title = extract_title(proposal.notes)
    return f"Update the habitat: {title}" if title else "Update the habitat"


def word_refusal(refused: ProposalRefused) -> str:
    return f"Orbit refused your proposal: {refused.reason}"


def word_held() -> str:
    return "Your proposal waits for the owner to confirm its new hosts or verify steps."


def word_blocked(reason: str) -> str:
    return f"The proven habitat couldn't land: {reason}"


def word_unkept(error: str) -> str:
    return f"The proven habitat couldn't be kept for the task that asked for it: {error}"


def word_unsaved(error: str) -> str:
    return (
        "Orbit couldn't save the habitat's record, so it holds only until orbit opens the"
        f" workspace again: {error}"
    )


@dataclass(frozen=True)
class ProposalLanded:
    commit: str


@dataclass(frozen=True)
class ProposalLandedUnsaved:
    commit: str
    failure: str


@dataclass(frozen=True)
class ProposalKept:
    """A proven proposal kept for the task ``task_id`` that asked for it, to land with its
    change."""

    task_id: str


@dataclass(frozen=True)
class ProposalFailed:
    failure: str


@dataclass(frozen=True)
class ProposalBroke:
    failure: str


@dataclass(frozen=True)
class ProposalEnded:
    reason: str


type ProposalVerdict = (
    ProposalLanded
    | ProposalLandedUnsaved
    | ProposalKept
    | ProposalFailed
    | ProposalBroke
    | ProposalEnded
)


CREATE_PROMPT = (
    "Create the habitat: this repository has no habitat Dockerfile. Write one that can run the"
    " project's setup and checks, and propose it with propose_habitat."
)


def word_fix_prompt(failure: str) -> str:
    return (
        "Fix the habitat: its build failed.\n\n"
        f"{failure}\n\nChange the habitat Dockerfile so it builds and runs the project's setup"
        " and checks, and propose it with propose_habitat."
    )


def add_need(prompt: str, need: str) -> str:
    return f"{prompt}\n\nAlso needed: {need}"
