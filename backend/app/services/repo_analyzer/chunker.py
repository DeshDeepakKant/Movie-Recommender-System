"""Cut files into chunks that follow the code's own structure.

Chunks of one file never overlap, and `content` is always exactly the lines from `start_line` to
`end_line`, because the interviewer quotes them as `file:line`.
"""

import math
import re
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from app.services.repo_analyzer.parser import split_lines
from app.services.repo_analyzer.types import Chunk, CodeGraph, CodeNode, SourceFile

MAX_SYMBOL_LINES = 120
MAX_WINDOW_LINES = 60  # for code outside any symbol, and for configuration
# The embedding model reads 8,192 tokens, and dense code has as few as two characters per token
MAX_CHARS = 16_000

_PYTHON_IMPORTS = re.compile(
    r"^[ \t]*(?:from[ \t]+\S+[ \t]+import[ \t]*(?:\([^)]*\)|[^\n]*)|import[ \t][^\n]*)",
    re.MULTILINE,
)
_SCRIPT_IMPORTS = re.compile(
    r"^[ \t]*(?:"
    r"import\b[^;'\"()=]*['\"][^'\"\n]*['\"]"  # over any number of lines
    r"|export[ \t]+(?:type[ \t]+)?(?:\*|\{[^}]*\})[^;'\"\n]*from[ \t]*['\"][^'\"\n]*['\"]"
    r"|(?:const|let|var)[ \t][^=;]*=[ \t]*require\([^)\n]*\)"
    r");?",
    re.MULTILINE,
)
# A README repeats what the resume claims. It is no evidence for it, nor something to ask about.
_PROSE = re.compile(r"\.(?:md|markdown|rst)$|(?:^|/)readme(?:\.txt)?$", re.IGNORECASE)
_COMMENT_LINES = re.compile(r"^[ \t]*(?:#|//)[^\n]*", re.MULTILINE)
_WORD = re.compile(r"\w")


@dataclass(frozen=True)
class _File:
    source: SourceFile
    lines: list[str]
    children: dict[str, list[CodeNode]]  # by the key of the symbol or file that defines them


def make_chunks(files: Sequence[SourceFile], graph: CodeGraph) -> list[Chunk]:
    """Chunks for functions, class bodies and everything in between, in file order. Blocking."""
    nodes = {node.key: node for node in graph.nodes}
    children: dict[str, list[CodeNode]] = defaultdict(list)
    for edge in graph.edges:
        if edge.kind == "defines":
            children[edge.src_key].append(nodes[edge.dst_key])
    for siblings in children.values():
        siblings.sort(key=lambda node: (node.start_line, -node.end_line))

    chunks: list[Chunk] = []
    for source in files:
        if _PROSE.search(source.path):
            continue
        file = _File(source, split_lines(source.text), children)
        chunks += _split(file, source.path, None, 1, len(file.lines))
    return chunks


def _split(
    file: _File, key: str, symbol: CodeNode | None, first: int, last: int
) -> Iterator[Chunk]:
    """Chunks for the symbols defined by `key`, and for the lines of its own around them."""
    line = first
    for child in file.children.get(key, []):
        start, end = max(child.start_line, line), min(child.end_line, last)
        if start > end:
            continue  # shares its only line with the symbol before it
        yield from _own_lines(file, symbol, line, start - 1)
        is_short = end - start < MAX_SYMBOL_LINES
        if child.key not in file.children or (child.kind == "function" and is_short):
            yield from _windows(file, child.key, start, end, MAX_SYMBOL_LINES)
        else:
            yield from _split(file, child.key, child, start, end)
        line = end + 1
    yield from _own_lines(file, symbol, line, last)


def _own_lines(file: _File, symbol: CodeNode | None, first: int, last: int) -> Iterator[Chunk]:
    """Lines between symbols, unless they say nothing: blank, only imports, or `class A:` alone."""
    key = symbol.key if symbol else None
    for chunk in _windows(file, key, first, last, MAX_WINDOW_LINES):
        if file.source.language == "other":
            yield chunk
            continue
        imports = _PYTHON_IMPORTS if file.source.language == "python" else _SCRIPT_IMPORTS
        rest = _COMMENT_LINES.sub("", imports.sub("", chunk.content))
        telling = sum(bool(_WORD.search(line)) for line in rest.split("\n"))
        if telling > (1 if symbol and chunk.start_line == symbol.start_line else 0):
            yield chunk


def _windows(
    file: _File, key: str | None, first: int, last: int, max_lines: int
) -> Iterator[Chunk]:
    """Consecutive pieces of similar length, without blank lines at their edges."""
    count = last - first + 1
    if count <= 0:
        return
    size = math.ceil(count / math.ceil(count / max_lines))
    for start in range(first, last + 1, size):
        yield from _fit(file, key, start, min(start + size - 1, last))


def _fit(file: _File, key: str | None, first: int, last: int) -> Iterator[Chunk]:
    """One chunk, or several if it has too many characters. A line too long for any is data."""
    start, chars = first, 0
    for number in range(first, last + 1):
        length = len(file.lines[number - 1]) + 1
        if chars + length > MAX_CHARS:
            yield from _chunk(file, key, start, number - 1)
            start, chars = number, 0
        if length > MAX_CHARS:
            start = number + 1
        else:
            chars += length
    yield from _chunk(file, key, start, last)


def _chunk(file: _File, key: str | None, first: int, last: int) -> Iterator[Chunk]:
    while first <= last and not file.lines[first - 1].strip():
        first += 1
    while last >= first and not file.lines[last - 1].strip():
        last -= 1
    if first <= last:
        content = "\n".join(file.lines[first - 1 : last])
        yield Chunk(file.source.path, first, last, content, key)
