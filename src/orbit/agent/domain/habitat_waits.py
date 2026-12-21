"""A coder's habitat needs: what a ``needs_habitat`` call's arguments must hold, the wait of
the task that asked until the habitat gains what it needs, when that wait ends, and how it's
said to the coder, the builder and the owner. A verification step failing for want of a
program counts as the coder asking for it.

A task's first ask pauses the work lane and asks the builder; once the habitat is proven with a
new slice, the task reruns, its wait kept so its tree is kept and its prompt says what changed,
and a second ask from it pauses the lane again for the owner, without asking the builder; then
any proof after that ask, such as the owner's rebuild, reruns it, its slice changed or not."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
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
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.usage_limits import Paused
from orbit.agent.domain.verification import StepFailed, VerificationStep
from orbit.protocol import output_tail
from orbit.protocol.habitats import word_habitat_pause
from orbit.wording import CUT_MARK, join_in_words, keep_head

MAX_NEEDS = 20
"""The most needs one ``needs_habitat`` call may list."""

NEED_LIMIT = 200
"""The most characters one need may have."""

REASON_LIMIT = 2000
"""The most characters of a need's reason orbit keeps; a longer one is cut to this."""


WaitState = Literal["paused", "rerunning"]
"""Where a habitat wait stands: ``paused``, the work lane waits for the habitat to gain what
the task needs; or ``rerunning``, the habitat was proven anew and the task runs again, its wait
kept until that run ends, so a second ask is told from a first."""


@dataclass(frozen=True)
class HabitatNeed:
    """What a coder asked the habitat for: its ``needs``, each a system tool or service, and its
    ``reason``."""

    needs: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class HabitatWait:
    """Task ``task_id``'s wait for the habitat to gain its ``needs``, which it has asked for
    ``asks`` times, the habitat's slice ``digest`` as it last asked (none for none), standing as
    ``state`` says, and when the habitat was last proven as it last asked (``proven_at``; none if
    never), so a later proof is told from the same one published again. A session saves it as it
    is, and reads back only one with a task, a need, an ask and no other key."""

    __pydantic_config__ = ConfigDict(extra="forbid")

    task_id: Annotated[str, Field(min_length=1)]
    needs: Annotated[tuple[str, ...], Field(min_length=1)]
    asks: Annotated[int, Field(ge=1)]
    digest: str | None = None
    state: WaitState = "paused"
    proven_at: AwareDatetime | None = None


@dataclass(frozen=True)
class HabitatPaused:
    """A run paused until the habitat gains ``needs``, with no time to start again and no
    runtime paused."""

    needs: tuple[str, ...]


@dataclass(frozen=True)
class MissingTool:
    """A verification ``step`` failed for want of the program ``program``, printing
    ``output``."""

    step: VerificationStep
    program: str
    output: str


RunPause = Paused | HabitatPaused
"""Why the work lane's run waits to start again: a runtime's usage limit or outage, until a
time, or the habitat lacking what a task needs."""

Need = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=NEED_LIMIT)]


class _Need(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    needs: tuple[Need, ...] = Field(min_length=1, max_length=MAX_NEEDS)
    reason: str = ""


def read_habitat_need(arguments: Mapping[str, Any]) -> HabitatNeed | ArgumentsRefused:
    """What a ``needs_habitat`` call's ``arguments`` ask for, each need once, in order, the
    reason cut to :data:`REASON_LIMIT`; or why it's refused, naming the argument at fault."""
    try:
        need = _Need.model_validate(dict(arguments))
    except ValidationError as exc:
        problem = exc.errors()[0]
        return ArgumentsRefused(
            f"needs_habitat refused: {dotted(problem['loc'])}: {problem['msg']}"
        )
    reason = keep_head(need.reason.strip(), REASON_LIMIT, CUT_MARK)
    return HabitatNeed(tuple(dict.fromkeys(need.needs)), reason)


MISSING_EXIT_STATUS = 127
"""The exit status a shell gives a command it couldn't find."""

PROGRAM_LIMIT = 100
"""The most characters of a program's name orbit takes from a step's output; a longer one
isn't taken."""

_PROGRAM = rf"(?P<program>[^\s:\x00-\x1f\x7f]{{1,{PROGRAM_LIMIT}}})"
_SHELL = r"^(?:\S*/)?(?:ba|da|k|z)?sh: (?:line )?(?:\d+: )?"
_SHELL_SAYS = re.compile(rf"{_SHELL}{_PROGRAM}: (?:command not found|not found)$")
_SHELL_LACKS_FILE = re.compile(rf"{_SHELL}{_PROGRAM}: No such file or directory$")
_ZSH_SAYS = re.compile(rf"^(?:\S*/)?zsh: command not found: {_PROGRAM}$")
_PROGRAM_SAYS = re.compile(
    rf"^{_PROGRAM}: (?:command not found|not found|No such file or directory)$"
)


@dataclass(frozen=True)
class _MissingFile:
    """A shell's word that a file other than the step's program, such as a redirect's target,
    a sourced file or a script it was given, doesn't exist, or that a path it ran wasn't
    found."""


_Unfound = str | _MissingFile | None
"""What a line of a step's output says: the program that wasn't found, a file other than the
program missing, or nothing of either."""


def find_missing_program(failed: StepFailed, command: Sequence[str]) -> str | None:
    """The program a step running ``command`` lacked, as its failure ``failed`` says: the
    program it couldn't start for want of; else the program its output's last lines say a
    shell couldn't find; else,
    when it exited with :data:`MISSING_EXIT_STATUS`, the command's first word; none if it
    failed otherwise, or if a shell's latest such line says a file other than the program is
    missing, as for ``bash scripts/check.sh`` with the script gone, which is the coder's to
    fix, even at that exit status.

    A name with a ``/`` in it, relative or absolute (``./gen.sh``, ``/usr/local/bin/protoc``),
    is a path run as a file, not a command looked up, so it's the coder's file to fix and never
    a missing program, by whichever rule it's found; a shell's latest line naming one names no
    program, even at that exit status."""
    named = _name_missing(failed, command)
    return named if named is not None and not _is_path(named) else None


def _name_missing(failed: StepFailed, command: Sequence[str]) -> str | None:
    """The name a step running ``command`` lacked, as its failure ``failed`` says, path or
    not, by the rules :func:`find_missing_program` lists."""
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
    """Whether ``name`` is a path a shell runs as a file rather than a command it looks up."""
    return "/" in name


def _find_unfound(failed: StepFailed, program: str | None) -> _Unfound:
    """What the last lines of ``failed``'s output say wasn't found, the latest first: a program
    a shell reports, or the step's own ``program`` reporting itself, or a file other than
    ``program`` a shell reports missing; none if they say none."""
    lines = reversed([line.strip() for line in output_tail(failed.output)])
    found = (_read_unfound(line, program) for line in lines)
    return next((each for each in found if each is not None), None)


def _read_unfound(line: str, program: str | None) -> _Unfound:
    """What ``line`` says wasn't found: the program, if it says so as a shell does or as the
    step's own ``program`` does; a missing file, if a shell says a file other than ``program``
    doesn't exist; none otherwise."""
    said = _read_shell_says(line, program)
    if said is not None:
        return said
    own = _PROGRAM_SAYS.match(line)
    return program if own is not None and own["program"] == program else None


def _read_shell_says(line: str, program: str | None) -> _Unfound:
    """What ``line`` says a shell couldn't find: the command it names, or the step's own
    ``program`` it says doesn't exist; a missing file, if it says another file doesn't exist,
    or that it couldn't find a path; none if it says neither."""
    said = _SHELL_SAYS.match(line) or _ZSH_SAYS.match(line)
    if said is not None:
        return _MissingFile() if _is_path(said["program"]) else said["program"]
    lacks = _SHELL_LACKS_FILE.match(line)
    if lacks is None:
        return None
    return program if lacks["program"] == program else _MissingFile()


def make_tool_need(missing: MissingTool) -> HabitatNeed:
    """What a coder whose verification failed as ``missing`` says is taken to ask the habitat
    for: the program, naming the step that used it, cut to :data:`NEED_LIMIT` as every need
    is, for the reason of the step's last output lines."""
    need = keep_head(f"the program {missing.program}, used by {missing.step.name}", NEED_LIMIT, "…")
    reason = keep_head("\n".join(output_tail(missing.output)), REASON_LIMIT, CUT_MARK)
    return HabitatNeed((need,), reason)


def word_tool_reply(missing: MissingTool) -> str:
    """What a coder whose verification failed as ``missing`` says is told."""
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
    """The wait after task ``task_id`` asked the habitat for ``needs``, its slice ``digest`` as
    it is and last proven at ``proven_at``: one more ask, paused again, if ``wait`` is that
    task's; else its first."""
    if wait is not None and wait.task_id == task_id:
        asks = wait.asks + 1
        return replace(
            wait, needs=needs, asks=asks, digest=digest, state="paused", proven_at=proven_at
        )
    return HabitatWait(task_id, needs, 1, digest, proven_at=proven_at)


def resume_wait(wait: HabitatWait, record: HabitatRecord) -> HabitatWait | None:
    """``wait`` rerunning its task, now the habitat stands as ``record``, if it was paused and
    ``record`` proves the habitat anew for it; none if it stays as it is."""
    if wait.state != "paused" or record.state != "proven" or not _is_renewed(wait, record):
        return None
    return replace(wait, state="rerunning")


def _is_renewed(wait: HabitatWait, record: HabitatRecord) -> bool:
    """Whether ``record``, proven, proves the habitat anew for ``wait``: with a slice other than
    the one its task last asked at; or, once it asked again, proven since, as the owner's
    rebuild proves it, though the slice is the same."""
    new_slice = record.slice_digest is not None and record.slice_digest != wait.digest
    reproven = wait.asks > 1 and record.proven_at is not None and record.proven_at != wait.proven_at
    return new_slice or reproven


def find_failure(wait: HabitatWait, record: HabitatRecord) -> str | None:
    """Why the habitat broke, as ``record`` says, while ``wait`` is paused for it; none while
    it isn't paused or the habitat isn't broken."""
    if wait.state != "paused" or record.state != "broken":
        return None
    return record.last_failure or "The habitat's build failed."


def word_need_reply() -> str:
    """What a coder whose ``needs_habitat`` orbit accepted is told."""
    return (
        "Orbit pauses the run until the habitat has what you need; a new agent then runs the"
        " task again, with your changes kept. End your turn now."
    )


def word_waiting_reason(need: HabitatNeed) -> tuple[str, str]:
    """Why a task waits for the habitat to gain ``need``'s needs: the pause in a line, and the
    coder's reason in full."""
    return word_habitat_pause(need.needs), need.reason


def word_builder_need(task_id: str, need: HabitatNeed) -> str:
    """What the builder is asked for of task ``task_id``'s ``need``: its needs, its reason and
    the task."""
    reason = f" Its reason: {need.reason}" if need.reason else ""
    return (
        f"Task {task_id} needs the habitat to gain {join_in_words(need.needs)}.{reason}\n\n"
        "Add what it needs to the habitat Dockerfile, and propose it with propose_habitat."
    )


def word_asked_again(task_id: str, needs: tuple[str, ...]) -> str:
    """The notice putting task ``task_id``, which asked the habitat for ``needs`` again, in
    front of the owner."""
    return (
        f"Task {task_id} asked for the habitat again: {join_in_words(needs)}. Cancel it, or rebuild"
        " the habitat to let it try again."
    )


def word_broken_wait(failure: str) -> str:
    """The notice saying the habitat a run waits for broke with ``failure``."""
    return f"The habitat the run waits for broke, so the run stays paused:\n{failure}"


def word_rerun_prompt(prompt: str, needs: tuple[str, ...]) -> str:
    """``prompt``, a task's, as its rerun gets it once the habitat has its ``needs``."""
    return (
        f"Your earlier attempt left these changes; the habitat now has {join_in_words(needs)}."
        f"\n\n{prompt}"
    )


def word_waiting_refusal(needs: tuple[str, ...]) -> str:
    """Why the user's run is refused while the work lane waits for the habitat to gain
    ``needs``."""
    return (
        f"The run waits for the habitat to gain {join_in_words(needs)}; remove the task that"
        " asked to run the others."
    )


HABITAT_RESUMING_NOTE = "Starting the run again: the habitat changed."
"""What's said as a run the habitat paused starts again, the habitat proven anew."""

WAIT_DROPPED_NOTE = "Starting the run again: the task waiting for the habitat was removed."
"""What's said as a run the habitat paused starts again, the task that waited removed."""
