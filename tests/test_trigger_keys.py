"""ctrl+g: the key that fires a trigger, labelled in the footer from the catalog."""

from textual.pilot import Pilot
from textual.widgets._footer import FooterKey

from orbit.protocol import SUPER_REVIEW, Catalog, FireTrigger, TriggerEntry
from orbit.tui import OrbitApp
from orbit.tui.view.triggers import TRIGGER_KEYS, trigger_key_labels
from orbit.tui.widgets import ConfirmScreen
from tests.tui_fakes import FakeSession, feed_events

SUPER = TriggerEntry(name=SUPER_REVIEW, label="Super review", manual=True)


def catalog_of(*triggers: TriggerEntry) -> Catalog:
    return Catalog(workspaces=(), agents=(), triggers=triggers, lanes=())


def footer_labels(app: OrbitApp) -> list[str]:
    return [key.description for key in app.query(FooterKey)]


async def settled(pilot: Pilot[None]) -> None:
    """Let the footer redraw after the bindings change."""
    await pilot.pause()
    await pilot.pause()


def test_each_key_takes_its_triggers_label() -> None:
    renamed = SUPER.model_copy(update={"label": "Whole review"})
    assert trigger_key_labels((renamed,)) == {"ctrl+g": "Whole review"}


def test_a_key_whose_trigger_is_missing_has_no_label() -> None:
    assert trigger_key_labels(()) == {"ctrl+g": None}


def test_the_key_fires_the_built_in_trigger() -> None:
    assert dict(TRIGGER_KEYS) == {"ctrl+g": SUPER_REVIEW}


async def test_before_any_catalog_the_key_shows_its_own_label() -> None:
    app = OrbitApp(FakeSession())
    async with app.run_test(size=(300, 30)) as pilot:
        await settled(pilot)
        labels = footer_labels(app)
        assert "Super review" in labels and "Set up checks" not in labels


async def test_ctrl_e_is_bound_to_nothing_and_sends_nothing() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(300, 30)) as pilot:
        await settled(pilot)
        assert "ctrl+e" not in {
            binding.key for binding in app.BINDINGS if not isinstance(binding, tuple)
        }
        await pilot.press("ctrl+e")
        await settled(pilot)
        assert not isinstance(app.screen, ConfirmScreen)
        assert session.commands == []


async def test_a_catalog_relabels_a_trigger_key() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    renamed = SUPER.model_copy(update={"label": "Whole review"})
    async with app.run_test(size=(300, 30)) as pilot:
        await feed_events(session, pilot, catalog_of(renamed))
        await settled(pilot)
        labels = footer_labels(app)
        assert "Whole review" in labels and "Super review" not in labels
        await pilot.press("ctrl+g")
        assert session.commands == [FireTrigger(trigger=SUPER_REVIEW)]


async def test_a_catalog_without_a_trigger_hides_its_key_and_the_key_does_nothing() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(300, 30)) as pilot:
        await feed_events(session, pilot, catalog_of())
        await settled(pilot)
        assert "Super review" not in footer_labels(app)
        await pilot.press("ctrl+g")
        assert session.commands == []


async def test_a_trigger_back_in_a_later_catalog_shows_its_key_again() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(300, 30)) as pilot:
        await feed_events(session, pilot, catalog_of())
        await feed_events(session, pilot, catalog_of(SUPER))
        await settled(pilot)
        assert "Super review" in footer_labels(app)
        await pilot.press("ctrl+g")
        assert session.commands == [FireTrigger(trigger=SUPER_REVIEW)]
