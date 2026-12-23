from collections.abc import Sequence
from datetime import date

from orbit.agent.application.desk import Agents
from orbit.agent.application.ports import (
    PdfReader,
    PdfUnreadable,
    StoredUpload,
    Upload,
    UploadFailed,
)
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.uploads import (
    AttachedPath,
    DecodedFile,
    check_readable,
    decode_files,
    find_upload_path,
    word_unreadable_pdf,
)
from orbit.protocol import INTERNAL, INVALID, AttachedFile, SendMessage
from orbit.protocol.attachments import (
    AttachmentKind,
    AttachmentsRefused,
    check_pages,
    check_role,
)
from orbit.tracing import AttributeKey, current_span


def decode_message(command: SendMessage) -> tuple[DecodedFile, ...]:
    """The files ``command`` carries, decoded. Raises :class:`Refused`, as invalid, when they go to
    any role but the planner, or one doesn't decode or pass its checks."""
    if not command.attachments:
        return ()
    role_check = check_role(command.agent)
    if isinstance(role_check, AttachmentsRefused):
        raise Refused(INVALID, role_check.reason)
    decoded = decode_files(command.attachments)
    if isinstance(decoded, AttachmentsRefused):
        raise Refused(INVALID, decoded.reason)
    size = sum(len(each.data) for each in decoded)
    current_span().set_attributes(
        {AttributeKey.ATTACHMENTS_COUNT: len(decoded), AttributeKey.ATTACHMENTS_BYTES: size}
    )
    return decoded


class MessageFiles:
    """Keeps the files :meth:`store` stored until :meth:`discard` removes them."""

    def __init__(self, files: Sequence[DecodedFile], agents: Agents, role: str, day: date) -> None:
        self._files = tuple(files)
        self._agents = agents
        self._role = role
        self._day = day
        self.sent: tuple[AttachedFile, ...] = ()
        self._stored: tuple[StoredUpload, ...] = ()

    async def store(self) -> tuple[AttachedPath, ...]:
        """Raises :class:`Refused`, as invalid, naming the first file the role's runtime can't read,
        or a PDF that can't be read or has too many pages, and as internal when they can't be
        stored, with nothing kept."""
        if not self._files:
            return ()
        agents = self._agents
        uploads = await self._prepare(agents)
        try:
            stored = await agents.uploads.store(uploads, self._day)
        except UploadFailed as failure:
            raise Refused(INTERNAL, str(failure)) from failure
        self._stored = stored
        pairs = tuple(zip(self._files, stored, strict=True))
        self.sent = tuple(
            AttachedFile(name=kept.name, media_type=each.media_type, size=len(each.data))
            for each, kept in pairs
        )
        return tuple(path for each, kept in pairs for path in _list_paths(each, kept))

    async def discard(self) -> None:
        """Remove the files :meth:`store` stored, recording a failure to remove them on the current
        span rather than raising."""
        stored, self._stored, self.sent = self._stored, (), ()
        if not stored:
            return
        agents = self._agents
        try:
            await agents.uploads.remove(stored)
        except UploadFailed as failure:
            current_span().error(str(failure), failure)

    async def _prepare(self, agents: Agents) -> tuple[Upload, ...]:
        runtime = agents.roles[self._role].runtime
        kinds = agents.launcher(self._role).capabilities.attachments
        readable = check_readable(self._files, kinds, agents.word_runtime(runtime))
        if isinstance(readable, AttachmentsRefused):
            raise Refused(INVALID, readable.reason)
        return tuple([await _prepare_one(each, agents.pdfs, kinds) for each in self._files])


async def _prepare_one(
    file: DecodedFile, pdfs: PdfReader, kinds: frozenset[AttachmentKind]
) -> Upload:
    if file.kind != "pdf":
        return Upload(file.name, file.data)
    try:
        pages = await pdfs.count_pages(file.data)
        counted = check_pages(file.name, pages)
        if isinstance(counted, AttachmentsRefused):
            raise Refused(INVALID, counted.reason)
        text = None if "pdf" in kinds else await pdfs.extract_text(file.data)
    except PdfUnreadable as failure:
        raise Refused(INVALID, word_unreadable_pdf(file.name)) from failure
    return Upload(file.name, file.data, text)


def _list_paths(file: DecodedFile, stored: StoredUpload) -> tuple[AttachedPath, ...]:
    own = AttachedPath(find_upload_path(stored.name), file.kind)
    if stored.text is None:
        return (own,)
    return own, AttachedPath(find_upload_path(stored.text), "text")
