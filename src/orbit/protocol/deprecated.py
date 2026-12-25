from orbit.protocol.events import TasksChanged
from orbit.protocol.models import _Message

DEPRECATED_MESSAGES: tuple[type[_Message], ...] = (TasksChanged,)
