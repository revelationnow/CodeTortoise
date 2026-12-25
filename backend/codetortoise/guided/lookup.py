"""What the rules for causes, places and coverage look up in a review (spec 2026-12-24-guided-read §5.3): a function's
versions, definition and calls, and what decides whether an expression of it runs."""
from __future__ import annotations

import functools
import re
from collections import defaultdict
from collections.abc import Collection, Iterator
from contextlib import contextmanager

from codetortoise import linediff
from codetortoise.attribution import _definitions
from codetortoise.board import _Ctx
from codetortoise.cparse import _negate, _txt, is_header, norm_ws
from codetortoise.facts.model import CallEdge, FieldAccess, Function
from codetortoise.gates import _LOOPS, Branch, Sources, _case_branch, _cond_text, _if_branch, _integer, _Spans, _switch
from codetortoise.guided.macros import _Macros
from codetortoise.guided.source import _LAST_NAME, Expr, _call_of, _cast_to, _Code, _declared_by, _nested, _within
from codetortoise.reading import rel_path

_JUMPS = {"return_statement", "goto_statement", "break_statement", "continue_statement", "throw_statement",
          "co_return_statement"}
_NO_RETURN = re.compile(r"exit$|longjmp|abort|terminate|panic|fatal|noreturn|unreachable|^(die|throw|fail)", re.I)     # by name
# What runs whatever it holds, once it runs itself. Anything not here or in `_Look.conditions` may decide.
_PLAIN = {"compound_statement", "expression_statement", "declaration", "init_declarator", "assignment_expression",
          "update_expression", "parenthesized_expression", "unary_expression", "pointer_expression", "cast_expression",
          "comma_expression", "subscript_expression", "subscript_argument_list", "field_expression", "return_statement",
          "labeled_statement", "else_clause", "condition_clause", "init_statement", "initializer_list", "try_statement",
          "preproc_if", "preproc_ifdef", "preproc_else", "preproc_elif", "preproc_elifdef", "do_statement"}
_IN_TEST = re.compile(r"#\s*(if|elif|else|endif)")        # a condition some of whose words an `#if` may leave out


class _Look(_Macros):
    """A review's facts and files, each looked up once. Making one goes through every parsed file, so a read makes one and
    hands it to each rule; it only remembers, and no answer hangs on what was asked before."""

    def __init__(self, x: _Ctx, src: Sources, files: Collection[str] = ()):
        super().__init__(x, src, files)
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

    @contextmanager
    def passing(self) -> Iterator[None]:
        """The same as `Sources.passing`, for the files looked up inside too."""
        kept = [(cache, set(cache)) for cache in (self._code, self._def, self._leaves)]      # the last two hold nodes
        try:
            with self.src.passing():
                yield
        finally:
            for cache, held in kept:
                for key in cache.keys() - held:
                    del cache[key]

    @functools.cached_property
    def written(self) -> dict[tuple[str, str], list[FieldAccess]]:
        """Each side's plain field writes, by the key of the function making them."""
        out = defaultdict(list)
        for side, found in (("after", self.x.fields_after), ("before", self.x.fields_before)):
            for a in found:
                if a.mode == "write":
                    out[(side, a.fn)].append(a)
        return out

    @functools.cached_property
    def accesses(self) -> tuple[dict[str, list[FieldAccess]], dict[str, list[FieldAccess]]]:
        """Every field access after the change: by the field's node key, and by its bare name."""
        keys, names = defaultdict(list), defaultdict(list)
        for a in self.x.fields_after:
            keys[f"field:{a.field}"].append(a)
            names[a.field_name].append(a)
        return keys, names

    @functools.cached_property
    def spans(self) -> _Spans:
        return _Spans(self.x)

    def definition(self, fn: Function, side: str):
        """A function's definition in its file's tree; None when tree-sitter finds none on its lines."""
        at = (fn.file, fn.start_line, fn.end_line, side)
        if at not in self._def:
            found = [d for line, d in self.code(fn.file, side).definitions if fn.start_line <= line <= fn.end_line]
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
