from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Literal, assert_never

from pydantic import NonNegativeInt

from orbit.agent.domain.commits import Commit
from orbit.agent.domain.roles import SuggestionMode
from orbit.agent.domain.verification import (
    CheckSet,
    SetVisibility,
    VerificationStep,
    choose_visibility,
)
from orbit.protocol import MergeHold, extract_title
from orbit.wording import counted, shorten_commit, word_undone

FIX_TITLE = "Fix the failing set: "

_FIX_INSTRUCTIONS = (
    "Find and fix the cause so the set passes again, leaving its checks as strong as they were:"
    " the same thresholds, the same tests, the same code under coverage. Merges into the user's"
    " branch are held until it passes; your work lands as soon as it's verified."
)


@dataclass(frozen=True)
class Hold:
    name: str
    commit: str
    step: str
    output: str
    fixes: NonNegativeInt = 0
    visibility: SetVisibility = "shown"

    @property
    def key(self) -> str:
        return self.name


type HoldProof = Literal["proven", "none"]
"""Whether a blocking finding's hold was filed for a proven finding, or for one proving didn't
run for."""


@dataclass(frozen=True)
class FindingHold:
    lens: str
    commit: str
    title: str
    task: str
    batch: str | None
    fixes: NonNegativeInt = 1
    proof: HoldProof = "none"
    findings: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        return f"finding:{self.lens}:{self.commit}:{self.title}"


type AnyHold = Hold | FindingHold


@dataclass(frozen=True)
class HoldDecision:
    holds: tuple[AnyHold, ...]
    notes: tuple[str, ...] = ()
    fix: bool = False


@dataclass(frozen=True)
class LensFiling:
    lens: str
    proof: HoldProof = "none"
    findings: tuple[str, ...] = ()


@dataclass(frozen=True)
class BlockingTask:
    lens: str
    commit: str
    title: str
    reviewed: str | None
    other_lenses: tuple[str, ...] = ()
    filings: tuple[LensFiling, ...] = ()

    @property
    def lenses(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.lens, *self.other_lenses)))

    def find_filing(self, lens: str) -> LensFiling:
        return next((filing for filing in self.filings if filing.lens == lens), LensFiling(lens))


type FindingFiling = Literal["held", "fixed_again", "stepped_in"]


@dataclass(frozen=True)
class FindingFix:
    task: str
    batch: str
    placed: SuggestionMode


BLOCKING_REASON = "blocking finding"


def word_held(name: str, commit: str) -> str:
    return f"Merges held: {name} failed on {shorten_commit(commit)}. A fix is queued first."


def word_resumed(name: str) -> str:
    return f"Merges resumed: {name} passed."


NOT_HELD = "Merges aren't held."


def word_released(names: Sequence[str], lenses: Sequence[str] = ()) -> str:
    return f"Merges resumed by hand; {word_undone(names, lenses)}."


def word_finding_held(hold: FindingHold, placed: SuggestionMode) -> str:
    return (
        f"Merges held: a blocking finding from {hold.lens} in {shorten_commit(hold.commit)}:"
        f" {hold.title}. {_word_fix_placed(placed)}"
    )


def _word_fix_placed(placed: SuggestionMode) -> str:
    match placed:
        case "queued":
            return "Its fix is queued first."
        case "draft":
            return "Its fix waits first as a draft for the user to accept."
        case _:
            assert_never(placed)


def word_finding_resumed(lens: str) -> str:
    return f"Merges resumed: the finding from {lens} is fixed."


def word_finding_step_in(lens: str, fixes: int) -> str:
    return (
        f"The finding from {lens} still holds after {counted(fixes, 'fix', 'fixes')}; merges stay"
        " held. Release with ctrl+f or fix it yourself."
    )


def word_unchecked(lens: str) -> str:
    return (
        f"The finding from {lens} can't be checked by a review; merges stay held. Release with"
        " ctrl+f or fix it yourself."
    )


def word_finding_rechecked(lens: str) -> str:
    return f"The finding from {lens} will be checked again by a review once its fix lands."


def word_step_in(name: str, fixes: int) -> str:
    return (
        f"{name} still fails after {counted(fixes, 'fix', 'fixes')}; merges stay held. Release"
        " with ctrl+f or fix it yourself."
    )


def find_hold(holds: Sequence[AnyHold], name: str) -> Hold | None:
    return next((hold for hold in filter_set_holds(holds) if hold.name == name), None)


def filter_set_holds(holds: Sequence[AnyHold]) -> tuple[Hold, ...]:
    return tuple(hold for hold in holds if isinstance(hold, Hold))


def filter_finding_holds(holds: Sequence[AnyHold]) -> tuple[FindingHold, ...]:
    return tuple(hold for hold in holds if isinstance(hold, FindingHold))


def decide_failure(
    holds: Sequence[AnyHold], failed: Hold, limit: int, fixing: bool
) -> HoldDecision:
    held = find_hold(holds, failed.name)
    others = lift_hold(holds, failed.name)
    tried = 0 if held is None else held.fixes
    notes = () if held is not None else (word_held(failed.name, failed.commit),)
    if fixing:
        return HoldDecision((*others, replace(failed, fixes=tried)), notes)
    if tried >= limit:
        return HoldDecision(
            (*others, replace(failed, fixes=tried)), (*notes, word_step_in(failed.name, tried))
        )
    return HoldDecision((*others, replace(failed, fixes=tried + 1)), notes, fix=True)


def decide_unlanded_fix(
    holds: Sequence[AnyHold], name: str, limit: int, fixing: bool
) -> HoldDecision:
    held = find_hold(holds, name)
    if held is None or fixing:
        return HoldDecision(tuple(holds))
    return decide_failure(holds, held, limit, fixing=False)


def lift_hold(holds: Sequence[AnyHold], key: str) -> tuple[AnyHold, ...]:
    return tuple(hold for hold in holds if hold.key != key)


def find_refiled_hold(holds: Sequence[AnyHold], filed: BlockingTask) -> FindingHold | None:
    return next(
        (
            hold
            for hold in filter_finding_holds(holds)
            if hold.lens in filed.lenses and hold.batch is not None and hold.batch == filed.reviewed
        ),
        None,
    )


def decide_filing(holds: Sequence[AnyHold], filed: BlockingTask, limit: int) -> FindingFiling:
    held = find_refiled_hold(holds, filed)
    if held is None:
        return "held"
    return "stepped_in" if held.fixes >= limit else "fixed_again"


def decide_blocking(
    holds: Sequence[AnyHold], filed: BlockingTask, fix: FindingFix, limit: int
) -> HoldDecision:
    held = find_refiled_hold(holds, filed)
    task, batch = fix.task, fix.batch
    if held is None:
        own = filed.find_filing(filed.lens)
        new = FindingHold(
            filed.lens, filed.commit, filed.title, task, batch, 1, own.proof, own.findings
        )
        return HoldDecision((*holds, new), (word_finding_held(new, fix.placed),))
    if held.fixes >= limit:
        note = word_finding_step_in(held.lens, held.fixes)
        return HoldDecision(merge_holds(holds, (replace(held, batch=None),)), (note,))
    refiled = filed.find_filing(held.lens)
    again = replace(
        held,
        task=task,
        batch=batch,
        fixes=held.fixes + 1,
        proof=refiled.proof,
        findings=refiled.findings,
    )
    return HoldDecision(merge_holds(holds, (again,)))


type MergePassEnding = Literal["completed", "incomplete"]


@dataclass(frozen=True)
class FixedBy:
    """Finding ``finding`` from lens ``lens``, filed into fix task ``task``."""

    lens: str
    task: str
    finding: str


@dataclass(frozen=True)
class FixReview:
    batch: str
    completed: frozenset[str]
    blocking: frozenset[str] = frozenset()
    merged: MergePassEnding = "incomplete"
    verified: frozenset[FixedBy] = frozenset()
    reopened: frozenset[FixedBy] = frozenset()


def decide_fix_review(holds: Sequence[AnyHold], review: FixReview) -> HoldDecision:
    checked = _fixed_in(holds, review.batch)
    fixed = tuple(hold for hold in checked if _is_cleared(hold, review))
    unchecked = tuple(hold for hold in checked if hold not in fixed)
    notes = tuple(word_finding_resumed(hold.lens) for hold in fixed)
    return _with_unchecked(HoldDecision(_without(holds, fixed), notes), unchecked)


def _fixed_in(holds: Sequence[AnyHold], batch: str) -> tuple[FindingHold, ...]:
    return tuple(hold for hold in filter_finding_holds(holds) if hold.batch == batch)


def _is_cleared(hold: FindingHold, review: FixReview) -> bool:
    match hold.proof:
        case "proven":
            return _is_verified(hold, review)
        case "none":
            return _is_reported_clear(hold, review)
        case _:
            assert_never(hold.proof)


def _is_verified(hold: FindingHold, review: FixReview) -> bool:
    verified = _list_judged(hold, review.verified)
    held = frozenset(hold.findings) or verified
    return bool(held) and held <= verified and not _list_judged(hold, review.reopened)


def _list_judged(hold: FindingHold, judged: Iterable[FixedBy]) -> frozenset[str]:
    return frozenset(
        fixed.finding
        for fixed in judged
        if fixed.lens == hold.lens
        and fixed.task == hold.task
        and (not hold.findings or fixed.finding in hold.findings)
    )


def _is_reported_clear(hold: FindingHold, review: FixReview) -> bool:
    decided = hold.lens not in review.blocking or review.merged == "completed"
    return hold.lens in review.completed and decided


def _without(holds: Sequence[AnyHold], dropped: Collection[AnyHold]) -> tuple[AnyHold, ...]:
    return tuple(hold for hold in holds if hold not in dropped)


def decide_proven_fix(holds: Sequence[AnyHold], tasks: Collection[str]) -> HoldDecision:
    fixed = tuple(hold for hold in filter_finding_holds(holds) if hold.task in tasks)
    notes = tuple(word_finding_resumed(hold.lens) for hold in fixed)
    return HoldDecision(_without(holds, fixed), notes)


def decide_unreviewed(
    holds: Sequence[AnyHold], unreviewed: Collection[FindingHold]
) -> HoldDecision:
    return _with_unchecked(HoldDecision(tuple(holds)), unreviewed)


def filter_unchecked_holds(
    holds: Sequence[AnyHold], tasks: Collection[str]
) -> tuple[FindingHold, ...]:
    return tuple(
        hold for hold in filter_finding_holds(holds) if hold.batch is None and hold.task in tasks
    )


def decide_reopened_fix(
    holds: Sequence[AnyHold], tasks: Collection[str], batch: str
) -> HoldDecision:
    reopened = filter_unchecked_holds(holds, tasks)
    armed = tuple(replace(hold, batch=batch) if hold in reopened else hold for hold in holds)
    return HoldDecision(armed, tuple(word_finding_rechecked(hold.lens) for hold in reopened))


def _with_unchecked(decision: HoldDecision, unchecked: Collection[FindingHold]) -> HoldDecision:
    holds = tuple(_unchecked(hold) if hold in unchecked else hold for hold in decision.holds)
    notes = (*decision.notes, *(word_unchecked(hold.lens) for hold in unchecked))
    return replace(decision, holds=holds, notes=notes)


def _unchecked(hold: AnyHold) -> AnyHold:
    return replace(hold, batch=None) if isinstance(hold, FindingHold) else hold


def holding_sets(sets: Iterable[CheckSet]) -> tuple[CheckSet, ...]:
    return tuple(check_set for check_set in sets if check_set.effect == "holds_merges")


def held_step(sets: Iterable[CheckSet], hold: Hold) -> VerificationStep | None:
    steps = (step for check_set in sets if check_set.name == hold.name for step in check_set.steps)
    return next((step for step in steps if step.name == hold.step), None)


def find_visibility(sets: Iterable[CheckSet], name: str) -> SetVisibility:
    return choose_visibility(
        *(check_set.visibility for check_set in sets if check_set.name == name)
    )


def keep_holds(holds: Sequence[AnyHold], holding: Collection[str]) -> tuple[AnyHold, ...]:
    return tuple(hold for hold in holds if isinstance(hold, FindingHold) or hold.name in holding)


def merge_holds(earlier: Sequence[AnyHold], later: Sequence[AnyHold]) -> tuple[AnyHold, ...]:
    keys = {hold.key for hold in later}
    return (*(hold for hold in earlier if hold.key not in keys), *later)


type Lifted = frozenset[str] | Literal["every"]

NONE_LIFTED: Lifted = frozenset()


def add_lift(lifted: Lifted, key: str) -> Lifted:
    return lifted | {key} if isinstance(lifted, frozenset) else lifted


def _is_lifted(hold: AnyHold, lifted: Lifted) -> bool:
    return lifted == "every" or hold.key in lifted


def unlifted_sets(holding: Collection[str], lifted: Lifted) -> frozenset[str]:
    return frozenset(holding) - lifted if isinstance(lifted, frozenset) else frozenset()


def fold_holds(
    loaded: Sequence[AnyHold],
    holding: Collection[str],
    lifted: Lifted,
    started: Sequence[AnyHold],
) -> tuple[AnyHold, ...]:
    unlifted = tuple(hold for hold in loaded if not _is_lifted(hold, lifted))
    return merge_holds(keep_holds(unlifted, holding), started)


def view_hold(hold: AnyHold) -> MergeHold:
    match hold:
        case Hold():
            return MergeHold(set=hold.name, commit=hold.commit, reason=f"{hold.step} failed")
        case FindingHold():
            return MergeHold(
                set=hold.lens, commit=hold.commit, reason=BLOCKING_REASON, finding=hold.title
            )
        case _:
            assert_never(hold)


def title_fix(name: str) -> str:
    return f"{FIX_TITLE}{name}"


def set_fix_prompt(hold: Hold, subjects: Sequence[str] | None, report: str) -> str:
    if subjects is None:
        since = "Orbit hasn't seen it pass since it started, so it can't list the commits since."
    elif subjects:
        since = "The commits since it last passed:\n" + "".join(f"\n- {s}" for s in subjects)
    else:
        since = "No commit landed since it last passed."
    return (
        f"{title_fix(hold.name)}\n\n"
        f"The set {hold.name} failed on {shorten_commit(hold.commit)} at its step {hold.step}."
        f" {since}\n\n{report}\n\n{_FIX_INSTRUCTIONS}"
    )


def find_fixed_set(prompt: str) -> str | None:
    title = extract_title(prompt)
    return title.removeprefix(FIX_TITLE) if title.startswith(FIX_TITLE) else None


Beneath = Literal["kept", "set_aside"]
"""Whether the work stacked beneath a landing is still in it, or was set aside as refused."""


def choose_rechecked[T](landed: Sequence[T], beneath: Beneath) -> tuple[T, ...]:
    """The pieces of ``landed``, the landing's own last, whose proofs its recheck runs: all of
    them while the work beneath is kept, and only its own once that's set aside."""
    return tuple(landed) if beneath == "kept" else tuple(landed[-1:])


def find_piece_span(
    commits: Sequence[Commit], base: str, pieces: Sequence[HeldPiece], index: int
) -> tuple[str, str] | None:
    """The commit the piece at ``index`` of the held ``pieces`` sits on among ``commits``, oldest
    first from ``base``, and its last commit, taken by the pieces' counts within the run
    :func:`find_held_tip` finds of those whose subjects are known: none for a piece whose
    subjects aren't known, or when no run matches; commits above that run are left out whatever
    their subjects."""
    end = _find_piece_end(_find_held_run(commits, _list_known(pieces)), pieces, index)
    if end is None:
        return None
    first = end + 1 - pieces[index].count
    start = commits[first - 1].id if first else base
    return start, commits[end].id


def find_stacked_commits(
    commits: Sequence[Commit], pieces: Sequence[HeldPiece]
) -> tuple[str | None, ...]:
    """The last commit of each of the ``pieces`` stacked among ``commits``, both oldest first,
    taken by the pieces' counts within the run :func:`find_held_tip` finds of those whose
    subjects are known, and the last of ``commits`` for a piece whose subjects aren't known.
    When no run matches, as when a rebase dropped a commit already upstream, each piece gets its
    last commit within the longest, then earliest, stretch of ``commits`` whose subjects are the
    pieces' in order, some missing, and none when none of its commits is there; commits above
    the run or the stretch are left out whatever their subjects."""
    run = _find_held_run(commits, _list_known(pieces))
    ends = _find_run_ends(run, pieces) if run is not None else _find_surviving_ends(commits, pieces)
    return tuple(
        _name_stacked_last(commits, piece, end) for piece, end in zip(pieces, ends, strict=True)
    )


def _find_run_ends(run: range, pieces: Sequence[HeldPiece]) -> tuple[int | None, ...]:
    return tuple(_find_piece_end(run, pieces, index) for index in range(len(pieces)))


def _find_surviving_ends(
    commits: Sequence[Commit], pieces: Sequence[HeldPiece]
) -> tuple[int | None, ...]:
    held = tuple(
        (index, subject) for index, piece in enumerate(pieces) for subject in piece.subjects
    )
    stretch = _find_longest_stretch(_list_subjects(commits), held)
    return tuple(
        max((at for at, owner in stretch if owner == index), default=None)
        for index in range(len(pieces))
    )


def _find_longest_stretch(
    subjects: tuple[str, ...], held: Sequence[tuple[int, str]]
) -> tuple[tuple[int, int], ...]:
    stretches = (
        tuple(enumerate(_find_owners_in_order(subjects[start:], held), start))
        for start in range(len(subjects))
    )
    return max(stretches, key=len, default=())


def _find_owners_in_order(
    subjects: tuple[str, ...], held: Sequence[tuple[int, str]]
) -> tuple[int, ...]:
    found = next((at for at, (_, subject) in enumerate(held) if subjects[:1] == (subject,)), None)
    if found is None:
        return ()
    return (held[found][0], *_find_owners_in_order(subjects[1:], held[found + 1 :]))


def _name_stacked_last(commits: Sequence[Commit], piece: HeldPiece, end: int | None) -> str | None:
    if not piece.subjects:
        return commits[-1].id if commits else None
    return None if end is None else commits[end].id


def _find_piece_end(run: range | None, pieces: Sequence[HeldPiece], index: int) -> int | None:
    if run is None or not pieces[index].subjects:
        return None
    return run.start + sum(each.count for each in _list_known(pieces[: index + 1])) - 1


def _list_known(pieces: Sequence[HeldPiece]) -> tuple[HeldPiece, ...]:
    return tuple(piece for piece in pieces if piece.subjects)


def find_own_start(commits: Sequence[Commit], base: str, own: int) -> str:
    """The commit a task's ``own`` commits, the last of ``commits``, oldest first from ``base``,
    sit on: the one just beneath them, or ``base`` when nothing else is."""
    beneath = commits[: max(len(commits) - own, 0)]
    return beneath[-1].id if beneath else base


@dataclass(frozen=True)
class HeldPiece:
    """A piece of Orbit's own work waiting to merge: the ``count`` of commits Orbit made for it,
    and their ``subjects``, oldest first, none if they aren't known."""

    count: int
    subjects: tuple[str, ...]


def find_held_tip(commits: Sequence[Commit], base: str, pieces: Sequence[HeldPiece]) -> str:
    """The commit Orbit vouches for among ``commits``, oldest first from ``base``: the last of the
    earliest run of as many commits as its waiting ``pieces`` counted whose subjects are the
    pieces', in order, else ``base``; commits above that run, an agent's own, are left out
    whatever their subjects."""
    run = _find_held_run(commits, pieces)
    return commits[run[-1]].id if run else base


def _find_held_run(commits: Sequence[Commit], pieces: Sequence[HeldPiece]) -> range | None:
    held = _list_held_subjects(pieces)
    size = sum(piece.count for piece in pieces)
    runs = (
        range(start, start + size)
        for start in range(len(commits) - size + 1)
        if _list_subjects(commits[start : start + size]) == held
    )
    return next(runs, None)


def _list_subjects(commits: Sequence[Commit]) -> tuple[str, ...]:
    return tuple(commit.subject for commit in commits)


def _list_held_subjects(pieces: Sequence[HeldPiece]) -> tuple[str, ...]:
    return tuple(subject for piece in pieces for subject in piece.subjects)
