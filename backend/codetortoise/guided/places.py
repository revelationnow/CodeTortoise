"""Where a change comes from and the places it reaches (spec 2026-12-24-guided-read §5.3, §7): what a chapter's
connected code may point at. Rules only, no AI. A model picks from these lists, so whatever isn't known for certain is left out or
reads "unknown": a wrong fact here would be told to the reviewer as true.

An expression is text the file really holds. When the parsed fact can't be found as one expression on its line (a macro
expands to it, the parser reads the line another way), the whole line without its indentation stands in for it.

`Cause` here is not `reading.Cause` (a check's cause): import this module, not the name, where both are used."""
from __future__ import annotations

import bisect
import functools
import posixpath
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterator
from typing import Literal

from pydantic import BaseModel, Field

from codetortoise import linediff
from codetortoise.attribution import _definitions
from codetortoise.board import _Ctx, is_test_path
from codetortoise.cparse import _at, _find_function_declarator, _negate, _txt, is_header, is_source, norm_ws
from codetortoise.diffmap import TypeChange
from codetortoise.facts.model import CallEdge, FieldAccess, Function
from codetortoise.facts_prep import call_handling
from codetortoise.gates import (
    _LOOPS,
    Branch,
    Sources,
    _case_branch,
    _cond_text,
    _if_branch,
    _integer,
    _Spans,
    _switch,
    _word,
    trivial,
)
from codetortoise.reading import Check, rel_path
from codetortoise.walks import call_args, never_meets, node_args

USES = 5                              # places kept for each changed declaration's name
_NAME = re.compile(r"[A-Za-z_]\w*")
_LINE_END = re.compile(r"\r\n|\r")
_NOT_CODE = {"comment", "string_literal", "string_content", "char_literal", "character", "escape_sequence",
             "system_lib_string", "raw_string_literal", "raw_string_content"}
_TYPE_NAMES = {"type_identifier", "namespace_identifier"}
_COMPARES = {"==", "!=", "<", ">", "<=", ">="}
_CASTS = {"static_cast", "const_cast", "reinterpret_cast", "dynamic_cast"}
_UNEVALUATED = {"sizeof_expression", "alignof_expression", "decltype", "noexcept", "offsetof_expression"}
_JUMPS = {"return_statement", "goto_statement", "break_statement", "continue_statement", "throw_statement",
          "co_return_statement"}
_NO_RETURN = re.compile(r"exit$|longjmp|abort|terminate|panic|fatal|noreturn|unreachable|^(die|throw|fail)", re.I)     # by name
# What runs whatever it holds, once it runs itself. Anything not here or in `_Look.conditions` may decide.
_PLAIN = {"compound_statement", "expression_statement", "declaration", "init_declarator", "assignment_expression",
          "update_expression", "parenthesized_expression", "unary_expression", "pointer_expression", "cast_expression",
          "comma_expression", "subscript_expression", "subscript_argument_list", "field_expression", "return_statement",
          "labeled_statement", "else_clause", "condition_clause", "init_statement", "initializer_list", "try_statement",
          "preproc_if", "preproc_ifdef", "preproc_else", "preproc_elif", "preproc_elifdef", "do_statement"}
_DIRECTIVE = re.compile(r"^[ \t]*#[ \t]*(if|ifdef|ifndef|elif|elifdef|elifndef|else|endif)\b[ \t]*(.*)")
_IN_TEST = re.compile(r"#\s*(if|elif|else|endif)")        # a condition some of whose words an `#if` may leave out
_DEFINE = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(\w+)(\([^)]*\))?((?:\\\r?\n|[^\n])*)", re.M)
_LEAVES = re.compile(r"\b(return|goto|break|continue|throw|co_return|asm|__asm__)\b|##")
_DECIDES = re.compile(r"\b(if|else|for|switch|case|default)\b|\bwhile\b(?!\s*\(\s*(0|false)\s*\))")
# An assignment, ++, --, or an address taken (`&` with nothing before it to be the other operand of).
_MAY_WRITE = re.compile(r"(?<![=!<>])=(?!=)|<<=|>>=|\+\+|--|\basm\b|__asm__|##|(?<![\w\]&])\s*(?<!\w )&(?!&)")
# A return type spelled as a number, bool or pointer; the facts don't say what any other name stands for.
_BUILTIN = re.compile(r"(const |volatile |unsigned |signed |long |short )*(char|short|int|long|unsigned|signed|float|double|bool"
                      r"|_Bool|wchar_t|(std::)?(u?int(_fast|_least)?(8|16|32|64)_t|s?size_t|ptrdiff_t|u?int(ptr|max)_t))"
                      r"|[^&()]*\*( ?const)?")
_CALLED = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
_NO_CALL = {"sizeof", "alignof", "_Alignof", "defined", "while", "if", "for", "switch", "decltype", "typeof", "__typeof__"}
_QUOTED = re.compile(r'"(?:\\.|[^"\\\n])*"|/\*.*?\*/|//[^\n]*', re.S)
_SYSTEM = re.compile(r"<((sys|linux|asm|net|netinet|arpa|bits)/)?\w+(\.h)?>")
_INCLUDE = re.compile(r"^[ \t]*#[ \t]*include\b[ \t]*(.*)", re.M)
_COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
_COMMENT_BYTES = re.compile(_COMMENT.pattern.encode(), re.S)
_MIRROR = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}


class Expr(BaseModel):
    """An exact expression of a file. Columns are UTF-16 units, as the browser slices a line."""
    path: str                         # workspace-relative
    line: int
    col: int
    end_line: int
    end_col: int
    text: str                         # "" only when the file can't be read


class Cause(BaseModel):
    """One thing a change does that code elsewhere may notice. A "removed" one's expression is in the text before the
    change, every other's in the text after."""
    id: str                           # "E1", numbered within a batch
    node: str                         # the changed function's node id; for a declaration, `declaration_key`
    kind: Literal["returns", "writes", "signature", "body", "declaration", "removed"]
    at: Expr
    when: str = ""                    # the condition it sits under, "len > 64"; every one round it, outermost first
    conditional: bool = False         # whether it runs also hangs on something `when` doesn't state: an early return,
                                      # a case fallen into, a macro. False with no `when`: it runs on every call
    field: str | None = None          # the node id of the field it writes
    new_value: bool = False           # a "returns" cause is a `return` that is new or changed. True: the function surely
                                      # never returned this value before, every old return being a known constant. False:
                                      # it may have (a callee's result, a variable, a macro)


class Place(BaseModel):
    """Code that uses what a cause changes."""
    id: str                           # "L1"
    node: str | None                  # the function holding it; None outside functions and in files not parsed
    label: str                        # that function's name, else the file
    about: str                        # what it uses: a cause's `node` or `field`; for hop 2, the function it calls
    kind: Literal["call", "reads", "use"]
    at: Expr
    changed: bool                     # the function is changed by this review
    handling: str                     # "ignored", "compared with !=0", "returned", "stored", "used", "unknown"
    args: list[str] = Field(default_factory=list)
    unreachable: list[str] = Field(default_factory=list)   # cause ids its literal arguments rule out; none for hop 2,
                                                           # whose value may come by several calls
    via: str | None = None            # hop 2: the place whose value it receives
    shape: str                        # equal for places alike: about, kind, handling, unreachable
    checks: list[str] = Field(default_factory=list)        # keys of open checks at this function about this change


def declaration_key(x: _Ctx, t: TypeChange) -> str:
    """What a changed declaration's cause and its uses are about: two headers may declare one name."""
    return f"{rel_path(x, t.file)}#{t.name}"


# ------------------------------------------------------------------ exact text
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


@functools.lru_cache(maxsize=1 << 14)
def _includes(text: str) -> tuple[str, ...]:
    """What each `#include` of a text names, as written."""
    return tuple(_INCLUDE.findall(text)) if "include" in text else ()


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


# ------------------------------------------------------------------ what becomes of a value
def _fate(node, src: bytes) -> tuple[str, bool]:
    """What the code round an expression does with its value, as far as the syntax tells, and whether the value (or one
    worked out from it) is in the function's own `return`."""
    n, up, same = node, node.parent, True                  # same: nothing has been worked out from the value yet
    while up is not None:
        t = up.type
        if t == "argument_list" and (to := _cast_to(up.parent, src)) is not None:      # static_cast<int>(f()), int(f())
            if to == "void":
                return "ignored", False
            n, up = up.parent, up.parent.parent
            continue
        if t == "cast_expression":
            if _txt(src, up.child_by_field_name("type")).strip() == "void":
                return "ignored", False
        elif t == "comma_expression":
            right = up.child_by_field_name("right")
            if right is None or right.id != n.id:
                return "ignored", False
        elif t == "conditional_expression":
            cond = up.child_by_field_name("condition")
            if cond is None or cond.id == n.id:
                return "used", False
        elif t in ("binary_expression", "unary_expression"):
            same = False
        elif t != "parenthesized_expression":
            break
        n, up = up, up.parent
    if up is None or up.type in ("ERROR", "sizeof_expression", "decltype"):
        return "unknown", False
    if up.type == "return_statement":
        return ("used", False) if _nested(up) else ("returned" if same else "used", True)
    if up.type == "expression_statement":
        block = up.parent
        if block is not None and block.type == "compound_statement" and block.parent is not None \
                and block.parent.type == "parenthesized_expression":
            return "unknown", False                        # GNU `({ …; f(); })`: its last statement is its value
        return "ignored" if same else "unknown", False     # `ok && f();` runs it; `out << f();` uses it
    if up.type == "for_statement":
        cond = up.child_by_field_name("condition")
        return "used" if cond is not None and cond.id == n.id else "ignored", False
    if up.type == "assignment_expression":
        op = up.child_by_field_name("operator")
        return "stored" if same and op is not None and op.type == "=" else "used", False
    if up.type in ("init_declarator", "declaration"):
        return "stored" if same else "used", False
    return "used", False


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


def _unevaluated(node) -> bool:
    """Whether an expression is only looked at for its type or size, never run."""
    up = node.parent
    while up is not None and not up.type.endswith("_statement"):
        if up.type in _UNEVALUATED:
            return True
        up = up.parent
    return False


def _comparison(node):
    """The comparison an expression is one side of, and whether it is the right one."""
    n, up = node, node.parent
    while up is not None and up.type == "parenthesized_expression":
        n, up = up, up.parent
    if up is None or up.type != "binary_expression" or up.child_by_field_name("operator").type not in _COMPARES:
        return None, False
    return up, up.child_by_field_name("right").id == n.id


def _plain_name(node) -> bool:
    """Whether an expression is a name alone, sign, parentheses and casts aside."""
    while node is not None and node.type in ("parenthesized_expression", "unary_expression", "cast_expression"):
        inner = node.child_by_field_name("argument") or node.child_by_field_name("value")
        node = inner if inner is not None else next(iter(node.named_children), None)
    return node is not None and node.type in ("identifier", "qualified_identifier")


def _call_fate(x: _Ctx, e: CallEdge, node, code: _Code, text: str) -> tuple[str, bool]:
    """How a caller handles a call's result: clang's word where it has one (ignored, compared); returned and stored come
    from the syntax round the call, not from the words on its line. Where the two disagree, unknown."""
    if e.confidence == "heuristic":
        return "unknown", False
    src = code.src
    fate, back = _fate(node, src) if node is not None and not code.partial else ("used", False)
    if e.compared:
        test, right = _comparison(node) if node is not None and not code.partial else (None, False)
        if test is None:                                   # a macro compares it: which side it is on isn't shown
            if any(v[:1] in "<>" for v in e.compared):
                return "unknown", False
            e = e.model_copy(update={"compared_names": {}})
        elif not _plain_name(test.child_by_field_name("left" if right else "right")):
            e = e.model_copy(update={"compared_names": {}})        # `== CODE(3)`: a macro's name is no constant's
        if right:                                          # `64 < f()` compares f's result with >64
            def turn(v: str) -> str:
                op = v[:2] if v[:2] in _COMPARES else v[:1]
                return _MIRROR.get(op, op) + v[len(op):]
            e = e.model_copy(update={"compared": [turn(v) for v in e.compared],
                                     "compared_names": {turn(v): name for v, name in e.compared_names.items()}})
    word = call_handling(x, e, text)
    if word.startswith("compared"):
        return word, back
    if word == "ignored":
        return (word if node is None or code.partial or fate == "ignored" else "unknown"), False
    return fate, back


def _read_fate(node, src: bytes) -> tuple[str, bool]:
    fate, back = _fate(node, src)
    test, right = _comparison(node)
    if test is not None:
        op = test.child_by_field_name("operator").type
        other = _integer(_txt(src, test.child_by_field_name("left" if right else "right")))
        if other is not None:
            fate = f"compared with {_MIRROR.get(op, op) if right else op}{other[0]}"
    return fate, back


# ------------------------------------------------------------------ lookups shared by causes and places
class _Look:
    def __init__(self, x: _Ctx, src: Sources, files: Collection[str] = ()):
        self.x, self.src = x, src
        self.ends: dict[str, set[str]] = defaultdict(set)  # base name -> the workspace's files of it, as far as known
        for f in {*files, *x.texts, *(f.file for fx in (*x.c.after, *x.c.before) for f in fx.functions),
                  *(a.record_file for a in x.fields_after if a.record_file)}:
            self.ends[posixpath.basename(f)].add(f)
        self._code: dict[tuple[str, str], _Code] = {}
        self._calls: dict[tuple[str, int, str], list[CallEdge]] = defaultdict(list)
        self._sites: dict[str, set[tuple[str, int, str]]] = defaultdict(set)
        for e in x.calls_after:
            at = (e.file, e.line, e.callee_name.split("::")[-1])
            self._calls[at].append(e)
            self._sites[e.callee].add(at)
        self.after, self.before = _definitions(x.c.after), _definitions(x.c.before)
        self._def: dict[tuple, object] = {}
        self._leaves: dict[tuple, list] = {}
        self._macros: dict[tuple[str, str], tuple[dict[str, list[tuple[str, str]]], bool]] = {}
        self._found: dict[str, bool] = {}
        self._reach: dict[tuple[str, str], list[str]] = {}
        self._called = {"after": set(self._calls), "before": {
            (e.file, e.line, e.callee_name.split("::")[-1]) for fx in x.c.before for e in fx.calls}}
        self._seen: dict[tuple[str, str], set[int]] = defaultdict(set)
        self._parsed: dict[tuple[str, str], list[Function]] = defaultdict(list)
        for facts, side in ((x.c.after, "after"), (x.c.before, "before")):
            for fx in facts:
                if fx.tu.extractor != "clang":
                    continue
                for e in (*fx.calls, *fx.fields):
                    if e.confidence != "heuristic":
                        self._seen[(e.file, side)].add(e.line)
                for g in fx.globals:
                    self._seen[(g.file, side)].add(g.line)
                if fx.tu.confidence == "precise":
                    for f in fx.functions:
                        self._parsed[(f.file, side)].append(f)
                        self._seen[(f.file, side)].update((f.start_line, f.end_line, *f.return_lines.values()))
        self._callees: dict[str, set[str]] | None = None
        self._back: dict[str, bool] = {}

    def versions(self, nid: str) -> tuple[Function | None, Function | None, str | None, bool]:
        """A changed function after and before the change; the one file its calls are looked for in (None: any); and
        whether which function it is can't be told. A key may stand for several functions: clang names a static by its
        file's base name only, two programs may each define a `main`, and tree-sitter gives one key to every definition
        of a name in a file. Then the one in the only file whose edit touches one of them is meant."""
        key = self.x.im.nodes[nid].key
        a, b = self.after.get(key, []), self.before.get(key, [])
        if len(a) <= 1 and len(b) <= 1 and not (a and b and a[0].is_static and a[0].file != b[0].file):
            return (a[0] if a else None), (b[0] if b else None), None, False
        touched = set()
        for fns, side in ((a, "after"), (b, "before")):
            for f in fns:
                fc = self.x.texts.get(f.file)
                if fc is not None and linediff.touches(linediff.edits(fc.before, fc.after, side), f.start_line, f.end_line):
                    touched.add(f.file)
        if len(touched) == 1:
            (path,) = touched
            a, b = [f for f in a if f.file == path], [f for f in b if f.file == path]
            if len(a) <= 1 and len(b) <= 1:
                return (a[0] if a else None), (b[0] if b else None), path, False
        return next((f for f in a if f.file in touched), None), None, None, True

    def several(self, nid: str) -> bool:
        key = self.x.im.nodes[nid].key
        return len(self.after.get(key, [])) > 1 or len(self.before.get(key, [])) > 1

    def comes_back(self, nid: str) -> bool:
        """Whether a function may call itself, by way of others too."""
        key = self.x.im.nodes[nid].key
        if key not in self._back:
            if self._callees is None:
                self._callees = defaultdict(set)
                for e in self.x.calls_after:
                    self._callees[e.caller].add(e.callee)
            seen, todo = set(), [key]
            while todo:
                new = self._callees.get(todo.pop(), set()) - seen
                seen |= new
                todo += new
            self._back[key] = key in seen
        return self._back[key]

    def is_changed(self, nid: str | None, path: str) -> bool:
        """Whether the function of this id in this file is changed."""
        if nid not in self.x.changed:
            return False
        if not self.several(nid):
            return True
        fa, _, only, unknown = self.versions(nid)
        return not unknown and fa is not None and only == path

    def code(self, path: str, side: str = "after") -> _Code:
        if (path, side) not in self._code:
            self._code[(path, side)] = _Code(self.src, path, rel_path(self.x, path), side)
            self._code[(path, side)].seen = self._seen.get((path, side), set())
            self._code[(path, side)].parsed = self._parsed.get((path, side), [])
        return self._code[(path, side)]

    def reach(self, path: str, side: str = "after") -> list[str]:
        """A file and the headers it includes, transitively, as far as they can be found. A name that fits several files
        stands for each."""
        if (path, side) not in self._reach:
            seen, todo = {path: None}, [path]
            while todo:
                at = todo.pop()
                for inc in _includes(self.src.text(at, side)):
                    hits = self.included(at, inc)
                    todo += [q for q in hits if q not in seen]
                    seen.update(dict.fromkeys(hits))
            self._reach[(path, side)] = list(seen)
        return self._reach[(path, side)]

    def included(self, path: str, inc: str) -> list[str]:
        """The files an `#include` may name: beside the file, or below a folder of the workspace above it (or its
        `include` folder), or any known one whose path ends that way: a build may name any folder with `-I`."""
        m = re.match(r"""["<]([^">]+)[">]""", inc)
        if m is None:
            return []
        root, d = self.x.c.root.rstrip("/"), posixpath.dirname(path)
        dirs = [d]
        while root and (d == root or d.startswith(root + "/")):
            dirs += [d, d + "/include"]
            d = posixpath.dirname(d)
        name = posixpath.normpath(m.group(1))
        hits = {q for b in dirs if self._there(q := posixpath.normpath(posixpath.join(b, name)))}
        tail = "/" + re.sub(r"^(\.\./)+", "", name)
        return sorted(hits | {q for q in self.ends.get(posixpath.basename(name), ()) if q.endswith(tail)})

    def _there(self, path: str) -> bool:
        if path not in self._found:
            self._found[path] = path in self.x.texts or self.src.read_text is not None and self.src.read_text(path) is not None
        return self._found[path]

    def macros(self, path: str, side: str = "after") -> dict[str, list[tuple[str, str]]]:
        """The macros a file and the headers it includes define: name -> each definition's parameters and body."""
        if (path, side) not in self._macros:
            out: dict[str, list[tuple[str, str]]] = defaultdict(list)
            for f in self.reach(path, side):
                for name, params, body in _DEFINE.findall(self.src.text(f, side)):
                    out[name].append((params, _QUOTED.sub(" ", body.replace("\\\r\n", " ").replace("\\\n", " "))))
            self._macros[(path, side)] = dict(out)
        return self._macros[(path, side)]

    def stays(self, path: str, name: str, side: str = "after", quiet: bool = True, over: tuple[str, ...] = ()) -> bool:
        """Whether a macro surely can't leave the function, nor decide what runs after it: each definition found holds no
        jump and no open `if`, nor (`quiet`) a call, which may not return; the macros it names neither."""
        found = self.macros(path, side).get(name)
        if not found or len(over) > 8:
            return False
        for params, body in found:
            own = set(_NAME.findall(params))
            if _LEAVES.search(body) or _DECIDES.search(body) and not re.match(r"\s*(do\b|\(?\s*\{)", body):
                return False
            if quiet and _DECIDES.search(re.sub(r"\b(if|else|switch|case|default)\b", " ", body)):
                return False                               # a loop
            for n in set(_NAME.findall(body)) - own - {name, *over}:
                if n in self.macros(path, side):
                    if not self.stays(path, n, side, quiet, (*over, name)):
                        return False
                elif n.isupper() and len(n) > 1:           # perhaps a macro of a header that wasn't read
                    return False
            called = set(_CALLED.findall(body)) - _NO_CALL
            if any(n in own or quiet and n not in self.macros(path, side) for n in called):
                return False
        return True

    def may_write(self, path: str, name: str, over: tuple[str, ...] = ()) -> bool:
        """Whether a macro may change a variable: unless each definition found, and those of the macros it names, holds no
        assignment, call or address taken, nor is but a variable's name."""
        known = self.macros(path)
        if name not in known or len(over) > 8:
            return True
        for params, body in known[name]:
            alone = body.strip(" \t()")                     # `#define ALIAS n`: `ALIAS = 1` writes n
            if _NAME.fullmatch(alone) and alone not in known:
                return True
            if _MAY_WRITE.search(body) or set(_CALLED.findall(body)) - _NO_CALL - set(known):
                return True
            for n in set(_NAME.findall(body)) - set(_NAME.findall(params)) - {name, *over}:
                if n in known and self.may_write(path, n, (*over, name)) or n not in known and n.isupper() and len(n) > 1:
                    return True
        return False

    def definition(self, fn: Function, side: str):
        """A function's definition in its file's tree; None when tree-sitter finds none on its lines."""
        at = (fn.file, fn.start_line, fn.end_line, side)
        if at not in self._def:
            code = self.code(fn.file, side)
            found = [d for d in _within(code.tree.root_node, {"function_definition"})
                     if fn.start_line <= code.point(d.start_point)[0] <= fn.end_line]
            self._def[at] = min(found, key=lambda d: d.start_byte, default=None)
        return self._def[at]

    def on_line(self, path: str, line: int, name: str) -> tuple[list[CallEdge], list]:
        """The parsed calls to anything of that name on a line, one for each call the syntax shows there, in order; no
        nodes when the two don't match one to one (a macro makes a call, or hides one). A header's function is parsed
        once for each file including it."""
        edges, code = self._calls[(path, line, name)], self.code(path)
        nodes = [c for n in code.mentions(name, line) if (c := _call_of(n)) is not None]
        nodes = sorted({c.id: c for c in nodes}.values(), key=lambda c: (c.start_byte, -c.end_byte))
        k = len(nodes)
        if not (k and edges) or len(edges) % k or any(edges[i] != edges[i % k] for i in range(k, len(edges))):
            return edges, []
        return edges[:k], nodes

    def calls_to(self, key: str, only: str | None = None) -> Iterator[tuple[CallEdge, object, bool]]:
        """Each call to a function (in the file `only`, when given): the parsed call, its node (None: only its line is
        known), and whether it is the only call of that name on its line."""
        for path, line, name in sorted(self._sites.get(key, ())):
            if only is not None and path != only:
                continue
            edges, nodes = self.on_line(path, line, name)
            if nodes:
                yield from ((e, n, len(nodes) == 1) for e, n in zip(edges, nodes, strict=True) if e.callee == key)
                continue
            mine = [e for e in edges if e.callee == key]
            alike = all((e.result_used, e.compared) == (mine[0].result_used, mine[0].compared) for e in mine)
            yield mine[0] if alike else mine[0].model_copy(update={"confidence": "heuristic"}), None, False

    def conditions(self, nid: str, fn: Function, at: Expr) -> tuple[list[tuple[str, Branch | None, bool]], bool, bool]:
        """What decides whether an expression of a function runs, once the function is entered: the conditions round it,
        outermost first, each its text, its Branch (ifs and cases) and the side taken; whether anything else decides too;
        and whether a macro that can't be read may run before it. Not stated, but counted as deciding: a jump or a macro
        before it, a block a label lets a goto enter, a case another falls into, a `default`."""
        code, d = self.code(fn.file), self.definition(fn, "after")
        if code.built(at.line) is not True:                # nothing says the build compiles it, still less when it runs
            return [], True, True
        node = code.node_of(at) if at.text else None
        if node is None or d is None or code.partial or d.has_error:
            return [], True, True
        src = code.src
        out: list[tuple[str, Branch | None, bool]] = []
        more, again, open_case = False, False, False
        if is_header(fn.file) and code.arms.of.get(at.line) != code.arms.of.get(fn.start_line):
            more = True                                    # another file may include it with other macros defined
        child, up = node, node.parent
        while up is not None and child.id != d.id:
            t, stated = up.type, None

            def part(name: str, of=up):
                return of.child_by_field_name(name)

            def on(name: str, of=up, inner=child) -> bool:
                f = of.child_by_field_name(name)
                return f is not None and f.id == inner.id
            if t == "if_statement":
                if on("consequence") or on("alternative"):
                    b = _if_branch(up, src, code.ln, nid, fn.file, code.memo)
                    stated = (b.test, b, on("consequence")) if b is not None else None
                    more |= b is None
            elif t in ("while_statement", "for_statement"):
                again = True
                if on("body"):
                    test = _cond_text(src, part("condition"))
                    stated = (test, None, True) if test else None
                elif on("update"):
                    more = True
            elif t == "case_statement":
                b = self._case(code, up, nid, fn.file)
                stated = (b.test, b, True) if b is not None else None
                more |= b is None
            elif t == "switch_statement":
                more |= on("body") and not open_case       # code before the first case
            elif t == "binary_expression":
                op = part("operator").type
                if on("right") and op in ("&&", "and", "||", "or"):
                    stated = (norm_ws(_txt(src, part("left"))), None, op in ("&&", "and"))
            elif t == "conditional_expression":
                if not on("condition"):
                    stated = (norm_ws(_txt(src, part("condition"))), None, on("consequence"))
            elif t == "argument_list":
                more |= _cast_to(up.parent, src) is None and self._unread(code, up.parent)
            elif t == "function_definition":
                more |= up.id != d.id                      # a macro's block, `EACH(x) { … }`, or a local class
            elif t == "do_statement":
                again = True
            elif t not in _PLAIN and t != "call_expression":
                more = True
            if t in ("case_statement", "switch_statement"):
                open_case = t == "case_statement"
            elif open_case and t == "if_statement":        # a case label inside an if's block enters it past its test
                stated, more = None, True
            if stated is not None and _IN_TEST.search(stated[0]):
                stated, more = None, True
            if stated is not None:
                if any(lb.start_byte <= node.start_byte for lb in _within(child, {"labeled_statement"})):
                    more = True
                else:
                    out.append(stated)
            child, up = up, up.parent
        unread = False
        for n, writes, stays in self._leaving(code, fn, d):
            if n.start_byte < node.start_byte and not _holds(n, node) and _matters(n, node):
                more |= not stays
                unread |= writes
            elif writes and (again or any(True for _ in _within(d, {"labeled_statement"}))):
                unread = True
        return out[::-1], more, unread

    def _leaving(self, code: _Code, fn: Function, d) -> list[tuple[object, bool, bool]]:
        """What in a function may keep the code after it from running: its jumps, loops without an end, calls that by their
        name may not return, and macros, which may hide a jump; with each, whether it is a macro that may write
        (`may_write`), and whether it surely keeps nothing from running after all (`stays`). What the build surely leaves
        out isn't there."""
        at = (fn.file, fn.start_line, fn.end_line)
        if at not in self._leaves:
            out = []
            known = self.macros(fn.file)
            for n in _within(d, _JUMPS | _LOOPS | {"call_expression", "expression_statement", "identifier", "type_identifier"}):
                if _nested(n, d) or code.built(code.point(n.start_point)[0]) is False:
                    continue
                if n.type in _JUMPS or n.type in _LOOPS and _endless(n, code.src):
                    out.append((n, False, False))
                elif n.type in _LOOPS:
                    continue
                elif n.type.endswith("identifier"):
                    name = _txt(code.src, n)
                    if name in known and _declared_by(n) is None:
                        out.append((n, self.may_write(fn.file, name), self.stays(fn.file, name)))
                elif n.type == "expression_statement":     # `CHECK;`
                    if n.named_child_count == 1 and n.named_children[0].type == "identifier" and \
                            _txt(code.src, n.named_children[0]) not in known:
                        out.append((n, True, False))
                elif self._unread(code, n):
                    if _LAST_NAME.search(_txt(code.src, n.child_by_field_name("function"))).group(0) not in known:
                        out.append((n, True, False))
                elif _NO_RETURN.search(_LAST_NAME.search(_txt(code.src, n.child_by_field_name("function"))).group(0)):
                    out.append((n, False, False))
            self._leaves[at] = out
        return self._leaves[at]

    def _unread(self, code: _Code, call, side: str = "after") -> bool:
        """Whether what looks like a call by name is none clang saw: a macro, most likely."""
        f = call.child_by_field_name("function") if call is not None else None
        if f is None or f.type not in ("identifier", "qualified_identifier", "template_function"):
            return False
        if _cast_to(call, code.src) is not None:
            return False
        name = f.child_by_field_name("name") if f.type != "identifier" else f
        return (code.path, code.point(call.start_point)[0], _txt(code.src, name).split("::")[-1]) not in self._called[side]

    def _case(self, code: _Code, case, nid: str, path: str) -> Branch | None:
        """A case's own test; None for `default`, a range, and a case the one before it falls into."""
        sw = case.parent
        while sw is not None and sw.type not in ("switch_statement", "function_definition"):
            sw = sw.parent
        value = case.child_by_field_name("value")
        if sw is None or sw.type != "switch_statement" or value is None or "..." in _txt(code.src, case).split(":", 1)[0]:
            return None
        _, at, _, start = _switch(sw, code.src, code.ln, code.memo)
        i = at.get(case.id)
        return _case_branch(case, code.src, code.ln, nid, path, code.memo) if i is not None and start[i] == i else None


_LAST_NAME = re.compile(r"\w*$")


def _endless(loop, src: bytes) -> bool:
    """Whether nothing in a loop's own words ends it: `for (;;)` or `while (1)` without a break of its own."""
    if loop.type == "for_range_loop":
        return False
    cond = loop.child_by_field_name("condition")
    test = _cond_text(src, cond) if cond is not None else "1"
    if test != "true" and ((n := _integer(test)) is None or not n[0]):
        return False
    for b in _within(loop, {"break_statement"}):
        up = b.parent
        while up.type not in _LOOPS and up.type != "switch_statement":
            up = up.parent
        if up.id == loop.id:
            return False
    return True


def _holds(outer, inner) -> bool:
    return outer.start_byte <= inner.start_byte and inner.end_byte <= outer.end_byte


def _matters(jump, node) -> bool:
    """Whether a jump (or a macro) before an expression may keep it from running: not when it is in another arm of an if
    or another case of a switch round both, nor when it only leaves a loop or switch the expression is outside of."""
    if jump.type in ("break_statement", "continue_statement"):
        up = jump.parent
        while up is not None and up.type not in _LOOPS and not (jump.type == "break_statement" and up.type == "switch_statement"):
            up = up.parent
        if up is not None and not _holds(up, node):
            return False
    child, up = jump, jump.parent
    while up is not None and not _holds(up, node):
        child, up = up, up.parent
    if up is None:
        return True
    if up.type == "if_statement":
        cond = up.child_by_field_name("condition")
        return cond is not None and cond.id == child.id
    return child.type != "case_statement"


def _when(conditions: list[tuple[str, Branch | None, bool]]) -> str:
    tests = [test if side else _negate(test) for test, _, side in conditions]
    if len(tests) > 1:
        tests = [f"({t})" if re.search(r"\|\||[?,]|(?<![=!<>])=(?!=)", t) and not t.startswith("!(") else t for t in tests]
    return " && ".join(tests)


# ------------------------------------------------------------------ causes
def find_causes(x: _Ctx, src: Sources, nodes: list[str], decls: Collection[TypeChange],
                files: Collection[str] = ()) -> list[Cause]:
    """What the changed functions `nodes` and declarations `decls` do that code elsewhere may notice, in their order: a
    value a function did not return before, a field write it adds (not to a shared sink), a changed signature, a removed
    function; a changed function with none of these, its first changed line. Then each changed or removed declaration. `files`:
    the workspace's C and C++ files, to find an included header in."""
    look = _Look(x, src, files)
    out: list[Cause] = []
    for nid in dict.fromkeys(nodes):
        if x.im.nodes[nid].kind == "function":
            out += _function_causes(look, nid)
    for t in decls:
        out += _declaration_cause(look, t)
    for i, c in enumerate(out, 1):
        c.id = f"E{i}"
    return out


def _function_causes(look: _Look, nid: str) -> list[Cause]:
    n = look.x.im.nodes[nid]
    fa, fb, only, unknown = look.versions(nid)
    if unknown:
        k = _first_change(look, fa, marked_only=True) if fa is not None else 0
        return [_body(look, nid, fa, k)] if k else []
    if fa is None:
        return _removed(look, nid, fb) if fb is not None and (n.status == "removed" or only is not None) else []
    if fb is not None and _same_code(look, fb, fa):
        return []                                          # only comments or layout: nothing it does has changed
    out: list[Cause] = []
    if fb is not None and fb.signature != fa.signature:
        now, was = _signature(look, fa, "after"), _signature(look, fb, "before")
        if norm_ws(now.text) != norm_ws(was.text):         # the same words: one side's parse missed a type
            out.append(Cause(id="", node=nid, kind="signature", at=now))
    inner = _returns(look, nid, fb, fa) if fb is not None else []
    news = _other_return(look, fb, fa, inner) if fb is not None else None
    if fb is not None or n.status == "added" or only is not None:      # else its old version was read another way
        inner += _writes(look, nid, fb, fa)
    if news is not None:
        inner.append(_body(look, nid, fa, news))
    out += sorted(inner, key=lambda c: (c.at.line, c.at.col))
    return out or [_body(look, nid, fa, _first_change(look, fa))]


def _body(look: _Look, nid: str, fa: Function, line: int) -> Cause:
    """A change inside a function, at one line of it. It stands for the whole edit, so it states no condition."""
    at, d = look.code(fa.file).line(line), look.definition(fa, "after")
    body = d.child_by_field_name("body") if d is not None else None
    if body is not None and look.code(fa.file).point(body.start_point)[0] > line:
        return Cause(id="", node=nid, kind="body", at=at)              # its signature's line
    tests, more, _ = look.conditions(nid, fa, at)
    return Cause(id="", node=nid, kind="body", at=at, conditional=bool(tests) or more)


def _same_code(look: _Look, fb: Function, fa: Function) -> bool:
    """Whether a function's two versions are the same words, comments and what the build leaves out aside."""
    words = []
    for f, side in ((fb, "before"), (fa, "after")):
        code, d = look.code(f.file, side), look.definition(f, side)
        if d is None or code.partial or d.has_error:
            return False
        out, stack, arms = [], [d], code.arms
        while stack:
            n = stack.pop()
            if n.type == "comment":
                continue
            k = code.point(n.start_point)[0]
            if not n.child_count and (code.built(k) is False or k in arms.directive and arms.settled(k)):
                continue                                   # the build leaves it out
            if n.child_count and n.type not in ("string_literal", "char_literal", "raw_string_literal"):
                stack.extend(n.children)
            else:
                out.append(norm_ws(_COMMENT.sub(" ", _txt(code.src, n))) if n.type == "preproc_arg" else _txt(code.src, n))
        words.append(out)
    return words[0] == words[1]


def _other_return(look: _Look, fb: Function, fa: Function, given: list[Cause]) -> int | None:
    """The first changed line of a changed `return` that is no cause of its own, or where the function first changes
    when it has lost one of its returns; None when neither."""
    code, marks = look.code(fa.file), look.src.marks(fa.file)
    seen = {c.at.line for c in given}
    old = look.code(fb.file, "before")
    now = [r for r in _own_returns(look, fa, "after") if code.built(code.point(r.start_point)[0]) is not False]
    now.sort(key=lambda r: code.built(code.point(r.start_point)[0]) is None)       # one surely compiled first
    was = [r for r in _own_returns(look, fb, "before") if old.built(old.point(r.start_point)[0]) is not False]
    texts = Counter(_value(code, r) for r in now), Counter(_value(old, r) for r in was)
    new, gone = texts[0] - texts[1], texts[1] - texts[0]
    for r in now:
        a, b = code.point(r.start_point)[0], code.point(r.end_point)[0]
        if a not in seen and _value(code, r) in new and (k := next((k for k in range(a, b + 1) if k in marks), None)):
            return k
    return _first_change(look, fa) if gone.total() > new.total() else None


def _own_returns(look: _Look, fn: Function, side: str) -> list:
    """A function's own `return` statements, not a lambda's, in order."""
    d = look.definition(fn, side)
    return sorted((r for r in _within(d, {"return_statement"}) if not _nested(r, d)),
                  key=lambda r: r.start_byte) if d is not None else []


def _value(code: _Code, r) -> str:
    """What a `return` returns, as written; "" for nothing."""
    return norm_ws(_txt(code.src, next((c for c in r.named_children if c.type != "comment"), None)))


def _removed(look: _Look, nid: str, fb: Function) -> list[Cause]:
    """A removed function; none when the text after may still define it, in a form the parser could not read."""
    x = look.x
    if any(c.kind == "removed" and c.misread and (c.file, c.qualname) == (fb.file, fb.qualname) for c in x.c.dm.functions):
        return []
    if any((f.file, f.qualname) == (fb.file, fb.qualname) for f in x.fa.values()):
        return []
    return [Cause(id="", node=nid, kind="removed", at=_signature(look, fb, "before"))]


def _signature(look: _Look, fn: Function, side: str) -> Expr:
    code, d = look.code(fn.file, side), look.definition(fn, side)
    end = _find_function_declarator(d.child_by_field_name("declarator")) if d is not None else None
    return (code.expr(d, end) if end is not None else None) or code.line(fn.start_line)


def _first_change(look: _Look, fn: Function, marked_only: bool = False) -> int:
    """A changed function's first new or changed line that says something, else its first one, else where lines went (0
    with `marked_only`)."""
    src, fc, code = look.src, look.x.texts.get(fn.file), look.code(fn.file)
    marked = [k for k in sorted(src.marks(fn.file)) if fn.start_line <= k <= fn.end_line and code.built(k) is not False]
    marked.sort(key=lambda k: (k in code.arms.directive, code.built(k) is None))   # what the build surely compiles first
    said = next((k for k in marked if not trivial(src.line(fn.file, k))), None)
    if said or marked:
        return said or marked[0]
    if marked_only:
        return 0
    spans = linediff.edits(fc.before, fc.after, "after") if fc is not None else ()
    return next((max(a, fn.start_line) for a, b in spans if a <= fn.end_line and b >= fn.start_line), fn.start_line)


def _inner(look: _Look, nid: str, fa: Function, kind: str, node, last, line: int, field: str | None = None) -> Cause:
    """A cause at an expression of a function, or at its whole line when the expression isn't known: then a macro may
    decide whether it runs."""
    code = look.code(fa.file)
    exact = code.expr(node, last) if node is not None else None
    at = exact or code.line(line)
    tests, more, _ = look.conditions(nid, fa, at)
    return Cause(id="", node=nid, kind=kind, at=at, when=_when(tests), conditional=more or exact is None, field=field)


def _returns(look: _Look, nid: str, fb: Function, fa: Function) -> list[Cause]:
    """Each new or changed `return` of a constant clang saw the function return only after the change; whether the value
    is new too, `_new_value` says. Left out: one whose words a compiled old return had (the old parse may have missed the
    value), a lambda's own, and one nothing says the build compiles."""
    code, d, old = look.code(fa.file), look.definition(fa, "after"), look.code(fb.file, "before")
    was = _own_returns(look, fb, "before")
    if d is None or not was and look.definition(fb, "before") is None:
        return []
    had = {_value(old, r) for r in was if old.built(old.point(r.start_point)[0])}
    known = _old_values(look, fb)
    rets = [(r, k) for r in _within(d, {"return_statement"}) if code.built(k := code.point(r.start_point)[0])]
    out: dict[tuple, Cause] = {}
    for v in fa.returns:
        line = fa.return_lines.get(v)
        if v in fb.returns or line is None or not code.built(line):
            continue
        here = [r for r, k in rets if k == line]
        if any(_nested(r, d) for r in here):
            continue
        if len(here) > 1:                                  # `if (a) return 1; return 2;`: the one spelling this value
            here = [r for r in here if (n := _integer(_value(code, r))) is not None and str(n[0]) == v]
        words = _value(code, here[0]) if len(here) == 1 else ""
        found = []
        if len(here) != 1:
            if line in look.src.marks(fa.file):
                found = [((line, 0), _inner(look, nid, fa, "returns", None, None, line))]
        elif words not in had:
            for r, k in rets:
                if _value(code, r) == words and not _nested(r, d):
                    last = next(c for c in r.named_children if c.type != "comment")
                    found.append(((k, r.start_byte), _inner(look, nid, fa, "returns", r, last, k)))
        for at, c in found:
            c.new_value = known is not None and _new_value(v, known, fa.return_type)
            if at in out:                                  # one line, several values: new only when each is
                out[at].new_value &= c.new_value
            out.setdefault(at, c)
    return list(out.values())


def _old_values(look: _Look, fb: Function) -> set[str] | None:
    """The values a function returned before the change; None unless each of its returns is a known constant."""
    code, d = look.code(fb.file, "before"), look.definition(fb, "before")
    if d is None or code.partial or d.has_error or _hides_return(look, code, d):
        return None
    out, words, open_ = set(fb.returns), set(), []
    at: dict[int, list] = defaultdict(list)
    for r in _own_returns(look, fb, "before"):
        k = code.point(r.start_point)[0]
        if code.built(k) is not False:
            at[k].append(r)
    by_line: dict[int, list[str]] = defaultdict(list)
    for v, k in fb.return_lines.items():
        by_line[k].append(v)
    for k, rs in at.items():
        for r in rs:
            said = _value(code, r)
            if (n := _integer(said)) is not None:
                out.add(str(n[0]))
            elif len(rs) == 1 and len(by_line[k]) == 1:
                words.add(said)
            elif said:
                open_.append(said)
    return out if all(w in words for w in open_) else None


def _hides_return(look: _Look, code: _Code, d) -> bool:
    """Whether a macro in an old definition may return from it."""
    known = look.macros(code.path, "before")
    for n in _within(d, {"identifier", "type_identifier", "call_expression"}):
        if n.type != "call_expression":
            name = _txt(code.src, n)
            if name in known and _declared_by(n) is None and not look.stays(code.path, name, "before", quiet=False) \
                    and _integer(known[name][0][1].strip(" ()")) is None:
                return True
        elif look._unread(code, n, "before") and \
                _LAST_NAME.search(_txt(code.src, n.child_by_field_name("function"))).group(0) not in known:
            return True
    return False


def _new_value(v: str, known: set[str], kind: str) -> bool:
    """Whether a constant is none of the known ones once each is made the function's return type: -1 and 255 are one
    `unsigned char`. A constant that isn't an integer is never surely new."""
    words = {"true": 1, "false": 0}
    ints = [words.get(w, n[0] if (n := _integer(w)) is not None else None) for w in (v, *known)]
    if None in ints:
        return False
    if re.search(r"\b_?[Bb]ool", kind):
        ints = [int(n != 0) for n in ints]
    bits = 8 if re.search(r"char|8", kind) else 16 if re.search(r"short|16", kind) else 32
    return all((n - ints[0]) % (1 << bits) for n in ints[1:])


def _target(node, src: bytes) -> tuple[str, bool]:
    """The name of what an assignment stores to, and whether it is a field named there: `cells` in `u->cells[i]`, the
    variable in `*err`."""
    while node is not None:
        if node.type == "field_expression":
            return _txt(src, node.child_by_field_name("field")), True
        if node.type in ("identifier", "field_identifier"):
            return _txt(src, node), False
        inner = node.child_by_field_name("argument") or node.child_by_field_name("value")
        node = inner if inner is not None else next(iter(node.named_children), None)
    return "", False


def _writes(look: _Look, nid: str, fb: Function | None, fa: Function) -> list[Cause]:
    """The field writes the change adds to a function: on its new and changed lines, one it did not already make there
    or on the line moved or replaced. Left out: shared sinks, a local object's fields, a call that may write through its
    argument, and a write whose field is a guess (`_sure`)."""
    x, code, d = look.x, look.code(fa.file), look.definition(fa, "after")
    marks = look.src.marks(fa.file)
    mine = {(a.line, a.field): a for a in x.fields_after
            if a.fn == fa.usr and a.mode == "write" and a.root_kind != "local" and a.file == fa.file
            and fa.start_line <= a.line <= fa.end_line}
    old_rows = look.code(fb.file, "before").rows if fb is not None else []
    old = {(a.line, a.field) for a in x.fields_before if fb is not None and a.fn == fb.usr and a.mode == "write"
           and a.file == fb.file and fb.start_line <= a.line <= fb.end_line}
    said = Counter(norm_ws(t) for t in old_rows[fb.start_line - 1:fb.end_line]) if fb is not None else Counter()
    had: dict[str, Counter[str]] = defaultdict(Counter)
    for line, f in old:
        had[f][norm_ws(old_rows[line - 1]) if line <= len(old_rows) else ""] += 1
    for line, f in mine:                                   # a line the old parse saw no write on wrote then too
        text = norm_ws(look.src.line(fa.file, line))
        had[f][text] = max(had[f][text], said[text])
    left = []
    for line, f in sorted(mine, key=lambda k: (k[0] in marks, k)):    # the lines left alone account for theirs first
        text = norm_ws(look.src.line(fa.file, line))
        if had[f][text] > 0:
            had[f][text] -= 1
        elif line in marks:
            left.append((line, f))
    out = []
    for line, f in left:
        if marks[line] == "changed" and had[f].total() > 0:            # an old write of the field, reworded
            had[f][next(t for t, k in had[f].items() if k > 0)] -= 1
            continue
        a, field = mine[(line, f)], x.id_of.get(f"field:{f}")
        if field is None or field in x.im.sinks or not code.built(line):
            continue
        node, named, nested = _write_node(code, d, a)
        if not nested and _beside(code, d, a, node):
            continue
        if nested or not (named or a.confidence == "precise" and _one_target(look, code, d, a)):
            continue
        out.append(_inner(look, nid, fa, "writes", node, None, line, field))
    return out


def _write_node(code: _Code, d, a: FieldAccess) -> tuple[object, bool, bool]:
    """The one expression on a write's line that makes it, whether it names the field itself (not a pointer to it), and
    whether it is a lambda's."""
    found = []
    for n in _within(d, {"assignment_expression", "update_expression", "call_expression"}) if d is not None else ():
        if n.type == "call_expression":
            if f"call:{_txt(code.src, n.child_by_field_name('function'))}" not in a.via:
                continue
            args = n.child_by_field_name("arguments").named_children
            to = args[0] if args else None
        else:
            to = n.child_by_field_name("left" if n.type == "assignment_expression" else "argument")
        if to is None or not code.point(to.start_point)[0] <= a.line <= code.point(to.end_point)[0]:
            continue
        name, is_field = _target(to, code.src)
        if name in a.via and not is_field or name == a.field_name:
            found.append((n, is_field or name not in a.via))
    if len(found) != 1:
        return None, False, any(_nested(n, d) for n, _ in found)
    return found[0][0], found[0][1], _nested(found[0][0], d)


def _beside(code: _Code, d, a: FieldAccess, node) -> bool:
    """Whether a write may land beside the field it is reported on: `q[1]` or `*(q + 1)` where `q` is `&p->errors`. An
    array's own elements are its field's."""
    aliases = {v for v in a.via if not v.startswith("call:")}
    if node is None:                                       # a macro makes it: how it uses the pointer isn't shown
        return bool(aliases)
    if node.type == "call_expression":
        return False
    moved, n = False, node.child_by_field_name("left" if node.type == "assignment_expression" else "argument")
    while n is not None:
        if n.type == "field_expression":
            return False
        if n.type == "identifier":
            break
        if moved and _address_of(None, n):
            return not _of_element(n)
        if n.type == "subscript_expression":
            held = n.child_by_field_name("indices") or n.child_by_field_name("index")
            at = _integer(_txt(code.src, held).strip("[] ")) if held is not None else None
            moved |= at is None or at[0] != 0
        moved |= n.type == "binary_expression"
        inner = n.child_by_field_name("argument") or n.child_by_field_name("value") or n.child_by_field_name("left")
        n = inner if inner is not None else next(iter(n.named_children), None)
    if not moved or n is None or _txt(code.src, n) not in aliases or d is None:
        return False
    for m in _within(d, {"init_declarator"}):
        value = m.child_by_field_name("value")
        if _LAST_NAME.search(_txt(code.src, m.child_by_field_name("declarator"))).group(0) in aliases and \
                b"&" in value.text and not _of_element(value):
            return True
    return False


def _of_element(node) -> bool:
    """Whether an address is an array element's, `&p->buf[0]`: what is beside it is the array's too."""
    while node is not None and node.type in ("parenthesized_expression", "cast_expression"):
        node = node.child_by_field_name("value") or next(iter(node.named_children), None)
    if node is None or node.type not in ("pointer_expression", "unary_expression") or not _address_of(None, node):
        return False
    node = node.child_by_field_name("argument")
    while node is not None and node.type == "parenthesized_expression":
        node = next(iter(node.named_children), None)
    return node is not None and node.type == "subscript_expression"


def _one_target(look: _Look, code: _Code, d, a: FieldAccess) -> bool:
    """Whether each pointer or reference a write goes through leads to one place only: it is initialized where it is
    declared, and nothing assigns it, moves it, takes its address or may change it as an argument."""
    for name in (v for v in a.via if not v.startswith("call:")):
        if d is None:
            return False
        initialized = 0
        for n in _within(d, {"identifier"}):
            if _txt(code.src, n) != name:
                continue
            made = _declared_by(n)
            if made is not None:
                up = n
                while up is not None and up.type not in ("init_declarator", "declaration", "parameter_declaration"):
                    up = up.parent
                if up is None or up.type != "init_declarator":
                    return False
                initialized += 1
                continue
            m, up = n, n.parent
            while up is not None and up.type == "parenthesized_expression":
                m, up = up, up.parent
            if up is None or up.type in ("update_expression", "ERROR", "lambda_capture_specifier") or _address_of(m, up):
                return False
            if up.type == "assignment_expression" and up.child_by_field_name("left").id == m.id:
                return False
            if up.type == "argument_list" and (not code.path.endswith(".c") or look._unread(code, up.parent)):
                return False
        if initialized != 1:
            return False
    return True


def _address_of(node, up) -> bool:
    """Whether `up` takes the address of `node`, its operand."""
    return up.type in ("pointer_expression", "unary_expression") and up.child_by_field_name("operator").type == "&"


def _declaration_cause(look: _Look, t: TypeChange) -> list[Cause]:
    """A changed declaration at its first changed line, a removed one at its old line; none for one added, or one another
    file of the change now declares (its users may well have followed it)."""
    x, (what, how) = look.x, t.kind.split("_")
    if how == "added":
        return []
    key = declaration_key(x, t)
    if how == "removed":
        moved = any(o.name == t.name and o.kind == f"{what}_added" for o in x.c.dm.types)
        return [] if moved else [Cause(id="", node=key, kind="removed", at=look.code(t.file, "before").line(t.line or 0))]
    code, first = look.code(t.file), t.line or 0
    held = _within(code.tree.root_node, {"struct_specifier", "class_specifier", "union_specifier", "enum_specifier",
                                         "declaration", "field_declaration", "preproc_def", "preproc_function_def"})
    last = max((code.point(n.end_point)[0] - (n.end_point[1] == 0) for n in held
                if code.point(n.start_point)[0] == first), default=first)
    if t.before and t.after and _bare(look.code(t.file, "before"), t.before) == _bare(look.code(t.file), t.after):
        return []                                          # only a comment in it changed
    marks = look.src.marks(t.file)
    line = next((k for k in range(first, last + 1) if k in marks and not trivial(look.src.line(t.file, k))), first)
    return [Cause(id="", node=key, kind="declaration", at=code.line(line))]


# ------------------------------------------------------------------ places
def find_places(x: _Ctx, src: Sources, causes: list[Cause], checks: list[Check],
                includers: Callable[[str], Collection[str]] | None,
                read_text: Callable[[str], str | None] | None, files: Collection[str] = ()) -> list[Place]:
    """The code outside the tests that uses what the causes change: calls to the functions, reads of the fields newly
    written (elsewhere than in the one function writing them), uses of the declarations in files including their header
    (USES a name); and, where such a value is in a `return`, the calls that receive it (hop 2; there is no hop 3). Only
    parsed code gives calls and reads: callers known from the symbol index alone make `complete` false instead. `checks`
    are the open checks the reader may see. Order: one of each shape first, changed behaviour before a changed body,
    then path and line. `files` as for `find_causes`."""
    f = _Finder(x, src, causes, checks, files)
    f.first_hop()
    f.uses(includers, read_text)
    f.second_hop()
    return f.numbered()


class _Finder:
    def __init__(self, x: _Ctx, src: Sources, causes: list[Cause], checks: list[Check],
                 files: Collection[str] = ()):
        self.x, self.src, self.causes, self.look = x, src, causes, _Look(x, src, files)
        self.checks: dict[str | None, list[Check]] = defaultdict(list)
        for k in checks:
            self.checks[k.node].append(k)
        self.found: list[tuple[Place, bool]] = []          # with whether a cause of it changes behaviour, not only a body
        self.via: dict[int, Place] = {}                    # hop 2: the index in `found` -> the place before it
        self.returned: list[tuple[Place, str, bool]] = []  # those whose value, maybe a new one, is in their function's
                                                           # `return`, each with its file
        self.seen: set[tuple] = set()

    def add(self, path: str, node: str | None, label: str, about: str, kind: str, at: Expr, handling: str, behaves: bool,
            via: Place | None = None, **kw) -> Place | None:
        where = (at.path, at.line, at.col, at.end_line, at.end_col, about)
        if where in self.seen:
            return None
        self.seen.add(where)
        ruled = kw.get("unreachable", [])
        p = Place(id="", node=node, label=label, about=about, kind=kind, at=at,
                  changed=self.look.is_changed(node, path),
                  handling=handling, shape="|".join([about, kind, handling, ",".join(ruled)]), **kw)
        if via is not None:
            self.via[len(self.found)] = via
        self.found.append((p, behaves))
        return p

    def first_hop(self) -> None:
        by_node: dict[str, list[Cause]] = defaultdict(list)
        writers: dict[str, set[str]] = defaultdict(set)
        for c in self.causes:
            by_node[c.node].append(c)
            if c.field is not None:
                writers[c.field].add(c.node)
        for nid, mine in by_node.items():
            if nid in self.x.im.nodes:
                _, _, only, unknown = self.look.versions(nid)
                if not unknown:
                    self.calls(nid, mine, any(c.kind != "body" for c in mine), only)
        for field, who in writers.items():
            self.reads(field, who)

    def calls(self, nid: str, causes: list[Cause], behaves: bool, only: str | None, via: Place | None = None) -> None:
        """The calls to a function, in the file `only` when its key stands for several."""
        for e, node, alone in self.look.calls_to(self.x.im.nodes[nid].key, only):
            caller = self.x.id_of.get(e.caller)
            if caller is None or self.x.is_test_path(caller) or is_test_path(rel_path(self.x, e.file)) or \
                    (node is not None and _unevaluated(node)):
                continue
            code = self.look.code(e.file)
            exact = code.expr(node) if node is not None else None
            fate, back = _call_fate(self.x, e, node, code, self.src.line(e.file, e.line))
            args = node_args(code.src, node) if exact is not None and not self.wrapped(e) else []
            out = self.ruled_out(nid, causes, e, args, alone) if via is None else []
            p = self.add(e.file, caller, self.x.label(caller), nid, "call", exact or code.line(e.line), fate, behaves, via,
                         args=args, unreachable=out,
                         checks=[k.key for k in self.checks[caller] if k.related == nid and k.line == e.line
                                 and k.path == code.rel])
            if p is not None and back and any(c.id not in out and self.alters(nid, c) for c in causes):
                self.returned.append((p, e.file, behaves))

    def alters(self, nid: str, c: Cause) -> bool:
        """Whether a cause can change what the function returns: not a changed line nothing says the build compiles."""
        fa = self.look.versions(nid)[0]
        return c.kind == "returns" or c.kind == "body" and fa is not None and \
            self.look.code(fa.file).built(c.at.line) is True

    def wrapped(self, e: CallEdge) -> bool:
        """Whether a macro of the function's own name stands before the call: its arguments aren't the ones written."""
        name = re.escape(e.callee_name.split("::")[-1])
        macro = re.compile(rf"^[ \t]*#[ \t]*define[ \t]+{name}\(", re.M)
        return any(name in t and macro.search(t) for t in {self.src.text(e.file), *(f.after for f in self.x.c.cs.files)})

    def ruled_out(self, nid: str, causes: list[Cause], e: CallEdge, args: list[str], alone: bool) -> list[str]:
        """The causes under a condition this call's literal arguments never meet. The rule reads the arguments from the
        call's line, so the call has to be the only one of its name there and read the same."""
        fa = self.look.versions(nid)[0]
        if self.look.comes_back(nid):                      # an inner call of its own may meet what this one doesn't
            return []
        if e.confidence == "heuristic" or not alone or not args or fa is None or self.look.several(nid) or \
                self.look.code(e.file).partial or call_args(self.src, e.file, e.line, self.x.label(nid)) != args:
            return []
        out = []
        for c in causes:
            if c.kind in ("returns", "writes") and c.when:
                tests, _, unread = self.look.conditions(nid, fa, c.at)
                if not unread and any(b is not None and never_meets(self.src, self.x, nid, b, e, side) for _, b, side in tests):
                    out.append(c.id)
        return out

    def reads(self, field: str, writers: set[str]) -> None:
        x = self.x
        key, name = x.im.nodes[field].key, x.label(field)
        # C gives one key to the fields of two files' own structs of one name: the declaration tells them apart
        where = {(a.record_file, a.decl_line) for a in x.fields_after if f"field:{a.field}" == key and a.mode != "read"
                 and x.id_of.get(a.fn) in writers and self.look.is_changed(x.id_of[a.fn], a.file)}
        if len(where) != 1:
            return
        mine = [a for a in x.fields_after if f"field:{a.field}" == key and a.mode == "read" and a.confidence != "heuristic"
                and (a.record_file, a.decl_line) in where]
        shared = {(a.file, a.line) for a in x.fields_after if f"field:{a.field}" == key and a.mode == "may_write"}
        array = bool(mine) and re.search(rf"\b{re.escape(mine[0].field_name)}\s*\[", self.src.line(*next(iter(where))))
        field_name = mine[0].field_name if mine else ""
        at_line: dict[tuple[str, int], list[FieldAccess]] = {(a.file, a.line): [] for a in mine}
        for a in x.fields_after:                           # another record's field of that name may share the line
            if a.mode == "read" and a.field_name == field_name and (a.file, a.line) in at_line:
                at_line[(a.file, a.line)].append(a)
        for path, line in sorted(at_line):
            every = at_line[(path, line)]
            code = self.look.code(path)
            nodes = _reads_on(code, field_name, line)
            k = len(nodes)
            if not k or len(every) % k or any(every[i] != every[i % k] for i in range(k, len(every))):
                every, nodes = [a for a in every if f"field:{a.field}" == key][:1], [None]
            for a, node in zip(every, nodes, strict=False):
                reader = x.id_of.get(a.fn)
                if f"field:{a.field}" != key or reader is None or is_test_path(code.rel) or \
                        writers == {reader} and self.look.is_changed(reader, path):
                    continue
                if node is None and ((path, line) in shared or "&" in self.src.line(path, line) or array):
                    continue
                if node is not None and _only_address(node, bool(array), (path, line) in shared):
                    continue
                if node is not None and (path, line) in shared and node.parent.type == "argument_list" and \
                        self.look._unread(code, node.parent.parent):       # `FILL(p->errors)`: the macro may take its address
                    continue
                if a.root_kind == "local" and (node is None or _its_own(node, a.path.split(".")[0], code.src)):
                    continue
                bound = self.binding(code, node, line) if node is not None and not path.endswith(".c") else ""
                if bound == "address":
                    continue
                fate, back = _read_fate(node, code.src) if node is not None and not code.partial and not bound \
                    else ("unknown", False)
                p = self.add(path, reader, x.label(reader), field, "reads",
                             (code.expr(node) if node is not None else None) or code.line(line), fate, True,
                             checks=[c.key for c in self.checks[reader] if c.related in writers and c.kind == "reader"
                                     and c.field == name])
                if p is not None and back:
                    self.returned.append((p, path, True))

    def binding(self, code: _Code, node, line: int) -> str:
        """What C++ makes of an expression naming a field where a reference may bind to it: "address" when one does,
        "unknown" when it is a `const` one or only a declaration not found would tell, "" where its value is read."""
        n, up = node, node.parent
        while up is not None:
            t = up.type
            if t == "conditional_expression" and up.child_by_field_name("condition").id == n.id or \
                    t == "comma_expression" and up.child_by_field_name("right").id != n.id:
                return ""
            if t == "argument_list" and (to := _cast_to(up.parent, code.src)) is not None:
                if "&" not in to:
                    return ""
                n, up = up.parent, up.parent.parent
                continue
            if t == "field_expression" and _call_of(up) is not None:
                return "unknown"                           # a method called on it
            if t not in ("parenthesized_expression", "conditional_expression", "comma_expression", "subscript_expression",
                         "field_expression") or t == "subscript_expression" and up.child_by_field_name("argument").id != n.id:
                break
            n, up = up, up.parent
        if up is None:
            return "unknown"
        if up.type in ("initializer_list", "argument_list") and up.parent.type == "init_declarator":
            kind = up.parent.parent.child_by_field_name("type")
            if up.parent.child_by_field_name("declarator").type == "reference_declarator":
                return _reference(code.src[up.parent.parent.start_byte:up.parent.child_by_field_name("declarator").start_byte])
            return "" if kind is not None and kind.type == "primitive_type" else "unknown"
        if up.type in ("init_declarator", "for_range_loop"):
            to = up.child_by_field_name("declarator")
            if to is None or b"&" not in to.text.split(b"[")[0]:
                return ""
            start = up.start_byte if up.type == "for_range_loop" else up.parent.start_byte
            return _reference(code.src[start:to.start_byte] + to.text.split(b"&")[0])
        if up.type == "return_statement":
            return self.returned_as(code, up)
        if up.type == "argument_list" and up.parent.type == "call_expression":
            return self.passed_as(code, up, n, line)
        if up.type in ("initializer_list", "argument_list", "lambda_capture_initializer", "ERROR") or \
                up.type == "binary_expression" and up.child_by_field_name("operator").type == ">>" \
                and up.child_by_field_name("right").id == n.id:       # `in >> p->errors` writes it
            return "unknown"
        return ""

    def returned_as(self, code: _Code, ret) -> str:
        up = ret.parent
        while up is not None and up.type not in ("function_definition", "lambda_expression"):
            up = up.parent
        if up is None:
            return "unknown"
        n, kind = up.child_by_field_name("declarator"), up.child_by_field_name("type")
        if kind is not None and kind.type in ("decltype", "placeholder_type_specifier") and b"decltype" in kind.text:
            return "unknown"
        head = n
        while n is not None and n.type not in ("function_declarator", "abstract_function_declarator"):
            n = n.child_by_field_name("declarator") or next(iter(n.named_children), None)
        tail = next((c for c in n.children if c.type == "trailing_return_type"), None) if n is not None else None
        if tail is not None:
            return _reference(tail.text.split(b"&")[0]) if b"&" in tail.text else ""
        said = code.src[up.start_byte:n.start_byte] if n is not None and head.id != n.id else b""
        return _reference(said.split(b"&")[0]) if b"&" in said else ""

    def passed_as(self, code: _Code, args, arg, line: int) -> str:
        """How a call takes one argument: by the callee's own definition where clang saw it, else by every declaration of
        its name in reach."""
        fn = args.parent.child_by_field_name("function")
        name = _LAST_NAME.search(_txt(code.src, fn)).group(0)
        i = next(k for k, c in enumerate(c for c in args.named_children if c.type != "comment") if c.id == arg.id)
        edges, _ = self.look.on_line(code.path, line, name)
        if not name or not edges:
            return "unknown"
        found: set[str] = set()
        for key in {e.callee for e in edges}:
            for f in self.look.after.get(key, ()):
                kind = f.params[i].type if i < len(f.params) else ""
                found.add(_reference(kind.split("&")[0].encode()) if "&" in kind else "")
        if not found:
            for path in self.look.reach(code.path):
                if name in self.src.text(path):
                    found |= _takes_reference(self.look.code(path), name, i)
        return next(iter(found)) if len(found) == 1 else "unknown"

    def second_hop(self) -> None:
        for p, path, behaves in list(self.returned):
            several = self.look.several(p.node)
            if not several or sum(f.file == path for f in self.look.after[self.x.im.nodes[p.node].key]) == 1:
                self.calls(p.node, [], behaves, path if several else None, via=p)

    def uses(self, includers, read_text) -> None:
        """The lines naming a changed declaration, one place a line. A line a call place already covers is left to it."""
        decls = {declaration_key(self.x, t): t for t in self.x.c.dm.types}
        names: dict[str, dict[str, str]] = defaultdict(dict)       # header -> name -> what its uses are about
        for c in self.causes:
            if c.node in decls and c.node not in self.x.im.nodes:
                names[decls[c.node].file][decls[c.node].name.split("::")[-1]] = c.node
        called = {(p.at.path, p.at.line, self.x.label(p.about).split("::")[-1]) for p, _ in self.found if p.kind == "call"}
        spans = _Spans(self.x) if names else None
        for header, want in names.items():
            left = Counter({n: USES for n in want})
            for path in sorted(includers(header)) if includers is not None else ():
                if is_test_path(rel_path(self.x, path)) or path == header:
                    continue
                if not left.total():
                    break
                fc = self.x.texts.get(path)
                text = fc.after if fc is not None else (read_text(path) if read_text is not None else None) or ""
                here = {n for n in _NAME.findall(text) if left[n] > 0}
                for line, row in enumerate(self.look.code(path).rows, 1) if here else ():
                    for name in sorted(here & set(_NAME.findall(row))):
                        node = next((n for n in self.look.code(path).mentions(name, line)
                                     if _is_use(n, decls[want[name]], self.look.code(path), self.alike(decls[want[name]], path))
                                     ), None)
                        if node is None or left[name] <= 0 or (rel_path(self.x, path), line, name) in called:
                            continue
                        code = self.look.code(path)
                        if code.built(line) is False:
                            continue
                        holder = spans.holder(path, line)
                        label = self.x.label(holder) if holder else _function_name(node, code.src) or code.rel
                        self.add(path, holder, label, want[name], "use", code.expr(_call_of(node) or node) or code.line(line),
                                 "used", True)
                        left[name] -= 1

    def alike(self, t: TypeChange, path: str) -> bool:
        """Whether a plain mention of a declaration's last name in a file may mean another one: a second type of the name
        in another scope, or a second function of it, is seen in the file or in a header it includes. One that can't be
        found is passed over. C has one scope and no overloads."""
        name, kind = t.name.split("::")[-1], t.kind.split("_")[0]
        if kind == "macro" or path.endswith(".c"):
            return False
        reach = self.look.reach(path)
        own = {(tuple(t.name.split("::")[:-1]), "")}
        if kind == "type":
            return any(_declared(self.look.code(p), name, kind) - own for p in {t.file, *reach})
        return len(_declared(self.look.code(t.file), name, kind)) > 1 or any(
            _declared(self.look.code(p), name, kind) for p in reach if p != t.file)

    def numbered(self) -> list[Place]:
        order = sorted(range(len(self.found)), key=lambda i: (not self.found[i][1], self.found[i][0].at.path,
                                                              self.found[i][0].at.line, self.found[i][0].at.col))
        shapes: set[str] = set()
        first, rest = [], []
        for i in order:
            shape = self.found[i][0].shape
            (rest if shape in shapes else first).append(i)
            shapes.add(shape)
        for k, i in enumerate(first + rest, 1):
            self.found[i][0].id = f"L{k}"
        for i, p in self.via.items():
            self.found[i][0].via = p.id
        return [self.found[i][0] for i in first + rest]


def _its_own(node, name: str, src: bytes) -> bool:
    """Whether a local struct only ever holds what its function sets field by field: it isn't a parameter, a copy, nor
    assigned whole, and its address goes nowhere."""
    top = node
    while top.parent is not None and top.type != "function_definition":
        top = top.parent
    for n in _within(top, {"identifier"}):
        if _txt(src, n) != name:
            continue
        up = n.parent
        if up.type == "field_expression" and up.child_by_field_name("operator").type == "." and _call_of(up) is None:
            continue                                       # a method called on it may set anything
        if up.type == "init_declarator":
            value = up.child_by_field_name("value")
            if value is not None and value.type == "initializer_list" and value.id != n.id:
                continue
        elif up.type == "declaration":
            continue
        return False
    return True


def _bare(code: _Code, text: str) -> str:
    """A declaration's text, whitespace collapsed, without its file's comments: collapsed, a `//` one has no end."""
    for c in sorted({norm_ws(_txt(code.src, n)) for n in _within(code.tree.root_node, {"comment"})}, key=len, reverse=True):
        text = text.replace(c, " ")
    return norm_ws(text)


def _only_address(node, array: bool, shared: bool) -> bool:
    """Whether an expression naming a field only gives its place, not its value: `&p->errors`, `&p->sub.x`, or an array
    not indexed (unless passed to a function that can't write it, which then reads it)."""
    n, up, indexed = node, node.parent, False
    while up is not None and (up.type in ("parenthesized_expression", "subscript_expression") or (
            up.type == "field_expression" and up.child_by_field_name("operator").type == ".")):
        inner = up.child_by_field_name("argument")
        if inner is not None and inner.id != n.id:
            break
        indexed |= up.type == "subscript_expression"
        n, up = up, up.parent
    if up is not None and _address_of(n, up):
        return True
    return array and not indexed and (up is None or up.type != "argument_list" or shared)


@functools.lru_cache(maxsize=4096)
def _declared(code: _Code, name: str, kind: str) -> frozenset[tuple[tuple[str, ...], str]]:
    """The scopes a file declares a type of that last name in (an alias or a forward declaration too), or a function's
    scopes and parameters."""
    if name not in code.text:
        return frozenset()
    kinds = {"struct_specifier", "class_specifier", "union_specifier", "enum_specifier", "alias_declaration",
             "type_definition"} if kind == "type" else {"function_declarator"}
    out = set()
    for n in _within(code.tree.root_node, kinds):
        if kind != "type" or n.type == "type_definition":
            named = n.child_by_field_name("declarator")
        else:
            named = n.child_by_field_name("name")
        said = _txt(code.src, named).replace(" ", "").split("::") if named is not None else []
        if not said or said[-1] != name:
            continue
        if n.type.endswith("_specifier") and n.child_by_field_name("body") is None and n.parent.type not in (
                "translation_unit", "declaration_list", "field_declaration_list", "template_declaration") and not \
                n.parent.type.startswith("preproc"):
            continue                                       # `struct Cfg *c`: a use
        scope, up = said[:-1], n.parent
        while up is not None:
            if up.type in ("namespace_definition", "struct_specifier", "class_specifier", "union_specifier"):
                scope = [*_txt(code.src, up.child_by_field_name("name")).split("::"), *scope]
            up = up.parent
        out.add((tuple(scope), _txt(code.src, n.child_by_field_name("parameters")) if kind != "type" else ""))
    return frozenset(out)


def _reference(before: bytes) -> str:
    """What binding to a reference makes of a field, from the words before its `&`: a `const` one only lets it be read,
    any other gives its place away."""
    said = re.sub(rb"<[^<>]*>", b"", before).rsplit(b"*", 1)[-1]      # `const char *&` isn't const itself
    return "unknown" if re.search(rb"\bconst\b", said) else "address"


def _takes_reference(code: _Code, name: str, i: int) -> set[str]:
    """Whether the functions of that name a file declares take their argument `i` by reference, in `binding`'s words."""
    out = set()
    for n in _within(code.tree.root_node, {"function_declarator"}):
        if _LAST_NAME.search(_txt(code.src, n.child_by_field_name("declarator"))).group(0) != name:
            continue
        params = [c for c in n.child_by_field_name("parameters").named_children if c.type != "comment"]
        up = n.parent
        while up is not None and up.type != "template_declaration":
            up = up.parent
        if i < len(params) and "..." not in _txt(code.src, params[i]):
            said = params[i].text
            out.add(_reference(said.split(b"&")[0]) if b"&" in said else "" if up is None else "unknown")   # `T` may be one
    return out


def _reads_on(code: _Code, name: str, line: int) -> list:
    """The expressions on a line reading a field of that name: `u->errors`, or a method's own `errors`. What an
    assignment stores to is not read."""
    out = []
    for m in code.mentions(name, line):
        up = m.parent
        if m.type == "field_identifier" and up is not None and up.type == "field_expression":
            n = up
        elif m.type == "identifier":
            n = m
        else:
            continue
        top, over = n, n.parent
        while over is not None and (over.type in ("parenthesized_expression", "subscript_expression")
                                    or (over.type == "field_expression" and over.child_by_field_name("operator") is not None
                                        and over.child_by_field_name("operator").type == ".")):
            part = over.child_by_field_name("argument")
            if part is not None and part.id != top.id:
                break
            top, over = over, over.parent
        to = over.child_by_field_name("left" if over.type == "assignment_expression" else "argument") \
            if over is not None and over.type in ("assignment_expression", "update_expression") else None
        if (to is None or to.id != top.id) and _call_of(m) is None and not _unevaluated(n):
            out.append(n)
    return out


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


def _is_use(node, t: TypeChange, code: _Code, alike: bool) -> bool:
    """Whether a name's mention surely uses the changed declaration. A qualified one has to name its scope; an unqualified
    one is left out when a second declaration of the name is in sight (`alike`), or when its scope isn't named in the
    file. A function's name may also be a method's of another class, a field's or a local variable's: a method counts
    only where its class is named, the others don't."""
    if _declared_by(node) is not None:
        return False
    if t.kind.startswith("macro"):
        return True
    is_type = t.kind.startswith("type")
    if is_type and node.type not in _TYPE_NAMES or not is_type and node.type != "identifier":
        return False
    n, scope = node, []
    while n.parent is not None and n.parent.type == "qualified_identifier":
        part = n.parent.child_by_field_name("scope")
        if part is not None and part.id != n.id:
            scope.insert(0, _txt(code.src, part).replace(" ", ""))
        n = n.parent
    if scope:
        return f"::{t.name}".endswith("::" + "::".join([*scope, t.name.split("::")[-1]])) and (is_type or not alike)
    if alike:
        return False
    if "::" in t.name:
        return is_type and _word(t.name.split("::")[-2]).search(code.src) is not None
    return is_type or not _is_local(node, code.src)


def _is_local(node, src: bytes) -> bool:
    """Whether the function round a name declares a variable or parameter of that name."""
    fn = node.parent
    while fn is not None and fn.type != "function_definition":
        fn = fn.parent
    name = _txt(src, node)
    return fn is not None and any(_txt(src, n) == name and (d := _declared_by(n)) is not None and d.type != "function_declarator"
                                  for n in _within(fn, {"identifier"}))


def _function_name(node, src: bytes) -> str:
    """The name of the function round a node, in a file that wasn't parsed; "" outside functions."""
    up = node.parent
    while up is not None and up.type != "function_definition":
        up = up.parent
    fd = _find_function_declarator(up.child_by_field_name("declarator")) if up is not None else None
    return _txt(src, fd.child_by_field_name("declarator")) if fd is not None else ""


# ------------------------------------------------------------------ coverage
def complete(x: _Ctx, nid: str, src: Sources, files: Collection[str]) -> bool:
    """Whether every caller of a changed function is known, so that a text may say "nobody" or "every caller". `files`:
    every C and C++ file of the workspace, not only those a compile database names (a function that isn't static may be
    called or have its address taken in any). False whenever a caller can't be ruled out: one the symbol index knows from
    a file not parsed, or too many of them to list; a virtual, special or same-named function; a file clang didn't parse
    whole; any mention of the name in code that is neither its declaration nor a call listed here (its address, a macro's
    body, code this build leaves out); a macro that pastes names together; and an included file that isn't among `files`
    (a system header aside). A static function's callers are looked for in its file and those including it. A function
    this review leaves alone was never looked up in the index, and one whose key stands for several can't be told.
    Calls from tests count as known; `find_places` lists none."""
    n = x.im.nodes[nid]
    fn = x.fa.get(n.key) or x.fb.get(n.key)
    if nid not in x.changed or fn is None or fn.is_virtual or not _NAME.fullmatch(fn.name):
        return False
    scope = fn.qualname.split("::")
    if len(scope) > 1 and scope[-2] == fn.name:            # a constructor's calls aren't recorded
        return False
    look = _Look(x, src, files)
    if x.outside_callers(nid) or fn.name in x.im.capped or look.several(nid) or look.versions(nid)[2:] != (None, False):
        return False
    if any(m != nid and x.label(m).split("::")[-1] == fn.name for m in x.changed):    # the index is searched by name
        return False
    gone = {f.local for f in x.c.cs.files if f.action == "delete"}
    every = {*files, *(p for p in x.texts if is_source(p))} - gone
    if not files:
        return False
    held = _including(look, fn.file, every) if fn.is_static and not is_header(fn.file) else set(every)
    if held is None:
        return False
    known: dict[str, list[str]] = defaultdict(list)
    for f in every | held:
        known[posixpath.basename(f)].append(f)
    todo = sorted(held)
    while todo:                                            # a file it includes may name it too
        path = todo.pop()
        for inc in _includes(src.text(path)):
            found = _included(path, inc, known)
            if found is None:
                return False
            todo += [f for f in found if f not in held]
            held.update(found)
    parses = {fx.tu.file: fx.tu.confidence for fx in x.c.after}
    if any(parses.get(f) != "precise" and not (is_header(f) and f not in parses) for f in held):
        return False
    return all(_accounted(look, f, fn.name, n.key) for f in sorted(held))


def _including(look: _Look, path: str, files: Collection[str]) -> set[str] | None:
    """A file and those that include it, transitively: a static function is theirs too. None when a file includes
    something that can't be told or read, unless its name is a header's or a source's, which `files` would hold."""
    src, pool, into = look.src, list(files), defaultdict(set)      # into: base name -> the files including one of it
    listed = set(pool)
    for f in pool:                                         # grows
        for inc in _includes(src.text(f)):
            m = re.match(r"""["<]([^">]+)[">]""", inc)
            if m is None:
                return None
            name = m.group(1)
            into[posixpath.basename(name)].add((f, inc))
            if not is_header(name) and not is_source(name) and _SYSTEM.match(inc) is None:
                hits = look.included(f, inc)
                if not hits:
                    return None
                pool += [h for h in hits if h not in listed]
                listed.update(hits)
    out, todo = {path}, [path]
    while todo:
        target = todo.pop()
        base = posixpath.basename(target)
        for f, inc in into[base]:
            if f not in out and _included(f, inc, {base: [target]}):
                out.add(f)
                todo.append(f)
    return out


def _included(path: str, inc: str, known: dict[str, list[str]]) -> list[str] | None:
    """The workspace files an `#include` may name; [] for a system header, None for a file that isn't known."""
    m = re.match(r"""(["<])([^">]+)[">]""", inc)
    if m is None:                                          # a macro names it
        return None
    name = posixpath.normpath(m.group(2))
    beside = posixpath.normpath(posixpath.join(posixpath.dirname(path), name))
    tail = "/" + re.sub(r"^(\.\./)+", "", name)
    found = [f for f in known.get(posixpath.basename(name), ()) if f == beside or f.endswith(tail)]
    if found:
        return found
    return [] if m.group(1) == "<" and (is_header(name) or "." not in posixpath.basename(name)) else None


def _accounted(look: _Look, path: str, name: str, key: str) -> bool:
    """Whether each mention of a function's name in a file is its declaration or a parsed call to it, and no macro there
    can make the name out of pieces."""
    text = look.src.text(path)
    if not text:                                           # empty, or it couldn't be read
        return False
    if "##" in text and any(b"##" in _COMMENT_BYTES.sub(b"", n.text) for n in _within(
            look.code(path).tree.root_node, {"preproc_def", "preproc_function_def"})):
        return False
    if name not in text:
        return True
    code = look.code(path)
    if code.partial:
        return False
    for line, row in enumerate(code.rows, 1):
        if name not in row:
            continue
        calls = 0
        for m in code.mentions(name, line):
            of = _declared_by(m)
            if _call_of(m) is not None:
                calls += 1
            elif of is None or of.type != "function_declarator":
                return False
        if calls:
            edges, nodes = look.on_line(path, line, name)
            if len(nodes) != calls or any(e.callee != key or e.confidence != "precise" for e in edges):
                return False
    return True
