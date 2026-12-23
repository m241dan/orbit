from orbit.agent.application.ports import ConfigureRegistries, RuntimeFailed
from orbit.tracing import SpanName, Telemetry, no_span


async def set_registries(configure: ConfigureRegistries, telemetry: Telemetry) -> None:
    """Make the user's registries the runtime's with ``configure``; a refusal or a runtime failure
    marks the span failed rather than raising, so start-up goes on with the registries the runtime
    had."""
    with no_span(), telemetry.span(SpanName.HABITAT_REGISTRIES) as span:
        try:
            await configure()
        except RuntimeFailed as error:
            span.error(str(error), error)
