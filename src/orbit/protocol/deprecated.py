from collections.abc import Mapping
from types import MappingProxyType

from orbit.protocol.events import TasksChanged
from orbit.protocol.models import _Message

DEPRECATED_MESSAGES: Mapping[type[_Message], int] = MappingProxyType({TasksChanged: 7})
