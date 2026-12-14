"""The run containers a previous orbit left: removed as orbit starts, before any run, so none
outlives the orbit that started it, a runtime failure recorded rather than raised."""

from orbit.agent.application.ports import PruneContainers, RuntimeFailed
from orbit.agent.domain.containers import RUN_LABELS
from orbit.tracing import SpanName, Telemetry, no_span


async def remove_leftovers(prune: PruneContainers, telemetry: Telemetry) -> None:
    """Remove every container carrying :data:`RUN_LABELS` with ``prune``, in an
    ``orbit.habitat.prune`` span of ``telemetry`` starting its own trace; a runtime failure
    marks the span failed rather than raising, so start-up goes on and runs fail as the runtime
    does."""
    with no_span(), telemetry.span(SpanName.HABITAT_PRUNE) as span:
        try:
            await prune(RUN_LABELS)
        except RuntimeFailed as error:
            span.error(str(error), error)
