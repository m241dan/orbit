from dataclasses import dataclass


@dataclass(frozen=True)
class ChangedFiles:
    """The paths a piece of work ``changed``, with the config before and after it when it
    changed."""

    changed: tuple[str, ...]
    config_before: str | None = None
    config_after: str | None = None
