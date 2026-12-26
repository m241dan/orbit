import tomllib
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.habitat_settings import ConfigNotToml
from orbit.agent.domain.habitats import LandingChange
from orbit.agent.domain.proofs import StoredProof, find_spec_candidates, find_spec_folder
from orbit.agent.domain.trees import Tree
from orbit.agent.domain.verification import FixTarget, VerificationStep, choose_compared_trees

TrackedKind = Literal["file", "executable", "symlink"]

SpecExclusion = Literal["excluded", "tracked"]


@dataclass(frozen=True)
class TrackedFile:
    """A file git tracks, by its ``path`` from the project's top level, with its ``kind`` and its
    bytes, ``data``: a symlink's are its target."""

    path: str
    kind: TrackedKind
    data: bytes


REFUSED_FOLDER_NAMES = frozenset({"", ".", "..", ".git"})


def check_spec_folder(folder: str) -> str:
    """Return ``folder``, or raise :class:`ValueError` when it isn't one folder name at the
    project's top level."""
    if "/" in folder or folder in REFUSED_FOLDER_NAMES:
        raise ValueError(f"{folder!r} isn't one folder name, without a slash, other than .git")
    return folder


def is_spec_path(path: str, folder: str) -> bool:
    return path.startswith(f"{folder}/")


def collect_carried_files(proofs: Sequence[StoredProof]) -> dict[str, str]:
    return {path: text for stored in proofs for path, text in stored.proof.files.items()}


def find_carried_files(folder: str, files: Mapping[str, str]) -> dict[str, str]:
    return {path: text for path, text in files.items() if is_spec_path(path, folder)}


def find_base_files(
    folder: str, base: Sequence[TrackedFile], carried: Collection[str]
) -> tuple[TrackedFile, ...]:
    return tuple(
        tracked
        for tracked in base
        if is_spec_path(tracked.path, folder) and tracked.path not in carried
    )


def find_inner_path(folder: str, path: str) -> str:
    return path.removeprefix(f"{folder}/")


def find_folder_files(folder: str, files: Mapping[str, str]) -> dict[str, str]:
    return {
        find_inner_path(folder, path): text
        for path, text in files.items()
        if is_spec_path(path, folder)
    }


def choose_spec_exclusion(tracked: Collection[str], folder: str) -> SpecExclusion:
    return "tracked" if any(is_spec_path(path, folder) for path in tracked) else "excluded"


def choose_guarded_folder(
    listed: Collection[str], configured: str | None, proof_count: int
) -> str | None:
    folder = find_spec_folder(listed, configured)
    is_tracked = any(is_spec_path(path, folder) for path in listed)
    return folder if is_tracked or proof_count > 0 else None


@dataclass(frozen=True)
class SpecTrees:
    """The tree the spec folder is listed at to decide whether it's guarded, ``base``, and the
    trees its changes are compared between, ``since``, every path changed between them judged."""

    base: str
    since: tuple[str, str]


@dataclass(frozen=True)
class SpecFixTrees:
    """A fix whose chain's start is known, sitting on a known base commit: its spec folder is
    listed at that start, ``base``, and its changes compared between ``since``, from the base
    commit its work sits on, judging only the paths also changed between ``chain``, from that
    start, so what a rebase brought in isn't taken for the chain's change."""

    base: str
    since: tuple[str, str]
    chain: tuple[str, str]


@dataclass(frozen=True)
class SpecUnstarted:
    """A fix whose fixed task's start is lost and whose work's base commit is unknown: its spec
    folder is listed at its own start, ``base``, and its changes can't be compared."""

    base: str


type SpecTreesChosen = SpecTrees | SpecFixTrees | SpecUnstarted


def choose_spec_trees(
    fixes: str | None,
    fixing: FixTarget | None,
    comparable: tuple[str, str],
    work_base: str | None,
) -> SpecTreesChosen:
    """The trees a claim's spec folder is decided at and compared between, ``work_base`` naming
    the base commit the work sits on, ``None`` when there's no coder tree to ask."""
    own_start, now = comparable
    if fixes is None:
        return SpecTrees(own_start, comparable)
    start, _ = choose_compared_trees(fixes, fixing, comparable)
    if work_base is None:
        return _choose_unrebased_trees(own_start, start, now)
    if isinstance(start, str):
        return SpecFixTrees(start, (work_base, now), (start, now))
    return SpecTrees(own_start, (work_base, now))


def _choose_unrebased_trees(own_start: str, start: Tree, now: str) -> SpecTreesChosen:
    if isinstance(start, str):
        return SpecTrees(start, (start, now))
    return SpecUnstarted(own_start)


def find_chain_changes(since_start: Collection[str], since_base: Sequence[str]) -> list[str]:
    return [path for path in since_base if path in since_start]


def find_spec_exclude(folder: str) -> str:
    return f"/{folder}/"


def find_spec_excludes(configured: str | None) -> tuple[str, ...]:
    return tuple(find_spec_exclude(folder) for folder in find_spec_candidates(configured))


SPEC_FOLDER_STEP = VerificationStep("Spec folder", ())

SPEC_SETTING_REFUSAL = (
    "The [spec] setting in .orbit/config.toml is Orbit's; undo your change to it."
)


def word_spec_refusal(path: str) -> str:
    return (
        f"{path} is in the spec folder, which only Orbit changes; undo your change to it. If a"
        " spec test stands in your way, appeal it with appeal_spec."
    )


def find_spec_refusal(
    folder: str,
    work: Mapping[str, str | None],
    base: Mapping[str, str],
    allowed: Mapping[str, str],
    at_base: Collection[str],
) -> str | None:
    """Why the ``work``'s changes under ``folder`` are refused, each path's text or ``None`` if
    the work hasn't it, when one matches neither the ``base``'s text nor Orbit's copy's,
    ``allowed``, deletes a file either has, or is missing at the base too, ``at_base`` naming the
    paths the base's tree has, so a name git can't be read by is refused; texts are compared
    without the whitespace at their ends."""
    return next(
        (
            word_spec_refusal(path)
            for path, text in sorted(work.items())
            if is_spec_path(path, folder)
            and (
                _is_missing(path, text, at_base)
                or not _is_kept(text, base.get(path), allowed.get(path))
            )
        ),
        None,
    )


def find_spec_changes(changed: Sequence[str], configured: str | None) -> tuple[str, ...]:
    candidates = find_spec_candidates(configured)
    return tuple(
        path for path in changed if any(is_spec_path(path, folder) for folder in candidates)
    )


def refuse_spec_change(
    change: LandingChange, configured: str | None, proofs: Sequence[StoredProof]
) -> str | None:
    """Why a landing that made ``change`` is refused: for changing the spec folder, guarded as a
    claim's is with the folder ``configured`` and the ``proofs`` the landed work carries, other
    than to the start's text or Orbit's copy's, or for changing the ``[spec]`` setting."""
    return _refuse_folder_change(change, configured, proofs) or _refuse_setting_change(change)


def _refuse_folder_change(
    change: LandingChange, configured: str | None, proofs: Sequence[StoredProof]
) -> str | None:
    folder = choose_guarded_folder(change.spec_listed, configured, len(proofs))
    if folder is None:
        return None
    allowed = find_carried_files(folder, collect_carried_files(proofs))
    base = change.spec_base
    return find_spec_refusal(folder, change.spec_files, base, allowed, base.keys())


def _refuse_setting_change(change: LandingChange) -> str | None:
    if CONFIG_PATH not in change.changed:
        return None
    return find_spec_setting_refusal(change.config_before, change.config_after)


def _is_missing(path: str, text: str | None, at_base: Collection[str]) -> bool:
    return text is None and path not in at_base


def _is_kept(text: str | None, base: str | None, allowed: str | None) -> bool:
    if text is None:
        return base is None and allowed is None
    return _is_same(text, base) or _is_same(text, allowed)


def _is_same(text: str, other: str | None) -> bool:
    return other is not None and text.strip() == other.strip()


@dataclass(frozen=True)
class SpecTable:
    """The ``[spec]`` table a config that parses holds, its ``value``, or ``None`` without one."""

    value: object


type SpecTableRead = SpecTable | ConfigNotToml


def word_config_syntax_refusal(error: str) -> str:
    return f"{CONFIG_PATH} isn't valid TOML: {error}. Fix its syntax."


def find_spec_setting_refusal(config_before: str | None, config_after: str | None) -> str | None:
    """Why the change from ``config_before`` to ``config_after`` is refused: a config after that
    doesn't parse is refused naming its TOML error, and one whose ``[spec]`` table differs from
    the base's, or that adds one to a base that doesn't parse, with :data:`SPEC_SETTING_REFUSAL`."""
    after = _read_spec_table(config_after)
    if isinstance(after, ConfigNotToml):
        return word_config_syntax_refusal(after.error)
    kept = _is_spec_kept(_read_spec_table(config_before), after.value)
    return None if kept else SPEC_SETTING_REFUSAL


def _is_spec_kept(before: SpecTableRead, after: object) -> bool:
    if isinstance(before, ConfigNotToml):
        return after is None
    return before.value == after


def _read_spec_table(config: str | None) -> SpecTableRead:
    try:
        document = tomllib.loads(config or "")
    except tomllib.TOMLDecodeError as exc:
        return ConfigNotToml(str(exc))
    return SpecTable(document.get("spec"))
