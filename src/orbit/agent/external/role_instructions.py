from collections.abc import Collection
from importlib.resources.abc import Traversable
from typing import Any

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.roles import names_file
from orbit.wording import word_error


def resolve_instructions(value: str, base: Traversable) -> str:
    """Raises :class:`ConfigError`, naming the file, when the file ``value`` names can't be
    read."""
    if not names_file(value):
        return value
    path = base / value
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: {word_error(exc)}") from None


def with_instructions(
    data: dict[str, Any], base: Traversable, leave: Collection[str] = ()
) -> dict[str, Any]:
    """``data`` with its roles' instructions resolved from ``base``, but those of the roles in
    ``leave``, leaving what isn't text for validation to refuse. Raises :class:`ConfigError`,
    naming the role and the file, when a file can't be read."""
    roles = data.get("roles")
    if not isinstance(roles, dict):
        return data
    resolved = {
        name: fields
        if name in leave
        else _with_file_text(f"roles.{name}", fields, "instructions", base)
        for name, fields in roles.items()
    }
    return {**data, "roles": resolved}


def with_prompts(data: dict[str, Any], base: Traversable) -> dict[str, Any]:
    """``data`` with its triggers' prompts resolved from ``base``, leaving what isn't text for
    validation to refuse. Raises :class:`ConfigError`, naming the trigger and the file, when a
    file can't be read."""
    triggers = data.get("triggers")
    if not isinstance(triggers, dict):
        return data
    resolved = {
        name: _with_file_text(f"triggers.{name}", fields, "prompt", base)
        for name, fields in triggers.items()
    }
    return {**data, "triggers": resolved}


def _with_file_text(key: str, fields: Any, field: str, base: Traversable) -> Any:
    if not isinstance(fields, dict) or not isinstance(fields.get(field), str):
        return fields
    try:
        text = resolve_instructions(fields[field], base)
    except ConfigError as exc:
        raise ConfigError(f"{key}.{field}: {exc}") from None
    return {**fields, field: text}
