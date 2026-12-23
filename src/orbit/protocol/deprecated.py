from orbit.protocol.events import StartupChecked
from orbit.protocol.models import _Message

DEPRECATED_MESSAGES: tuple[type[_Message], ...] = (StartupChecked,)
