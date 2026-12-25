from collections.abc import Sequence

from orbit.agent.domain.refusals import unknown
from orbit.protocol import STREAMS
from orbit.wording import noun


def check_streams(streams: Sequence[str]) -> None:
    """Raises :class:`Refused`, coded ``unknown``, naming the streams there are, unless each of
    ``streams`` is one."""
    for stream in streams:
        if stream not in STREAMS:
            listing = f"the {noun(len(STREAMS), 'stream')} {noun(len(STREAMS), 'is', 'are')}"
            raise unknown(f"No stream {stream!r}", listing, STREAMS)
