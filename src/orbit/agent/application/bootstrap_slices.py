import asyncio
from collections.abc import Mapping

from orbit.agent.application.ports import HabitatRuntime
from orbit.execution import ignore_change


class BootstrapSlices:
    """The bootstrap slice of each bootstrap image, built the first time it's asked for and
    remembered by its image; an image asked for twice at once is built once."""

    def __init__(
        self, runtime: HabitatRuntime, tools_image: str, labels: Mapping[str, str]
    ) -> None:
        self._runtime = runtime
        self._tools_image = tools_image
        self._labels = labels
        self._slice_by_image: dict[str, str] = {}
        self._building = asyncio.Lock()

    @property
    def known(self) -> frozenset[str]:
        return frozenset(self._slice_by_image.values())

    async def find_slice(self, image: str) -> str:
        """The id of the slice added onto the bootstrap ``image``. Raises
        :class:`~orbit.agent.application.ports.RuntimeFailed` when its build is refused or fails,
        remembering nothing, so the next ask builds it again."""
        async with self._building:
            known = self._slice_by_image.get(image)
            if known is not None:
                return known
            built = await self._runtime.add_slice(
                image, self._tools_image, self._labels, ignore_change
            )
            self._slice_by_image[image] = built
            return built
