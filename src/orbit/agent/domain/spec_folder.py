from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.proofs import StoredProof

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


def find_spec_exclude(folder: str) -> str:
    return f"/{folder}/"
