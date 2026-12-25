"""Where a change comes from and the places it reaches (spec 2026-12-24-guided-read §5.3, §7): what a chapter's
connected code may point at. Rules only, no AI. A model picks from these lists, so whatever isn't known for certain is left out or
reads "unknown": a wrong fact here would be told to the reviewer as true.

An expression is text the file really holds. When the parsed fact can't be found as one expression on its line (a macro
expands to it, the parser reads the line another way), the whole line without its indentation stands in for it.

`Cause` here is not `reading.Cause` (a check's cause): import this module, not the name, where both are used."""
from __future__ import annotations

import bisect
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterator
from typing import Literal

from pydantic import BaseModel, Field

from codetortoise import linediff
from codetortoise.board import _Ctx, is_test_path
from codetortoise.cparse import _at, _find_function_declarator, _negate, _txt, is_header, is_source, norm_ws
from codetortoise.diffmap import TypeChange
from codetortoise.facts.model import CallEdge, FieldAccess, Function
from codetortoise.facts_prep import call_handling
from codetortoise.gates import Branch, Sources, _cond_value, _integer, _Spans, _switch, _word, trivial
from codetortoise.reading import Check, rel_path
from codetortoise.walks import call_args, never_meets, node_args

USES = 5                              # places kept for each changed declaration's name
_NAME = re.compile(r"[A-Za-z_]\w*")
_LINE_END = re.compile(r"\r\n|\r")
_NOT_CODE = {"comment", "string_literal", "string_content", "char_literal", "character", "escape_sequence",
             "system_lib_string", "raw_string_literal", "raw_string_content"}
_TYPE_NAMES = {"type_identifier", "namespace_identifier"}
_COMPARES = {"==", "!=", "<", ">", "<=", ">="}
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
    field: str | None = None          # the node id of the field it writes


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
    unreachable: list[str] = Field(default_factory=list)   # cause ids its literal arguments (hop 2: its `via`'s) rule out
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


class _Code:
    """One side of a file: its lines as `linediff.lines` numbers them, over a tree whose rows break at a newline only
    and whose columns count bytes."""

    def __init__(self, src: Sources, path: str, rel: str, side: str):
        self.rel = rel
        self.text = src.text(path, side)
        self.rows = linediff.lines(self.text)
        self.tree, self.src, self.starts = src.tree(path, side)
        self.raw = self.src.split(b"\n")
        self.memo: dict = {}                               # `gates._switch`'s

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


def _comparison(node):
    """The comparison an expression is one side of, and whether it is the right one."""
    n, up = node, node.parent
    while up is not None and up.type == "parenthesized_expression":
        n, up = up, up.parent
    if up is None or up.type != "binary_expression" or up.child_by_field_name("operator").type not in _COMPARES:
        return None, False
    return up, up.child_by_field_name("right").id == n.id


def _call_fate(x: _Ctx, e: CallEdge, node, src: bytes, text: str) -> tuple[str, bool]:
    """How a caller handles a call's result: clang's word where it has one (ignored, compared); returned and stored come
    from the syntax round the call, not from the words on its line. Where the two disagree, unknown."""
    if e.confidence == "heuristic":
        return "unknown", False
    fate, back = _fate(node, src) if node is not None else ("used", False)
    if e.compared and node is not None and _comparison(node)[1]:       # `64 < f()` compares f's result with >64
        def turn(v: str) -> str:
            op = v[:2] if v[:2] in _COMPARES else v[:1]
            return _MIRROR.get(op, op) + v[len(op):]
        e = e.model_copy(update={"compared": [turn(v) for v in e.compared],
                                 "compared_names": {turn(v): name for v, name in e.compared_names.items()}})
    word = call_handling(x, e, text)
    if word.startswith("compared"):
        return word, back
    if word == "ignored":
        return (word if node is None or fate == "ignored" else "unknown"), False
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
    def __init__(self, x: _Ctx, src: Sources):
        self.x, self.src = x, src
        self._code: dict[tuple[str, str], _Code] = {}
        self._calls: dict[tuple[str, int, str], list[CallEdge]] = defaultdict(list)
        self._sites: dict[str, set[tuple[str, int, str]]] = defaultdict(set)
        for e in x.calls_after:
            at = (e.file, e.line, e.callee_name.split("::")[-1])
            self._calls[at].append(e)
            self._sites[e.callee].add(at)

    def code(self, path: str, side: str = "after") -> _Code:
        if (path, side) not in self._code:
            self._code[(path, side)] = _Code(self.src, path, rel_path(self.x, path), side)
        return self._code[(path, side)]

    def definition(self, fn: Function, side: str):
        """A function's definition in its file's tree; None when tree-sitter finds none on its lines."""
        code = self.code(fn.file, side)
        found = [d for d in _within(code.tree.root_node, {"function_definition"})
                 if fn.start_line <= code.point(d.start_point)[0] <= fn.end_line]
        return min(found, key=lambda d: d.start_byte, default=None)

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

    def calls_to(self, key: str) -> Iterator[tuple[CallEdge, object, bool]]:
        """Each call to a function: the parsed call, its node (None: only its line is known), and whether it is the only
        call of that name on its line."""
        for path, line, name in sorted(self._sites.get(key, ())):
            edges, nodes = self.on_line(path, line, name)
            if nodes:
                yield from ((e, n, len(nodes) == 1) for e, n in zip(edges, nodes, strict=True) if e.callee == key)
                continue
            mine = [e for e in edges if e.callee == key]
            alike = all((e.result_used, e.compared) == (mine[0].result_used, mine[0].compared) for e in mine)
            yield mine[0] if alike else mine[0].model_copy(update={"confidence": "heuristic"}), None, False

    def conditions(self, nid: str, at: Expr) -> list[tuple[Branch, bool]]:
        """The conditions that must hold (True) or fail (False) for an expression of a function to run, outermost first.
        Left out: one a label in its block lets a goto pass, and a case another case falls into."""
        shape, code = self.src.shape(nid), self.code(self.x.fa[self.x.im.nodes[nid].key].file)
        node = code.node_of(at) if at.text else None
        if shape is None or node is None:
            return []
        out: list[tuple[Branch, bool]] = []
        child, up, case_open = node, node.parent, None
        while up is not None and up.type != "function_definition":
            if up.type in ("if_statement", "case_statement"):
                cond, cons = up.child_by_field_name("condition"), up.child_by_field_name("consequence")
                alt = up.child_by_field_name("alternative")
                skipped = case_open is not None or any(
                    lb.start_byte <= node.start_byte for lb in _within(child, {"labeled_statement"}))
                b, side = None, True
                if up.type == "case_statement":
                    b, case_open = self._case(shape, code, up), up
                elif cond is not None and child.id in {n.id for n in (cons, alt) if n is not None}:
                    b = next((b for b in shape.branches if b.kind != "case" and b.at == _cond_value(cond).start_byte), None)
                    side = cons is not None and child.id == cons.id
                if b is not None and not skipped:
                    out.append((b, side))
            elif up.type == "switch_statement":
                case_open = None
            child, up = up, up.parent
        return out[::-1]

    def _case(self, shape, code: _Code, case) -> Branch | None:
        sw = case.parent
        while sw is not None and sw.type not in ("switch_statement", "function_definition"):
            sw = sw.parent
        if sw is None or sw.type != "switch_statement":
            return None
        _, at, _, start = _switch(sw, code.src, code.ln, code.memo)
        i = at.get(case.id)
        if i is None or start[i] != i:                     # the case before it falls into it
            return None
        value = norm_ws(_txt(code.src, case.child_by_field_name("value")))
        subject = _cond_value(sw.child_by_field_name("condition")).start_byte
        return next((b for b in shape.branches if value and b.kind == "case" and b.at == subject
                     and b.line == code.ln(case.start_point) and b.test.endswith(f"== {value}")), None)


def _when(conditions: list[tuple[Branch, bool]]) -> str:
    tests = [b.test if side else _negate(b.test) for b, side in conditions]
    if len(tests) > 1:
        tests = [f"({t})" if re.search(r"\|\||[?,]|(?<![=!<>])=(?!=)", t) and not t.startswith("!(") else t for t in tests]
    return " && ".join(tests)


# ------------------------------------------------------------------ causes
def find_causes(x: _Ctx, src: Sources, nodes: list[str], decls: Collection[TypeChange]) -> list[Cause]:
    """What the changed functions `nodes` and declarations `decls` do that code elsewhere may notice, in their order: a
    value a function did not return before, a field write it adds (not to a shared sink), a changed signature, a removed
    function; a changed function with none of these, its first changed line. Then each changed or removed declaration."""
    look = _Look(x, src)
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
    x, n = look.x, look.x.im.nodes[nid]
    fa, fb = x.fa.get(n.key), x.fb.get(n.key)
    if fa is None:
        return _removed(look, nid, fb) if fb is not None and n.status == "removed" else []
    out: list[Cause] = []
    if fb is not None and fb.signature != fa.signature:
        out.append(Cause(id="", node=nid, kind="signature", at=_signature(look, fa, "after")))
    inner = _returns(look, nid, fb, fa) if fb is not None else []
    if fb is not None or n.status == "added":              # else its old version was read another way: nothing to compare
        inner += _writes(look, nid, fb, fa)
    out += sorted(inner, key=lambda c: (c.at.line, c.at.col))
    return out or [Cause(id="", node=nid, kind="body", at=look.code(fa.file).line(_first_change(look, fa)))]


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


def _first_change(look: _Look, fn: Function) -> int:
    """A changed function's first new or changed line that says something, else its first one, else where lines went."""
    src, fc = look.src, look.x.texts.get(fn.file)
    marked = [k for k in sorted(src.marks(fn.file)) if fn.start_line <= k <= fn.end_line]
    said = next((k for k in marked if not trivial(src.line(fn.file, k))), None)
    if said or marked:
        return said or marked[0]
    spans = linediff.edits(fc.before, fc.after, "after") if fc is not None else ()
    return next((max(a, fn.start_line) for a, b in spans if a <= fn.end_line and b >= fn.start_line), fn.start_line)


def _inner(look: _Look, nid: str, kind: str, at: Expr, field: str | None = None) -> Cause:
    return Cause(id="", node=nid, kind=kind, at=at, when=_when(look.conditions(nid, at)), field=field)


def _returns(look: _Look, nid: str, fb: Function, fa: Function) -> list[Cause]:
    """Each `return` of a value clang saw the function return only after the change. One whose words the function had
    before is no news (its old parse may have missed the value), nor is a lambda's own return."""
    code, d = look.code(fa.file), look.definition(fa, "after")
    before = look.src.shape(nid, "before")
    had = {v for _, v in before.returns} if before is not None else set()
    rets = [(r, code.point(r.start_point)[0]) for r in _within(d, {"return_statement"})] if d is not None else []

    def value(r):
        return next((c for c in r.named_children if c.type != "comment"), None)
    out: dict[tuple, Cause] = {}
    for v in fa.returns:
        line = fa.return_lines.get(v)
        if v in fb.returns or line is None:
            continue
        here = [r for r, k in rets if k == line]
        if any(_nested(r, d) for r in here):
            continue
        if len(here) > 1:                                  # `if (a) return 1; return 2;`: the one spelling this value
            here = [r for r in here if (n := _integer(_txt(code.src, value(r)))) is not None and str(n[0]) == v]
        if len(here) != 1:
            ats = [code.line(line)] if line in look.src.marks(fa.file) else []
        else:
            words = norm_ws(_txt(code.src, value(here[0])))
            same = [r for r, _ in rets if norm_ws(_txt(code.src, value(r))) == words and not _nested(r, d)]
            ats = [code.expr(r, value(r)) or code.line(line) for r in same] if words not in had else []
        for at in ats:
            out.setdefault((at.line, at.col), _inner(look, nid, "returns", at))
    return list(out.values())


def _target(node, src: bytes) -> str:
    """The name of what an assignment stores to: the field in `u->cells[i]`, the variable in `*err`."""
    while node is not None:
        if node.type == "field_expression":
            return _txt(src, node.child_by_field_name("field"))
        if node.type in ("identifier", "field_identifier"):
            return _txt(src, node)
        inner = node.child_by_field_name("argument") or node.child_by_field_name("value")
        node = inner if inner is not None else next(iter(node.named_children), None)
    return ""


def _writes(look: _Look, nid: str, fb: Function | None, fa: Function) -> list[Cause]:
    """The field writes the change adds to a function: on its new and changed lines, one it did not already make there
    or on the line moved or replaced. Left out: shared sinks, a local object's fields, a call that may write through its
    argument, and a write whose field is a guess (`_sure`)."""
    x, code, d = look.x, look.code(fa.file), look.definition(fa, "after")
    marks = look.src.marks(fa.file)
    mine = {(a.line, a.field): a for a in x.fields_after
            if a.fn == fa.usr and a.mode == "write" and a.root_kind != "local" and a.file == fa.file}
    old_rows = look.code(fb.file, "before").rows if fb is not None else []
    old = {(a.line, a.field) for a in x.fields_before if fb is not None and a.fn == fb.usr and a.mode == "write"}
    had: dict[str, Counter[str]] = defaultdict(Counter)
    for line, f in old:
        had[f][norm_ws(old_rows[line - 1]) if line <= len(old_rows) else ""] += 1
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
        if field is None or field in x.im.sinks:
            continue
        node, named, nested = _write_node(code, d, a)
        if nested or not (named or _sure(a, mine.values())):
            continue
        out.append(_inner(look, nid, "writes", (code.expr(node) if node is not None else None) or code.line(line), field))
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
        name = _target(to, code.src)
        if name == a.field_name or name in a.via:
            found.append((n, name == a.field_name))
    if len(found) != 1:
        return None, False, any(_nested(n, d) for n, _ in found)
    return found[0][0], found[0][1], _nested(found[0][0], d)


def _sure(a: FieldAccess, others: Collection[FieldAccess]) -> bool:
    """Whether a write through a pointer or reference surely lands on this field: the same variable doesn't lead to
    another field too (which one it points to when the line runs isn't worked out)."""
    return a.confidence == "precise" and not any(
        o.line == a.line and o.field != a.field and set(o.via) & set(a.via) for o in others)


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
    marks = look.src.marks(t.file)
    line = next((k for k in range(first, last + 1) if k in marks and not trivial(look.src.line(t.file, k))), first)
    return [Cause(id="", node=key, kind="declaration", at=code.line(line))]


# ------------------------------------------------------------------ places
def find_places(x: _Ctx, src: Sources, causes: list[Cause], checks: list[Check],
                includers: Callable[[str], Collection[str]] | None,
                read_text: Callable[[str], str | None] | None) -> list[Place]:
    """The code outside the tests that uses what the causes change: calls to the functions, reads of the fields newly
    written (elsewhere than in the one function writing them), uses of the declarations in files including their header
    (USES a name); and, where such a value is in a `return`, the calls that receive it (hop 2; there is no hop 3). Only
    parsed code gives calls and reads: callers known from the symbol index alone make `complete` false instead. `checks`
    are the open checks the reader may see. Order: one of each shape first, changed behaviour before a changed body,
    then path and line."""
    f = _Finder(x, src, causes, checks)
    f.first_hop()
    f.uses(includers, read_text)
    f.second_hop()
    return f.numbered()


class _Finder:
    def __init__(self, x: _Ctx, src: Sources, causes: list[Cause], checks: list[Check]):
        self.x, self.src, self.causes, self.look = x, src, causes, _Look(x, src)
        self.checks: dict[str | None, list[Check]] = defaultdict(list)
        for k in checks:
            self.checks[k.node].append(k)
        self.found: list[tuple[Place, bool]] = []          # with whether a cause of it changes behaviour, not only a body
        self.via: dict[int, Place] = {}                    # hop 2: the index in `found` -> the place before it
        self.returned: list[tuple[Place, bool]] = []       # those whose value is in their function's `return`
        self.seen: set[tuple] = set()

    def add(self, node: str | None, label: str, about: str, kind: str, at: Expr, handling: str, behaves: bool,
            via: Place | None = None, **kw) -> Place | None:
        where = (at.path, at.line, at.col, at.end_line, at.end_col, about if kind != "call" else "")
        if where in self.seen:
            return None
        self.seen.add(where)
        ruled = kw.get("unreachable", [])
        p = Place(id="", node=node, label=label, about=about, kind=kind, at=at, changed=node in self.x.changed,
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
                self.calls(nid, mine, any(c.kind != "body" for c in mine))
        for field, who in writers.items():
            self.reads(field, who)

    def calls(self, nid: str, causes: list[Cause], behaves: bool, via: Place | None = None) -> None:
        for e, node, alone in self.look.calls_to(self.x.im.nodes[nid].key):
            caller = self.x.id_of.get(e.caller)
            if caller is None or self.x.is_test_path(caller):
                continue
            code = self.look.code(e.file)
            exact = code.expr(node) if node is not None else None
            fate, back = _call_fate(self.x, e, node, code.src, self.src.line(e.file, e.line))
            args = node_args(code.src, node) if exact is not None else []
            p = self.add(caller, self.x.label(caller), nid, "call", exact or code.line(e.line), fate, behaves, via, args=args,
                         unreachable=via.unreachable if via is not None else self.ruled_out(nid, causes, e, args, alone),
                         checks=[k.key for k in self.checks[caller] if k.related == nid and k.line == e.line
                                 and k.path == code.rel])
            if p is not None and back and via is None:
                self.returned.append((p, behaves))

    def ruled_out(self, nid: str, causes: list[Cause], e: CallEdge, args: list[str], alone: bool) -> list[str]:
        """The causes under a condition this call's literal arguments never meet. The rule reads the arguments from the
        call's line, so the call has to be the only one of its name there and read the same."""
        if e.confidence == "heuristic" or not alone or call_args(self.src, e.file, e.line, self.x.label(nid)) != args:
            return []
        return [c.id for c in causes if c.kind in ("returns", "writes") and c.when and
                any(never_meets(self.src, self.x, nid, b, e, side) for b, side in self.look.conditions(nid, c.at))]

    def reads(self, field: str, writers: set[str]) -> None:
        x = self.x
        key, name = x.im.nodes[field].key, x.label(field)
        mine = [a for a in x.fields_after if f"field:{a.field}" == key and a.mode == "read" and a.confidence != "heuristic"]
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
                if f"field:{a.field}" != key or reader is None or x.is_test_path(reader) or writers == {reader}:
                    continue
                fate, back = _read_fate(node, code.src) if node is not None else ("unknown", False)
                p = self.add(reader, x.label(reader), field, "reads",
                             (code.expr(node) if node is not None else None) or code.line(line), fate, True,
                             checks=[c.key for c in self.checks[reader] if c.related in writers and c.kind == "reader"
                                     and c.field == name])
                if p is not None and back:
                    self.returned.append((p, True))

    def second_hop(self) -> None:
        for p, behaves in list(self.returned):
            self.calls(p.node, [], behaves, via=p)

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
                                     if _is_use(n, decls[want[name]], self.look.code(path).src)), None)
                        if node is None or left[name] <= 0 or (rel_path(self.x, path), line, name) in called:
                            continue
                        code = self.look.code(path)
                        holder = spans.holder(path, line)
                        label = self.x.label(holder) if holder else _function_name(node, code.src) or code.rel
                        self.add(holder, label, want[name], "use", code.expr(_call_of(node) or node) or code.line(line),
                                 "used", True)
                        left[name] -= 1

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
        if (to is None or to.id != top.id) and (_call_of(m) is None):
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


def _is_use(node, t: TypeChange, src: bytes) -> bool:
    """Whether a name's mention surely uses the changed declaration. A function's name may also be a method's of another
    class, a field's or a local variable's: a method counts only where its class is named, the others don't."""
    if _declared_by(node) is not None:
        return False
    if t.kind.startswith("type"):
        return node.type in _TYPE_NAMES
    if t.kind.startswith("macro"):
        return True
    if "::" in t.name:
        up = node.parent
        return up is not None and up.type == "qualified_identifier" and \
            f"::{t.name}".endswith("::" + _txt(src, up).replace(" ", ""))
    return node.type == "identifier" and not _is_local(node, src)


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
    whole; and any mention of the name in code that is neither its declaration nor a call listed here (its address, a
    macro's body, code this build leaves out). A function this review leaves alone was never looked up in the index."""
    n = x.im.nodes[nid]
    fn = x.fa.get(n.key) or x.fb.get(n.key)
    if nid not in x.changed or fn is None or fn.is_virtual or not _NAME.fullmatch(fn.name):
        return False
    scope = fn.qualname.split("::")
    if len(scope) > 1 and scope[-2] == fn.name:            # a constructor's calls aren't recorded
        return False
    if x.outside_callers(nid) or fn.name in x.im.capped:
        return False
    if any(m != nid and x.label(m).split("::")[-1] == fn.name for m in x.changed):    # the index is searched by name
        return False
    gone = {f.local for f in x.c.cs.files if f.action == "delete"}
    if fn.is_static and not is_header(fn.file):
        held = {fn.file}
    elif files:
        held = {*files, *(p for p in x.texts if is_source(p))}
    else:
        return False
    held -= gone
    parses = {fx.tu.file: fx.tu.confidence for fx in x.c.after}
    if any(parses.get(f) != "precise" and not (is_header(f) and f not in parses) for f in held):
        return False
    look = _Look(x, src)
    return all(_accounted(look, f, fn.name, n.key) for f in sorted(held))


def _accounted(look: _Look, path: str, name: str, key: str) -> bool:
    """Whether each mention of a function's name in a file is its declaration or a parsed call to it."""
    text = look.src.text(path)
    if not text:                                           # empty, or it couldn't be read
        return False
    if name not in text:
        return True
    code = look.code(path)
    if code.src != text.encode("utf-8", "replace"):        # parsed with some `#if` branches left out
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
