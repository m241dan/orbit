import posixpath
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.protocol.names import PLANNER

AttachmentKind = Literal["text", "pdf", "image"]

TEXT_EXTENSIONS = (".md", ".txt", ".toml", ".json", ".yaml", ".yml")

PDF_EXTENSIONS = (".pdf",)

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp")

MAX_TEXT_BYTES = 5_000_000

MAX_PDF_BYTES = 20_000_000

MAX_PDF_PAGES = 100

MAX_IMAGE_BYTES = 5_000_000

MAX_FILES = 5

MAX_MESSAGE_BYTES = 40_000_000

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
    pass


@dataclass(frozen=True)
class AttachmentsRefused:
    reason: str


@dataclass(frozen=True)
class KindSniffed:
    kind: AttachmentKind


AttachmentCheck = AttachmentsAccepted | AttachmentsRefused

KindSniff = KindSniffed | AttachmentsRefused


def find_kind_by_name(name: str) -> AttachmentKind | None:
    extension = posixpath.splitext(name)[1].lower()
    if extension in TEXT_EXTENSIONS:
        return "text"
    if extension in PDF_EXTENSIONS:
        return "pdf"
    return "image" if extension in IMAGE_EXTENSIONS else None


def find_media_type(name: str) -> str:
    extension = posixpath.splitext(name)[1].lower()
    return _MEDIA_TYPES.get(extension, "application/octet-stream")


def sniff_kind(name: str, data: bytes) -> KindSniff:
    kind = find_kind_by_name(name)
    if kind is None:
        return _refuse_unknown(name)
    if not _IS_OF_KIND[kind](data):
        return AttachmentsRefused(reason=f"{name}: {_NOT_OF_KIND[kind]}")
    return KindSniffed(kind=kind)


def check_names_and_sizes(files: Sequence[tuple[str, int]]) -> AttachmentCheck:
    if len(files) > MAX_FILES:
        return _refuse_count(len(files))
    refusal = _find_name_or_size_refusal(files)
    if refusal is not None:
        return refusal
    return _check_total(len(files), sum(size for _, size in files))


def check_attachments(files: Sequence[tuple[str, bytes]]) -> AttachmentCheck:
    """Whether the ``files``, each a name and its content, may be sent. A PDF's pages are left to
    the caller, who counts them and checks them with :func:`check_pages`."""
    sized = check_names_and_sizes([(name, len(data)) for name, data in files])
    if isinstance(sized, AttachmentsRefused):
        return sized
    sniffs = (sniff_kind(name, data) for name, data in files)
    return next(
        (each for each in sniffs if isinstance(each, AttachmentsRefused)), AttachmentsAccepted()
    )


def check_pages(name: str, pages: int) -> AttachmentCheck:
    if pages > MAX_PDF_PAGES:
        return AttachmentsRefused(reason=f"{name}: over {MAX_PDF_PAGES} pages")
    return AttachmentsAccepted()


def check_role(role: str) -> AttachmentCheck:
    if role == PLANNER:
        return AttachmentsAccepted()
    return AttachmentsRefused(reason=word_no_attachments(role))


def word_no_attachments(role: str) -> str:
    return f"{role[:1].upper()}{role[1:]} can't take attachments; only the planner reads them."


def word_size(size: int) -> str:
    if size < 1_000:
        return f"{size} B"
    kilobytes = (size + 500) // 1_000
    if kilobytes < 1_000:
        return f"{kilobytes} KB"
    whole, tenth = divmod((size + 50_000) // 100_000, 10)
    return f"{whole} MB" if tenth == 0 else f"{whole}.{tenth} MB"


def _is_text(data: bytes) -> bool:
    return b"\x00" not in data and _is_utf8(data)


def _is_pdf(data: bytes) -> bool:
    return data.startswith(b"%PDF-")


def _is_image(data: bytes) -> bool:
    return data.startswith(_IMAGE_MAGIC) or _is_webp(data)


def _is_utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _is_webp(data: bytes) -> bool:
    return data.startswith(b"RIFF") and data[8:12] == b"WEBP"


_IS_OF_KIND: dict[AttachmentKind, Callable[[bytes], bool]] = {
    "text": _is_text,
    "pdf": _is_pdf,
    "image": _is_image,
}


def _find_name_or_size_refusal(files: Sequence[tuple[str, int]]) -> AttachmentsRefused | None:
    refusals = (_find_refusal_of(name, size) for name, size in files)
    return next((each for each in refusals if each is not None), None)


def _find_refusal_of(name: str, size: int) -> AttachmentsRefused | None:
    kind = find_kind_by_name(name)
    if kind is None:
        return _refuse_unknown(name)
    limit = _MAX_BYTES[kind]
    return AttachmentsRefused(reason=f"{name}: over {word_size(limit)}") if size > limit else None


def _check_total(count: int, total: int) -> AttachmentCheck:
    if total > MAX_MESSAGE_BYTES:
        return AttachmentsRefused(
            reason=f"{count} files: over {word_size(MAX_MESSAGE_BYTES)} per message"
        )
    return AttachmentsAccepted()


def _refuse_unknown(name: str) -> AttachmentsRefused:
    return AttachmentsRefused(reason=f"{name}: not a text file, PDF or image")


def _refuse_count(count: int) -> AttachmentsRefused:
    return AttachmentsRefused(reason=f"{count} files: at most {MAX_FILES} per message")
