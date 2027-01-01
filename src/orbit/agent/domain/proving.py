import re
import shlex
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final, Literal, assert_never

from orbit.agent.domain.proofs import (
    ProofKind,
    ProofStepFailed,
    ProofStepKilled,
    ProofStepPassed,
    ProofStepUnstarted,
    build_kind_folder,
    classify_proof_step,
    find_kind_subfolder,
    is_spec_path,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import (
    BatchReview,
    CommitReview,
    Finding,
    ReviewGroup,
    fan_in_due,
)
from orbit.agent.domain.roles import Role
from orbit.agent.domain.template_variables import (
    BODY,
    COMMIT,
    FINDING,
    KIND,
    LENS,
    SEVERITY,
    SPEC,
    TITLE,
)
from orbit.agent.domain.tool_arguments import (
    read_optional_strings,
    read_optional_text,
    read_string,
    read_strings,
    read_text,
)
from orbit.agent.domain.verification import (
    StepOutcome,
    StepPassed,
    trim_output,
)
from orbit.protocol import (
    DUPLICATE_RULE_KIND,
    MISPLACED_RULE_KIND,
    STALE_DOCS_KIND,
    WEAK_TEST_KIND,
    ProvedFinding,
    TaskState,
    extract_title,
)
from orbit.protocol.attachments import word_size
from orbit.wording import ELLIPSIS, join_capped, keep_head, shorten_commit, strip_controls

NO_FINDING = "Name the finding, such as F2."
NO_REASON = "Say why you couldn't prove it."
NOT_THE_PROVER = "Only a prover booked for that finding can say it can't prove it."
NOT_PROVING = "Only a prover booked for that finding can attach a proof of it, while it's pending."
PROOF_UNSAVED = "Orbit confirmed your proof but couldn't store it; the session halted."
NO_KIND = "Say which kind of proof it is: test or rule."
NO_FILES = "Name the new files your proof adds, as a list of their paths."
NO_COMMAND = "Give the command that runs your proof, as a list of its arguments."
NO_PLACE = "Name the path your rule must flag, as place."
NO_FOLDER_COMMAND = "Give folder_command as a non-empty list of its arguments, or leave it out."
PLACE_NAMES_PROJECT_FILE = "place names the project file your rule must flag."
TEST_PLACE = "A test has no place; leave it out."
RULE_HIDDEN = "A rule has no hidden variant; leave hidden out."
NO_HIDDEN = "Give hidden as a non-empty list of the variant's file paths, or leave it out."
BAD_EXAMPLES = (
    "A rule's files need exactly one example it must flag, named flag.<ext>, and one it must"
    " accept, named accept.<ext>."
)

CopyOwner = Literal["proof", "scenario"]

MAX_PROOF_FILES: Final = 20
MAX_PROOF_BYTES: Final = 256 * 1024
TEST_RUNS: Final = 3

TOO_MANY_FILES = f"A proof adds at most {MAX_PROOF_FILES} files."

PROOF_SKIPPED_KINDS: Final = frozenset(
    {MISPLACED_RULE_KIND, DUPLICATE_RULE_KIND, STALE_DOCS_KIND, WEAK_TEST_KIND}
)


@dataclass(frozen=True)
class CopyFilesRefused:
    reason: str


@dataclass(frozen=True)
class CannotProve:
    finding: str
    reason: str


def read_cannot_prove(arguments: Mapping[str, Any]) -> CannotProve | ArgumentsRefused:
    finding = read_text(arguments, "finding").strip()
    reason = read_text(arguments, "reason").strip()
    if not finding:
        return ArgumentsRefused(NO_FINDING)
    if not reason:
        return ArgumentsRefused(NO_REASON)
    return CannotProve(finding, reason)


@dataclass(frozen=True)
class ProofChoice:
    prove: tuple[str, ...] = ()
    over_cap: tuple[str, ...] = ()
    not_applicable: tuple[str, ...] = ()


def choose_findings_to_prove(
    group: ReviewGroup, roles: Mapping[str, Role], limit: int
) -> ProofChoice:
    """The findings of ``group`` a prover reproduces, blocking first and then as reported, at most
    ``limit`` of them; those past it are over the cap, and the rest not applicable. A finding
    whose proof state is decided already, such as one reopened with its proof, is left out. A
    review that isn't of a commit or a batch proves nothing at all."""
    if not isinstance(group.job.kind, CommitReview | BatchReview):
        return ProofChoice()
    unproved = _list_unproved(group)
    provable = [finding for finding in unproved if _is_provable(finding, roles)]
    ordered = sorted(provable, key=lambda finding: finding.severity != "blocking")
    return ProofChoice(
        prove=_list_ids(ordered[:limit]),
        over_cap=_list_ids(ordered[limit:]),
        not_applicable=_list_ids(finding for finding in unproved if finding not in provable),
    )


def _list_unproved(group: ReviewGroup) -> list[Finding]:
    return [finding for finding in group.findings if finding.proof is None]


def _is_provable(finding: Finding, roles: Mapping[str, Role]) -> bool:
    role = roles.get(finding.role)
    skipped = finding.kind in PROOF_SKIPPED_KINDS and finding.severity != "blocking"
    return role is not None and role.provable and not skipped


def _list_ids(findings: Iterable[Finding]) -> tuple[str, ...]:
    return tuple(finding.id for finding in findings)


def build_finding_values(finding: Finding, commit: str, spec: str) -> dict[str, str]:
    """``{trigger}`` is left to the caller."""
    return {
        FINDING: finding.id,
        TITLE: finding.title,
        BODY: finding.body,
        LENS: finding.role,
        SEVERITY: finding.severity,
        KIND: finding.kind or "",
        COMMIT: shorten_commit(commit),
        SPEC: spec,
    }


def add_prover(group: ReviewGroup, finding_id: str, task_id: str) -> ReviewGroup:
    findings = tuple(
        replace(finding, prover=task_id) if finding.id == finding_id else finding
        for finding in group.findings
    )
    provers = group.provers if task_id in group.provers else (*group.provers, task_id)
    return replace(group, findings=findings, provers=provers)


def link_proved_finding(finding: Finding) -> ProvedFinding | None:
    """What a prover's task for ``finding`` proves: the lens task that reported it and its id;
    none for a finding no lens task reported."""
    if finding.reported_in is None:
        return None
    return ProvedFinding(task=finding.reported_in, finding=finding.id)


def start_proving(group: ReviewGroup, choice: ProofChoice, limit: int) -> ReviewGroup:
    """``group`` in the ``proving`` stage, each finding of ``choice`` given its proof state: one to
    prove that was given a prover with :func:`add_prover` is pending."""
    over_cap = f"Past proofs_per_review ({limit}): not proved."
    findings = tuple(_start_proof(finding, choice, over_cap) for finding in group.findings)
    return replace(group, stage="proving", findings=findings)


def _start_proof(finding: Finding, choice: ProofChoice, over_cap: str) -> Finding:
    if finding.id in choice.over_cap:
        return replace(finding, proof="unproven", proof_note=over_cap, proof_cap="over_cap")
    if finding.id in choice.not_applicable:
        return replace(finding, proof="not_applicable")
    if finding.id not in choice.prove:
        return finding
    if finding.prover is None:
        return replace(finding, proof="unproven", proof_note="No prover was queued for it.")
    return replace(finding, proof="pending")


def can_say_unproven(group: ReviewGroup | None, task_id: str, finding_id: str) -> bool:
    if group is None or group.stage != "proving" or task_id not in group.provers:
        return False
    return any(
        _is_waiting_on(finding, task_id) for finding in group.findings if finding.id == finding_id
    )


def _is_waiting_on(finding: Finding, task_id: str) -> bool:
    return finding.prover == task_id and finding.proof == "pending"


def mark_unproven(group: ReviewGroup, finding_id: str, note: str) -> ReviewGroup:
    findings = tuple(
        _mark_finding_unproven(finding, note) if finding.id == finding_id else finding
        for finding in group.findings
    )
    return replace(group, findings=findings)


def _mark_finding_unproven(finding: Finding, note: str) -> Finding:
    return replace(finding, proof="unproven", proof_note=note)


def is_proving_done(group: ReviewGroup) -> bool:
    return group.stage == "proving" and all(task in group.ended for task in group.provers)


def is_review_due(group: ReviewGroup) -> bool:
    return fan_in_due(group) or is_proving_done(group)


@dataclass(frozen=True)
class QueueProvers:
    choice: ProofChoice


@dataclass(frozen=True)
class FinishProving:
    pass


@dataclass(frozen=True)
class MergeReview:
    pass


type ReviewStep = QueueProvers | FinishProving | MergeReview


def choose_review_step(group: ReviewGroup, choice: ProofChoice) -> ReviewStep:
    if is_proving_done(group):
        return FinishProving()
    if not choice.prove or group.provers:
        return MergeReview()
    return QueueProvers(choice)


def finish_proving(group: ReviewGroup, provers: Mapping[str, TaskState | None]) -> ReviewGroup:
    """``group`` with every finding still pending made unproven, its note saying how its prover,
    as ``provers`` holds it by task id, none for one taken off the board, ended."""
    findings = tuple(
        _mark_finding_unproven(finding, word_prover_ending(provers.get(finding.prover)))
        if finding.proof == "pending" and finding.prover is not None
        else finding
        for finding in group.findings
    )
    return replace(group, findings=findings)


def word_prover_ending(state: TaskState | None) -> str:
    if state is None:
        return "The prover's task was removed."
    match state.status:
        case "error":
            return _add_reason("The prover's task ended in error", find_ending_reason(state))
        case "gave_up":
            return _add_reason("The prover gave up", find_ending_reason(state))
        case "cancelled":
            return _add_reason("The prover's task was stopped", find_ending_reason(state))
        case _:
            return "The prover's task ended without proving it."


def find_ending_reason(state: TaskState) -> str:
    return extract_title(state.reason_detail) or state.reason


def _add_reason(ending: str, reason: str) -> str:
    stripped = reason.strip().rstrip(".")
    return f"{ending}: {stripped}." if stripped else f"{ending}."


@dataclass(frozen=True)
class ProofByTest:
    finding: str
    files: tuple[str, ...]
    command: tuple[str, ...]
    note: str = ""
    folder_command: tuple[str, ...] | None = None
    hidden: tuple[str, ...] = ()

    @property
    def kind(self) -> ProofKind:
        return "test"


@dataclass(frozen=True)
class ProofByRule:
    finding: str
    files: tuple[str, ...]
    command: tuple[str, ...]
    place: str
    note: str = ""
    folder_command: tuple[str, ...] | None = None

    @property
    def kind(self) -> ProofKind:
        return "rule"


ProofAttachment = ProofByTest | ProofByRule


def read_proof_attachment(arguments: Mapping[str, Any]) -> ProofAttachment | ArgumentsRefused:
    finding = read_text(arguments, "finding").strip()
    kind = _read_kind(read_string(arguments, "kind"))
    if not finding:
        return ArgumentsRefused(NO_FINDING)
    if kind is None:
        return ArgumentsRefused(NO_KIND)
    return _read_proof(arguments, finding, kind)


def _read_proof(
    arguments: Mapping[str, Any], finding: str, kind: ProofKind
) -> ProofAttachment | ArgumentsRefused:
    files = read_strings(arguments, "files")
    command = read_strings(arguments, "command")
    place = _read_place(arguments)
    folder_command = read_optional_strings(arguments, "folder_command")
    hidden = read_optional_strings(arguments, "hidden")
    refusal = (
        _refuse_files(files)
        or _refuse_command(command)
        or _refuse_extras(kind, place, folder_command, hidden, files)
    )
    if refusal is not None:
        return ArgumentsRefused(refusal)
    note = read_text(arguments, "note").strip()
    unique = tuple(dict.fromkeys(files))
    if place is None:
        variant = _list_once(hidden)
        return ProofByTest(finding, unique, command, note, folder_command, variant)
    return ProofByRule(finding, unique, command, place, note, folder_command)


def _refuse_extras(
    kind: ProofKind,
    place: str | None,
    folder_command: tuple[str, ...] | None,
    hidden: tuple[str, ...] | None,
    files: tuple[str, ...],
) -> str | None:
    return (
        _refuse_place(kind, place)
        or _refuse_folder_command(folder_command)
        or _refuse_hidden(kind, hidden, files)
    )


def _list_once(paths: tuple[str, ...] | None) -> tuple[str, ...]:
    return () if paths is None else tuple(dict.fromkeys(paths))


def _refuse_hidden(
    kind: ProofKind, hidden: tuple[str, ...] | None, files: tuple[str, ...]
) -> str | None:
    if hidden is None:
        return None
    if kind == "rule":
        return RULE_HIDDEN
    if not hidden:
        return NO_HIDDEN
    return _refuse_files((*files, *hidden))


def _refuse_folder_command(folder_command: tuple[str, ...] | None) -> str | None:
    return NO_FOLDER_COMMAND if folder_command == () else None


def _read_place(arguments: Mapping[str, Any]) -> str | None:
    return (read_optional_text(arguments, "place") or "").strip() or None


def _read_kind(value: str | None) -> ProofKind | None:
    match value:
        case "test":
            return "test"
        case "rule":
            return "rule"
        case _:
            return None


def _refuse_files(files: tuple[str, ...]) -> str | None:
    if not files:
        return NO_FILES
    if len(files) > MAX_PROOF_FILES:
        return TOO_MANY_FILES
    outside = next((path for path in files if not is_repository_path(path)), None)
    return None if outside is None else _word_outside_repository(outside)


def _refuse_command(command: tuple[str, ...]) -> str | None:
    return NO_COMMAND if not command else None


def _refuse_place(kind: ProofKind, place: str | None) -> str | None:
    if kind == "test":
        return None if place is None else TEST_PLACE
    if place is None:
        return NO_PLACE
    return None if is_repository_path(place) else _word_outside_repository(place)


def is_repository_path(path: str) -> bool:
    """Whether ``path`` names a place inside the repository by its parts from the root: neither
    absolute nor with a backslash, an empty part, ``.`` or ``..``."""
    parts = path.split("/")
    return "\\" not in path and all(part not in ("", ".", "..") for part in parts)


def _word_outside_repository(path: str) -> str:
    return f"{path!r} isn't a relative path inside the repository."


def find_hidden_files(attachment: ProofAttachment) -> tuple[str, ...]:
    match attachment:
        case ProofByTest(hidden=hidden):
            return hidden
        case ProofByRule():
            return ()
        case unexpected:
            assert_never(unexpected)


def list_attached_files(attachment: ProofAttachment) -> tuple[str, ...]:
    """Every file ``attachment`` names, its own and then its hidden variant's."""
    return (*attachment.files, *find_hidden_files(attachment))


def find_proof_place(attachment: ProofAttachment) -> str | None:
    match attachment:
        case ProofByTest():
            return None
        case ProofByRule(place=place):
            return place
        case unexpected:
            assert_never(unexpected)


def refuse_proof_paths(
    attachment: ProofAttachment, spec_folder: str, tracked: Collection[str]
) -> str | None:
    """Why ``attachment``'s paths can't be its proof, or none, before the copy is read: each file
    must sit in its kind's folder of ``spec_folder`` and be new, not among the ``tracked`` files
    of the reviewed commit; a rule's files must hold its two examples, and its place must be among
    ``tracked`` and not among its files; a test's hidden variant's files, as new, sit in its
    folder too, apart from the proof's own."""
    files = list_attached_files(attachment)
    folder = build_kind_folder(spec_folder, attachment.kind)
    return (
        _refuse_outside(files, folder, attachment.kind)
        or _refuse_tracked(files, tracked)
        or _refuse_shared(attachment)
        or _refuse_rule_files(attachment, tracked)
    )


def _refuse_shared(attachment: ProofAttachment) -> str | None:
    return _refuse_shared_paths(find_hidden_files(attachment), attachment.files)


def _refuse_shared_paths(hidden: Sequence[str], files: Collection[str]) -> str | None:
    shared = next((path for path in hidden if path in files), None)
    return (
        None
        if shared is None
        else f"{shared} is one of your proof's own files; a hidden variant's files are its own."
    )


def refuse_variant_paths(
    hidden: Sequence[str], files: Collection[str], spec_folder: str, tracked: Collection[str]
) -> str | None:
    """Why ``hidden`` can't be the files of a hidden variant of the proof of ``files``, as
    :func:`refuse_proof_paths` refuses a new proof's variant: each must be new, not among the
    ``tracked`` files, sit in ``spec_folder``'s test folder, and be none of the proof's own;
    and together they're at most :data:`MAX_PROOF_FILES`, the proof's own counted."""
    folder = build_kind_folder(spec_folder, "test")
    return (
        _refuse_files((*files, *hidden))
        or _refuse_outside(hidden, folder, "test")
        or _refuse_tracked(hidden, tracked)
        or _refuse_shared_paths(hidden, files)
    )


def check_proof(attachment: ProofAttachment, changed: Mapping[str, str | None]) -> str | None:
    """Why ``attachment``, whose paths :func:`refuse_proof_paths` passed, can't be a proof before
    it runs, or none: its files, its hidden variant's included, must be among the copy's
    ``changed`` files with their text, at most :data:`MAX_PROOF_BYTES` in all, and then a rule's
    command as :func:`refuse_rule_command` says."""
    picked = pick_copy_files(list_attached_files(attachment), changed, "proof")
    refusal = picked.reason if isinstance(picked, CopyFilesRefused) else None
    match attachment:
        case ProofByTest():
            return refusal
        case ProofByRule(command=command, folder_command=folder_command):
            return refusal or _check_rule_commands(command, folder_command)
        case unexpected:
            assert_never(unexpected)


def _check_rule_commands(
    command: Sequence[str], folder_command: Sequence[str] | None
) -> str | None:
    return refuse_rule_command(command) or refuse_rule_command(folder_command or ())


def refuse_proof_reuse(files: Sequence[str], kept: Collection[str]) -> str | None:
    """Why a proof adding ``files`` is refused for a path one of ``kept``, the paths of the
    session's confirmed or landed proofs, already is; none when no other proof's file has its
    name."""
    used = frozenset(kept)
    taken = next((path for path in files if path in used), None)
    return None if taken is None else f"{taken} is another proof's; pick another name."


def refuse_folder_command(
    attachment: ProofAttachment, spec_folder: str, known: Mapping[str, tuple[str, ...]]
) -> str | None:
    """Why ``attachment``'s folder command is refused: it's required when ``known``, the command
    running each subfolder of ``spec_folder``, has none for its kind's subfolder, and refused
    when it has one."""
    subfolder = find_kind_subfolder(attachment.kind)
    running = known.get(subfolder)
    given = attachment.folder_command
    if running is not None and given is not None:
        return (
            f"The spec folder already runs {subfolder} with {shlex.join(running)}; leave"
            " folder_command out."
        )
    if running is None and given is None:
        return (
            f"No command runs {build_kind_folder(spec_folder, attachment.kind)}/ yet, so give"
            " folder_command: the command that runs every proof in it, which Orbit runs once"
            " after your proof's own runs and which must fail as your proof does."
        )
    return None


def _refuse_outside(files: Sequence[str], folder: str, kind: ProofKind) -> str | None:
    outside = next((path for path in files if not is_spec_path(path, folder)), None)
    return None if outside is None else f"{outside} isn't in {folder}/, where a {kind}'s files go."


def _refuse_tracked(files: Sequence[str], tracked: Collection[str]) -> str | None:
    known = set(tracked)
    old = next((path for path in files if path in known), None)
    return (
        None
        if old is None
        else f"{old} is already in the repository at the reviewed commit; a proof adds new files."
    )


def pick_copy_files(
    files: Sequence[str], changed: Mapping[str, str | None], owner: CopyOwner
) -> dict[str, str] | CopyFilesRefused:
    """The text of each of ``files`` among the copy's ``changed`` files, by its path; refused,
    worded for ``owner``, when one isn't among them or they hold more than
    :data:`MAX_PROOF_BYTES` in all."""
    texts = {path: text for path in files if (text := changed.get(path)) is not None}
    refusal = _refuse_missing(files, texts) or _refuse_size(texts, owner)
    return texts if refusal is None else CopyFilesRefused(refusal)


def _refuse_missing(files: Sequence[str], texts: Mapping[str, str]) -> str | None:
    missing = next((path for path in files if path not in texts), None)
    return None if missing is None else f"{missing} isn't among your copy's new files."


def _refuse_size(texts: Mapping[str, str], owner: CopyOwner) -> str | None:
    size = sum(len(text.encode()) for text in texts.values())
    return None if size <= MAX_PROOF_BYTES else word_copy_size(size, owner)


def word_copy_size(size: int, owner: CopyOwner) -> str:
    return (
        f"Your {owner}'s files hold {word_size(size)}, over the {word_size(MAX_PROOF_BYTES)} a"
        f" {owner} may hold."
    )


def _refuse_rule_files(attachment: ProofAttachment, tracked: Collection[str]) -> str | None:
    match attachment:
        case ProofByTest():
            return None
        case ProofByRule(files=files, place=place):
            return _refuse_examples(files) or _refuse_rule_place(place, files, tracked)
        case unexpected:
            assert_never(unexpected)


def _refuse_examples(files: Sequence[str]) -> str | None:
    examples = [_name_example(path) for path in files]
    return None if examples.count("flag") == examples.count("accept") == 1 else BAD_EXAMPLES


def _refuse_rule_place(place: str, files: Sequence[str], tracked: Collection[str]) -> str | None:
    if place in files:
        return f"{place} is one of your proof's own files; {PLACE_NAMES_PROJECT_FILE}"
    if place not in tracked:
        return f"{place} isn't a file of the reviewed commit; {PLACE_NAMES_PROJECT_FILE}"
    return None


def _name_example(path: str) -> str | None:
    """Which of a rule's examples ``path`` is, ``flag`` or ``accept``, by its name, or none."""
    stem, dot, extension = path.rsplit("/", 1)[-1].partition(".")
    is_example = dot and extension and stem in ("flag", "accept")
    return stem if is_example else None


def has_rule_examples(files: Sequence[str]) -> bool:
    return _refuse_examples(files) is None


@dataclass(frozen=True)
class RuleExamples:
    """A rule's ``flag`` example, which it must flag, and its ``accept`` example, which it must
    accept."""

    flag: str
    accept: str


@dataclass(frozen=True)
class RuleCommands:
    """The ``command`` running a rule, and the command running its folder, ``folder_command``,
    when one is given."""

    command: tuple[str, ...]
    folder_command: tuple[str, ...] | None = None


def find_rule_examples(files: Sequence[str]) -> RuleExamples:
    """The flag and accept examples among a rule's ``files``, which :func:`refuse_proof_paths`
    passed."""
    flag = next(path for path in files if _name_example(path) == "flag")
    accept = next(path for path in files if _name_example(path) == "accept")
    return RuleExamples(flag, accept)


def read_proof_files(files: Sequence[str], changed: Mapping[str, str | None]) -> dict[str, str]:
    return {path: text for path in files if (text := changed.get(path)) is not None}


_SUPPRESSION_FLAGS: Final = {
    "ruff": ("Ruff", "--ignore-noqa"),
    "eslint": ("ESLint", "--no-inline-config"),
}


def refuse_rule_command(command: Sequence[str]) -> str | None:
    """Why a rule's ``command`` can't prove a finding, or none: one running a linter that can
    ignore suppression comments must say so."""
    programs = {_name_program(word) for word in command}
    missing = [
        (linter, flag)
        for program, (linter, flag) in _SUPPRESSION_FLAGS.items()
        if program in programs and flag not in command
    ]
    if not missing:
        return None
    linter, flag = missing[0]
    return f"Your rule's command runs {linter}, so it must ignore suppression comments: add {flag}."


def _name_program(word: str) -> str:
    return word.rsplit("/", 1)[-1]


TESTS_FAILED_STATUSES: Final = {
    "pytest": 1,
    "vitest": 1,
    "jest": 1,
    "npm": 1,
    "go": 1,
    "cargo": 101,
}

NOTHING_RAN_MARKERS: Final = (
    "error collecting",
    "ImportError",
    "ModuleNotFoundError",
    "SyntaxError",
    "no tests ran",
    "collected 0 items",
    "no test files found",
    "Failed to load",
    "Cannot find module",
    "could not compile",
)


@dataclass(frozen=True)
class ProofConfirmed:
    output: str


@dataclass(frozen=True)
class ProofRefused:
    reason: str


type ProofVerdict = ProofConfirmed | ProofRefused


@dataclass(frozen=True)
class ImagesRefused:
    message: str


@dataclass(frozen=True)
class SetupFailed:
    output: str


type RunsUnstarted = ImagesRefused | SetupFailed
"""Why runs in a fresh checkout couldn't start: no habitat image is usable, or the project's setup
failed there."""


def find_test_runner(command: Sequence[str]) -> str | None:
    programs = (_name_program(word) for word in command)
    return next((program for program in programs if program in TESTS_FAILED_STATUSES), None)


@dataclass(frozen=True)
class _TestRuns:
    runner: str | None
    commit: str
    every_passed: bool


def check_test_runs(
    command: Sequence[str], outcomes: Sequence[StepOutcome], commit: str
) -> ProofVerdict:
    """Confirmed only when every one of ``outcomes``, the test's runs at ``commit``, failed on an
    assertion: with its runner's status for failing tests, any but 0 for a program the table
    doesn't know, and with no marker that no test body ran; else refused with the first failing
    run's reason."""
    runs = _TestRuns(find_test_runner(command), commit, _has_passed_every_run(outcomes))
    refusal = _refuse_tests(outcomes, runs)
    if refusal is not None:
        return ProofRefused(refusal)
    return ProofConfirmed(next((outcome.output for outcome in outcomes), ""))


def _has_passed_every_run(outcomes: Sequence[StepOutcome]) -> bool:
    return all(isinstance(outcome, StepPassed) for outcome in outcomes)


def _refuse_tests(outcomes: Sequence[StepOutcome], runs: _TestRuns) -> str | None:
    reasons = (_refuse_test_run(o, number, runs) for number, o in enumerate(outcomes, 1))
    return next((reason for reason in reasons if reason is not None), None)


def _refuse_test_run(outcome: StepOutcome, number: int, runs: _TestRuns) -> str | None:
    match classify_proof_step(outcome):
        case ProofStepPassed():
            return _word_passed(number, runs)
        case ProofStepFailed(status=status):
            return _refuse_failed_run(status, outcome.output, runs.runner)
        case ProofStepKilled():
            return TEST_KILLED
        case ProofStepUnstarted():
            return word_test_unstarted(outcome.output)
        case unexpected:
            assert_never(unexpected)


def _refuse_failed_run(status: int, output: str, runner: str | None) -> str | None:
    return _find_nothing_ran(output) or _check_status(status, runner)


TEST_KILLED: Final = "The test was killed."


def word_test_unstarted(output: str) -> str:
    return f"The test couldn't start:\n\n{trim_output(output)}"


def _word_passed(number: int, runs: _TestRuns) -> str:
    if runs.every_passed:
        return f"The test passed at {shorten_commit(runs.commit)}, so it doesn't show the bug."
    return f"The test passed on run {number} of {TEST_RUNS}: it's flaky."


def _find_nothing_ran(output: str) -> str | None:
    lowered = output.lower()
    marker = next((m for m in NOTHING_RAN_MARKERS if m.lower() in lowered), None)
    if marker is None:
        return None
    return f"The test failed before any test body ran: {_word_nothing_ran(marker, output)}."


def _word_nothing_ran(marker: str, output: str) -> str:
    paths = find_collection_errors(output)
    return (
        f"error collecting {join_capped(paths, MAX_NAMED_COLLECTION_ERRORS)}" if paths else marker
    )


MAX_NAMED_COLLECTION_ERRORS: Final = 5
MAX_COLLECTION_ERROR_PATH: Final = 200
_COLLECTION_ERROR: Final = re.compile(r"^[_ ]*ERROR collecting (?P<path>[^\n]*)", re.M)
_BANNER_TAIL: Final = "_ "


def find_collection_errors(output: str) -> list[str]:
    """The paths pytest's ``output`` says failed to collect, each once, in order, cut to
    :data:`MAX_COLLECTION_ERROR_PATH` characters."""
    paths = (
        _clean_collection_error_path(match["path"]) for match in _COLLECTION_ERROR.finditer(output)
    )
    return list(dict.fromkeys(path for path in paths if path))


def _clean_collection_error_path(path: str) -> str:
    cleaned = strip_controls(path).rstrip(_BANNER_TAIL).strip()
    return keep_head(cleaned, MAX_COLLECTION_ERROR_PATH, ELLIPSIS)


def _check_status(status: int, runner: str | None) -> str | None:
    if runner is None or status == TESTS_FAILED_STATUSES[runner]:
        return None
    return f"The test exited with status {status}, not {runner}'s status for failing tests."


def check_test_ran(command: Sequence[str], outcome: StepOutcome) -> ProofVerdict:
    """Confirmed when ``outcome``, a test's run on a coder's work, passed or failed on an
    assertion, as :func:`check_test_runs` judges a failure; refused when no test body ran, its
    status isn't its runner's for failing tests, or it was killed or couldn't start."""
    match classify_proof_step(outcome):
        case ProofStepPassed():
            return ProofConfirmed(outcome.output)
        case ProofStepFailed(status=status):
            return _judge_failed_run(command, status, outcome.output)
        case ProofStepKilled():
            return ProofRefused(TEST_KILLED)
        case ProofStepUnstarted():
            return ProofRefused(word_test_unstarted(outcome.output))
        case unexpected:
            assert_never(unexpected)


def _judge_failed_run(command: Sequence[str], status: int, output: str) -> ProofVerdict:
    refusal = _refuse_failed_run(status, output, find_test_runner(command))
    return ProofConfirmed(output) if refusal is None else ProofRefused(refusal)


def check_rule_examples(flag: StepOutcome, accept: StepOutcome) -> ProofVerdict:
    """Confirmed only when the rule's run on its ``flag`` example failed and its run on its
    ``accept`` example passed."""
    refusal = _refuse_flag_run(flag) or _refuse_accept_run(accept)
    return ProofConfirmed(accept.output) if refusal is None else ProofRefused(refusal)


def check_rule_runs(
    place: str, root: str, project: StepOutcome, flag: StepOutcome, accept: StepOutcome
) -> ProofVerdict:
    """Confirmed only when the rule's run over the ``project``, in the checkout at ``root``,
    failed naming ``place``, its run on the ``flag`` example failed and its run on the ``accept``
    example passed."""
    refusal = (
        _refuse_project_run(place, root, project)
        or _refuse_flag_run(flag)
        or _refuse_accept_run(accept)
    )
    return ProofConfirmed(project.output) if refusal is None else ProofRefused(refusal)


def _refuse_project_run(place: str, root: str, outcome: StepOutcome) -> str | None:
    match classify_proof_step(outcome):
        case ProofStepPassed():
            return f"The rule passed over the project, so it doesn't flag {place}."
        case ProofStepFailed():
            return _refuse_unnamed_place(place, root, outcome.output)
        case ProofStepKilled():
            return _word_rule_killed("over the project")
        case ProofStepUnstarted():
            return _word_rule_unstarted("over the project", outcome.output)
        case unexpected:
            assert_never(unexpected)


def _refuse_unnamed_place(place: str, root: str, output: str) -> str | None:
    if is_path_named(place, output, root):
        return None
    return f"The rule failed over the project without naming {place}."


FOLDER_RUN: Final = "Proof run of the folder command"


def refuse_folder_run(
    attachment: ProofAttachment, root: str, outcome: StepOutcome, commit: str
) -> str | None:
    """Why the run of ``attachment``'s folder command, in the checkout at ``root`` holding the
    proof at ``commit``, is refused: it must fail as the proof does, for a test as
    :func:`check_test_runs` judges one run, for a rule naming its place."""
    reason = _refuse_folder(attachment, root, outcome, commit)
    return (
        None if reason is None else f"Your folder_command doesn't fail as your proof does: {reason}"
    )


def _refuse_folder(
    attachment: ProofAttachment, root: str, outcome: StepOutcome, commit: str
) -> str | None:
    match attachment:
        case ProofByTest(folder_command=command):
            verdict = check_test_runs(command or (), (outcome,), commit)
            return verdict.reason if isinstance(verdict, ProofRefused) else None
        case ProofByRule(place=place):
            return _refuse_project_run(place, root, outcome)
        case unexpected:
            assert_never(unexpected)


_PATH_CHARACTERS: Final = r"\w./\-"


def is_path_named(path: str, output: str, root: str) -> bool:
    """Whether ``output`` names ``path`` whole, as it is, after ``./`` or after the checkout
    ``root`` and ``/``: with no path character just before or after that, so neither a longer
    path ending in it nor one starting with it counts."""
    prefix = rf"(?:\./|{re.escape(root.rstrip('/'))}/)?"
    pattern = rf"(?<![{_PATH_CHARACTERS}]){prefix}{re.escape(path)}(?![{_PATH_CHARACTERS}])"
    return re.search(pattern, output) is not None


def _refuse_flag_run(outcome: StepOutcome) -> str | None:
    match classify_proof_step(outcome):
        case ProofStepPassed():
            return "The rule passed its flag example, which it must flag."
        case ProofStepFailed():
            return None
        case ProofStepKilled():
            return _word_rule_killed("on its flag example")
        case ProofStepUnstarted():
            return _word_rule_unstarted("on its flag example", outcome.output)
        case unexpected:
            assert_never(unexpected)


def _refuse_accept_run(outcome: StepOutcome) -> str | None:
    match classify_proof_step(outcome):
        case ProofStepPassed():
            return None
        case ProofStepFailed():
            return "The rule flagged its accept example, which it must pass."
        case ProofStepKilled():
            return _word_rule_killed("on its accept example")
        case ProofStepUnstarted():
            return _word_rule_unstarted("on its accept example", outcome.output)
        case unexpected:
            assert_never(unexpected)


def _word_rule_killed(where: str) -> str:
    return f"The rule was killed {where}."


def _word_rule_unstarted(where: str, output: str) -> str:
    return f"The rule couldn't run {where}:\n\n{trim_output(output)}"


PROOF_UNSTARTED: Final = ", so your proof couldn't run"


def word_setup_failure(output: str) -> str:
    return _word_setup_failed(output, PROOF_UNSTARTED)


def _word_setup_failed(output: str, consequence: str) -> str:
    return f"The project's setup failed{consequence}:\n\n{trim_output(output)}"


def word_runs_unstarted(unstarted: RunsUnstarted, consequence: str = "") -> str:
    """Why runs couldn't start, for ``unstarted``: the image refusal as it is, or that the
    project's setup failed, followed by ``consequence``, such as :data:`PROOF_UNSTARTED`, and its
    output."""
    match unstarted:
        case ImagesRefused(message=message):
            return message
        case SetupFailed(output=output):
            return _word_setup_failed(output, consequence)
        case unexpected:
            assert_never(unexpected)


def word_proof_unstarted(unstarted: RunsUnstarted) -> str:
    return word_runs_unstarted(unstarted, PROOF_UNSTARTED)


def word_hidden_refusal(reason: str) -> str:
    return f"Your hidden variant doesn't fail as your proof must: {reason}"


def word_variant_run_refusal(reason: str) -> str:
    return (
        "Your hidden variant doesn't pass or fail on an assertion on the coder's work, as a"
        f" repaired test there must: {reason}"
    )


def word_proof_note(attachment: ProofAttachment, output: str) -> str:
    """The note a proven finding carries to the merge pass: what proved it, the end of the
    proof's failing ``output`` and the prover's own note."""
    command = shlex.join(attachment.command)
    proved = _word_proved(attachment, command)
    note = f"The prover's note: {attachment.note}" if attachment.note else ""
    return "\n\n".join(part for part in (proved, trim_output(output), note) if part)


def _word_proved(attachment: ProofAttachment, command: str) -> str:
    match attachment:
        case ProofByTest():
            return f"Proved by a test: {command}."
        case ProofByRule(place=place):
            return f"Proved by a lint rule flagging {place}: {command}."
        case unexpected:
            assert_never(unexpected)


def word_proof_confirmed(finding: str) -> str:
    return f"Orbit confirmed your proof: {finding} is proven."


def mark_proven(
    group: ReviewGroup, task_id: str, finding_id: str, kind: ProofKind, note: str
) -> ReviewGroup:
    """``group`` with finding ``finding_id`` proven by a proof of ``kind`` with ``note``, if it
    still waits for prover task ``task_id``."""
    findings = tuple(
        replace(finding, proof="proven", proof_note=note, proof_kind=kind)
        if finding.id == finding_id and _is_waiting_on(finding, task_id)
        else finding
        for finding in group.findings
    )
    return replace(group, findings=findings)


def is_proven_by(group: ReviewGroup, task_id: str, finding_id: str) -> bool:
    return any(
        finding.id == finding_id and finding.prover == task_id and finding.proof == "proven"
        for finding in group.findings
    )


def find_proved_finding(group: ReviewGroup, task_id: str) -> Finding | None:
    return next((finding for finding in group.findings if finding.prover == task_id), None)


ProofCount = Literal["proven_test", "proven_rule", "unproven", "not_applicable", "over_cap"]
PROOF_COUNTS: Final[tuple[ProofCount, ...]] = (
    "proven_test",
    "proven_rule",
    "unproven",
    "not_applicable",
    "over_cap",
)
_PROVEN_COUNTS: Final[Mapping[ProofKind, ProofCount]] = {
    "test": "proven_test",
    "rule": "proven_rule",
}


def count_proofs(group: ReviewGroup) -> dict[str, dict[ProofCount, int]]:
    """How many of each lens's findings in ``group`` ended each way proving ends, by lens; none for
    a review proving didn't reach. A proven finding saved without its kind of proof, as by an
    older session format, counts as neither kind."""
    lenses = dict.fromkeys(finding.role for finding in group.findings if finding.proof is not None)
    return {lens: _count_lens_proofs(group, lens) for lens in lenses}


def _count_lens_proofs(group: ReviewGroup, lens: str) -> dict[ProofCount, int]:
    counted = [_name_proof_count(f) for f in group.findings if f.role == lens]
    return {name: counted.count(name) for name in PROOF_COUNTS}


def _name_proof_count(finding: Finding) -> ProofCount | None:
    match finding.proof:
        case "proven":
            return _name_proven_count(finding.proof_kind)
        case "unproven":
            return "over_cap" if finding.proof_cap == "over_cap" else "unproven"
        case "not_applicable":
            return "not_applicable"
        case _:
            return None


def _name_proven_count(kind: ProofKind | None) -> ProofCount | None:
    return None if kind is None else _PROVEN_COUNTS[kind]
