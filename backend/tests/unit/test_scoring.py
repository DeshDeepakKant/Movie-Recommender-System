import pytest

from app.services.scoring import is_verbatim


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ("expires after an hour", True),
        ("expires  after\nan hour", True),
        ("expires after one hour", False),
        ("", False),
        ("   ", False),
    ],
)
def test_quotes_must_be_word_for_word(quote: str, expected: bool) -> None:
    assert is_verbatim(quote, "Each entry expires after an\nhour, then we embed again.") is expected
