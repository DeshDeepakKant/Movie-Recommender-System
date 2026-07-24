import textwrap
from pathlib import Path

import pytest

from app.services.repo_analyzer.chunker import MAX_CHARS, make_chunks
from app.services.repo_analyzer.files import load_source_files
from app.services.repo_analyzer.parser import build_graph, split_lines
from app.services.repo_analyzer.types import Chunk, Language, SourceFile

SAMPLE_REPO = Path(__file__).parents[1] / "fixtures" / "sample_repo"
LANGUAGES: dict[str, Language] = {".py": "python", ".ts": "typescript", ".tsx": "tsx"}


def chunks_of(text: str, path: str = "a.py") -> list[Chunk]:
    language = LANGUAGES.get(Path(path).suffix, "other")
    files = [SourceFile(path, language, textwrap.dedent(text))]
    return make_chunks(files, build_graph(files))


def ranges(chunks: list[Chunk]) -> list[tuple[str | None, int, int]]:
    return [
        (c.node_key.partition("::")[2] if c.node_key else None, c.start_line, c.end_line)
        for c in chunks
    ]


def test_every_chunk_is_exactly_its_lines_and_none_overlap() -> None:
    files = load_source_files(SAMPLE_REPO)
    lines = {file.path: split_lines(file.text) for file in files}
    chunks = make_chunks(files, build_graph(files))
    assert len(chunks) > 15
    covered: set[tuple[str, int]] = set()
    for chunk in chunks:
        assert chunk.content == "\n".join(lines[chunk.path][chunk.start_line - 1 : chunk.end_line])
        here = {(chunk.path, line) for line in range(chunk.start_line, chunk.end_line + 1)}
        assert not here & covered
        covered |= here


def test_sample_class_is_cut_at_its_methods() -> None:
    files = [file for file in load_source_files(SAMPLE_REPO) if file.path.endswith("cache.py")]
    assert ranges(make_chunks(files, build_graph(files))) == [
        (None, 1, 3),  # docstring and import
        ("Cache", 6, 9),
        ("Cache.__init__", 11, 14),
        ("Cache.get", 16, 20),
        ("Cache.set", 22, 25),
        ("Cache._evict", 27, 29),
        ("Cache._expired", 31, 32),
    ]


def test_imports_comments_and_bare_headers_are_left_out() -> None:
    chunks = chunks_of(
        """\
        # Copyright
        import os
        from a import (
            b,
            c,
        )

        TTL = 60

        class A:
            def f(self):
                return 1
        """
    )
    assert ranges(chunks) == [(None, 1, 8), ("A.f", 11, 12)]
    assert chunks_of("import os\nfrom x import y\n\n# nothing here\n") == []


def test_python_import_does_not_hide_the_next_line() -> None:
    assert ranges(chunks_of('import os\nNAME = "x"\n')) == [(None, 1, 2)]


def test_script_imports_are_left_out() -> None:
    text = """\
        import React, {
          useState,
        } from 'react'
        import './style.css'
        export * from './other'
        const fs = require('fs')

        export function App() {
          return null
        }
        """
    assert ranges(chunks_of(text, "a.tsx")) == [("App", 8, 10)]


def test_small_nested_functions_stay_with_the_outer_one() -> None:
    text = "def outer():\n    def inner():\n        return 1\n    return inner\n"
    assert ranges(chunks_of(text)) == [("outer", 1, 4)]


def test_long_functions_become_even_windows_around_nested_ones() -> None:
    body = "".join(f"    x{n} = {n}\n" for n in range(100))
    plain = chunks_of(f"def f():\n{body}{body}")
    assert ranges(plain) == [("f", 1, 101), ("f", 102, 201)]

    nested = f"def f():\n{body}    def g():\n        return 1\n{body}"
    assert [(key, end - start + 1) for key, start, end in ranges(chunks_of(nested))] == [
        ("f", 51),
        ("f", 50),
        ("f.g", 2),
        ("f", 50),
        ("f", 50),
    ]


def test_configuration_is_windowed() -> None:
    chunks = chunks_of("FROM python\n" + "\n" * 70 + "RUN x\n" * 30, "Dockerfile")
    assert [chunk.node_key for chunk in chunks] == [None, None]
    assert (chunks[0].start_line, chunks[0].end_line) == (1, 1)  # trailing blank lines dropped
    assert chunks[1].end_line == 101


@pytest.mark.parametrize("path", ["README.md", "docs/design.rst", "web/README", "readme.txt"])
def test_prose_is_not_evidence(path: str) -> None:
    assert chunks_of("# Fast\nServes a million users\n", path) == []


@pytest.mark.parametrize("path", ["a.py", "a.sql"])
def test_chunks_have_a_size_limit_and_huge_lines_are_dropped(path: str) -> None:
    text = "a = 1\n" + "b" * (MAX_CHARS + 1) + "\n" + ("c = '" + "d" * 5000 + "'\n") * 5
    chunks = chunks_of(text, path)
    assert [(chunk.start_line, chunk.end_line) for chunk in chunks] == [(1, 1), (3, 5), (6, 7)]
    assert all(len(chunk.content) <= MAX_CHARS for chunk in chunks)


def test_symbols_sharing_a_line_are_not_indexed_twice() -> None:
    text = "const a = () => 1, b = () => 2\nconst c = () => 3\n"
    assert [(start, end) for _, start, end in ranges(chunks_of(text, "a.ts"))] == [(1, 1), (2, 2)]


def test_empty_files_have_no_chunks() -> None:
    assert chunks_of("") == []
    assert chunks_of("\n\n \n", "Makefile") == []
