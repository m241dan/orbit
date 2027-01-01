import json
from typing import Any, get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from orbit.protocol import (
    AddTask,
    AnswerScenario,
    ApproveScenarios,
    AutoEnded,
    BatchDeleted,
    Command,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    Event,
    EventEnvelope,
    FireTrigger,
    HabitatChanged,
    Hello,
    HistoryPage,
    Notice,
    ProtocolError,
    RetireScenarios,
    SendMessage,
    Snapshot,
    TasksChanged,
    TaskSpec,
    TaskState,
    Welcome,
    decode_command,
    decode_event,
    encode,
)
from orbit.protocol.models import message_types
from tests.protocol_examples import EXAMPLES

_JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=12),
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=8), children, max_size=3)
    ),
    max_leaves=12,
)


def build_payloads(union: Any) -> st.SearchStrategy[dict[str, Any]]:
    fields = sorted(
        {
            name
            for member in members(union)
            if issubclass(member, BaseModel)
            for name in member.model_fields
        }
    )
    return st.builds(
        lambda kind, rest: {**rest, "type": kind},
        st.sampled_from(sorted(message_types(union))),
        st.dictionaries(st.sampled_from(fields) | st.text(max_size=8), _JSON_VALUES, max_size=4),
    )


def build_envelope_texts(union: Any) -> st.SearchStrategy[str]:
    envelopes = st.dictionaries(
        st.sampled_from(["command_id", "seq", "session", "workspace", "traceparent", "x"]),
        _JSON_VALUES,
        max_size=4,
    )
    return st.builds(
        lambda envelope, payload: json.dumps({**envelope, "payload": payload}),
        envelopes,
        build_payloads(union) | _JSON_VALUES,
    )


def build_texts(union: Any) -> st.SearchStrategy[str]:
    return st.one_of(
        st.text(max_size=40), _JSON_VALUES.map(json.dumps), build_envelope_texts(union)
    )


_SESSIONS = st.none() | st.text(max_size=8)

_COMMANDS = st.one_of(
    st.from_type(Hello),
    st.from_type(AnswerScenario),
    st.from_type(FireTrigger),
    st.builds(
        SendMessage,
        agent=st.text(min_size=1, max_size=8),
        text=st.text(min_size=1, max_size=40).filter(str.strip),
    ),
    st.builds(
        ApproveScenarios,
        scenario_ids=st.lists(st.integers(min_value=1), min_size=1, max_size=3).map(tuple),
    ),
    st.builds(
        RetireScenarios,
        scenario_ids=st.lists(st.integers(min_value=1), min_size=1, max_size=3).map(tuple),
    ),
)

_EVENTS = st.one_of(
    *(
        st.from_type(kind)
        for kind in (Notice, CommandAccepted, CommandRefused, BatchDeleted, AutoEnded, Welcome)
    )
)


def members(union: Any) -> set[type]:
    return set(get_args(get_args(union)[0]))


def test_every_command_and_event_has_an_example() -> None:
    covered = {type(example.payload) for example in EXAMPLES}

    assert members(Command) | members(Event) <= covered


def test_commands_are_examples_in_command_envelopes() -> None:
    for example in EXAMPLES:
        expected = CommandEnvelope if type(example.payload) in members(Command) else EventEnvelope
        assert type(example) is expected


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda example: example.payload.type)
def test_every_example_decodes_to_what_was_encoded(
    example: CommandEnvelope | EventEnvelope,
) -> None:
    decode = decode_command if isinstance(example, CommandEnvelope) else decode_event

    assert decode(encode(example)) == example


def test_encode_writes_nulls_compactly() -> None:
    text = encode(EventEnvelope(seq=1, payload=Notice(message="hi")))

    assert '"traceparent":null' in text
    assert ", " not in text
    assert ": " not in text


def test_encode_writes_defaults() -> None:
    text = encode(EventEnvelope(seq=1, payload=Notice(message="hi")))

    assert '"workspace":null' in text and '"session":null' in text


TASK_LIST = (
    '{"seq":1,"extra":true,"payload":{"type":"tasks_changed","new":1,'
    '"tasks":[{"id":"t1","task":{"prompt":"Go","later":2},"later":3}]}}'
)


def test_decode_event_drops_fields_it_doesnt_know() -> None:
    expected = EventEnvelope(
        seq=1, payload=TasksChanged(tasks=(TaskState(id="t1", task=TaskSpec(prompt="Go")),))
    )

    assert decode_event(TASK_LIST) == expected


def test_messages_built_in_process_still_refuse_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="extra"):
        TaskState.model_validate({"id": "t1", "task": {"prompt": "Go"}, "later": 3})


def test_envelopes_validated_without_the_wire_context_still_refuse_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="extra"):
        EventEnvelope.model_validate_json(TASK_LIST)


def test_decode_event_keeps_an_auto_outcome_it_doesnt_know() -> None:
    text = (
        '{"seq":1,"payload":{"type":"auto_ended","outcome":"some_future_reason",'
        '"phases":3,"summary":""}}'
    )

    expected = EventEnvelope(
        seq=1, payload=AutoEnded(outcome="some_future_reason", phases=3, summary="")
    )
    assert decode_event(text) == expected


def test_a_habitat_without_its_optional_fields_decodes_with_none_for_them() -> None:
    text = (
        '{"seq":1,"payload":{"type":"habitat_changed","workspace_id":"w1","state":"building",'
        '"source":"builder"}}'
    )
    expected = HabitatChanged(workspace_id="w1", state="building", source="builder")

    assert decode_event(text) == EventEnvelope(seq=1, payload=expected)


def test_a_snapshot_without_a_habitat_decodes_with_none() -> None:
    snapshot = next(e.payload for e in EXAMPLES if isinstance(e.payload, Snapshot))
    data = json.loads(encode(EventEnvelope(seq=1, payload=snapshot)))
    del data["payload"]["habitat"]

    decoded = decode_event(json.dumps(data))

    assert decoded is not None and isinstance(decoded.payload, Snapshot)
    assert decoded.payload.habitat is None
    assert snapshot.habitat is not None


def test_a_snapshot_without_scenarios_decodes_with_none() -> None:
    snapshot = next(e.payload for e in EXAMPLES if isinstance(e.payload, Snapshot))
    data = json.loads(encode(EventEnvelope(seq=1, payload=snapshot)))
    del data["payload"]["scenarios"]

    decoded = decode_event(json.dumps(data))

    assert decoded is not None and isinstance(decoded.payload, Snapshot)
    assert decoded.payload.scenarios == ()
    assert snapshot.scenarios != ()


def test_decode_event_skips_an_unknown_event_type() -> None:
    assert decode_event('{"seq":1,"payload":{"type":"something_new","x":1}}') is None


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        '{"seq":1,"payload":{"type":"notice"}}',
        '{"seq":1,"payload":{"message":"untyped"}}',
        '{"seq":1,"payload":"notice"}',
    ],
)
def test_decode_event_refuses_what_isnt_a_valid_event(text: str) -> None:
    with pytest.raises(ProtocolError) as caught:
        decode_event(text)

    assert caught.value.command_id is None
    assert not caught.value.unknown


def test_a_protocol_error_says_what_went_wrong() -> None:
    with pytest.raises(ProtocolError) as caught:
        decode_event("[]")

    assert caught.value.message == str(caught.value)
    assert "object" in caught.value.message


def test_decode_command_reads_a_command() -> None:
    text = '{"command_id":"c1","payload":{"type":"run_tasks"},"extra":1}'

    assert decode_command(text).command_id == "c1"


def decoded_task(task: dict[str, Any]) -> TaskSpec:
    text = json.dumps({"command_id": "c", "payload": {"type": "add_task", "task": task}})
    payload = decode_command(text).payload
    assert isinstance(payload, AddTask)
    return payload.task


def test_a_decoded_add_task_without_settings_leaves_them_unset() -> None:
    assert "settings" not in decoded_task({"prompt": "x"}).model_fields_set


def test_a_decoded_add_task_with_empty_settings_counts_them_as_given() -> None:
    assert "settings" in decoded_task({"prompt": "x", "settings": {}}).model_fields_set


def test_an_invalid_known_command_carries_its_command_id() -> None:
    with pytest.raises(ProtocolError) as caught:
        decode_command('{"command_id":"c1","payload":{"type":"send_message","agent":"x"}}')

    assert caught.value.command_id == "c1"
    assert not caught.value.unknown


def refusal_of(payload: dict[str, Any]) -> str:
    with pytest.raises(ProtocolError) as caught:
        decode_command(json.dumps({"command_id": "c1", "payload": payload}))
    return caught.value.message


STAGES = [{"title": "Map", "goal": "Map it."}]


def test_an_invalid_command_names_the_field_counted_from_the_command() -> None:
    message = refusal_of({"type": "start_batch", "spec": {"stages": STAGES}})

    assert message == "spec.name: Field required"


def test_an_invalid_command_says_what_pydantic_says_of_the_value_without_echoing_it() -> None:
    spec = {"name": "sweep", "parallel": 1.5, "stages": STAGES}

    assert refusal_of({"type": "start_batch", "spec": spec}) == (
        "spec.parallel: Input should be a valid integer, got a number with a fractional part"
    )


def test_each_problem_of_an_invalid_command_gets_a_line() -> None:
    message = refusal_of({"type": "start_batch", "spec": {"parallel": 1.5}})

    assert message.splitlines() == [
        "spec.name: Field required",
        "spec.parallel: Input should be a valid integer, got a number with a fractional part",
    ]


def test_a_problem_outside_the_command_keeps_its_whole_path() -> None:
    with pytest.raises(ProtocolError) as caught:
        decode_command('{"command_id":"c1","session":5,"payload":{"type":"run_tasks"}}')

    assert caught.value.message == "session: Input should be a valid string"


def test_a_payload_that_isnt_an_object_is_named_the_payload() -> None:
    with pytest.raises(ProtocolError) as caught:
        decode_command('{"command_id":"c1","payload":3}')

    assert caught.value.message.startswith("payload: Input should be a valid dictionary")


def test_an_unknown_command_type_is_marked_unknown() -> None:
    with pytest.raises(ProtocolError) as caught:
        decode_command('{"command_id":"c1","payload":{"type":"something_new"}}')

    assert caught.value.command_id == "c1"
    assert caught.value.unknown


@pytest.mark.parametrize(
    "text",
    [
        '{"payload":{"type":"run_tasks"}}',
        '{"command_id":"","payload":{"type":"run_tasks"}}',
        '{"command_id":5,"payload":{"type":"run_tasks"}}',
        "not json",
    ],
)
def test_a_command_without_a_readable_command_id_has_none(text: str) -> None:
    with pytest.raises(ProtocolError) as caught:
        decode_command(text)

    assert caught.value.command_id is None


UNKNOWN_ENVELOPE: dict[str, Any] = {"seq": 9, "payload": {"type": "something_new", "x": 1}}
MALFORMED_ENVELOPE: dict[str, Any] = {"seq": 9, "payload": {"type": "notice"}}
NESTED_FIELDS = {"snapshot": "transcript", "history_page": "events"}


def example_of(kind: str) -> EventEnvelope:
    return next(
        example
        for example in EXAMPLES
        if isinstance(example, EventEnvelope) and example.payload.type == kind
    )


def with_nested(kind: str, nested: dict[str, Any]) -> tuple[EventEnvelope, dict[str, Any]]:
    example = example_of(kind)
    data = example.model_dump(mode="json")
    data["payload"][NESTED_FIELDS[kind]].insert(0, nested)
    return example, data


@pytest.mark.parametrize("kind", NESTED_FIELDS)
def test_decode_event_drops_nested_envelopes_of_unknown_types(kind: str) -> None:
    example, data = with_nested(kind, UNKNOWN_ENVELOPE)

    decoded = decode_event(json.dumps(data))

    assert decoded is not None
    assert decoded.model_dump() == example.model_dump()


@pytest.mark.parametrize("kind", NESTED_FIELDS)
def test_decode_event_refuses_a_malformed_nested_event_of_a_known_type(kind: str) -> None:
    _, data = with_nested(kind, MALFORMED_ENVELOPE)

    with pytest.raises(ProtocolError):
        decode_event(json.dumps(data))


@pytest.mark.parametrize("kind", NESTED_FIELDS)
def test_nested_unknown_types_still_fail_without_the_wire_context(kind: str) -> None:
    _, data = with_nested(kind, UNKNOWN_ENVELOPE)

    with pytest.raises(ValidationError, match="something_new"):
        EventEnvelope.model_validate(data)


@pytest.mark.parametrize("kind", NESTED_FIELDS)
def test_decode_event_refuses_a_nested_envelope_that_isnt_an_object(kind: str) -> None:
    _, data = with_nested(kind, {})
    data["payload"][NESTED_FIELDS[kind]][0] = "notice"

    with pytest.raises(ProtocolError):
        decode_event(json.dumps(data))


@pytest.mark.parametrize("kind", NESTED_FIELDS)
def test_decode_event_refuses_nested_envelopes_that_arent_a_list(kind: str) -> None:
    _, data = with_nested(kind, {})
    data["payload"][NESTED_FIELDS[kind]] = "events"

    with pytest.raises(ProtocolError):
        decode_event(json.dumps(data))


def decoded_payload(kind: str, envelopes: list[dict[str, Any]]) -> Snapshot | HistoryPage:
    data = example_of(kind).model_dump(mode="json")
    data["payload"][NESTED_FIELDS[kind]] = envelopes
    decoded = decode_event(json.dumps(data))
    assert decoded is not None
    assert isinstance(decoded.payload, Snapshot | HistoryPage)
    return decoded.payload


def unknown_at(seq: int) -> dict[str, Any]:
    return {**UNKNOWN_ENVELOPE, "seq": seq}


def known_at(seq: int) -> dict[str, Any]:
    return {"seq": seq, "payload": {"type": "notice", "message": "hi"}}


@pytest.mark.parametrize("kind", NESTED_FIELDS)
def test_decoding_remembers_the_oldest_seq_among_dropped_envelopes(kind: str) -> None:
    payload = decoded_payload(kind, [unknown_at(4), unknown_at(6)])

    assert payload.oldest_seq == 4


@pytest.mark.parametrize("kind", NESTED_FIELDS)
def test_the_oldest_seq_counts_kept_and_dropped_envelopes(kind: str) -> None:
    assert decoded_payload(kind, [unknown_at(4), known_at(6)]).oldest_seq == 4
    assert decoded_payload(kind, [known_at(3), unknown_at(4)]).oldest_seq == 3


@pytest.mark.parametrize("kind", NESTED_FIELDS)
def test_a_dropped_envelope_without_a_readable_seq_is_not_counted(kind: str) -> None:
    unreadable = {**UNKNOWN_ENVELOPE, "seq": "soon"}

    assert decoded_payload(kind, [unreadable, unknown_at(5)]).oldest_seq == 5
    assert decoded_payload(kind, [unreadable]).oldest_seq is None


@pytest.mark.parametrize("kind", NESTED_FIELDS)
def test_without_envelopes_on_the_wire_there_is_no_oldest_seq(kind: str) -> None:
    assert decoded_payload(kind, []).oldest_seq is None


@pytest.mark.parametrize("kind", NESTED_FIELDS)
def test_the_remembered_seq_leaves_the_encoded_json_unchanged(kind: str) -> None:
    data = example_of(kind).model_dump(mode="json")
    data["payload"][NESTED_FIELDS[kind]] = [unknown_at(4)]
    decoded = decode_event(json.dumps(data))

    assert decoded is not None
    assert json.loads(encode(decoded))["payload"] == {**data["payload"], NESTED_FIELDS[kind]: []}


@given(build_texts(Command))
def test_any_text_decodes_to_a_command_or_is_refused_with_a_protocol_error(text: str) -> None:
    try:
        envelope = decode_command(text)
    except ProtocolError:
        return
    assert isinstance(envelope, CommandEnvelope)


@given(build_texts(Event))
def test_any_text_decodes_to_an_event_or_none_or_is_refused_with_a_protocol_error(
    text: str,
) -> None:
    try:
        envelope = decode_event(text)
    except ProtocolError:
        return
    assert envelope is None or isinstance(envelope, EventEnvelope)


@given(
    command_id=st.text(min_size=1, max_size=8),
    session=_SESSIONS,
    workspace=_SESSIONS,
    payload=_COMMANDS,
)
def test_an_encoded_command_decodes_to_the_same_command(
    command_id: str, session: str | None, workspace: str | None, payload: Command
) -> None:
    envelope = CommandEnvelope(
        command_id=command_id, session=session, workspace=workspace, payload=payload
    )

    assert decode_command(encode(envelope)) == envelope


@given(seq=st.integers(min_value=1), session=_SESSIONS, payload=_EVENTS)
def test_an_encoded_event_decodes_to_the_same_event(
    seq: int, session: str | None, payload: Event
) -> None:
    envelope = EventEnvelope(seq=seq, session=session, payload=payload)

    assert decode_event(encode(envelope)) == envelope
