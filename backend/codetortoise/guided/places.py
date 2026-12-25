"""Where a change comes from and the places it reaches (spec 2026-12-24-guided-read §5.3, §7): what a chapter's
connected code may point at. Rules only, no AI. A model picks from these lists, so whatever isn't known for certain is left out or
reads "unknown": a wrong fact here would be told to the reviewer as true.

The rules are in the files beside this one, lowest first: source, macros, lookup, then causes, handling, uses and coverage.
What later steps need of them can be imported from here.

`Cause` here is not `reading.Cause` (a check's cause): import this module, not the name, where both are used."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterator
from typing import Literal

from pydantic import BaseModel, Field

from codetortoise.board import _Ctx, is_test_path
from codetortoise.cparse import _txt
from codetortoise.diffmap import TypeChange
from codetortoise.facts.model import CallEdge, FieldAccess
from codetortoise.facts_prep import call_handling
from codetortoise.gates import Sources
from codetortoise.guided.causes import Cause, declaration_key, find_causes
from codetortoise.guided.coverage import complete
from codetortoise.guided.handling import (
    _call_fate,
    _its_own,
    _only_address,
    _read_fate,
    _reads_on,
    _reference,
    _takes_reference,
    _unevaluated,
)
from codetortoise.guided.lookup import _Look
from codetortoise.guided.source import _LAST_NAME, _NAME, Expr, _call_of, _cast_to, _Code
from codetortoise.guided.uses import _declared, _function_name, _is_use
from codetortoise.reading import Check, rel_path
from codetortoise.walks import call_args, never_meets, node_args

__all__ = ["MOST_REACHED", "USES", "Cause", "Expr", "Place", "call_handling", "complete", "count_users", "declaration_key",
           "find_causes", "find_places", "function_id", "joins"]

USES = 5                              # places kept for each changed declaration's name
MOST_REACHED = 200                    # functions counted; that many means "200 or more"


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


def joins(c: Cause, p: Place, via: Place | None) -> bool:
    """Whether a cause belongs to what a place uses or, for a value that comes through another place (`via`, that of
    `p.via`), to what that one uses. A cause the other place's arguments rule out doesn't come through it."""
    about = {p.about, via.about} if via is not None else {p.about}
    return bool(about & {c.node, c.field}) and (via is None or c.id not in via.unreachable)


def find_places(x: _Ctx, src: Sources, causes: list[Cause], checks: list[Check],
                includers: Callable[[str], Collection[str]] | None,
                read_text: Callable[[str], str | None] | None, files: Collection[str] = (),
                look: _Look | None = None) -> list[Place]:
    """The code outside the tests that uses what the causes change: calls to the functions, reads of the fields newly
    written (elsewhere than in the one function writing them), uses of the declarations in files including their header
    (USES a name); and, where such a value is in a `return`, the calls that receive it (hop 2; there is no hop 3). Only
    parsed code gives calls and reads: callers known from the symbol index alone make `complete` false instead. `checks`
    are the open checks the reader may see. Order: one of each shape first, changed behaviour before a changed body,
    then path and line. `files` and `look` as for `find_causes`."""
    f = _Finder(x, src, causes, checks, look or _Look(x, src, files))
    f.first_hop()
    f.uses(includers, read_text)
    f.second_hop()
    return f.numbered()


def function_id(node: str | None, path: str, name: str) -> str:
    """What a function is counted as: a file nobody parsed has no nodes, only names."""
    return node or f"{path}:{name}"


def count_users(x: _Ctx, src: Sources, causes: list[Cause], known: Collection[str],
                includers: Callable[[str], Collection[str]] | None, read_text: Callable[[str], str | None] | None,
                files: Collection[str] = (), look: _Look | None = None) -> set[str]:
    """`known`, functions the change leaves alone (as `function_id` names them), and those using the declarations it changes,
    however many `find_places` lists, up to MOST_REACHED. A type may be named in thousands of files: each is dropped before
    the next, and none is read once there are enough."""
    return _Finder(x, src, causes, [], look or _Look(x, src, files)).users(includers, read_text, known)


class _Finder:
    def __init__(self, x: _Ctx, src: Sources, causes: list[Cause], checks: list[Check], look: _Look):
        self.x, self.src, self.causes, self.look = x, src, causes, look
        self.checks: dict[str | None, list[Check]] = defaultdict(list)
        for k in checks:
            self.checks[k.node].append(k)
        self.found: list[tuple[Place, bool]] = []          # with whether a cause of it changes behaviour, not only a body
        self.via: dict[int, Place] = {}                    # hop 2: the index in `found` -> the place before it
        self.returned: list[tuple[Place, str, bool]] = []  # those whose value, maybe a new one, is in their function's
                                                           # `return`, each with its file
        self.seen: set[tuple] = set()
        self._declared: dict[tuple[str, str, str], frozenset] = {}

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
        by_key, by_name = self.look.accesses
        every = by_key.get(key, ())
        # C gives one key to the fields of two files' own structs of one name: the declaration tells them apart
        where = {(a.record_file, a.decl_line) for a in every if a.mode != "read"
                 and x.id_of.get(a.fn) in writers and self.look.is_changed(x.id_of[a.fn], a.file)}
        if len(where) != 1:
            return
        mine = [a for a in every if a.mode == "read" and a.confidence != "heuristic"
                and (a.record_file, a.decl_line) in where]
        shared = {(a.file, a.line) for a in every if a.mode == "may_write"}
        array = bool(mine) and re.search(rf"\b{re.escape(mine[0].field_name)}\s*\[", self.src.line(*next(iter(where))))
        field_name = mine[0].field_name if mine else ""
        at_line: dict[tuple[str, int], list[FieldAccess]] = {(a.file, a.line): [] for a in mine}
        for a in by_name.get(field_name, ()):              # another record's field of that name may share the line
            if a.mode == "read" and (a.file, a.line) in at_line:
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

    def declarations(self) -> dict[str, dict[str, tuple[str, TypeChange]]]:
        """The changed declarations among the causes: header -> last name -> (what its uses are about, the change)."""
        decls = {declaration_key(self.x, t): t for t in self.x.c.dm.types}
        out: dict[str, dict[str, tuple[str, TypeChange]]] = defaultdict(dict)
        for c in self.causes:
            if c.node in decls and c.node not in self.x.im.nodes:
                t = decls[c.node]
                out[t.file][t.name.split("::")[-1]] = (c.node, t)
        return out

    def uses(self, includers, read_text) -> None:
        """The lines naming a changed declaration, one place a line. A line a call place already covers is left to it."""
        names = self.declarations()
        called = {(p.at.path, p.at.line, self.x.label(p.about).split("::")[-1]) for p, _ in self.found if p.kind == "call"}
        for header, want in names.items():
            left = Counter(dict.fromkeys(want, USES))
            for path in self.including(header, includers):
                if not left.total():
                    break
                with self.look.passing():                  # a name may be in hundreds of files that have no use of it
                    for line, name, node in self.uses_in(path, {n: want[n] for n in want if left[n] > 0}, read_text):
                        code = self.look.code(path)
                        if left[name] <= 0 or (code.rel, line, name) in called:
                            continue
                        holder, label = self.holder(code, line, node)
                        self.add(path, holder, label or code.rel, want[name][0], "use",
                                 code.expr(_call_of(node) or node) or code.line(line), "used", True)
                        left[name] -= 1

    def users(self, includers, read_text, known: Collection[str]) -> set[str]:
        """`known` and the other functions left alone that name a changed declaration, MOST_REACHED at most. A file is looked
        through once for every declaration it may name, and nothing but the functions' names is kept of it."""
        out = set(known)
        wants = self.declarations()
        by: dict[str, list[str]] = defaultdict(list)       # file -> the headers it includes
        for header in wants:
            for path in self.including(header, includers):
                by[path].append(header)
        for path in sorted(by):
            if len(out) >= MOST_REACHED:
                break
            with self.look.passing():
                found = self.users_in(path, [wants[h] for h in by[path]], read_text)
            out.update(sorted(found - out)[:MOST_REACHED - len(out)])
        return out

    def users_in(self, path: str, wants: list[dict[str, tuple[str, TypeChange]]], read_text) -> set[str]:
        out = set()
        for want in wants:
            for line, _, node in self.uses_in(path, want, read_text):
                code = self.look.code(path)
                holder, label = self.holder(code, line, node)
                if (holder or label) and not self.look.is_changed(holder, path):
                    out.add(function_id(holder, code.rel, label))
        return out

    def including(self, header: str, includers) -> list[str]:
        return [p for p in sorted(includers(header)) if p != header and not is_test_path(rel_path(self.x, p))] \
            if includers is not None else []

    def uses_in(self, path: str, want: dict[str, tuple[str, TypeChange]], read_text) -> Iterator[tuple[int, str, object]]:
        """Each line of a file that surely uses one of the declarations, with its name and the node naming it."""
        fc = self.x.texts.get(path)
        text = fc.after if fc is not None else (read_text(path) if read_text is not None else None) or ""
        here = {n for n in want if n in text}              # most files name none: they aren't split into words
        here &= set(_NAME.findall(text)) if here else set()
        if not here:
            return
        code = self.look.code(path)
        for line, row in enumerate(code.rows, 1):
            if not any(n in row for n in here):
                continue
            for name in sorted(here & set(_NAME.findall(row))):
                t = want[name][1]
                node = next((n for n in code.mentions(name, line) if _is_use(n, t, code, self.alike(t, path))), None)
                if node is not None and code.built(line) is not False:
                    yield line, name, node

    def holder(self, code: _Code, line: int, node) -> tuple[str | None, str]:
        """The function a use is in: its id, when the file was parsed, and its name; "" outside functions."""
        nid = self.look.spans.holder(code.path, line)
        return nid, self.x.label(nid) if nid else _function_name(node, code.src)

    def declared(self, path: str, name: str, kind: str) -> frozenset:
        """`_declared` for a file, kept without its tree. Most headers never name it, and aren't parsed."""
        key = (path, name, kind)
        if key not in self._declared:
            self._declared[key] = _declared(self.look.code(path), name, kind) if name in self.src.text(path) else frozenset()
        return self._declared[key]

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
            return any(self.declared(p, name, kind) - own for p in {t.file, *reach})
        return len(self.declared(t.file, name, kind)) > 1 or any(self.declared(p, name, kind) for p in reach if p != t.file)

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
