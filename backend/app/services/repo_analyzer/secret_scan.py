"""Remove credentials from repo text before it is stored, embedded or sent to a model.

A wrongly removed string costs the interview one word of context, while a missed secret leaves our
control for good. So known key formats are always removed. Literals next to a name like `password`
are removed unless they are clearly words or placeholders.

The input can be hostile, so every pattern runs in linear time. After a fixed prefix, a repetition
is either bounded, or the text it scans can't contain the start of another match that scans it too.
"""

import math
import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass

MARK = "[REDACTED_SECRET]"

Span = tuple[int, int]
Match = re.Match[str]

_MIN_PASSWORD_LENGTH = 4
_MIN_KEY_LENGTH = 8
_MIN_KEY_ENTROPY = 3.0  # bits per character: eight different characters, or a longer mix

# Parsed code names its string literals with quotes. Elsewhere (YAML, Dockerfiles, docs) a bare
# word after `password:` is a value too.
_CODE_SUFFIXES = (".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".tsx")

# Stands for a value without being one: `${VAR}`, `{name}`, `<your-key>`, `$VAR`, `%s`, `xxxxxx`
_TEMPLATE = re.compile(
    r"\$\{|\$\(|\{[^{}]{0,80}\}|<[^<>]{1,80}>|^\$\w+$|%\(|%[sd]\b|(.)\1{5}|(?:^|[-_.\[])your"
    r"|\[REDACTED",
    re.ASCII | re.IGNORECASE,
)
_PLACEHOLDER = re.compile(
    r"change[-_ ]?(?:me|this|it)|example|placeholder|dummy|replace|insert|todo|fixme|redacted"
    r"|not[-_]a?[-_]?(?:real|secret)",
    re.IGNORECASE,
)
# Identifiers, header names, file paths and hyphenated phrases, such as `X-API-Key` or `step-2`
_WORDS = re.compile(r"[-_./:@]*+(?:(?:[A-Za-z]++|\d{1,3}+)(?:[-_./:]++|$))++")
_LONG_LETTERS = re.compile(r"[A-Za-z]{20,}+")
# Google shows app passwords as four groups of four letters. People paste them with the spaces.
_APP_PASSWORD = re.compile(r"[a-z]{4}(?: ?[a-z]{4}){3}")


def redact(text: str, path: str = "") -> tuple[str, int]:
    """Replace every secret with a marker. Returns the new text and the number of secrets found.

    The number of lines never changes, because later stages cite line numbers. `path` only decides
    whether unquoted values count, as they do in configuration files.
    """
    parts: list[str] = []
    position = 0
    spans = _merge(sorted(_find(text, path)))
    for start, end in spans:
        parts += text[position:start], MARK, "\n" * text.count("\n", start, end)
        position = end
    return "".join([*parts, text[position:]]), len(spans)


def _find(text: str, path: str) -> Iterator[Span]:
    yield from _private_keys(text)
    lowered = text.lower()
    rules = _RULES if path.lower().endswith(_CODE_SUFFIXES) else (*_RULES, _UNQUOTED_ASSIGNMENT)
    for rule in rules:
        if any(hint in lowered for hint in rule.hints):
            for match in rule.pattern.finditer(text):
                if rule.is_secret(match):
                    yield match.span("secret")


def _merge(spans: list[Span]) -> list[Span]:
    merged: list[Span] = []
    for start, end in spans:
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


# Private keys

_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]{0,30}PRIVATE KEY(?: BLOCK)?-----(?P<body>(?:[^-]|-(?!----))*+)"
)
_KEY_LINE = re.compile(r"[A-Za-z0-9+/=]{40,}+")
_MAX_CUT_OFF_KEY = 10_000


def _private_keys(text: str) -> Iterator[Span]:
    for match in _PRIVATE_KEY.finditer(text):
        start, end = match.span("body")
        if not text.startswith("-----END", end):
            end = min(end, start + _MAX_CUT_OFF_KEY)
        # Code that handles keys mentions the BEGIN and END lines too, with no key in between
        lines = [m for m in _KEY_LINE.finditer(text, start, end) if _is_mixed(m[0])]
        if not lines:
            continue
        if not text.startswith("-----END", end):
            end = lines[-1].end()
        body = text[start:end]
        # Leave the line breaks around the key where they are
        yield start + len(body) - len(body.lstrip()), start + len(body.rstrip())


def _is_mixed(value: str) -> bool:
    return (
        any(char.isdigit() for char in value)
        and any(char.isupper() for char in value)
        and any(char.islower() for char in value)
    )


# Rules


@dataclass(frozen=True)
class _Rule:
    hints: tuple[str, ...]  # lower case; without any of these in the text the rule is skipped
    pattern: re.Pattern[str]  # the group `secret` is what gets replaced
    is_secret: Callable[[Match], bool]


def _is_literal(match: Match) -> bool:
    return not _TEMPLATE.search(match["secret"])


def _looks_like_password(value: str) -> bool:
    if _APP_PASSWORD.fullmatch(value):
        return True
    return (
        len(value) >= _MIN_PASSWORD_LENGTH
        and not any(char.isspace() for char in value)
        and not _is_words(value)
    )


def _looks_like_key(value: str) -> bool:
    return (
        len(value) >= _MIN_KEY_LENGTH
        and not any(char.isspace() for char in value)
        and not _is_words(value)
        and _entropy(value) >= _MIN_KEY_ENTROPY
    )


def _is_assigned_secret(match: Match) -> bool:
    value = match["secret"]
    if _TEMPLATE.search(value) or _PLACEHOLDER.search(value) or "://" in value:
        return False  # credentials inside a URL have their own rule
    return _looks_like_password(value) if match["password"] else _looks_like_key(value)


def _is_unquoted_secret(match: Match) -> bool:
    is_code = match.string[match.end() : match.end() + 1] in {"(", "[", "{"}
    return not is_code and _is_assigned_secret(match)


def _is_header_secret(match: Match) -> bool:
    return _is_literal(match) and _looks_like_key(match["secret"])


def _is_words(value: str) -> bool:
    if not _WORDS.fullmatch(value):
        return False
    # Some random keys have no digits, but words don't mix capitals in like this
    return not any(
        0.25 <= sum(char.isupper() for char in run) / len(run) <= 0.75
        for run in _LONG_LETTERS.findall(value)
    )


def _entropy(value: str) -> float:
    size = len(value)
    return -sum(n / size * math.log2(n / size) for n in Counter(value).values())


def _token(prefixes: str, rest: str) -> _Rule:
    """A key format that starts with one of the space-separated prefixes."""
    options = prefixes.split()
    start = "|".join(re.escape(prefix) for prefix in options)
    return _Rule(
        hints=tuple(prefix.lower() for prefix in options),
        pattern=re.compile(rf"(?<![A-Za-z0-9])(?P<secret>(?:{start}){rest})", re.ASCII),
        is_secret=_is_literal,
    )


def _context(hints: str, pattern: str, is_secret: Callable[[Match], bool] = _is_literal) -> _Rule:
    """A secret that is recognised by what surrounds it."""
    return _Rule(tuple(hints.split()), re.compile(pattern, re.ASCII | re.VERBOSE), is_secret)


_NAME = r"""
    (?i:
        (?P<password> pass(?:word|wd|phrase) | pwd | (?<![a-z])pass | identified[ ]by )
        | secret | token | credential
        | (?:access|account|api|app|auth|client|consumer|encryption|fernet|jwt|master|private
            |secret|service|session|shared|signing|webhook)[_-]?key
    )
    s?+ (?i:[_-]?(?:hash|value|prod|production|dev|test|staging|live|\d{1,2}))?+
"""

_UNQUOTED_ASSIGNMENT = _context(
    "pass pwd secret token credential key",
    _NAME
    + r"""["']?+ [ \t]{0,20}+ (?:=>|[:=]) [ \t]{0,20}+
    (?P<secret> [^\s"'`,;(){}\[\]<>]{8,}+ )""",
    _is_unquoted_secret,
)

_RULES = (
    # Cloud and code hosting
    _token("AKIA ASIA ABIA ACCA", r"[A-Z0-9]{16}(?![A-Za-z0-9])"),
    _context(
        "secret",
        r"""(?i: aws_?secret(?:_?key)? | secret_?access_?key )
        ["'\]]{0,2}+ \s{0,5}+ (?:=>|[:=,]) \s{0,5}+ ["']?+
        (?P<secret> [A-Za-z0-9/+]{40} ) (?![A-Za-z0-9/+])""",
    ),
    _context(  # passed together with its key id, as in client("s3", "AKIA...", "...")
        "akia asia",
        r"""A[KS]IA[A-Z0-9]{16} [\s"',:;|]{1,10}+
        (?P<secret> [A-Za-z0-9/+]{40} ) (?![A-Za-z0-9/+])""",
    ),
    _context("accountkey=", r"AccountKey=(?P<secret> [A-Za-z0-9+/]{40,}+ ={0,2}+ )"),
    _token("AIza", r"[\w-]{35}"),
    _token("AQ. GOCSPX- ya29. 1//0", r"[\w-]{20,}+"),
    _token("ghp_ gho_ ghu_ ghs_ ghr_ github_pat_", r"\w{30,}+(?:\.[\w-]{10,}+){0,2}"),
    _token("glpat- sb_secret_ sbp_ dop_v1_", r"[\w-]{20,}+"),
    _token("npm_", r"[A-Za-z0-9]{36}"),
    _token("pypi-AgE", r"[\w-]{50,}+"),
    # AI providers
    _token("sk-ant- sk-proj- sk-svcacct- sk-admin- sk-or- sk-lf-", r"[\w-]{20,}+"),
    _token("sk-", r"[A-Za-z0-9]{32,}+"),
    _token("gsk_ hf_ xai- pplx-", r"[A-Za-z0-9]{30,}+"),
    # Payments and messaging
    _token("sk_live_ sk_test_ rk_live_ rk_test_", r"[A-Za-z0-9]{10,}+"),
    _token("whsec_", r"[A-Za-z0-9+/=]{20,}+"),
    _token("xox", r"[abcdeprs][.-][\w.%-]{10,}+"),
    _token("xapp-", r"[\w-]{10,}+"),
    _token("SG.", r"[\w-]{16,}+\.[\w-]{16,}+"),
    _context(
        "hooks.slack.com",
        r"hooks\.slack\.com/(?:services|workflows|triggers)/(?P<secret> [\w/+-]{20,}+ )",
    ),
    _context(
        "/api/webhooks/",
        r"discord(?:app)?\.com/api/webhooks/(?P<secret> \d++ / [\w-]{20,}+ )",
    ),
    # Any service
    _context("eyj", r"(?<![\w-])(?P<secret> eyJ[\w-]{10,}+ \. eyJ[\w-]{10,}+ (?:\.[\w-]*+)?+ )"),
    _context(
        "://",
        r"""(?<=[A-Za-z0-9])://[^\s:/@"'`<>]*+ : (?P<secret> [^\s/"'`<>]+ ) @""",
    ),
    _context(
        "bearer basic",
        r"\b(?i:bearer|basic)\s{1,4}+(?P<secret> [\w.~+/=-]{16,}+ )",
        _is_header_secret,
    ),
    _context(
        "pass pwd secret token credential key identified",
        _NAME
        + r"""
        (?:
            ["'`] \s{0,5}+ ,                                  # getenv("API_KEY", "default")
            | ["'`\])]{0,3}+
              (?: \s{0,5}+ : \s{0,5}+ [\w\[\].,\x20|]{1,40}+ (?==) )?+   # a type annotation
              \s{0,20}+
              (?: ={1,3}+ | :=?+ | => | \|\| | \?\? | or\b | (?<=\s)(?=') )  # SQL has only a space
        )
        \s{0,20}+
        (?: [\w.]{1,40}+ \( \s{0,20}+ )?+                     # SecretStr("..."), Buffer.from("...")
        [bfruBFRU]{0,2}+
        (?P<quote>["'`]) (?P<secret> (?: (?!(?P=quote))[^\\\n] | \\. )++ ) (?P=quote)""",
        _is_assigned_secret,
    ),
)
