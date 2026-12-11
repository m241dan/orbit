"""The files a message may carry, their kinds and limits, and the refusals both the frontends and
the control plane give, mirrored in the web app's ``web/src/link/attachments.ts``.

Frontends check names, sizes and counts before sending (:func:`check_names_and_sizes`); the
control plane checks everything again, content included (:func:`check_attachments`), and counts a
PDF's pages itself, wording a refusal with :func:`check_pages`. Only the planner takes files
(:func:`check_role`). A size in MB is a million bytes; ``web/src/link/attachments.cases.json``
holds the cases both sides' tests check."""

import posixpath
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.protocol.names import PLANNER

AttachmentKind = Literal["text", "pdf", "image"]
"""The kind of an attached file: text, a PDF or an image."""

TEXT_EXTENSIONS = (".md", ".txt", ".toml", ".json", ".yaml", ".yml")
"""The extensions of text files, which must be UTF-8 without NUL bytes."""

PDF_EXTENSIONS = (".pdf",)
"""The extensions of PDFs, whose content starts ``%PDF-``."""

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp")
"""The extensions of images, told by their magic bytes."""

MAX_TEXT_BYTES = 5_000_000
"""The most bytes a text file may hold."""

MAX_PDF_BYTES = 20_000_000
"""The most bytes a PDF may hold."""

MAX_PDF_PAGES = 100
"""The most pages a PDF may have, which the control plane counts."""

MAX_IMAGE_BYTES = 5_000_000
"""The most bytes an image may hold."""

MAX_FILES = 5
"""The most files a message may carry."""

MAX_MESSAGE_BYTES = 40_000_000
"""The most bytes a message's files may hold in all."""

_MAX_BYTES: dict[AttachmentKind, int] = {
    "text": MAX_TEXT_BYTES,
    "pdf": MAX_PDF_BYTES,
    "image": MAX_IMAGE_BYTES,
}

_MEDIA_TYPES = {
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".toml": "application/toml",
    ".json": "application/json",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

_NOT_OF_KIND: dict[AttachmentKind, str] = {
    "text": "not UTF-8 text without NUL bytes",
    "pdf": "not a PDF",
    "image": "not a PNG, JPEG, GIF or WebP image",
}

_IMAGE_MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")


@dataclass(frozen=True)
class AttachmentsAccepted:
    """The files may be sent as they are."""


@dataclass(frozen=True)
class AttachmentsRefused:
    """The files may not be sent; ``reason`` names the first file at fault and why."""

    reason: str


@dataclass(frozen=True)
class KindSniffed:
    """A file's content shows the ``kind`` its extension says."""

    kind: AttachmentKind


AttachmentCheck = AttachmentsAccepted | AttachmentsRefused
"""Whether a message's files may be sent."""

KindSniff = KindSniffed | AttachmentsRefused
"""The kind a file's content shows, or why it's refused."""


def find_kind_by_name(name: str) -> AttachmentKind | None:
    """The kind ``name``'s extension says, ignoring case, or none for any other extension."""
    extension = posixpath.splitext(name)[1].lower()
    if extension in TEXT_EXTENSIONS:
        return "text"
    if extension in PDF_EXTENSIONS:
        return "pdf"
    return "image" if extension in IMAGE_EXTENSIONS else None


def find_media_type(name: str) -> str:
    """The media type the file ``name`` is sent with, by its extension, ignoring case;
    ``application/octet-stream`` for any other extension."""
    extension = posixpath.splitext(name)[1].lower()
    return _MEDIA_TYPES.get(extension, "application/octet-stream")


def sniff_kind(name: str, data: bytes) -> KindSniff:
    """The kind the content ``data`` of the file ``name`` shows, refused when ``name``'s
    extension is of no kind or ``data`` isn't of the kind it says."""
    kind = find_kind_by_name(name)
    if kind is None:
        return _refuse_unknown(name)
    if not _IS_OF_KIND[kind](data):
        return AttachmentsRefused(reason=f"{name}: {_NOT_OF_KIND[kind]}")
    return KindSniffed(kind=kind)


def check_names_and_sizes(files: Sequence[tuple[str, int]]) -> AttachmentCheck:
    """Whether the ``files``, each a name and its size in bytes, may be sent, by their count,
    their extensions and their sizes, alone and in all; refused naming the first at fault."""
    if len(files) > MAX_FILES:
        return _refuse_count(len(files))
    refusal = _find_name_or_size_refusal(files)
    if refusal is not None:
        return refusal
    return _check_total(len(files), sum(size for _, size in files))


def check_attachments(files: Sequence[tuple[str, bytes]]) -> AttachmentCheck:
    """Whether the ``files``, each a name and its content, may be sent, by everything
    :func:`check_names_and_sizes` checks and then each file's content; refused naming the first
    at fault. A PDF's pages are left to the caller, who counts them and words a refusal with
    :func:`check_pages`."""
    sized = check_names_and_sizes([(name, len(data)) for name, data in files])
    if isinstance(sized, AttachmentsRefused):
        return sized
    sniffs = (sniff_kind(name, data) for name, data in files)
    return next(
        (each for each in sniffs if isinstance(each, AttachmentsRefused)), AttachmentsAccepted()
    )


def check_pages(name: str, pages: int) -> AttachmentCheck:
    """Whether the PDF ``name`` of ``pages`` pages may be sent; refused when it has more than
    :data:`MAX_PDF_PAGES`."""
    if pages > MAX_PDF_PAGES:
        return AttachmentsRefused(reason=f"{name}: over {MAX_PDF_PAGES} pages")
    return AttachmentsAccepted()


def check_role(role: str) -> AttachmentCheck:
    """Whether the role ``role`` may be sent files; refused for any role but the planner."""
    if role == PLANNER:
        return AttachmentsAccepted()
    return AttachmentsRefused(reason=word_no_attachments(role))


def word_no_attachments(role: str) -> str:
    """Why the role ``role``, not the planner, is refused a message with files, its name's first
    letter upper case and the rest as it is: ``Architect can't take attachments; …``."""
    return f"{role[:1].upper()}{role[1:]} can't take attachments; only the planner reads them."


def word_size(size: int) -> str:
    """``size`` bytes in words: whole bytes under 1 KB, whole KB, rounded half up, under 1 MB,
    and MB to a tenth, rounded half up, without a trailing ``.0``: ``12 KB``, ``3.4 MB``."""
    if size < 1_000:
        return f"{size} B"
    kilobytes = (size + 500) // 1_000
    if kilobytes < 1_000:
        return f"{kilobytes} KB"
    whole, tenth = divmod((size + 50_000) // 100_000, 10)
    return f"{whole} MB" if tenth == 0 else f"{whole}.{tenth} MB"


def _is_text(data: bytes) -> bool:
    """Whether ``data`` is UTF-8 text without NUL bytes."""
    return b"\x00" not in data and _is_utf8(data)


def _is_pdf(data: bytes) -> bool:
    """Whether ``data`` starts as a PDF does."""
    return data.startswith(b"%PDF-")


def _is_image(data: bytes) -> bool:
    """Whether ``data`` starts as a PNG, JPEG, GIF or WebP image does."""
    return data.startswith(_IMAGE_MAGIC) or _is_webp(data)


def _is_utf8(data: bytes) -> bool:
    """Whether ``data`` is valid UTF-8."""
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _is_webp(data: bytes) -> bool:
    """Whether ``data`` starts as a WebP image does: a RIFF header naming ``WEBP``."""
    return data.startswith(b"RIFF") and data[8:12] == b"WEBP"


_IS_OF_KIND: dict[AttachmentKind, Callable[[bytes], bool]] = {
    "text": _is_text,
    "pdf": _is_pdf,
    "image": _is_image,
}


def _find_name_or_size_refusal(files: Sequence[tuple[str, int]]) -> AttachmentsRefused | None:
    """The refusal of the first of ``files`` whose name or size can't be sent, if any."""
    refusals = (_check_name_and_size(name, size) for name, size in files)
    return next((each for each in refusals if each is not None), None)


def _check_name_and_size(name: str, size: int) -> AttachmentsRefused | None:
    """Why the file ``name`` of ``size`` bytes can't be sent, or none when it can."""
    kind = find_kind_by_name(name)
    if kind is None:
        return _refuse_unknown(name)
    limit = _MAX_BYTES[kind]
    return AttachmentsRefused(reason=f"{name}: over {word_size(limit)}") if size > limit else None


def _check_total(count: int, total: int) -> AttachmentCheck:
    """Whether ``count`` files of ``total`` bytes in all may be sent."""
    if total > MAX_MESSAGE_BYTES:
        return AttachmentsRefused(
            reason=f"{count} files: over {word_size(MAX_MESSAGE_BYTES)} per message"
        )
    return AttachmentsAccepted()


def _refuse_unknown(name: str) -> AttachmentsRefused:
    """The refusal of the file ``name``, whose extension is of no kind."""
    return AttachmentsRefused(reason=f"{name}: not a text file, PDF or image")


def _refuse_count(count: int) -> AttachmentsRefused:
    """The refusal of ``count`` files, more than a message may carry."""
    return AttachmentsRefused(reason=f"{count} files: at most {MAX_FILES} per message")
