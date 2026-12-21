"""The checks a project is verified and set up with: its verification steps, the task checks
among them and the named sets the others are in, the setup that makes a fresh worktree ready,
what a trigger's ``{checks}`` says is configured now, and the checks a config sets as orbit takes
them on again when a landing changes it, with what's said when it does."""

import shlex
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field, field_validator

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.machine import Machine, append_machine_line
from orbit.agent.domain.path_globs import matchable, unmatchable_glob
from orbit.agent.domain.triggers import (
    SET_FINISHED,
    Trigger,
    describe_firing,
)
from orbit.agent.domain.verification import (
    CheckSet,
    SetEffect,
    SetName,
    VerificationStep,
    step_list,
)

CONFIG_PATH = ".orbit/config.toml"
"""Where a project's config file is, relative to its root."""


class _Config(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class VerificationSet(_Config):
    """A named set of verification steps, as its ``[verification.sets.<name>]`` table sets it:
    whether its failure ``holds_merges``."""

    holds_merges: bool = Field(
        default=False,
        description=(
            "Whether its failure holds merges until a fix lands; otherwise it only reports."
        ),
    )


class VerificationConfig(_Config):
    """The verification ``steps``, in order: the task checks, which verify every task, and those
    in named sets, with the ``sets``' tables, by name."""

    steps: tuple[VerificationStep, ...] = Field(
        default=(),
        description=(
            "The verification steps, in order; the task checks, in no set, verify every task."
        ),
    )
    sets: dict[SetName, VerificationSet] = Field(
        default_factory=dict,
        description=(
            'The named sets steps are in, by name; a trigger runs one with checks = "<name>".'
        ),
    )

    @property
    def task_checks(self) -> tuple[VerificationStep, ...]:
        """The steps in no set, in order: those every task runs."""
        return tuple(step for step in self.steps if step.set is None)

    @property
    def set_names(self) -> tuple[str, ...]:
        """The names of the sets the steps are in, each once, in the order they first appear."""
        return tuple(dict.fromkeys(step.set for step in self.steps if step.set is not None))

    @property
    def check_sets(self) -> tuple[CheckSet, ...]:
        """The named sets, in the order they first appear, each with its steps, in order, and
        what its failure does, as its table says: only report, without one."""
        return tuple(
            CheckSet(
                name,
                tuple(step for step in self.steps if step.set == name),
                _effect(self.sets.get(name)),
            )
            for name in self.set_names
        )

    @field_validator("steps")
    @classmethod
    def _complete_steps(cls, steps: tuple[VerificationStep, ...]) -> tuple[VerificationStep, ...]:
        return check_steps(steps)


def check_steps(steps: tuple[VerificationStep, ...]) -> tuple[VerificationStep, ...]:
    """``steps``, if each has a name no other has, a command with a program, and paths a git
    path can match.

    Raises ``ValueError`` naming the first step, by number, that doesn't.
    """
    numbers: dict[str, int] = {}
    for number, step in enumerate(steps, start=1):
        if not step.name.strip():
            raise ValueError(f"step {number} has no name")
        if not step.command:
            raise ValueError(f"step {number} has no command")
        if not step.command[0].strip():
            raise ValueError(f"step {number} has no program")
        if step.name in numbers:
            raise ValueError(f"step {number} has the same name as step {numbers[step.name]}")
        numbers[step.name] = number
        _check_paths(number, step)
    return steps


def _check_paths(number: int, step: VerificationStep) -> None:
    """Raise ``ValueError`` naming ``step``, number ``number``, and the first of its ``paths``
    no git path can match, if one is, as a trigger's ``paths`` are refused."""
    unmatchable = [glob for glob in step.paths if not matchable(glob)]
    if unmatchable:
        raise ValueError(f"step {number} ({step.name}) paths: {unmatchable_glob(unmatchable[0])}")


class Setup(_Config):
    """What makes a fresh worktree ready to work in: ``command`` runs there when it's first
    prepared, and again whenever a file in ``watch`` (paths relative to the tree) changes."""

    command: tuple[str, ...] = Field(
        min_length=1,
        description="The command run in a fresh worktree, and again when a watched file changes.",
    )
    watch: tuple[str, ...] = Field(
        default=(), description="Files, relative to the tree, whose changes run the command again."
    )

    @field_validator("watch")
    @classmethod
    def _relative_paths(cls, watch: tuple[str, ...]) -> tuple[str, ...]:
        return check_relative_paths(watch)


def check_relative_paths(paths: tuple[str, ...]) -> tuple[str, ...]:
    """``paths``, if each is a path relative to the project with no ``..`` part.

    Raises ``ValueError`` naming the first that's empty, absolute or has a ``..`` part. The
    check is lexical only: it can't see symlinks, so code that opens or writes a path under a
    directory must still resolve it there and confirm it stays inside.
    """
    for path in paths:
        if not path or path.startswith("/") or ".." in path.split("/"):
            raise ValueError(f"{path!r} isn't a relative path inside the project")
    return paths


def _effect(table: VerificationSet | None) -> SetEffect:
    """What the failure of a set with ``table``, if it has one, does."""
    return "holds_merges" if table is not None and table.holds_merges else "reports"


def check_sets(verification: VerificationConfig, kept: Collection[str] = ()) -> None:
    """Raise :class:`ConfigError` naming each of ``verification``'s sets' tables for a set no
    step is in, neither one of its own nor one of the ``kept`` sets a file keeps beside them, on
    a line of its own, if any, each at ``verification.sets.<name>``."""
    problems = [
        f'verification.sets.{name}: no step is in it; a step joins it with set = "{name}".'
        for name in verification.sets
        if name not in verification.set_names and name not in kept
    ]
    if problems:
        raise ConfigError("\n".join(problems))


def setup_step(setup: Setup) -> VerificationStep:
    """``setup``'s command, as a step run before the others."""
    return VerificationStep("setup", setup.command)


_UNKNOWN_MACHINE = Machine()


@dataclass(frozen=True)
class ConfiguredChecks:
    """The checks a project's config sets that orbit takes on again when a landing changes it:
    the ``task_checks``, in order, the named ``sets``, each with its steps, the ``setup``, if
    any, and the ``triggers``, by name, in order."""

    task_checks: tuple[VerificationStep, ...] = ()
    sets: tuple[CheckSet, ...] = ()
    setup: Setup | None = None
    triggers: Mapping[str, Trigger] = field(default_factory=dict)


STEPS_REMOVED_NOTE = "Verification steps removed: tasks land unverified."
"""What's said when a landing leaves the config with no task checks."""


def word_steps_changed(steps: Sequence[VerificationStep]) -> str:
    """What's said when a landing changes the task checks to ``steps``: their names, or that
    tasks land unverified when there are none."""
    if not steps:
        return STEPS_REMOVED_NOTE
    return f"Verification steps updated: {step_list([step.name for step in steps])}."


def word_unreadable(error: str) -> str:
    """What's said when a landing changes the config but it can't be read, for ``error``."""
    return (
        f"{CONFIG_PATH} changed but couldn't be read: {error}. Still using the checks from before."
    )


def word_unchecked(error: str) -> str:
    """What's said when git can't tell whether a landing changed the config, for ``error``."""
    return f"Couldn't tell whether {CONFIG_PATH} changed, so the checks stay as they were: {error}"


_EFFECT_PHRASES: Mapping[SetEffect, str] = {"holds_merges": "holds merges", "reports": "reports"}
"""What the failure of a set with each effect does, in words."""

_REPORT_PHRASES: Mapping[tuple[str, ...], str] = {
    ("failed",): "when it fails",
    ("passed",): "when it passes",
}
"""When a report taking each ``status``, alone, queues its lens's task, in words; a report taking
any other, or none, does when its set finishes."""


def describe_checks(checks: ConfiguredChecks) -> str:
    """``checks``' task checks, one per line, then its setup; each part only if there is one.
    With named sets, the task checks come under a line saying when they run, then each set with
    its steps, under a line saying when the triggers that run it fire and whether it holds
    merges, then the ``set_finished`` triggers reporting it to a lens."""
    steps, sets, triggers = checks.task_checks, checks.sets, checks.triggers
    groups = _describe_groups(steps, sets, triggers) if sets else _describe_steps(steps)
    return "\n\n".join([*groups, *_describe_setup(checks.setup)])


def _describe_steps(steps: Sequence[VerificationStep]) -> list[str]:
    """``steps`` under ``Steps:``, if there are any."""
    return ["Steps:\n" + _step_lines(steps)] if steps else []


def _describe_groups(
    steps: Sequence[VerificationStep], sets: Sequence[CheckSet], triggers: Mapping[str, Trigger]
) -> list[str]:
    """The task checks ``steps``, under a line saying every task runs them, then each of
    ``sets``, each under a line saying when ``triggers`` run it and whether it holds merges. A
    trigger naming the task checks runs nothing, so none is said to run them."""
    task_checks = _group("Task checks", ["every task"], steps)
    return [task_checks, *(_describe_set(check_set, triggers) for check_set in sets)]


def _describe_set(check_set: CheckSet, triggers: Mapping[str, Trigger]) -> str:
    """``check_set``'s steps under a line saying when ``triggers`` run it and whether it holds
    merges, then each of ``triggers`` reporting it to a lens, on a line of its own."""
    runs = _runs(triggers, check_set.name) or ["no trigger"]
    effect = _EFFECT_PHRASES[check_set.effect]
    group = _group(f"Set {check_set.name}", [*runs, effect], check_set.steps)
    return "\n".join([group, *_reports(triggers, check_set.name)])


def _group(title: str, notes: Sequence[str], steps: Sequence[VerificationStep]) -> str:
    """``steps``, or ``none``, under ``title`` and its ``notes``."""
    return f"{title}: {', '.join(notes)}\n" + (_step_lines(steps) or "none")


def _runs(triggers: Mapping[str, Trigger], checks: str) -> list[str]:
    """When each of ``triggers`` that runs ``checks`` fires, in order, in words."""
    return [describe_firing(trigger) for trigger in triggers.values() if trigger.checks == checks]


def _reports(triggers: Mapping[str, Trigger], name: str) -> list[str]:
    """The line of each of ``triggers`` reporting set ``name`` to a lens, in order, as in
    ``Report mutation-report: mutation → tests-reviewer when it fails``."""
    return [
        _report_line(trigger_name, trigger, name)
        for trigger_name, trigger in triggers.items()
        if _reports_on(trigger, name)
    ]


def _reports_on(trigger: Trigger, name: str) -> bool:
    """Whether ``trigger`` queues a role's task when a run of set ``name`` finishes."""
    return trigger.on == SET_FINISHED and bool(trigger.roles) and name in _values(trigger, "set")


def _report_line(trigger_name: str, trigger: Trigger, name: str) -> str:
    """``trigger``'s line, named ``trigger_name``, reporting set ``name`` to its roles, and when,
    and that it's off if it isn't enabled."""
    phrase = _REPORT_PHRASES.get(_values(trigger, "status"), "when it finishes")
    off = "" if trigger.enabled else " (off)"
    return f"Report {trigger_name}: {name} → {', '.join(trigger.roles)} {phrase}{off}"


def _values(trigger: Trigger, field: str) -> tuple[str, ...]:
    """The values ``trigger``'s ``when`` field ``field`` takes, if it has one."""
    value = trigger.when.get(field, ())
    return (value,) if isinstance(value, str) else value


def _step_lines(steps: Sequence[VerificationStep]) -> str:
    """Each of ``steps``, with its command, on a line of its own."""
    return "\n".join(f"- {step.name}: {shlex.join(step.command)}" for step in steps)


def _describe_setup(setup: Setup | None) -> list[str]:
    """``setup``'s command and the files that run it again, if there is one."""
    if setup is None:
        return []
    watched = f" (again when {', '.join(setup.watch)} changes)" if setup.watch else ""
    return [f"Setup: {shlex.join(setup.command)}{watched}"]


def describe_configured_checks(
    checks: ConfiguredChecks, machine: Machine = _UNKNOWN_MACHINE
) -> str:
    """The ``{checks}`` a user's trigger template uses. It lists what ``checks`` configure now
    (see :func:`describe_checks`), or says nothing is configured yet. When any of ``machine``
    is known, its line follows after a blank line."""
    return append_machine_line(_describe_configured(describe_checks(checks)), machine)


def _describe_configured(current: str) -> str:
    """The ``current`` checks under a line saying to build on them, or that nothing is
    configured, when there are none."""
    if not current:
        return "Nothing is configured yet."
    return "Configured now (build on these):\n\n" + current
