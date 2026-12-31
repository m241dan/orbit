from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field

from orbit.agent.domain.proofs import StoredProof, build_kind_folder, is_spec_path
from orbit.agent.domain.proving import find_ending_reason, has_rule_examples
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tool_arguments import read_text, read_words
from orbit.protocol import TaskState
from orbit.wording import CUT_MARK, keep_head

AppealKind = Literal["behaviour", "repair"]
AppealVerdict = Literal["keep", "change", "remove"]
AppealAnswerer = Literal["planner", "prover"]
AppealState = Literal["open", "repairing", "answered"]

AgreedChanges = Mapping[str, str | None]
TreeChanges = Literal["changed", "unchanged"]

WORK_REFS = "refs/orbit/appeals/"

MAX_REASON_CHARACTERS = 2000
MAX_NOTE_CHARACTERS = 2000
MAX_TEST_CHARACTERS = 8000

PENDING_STATES: frozenset[AppealState] = frozenset({"open", "repairing"})
_KINDS: Mapping[str, AppealKind] = {"behaviour": "behaviour", "repair": "repair"}
_VERDICTS: Mapping[str, AppealVerdict] = {"keep": "keep", "change": "change", "remove": "remove"}

NO_REASON = "appeal_spec needs a reason: why the test is wrong for this task."
NO_KIND = 'appeal_spec refused: kind must be "behaviour" or "repair".'
NO_NOTE = "answer_appeal needs a note saying why."
NO_VERDICT = 'answer_appeal refused: verdict must be "keep", "change" or "remove".'
NO_PLANNER = "No planner can answer an appeal; make the test pass or give up."
NO_PROVER = (
    "No prover can repair a spec test; appeal it as behaviour if it's wrong for this task, or make"
    " it pass or give up."
)
NO_CHANGER = "No prover can change the test; answer keep or remove."
NOTHING_TO_APPEAL = (
    "This task carries no proofs and the project has no spec folder, so there's no spec test to"
    " appeal."
)
NO_APPEALS = "Orbit isn't taking appeals."
NOTHING_LEFT = "Nothing left to do: its proofs were removed on appeal."
NOT_THE_REPAIRER = (
    "Only the prover repairing that appeal can answer it, while it waits for the repair."
)
NOTHING_TO_REPAIR = "Nothing to repair: the appeal no longer waits for this task's repair."


@dataclass(frozen=True)
class Appeal:
    """Task ``task``'s appeal ``id`` of the spec test at ``test``, proving a finding of ``lens``
    when it's known; ``repairer`` is the prover task repairing it, ``agreed`` the change to the
    spec folder answering it agreed, each path's new text or ``None`` for a deletion, and
    ``start`` the commit the task's work started on as it appealed, held work beneath it
    included, where its answers read the spec folder; ``None`` reads it at the base's tip."""

    __pydantic_config__ = ConfigDict(extra="forbid")

    id: Annotated[str, Field(min_length=1)]
    task: Annotated[str, Field(min_length=1)]
    test: Annotated[str, Field(min_length=1)]
    kind: AppealKind
    reason: str
    state: AppealState = "open"
    verdict: AppealVerdict | None = None
    note: str = ""
    answered_by: AppealAnswerer | None = None
    agreed: AgreedChanges = field(default_factory=dict)
    repairer: str | None = None
    lens: str | None = None
    start: str | None = None


@dataclass(frozen=True)
class AppealBook:
    """A session's ``appeals``, oldest first, and the number of the last one handed out,
    ``last``."""

    appeals: tuple[Appeal, ...] = ()
    last: int = 0


NO_APPEALS_BOOK = AppealBook()


@dataclass(frozen=True)
class AppealRequest:
    test: str
    kind: AppealKind
    reason: str


@dataclass(frozen=True)
class AppealAnswer:
    appeal: str
    verdict: AppealVerdict
    note: str


def read_appeal(
    arguments: Mapping[str, Any], spec_paths: Collection[str], earlier: Sequence[Appeal]
) -> AppealRequest | ArgumentsRefused:
    """The appeal ``arguments`` ask for, of one of ``spec_paths``, the files of the task's Orbit
    copy of the spec folder; or why it's refused, ``earlier`` being the appeals of the task and
    the tasks it fixes."""
    test = read_text(arguments, "test").strip()
    kind = _KINDS.get(read_words(arguments, "kind"))
    reason = keep_head(read_text(arguments, "reason").strip(), MAX_REASON_CHARACTERS, CUT_MARK)
    if kind is None:
        return ArgumentsRefused(NO_KIND)
    refusal = _refuse_request(test, reason, spec_paths) or _refuse_again(test, kind, earlier)
    if refusal is not None:
        return ArgumentsRefused(refusal)
    return AppealRequest(test, kind, reason)


def _refuse_request(test: str, reason: str, spec_paths: Collection[str]) -> str | None:
    if not reason:
        return NO_REASON
    if test not in spec_paths:
        return word_not_spec_test(test)
    return None


def _refuse_again(test: str, kind: str, earlier: Sequence[Appeal]) -> str | None:
    again = any(appeal.test == test and appeal.kind == kind for appeal in earlier)
    return word_appealed_again(test, kind) if again else None


def read_appeal_answer(arguments: Mapping[str, Any]) -> AppealAnswer | ArgumentsRefused:
    appeal = read_words(arguments, "appeal")
    verdict = _VERDICTS.get(read_words(arguments, "verdict"))
    note = keep_head(read_text(arguments, "note").strip(), MAX_NOTE_CHARACTERS, CUT_MARK)
    if verdict is None:
        return ArgumentsRefused(NO_VERDICT)
    return AppealAnswer(appeal, verdict, note) if note else ArgumentsRefused(NO_NOTE)


def find_appeal(appeals: Sequence[Appeal], appeal_id: str) -> Appeal | None:
    return next((appeal for appeal in appeals if appeal.id == appeal_id), None)


def refuse_answer(
    appeals: Sequence[Appeal], answer: AppealAnswer, find: Callable[[str], TaskState | None]
) -> str | None:
    """Why ``answer`` is refused: its appeal is unknown, already answered, or its task is no longer
    on the board ``find`` looks tasks up in; ``None`` when it's taken."""
    appeal = find_appeal(appeals, answer.appeal)
    if appeal is None:
        return word_unknown_appeal(answer.appeal)
    if appeal.state == "repairing":
        return word_repairing(appeal.id)
    if appeal.state != "open":
        return word_answered_already(appeal.id)
    if find(appeal.task) is None:
        return word_task_gone(appeal)
    return None


def open_appeal(
    request: AppealRequest,
    task_id: str,
    number: int,
    lens: str | None = None,
    start: str | None = None,
) -> Appeal:
    return Appeal(
        f"A{number}", task_id, request.test, request.kind, request.reason, lens=lens, start=start
    )


def close_appeal(appeal: Appeal, answer: AppealAnswer, agreed: AgreedChanges) -> Appeal:
    return replace(
        appeal,
        state="answered",
        verdict=answer.verdict,
        note=answer.note,
        answered_by="planner",
        agreed=dict(agreed),
    )


def start_repair(appeal: Appeal, repairer: str, answer: AppealAnswer | None = None) -> Appeal:
    """``appeal`` waiting for prover task ``repairer``'s repair: of a ``repair`` appeal, or as the
    planner's ``change`` ``answer`` asks."""
    if answer is None:
        return replace(appeal, state="repairing", repairer=repairer)
    return replace(
        appeal, state="repairing", repairer=repairer, verdict=answer.verdict, note=answer.note
    )


def agree_repair(appeal: Appeal, agreed: AgreedChanges, note: str) -> Appeal:
    """``appeal`` answered by its repair's ``agreed`` change: agreed by the planner, with its own
    note, when it answered ``change``, and else by the prover, with the prover's ``note``."""
    by_planner = appeal.verdict == "change"
    return replace(
        appeal,
        state="answered",
        verdict="change",
        note=appeal.note if by_planner else note,
        answered_by="planner" if by_planner else "prover",
        agreed=dict(agreed),
    )


def reopen_appeal(appeal: Appeal) -> Appeal:
    """``appeal`` open again for the planner's answer, its repair over without one."""
    return replace(appeal, state="open", repairer=None, verdict=None, note="")


def find_repair(appeals: Sequence[Appeal], task_id: str) -> Appeal | None:
    """The appeal waiting for prover task ``task_id``'s repair."""
    return next(
        (each for each in appeals if each.state == "repairing" and each.repairer == task_id), None
    )


def has_repair_waiting(appeals: Sequence[Appeal]) -> bool:
    """Whether any of ``appeals`` waits on a repair task."""
    return any(each.state == "repairing" for each in appeals)


def refuse_repair(
    appeal: Appeal | None, appeal_id: str, find: Callable[[str], TaskState | None]
) -> str | None:
    """Why a repair task's answer to appeal ``appeal_id`` is refused, ``appeal`` being the one it
    repairs, if any: it repairs no appeal, another one, or one whose task the board ``find`` looks
    tasks up in no longer holds."""
    if appeal is None or appeal.id != appeal_id:
        return NOT_THE_REPAIRER
    return word_task_gone(appeal) if find(appeal.task) is None else None


def is_appealing_run_going(appeal: Appeal | None, find: Callable[[str], TaskState | None]) -> bool:
    """Whether the run of the task that opened ``appeal``, looked up with ``find``, is still going,
    so its coder may still change the work a repair must start from."""
    state = None if appeal is None else find(appeal.task)
    return state is not None and state.status == "running"


def refuse_referral(appeal: Appeal) -> str | None:
    """Why a repair of ``appeal`` can't be passed to the planner: the planner asked for it."""
    return word_change_asked(appeal) if appeal.verdict == "change" else None


def name_work_ref(appeal_id: str) -> str:
    """The ref Orbit keeps the appealing coder's work under while appeal ``appeal_id`` is
    repaired."""
    return f"{WORK_REFS}{appeal_id}"


def find_stale_work_refs(appeals: Sequence[Appeal], refs: Iterable[str]) -> tuple[str, ...]:
    """The ``refs`` keeping work for no appeal among ``appeals`` that waits on a repair, such as
    those an earlier session left."""
    waiting = {name_work_ref(each.id) for each in appeals if each.state == "repairing"}
    return tuple(ref for ref in refs if ref.startswith(WORK_REFS) and ref not in waiting)


def replace_appeal(appeals: Sequence[Appeal], changed: Appeal) -> tuple[Appeal, ...]:
    return tuple(changed if appeal.id == changed.id else appeal for appeal in appeals)


def drop_appeal(appeals: Sequence[Appeal], appeal_id: str) -> tuple[Appeal, ...]:
    return tuple(appeal for appeal in appeals if appeal.id != appeal_id)


def list_task_appeals(appeals: Sequence[Appeal], task_ids: Collection[str]) -> tuple[Appeal, ...]:
    return tuple(appeal for appeal in appeals if appeal.task in task_ids)


def find_pending_appeal(appeals: Sequence[Appeal], task_id: str) -> Appeal | None:
    """Task ``task_id``'s appeal still waiting for the planner's answer or a prover's repair."""
    return next(
        (each for each in appeals if each.task == task_id and each.state in PENDING_STATES), None
    )


def find_agreed_changes(
    appeals: Sequence[Appeal], task_ids: Collection[str]
) -> dict[str, str | None]:
    return {
        path: text
        for appeal in list_task_appeals(appeals, task_ids)
        for path, text in appeal.agreed.items()
    }


def has_removal(appeals: Sequence[Appeal], task_id: str) -> bool:
    return any(appeal.task == task_id and appeal.verdict == "remove" for appeal in appeals)


def is_emptied_by_appeal(
    appeals: Sequence[Appeal],
    task_id: str,
    proofs: Sequence[StoredProof],
    agreed: AgreedChanges,
    changes: TreeChanges,
) -> bool:
    """Whether task ``task_id`` has nothing left to do: an appeal removed its test, it carries no
    ``proofs`` nor ``agreed`` changes to the spec folder, and its tree has no ``changes``."""
    return has_removal(appeals, task_id) and not proofs and not agreed and changes == "unchanged"


def find_waiting_appeal(appeals: Sequence[Appeal], pending: Collection[str]) -> Appeal | None:
    """The appeal waiting for an answer or a repair whose task is among the ``pending`` task
    ids."""
    return next(
        (each for each in appeals if each.state in PENDING_STATES and each.task in pending), None
    )


def find_rerun_task(appeals: Sequence[Appeal], pending: Collection[str]) -> str | None:
    """The task of the latest answered appeal still among the ``pending`` task ids, to carry on
    first."""
    answered = (
        appeal.task
        for appeal in reversed(appeals)
        if appeal.state == "answered" and appeal.task in pending
    )
    return next(answered, None)


def list_test_proofs(proofs: Sequence[StoredProof], test: str) -> tuple[StoredProof, ...]:
    return tuple(stored for stored in proofs if test in stored.proof.files)


def choose_removal(appeal: Appeal, base: Collection[str]) -> AgreedChanges:
    """The change to the spec folder removing ``appeal``'s test: deleting it when the ``base``'s
    folder holds it, and none when only a proof brought it."""
    return {appeal.test: None} if appeal.test in base else {}


def list_copy_paths(folder: str, base: Collection[str], copy: AgreedChanges) -> tuple[str, ...]:
    """The files of Orbit's copy of the spec ``folder``: the ``base``'s under it and the
    ``copy``'s lying over them, but those the copy deletes."""
    paths = {*_select_under(folder, base), *_select_under(folder, copy)}
    return tuple(sorted(path for path in paths if copy.get(path, "") is not None))


def _select_under(folder: str, paths: Iterable[str]) -> set[str]:
    return {path for path in paths if is_spec_path(path, folder)}


def word_not_spec_test(test: str) -> str:
    return (
        f"{test or 'That'} isn't a file of Orbit's copy of the spec folder; appeal a spec test by"
        " its path from the project's top level."
    )


def word_spec_unread(error: Exception) -> str:
    return f"Git failed reading the spec folder: {error}"


def word_removal_failed(appeal: Appeal, error: Exception) -> str:
    return f"Orbit couldn't remove {appeal.test}, so appeal {appeal.id} stays open: {error}"


def word_takeback_unsaved(appeal: Appeal, error: Exception) -> str:
    return f"Orbit took appeal {appeal.id} back but couldn't save the session: {error}"


def word_work_undropped(ref: str, error: Exception) -> str:
    return f"Orbit couldn't delete {ref}, which kept a coder's work for a repair: {error}"


def word_test_unread(error: Exception) -> str:
    return f"(Orbit couldn't read it: {error})"


def word_appealed_again(test: str, kind: str) -> str:
    return f"You already appealed {test} as {kind}: a task appeals each test once per kind."


def word_unknown_appeal(appeal_id: str) -> str:
    return f"There's no appeal {appeal_id or 'by that id'}."


def word_answered_already(appeal_id: str) -> str:
    return f"Appeal {appeal_id} is already answered."


def word_task_gone(appeal: Appeal) -> str:
    return (
        f"Task {appeal.task} was removed, so appeal {appeal.id} has nothing left to answer and"
        f" {appeal.test} stands."
    )


def word_repairing(appeal_id: str) -> str:
    return f"Appeal {appeal_id} waits for a prover's repair."


def word_change_asked(appeal: Appeal) -> str:
    return (
        f"The planner asked for this change on appeal {appeal.id}; make it and call repair_proof,"
        " or give up."
    )


def word_appeal_reply(appeal: Appeal) -> str:
    if appeal.kind == "repair":
        return (
            f"Orbit sent appeal {appeal.id} to a prover to repair {appeal.test} and pauses the run"
            " until it's repaired; a new agent then carries on the task, with your changes kept."
            " End your turn now."
        )
    return (
        f"Orbit sent appeal {appeal.id} to the planner and pauses the run until it answers; a new"
        " agent then carries on the task, with your changes kept. End your turn now."
    )


def word_appeal_waiting(appeal_id: str) -> str:
    return f"Waiting for the planner's answer to appeal {appeal_id}."


def word_repair_waiting(appeal_id: str) -> str:
    return f"Waiting for a prover's repair of the test appeal {appeal_id} names."


def word_appeal_wait(appeal: Appeal) -> str:
    """Why a task waits for ``appeal``: for the planner's answer, or for a prover's repair."""
    if appeal.state == "repairing":
        return word_repair_waiting(appeal.id)
    return word_appeal_waiting(appeal.id)


def word_planner_appeal(appeal: Appeal, text: str, referral: str = "") -> str:
    """The planner's message of ``appeal`` of the test of ``text``, with the prover's
    ``referral`` when a repair passed it on."""
    shown = keep_head(text, MAX_TEST_CHARACTERS, CUT_MARK)
    referred = f"\n\nA prover passed it to you: {referral}" if referral else ""
    return (
        f"Task {appeal.task} appeals the spec test {appeal.test}, as appeal {appeal.id}"
        f" ({appeal.kind}). Its reason: {appeal.reason}{referred}\n\nThe test in Orbit's copy of"
        f" the spec folder:\n\n{shown}\n\nAnswer it with answer_appeal: keep when the test is"
        " right, so the code must meet it; change when it means the right thing but should be"
        " written another way, saying how in the note, and a prover changes it; remove when it"
        " asserts behaviour the plan doesn't want."
    )


@dataclass(frozen=True)
class SpecBase:
    """The spec ``folder`` at the base and the paths git tracks under it there, ``listed``."""

    folder: str
    listed: Collection[str]


VariantHeld = Literal["held", "none"]


@dataclass(frozen=True)
class RepairScope:
    """What a repair of a test may edit, ``files``, and whether its proof has a hidden
    ``variant``."""

    files: tuple[str, ...]
    variant: VariantHeld


def list_repair_files(test: str, proofs: Sequence[StoredProof], base: SpecBase) -> tuple[str, ...]:
    """The files a repair of ``test`` may edit: every file of the rule among the carried
    ``proofs`` that holds it, or else, for a test no proof holds, the files of the rule in the
    ``base``'s lint folder it belongs to, or else the test alone."""
    held = list_test_proofs(proofs, test)
    rule = next((stored.proof for stored in held if stored.proof.kind == "rule"), None)
    if rule is not None:
        return tuple(rule.files)
    folder_rule = () if held else list_folder_rule_files(test, base)
    return folder_rule or (test,)


def list_folder_rule_files(test: str, base: SpecBase) -> tuple[str, ...]:
    """The files of the rule ``test`` belongs to in the ``base``'s lint folder: every tracked file
    beside it, when they hold its flag and accept examples; none for a test elsewhere."""
    if not is_spec_path(test, build_kind_folder(base.folder, "rule")):
        return ()
    directory = test.rpartition("/")[0]
    files = tuple(path for path in base.listed if path.rpartition("/")[0] == directory)
    return files if test in files and has_rule_examples(files) else ()


def find_repair_scope(test: str, proofs: Sequence[StoredProof], base: SpecBase) -> RepairScope:
    """What a repair of ``test`` may edit, as :func:`list_repair_files` says, and whether a
    carried proof of ``proofs`` holding it has a hidden variant."""
    held = list_test_proofs(proofs, test)
    variant: VariantHeld = "held" if any(stored.proof.hidden for stored in held) else "none"
    return RepairScope(list_repair_files(test, proofs, base), variant)


def word_repair_prompt(appeal: Appeal, text: str, scope: RepairScope) -> str:
    """The repair task's prompt for ``appeal`` of the test of ``text``, which may edit only
    ``scope``'s files, asking for a new hidden variant when the test's proof has one, with
    nothing of the old one."""
    files = scope.files
    shown = keep_head(text, MAX_TEST_CHARACTERS, CUT_MARK)
    asked = (
        f"The planner answered change: {appeal.note}"
        if appeal.verdict == "change"
        else "The coder says the test means the right thing but can't run, fails a check, or, for"
        " a rule, flags correct code."
    )
    may = (
        f"You may edit only {files[0]}."
        if len(files) == 1
        else f"You may edit only this rule's files: {', '.join(files)}."
    )
    refer = (
        ""
        if appeal.verdict == "change"
        else " If the repair would change what the test means, call refer_appeal with the appeal"
        " and why, and the planner answers it instead."
    )
    return (
        f"Repair the spec test {appeal.test}, appealed by task {appeal.task} as appeal"
        f" {appeal.id} ({appeal.kind}). The coder's reason: {appeal.reason}\n\n{asked}\n\nThe"
        f" test in Orbit's copy of the spec folder:\n\n{shown}\n\nYour copy holds the coder's"
        f" work so far. {may} When the test is repaired, call repair_proof with the appeal, the"
        " files you edited and a note saying what you changed and why; Orbit confirms the new"
        f" version before it's agreed.{refer}{_word_variant_ask(scope.variant)}"
    )


def _word_variant_ask(variant: VariantHeld) -> str:
    if variant == "none":
        return ""
    return (
        "\n\nThe test's proof has a hidden variant, checking the same case another way, which"
        " no agent sees. Write a new variant of the case beside the repaired test, in its folder"
        " under new names, and give its files to repair_proof as hidden, in the form attach_proof"
        " takes them: it replaces the old variant once Orbit confirms both. Without one, or with"
        " one Orbit refuses, the old variant is dropped."
    )


def word_answer_reply(appeal: Appeal) -> str:
    if appeal.state == "repairing":
        return (
            f"Appeal {appeal.id} goes to a prover to change {appeal.test} as your note says; task"
            f" {appeal.task} carries on once Orbit confirms the change."
        )
    return f"Answered appeal {appeal.id} {appeal.verdict}; task {appeal.task} carries on."


def word_repair_reply(appeal: Appeal) -> str:
    return (
        f"Orbit confirmed your repair of {appeal.test}: appeal {appeal.id} is answered, and task"
        f" {appeal.task} carries on."
    )


def word_referral_reply(appeal: Appeal) -> str:
    return f"Orbit sent appeal {appeal.id} to the planner."


def word_repair_ending(state: TaskState | None) -> str:
    return "The task was removed." if state is None else find_ending_reason(state)


def word_repair_unfinished(reason: str) -> str:
    stripped = reason.strip().rstrip(".")
    ended = "The prover's repair ended without an answer"
    return f"{ended}: {stripped}." if stripped else f"{ended}."


def _strip_period(note: str) -> str:
    return note.rstrip().rstrip(".")


def word_answered_brief(appeal: Appeal) -> str:
    said = (
        f"Appeal {appeal.id} of {appeal.test} was answered {appeal.verdict} by the"
        f" {appeal.answered_by or 'planner'}: {_strip_period(appeal.note)}."
    )
    match appeal.verdict:
        case "keep":
            return f"{said} Your code must meet the test."
        case "change":
            return (
                f"{said} The test is changed in your spec folder; your code must meet the new"
                " version, and Orbit commits the change with your work."
            )
        case _:
            return f"{said} The test is removed; Orbit commits its removal with your work."


def add_answered_briefs(prompt: str, appeals: Sequence[Appeal]) -> str:
    answered = [word_answered_brief(appeal) for appeal in appeals if appeal.state == "answered"]
    return "\n\n".join([prompt, *answered])


def word_changed_notice(appeal: Appeal) -> str:
    return (
        f"{appeal.test} was changed on appeal {appeal.id}, agreed by the"
        f" {appeal.answered_by or 'planner'}: {_strip_period(appeal.note)}."
    )


def word_removed_notice(appeal: Appeal) -> str:
    return (
        f"{appeal.test} was removed on appeal {appeal.id}, agreed by the planner:"
        f" {_strip_period(appeal.note)}."
    )


def word_appeal_refusal(appeal_id: str) -> str:
    return (
        f"The run waits for the planner's answer to appeal {appeal_id}; remove the task that"
        " appealed to run the others."
    )


def word_repair_refusal(appeal_id: str) -> str:
    return (
        f"The run waits for a prover's repair on appeal {appeal_id}; remove the task that appealed"
        " to run the others."
    )


def word_held_run(appeal: Appeal) -> str:
    """Why the user's run is refused while ``appeal`` holds its task waiting."""
    if appeal.state == "repairing":
        return word_repair_refusal(appeal.id)
    return word_appeal_refusal(appeal.id)


def word_appeal_resuming(appeal_id: str) -> str:
    return f"Starting the run again: the planner answered appeal {appeal_id}."


APPEAL_DROPPED_NOTE = "Starting the run again: the task waiting on its appeal was removed."
