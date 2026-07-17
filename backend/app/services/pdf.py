import io

import pdfplumber

MAX_PAGES = 15
MAX_CHARS = 60_000


class UnreadablePdfError(Exception):
    """Message is safe to show to the user."""


def extract_text(data: bytes) -> str:
    """Text of a resume, followed by its link targets: PDF links often hide the URL."""
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = pdf.pages[:MAX_PAGES]
            text = "\n\n".join(page.extract_text() or "" for page in pages).strip()
            urls = [str(link["uri"]) for page in pages for link in page.hyperlinks if link["uri"]]
    except Exception as exc:  # pdfplumber and pdfminer raise many unrelated types on bad files
        raise UnreadablePdfError("This PDF could not be read. It may be damaged.") from exc
    if not text:
        raise UnreadablePdfError("This PDF has no text. Scanned resumes are not supported.")
    hidden = [url for url in dict.fromkeys(urls) if url not in text]
    if hidden:
        text += "\n\nLink targets:\n" + "\n".join(hidden)
    # Postgres text cannot hold NUL
    return text.replace("\x00", "")[:MAX_CHARS]
