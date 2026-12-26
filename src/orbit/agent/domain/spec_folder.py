from collections.abc import Mapping, Sequence

from orbit.agent.domain.proofs import StoredProof

REFUSED_FOLDER_NAMES = frozenset({"", ".", "..", ".git"})


def check_spec_folder(folder: str) -> str:
    """Return ``folder``, or raise :class:`ValueError` when it isn't one folder name at the
    project's top level."""
    if "/" in folder or folder in REFUSED_FOLDER_NAMES:
        raise ValueError(f"{folder!r} isn't one folder name, without a slash, other than .git")
    return folder


def is_spec_path(path: str, folder: str) -> bool:
    return path.startswith(f"{folder}/")


def build_spec_copy(base: Mapping[str, str], proofs: Sequence[StoredProof]) -> dict[str, str]:
    carried = {path: text for stored in proofs for path, text in stored.proof.files.items()}
    return {**base, **carried}


def find_folder_files(folder: str, files: Mapping[str, str]) -> dict[str, str]:
    return {
        path.removeprefix(f"{folder}/"): text
        for path, text in files.items()
        if is_spec_path(path, folder)
    }


def find_spec_exclude(folder: str) -> str:
    return f"/{folder}/"
