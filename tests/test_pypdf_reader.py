"""Tests for reading PDFs with pypdf: their pages and their text."""

import re

import pytest

from orbit.agent.application.ports import PdfUnreadable
from orbit.agent.external.pypdf_reader import PypdfReader
from tests.pdf_files import make_pdf


async def test_a_pdfs_pages_are_counted() -> None:
    assert await PypdfReader().count_pages(make_pdf("one", "two", "three")) == 3


async def test_a_pdfs_text_is_read_page_by_page() -> None:
    text = await PypdfReader().extract_text(make_pdf("Hello there", "Second page"))
    assert text == "Hello there\n\nSecond page"


async def test_content_that_isnt_a_pdf_is_unreadable() -> None:
    with pytest.raises(PdfUnreadable):
        await PypdfReader().count_pages(b"%PDF-1.4 garbage")


async def test_a_page_whose_text_cant_be_decoded_is_unreadable() -> None:
    bogus = re.sub(rb"/Length (\d+) >>", rb"/Length \1 /Filter /Bogus >>", make_pdf("Hi"))
    with pytest.raises(PdfUnreadable, match="text"):
        await PypdfReader().extract_text(bogus)
