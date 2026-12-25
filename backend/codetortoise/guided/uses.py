"""Whether a name's mention uses a changed declaration (spec 2026-12-24-guided-read §5.3), and which declarations share its
last name."""
from __future__ import annotations

import functools

from codetortoise.cparse import _find_function_declarator, _txt
from codetortoise.diffmap import TypeChange
from codetortoise.gates import _word
from codetortoise.guided.source import _Code, _declared_by, _within

_TYPE_NAMES = {"type_identifier", "namespace_identifier"}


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
