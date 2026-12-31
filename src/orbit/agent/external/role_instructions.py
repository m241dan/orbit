import stat
from collections.abc import Callable, Collection
from functools import partial
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.roles import names_file
from orbit.wording import word_error

OUTSIDE_CHECKOUT = "isn't inside the checkout."
NOT_A_REGULAR_FILE = "isn't a regular file."

type _ResolveText = Callable[[str], str]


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


def confirm_instructions(value: str, base: Path, checkout: Path) -> str:
    """``value`` as it is, once the file it names, if any, is a regular file inside
    ``checkout``, found by stat alone without opening it. Raises :class:`ConfigError`, naming
    the file as :func:`resolve_instructions` would, otherwise; a file outside ``checkout`` is
    refused alike whether or not it exists."""
    if not names_file(value):
        return value
    path = base / value
    target = path.resolve()
    if not target.is_relative_to(checkout.resolve()):
        raise ConfigError(f"{path}: {OUTSIDE_CHECKOUT}")
    try:
        mode = target.stat().st_mode
    except OSError as exc:
        raise ConfigError(f"{path}: {word_error(exc)}") from None
    if not stat.S_ISREG(mode):
        raise ConfigError(f"{path}: {NOT_A_REGULAR_FILE}")
    return value


def confirm_texts(data: dict[str, Any], base: Path, checkout: Path) -> dict[str, Any]:
    """``data`` as it is, once each of its roles' instructions and triggers' prompts that names
    a file passes :func:`confirm_instructions`. Raises :class:`ConfigError`, naming the role or
    trigger and the file, on the first that doesn't."""
    confirm = partial(confirm_instructions, base=base, checkout=checkout)
    roles = _resolve_texts_of(data, "roles", "instructions", confirm)
    return _resolve_texts_of(roles, "triggers", "prompt", confirm)


def with_instructions(
    data: dict[str, Any], base: Traversable, leave: Collection[str] = ()
) -> dict[str, Any]:
    """``data`` with its roles' instructions resolved from ``base``, but those of the roles in
    ``leave``, leaving what isn't text for validation to refuse. Raises :class:`ConfigError`,
    naming the role and the file, when a file can't be read."""
    return _resolve_texts_of(
        data, "roles", "instructions", partial(resolve_instructions, base=base), leave
    )


def with_prompts(data: dict[str, Any], base: Traversable) -> dict[str, Any]:
    """``data`` with its triggers' prompts resolved from ``base``, leaving what isn't text for
    validation to refuse. Raises :class:`ConfigError`, naming the trigger and the file, when a
    file can't be read."""
    return _resolve_texts_of(data, "triggers", "prompt", partial(resolve_instructions, base=base))


def _resolve_texts_of(
    data: dict[str, Any],
    table: str,
    field: str,
    resolve: _ResolveText,
    leave: Collection[str] = (),
) -> dict[str, Any]:
    entries = data.get(table)
    if not isinstance(entries, dict):
        return data
    resolved = {
        name: fields
        if name in leave
        else _with_file_text(f"{table}.{name}", fields, field, resolve)
        for name, fields in entries.items()
    }
    return {**data, table: resolved}


def _with_file_text(key: str, fields: Any, field: str, resolve: _ResolveText) -> Any:
    if not isinstance(fields, dict) or not isinstance(fields.get(field), str):
        return fields
    try:
        text = resolve(fields[field])
    except ConfigError as exc:
        raise ConfigError(f"{key}.{field}: {exc}") from None
    return {**fields, field: text}
