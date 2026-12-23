from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager


class HeldImages:
    def __init__(self) -> None:
        self._holds: Counter[str] = Counter()

    @property
    def held(self) -> frozenset[str]:
        return frozenset(self._holds)

    @contextmanager
    def hold(self, digest: str) -> Iterator[None]:
        """Hold ``digest`` while the body runs, released however it ends, cancellation included."""
        self._holds = self._holds + Counter((digest,))
        try:
            yield
        finally:
            self._holds = self._holds - Counter((digest,))
