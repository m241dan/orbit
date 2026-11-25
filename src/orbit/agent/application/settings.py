"""The settings of the session open, by conversational role: those given at startup, those a
session opened keeps as given, and the models they may choose from; and the depth it picks for
the planner."""

from collections.abc import Callable, Collection, Mapping

from orbit.agent.domain.roles import Role, depth_in_effect
from orbit.agent.domain.runtimes import ModelAliases
from orbit.agent.domain.sessions import resumed_settings
from orbit.protocol import PLANNER, PlannerDepth, PlannerDepthChanged, Settings, SettingsChanged

ModelsOf = Callable[[str], ModelAliases | None]
"""The models a conversational role's settings may choose from, by its name: those its runtime
takes, if known."""


PlannerRole = Callable[[], Role | None]
"""The planner's role as it is now; none without one."""


def _no_models(role: str) -> ModelAliases | None:
    """No models, for any role."""
    return None


def _no_planner() -> Role | None:
    """No planner's role."""
    return None


class SessionSettings:
    """The settings of the session open, by conversational role, each at first ``given``; a
    session opened has its saved settings, but for those ``pinned``, by field name, which keep
    the given ones. Each role's models are chosen from those its runtime takes, as ``models``
    says. The planner's are the session's current ones. The session picks no depth for the
    planner until it's given one, so it asks at the depth its role, as ``planner`` has it now,
    sets."""

    def __init__(
        self,
        given: Settings,
        pinned: Collection[str] = (),
        models: ModelsOf = _no_models,
        planner: PlannerRole = _no_planner,
    ) -> None:
        self._given = given
        self._pinned = tuple(pinned)
        self._models = models
        self._planner = planner
        self._roles = {PLANNER: given}
        self._depth: PlannerDepth | None = None

    @property
    def given(self) -> Settings:
        """The settings given at startup."""
        return self._given

    @property
    def pinned(self) -> tuple[str, ...]:
        """The settings, by field name, that a session opened keeps as given."""
        return self._pinned

    def choices(self, role: str = PLANNER) -> tuple[tuple[str, ...], dict[str, str]]:
        """The models role ``role``'s settings may choose from, its runtime's aliases, in order,
        and the id each resolves to, by alias; none if they aren't known."""
        models = self._models(role)
        if models is None:
            return (), {}
        return tuple(models.aliases), dict(models.aliases)

    @property
    def current(self) -> Settings:
        """The planner's settings, which the session shows."""
        return self.of(PLANNER)

    @property
    def roles(self) -> dict[str, Settings]:
        """The settings of each role that has some, by role, to save."""
        return dict(self._roles)

    def of(self, role: str) -> Settings:
        """The settings of the conversational role ``role``: those given, until it has some."""
        return self._roles.get(role, self._given)

    def update(self, settings: Settings, role: str = PLANNER) -> None:
        """Have the conversational role ``role`` use ``settings`` from now on."""
        self._roles[role] = settings

    def resume(self, saved: Mapping[str, Settings], depth: PlannerDepth | None = None) -> None:
        """Have each role use the settings ``saved`` with the session for it, but for those
        pinned, which are as given; the planner has the given ones if none were saved for it,
        and asks at the ``depth`` saved with the session, or its role's without one."""
        resumed = {
            role: resumed_settings(s, self._given, self._pinned) for role, s in saved.items()
        }
        self._roles = {PLANNER: self._given, **resumed}
        self._depth = depth

    @property
    def depth(self) -> PlannerDepth | None:
        """The depth the session picks for the planner; none for its role's."""
        return self._depth

    @property
    def depth_in_effect(self) -> PlannerDepth:
        """The depth the planner asks at now: the one the session picks, else its role's."""
        return self.in_effect(self._depth)

    def in_effect(self, picked: PlannerDepth | None) -> PlannerDepth:
        """The depth the planner would ask at with ``picked`` picked: that one, else its role's,
        as :func:`~orbit.agent.domain.roles.depth_in_effect` says."""
        return depth_in_effect(picked, self._planner())

    def pick_depth(self, depth: PlannerDepth | None) -> None:
        """Have the planner ask at ``depth`` from now on, or at its role's without one."""
        self._depth = depth

    @property
    def depth_default(self) -> PlannerDepth:
        """The depth the planner asks at with none picked: its role's."""
        return self.in_effect(None)

    def depth_changed(self) -> PlannerDepthChanged:
        """The event saying the depth the session picks for the planner is now its current one,
        with the depth it asks at and the one it would ask at with none picked."""
        role = self._planner()
        return PlannerDepthChanged(
            depth=self._depth,
            in_effect=depth_in_effect(self._depth, role),
            default=depth_in_effect(None, role),
        )

    def changed(self, role: str = PLANNER) -> SettingsChanged:
        """The event saying the conversational role ``role``'s settings are now its current
        ones, with the models they may choose from and the id each resolves to."""
        choices, ids = self.choices(role)
        return SettingsChanged(
            role=role, settings=self.of(role), model_choices=choices, model_ids=ids
        )
