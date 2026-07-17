import pytest

from app.services.pdf import UnreadablePdfError, extract_text
from tests.support.pdf import make_pdf


def test_text_and_hidden_link_targets_are_extracted() -> None:
    url = "https://github.com/asha/docchat"
    text = extract_text(make_pdf("Asha Rao", "Built DocChat", link=("Source code", url)))
    assert "Built DocChat" in text
    assert url in text


def test_pdf_without_text_is_refused() -> None:
    with pytest.raises(UnreadablePdfError, match="no text"):
        extract_text(make_pdf())


def test_damaged_pdf_is_refused() -> None:
    with pytest.raises(UnreadablePdfError, match="could not be read"):
        extract_text(b"%PDF-1.7 this is not really a pdf")
