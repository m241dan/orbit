"""The run containers an orbit's previous run left: removed as it starts, before any run, so
none outlives the orbit that started it, a runtime failure recorded rather than raised."""

from orbit.agent.application.ports import PruneContainers, RuntimeFailed
from orbit.agent.domain.containers import label_run
from orbit.tracing import SpanName, Telemetry, no_span


async def remove_leftovers(prune: PruneContainers, orbit_id: str, telemetry: Telemetry) -> None:
    """Remove every container labelled as a run of the orbit ``orbit_id``, as
    :func:`label_run` says, with ``prune``, leaving other orbits' runs running, in an
    ``orbit.habitat.prune`` span of ``telemetry`` starting its own trace; a runtime failure
    marks the span failed rather than raising, so start-up goes on and runs fail as the runtime
    does."""
    with no_span(), telemetry.span(SpanName.HABITAT_PRUNE) as span:
        try:
            await prune(label_run(orbit_id))
        except RuntimeFailed as error:
            span.error(str(error), error)
