import shlex
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.machine import Machine, append_machine_line
from orbit.agent.domain.path_globs import matchable, unmatchable_glob
from orbit.agent.domain.template_variables import CHECKS
from orbit.agent.domain.triggers import (
    SET_FINISHED,
    Trigger,
    describe_firing,
)
from orbit.agent.domain.verification import (
    BackgroundSwitch,
    CheckSet,
    SetEffect,
    SetName,
    SetVisibility,
    VerificationStep,
    step_list,
)

CONFIG_PATH = ".orbit/config.toml"


class _Config(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class VerificationSet(_Config):
    holds_merges: bool = Field(
        default=False,
        description=(
            "Whether its failure holds merges until a fix lands; otherwise it only reports."
        ),
    )
    hidden: bool = Field(
        default=False,
        description=(
            "Whether its steps' output is kept from every agent, the panel, notices and events;"
            " Orbit shows only which step failed."
        ),
    )
    background: bool | None = Field(
        default=None,
        description=(
            "Whether the set runs as a background test while the project is in use: true on,"
            " false a background set that's off; left out, an ordinary set a trigger runs."
        ),
    )


class TestPathEntry(_Config):
    __test__: ClassVar[bool] = False

    paths: tuple[str, ...] = Field(description="Globs of the project's test files.")
    command: tuple[str, ...] = Field(
        description=(
            "The command its new test files are run with, their paths appended, from the"
            " repository's root."
        )
    )

    @field_validator("paths")
    @classmethod
    def _check_paths(cls, paths: tuple[str, ...]) -> tuple[str, ...]:
        if not paths:
            raise ValueError("give at least one glob of the project's test files")
        unmatchable = [glob for glob in paths if not matchable(glob)]
        if unmatchable:
            raise ValueError(unmatchable_glob(unmatchable[0]))
        return paths

    @field_validator("command")
    @classmethod
    def _check_command(cls, command: tuple[str, ...]) -> tuple[str, ...]:
        if not command or not command[0].strip():
            raise ValueError("give the program that runs the tests and its arguments")
        return command


class VerificationConfig(_Config):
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
    test_paths: tuple[TestPathEntry, ...] = Field(
        default=(),
        description=(
            "The project's test files and the command that runs some of them, for checking that"
            " a fix's new tests fail before it."
        ),
    )

    @property
    def task_checks(self) -> tuple[VerificationStep, ...]:
        return tuple(step for step in self.steps if step.set is None)

    @property
    def set_names(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(step.set for step in self.steps if step.set is not None))

    @property
    def check_sets(self) -> tuple[CheckSet, ...]:
        return tuple(
            CheckSet(
                name,
                tuple(step for step in self.steps if step.set == name),
                _effect(self.sets.get(name)),
                _choose_visibility(self.sets.get(name)),
                _choose_background(self.sets.get(name)),
            )
            for name in self.set_names
        )

    @property
    def background_set_names(self) -> tuple[str, ...]:
        return tuple(name for name, table in self.sets.items() if table.background is not None)

    @field_validator("steps")
    @classmethod
    def _complete_steps(cls, steps: tuple[VerificationStep, ...]) -> tuple[VerificationStep, ...]:
        return check_steps(steps)


def check_steps(steps: tuple[VerificationStep, ...]) -> tuple[VerificationStep, ...]:
    """Return ``steps``, or raise :class:`ValueError` naming, by number, the first that shares
    a name or lacks a command, a program or paths a git path can match."""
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
    unmatchable = [glob for glob in step.paths if not matchable(glob)]
    if unmatchable:
        raise ValueError(f"step {number} ({step.name}) paths: {unmatchable_glob(unmatchable[0])}")


class Setup(_Config):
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
    """Return ``paths``, or raise :class:`ValueError` naming the first that's empty, absolute
    or has a ``..`` part. The check is lexical, so a caller opening a path must still resolve
    symlinks."""
    for path in paths:
        if not path or path.startswith("/") or ".." in path.split("/"):
            raise ValueError(f"{path!r} isn't a relative path inside the project")
    return paths


def _effect(table: VerificationSet | None) -> SetEffect:
    return "holds_merges" if table is not None and table.holds_merges else "reports"


def _choose_visibility(table: VerificationSet | None) -> SetVisibility:
    return "hidden" if table is not None and table.hidden else "shown"


def _choose_background(table: VerificationSet | None) -> BackgroundSwitch:
    if table is None or table.background is None:
        return "none"
    return "on" if table.background else "off"


def check_sets(verification: VerificationConfig, kept: Collection[str] = ()) -> None:
    """Raise :class:`ConfigError` naming each table in ``verification.sets`` that no step is in
    and isn't among ``kept``, and each background set that's hidden or holds merges."""
    problems = [*_find_unused_tables(verification, kept), *_find_background_problems(verification)]
    if problems:
        raise ConfigError("\n".join(problems))


def _find_unused_tables(verification: VerificationConfig, kept: Collection[str]) -> list[str]:
    return [
        f'verification.sets.{name}: no step is in it; a step joins it with set = "{name}".'
        for name in verification.sets
        if name not in verification.set_names and name not in kept
    ]


def _find_background_problems(verification: VerificationConfig) -> list[str]:
    return [
        f"verification.sets.{name}.background: {why}"
        for name, table in verification.sets.items()
        for why in _word_background_refusals(table)
    ]


def _word_background_refusals(table: VerificationSet) -> list[str]:
    hidden = (
        ["a background set's findings are shown to reviewers and coders, so it can't be hidden."]
        if table.background is not None and table.hidden
        else []
    )
    holding = (
        ["a background set only reports, so it can't hold merges."]
        if table.background and table.holds_merges
        else []
    )
    return [*hidden, *holding]


def setup_step(setup: Setup) -> VerificationStep:
    return VerificationStep("setup", setup.command)


_UNKNOWN_MACHINE = Machine()


@dataclass(frozen=True)
class ConfiguredChecks:
    task_checks: tuple[VerificationStep, ...] = ()
    sets: tuple[CheckSet, ...] = ()
    setup: Setup | None = None
    triggers: Mapping[str, Trigger] = field(default_factory=dict)
    test_paths: tuple[TestPathEntry, ...] = ()
    skipped: tuple[str, ...] = ()


def is_keeping_checks(in_use: ConfiguredChecks, checks: ConfiguredChecks) -> bool:
    return bool(checks.skipped) and bool(in_use.task_checks) and not checks.task_checks


def find_new_warnings(in_use: ConfiguredChecks, checks: ConfiguredChecks) -> tuple[str, ...]:
    return tuple(warning for warning in checks.skipped if warning not in in_use.skipped)


def keep_checks(in_use: ConfiguredChecks, checks: ConfiguredChecks) -> ConfiguredChecks:
    return replace(in_use, skipped=(*in_use.skipped, *find_new_warnings(in_use, checks)))


CHECKS_KEPT_LINE = (
    f"{CONFIG_PATH} changed and now has no task checks, but Orbit skipped what it doesn't know,"
    " so it's still using the checks from before:"
)


def word_checks_kept(skipped: Sequence[str]) -> str:
    return "\n".join((CHECKS_KEPT_LINE, *skipped))


STEPS_REMOVED_NOTE = "Verification steps removed: tasks land unverified."


def word_steps_changed(steps: Sequence[VerificationStep]) -> str:
    if not steps:
        return STEPS_REMOVED_NOTE
    return f"Verification steps updated: {step_list([step.name for step in steps])}."


def word_unreadable(error: str) -> str:
    return (
        f"{CONFIG_PATH} changed but couldn't be read: {error}. Still using the checks from before."
    )


def word_unchecked(error: str) -> str:
    return f"Couldn't tell whether {CONFIG_PATH} changed, so the checks stay as they were: {error}"


_EFFECT_PHRASES: Mapping[SetEffect, str] = {"holds_merges": "holds merges", "reports": "reports"}

_REPORT_PHRASES: Mapping[tuple[str, ...], str] = {
    ("failed",): "when it fails",
    ("passed",): "when it passes",
}


def describe_checks(checks: ConfiguredChecks) -> str:
    steps, sets, triggers = checks.task_checks, checks.sets, checks.triggers
    groups = _describe_groups(steps, sets, triggers) if sets else _describe_steps(steps)
    return "\n\n".join([*groups, *_describe_setup(checks.setup)])


def _describe_steps(steps: Sequence[VerificationStep]) -> list[str]:
    return ["Steps:\n" + _step_lines(steps)] if steps else []


def _describe_groups(
    steps: Sequence[VerificationStep], sets: Sequence[CheckSet], triggers: Mapping[str, Trigger]
) -> list[str]:
    task_checks = _group("Task checks", ["every task"], steps)
    return [task_checks, *(_describe_set(check_set, triggers) for check_set in sets)]


def _describe_set(check_set: CheckSet, triggers: Mapping[str, Trigger]) -> str:
    runs = _describe_runs(check_set, triggers)
    effect = _EFFECT_PHRASES[check_set.effect]
    hidden = ["hidden"] if check_set.visibility == "hidden" else []
    group = _group(f"Set {check_set.name}", [*runs, effect, *hidden], check_set.steps)
    return "\n".join([group, *_reports(triggers, check_set.name)])


def _describe_runs(check_set: CheckSet, triggers: Mapping[str, Trigger]) -> list[str]:
    if check_set.background != "none":
        return [f"background {check_set.background}"]
    return _runs(triggers, check_set.name) or ["no trigger"]


def _group(title: str, notes: Sequence[str], steps: Sequence[VerificationStep]) -> str:
    return f"{title}: {', '.join(notes)}\n" + (_step_lines(steps) or "none")


def _runs(triggers: Mapping[str, Trigger], checks: str) -> list[str]:
    return [describe_firing(trigger) for trigger in triggers.values() if trigger.checks == checks]


def _reports(triggers: Mapping[str, Trigger], name: str) -> list[str]:
    return [
        _report_line(trigger_name, trigger, name)
        for trigger_name, trigger in triggers.items()
        if _reports_on(trigger, name)
    ]


def _reports_on(trigger: Trigger, name: str) -> bool:
    return trigger.on == SET_FINISHED and bool(trigger.roles) and name in _values(trigger, "set")


def _report_line(trigger_name: str, trigger: Trigger, name: str) -> str:
    phrase = _REPORT_PHRASES.get(_values(trigger, "status"), "when it finishes")
    off = "" if trigger.enabled else " (off)"
    return f"Report {trigger_name}: {name} → {', '.join(trigger.roles)} {phrase}{off}"


def _values(trigger: Trigger, field: str) -> tuple[str, ...]:
    value = trigger.when.get(field, ())
    return (value,) if isinstance(value, str) else value


def _step_lines(steps: Sequence[VerificationStep]) -> str:
    return "\n".join(f"- {step.name}: {shlex.join(step.command)}" for step in steps)


def _describe_setup(setup: Setup | None) -> list[str]:
    if setup is None:
        return []
    watched = f" (again when {', '.join(setup.watch)} changes)" if setup.watch else ""
    return [f"Setup: {shlex.join(setup.command)}{watched}"]


def describe_configured_checks(
    checks: ConfiguredChecks, machine: Machine = _UNKNOWN_MACHINE
) -> str:
    return append_machine_line(_describe_configured(describe_checks(checks)), machine)


def build_checks_values(checks: ConfiguredChecks, machine: Machine) -> dict[str, str]:
    """``{trigger}`` is left to the caller."""
    return {CHECKS: describe_configured_checks(checks, machine)}


def _describe_configured(current: str) -> str:
    if not current:
        return "Nothing is configured yet."
    return "Configured now (build on these):\n\n" + current
