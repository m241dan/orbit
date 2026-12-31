import tomllib
from collections.abc import Callable
from importlib.resources.abc import Traversable
from typing import Any

from orbit.agent.domain.config_errors import ConfigError
from orbit.wording import word_error


def read_toml[T](path: Traversable, load: Callable[[dict[str, Any]], T]) -> T:
    """Raises :class:`ConfigError`, naming the file, if ``path`` can't be read or is invalid."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: {word_error(exc)}") from None
    return load_toml(text, str(path), load)


def load_toml[T](text: str, name: str, load: Callable[[dict[str, Any]], T]) -> T:
    """Raises :class:`ConfigError`, naming the file ``name``, if ``text`` is invalid."""
    try:
        return load(tomllib.loads(text))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, ConfigError) as exc:
        raise ConfigError(f"{name}: {word_error(exc)}") from None
