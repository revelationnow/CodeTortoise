"""Whether every caller of a changed function is known (spec 2026-12-24-guided-read §7), so that a text may say "nobody" or
"every caller"."""
from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from collections.abc import Collection

from codetortoise.board import _Ctx
from codetortoise.cparse import is_header, is_source
from codetortoise.gates import Sources
from codetortoise.guided.lookup import _Look
from codetortoise.guided.macros import _includes
from codetortoise.guided.source import _COMMENT, _NAME, _call_of, _declared_by, _within

_SYSTEM = re.compile(r"<((sys|linux|asm|net|netinet|arpa|bits)/)?\w+(\.h)?>")
_COMMENT_BYTES = re.compile(_COMMENT.pattern.encode(), re.S)


def complete(x: _Ctx, nid: str, src: Sources, files: Collection[str], look: _Look | None = None) -> bool:
    """Whether every caller of a changed function is known, so that a text may say "nobody" or "every caller". `files`:
    every C and C++ file of the workspace, not only those a compile database names (a function that isn't static may be
    called or have its address taken in any). False whenever a caller can't be ruled out: one the symbol index knows from
    a file not parsed, or too many of them to list; a virtual, special or same-named function; a file clang didn't parse
    whole that names it; any mention of the name in code that is neither its declaration nor a call listed here (its
    address, a macro's body, code this build leaves out); a macro that pastes names together; and an included file that
    isn't among `files` (a system header aside). A static function's callers are looked for in its file and those
    including it. A function this review leaves alone was never looked up in the index, and one whose key stands for
    several can't be told.
    Calls from tests count as known; `find_places` lists none. `look` as for `find_causes`."""
    n = x.im.nodes[nid]
    fn = x.fa.get(n.key) or x.fb.get(n.key)
    if nid not in x.changed or fn is None or fn.is_virtual or not _NAME.fullmatch(fn.name):
        return False
    scope = fn.qualname.split("::")
    if len(scope) > 1 and scope[-2] == fn.name:            # a constructor's calls aren't recorded
        return False
    look = look or _Look(x, src, files)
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
    return all(_accounted(look, f, fn.name, n.key, parses.get(f) == "precise" or is_header(f) and f not in parses)
               for f in sorted(held))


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


def _accounted(look: _Look, path: str, name: str, key: str, whole: bool) -> bool:
    """Whether each mention of a function's name in a file is its declaration or a parsed call to it, and no macro there
    can make the name out of pieces. `whole`: clang parsed all of the file, or it is a header; any other may not name the
    function at all, since nothing says what it does with it."""
    text = look.src.text(path)
    if not text:                                           # an empty file calls nothing; one that can't be read may
        read = look.src.read_text
        return path in look.x.texts or read is not None and read(path) is not None
    if "##" in text and any(b"##" in _COMMENT_BYTES.sub(b"", n.text) for n in _within(
            look.code(path).tree.root_node, {"preproc_def", "preproc_function_def"})):
        return False
    if name not in text or not whole and re.search(rf"\b{re.escape(name)}\b", text) is None:
        return True
    if not whole:
        return False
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
