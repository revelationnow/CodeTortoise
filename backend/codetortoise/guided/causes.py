"""Where a change comes from (spec 2026-12-24-guided-read §5.3): what a changed function or declaration does that code
elsewhere may notice. Whatever isn't known for certain is left out.

`Cause` here is not `reading.Cause` (a check's cause): import this module, not the name, where both are used."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection
from typing import Literal

from pydantic import BaseModel

from codetortoise import linediff
from codetortoise.board import _Ctx
from codetortoise.cparse import _find_function_declarator, _txt, norm_ws
from codetortoise.diffmap import TypeChange
from codetortoise.facts.model import FieldAccess, Function
from codetortoise.gates import Sources, _integer, trivial
from codetortoise.guided.lookup import _Look, _when
from codetortoise.guided.source import _COMMENT, _LAST_NAME, Expr, _address_of, _Code, _declared_by, _nested, _within
from codetortoise.reading import rel_path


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


def declaration_key(x: _Ctx, t: TypeChange) -> str:
    """What a changed declaration's cause and its uses are about: two headers may declare one name."""
    return f"{rel_path(x, t.file)}#{t.name}"


def find_causes(x: _Ctx, src: Sources, nodes: list[str], decls: Collection[TypeChange],
                files: Collection[str] = (), look: _Look | None = None) -> list[Cause]:
    """What the changed functions `nodes` and declarations `decls` do that code elsewhere may notice, in their order: a
    value a function did not return before, a field write it adds (not to a shared sink), a changed signature, a removed
    function; a changed function with none of these, its first changed line. Then each changed or removed declaration. `files`:
    the workspace's C and C++ files, to find an included header in. `look`: made of these three before, for a caller who asks
    more than once."""
    look = look or _Look(x, src, files)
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
    mine = {(a.line, a.field): a for a in look.written.get(("after", fa.usr), ())
            if a.root_kind != "local" and a.file == fa.file
            and fa.start_line <= a.line <= fa.end_line}
    old_rows = look.code(fb.file, "before").rows if fb is not None else []
    old = {(a.line, a.field) for a in (look.written.get(("before", fb.usr), ()) if fb is not None else ())
           if a.file == fb.file and fb.start_line <= a.line <= fb.end_line}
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


def _bare(code: _Code, text: str) -> str:
    """A declaration's text, whitespace collapsed, without its file's comments: collapsed, a `//` one has no end."""
    for c in sorted({norm_ws(_txt(code.src, n)) for n in _within(code.tree.root_node, {"comment"})}, key=len, reverse=True):
        text = text.replace(c, " ")
    return norm_ws(text)
