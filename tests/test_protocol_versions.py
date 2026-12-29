import functools
import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, ValidationError

from orbit.agent.domain.previous_version import ProtocolSupport, convert_for_previous_version
from orbit.protocol.deprecated import DEPRECATED_MESSAGES, REMOVED_MESSAGES, RemovedMessage
from orbit.protocol.envelope import EventEnvelope
from orbit.protocol.models import _Message
from orbit.protocol.names import (
    PROTOCOL_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
    is_due_for_removal,
    list_supported_versions,
    word_unsupported_version,
)
from orbit.protocol.schema import protocol_schema
from orbit.protocol.wire import decode_command, encode
from tests.protocol_examples import EVENTS

READS = ["schema/protocol-*.json"]
SCHEMA_FOLDER = Path(__file__).parent.parent / "schema"
PREVIOUS_PROTOCOL_VERSION = PROTOCOL_VERSION - 1


def find_schema_file(version: int) -> Path:
    return SCHEMA_FOLDER / f"protocol-{version}.schema.json"


def find_commands_file(version: int) -> Path:
    return SCHEMA_FOLDER / f"protocol-{version}.commands.json"


@functools.cache
def load_frozen_schema(version: int) -> dict[str, Any]:
    schema: dict[str, Any] = json.loads(find_schema_file(version).read_text())
    return schema


@functools.cache
def build_frozen_validator(version: int) -> Draft202012Validator:
    return Draft202012Validator(load_frozen_schema(version))


@functools.cache
def build_live_schema() -> dict[str, Any]:
    return protocol_schema()


def load_frozen_commands(version: int) -> list[dict[str, Any]]:
    commands: list[dict[str, Any]] = json.loads(find_commands_file(version).read_text())
    return commands


def list_exempt_names(
    version: int,
    deprecated: Mapping[type[_Message], int] = DEPRECATED_MESSAGES,
    removed: Iterable[RemovedMessage] = REMOVED_MESSAGES,
) -> frozenset[str]:
    return frozenset(
        {
            *(
                message.__name__
                for message, deprecated_in in deprecated.items()
                if deprecated_in < version
            ),
            *(message.name for message in removed if message.deprecated_in < version),
        }
    )


def list_exempt_types(
    version: int,
    deprecated: Mapping[type[_Message], int] = DEPRECATED_MESSAGES,
    removed: Iterable[RemovedMessage] = REMOVED_MESSAGES,
) -> frozenset[str]:
    return frozenset(
        {
            *(
                str(message.model_fields["type"].default)
                for message, deprecated_in in deprecated.items()
                if deprecated_in < version
            ),
            *(message.type for message in removed if message.deprecated_in < version),
        }
    )


def list_payload_names(schema: dict[str, Any], envelope: str) -> list[str]:
    payload = schema["$defs"][envelope]["properties"]["payload"]
    return [option["$ref"].removeprefix("#/$defs/") for option in payload["oneOf"]]


def list_payload_types(schema: dict[str, Any], envelope: str) -> set[str]:
    defs = schema["$defs"]
    return {
        defs[name]["properties"]["type"]["const"] for name in list_payload_names(schema, envelope)
    }


def list_message_names(schema: dict[str, Any], version: int) -> set[str]:
    names = {
        *list_payload_names(schema, "CommandEnvelope"),
        *list_payload_names(schema, "EventEnvelope"),
    }
    return names - list_exempt_names(version)


def collect_allowed(node: dict[str, Any]) -> set[Any]:
    values = {*node.get("enum", ()), *((node["const"],) if "const" in node else ())}
    items = node.get("items")
    nested = [*node.get("anyOf", ()), *node.get("oneOf", ()), *([items] if items else ())]
    return values.union(*(collect_allowed(child) for child in nested))


def is_widened(frozen: dict[str, Any], today: dict[str, Any]) -> bool:
    allowed = collect_allowed(frozen)
    today_allowed = collect_allowed(today)
    return bool(allowed) and not (today_allowed and today_allowed <= allowed)


def find_widened_fields(name: str, frozen: dict[str, Any], today: dict[str, Any]) -> Iterator[str]:
    if is_widened(frozen, today):
        yield name
    today_fields = today.get("properties", {})
    for field, frozen_field in frozen.get("properties", {}).items():
        if field not in today_fields:
            yield f"{name}.{field} (removed)"
        elif is_widened(frozen_field, today_fields[field]):
            yield f"{name}.{field}"


def list_current_definitions() -> dict[str, dict[str, Any]]:
    exempt = list_exempt_names(PROTOCOL_VERSION)
    definitions: dict[str, dict[str, Any]] = load_frozen_schema(PROTOCOL_VERSION)["$defs"]
    return {name: node for name, node in definitions.items() if name not in exempt}


def send_example(example: EventEnvelope, version: int) -> EventEnvelope:
    convert = ProtocolSupport().convert
    payload = example.payload
    sent = convert_for_previous_version(payload, convert) if version < PROTOCOL_VERSION else payload
    return example.model_copy(update={"payload": sent})


def list_event_examples(version: int) -> list[dict[str, Any]]:
    encoded: list[dict[str, Any]] = [
        json.loads(encode(send_example(example, version))) for example in EVENTS
    ]
    return [
        example
        for example in encoded
        if example["payload"]["type"] not in list_exempt_types(version)
    ]


def list_required_fields(schema: dict[str, Any], message_type: str) -> list[str]:
    defs = schema["$defs"]
    return [
        field
        for name in list_payload_names(schema, "EventEnvelope")
        if defs[name]["properties"]["type"]["const"] == message_type
        for field in defs[name].get("required", [])
        if field != "type"
    ]


def check_event_example(version: int, example: dict[str, Any]) -> None:
    if example["payload"]["type"] in list_payload_types(
        load_frozen_schema(version), "EventEnvelope"
    ):
        build_frozen_validator(version).validate(example)


@pytest.mark.parametrize("version", SUPPORTED_PROTOCOL_VERSIONS)
@pytest.mark.parametrize("find_file", [find_schema_file, find_commands_file])
def test_every_supported_version_has_its_frozen_files(
    version: int, find_file: Callable[[int], Path]
) -> None:
    path = find_file(version)

    assert path.is_file(), (
        f"{path.relative_to(SCHEMA_FOLDER.parent)} is missing: a change raising PROTOCOL_VERSION "
        "freezes the new version's schema and commands files"
    )


@pytest.mark.parametrize("version", SUPPORTED_PROTOCOL_VERSIONS)
def test_every_frozen_command_still_decodes(version: int) -> None:
    exempt = list_exempt_types(version)
    commands = [
        command
        for command in load_frozen_commands(version)
        if command["payload"]["type"] not in exempt
    ]

    decoded = [decode_command(json.dumps(command)) for command in commands]

    assert [envelope.payload.type for envelope in decoded] == [
        command["payload"]["type"] for command in commands
    ]


@pytest.mark.parametrize("version", SUPPORTED_PROTOCOL_VERSIONS)
def test_frozen_commands_cover_every_command_of_their_version(version: int) -> None:
    schema = load_frozen_schema(version)
    exempt = list_exempt_types(version)

    fixture_types = {command["payload"]["type"] for command in load_frozen_commands(version)}

    assert fixture_types - exempt == list_payload_types(schema, "CommandEnvelope") - exempt


@pytest.mark.parametrize("version", SUPPORTED_PROTOCOL_VERSIONS)
def test_every_event_example_validates_under_the_frozen_schema(version: int) -> None:
    for example in list_event_examples(version):
        check_event_example(version, example)


def test_frozen_schema_skips_an_event_type_it_does_not_have() -> None:
    example: dict[str, Any] = json.loads(encode(EVENTS[0]))
    example["payload"] = {"type": "from_a_newer_version", "anything": 1}

    check_event_example(PROTOCOL_VERSION, example)


def test_every_definition_of_the_current_version_is_still_in_the_schema() -> None:
    today = build_live_schema()["$defs"]

    assert sorted(set(list_current_definitions()) - set(today)) == []


def test_no_field_of_the_current_version_is_removed_or_widened() -> None:
    today = build_live_schema()["$defs"]
    kept = {name: node for name, node in list_current_definitions().items() if name in today}

    changed = [
        field
        for name, node in kept.items()
        for field in find_widened_fields(name, node, today[name])
    ]

    assert changed == []


def test_every_message_of_the_previous_version_is_still_in_the_schema() -> None:
    if PREVIOUS_PROTOCOL_VERSION not in SUPPORTED_PROTOCOL_VERSIONS:
        pytest.skip(f"version {PREVIOUS_PROTOCOL_VERSION} is older than any supported version")
    frozen = load_frozen_schema(PREVIOUS_PROTOCOL_VERSION)
    today = build_live_schema()["$defs"]

    missing = list_message_names(frozen, PREVIOUS_PROTOCOL_VERSION) - set(today)

    assert sorted(missing) == []


@pytest.mark.parametrize(
    ("frozen", "today", "widened"),
    [
        ({"enum": ["a", "b"]}, {"enum": ["a"]}, False),
        ({"enum": ["a"]}, {"enum": ["a", "b"]}, True),
        ({"anyOf": [{"const": "a"}, {"type": "null"}]}, {"const": "a"}, False),
        ({"items": {"enum": ["a"]}}, {"items": {"enum": ["a", "c"]}}, True),
        ({"oneOf": [{"const": 1}]}, {"type": "integer"}, True),
        ({"type": "string"}, {"enum": ["a"]}, False),
    ],
)
def test_a_field_is_widened_only_when_it_allows_a_value_it_did_not(
    frozen: dict[str, Any], today: dict[str, Any], widened: bool
) -> None:
    assert is_widened(frozen, today) == widened


def test_a_message_deprecated_before_a_version_is_exempt_from_it() -> None:
    assert "TasksChanged" in list_exempt_names(8)
    assert "tasks_changed" in list_exempt_types(8)
    assert "TasksChanged" not in list_exempt_names(7)


def test_a_removed_deprecated_message_stays_exempt_from_versions_after_it() -> None:
    removed = (RemovedMessage(name="TasksChanged", type="tasks_changed", deprecated_in=7),)

    assert "TasksChanged" in list_exempt_names(8, {}, removed)
    assert "tasks_changed" in list_exempt_types(8, {}, removed)
    assert "TasksChanged" not in list_exempt_names(7, {}, removed)
    assert "tasks_changed" not in list_exempt_types(7, {}, removed)


def build_envelope_schema(*names: str) -> dict[str, Any]:
    def build_envelope(group: tuple[str, ...]) -> dict[str, Any]:
        return {
            "properties": {"payload": {"oneOf": [{"$ref": f"#/$defs/{name}"} for name in group]}}
        }

    return {
        "$defs": {
            "CommandEnvelope": build_envelope(names[:1]),
            "EventEnvelope": build_envelope(names[1:]),
        }
    }


@pytest.mark.parametrize(
    ("version", "names"),
    [(7, {"Attach", "TasksChanged", "TaskListChanged"}), (8, {"Attach", "TaskListChanged"})],
)
def test_the_message_names_of_a_version_leave_out_those_deprecated_before_it(
    version: int, names: set[str]
) -> None:
    schema = build_envelope_schema("Attach", "TasksChanged", "TaskListChanged")

    assert list_message_names(schema, version) == names


@pytest.mark.parametrize(
    ("frozen", "today", "changed"),
    [
        (
            {"properties": {"f": {"type": "string"}, "g": {"type": "string"}}},
            {"properties": {"g": {"type": "string"}}},
            ["X.f (removed)"],
        ),
        ({"enum": ["a"]}, {"enum": ["a", "b"]}, ["X"]),
        (
            {"properties": {"f": {"enum": ["a"]}}},
            {"properties": {"f": {"enum": ["a", "b"]}}},
            ["X.f"],
        ),
        (
            {"enum": ["a"], "properties": {"f": {"const": 1}}},
            {"enum": ["a"], "properties": {"f": {"const": 1}, "g": {"type": "string"}}},
            [],
        ),
    ],
)
def test_a_definition_reports_each_field_removed_or_widened_and_itself_when_widened(
    frozen: dict[str, Any], today: dict[str, Any], changed: list[str]
) -> None:
    assert list(find_widened_fields("X", frozen, today)) == changed


def test_an_event_example_breaking_its_frozen_schema_fails_validation() -> None:
    schema = load_frozen_schema(PROTOCOL_VERSION)
    example, field = next(
        (example, field)
        for example in list_event_examples(PROTOCOL_VERSION)
        for field in list_required_fields(schema, example["payload"]["type"])
    )
    broken = {
        **example,
        "payload": {key: value for key, value in example["payload"].items() if key != field},
    }

    with pytest.raises(ValidationError):
        check_event_example(PROTOCOL_VERSION, broken)


@pytest.mark.parametrize(
    ("current", "supported"),
    [(7, (7,)), (8, (7, 8)), (9, (8, 9))],
)
def test_a_server_speaks_its_version_and_the_one_before_never_older_than_seven(
    current: int, supported: tuple[int, ...]
) -> None:
    assert list_supported_versions(current) == supported


@pytest.mark.parametrize(
    ("deprecated_in", "version", "due"),
    [
        (7, 7, False),
        (7, 8, False),
        (7, 9, True),
        (7, 10, True),
        (8, 8, False),
        (8, 9, False),
        (8, 10, True),
        (6, 7, True),
        (5, 7, True),
        (7, 6, True),
    ],
)
def test_a_deprecated_message_is_due_for_removal_once_no_supported_version_has_it(
    deprecated_in: int, version: int, due: bool
) -> None:
    assert is_due_for_removal(deprecated_in, version) == due


def test_a_message_is_due_for_removal_exactly_when_every_supported_version_is_newer() -> None:
    versions = range(5, 12)

    mismatched = [
        (deprecated_in, version)
        for deprecated_in in versions
        for version in versions
        if is_due_for_removal(deprecated_in, version)
        != all(deprecated_in < supported for supported in list_supported_versions(version))
    ]

    assert mismatched == []


def test_this_orbit_speaks_only_version_seven() -> None:
    assert SUPPORTED_PROTOCOL_VERSIONS == (7,)


@pytest.mark.parametrize(
    ("version", "supported", "message"),
    [
        (6, (7,), "Protocol version 6 isn't supported; this orbit speaks version 7."),
        (9, (7, 8), "Protocol version 9 isn't supported; this orbit speaks versions 7 and 8."),
        (1, (7, 8), "Protocol version 1 isn't supported; this orbit speaks versions 7 and 8."),
    ],
)
def test_an_unsupported_version_is_named_with_the_versions_this_orbit_speaks(
    version: int, supported: tuple[int, ...], message: str
) -> None:
    assert word_unsupported_version(version, supported) == message
