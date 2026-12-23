from collections.abc import Callable, Collection, Mapping

from orbit.agent.domain.roles import Role, resolve_depth
from orbit.agent.domain.runtimes import ModelAliases
from orbit.agent.domain.sessions import resumed_settings
from orbit.protocol import PLANNER, PlannerDepth, PlannerDepthChanged, Settings, SettingsChanged

ModelsOf = Callable[[str], ModelAliases | None]


PlannerRole = Callable[[], Role | None]


def _no_models(role: str) -> ModelAliases | None:
    return None


def _no_planner() -> Role | None:
    return None


class SessionSettings:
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
        return self._given

    @property
    def pinned(self) -> tuple[str, ...]:
        return self._pinned

    def choices(self, role: str = PLANNER) -> tuple[tuple[str, ...], dict[str, str]]:
        models = self._models(role)
        if models is None:
            return (), {}
        return tuple(models.aliases), dict(models.aliases)

    @property
    def current(self) -> Settings:
        return self.of(PLANNER)

    @property
    def roles(self) -> dict[str, Settings]:
        return dict(self._roles)

    def of(self, role: str) -> Settings:
        return self._roles.get(role, self._given)

    def update(self, settings: Settings, role: str = PLANNER) -> None:
        self._roles[role] = settings

    def resume(self, saved: Mapping[str, Settings], depth: PlannerDepth | None = None) -> None:
        """Have each role use the settings ``saved`` for it, but for those pinned, which stay as
        given; the planner has the given ones if none were saved for it."""
        resumed = {
            role: resumed_settings(s, self._given, self._pinned) for role, s in saved.items()
        }
        self._roles = {PLANNER: self._given, **resumed}
        self._depth = depth

    @property
    def depth(self) -> PlannerDepth | None:
        return self._depth

    @property
    def depth_in_effect(self) -> PlannerDepth:
        return self.resolve_depth(self._depth)

    def resolve_depth(self, picked: PlannerDepth | None) -> PlannerDepth:
        return resolve_depth(picked, self._planner())

    def pick_depth(self, depth: PlannerDepth | None) -> None:
        """Have the planner ask at ``depth`` from now on, or at its role's without one."""
        self._depth = depth

    @property
    def depth_default(self) -> PlannerDepth:
        return self.resolve_depth(None)

    def depth_changed(self) -> PlannerDepthChanged:
        return PlannerDepthChanged(
            depth=self._depth, in_effect=self.depth_in_effect, default=self.depth_default
        )

    def changed(self, role: str = PLANNER) -> SettingsChanged:
        choices, ids = self.choices(role)
        return SettingsChanged(
            role=role, settings=self.of(role), model_choices=choices, model_ids=ids
        )
