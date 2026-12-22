"""The protocol's JSON Schema, which says what every envelope looks like on the wire.

Run as ``python -m orbit.protocol.schema [path]`` to write it, by default to
``schema/protocol.schema.json``.
"""

import json
from argparse import ArgumentParser
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic.json_schema import models_json_schema

from orbit.protocol.envelope import CommandEnvelope, EventEnvelope
from orbit.protocol.names import PROTOCOL_VERSION

SCHEMA_PATH = Path("schema/protocol.schema.json")
"""Where the schema is written, relative to the current directory."""


def protocol_schema() -> dict[str, Any]:
    """One JSON Schema document accepting a command envelope or an event envelope, with every
    model under ``$defs``; its objects allow extra properties, as decoding does, and each
    message requires its ``type``, as the decoder's discriminator does."""
    refs, schema = models_json_schema(
        [(CommandEnvelope, "validation"), (EventEnvelope, "validation")],
        ref_template="#/$defs/{model}",
    )
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Orbit protocol",
        "x-protocol-version": PROTOCOL_VERSION,
        "oneOf": list(refs.values()),
        "$defs": {name: _tagged(model) for name, model in _open(schema["$defs"]).items()},
    }


def _open(node: Any) -> Any:
    """``node`` with every ``"additionalProperties": false`` left out."""
    if isinstance(node, list):
        return [_open(item) for item in node]
    if not isinstance(node, dict):
        return node
    return {key: _open(value) for key, value in node.items() if not _closes(key, value)}


def _closes(key: str, value: Any) -> bool:
    """Whether ``key`` and ``value`` forbid properties a schema doesn't declare."""
    return key == "additionalProperties" and value is False


def _tagged(model: dict[str, Any]) -> dict[str, Any]:
    """``model`` with ``type`` added to its required properties if it's a message, which is to
    say it has a constant ``type``."""
    if "const" not in model.get("properties", {}).get("type", {}):
        return model
    return {**model, "required": [*model.get("required", []), "type"]}


def choose_schema_path(arguments: Sequence[str]) -> Path:
    """The path the command line's ``arguments`` name after the program's own, or
    :data:`SCHEMA_PATH` if they name none.

    Raises ``SystemExit`` after printing the usage when they ask for help, or name an option or
    more than one path, so that nothing is written under an option's name.
    """
    parser = ArgumentParser(description="Write the protocol's JSON Schema.")
    parser.add_argument(
        "path", nargs="?", type=Path, default=SCHEMA_PATH, help=f"by default, {SCHEMA_PATH}"
    )
    chosen: Path = parser.parse_args(arguments[1:]).path
    return chosen


def write_schema(path: Path) -> None:
    """Writes the protocol's schema to ``path`` as sorted, indented JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(protocol_schema(), indent=2, sort_keys=True) + "\n")
