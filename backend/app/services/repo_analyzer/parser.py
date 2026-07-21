"""Turn source text into a code graph with tree-sitter. The code is only read, never run.

Each file is first read by itself: its symbols, what every name in a scope stands for, and the
calls and imports made there. Once all files are read, names are followed across files. A name that
could stand for two things stands for nothing, because a missing edge is better than a wrong one.
"""

import logging
import posixpath
import re
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from functools import cache
from typing import Literal

from tree_sitter import Language as Grammar
from tree_sitter import Node, Parser
from tree_sitter_language_pack import get_language

from app.services.repo_analyzer.types import CodeEdge, CodeGraph, CodeNode, NodeKind, SourceFile

logger = logging.getLogger(__name__)

# Limits that only hostile or generated code reaches. They keep the work linear in the file size.
MAX_PARSE_SECONDS = 5.0
MAX_NESTING = 50
MAX_HOPS = 40
MAX_PARTS = 10
_READ_BYTES = 64 * 1024

# Stand-ins for receivers, spelled so that they can't clash with an identifier
_THIS = "<this>"
_SUPER = "<super>"

_SCRIPT_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs", ".d.ts")
# TypeScript's ES modules import "./x.js" and mean "./x.ts"
_COMPILED_FROM = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
_SCRIPT_PROJECT_FILES = ("package.json", "tsconfig.json", "jsconfig.json")

_PLAIN_KEY = re.compile(r"[\w$-]+")
_OVERLOAD = re.compile(r"@\s*(?:\w+\.)*overload\s*")


def split_lines(text: str) -> list[str]:
    """The lines as git counts them: ended by "\\n" alone, with no empty one after the last."""
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def build_graph(files: Sequence[SourceFile]) -> CodeGraph:
    """Files, classes and functions, with what they define, import and call. Blocking."""
    readers = {file.path: _read(file) for file in files}
    resolver = _Resolver(readers)
    nodes: list[CodeNode] = []
    edges: dict[CodeEdge, None] = {}  # a dict keeps the order and drops duplicates
    for file in files:
        reader = readers[file.path]
        nodes.append(
            CodeNode(
                key=file.path,
                kind="file",
                path=file.path,
                name=posixpath.basename(file.path),
                start_line=1,
                end_line=max(1, len(split_lines(file.text))),
                language=file.language,
            )
        )
        nodes.extend(reader.nodes())
        edges.update((CodeEdge(src, dst, "defines"), None) for src, dst in reader.defines)
        for wanted in reader.imports:
            target = resolver.imported_file(wanted)
            if target is not None and target != file.path:
                edges[CodeEdge(file.path, target, "imports")] = None
        for call in reader.calls:
            callee = resolver.callee(call)
            if callee is not None and callee != call.scope.owner:
                edges[CodeEdge(call.scope.owner, callee, "calls")] = None
    return CodeGraph(nodes=nodes, edges=list(edges))


@dataclass(eq=False, slots=True)
class _Scope:
    """The body of a file, class, function or object literal, and what names in it stand for."""

    kind: Literal["module", "class", "function", "object"]
    owner: str  # key of the innermost symbol or file around the code in here
    prefix: str = ""  # what the names of symbols defined in here start with
    parent: "_Scope | None" = None
    key: str | None = None  # set if this is the body of a symbol
    visible: bool = True  # whether code inside can use the names without a receiver
    this: "_Scope | None" = None  # the class or object that `this` or `super` is about
    depth: int = 0
    end_byte: int = sys.maxsize
    names: defaultdict[str, "list[_Meaning]"] = field(default_factory=lambda: defaultdict(list))
    stars: "list[_Import]" = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _Import:
    importer: str
    source: str  # as written: "..package.module" or "./module"
    member: str | None = None  # None for the module itself


@dataclass(frozen=True, slots=True)
class _Name:
    """A dotted name such as `a.b.c`, to be looked up from `scope`."""

    scope: _Scope
    parts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Module:
    path: str | None  # None for a Python namespace package
    directory: str | None = None  # where a Python package looks for submodules


# What a name stands for: as written in one file, and after following it. None means unknown.
type _Meaning = _Scope | _Import | _Name | None
type _Value = _Scope | _Module | None


@dataclass(frozen=True, slots=True)
class _Symbol:
    key: str
    kind: NodeKind
    name: str
    lines: tuple[int, int]


# --- Reading one file -----------------------------------------------------------------------------


@cache
def _grammar(name: str) -> Grammar:
    # Downloads the grammar unless it is in the cache directory of tree-sitter-language-pack
    return get_language(name)


def _read(file: SourceFile) -> "_Reader":
    if file.language == "other":
        return _Reader(file)
    reader = _PythonReader(file) if file.language == "python" else _ScriptReader(file)
    source = file.text.removeprefix("\ufeff").encode("utf-8", "replace")
    parser = Parser(_grammar(file.language))
    deadline = time.monotonic() + MAX_PARSE_SECONDS
    try:
        tree = parser.parse(
            lambda offset, _: source[offset : offset + _READ_BYTES],
            progress_callback=lambda _offset, _has_error: time.monotonic() > deadline,
        )
    except ValueError:
        logger.warning("Gave up parsing %s: it took too long", file.path)
        return reader
    reader.read(tree.root_node)
    return reader


def _walk(root: Node) -> Iterator[Node]:
    """Every node, parents first. Iterative, so deep nesting can't exhaust the stack."""
    cursor = root.walk()
    while True:
        if cursor.node is not None:
            yield cursor.node
        if cursor.goto_first_child():
            continue
        while not cursor.goto_next_sibling():
            if not cursor.goto_parent():
                return


def _lines(node: Node) -> tuple[int, int]:
    start, end = node.start_point.row, node.end_point.row
    if end > start and node.end_point.column == 0:
        end -= 1  # the node ends with a line break
    return start + 1, end + 1


def _text(node: Node | None) -> str:
    return (node.text or b"").decode("utf-8", "replace") if node is not None else ""


def _identifier(node: Node | None) -> str:
    return _text(node) if node is not None and node.type == "identifier" else ""


def _field(node: Node | None, *names: str) -> Node | None:
    """The first of these fields that the node has."""
    if node is None:
        return None
    return next((child for name in names if (child := node.child_by_field_name(name))), None)


def _child_of_type(node: Node | None, *kinds: str) -> Node | None:
    if node is None:
        return None
    return next((child for child in node.named_children if child.type in kinds), None)


_NAMES = {"identifier", "shorthand_property_identifier_pattern"}
_NOT_BOUND = {
    *("attribute", "subscript", "call", "type", "comment"),
    *("member_expression", "subscript_expression", "call_expression", "this"),
}


def _bound_names(target: Node | None) -> list[str]:
    """The names that an assignment target, pattern or parameter list introduces, in order."""
    names = []
    todo = [target] if target is not None else []
    while todo:
        node = todo.pop()
        if node.type in _NAMES:
            names.append(_text(node))
        elif node.type == "pair_pattern":
            todo.extend(filter(None, [_field(node, "value")]))
        elif inner := _field(node, "name", "pattern", "left"):
            todo.append(inner)  # skips annotations and default values
        elif node.type not in _NOT_BOUND:
            todo.extend(reversed(node.named_children))
    return names


class _Reader:
    """Collects the symbols, names, imports and calls of one file."""

    def __init__(self, file: SourceFile) -> None:
        self.module = _Scope("module", owner=file.path)
        self.exports = _Scope("object", owner=file.path)  # JavaScript and TypeScript only
        self.symbols: list[_Symbol] = []
        self.defines: list[tuple[str, str]] = []
        self.imports: list[_Import] = []
        self.calls: list[_Name] = []
        self._file = file
        self._scope = self.module
        self._branches: Counter[str] = Counter()
        self._times_defined: Counter[str] = Counter()
        self._handlers: dict[str, Callable[[Node], None]] = {}
        # Noted about a node when its parent is read, under the node's id
        self._bodies: dict[int, _Scope] = {}
        self._extents: dict[int, tuple[int, int]] = {}

    def nodes(self) -> Iterator[CodeNode]:
        for symbol in self.symbols:
            yield CodeNode(
                key=symbol.key,
                kind=symbol.kind,
                path=self._file.path,
                name=symbol.name,
                start_line=symbol.lines[0],
                end_line=symbol.lines[1],
                language=self._file.language,
                complexity=1 + self._branches[symbol.key] if symbol.kind == "function" else 1,
            )

    def read(self, root: Node) -> None:
        for node in _walk(root):
            handler = self._handlers.get(node.type)
            if handler is None:
                continue
            while node.start_byte >= self._scope.end_byte:
                self._scope = self._scope.parent or self.module
            if self._scope.depth < MAX_NESTING:
                handler(node)

    def _define(self, kind: Literal["class", "function"], name: str, node: Node) -> _Scope:
        """Record a symbol and return its body, which is entered later."""
        body = self._nested(kind, name)
        self._times_defined[body.prefix] += 1
        times = self._times_defined[body.prefix]
        body.key = f"{self._file.path}::{body.prefix}" + (f"#{times}" if times > 1 else "")
        body.owner = body.key
        self.symbols.append(_Symbol(body.key, kind, body.prefix, self._extent(node)))
        self.defines.append((self._scope.owner, body.key))
        return body

    def _nested(self, kind: Literal["class", "function", "object"], name: str = "") -> _Scope:
        outer = self._scope
        return _Scope(
            kind,
            owner=outer.owner,
            prefix=f"{outer.prefix}.{name}" if outer.prefix and name else name or outer.prefix,
            parent=outer,
            this=outer.this,
            depth=outer.depth + 1,
        )

    def _enter(self, scope: _Scope, node: Node) -> None:
        scope.end_byte = node.end_byte
        self._scope = scope

    def _extent(self, node: Node) -> tuple[int, int]:
        """The node's lines, with any decorators, `export` or `const` in front of it."""
        return self._extents.get(node.id) or _lines(node)

    def _hide(self, target: Node | None, scope: _Scope | None = None) -> None:
        """Note that names now stand for values that can't be followed."""
        for name in _bound_names(target):
            (scope or self._scope).names[name].append(None)

    def _call(self, callee: Node | None) -> None:
        # Calling an instance runs its `__call__`, not the class
        if (parts := self._parts(callee)) and parts != ("self",):
            self.calls.append(_Name(self._scope, parts))

    def _inherit(self, scope: _Scope, base: Node) -> None:
        if parts := self._parts(base):
            scope.names[_SUPER].append(_Name(self._scope, parts))

    def _branch(self, _: Node) -> None:
        self._branches[self._scope.owner] += 1

    def _parts(self, node: Node | None) -> tuple[str, ...]:
        """The parts of a dotted name such as `a.b.c`, or () for any other expression."""
        parts: list[str] = []
        while node is not None and len(parts) < MAX_PARTS:
            if node.type in ("attribute", "member_expression"):
                parts.append(_text(_field(node, "attribute", "property")))
                node = _field(node, "object")
            elif head := self._head(node):
                return (head, *reversed(parts))
            else:
                break
        return ()

    def _head(self, node: Node) -> str:
        """The name an expression consists of, or "" if it isn't a name."""
        return _identifier(node)


class _PythonReader(_Reader):
    def __init__(self, file: SourceFile) -> None:
        super().__init__(file)
        self._overloads: set[int] = set()
        self._handlers = {
            "decorated_definition": self._decorated,
            "decorator": lambda node: self._call(next(iter(node.named_children), None)),
            "function_definition": self._function,
            "class_definition": self._class,
            "block": self._block,
            "lambda": self._inline,
            "list_comprehension": self._inline,
            "set_comprehension": self._inline,
            "dictionary_comprehension": self._inline,
            "generator_expression": self._inline,
            "import_statement": self._import,
            "import_from_statement": self._import_from,
            "call": lambda node: self._call(_field(node, "function")),
            "assignment": lambda node: self._hide(_field(node, "left")),
            "named_expression": lambda node: self._hide(_field(node, "name")),
            "for_in_clause": lambda node: self._hide(_field(node, "left")),
            "as_pattern": lambda node: self._hide(_field(node, "alias")),
            "case_pattern": self._capture_pattern,
            "keyword_pattern": self._capture_pattern,
            "splat_pattern": self._capture_pattern,
            "for_statement": self._for,
            "if_statement": self._branch,
            "elif_clause": self._branch,
            "while_statement": self._branch,
            "except_clause": self._branch,
            "case_clause": self._branch,
            "conditional_expression": self._branch,
            "boolean_operator": self._branch,
            "if_clause": self._branch,
        }

    def _head(self, node: Node) -> str:
        if node.type == "call":
            return _SUPER if _identifier(_field(node, "function")) == "super" else ""
        return super()._head(node)

    def _decorated(self, node: Node) -> None:
        definition = _field(node, "definition")
        if definition is None:
            return
        self._extents[definition.id] = _lines(node)
        decorators = (child for child in node.named_children if child.type == "decorator")
        if any(_OVERLOAD.fullmatch(_text(decorator)) for decorator in decorators):
            self._overloads.add(definition.id)

    def _function(self, node: Node) -> None:
        name = _text(_field(node, "name"))
        if not name:
            return
        outer = self._scope
        scope = self._define("function", name, node)
        if node.id not in self._overloads:
            outer.names[name].append(scope)
        parameters = _bound_names(_field(node, "parameters"))
        for parameter in parameters:
            scope.names[parameter].append(None)
        if outer.kind == "class":
            scope.this = outer
            if parameters and parameters[0] in ("self", "cls"):
                scope.names[parameters[0]] = [outer]
        # Decorators and default values run outside the function, so only its body is inside
        if body := _field(node, "body"):
            self._bodies[body.id] = scope

    def _class(self, node: Node) -> None:
        name = _text(_field(node, "name"))
        if not name:
            return
        scope = self._define("class", name, node)
        self._scope.names[name].append(scope)
        listed = _field(node, "superclasses")
        bases = [
            base
            for base in (listed.named_children if listed else [])
            if base.type not in ("keyword_argument", "comment")
        ]
        if len(bases) == 1:  # with several, the method resolution order would matter
            self._inherit(scope, bases[0])
        if body := _field(node, "body"):
            self._bodies[body.id] = scope

    def _block(self, node: Node) -> None:
        if scope := self._bodies.pop(node.id, None):
            self._enter(scope, node)

    def _inline(self, node: Node) -> None:
        scope = self._nested("function")
        self._hide(_field(node, "parameters"), scope)
        self._enter(scope, node)

    def _for(self, node: Node) -> None:
        self._branch(node)
        self._hide(_field(node, "left"))

    def _capture_pattern(self, node: Node) -> None:
        """`case` patterns bind a bare name, but only compare with a dotted one."""
        last = node.named_children[-1] if node.named_child_count else None
        if last and (last.type == "identifier" or last.named_child_count == 1):
            if last.type in ("identifier", "dotted_name"):
                self._hide(last)

    def _import(self, node: Node) -> None:
        for item in node.children_by_field_name("name"):
            module = _compact(_field(item, "name") or item)
            self.imports.append(_Import(self._file.path, module))
            if alias := _text(_field(item, "alias")):
                self._scope.names[alias].append(_Import(self._file.path, module))
            else:
                package = module.partition(".")[0]  # `import a.b` only binds `a`
                self._scope.names[package].append(_Import(self._file.path, package))

    def _import_from(self, node: Node) -> None:
        module = _compact(_field(node, "module_name"))
        for item in node.children_by_field_name("name"):
            name = _compact(_field(item, "name") or item)
            imported = _Import(self._file.path, module, name)
            self.imports.append(imported)
            self._scope.names[_text(_field(item, "alias")) or name].append(imported)
        if _child_of_type(node, "wildcard_import"):
            self.imports.append(_Import(self._file.path, module))
            self._scope.stars.append(_Import(self._file.path, module))


def _compact(node: Node | None) -> str:
    return "".join(_text(node).split())


_FUNCTION_VALUES = {"arrow_function", "function_expression", "generator_function"}
_WRAPPERS = {
    *("parenthesized_expression", "as_expression", "satisfies_expression"),
    *("type_assertion", "non_null_expression"),
}


def _unwrap(node: Node | None) -> Node | None:
    """Look through parentheses and type assertions."""
    while node is not None and node.type in _WRAPPERS:
        children = [child for child in node.named_children if child.type != "comment"]
        # `<T>value` puts the type first, `value as T` puts it last
        index = -1 if node.type == "type_assertion" else 0
        node = children[index] if children else None
    return node


def _string(node: Node | None) -> str:
    return _text(node)[1:-1] if node is not None and node.type == "string" else ""


def _required(node: Node | None) -> str:
    """The module in `require("module")` or `import("module")`, or ""."""
    if node is None or node.type != "call_expression":
        return ""
    function = _field(node, "function")
    if function is None or (function.type != "import" and _identifier(function) != "require"):
        return ""
    arguments = _field(node, "arguments")
    return _string(next(iter(arguments.named_children), None)) if arguments else ""


def _property_name(node: Node | None) -> str:
    """The name of a class or object member, or "" if it is computed or unusual."""
    if node is None or node.type == "computed_property_name":
        return ""
    if node.type == "string":
        name = _string(node)
        return name if _PLAIN_KEY.fullmatch(name) else ""
    return _text(node)


class _ScriptReader(_Reader):
    """JavaScript and TypeScript, with or without JSX."""

    def __init__(self, file: SourceFile) -> None:
        super().__init__(file)
        self._exported: dict[int, bool] = {}  # declarations, and whether they are the default
        self._reassigned: list[tuple[_Scope, str]] = []
        self._handlers = {
            "export_statement": self._export,
            "lexical_declaration": self._declaration,
            "variable_declaration": self._declaration,
            "variable_declarator": self._declarator,
            "function_declaration": self._function,
            "generator_function_declaration": self._function,
            "function_expression": self._function,
            "generator_function": self._function,
            "arrow_function": self._function,
            "method_definition": self._function,
            "class_declaration": self._class,
            "abstract_class_declaration": self._class,
            "class_body": self._class_body,
            "field_definition": self._class_field,
            "public_field_definition": self._class_field,
            "object": self._object,
            "pair": self._pair,
            "shorthand_property_identifier": self._shorthand,
            "import_statement": self._import,
            "call_expression": self._call_expression,
            "new_expression": lambda node: self._call(_field(node, "constructor")),
            "decorator": lambda node: self._call(next(iter(node.named_children), None)),
            "jsx_opening_element": self._element,
            "jsx_self_closing_element": self._element,
            "assignment_expression": self._assignment,
            "for_in_statement": self._for_in,
            "catch_clause": self._catch,
            "binary_expression": self._binary,
            "if_statement": self._branch,
            "for_statement": self._branch,
            "while_statement": self._branch,
            "do_statement": self._branch,
            "switch_case": self._branch,
            "ternary_expression": self._branch,
        }

    def read(self, root: Node) -> None:
        super().read(root)
        for start, name in self._reassigned:
            scope: _Scope | None = start
            while scope and not (scope.visible and name in scope.names):
                scope = scope.parent
            if scope:
                scope.names[name].append(None)

    def _head(self, node: Node) -> str:
        return {"this": _THIS, "super": _SUPER}.get(node.type) or super()._head(node)

    # Definitions

    def _meaning(self, value: Node | None, name: str, extent: tuple[int, int]) -> _Meaning:
        """What `name` stands for once this expression is assigned to it.

        Without a name, a function or class keeps its own, or else is called "default".
        """
        node = _unwrap(value)
        if node is None:
            return None
        if node.type in _FUNCTION_VALUES or node.type == "class":
            self._extents[node.id] = extent
            name = name or _text(_field(node, "name")) or "default"
            if node.type == "class":
                return self._define_class(name, node)
            self._bodies[node.id] = self._define("function", name, node)
            return self._bodies[node.id]
        if node.type == "object":
            self._bodies[node.id] = self._nested("object", name)
            self._bodies[node.id].visible = False
            return self._bodies[node.id]
        if source := _required(node):
            return _Import(self._file.path, source)
        if node.type == "member_expression" and (source := _required(_field(node, "object"))):
            return _Import(self._file.path, source, _text(_field(node, "property")))
        parts = self._parts(node)
        return _Name(self._scope, parts) if parts else None

    def _declaration(self, node: Node) -> None:
        declarators = [c for c in node.named_children if c.type == "variable_declarator"]
        if len(declarators) == 1:
            self._extents[declarators[0].id] = self._extent(node)
        if node.id in self._exported:
            self._exported.update((declarator.id, False) for declarator in declarators)

    def _declarator(self, node: Node) -> None:
        target, value = _field(node, "name"), _field(node, "value")
        if target is None:
            return
        if target.type == "identifier":
            name = _text(target)
            meanings = {name: self._meaning(value, name, self._extent(node))}
        else:
            meanings = self._destructured(target, _unwrap(value))
        for name, meaning in meanings.items():
            self._scope.names[name].append(meaning)
            if node.id in self._exported:
                self.exports.names[name].append(meaning)

    def _destructured(self, target: Node, value: Node | None) -> dict[str, _Meaning]:
        meanings: dict[str, _Meaning] = dict.fromkeys(_bound_names(target))
        source, parts = _required(value), self._parts(value)
        if target.type != "object_pattern" or not (source or parts):
            return meanings
        for child in target.named_children:
            local = _field(child, "value") if child.type == "pair_pattern" else child
            if local is None or local.type not in _NAMES:
                continue
            member = _property_name(_field(child, "key") or child)
            meanings[_text(local)] = (
                _Import(self._file.path, source, member)
                if source
                else _Name(self._scope, (*parts, member))
            )
        return meanings

    def _function(self, node: Node) -> None:
        outer = self._scope
        scope = self._bodies.pop(node.id, None)
        name = ""
        if node.type == "method_definition" and outer.kind in ("class", "object"):
            name = _property_name(_field(node, "name"))
        elif node.type.endswith("_declaration"):
            name = _text(_field(node, "name"))
        if name:
            scope = self._define("function", name, node)
            self._bind(name, scope, node)
        if scope is None:  # anonymous: what it does counts for the symbol around it
            scope = self._nested("function")
            if node.type != "arrow_function":
                scope.this = None
        elif node.type != "arrow_function":
            scope.this = outer if outer.kind in ("class", "object") else None
        self._hide(_field(node, "parameters", "parameter"), scope)
        self._enter(scope, node)

    def _class(self, node: Node) -> None:
        if name := _text(_field(node, "name")):
            self._bind(name, self._define_class(name, node), node)

    def _define_class(self, name: str, node: Node) -> _Scope:
        scope = self._define("class", name, node)
        scope.visible = False
        scope.this = scope
        heritage = _child_of_type(node, "class_heritage")
        extended = _child_of_type(heritage, "extends_clause")
        base = _field(extended, "value") or (
            next(iter(heritage.named_children), None) if heritage and not extended else None
        )
        if base is not None and base.type != "implements_clause":
            self._inherit(scope, base)
        if body := _field(node, "body"):
            self._bodies[body.id] = scope
        return scope

    def _bind(self, name: str, scope: _Scope, node: Node) -> None:
        self._scope.names[name].append(scope)
        if node.id in self._exported:
            self.exports.names["default" if self._exported[node.id] else name].append(scope)

    def _class_body(self, node: Node) -> None:
        scope = self._bodies.pop(node.id, None)
        if scope is None:
            scope = self._nested("function")
            scope.this = None
        self._enter(scope, node)
        # TypeScript puts the decorators of a method next to it, not inside it
        decorator: Node | None = None
        for child in node.named_children:
            if child.type == "decorator":
                decorator = decorator or child
            elif child.type != "comment":
                if decorator is not None:
                    self._extents[child.id] = (_lines(decorator)[0], _lines(child)[1])
                decorator = None

    def _class_field(self, node: Node) -> None:
        name = _property_name(_field(node, "name", "property"))
        if name and self._scope.kind == "class":
            value = _unwrap(_field(node, "value"))
            is_function = value is not None and value.type in _FUNCTION_VALUES
            meaning = self._meaning(value, name, self._extent(node)) if is_function else None
            self._scope.names[name].append(meaning)

    def _object(self, node: Node) -> None:
        scope = self._bodies.pop(node.id, None)
        self._enter(scope or self._nested("function"), node)

    def _pair(self, node: Node) -> None:
        name = _property_name(_field(node, "key"))
        if name and self._scope.kind == "object":
            meaning = self._meaning(_field(node, "value"), name, _lines(node))
            self._scope.names[name].append(meaning)

    def _shorthand(self, node: Node) -> None:
        if self._scope.kind == "object":
            self._scope.names[_text(node)].append(_Name(self._scope, (_text(node),)))

    def _assignment(self, node: Node) -> None:
        left, right = _field(node, "left"), _field(node, "right")
        match self._parts(left):
            case (name,):
                self._reassigned.append((self._scope, name))
            case ("module", "exports"):
                self.exports.names["default"].append(self._meaning(right, "", _lines(node)))
            case ("exports", name) | ("module", "exports", name):
                self.exports.names[name].append(self._meaning(right, name, _lines(node)))

    # Imports and exports

    def _import(self, node: Node) -> None:
        clause = _child_of_type(node, "import_clause", "import_require_clause")
        source = _string(_field(node, "source") or _field(clause, "source"))
        if not source:
            return
        module = _Import(self._file.path, source)
        self.imports.append(module)
        names = self._scope.names
        for child in clause.named_children if clause else []:
            if child.type == "identifier":
                is_default = clause is not None and clause.type == "import_clause"
                member = "default" if is_default else None
                names[_text(child)].append(_Import(self._file.path, source, member))
            elif child.type == "namespace_import":
                names[_text(_child_of_type(child, "identifier"))].append(module)
            elif child.type == "named_imports":
                for name, alias in _specifiers(child):
                    names[alias].append(_Import(self._file.path, source, name))

    def _export(self, node: Node) -> None:
        exports = self.exports
        if declaration := _field(node, "declaration"):
            self._extents[declaration.id] = _lines(node)
            self._exported[declaration.id] = any(c.type == "default" for c in node.children)
            return
        value = _field(node, "value") or _child_of_type(node, "identifier")  # `export = value`
        if value:
            exports.names["default"].append(self._meaning(value, "", _lines(node)))
            return
        source = _string(_field(node, "source"))
        if source:
            self.imports.append(_Import(self._file.path, source))
        if clause := _child_of_type(node, "export_clause"):
            for name, alias in _specifiers(clause):
                exports.names[alias].append(
                    _Import(self._file.path, source, name)
                    if source
                    else _Name(self.module, (name,))
                )
        elif namespace := _child_of_type(node, "namespace_export"):
            name = _text(_child_of_type(namespace, "identifier"))
            exports.names[name].append(_Import(self._file.path, source))
        elif source:
            exports.stars.append(_Import(self._file.path, source))

    # Calls, and other things that bind names or branch

    def _call_expression(self, node: Node) -> None:
        if source := _required(node):
            self.imports.append(_Import(self._file.path, source))
        else:
            self._call(_field(node, "function"))

    def _element(self, node: Node) -> None:
        """`<Component />` runs an in-repo component; lower-case names are HTML elements."""
        name = _field(node, "name")
        if name and (name.type == "member_expression" or _text(name)[:1].isupper()):
            self._call(name)

    def _for_in(self, node: Node) -> None:
        self._branch(node)
        self._hide(_field(node, "left"))

    def _catch(self, node: Node) -> None:
        self._branch(node)
        self._hide(_field(node, "parameter"))

    def _binary(self, node: Node) -> None:
        operator = _field(node, "operator")
        if operator and operator.type in ("&&", "||", "??"):
            self._branch(node)


def _specifiers(clause: Node) -> Iterator[tuple[str, str]]:
    """The (name, alias) pairs of `{ name, name as alias }`."""
    for child in clause.named_children:
        if name := _text(_field(child, "name")):
            yield name, _text(_field(child, "alias")) or name


# --- Following names across files -----------------------------------------------------------------


class _Resolver:
    def __init__(self, readers: dict[str, _Reader]) -> None:
        self._readers = readers
        self._python_dirs = {
            directory
            for path, reader in readers.items()
            if isinstance(reader, _PythonReader)
            for directory in _ancestors(path)
        }
        self._known: dict[tuple[_Scope, str], _Value] = {}
        self._modules: dict[tuple[str, str], _Module | None] = {}
        self._hops = 0

    def imported_file(self, wanted: _Import) -> str | None:
        module = self._module(wanted)
        if module is None:
            return None
        if wanted.member is not None and module.directory is not None:
            # `from package import module` is about the module, unless the package redefines it
            submodule = self._find_python(module.directory, wanted.member)
            if submodule and submodule.path and submodule == self._imported(wanted):
                return submodule.path
        return module.path

    def callee(self, call: _Name) -> str | None:
        """The key of the function or class that is called, if that is certain."""
        value = self._follow(call)
        if isinstance(value, _Module):  # `require("./x")()`
            value = self._attribute(value, "default")
        return value.key if isinstance(value, _Scope) else None

    # Names

    def _follow(self, name: _Name) -> _Value:
        head, *rest = name.parts
        value: _Value
        if head == _THIS:
            value = name.scope.this
        elif head == _SUPER:
            value = self._base(name.scope.this)
        else:
            value = self._lookup(name.scope, head)
        for part in rest:
            value = self._attribute(value, part)
        return value

    def _lookup(self, start: _Scope, name: str) -> _Value:
        scope: _Scope | None = start
        while scope is not None:
            # Code in a class body sees the names there, but code in its methods doesn't
            reachable = scope.visible and (scope.kind != "class" or scope is start)
            if reachable and (name in scope.names or scope.stars):
                return self._member(scope, name)
            scope = scope.parent
        return None

    def _member(self, scope: _Scope, name: str) -> _Value:
        """What `name` stands for in this scope, if that is certain."""
        key = (scope, name)
        if key not in self._known:
            self._known[key] = None  # the answer for a name that is defined through itself
            if self._hops < MAX_HOPS:
                self._hops += 1
                if name in scope.names:
                    values = {self._evaluate(meaning) for meaning in scope.names[name]}
                else:
                    values = {self._from_star(star, name) for star in scope.stars} - {None}
                self._hops -= 1
                if len(values) == 1:
                    self._known[key] = values.pop()
        return self._known[key]

    def _evaluate(self, meaning: _Meaning) -> _Value:
        if isinstance(meaning, _Import):
            return self._imported(meaning)
        return self._follow(meaning) if isinstance(meaning, _Name) else meaning

    def _attribute(self, value: _Value, name: str) -> _Value:
        if isinstance(value, _Module):
            return self._module_attribute(value, name)
        if value is None or value.kind == "function":
            return None
        if value.kind == "object":
            return self._member(value, name)
        for _ in range(MAX_HOPS):  # up the inheritance chain
            if value is None or name in value.names:
                break
            value = self._base(value)
        return self._member(value, name) if value is not None else None

    def _base(self, scope: _Scope | None) -> _Scope | None:
        """The base class, if there is exactly one and it is in the repo."""
        if scope is None or _SUPER not in scope.names:
            return None
        base = self._member(scope, _SUPER)
        return base if isinstance(base, _Scope) and base.kind == "class" else None

    # Modules

    def _imported(self, wanted: _Import) -> _Value:
        module = self._module(wanted)
        if module is None or wanted.member is None:
            return module
        if module.path == wanted.importer:  # `from . import module` in an `__init__.py`
            return self._submodule(module, wanted.member)
        return self._module_attribute(module, wanted.member)

    def _from_star(self, star: _Import, name: str) -> _Value:
        hidden = name == "default" or name.startswith("_")
        module = None if hidden else self._module(star)
        return self._module_attribute(module, name) if module else None

    def _module_attribute(self, module: _Module, name: str) -> _Value:
        reader = self._readers.get(module.path) if module.path else None
        if isinstance(reader, _ScriptReader):
            return self._exported(module, reader.exports, name)
        if reader is not None and (name in reader.module.names or reader.module.stars):
            value = self._member(reader.module, name)
            if value is not None or name in reader.module.names:
                return value
        return self._submodule(module, name)

    def _exported(self, module: _Module, exports: _Scope, name: str) -> _Value:
        if name in exports.names or exports.stars:
            value = self._member(exports, name)
            if value is not None or name in exports.names:
                return value
        if name == "default":  # a default import of a CommonJS module without `module.exports =`
            return module
        default = self._member(exports, "default")  # `module.exports = { name }`
        return self._attribute(default, name) if isinstance(default, _Scope) else None

    def _submodule(self, module: _Module, name: str) -> _Module | None:
        return self._find_python(module.directory, name) if module.directory is not None else None

    def _module(self, wanted: _Import) -> _Module | None:
        """The file or package that an import is from, or None if it isn't in the repo."""
        key = (posixpath.dirname(wanted.importer), wanted.source)
        if key not in self._modules:
            find = (
                self._python_module
                if isinstance(self._readers[wanted.importer], _PythonReader)
                else self._script_module
            )
            self._modules[key] = find(*key)
        module = self._modules[key]
        if module == _Module(wanted.importer) and not wanted.source.startswith("."):
            return None  # `import redis` in a redis.py means the installed package
        return module

    def _python_module(self, directory: str, source: str) -> _Module | None:
        dotted = source.lstrip(".")
        level = len(source) - len(dotted)
        if level:
            for _ in range(level - 1):
                if not directory:
                    return None
                directory = posixpath.dirname(directory)
            return self._find_python(directory, dotted)
        if dotted.partition(".")[0] in sys.stdlib_module_names:
            return None  # a local logging.py doesn't replace `import logging`
        roots = [
            root
            for root in _ancestors(posixpath.join(directory, "_"))
            if not self._is_package(root)
        ]
        candidates = [path for root in roots for path in (root, posixpath.join(root, "src"))]
        found = (self._find_python(root, dotted) for root in candidates)
        return next(filter(None, found), None)

    def _is_package(self, directory: str) -> bool:
        return posixpath.join(directory, "__init__.py") in self._readers

    def _find_python(self, directory: str, dotted: str) -> _Module | None:
        base = posixpath.join(directory, *dotted.split(".")) if dotted else directory
        if self._is_package(base):
            return _Module(posixpath.join(base, "__init__.py"), base)
        if f"{base}.py" in self._readers:
            return _Module(f"{base}.py")
        return _Module(None, base) if base in self._python_dirs else None

    def _script_module(self, directory: str, source: str) -> _Module | None:
        source = source.partition("?")[0]  # bundlers take options there
        candidates: Iterable[str] = ()
        if source.startswith("."):
            candidates = [posixpath.normpath(posixpath.join(directory, source))]
        elif source.startswith("@/"):
            candidates = self._aliased(directory, source.removeprefix("@/"))
        found = (self._find_script(candidate) for candidate in candidates)
        return next(filter(None, found), None)

    def _aliased(self, directory: str, rest: str) -> Iterator[str]:
        """`@/` is the `src` folder around the importer, or the project folder if there is none."""
        for root in _ancestors(posixpath.join(directory, "_")):
            yield posixpath.normpath(posixpath.join(root, "src", rest))
            if any(posixpath.join(root, name) in self._readers for name in _SCRIPT_PROJECT_FILES):
                yield posixpath.normpath(posixpath.join(root, rest))

    def _find_script(self, base: str) -> _Module | None:
        stem, suffix = posixpath.splitext(base)
        candidates = [
            base,
            *(stem + original for original in _COMPILED_FROM.get(suffix, ())),
            *(base + suffix for suffix in _SCRIPT_SUFFIXES),
            *(posixpath.normpath(f"{base}/index{suffix}") for suffix in _SCRIPT_SUFFIXES),
        ]
        return next((_Module(path) for path in candidates if path in self._readers), None)


def _ancestors(path: str) -> Iterator[str]:
    """The folders around a file, innermost first. The last one is "", the repo root."""
    while path := posixpath.dirname(path):
        yield path
    yield ""
