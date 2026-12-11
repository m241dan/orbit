"""PDFs read with pypdf: how many pages they have, and their text."""

import asyncio
import io

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from orbit.agent.application.ports import PdfUnreadable

_PDF_ERRORS = (PyPdfError, ValueError, KeyError, NotImplementedError)
"""What pypdf raises for a PDF it can't read: its own errors, and those of the structures and
filters it parses."""


class PypdfReader:
    """Reads PDFs with pypdf, off the event loop."""

    async def count_pages(self, data: bytes) -> int:
        return await asyncio.to_thread(_count_pages, data)

    async def extract_text(self, data: bytes) -> str:
        return await asyncio.to_thread(_extract_text, data)


def _count_pages(data: bytes) -> int:
    """The number of pages of the PDF ``data``."""
    return len(_open(data).pages)


def _extract_text(data: bytes) -> str:
    """The text of the PDF ``data``, its pages' each, a blank line between them."""
    try:
        return "\n\n".join(page.extract_text() for page in _open(data).pages)
    except _PDF_ERRORS as error:
        raise PdfUnreadable(f"Couldn't read the PDF's text: {error}") from error


def _open(data: bytes) -> PdfReader:
    """The PDF ``data``, opened, its page count read. Raises :class:`PdfUnreadable` when it
    can't be."""
    try:
        reader = PdfReader(io.BytesIO(data))
        len(reader.pages)
    except _PDF_ERRORS as error:
        raise PdfUnreadable(f"Couldn't read the PDF: {error}") from error
    return reader
