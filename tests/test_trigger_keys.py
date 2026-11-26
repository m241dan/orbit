"""ctrl+g, ctrl+d, ctrl+u and ctrl+a: the keys that fire the built-in triggers, each labelled in the
footer from the catalog, and how the prompt keeps ctrl+d, ctrl+u and ctrl+a for itself while
typing."""

from textual.pilot import Pilot
from textual.widgets._footer import FooterKey

from orbit.protocol import (
    KNOWLEDGE_REVIEW,
    KNOWLEDGE_SWEEP,
    OVERVIEW,
    SUPER_REVIEW,
    Catalog,
    FireTrigger,
    TriggerEntry,
)
from orbit.tui import OrbitApp
from orbit.tui.view.triggers import TRIGGER_KEYS, trigger_key_labels
from orbit.tui.widgets import ChatPrompt
from tests.tui_fakes import FakeSession, feed_events

SUPER = TriggerEntry(name=SUPER_REVIEW, label="Super review", manual=True)
KNOWLEDGE = TriggerEntry(name=KNOWLEDGE_REVIEW, label="Knowledge review", manual=True)
SWEEP = TriggerEntry(name=KNOWLEDGE_SWEEP, label="Knowledge sweep", manual=True)
UPDATE = TriggerEntry(name=OVERVIEW, label="Update overview", manual=True)


def catalog_of(*triggers: TriggerEntry) -> Catalog:
    return Catalog(workspaces=(), agents=(), triggers=triggers, lanes=())


def footer_labels(app: OrbitApp) -> list[str]:
    return [key.description for key in app.query(FooterKey)]


def fired(session: FakeSession) -> list[FireTrigger]:
    """The triggers ``session`` was asked to fire."""
    return [command for command in session.commands if isinstance(command, FireTrigger)]


async def settled(pilot: Pilot[None]) -> None:
    """Let the footer redraw after the bindings change."""
    await pilot.pause()
    await pilot.pause()


def test_each_key_takes_its_triggers_label() -> None:
    renamed = SUPER.model_copy(update={"label": "Whole review"})
    assert trigger_key_labels((renamed, KNOWLEDGE, SWEEP, UPDATE)) == {
        "ctrl+g": "Whole review",
        "ctrl+d": "Knowledge review",
        "ctrl+u": "Knowledge sweep",
        "ctrl+a": "Update overview",
    }


def test_a_key_whose_trigger_is_missing_has_no_label() -> None:
    assert trigger_key_labels(()) == {
        "ctrl+g": None,
        "ctrl+d": None,
        "ctrl+u": None,
        "ctrl+a": None,
    }


def test_the_overview_key_takes_its_triggers_label_or_none_when_it_isnt_listed() -> None:
    relabelled = UPDATE.model_copy(update={"label": "Refresh overview"})
    assert trigger_key_labels((relabelled,))["ctrl+a"] == "Refresh overview"
    assert trigger_key_labels((SUPER, KNOWLEDGE, SWEEP))["ctrl+a"] is None


def test_each_key_fires_its_built_in_trigger() -> None:
    assert dict(TRIGGER_KEYS) == {
        "ctrl+g": SUPER_REVIEW,
        "ctrl+d": KNOWLEDGE_REVIEW,
        "ctrl+u": KNOWLEDGE_SWEEP,
        "ctrl+a": OVERVIEW,
    }


async def test_before_any_catalog_the_key_shows_its_own_label() -> None:
    app = OrbitApp(FakeSession())
    async with app.run_test(size=(300, 30)) as pilot:
        await settled(pilot)
        labels = footer_labels(app)
        assert "Super review" in labels and "Set up checks" not in labels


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


async def test_ctrl_d_fires_the_knowledge_review_labelled_from_the_catalog() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    renamed = KNOWLEDGE.model_copy(update={"label": "Docs review"})
    async with app.run_test(size=(300, 30)) as pilot:
        await feed_events(session, pilot, catalog_of(renamed))
        await settled(pilot)
        assert "Docs review" in footer_labels(app)
        await pilot.press("ctrl+d")
        assert session.commands == [FireTrigger(trigger=KNOWLEDGE_REVIEW)]


async def test_ctrl_u_fires_the_knowledge_sweep() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(300, 30)) as pilot:
        await feed_events(session, pilot, catalog_of(SWEEP))
        await settled(pilot)
        assert "Knowledge sweep" in footer_labels(app)
        await pilot.press("ctrl+u")
        assert session.commands == [FireTrigger(trigger=KNOWLEDGE_SWEEP)]


async def test_a_catalog_without_the_knowledge_triggers_hides_their_keys() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(300, 30)) as pilot:
        await feed_events(session, pilot, catalog_of(SUPER))
        await settled(pilot)
        labels = footer_labels(app)
        assert "Knowledge review" not in labels and "Knowledge sweep" not in labels
        await pilot.press("ctrl+d", "ctrl+u")
        assert session.commands == []


async def test_ctrl_a_fires_the_overview_labelled_from_the_catalog() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(300, 30)) as pilot:
        await feed_events(session, pilot, catalog_of(UPDATE))
        await settled(pilot)
        assert "Update overview" in footer_labels(app)
        await pilot.press("ctrl+a")
        assert session.commands == [FireTrigger(trigger=OVERVIEW)]


async def test_a_catalog_without_the_overview_hides_its_key_and_the_key_does_nothing() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(300, 30)) as pilot:
        await feed_events(session, pilot, catalog_of(SUPER))
        await settled(pilot)
        assert "Update overview" not in footer_labels(app)
        await pilot.press("ctrl+a")
        assert session.commands == []


async def test_while_typing_ctrl_a_moves_to_the_start_of_the_line_rather_than_updating() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(300, 30)) as pilot:
        await feed_events(session, pilot, catalog_of(UPDATE))
        prompt = app.query_one(ChatPrompt)
        await pilot.press("i", *"draft", "ctrl+a", "!")
        assert prompt.text == "!draft"
        assert fired(session) == []
        await pilot.press("escape", "ctrl+a")
        assert fired(session) == [FireTrigger(trigger=OVERVIEW)]


async def test_while_typing_ctrl_d_deletes_rightward_rather_than_reviewing_knowledge() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(300, 30)) as pilot:
        await feed_events(session, pilot, catalog_of(KNOWLEDGE))
        prompt = app.query_one(ChatPrompt)
        await pilot.press("i", *"draft", "home", "ctrl+d")
        assert prompt.text == "raft"
        assert fired(session) == []
        await pilot.press("escape", "ctrl+d")
        assert fired(session) == [FireTrigger(trigger=KNOWLEDGE_REVIEW)]


async def test_while_typing_ctrl_u_deletes_to_the_line_start_rather_than_sweeping() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(300, 30)) as pilot:
        await feed_events(session, pilot, catalog_of(SWEEP))
        prompt = app.query_one(ChatPrompt)
        await pilot.press("i", *"draft", "left", "left", "ctrl+u")
        assert prompt.text == "ft"
        assert fired(session) == []
        await pilot.press("escape", "ctrl+u")
        assert fired(session) == [FireTrigger(trigger=KNOWLEDGE_SWEEP)]
