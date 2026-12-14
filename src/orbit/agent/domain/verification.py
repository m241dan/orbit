"""Verification rules: when a task needs checking, how many fixes to try, what to ask for, and
what a named set's failure says."""

import shlex
import signal
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Annotated, Literal, assert_never

from pydantic import AfterValidator, Field
from pydantic_core import PydanticCustomError

from orbit.agent.domain.path_globs import is_any_matched, sort_paths
from orbit.agent.domain.roles import PLAIN_NAME
from orbit.protocol import TASK_CHECKS, SkipReason, StepState, StepStatus, TaskSpec, output_tail


def _set_name(name: str) -> str:
    """A set's ``name``, refused unless it's a plain name other than :data:`TASK_CHECKS`."""
    if not PLAIN_NAME.fullmatch(name):
        raise PydanticCustomError(
            "set_name", "a set's name is a plain name: letters, digits, - and _"
        )
    if name == TASK_CHECKS:
        raise PydanticCustomError(
            "set_name", f"{TASK_CHECKS} names the steps in no set; a set takes another name."
        )
    return name


SetName = Annotated[str, AfterValidator(_set_name)]
"""A set's name, a plain name as a trigger's is, since its settings are keyed by it between dots,
as in ``verification.sets.slow.holds_merges``."""


@dataclass(frozen=True)
class VerificationStep:
    """A command run in the working directory; the step passes when it exits with status 0. In
    no ``set``, it's one of the task checks every task runs; with ``paths``, globs of git paths,
    a task's verification runs it only when the task changed a path one of them matches."""

    name: Annotated[str, Field(description="What the step is called; no two steps share a name.")]
    command: Annotated[
        tuple[str, ...],
        Field(description="The command run in the working directory; it passes if it exits 0."),
    ]
    set: Annotated[
        SetName | None,
        Field(
            description=(
                "The named set it's in; left out, it's one of the task checks every task runs."
            )
        ),
    ] = None
    paths: Annotated[
        tuple[str, ...],
        Field(
            description=(
                "Globs of the paths a task must change for its verification to run the step;"
                " left out, it always runs."
            )
        ),
    ] = ()


@dataclass(frozen=True)
class StepPassed:
    """A verification step exited 0, printing ``output``."""

    output: str


@dataclass(frozen=True)
class StepFailed:
    """A verification step failed, printing ``output``, or a line saying why when it printed
    nothing or couldn't start, exiting with ``exit_status``: none when it couldn't start. When
    it couldn't start for want of its program, ``unstarted_program`` names it."""

    output: str
    exit_status: int | None = None
    unstarted_program: str | None = None


@dataclass(frozen=True)
class StepKilled:
    """A verification step was ended by SIGKILL, whoever sent it, likely the OOM killer, having
    printed ``output``: the machine's failure, not the code's."""

    output: str


StepOutcome = StepPassed | StepFailed | StepKilled
"""How a verification step's run came out."""


def classify_step_exit(returncode: int, text: str) -> StepOutcome:
    """How a step that exited with ``returncode``, printing ``text``, came out: passed on 0,
    killed when SIGKILL ended it, failed otherwise, with its exit status and a line saying so
    when it printed nothing."""
    if returncode == 0:
        return StepPassed(text)
    shown = text if text.strip() else f"No output; exit status {returncode}."
    return StepKilled(shown) if returncode == -signal.SIGKILL else StepFailed(shown, returncode)


SetEffect = Literal["holds_merges", "reports"]
"""What a named set's failure does: hold merges until a fix lands, or only report."""


@dataclass(frozen=True)
class CheckSet:
    """A named set of verification steps, as a trigger runs it: its ``name``, its ``steps``, in
    order, and what its failure does, its ``effect``."""

    name: str
    steps: tuple[VerificationStep, ...]
    effect: SetEffect = "reports"


def set_failed_note(name: str, step: str, output: str) -> str:
    """The notice saying a run of the reporting set ``name`` failed at the step named ``step``:
    quoting the last lines of the ``output`` it failed with, trimmed, as the verification panel
    shows them, since the panel may show a task's verification or another set's run by the time
    the notice is read."""
    tail = "\n".join(output_tail(trim_output(output)))
    if not tail:
        return f"{name} reported: {step} failed, with no output"
    return f"{name} reported: {step} failed. Its output ended:\n\n{tail}"


def set_report(step: str, output: str) -> str:
    """What a named set's run that failed at the step named ``step`` with ``output`` reports to
    the triggers on ``set_finished``, as their ``{output}``: the step's name, then its output
    trimmed as the verification panel trims it."""
    trimmed = trim_output(output)
    if not trimmed:
        return f"{step} failed, with no output."
    return f"{step} failed. Its output:\n\n{trimmed}"


@dataclass(frozen=True)
class StepProgress:
    """How far a run of the verification steps has got: each step's status, in order."""

    steps: tuple[StepState, ...] = ()

    @classmethod
    def of(cls, names: Iterable[str]) -> StepProgress:
        """Progress over the steps ``names``, none of them run yet."""
        return cls(tuple(StepState(name=name) for name in names))

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(step.name for step in self.steps)

    def set(self, step: int, status: StepStatus) -> StepProgress:
        """This progress with step number ``step`` at ``status``."""
        steps = list(self.steps)
        steps[step] = steps[step].model_copy(update={"status": status})
        return replace(self, steps=tuple(steps))

    def reset(self) -> StepProgress:
        """This progress with every step pending again."""
        return StepProgress.of(self.names)

    def skip(self) -> StepProgress:
        """This progress with every step skipped."""
        return replace(
            self, steps=tuple(s.model_copy(update={"status": "skipped"}) for s in self.steps)
        )

    def cancel_running(self) -> StepProgress:
        """This progress with the step running, if any, cancelled."""
        return replace(
            self,
            steps=tuple(
                s.model_copy(update={"status": "cancelled"}) if s.status == "running" else s
                for s in self.steps
            ),
        )


# Fix tasks one task's chain of fixes may queue for each step before giving up on it.
MAX_FALLBACK_FIXES = 3
# Characters of step output quoted in a fix prompt, and how many of them come from its start:
# the first failure is usually there, and the summary at the end.
OUTPUT_LIMIT = 8000
HEAD_LIMIT = 2000
CUT = "\n\n[… output cut …]\n\n"


def may_change_files(task: TaskSpec) -> bool:
    """Whether ``task`` can touch the working tree at all; at the workspace level ``none`` it
    can't."""
    return task.settings.workspace_level != "none"


VerifiedAs = Literal["task", "fix"]
"""Whether a task is verified as a task of its own, or as a ``fix`` of another, which passing
completes."""

StepsPicked = Literal["some", "none_configured", "none_matched"]
"""Which steps verify a task: ``some``, none as none are configured, or none as no step's
``paths`` match what the task changed."""


_UNPICKED_REASONS: dict[StepsPicked, SkipReason] = {
    "none_configured": "no_steps",
    "none_matched": "no_matching_steps",
}
"""Why a task isn't verified when each of the ways no step is picked leaves it none."""


def skip_reason(
    task: TaskSpec,
    before: object,
    after: object,
    *,
    verified_as: VerifiedAs = "task",
    picked: StepsPicked = "some",
) -> SkipReason | None:
    """Why ``task``, whose turn completed, needs no verification; ``None`` if it does.

    ``before`` and ``after`` fingerprint the working tree around the task. ``before`` is
    ``None`` when that couldn't be told, so the task counts as having changed files. A task
    ``verified_as`` a fix is verified even if it changed nothing, as passing completes the one it
    fixes. With no steps ``picked`` there's nothing to verify with, unless another reason skips it
    first.
    """
    if not may_change_files(task):
        return "tools_off"
    if before is not None and before == after and verified_as == "task":
        return "no_changes"
    return _UNPICKED_REASONS.get(picked)


@dataclass(frozen=True)
class NotAFix:
    """A task verified as one of its own, not as a fix of another."""


@dataclass(frozen=True)
class FixOfStep:
    """A fix task of the step named ``step``, which it runs whatever that step's ``paths``."""

    step: str


@dataclass(frozen=True)
class FixOfUnknownStep:
    """A fix task whose fixed step isn't known, as after a restart."""


FixState = NotAFix | FixOfStep | FixOfUnknownStep
"""Whether a task is a fix, and if so, of which step."""


@dataclass(frozen=True)
class PickedSteps:
    """The ``steps`` that verify a task, in order, and which of the ways of picking them that
    leaves, ``picked``."""

    steps: tuple[VerificationStep, ...]
    picked: StepsPicked


def pick_steps_for_changes(
    steps: Iterable[VerificationStep], changed: Sequence[str] | None, fixing: str | None
) -> tuple[VerificationStep, ...]:
    """Those of ``steps``, in order, that verify a task that changed the paths ``changed``:
    each without ``paths``, each with a glob one of them matches, and the step named
    ``fixing``, the one a fix task fixes, if any. Every step when ``changed`` is ``None``, as
    what the task changed couldn't be told."""
    if changed is None:
        return tuple(steps)
    sorted_paths = sort_paths(changed)
    return tuple(
        step
        for step in steps
        if not step.paths or step.name == fixing or is_any_matched(step.paths, sorted_paths)
    )


def pick_steps(
    steps: tuple[VerificationStep, ...], changed: Sequence[str] | None, fix: FixState
) -> PickedSteps:
    """Those of the configured ``steps``, in order, that verify a task that changed the paths
    ``changed``, ``None`` when that couldn't be told, and is the fix ``fix`` says, with which of
    them that leaves. A fix whose step isn't known runs every step."""
    picked = _pick_for_fix(steps, changed, fix)
    return PickedSteps(picked, _classify_picked(steps, picked))


def _pick_for_fix(
    steps: tuple[VerificationStep, ...], changed: Sequence[str] | None, fix: FixState
) -> tuple[VerificationStep, ...]:
    """Those of ``steps`` that verify a task that changed ``changed`` and is the fix ``fix``
    says."""
    match fix:
        case FixOfUnknownStep():
            return steps
        case FixOfStep(step=step):
            return pick_steps_for_changes(steps, changed, step)
        case NotAFix():
            return pick_steps_for_changes(steps, changed, None)
        case _:
            assert_never(fix)


def _classify_picked(
    configured: tuple[VerificationStep, ...], steps: tuple[VerificationStep, ...]
) -> StepsPicked:
    """Which of the ``configured`` checks verify a task, as ``steps`` are those picked."""
    if steps:
        return "some"
    return "none_matched" if configured else "none_configured"


def is_picking_by_changes(steps: Iterable[VerificationStep]) -> bool:
    """Whether picking among the configured ``steps`` needs the paths a task changed: only when
    one of them has ``paths``."""
    return any(step.paths for step in steps)


def find_comparable_trees(before: object, after: object) -> tuple[str, str] | None:
    """The trees ``before`` and ``after``, as the workspace fingerprinted them, if both are tree
    ids whose difference can be told; ``None`` otherwise, as what changed is unknown."""
    if isinstance(before, str) and isinstance(after, str):
        return before, after
    return None


@dataclass(frozen=True)
class FixTarget:
    """What a fix task fixes: the ``step`` it was queued for, and ``start``, the tree the first
    task in its chain of fixes, the user's own, started from, as the workspace fingerprints it;
    ``None`` when that couldn't be told."""

    step: str
    start: object


class FallbackFixes:
    """The fixes queued for each step, per task, counted along each chain of fixes, and what
    each fix fixes.

    Tasks the user queued have none. A fix inherits the counts of the task it fixes, plus
    one for the step it fixes, so a chain's attempts at each step are counted separately. It
    inherits the start of that task's chain too, so a fix of a fix still starts where the
    user's task did.
    """

    def __init__(self) -> None:
        self._made: dict[str, dict[str, int]] = {}
        self._targets: dict[str, FixTarget] = {}

    def exhausted(self, task_id: str, step: str, limit: int) -> bool:
        """Whether the chain leading to task ``task_id`` has queued ``limit`` fixes for ``step``."""
        return self._made.get(task_id, {}).get(step, 0) >= limit

    def record(
        self, fix_id: str, task_id: str, step: str, before: object, fixes: str | None
    ) -> None:
        """Task ``fix_id`` was queued to fix ``step`` after task ``task_id``, which started from
        the tree ``before`` and fixes the task ``fixes``, if it's a fix itself. The fix's chain
        starts where ``task_id``'s did if that's a fix recorded here, at ``before`` if it's the
        user's own task, and is unknown, ``None``, for a fix not recorded here, as after a
        reset: its own ``before`` is the middle of its chain."""
        made = self._made.get(task_id, {})
        self._made[fix_id] = {**made, step: made.get(step, 0) + 1}
        self._targets[fix_id] = FixTarget(step, self._find_start(task_id, before, fixes))

    def _find_start(self, task_id: str, before: object, fixes: str | None) -> object:
        """The tree the chain of task ``task_id``, which started from ``before`` and fixes
        ``fixes``, started from; ``None`` when that can't be told."""
        fixed = self._targets.get(task_id)
        if fixed is not None:
            return fixed.start
        return before if fixes is None else None

    def find_target(self, task_id: str) -> FixTarget | None:
        """What task ``task_id`` fixes, if it's a fix recorded here."""
        return self._targets.get(task_id)


def trim_output(output: str) -> str:
    """``output`` without surrounding whitespace, keeping only its start and end if it's long."""
    output = output.strip()
    if len(output) <= OUTPUT_LIMIT:
        return output
    return output[:HEAD_LIMIT] + CUT + output[-(OUTPUT_LIMIT - HEAD_LIMIT) :]


def failure_report(step: VerificationStep, output: str) -> str:
    """What ``step`` runs, and the ``output`` it failed with, trimmed. The command is in the
    first paragraph, so a fix task's commit message can quote just that."""
    return (
        f"This command failed and must pass:\n    {shlex.join(step.command)}\n\n"
        f"Its output:\n\n{trim_output(output)}"
    )


def failure_reason(step: VerificationStep, output: str, rebased: bool = False) -> tuple[str, str]:
    """Why a task ended unverified because ``step`` failed with ``output``, in a line and in
    full; ``rebased`` when it failed rechecking the work after a rebase."""
    reason = f"{step.name} failed" + (" after rebasing" if rebased else "")
    return reason, failure_report(step, output)


def check_reply(step: VerificationStep, passed: bool, output: str) -> str:
    """The reply to an agent that ran ``step`` itself: the trimmed ``output`` if it failed, else
    just that it ``passed``, with the output's last line (usually a summary) if there is one."""
    if not passed:
        return f"{step.name}: failed\n\n{trim_output(output)}"
    last = output.strip().rsplit("\n", 1)[-1].strip()
    return f"{step.name}: passed" + (f" ({last})" if last else "")


KILL_RETRIES = 2
"""Times a step the system killed runs again, alone, before orbit gives up on it."""

StepReport = StepStatus | Literal["killed"]
"""How a step stands as its run reports it: as :data:`StepStatus` says, or ``killed``, ended by
SIGKILL, likely out of memory, which the panel shows as ``failed``."""


@dataclass(frozen=True)
class Killed:
    """The system killed ``step`` each time it ran, retries included."""

    step: VerificationStep

    @property
    def reason(self) -> str:
        """Why the task it verified failed, in a line."""
        return describe_kill(self.step)


def can_raise_triggers(found: tuple[VerificationStep, str] | Killed | None) -> bool:
    """Whether a check run that came out as ``found`` raises its triggers, which may queue a
    fix: a pass or a step's failure does, a step the system killed, the machine's failure rather
    than the code's, doesn't."""
    return not isinstance(found, Killed)


def describe_kill(step: VerificationStep) -> str:
    """The line saying ``step`` was killed, likely out of memory."""
    return f"{step.name} was killed, likely out of memory"


def describe_retry(step: VerificationStep, retry: int) -> str:
    """The note that ``step`` was killed and runs again, as retry ``retry`` of
    :data:`KILL_RETRIES`, once no other check runs."""
    return (
        f"{describe_kill(step)}; it runs again once no other check runs"
        f" (retry {retry} of {KILL_RETRIES})."
    )


def show_status(report: StepReport) -> StepStatus:
    """The status the panel shows for a step reported as ``report``: a killed step failed."""
    match report:
        case "killed":
            return "failed"
        case _:
            return report


FIX_INSTRUCTIONS = (
    "Find and fix the cause so the command passes, leaving the check as strong as it was: the"
    " same thresholds, the same tests, the same code under coverage."
)


def fix_prompt(step: VerificationStep, output: str) -> str:
    """A task prompt asking to fix why ``step`` failed. Its first line works as a title."""
    return (
        f"Fix the failed verification step: {step.name}\n\n"
        f"{failure_report(step, output)}\n\n{FIX_INSTRUCTIONS}"
    )


def startup_fix_prompt(step: VerificationStep, output: str) -> str:
    """A task prompt asking to fix why ``step`` failed on the base commit at startup, before
    any task ran. Its first line works as a title."""
    return (
        f"Fix failing check: {step.name}\n\n"
        "Orbit ran the verification steps on the base commit at startup, and this one"
        f" failed. {failure_report(step, output)}\n\n{FIX_INSTRUCTIONS}"
    )


def step_list(names: Sequence[str]) -> str:
    """The step ``names`` as Markdown code spans, joined with commas, so a name with a comma
    in it still reads as one name."""
    return ", ".join(f"`` {name} ``" if "`" in name else f"`{name}`" for name in names)


def steps_note(steps: Sequence[str]) -> str:
    """What the planner is told about the verification steps named ``steps``."""
    if not steps:
        return "Orbit note: No verification steps are configured yet, so tasks aren't verified."
    return f"Orbit note: orbit verifies each task with these checks, in order: {step_list(steps)}."
