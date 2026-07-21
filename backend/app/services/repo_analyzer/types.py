"""Values passed between the analysis stages. Line numbers are 1-based and inclusive."""

from dataclasses import dataclass, field
from typing import Literal

Language = Literal["python", "javascript", "typescript", "tsx", "other"]
NodeKind = Literal["file", "class", "function"]
EdgeKind = Literal["imports", "calls", "defines"]


@dataclass(frozen=True)
class SourceFile:
    """A text file worth analysing. `path` is relative to the repo root, with forward slashes."""

    path: str
    language: Language
    text: str  # secrets already redacted, with line numbers unchanged


@dataclass(frozen=True)
class CodeNode:
    key: str  # unique in the repo: "path" for files, "path::Outer.name" for symbols
    kind: NodeKind
    path: str
    name: str  # file name, or the dotted symbol name such as "Cache.get"
    start_line: int
    end_line: int
    language: Language
    complexity: int = 1  # 1 + number of branches; 1 for files and classes


@dataclass(frozen=True)
class CodeEdge:
    src_key: str
    dst_key: str
    kind: EdgeKind


@dataclass(frozen=True)
class CodeGraph:
    nodes: list[CodeNode] = field(default_factory=list)
    edges: list[CodeEdge] = field(default_factory=list)


@dataclass(frozen=True)
class Chunk:
    """A contiguous slice of one file: the unit that is embedded, retrieved and cited."""

    path: str
    start_line: int
    end_line: int
    content: str
    node_key: str | None  # None for windows over code outside any symbol


@dataclass(frozen=True)
class Signal:
    """A soft observation for the reviewer. It never affects a score."""

    kind: str
    title: str
    explanation: str
