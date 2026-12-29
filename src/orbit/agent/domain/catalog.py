from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.role_lanes import find_listed_lane
from orbit.agent.domain.roles import Role, disabled_roles, enabled_roles
from orbit.agent.domain.skills import SkillMapping
from orbit.agent.domain.triggers import Trigger, fires_by_hand, is_review_trigger
from orbit.protocol import (
    BUGS_REVIEWER,
    CODER,
    DRIFT_REVIEWER,
    EXPERIMENTER,
    FIT_REVIEWER,
    HABITAT_BUILDER,
    KNOWLEDGE_REVIEW,
    KNOWLEDGE_REVIEWER,
    KNOWLEDGE_SWEEP,
    LESSONS,
    LESSONS_WRITER,
    LOGIC_REVIEWER,
    NOT_CONFIGURED,
    OVERVIEW,
    OVERVIEW_WRITER,
    PERFORMANCE_REVIEWER,
    PLANNER,
    PROVER,
    REVIEWER,
    SCALING_REVIEWER,
    SECURITY_REVIEWER,
    STYLE_REVIEWER,
    SUPER_REVIEW,
    TESTS_REVIEWER,
    AgentEntry,
    BackgroundSetEntry,
    BackgroundSettings,
    Catalog,
    SessionStateChanged,
    SessionSummary,
    TriggerEntry,
    WorkspaceEntry,
    with_state,
)
from orbit.wording import join_in_words, noun

ROLE_LABELS = {
    PLANNER: "Planner",
    EXPERIMENTER: "Experimenter",
    CODER: "Coder",
    REVIEWER: "Reviewer",
    FIT_REVIEWER: "Fit reviewer",
    BUGS_REVIEWER: "Bugs reviewer",
    TESTS_REVIEWER: "Tests reviewer",
    LOGIC_REVIEWER: "Logic reviewer",
    SECURITY_REVIEWER: "Security reviewer",
    PERFORMANCE_REVIEWER: "Performance reviewer",
    STYLE_REVIEWER: "Style reviewer",
    DRIFT_REVIEWER: "Drift reviewer",
    SCALING_REVIEWER: "Scaling reviewer",
    KNOWLEDGE_REVIEWER: "Knowledge reviewer",
    PROVER: "Prover",
    LESSONS_WRITER: "Lessons writer",
    OVERVIEW_WRITER: "Overview writer",
    HABITAT_BUILDER: "Habitat builder",
}

TRIGGERS = (
    TriggerEntry(name=SUPER_REVIEW, label="Super review", manual=True),
    TriggerEntry(name=KNOWLEDGE_REVIEW, label="Knowledge review", manual=True),
    TriggerEntry(name=KNOWLEDGE_SWEEP, label="Knowledge sweep", manual=True),
    TriggerEntry(name=LESSONS, label="Lessons", manual=True),
    TriggerEntry(name=OVERVIEW, label="Update overview", manual=True),
)

TRIGGER_NAMES = tuple(trigger.name for trigger in TRIGGERS)

BUILT_INS = {trigger.name: trigger for trigger in TRIGGERS}

BUILT_IN_LABELS = {trigger.name: trigger.label for trigger in TRIGGERS}

NO_WORKSPACE_LABEL = "default"


@dataclass(frozen=True)
class ListedRole:
    """An enabled role as the catalog lists it, with ``lane`` the lane its work runs in."""

    name: str
    role: Role
    lane: str
    personal: bool
    usage_known: bool


def list_roles(
    roles: Mapping[str, Role], personal: Iterable[str], usage_unknown: Iterable[str] = ()
) -> tuple[ListedRole, ...]:
    """The enabled ones of a workspace's ``roles``, each in the lane it runs in among them all."""
    own, unknown = frozenset(personal), frozenset(usage_unknown)
    return tuple(
        ListedRole(name, role, find_listed_lane(roles, name), name in own, name not in unknown)
        for name, role in enabled_roles(roles).items()
    )


def agent_entry(listed: ListedRole, conversational: frozenset[str]) -> AgentEntry:
    role = listed.role
    return AgentEntry(
        name=listed.name,
        label=ROLE_LABELS.get(listed.name, listed.name),
        conversational=listed.name in conversational,
        lane=listed.lane,
        model=role.model,
        workspace_level=role.workspace_level,
        web=role.web,
        effort=role.effort,
        personal=listed.personal,
        runtime=role.runtime,
        usage_known=listed.usage_known,
        skills=tuple(role.skills),
    )


def agent_entries(
    roles: Mapping[str, Role],
    conversational: Iterable[str],
    personal: Iterable[str],
    usage_unknown: Iterable[str] = (),
) -> tuple[AgentEntry, ...]:
    talking = frozenset(conversational)
    return tuple(
        agent_entry(listed, talking) for listed in list_roles(roles, personal, usage_unknown)
    )


def mapped_skills(mappings: Iterable[SkillMapping]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(name for mapping in mappings for name in mapping.use))


def workspace_entry(
    workspace: tuple[str, str | None, str | None],
    sessions: tuple[SessionSummary, ...],
    *,
    read_only: bool = False,
    managed: bool = False,
    live: Iterable[SessionStateChanged] = (),
) -> WorkspaceEntry:
    """The catalog's entry for ``workspace``: its id, then the name and path of its directory,
    if it has one."""
    workspace_id, name, path = workspace
    label = name or NO_WORKSPACE_LABEL
    states = {state.session: state for state in live}
    shown = tuple(
        with_state(summary, states[summary.id]) if summary.id in states else summary
        for summary in sessions
    )
    return WorkspaceEntry(
        id=workspace_id,
        label=label,
        path=path,
        read_only=read_only,
        managed=managed,
        sessions=shown,
    )


def trigger_names(triggers: Mapping[str, Trigger], roles: Mapping[str, Role]) -> tuple[str, ...]:
    """The names of the triggers the user can fire: the built-in ones, then the workspace's own
    with ``manual = true``, in order."""
    enabled = enabled_roles(roles)
    own = (name for name, trigger in triggers.items() if trigger.manual)
    return tuple(
        name
        for name in dict.fromkeys((*TRIGGER_NAMES, *own))
        if name in triggers and fires_by_hand(triggers[name], enabled)
    )


def check_trigger_roles(
    triggers: Mapping[str, Trigger], roles: Mapping[str, Role], name: str
) -> None:
    """Raises :class:`Refused`, coded ``not_configured``, when the trigger ``name``, fired by
    hand, queues tasks only for disabled roles; an unknown trigger is left to be refused later."""
    trigger = triggers.get(name)
    if (
        trigger is None
        or not (name in TRIGGER_NAMES or trigger.manual)
        or is_review_trigger(name)
        or not _has_only_disabled_roles(trigger, roles)
    ):
        return
    raise Refused(NOT_CONFIGURED, word_disabled_roles(trigger.roles))


def _has_only_disabled_roles(trigger: Trigger, roles: Mapping[str, Role]) -> bool:
    disabled = disabled_roles(roles)
    queues = bool(trigger.roles) and all(role in disabled for role in trigger.roles)
    return trigger.enabled and queues


def word_disabled_roles(names: Sequence[str]) -> str:
    roles = join_in_words(names)
    return (
        f"The {roles} {noun(len(names), 'role')} {noun(len(names), 'is', 'are')} disabled in this"
        " project's config."
    )


def word_reviews_needed(name: str) -> str:
    label = BUILT_IN_LABELS[name]
    runs = label if label.endswith("s") else f"{label}s"
    return f"{runs} need reviews turned on, inside a git repository."


def trigger_entries(
    triggers: Mapping[str, Trigger], roles: Mapping[str, Role]
) -> tuple[TriggerEntry, ...]:
    """The catalog's entries for ``triggers``: those queuing a task for an enabled role, in
    order, then the rest the user can fire."""
    fireable = trigger_names(triggers, roles)
    listed = _listed_triggers(triggers, disabled_roles(roles))
    rest = (_find_unlisted_entry(name, triggers[name]) for name in fireable if name not in listed)
    return (
        *(_trigger_entry(name, trigger, name in fireable) for name, trigger in listed.items()),
        *rest,
    )


def _listed_triggers(
    triggers: Mapping[str, Trigger], disabled: Collection[str]
) -> dict[str, Trigger]:
    return {
        name: trigger
        for name, trigger in triggers.items()
        if trigger.enabled and any(role not in disabled for role in trigger.roles)
    }


def _find_unlisted_entry(name: str, trigger: Trigger) -> TriggerEntry:
    return BUILT_INS.get(name) or _trigger_entry(name, trigger, True)


def _trigger_entry(name: str, trigger: Trigger, manual: bool) -> TriggerEntry:
    label = BUILT_IN_LABELS.get(name) or trigger.label or name
    return TriggerEntry(name=name, label=label, manual=manual, tab=trigger.tab, roles=trigger.roles)


def catalog(
    workspaces: Sequence[WorkspaceEntry],
    roles: Iterable[ListedRole],
    triggers: Iterable[TriggerEntry],
    lanes: Iterable[str],
    conversational: Iterable[str],
) -> Catalog:
    """The catalog of the ``workspaces`` served; of the ``roles`` and ``triggers`` sharing a name,
    the first is kept."""
    named: dict[str, TriggerEntry] = {}
    for trigger in triggers:
        named.setdefault(trigger.name, trigger)
    talking = frozenset(conversational)
    first: dict[str, ListedRole] = {}
    for listed in roles:
        first.setdefault(listed.name, listed)
    return Catalog(
        workspaces=tuple(workspaces),
        agents=tuple(agent_entry(listed, talking) for listed in first.values()),
        triggers=tuple(named.values()),
        lanes=tuple(dict.fromkeys(lanes)),
    )


@dataclass(frozen=True)
class BackgroundView:
    """The background ``settings`` and each workspace's background set ``entries``, by id, as a
    catalog carries them."""

    settings: BackgroundSettings | None
    entries: Mapping[str, tuple[BackgroundSetEntry, ...]]


def find_shown_background(listed: Catalog) -> BackgroundView:
    entries = {entry.id: entry.background_sets for entry in listed.workspaces}
    return BackgroundView(listed.background, entries)


def has_background_changed(shown: BackgroundView, view: BackgroundView) -> bool:
    """Whether ``view`` differs from the ``shown`` one in its settings or in the entries of a
    workspace both list; a workspace served or no longer served has its own catalog."""
    return view.settings != shown.settings or any(
        shown.entries[workspace_id] != entries
        for workspace_id, entries in view.entries.items()
        if workspace_id in shown.entries
    )


def show_background(listed: Catalog, view: BackgroundView) -> Catalog:
    """The ``listed`` catalog with ``view``'s settings and, for each workspace both list,
    ``view``'s background sets; the rest as ``listed`` has them."""
    workspaces = tuple(
        entry.model_copy(update={"background_sets": view.entries[entry.id]})
        if entry.id in view.entries
        else entry
        for entry in listed.workspaces
    )
    return listed.model_copy(update={"workspaces": workspaces, "background": view.settings})
