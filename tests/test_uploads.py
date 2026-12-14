"""Tests for the rules of the files messages carry: their stored names, the note naming them and
the refusals only the control plane gives."""

import base64
from datetime import date

import pytest

from orbit.agent.domain.uploads import (
    AttachedPath,
    DecodedFile,
    check_readable,
    decode_files,
    find_upload_path,
    make_slug,
    move_attached,
    name_pdf_text,
    name_upload,
    word_attached_note,
    word_unreadable_kind,
)
from orbit.protocol import Attachment
from orbit.protocol.attachments import AttachmentsAccepted, AttachmentsRefused

DAY = date(2026, 12, 10)


def attach(name: str, data: bytes) -> Attachment:
    """An attachment of ``name`` carrying ``data`` in base64."""
    return Attachment(name=name, media_type="text/plain", content=base64.b64encode(data).decode())


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("Web UI fixes.md", "web-ui-fixes"),
        ("spec.md", "spec"),
        ("--Odd__Name!!.txt", "odd-name"),
        ("dir/sub/plan.toml", "plan"),
        ("Ünïcode.md", "n-code"),
        ("!!!.md", "upload"),
    ],
)
def test_a_names_slug_is_its_stem_lowercased_with_runs_of_other_characters_as_dashes(
    name: str, slug: str
) -> None:
    assert make_slug(name) == slug


def test_an_upload_is_named_by_its_day_its_slug_and_its_lowercased_extension() -> None:
    assert name_upload("Web UI Fixes.MD", DAY, set()) == "2026-12-10-web-ui-fixes.md"


def test_a_clash_numbers_the_name_from_two() -> None:
    taken = {"2026-12-10-spec.md", "2026-12-10-spec-2.md"}
    assert name_upload("spec.md", DAY, taken) == "2026-12-10-spec-3.md"


def test_a_name_whose_pdf_text_is_taken_counts_as_taken() -> None:
    assert name_upload("a.pdf", DAY, {"2026-12-10-a.pdf.txt"}) == "2026-12-10-a-2.pdf"


def test_a_pdfs_text_is_named_by_the_pdfs_stored_name_and_txt() -> None:
    assert name_pdf_text("2026-12-10-a.pdf") == "2026-12-10-a.pdf.txt"


def test_an_uploads_path_is_in_the_uploads_directory() -> None:
    assert find_upload_path("2026-12-10-spec.md") == ".orbit/uploads/2026-12-10-spec.md"


def test_the_attached_note_names_each_path_and_kind_on_a_line() -> None:
    attached = (
        AttachedPath(".orbit/uploads/2026-12-10-spec.md", "text"),
        AttachedPath(".orbit/uploads/2026-12-10-a.pdf", "pdf"),
    )
    assert word_attached_note(attached) == (
        "Attached: .orbit/uploads/2026-12-10-spec.md (text)\n"
        "Attached: .orbit/uploads/2026-12-10-a.pdf (pdf)"
    )


def test_moved_attached_files_are_named_in_the_uploads_folder_given() -> None:
    attached = (
        AttachedPath(".orbit/uploads/2026-12-10-a.pdf", "pdf"),
        AttachedPath(".orbit/uploads/2026-12-10-a.pdf.txt", "text"),
    )
    assert move_attached(attached, "/src/app/.orbit/uploads") == (
        AttachedPath("/src/app/.orbit/uploads/2026-12-10-a.pdf", "pdf"),
        AttachedPath("/src/app/.orbit/uploads/2026-12-10-a.pdf.txt", "text"),
    )


def test_files_that_decode_and_pass_the_checks_come_with_their_kinds() -> None:
    decoded = decode_files([attach("spec.md", b"# Spec"), attach("a.pdf", b"%PDF-1.4")])
    assert decoded == (
        DecodedFile("spec.md", "text/plain", b"# Spec", "text"),
        DecodedFile("a.pdf", "text/plain", b"%PDF-1.4", "pdf"),
    )


def test_a_file_that_is_not_base64_is_refused_by_name() -> None:
    bad = Attachment(name="spec.md", media_type="text/markdown", content="not base64!")
    assert decode_files([attach("ok.md", b"ok"), bad]) == AttachmentsRefused(
        reason="spec.md: not valid base64"
    )


def test_a_file_the_checks_refuse_is_refused_as_they_say() -> None:
    assert decode_files([attach("spec.docx", b"PK")]) == AttachmentsRefused(
        reason="spec.docx: not a text file, PDF or image"
    )


IMAGE = DecodedFile("shot.png", "image/png", b"\x89PNG\r\n\x1a\n", "image")
PDF = DecodedFile("a.pdf", "application/pdf", b"%PDF-1.4", "pdf")
TEXT = DecodedFile("spec.md", "text/markdown", b"# Spec", "text")


def test_a_runtime_reading_text_only_takes_text_and_pdfs() -> None:
    assert check_readable([TEXT, PDF], {"text"}, "Kiro") == AttachmentsAccepted()


def test_a_runtime_reading_text_only_is_refused_an_image() -> None:
    assert check_readable([TEXT, IMAGE], {"text"}, "Kiro") == AttachmentsRefused(
        reason="Kiro can't read images."
    )


def test_a_runtime_reading_everything_takes_an_image() -> None:
    assert check_readable([IMAGE], {"text", "pdf", "image"}, "Claude Code") == AttachmentsAccepted()


def test_a_kind_a_runtime_cant_read_is_named_in_words() -> None:
    assert word_unreadable_kind("Lite", "text") == "Lite can't read text files."
