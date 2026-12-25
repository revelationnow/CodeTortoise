"""One side of a file as the guided read's rules read it (spec 2026-12-24-guided-read §5.3): exact expressions of its text,
which lines the build compiles, and small questions about its syntax tree.

An expression is text the file really holds. When the parsed fact can't be found as one expression on its line (a macro
expands to it, the parser reads the line another way), the whole line without its indentation stands in for it."""
from __future__ import annotations

import bisect
import functools
import re
from collections.abc import Collection, Iterator

from pydantic import BaseModel

from codetortoise import linediff
from codetortoise.cparse import _at, _txt, is_header, norm_ws
from codetortoise.facts.model import Function
from codetortoise.gates import Sources, _integer, _word

_NAME = re.compile(r"[A-Za-z_]\w*")
_LINE_END = re.compile(r"\r\n|\r")
_NOT_CODE = {"comment", "string_literal", "string_content", "char_literal", "character", "escape_sequence",
             "system_lib_string", "raw_string_literal", "raw_string_content"}
_CASTS = {"static_cast", "const_cast", "reinterpret_cast", "dynamic_cast"}
_DIRECTIVE = re.compile(r"^[ \t]*#[ \t]*(if|ifdef|ifndef|elif|elifdef|elifndef|else|endif)\b[ \t]*(.*)")
# A return type spelled as a number, bool or pointer; the facts don't say what any other name stands for.
_BUILTIN = re.compile(r"(const |volatile |unsigned |signed |long |short )*(char|short|int|long|unsigned|signed|float|double|bool"
                      r"|_Bool|wchar_t|(std::)?(u?int(_fast|_least)?(8|16|32|64)_t|s?size_t|ptrdiff_t|u?int(ptr|max)_t))"
                      r"|[^&()]*\*( ?const)?")
_QUOTED = re.compile(r'"(?:\\.|[^"\\\n])*"|/\*.*?\*/|//[^\n]*', re.S)
_COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
_LAST_NAME = re.compile(r"\w*$")


class Expr(BaseModel):
    """An exact expression of a file. Columns are UTF-16 units, as the browser slices a line."""
    path: str                         # workspace-relative
    line: int
    col: int
    end_line: int
    end_col: int
    text: str                         # "" only when the file can't be read


def _units(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _bytes(row: str, col: int) -> int:
    """The byte column of a UTF-16 column of a line."""
    head = row.encode("utf-16-le", "surrogatepass")[:col * 2].decode("utf-16-le", "surrogatepass")
    return len(head.encode("utf-8", "replace"))


def _slice(rows: list[str], a: tuple[int, int], b: tuple[int, int]) -> str:
    """The text between two (line, UTF-16 column) points."""
    part = rows[a[0] - 1:b[0]]
    part[-1] = part[-1].encode("utf-16-le", "surrogatepass")[:b[1] * 2].decode("utf-16-le", "surrogatepass")
    part[0] = part[0].encode("utf-16-le", "surrogatepass")[a[1] * 2:].decode("utf-16-le", "surrogatepass")
    return "\n".join(part)


class _Arms:
    """The branches of a file's `#if`s, by line, and which of them the build compiled: one clang reported a line of, or
    `#if 1`; not one written `#if 0`, one holding a constant return clang didn't report (`unseen`), nor one beside a
    compiled one (except in a header: files may include it with other macros defined). Read from the lines, not the
    tree, whose shape an `#if` can tangle."""

    def __init__(self, rows: list[str], seen: set[int], header: bool, unseen: Collection[int] = ()):
        self.of: dict[int, int] = {}                       # line -> its innermost branch
        self.directive: dict[int, list[int]] = {}          # a directive's line -> its conditional's branches
        self.up: list[int | None] = []
        self.live: list[bool | None] = []
        opened: list[list[int]] = []
        tests: list[tuple[str, str]] = []
        more = False
        blank = _QUOTED.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), "\n".join(rows)).split("\n")
        for k, row in enumerate(blank, 1):
            if more:                                       # the last line's directive goes on
                self.directive[k] = self.directive[k - 1]
                more = row.rstrip().endswith("\\")
                continue
            m = _DIRECTIVE.match(row)
            if m is None:
                if opened:
                    self.of[k] = opened[-1][-1]
                continue
            word, more = m.group(1), row.rstrip().endswith("\\")
            if word.startswith("if"):
                opened.append([])
            elif not opened:
                self.directive[k] = []
                continue
            self.directive[k] = opened[-1]
            if word == "endif":
                opened.pop()
            else:
                opened[-1].append(len(self.up))
                self.up.append(opened[-2][-1] if len(opened) > 1 else None)
                tests.append((word, m.group(2).strip()))
        self.live = [None] * len(self.up)
        for k in seen:
            a = self.of.get(k)
            while a is not None and self.live[a] is None:
                self.live[a] = True
                a = self.up[a]
        for k in unseen:
            a = self.of.get(k)
            if a is not None and self.live[a] is None:
                self.live[a] = False
        for group in {id(g): g for g in self.directive.values()}.values():
            over = False                                   # a branch before is surely taken
            before = True                                  # none before can be
            for a in group:
                word, test = tests[a]
                if self.live[a] is None:
                    if over or word in ("if", "elif") and test == "0":
                        self.live[a] = False
                    elif before and (word == "else" or word in ("if", "elif") and test == "1"):
                        self.live[a] = True
                over |= self.live[a] is True
                before &= self.live[a] is False
            if not header and any(self.live[a] for a in group):
                for a in group:
                    self.live[a] = bool(self.live[a])

    def built(self, line: int) -> bool | None:
        a, all_live = self.of.get(line), line not in self.directive
        while a is not None:
            if self.live[a] is False:
                return False
            all_live &= self.live[a] is True
            a = self.up[a]
        return True if all_live else None

    def settled(self, line: int) -> bool:
        """Whether a directive's conditional is known branch by branch, so that its own words say nothing more."""
        return all(self.live[a] is not None for a in self.directive[line])


class _Code:
    """One side of a file: its lines as `linediff.lines` numbers them, over a tree whose rows break at a newline only
    and whose columns count bytes."""

    def __init__(self, src: Sources, path: str, rel: str, side: str):
        self.path, self.rel = path, rel
        self.text = src.text(path, side)
        self.rows = linediff.lines(self.text)
        self.tree, self.src, self.starts = src.tree(path, side)
        self.raw = self.src.split(b"\n")
        # parsed with some `#if` branches left out, maybe the ones the build compiles
        self.partial = self.src != self.text.encode("utf-8", "replace")
        self.memo: dict = {}                               # `gates._switch`'s
        self.seen: set[int] = set()                        # lines clang compiled something of, set by `_Look.code`
        self.parsed: list[Function] = []                   # and the functions it parsed whole

    @functools.cached_property
    def definitions(self) -> list[tuple[int, object]]:
        """The functions defined in it, each with the line it starts on."""
        return [(self.point(d.start_point)[0], d) for d in _within(self.tree.root_node, {"function_definition"})]

    @functools.cached_property
    def arms(self) -> _Arms:
        return _Arms(self.rows, self.seen, is_header(self.path), self._unseen())

    def _unseen(self) -> set[int]:
        """The lines of constant returns clang didn't report of the functions it parsed whole: it gives each value's first
        line, so one standing before that isn't compiled either. None in a header, which files may read differently."""
        # C makes nothing but a number or pointer of a constant; in C++ a class's constructor may take it, and then clang's
        # facts don't call it a constant
        fns = [f for f in self.parsed if self.path.endswith(".c") or _BUILTIN.fullmatch(f.return_type)]
        if not fns or is_header(self.path):
            return set()
        out = set()
        for r in _within(self.tree.root_node, {"return_statement"}):
            said = norm_ws(_txt(self.src, next((c for c in r.named_children if c.type != "comment"), None)))
            if (n := _integer(said)) is None or not said[-1:].isalnum() or said[-1:] in "uUlL":
                continue
            line = self.point(r.start_point)[0]
            for f in fns:
                if f.start_line <= line <= f.end_line and line < f.return_lines.get(str(n[0]), f.end_line + 1):
                    out.add(line)
        return out

    def built(self, line: int) -> bool | None:
        """Whether the build compiles a line: True for one no `#if` holds; None when nothing tells."""
        return self.arms.built(line)

    def ln(self, p) -> int:
        """The line a tree point's row starts on (what `gates` calls `ln`)."""
        return _at(self.starts, p[0] + 1)

    def point(self, p) -> tuple[int, int]:
        """A tree point as (line, UTF-16 column)."""
        head = self.raw[p[0]][:p[1]].decode("utf-8", "replace")
        if self.starts is None:
            return p[0] + 1, _units(head)
        parts = head.split("\r")                           # a lone carriage return ends a line inside the row
        return self.ln(p) + len(parts) - 1, _units(parts[-1])

    def row(self, line: int) -> tuple[int, int, bytes]:
        """Where a line stands in the tree's text: its row, the byte column it starts at, and its bytes."""
        k = line - 1 if self.starts is None else bisect.bisect_right(self.starts, line) - 1
        if not 0 <= k < len(self.raw):
            return 0, 0, b""
        if self.starts is None:
            return k, 0, self.raw[k]
        parts = self.raw[k].split(b"\r")
        i = min(line - self.starts[k], len(parts) - 1)
        return k, sum(len(p) + 1 for p in parts[:i]), parts[i]

    def line(self, n: int) -> Expr:
        """A whole line without its indentation."""
        row = self.rows[n - 1] if 0 < n <= len(self.rows) else ""
        text = row.strip()
        col = _units(row[:len(row) - len(row.lstrip())]) if text else 0
        return Expr(path=self.rel, line=n, col=col, end_line=n, end_col=col + _units(text), text=text)

    def expr(self, first, last=None) -> Expr | None:
        """From a node's start to its own or another's end; None when the file's lines don't read the same there."""
        last = last if last is not None else first
        a, b = self.point(first.start_point), self.point(last.end_point)
        if not (0 < a[0] <= b[0] <= len(self.rows)):
            return None
        text = _slice(self.rows, a, b)
        if text != _LINE_END.sub("\n", self.src[first.start_byte:last.end_byte].decode("utf-8", "replace")):
            return None
        return Expr(path=self.rel, line=a[0], col=a[1], end_line=b[0], end_col=b[1], text=text)

    def node_of(self, e: Expr):
        """The smallest node holding an expression of this file."""
        (r0, c0, _), (r1, c1, _) = self.row(e.line), self.row(e.end_line)
        return self.tree.root_node.descendant_for_point_range(
            (r0, c0 + _bytes(self.rows[e.line - 1], e.col)), (r1, c1 + _bytes(self.rows[e.end_line - 1], e.end_col)))

    def mentions(self, name: str, line: int) -> list:
        """The nodes on a line that hold a name, comments and strings left out."""
        r, c, text = self.row(line)
        out = []
        for m in _word(name).finditer(text):
            n = self.tree.root_node.descendant_for_point_range((r, c + m.start()), (r, c + m.end()))
            if n is not None and n.type not in _NOT_CODE:
                out.append(n)
        return out


def _call_of(node):
    """The call a name's mention is the callee of; None when it is anything else."""
    n, up = node, node.parent
    while up is not None:
        if up.type == "call_expression":
            fn = up.child_by_field_name("function")
            return up if fn is not None and fn.id == n.id else None
        part = up.child_by_field_name("field") if up.type == "field_expression" else up.child_by_field_name("name") \
            if up.type in ("qualified_identifier", "template_function", "template_method", "dependent_name") else None
        if part is None or part.id != n.id:
            return None
        n, up = up, up.parent
    return None


def _nested(node, top=None) -> bool:
    """Whether a node is inside a lambda or local class's function, up to `top` (else its own outermost function)."""
    up = node.parent
    while up is not None and (top is None or up.id != top.id):
        if up.type == "lambda_expression" or (top is not None and up.type == "function_definition"):
            return True
        up = up.parent
    return False


def _within(top, types: set[str]) -> Iterator:
    stack = [top]
    while stack:
        n = stack.pop()
        if n.type in types:
            yield n
        stack.extend(n.children)


def _cast_to(call, src: bytes) -> str | None:
    """The type a C++ named or functional cast, which parses as a call, makes of its argument; None for a call."""
    fn = call.child_by_field_name("function") if call is not None and call.type == "call_expression" else None
    if fn is None:
        return None
    if fn.type == "primitive_type":
        return _txt(src, fn)
    if fn.type == "template_function" and _txt(src, fn.child_by_field_name("name")) in _CASTS:
        return _txt(src, fn.child_by_field_name("arguments")).strip("<> ")
    return None


def _address_of(node, up) -> bool:
    """Whether `up` takes the address of `node`, its operand."""
    return up.type in ("pointer_expression", "unary_expression") and up.child_by_field_name("operator").type == "&"


def _declared_by(node):
    """The declaration or definition a name's mention is the name of; None for a use."""
    n, up = node, node.parent
    while up is not None and up.type == "qualified_identifier":
        part = up.child_by_field_name("name")
        if part is None or part.id != n.id:
            return None
        n, up = up, up.parent
    if up is None:
        return None
    part = up.child_by_field_name("declarator")
    if part is None and (up.type.startswith("preproc") or up.child_by_field_name("body") is not None):
        part = up.child_by_field_name("name")
    return up if part is not None and part.id == n.id else None
