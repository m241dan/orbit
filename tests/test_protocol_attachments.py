"""The kinds, limits and wording of attachments, which frontends and the control plane share."""

import pytest

from orbit.protocol.attachments import (
    MAX_IMAGE_BYTES,
    MAX_PDF_BYTES,
    MAX_TEXT_BYTES,
    AttachmentKind,
    AttachmentsAccepted,
    AttachmentsRefused,
    KindSniffed,
    check_attachments,
    check_names_and_sizes,
    check_pages,
    find_kind_by_name,
    sniff_kind,
    word_size,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 8
GIF = b"GIF89a" + b"\x00" * 8
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 "
PDF = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"
MB = 1_000_000


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("notes.md", "text"),
        ("NOTES.TXT", "text"),
        ("orbit.toml", "text"),
        ("data.json", "text"),
        ("a.yaml", "text"),
        ("a.yml", "text"),
        ("spec.pdf", "pdf"),
        ("a.png", "image"),
        ("a.jpg", "image"),
        ("a.jpeg", "image"),
        ("a.gif", "image"),
        ("a.webp", "image"),
        ("spec.docx", None),
        ("README", None),
        ("archive.tar.md", "text"),
    ],
)
def test_find_kind_by_name_follows_the_extension(name: str, kind: AttachmentKind | None) -> None:
    assert find_kind_by_name(name) == kind


@pytest.mark.parametrize(
    ("name", "data", "kind"),
    [
        ("notes.md", "# Notes — ünïcode\n".encode(), "text"),
        ("x.pdf", PDF, "pdf"),
        ("a.png", PNG, "image"),
        ("a.jpg", JPEG, "image"),
        ("a.gif", GIF, "image"),
        ("a.gif", b"GIF87a\x00", "image"),
        ("a.webp", WEBP, "image"),
    ],
)
def test_sniff_kind_finds_the_kind_the_content_shows(
    name: str, data: bytes, kind: AttachmentKind
) -> None:
    assert sniff_kind(name, data) == KindSniffed(kind=kind)


@pytest.mark.parametrize(
    ("name", "data", "reason"),
    [
        ("notes.md", b"a\x00b", "notes.md: not UTF-8 text without NUL bytes"),
        ("notes.md", b"\xff\xfe", "notes.md: not UTF-8 text without NUL bytes"),
        ("x.pdf", PNG, "x.pdf: not a PDF"),
        ("a.png", b"hello", "a.png: not a PNG, JPEG, GIF or WebP image"),
        ("a.webp", b"RIFF\x00\x00\x00\x00WAVE", "a.webp: not a PNG, JPEG, GIF or WebP image"),
        ("spec.docx", b"PK\x03\x04", "spec.docx: not a text file, PDF or image"),
    ],
)
def test_sniff_kind_refuses_content_the_extension_disagrees_with(
    name: str, data: bytes, reason: str
) -> None:
    assert sniff_kind(name, data) == AttachmentsRefused(reason=reason)


def test_check_names_and_sizes_refuses_more_than_five_files() -> None:
    files = [(f"n{index}.md", 10) for index in range(6)]

    assert check_names_and_sizes(files) == AttachmentsRefused(
        reason="6 files: at most 5 per message"
    )


@pytest.mark.parametrize(
    ("name", "size", "reason"),
    [
        ("big.md", 6 * MB, "big.md: over 5 MB"),
        ("big.pdf", MAX_PDF_BYTES + 1, "big.pdf: over 20 MB"),
        ("big.png", MAX_IMAGE_BYTES + 1, "big.png: over 5 MB"),
        ("spec.docx", 10, "spec.docx: not a text file, PDF or image"),
    ],
)
def test_check_names_and_sizes_refuses_the_first_file_at_fault(
    name: str, size: int, reason: str
) -> None:
    files = [("fine.md", 10), (name, size), ("also.docx", 10)]

    assert check_names_and_sizes(files) == AttachmentsRefused(reason=reason)


def test_check_names_and_sizes_accepts_files_at_their_limits() -> None:
    files = [("a.md", MAX_TEXT_BYTES), ("b.pdf", MAX_PDF_BYTES), ("c.png", MAX_IMAGE_BYTES)]

    assert check_names_and_sizes(files) == AttachmentsAccepted()


def test_check_names_and_sizes_refuses_a_message_over_40_mb_in_all() -> None:
    files = [("a.pdf", 18 * MB), ("b.pdf", 18 * MB), ("c.md", 2 * MB), ("d.md", 2 * MB)]

    assert check_names_and_sizes([*files, ("e.png", MB)]) == AttachmentsRefused(
        reason="5 files: over 40 MB per message"
    )


def test_check_names_and_sizes_refuses_the_count_before_any_name() -> None:
    files = [("spec.docx", 10), *[(f"n{index}.md", 10) for index in range(5)]]

    assert check_names_and_sizes(files) == AttachmentsRefused(
        reason="6 files: at most 5 per message"
    )


def test_check_names_and_sizes_refuses_a_file_over_its_limit_before_the_total() -> None:
    files = [("a.pdf", MAX_PDF_BYTES), ("b.pdf", MAX_PDF_BYTES), ("big.png", 6 * MB)]

    assert check_names_and_sizes(files) == AttachmentsRefused(reason="big.png: over 5 MB")


def test_check_names_and_sizes_accepts_exactly_40_mb_in_all() -> None:
    files = [("a.pdf", 20_000_000), ("b.pdf", 20_000_000)]

    assert check_names_and_sizes(files) == AttachmentsAccepted()


def test_check_names_and_sizes_accepts_five_small_files() -> None:
    files = [(f"n{index}.md", 1_000) for index in range(5)]

    assert check_names_and_sizes(files) == AttachmentsAccepted()


def test_check_names_and_sizes_accepts_no_files() -> None:
    assert check_names_and_sizes([]) == AttachmentsAccepted()


def test_check_attachments_accepts_files_whose_content_agrees() -> None:
    files = [("notes.md", b"# Notes\n"), ("x.pdf", PDF), ("a.png", PNG)]

    assert check_attachments(files) == AttachmentsAccepted()


def test_check_attachments_refuses_the_first_file_whose_content_disagrees() -> None:
    files = [("notes.md", b"# Notes\n"), ("x.pdf", PNG), ("a.png", b"text")]

    assert check_attachments(files) == AttachmentsRefused(reason="x.pdf: not a PDF")


def test_check_attachments_checks_sizes_before_content() -> None:
    files = [("big.md", b"a" * (MAX_TEXT_BYTES + 1)), ("x.pdf", PNG)]

    assert check_attachments(files) == AttachmentsRefused(reason="big.md: over 5 MB")


def test_check_attachments_refuses_more_than_five_files() -> None:
    files = [(f"n{index}.md", b"hi") for index in range(6)]

    assert check_attachments(files) == AttachmentsRefused(reason="6 files: at most 5 per message")


def test_check_pages_refuses_a_pdf_over_100_pages() -> None:
    assert check_pages("big.pdf", 101) == AttachmentsRefused(reason="big.pdf: over 100 pages")


def test_check_pages_accepts_a_pdf_of_exactly_100_pages() -> None:
    assert check_pages("spec.pdf", 100) == AttachmentsAccepted()


@pytest.mark.parametrize(
    ("size", "words"),
    [
        (0, "0 B"),
        (999, "999 B"),
        (1_000, "1 KB"),
        (12_000, "12 KB"),
        (12_499, "12 KB"),
        (12_500, "13 KB"),
        (999_499, "999 KB"),
        (999_500, "1 MB"),
        (3_400_000, "3.4 MB"),
        (3_449_999, "3.4 MB"),
        (5_000_000, "5 MB"),
        (40_000_000, "40 MB"),
    ],
)
def test_word_size_rounds_to_whole_kb_and_tenths_of_a_mb(size: int, words: str) -> None:
    assert word_size(size) == words
