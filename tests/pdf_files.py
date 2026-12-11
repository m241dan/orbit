"""Small, real PDFs for the tests that read them, built by hand."""


def make_pdf(*pages: str) -> bytes:
    """A PDF with one page for each of ``pages``, each showing its text in Helvetica."""
    count = len(pages)
    kids = " ".join(f"{3 + 2 * index} 0 R" for index in range(count))
    font = 3 + 2 * count
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {count} >>",
        *(part for index, text in enumerate(pages) for part in _page(index, text, font)),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    return _assemble(objects)


def _page(index: int, text: str, font: int) -> tuple[str, str]:
    """The objects of the ``index``-th page, showing ``text`` in the font object ``font``: the
    page and its content stream."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
    page = (
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * index} 0 R "
        f"/Resources << /Font << /F1 {font} 0 R >> >> >>"
    )
    return page, f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"


def _assemble(objects: list[str]) -> bytes:
    """The PDF holding ``objects``, numbered from 1, with its cross-reference table."""
    body = b"%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{content}\nendobj\n".encode()
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    trailer = (
        f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF\n"
    )
    return body + trailer.encode()
