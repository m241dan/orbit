"""The files a message to the planner carries, as stored in its workspace: where they go, the
names they're stored under, the note naming them in the planner's turn, and the refusals of
files only the control plane can judge."""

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
"""The directory, in the workspace, the files messages carry are stored in."""

UPLOADS_EXCLUDE = ".orbit/uploads/"
"""The line in the repository's git exclude file that keeps the stored files out of git."""

PDF_TEXT_SUFFIX = ".txt"
"""What a PDF's stored name gains for the file holding its text, beside it."""

_NOT_SLUG = re.compile(r"[^a-z0-9]+")

_FALLBACK_SLUG = "upload"

_KIND_WORDS: dict[AttachmentKind, str] = {"text": "text files", "pdf": "PDFs", "image": "images"}


@dataclass(frozen=True)
class AttachedPath:
    """A stored file a turn names: its ``path`` in the workspace and its ``kind``."""

    path: str
    kind: AttachmentKind


@dataclass(frozen=True)
class DecodedFile:
    """A file a message carries, decoded: its ``name`` and ``media_type`` as sent, its content,
    ``data``, and the ``kind`` it is."""

    name: str
    media_type: str
    data: bytes
    kind: AttachmentKind


def decode_files(attachments: Sequence[Attachment]) -> tuple[DecodedFile, ...] | AttachmentsRefused:
    """The files ``attachments``, decoded from base64, once each decodes and they pass
    :func:`~orbit.protocol.attachments.check_attachments`; refused naming the first at fault."""
    decoded = _decode_all(attachments)
    if isinstance(decoded, AttachmentsRefused):
        return decoded
    checked = check_attachments([(file.name, file.data) for file in decoded])
    return checked if isinstance(checked, AttachmentsRefused) else decoded


def check_readable(
    files: Sequence[DecodedFile], kinds: Collection[AttachmentKind], runtime: str
) -> AttachmentCheck:
    """Whether the planner, on the runtime named ``runtime`` that reads ``kinds``, can take
    ``files``; refused naming the kind of the first it can't read. A PDF is always taken, its
    text stored beside it for a runtime that can't read PDFs."""
    unread = next((each for each in files if each.kind not in {*kinds, "pdf"}), None)
    if unread is None:
        return AttachmentsAccepted()
    return AttachmentsRefused(reason=word_unreadable_kind(runtime, unread.kind))


def make_slug(name: str) -> str:
    """``name``'s stem as a slug: lowercase, each run of anything but ASCII letters and digits
    a ``-``, trimmed of ``-``; ``upload`` when nothing is left."""
    stem = posixpath.splitext(posixpath.basename(name))[0]
    return _NOT_SLUG.sub("-", stem.lower()).strip("-") or _FALLBACK_SLUG


def name_upload(name: str, day: date, taken: Collection[str]) -> str:
    """The name the file ``name``, arriving on ``day``, is stored under: ``<day>-<slug><ext>``,
    its extension lowercased, with ``-2``, ``-3`` … after the slug while the name, or the name
    of the text beside it, is among ``taken``."""
    extension = posixpath.splitext(name)[1].lower()
    base = f"{day.isoformat()}-{make_slug(name)}"
    candidates = (f"{base}{_number_suffix(number)}{extension}" for number in itertools.count(1))
    return next(each for each in candidates if not _is_taken(each, taken))


def name_pdf_text(stored: str) -> str:
    """The name the text of the PDF stored as ``stored`` is stored under, beside it."""
    return f"{stored}{PDF_TEXT_SUFFIX}"


def find_upload_path(stored: str) -> str:
    """The path in the workspace of the file stored as ``stored``."""
    return f"{UPLOADS_DIR}/{stored}"


def move_attached(attached: Sequence[AttachedPath], uploads: str) -> tuple[AttachedPath, ...]:
    """The stored files ``attached``, each named in the uploads folder at ``uploads`` rather
    than at :data:`UPLOADS_DIR`."""
    return tuple(
        replace(each, path=f"{uploads}/{posixpath.relpath(each.path, UPLOADS_DIR)}")
        for each in attached
    )


def word_attached_note(attached: Sequence[AttachedPath]) -> str:
    """The note opening a turn that names the stored files ``attached``, one line each: their
    path and kind, ``Attached: .orbit/uploads/2026-12-10-spec.md (text)``."""
    return "\n".join(f"Attached: {each.path} ({each.kind})" for each in attached)


def word_unreadable_kind(runtime: str, kind: AttachmentKind) -> str:
    """Why a file of ``kind`` is refused for a planner on the runtime named ``runtime``, which
    can't read it: ``Kiro can't read images.``"""
    return f"{runtime} can't read {_KIND_WORDS[kind]}."


def word_bad_base64(name: str) -> str:
    """Why the file ``name``, whose content isn't valid base64, is refused."""
    return f"{name}: not valid base64"


def word_unreadable_pdf(name: str) -> str:
    """Why the PDF ``name``, whose pages can't be read, is refused."""
    return f"{name}: not a readable PDF"


def _number_suffix(number: int) -> str:
    """What the ``number``-th name for a file has after its slug: nothing for the first."""
    return f"-{number}" if number > 1 else ""


def _is_taken(name: str, taken: Collection[str]) -> bool:
    """Whether ``name``, or the name of a PDF's text beside it, is among ``taken``."""
    return name in taken or name_pdf_text(name) in taken


def _decode_all(attachments: Sequence[Attachment]) -> tuple[DecodedFile, ...] | AttachmentsRefused:
    """The files ``attachments``, decoded from base64, each of the kind its extension says, if
    it's of one; refused naming the first that doesn't decode."""
    decoded = tuple(map(_decode_one, attachments))
    refusals = [each for each in decoded if isinstance(each, AttachmentsRefused)]
    files = tuple(each for each in decoded if isinstance(each, DecodedFile))
    return refusals[0] if refusals else files


def _decode_one(attachment: Attachment) -> DecodedFile | AttachmentsRefused:
    """The file ``attachment``, decoded; refused when it isn't valid base64."""
    data = _decode(attachment)
    if isinstance(data, AttachmentsRefused):
        return data
    return DecodedFile(attachment.name, attachment.media_type, data, _find_kind(attachment.name))


def _decode(attachment: Attachment) -> bytes | AttachmentsRefused:
    """The bytes the base64 content of ``attachment`` holds; refused when it isn't valid
    base64."""
    try:
        return base64.b64decode(attachment.content, validate=True)
    except binascii.Error:
        return AttachmentsRefused(reason=word_bad_base64(attachment.name))


def _find_kind(name: str) -> AttachmentKind:
    """The kind the extension of ``name`` says; text for an extension of no kind, which
    :func:`~orbit.protocol.attachments.check_attachments` then refuses."""
    return find_kind_by_name(name) or "text"
