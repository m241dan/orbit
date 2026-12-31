import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
)

from orbit.agent.domain.config_errors import dotted
from orbit.agent.domain.habitats import HabitatRecord, break_habitat
from orbit.agent.domain.memory import MemoryStart
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.roles import Role
from orbit.agent.domain.usage_limits import Paused
from orbit.agent.domain.verification import StepFailed, VerificationStep
from orbit.protocol import ACTIVE_STATUSES, HABITAT_BUILDER, TaskState, output_tail
from orbit.protocol.habitats import word_habitat_pause
from orbit.wording import CUT_MARK, ELLIPSIS, join_in_words, keep_head

MAX_NEEDS = 20

MAX_NEED_CHARACTERS = 200

MAX_REASON_CHARACTERS = 2000

NEED_WAIT_LIMIT = timedelta(minutes=25)

NEED_PENDING = (
    "Orbit is still asking the forge smith for what your last needs_habitat call listed; wait for"
    " that reply."
)

NEED_INTERRUPTED = "The run ended before the forge smith answered."

NEED_RESTARTED = (
    "You ran out of memory and were restarted before the forge smith answered; call"
    " needs_habitat again if you still need it."
)


WaitState = Literal["paused", "rerunning"]


@dataclass(frozen=True)
class HabitatNeed:
    """What a task waits for the habitat to gain, and why; ``rebase`` holds the recipe proven for
    the task, worded for the builder to propose again over the base's new one, when that's the
    need."""

    needs: tuple[str, ...]
    reason: str
    rebase: str | None = None


@dataclass(frozen=True)
class HabitatWait:
    __pydantic_config__ = ConfigDict(extra="forbid")

    task_id: Annotated[str, Field(min_length=1)]
    needs: Annotated[tuple[str, ...], Field(min_length=1)]
    asks: Annotated[int, Field(ge=1)]
    digest: str | None = None
    state: WaitState = "paused"
    proven_at: AwareDatetime | None = None


@dataclass(frozen=True)
class HabitatPaused:
    needs: tuple[str, ...]


@dataclass(frozen=True)
class MissingTool:
    step: VerificationStep
    program: str
    output: str


RunPause = Paused | HabitatPaused

CoderAsking = Literal["asking", "not_asking"]

NeedAsk = Literal["ask_builder", "notify_again"]

Renewal = Literal["renewed", "unrenewed"]


@dataclass(frozen=True)
class NeedProven:
    pass


@dataclass(frozen=True)
class NeedRefused:
    reason: str


@dataclass(frozen=True)
class NeedPaused:
    pass


@dataclass(frozen=True)
class BuilderDone:
    pass


@dataclass(frozen=True)
class BuilderFailed:
    reason: str


BuilderEnding = BuilderDone | BuilderFailed
"""How the forge smith's task a held need waits for ended: done, or otherwise, removed included,
with why."""

BUILDER_DONE_UNPROVEN = "The forge smith's task ended without proving a habitat for your work."

NeedEnding = NeedProven | NeedRefused | NeedPaused
"""How a need a running coder's call holds for ends: a habitat proven for its work, the forge
smith ending without one, or the run left to pause for it, as the limit passed or the proposal
waits for the owner."""

Need = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_NEED_CHARACTERS)
]


class _Need(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    needs: tuple[Need, ...] = Field(min_length=1, max_length=MAX_NEEDS)
    reason: str = ""


def read_habitat_need(arguments: Mapping[str, Any]) -> HabitatNeed | ArgumentsRefused:
    try:
        need = _Need.model_validate(dict(arguments))
    except ValidationError as exc:
        problem = exc.errors()[0]
        return ArgumentsRefused(
            f"needs_habitat refused: {dotted(problem['loc'])}: {problem['msg']}"
        )
    reason = keep_head(need.reason.strip(), MAX_REASON_CHARACTERS, CUT_MARK)
    return HabitatNeed(tuple(dict.fromkeys(need.needs)), reason)


MISSING_EXIT_STATUS = 127

MAX_PROGRAM_CHARACTERS = 100

_PROGRAM = rf"(?P<program>[^\s:\x00-\x1f\x7f]{{1,{MAX_PROGRAM_CHARACTERS}}})"
_SHELL = r"^(?:\S*/)?(?:ba|da|k|z)?sh: (?:line )?(?:\d+: )?"
_SHELL_SAYS = re.compile(rf"{_SHELL}{_PROGRAM}: (?:command not found|not found)$")
_SHELL_LACKS_FILE = re.compile(rf"{_SHELL}{_PROGRAM}: No such file or directory$")
_ZSH_SAYS = re.compile(rf"^(?:\S*/)?zsh: command not found: {_PROGRAM}$")
_PROGRAM_SAYS = re.compile(
    rf"^{_PROGRAM}: (?:command not found|not found|No such file or directory)$"
)


@dataclass(frozen=True)
class _MissingFile:
    pass


_Unfound = str | _MissingFile | None


def find_missing_program(failed: StepFailed, command: Sequence[str]) -> str | None:
    """The program a step running ``command`` lacked; none when a shell's latest line says a file
    other than the program is missing, or the name is a path, even at exit status 127."""
    named = _name_missing(failed, command)
    return named if named is not None and not _is_path(named) else None


def _name_missing(failed: StepFailed, command: Sequence[str]) -> str | None:
    if failed.unstarted_program is not None:
        return failed.unstarted_program
    program = command[0] if command else None
    found = _find_unfound(failed, program)
    if isinstance(found, _MissingFile):
        return None
    if found is not None:
        return found
    return program if failed.exit_status == MISSING_EXIT_STATUS else None


def _is_path(name: str) -> bool:
    return "/" in name


def _find_unfound(failed: StepFailed, program: str | None) -> _Unfound:
    lines = reversed([line.strip() for line in output_tail(failed.output)])
    found = (_read_unfound(line, program) for line in lines)
    return next((each for each in found if each is not None), None)


def _read_unfound(line: str, program: str | None) -> _Unfound:
    said = _read_shell_says(line, program)
    if said is not None:
        return said
    own = _PROGRAM_SAYS.match(line)
    return program if own is not None and own["program"] == program else None


def _read_shell_says(line: str, program: str | None) -> _Unfound:
    said = _SHELL_SAYS.match(line) or _ZSH_SAYS.match(line)
    if said is not None:
        return _MissingFile() if _is_path(said["program"]) else said["program"]
    lacks = _SHELL_LACKS_FILE.match(line)
    if lacks is None:
        return None
    return program if lacks["program"] == program else _MissingFile()


def make_tool_need(missing: MissingTool) -> HabitatNeed:
    need = keep_head(
        f"the program {missing.program}, used by {missing.step.name}", MAX_NEED_CHARACTERS, ELLIPSIS
    )
    reason = keep_head("\n".join(output_tail(missing.output)), MAX_REASON_CHARACTERS, CUT_MARK)
    return HabitatNeed((need,), reason)


def word_tool_reply(missing: MissingTool) -> str:
    return (
        f"Verification failed at {missing.step.name!r}: the habitat lacks the program"
        f" {missing.program}. {word_need_reply()}"
    )


def ask_habitat(
    wait: HabitatWait | None,
    task_id: str,
    needs: tuple[str, ...],
    digest: str | None,
    proven_at: datetime | None = None,
) -> HabitatWait:
    if wait is not None and wait.task_id == task_id:
        asks = wait.asks + 1
        return replace(
            wait, needs=needs, asks=asks, digest=digest, state="paused", proven_at=proven_at
        )
    return HabitatWait(task_id, needs, 1, digest, proven_at=proven_at)


def choose_need_ask(wait: HabitatWait, need: HabitatNeed) -> NeedAsk:
    """Whether ``need`` goes to the forge smith or only tells the owner it was asked again: the
    first ask and a rebase go to the forge smith, a repeat only tells the owner."""
    return "ask_builder" if wait.asks == 1 or need.rebase is not None else "notify_again"


def resume_wait(wait: HabitatWait, record: HabitatRecord) -> HabitatWait | None:
    return replace(wait, state="rerunning") if is_proven_anew(wait, record) else None


def is_proven_anew(wait: HabitatWait, record: HabitatRecord) -> bool:
    """Whether ``record`` answers the paused ``wait``: the repository's habitat proven with a
    slice other than the one the wait asked at, or again since it asked."""
    return wait.state == "paused" and record.state == "proven" and _is_renewed(wait, record)


def choose_builder_ending(
    wait: HabitatWait, renewal: Renewal, record: HabitatRecord | None, ended: BuilderEnding
) -> NeedProven | NeedRefused:
    """How a held need for ``wait`` ends once the forge smith's task ends as ``ended``: proven
    when it ended done and ``record``, the repository's habitat as it stands then, is proven anew
    since the hold, or proven with ``renewal`` noted; else refused, with the builder's reason
    when it didn't end done."""
    if isinstance(ended, BuilderFailed):
        return NeedRefused(ended.reason)
    if record is not None and _is_proven_since_hold(wait, renewal, record):
        return NeedProven()
    return NeedRefused(BUILDER_DONE_UNPROVEN)


def _is_proven_since_hold(wait: HabitatWait, renewal: Renewal, record: HabitatRecord) -> bool:
    noted = renewal == "renewed" and record.state == "proven"
    return noted or is_proven_anew(wait, record)


def resume_for_recipe(wait: HabitatWait, task_id: str) -> HabitatWait | None:
    """``wait`` rerunning its task, once a habitat proven for the recipe of the task ``task_id``
    is kept for it, while the run is paused for that task."""
    if wait.state != "paused" or wait.task_id != task_id:
        return None
    return replace(wait, state="rerunning")


def _is_renewed(wait: HabitatWait, record: HabitatRecord) -> bool:
    new_slice = record.slice_digest is not None and record.slice_digest != wait.digest
    reproven = record.proven_at is not None and record.proven_at != wait.proven_at
    return new_slice or reproven


def find_failure(wait: HabitatWait, record: HabitatRecord) -> str | None:
    if wait.state != "paused" or record.state != "broken":
        return None
    return record.last_failure or "The habitat's build failed."


def word_need_reply() -> str:
    return (
        "Orbit pauses the run until the habitat has what you need; a new agent then runs the"
        " task again, with your changes kept. End your turn now."
    )


def word_need_proven(needs: tuple[str, ...], paths: Sequence[str]) -> str:
    proven = f"Orbit proved a habitat with {join_in_words(needs)} for your work"
    if not paths:
        return f"{proven}. Your next run_command runs on it."
    return (
        f"{proven} and wrote its recipe into your checkout: {join_in_words(paths)}. Your next"
        " run_command runs on it, and its recipe lands with your change; leave the recipe's"
        " files as they are."
    )


def word_need_refused(reason: str) -> str:
    return (
        f"The forge smith couldn't add what you need: {reason}\n\nThe habitat stays as it was:"
        " do without it, or give up with the reason."
    )


def word_recipe_unset(needs: tuple[str, ...], paths: Sequence[str], error: str) -> str:
    return (
        f"{word_need_proven(needs, paths)} But setting your checkout up again on it failed, so"
        f" what the setup installs may be missing: {error}"
    )


def word_recipe_unwritten(error: str) -> str:
    return (
        "Orbit proved a habitat for your work but couldn't write its recipe into your checkout,"
        f" so your commands stay on the image they had: {error}"
    )


def read_builder_ending(state: TaskState | None) -> BuilderEnding:
    """How the forge smith's settled task ended, ``state`` being none once it was removed: done
    only once completed."""
    if state is not None and state.status == "completed":
        return BuilderDone()
    return BuilderFailed(word_builder_ending(state))


def word_builder_ending(state: TaskState | None) -> str:
    """Why the forge smith's task ended without a habitat proven for a coder's work, ``state``
    being none once the task was removed."""
    if state is None:
        return "The forge smith's task was removed."
    told = state.reason_detail or state.reason
    return told or f"The forge smith's task ended {state.status} without proving a habitat."


def choose_turn_start(role: str, asking: CoderAsking) -> MemoryStart:
    """How the turn of an agent in ``role`` waits for memory: at once for the forge smith while a
    running coder's call waits for it, else in line."""
    return "at_once" if role == HABITAT_BUILDER and asking == "asking" else "in_line"


def choose_last_failure(
    record: HabitatRecord | None, failure: str, asking: CoderAsking
) -> HabitatRecord | None:
    """The record to store once a proposal's last attempt fails with ``failure``: none while a
    running coder's call waits for the forge smith, the repository's habitat staying as it is,
    else ``record`` broken."""
    if record is None or asking == "asking":
        return None
    return break_habitat(record, failure)


@dataclass(frozen=True)
class JoinBuilderTask:
    found: TaskState


@dataclass(frozen=True)
class QueueBuilderTask:
    role: Role


@dataclass(frozen=True)
class AskNoBuilder:
    pass


BuilderAsk = JoinBuilderTask | QueueBuilderTask | AskNoBuilder
"""How a held need asks the forge smith: in the prompt of its task still to start, in a new task
first in line, or not at all, no forge smith being enabled."""


def choose_builder_ask(found: TaskState | None, role: Role | None) -> BuilderAsk:
    """How a held need asks the forge smith, ``found`` being its unsettled task and ``role`` its
    enabled role: a task running already doesn't read a joined need."""
    if found is not None and found.status not in ACTIVE_STATUSES:
        return JoinBuilderTask(found)
    if role is None:
        return AskNoBuilder()
    return QueueBuilderTask(role)


def word_waiting_reason(need: HabitatNeed) -> tuple[str, str]:
    return word_habitat_pause(need.needs), need.reason


def word_builder_need(task_id: str, need: HabitatNeed) -> str:
    if need.rebase is not None:
        return (
            f"Task {task_id}'s habitat recipe was proven over an earlier base, whose recipe has"
            " changed since, so it can't land. Rebase it onto the base's new recipe and propose"
            f" it with propose_habitat. The recipe proven:\n\n{need.rebase}"
        )
    reason = f" Its reason: {need.reason}" if need.reason else ""
    return (
        f"Task {task_id} needs the habitat to gain {join_in_words(need.needs)}.{reason}\n\n"
        "Add what it needs to the habitat Dockerfile, and propose it with propose_habitat."
    )


def word_asked_again(task_id: str, needs: tuple[str, ...]) -> str:
    return (
        f"Task {task_id} asked for the habitat again: {join_in_words(needs)}. Cancel it, or rebuild"
        " the habitat to let it try again."
    )


def word_broken_wait(failure: str) -> str:
    return f"The habitat the run waits for broke, so the run stays paused:\n{failure}"


def word_rerun_prompt(prompt: str, needs: tuple[str, ...]) -> str:
    return (
        f"Your earlier attempt left these changes; the habitat now has {join_in_words(needs)}."
        f"\n\n{prompt}"
    )


def word_asked_work_kept(task_id: str, tip: str) -> str:
    return (
        f"Task {task_id}'s held work, waiting for its recipe's rebase, couldn't be brought back"
        f" onto the coder's tree after a hold's fix landed over it; it's kept at {tip}."
    )


def word_waiting_refusal(needs: tuple[str, ...]) -> str:
    return (
        f"The run waits for the habitat to gain {join_in_words(needs)}; remove the task that"
        " asked to run the others."
    )


HABITAT_RESUMING_NOTE = "Starting the run again: the habitat changed."

WAIT_DROPPED_NOTE = "Starting the run again: the task waiting for the habitat was removed."
