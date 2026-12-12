"""The files a message carries: decoded and checked as it arrives, then, once the planner can take
its turn, checked against what the planner's runtime reads and stored in the workspace, before
the turn starts, and removed again if the turn is refused after all."""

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
    """The files ``command`` carries, decoded, recording their count and size on the span
    current, the command's; none for a message without files. Refused, as invalid, for a
    message with files to any role but the planner, or naming the first file that doesn't
    decode or pass :func:`~orbit.protocol.attachments.check_attachments`."""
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
    """Stores the decoded ``files`` of a message to the role ``role``, with ``agents``, which
    the role's seat has once it can take a turn, as arriving on ``day``, keeping what they were
    stored as until :meth:`discard` removes them."""

    def __init__(
        self, files: Sequence[DecodedFile], agents: Agents | None, role: str, day: date
    ) -> None:
        self._files = tuple(files)
        self._agents = agents
        self._role = role
        self._day = day
        self.sent: tuple[AttachedFile, ...] = ()  # The files as stored, once they are.
        self._stored: tuple[StoredUpload, ...] = ()  # What store wrote, for discard to remove.

    async def store(self) -> tuple[AttachedPath, ...]:
        """Store the files, each with the text of a PDF the role's runtime can't read beside
        it, and return the paths the role's turn names, in order; none without files. Refused,
        as invalid, naming the first file the runtime can't read, or a PDF that can't be read
        or has too many pages, and as internal when they can't be stored, with nothing kept."""
        if not self._files:
            return ()
        agents = self._agents
        assert agents is not None  # A seat that takes turns has agents.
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
        """Remove the files :meth:`store` stored, as the turn naming them is refused after all,
        recording on the span current, the command's, a failure to remove them; nothing before
        they're stored."""
        stored, self._stored, self.sent = self._stored, (), ()
        if not stored:
            return
        agents = self._agents
        assert agents is not None  # Files were stored with them.
        try:
            await agents.uploads.remove(stored)
        except UploadFailed as failure:
            current_span().error(str(failure), failure)

    async def _prepare(self, agents: Agents) -> tuple[Upload, ...]:
        """The files to store, refused as :meth:`store` says for one the role's runtime can't
        read."""
        runtime = agents.roles[self._role].runtime
        kinds = agents.launcher(self._role).capabilities.attachments
        readable = check_readable(self._files, kinds, agents.word_runtime(runtime))
        if isinstance(readable, AttachmentsRefused):
            raise Refused(INVALID, readable.reason)
        return tuple([await _prepare_one(each, agents.pdfs, kinds) for each in self._files])


async def _prepare_one(
    file: DecodedFile, pdfs: PdfReader, kinds: frozenset[AttachmentKind]
) -> Upload:
    """``file`` to store: a PDF once its pages are counted, with its text for a runtime that
    reads ``kinds``, without PDFs; refused for a PDF that can't be read or has too many
    pages."""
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
    """The paths a turn names for ``file``, stored as ``stored``: its own, and that of the text
    beside it, if any."""
    own = AttachedPath(find_upload_path(stored.name), file.kind)
    if stored.text is None:
        return (own,)
    return own, AttachedPath(find_upload_path(stored.text), "text")
