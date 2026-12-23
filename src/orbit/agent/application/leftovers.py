from orbit.agent.application.ports import PruneContainers, RuntimeFailed
from orbit.agent.domain.containers import label_run
from orbit.tracing import SpanName, Telemetry, no_span


async def remove_leftovers(prune: PruneContainers, orbit_id: str, telemetry: Telemetry) -> None:
    """Remove every container of a run of the orbit ``orbit_id``; a runtime failure marks the
    span failed rather than raising, so start-up goes on."""
    with no_span(), telemetry.span(SpanName.HABITAT_PRUNE) as span:
        try:
            await prune(label_run(orbit_id))
        except RuntimeFailed as error:
            span.error(str(error), error)
