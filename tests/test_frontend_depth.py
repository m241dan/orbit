"""The planner's depth, without Textual: how it shows on the planner's settings line, and what
the depth picker opens on and sends, whichever tab is shown."""

from orbit.protocol import (
    EXPERIMENTER,
    LOCKED,
    PLANNER,
    AgentEntry,
    PlannerDepthChanged,
    SetPlannerDepth,
    Settings,
    SettingsChanged,
)
from tests.frontend_fakes import Shell
from tests.session_apps import with_agents
from tests.tui_fakes import SNAPSHOT

TALKING = with_agents(
    AgentEntry(name=PLANNER, label="Planner", conversational=True, lane="planner"),
    AgentEntry(name=EXPERIMENTER, label="Experimenter", conversational=True, lane="experiment"),
)
"""A catalog listing the experimenter, a conversational role, beside the planner."""

AT_BEHAVIOUR = "planner's model: default · depth: behaviour · new tasks' tools: read + web"
"""The planner's settings line, at the default settings and behaviour depth."""

DEPTHS = ["technical", "behaviour", "product", "auto"]

READ_ONLY = "This orbit is read-only."
"""Why a depth change is refused while the orbit is read-only."""


async def reported(shell: Shell, depth: PlannerDepthChanged) -> None:
    """Have the backend report the planner's default settings and ``depth``."""
    await shell.feed(TALKING, SettingsChanged(settings=Settings()), depth)


async def test_the_planners_settings_line_shows_the_depth_in_effect() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth=None, in_effect="behaviour"))
    assert shell.marks.subtitle == AT_BEHAVIOUR


async def test_the_depth_follows_the_effort_on_the_planners_settings_line() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth="product", in_effect="product"))
    await shell.feed(SettingsChanged(settings=Settings(effort="high")))
    assert shell.marks.subtitle == (
        "planner's model: default · effort: high · depth: product · new tasks' tools: read + web"
    )


async def test_another_roles_settings_line_shows_no_depth() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth=None, in_effect="behaviour"))
    await shell.click_tab(EXPERIMENTER)
    assert shell.marks.subtitle == "experimenter's model: default · new tasks' tools: read + web"


async def test_a_depth_change_updates_the_settings_line() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth=None, in_effect="behaviour"))
    await shell.feed(PlannerDepthChanged(depth="technical", in_effect="technical"))
    assert shell.marks.subtitle == AT_BEHAVIOUR.replace("behaviour", "technical")


async def test_a_snapshot_shows_the_depth_in_effect_on_connect() -> None:
    shell = Shell()
    snapshot = SNAPSHOT.model_copy(update={"planner_depth_in_effect": "product"})
    await shell.feed(snapshot)
    assert shell.marks.subtitle == (
        "planner's model: opus · depth: product · new tasks' tools: read + web"
    )


async def test_the_planners_settings_line_names_the_autonomous_depth() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth="autonomous", in_effect="autonomous"))
    assert shell.marks.subtitle == AT_BEHAVIOUR.replace("behaviour", "autonomous")


async def test_the_depth_picker_opens_on_nothing_while_the_autonomous_depth_is_picked() -> None:
    shell = Shell()
    changed = PlannerDepthChanged(depth="autonomous", in_effect="autonomous", default="product")
    await reported(shell, changed)
    shell.frontend.pick_depth()
    assert [opened[:2] for opened in shell.pickers.opened] == [("depth", None)]
    assert shell.pickers.depths == [["default (product)", *DEPTHS]]


async def test_the_depth_picker_opens_on_auto_for_a_session_set_to_it() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth="auto", in_effect="auto", default="product"))
    shell.frontend.pick_depth()
    assert [opened[:2] for opened in shell.pickers.opened] == [("depth", 4)]
    assert shell.pickers.depths == [["default (product)", *DEPTHS]]


async def test_the_depth_picker_targets_the_planner_from_another_roles_tab() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth=None, in_effect="behaviour"))
    await shell.click_tab(EXPERIMENTER)
    shell.frontend.pick_depth()
    await shell.pickers.pick(3)
    assert shell.wire.changes == [SetPlannerDepth(depth="product")]


async def test_picking_default_sends_no_depth() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth="technical", in_effect="technical"))
    shell.frontend.pick_depth()
    await shell.pickers.pick(0)
    assert shell.wire.changes == [SetPlannerDepth(depth=None)]


async def test_picking_the_current_depth_still_sends_it() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth="technical", in_effect="technical"))
    shell.frontend.pick_depth()
    await shell.pickers.pick(1)
    assert shell.wire.changes == [SetPlannerDepth(depth="technical")]


async def test_the_depth_picker_opens_on_default_while_none_is_picked() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth=None, in_effect="product", default="product"))
    shell.frontend.pick_depth()
    assert [opened[:2] for opened in shell.pickers.opened] == [("depth", 0)]
    assert shell.pickers.depths == [["default (product)", *DEPTHS]]


async def test_the_depth_picker_opens_on_the_pick_naming_the_defaults_depth() -> None:
    shell = Shell()
    changed = PlannerDepthChanged(depth="technical", in_effect="technical", default="product")
    await reported(shell, changed)
    shell.frontend.pick_depth()
    assert [opened[:2] for opened in shell.pickers.opened] == [("depth", 1)]
    assert shell.pickers.depths == [["default (product)", *DEPTHS]]


async def test_a_snapshots_pick_opens_the_depth_picker_naming_the_defaults_depth() -> None:
    shell = Shell()
    depth = {
        "planner_depth": "technical",
        "planner_depth_in_effect": "technical",
        "planner_depth_default": "product",
    }
    await shell.feed(SNAPSHOT.model_copy(update=depth))
    shell.frontend.pick_depth()
    assert [opened[:2] for opened in shell.pickers.opened] == [("depth", 1)]
    assert shell.pickers.depths == [["default (product)", *DEPTHS]]


async def test_an_older_backends_default_names_the_depth_in_effect_while_none_is_picked() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth=None, in_effect="product"))
    shell.frontend.pick_depth()
    assert shell.pickers.depths == [["default (product)", *DEPTHS]]


async def test_an_older_snapshots_default_names_the_depth_in_effect_while_none_is_picked() -> None:
    shell = Shell()
    depth = {"planner_depth": None, "planner_depth_in_effect": "product"}
    await shell.feed(SNAPSHOT.model_copy(update=depth))
    shell.frontend.pick_depth()
    assert shell.pickers.depths == [["default (product)", *DEPTHS]]


async def test_a_snapshots_pick_opens_the_depth_picker_on_it() -> None:
    shell = Shell()
    depth = {"planner_depth": "product", "planner_depth_in_effect": "product"}
    await shell.feed(SNAPSHOT.model_copy(update=depth))
    shell.frontend.pick_depth()
    assert [opened[:2] for opened in shell.pickers.opened] == [("depth", 3)]
    assert shell.pickers.depths == [["default (behaviour)", *DEPTHS]]


async def test_a_snapshot_with_no_pick_opens_the_depth_picker_on_default_after_a_pick() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth="product", in_effect="product"))
    await shell.feed(SNAPSHOT)
    shell.frontend.pick_depth()
    assert [opened[:2] for opened in shell.pickers.opened] == [("depth", 0)]
    assert shell.pickers.depths == [["default (behaviour)", *DEPTHS]]


async def test_a_depth_pick_shows_only_once_the_backend_confirms_it() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth=None, in_effect="behaviour"))
    shell.frontend.pick_depth()
    await shell.pickers.pick(3)
    assert shell.marks.subtitle == AT_BEHAVIOUR


async def test_a_refused_depth_change_leaves_the_settings_line_as_it_is() -> None:
    shell = Shell()
    await reported(shell, PlannerDepthChanged(depth=None, in_effect="behaviour"))
    shell.frontend.pick_depth()
    await shell.pickers.pick(3)
    await shell.refuse(LOCKED, READ_ONLY)
    assert shell.entries()[-1] == (READ_ONLY, "error")
    assert shell.marks.subtitle == AT_BEHAVIOUR


async def test_before_the_depth_is_reported_the_depth_picker_does_nothing() -> None:
    shell = Shell()
    await shell.feed(SettingsChanged(settings=Settings()))
    shell.frontend.pick_depth()
    assert shell.pickers.opened == []
    assert shell.wire.changes == []
    assert shell.marks.subtitle == "planner's model: default · new tasks' tools: read + web"
