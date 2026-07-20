"""Fake secrets are assembled from pieces, so that scanners do not block this repository."""

import time

import pytest

from app.services.repo_analyzer.secret_scan import MARK, redact

ALNUM = "aB3dE5fG7hJ9kL1mN2pQ4rS6tU8vW0xY"  # 32 characters, mixed
PEM = "-----BEGIN RSA " + "PRIVATE KEY-----"
PEM_END = "-----END RSA " + "PRIVATE KEY-----"

KNOWN_FORMATS = {
    "aws key id": "AKIA" + "IOSFODNN7ABCDEFG",
    "github": "ghp_" + ALNUM + "abcd",
    "github fine-grained": "github_" + "pat_11" + ALNUM + "_" + ALNUM,
    "google": "AIza" + "SyA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q",
    "slack": "xoxb" + "-123456789012-" + ALNUM,
    "stripe": "sk_" + "live_" + ALNUM,
    "openai": "sk-" + "proj-" + ALNUM,
    "anthropic": "sk-" + "ant-api03-" + ALNUM,
    "npm": "npm_" + ALNUM + "abcd",
    "jwt": "eyJ" + "hbGciOiJIUzI1NiJ9.eyJ" + "zdWIiOiIxMjM0In0.c2lnbmF0dXJl",
}


@pytest.mark.parametrize("secret", KNOWN_FORMATS.values(), ids=KNOWN_FORMATS)
def test_known_formats_are_removed_anywhere(secret: str) -> None:
    for template in ('client = Client("{}")', "# old one: {}", "see {} for details"):
        for path in ("a.py", "README.md"):
            assert redact(template.format(secret), path) == (template.format(MARK), 1)


@pytest.mark.parametrize(
    ("text", "path", "expected"),
    [
        ('password = "hunter2x9"', "a.py", f'password = "{MARK}"'),
        ('api_key: str = "q8Zx0pLm3vTr"', "a.py", f'api_key: str = "{MARK}"'),
        ("const jwtSecret = 'q8Zx0pLm3vTr'", "a.ts", f"const jwtSecret = '{MARK}'"),
        ('getenv("API_KEY", "q8Zx0pLm3vTr")', "a.py", f'getenv("API_KEY", "{MARK}")'),
        ("POSTGRES_PASSWORD: hunter2x9", "compose.yml", f"POSTGRES_PASSWORD: {MARK}"),
        ("postgres://app:hunter2@db/app", "a.py", f"postgres://app:{MARK}@db/app"),
        ("redis://:hunter2@cache:6379", "a.py", f"redis://:{MARK}@cache:6379"),
    ],
)
def test_assigned_literals_lose_only_the_value(text: str, path: str, expected: str) -> None:
    assert redact(text, path) == (expected, 1)


@pytest.mark.parametrize(
    "text",
    [
        'password = os.environ["DB_PASSWORD"]',
        "api_key = settings.api_key.get_secret_value()",
        'password = "changeme"',
        'API_KEY = "<your-key>"',
        "PASSWORD=${DB_PASSWORD}",
        "def login(password: str, token: str | None = None) -> None:",
        'token_type = "bearer"',
        'header = "X-API-Key"',
        "https://github.com/asha/doc-chat",
        "commit 3f2a9c1b7d5e8f60a1b2c3d4e5f60718293a4b5c",
        "postgres://user:password@localhost/db".replace("password", "{password}"),
        "max_tokens = 4096",
    ],
)
def test_ordinary_code_is_left_alone(text: str) -> None:
    for path in ("a.py", "README.md"):
        assert redact(text, path) == (text, 0)


def test_private_keys_keep_their_line_numbers() -> None:
    body = "\n".join([ALNUM * 2] * 5)
    text = f'KEY = """{PEM}\n{body}\n{PEM_END}"""\nafter = 1\n'
    cleaned, found = redact(text, "a.py")
    assert found == 1
    assert ALNUM not in cleaned
    assert cleaned.count("\n") == text.count("\n")
    assert cleaned.split("\n")[7] == "after = 1"


def test_code_that_only_mentions_key_markers_survives() -> None:
    text = f'if line.startswith("{PEM}"):\n    return parse(line)\n'
    assert redact(text, "a.py") == (text, 0)


@pytest.mark.parametrize(
    "unit",
    [
        "a",
        " ",
        "=",
        '"',
        "\\",
        "-----",
        PEM,
        PEM + "a",
        "://",
        "://a:",
        "://a:b",
        "eyJ",
        "eyJ" + "a" * 11 + ".",
        "password",
        "password ",
        "password=",
        'password="',
        "password: ",
        "password: a, ",
        "secret_key_",
        "token = a.b(",
        "Bearer ",
        "AKIA",
        "sk-",
        "{",
        "<",
        "a" * 39 + "/",
    ],
)
def test_hostile_files_take_linear_time(unit: str) -> None:
    """A file may be 1 MB. Doubling the input must not come close to quadrupling the time."""

    def seconds(size: int) -> float:
        text = (unit * (size // len(unit) + 1))[:size]
        worst = 0.0
        for prefix in ("", 'password = "', "://a:"):
            start = time.perf_counter()
            cleaned, _ = redact(prefix + text, "README.md")
            worst = max(worst, time.perf_counter() - start)
            assert cleaned.count("\n") == text.count("\n")
        return worst

    small, large = seconds(50_000), seconds(200_000)
    assert large < 0.05 or large / small < 10, f"{small:.3f}s for 50 kB, {large:.3f}s for 200 kB"
