from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

ProofKind = Literal["test", "rule"]
ProofRecordState = Literal["confirmed", "landed", "retired"]


@dataclass(frozen=True)
class Proof:
    session_id: str
    review: str
    finding: str
    commit: str
    kind: ProofKind
    files: Mapping[str, str]
    command: tuple[str, ...]
    place: str | None
    note: str
    output: str
    at: datetime
    state: ProofRecordState = "confirmed"


@dataclass(frozen=True)
class StoredProof:
    id: int
    proof: Proof


SPEC_FOLDER = "spec"
FALLBACK_SPEC_FOLDER = "orbit-spec"
SPEC_MARKER = "orbit.toml"
BUG_REGRESSION_FOLDER = "bug-regression"
LINT_FOLDER = "lint"


def find_spec_folder(tracked: Collection[str], configured: str | None = None) -> str:
    if configured is not None:
        return configured
    is_foreign = any(path.startswith(f"{SPEC_FOLDER}/") for path in tracked) and (
        f"{SPEC_FOLDER}/{SPEC_MARKER}" not in tracked
    )
    return FALLBACK_SPEC_FOLDER if is_foreign else SPEC_FOLDER


def find_kind_folder(spec_folder: str, kind: ProofKind) -> str:
    return f"{spec_folder}/{BUG_REGRESSION_FOLDER if kind == 'test' else LINT_FOLDER}"
