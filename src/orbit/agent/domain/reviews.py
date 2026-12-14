"""When work is reviewed, and what a review may suggest.

A commit from one of the user's tasks (or the planner's) is reviewed on its own, in round 0. A
review's suggestions become a **batch** of tasks one round on; once every task in a batch has
finished, the batch's commits are reviewed together, and so on. A batch at the last round isn't
reviewed: review pauses until the user's next task lands, which bounds how much work reviews can
generate by themselves. A named set's run reported to finding roles, through a trigger on
``set_finished``, is reviewed as one commit is, its suggestions a batch at round 1.
"""

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from textwrap import indent
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict

from orbit.agent.domain.knowledge import Concept, sample_concepts
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.review_sample import Choose, Draw, sample_files, with_sample
from orbit.agent.domain.roles import Role
from orbit.agent.domain.tool_arguments import read_text, read_words
from orbit.protocol import (
    ENDED_FOR_GOOD_STATUSES,
    MANUAL_ORIGIN,
    PLANNER_ORIGIN,
    REVIEW_ORIGIN,
    REVIEW_ROLES,
    SUPER_REVIEW,
    UNSETTLED_STATUSES,
    FindingState,
    TaskOrigin,
    TaskState,
    extract_title,
)
from orbit.wording import keep_head, shorten_commit

# Characters of diff quoted in a review task; a reviewer can read files for more.
DIFF_LIMIT = 30000
# Characters of the reviewed commits' messages quoted in a merge pass's task; each body is a
# coder's prompt, and the plan it names holds the rest.
MESSAGES_LIMIT = 30000
# Roles of the tasks orbit queues for itself, which no reviewer would suggest.
_ORBITS_ROLES = REVIEW_ROLES
# Queued tasks named in a review task, so the reviewer doesn't suggest them; the rest are counted.
PENDING_LIMIT = 40
# Commits landed since the reviewed one named in a review task, so the reviewer can check its
# findings against them; the rest are counted.
LANDED_LIMIT = 40
# Files the commits since the last super review changed named in a super review's task; the rest
# are counted.
FILES_LIMIT = 100
# Headings of a review task's lists.
_PENDING_HEADING = "Tasks already queued (don't suggest these):"
_LANDED_HEADING = "Landed since (check your findings against these):"
_SAMPLED_HEADING = "Sampled files (read these too):"
_TOUCHED_HEADING = "Concepts the changes touched (read these):"
_CONCEPTS_HEADING = "Sampled concepts (read these too):"
_EVERY_CONCEPT_HEADING = "Every concept (read each):"


@dataclass(frozen=True)
class KnowledgeCount:
    """The repository's knowledge reviews, booked as super reviews but counted apart from them:
    the commit each knowledge review's trigger last had reviewed, its ``commits`` by trigger
    name, the ``reviews`` that sampled concepts, and the number of the one that last
    ``sampled`` each concept, by path."""

    commits: Mapping[str, str] = field(default_factory=dict)
    reviews: int = 0
    sampled: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class SuperReviewCount:
    """The repository's count towards its next super review: ``since_super`` commits counted
    since the last, and ``last_super_commit``, the commit that one reviewed (none before the
    first); with the ``super_reviews`` it has had, the number of the one that last ``sampled``
    each file, by path, and its ``knowledge`` reviews' own count."""

    since_super: int = 0
    last_super_commit: str | None = None
    super_reviews: int = 0
    sampled: Mapping[str, int] = field(default_factory=dict)
    knowledge: KnowledgeCount = field(default_factory=KnowledgeCount)


@dataclass(frozen=True)
class LandedSince:
    """What landed that a review's task lists: the ``subjects`` of the commits, oldest first,
    and, for a super review, the paths of the ``files`` they changed, with the paths of the
    other code files it reads too, ``sampled``; for a knowledge review, the
    ``touched_concepts``, those the files touched, each its path, or an unreadable one's with
    why, the paths of the ``sampled_concepts`` it reads too, and, for a knowledge sweep,
    ``every_concept`` of the bundle, worded as those touched are."""

    subjects: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    sampled: tuple[str, ...] = ()
    touched_concepts: tuple[str, ...] = ()
    sampled_concepts: tuple[str, ...] = ()
    every_concept: tuple[str, ...] = ()


_NOTHING_LANDED = LandedSince()


@dataclass(frozen=True)
class ReviewJob:
    """A review to run: of ``commits``, which are work at ``round``.

    ``batch`` is the batch whose work it is (``None`` for a commit of the user's task),
    ``missing`` the batch's tasks that ended without landing a commit, and ``reviewed`` the
    tasks that landed the commits, in task order. A ``whole`` review is a super review: of the
    whole codebase at its one commit, reviewing no particular task. A review of a ``check_set``
    is of what that named set's run at its one commit reported, reviewing no particular task.
    """

    commits: tuple[str, ...]
    round: int
    batch: str | None
    missing: tuple[str, ...] = ()
    whole: bool = False
    reviewed: tuple[str, ...] = ()
    check_set: str | None = None

    @property
    def origin(self) -> TaskOrigin:
        """The origin a review like it is raised with: ``super-review``, its trigger's, for a
        super review, else ``review``, as a batch's landing, which no one task causes, is raised
        with. The tasks a review suggests take its own task's origin instead, the name of
        whichever trigger queued it."""
        return SUPER_REVIEW if self.whole else REVIEW_ORIGIN


WholeKind = Literal["super", "knowledge"]
"""What a review of the whole codebase is: a super review, or a knowledge review of the docs
bundle, booked as a super review but told of the bundle's concepts rather than a sample of code
files, and counted apart."""


@dataclass(frozen=True)
class ReviewTemplate:
    """What a review task of commits is rendered from: its trigger's ``template`` and the
    ``values`` it was queued with, the trigger's name among them, kept so that it's rendered
    again, told what landed since, as it starts (see :func:`tell_landed_since`)."""

    template: str
    values: Mapping[str, str]


@dataclass(frozen=True)
class ReviewLimits:
    """How much reviews may generate: ``rounds`` is the last round reviewed by itself, and
    ``suggestions`` the tasks one review may suggest. A super review, due as its trigger says,
    may suggest ``super_suggestions`` tasks, and reads a sample of ``super_sample`` code files
    besides those changed since the last; a knowledge review reads a sample of
    ``knowledge_sample`` concepts besides those the changes touched. A lens may report
    ``lens_findings`` findings in one review. Up to ``slots`` of the review lane's tasks run at
    once."""

    rounds: int = 3
    suggestions: int = 5
    super_suggestions: int = 10
    super_sample: int = 10
    knowledge_sample: int = 5
    lens_findings: int = 10
    slots: int = 3


Severity = Literal["blocking", "normal"]
"""How much a finding matters: ``blocking``, which only a role with ``blocking_findings`` may
report, or ``normal``."""

SEVERITIES: tuple[str, ...] = get_args(Severity)
"""The severities, in order."""

FindingOutcome = Literal[
    "undecided", "filed", "merged", "dismissed", "unanswered", "fixed", "given_up"
]
"""What became of a finding: none yet, filed as a task, merged into another finding's task,
dismissed, left undecided by a merge pass that ended, fixed by its task landing, or given up on
by its task."""

ReviewStage = Literal["reviewing", "merging"]
"""Where a review is: its lenses still reviewing, or ``reviews_finished`` raised for it, whose
tasks merge their findings."""

ReviewKind = Literal["commit", "batch", "super", "set"]
"""What a review reviews, as ``reviews_finished``'s ``review`` field says: one commit of the
user's or the planner's, a batch's commits, the whole codebase, or a named set's report."""

NOT_BOOKED_FOR_FINDINGS = "Only reviews orbit queued itself can report findings."
"""The refusal of a finding from a task that isn't booked into a review."""

BLOCKING_REFUSED = (
    "Only a role with blocking_findings = true may report a blocking finding; report it as normal."
)
"""The refusal of a blocking finding from a role that may not report one."""


@dataclass(frozen=True)
class Finding:
    """A finding a lens reported in a review: ``id``, ``F1``, ``F2``, … within the review, the
    ``role`` of the task that reported it, its ``title``, ``body`` and ``severity``, its
    ``outcome``, the ``task`` it was filed in, if any, the ``reason`` given for its outcome, if
    any, and the review task it was ``reported_in``, none for one reported before orbit kept
    it."""

    id: str
    role: str
    title: str
    body: str
    severity: Severity
    outcome: FindingOutcome = "undecided"
    task: str | None = None
    reason: str | None = None
    reported_in: str | None = None


@dataclass(frozen=True)
class FindingReport:
    """A finding as an agent reports it with ``report_finding``: its ``title``, on one line,
    ``body`` and ``severity``."""

    title: str
    body: str
    severity: Severity


@dataclass(frozen=True)
class ReviewGroup:
    """A review of ``job`` with more than one task, or with a task of a finding role (one
    granted ``report_finding``): the tasks it holds are those booked into its batch. Of them,
    ``lenses`` are the finding roles', in the order they were booked, ``merges`` the other
    roles' booked once ``reviews_finished`` was raised for it, its merge passes, and ``ended``
    those that have ended, however they did, in the order they did; ``findings`` are what the
    lenses reported, in id order, and ``stage`` where it is.

    A review of one task of another role keeps no group: it ends as that task does."""

    job: ReviewJob
    lenses: tuple[str, ...] = ()
    ended: tuple[str, ...] = ()
    findings: tuple[Finding, ...] = ()
    stage: ReviewStage = "reviewing"
    merges: tuple[str, ...] = ()


def read_finding_report(arguments: Mapping[str, Any]) -> FindingReport | ArgumentsRefused:
    """The finding an agent reported with ``arguments``, its title on one line; or why it's
    refused."""
    title = read_words(arguments, "title")
    if not title:
        return ArgumentsRefused("A finding needs a title.")
    severity = arguments.get("severity")
    if severity in SEVERITIES:
        return FindingReport(title, read_text(arguments, "body").strip(), severity)
    return ArgumentsRefused(f'A finding\'s severity is "blocking" or "normal", not {severity!r}.')


def with_lens(group: ReviewGroup, task_id: str) -> ReviewGroup:
    """``group`` with task ``task_id`` among its lenses."""
    return replace(group, lenses=_with(group.lenses, task_id))


def with_task(group: ReviewGroup, task_id: str) -> ReviewGroup:
    """``group`` with task ``task_id``, of a role other than a finding role, booked into it:
    among its merge passes once ``reviews_finished`` was raised for it."""
    if group.stage != "merging":
        return group
    return replace(group, merges=_with(group.merges, task_id))


def with_ended(group: ReviewGroup, task_id: str) -> ReviewGroup:
    """``group`` with its task ``task_id`` ended."""
    return replace(group, ended=_with(group.ended, task_id))


def _with(tasks: tuple[str, ...], task_id: str) -> tuple[str, ...]:
    """``tasks`` with ``task_id`` last, unless it's among them already."""
    return tasks if task_id in tasks else (*tasks, task_id)


def finding_refusal(
    group: ReviewGroup, reporter: str, role: Role, report: FindingReport, limit: int
) -> str | None:
    """Why ``report``, from a task of ``role``, named ``reporter``, can't join ``group``'s
    findings, as the role may report ``limit`` of them in one review; ``None`` if it can."""
    if report.severity == "blocking" and not role.blocking_findings:
        return BLOCKING_REFUSED
    if sum(finding.role == reporter for finding in group.findings) >= limit:
        return f"This review has already reported {limit} findings, the most allowed."
    return None


def with_finding(
    group: ReviewGroup, reporter: str, report: FindingReport, task_id: str
) -> tuple[ReviewGroup, Finding]:
    """``group`` with ``report``, from task ``task_id`` of the role ``reporter``, among its
    findings, and the finding it became, numbered after the others."""
    finding = Finding(
        id=f"F{len(group.findings) + 1}",
        role=reporter,
        title=report.title,
        body=report.body,
        severity=report.severity,
        reported_in=task_id,
    )
    return replace(group, findings=(*group.findings, finding)), finding


def list_findings_by_task(group: ReviewGroup) -> dict[str, tuple[FindingState, ...]]:
    """The findings of ``group`` as frontends see them, by the review task that reported them,
    in id order; those reported in no known task are left out."""
    tasks = dict.fromkeys(f.reported_in for f in group.findings if f.reported_in is not None)
    return {
        task_id: tuple(show_finding(f) for f in group.findings if f.reported_in == task_id)
        for task_id in tasks
    }


def show_finding(finding: Finding) -> FindingState:
    """``finding`` as frontends see it: its lens, whether it blocks, and what became of it,
    without its body."""
    return FindingState(
        id=finding.id,
        title=finding.title,
        lens=finding.role,
        blocking=finding.severity == "blocking",
        outcome=finding.outcome,
        task=finding.task,
        reason=finding.reason,
    )


def blocking_roles(group: ReviewGroup) -> frozenset[str]:
    """The roles whose tasks reported a blocking finding in ``group``."""
    return frozenset(finding.role for finding in group.findings if finding.severity == "blocking")


def fan_in_due(group: ReviewGroup) -> bool:
    """Whether ``reviews_finished`` is due for ``group``: it has lenses, all of them have
    ended, and it wasn't raised for it yet."""
    ended = all(task in group.ended for task in group.lenses)
    return group.stage == "reviewing" and bool(group.lenses) and ended


def fan_in_due_again(group: ReviewGroup) -> bool:
    """Whether ``reviews_finished`` is due again for ``group``, restored from a save: it was
    raised for it, but it has findings and no merge pass was booked, as when the session was
    saved while it was being raised, so it may never have queued its merge pass."""
    return group.stage == "merging" and bool(group.findings) and not group.merges


def review_over(group: ReviewGroup, members: Collection[str]) -> bool:
    """Whether ``group``'s review is over, its tasks being ``members``: they have all ended, and
    ``reviews_finished`` was raised for it if it has lenses."""
    raised = not group.lenses or group.stage == "merging"
    return raised and all(task in group.ended for task in members)


def raised_roles(
    job: ReviewJob, groups: Iterable[ReviewGroup], tasks: Sequence[TaskState]
) -> frozenset[str]:
    """The roles that raised a finding of ``groups`` filed, or merged, into one of the tasks of
    the batch ``job`` reviews, those that landed and those that didn't, whatever became of it
    since. A fix in the batch takes the findings of the task it fixes, up the chain of fixes
    ``tasks``, the board's, record. None for a review of no batch."""
    if job.batch is None:
        return frozenset()
    batch = _batch_tasks(job, tasks)
    return frozenset(
        finding.role for group in groups for finding in group.findings if finding.task in batch
    )


def _batch_tasks(job: ReviewJob, tasks: Sequence[TaskState]) -> frozenset[str]:
    """The tasks of the batch ``job`` reviews, those that landed and those that didn't, with
    those they fix, up the chain of fixes ``tasks``, the board's, record."""
    fixes = {state.id: state.fixes for state in tasks}
    return frozenset(
        task for ended in (*job.reviewed, *job.missing) for task in _with_fixed(ended, fixes)
    )


def _with_fixed(task_id: str, fixes: Mapping[str, str | None]) -> tuple[str, ...]:
    """Task ``task_id`` and the tasks it fixes, up the chain of fixes ``fixes``, each task's by
    id, records."""
    fixed = fixes.get(task_id)
    return (task_id,) if fixed is None else (task_id, *_with_fixed(fixed, fixes))


def kept_groups(
    groups: Mapping[str, ReviewGroup],
    open_batches: Collection[str],
    find: Callable[[str], TaskState | None],
) -> dict[str, ReviewGroup]:
    """The ``groups``, by batch, whose batch is among ``open_batches``, or one of whose findings
    was filed into a task, as ``find`` finds it on the board by id, whose batch is: a review's
    findings are kept until the batches they were filed into, its own and the batch of its own
    a blocking finding's fix goes into, have been reviewed, closed or dropped."""
    return {
        batch: group
        for batch, group in groups.items()
        if batch in open_batches or _filed_into(group, open_batches, find)
    }


def _filed_into(
    group: ReviewGroup, open_batches: Collection[str], find: Callable[[str], TaskState | None]
) -> bool:
    """Whether one of ``group``'s findings was filed into a task, as ``find`` finds it on the
    board by id, in one of ``open_batches``; one no longer on the board is in none."""
    found = (find(finding.task) for finding in group.findings if finding.task is not None)
    return any(state is not None and state.batch in open_batches for state in found)


def runnable_tasks(tasks: Iterable[TaskState]) -> set[str]:
    """The ids of the ``tasks`` that could still run: those not done for good, as a task cut
    short, or one yet to settle (pending, running or verifying), isn't."""
    return {state.id for state in tasks if state.status not in ENDED_FOR_GOOD_STATUSES}


def kept_bookings(
    batches: Mapping[str, str],
    jobs: Mapping[str, ReviewJob],
    runnable: Collection[str],
    live: Collection[str],
    held: Collection[str],
) -> frozenset[str]:
    """The tasks booked into reviews, as ``batches`` gives the batch each was booked into by id
    and ``jobs`` what each reviews, whose booking is still needed: one booked into a batch among
    ``live``, the batches still open or whose group is kept, one reviewing one of the ``held``
    batches, a hold's fix's, while that hold may still be checked, or one of the ``runnable``,
    which could still run, whose booking keeps it from running again once its batch is spent.
    A task done for good, or taken off the board, whose batch has closed is forgotten."""
    return frozenset(
        task
        for task, batch in batches.items()
        if batch in live or jobs[task].batch in held or task in runnable
    )


def review_kind(job: ReviewJob) -> ReviewKind:
    """What ``job`` reviews, as ``reviews_finished``'s ``review`` field says."""
    if job.whole:
        return "super"
    if job.check_set is not None:
        return "set"
    return "commit" if job.batch is None else "batch"


def finished_fields(job: ReviewJob, findings: Sequence[Finding]) -> dict[str, str]:
    """The fields of ``reviews_finished`` for the review of ``job`` whose lenses reported
    ``findings``: whether there were ``some`` or ``none``, and what it reviewed."""
    return {"findings": "some" if findings else "none", "review": review_kind(job)}


@dataclass(frozen=True)
class MergeBriefing:
    """What a merge pass is told beside its findings: the titles of the tasks ``pending``, the
    subjects of the commits ``landed_since`` the last one reviewed, and the ``messages`` of the
    reviewed commits, in their order."""

    pending: Sequence[str] = ()
    landed_since: Sequence[str] = ()
    messages: Sequence[str] = ()


def quotes_messages(job: ReviewJob) -> bool:
    """Whether the merge pass of ``job``'s review quotes the reviewed commits' messages: a
    review of the commits of tasks does, a super review or a set report, of no task, doesn't."""
    return review_kind(job) in ("commit", "batch")


def finished_values(
    job: ReviewJob, findings: Sequence[Finding], cap: int, briefing: MergeBriefing
) -> dict[str, str]:
    """The variables of ``reviews_finished`` for the review of ``job`` whose lenses reported
    ``findings``, its batch taking ``cap`` suggestions, told what ``briefing`` says, the lists
    as the review templates render them. ``{messages}`` quotes the reviewed commits' messages,
    each indented under its commit, if :func:`quotes_messages` says so, and is empty otherwise.
    ``{trigger}`` is the caller's."""
    return {
        "title": _merge_title(job),
        "commit": shorten_commit(job.commits[-1]),
        "findings": _paragraphs([_finding_paragraph(finding) for finding in findings]),
        "cap": str(cap),
        "queued": _paragraphs(_pending(briefing.pending)),
        "landed_since": _paragraphs(_landed(briefing.landed_since)),
        "messages": _quoted_messages(job, briefing.messages) if quotes_messages(job) else "",
    }


def _quoted_messages(job: ReviewJob, messages: Sequence[str]) -> str:
    """Each of ``messages``, those of ``job``'s commits in order, indented under the line
    naming its commit, trimmed past :data:`MESSAGES_LIMIT` characters."""
    quoted = [
        f"Reviewed commit {shorten_commit(commit)}:\n{indent(message, '    ')}"
        for commit, message in zip(job.commits, messages, strict=False)
    ]
    return _cut(_paragraphs(quoted), MESSAGES_LIMIT, "messages")


def _merge_title(job: ReviewJob) -> str:
    """The first line of the task merging the findings of ``job``'s review."""
    if job.whole:
        return f"Merge the findings of the super review at {shorten_commit(job.commits[0])}"
    if job.check_set is not None:
        return (
            f"Merge the findings of the {job.check_set} report at {shorten_commit(job.commits[0])}"
        )
    if job.batch is None:
        return f"Merge the findings of the review of commit {shorten_commit(job.commits[0])}"
    return (
        f"Merge the findings of the review of the {len(job.commits)} commits made for review"
        f" {job.batch}"
    )


def _finding_paragraph(finding: Finding) -> str:
    """``finding`` as a paragraph of ``{findings}``: its id, role, severity and title, then its
    body."""
    heading = f"{finding.id} · {finding.role} · {finding.severity}: {finding.title}"
    return f"{heading}\n{finding.body}" if finding.body else heading


class BatchSnapshot(BaseModel):
    """An open batch as it stands: see :class:`ReviewPlanner`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    round: int
    cap: int
    tasks: tuple[str, ...] = ()
    finished: frozenset[str] = frozenset()
    commits: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    landed: tuple[str, ...] = ()
    filling: bool = True


@dataclass
class _Batch:
    round: int
    cap: int
    tasks: list[str] = field(default_factory=list)
    finished: set[str] = field(default_factory=set)
    commits: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    landed: list[str] = field(default_factory=list)
    filling: bool = True  # Its review is still running, and may suggest more.

    def reviewed(self) -> tuple[str, ...]:
        """The batch's tasks that landed commits, in task order."""
        return tuple(task for task in self.tasks if task in self.landed)

    def frozen(self) -> BatchSnapshot:
        """The batch as it stands, to save."""
        return BatchSnapshot(
            round=self.round,
            cap=self.cap,
            tasks=tuple(self.tasks),
            finished=frozenset(self.finished),
            commits=tuple(self.commits),
            missing=tuple(self.missing),
            landed=tuple(self.landed),
            filling=self.filling,
        )

    @classmethod
    def thawed(cls, snapshot: BatchSnapshot) -> _Batch:
        """The batch ``snapshot`` saved."""
        return cls(
            round=snapshot.round,
            cap=snapshot.cap,
            tasks=list(snapshot.tasks),
            finished=set(snapshot.finished),
            commits=list(snapshot.commits),
            missing=list(snapshot.missing),
            landed=list(snapshot.landed),
            filling=snapshot.filling,
        )


class PlannerSnapshot(BaseModel):
    """A :class:`ReviewPlanner`'s state for one session: whether review is ``paused``, the
    number of the ``next_batch``, the ``batches`` still open and the normalised titles of
    every suggestion it accepted, ``suggested``. The counts towards the ``commits`` triggers
    aren't in it: the super review's is kept per repository."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    paused: bool = False
    next_batch: int = 1
    batches: dict[str, BatchSnapshot] = {}
    suggested: frozenset[str] = frozenset()


class LaneSnapshot(BaseModel):
    """A :class:`ReviewLane`'s state for one session: its ``planner``'s, and for each review
    task it queued, the ``jobs`` it reviews and the ``batches`` it suggests into, with the
    ``templates`` each review of commits is rendered from, while it may still run, the
    ``groups`` of the reviews that keep one, by batch, while their batch is open, and the
    ``severities`` merge passes filed tasks at, by task id, while their batch is open.

    The ``jobs`` and ``batches`` are bounded: a task's are dropped once its batch has closed and
    no kept group or merge hold refers to it, unless the task could still run, as one cut short
    on the board could, which they keep from running again (see :func:`kept_bookings`). So they
    hold the reviews of the batches still open or kept, and the reviews cut short that the user
    hasn't removed, rather than every review the session ever queued."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    planner: PlannerSnapshot
    jobs: dict[str, ReviewJob] = {}
    batches: dict[str, str] = {}
    templates: dict[str, ReviewTemplate] = {}
    groups: dict[str, ReviewGroup] = {}
    severities: dict[str, Severity] = {}


def _always() -> bool:
    """Whether reviews of commits can be queued: always."""
    return True


class ReviewPlanner:
    """Tracks batches and decides when to review, within ``limits``: reviews of commits fall due
    only while ``reviewing`` says they can be queued, as a trigger ``review-rounds`` guards can
    fire. It keeps the landings counted toward each ``commits`` trigger, which decide when a
    super review is."""

    def __init__(self, limits: ReviewLimits, reviewing: Callable[[], bool] = _always) -> None:
        self.limits = limits
        self._reviewing = reviewing
        self.paused = False
        # The landings counted toward each commits trigger since it last fired, by name.
        self.counts: Mapping[str, int] = {}
        self.last_super_commit: str | None = None  # The commit it reviewed; none before one.
        self.super_reviews = 0  # The super reviews the repository has had.
        # The number of the super review that last sampled each file, by path.
        self.sampled: Mapping[str, int] = {}
        self.knowledge = KnowledgeCount()  # The knowledge reviews', apart from the super's.
        self._next_batch = 1
        self._open: dict[str, _Batch] = {}
        self._suggested: set[str] = set()  # Normalised titles of the suggestions accepted.

    def snapshot(self) -> PlannerSnapshot:
        """The planner's state for this session, to :meth:`restore` later."""
        batches = {batch_id: batch.frozen() for batch_id, batch in self._open.items()}
        return PlannerSnapshot(
            paused=self.paused,
            next_batch=self._next_batch,
            batches=batches,
            suggested=frozenset(self._suggested),
        )

    def restore(self, snapshot: PlannerSnapshot) -> None:
        """Replace the planner's state with ``snapshot``'s; the super review count is kept."""
        self.paused = snapshot.paused
        self._next_batch = snapshot.next_batch
        self._open = {
            batch_id: _Batch.thawed(batch) for batch_id, batch in snapshot.batches.items()
        }
        self._suggested = set(snapshot.suggested)

    @property
    def super_count(self) -> SuperReviewCount:
        """The count towards the next super review, the super-review trigger's, with the super
        reviews so far and the files they sampled, and the knowledge reviews' count, kept per
        repository rather than in snapshots."""
        since = self.counts.get(SUPER_REVIEW, 0)
        return SuperReviewCount(
            since, self.last_super_commit, self.super_reviews, self.sampled, self.knowledge
        )

    @super_count.setter
    def super_count(self, count: SuperReviewCount) -> None:
        self.counts = {**self.counts, SUPER_REVIEW: count.since_super}
        self.last_super_commit = count.last_super_commit
        self.super_reviews, self.sampled = count.super_reviews, count.sampled
        self.knowledge = count.knowledge

    @property
    def open_batches(self) -> tuple[str, ...]:
        return tuple(self._open)

    def filling(self, batch: str) -> bool:
        """Whether ``batch`` is open and its review may still suggest into it."""
        return batch in self._open and self._open[batch].filling

    def round_of(self, batch: str) -> int:
        """The round of open ``batch``'s tasks; it's only asked about open batches."""
        return self._open[batch].round

    def cap(self, job: ReviewJob) -> int:
        """The tasks ``job``'s review may suggest."""
        return self.limits.super_suggestions if job.whole else self.limits.suggestions

    def cap_of(self, batch: str) -> int:
        """The tasks the review behind open ``batch`` may suggest, as capped when it opened;
        it's only asked about open batches."""
        return self._open[batch].cap

    def open_batch(self, job: ReviewJob) -> str:
        """Start the batch for ``job``'s suggestions; returns its id."""
        return self._open_new(_Batch(round=job.round + 1, cap=self.cap(job)))

    def open_fix_batch(self, round: int) -> str:
        """Start a batch of its own, at ``round``, for a blocking finding's fix, which no review
        fills, so it's reviewed once its task has finished; returns its id."""
        return self._open_new(_Batch(round=round, cap=self.limits.suggestions, filling=False))

    def _open_new(self, batch: _Batch) -> str:
        """Open ``batch`` under the next id; returns that id."""
        batch_id = f"batch-{self._next_batch}"
        self._next_batch += 1
        self._open[batch_id] = batch
        return batch_id

    def added(self, batch: str, task_id: str, title: str | None = None) -> None:
        """Task ``task_id`` joined ``batch``: a suggestion titled ``title``, which no later
        review of the session may suggest again, or (with no title) a fix of one."""
        self._open[batch].tasks.append(task_id)
        if title is not None:
            self._suggested.add(_normalized(title))

    def review_ended(self, batch_id: str) -> ReviewJob | None:
        """The review behind ``batch_id`` is over; returns the review of the batch, if that's
        due now. A batch it suggested nothing into is closed."""
        batch = self._open[batch_id]
        batch.filling = False
        if not batch.tasks:
            del self._open[batch_id]
            return None
        return self._due(batch_id)

    def refusal(
        self, batch: str, title: str, tasks: Sequence[TaskState], elsewhere: int = 0
    ) -> str | None:
        """Why a suggestion titled ``title`` can't join ``batch``, whose review filed
        ``elsewhere`` tasks into batches of their own; ``None`` if it can.

        A title that, once normalised, is the first line of a task in ``tasks`` (the board's
        tasks, whatever their role and status) or of a suggestion the planner accepted this
        session is a repeat. Only an exact match after normalisation counts: a reworded repeat
        is accepted.
        """
        closed = self._closed(batch)
        if closed is not None:
            return closed
        cap = self._open[batch].cap
        if len(self._open[batch].tasks) + elsewhere >= cap:
            return f"This review has already suggested {cap} tasks, the most allowed."
        return self._repeat(title, tasks)

    def _repeat(self, title: str, tasks: Sequence[TaskState]) -> str | None:
        """Why a suggestion titled ``title`` repeats one of ``tasks`` or an earlier suggestion;
        ``None`` if it's new."""
        wanted = _normalized(title)
        for state in tasks:
            if _normalized(state.task.prompt) == wanted:
                return f"Task {state.id} already covers that."
        if wanted in self._suggested:
            return "An earlier review already suggested that."
        return None

    def _closed(self, batch: str) -> str | None:
        """Why ``batch`` takes no more suggestions; ``None`` if its review is still filling it."""
        if batch not in self._open:
            return "This review's suggestions are closed: its batch is over."
        if not self._open[batch].filling:
            return "This review's suggestions are closed: its review is over."
        return None

    def start_super_review(self, commit: str) -> ReviewJob:
        """A super review of the codebase at ``commit``, one more for the repository, which the
        next is told what landed after."""
        self.last_super_commit = commit
        self.super_reviews += 1
        return ReviewJob(commits=(commit,), round=0, batch=None, whole=True)

    def start_knowledge_review(self, name: str, commit: str) -> ReviewJob:
        """A knowledge review of the codebase at ``commit`` for the trigger ``name``, booked as
        a super review, which that trigger's next is told what landed after; the super review's
        own commit, count and sample are left as they are."""
        commits = {**self.knowledge.commits, name: commit}
        self.knowledge = replace(self.knowledge, commits=commits)
        return ReviewJob(commits=(commit,), round=0, batch=None, whole=True)

    def sample_concepts(
        self, concepts: Collection[Concept], touched: Collection[Concept], choose: Choose
    ) -> tuple[Concept, ...]:
        """The ``concepts`` a knowledge review reads besides those ``touched``, as many as the
        limits allow, as :func:`~orbit.agent.domain.knowledge.sample_concepts` draws them with
        ``choose``: one more review that sampled concepts, which recorded them as sampled by it,
        and the concepts no longer among ``concepts`` forgotten."""
        number = self.knowledge.reviews + 1
        draw = Draw(self.limits.knowledge_sample, choose)
        sample = sample_concepts(concepts, touched, self.knowledge.sampled, draw)
        paths = [concept.path for concept in concepts]
        drawn = [concept.path for concept in sample]
        sampled = with_sample(self.knowledge.sampled, drawn, paths, number)
        self.knowledge = replace(self.knowledge, reviews=number, sampled=sampled)
        return sample

    def sample(
        self,
        tracked: Collection[str],
        mapped_paths: Collection[str],
        changed: Collection[str],
        choose: Choose,
    ) -> tuple[str, ...]:
        """The code files of the ``tracked`` ones that the super review queued last reads
        besides those ``changed`` since the one before, within ``mapped_paths``, as many as the
        limits allow, as :func:`sample_files` draws them with ``choose``. They're recorded as
        sampled by that review, and the files no longer tracked forgotten."""
        draw = Draw(self.limits.super_sample, choose)
        sample = sample_files(tracked, mapped_paths, changed, self.sampled, draw)
        self.sampled = with_sample(self.sampled, sample, tracked, self.super_reviews)
        return sample

    def landed(self, state: TaskState, commit: str) -> ReviewJob | None:
        """Task ``state`` landed ``commit``; returns the review that's due, if any: none while no
        review of commits can be queued."""
        if state.batch is None:
            if state.origin not in (MANUAL_ORIGIN, PLANNER_ORIGIN):
                return None
            self.paused = False
            return commit_review(state.id, commit) if self._reviewing() else None
        batch = self._open.get(state.batch)
        if batch is None:
            return None
        batch.commits.append(commit)
        batch.landed.append(state.id)
        batch.finished.add(state.id)
        return self._due(state.batch)

    def ended(self, state: TaskState) -> ReviewJob | None:
        """Task ``state`` finished without landing anything; returns the review that's due."""
        batch_id = state.batch
        if batch_id is None or batch_id not in self._open:
            return None
        batch = self._open[batch_id]
        batch.finished.add(state.id)
        if state.status != "unverified":  # An unverified task's fix carries its work on.
            batch.missing.append(state.id)
        return self._due(batch_id)

    def removed(self, state: TaskState) -> ReviewJob | None:
        """Task ``state`` was taken off the board; returns the review that's due without it."""
        batch_id = state.batch
        if batch_id is None or batch_id not in self._open:
            return None
        batch = self._open[batch_id]
        batch.tasks.remove(state.id)
        _forget_finish(batch, state.id)
        return self._due(batch_id)

    def reopened(self, state: TaskState) -> None:
        """Task ``state`` was edited back to pending: if its batch is open, it hasn't finished."""
        batch = self._open.get(state.batch) if state.batch is not None else None
        if batch is None:
            return
        _forget_finish(batch, state.id)

    def _due(self, batch_id: str) -> ReviewJob | None:
        """The review of batch ``batch_id`` that's due, if any; a batch whose tasks have all
        finished closes, reviewed or not."""
        batch = self._open[batch_id]
        if batch.filling or any(task not in batch.finished for task in batch.tasks):
            return None
        del self._open[batch_id]
        return self._batch_review(batch_id, batch)

    def _batch_review(self, batch_id: str, batch: _Batch) -> ReviewJob | None:
        """The review of ``batch``, ``batch_id``, which just closed: due if it landed commits
        and a review of commits can be queued, unless it's at the last round, which pauses
        review."""
        if not batch.commits or not self._reviewing():
            return None
        if batch.round >= self.limits.rounds:
            self.paused = True
            return None
        return ReviewJob(
            tuple(batch.commits),
            batch.round,
            batch_id,
            tuple(batch.missing),
            reviewed=batch.reviewed(),
        )


def commit_review(task_id: str, commit: str) -> ReviewJob:
    """The review of ``commit`` on its own, which task ``task_id`` landed, as one of the user's
    or the planner's commits is reviewed."""
    return ReviewJob(commits=(commit,), round=0, batch=None, reviewed=(task_id,))


def set_review(name: str, commit: str) -> ReviewJob:
    """The review of what the named set ``name`` reported of its run at ``commit``, read in a
    snapshot of it, its suggestions a batch at round 1."""
    return ReviewJob(commits=(commit,), round=0, batch=None, check_set=name)


def _forget_finish(batch: _Batch, task_id: str) -> None:
    """Forget that task ``task_id`` of ``batch`` finished, and whether it ended without a commit."""
    batch.finished.discard(task_id)
    if task_id in batch.missing:
        batch.missing.remove(task_id)


def _normalized(text: str) -> str:
    return " ".join(extract_title(text).lower().split())


def pending_titles(tasks: Sequence[TaskState]) -> tuple[str, ...]:
    """The first lines of the ``tasks`` yet to settle, pending, running or verifying, that a
    review could repeat: not the reviews orbit queues for itself."""
    return tuple(
        extract_title(state.task.prompt)
        for state in tasks
        if state.status in UNSETTLED_STATUSES and state.task.role not in _ORBITS_ROLES
    )


def review_skills(job: ReviewJob, find: Callable[[str], TaskState | None]) -> tuple[str, ...]:
    """The skills ``job``'s review task names: those of the tasks it reviews, in task order,
    each once, but for any ``find`` no longer finds on the board, each looked up once. None for
    a super review, which reviews no particular task."""
    found = (find(task_id) for task_id in dict.fromkeys(job.reviewed))
    return tuple(
        dict.fromkeys(name for state in found if state is not None for name in state.task.skills)
    )


def pause_notice(rounds: int) -> str:
    """The notice that review paused after ``rounds`` rounds of review-suggested work."""
    return (
        f"Review paused after {rounds} round(s) of review-suggested work;"
        " it resumes when one of your tasks lands."
    )


def review_prompt(
    job: ReviewJob,
    diff: str,
    cap: int,
    pending: Sequence[str],
    landed_since: LandedSince = _NOTHING_LANDED,
) -> str:
    """The task for the reviewer of ``job``, whose commits' messages and diffs are ``diff``,
    allowed ``cap`` suggestions, told the tasks titled ``pending`` are queued already and that
    the commits ``landed_since`` landed: after the last one it reviews or, for a super review,
    since the last super review, with the files they changed and those it samples.

    Its first line titles it. It holds only the facts: how to review is the role's instructions.
    """
    parts = [_review_title(job), *_missing(job), f"You may make at most {cap} suggestions."]
    parts += _pending(pending)
    if job.whole:
        sampled = _sampled(landed_since.sampled)
        return "\n\n".join([*parts, *_since_super(landed_since), *sampled])
    return "\n\n".join([*parts, *_landed(landed_since.subjects), _trimmed(diff)])


def review_values(
    job: ReviewJob,
    cap: int,
    pending: Sequence[str],
    landed_since: LandedSince = _NOTHING_LANDED,
    kind: WholeKind = "super",
) -> dict[str, str]:
    """The variables a trigger's template renders ``job``'s review task from, as
    :func:`review_prompt` writes it from the same ``cap``, ``pending`` and ``landed_since``,
    each list as its block or, with nothing in it, empty: for a super review, or a knowledge
    review, those of ``commits``; for a review of commits, those of ``task_landed`` but
    ``{task}`` and ``{task_skills}``, which come with the landing, and ``{diff}``, which
    :func:`quote_diff` adds, or :func:`hold_diff` holds back. ``{trigger}`` is the caller's.

    ``{commit}`` is the reviewed commit, the last of a batch's, abbreviated, and ``{title}`` the
    review task's first line. ``{since_commits}`` lists the commits since the last review of the
    whole codebase of its ``kind``.
    """
    shared = {
        "commit": shorten_commit(job.commits[-1]),
        "cap": str(cap),
        "queued": _paragraphs(_pending(pending)),
    }
    if job.whole:
        return shared | {
            "since_commits": _paragraphs(_since_commits(landed_since, kind)),
            "changed_files": _paragraphs(_changed_files(landed_since)),
            "sample": _paragraphs(_sampled(landed_since.sampled)),
            "touched_concepts": _paragraphs(
                _listed(_TOUCHED_HEADING, landed_since.touched_concepts)
            ),
            "concept_sample": _paragraphs(
                _listed(_CONCEPTS_HEADING, landed_since.sampled_concepts)
            ),
            "all_concepts": _paragraphs(
                _listed(_EVERY_CONCEPT_HEADING, landed_since.every_concept)
            ),
        }
    return shared | {
        "title": _review_title(job),
        "missing": _paragraphs(_missing(job)),
        "landed_since": _paragraphs(_landed(landed_since.subjects)),
    }


def _paragraphs(parts: Sequence[str]) -> str:
    """``parts`` as paragraphs, apart by a blank line; empty when there are none."""
    return "\n\n".join(parts)


def _missing(job: ReviewJob) -> list[str]:
    """The parts of ``job``'s review task saying which of its batch's tasks ended without
    landing a commit, one each."""
    return [f"Task {task} of that review ended without landing a commit." for task in job.missing]


def _pending(pending: Sequence[str]) -> list[str]:
    """The part of a review's task listing the titles of the tasks ``pending``, the first
    :data:`PENDING_LIMIT` named and the rest counted; none when there are none."""
    if not pending:
        return []
    return [_capped_list(_PENDING_HEADING, pending, PENDING_LIMIT)]


def tell_landed_since(values: Mapping[str, str], subjects: Sequence[str]) -> dict[str, str]:
    """``values``, those a review of commits is rendered from, telling it of the commits whose
    ``subjects`` landed since in place of those they told of: ``{landed_since}`` lists them
    under its heading, or is empty when none did."""
    return {**values, "landed_since": _paragraphs(_landed(subjects))}


DIFF_HELD = "(The diff of the reviewed commits is quoted here as the review starts.)"
"""What a review task of commits quotes in place of its diff until it starts: the diff is read
from git then, rather than kept in the task, the session's record and every board sent."""


def drop_diff(values: Mapping[str, str]) -> dict[str, str]:
    """``values``, those a review task of commits is rendered from, without ``{diff}``, which is
    read from git as it starts rather than kept."""
    return {name: value for name, value in values.items() if name != "diff"}


def hold_diff(values: Mapping[str, str]) -> dict[str, str]:
    """``values`` with ``{diff}`` quoting :data:`DIFF_HELD`, as a review task of commits is
    kept until it starts."""
    return {**values, "diff": DIFF_HELD}


def quote_diff(values: Mapping[str, str], diff: str) -> dict[str, str]:
    """``values`` with ``{diff}`` quoting ``diff``, trimmed past :data:`DIFF_LIMIT`,
    as a review task of commits is given to its agent."""
    return {**values, "diff": _trimmed(diff)}


def holds_diff(role: str) -> bool:
    """Whether a task of ``role`` booked into a review of commits holds its diff back, quoting
    :data:`DIFF_HELD` until the review lane starts it and reads the diff from git: a review
    role's. Any other role's task keeps the diff in its prompt, read as it's queued. The review
    lane's ``ReviewLane._is_review`` must agree, as it briefs only a review with the diff."""
    return role in REVIEW_ROLES


def quotes_diff(template: str) -> bool:
    """Whether ``template``, a review task's, quotes the diff of the commits it reviews."""
    return "{diff}" in template


def word_unshown_diff(error: str) -> str:
    """What a review task quotes in place of the diff git couldn't show, as ``error`` says."""
    return f"(Git couldn't show the diff of the reviewed commits: {error})"


def _landed(subjects: Sequence[str]) -> list[str]:
    """The part of a review's task listing the commits whose ``subjects`` landed since the last
    one it reviews, the first :data:`LANDED_LIMIT` named and the rest counted; none when none
    did."""
    if not subjects:
        return []
    return [_capped_list(_LANDED_HEADING, subjects, LANDED_LIMIT)]


def _since_super(landed: LandedSince) -> list[str]:
    """The parts of a super review's task listing the commits ``landed`` since the last super
    review and the files they changed (see :func:`_since_commits` and :func:`_changed_files`)."""
    return [*_since_commits(landed), *_changed_files(landed)]


def _since_commits(landed: LandedSince, kind: WholeKind = "super") -> list[str]:
    """The part of a super or knowledge review's task, as its ``kind`` says, listing the
    commits ``landed`` since the last review of that kind, every one; none when no commit
    landed."""
    if not landed.subjects:
        return []
    return ["\n".join([f"Commits since the last {kind} review:", *_items(landed.subjects)])]


def _changed_files(landed: LandedSince) -> list[str]:
    """The part of a super review's task listing the files the commits ``landed`` since the last
    super review changed, sorted, the first :data:`FILES_LIMIT` named and the rest counted; none
    when no commit landed or they changed none."""
    if not landed.subjects or not landed.files:
        return []
    return [_capped_list("Files they changed:", sorted(landed.files), FILES_LIMIT)]


def _sampled(paths: Sequence[str]) -> list[str]:
    """The part of a super review's task listing the ``paths`` it samples, as they are; none
    when there are none."""
    return _listed(_SAMPLED_HEADING, paths)


def _listed(heading: str, items: Sequence[str]) -> list[str]:
    """The part of a review's task listing ``items`` under ``heading``, every one, as they are;
    none when there are none."""
    if not items:
        return []
    return ["\n".join([heading, *_items(items)])]


def _trimmed(diff: str) -> str:
    """``diff``, its end trimmed past :data:`DIFF_LIMIT` characters."""
    return _cut(diff, DIFF_LIMIT, "diff")


def _cut(text: str, limit: int, noun: str) -> str:
    """``text`` whole, or its first ``limit`` characters and then a note saying its ``noun``
    was trimmed. Unlike :func:`orbit.wording.keep_head`'s, this ``limit`` leaves the note
    outside it: ``text`` stays whole while it fits ``limit`` characters plus the note."""
    note = f"\n… ({noun} trimmed)"
    return keep_head(text, limit + len(note), note)


def _review_title(job: ReviewJob) -> str:
    """The first line of ``job``'s review task."""
    if job.whole:
        return f"Super review of the codebase at {shorten_commit(job.commits[0])}"
    if job.batch is None:
        return f"Review commit {shorten_commit(job.commits[0])}"
    return f"Review the {len(job.commits)} commits made for review {job.batch}"


def _capped_list(heading: str, items: Sequence[str], limit: int) -> str:
    """``items`` listed under ``heading``: the first ``limit`` named, the rest counted."""
    lines = _items(items[:limit])
    if len(items) > limit:
        lines.append(f"… and {len(items) - limit} more")
    return "\n".join([heading, *lines])


def _items(items: Sequence[str]) -> list[str]:
    """``items`` as the lines of a list, one each."""
    return [f"- {item}" for item in items]
