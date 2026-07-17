"""Small PDFs built at run time, so no binary fixtures live in git."""

import io

from reportlab.pdfgen.canvas import Canvas


def make_pdf(*lines: str, link: tuple[str, str] | None = None) -> bytes:
    """One line of text each. `link` is (visible text, hidden URL)."""
    buffer = io.BytesIO()
    canvas = Canvas(buffer)
    y = 800
    for line in lines:
        canvas.drawString(50, y, line)
        y -= 18
    if link:
        canvas.drawString(50, y, link[0])
        canvas.linkURL(link[1], (50, y - 4, 250, y + 12))
    canvas.save()
    return buffer.getvalue()
