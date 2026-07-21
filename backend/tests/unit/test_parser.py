import textwrap
from pathlib import Path

import pytest

from app.services.repo_analyzer import parser
from app.services.repo_analyzer.parser import build_graph, split_lines
from app.services.repo_analyzer.types import CodeGraph, Language, SourceFile

SAMPLE_REPO = Path(__file__).parents[1] / "fixtures" / "sample_repo"
LANGUAGES: dict[str, Language] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
}


def source_file(path: str, text: str) -> SourceFile:
    return SourceFile(path, LANGUAGES.get(Path(path).suffix, "other"), text)


def graph_of(files: dict[str, str]) -> CodeGraph:
    return build_graph([source_file(p, textwrap.dedent(text)) for p, text in files.items()])


def symbols(graph: CodeGraph) -> dict[str, tuple[int, int]]:
    return {n.key: (n.start_line, n.end_line) for n in graph.nodes if n.kind != "file"}


def edges(graph: CodeGraph, kind: str) -> set[tuple[str, str]]:
    found = [(edge.src_key, edge.dst_key) for edge in graph.edges if edge.kind == kind]
    assert len(found) == len(set(found))
    return set(found)


def calls(text: str, path: str = "a.py") -> set[tuple[str, str]]:
    """The calls in a single file, without the path in front of every symbol."""
    found = edges(graph_of({path: text}), "calls")
    return {(src.removeprefix(f"{path}::"), dst.removeprefix(f"{path}::")) for src, dst in found}


# --- The sample repo, with expectations taken from reading its source -----------------------------

SAMPLE_NODES = {
    # key: (kind, first line, last line, complexity)
    "README.md": ("file", 1, 14, 1),
    "src/notes/__init__.py": ("file", 1, 3, 1),
    "src/notes/cache.py": ("file", 1, 32, 1),
    "src/notes/cache.py::Cache": ("class", 6, 32, 1),
    "src/notes/cache.py::Cache.__init__": ("function", 11, 14, 2),
    "src/notes/cache.py::Cache.get": ("function", 16, 20, 3),
    "src/notes/cache.py::Cache.set": ("function", 22, 25, 2),
    "src/notes/cache.py::Cache._evict": ("function", 27, 29, 1),
    "src/notes/cache.py::Cache._expired": ("function", 31, 32, 1),
    "src/notes/cli.py": ("file", 1, 19, 1),
    "src/notes/cli.py::main": ("function", 6, 15, 5),
    "src/notes/store.py": ("file", 1, 38, 1),
    "src/notes/store.py::StoreError": ("class", 11, 12, 1),
    "src/notes/store.py::NoteStore": ("class", 15, 38, 1),
    "src/notes/store.py::NoteStore.__init__": ("function", 16, 18, 1),
    "src/notes/store.py::NoteStore.search": ("function", 20, 25, 2),
    "src/notes/store.py::NoteStore.search.matches": ("function", 22, 23, 1),
    "src/notes/store.py::NoteStore.add": ("function", 27, 33, 2),
    "src/notes/store.py::NoteStore._load": ("function", 35, 38, 3),
    "src/notes/timing.py": ("file", 1, 26, 1),
    "src/notes/timing.py::timed": ("function", 9, 22, 1),
    "src/notes/timing.py::timed.wrapper": ("function", 12, 20, 2),
    "src/notes/timing.py::report": ("function", 25, 26, 1),
    "web/src/App.tsx": ("file", 1, 21, 1),
    "web/src/App.tsx::App": ("function", 7, 21, 2),
    "web/src/api.ts": ("file", 1, 29, 1),
    "web/src/api.ts::request": ("function", 8, 14, 2),
    "web/src/api.ts::ApiError": ("class", 16, 22, 1),
    "web/src/api.ts::ApiError.constructor": ("function", 17, 19, 1),
    "web/src/api.ts::ApiError.isRetryable": ("function", 21, 21, 2),
    "web/src/api.ts::notesApi.list": ("function", 25, 25, 1),
    "web/src/api.ts::notesApi.add": ("function", 26, 28, 1),
    "web/src/components/NoteList.tsx": ("file", 1, 14, 1),
    "web/src/components/NoteList.tsx::NoteList": ("function", 6, 14, 1),
    "web/src/components/NoteList.tsx::NoteList.renderNote": ("function", 7, 11, 1),
    "web/src/format.js": ("file", 1, 9, 1),
    "web/src/format.js::shorten": ("function", 2, 4, 2),
    "web/src/format.js::label": ("function", 6, 9, 4),
}

SAMPLE_IMPORTS = {
    ("src/notes/__init__.py", "src/notes/store.py"),
    ("src/notes/cli.py", "src/notes/store.py"),
    ("src/notes/store.py", "src/notes/cache.py"),
    ("src/notes/store.py", "src/notes/timing.py"),
    ("web/src/App.tsx", "web/src/api.ts"),
    ("web/src/App.tsx", "web/src/components/NoteList.tsx"),
    ("web/src/App.tsx", "web/src/format.js"),
    ("web/src/components/NoteList.tsx", "web/src/api.ts"),
    ("web/src/components/NoteList.tsx", "web/src/format.js"),
}

SAMPLE_DEFINES = {
    ("src/notes/cache.py", "src/notes/cache.py::Cache"),
    ("src/notes/cache.py::Cache", "src/notes/cache.py::Cache.__init__"),
    ("src/notes/cache.py::Cache", "src/notes/cache.py::Cache.get"),
    ("src/notes/cache.py::Cache", "src/notes/cache.py::Cache.set"),
    ("src/notes/cache.py::Cache", "src/notes/cache.py::Cache._evict"),
    ("src/notes/cache.py::Cache", "src/notes/cache.py::Cache._expired"),
    ("src/notes/cli.py", "src/notes/cli.py::main"),
    ("src/notes/store.py", "src/notes/store.py::StoreError"),
    ("src/notes/store.py", "src/notes/store.py::NoteStore"),
    ("src/notes/store.py::NoteStore", "src/notes/store.py::NoteStore.__init__"),
    ("src/notes/store.py::NoteStore", "src/notes/store.py::NoteStore.search"),
    ("src/notes/store.py::NoteStore.search", "src/notes/store.py::NoteStore.search.matches"),
    ("src/notes/store.py::NoteStore", "src/notes/store.py::NoteStore.add"),
    ("src/notes/store.py::NoteStore", "src/notes/store.py::NoteStore._load"),
    ("src/notes/timing.py", "src/notes/timing.py::timed"),
    ("src/notes/timing.py::timed", "src/notes/timing.py::timed.wrapper"),
    ("src/notes/timing.py", "src/notes/timing.py::report"),
    ("web/src/App.tsx", "web/src/App.tsx::App"),
    ("web/src/api.ts", "web/src/api.ts::request"),
    ("web/src/api.ts", "web/src/api.ts::ApiError"),
    ("web/src/api.ts::ApiError", "web/src/api.ts::ApiError.constructor"),
    ("web/src/api.ts::ApiError", "web/src/api.ts::ApiError.isRetryable"),
    ("web/src/api.ts", "web/src/api.ts::notesApi.list"),
    ("web/src/api.ts", "web/src/api.ts::notesApi.add"),
    ("web/src/components/NoteList.tsx", "web/src/components/NoteList.tsx::NoteList"),
    (
        "web/src/components/NoteList.tsx::NoteList",
        "web/src/components/NoteList.tsx::NoteList.renderNote",
    ),
    ("web/src/format.js", "web/src/format.js::shorten"),
    ("web/src/format.js", "web/src/format.js::label"),
}

SAMPLE_CALLS = {
    ("src/notes/cache.py::Cache.get", "src/notes/cache.py::Cache._expired"),
    ("src/notes/cache.py::Cache.set", "src/notes/cache.py::Cache._evict"),
    ("src/notes/cli.py", "src/notes/cli.py::main"),
    ("src/notes/cli.py::main", "src/notes/store.py::NoteStore"),
    ("src/notes/cli.py::main", "src/notes/store.py::StoreError"),
    ("src/notes/store.py::NoteStore.__init__", "src/notes/cache.py::Cache"),
    # `@measure` runs in the class body
    ("src/notes/store.py::NoteStore", "src/notes/timing.py::timed"),
    ("src/notes/store.py::NoteStore.search", "src/notes/store.py::NoteStore._load"),
    ("src/notes/store.py::NoteStore.search", "src/notes/store.py::NoteStore.search.matches"),
    ("src/notes/store.py::NoteStore.add", "src/notes/store.py::StoreError"),
    ("src/notes/store.py::NoteStore.add", "src/notes/store.py::NoteStore._load"),
    ("src/notes/store.py::NoteStore.add", "src/notes/timing.py::report"),
    ("src/notes/timing.py::timed.wrapper", "src/notes/timing.py::report"),
    ("web/src/App.tsx::App", "web/src/api.ts::notesApi.list"),
    ("web/src/App.tsx::App", "web/src/components/NoteList.tsx::NoteList"),
    ("web/src/App.tsx::App", "web/src/format.js::shorten"),
    ("web/src/api.ts::request", "web/src/api.ts::ApiError"),
    ("web/src/api.ts::notesApi.list", "web/src/api.ts::request"),
    ("web/src/api.ts::notesApi.add", "web/src/api.ts::request"),
    (
        "web/src/components/NoteList.tsx::NoteList",
        "web/src/components/NoteList.tsx::NoteList.renderNote",
    ),
    ("web/src/components/NoteList.tsx::NoteList.renderNote", "web/src/format.js::label"),
    ("web/src/format.js::label", "web/src/format.js::shorten"),
}


def test_sample_repo() -> None:
    files = [
        source_file(path.relative_to(SAMPLE_REPO).as_posix(), path.read_text("utf-8"))
        for path in sorted(SAMPLE_REPO.rglob("*.*"))
        if path.is_file() and "__pycache__" not in path.parts
    ]
    graph = build_graph(files)

    nodes = {n.key: (n.kind, n.start_line, n.end_line, n.complexity) for n in graph.nodes}
    assert len(nodes) == len(graph.nodes)
    assert nodes == SAMPLE_NODES
    assert edges(graph, "imports") == SAMPLE_IMPORTS
    assert edges(graph, "defines") == SAMPLE_DEFINES
    assert edges(graph, "calls") == SAMPLE_CALLS
    method = next(n for n in graph.nodes if n.key == "src/notes/cache.py::Cache.get")
    assert (method.name, method.path, method.language) == (
        "Cache.get",
        "src/notes/cache.py",
        "python",
    )
    assert graph.nodes[0].name == "README.md"


# --- Symbols and their lines ----------------------------------------------------------------------


def test_redefinitions_get_their_own_keys() -> None:
    graph = graph_of({"a.py": "def f(): pass\ndef f(): pass\nclass C:\n  def f(self): pass\n"})
    assert symbols(graph) == {"a.py::f": (1, 1), "a.py::f#2": (2, 2), "a.py::C": (3, 4)} | {
        "a.py::C.f": (4, 4)
    }


def test_decorators_belong_to_the_symbol() -> None:
    python = """\
        @first
        # why
        @second(
            1,
        )
        async def f():
            pass

        @dataclass
        class C:
            @property
            def x(self): pass
        """
    script = """\
        @Injectable()
        export class Service {
          @Log()
          // why
          @Retry(3)
          run() {}
          stop() {}
        }
        """
    graph = graph_of({"a.py": python, "a.ts": script})
    assert symbols(graph) == {
        "a.py::f": (1, 7),
        "a.py::C": (9, 12),
        "a.py::C.x": (11, 12),
        "a.ts::Service": (1, 8),
        "a.ts::Service.run": (3, 6),
        "a.ts::Service.stop": (7, 7),
    }


def test_javascript_symbols() -> None:
    graph = graph_of(
        {
            "a.js": """\
                function plain() {}
                function* generate() {}
                const arrow = async () => {
                  const nested = () => 1;
                };
                let expression = function () {}, other = () => 2;
                class Box {
                  #secret() {}
                  static make() {}
                  get size() { return 1; }
                  set size(value) {}
                  onClick = (event) => {
                  };
                  count = 1;
                  [computed]() {}
                }
                const Named = class extends Box {};
                const api = {
                  get() {},
                  "post-all": async () => {},
                  users: { list: function () {} },
                  "not a name": () => {},
                };
                setTimeout(function later() {}, 1);
                export default {
                  data() {},
                };
                """,
            "b.js": "export default () => {};\n",
            "c.js": "export default function () {}\n",
            "d.js": "export default class {\n  run() {}\n}\n",
            "e.js": "exports.load = async () => {};\nmodule.exports.save = function () {};\n",
            "f.js": "module.exports = function build() {};\n",
            "g.ts": """\
                export const typed = <T,>(x: T): T => x;
                const cast = (() => 1) as Handler;
                export abstract class Base { abstract run(): void; stop(): void {} }
                function over(x: string): void;
                function over(x: unknown): void {}
                interface Shape { area(): number }
                type Callback = () => void;
                """,
        }
    )
    assert symbols(graph) == {
        "a.js::plain": (1, 1),
        "a.js::generate": (2, 2),
        "a.js::arrow": (3, 5),
        "a.js::arrow.nested": (4, 4),
        "a.js::expression": (6, 6),
        "a.js::other": (6, 6),
        "a.js::Box": (7, 16),
        "a.js::Box.#secret": (8, 8),
        "a.js::Box.make": (9, 9),
        "a.js::Box.size": (10, 10),
        "a.js::Box.size#2": (11, 11),
        "a.js::Box.onClick": (12, 13),
        "a.js::Named": (17, 17),
        "a.js::api.get": (19, 19),
        "a.js::api.post-all": (20, 20),
        "a.js::api.users.list": (21, 21),
        "a.js::data": (26, 26),
        "b.js::default": (1, 1),
        "c.js::default": (1, 1),
        "d.js::default": (1, 3),
        "d.js::default.run": (2, 2),
        "e.js::load": (1, 1),
        "e.js::save": (2, 2),
        "f.js::build": (1, 1),
        "g.ts::typed": (1, 1),
        "g.ts::cast": (2, 2),
        "g.ts::Base": (3, 3),
        "g.ts::Base.stop": (3, 3),
        "g.ts::over": (5, 5),
    }


@pytest.mark.parametrize(
    ("path", "body", "complexity"),
    [
        ("a.py", "return 1", 1),
        ("a.py", "if a: pass\n  elif b: pass\n  else: pass", 3),
        ("a.py", "for x in y: pass\n  while z: pass", 3),
        ("a.py", "try: pass\n  except A: pass\n  except B: pass\n  finally: pass", 3),
        ("a.py", "return a and b or c", 3),
        ("a.py", "return [x for x in y if x if z]", 3),
        ("a.py", "return 1 if a else 2", 2),
        ("a.py", "match a:\n    case 1: pass\n    case 2: pass", 3),
        ("a.py", "def g():\n    if a: pass\n  return g", 1),
        ("a.py", "return lambda x: x or 1", 2),
        ("a.js", "if (a) {} else if (b) {} else {}", 3),
        ("a.js", "for (;;) {} for (const x of y) {} while (a) {} do {} while (b)", 5),
        ("a.js", "try {} catch (e) {} finally {}", 2),
        ("a.js", "switch (a) { case 1: case 2: break; default: }", 3),
        ("a.js", "return a && b || (c ?? d)", 4),
        ("a.js", "return a + b ? 1 : 2", 2),
        ("a.js", "const g = () => a || b;", 1),
        ("a.js", "return xs.filter((x) => x || 1)", 2),
    ],
)
def test_complexity(path: str, body: str, complexity: int) -> None:
    text = f"def f():\n  {body}\n" if path == "a.py" else f"function f() {{ {body} }}\n"
    graph = graph_of({path: text})
    assert next(n.complexity for n in graph.nodes if n.key == f"{path}::f") == complexity


# --- Imports --------------------------------------------------------------------------------------


def test_python_imports() -> None:
    graph = graph_of(
        {
            "backend/app/__init__.py": "",
            "backend/app/main.py": """\
                import logging
                import redis
                import app.core.config as config
                from app.core import logging as app_logging, missing
                from app import core
                import app.core.config, app.nothing
                """,
            "backend/app/core/__init__.py": "from . import config\nfrom .. import main\n",
            "backend/app/core/config.py": "from ...outside import x\nfrom .... import y\n",
            "backend/app/core/logging.py": "import logging\n",
            "backend/app/core/redis.py": "",
            "scripts/train.py": "from model import Net\nimport logging\nlogging.warning()\n",
            "scripts/model.py": "class Net: pass\n",
            "scripts/logging.py": "def warning(): pass\n",
            "scripts/redis.py": "import redis\nredis.connect()\ndef connect(): pass\n",
            "tests/test_lib.py": "from lib.inner import deep\n",
            "src/lib/inner/deep.py": "",
        }
    )
    assert edges(graph, "imports") == {
        ("backend/app/main.py", "backend/app/core/config.py"),
        ("backend/app/main.py", "backend/app/core/logging.py"),
        ("backend/app/main.py", "backend/app/core/__init__.py"),
        ("backend/app/core/__init__.py", "backend/app/core/config.py"),
        ("backend/app/core/__init__.py", "backend/app/main.py"),
        ("scripts/train.py", "scripts/model.py"),
        ("tests/test_lib.py", "src/lib/inner/deep.py"),
    }
    assert edges(graph, "calls") == set()


def test_script_imports() -> None:
    graph = graph_of(
        {
            "web/package.json": "{}",
            "web/app/page.tsx": """\
                import "./globals";
                import Button from "@/components/Button";
                import type { User } from "../lib/types";
                import React from "react";
                export { api } from "../lib";
                export * from "../lib/compiled.js";
                const lazy = () => import("./lazy");
                import raw from "../README.md?raw";
                import outside from "../../../outside";
                """,
            "web/app/globals.ts": "",
            "web/app/lazy.jsx": "const old = require('../lib/old');\nrequire(name);\n",
            "web/components/Button/index.tsx": "import '.';\n",
            "web/lib/index.ts": "",
            "web/lib/types.d.ts": "",
            "web/lib/compiled.ts": "import legacy = require('./old');\n",
            "web/lib/old.js": "",
            "web/README.md": "",
            "site/src/main.js": "import x from '@/x';\n",
            "site/src/x.mjs": "",
        }
    )
    assert edges(graph, "imports") == {
        ("web/app/page.tsx", "web/app/globals.ts"),
        ("web/app/page.tsx", "web/components/Button/index.tsx"),
        ("web/app/page.tsx", "web/lib/types.d.ts"),
        ("web/app/page.tsx", "web/lib/index.ts"),
        ("web/app/page.tsx", "web/lib/compiled.ts"),
        ("web/app/page.tsx", "web/app/lazy.jsx"),
        ("web/app/page.tsx", "web/README.md"),
        ("web/app/lazy.jsx", "web/lib/old.js"),
        ("web/lib/compiled.ts", "web/lib/old.js"),
        ("site/src/main.js", "site/src/x.mjs"),
    }


# --- Calls ----------------------------------------------------------------------------------------


def test_python_calls_across_files() -> None:
    graph = graph_of(
        {
            "pkg/__init__.py": "from .shapes import Circle\nfrom . import tools\n",
            "pkg/shapes.py": """\
                class Shape:
                    def draw(self): pass
                    @classmethod
                    def unit(cls): return cls()
                class Circle(Shape):
                    def show(self):
                        self.draw()
                        super().draw()
                """,
            "pkg/tools.py": "def run(): pass\ndef _private(): pass\n",
            "main.py": """\
                import pkg.tools
                from pkg import Circle as Round, tools as t
                from pkg.tools import *
                Round()
                Round.unit()
                def go():
                    pkg.tools.run()
                def alias():
                    t.run()
                def star():
                    run()
                    _private()
                """,
        }
    )
    assert edges(graph, "calls") == {
        ("pkg/shapes.py::Shape.unit", "pkg/shapes.py::Shape"),
        ("pkg/shapes.py::Circle.show", "pkg/shapes.py::Shape.draw"),
        ("main.py", "pkg/shapes.py::Circle"),
        ("main.py", "pkg/shapes.py::Shape.unit"),
        ("main.py::go", "pkg/tools.py::run"),
        ("main.py::alias", "pkg/tools.py::run"),
        ("main.py::star", "pkg/tools.py::run"),
    }


def test_script_calls_across_files() -> None:
    graph = graph_of(
        {
            "lib/index.ts": """\
                export { save as store } from './db';
                export * from './names';
                export * as names from './names';
                """,
            "lib/db.ts": "export function save() {}\nfunction hidden() {}\n",
            "lib/names.ts": "const shout = () => {};\nexport { shout as yell };\n",
            "lib/Model.js": "class Model { static find() {} }\nmodule.exports = Model;\n",
            "lib/service.js": "const run = () => {};\nmodule.exports = { run, stop: run };\n",
            "lib/loose.js": "exports.ping = () => {};\n",
            "main.ts": """\
                import { store, yell, names, hidden } from './lib';
                import * as lib from './lib';
                import Model from './lib/Model';
                import loose from './lib/loose';
                function a() { store(); yell(); }
                function b() { lib.store(); names.yell(); }
                function c() { new Model(); Model.find(); loose.ping(); hidden(); }
                """,
            "old.js": """\
                const Model = require('./lib/Model');
                const { run: go } = require('./lib/service');
                const service = require('./lib/service');
                const { stop } = service;
                const ping = require('./lib/loose').ping;
                function a() { new Model(); go(); }
                function b() { service.run(); }
                function c() { stop(); ping(); }
                """,
        }
    )
    assert edges(graph, "calls") == {
        ("main.ts::a", "lib/db.ts::save"),
        ("main.ts::a", "lib/names.ts::shout"),
        ("main.ts::b", "lib/db.ts::save"),
        ("main.ts::b", "lib/names.ts::shout"),
        ("main.ts::c", "lib/Model.js::Model"),
        ("main.ts::c", "lib/Model.js::Model.find"),
        ("main.ts::c", "lib/loose.js::ping"),
        ("old.js::a", "lib/Model.js::Model"),
        ("old.js::a", "lib/service.js::run"),
        ("old.js::b", "lib/service.js::run"),
        ("old.js::c", "lib/service.js::run"),
        ("old.js::c", "lib/loose.js::ping"),
    }


def test_script_receivers() -> None:
    text = """\
        class Base { save() {} }
        class Store extends Base {
          load = () => { this.save(); };
          run() {
            this.load();
            super.save();
            items.forEach(() => this.done());
            items.forEach(function () { this.lost(); });
          }
          done() {}
          lost() {}
        }
        const api = { get() { this.parse(); }, parse() {}, all: () => this.get() };
        function outer() { api.get(); api.missing(); }
        """
    assert calls(text, "a.js") == {
        ("Store.load", "Base.save"),
        ("Store.run", "Store.load"),
        ("Store.run", "Base.save"),
        ("Store.run", "Store.done"),
        ("api.get", "api.parse"),
        ("outer", "api.get"),
    }


def test_jsx_elements_call_their_component() -> None:
    text = """\
        const Item = () => <li />;
        const List = () => <ul><Item /><Other /><item /></ul>;
        """
    assert calls(text, "a.jsx") == {("List", "Item")}


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("def f(): pass\ndef g(f): f()\n", id="parameter"),
        pytest.param("def f(): pass\ndef g():\n  f = other()\n  f()\n", id="local variable"),
        pytest.param("def f(): pass\ndef g():\n  for f in x: f()\n", id="loop variable"),
        pytest.param("def f(): pass\ndef g():\n  with x as f: f()\n", id="with"),
        pytest.param("def f(): pass\ndef g(): return [f() for f in x]\n", id="comprehension"),
        pytest.param("def f(): pass\nlambda f: f()\n", id="lambda"),
        pytest.param("def f(): pass\nf = wrap(f)\nf()\n", id="reassigned"),
        pytest.param("if x:\n  def f(): pass\nelse:\n  def f(): pass\nf()\n", id="two versions"),
        pytest.param("class C:\n  def f(self): pass\n  def g(self): f()\n", id="method"),
        pytest.param("class C:\n  def f(self): pass\ndef g(c): c.f()\n", id="unknown receiver"),
        pytest.param("class C(A, B):\n  def g(self): self.f()\n", id="unknown base"),
        pytest.param(
            "class A:\n  def f(self): pass\nclass B(A): pass\nclass C(A):\n  def f(self): pass\n"
            "class D(B, C):\n  def g(self): self.f()\n",
            id="several bases",
        ),
        pytest.param("class C:\n  def f(self): self.x.f()\n", id="attribute of self"),
        pytest.param("def f(): f()\n", id="recursion"),
        pytest.param("def f(): pass\nmatch x:\n  case f: f()\n", id="case"),
    ],
)
def test_uncertain_python_calls_are_left_out(text: str) -> None:
    assert calls(text) == set()


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("function f() {}\nfunction g({ f }) { f(); }\n", id="parameter"),
        pytest.param("function f() {}\nconst g = f => f();\n", id="single parameter"),
        pytest.param("function f() {}\nfunction g() { const [f] = x; f(); }\n", id="pattern"),
        pytest.param("function f() {}\ntry {} catch (f) { f(); }\n", id="catch"),
        pytest.param("let f = () => {};\nf = wrap(f);\nf();\n", id="reassigned"),
        pytest.param("class C { f() {} g() { f(); } }\n", id="method without this"),
        pytest.param("class C { f() {} x = f(); }\n", id="field without this"),
        pytest.param("const o = { f() {} };\nf();\n", id="object method"),
        pytest.param("function f() {}\nfunction g() { this.f(); }\n", id="this in a function"),
        pytest.param("export default f;\nf();\n", id="unknown"),
    ],
)
def test_uncertain_script_calls_are_left_out(text: str) -> None:
    assert calls(text, "a.js") == set()


def test_overloads_count_as_one_function() -> None:
    text = """\
        @overload
        def f(x: int) -> int: ...
        @typing.overload
        def f(x: str) -> str: ...
        def f(x): return x
        f(1)
        """
    assert calls(text) == {("a.py", "f#3")}


def test_code_outside_functions_belongs_to_its_surroundings() -> None:
    text = """\
        def make(): pass
        def f(x=make()): pass
        @make
        def g(): pass
        class C:
            x = make()
        def h():
            return lambda: make()
        """
    assert calls(text) == {("a.py", "make"), ("C", "make"), ("h", "make")}


# --- Awkward input --------------------------------------------------------------------------------


def test_line_numbers_agree_with_git() -> None:
    # A form feed, U+2028 and a lone "\r" don't end a line for git
    text = (
        "é = 'ü\u2028ü'\n\f\ndef größe():\r\n    return '\U0001f600'  # \x0b\n\ndef after(): pass"
    )
    graph = graph_of({"a.py": text, "empty.py": "", "b.md": "one\n\n"})
    assert symbols(graph) == {"a.py::größe": (3, 4), "a.py::after": (6, 6)}
    files = {n.key: n.end_line for n in graph.nodes if n.kind == "file"}
    assert files == {"a.py": 6, "empty.py": 1, "b.md": 2}
    assert split_lines("a\n\nb\n") == ["a", "", "b"]


def test_syntax_errors_keep_what_parsed() -> None:
    python = (
        "def good():\n    helper()\n\ndef helper(: pass\n\nclass C:\n    def m(self):\n        x ="
    )
    script = "function good() { return 1; }\nconst = ;\nclass C { m() { } \nfunction also() {}\n"
    found = symbols(graph_of({"a.py": python, "a.ts": script}))
    assert found["a.py::good"] == (1, 2)
    assert found["a.ts::good"] == (1, 1)


@pytest.mark.parametrize(
    "text",
    [
        "\ud800\x00\ufeff",
        "(" * 20_000 + ")" * 20_000,
        "{" * 50_000,
        "x = " + "[\n" * 50_000,
        "def f(a):" * 5_000,
        "function a() {" * 5_000,
        "const a = {a: " * 5_000,
        "() => f(" * 10_000,
        "a" + ".b()" * 20_000,
        "class A(A.A): pass\nclass B(C.x): pass\nclass C(B.x): pass\nB.x()\n",
        "const a = { b: c.d, b: c.d }, c = { d: a.b };\na.b();\n",
        "from a import x\nfrom a import *\nx()\n",
        "export * from './a';\nexport { x } from './a';\nimport { x } from './a';\nx();\n",
    ],
)
@pytest.mark.parametrize("path", ["a.py", "a.js", "a.tsx"])
def test_hostile_input_is_survived(path: str, text: str) -> None:
    graph = build_graph([source_file(path, text)])
    assert graph.nodes[0].key == path
    assert len({node.key for node in graph.nodes}) == len(graph.nodes)


def test_long_chains_across_files_are_survived() -> None:
    files = {f"m{i}.py": f"from m{i + 1} import f, C\nclass D(C): pass\n" for i in range(2_000)}
    graph = graph_of(files | {"main.py": "from m0 import f, D\nf()\nD().x()\nD.x()\n"})
    assert len(edges(graph, "imports")) == 2_000


def test_a_file_that_takes_too_long_keeps_its_file_node(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parser, "MAX_PARSE_SECONDS", -1.0)
    graph = graph_of({"a.py": "def f(): pass\n" * 5_000})
    assert [node.key for node in graph.nodes] == ["a.py"]
