"""What code does with a value it gets from a call or a field, as the syntax and clang's facts tell (spec
2026-12-24-guided-read §5.3); "unknown" where they don't agree or don't say."""
from __future__ import annotations

import re

from codetortoise.board import _Ctx
from codetortoise.cparse import _txt
from codetortoise.facts.model import CallEdge
from codetortoise.facts_prep import call_handling
from codetortoise.gates import _integer
from codetortoise.guided.source import _LAST_NAME, _address_of, _call_of, _cast_to, _Code, _nested, _within

_COMPARES = {"==", "!=", "<", ">", "<=", ">="}
_UNEVALUATED = {"sizeof_expression", "alignof_expression", "decltype", "noexcept", "offsetof_expression"}
_MIRROR = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}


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
