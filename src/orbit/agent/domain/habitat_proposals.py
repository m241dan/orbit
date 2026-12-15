"""The habitat builder's proposals: what a ``propose_habitat`` call's arguments must hold, read
into a proposal orbit can build, prove and land, or refused naming the argument at fault; which
files a proposal may change, which hosts it may name in ``mirrors-only``, whether it waits for
the owner's confirmation, how it ends, and the
prompts of the builder's tasks."""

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
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import HabitatAwaiting, HabitatStep, extract_title
from orbit.protocol.habitats import CONFIRMATION_DIFFERS, NOTHING_AWAITING, ConfirmRefusal
from orbit.wording import keep_head

NOTES_LIMIT = 4000
"""The most characters of a proposal's notes orbit keeps; longer notes are cut to this."""

_CUT = "\n[… cut]"


@dataclass(frozen=True)
class HabitatProposal:
    """A habitat the builder proposes: its Dockerfile at ``dockerfile_path``, relative to the
    repository's root, built to its stage ``target`` (none for the last), proven by the
    ``verify`` steps while the repository configures no task checks, reaching the
    ``allowed_hosts`` beyond those configured, and the builder's ``notes`` for the owner."""

    dockerfile_path: str
    target: str | None
    verify: tuple[VerificationStep, ...]
    allowed_hosts: tuple[str, ...]
    notes: str


@dataclass(frozen=True)
class ProposalRefused:
    """Why a ``propose_habitat`` call is refused: its ``argument`` at fault, and the ``reason``,
    saying where in it and why."""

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
    """The verification steps ``steps`` propose, each in no set."""
    return tuple(VerificationStep(step.name, step.command) for step in steps)


def read_habitat_proposal(arguments: Mapping[str, Any]) -> HabitatProposal | ProposalRefused:
    """The proposal a ``propose_habitat`` call's ``arguments`` make, its notes cut to
    :data:`NOTES_LIMIT`; or why it's refused, naming the first argument at fault."""
    try:
        proposal = _Proposal.model_validate(dict(arguments))
    except ValidationError as exc:
        return _refuse(exc)
    return HabitatProposal(
        dockerfile_path=proposal.dockerfile_path,
        target=proposal.target,
        verify=_make_steps(proposal.verify),
        allowed_hosts=proposal.allowed_hosts,
        notes=keep_head(proposal.notes.strip(), NOTES_LIMIT, _CUT),
    )


def word_invalid_proposal(refused: ProposalRefused) -> str:
    """What the builder is told of a ``propose_habitat`` call whose arguments are
    ``refused``."""
    return f"Proposal refused: {refused.reason}"


def _refuse(error: ValidationError) -> ProposalRefused:
    """The refusal naming ``error``'s first problem: its argument, where in it, and why."""
    problem = error.errors()[0]
    location = problem["loc"]
    return ProposalRefused(str(location[0]), f"{dotted(location)}: {problem['msg']}")


DOCKERIGNORE = ".dockerignore"
"""The file a proposal may change beside its Dockerfile and the project's config."""

PROPOSED_KEYS = frozenset({"habitat.dockerfile", "habitat.target", "habitat.inputs"})
"""The keys of the project's config a proposal may change, dotted."""


@dataclass(frozen=True)
class ProposalFiles:
    """The ``files`` a proposal changes, by path from the repository's root: each one's text,
    or none for one it deletes."""

    files: Mapping[str, str | None] = field(hash=False)


def check_proposal_files(
    changed: Mapping[str, str | None],
    proposal: HabitatProposal,
    config_before: str | None,
    config_after: str | None,
    tracked: Collection[str] = (),
) -> ProposalFiles | ProposalRefused:
    """The files ``changed`` (by path, their text, or none for one deleted) that ``proposal``
    lands, or why it's refused, listing every offender: a file other than its Dockerfile,
    :data:`DOCKERIGNORE` and :data:`CONFIG_PATH`; a key of the config, parsed from
    ``config_before`` and ``config_after`` (none for no config), other than
    :data:`PROPOSED_KEYS`; a Dockerfile neither among those changed nor ``tracked`` at the
    base; or a Dockerfile or target other than those ``config_after``'s ``[habitat]`` finds,
    so the landed habitat is detected the same when the workspace opens again."""
    refused = (
        _check_paths(changed, proposal.dockerfile_path)
        or _check_config(config_before, config_after)
        or _check_dockerfile_present(changed, proposal.dockerfile_path, tracked)
        or _check_found_again(changed, proposal, config_after, tracked)
    )
    return refused or ProposalFiles(dict(changed))


def _check_paths(changed: Mapping[str, str | None], dockerfile: str) -> ProposalRefused | None:
    """Why the files ``changed`` are refused, naming each but ``dockerfile``,
    :data:`DOCKERIGNORE` and :data:`CONFIG_PATH`; none if there are no others."""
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
    """Why the config's change from ``before`` to ``after`` is refused, naming each key but
    :data:`PROPOSED_KEYS` it changes, or as it isn't TOML; none if it changes no other."""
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
    """Why a proposal naming ``dockerfile`` is refused when the files ``changed`` leave none
    there, it being neither written by them nor ``tracked``; none if it's there."""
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
    """Why ``proposal`` is refused when ``config_after``, TOML text or none for no config, and
    the files ``tracked`` at the base as ``changed`` leave them, wouldn't find its Dockerfile
    and target, naming the ``[habitat]`` key to set; none if they would."""
    config = _read_habitat_table(config_after)
    if isinstance(config, ProposalRefused):
        return config
    found = find_dockerfile(_list_files_after(changed, tracked), config.dockerfile)
    return _check_dockerfile_found(proposal, found) or _check_target_found(proposal, config)


def _read_habitat_table(config: str | None) -> HabitatConfig | ProposalRefused:
    """The ``[habitat]`` table of ``config``, TOML text or none for no config; or the refusal
    of one that isn't TOML or is invalid."""
    habitat = read_habitat_table(config)
    if isinstance(habitat, ConfigNotToml):
        return _refuse_not_toml(habitat)
    table = habitat.table if isinstance(habitat, HabitatTable) else habitat.value
    try:
        return HabitatConfig.model_validate(table)
    except ValidationError as exc:
        return ProposalRefused(
            "config", f"[habitat] in {CONFIG_PATH} is invalid: {validation_problems(exc)}"
        )


def _list_files_after(changed: Mapping[str, str | None], tracked: Collection[str]) -> set[str]:
    """The files there are once ``changed`` (by path, their text, or none for one deleted)
    land over those ``tracked``."""
    kept = {path for path in tracked if path not in changed}
    return kept | {path for path, text in changed.items() if text is not None}


def _check_dockerfile_found(proposal: HabitatProposal, found: str | None) -> ProposalRefused | None:
    """Why ``proposal`` is refused when detection would find the Dockerfile ``found`` rather
    than its own; none if it would find its own."""
    if found == proposal.dockerfile_path:
        return None
    return ProposalRefused(
        "config",
        f"[habitat] dockerfile in {CONFIG_PATH} must name {proposal.dockerfile_path}, so orbit"
        f" finds your Dockerfile when the workspace opens again; it finds {found or 'none'}.",
    )


def _check_target_found(proposal: HabitatProposal, config: HabitatConfig) -> ProposalRefused | None:
    """Why ``proposal`` is refused when ``config``'s target isn't its own; none if it is."""
    if config.target == proposal.target:
        return None
    return ProposalRefused(
        "config",
        f"[habitat] target in {CONFIG_PATH} must be {proposal.target or 'unset'}, as your"
        " proposal's is, so orbit builds the same stage when the workspace opens again; it's"
        f" {config.target or 'unset'}.",
    )


def find_config_changes(before: str | None, after: str | None) -> list[str] | ProposalRefused:
    """The dotted keys whose values differ between the configs ``before`` and ``after``, each
    TOML text or none for no config, a table's keys compared one by one; or the refusal of a
    config that isn't TOML."""
    tables = _parse_configs(before, after)
    if isinstance(tables, ProposalRefused):
        return tables
    old, new = tables
    return [".".join(path) for path in _diff_tables(old, new, ())]


def _parse_configs(*configs: str | None) -> list[dict[str, Any]] | ProposalRefused:
    """The tables of ``configs``, each TOML text or none for no config; or the refusal of the
    first that isn't TOML."""
    documents = [_read_document(config) for config in configs]
    tables = [document for document in documents if isinstance(document, dict)]
    return tables if len(tables) == len(documents) else _find_refusal(documents)


def _find_refusal(documents: Sequence[object]) -> ProposalRefused:
    """The first refusal among ``documents``, which hold one."""
    return next(document for document in documents if isinstance(document, ProposalRefused))


def _read_document(config: str | None) -> dict[str, Any] | ProposalRefused:
    """The table of ``config``, TOML text or none for no config; or the refusal of one that
    isn't TOML."""
    habitat = read_habitat_table(config)
    return _refuse_not_toml(habitat) if isinstance(habitat, ConfigNotToml) else habitat.document


def _refuse_not_toml(config: ConfigNotToml) -> ProposalRefused:
    """The refusal of ``config``, a config that isn't TOML."""
    return ProposalRefused("config", f"{CONFIG_PATH} isn't valid TOML: {config.error}")


type _KeyPath = tuple[str, ...]


def _diff_tables(
    old: Mapping[str, object], new: Mapping[str, object], prefix: _KeyPath
) -> list[_KeyPath]:
    """The keys, under ``prefix``, whose values differ between the tables ``old`` and ``new``,
    each as the names of the tables leading to it and its own."""
    return [
        key
        for name in sorted(old.keys() | new.keys())
        for key in _diff_values(old.get(name), new.get(name), (*prefix, name))
    ]


def _diff_values(old: object, new: object, key: _KeyPath) -> list[_KeyPath]:
    """The keys, at or under ``key``, whose values differ between ``old`` and ``new``, either
    none for a key missing: those within, when both are tables or missing, else ``key``."""
    if old == new:
        return []
    if isinstance(old, dict | None) and isinstance(new, dict | None):
        return _diff_tables(old or {}, new or {}, key)
    return [key]


@dataclass(frozen=True)
class ProposalBases:
    """The files a proposal's copy changed, as the ``start`` commit it shares with the base has
    them and as the base's latest commit, ``base_commit``, has them (``base``): by path, each
    one's text, its ends stripped, or none where that commit doesn't track it."""

    base_commit: str
    start: Mapping[str, str | None] = field(hash=False)
    base: Mapping[str, str | None] = field(hash=False)


def rebase_proposal_files(
    changed: Mapping[str, str | None], bases: ProposalBases
) -> dict[str, str | None] | ProposalRefused:
    """The files ``changed`` (by path, their text, or none for one deleted) as they land on the
    base ``bases`` describes: each as the copy has it where the base hasn't changed it since
    the copy's start, and :data:`CONFIG_PATH` as the base has it with the keys the copy changed
    set as the copy has them; or why they're refused, naming every other file, and every key of
    the config the copy changed, that the base changed differently since then, so none of the
    base's changes is reverted."""
    moved = _find_moved(changed, bases)
    if moved:
        return _refuse_moved("files", ", ".join(moved), bases.base_commit)
    if CONFIG_PATH not in changed or not _has_moved(bases, CONFIG_PATH):
        return dict(changed)
    return _rebase_config(changed, bases)


def _refuse_moved(argument: str, what: str, base_commit: str) -> ProposalRefused:
    """The refusal, of ``argument``, of a proposal changing ``what`` the base, now at
    ``base_commit``, changed too, telling the builder to merge it."""
    return ProposalRefused(
        argument,
        f"The base changed {what} since your copy was made from it; merge the base's latest"
        f" commit, {base_commit[:12]}, into your copy, then propose again.",
    )


def _rebase_config(
    changed: Mapping[str, str | None], bases: ProposalBases
) -> dict[str, str | None] | ProposalRefused:
    """The files ``changed`` with :data:`CONFIG_PATH` merged onto the base ``bases`` describes;
    or why they're refused, naming every key the base changed otherwise since the start."""
    configs = (bases.start.get(CONFIG_PATH), changed[CONFIG_PATH], bases.base.get(CONFIG_PATH))
    config = _check_config_moved(*configs, bases.base_commit) or merge_config(*configs)
    if isinstance(config, ProposalRefused):
        return config
    return {**changed, CONFIG_PATH: config}


def _check_config_moved(
    start: str | None, copy: str | None, base: str | None, base_commit: str
) -> ProposalRefused | None:
    """Why the config ``copy`` is refused, naming each key it changed since ``start`` that
    ``base``, at ``base_commit``, changed to another value too, or as one isn't TOML; none if
    the base changed no such key."""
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
    """The value at ``path`` within ``value``; none where a key is missing or not a table."""
    if not path:
        return value
    return _find_value(value.get(path[0]) if isinstance(value, dict) else None, path[1:])


def _find_moved(changed: Mapping[str, str | None], bases: ProposalBases) -> list[str]:
    """The files ``changed``, but :data:`CONFIG_PATH`, that the base changed since the copy's
    start, as ``bases`` has them, to other than the copy's text."""
    return [
        path
        for path, text in sorted(changed.items())
        if path != CONFIG_PATH and _has_moved(bases, path) and _strip(text) != bases.base.get(path)
    ]


def _has_moved(bases: ProposalBases, path: str) -> bool:
    """Whether the base changed ``path`` since the copy's start, as ``bases`` has them."""
    return bases.start.get(path) != bases.base.get(path)


def _strip(text: str | None) -> str | None:
    """``text`` with its ends stripped; none for none."""
    return None if text is None else text.strip()


def merge_config(start: str | None, copy: str | None, base: str | None) -> str | ProposalRefused:
    """The config ``base`` with each key ``copy`` changed since ``start`` set as ``copy`` has it,
    or removed where ``copy`` has none, the rest of ``base``, comments included, kept; each TOML
    text or none for no config. Or the refusal of one that isn't TOML."""
    tables = _parse_configs(start, copy, base)
    if isinstance(tables, ProposalRefused):
        return tables
    old, new, _ = tables
    merged = tomlkit.parse(base or "")
    for path in _diff_tables(old, new, ()):
        _carry_key(merged, path, new)
    text = merged.as_string()
    return text if not text or text.endswith("\n") else f"{text}\n"


def _carry_key(document: tomlkit.TOMLDocument, path: _KeyPath, source: Mapping[str, Any]) -> None:
    """Set the key at ``path`` in ``document`` as ``source`` has it, making the tables leading
    to it, or remove it where ``source`` has none."""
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
    """Why ``proposal`` is refused as the habitat ``settings`` say: in ``mirrors-only``, it
    names hosts beyond their ``mirror_hosts``, matched as the gateway's proxy matches hosts,
    each listed; none in any other mode, or when it names none beyond them."""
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
"""Whether a proposal waits for the owner's confirmation before it's built, or is built now."""


def choose_confirmation(
    proposal: HabitatProposal, record: HabitatRecord, task_checks: Sequence[VerificationStep]
) -> Confirmation:
    """Whether ``proposal`` waits for the owner: it names hosts beyond ``record``'s, or verify
    steps other than ``record``'s while the repository has no ``task_checks``."""
    new_hosts = not set(proposal.allowed_hosts) <= set(record.allowed_hosts)
    new_steps = not task_checks and bool(proposal.verify) and proposal.verify != record.verify
    return "confirm" if new_hosts or new_steps else "build"


def find_new_hosts(proposal: HabitatProposal, record: HabitatRecord) -> tuple[str, ...]:
    """The hosts ``proposal`` names beyond ``record``'s, in its order."""
    return tuple(host for host in proposal.allowed_hosts if host not in record.allowed_hosts)


def find_new_steps(
    proposal: HabitatProposal, record: HabitatRecord
) -> tuple[VerificationStep, ...]:
    """The verify steps ``proposal`` names, if they aren't ``record``'s; none if they are."""
    return () if proposal.verify == record.verify else proposal.verify


def show_awaiting(proposal: HabitatProposal, record: HabitatRecord) -> HabitatAwaiting:
    """How frontends are shown ``proposal``, awaiting the owner's confirmation of what it adds
    to ``record``: its Dockerfile, target and notes, its verify steps unless they're
    ``record``'s, and only its hosts beyond ``record``'s."""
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
    """Why confirming the ``verify`` steps and ``allowed_hosts`` (none for none) of the proposal
    ``awaiting`` is refused: none awaits, or they differ from its, the steps in order and the
    hosts in any; none if they're its."""
    if awaiting is None:
        return NOTHING_AWAITING
    same_steps = tuple(verify or ()) == awaiting.verify
    same_hosts = set(allowed_hosts or ()) == set(awaiting.allowed_hosts)
    return None if same_steps and same_hosts else CONFIRMATION_DIFFERS


def confirm_record(record: HabitatRecord, proposal: HabitatProposal) -> HabitatRecord:
    """``record`` once the owner confirmed ``proposal``: its new hosts joining ``record``'s,
    and its verify steps, if it names any, becoming ``record``'s."""
    return replace(
        record,
        allowed_hosts=(*record.allowed_hosts, *find_new_hosts(proposal, record)),
        verify=proposal.verify or record.verify,
    )


def propose_record(record: HabitatRecord, proposal: HabitatProposal) -> HabitatRecord:
    """``record`` as ``proposal`` would have it: from the builder, its Dockerfile and target."""
    return replace(
        record,
        source="builder",
        dockerfile_path=proposal.dockerfile_path,
        target=proposal.target,
    )


def word_landing(proposal: HabitatProposal) -> str:
    """The message of the commit landing ``proposal``: its notes' first line, if any."""
    title = extract_title(proposal.notes)
    return f"Update the habitat: {title}" if title else "Update the habitat"


def word_refusal(refused: ProposalRefused) -> str:
    """What the builder is told of its proposal's files, ``refused``."""
    return f"Orbit refused your proposal: {refused.reason}"


def word_held() -> str:
    """Why a proposal waits: the owner confirms its new hosts or verify steps first."""
    return "Your proposal waits for the owner to confirm its new hosts or verify steps."


def word_blocked(reason: str) -> str:
    """Why a proven proposal didn't land, as ``reason`` says."""
    return f"The proven habitat couldn't land: {reason}"


def word_unsaved(error: str) -> str:
    """Why a landed habitat holds only until orbit opens its workspace again: its record
    couldn't be saved, as ``error`` says."""
    return (
        "Orbit couldn't save the habitat's record, so it holds only until orbit opens the"
        f" workspace again: {error}"
    )


@dataclass(frozen=True)
class ProposalLanded:
    """The proposal was proven and landed as ``commit``."""

    commit: str


@dataclass(frozen=True)
class ProposalLandedUnsaved:
    """The proposal was proven and landed as ``commit``, but the habitat's record couldn't be
    saved, as ``failure`` says."""

    commit: str
    failure: str


@dataclass(frozen=True)
class ProposalFailed:
    """The proposal was refused, or its build or proof failed, as ``failure`` says; the builder
    may try again."""

    failure: str


@dataclass(frozen=True)
class ProposalBroke:
    """The proposal failed, as ``failure`` says, on the last attempt: the habitat is broken."""

    failure: str


@dataclass(frozen=True)
class ProposalEnded:
    """The proposal ended the task without landing, for ``reason``: it waits for the owner's
    confirmation, or its landing was blocked."""

    reason: str


type ProposalVerdict = (
    ProposalLanded | ProposalLandedUnsaved | ProposalFailed | ProposalBroke | ProposalEnded
)
"""How orbit took a proposal: landed, its record saved or not, failed with attempts left, broke
the habitat, or ended the task without landing."""


CREATE_PROMPT = (
    "Create the habitat: this repository has no habitat Dockerfile. Write one that can run the"
    " project's setup and checks, and propose it with propose_habitat."
)
"""The prompt of the builder's task queued when a workspace opens with no habitat Dockerfile."""


def word_fix_prompt(failure: str) -> str:
    """The prompt of the builder's task queued when a build orbit started broke with
    ``failure``."""
    return (
        "Fix the habitat: its build failed.\n\n"
        f"{failure}\n\nChange the habitat Dockerfile so it builds and runs the project's setup"
        " and checks, and propose it with propose_habitat."
    )


def add_need(prompt: str, need: str) -> str:
    """``prompt``, a builder's task's, asking for ``need`` too."""
    return f"{prompt}\n\nAlso needed: {need}"
