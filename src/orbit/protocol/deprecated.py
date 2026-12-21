"""The messages still in the protocol that are deprecated, to be removed at its next major
version."""

from orbit.protocol.events import StartupChecked
from orbit.protocol.models import _Message

DEPRECATED_MESSAGES: tuple[type[_Message], ...] = (StartupChecked,)
"""The deprecated commands and events, removed from ``Command`` and ``Event`` at the next major
``PROTOCOL_VERSION``: ``StartupChecked``, which version 6 deprecated, as nothing sends it since
the habitat's proof replaced the startup check, and it stays so a log holding one still reads."""
