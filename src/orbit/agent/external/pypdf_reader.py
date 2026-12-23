import asyncio
import io

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from orbit.agent.application.ports import PdfUnreadable

_PDF_ERRORS = (PyPdfError, ValueError, KeyError, NotImplementedError)


class PypdfReader:
    async def count_pages(self, data: bytes) -> int:
        return await asyncio.to_thread(_count_pages, data)

    async def extract_text(self, data: bytes) -> str:
        return await asyncio.to_thread(_extract_text, data)


def _count_pages(data: bytes) -> int:
    return len(_open(data).pages)


def _extract_text(data: bytes) -> str:
    try:
        return "\n\n".join(page.extract_text() for page in _open(data).pages)
    except _PDF_ERRORS as error:
        raise PdfUnreadable(f"Couldn't read the PDF's text: {error}") from error


def _open(data: bytes) -> PdfReader:
    try:
        reader = PdfReader(io.BytesIO(data))
        len(reader.pages)
    except _PDF_ERRORS as error:
        raise PdfUnreadable(f"Couldn't read the PDF: {error}") from error
    return reader
