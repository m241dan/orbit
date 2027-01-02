import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Final, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
)
from pydantic_core import PydanticCustomError

from orbit.agent.domain.code_changes import changes_code
from orbit.agent.domain.config_errors import (
    PROOF_CHECKS,
    TASK_CHECKS_RUN,
    ConfigError,
    removal_error,
    validation_problems,
)
from orbit.agent.domain.cron import cron_problem
from orbit.agent.domain.layers import DEFAULT, PACKAGE, Layer
from orbit.agent.domain.path_globs import (
    is_any_matched,
    matchable,
    sort_paths,
    unmatchable_glob,
)
from orbit.agent.domain.reviews import (
    KnowledgeReview,
    NamedWholeKind,
    OwnReview,
    ReviewField,
    ReviewJob,
    SuperReview,
    WholeKind,
    drop_diff,
    hold_diff,
)
from orbit.agent.domain.roles import check_plain
from orbit.agent.domain.template_variables import (
    ALL_CONCEPTS,
    BODY,
    CAP,
    CHANGED_FILES,
    CHECKS,
    COMMIT,
    CONCEPT_SAMPLE,
    CONCERNS,
    DIFF,
    FINDING,
    FINDINGS,
    KIND,
    LANDED_SINCE,
    LAST_COMMIT,
    LAST_RUN,
    LENS,
    MESSAGES,
    MISSING,
    OUTPUT,
    OWN_FINDINGS,
    QUEUED,
    SAMPLE,
    SET,
    SEVERITY,
    SINCE_COMMITS,
    SPEC,
    STATUS,
    TASK,
    TASK_SKILLS,
    TEST_CHANGES,
    TITLE,
    TOUCHED_CONCEPTS,
    TRIGGER,
)
from orbit.agent.domain.verification import (
    SCENARIO_SET,
    SetVisibility,
    VerificationStep,
    word_run_report,
)
from orbit.protocol import (
    KNOWLEDGE_REVIEW,
    KNOWLEDGE_SWEEP,
    LESSONS,
    OVERVIEW,
    SUPER_REVIEW,
    TASK_CHECKS,
    UNSETTLED_STATUSES,
    TaskState,
    extract_title,
    has_bundle,
    is_orbit_review,
)
from orbit.wording import join_capped, join_in_words, shorten_commit

EventName = Literal[
    "session_started",
    "task_landed",
    "task_finished",
    "commits",
    "manual",
    "reviews_finished",
    "findings_reported",
    "set_finished",
    "scenario_saved",
    "schedule",
]

GuardName = Literal[
    "review-rounds",
    "raised-finding",
    "suggestions-pending",
    "not-queued",
    "dedupe",
    "code-changed",
    "bundle-present",
    "checks-configured",
    "scenario-ready",
]

EVENT_NAMES: tuple[str, ...] = get_args(EventName)

GUARD_NAMES: tuple[str, ...] = get_args(GuardName)

COMMITS = "commits"

TASK_LANDED = "task_landed"
TASK_FINISHED = "task_finished"

REVIEWS_FINISHED = "reviews_finished"

FINDINGS_REPORTED: Final = "findings_reported"

SET_FINISHED: Final = "set_finished"

MANUAL: Final = "manual"

SCHEDULE: Final = "schedule"

SCENARIO_SAVED: Final = "scenario_saved"

SetStatus = Literal["passed", "failed"]

SET_STATUSES: tuple[str, ...] = get_args(SetStatus)

SESSION_STARTED = "session_started"

REMOVED_VALUES: Mapping[tuple[str, str], str] = {
    ("on", "startup_check_failed"): PROOF_CHECKS,
    ("checks", TASK_CHECKS): TASK_CHECKS_RUN,
    ("checks", "gate"): TASK_CHECKS_RUN,
}

VerificationState = Literal["configured", "missing"]

VERIFICATION_STATES: tuple[str, ...] = get_args(VerificationState)

REVIEW_ROUNDS = "review-rounds"

RAISED_FINDING = "raised-finding"

CODE_CHANGED = "code-changed"

BUNDLE_PRESENT = "bundle-present"

CHECKS_CONFIGURED: Final = "checks-configured"

SCENARIO_READY: Final = "scenario-ready"

CONCEPT_VARIABLES: Final = frozenset({TOUCHED_CONCEPTS, CONCEPT_SAMPLE, ALL_CONCEPTS})
OWN_VARIABLES: Final = frozenset({LAST_COMMIT, LAST_RUN})

REVIEW_FIELD = "review"

LandingReview = Literal["commit", "batch"]

LANDING_REVIEWS: tuple[str, ...] = get_args(LandingReview)

VARIABLE = re.compile(r"\{([a-z_]+)\}")

PARAGRAPH_BREAK = "\n\n"


@dataclass(frozen=True)
class Event:
    fields: tuple[str, ...]
    variables: tuple[str, ...]


EVENTS: Mapping[str, Event] = {
    SESSION_STARTED: Event(("verification",), (TRIGGER, CHECKS)),
    TASK_LANDED: Event(
        ("role", "origin", REVIEW_FIELD),
        (
            TRIGGER,
            COMMIT,
            TASK,
            TITLE,
            DIFF,
            MISSING,
            CONCERNS,
            CAP,
            QUEUED,
            LANDED_SINCE,
            OWN_FINDINGS,
            TEST_CHANGES,
            TASK_SKILLS,
        ),
    ),
    TASK_FINISHED: Event(("role", "origin", "status"), (TRIGGER,)),
    COMMITS: Event(
        ("role", "origin"),
        (
            TRIGGER,
            COMMIT,
            CAP,
            QUEUED,
            SINCE_COMMITS,
            CHANGED_FILES,
            LAST_COMMIT,
            LAST_RUN,
            SAMPLE,
            TOUCHED_CONCEPTS,
            CONCEPT_SAMPLE,
            ALL_CONCEPTS,
        ),
    ),
    MANUAL: Event((), (TRIGGER, CHECKS)),
    REVIEWS_FINISHED: Event(
        ("findings", "review"),
        (
            TRIGGER,
            TITLE,
            COMMIT,
            FINDINGS,
            CAP,
            QUEUED,
            LANDED_SINCE,
            MESSAGES,
        ),
    ),
    FINDINGS_REPORTED: Event(
        (REVIEW_FIELD,),
        (
            TRIGGER,
            FINDING,
            TITLE,
            BODY,
            LENS,
            SEVERITY,
            KIND,
            COMMIT,
            SPEC,
        ),
    ),
    SET_FINISHED: Event(("set", "status"), (TRIGGER, SET, STATUS, COMMIT, OUTPUT)),
    SCENARIO_SAVED: Event((), (TRIGGER,)),
    SCHEDULE: Event((), (TRIGGER,)),
}

ROLE_FIELD = "role"

WHEN_VALUES: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    SESSION_STARTED: {"verification": VERIFICATION_STATES},
    TASK_LANDED: {REVIEW_FIELD: LANDING_REVIEWS},
    REVIEWS_FINISHED: {"findings": ("some", "none"), REVIEW_FIELD: get_args(ReviewField)},
    FINDINGS_REPORTED: {REVIEW_FIELD: get_args(ReviewField)},
    SET_FINISHED: {"status": SET_STATUSES},
}

REMOVED_WHEN_VALUES: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    SESSION_STARTED: {"verification": ("off",)},
}


TriggerName = Annotated[str, check_plain("trigger_name", "a trigger's name")]


TabName = Annotated[str, check_plain("trigger_tab", "a tab")]

Place = Literal["next", "end"]

PLACES: Final = get_args(Place)


def _refuse_unknown_place(place: object) -> object:
    if place not in PLACES:
        raise PydanticCustomError("trigger_place", 'must be "next" or "end".')
    return place


class _Config(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Trigger(_Config):
    on: EventName = Field(
        description='The event it fires on, such as "task_landed", "commits" or "manual".'
    )
    role: str | tuple[str, ...] | None = Field(
        default=None,
        description="The role of the task it queues, or a list of roles, queuing one task each.",
    )
    checks: str | None = Field(
        default=None, description="Instead of a role, the checks it runs: a named set."
    )
    prompt: str | None = Field(
        default=None,
        description="The task's prompt: the text, or a Markdown file under .orbit/ it names.",
    )
    when: dict[str, str | tuple[str, ...]] = Field(
        default_factory=dict,
        description="The events it takes, by their fields, each a value or a list of values.",
    )
    guards: tuple[GuardName, ...] = Field(
        default=(),
        description=(
            'The guards that may hold it back, such as "review-rounds";'
            " docs/triggers/guards.md lists them."
        ),
    )
    every: int | None = Field(
        default=None,
        gt=0,
        description='With on = "commits", how many matching landings it fires after.',
    )
    manual: bool = Field(default=False, description="Whether you can fire it yourself.")
    label: str | None = Field(
        default=None, description="What it's called where you fire it; a manual trigger needs one."
    )
    draft: bool = Field(
        default=False, description="Whether its task is added as a draft, for you to accept."
    )
    enabled: bool = Field(default=True, description="Whether it fires at all.")
    tab: TabName | None = Field(
        default=None,
        description=(
            "The tab its agents share, a plain name; without one, their role's or their own."
        ),
    )
    place: Place = Field(
        default="end",
        description=(
            'Where the tasks its merge pass files go: "next", after the running task, or "end".'
        ),
    )
    paths: tuple[str, ...] | None = Field(
        default=None,
        description='With on = "task_landed", globs of the paths a commit must change to fire.',
    )
    cron: str | None = Field(
        default=None,
        description='With on = "schedule", when it fires: five cron fields, in local time.',
    )

    @field_validator("on", mode="before")
    @classmethod
    def _known_event(cls, on: object) -> object:
        return _refuse_unknown_event(on)

    @field_validator("place", mode="before")
    @classmethod
    def _known_place(cls, place: object) -> object:
        return _refuse_unknown_place(place)

    @field_validator("guards", mode="before")
    @classmethod
    def _known_guards(cls, guards: object) -> object:
        unknown = [guard for guard in _strings(guards) if guard not in GUARD_NAMES]
        if unknown:
            raise PydanticCustomError(
                "trigger_guard",
                f"{unknown[0]} isn't a guard; the guards are {', '.join(GUARD_NAMES)}.",
            )
        return guards

    @property
    def roles(self) -> tuple[str, ...]:
        if self.role is None:
            return ()
        return (self.role,) if isinstance(self.role, str) else self.role


def _refuse_unknown_event(on: object) -> object:
    if isinstance(on, str) and on not in EVENT_NAMES:
        raise PydanticCustomError(
            "trigger_event", f"{on} isn't an event; the events are {', '.join(EVENT_NAMES)}."
        )
    return on


def refuse_removed_values(triggers: object) -> None:
    """Raises :class:`ConfigError` naming each value of :data:`REMOVED_VALUES` a trigger of
    ``triggers`` sets."""
    removed = [
        removal_error(f'triggers.{name}.{key} = "{value}"', REMOVED_VALUES[key, value])
        for name, key, value in _list_values(triggers)
        if (key, value) in REMOVED_VALUES
    ]
    if removed:
        raise ConfigError("\n".join(removed))


def _list_values(triggers: object) -> list[tuple[str, str, str]]:
    tables = triggers.items() if isinstance(triggers, dict) else ()
    return [
        (str(name), str(key), value)
        for name, table in tables
        if isinstance(table, dict)
        for key, value in table.items()
        if isinstance(value, str)
    ]


def _strings(value: object) -> list[str]:
    items = value if isinstance(value, list | tuple) else ()
    return [item for item in items if isinstance(item, str)]


class _BuiltInTriggers(_Config):
    triggers: dict[TriggerName, Trigger]


def load_built_in_triggers(data: dict[str, Any]) -> dict[str, Trigger]:
    """Raises :class:`ConfigError`, naming the trigger and field, if a trigger is invalid."""
    try:
        return _BuiltInTriggers.model_validate(data).triggers
    except ValidationError as exc:
        raise ConfigError(validation_problems(exc)) from None


@dataclass(frozen=True)
class MergedTriggers:
    tables: Any
    layers: dict[str, dict[str, Layer]]


def merge_triggers(package: Mapping[str, Trigger], project: Layer, given: object) -> MergedTriggers:
    """Each field is the project's value if it sets it, else the package's, else the default;
    ``given`` that isn't a table is kept as it is, for validation to refuse."""
    if not isinstance(given, dict):
        return MergedTriggers(given, {})
    merged = {
        name: _merged(package.get(name), project, given.get(name, {}))
        for name in _merged_names(package, given)
    }
    return MergedTriggers(
        {name: table for name, (table, _) in merged.items()},
        {name: layers for name, (_, layers) in merged.items()},
    )


def _merged_names(package: Mapping[str, Trigger], given: Mapping[str, object]) -> list[str]:
    return [*package, *(name for name in given if name not in package)]


def _merged(
    shipped: Trigger | None, project: Layer, given: object
) -> tuple[object, dict[str, Layer]]:
    if not isinstance(given, dict):
        return given, {}
    package = () if shipped is None else shipped.model_fields_set
    layers = dict.fromkeys(Trigger.model_fields, DEFAULT) | dict.fromkeys(package, PACKAGE)
    return _merged_fields(shipped, given), layers | dict.fromkeys(given, project)


def _merged_fields(shipped: Trigger | None, given: dict[str, Any]) -> dict[str, Any]:
    return ({} if shipped is None else shipped.model_dump()) | given


def check_triggers(
    triggers: Mapping[str, Trigger],
    roles: Collection[str],
    sets: Collection[str] = (),
    background: Collection[str] = (),
) -> None:
    """Raises :class:`ConfigError` naming each problem of each of ``triggers``, on a line of its
    own, at ``triggers.<name>.<field>``; ``background`` names the sets no trigger may run."""
    targets = _Targets(roles, sets, background)
    problems = [
        problem
        for name, trigger in triggers.items()
        for problem in (
            *(removal_error(f"triggers.{name}.{key}") for key in _removed_keys(trigger)),
            *(
                f"triggers.{name}.{field}: {why}"
                for field, why in _problems(name, trigger, targets)
            ),
        )
    ]
    if problems:
        raise ConfigError("\n".join(problems))


def _removed_keys(trigger: Trigger) -> list[str]:
    removed = REMOVED_WHEN_VALUES.get(trigger.on, {})
    return [
        f'when.{field} = "{value}"'
        for field, wanted in trigger.when.items()
        for value in _values(wanted)
        if value in removed.get(field, ())
    ]


@dataclass(frozen=True)
class _Targets:
    roles: Collection[str]
    sets: Collection[str]
    background: Collection[str]


def _problems(name: str, trigger: Trigger, targets: _Targets) -> list[tuple[str, str]]:
    return [
        *_target_problems(trigger, targets),
        *_prompt_problems(name, trigger),
        *_when_problems(trigger, targets.roles),
        *_guard_problems(trigger),
        *_raised_problems(trigger),
        *_every_problems(trigger),
        *_paths_problems(trigger),
        *_cron_problems(trigger),
        *_label_problems(trigger),
    ]


def _target_problems(trigger: Trigger, targets: _Targets) -> list[tuple[str, str]]:
    if trigger.role is None:
        return _checks_problems(trigger.checks, targets)
    if trigger.checks is not None:
        return [("checks", "a trigger has a role or checks, not both.")]
    if not trigger.roles:
        return [("role", "a list of roles names at least one.")]
    return _role_list_problems(Counter(trigger.roles), targets.roles)


def _role_list_problems(listed: Counter[str], roles: Collection[str]) -> list[tuple[str, str]]:
    unknown = [("role", _not_a_role(role, roles)) for role in listed if role not in roles]
    repeated = [
        ("role", f"{role} is listed {_how_often(count)}.")
        for role, count in listed.items()
        if count > 1
    ]
    return unknown + repeated


def _how_often(count: int) -> str:
    return "twice" if count == 2 else f"{count} times"


def _checks_problems(checks: str | None, targets: _Targets) -> list[tuple[str, str]]:
    if checks is None:
        return [("role", "a trigger needs a role, or checks naming a set.")]
    if checks in targets.background:
        return [("checks", f"{checks} is a background set, which runs without a trigger.")]
    sets = targets.sets
    if checks in sets or checks == SCENARIO_SET:
        return []
    known = f"the sets are {', '.join(sets)}" if sets else "no step is in a set"
    return [("checks", f"{checks} isn't a set a step is in; {known}.")]


def _not_a_role(name: str, roles: Collection[str]) -> str:
    return f"{name} isn't a role; the roles are {', '.join(roles)}."


def _prompt_problems(name: str, trigger: Trigger) -> list[tuple[str, str]]:
    if trigger.prompt is None:
        return [] if trigger.role is None else [("prompt", "a trigger with a role needs a prompt.")]
    if trigger.checks is not None and trigger.role is None:
        return [("prompt", "checks queues no task, so it takes no prompt.")]
    return _variable_problems(name, trigger, trigger.prompt)


def _variable_problems(name: str, trigger: Trigger, prompt: str) -> list[tuple[str, str]]:
    events = (trigger.on, find_hand_event(name, trigger) or trigger.on)
    shared = _find_shared_variables(*events)
    return [
        ("prompt", _explain_missing_variable(variable, name, events, shared))
        for variable in find_template_variables(prompt)
        if variable not in shared
    ]


def _find_shared_variables(on: str, hand: str) -> tuple[str, ...]:
    return tuple(
        variable for variable in EVENTS[on].variables if variable in EVENTS[hand].variables
    )


def _explain_missing_variable(
    variable: str, name: str, events: tuple[str, str], shared: Sequence[str]
) -> str:
    on, hand = events
    given = EVENTS[on].variables
    if variable not in given:
        return f"{{{variable}}} isn't a variable of {on}; its variables are {_list_braced(given)}."
    return (
        f"{{{variable}}} isn't a variable of {hand}, the event {name} fires with by hand; the"
        f" variables both {on} and {hand} give are {_list_braced(shared)}."
    )


def _list_braced(variables: Sequence[str]) -> str:
    return ", ".join(f"{{{variable}}}" for variable in variables)


def _when_problems(trigger: Trigger, roles: Collection[str]) -> list[tuple[str, str]]:
    fields = EVENTS[trigger.on].fields
    theirs = f"its fields are {', '.join(fields)}" if fields else "it has none"
    fixed = WHEN_VALUES.get(trigger.on, {})
    return [
        ("when", why)
        for field, wanted in trigger.when.items()
        for why in (
            _value_problems(field, _kept_values(trigger.on, field, wanted), roles, fixed)
            if field in fields
            else [f"{field} isn't a field of {trigger.on}; {theirs}."]
        )
    ]


def _kept_values(on: str, field: str, wanted: str | tuple[str, ...]) -> tuple[str, ...]:
    removed = REMOVED_WHEN_VALUES.get(on, {}).get(field, ())
    return tuple(value for value in _values(wanted) if value not in removed)


def _value_problems(
    field: str,
    values: Sequence[str],
    roles: Collection[str],
    fixed: Mapping[str, tuple[str, ...]],
) -> list[str]:
    if field == ROLE_FIELD:
        return [_not_a_role(value, roles) for value in values if value not in roles]
    known = fixed.get(field)
    return [] if known is None else _not_values(field, values, known)


def _not_values(field: str, values: Sequence[str], known: Sequence[str]) -> list[str]:
    return [
        f"{value} isn't a value of {field}; its values are {', '.join(known)}."
        for value in values
        if value not in known
    ]


GUARD_EVENTS: Mapping[str, tuple[str, ...]] = {
    REVIEW_ROUNDS: (TASK_LANDED,),
    CODE_CHANGED: (TASK_LANDED,),
    BUNDLE_PRESENT: (COMMITS,),
    SCENARIO_READY: (TASK_LANDED, SCENARIO_SAVED),
}


def _guard_problems(trigger: Trigger) -> list[tuple[str, str]]:
    return [
        ("guards", f"{guard} needs on = {_word_events(events)}.")
        for guard, events in GUARD_EVENTS.items()
        if guard in trigger.guards and trigger.on not in events
    ]


def _word_events(events: Sequence[str]) -> str:
    return join_in_words([f'"{event}"' for event in events], conjunction="or")


_NEEDS_ROUNDS = f'{RAISED_FINDING} needs {REVIEW_ROUNDS} and on = "{TASK_LANDED}".'
_NEEDS_ROLE = f"{RAISED_FINDING} needs a role; a trigger running a set has none."


def _raised_problems(trigger: Trigger) -> list[tuple[str, str]]:
    if RAISED_FINDING not in trigger.guards:
        return []
    rounds = [] if _hears_batches(trigger) else [_NEEDS_ROUNDS]
    role = [_NEEDS_ROLE] if trigger.role is None and trigger.checks is not None else []
    return [("guards", why) for why in (*rounds, *role)]


def _hears_batches(trigger: Trigger) -> bool:
    return trigger.on == TASK_LANDED and REVIEW_ROUNDS in trigger.guards


def _every_problems(trigger: Trigger) -> list[tuple[str, str]]:
    if trigger.every is None or trigger.on == COMMITS:
        return []
    return [("every", f'every = {trigger.every} needs on = "{COMMITS}".')]


def _paths_problems(trigger: Trigger) -> list[tuple[str, str]]:
    if trigger.paths is None:
        return []
    event = [] if trigger.on == TASK_LANDED else [("paths", f'paths needs on = "{TASK_LANDED}".')]
    empty = [] if trigger.paths else [("paths", "a list of paths names at least one glob.")]
    unmatchable = [
        ("paths", unmatchable_glob(glob)) for glob in trigger.paths if not matchable(glob)
    ]
    return [*event, *empty, *unmatchable]


def _cron_problems(trigger: Trigger) -> list[tuple[str, str]]:
    if trigger.cron is None:
        return [("cron", "a schedule trigger needs cron.")] if trigger.on == SCHEDULE else []
    if trigger.on != SCHEDULE:
        return [("cron", f'cron needs on = "{SCHEDULE}".')]
    problem = cron_problem(trigger.cron)
    return [] if problem is None else [("cron", f'cron = "{trigger.cron}" {problem}')]


def scheduled_crons(triggers: Mapping[str, Trigger]) -> dict[str, str]:
    return {
        name: trigger.cron
        for name, trigger in triggers.items()
        if trigger.enabled and trigger.on == SCHEDULE and trigger.cron is not None
    }


def _label_problems(trigger: Trigger) -> list[tuple[str, str]]:
    return (
        [("label", "manual = true needs a label.")] if trigger.manual and not trigger.label else []
    )


def note_unrun_sets(
    triggers: Mapping[str, Trigger], sets: Iterable[str], background: Collection[str]
) -> tuple[str, ...]:
    run = {trigger.checks for trigger in triggers.values() if trigger.enabled}
    return tuple(
        f"The set {name} has no trigger, so it never runs."
        for name in sets
        if name not in run and name not in background
    )


FIRING_PHRASES: Mapping[str, str] = {
    SESSION_STARTED: "when orbit opens",
    TASK_LANDED: "when a task lands",
    TASK_FINISHED: "when a task finishes",
    MANUAL: "by hand",
    REVIEWS_FINISHED: "when a review's lenses have finished",
    FINDINGS_REPORTED: "for each finding a review's lenses reported",
    SET_FINISHED: "when a set finishes",
    SCHEDULE: "on schedule",
}


def describe_firing(trigger: Trigger) -> str:
    when = _describe_event(trigger)
    if trigger.manual and trigger.on != MANUAL:
        when += " or by hand"
    return when if trigger.enabled else f"{when} (off)"


def _describe_event(trigger: Trigger) -> str:
    if trigger.on == SCHEDULE:
        return f"{FIRING_PHRASES[SCHEDULE]} {trigger.cron}"
    if trigger.on != COMMITS:
        return FIRING_PHRASES[trigger.on]
    every = trigger.every or 1
    return "every commit" if every == 1 else f"every {every} commits"


def find_template_variables(template: str) -> tuple[str, ...]:
    """The variables ``template`` uses, each once, in the order they first appear."""
    return tuple(dict.fromkeys(VARIABLE.findall(template)))


def render_template(template: str, values: Mapping[str, str]) -> str:
    """``template`` with each variable replaced by its value among ``values``, dropping any
    paragraph left blank; values aren't rendered themselves."""
    paragraphs = (
        VARIABLE.sub(lambda found: values[found[1]], paragraph)
        for paragraph in template.split(PARAGRAPH_BREAK)
    )
    return PARAGRAPH_BREAK.join(paragraph for paragraph in paragraphs if paragraph.strip())


def render_held_prompt(template: str, values: Mapping[str, str]) -> str:
    return render_template(template, hold_diff(drop_diff(values)))


@dataclass(frozen=True)
class TriggerEvent:
    name: str
    fields: Mapping[str, str]
    cause: TaskState | None = None
    commits: tuple[str, ...] = ()


def listening(
    triggers: Mapping[str, Trigger],
    event: TriggerEvent,
    roles: Collection[str],
    review: ReviewJob | None,
    raised: Collection[str] = (),
) -> list[tuple[str, Trigger]]:
    """The ``triggers`` that may fire on ``event``, by name, in their order; of the guards,
    only ``review-rounds`` and ``raised-finding`` are decided here."""
    return [
        (name, trigger)
        for name, trigger in triggers.items()
        if _hears(name, trigger, event, roles)
        and (review is not None or REVIEW_ROUNDS not in trigger.guards)
        and _raised_in(trigger, event, raised)
    ]


def _raised_in(trigger: Trigger, event: TriggerEvent, raised: Collection[str]) -> bool:
    return not _narrowed(trigger, event) or _queues_for(trigger, raised)


def _narrowed(trigger: Trigger, event: TriggerEvent | None) -> bool:
    batch = (
        event is not None
        and event.name == TASK_LANDED
        and event.fields.get(REVIEW_FIELD) == "batch"
    )
    return batch and RAISED_FINDING in trigger.guards


def needs_paths(found: Iterable[tuple[str, Trigger]]) -> bool:
    return any(reads_paths(trigger) for _, trigger in found)


def reads_paths(trigger: Trigger) -> bool:
    return trigger.paths is not None or _code_guarded(trigger)


def _code_guarded(trigger: Trigger) -> bool:
    return trigger.paths is None and CODE_CHANGED in trigger.guards


@dataclass(frozen=True)
class Sifted:
    fire: list[tuple[str, Trigger]]
    held: list[tuple[str, Trigger]]


def sift_changes(
    found: Sequence[tuple[str, Trigger]], changed: Collection[str], mapped_paths: Sequence[str]
) -> Sifted:
    within = within_paths(found, changed)
    held = (
        []
        if changes_code(changed, mapped_paths)
        else [(name, trigger) for name, trigger in within if _code_guarded(trigger)]
    )
    return Sifted(fire=[heard for heard in within if heard not in held], held=held)


def note_skipped_reviews(
    held: Sequence[tuple[str, Trigger]],
    prompts: Sequence[str],
    roles: Collection[str],
    event: TriggerEvent | None = None,
    raised: Collection[str] = (),
) -> str | None:
    lenses = tuple(
        dict.fromkeys(
            role.removesuffix(LENS_SUFFIX)
            for _, trigger in held
            for role in firing_roles(trigger, roles, event, raised)
        )
    )
    if not lenses or not prompts:
        return None
    titles = join_capped([f'"{extract_title(prompt)}"' for prompt in prompts], 1)
    return f"Skipped the {join_in_words(lenses)} reviews of {titles}: it changed no code."


LENS_SUFFIX = "-reviewer"


def within_paths(
    found: Sequence[tuple[str, Trigger]], changed: Collection[str]
) -> list[tuple[str, Trigger]]:
    paths = sort_paths(changed)
    return [
        (name, trigger)
        for name, trigger in found
        if trigger.paths is None or is_any_matched(trigger.paths, paths)
    ]


def needs_bundle(found: Iterable[tuple[str, Trigger]]) -> bool:
    return any(BUNDLE_PRESENT in trigger.guards for _, trigger in found)


def sift_bundle(found: Sequence[tuple[str, Trigger]], tracked: Collection[str]) -> Sifted:
    bundled = has_bundle(tracked)
    held = [
        (name, trigger)
        for name, trigger in found
        if not bundled and BUNDLE_PRESENT in trigger.guards
    ]
    return Sifted(fire=[heard for heard in found if heard not in held], held=held)


def keep_due(counts: Mapping[str, int], held: Iterable[tuple[str, Trigger]]) -> dict[str, int]:
    return {**counts, **{name: trigger.every or 1 for name, trigger in held}}


def classify_whole_review(name: str, variables: Collection[str]) -> WholeKind:
    """The kind of whole-codebase review the ``commits`` trigger ``name`` makes, whose template
    names ``variables``: a knowledge review if it names a concept variable, else a review of its
    own if it names ``{last_commit}`` or ``{last_run}``, else a part of the super review."""
    if CONCEPT_VARIABLES & set(variables):
        return KnowledgeReview()
    return OwnReview(name) if OWN_VARIABLES & set(variables) else SuperReview()


@dataclass(frozen=True)
class SplitWholes:
    supers: list[tuple[str, Trigger]]
    named: list[tuple[tuple[str, Trigger], NamedWholeKind]]


def split_wholes(found: Iterable[tuple[str, Trigger]]) -> SplitWholes:
    kinds = [(heard, classify_whole_review(heard[0], _variables(heard[1]))) for heard in found]
    return SplitWholes(
        supers=[heard for heard, kind in kinds if isinstance(kind, SuperReview)],
        named=[(heard, kind) for heard, kind in kinds if not isinstance(kind, SuperReview)],
    )


def samples_concepts(trigger: Trigger) -> bool:
    return CONCEPT_SAMPLE in _variables(trigger)


def _variables(trigger: Trigger) -> tuple[str, ...]:
    return () if trigger.prompt is None else find_template_variables(trigger.prompt)


def firing_roles(
    trigger: Trigger,
    roles: Collection[str],
    event: TriggerEvent | None = None,
    raised: Collection[str] = (),
) -> tuple[str, ...]:
    narrowed = _narrowed(trigger, event)
    return tuple(
        role for role in trigger.roles if role in roles and (not narrowed or role in raised)
    )


def narrow_to_raised(
    triggers: Mapping[str, Trigger], raised: Collection[str]
) -> dict[str, Trigger]:
    """The ``triggers`` that queue a task for one of ``raised``, by name, in their order, each
    queuing for those alone, whatever its guards."""
    return {
        name: trigger.model_copy(update={"role": tuple(r for r in trigger.roles if r in raised)})
        for name, trigger in triggers.items()
        if _queues_for(trigger, raised)
    }


type ReviewMoment = Literal["booked", "landed"]


def keep_firing_at(triggers: Mapping[str, Trigger], moment: ReviewMoment) -> dict[str, Trigger]:
    """The ``triggers`` that fire at ``moment``, by name, in their order: as a review is booked,
    such as held work's as it's committed waiting or a batch's, those ``review-rounds`` guards;
    as work whose review was booked lands, every other."""
    booked = moment == "booked"
    return {
        name: trigger
        for name, trigger in triggers.items()
        if (REVIEW_ROUNDS in trigger.guards) == booked
    }


def can_queue_reviews(triggers: Mapping[str, Trigger], roles: Collection[str]) -> bool:
    return any(
        trigger.enabled and REVIEW_ROUNDS in trigger.guards and _acts(trigger, roles)
        for trigger in triggers.values()
    )


def _hears(name: str, trigger: Trigger, event: TriggerEvent, roles: Collection[str]) -> bool:
    return (
        trigger.enabled
        and trigger.on == event.name
        and _acts(trigger, roles)
        and takes(trigger.when, event.fields)
        and (event.cause is None or event.cause.origin != name)
    )


def takes(when: Mapping[str, str | tuple[str, ...]], fields: Mapping[str, str]) -> bool:
    return all(
        field in fields and fields[field] in _values(wanted) for field, wanted in when.items()
    )


def _acts(trigger: Trigger, roles: Collection[str]) -> bool:
    return trigger.checks is not None or _queues_for(trigger, roles)


def _queues_for(trigger: Trigger, roles: Collection[str]) -> bool:
    return any(role in roles for role in trigger.roles)


def _values(wanted: str | tuple[str, ...]) -> tuple[str, ...]:
    return (wanted,) if isinstance(wanted, str) else wanted


def is_held_for_checks(trigger: Trigger, verification: VerificationState) -> bool:
    return CHECKS_CONFIGURED in trigger.guards and verification == "missing"


def drop_held_for_checks(
    triggers: Mapping[str, Trigger], verification: VerificationState
) -> dict[str, Trigger]:
    """The ``triggers`` that ``checks-configured`` doesn't hold back, by name, in their order."""
    return {
        name: trigger
        for name, trigger in triggers.items()
        if not is_held_for_checks(trigger, verification)
    }


def is_held_for_scenarios(trigger: Trigger, ready_count: int) -> bool:
    return SCENARIO_READY in trigger.guards and ready_count == 0


def drop_unready(triggers: Mapping[str, Trigger], ready_count: int) -> dict[str, Trigger]:
    """The ``triggers`` that ``scenario-ready`` doesn't hold back with ``ready_count`` scenarios
    ready to run, by name, in their order."""
    return {
        name: trigger
        for name, trigger in triggers.items()
        if not is_held_for_scenarios(trigger, ready_count)
    }


def held_back(trigger: Trigger, prompt: str | None, tasks: Sequence[TaskState]) -> bool:
    """Only those of ``tasks`` yet to settle count, so a caller may pass just those; without a
    ``prompt``, ``dedupe`` holds nothing back."""
    unsettled = [state for state in tasks if state.status in UNSETTLED_STATUSES]
    return any(_holds(guard, trigger, prompt, unsettled) for guard in trigger.guards)


def _holds(
    guard: GuardName, trigger: Trigger, prompt: str | None, waiting: Sequence[TaskState]
) -> bool:
    match guard:
        case "not-queued":
            return _queued(trigger.roles, waiting)
        case "dedupe":
            return prompt is not None and _repeats(prompt, waiting)
        case "suggestions-pending":
            return _reviews_queued(waiting)
        case _:
            return False


def _queued(roles: Collection[str], waiting: Sequence[TaskState]) -> bool:
    return any(state.task.role in roles for state in waiting)


def _reviews_queued(waiting: Sequence[TaskState]) -> bool:
    return any(is_review_task(state) for state in waiting)


def is_review_task(state: TaskState) -> bool:
    """Whether ``state`` is a review's task, one ``suggestions-pending`` waits for."""
    return state.batch is not None or is_orbit_review(state)


def _repeats(prompt: str, waiting: Sequence[TaskState]) -> bool:
    return any(extract_title(state.task.prompt) == extract_title(prompt) for state in waiting)


@dataclass(frozen=True)
class Counted:
    counts: Mapping[str, int]
    fires: list[tuple[str, Trigger]]


def count_landing(
    triggers: Mapping[str, Trigger],
    event: TriggerEvent,
    roles: Collection[str],
    counts: Mapping[str, int],
    tasks: Sequence[TaskState],
) -> Counted:
    heard = listening(triggers, event, roles, None)
    raised = {**counts, **{name: counts.get(name, 0) + 1 for name, _ in heard}}
    fires = [
        (name, trigger)
        for name, trigger in heard
        if _due(trigger, raised[name]) and not held_back(trigger, None, tasks)
    ]
    return Counted(restart_counts(raised, (name for name, _ in fires)), fires)


def _due(trigger: Trigger, count: int) -> bool:
    return count >= (trigger.every or 1)


def restart_counts(counts: Mapping[str, int], fired: Iterable[str]) -> dict[str, int]:
    return {**counts, **dict.fromkeys(fired, 0)}


def fires_by_hand(trigger: Trigger, roles: Collection[str]) -> bool:
    return trigger.enabled and _acts(trigger, roles)


REVIEW_TRIGGERS: Final = frozenset({SUPER_REVIEW, KNOWLEDGE_REVIEW, KNOWLEDGE_SWEEP, LESSONS})


def is_review_trigger(name: str) -> bool:
    return name in REVIEW_TRIGGERS


def find_hand_event(name: str, trigger: Trigger) -> str | None:
    if is_review_trigger(name):
        return COMMITS
    return MANUAL if name == OVERVIEW or trigger.manual else None


def trigger_tab(triggers: Mapping[str, Trigger], origin: str, role: str) -> str | None:
    trigger = triggers.get(origin)
    return None if trigger is None or role not in trigger.roles else trigger.tab


def trigger_place(triggers: Mapping[str, Trigger], origin: str) -> Place:
    trigger = triggers.get(origin)
    return "end" if trigger is None else trigger.place


@dataclass(frozen=True)
class SetOutcome:
    """``failed`` names the failing step and its output; ``report``, a background set's new
    findings as worded, fails the run too and is its output as it is."""

    name: str
    commit: str
    failed: tuple[str, str] | None = None
    visibility: SetVisibility = "shown"
    report: str | None = None

    @property
    def status(self) -> SetStatus:
        return "passed" if self.failed is None and self.report is None else "failed"


def set_finished_event(outcome: SetOutcome) -> TriggerEvent:
    return TriggerEvent(SET_FINISHED, {"set": outcome.name, "status": outcome.status})


def set_finished_values(outcome: SetOutcome) -> dict[str, str]:
    """``{output}`` is ``outcome``'s report as it is when it has one; ``{trigger}`` is left to
    the caller."""
    return {
        SET: outcome.name,
        STATUS: outcome.status,
        COMMIT: shorten_commit(outcome.commit),
        OUTPUT: _word_set_output(outcome),
    }


def _word_set_output(outcome: SetOutcome) -> str:
    if outcome.report is not None:
        return outcome.report
    failed = outcome.failed
    return "" if failed is None else word_run_report(outcome.visibility, *failed)


def verification_state(steps: Sequence[VerificationStep]) -> VerificationState:
    return "configured" if steps else "missing"
