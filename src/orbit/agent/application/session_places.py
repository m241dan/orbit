from collections.abc import Iterator, Mapping

from orbit.agent.domain.batches import SessionPlace


class SessionPlaces[K](Mapping[K, SessionPlace]):
    """The session place of each key, indexed by place too, so the keys at a place are a lookup
    rather than a scan."""

    def __init__(self) -> None:
        self._places: dict[K, SessionPlace] = {}
        self._keys: dict[SessionPlace, tuple[K, ...]] = {}

    def __getitem__(self, key: K) -> SessionPlace:
        return self._places[key]

    def __iter__(self) -> Iterator[K]:
        return iter(self._places)

    def __len__(self) -> int:
        return len(self._places)

    def list_at(self, place: SessionPlace) -> tuple[K, ...]:
        return self._keys.get(place, ())

    def put(self, key: K, place: SessionPlace) -> None:
        self.pop(key)
        self._places[key] = place
        self._keys[place] = (*self.list_at(place), key)

    def pop(self, key: K) -> None:
        place = self._places.pop(key, None)
        if place is None:
            return
        rest = tuple(each for each in self._keys[place] if each != key)
        if rest:
            self._keys[place] = rest
        else:
            del self._keys[place]


class SessionIds[K](Mapping[K, str]):
    """The session of each key in ``places``, as it changes."""

    def __init__(self, places: SessionPlaces[K]) -> None:
        self._places = places

    def __getitem__(self, key: K) -> str:
        return self._places[key].session

    def __iter__(self) -> Iterator[K]:
        return iter(self._places)

    def __len__(self) -> int:
        return len(self._places)
