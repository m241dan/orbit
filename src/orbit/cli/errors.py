from collections.abc import Callable, Iterator
from contextlib import contextmanager

import typer

from orbit.agent.api import INVALID_CONFIG, ConfigError


@contextmanager
def exit_on[E: Exception](*errors: type[E], message: Callable[[E], str] = str) -> Iterator[None]:
    try:
        yield
    except errors as exc:
        typer.echo(message(exc), err=True)
        raise typer.Exit(2) from None


def read_configured[T](read: Callable[[], T]) -> T:
    """What ``read`` reads from orbit's configuration; exits with status 2 if it's invalid."""
    with exit_on(ConfigError, message=lambda exc: f"{INVALID_CONFIG}{exc}"):
        return read()
