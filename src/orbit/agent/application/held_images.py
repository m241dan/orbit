"""The images a workspace's runs hold: each digest a task's run, a check set's run or a turn
started from, kept from removal for as long as that run lasts, as a run starts a fresh
container from it step after step and between two steps no container keeps it in use."""

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager


class HeldImages:
    """The digests the workspace's runs hold now, each as many times as runs hold it; the
    single owner of which images runs still need."""

    def __init__(self) -> None:
        self._holds: Counter[str] = Counter()

    @property
    def held(self) -> frozenset[str]:
        """The digests some run holds now."""
        return frozenset(self._holds)

    @contextmanager
    def hold(self, digest: str) -> Iterator[None]:
        """Hold ``digest`` while the body runs, released however it ends, cancellation
        included."""
        self._holds = self._holds + Counter((digest,))
        try:
            yield
        finally:
            self._holds = self._holds - Counter((digest,))
