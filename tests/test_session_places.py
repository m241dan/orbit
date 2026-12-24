from orbit.agent.application.session_places import SessionIds, SessionPlaces
from orbit.agent.domain.batches import SessionPlace

HUB = SessionPlace(workspace_id="hub", session="s1")
OTHER = SessionPlace(workspace_id="hub", session="s2")


def test_the_keys_put_at_a_place_are_listed_there_in_the_order_put() -> None:
    places: SessionPlaces[str] = SessionPlaces()
    places.put("nightly", HUB)
    places.put("weekly", OTHER)
    places.put("bug-sweep", HUB)

    assert places.list_at(HUB) == ("nightly", "bug-sweep")
    assert places.list_at(OTHER) == ("weekly",)
    assert dict(places) == {"nightly": HUB, "weekly": OTHER, "bug-sweep": HUB}


def test_a_key_put_at_another_place_is_listed_only_there() -> None:
    places: SessionPlaces[str] = SessionPlaces()
    places.put("nightly", HUB)
    places.put("bug-sweep", HUB)
    places.put("nightly", OTHER)

    assert places.list_at(HUB) == ("bug-sweep",)
    assert places.list_at(OTHER) == ("nightly",)


def test_a_key_popped_leaves_its_place_and_the_last_one_leaves_nothing_there() -> None:
    places: SessionPlaces[str] = SessionPlaces()
    places.put("nightly", HUB)
    places.put("bug-sweep", HUB)
    places.pop("nightly")
    places.pop("unknown")

    assert places.list_at(HUB) == ("bug-sweep",)
    places.pop("bug-sweep")
    assert places.list_at(HUB) == ()
    assert len(places) == 0
    assert "bug-sweep" not in places


def test_the_session_ids_follow_the_places_as_they_change() -> None:
    places: SessionPlaces[str] = SessionPlaces()
    sessions = SessionIds(places)
    places.put("nightly", HUB)
    places.put("bug-sweep", OTHER)

    assert dict(sessions) == {"nightly": "s1", "bug-sweep": "s2"}
    places.pop("nightly")
    assert dict(sessions) == {"bug-sweep": "s2"}
    assert len(sessions) == 1
