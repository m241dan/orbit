from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field

from orbit.agent.domain.proofs import StoredProof, is_spec_path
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

MAX_REASON_CHARACTERS = 2000
MAX_NOTE_CHARACTERS = 2000
MAX_TEST_CHARACTERS = 8000

PLANNER_KINDS: frozenset[str] = frozenset({"behaviour"})
_PLANNER_VERDICTS: Mapping[str, AppealVerdict] = {"keep": "keep", "remove": "remove"}

NO_REASON = "appeal_spec needs a reason: why the test is wrong for this task."
NO_KIND = 'appeal_spec refused: kind must be "behaviour".'
NO_NOTE = "answer_appeal needs a note saying why."
NO_VERDICT = 'answer_appeal refused: verdict must be "keep" or "remove".'
NO_PLANNER = "No planner can answer an appeal; make the test pass or give up."
NOTHING_TO_APPEAL = (
    "This task carries no proofs and the project has no spec folder, so there's no spec test to"
    " appeal."
)
NO_APPEALS = "Orbit isn't taking appeals."
NOTHING_LEFT = "Nothing left to do: its proofs were removed on appeal."


@dataclass(frozen=True)
class Appeal:
    """Task ``task``'s appeal ``id`` of the spec test at ``test``; ``agreed`` is the change to the
    spec folder answering it agreed, each path's new text or ``None`` for a deletion."""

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
    kind = read_words(arguments, "kind")
    reason = keep_head(read_text(arguments, "reason").strip(), MAX_REASON_CHARACTERS, CUT_MARK)
    refusal = _refuse_request(test, kind, reason, spec_paths) or _refuse_again(test, kind, earlier)
    if refusal is not None:
        return ArgumentsRefused(refusal)
    return AppealRequest(test, "behaviour", reason)


def _refuse_request(test: str, kind: str, reason: str, spec_paths: Collection[str]) -> str | None:
    if kind not in PLANNER_KINDS:
        return NO_KIND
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
    verdict = _PLANNER_VERDICTS.get(read_words(arguments, "verdict"))
    note = keep_head(read_text(arguments, "note").strip(), MAX_NOTE_CHARACTERS, CUT_MARK)
    if verdict is None:
        return ArgumentsRefused(NO_VERDICT)
    return AppealAnswer(appeal, verdict, note) if note else ArgumentsRefused(NO_NOTE)


def find_appeal(appeals: Sequence[Appeal], appeal_id: str) -> Appeal | None:
    return next((appeal for appeal in appeals if appeal.id == appeal_id), None)


def find_answer_refusal(
    appeals: Sequence[Appeal], answer: AppealAnswer, find: Callable[[str], TaskState | None]
) -> str | None:
    """Why ``answer`` is refused: its appeal is unknown, already answered, or its task is no longer
    on the board ``find`` looks tasks up in; ``None`` when it's taken."""
    appeal = find_appeal(appeals, answer.appeal)
    if appeal is None:
        return word_unknown_appeal(answer.appeal)
    if appeal.state != "open":
        return word_answered_already(appeal.id)
    if find(appeal.task) is None:
        return word_task_gone(appeal)
    return None


def open_appeal(request: AppealRequest, task_id: str, number: int) -> Appeal:
    return Appeal(f"A{number}", task_id, request.test, request.kind, request.reason)


def close_appeal(appeal: Appeal, answer: AppealAnswer, agreed: AgreedChanges) -> Appeal:
    return replace(
        appeal,
        state="answered",
        verdict=answer.verdict,
        note=answer.note,
        answered_by="planner",
        agreed=dict(agreed),
    )


def replace_appeal(appeals: Sequence[Appeal], changed: Appeal) -> tuple[Appeal, ...]:
    return tuple(changed if appeal.id == changed.id else appeal for appeal in appeals)


def drop_appeal(appeals: Sequence[Appeal], appeal_id: str) -> tuple[Appeal, ...]:
    return tuple(appeal for appeal in appeals if appeal.id != appeal_id)


def list_task_appeals(appeals: Sequence[Appeal], task_ids: Collection[str]) -> tuple[Appeal, ...]:
    return tuple(appeal for appeal in appeals if appeal.task in task_ids)


def find_open_appeal(appeals: Sequence[Appeal], task_id: str) -> Appeal | None:
    return next(
        (appeal for appeal in appeals if appeal.task == task_id and appeal.state == "open"), None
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
    """The open appeal whose task, among the ``pending`` task ids, waits for its answer."""
    return next(
        (appeal for appeal in appeals if appeal.state == "open" and appeal.task in pending), None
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


def list_unlanded_proofs(proofs: Sequence[StoredProof]) -> tuple[StoredProof, ...]:
    return tuple(stored for stored in proofs if stored.proof.state == "confirmed")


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


def word_appeal_reply(appeal: Appeal) -> str:
    return (
        f"Orbit sent appeal {appeal.id} to the planner and pauses the run until it answers; a new"
        " agent then carries on the task, with your changes kept. End your turn now."
    )


def word_appeal_waiting(appeal_id: str) -> str:
    return f"Waiting for the planner's answer to appeal {appeal_id}."


def word_planner_appeal(appeal: Appeal, text: str) -> str:
    shown = keep_head(text, MAX_TEST_CHARACTERS, CUT_MARK)
    return (
        f"Task {appeal.task} appeals the spec test {appeal.test}, as appeal {appeal.id}"
        f" ({appeal.kind}). Its reason: {appeal.reason}\n\nThe test in Orbit's copy of the spec"
        f" folder:\n\n{shown}\n\nAnswer it with answer_appeal: keep when the test is right, so the"
        " code must meet it; remove when it asserts behaviour the plan doesn't want."
    )


def word_answer_reply(appeal: Appeal) -> str:
    return f"Answered appeal {appeal.id} {appeal.verdict}; task {appeal.task} carries on."


def _strip_period(note: str) -> str:
    return note.rstrip().rstrip(".")


def word_answered_brief(appeal: Appeal) -> str:
    said = (
        f"Appeal {appeal.id} of {appeal.test} was answered {appeal.verdict} by the planner:"
        f" {_strip_period(appeal.note)}."
    )
    if appeal.verdict == "keep":
        return f"{said} Your code must meet the test."
    return f"{said} The test is removed; Orbit commits its removal with your work."


def add_answered_briefs(prompt: str, appeals: Sequence[Appeal]) -> str:
    answered = [word_answered_brief(appeal) for appeal in appeals if appeal.state == "answered"]
    return "\n\n".join([prompt, *answered])


def word_removed_notice(appeal: Appeal) -> str:
    return (
        f"{appeal.test} was removed on appeal {appeal.id}, agreed by the planner:"
        f" {_strip_period(appeal.note)}."
    )


def word_dismissal_reason(appeal_id: str, note: str) -> str:
    return f"Removed on appeal {appeal_id}: {note}"


def word_appeal_refusal(appeal_id: str) -> str:
    return (
        f"The run waits for the planner's answer to appeal {appeal_id}; remove the task that"
        " appealed to run the others."
    )


def word_appeal_resuming(appeal_id: str) -> str:
    return f"Starting the run again: the planner answered appeal {appeal_id}."


APPEAL_DROPPED_NOTE = (
    "Starting the run again: the task waiting for the planner's answer to its appeal was removed."
)
