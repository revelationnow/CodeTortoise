"""The conditions a change adds, and which of its changed lines still run when one is false (spec 2026-11-02 §7).

Rules only. A tree-sitter walk of each changed function, after and before, finds its ifs, else-ifs, cases, loops and
returns; `line_marks` finds its new and changed lines. `Sources` reads, parses and diffs each file once, for the
conditions here and the walk-throughs (walks.py) alike. Lines are numbered as clang numbers them (`linediff.lines`)."""
from __future__ import annotations

import bisect
import difflib
import itertools
import operator
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from codetortoise import linediff
from codetortoise.board import is_test_path
from codetortoise.cparse import (
    _at,
    _collect,
    _declared,
    _find_function_declarator,
    _line_starts,
    _parser_for,
    _tangled,
    _txt,
    flatten_preproc,
    norm_ws,
)
from codetortoise.design import Gate, GatedLine
from codetortoise.design_context import same_test
from codetortoise.reading import rel_path

MAX_GATES = 20            # conditions kept per review (§14)
MAX_LINES = 200           # lines the strongest condition lists
SIMILAR = 0.6             # an added line this like one its block replaced is "changed", not "new"
PAIRS = 400               # a replaced block bigger than this (old lines × new lines) is all "changed", unpaired
SKIP = {"mechanical", "tests"}  # stories with no condition (M1) and no walk-through (R18)
_TRIVIAL = re.compile(r"[{}();,\s]*")
_GOES_ON = re.compile(r"\*(\s|$)")              # a block comment's next line: "* more" ("*err += 1;" is code)
_BLOCK = re.compile(r"/\*.*?\*/")
_LOOPS = {"for_statement", "while_statement", "do_statement", "for_range_loop"}
_EXITS = {"return_statement", "goto_statement", "break_statement", "continue_statement"}
_PLAIN = {"compound_statement", "labeled_statement", "preproc_if", "preproc_ifdef", "preproc_else", "preproc_elif",
          "preproc_elifdef"}                               # statements a return passes through and still ends the function
# What may stand round a test that runs once, where it is written: the test's own expression, blocks, ifs, switches,
# labels and preprocessor arms. A macro's `NAME(a) { … }` parses as a function_definition, so it isn't one.
_ONCE = {"binary_expression", "unary_expression", "parenthesized_expression", "condition_clause", "compound_statement",
         "if_statement", "else_clause", "switch_statement", "case_statement", "labeled_statement", "attributed_statement",
         "preproc_if", "preproc_ifdef", "preproc_else", "preproc_elif", "preproc_elifdef"}
_INDEXED = ("call_expression", "field_expression", "function_definition")


def trivial(text: str) -> bool:
    """A line that says nothing alone: braces and punctuation, a blank, a comment. Code after a comment is code:
    `/* why */ x = 1;`, `*/ x();`."""
    t = text.strip()
    if t.startswith("*/"):                    # the end of a block comment begun on an earlier line
        t = t[2:]
    elif _GOES_ON.match(t):
        return True
    t = _BLOCK.sub(" ", t).split("//", 1)[0].split("/*", 1)[0]
    return bool(_TRIVIAL.fullmatch(t.strip()))


_COMPARE = re.compile(r"([^<>=!]+)(<=|>=|==|!=|<|>)([^<>=!]+)")
_INTEGER = re.compile(r"([+-]?)\s*(0[xX][0-9a-fA-F]+|0|[1-9][0-9]*)([uUlL]*)")
_OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "==": operator.eq, "!=": operator.ne}


def _integer(text: str) -> tuple[int, bool] | None:
    """A decimal or hex integer literal's value and whether it is unsigned; None for any other expression."""
    m = _INTEGER.fullmatch(text.strip())
    if m is None:
        return None
    n = int(m.group(2), 0)
    return -n if m.group(1) == "-" else n, "u" in m.group(3).lower()


def compared(test: str, params: list[str]) -> tuple[str, str] | None:
    """The parameter and the integer literal a test compares, when it is one plain comparison of the two."""
    m = _COMPARE.fullmatch(test.strip())
    if m is None:
        return None
    left, right = m.group(1).strip(), m.group(3).strip()
    name, other = (left, right) if left in params else (right, left)
    return (name, other) if name in params and _integer(other) is not None else None


def literal_side(test: str, params: list[str], args: list[str]) -> bool | None:
    """Which way a condition goes when a call's literal arguments decide it: a plain comparison (`compared`) whose
    parameter the call gives an integer literal. None when they don't say."""
    said = compared(test, params)
    if said is None or params.index(said[0]) >= len(args):
        return None
    name = said[0]
    arg = args[params.index(name)]
    m = _COMPARE.fullmatch(test.strip())
    a, b = (_integer(arg if side.strip() == name else side) for side in (m.group(1), m.group(3)))
    if a is None or b is None or (min(a[0], b[0]) < 0 and (a[1] or b[1])):    # C compares a negative one as unsigned
        return None
    return _OPS[m.group(2)](a[0], b[0])


_READS = {"+", "-", "*", "/", "%", "<<", "&", "|", "^", "==", "!=", "<", ">", "<=", ">=", "&&", "||"}
_WIDE = 0x7FFFFFFF        # no literal above it decides: an unsuffixed hex one may already be unsigned
# What each integer type surely holds, whatever the compiler: (least, most). A type of unknown sign, or one a negative
# literal is no use in, starts at 0. Any type not here (a typedef, an enum, bool, a class) decides nothing.
_HOLDS = {
    **dict.fromkeys(("int", "short", "int16_t"), (-0x7FFF, 0x7FFF)),
    **dict.fromkeys(("long", "long long", "int32_t", "int64_t"), (-_WIDE, _WIDE)),
    **dict.fromkeys(("char", "char signed", "int8_t"), (0, 0x7F)),
    **dict.fromkeys(("char unsigned", "uint8_t"), (0, 0xFF)),
    **dict.fromkeys(("unsigned", "short unsigned", "uint16_t", "size_t"), (0, 0xFFFF)),
    **dict.fromkeys(("long unsigned", "long long unsigned", "uint32_t", "uint64_t"), (0, _WIDE)),
}


def _type_key(declared: str) -> str:
    """A declared type as `_HOLDS` has it: no qualifiers or `std::`, its words sorted, an `int` or `signed` that adds
    nothing left out."""
    words = [w.removeprefix("std::") for w in declared.split() if w not in ("const", "volatile", "register")]
    if "char" not in words:
        words = [w for w in words if w != "signed"] or (["int"] if words else [])
    if len(words) > 1:
        words = [w for w in words if w != "int"]
    return " ".join(sorted(words))


def keeps(declared: str, literal: str) -> bool:
    """Whether a parameter of this declared type surely holds an integer literal's own value."""
    n, held = _integer(literal), _HOLDS.get(_type_key(declared))
    return n is not None and held is not None and held[0] <= n[0] <= held[1]


def line_marks(before: str, after: str) -> dict[int, str]:
    """The after side's added lines (1-based), each "new" or "changed": changed when it is at least SIMILAR to a line
    its block replaced (R12). A line whose text, whitespace folded, is one its block removed is a whitespace edit."""
    a, b = linediff.lines(before), linediff.lines(after)
    out: dict[int, str] = {}
    for tag, i1, i2, j1, j2 in linediff.opcodes(before, after):
        if tag not in ("insert", "replace"):
            continue
        old = [norm_ws(t) for t in a[i1:i2]]
        same, big = set(old), len(old) * (j2 - j1) > PAIRS
        for j in range(j1, j2):
            t = norm_ws(b[j])
            if t in same:
                continue
            like = big or any(difflib.SequenceMatcher(None, o, t, autojunk=False).ratio() >= SIMILAR for o in old)
            out[j + 1] = "changed" if old and like else "new"
    return out


@dataclass
class Loop:
    text: str                         # its header as written: "for (i = 0; i < len; i++)"
    first: int
    last: int


@dataclass
class Branch:
    """One if, else if or case of a function and what it guards."""
    node: str                         # the function's node id
    path: str                         # its file (canonical)
    line: int                         # the test's line
    test: str                         # the test, whitespace folded
    first: int                        # the guarded block's first and last line
    last: int
    body: set[int]                    # the lines its statements take up
    own: set[int]                     # the test's lines and the block's braces, statements left out
    returns: list[int] = field(default_factory=list)      # return lines in the body
    test_lines: set[int] = field(default_factory=set)     # the lines its test takes up
    ends: list[int] = field(default_factory=list)         # the block's own return, when it always returns
    skips: tuple[int, int] | None = None                  # the lines after the block its own return or jump skips
    exit: tuple[str, int, object] | None = None           # that statement: its kind, line, and where it goes (a
                                                          # break's or continue's construct end, a goto's label)
    chain: tuple[int, int] | None = None                  # the lines its true side settles besides its own block: its
                                                          # whole if … else if … else, or its switch up to its own end
                                                          # (the cases after it run when it falls through)
    tried: set[int] = field(default_factory=set)          # of those, the ones that still run: the tests before it
    shut: list[tuple[int, int]] = field(default_factory=list)  # the other arms of the ifs and the other cases of
                                                          # the switches round it, as line ranges: they run on neither side
    kind: str = "if"                  # if | else if | case; as a gate also changed (its test) or return (a new one)
    at: int = 0                       # where the value it tests starts (a case's: its switch's), in `Sources.tree`'s bytes
    strength: int = 0                 # new or changed lines it guards
    id: str = ""


@dataclass
class FnShape:
    node: str
    path: str
    first: int
    last: int
    branches: list[Branch]
    loops: list[Loop]
    returns: list[tuple[int, str]]    # (line, the returned expression as written; "" for a bare return)
    ends: list[int] = field(default_factory=list)          # returns at its top level: one that runs ends it


def _cond_value(cond):
    """An if's or switch's test: inside its parentheses (C) or its condition_clause's value (C++), past an initializer."""
    inner = cond
    if cond.type == "condition_clause":
        inner = cond.child_by_field_name("value") or next((c for c in cond.named_children if c.type != "comment"), None)
    elif cond.type == "parenthesized_expression":
        inner = next((c for c in cond.named_children if c.type != "comment"), None)
    return inner if inner is not None else cond


def _cond_text(src: bytes, cond) -> str:
    return norm_ws(_txt(src, _cond_value(cond))) if cond is not None else ""


def _stmts(node) -> list:
    if node is None:
        return []
    if node.type == "compound_statement":
        return [c for c in node.named_children if c.type != "comment"]
    return [node]


def _span(ln, nodes) -> set[int]:
    out: set[int] = set()
    for n in nodes:
        out.update(range(ln(n.start_point), ln(n.end_point) + 1))
    return out


def _exit(stmts: list, src: bytes, ln) -> tuple[str, int, object] | None:
    """A block's first statement that always leaves it: a return, a goto (to its label), a break (to the end of its loop
    or switch) or a continue (to the end of its loop)."""
    for st in stmts:
        if st.type not in _EXITS:
            continue
        kind = st.type.removesuffix("_statement")
        if kind == "goto":
            label = st.child_by_field_name("label")
            return kind, ln(st.start_point), _txt(src, label) if label is not None else None
        if kind in ("break", "continue"):
            up = st.parent
            while up is not None and up.type not in _LOOPS and not (kind == "break" and up.type == "switch_statement"):
                up = up.parent
            return kind, ln(st.start_point), ln(up.end_point) if up is not None else None
        return kind, ln(st.start_point), None
    return None


def _leaves(node) -> tuple[bool, bool]:
    """Where a return statement sits: whether it returns from a lambda (not from the function), and whether it is at
    the function's top level, where it always ends the function when reached."""
    up, top = node.parent, True
    while up is not None and up.type != "function_definition":
        if up.type == "lambda_expression":
            return True, False
        top = top and up.type in _PLAIN
        up = up.parent
    return False, top and up is not None


def _case_stmts(case) -> list:
    """A case's statements, a block round them (`case 1: { … }`) opened."""
    value = case.child_by_field_name("value")
    stmts = [c for c in case.named_children if (value is None or c.id != value.id) and c.type != "comment"]
    return _stmts(stmts[0]) if len(stmts) == 1 and stmts[0].type == "compound_statement" else stmts


def _cases(sw) -> list:
    """A switch's own cases in order, an #ifdef round some of them or not; a switch inside a case keeps its own."""
    body = sw.child_by_field_name("body")
    out, stack = [], [body] if body is not None else []
    while stack:
        n = stack.pop()
        for c in n.named_children:
            if c.type == "case_statement":
                out.append(c)
            elif c.type.startswith("preproc_"):
                stack.append(c)
    return sorted(out, key=lambda c: c.start_byte)


def _labels(fn, src: bytes, ln, memo: dict) -> dict[str, int]:
    """A function's goto labels and their lines, found once a shape (`memo`)."""
    key = ("labels", fn.id)
    if key not in memo:
        out: dict[str, int] = {}
        stack = [fn]
        while stack:
            n = stack.pop()
            if n.type == "labeled_statement" and (label := n.child_by_field_name("label")) is not None:
                out.setdefault(_txt(src, label), ln(n.start_point))
            stack.extend(n.children)
        memo[key] = out
    return memo[key]


def _switch(sw, src: bytes, ln, memo: dict) -> tuple[list, dict[int, int], list, list[int]]:
    """A switch's cases in order, where each one sits among them, how each leaves (`_exit`), and for each the first case
    of the run that falls into it; worked out once a shape (`memo`), not once a condition."""
    key = ("switch", sw.id)
    if key not in memo:
        cases = _cases(sw)
        exits = [_exit(_case_stmts(c), src, ln) for c in cases]
        start, s = [], 0
        for k, leave in enumerate(exits):
            start.append(s)                                # the cases from s on fall into case k
            if leave is not None:
                s = k + 1
        memo[key] = cases, {c.id: k for k, c in enumerate(cases)}, exits, start
    return memo[key]


def _skipped(leave: tuple[str, int, object], after: int, last: int, labels: dict[str, int]) -> tuple[int, int] | None:
    """The lines after line `after` that leaving by `leave` (an `_exit`) skips: to the function's end (`last`) for a
    return, to the label for a goto (to the end when the label is not after), to the end of the loop or switch for a
    break or continue."""
    kind, _, to = leave
    if kind == "return":
        end = last
    elif kind == "goto":
        at = labels.get(to) if isinstance(to, str) else None
        end = at - 1 if at is not None and at > after else last
    else:
        end = to if isinstance(to, int) else None
    return (after + 1, end) if end is not None and end > after else None


def _other_cases(case, src: bytes, ln, fn, memo: dict) -> list[tuple[int, int]]:
    """For a condition inside `case`, the line ranges of its switch it never reaches: the cases before it, which the
    switch jumps over — but for those that fall into it (no break, return, goto or continue) — and, when the case always
    leaves, what its leaving skips: the cases after it for a break, the rest of the function for a return. A goto back
    to a label before it skips nothing: the code from the label on may run again, so of the cases before, only the lines
    before the label are shut (round 3 final review M1)."""
    sw = case.parent                                       # its switch: the nearest round it (an #ifdef may sit between)
    while sw is not None and sw.type not in ("switch_statement", "function_definition"):
        sw = sw.parent
    if sw is None or sw.type != "switch_statement":
        return []
    cases, at, exits, start = _switch(sw, src, ln, memo)
    i = at.get(case.id)
    if i is None:
        return []
    out = []
    path = ln(cases[start[i]].start_point)                 # the first line on a path to this case
    if start[i] > 0:
        lo, hi = ln(cases[0].start_point), min(ln(cases[start[i] - 1].end_point), path - 1)
        if lo <= hi:
            out.append((lo, hi))
    leave = exits[i]
    if leave is not None:
        after, last = ln(case.end_point), ln((fn if fn is not None else sw).end_point)
        labels = _labels(fn, src, ln, memo) if leave[0] == "goto" and fn is not None else {}
        at = labels.get(leave[2]) if leave[0] == "goto" and isinstance(leave[2], str) else None
        if leave[0] == "goto" and (at is None or at <= after):   # back, or to a label not found: it skips nothing
            return [(lo, min(hi, at - 1)) for lo, hi in out if lo < at] if at is not None else out
        gone = _skipped(leave, after, last, labels)
        if gone is not None:
            out.append(gone)
    return out


def _shut(node, src: bytes, ln, memo: dict) -> list[tuple[int, int]]:
    """The line ranges that run on neither side of the condition at `node`, up to its function: the other arm of each
    if round it, and the cases of each switch round it that it never reaches (`_other_cases`). Inside an if's block,
    its else (an else-if chain and all, from the `} else if (…) {` line its closing brace shares) doesn't run; inside
    its else, its block doesn't. A line the if's test or the path's statements share is left out: it reads as run. A
    range, not a set of lines, so a condition in a big construct costs no more than one in a small one (round 3 final
    review I1); lines between statements, which hold none, may fall in it."""
    out: list[tuple[int, int]] = []
    fn = node.parent
    while fn is not None and fn.type not in ("function_definition", "lambda_expression"):
        fn = fn.parent
    child, up = node, node.parent
    while up is not None and up.type not in ("function_definition", "lambda_expression"):
        cons, alt = up.child_by_field_name("consequence"), up.child_by_field_name("alternative")
        if up.type == "if_statement" and cons is not None and alt is not None:
            cond = up.child_by_field_name("condition")
            test = ln((cond if cond is not None else up).end_point)          # the test's last line
            stmts = _stmts(cons)
            first, last = ln(alt.start_point), ln(alt.end_point)
            span = None
            if child.id == cons.id:                        # the else, but for a first line the path's block shares
                shared = max([test, *(ln(s.end_point) for s in stmts[-1:])]) >= first
                span = (first + 1 if shared else first, last)
            elif child.id == alt.id and stmts:             # the block's statements, but for lines the test or else share
                span = (max(ln(stmts[0].start_point), test + 1), min(ln(stmts[-1].end_point), first - 1))
            if span is not None and span[0] <= span[1]:
                out.append(span)
        elif up.type == "case_statement":
            out += _other_cases(up, src, ln, fn, memo)
        child, up = up, up.parent
    return out


def _if_branch(node, src: bytes, ln, nid: str, path: str, memo: dict) -> Branch | None:
    cond, cons = node.child_by_field_name("condition"), node.child_by_field_name("consequence")
    if cond is None or cons is None:
        return None
    body = _span(ln, _stmts(cons))
    own = (set(range(ln(node.start_point), ln(cond.end_point) + 1)) | {ln(cons.start_point), ln(cons.end_point)}) - body
    head, tried = node, set()
    while head.parent is not None and head.parent.type == "else_clause" and head.parent.parent is not None:
        head = head.parent.parent                          # the arm before: its test runs (and fails) first
        test = head.child_by_field_name("condition")
        tried |= set(range(ln(head.start_point), ln(test.end_point if test is not None else head.start_point) + 1))
    kind = "else if" if head is not node else "if"
    return Branch(nid, path, ln(node.start_point), _cond_text(src, cond), ln(cons.start_point), ln(cons.end_point),
                  body, own, kind=kind, test_lines=set(range(ln(node.start_point), ln(cond.end_point) + 1)),
                  exit=_exit(_stmts(cons), src, ln), chain=(ln(head.start_point), ln(head.end_point)), tried=tried,
                  shut=_shut(node, src, ln, memo), at=_cond_value(cond).start_byte)


def _case_branch(node, src: bytes, ln, nid: str, path: str, memo: dict) -> Branch | None:
    value = node.child_by_field_name("value")
    if value is None:                                      # default: no condition of its own
        return None
    sw = node.parent                                       # its switch: the nearest round it (an #ifdef may sit between)
    while sw is not None and sw.type not in ("switch_statement", "function_definition"):
        sw = sw.parent
    test = sw.child_by_field_name("condition") if sw is not None and sw.type == "switch_statement" else None
    subject = _cond_text(src, test)
    v = norm_ws(_txt(src, value))
    stmts = [c for c in node.named_children if c.id != value.id and c.type != "comment"]
    body = _span(ln, stmts)
    line = ln(node.start_point)
    at = _cond_value(test).start_byte if test is not None else node.start_byte
    chain = (ln(sw.start_point), ln(node.end_point)) if test is not None else None   # a switch jumps to its case
    tried = set(range(ln(sw.start_point), ln(test.end_point) + 1)) if test is not None else set()
    return Branch(nid, path, line, f"{subject} == {v}" if subject else v, line, ln(node.end_point), body, {line} - body,
                  kind="case", test_lines={line}, exit=_exit(stmts, src, ln), chain=chain, tried=tried,
                  shut=_shut(node, src, ln, memo), at=at)


def _loop_text(node, src: bytes) -> str:
    """A loop's header as written: `for (i = 0; i < len; i++)`, `while (n)`, `do … while (n)`."""
    if node.type == "do_statement":
        return f"do … while {norm_ws(_txt(src, node.child_by_field_name('condition')))}"
    body = node.child_by_field_name("body")
    return norm_ws(src[node.start_byte:body.start_byte if body is not None else node.end_byte].decode("utf-8", "replace"))


class Sources:
    """Each file's text, parse and changed lines, read once and shared by the conditions and the walk-throughs (R34). A
    changed file's text is the change set's; any other file's is read with `read_text`, the same on both sides."""

    def __init__(self, x, read_text: Callable[[str], str | None] | None = None):
        self.x = x
        self.read_text = read_text
        self._text: dict[tuple[str, str], str] = {}
        self._rows: dict[str, list[str]] = {}
        self._marks: dict[str, dict[int, str]] = {}
        self._trees: dict[tuple[str, str], tuple] = {}
        self._index: dict[str, dict[str, dict[int, list]]] = {}
        self._shapes: dict[tuple[str, str], FnShape | None] = {}

    def text(self, path: str, side: str = "after") -> str:
        key = (path, side)
        if key not in self._text:
            fc = self.x.texts.get(path)
            if fc is not None:
                self._text[key] = fc.after if side == "after" else fc.before
            else:
                self._text[key] = (self.read_text(path) if self.read_text else None) or ""
        return self._text[key]

    def rows(self, path: str) -> list[str]:
        if path not in self._rows:
            self._rows[path] = linediff.lines(self.text(path))
        return self._rows[path]

    def line(self, path: str, n: int) -> str:
        rows = self.rows(path)
        return rows[n - 1] if 0 < n <= len(rows) else ""

    def marks(self, path: str) -> dict[int, str]:
        """The file's new and changed lines; none for a file the change leaves alone."""
        if path not in self._marks:
            fc = self.x.texts.get(path)
            self._marks[path] = line_marks(fc.before, fc.after) if fc is not None else {}
        return self._marks[path]

    def tree(self, path: str, side: str = "after") -> tuple:
        """(tree, source bytes, row starts). A parse an `#if` tangles (as `parse_source` decides) is redone on
        `flatten_preproc`'s text, which keeps every kept line's number and bytes; a parse error elsewhere keeps every
        branch."""
        key = (path, side)
        if key not in self._trees:
            text = self.text(path, side)
            parser = _parser_for(path)
            src = text.encode("utf-8", errors="replace")
            tree = parser.parse(src)
            if tree.root_node.has_error and _tangled(tree, text, _collect(tree, src)):
                src = flatten_preproc(text).encode("utf-8", errors="replace")
                tree = parser.parse(src)
            self._trees[key] = (tree, src, _line_starts(text))
        return self._trees[key]

    @contextmanager
    def passing(self) -> Iterator[None]:
        """The trees parsed inside are dropped at its end: for a walk through many files that keeps nothing of them."""
        held = set(self._trees)
        try:
            yield
        finally:
            for key in self._trees.keys() - held:
                del self._trees[key]

    def nodes_at(self, path: str, line: int, kind: str) -> list:
        """The after side's calls or field accesses that start on a line."""
        if path not in self._index:
            tree, _, starts = self.tree(path)
            idx: dict[str, dict[int, list]] = {k: {} for k in _INDEXED}
            stack = [tree.root_node]
            while stack:
                n = stack.pop()
                if n.type in idx:
                    idx[n.type].setdefault(_at(starts, n.start_point[0] + 1), []).append(n)
                stack.extend(n.children)
            for by in idx.values():
                for ns in by.values():
                    ns.sort(key=lambda n: n.start_byte)
            self._index[path] = idx
        return self._index[path].get(kind, {}).get(line, [])

    def definition(self, nid: str):
        """A function's definition in the after side's tree; None when tree-sitter finds none on its lines."""
        fn = self.x.fa.get(self.x.im.nodes[nid].key)
        if fn is None:
            return None
        lines = range(fn.start_line, fn.end_line + 1)      # a template's own line comes before its function's
        return next((d for k in lines for d in self.nodes_at(fn.file, k, "function_definition")), None)

    def shape(self, nid: str, side: str = "after") -> FnShape | None:
        key = (nid, side)
        if key not in self._shapes:
            self._shapes[key] = self._shape(nid, side)
        return self._shapes[key]

    def _shape(self, nid: str, side: str) -> FnShape | None:
        n = self.x.im.nodes[nid]
        fn = (self.x.fa if side == "after" else self.x.fb).get(n.key)
        if fn is None:
            return None
        tree, src, starts = self.tree(fn.file, side)

        def ln(p) -> int:
            return _at(starts, p[0] + 1)
        out = FnShape(nid, fn.file, fn.start_line, fn.end_line, [], [], [])
        labels: dict[str, int] = {}
        memo: dict = {}                                    # what its conditions share (`_shut`): switches, labels
        stack = [tree.root_node]
        while stack:
            node = stack.pop()
            if ln(node.end_point) < fn.start_line or ln(node.start_point) > fn.end_line:
                continue
            t = node.type
            b = None
            if t == "if_statement":
                b = _if_branch(node, src, ln, nid, fn.file, memo)
            elif t == "case_statement":
                b = _case_branch(node, src, ln, nid, fn.file, memo)
            elif t in _LOOPS:
                out.loops.append(Loop(_loop_text(node, src), ln(node.start_point), ln(node.end_point)))
            elif t == "return_statement":
                lam, top = _leaves(node)
                if not lam:                                # a lambda's return leaves the lambda, not the function
                    val = next((c for c in node.named_children if c.type != "comment"), None)
                    out.returns.append((ln(node.start_point), norm_ws(_txt(src, val))))
                    if top:
                        out.ends.append(ln(node.start_point))
            elif t == "labeled_statement":
                label = node.child_by_field_name("label")
                if label is not None:
                    labels.setdefault(_txt(src, label), ln(node.start_point))
            if b is not None:
                out.branches.append(b)
            stack.extend(node.children)
        out.branches.sort(key=lambda b: (b.line, b.first))
        out.loops.sort(key=lambda lp: (lp.first, -lp.last))
        out.returns.sort()
        out.ends.sort()
        for b in out.branches:
            b.returns = [r for r, _ in out.returns if r in b.body]
            b.ends, b.skips = _skips(b, fn.end_line, labels)
        return out


def param_types(fn, src: bytes) -> list[tuple[str, str]]:
    """A definition's parameters in order: each one's name and declared type; ("", "") for one without a name, no type
    for a pointer, reference, array or function. None at all when they don't parse or hold a pack: a place in the list
    may then be another argument's."""
    params = _params(fn)
    if params is None or params.has_error or any(p.type == "variadic_parameter_declaration" for p in params.named_children):
        return []
    out = []
    for p in params.named_children:
        if p.type == "comment":
            continue
        decl = p.child_by_field_name("declarator")
        plain = decl is not None and decl.type == "identifier"
        out.append((_txt(src, _declared(decl)), src[p.start_byte:decl.start_byte].decode("utf-8", "replace") if plain else ""))
    return out


def _params(fn):
    decl = _find_function_declarator(fn.child_by_field_name("declarator"))
    return decl.child_by_field_name("parameters") if decl is not None else None


def _comes_back(fn, src: bytes, at: int) -> bool:
    """Whether the function may run the test at byte `at` again, or run it later than it is written: something round it
    isn't known to run once in place (`_ONCE`), or a label before it is named after it, by a goto or a macro. A function
    that doesn't parse whole may hide either."""
    if fn.has_error:
        return True
    up = fn.descendant_for_byte_range(at, at + 1).parent   # past the test's first word
    while up is not None and up.id != fn.id:
        if up.type not in _ONCE:
            return True
        up = up.parent
    stack = [fn]
    while stack:
        n = stack.pop()
        if n.start_byte >= at:
            continue
        if n.type == "labeled_statement" and _word(_txt(src, n.child_by_field_name("label"))).search(src, at, fn.end_byte):
            return True
        stack.extend(n.named_children)
    return False


def _word(name: str) -> re.Pattern[bytes]:
    return re.compile(rb"(?<![A-Za-z0-9_])" + re.escape(name.encode()) + rb"(?![A-Za-z0-9_])")


def _plain_read(n) -> bool:
    """Whether a name's mention only reads it, as far as the syntax tells: an operand of arithmetic, comparison or logic
    whose value is used, a subscript, a returned value, the right side of an assignment, or the value of a variable that
    is no reference. A call or macro may write its argument, `>>` its right side, and `&` or a reference may lead to it."""
    if n.type != "identifier":
        return n.type in ("comment", "string_content", "character") or (
            n.type == "field_identifier" and n.parent.type in ("field_expression", "field_designator"))
    up = n.parent
    while up is not None and up.type == "parenthesized_expression":
        n, up = up, up.parent
    over = up
    while over is not None and over.type != "ERROR":
        over = over.parent
    if up is None or up.has_error or over is not None:
        return False
    if up.type == "binary_expression":
        op = up.child_by_field_name("operator")
        if op is None or op.type not in _READS:
            return False
        while up.type in ("binary_expression", "parenthesized_expression"):
            up = up.parent
        return up.type != "expression_statement" or op.type == "<<"     # `ar & len;` is an overload that may write it
    if up.type == "unary_expression":
        return True
    if up.type in ("subscript_expression", "subscript_argument_list"):
        arg = up.child_by_field_name("argument")
        return arg is None or arg.id != n.id
    if up.type == "return_statement":
        return True
    if up.type == "assignment_expression":
        return up.child_by_field_name("right").id == n.id
    if up.type == "init_declarator":
        return up.child_by_field_name("value").id == n.id and up.child_by_field_name("declarator").type != "reference_declarator"
    return False


def only_read(fn, src: bytes, name: str, at: int) -> bool:
    """Whether parameter `name` surely still holds what the call gave it when the test at byte `at` runs: every mention
    of it from the parameters to the test, or in the whole function when the test may run again, is a plain read."""
    params = _params(fn)
    if params is None:
        return False
    end = fn.end_byte if _comes_back(fn, src, at) else at
    return all(_plain_read(fn.descendant_for_byte_range(m.start(), m.end()))
               for m in _word(name).finditer(src, params.end_byte, end))


def _skips(b: Branch, last: int, labels: dict[str, int]) -> tuple[list[int], tuple[int, int] | None]:
    """When its block always leaves: its own return, and the lines after the block that the leaving skips
    (`_skipped`)."""
    if b.exit is None:
        return [], None
    return ([b.exit[1]] if b.exit[0] == "return" else []), _skipped(b.exit, b.last, last, labels)


def node_stories(ss) -> dict[str, str]:
    """Each changed node's story: the first that holds it."""
    out: dict[str, str] = {}
    for s in ss.stories:
        for n in s.nodes:
            out.setdefault(n, s.id)
    return out


def line_cl(x, path: str, n: int, lines=None) -> int | None:
    """The CL that wrote line n of a changed file's final text (R25): sequence.py's per-line record for a file several
    CLs edit, else the file's one CL."""
    fc = x.texts.get(path)
    if fc is None:
        return None
    fl = (lines or {}).get(fc.depot)
    if fl is not None and 0 < n <= len(fl.wrote):
        return fl.wrote[n - 1]
    if len(fc.per_cl) == 1:
        return fc.per_cl[0].cl
    if not fc.per_cl and x.c.cs.cls:
        return x.c.cs.cls[0].cl
    return None


def find_gates(x, src: Sources, story_of: dict[str, str], order: list[str]) -> list[Branch]:
    """The conditions the change adds (§7, R20–R23): a new if, else if or case; a changed test; a new return under an
    existing one. Only functions that existed before, outside tests. Strongest first: the most new or changed lines it
    guards, then the earliest story, file and line."""
    pos = {s: i for i, s in enumerate(order)}
    out: list[Branch] = []
    for nid in sorted(x.changed, key=lambda n: (len(n), n)):
        n = x.im.nodes[nid]
        if n.kind != "function" or n.key not in x.fa or n.key not in x.fb or x.is_test_path(nid):
            continue
        after = src.shape(nid)
        if after is None:
            continue
        before = src.shape(nid, "before")
        had = {b.test for b in before.branches} if before is not None else set()
        marks = src.marks(after.path)
        for b in after.branches:
            strength = sum(1 for k in b.body if k in marks and not trivial(src.line(after.path, k)))
            if any(k in marks for k in b.test_lines) and b.test not in had:
                kind = b.kind if marks.get(b.line) == "new" else "changed"
            elif any(r in marks for r in b.returns):
                kind = "return"
            else:
                continue
            out.append(replace(b, kind=kind, strength=strength))
    out.sort(key=lambda b: (-b.strength, pos.get(story_of.get(b.node, ""), len(pos)), b.path, b.line))
    return out


def _only_guarded(x, g: Branch) -> set[str]:
    """Functions reached only through the guarded block: every call to them sits in its body, or in a function already
    reached only through it. One the impact model finds called from a file not parsed is not."""
    usr = x.im.nodes[g.node].key
    sites: dict[str, list] = {}
    for e in x.calls_after:
        sites.setdefault(e.callee, []).append(e)
    inside: set[str] = set()
    grew = True
    while grew:
        grew = False
        for callee, es in sites.items():
            if callee in inside or callee == usr or x.outside_callers(x.id_of.get(callee, "")):
                continue
            if all((e.caller == usr and e.line in g.body) or e.caller in inside for e in es):
                inside.add(callee)
                grew = True
    return {x.id_of[k] for k in inside if k in x.id_of}


class _Spans:
    """Each file's functions by line, for the innermost one holding a line."""

    def __init__(self, x):
        by: dict[str, list[tuple[int, int, str]]] = {}
        for key, fn in x.fa.items():
            if key in x.id_of:
                by.setdefault(fn.file, []).append((fn.start_line, fn.end_line, x.id_of[key]))
        self.by = {p: sorted(s, key=lambda t: (t[0], -t[1])) for p, s in by.items()}
        self.starts = {p: [a for a, _, _ in s] for p, s in self.by.items()}
        self.reach = {p: list(itertools.accumulate((b for _, b, _ in s), max)) for p, s in self.by.items()}

    def holder(self, path: str, n: int) -> str | None:
        """The innermost function holding line n of `path`: the last to start by n that ends at n or later."""
        spans = self.by.get(path, [])
        k = bisect.bisect_right(self.starts.get(path, []), n) - 1
        while k >= 0 and self.reach[path][k] >= n:            # no function before k reaches n: none holds it
            if spans[k][1] >= n:
                return spans[k][2]
            k -= 1
        return None


def classify(g: Branch, x, src: Sources, story_of: dict[str, str], order: list[str], lines=None
             ) -> tuple[list[GatedLine], int, int]:
    """Every new or changed line of the review against the strongest condition (§7, R24): under it (it doesn't run when
    the condition is false), outside it (it still runs), or elsewhere (another function: it runs unless that function is
    reached only through the guarded block). Left out: the test's own lines, lines that say nothing alone, and lines
    that never run either way: test files, preprocessor lines, lines in no function (declarations, globals)."""
    pos = {s: i for i, s in enumerate(order)}
    guarded = _only_guarded(x, g)
    spans = _Spans(x)
    rows: list[tuple] = []
    for fc in x.c.cs.files:
        path = fc.local
        if is_test_path(rel_path(x, path)):
            continue
        for n in sorted(src.marks(path)):
            text = src.line(path, n)
            nid = spans.holder(path, n)
            if nid is None or trivial(text) or text.lstrip().startswith("#"):
                continue
            if nid == g.node:
                if n in g.own:
                    continue
                where, runs = ("under", False) if n in g.body else ("outside", True)
            else:
                where, runs = "elsewhere", nid not in guarded
            rows.append((where, story_of.get(nid), path, n, text, runs, nid))
    rank = {"under": 0, "outside": 1, "elsewhere": 2}
    rows.sort(key=lambda r: (rank[r[0]], pos.get(r[1], len(pos)), r[2], r[3]))
    out = [GatedLine(story=s, cl=line_cl(x, p, n, lines), text=norm_ws(t), runs=run, where=w, path=rel_path(x, p), line=n,
                     function=x.label(nid))
           for w, s, p, n, t, run, nid in rows[:MAX_LINES]]
    return out, sum(1 for r in rows if r[5]), sum(1 for r in rows if not r[5])


def hand_gates(x, src: Sources, hand) -> tuple[list[Branch], list[str]]:
    """The conditions the design context adds (§8), in its order: an if, else if or case in a changed function outside
    the tests whose test is the one given (spacing aside), in the function named when one is (`Engine::step` answers to
    `step`). The notes say which the code lacks."""
    out: list[Branch] = []
    notes: list[str] = []
    for h in hand.add:
        hit = None
        for nid in sorted(x.changed, key=lambda n: (len(n), n)):
            n, name = x.im.nodes[nid], x.label(nid)
            if n.kind != "function" or x.is_test_path(nid) or (h.function and h.function not in (name, name.rsplit("::", 1)[-1])):
                continue
            shape = src.shape(nid)
            hit = next((b for b in shape.branches if same_test(b.test, h.test)), None) if shape is not None else None
            if hit is not None:
                break
        if hit is None:
            where = f" in `{h.function}`" if h.function else ""
            notes.append(f"the condition `{h.test}`{where} is not in the changed functions")
        elif not any((b.node, b.line) == (hit.node, hit.line) for b in out):
            marks = src.marks(hit.path)
            strength = sum(1 for k in hit.body if k in marks and not trivial(src.line(hit.path, k)))
            out.append(replace(hit, kind="context", strength=strength))
    return out, notes


def build_gates(x, ss, r, src: Sources, lines=None, hand=None, notes: list[str] | None = None
                ) -> tuple[list[Gate], list[Branch]]:
    """The review's conditions, at most MAX_GATES: those the design context adds first (§8), then those the rules find,
    strongest first, less those the context leaves out; only the first lists its lines (R14). The rules find none in a
    function whose every story is mechanical or tests (M1). `notes` gathers what the context names that the code
    lacks."""
    story_of = node_stories(ss)
    kinds: dict[str, set[str]] = {}
    for s in ss.stories:
        for n in s.nodes:
            kinds.setdefault(n, set()).add(s.kind)
    found = [b for b in find_gates(x, src, story_of, r.order) if not (b.node in kinds and kinds[b.node] <= SKIP)]
    added: list[Branch] = []
    if hand is not None:
        added, said = hand_gates(x, src, hand)
        said += [f"the condition `{t}` to leave out is not among those the rules found"
                 for t in hand.remove if not any(same_test(b.test, t) for b in found)]
        found = [b for b in found if not any(same_test(b.test, t) for t in hand.remove)
                 and not any((a.node, a.line) == (b.node, b.line) for a in added)]
        if notes is not None:
            notes += said
    branches = (added + found)[:MAX_GATES]
    gates: list[Gate] = []
    for i, b in enumerate(branches, 1):
        b.id = f"G{i}"
        g = Gate(id=b.id, node=b.node, test=b.test, story=story_of.get(b.node), path=rel_path(x, b.path), line=b.line,
                 guarded=[b.first, b.last], source="context" if b.kind == "context" else "code")
        if i == 1:
            g.lines, g.runs, g.stops = classify(b, x, src, story_of, r.order, lines)
        gates.append(g)
    return gates, branches
