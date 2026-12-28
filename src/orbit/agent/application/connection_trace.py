from orbit.protocol import Hello
from orbit.tracing import (
    AttributeKey,
    AttributeValue,
    Span,
    SpanHandle,
    SpanName,
    Telemetry,
    no_span,
)


def connection_span(telemetry: Telemetry, peer: tuple[str, int] | None) -> SpanHandle:
    attributes: dict[str, AttributeValue] = {}
    if peer is not None:
        attributes = {"network.peer.address": peer[0], "network.peer.port": peer[1]}
    with no_span():
        return telemetry.start(SpanName.CONNECTION, attributes)


def heard(span: Span, hello: Hello, last_seq: int) -> None:
    span.set_attributes(
        {AttributeKey.CLIENT: hello.client, AttributeKey.PROTOCOL_VERSION: hello.protocol_version}
    )
    span.event("hello")
    if hello.since is not None:
        span.event(
            "reconnect",
            {
                AttributeKey.RECONNECT_SINCE: hello.since,
                AttributeKey.RECONNECT_GAP: last_seq - hello.since,
            },
        )


def attached(span: Span, workspace: str, session: str) -> None:
    span.event("attach", {AttributeKey.WORKSPACE_ID: workspace, AttributeKey.SESSION_ID: session})


def detached(span: Span) -> None:
    span.event("detach")


def closed(span: Span, code: int, reason: str) -> None:
    span.event("close", {AttributeKey.CLOSE_CODE: code, AttributeKey.CLOSE_REASON: reason})
