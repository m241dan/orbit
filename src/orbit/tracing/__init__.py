"""The tracing port: spans orbit's packages record what they do on, and gauges they report live
values through, whatever exports them.

It imports nothing of orbit's and only the standard library; ``NoTelemetry`` records nothing, and
``NoGauges`` reports nothing; ``SpanName``, ``RecordName``, ``SpanEventName``, ``AttributeKey``
and ``CommandOutcomeValue`` spell telemetry's vocabulary once; ``redact_text``, ``cut_text`` and
``prepare_body`` make text safe and small enough to send, and ``prepare_record`` a whole log
record; ``drop_unknown`` keeps the attributes that are known.
"""

from orbit.tracing.context import NoSpan, current_span, no_span, span_block, use_span
from orbit.tracing.names import (
    AttributeKey,
    CommandOutcomeValue,
    RecordName,
    SpanEventName,
    SpanName,
)
from orbit.tracing.noop import NoGauges, NoTelemetry
from orbit.tracing.port import (
    Attributes,
    AttributeValue,
    Carrier,
    Gauges,
    Reading,
    Severity,
    Span,
    SpanHandle,
    Telemetry,
    drop_unknown,
)
from orbit.tracing.redaction import (
    LARGEST_RECORD,
    OVERSIZE,
    PreparedRecord,
    cut_text,
    prepare_body,
    prepare_record,
    redact_text,
)

__all__ = [
    "LARGEST_RECORD",
    "OVERSIZE",
    "AttributeKey",
    "AttributeValue",
    "Attributes",
    "Carrier",
    "CommandOutcomeValue",
    "Gauges",
    "NoGauges",
    "NoSpan",
    "NoTelemetry",
    "PreparedRecord",
    "Reading",
    "RecordName",
    "Severity",
    "Span",
    "SpanEventName",
    "SpanHandle",
    "SpanName",
    "Telemetry",
    "current_span",
    "cut_text",
    "drop_unknown",
    "no_span",
    "prepare_body",
    "prepare_record",
    "redact_text",
    "span_block",
    "use_span",
]
