"""The registries the habitat runtime pulls images through: set from the user config's
``[images]`` as a control plane starts, a refusal or failure recorded rather than raised."""

from orbit.agent.application.ports import ConfigureRegistries, RuntimeFailed
from orbit.tracing import SpanName, Telemetry, no_span


async def set_registries(configure: ConfigureRegistries, telemetry: Telemetry) -> None:
    """Make the user's registries the runtime's with ``configure``, in an
    ``orbit.habitat.registries`` span of ``telemetry`` starting its own trace; a refusal or a
    runtime failure marks the span failed rather than raising, so start-up goes on and pulls go
    through the registries the runtime had."""
    with no_span(), telemetry.span(SpanName.HABITAT_REGISTRIES) as span:
        try:
            await configure()
        except RuntimeFailed as error:
            span.error(str(error), error)
