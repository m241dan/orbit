"""The session's settings and the pickers that change them."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Protocol, get_args

from rich.text import Text

from orbit.protocol import PLANNER, AgentEntry, Effort, PlannerDepth, Settings, WorkspaceLevel
from orbit.tui.view.common import model_label

MODEL_TITLE = "Model"
TOOL_ACCESS_TITLE = "Tool access"
EFFORT_TITLE = "Effort"
ROLE_TITLE = "Role"
DEPTH_TITLE = "Depth"
EFFORT_OPTIONS: tuple[Effort | None, ...] = (None, *get_args(Effort))
"""The efforts a picker offers, none (unset) first."""
UNSET_EFFORT = "unset"
UNOFFERED_DEPTHS: frozenset[PlannerDepth] = frozenset({"autonomous"})
"""The depths the depth picker leaves out: ``autonomous`` is for orbit's own headless runs."""
DEPTH_OPTIONS: tuple[PlannerDepth | None, ...] = (
    None,
    *(depth for depth in get_args(PlannerDepth) if depth not in UNOFFERED_DEPTHS),
)
"""The depths the depth picker offers, none (the default) first."""
DEFAULT_DEPTH_LABEL = "default"
"""The word the depth picker shows for none picked, before the depth that gives."""
LEVEL_OPTIONS: tuple[WorkspaceLevel, ...] = get_args(WorkspaceLevel)
"""The workspace levels the tool access picker offers, in order."""
LEVEL_DESCRIPTIONS: dict[WorkspaceLevel, str] = {
    "none": "none: orbit's tools only",
    "read": "read: read and search the workspace",
    "write": "write: also edit files, but run no commands",
    "shell": "shell: also run commands",
}
WEB_LABEL = " + web"
"""What follows a workspace level shown with web access."""


NO_MODEL_IDS: Mapping[str, str] = MappingProxyType({})
"""No model choice's id."""

MODEL_ID_STYLE = "dim"
"""How the id a model choice resolves to shows beside it."""


def model_options(
    choices: Sequence[str], ids: Mapping[str, str] = NO_MODEL_IDS
) -> tuple[tuple[str | None, ...], list[str | Text]]:
    """The models a picker offers, the default (None) first, and their labels, each of
    ``choices`` with the id ``ids`` say it resolves to (see :func:`model_choice_label`)."""
    labels = [model_choice_label(choice, ids.get(choice)) for choice in choices]
    return (None, *choices), ["default", *labels]


def model_choice_label(alias: str, model_id: str | None) -> str | Text:
    """How the model picker shows ``alias``: with ``model_id``, the id it resolves to, muted
    beside it, as in ``fast  claude-haiku-5-5``; just the alias if that's the id, or the id
    isn't known."""
    if model_id is None or model_id == alias:
        return alias
    return Text.assemble(alias, (f"  {model_id}", MODEL_ID_STYLE))


def model_choices(choices: Sequence[str], settings: Settings) -> tuple[list[Settings], int | None]:
    """The settings each option of the model picker gives, ``settings`` with the default or one
    of ``choices`` as its model, and the index of ``settings`` among them, if it's there."""
    models, _ = model_options(choices)
    return _with_current([settings.model_copy(update={"model": m}) for m in models], settings)


def level_choices(settings: Settings) -> tuple[list[Settings], int | None]:
    """The settings each option of the tool access picker gives, ``settings`` at each of
    ``LEVEL_OPTIONS``, their web access kept, and the index of ``settings`` among them."""
    options = [settings.updated({"workspace_level": level}) for level in LEVEL_OPTIONS]
    return _with_current(options, settings)


def effort_choices(settings: Settings) -> tuple[list[Settings], int | None]:
    """The settings each option of the effort picker gives, ``settings`` with each of
    ``EFFORT_OPTIONS``, and the index of ``settings`` among them."""
    options = [settings.model_copy(update={"effort": e}) for e in EFFORT_OPTIONS]
    return _with_current(options, settings)


def picked_model(choices: Sequence[str], settings: Settings, index: int) -> Settings:
    """``settings`` with the model of option ``index`` of the model picker offering
    ``choices``."""
    return model_choices(choices, settings)[0][index]


def picked_level(settings: Settings, index: int) -> Settings:
    """``settings`` at the workspace level of option ``index`` of the tool access picker."""
    return level_choices(settings)[0][index]


def picked_effort(settings: Settings, index: int) -> Settings:
    """``settings`` with the effort of option ``index`` of the effort picker."""
    return effort_choices(settings)[0][index]


def _with_current(options: list[Settings], settings: Settings) -> tuple[list[Settings], int | None]:
    """``options`` and the index of ``settings`` among them, or None when it isn't one."""
    return options, options.index(settings) if settings in options else None


def level_labels() -> list[str]:
    """The labels a picker shows for ``LEVEL_OPTIONS``, in the same order."""
    return [LEVEL_DESCRIPTIONS[level] for level in LEVEL_OPTIONS]


def tools_label(settings: Settings) -> str:
    """How the workspace level and web access of ``settings`` show beside a model: the level,
    followed by `` + web`` with web access, as in ``read + web``."""
    return f"{settings.workspace_level}{WEB_LABEL if settings.web else ''}"


def effort_label(effort: Effort | None) -> str:
    """How ``effort`` shows: its level, or ``unset`` for none."""
    return UNSET_EFFORT if effort is None else effort


def effort_labels() -> list[str]:
    """The labels a picker shows for ``EFFORT_OPTIONS``, in the same order."""
    return [effort_label(e) for e in EFFORT_OPTIONS]


@dataclass(frozen=True)
class ReportedDepth:
    """The planner's depth as the backend reports it: the session's ``picked`` depth, none for
    the default, the depth ``in_effect``, and the depth the ``default`` gives. An older backend
    sends no ``default``, so it reads as :data:`~orbit.protocol.DEFAULT_PLANNER_DEPTH` whatever the
    project sets."""

    picked: PlannerDepth | None
    in_effect: PlannerDepth
    default: PlannerDepth


def label_depths(depth: ReportedDepth) -> list[str]:
    """The labels the depth picker shows for ``DEPTH_OPTIONS``, in the same order, the default
    naming the depth it gives, as in ``default (product)``. While nothing is picked, that is the
    depth in effect, which an older backend reports even where its ``default`` reads wrong."""
    return [
        f"{DEFAULT_DEPTH_LABEL} ({depth.in_effect if depth.picked is None else depth.default})",
        *(option for option in DEPTH_OPTIONS if option is not None),
    ]


def find_depth_choice(depth: ReportedDepth) -> int | None:
    """The index of ``depth``'s pick among ``DEPTH_OPTIONS``; none when the picker doesn't offer
    it, as for a session set to ``autonomous`` over the protocol."""
    return None if depth.picked in UNOFFERED_DEPTHS else DEPTH_OPTIONS.index(depth.picked)


def pick_depth_option(index: int) -> PlannerDepth | None:
    """The depth of option ``index`` of the depth picker, none for the default."""
    return DEPTH_OPTIONS[index]


def role_label(role: AgentEntry) -> str:
    """How ``role`` shows among the roles a task can take: ``Coder · work``, its label and its
    lane, then ``personal`` for a personal role."""
    label = f"{role.label} · {role.lane}"
    return f"{label} · personal" if role.personal else label


def settings_fields(settings: Settings) -> tuple[str, str]:
    """How ``settings`` show their model and their tools, as a task and its editor show them:
    ``("default", "read + web")``."""
    return model_label(settings), tools_label(settings)


def settings_summary(
    settings: Settings, role: str = PLANNER, depth: PlannerDepth | None = None
) -> str:
    """The settings of the conversational ``role`` as the prompt shows them, its effort only
    when it has one, and the planner's ``depth`` in effect, if given, after it.

    The model and effort are the role's, and the defaults for new tasks; the tool access is
    only the default for new tasks.
    """
    model, tools = settings_fields(settings)
    effort = () if settings.effort is None else (f"effort: {settings.effort}",)
    shown_depth = () if depth is None else (f"depth: {depth}",)
    return " · ".join(
        (f"{role}'s model: {model}", *effort, *shown_depth, f"new tasks' tools: {tools}")
    )


Picked = Callable[[Settings], Awaitable[None] | None]
"""Takes the settings picked."""
Chosen = Callable[[int], Awaitable[None] | None]
"""Takes the index of the option picked."""
PickedRole = Callable[[AgentEntry], None]
"""Takes the role picked."""
PickedDepth = Callable[[PlannerDepth | None], Awaitable[None] | None]
"""Takes the depth picked, none for the default."""


class PickersView(Protocol):
    """Where :class:`Pickers` show: a model picker, a tool access picker, an effort picker, a
    role picker and a depth picker."""

    def label_models(self, labels: Sequence[str | Text]) -> None:
        """Label the model picker's options ``labels``."""

    def pick_model(self, current: int | None, chosen: Chosen) -> None:
        """Open the model picker on option ``current``, calling ``chosen`` with the option
        picked; closed, it calls nothing."""

    def pick_tool_access(self, current: int | None, chosen: Chosen) -> None:
        """Open the tool access picker on option ``current``, calling ``chosen`` with the
        option picked; closed, it calls nothing."""

    def pick_effort(self, current: int | None, chosen: Chosen) -> None:
        """Open the effort picker on option ``current``, calling ``chosen`` with the option
        picked; closed, it calls nothing."""

    def pick_role(self, labels: Sequence[str], current: int | None, chosen: Chosen) -> None:
        """Open the role picker offering ``labels`` on option ``current``, calling ``chosen``
        with the option picked; closed, it calls nothing."""

    def pick_depth(self, labels: Sequence[str], current: int | None, chosen: Chosen) -> None:
        """Open the depth picker offering ``labels`` on option ``current``, calling ``chosen``
        with the option picked; closed, it calls nothing."""


class Pickers:
    """The model, tool access, effort, role and depth pickers, shown in ``view``, and the model
    choices the model picker offers, with the id each resolves to, its labels following them.

    The settings may change while a picker is open, so a pick changes only its own setting of
    the settings as they are when picked.
    """

    def __init__(self, view: PickersView) -> None:
        self._view = view
        self.model_choices: tuple[str, ...] = ()
        self.model_ids: Mapping[str, str] = NO_MODEL_IDS

    def show_choices(self, choices: tuple[str, ...], ids: Mapping[str, str] = NO_MODEL_IDS) -> None:
        """Offer the models ``choices``, each resolving to the id ``ids`` give it, relabelling
        the model picker if they changed."""
        if (choices, ids) != (self.model_choices, self.model_ids):
            self._view.label_models(model_options(choices, ids)[1])
        self.model_choices, self.model_ids = choices, ids

    def choose_model(self, settings: Callable[[], Settings], then: Picked) -> None:
        """Open the model picker on the model of ``settings``, the settings now, and call
        ``then`` with them, as they are when picked, with the model picked."""
        _, current = model_choices(self.model_choices, settings())
        self._view.pick_model(
            current, lambda index: then(picked_model(self.model_choices, settings(), index))
        )

    def choose_tools(self, settings: Callable[[], Settings], then: Picked) -> None:
        """Open the tool access picker on the workspace level of ``settings``, the settings now,
        and call ``then`` with them, as they are when picked, at the workspace level picked."""
        _, current = level_choices(settings())
        self._view.pick_tool_access(current, lambda index: then(picked_level(settings(), index)))

    def choose_effort(self, settings: Callable[[], Settings], then: Picked) -> None:
        """Open the effort picker on the effort of ``settings``, the settings now, and call
        ``then`` with them, as they are when picked, with the effort picked."""
        _, current = effort_choices(settings())
        self._view.pick_effort(current, lambda index: then(picked_effort(settings(), index)))

    def choose_role(self, roles: Sequence[AgentEntry], role: str, then: PickedRole) -> None:
        """Open the role picker offering ``roles`` on the one named ``role``, if it's among
        them, and call ``then`` with the role picked."""
        names = [entry.name for entry in roles]
        current = names.index(role) if role in names else None
        labels = [role_label(entry) for entry in roles]
        self._view.pick_role(labels, current, lambda index: then(roles[index]))

    def choose_depth(self, depth: ReportedDepth, then: PickedDepth) -> None:
        """Open the depth picker on ``depth``'s pick and call ``then`` with the depth picked,
        none for the default."""
        self._view.pick_depth(
            label_depths(depth),
            find_depth_choice(depth),
            lambda index: then(pick_depth_option(index)),
        )
