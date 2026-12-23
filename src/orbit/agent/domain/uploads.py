import base64
import binascii
import itertools
import posixpath
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import date

from orbit.protocol import Attachment
from orbit.protocol.attachments import (
    AttachmentCheck,
    AttachmentKind,
    AttachmentsAccepted,
    AttachmentsRefused,
    check_attachments,
    find_kind_by_name,
)

UPLOADS_DIR = ".orbit/uploads"

UPLOADS_EXCLUDE = ".orbit/uploads/"

PDF_TEXT_SUFFIX = ".txt"

_NOT_SLUG = re.compile(r"[^a-z0-9]+")

_FALLBACK_SLUG = "upload"

_KIND_WORDS: dict[AttachmentKind, str] = {"text": "text files", "pdf": "PDFs", "image": "images"}


@dataclass(frozen=True)
class AttachedPath:
    path: str
    kind: AttachmentKind


@dataclass(frozen=True)
class DecodedFile:
    name: str
    media_type: str
    data: bytes
    kind: AttachmentKind


def decode_files(attachments: Sequence[Attachment]) -> tuple[DecodedFile, ...] | AttachmentsRefused:
    decoded = _decode_all(attachments)
    if isinstance(decoded, AttachmentsRefused):
        return decoded
    checked = check_attachments([(file.name, file.data) for file in decoded])
    return checked if isinstance(checked, AttachmentsRefused) else decoded


def check_readable(
    files: Sequence[DecodedFile], kinds: Collection[AttachmentKind], runtime: str
) -> AttachmentCheck:
    unread = next((each for each in files if each.kind not in {*kinds, "pdf"}), None)
    if unread is None:
        return AttachmentsAccepted()
    return AttachmentsRefused(reason=word_unreadable_kind(runtime, unread.kind))


def make_slug(name: str) -> str:
    stem = posixpath.splitext(posixpath.basename(name))[0]
    return _NOT_SLUG.sub("-", stem.lower()).strip("-") or _FALLBACK_SLUG


def name_upload(name: str, day: date, taken: Collection[str]) -> str:
    extension = posixpath.splitext(name)[1].lower()
    base = f"{day.isoformat()}-{make_slug(name)}"
    candidates = (f"{base}{_number_suffix(number)}{extension}" for number in itertools.count(1))
    return next(each for each in candidates if not _is_taken(each, taken))


def name_pdf_text(stored: str) -> str:
    return f"{stored}{PDF_TEXT_SUFFIX}"


def find_upload_path(stored: str) -> str:
    return f"{UPLOADS_DIR}/{stored}"


def move_attached(attached: Sequence[AttachedPath], uploads: str) -> tuple[AttachedPath, ...]:
    return tuple(
        replace(each, path=f"{uploads}/{posixpath.relpath(each.path, UPLOADS_DIR)}")
        for each in attached
    )


def word_attached_note(attached: Sequence[AttachedPath]) -> str:
    return "\n".join(f"Attached: {each.path} ({each.kind})" for each in attached)


def word_unreadable_kind(runtime: str, kind: AttachmentKind) -> str:
    return f"{runtime} can't read {_KIND_WORDS[kind]}."


def word_bad_base64(name: str) -> str:
    return f"{name}: not valid base64"


def word_unreadable_pdf(name: str) -> str:
    return f"{name}: not a readable PDF"


def _number_suffix(number: int) -> str:
    return f"-{number}" if number > 1 else ""


def _is_taken(name: str, taken: Collection[str]) -> bool:
    return name in taken or name_pdf_text(name) in taken


def _decode_all(attachments: Sequence[Attachment]) -> tuple[DecodedFile, ...] | AttachmentsRefused:
    decoded = tuple(map(_decode_one, attachments))
    refusals = [each for each in decoded if isinstance(each, AttachmentsRefused)]
    files = tuple(each for each in decoded if isinstance(each, DecodedFile))
    return refusals[0] if refusals else files


def _decode_one(attachment: Attachment) -> DecodedFile | AttachmentsRefused:
    data = _decode(attachment)
    if isinstance(data, AttachmentsRefused):
        return data
    return DecodedFile(attachment.name, attachment.media_type, data, _find_kind(attachment.name))


def _decode(attachment: Attachment) -> bytes | AttachmentsRefused:
    try:
        return base64.b64decode(attachment.content, validate=True)
    except binascii.Error:
        return AttachmentsRefused(reason=word_bad_base64(attachment.name))


def _find_kind(name: str) -> AttachmentKind:
    return find_kind_by_name(name) or "text"
