"""The bootstrap slices: the agent slice added onto each bootstrap image, the image the habitat
builder's runs, and the planner's before its repository's habitat is proven, start from; each
built once and remembered by its image."""

import asyncio
from collections.abc import Mapping

from orbit.agent.application.ports import HabitatRuntime


def _drop_line(_: str) -> None:
    """Drop a line of a slice's build output, as no one follows a bootstrap slice's build."""


class BootstrapSlices:
    """The bootstrap slice of each bootstrap image, added with ``runtime`` from ``tools_image``
    and labelled ``labels``, built the first time it's asked for and remembered by its image;
    one is built at a time, so an image asked for twice at once is built once."""

    def __init__(
        self, runtime: HabitatRuntime, tools_image: str, labels: Mapping[str, str]
    ) -> None:
        self._runtime = runtime
        self._tools_image = tools_image
        self._labels = labels
        self._slices: dict[str, str] = {}  # Bootstrap image -> its slice's id.
        self._building = asyncio.Lock()

    @property
    def known(self) -> frozenset[str]:
        """The ids of the slices built so far, each remembered for the process's life."""
        return frozenset(self._slices.values())

    async def find_slice(self, image: str) -> str:
        """The id of the slice added onto the bootstrap ``image``, built unless it was before.

        Raises :class:`~orbit.agent.application.ports.RuntimeFailed` when its build is refused
        or fails, remembering nothing, so the next ask builds it again.
        """
        async with self._building:
            known = self._slices.get(image)
            if known is not None:
                return known
            built = await self._runtime.add_slice(
                image, self._tools_image, self._labels, _drop_line
            )
            self._slices[image] = built
            return built
