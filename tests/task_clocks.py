"""A time for tests to change a task's status at."""

from datetime import UTC, datetime

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
"""A time to change a task's status at, where the test doesn't look at it."""
