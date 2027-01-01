from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from orbit.agent.domain.appeals import (
    AgreedChanges,
    SpecBase,
    list_folder_rule_files,
    list_repair_files,
    list_test_proofs,
)
from orbit.agent.domain.proofs import (
    BUG_REGRESSION_FOLDER,
    LINT_FOLDER,
    ProofKind,
    ProofsUnread,
    StoredProof,
    build_kind_folder,
    is_spec_path,
)
from orbit.agent.domain.proving import (
    MAX_PROOF_FILES,
    NO_HIDDEN,
    RULE_HIDDEN,
    CopyFilesRefused,
    is_repository_path,
    pick_copy_files,
    refuse_proof_reuse,
    refuse_variant_paths,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tool_arguments import (
    read_optional_strings,
    read_strings,
    read_text,
    read_words,
)
from orbit.wording import CUT_MARK, keep_head

MAX_REPAIR_NOTE_CHARACTERS = 2000

NO_APPEAL = "Name the appeal you repair, such as A1."
NO_REPAIR_FILES = "Name the files you edited, as a list of their paths."
NO_REPAIR_NOTE = "Say what you changed and why, as note."
NO_REFERRAL_REASON = "Say why the repair would change what the test means, as reason."
TOO_MANY_REPAIR_FILES = f"A repair edits at most {MAX_PROOF_FILES} files."
NO_REPAIRS = "Orbit isn't taking repairs."
NOT_REPAIRING = "Only a prover repairing an appeal can call repair_proof or refer_appeal."
REPAIRING_ONLY = (
    "You repair an appeal, not a finding: hand your repair in with repair_proof, or pass the"
    " appeal to the planner with refer_appeal."
)


@dataclass(frozen=True)
class RepairRequest:
    """A prover's repair of ``appeal``'s test: the ``files`` it edited, its ``note``, and the
    files of the test's new hidden variant, ``hidden``, none to give it none."""

    appeal: str
    files: tuple[str, ...]
    note: str
    hidden: tuple[str, ...] = ()


@dataclass(frozen=True)
class VariantChange:
    """The hidden variant a repair leaves the stored proof ``proof``: ``hidden``'s files, in place
    of its old one, or none, dropping it."""

    proof: int
    hidden: Mapping[str, str]


@dataclass(frozen=True)
class Referral:
    appeal: str
    reason: str


@dataclass(frozen=True)
class RepairSubject:
    """What a repair of a spec test may edit and how Orbit confirms it: its ``kind``, the
    ``files`` it may edit, the ``command`` running it, the ``texts`` of its proof's files in
    Orbit's copy, and the reviewed commit its proof must still fail at, ``commit``, while that
    proof hasn't landed; none for a test already in the folder, run on the coder's work."""

    test: str
    kind: ProofKind
    files: tuple[str, ...]
    command: tuple[str, ...]
    texts: Mapping[str, str]
    commit: str | None = None
    proof: StoredProof | None = None


@dataclass(frozen=True)
class VariantPlace:
    """Where a repair's new hidden variant is judged: the ``spec_folder``, the ``tracked`` files
    of the commit the repair's copy holds and the paths the session's proofs ``kept``."""

    spec_folder: str
    tracked: Collection[str]
    kept: Collection[str]


@dataclass(frozen=True)
class RepairCopy:
    """Orbit's copy of the spec folder as a repair is judged against it: its ``texts`` by path,
    and the ``commands`` running each subfolder."""

    texts: Mapping[str, str | None]
    commands: Mapping[str, tuple[str, ...]]


def read_repair_request(arguments: Mapping[str, Any]) -> RepairRequest | ArgumentsRefused:
    appeal = read_words(arguments, "appeal")
    files = tuple(dict.fromkeys(read_strings(arguments, "files")))
    note = keep_head(read_text(arguments, "note").strip(), MAX_REPAIR_NOTE_CHARACTERS, CUT_MARK)
    hidden = read_optional_strings(arguments, "hidden")
    refusal = (
        _refuse_appeal(appeal)
        or _refuse_repair_files(files)
        or _refuse_unnoted(note)
        or _refuse_hidden_paths(hidden)
    )
    if refusal is not None:
        return ArgumentsRefused(refusal)
    return RepairRequest(appeal, files, note, tuple(dict.fromkeys(hidden or ())))


def read_referral(arguments: Mapping[str, Any]) -> Referral | ArgumentsRefused:
    appeal = read_words(arguments, "appeal")
    reason = keep_head(read_text(arguments, "reason").strip(), MAX_REPAIR_NOTE_CHARACTERS, CUT_MARK)
    refusal = _refuse_appeal(appeal) or (None if reason else NO_REFERRAL_REASON)
    return ArgumentsRefused(refusal) if refusal is not None else Referral(appeal, reason)


def _refuse_appeal(appeal: str) -> str | None:
    return None if appeal else NO_APPEAL


def _refuse_unnoted(note: str) -> str | None:
    return None if note else NO_REPAIR_NOTE


def _refuse_repair_files(files: tuple[str, ...]) -> str | None:
    if not files:
        return NO_REPAIR_FILES
    if len(files) > MAX_PROOF_FILES:
        return TOO_MANY_REPAIR_FILES
    return _refuse_outside_paths(files)


def _refuse_hidden_paths(hidden: tuple[str, ...] | None) -> str | None:
    if hidden is None:
        return None
    return _refuse_outside_paths(hidden) if hidden else NO_HIDDEN


def _refuse_outside_paths(paths: tuple[str, ...]) -> str | None:
    outside = next((path for path in paths if not is_repository_path(path)), None)
    return None if outside is None else f"{outside!r} isn't a relative path inside the repository."


def choose_repair_subject(
    test: str,
    base: SpecBase,
    proofs: Sequence[StoredProof],
    copy: RepairCopy,
    session: Sequence[StoredProof] | ProofsUnread,
) -> RepairSubject | str:
    """What a repair of ``test`` is, from the spec folder at the ``base``, the carried
    ``proofs``, Orbit's ``copy`` and ``session``, the session's proofs holding ``test``: the
    carried proof holding it, run as it's stored, or else a rule of the folder's lint folder, run
    by the command of the session's rule proof holding it, or a test of the folder, run by its
    subfolder's command; or why Orbit can't confirm one, the reason ``session`` gives when it's a
    rule and they couldn't be read."""
    held = list_test_proofs(proofs, test)
    if held:
        proof = held[0].proof
        files = list_repair_files(test, proofs, base)
        commit = proof.commit if proof.state == "confirmed" else None
        known = _select_texts(tuple(proof.files), copy.texts)
        return RepairSubject(test, proof.kind, files, proof.command, known, commit, held[0])
    subfolder = _find_subfolder(test, base.folder)
    if subfolder == LINT_FOLDER:
        return _choose_rule_subject(test, base, session, copy.texts)
    command = copy.commands.get(subfolder)
    if command is None:
        return word_no_command(test, subfolder)
    return RepairSubject(test, "test", (test,), command, _select_texts((test,), copy.texts))


def _choose_rule_subject(
    test: str,
    base: SpecBase,
    session: Sequence[StoredProof] | ProofsUnread,
    texts: Mapping[str, str | None],
) -> RepairSubject | str:
    files = list_folder_rule_files(test, base)
    if not files:
        return word_no_examples(test)
    if isinstance(session, ProofsUnread):
        return session.reason
    command = find_rule_command(test, session)
    if command is None:
        return word_no_rule_command(test)
    return RepairSubject(test, "rule", files, command, _select_texts(files, texts))


def find_rule_command(test: str, session: Sequence[StoredProof]) -> tuple[str, ...] | None:
    """The command running only the rule ``test`` belongs to: that of the newest of the
    ``session``'s rule proofs, landed or confirmed, holding it; none when no such proof does."""
    commands = [
        stored.proof.command
        for stored in list_test_proofs(session, test)
        if stored.proof.kind == "rule" and stored.proof.state != "retired"
    ]
    return commands[-1] if commands else None


def _find_subfolder(test: str, folder: str) -> str:
    in_lint = is_spec_path(test, build_kind_folder(folder, "rule"))
    return LINT_FOLDER if in_lint else BUG_REGRESSION_FOLDER


def _select_texts(paths: Sequence[str], texts: Mapping[str, str | None]) -> dict[str, str]:
    return {path: text for path in paths if (text := texts.get(path)) is not None}


def refuse_repair_files(files: Collection[str], subject: RepairSubject) -> str | None:
    """Why a repair naming ``files`` is refused: it names a file other than the appealed test's."""
    stray = next((path for path in files if path not in subject.files), None)
    return None if stray is None else word_not_appealed(stray, subject)


def check_repair_texts(
    files: Sequence[str], changed: Mapping[str, str | None]
) -> dict[str, str] | str:
    """The new texts of ``files``, read from the copy's ``changed`` files; or why one is
    missing."""
    missing = next((path for path in files if changed.get(path) is None), None)
    if missing is not None:
        return f"{missing} isn't among your copy's changes; edit the test, then name it."
    return {path: text for path in files if (text := changed.get(path)) is not None}


def refuse_repair_variant(
    hidden: Sequence[str], subject: RepairSubject, place: VariantPlace
) -> str | None:
    """Why ``hidden`` can't be the new hidden variant of ``subject``'s test, refused as a new
    proof's variant is at ``place``; none when no variant is given."""
    if not hidden:
        return None
    if subject.kind == "rule":
        return RULE_HIDDEN
    if subject.proof is None:
        return word_no_variant_proof(subject.test)
    files = tuple(subject.proof.proof.files)
    return refuse_variant_paths(
        hidden, files, place.spec_folder, place.tracked
    ) or refuse_proof_reuse(hidden, place.kept)


def pick_variant_files(
    hidden: Sequence[str],
    subject: RepairSubject,
    texts: Mapping[str, str],
    changed: Mapping[str, str | None],
) -> dict[str, str] | CopyFilesRefused:
    """The texts of the new hidden variant's files ``hidden``, read from the copy's ``changed``
    files; refused as a new proof's files are, the repaired test's, ``subject``'s with the new
    ``texts`` over them, counted with the variant's."""
    repaired = {**subject.texts, **texts}
    variant = {path: changed.get(path) for path in hidden}
    picked = pick_copy_files((*repaired, *hidden), {**repaired, **variant}, "proof")
    if isinstance(picked, CopyFilesRefused):
        return picked
    return {path: picked[path] for path in hidden}


def lay_over_agreed(agreed: AgreedChanges, texts: Mapping[str, str]) -> dict[str, str | None]:
    """The files a repair's run on the coder's work holds: the changes already ``agreed`` for its
    task, beneath the repaired test's own new ``texts``, which win on the same path."""
    return {**agreed, **texts}


def choose_run_files(
    subject: RepairSubject, texts: Mapping[str, str], agreed: AgreedChanges
) -> Mapping[str, str | None]:
    """The files a repair of ``subject`` with the new ``texts`` runs with: the test's as it was
    reviewed, at its reviewed commit, or laid over the changes already ``agreed`` for its task, on
    the coder's work."""
    repaired = {**subject.texts, **texts}
    return repaired if subject.commit is not None else lay_over_agreed(agreed, repaired)


def choose_variant_change(
    subject: RepairSubject, hidden: Mapping[str, str]
) -> VariantChange | None:
    """The change a repair of ``subject`` makes to its proof's hidden variant: ``hidden`` in place
    of the old one, the old one dropped when ``hidden`` is empty; none when no proof holds the
    test or it has no variant to replace or drop."""
    proof = subject.proof
    if proof is None or not (hidden or proof.proof.hidden):
        return None
    return VariantChange(proof.id, dict(hidden))


def word_not_appealed(path: str, subject: RepairSubject) -> str:
    return f"{path} isn't the appealed test's; a repair may edit only {', '.join(subject.files)}."


def word_no_command(test: str, subfolder: str) -> str:
    return (
        f"Nothing runs the spec folder's {subfolder} folder, so Orbit can't confirm a repair of"
        f" {test}."
    )


def word_no_examples(test: str) -> str:
    return (
        f"No flag.<ext> and accept.<ext> examples sit beside {test} in the lint folder, so Orbit"
        " can't confirm a repair of it."
    )


def word_no_rule_command(test: str) -> str:
    return (
        f"No rule proof of this session holds {test}, so Orbit knows no command running only"
        " that rule, and the lint folder's command runs every rule over the project; Orbit can't"
        " confirm a repair of it."
    )


def word_no_variant_proof(test: str) -> str:
    return f"No proof holds {test}, so it has no hidden variant; leave hidden out."


def word_variant_refusal(subject: RepairSubject, reason: str) -> str:
    """Why a repair's new hidden variant is refused, ``reason``, saying the test's old variant is
    kept when its proof has one."""
    proof = subject.proof
    if proof is None or not proof.proof.hidden:
        return reason
    return (
        f"{reason} Your repair isn't agreed, and the test keeps its old hidden variant; fix the"
        " variant, or leave hidden out to drop it, and try again."
    )


def word_repair_proofs_unread(error: str) -> str:
    return (
        "Orbit couldn't read the session's proofs, so it doesn't know the command running only"
        f" this rule and can't confirm your repair now; try repair_proof again: {error}"
    )


def word_variant_unsaved(error: Exception) -> str:
    return f"Orbit couldn't change the test's hidden variant; try repair_proof again: {error}"


def word_repair_unread(error: Exception) -> str:
    return f"Git failed reading your repair: {error}"
