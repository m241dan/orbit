"""A container scanner recording the containers it's asked for and those it scans."""

from orbit.agent.application.ports import ContainerScan, ProcessScanFailed
from orbit.agent.domain.stray_processes import ProcessIdentity, ProcessScan, is_scanned


class FakeContainerScanner:
    """Scans each container with the next of ``scans``, raising :class:`ProcessScanFailed` for
    :data:`UNSCANNED`, recording the containers it's asked for and those it scans."""

    def __init__(self, *scans: ProcessScan) -> None:
        self.scans = list(scans)
        self.containers: list[str] = []
        self.scanned: list[str] = []

    def __call__(self, container_id: str) -> ContainerScan:
        self.containers.append(container_id)

        async def scan() -> frozenset[ProcessIdentity]:
            self.scanned.append(container_id)
            found = self.scans.pop(0)
            if not is_scanned(found):
                raise ProcessScanFailed("No container.")
            return found

        return scan
