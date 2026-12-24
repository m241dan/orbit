from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import NoReturn

import typer

from orbit.agent.api import INVALID_CONFIG, ConfigError


def fail(message: str) -> NoReturn:
    """Print ``message`` to stderr and exit with status 1, hiding the exception being handled."""
    typer.echo(message, err=True)
    raise typer.Exit(1) from None


def refuse(message: str) -> NoReturn:
    """Print ``message`` to stderr and exit with status 2, hiding the exception being handled."""
    typer.echo(message, err=True)
    raise typer.Exit(2) from None


@contextmanager
def exit_on[E: Exception](*errors: type[E], message: Callable[[E], str] = str) -> Iterator[None]:
    try:
        yield
    except errors as exc:
        refuse(message(exc))


def read_configured[T](read: Callable[[], T]) -> T:
    """What ``read`` reads from orbit's configuration; exits with status 2 if it's invalid."""
    with exit_on(ConfigError, message=lambda exc: f"{INVALID_CONFIG}{exc}"):
        return read()
