from orbit.agent.application.ports import (
    ContainerScan,
    ContainerScanner,
    HabitatRuntime,
    ProcessScanFailed,
    RuntimeFailed,
)
from orbit.agent.domain.stray_processes import ProcessIdentity


def make_container_scanner(runtime: HabitatRuntime) -> ContainerScanner:
    def make_scan(container_id: str) -> ContainerScan:
        async def list_processes() -> frozenset[ProcessIdentity]:
            try:
                return await runtime.list_processes(container_id)
            except RuntimeFailed as error:
                raise ProcessScanFailed(str(error)) from None

        return list_processes

    return make_scan
