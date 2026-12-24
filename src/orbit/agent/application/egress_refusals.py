from collections.abc import Mapping

from orbit.agent.application.ports import RefusalReports, StartedContainer
from orbit.agent.domain.containers import WORKSPACE_LABEL
from orbit.agent.domain.turn_specs import ROLE_LABEL, TASK_LABEL
from orbit.tracing import AttributeKey, SpanEventName, SpanName, Telemetry, drop_unknown


class RunAddresses:
    def __init__(self) -> None:
        self._labels: dict[str, Mapping[str, str]] = {}
        self._address_by_container: dict[str, str] = {}

    def note(self, started: StartedContainer, labels: Mapping[str, str]) -> None:
        if started.address is None:
            return
        self._labels[started.address] = dict(labels)
        self._address_by_container[started.container_id] = started.address

    def forget(self, container_id: str) -> None:
        address = self._address_by_container.pop(container_id, None)
        if address is not None:
            self._labels.pop(address, None)

    def find(self, address: str) -> Mapping[str, str]:
        return self._labels.get(address, {})


def record_refused_host(
    telemetry: Telemetry, addresses: RunAddresses, client_address: str, host: str
) -> None:
    labels = addresses.find(client_address)
    attributes = drop_unknown(
        {
            AttributeKey.WORKSPACE_ID: labels.get(WORKSPACE_LABEL),
            AttributeKey.TASK_ID: labels.get(TASK_LABEL),
            AttributeKey.ROLE: labels.get(ROLE_LABEL),
            AttributeKey.EGRESS_HOST: host,
            AttributeKey.EGRESS_CLIENT: client_address,
        }
    )
    with telemetry.span(SpanName.EGRESS_REFUSAL, attributes) as span:
        span.event(SpanEventName.EGRESS_REFUSED, attributes)


def build_refusal_reports(
    token: str, telemetry: Telemetry, addresses: RunAddresses
) -> RefusalReports:

    def record(client_address: str, host: str) -> None:
        record_refused_host(telemetry, addresses, client_address, host)

    return RefusalReports(token, record)
