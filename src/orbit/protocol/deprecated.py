from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from orbit.protocol.events import TasksChanged
from orbit.protocol.models import _Message


@dataclass(frozen=True)
class RemovedMessage:
    """A deprecated message the protocol removed, kept for the frozen files that still hold it.

    ``name`` is its class's name, ``type`` its wire type and ``deprecated_in`` the version that
    deprecated it.
    """

    name: str
    type: str
    deprecated_in: int


DEPRECATED_MESSAGES: Mapping[type[_Message], int] = MappingProxyType({TasksChanged: 7})

REMOVED_MESSAGES: tuple[RemovedMessage, ...] = ()
