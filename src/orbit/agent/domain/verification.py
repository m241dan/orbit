import shlex
import signal
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Annotated, Final, Literal, assert_never

from pydantic import AfterValidator, Field
from pydantic_core import PydanticCustomError

from orbit.agent.domain.path_globs import SortedPaths, is_any_matched, sort_paths
from orbit.agent.domain.roles import check_plain
from orbit.agent.domain.trees import GitFailed, NotTaken, PathsChanged, Tree
from orbit.protocol import TASK_CHECKS, SkipReason, StepState, StepStatus, TaskSpec, output_tail
from orbit.wording import OUTPUT_CUT_MARK, keep_head_and_tail

SCENARIO_SET: Final = "scenarios"


def _refuse_reserved_names(name: str) -> str:
    if name == TASK_CHECKS:
        raise PydanticCustomError(
            "set_name", f"{TASK_CHECKS} names the steps in no set; a set takes another name."
        )
    if name == SCENARIO_SET:
        raise PydanticCustomError(
            "set_name",
            f"{SCENARIO_SET} is Orbit's own set of hidden scenarios; a set takes another name.",
        )
    return name


SetName = Annotated[
    str, check_plain("set_name", "a set's name"), AfterValidator(_refuse_reserved_names)
]


@dataclass(frozen=True)
class VerificationStep:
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
                "Globs of paths a task must change for its verification to run the step;"
                " left out, it always runs."
            )
        ),
    ] = ()
    narrows: Annotated[
        bool,
        Field(
            strict=True,
            description=(
                "Whether run_check gives it ORBIT_CHANGED_SINCE to run only what changed;"
                " verification runs it all."
            ),
        ),
    ] = False


@dataclass(frozen=True)
class StepPassed:
    output: str


type UnstartedCause = Literal["step", "unprepared"]


@dataclass(frozen=True)
class StepFailed:
    """``exit_status`` is ``None`` when the step couldn't start, and ``unstarted_program`` names the
    program it lacked, if that's why; ``unstarted_cause`` says whether the step itself couldn't
    start or orbit couldn't prepare it, its files or its workroom; ``printed`` holds what the step
    printed when ``output`` words its silence instead."""

    output: str
    exit_status: int | None = None
    unstarted_program: str | None = None
    unstarted_cause: UnstartedCause = "step"
    printed: str | None = None


@dataclass(frozen=True)
class StepKilled:
    """``printed`` holds what the step printed when ``output`` words its silence instead."""

    output: str
    printed: str | None = None


StepOutcome = StepPassed | StepFailed | StepKilled

StepVerdict = Literal["passed", "failed", "killed", "unstarted"]

Verdicts = tuple[tuple[str, StepVerdict], ...]


def list_unprepared(
    steps: Sequence[VerificationStep], outcomes: Sequence[StepOutcome]
) -> frozenset[str]:
    """The names of ``steps``, paired in order with ``outcomes``, that orbit couldn't prepare."""
    return frozenset(
        step.name
        for step, outcome in zip(steps, outcomes, strict=False)
        if isinstance(outcome, StepFailed) and outcome.unstarted_cause == "unprepared"
    )


def classify_step_exit(returncode: int, text: str) -> StepOutcome:
    if returncode == 0:
        return StepPassed(text)
    printed = None if text.strip() else text
    shown = text if printed is None else f"No output; exit status {returncode}."
    if returncode == -signal.SIGKILL:
        return StepKilled(shown, printed)
    return StepFailed(shown, returncode, printed=printed)


def find_printed(outcome: StepFailed | StepKilled) -> str:
    return outcome.output if outcome.printed is None else outcome.printed


SetEffect = Literal["holds_merges", "reports"]

SetVisibility = Literal["shown", "hidden"]

BackgroundSwitch = Literal["on", "off", "none"]


@dataclass(frozen=True)
class CheckSet:
    name: str
    steps: tuple[VerificationStep, ...]
    effect: SetEffect = "reports"
    visibility: SetVisibility = "shown"
    background: BackgroundSwitch = "none"


def choose_visibility(*visibilities: SetVisibility) -> SetVisibility:
    return "hidden" if "hidden" in visibilities else "shown"


def withhold_output(visibility: SetVisibility, output: str) -> str:
    return "" if visibility == "hidden" else output


def word_set_cancelled(name: str) -> str:
    return f"{name} cancelled."


def word_set_unrunnable(name: str, reason: str) -> str:
    return f"{name} couldn't run: {reason}"


def word_set_failed(name: str, step: str, output: str) -> str:
    tail = "\n".join(output_tail(trim_output(output)))
    if not tail:
        return f"{name} reported: {step} failed, with no output"
    return f"{name} reported: {step} failed. Its output ended:\n\n{tail}"


def word_set_report(step: str, output: str) -> str:
    trimmed = trim_output(output)
    if not trimmed:
        return f"{step} failed, with no output."
    return f"{step} failed. Its output:\n\n{trimmed}"


OUTPUT_HIDDEN = "Its output is hidden."


def word_hidden_set_failed(name: str, steps: Sequence[str]) -> str:
    return f"{name} reported: {', '.join(steps)} failed. {OUTPUT_HIDDEN}"


def word_hidden_set_report(step: str) -> str:
    return f"{step} failed. {OUTPUT_HIDDEN}"


def word_hidden_files_unprepared(name: str) -> str:
    return f"Orbit couldn't prepare {name}'s hidden files."


def word_run_failure(
    visibility: SetVisibility, name: str, steps: Sequence[str], output: str
) -> str:
    """The notice of a run whose failed ``steps`` are named in order; a shown run, which stops at
    its first failure, words the first with its ``output``."""
    match visibility:
        case "hidden":
            return word_hidden_set_failed(name, steps)
        case "shown":
            return word_set_failed(name, steps[0], output)
        case _:
            assert_never(visibility)


def word_run_report(visibility: SetVisibility, step: str, output: str) -> str:
    match visibility:
        case "hidden":
            return word_hidden_set_report(step)
        case "shown":
            return word_set_report(step, output)
        case _:
            assert_never(visibility)


@dataclass(frozen=True)
class StepProgress:
    steps: tuple[StepState, ...] = ()

    @classmethod
    def of(cls, names: Iterable[str]) -> StepProgress:
        return cls(tuple(StepState(name=name) for name in names))

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(step.name for step in self.steps)

    def set(self, step: int, status: StepStatus) -> StepProgress:
        steps = list(self.steps)
        steps[step] = steps[step].model_copy(update={"status": status})
        return replace(self, steps=tuple(steps))

    def reset(self) -> StepProgress:
        return StepProgress.of(self.names)

    def skip(self) -> StepProgress:
        return replace(
            self, steps=tuple(s.model_copy(update={"status": "skipped"}) for s in self.steps)
        )

    def cancel_running(self) -> StepProgress:
        return replace(
            self,
            steps=tuple(
                s.model_copy(update={"status": "cancelled"}) if s.status == "running" else s
                for s in self.steps
            ),
        )


MAX_FALLBACK_FIXES = 3
MAX_OUTPUT_CHARACTERS = 8000
HEAD_CHARACTERS = 2000
TAIL_CHARACTERS = MAX_OUTPUT_CHARACTERS - HEAD_CHARACTERS


def may_change_files(task: TaskSpec) -> bool:
    return task.settings.workspace_level != "none"


VerifiedAs = Literal["task", "fix", "carrying_proofs"]

StepsPicked = Literal["some", "none_configured", "none_matched"]


_UNPICKED_REASONS: dict[StepsPicked, SkipReason] = {
    "none_configured": "no_steps",
    "none_matched": "no_matching_steps",
}


def skip_reason(
    task: TaskSpec,
    before: Tree,
    after: Tree,
    *,
    verified_as: VerifiedAs = "task",
    picked: StepsPicked = "some",
) -> SkipReason | None:
    """Why ``task`` needs no verification; ``None`` if it does, as a task that can change files
    and is verified as ``carrying_proofs`` always does."""
    if not may_change_files(task):
        return "tools_off"
    if verified_as == "carrying_proofs":
        return None
    if (
        find_comparable_trees(before, after) is not None
        and before == after
        and verified_as == "task"
    ):
        return "no_changes"
    return _UNPICKED_REASONS.get(picked)


def choose_verified_as(fixes: str | None, proofs: Sequence[VerificationStep]) -> VerifiedAs:
    if proofs:
        return "carrying_proofs"
    return "task" if fixes is None else "fix"


@dataclass(frozen=True)
class NotAFix:
    pass


@dataclass(frozen=True)
class FixOfStep:
    step: str


@dataclass(frozen=True)
class FixOfUnknownStep:
    pass


FixState = NotAFix | FixOfStep | FixOfUnknownStep


@dataclass(frozen=True)
class PickedSteps:
    steps: tuple[VerificationStep, ...]
    picked: StepsPicked


def pick_steps_for_changes(
    steps: Iterable[VerificationStep], changed: PathsChanged, fixing: str | None
) -> tuple[VerificationStep, ...]:
    match changed:
        case GitFailed() | NotTaken():
            return tuple(steps)
        case _:
            return _pick_matching(steps, sort_paths(changed), fixing)


def _pick_matching(
    steps: Iterable[VerificationStep], sorted_paths: SortedPaths, fixing: str | None
) -> tuple[VerificationStep, ...]:
    return tuple(
        step
        for step in steps
        if not step.paths or step.name == fixing or is_any_matched(step.paths, sorted_paths)
    )


def pick_steps(
    steps: tuple[VerificationStep, ...], changed: PathsChanged, fix: FixState
) -> PickedSteps:
    picked = _pick_for_fix(steps, changed, fix)
    return PickedSteps(picked, _classify_picked(steps, picked))


def _pick_for_fix(
    steps: tuple[VerificationStep, ...], changed: PathsChanged, fix: FixState
) -> tuple[VerificationStep, ...]:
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
    if steps:
        return "some"
    return "none_matched" if configured else "none_configured"


def is_picking_by_changes(steps: Iterable[VerificationStep]) -> bool:
    return any(step.paths for step in steps)


def find_comparable_trees(before: Tree, after: Tree) -> tuple[str, str] | None:
    match before, after:
        case str(), str():
            return before, after
        case _:
            return None


CHANGED_SINCE_VARIABLE = "ORBIT_CHANGED_SINCE"


def choose_changed_since(step: VerificationStep, start: Tree, now: Tree) -> str | None:
    comparable = find_comparable_trees(start, now)
    if not step.narrows or comparable is None or start == now:
        return None
    return comparable[0]


@dataclass(frozen=True)
class FixTarget:
    """``start`` is the tree the first task in the fix's chain, the user's own, started from;
    ``step`` is the step the fix is for, none for a fix not of a step, such as a pair's."""

    step: str | None
    start: Tree


def choose_compared_trees(
    fixes: str | None, fixing: FixTarget | None, trees: tuple[Tree, Tree]
) -> tuple[Tree, Tree]:
    if fixes is None:
        return trees
    _, after = trees
    return (NotTaken() if fixing is None else fixing.start), after


class FallbackFixes:
    """A fix inherits the counts and the chain's start of the task it fixes, plus one for the step
    it fixes, so a chain's attempts at each step are counted separately."""

    def __init__(self) -> None:
        self._made: dict[str, dict[str, int]] = {}
        self._targets: dict[str, FixTarget] = {}

    def exhausted(self, task_id: str, step: str, limit: int) -> bool:
        return self._made.get(task_id, {}).get(step, 0) >= limit

    def record(self, fix_id: str, task_id: str, step: str, before: Tree, fixes: str | None) -> None:
        made = self._made.get(task_id, {})
        self._made[fix_id] = {**made, step: made.get(step, 0) + 1}
        self._targets[fix_id] = FixTarget(step, self._find_start(task_id, before, fixes))

    def _find_start(self, task_id: str, before: Tree, fixes: str | None) -> Tree:
        fixed = self._targets.get(task_id)
        if fixed is not None:
            return fixed.start
        return before if fixes is None else NotTaken()

    def record_pair_fix(self, fix_id: str, start: str) -> None:
        self._targets[fix_id] = FixTarget(None, start)

    def find_target(self, task_id: str) -> FixTarget | None:
        return self._targets.get(task_id)


def trim_output(output: str) -> str:
    return keep_head_and_tail(output.strip(), HEAD_CHARACTERS, TAIL_CHARACTERS, OUTPUT_CUT_MARK)


def failure_report(step: VerificationStep, output: str) -> str:
    """What ``step`` runs, and the ``output`` it failed with, trimmed. The command is in the first
    paragraph, so a fix task's commit message can quote just that; a step with no command, such as
    Orbit's own refusal, has only its output."""
    if not step.command:
        return trim_output(output)
    return (
        f"This command failed and must pass:\n    {shlex.join(step.command)}\n\n"
        f"Its output:\n\n{trim_output(output)}"
    )


def word_hidden_fix_report(step: VerificationStep) -> str:
    return (
        f"The hidden step {step.name} failed. Its command's output isn't shown to you: fix the"
        " behaviour the step checks, without weakening any check."
    )


def word_fix_report(visibility: SetVisibility, step: VerificationStep, output: str) -> str:
    match visibility:
        case "hidden":
            return word_hidden_fix_report(step)
        case "shown":
            return failure_report(step, output)
        case _:
            assert_never(visibility)


def failure_reason(step: VerificationStep, output: str, rebased: bool = False) -> tuple[str, str]:
    reason = f"{step.name} failed" + (" after rebasing" if rebased else "")
    return reason, failure_report(step, output)


def word_step_reply(step: VerificationStep, outcome: StepOutcome) -> str:
    match outcome:
        case StepKilled():
            return word_kill(step)
        case StepPassed(output=output):
            last = output.strip().rsplit("\n", 1)[-1].strip()
            return f"{step.name}: passed" + (f" ({last})" if last else "")
        case StepFailed(output=output):
            return f"{step.name}: failed\n\n{trim_output(output)}"
        case _:
            assert_never(outcome)


def word_not_called_for(step: VerificationStep) -> str:
    return (
        f"{step.name}: not needed, as you've changed none of the files it checks. Verification"
        " runs it if you do."
    )


CHECK_INTERRUPTED = "The run ended before the check finished."

CHECK_RESTARTED = (
    "You ran out of memory and were restarted before the check finished; run it again if you"
    " still need it."
)

NO_CHECKS_NEEDED = (
    "No check is needed for the changes so far. Verification runs those your later changes call"
    " for."
)


def word_pass_reply(steps: Sequence[VerificationStep], outcomes: Sequence[StepOutcome]) -> str:
    """The reply to a pass over ``steps`` in order, of which the first ``outcomes`` ran."""
    if not steps:
        return NO_CHECKS_NEEDED
    unrun: tuple[StepOutcome | None, ...] = (None,) * (len(steps) - len(outcomes))
    return "\n\n".join(
        _word_pass_step(step, outcome)
        for step, outcome in zip(steps, (*outcomes, *unrun), strict=True)
    )


def _word_pass_step(step: VerificationStep, outcome: StepOutcome | None) -> str:
    if outcome is None:
        return f"{step.name}: not run"
    return word_step_reply(step, outcome)


KILL_RETRIES = 2

StepReport = StepStatus | Literal["killed"]


@dataclass(frozen=True)
class StepFailure:
    step: VerificationStep
    reason: str


@dataclass(frozen=True)
class Killed:
    step: VerificationStep

    @property
    def reason(self) -> str:
        return word_kill(self.step)


def can_raise_triggers(found: StepFailure | Killed | None) -> bool:
    return not isinstance(found, Killed)


def choose_found(failures: Sequence[StepFailure | Killed]) -> StepFailure | Killed | None:
    """The first real failure of ``failures``, else the first kill, else None."""
    real = (found for found in failures if isinstance(found, StepFailure))
    return next(real, next(iter(failures), None))


def word_kill(step: VerificationStep) -> str:
    return f"{step.name} was killed, likely out of memory"


def word_retry(step: VerificationStep, retry: int) -> str:
    return (
        f"{word_kill(step)}; it runs again once no other check runs"
        f" (retry {retry} of {KILL_RETRIES})."
    )


def show_status(report: StepReport) -> StepStatus:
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
    """A task prompt asking to fix why ``step`` failed, whose first line works as a title."""
    return (
        f"Fix the failed verification step: {step.name}\n\n"
        f"{failure_report(step, output)}\n\n{FIX_INSTRUCTIONS}"
    )


def step_list(names: Sequence[str]) -> str:
    return ", ".join(f"`` {name} ``" if "`" in name else f"`{name}`" for name in names)


def steps_note(steps: Sequence[str]) -> str:
    if not steps:
        return "Orbit note: No verification steps are configured yet, so tasks aren't verified."
    return f"Orbit note: orbit verifies each task with these checks, in order: {step_list(steps)}."
