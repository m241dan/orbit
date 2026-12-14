"""Check reuse's stray-process scan of a contained run: every process in its turn's container,
listed through the habitat runtime."""

from orbit.agent.application.ports import (
    ContainerScanner,
    HabitatRuntime,
    LiveProcesses,
    ProcessScanFailed,
    RuntimeFailed,
)
from orbit.agent.domain.stray_processes import ProcessIdentity


def make_container_scanner(runtime: HabitatRuntime) -> ContainerScanner:
    """What makes the scan of a turn's container, by its id: every process ``runtime`` lists in
    it, whatever tag it's asked for, as each turn's processes are the agent's alone; a failing
    runtime, or a container that's gone, fails the scan."""

    def make_scan(container_id: str) -> LiveProcesses:
        async def list_processes(tag: str) -> frozenset[ProcessIdentity]:
            try:
                return await runtime.list_processes(container_id)
            except RuntimeFailed as error:
                raise ProcessScanFailed(str(error)) from None

        return list_processes

    return make_scan
