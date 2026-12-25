"""The headers a file includes and the macros they define: whether one may leave a function, decide what runs, or write (spec
2026-12-24-guided-read §5.3). Read from the text, since clang's facts say nothing of macros."""
from __future__ import annotations

import functools
import posixpath
import re
from collections import defaultdict
from collections.abc import Collection

from codetortoise.board import _Ctx
from codetortoise.gates import Sources
from codetortoise.guided.source import _NAME, _QUOTED

_DEFINE = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(\w+)(\([^)]*\))?((?:\\\r?\n|[^\n])*)", re.M)
_LEAVES = re.compile(r"\b(return|goto|break|continue|throw|co_return|asm|__asm__)\b|##")
_DECIDES = re.compile(r"\b(if|else|for|switch|case|default)\b|\bwhile\b(?!\s*\(\s*(0|false)\s*\))")
# An assignment, ++, --, or an address taken (`&` with nothing before it to be the other operand of).
_MAY_WRITE = re.compile(r"(?<![=!<>])=(?!=)|<<=|>>=|\+\+|--|\basm\b|__asm__|##|(?<![\w\]&])\s*(?<!\w )&(?!&)")
_CALLED = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
_NO_CALL = {"sizeof", "alignof", "_Alignof", "defined", "while", "if", "for", "switch", "decltype", "typeof", "__typeof__"}
_INCLUDE = re.compile(r"^[ \t]*#[ \t]*include\b[ \t]*(.*)", re.M)


@functools.lru_cache(maxsize=1 << 14)
def _includes(text: str) -> tuple[str, ...]:
    """What each `#include` of a text names, as written."""
    return tuple(_INCLUDE.findall(text)) if "include" in text else ()


class _Macros:
    """The includes and macros of a review's files, each file read once."""

    def __init__(self, x: _Ctx, src: Sources, files: Collection[str] = ()):
        self.x, self.src = x, src
        self.ends: dict[str, set[str]] = defaultdict(set)  # base name -> the workspace's files of it, as far as known
        for f in {*files, *x.texts, *(f.file for fx in (*x.c.after, *x.c.before) for f in fx.functions),
                  *(a.record_file for a in x.fields_after if a.record_file)}:
            self.ends[posixpath.basename(f)].add(f)
        self._macros: dict[tuple[str, str], tuple[dict[str, list[tuple[str, str]]], bool]] = {}
        self._found: dict[str, bool] = {}
        self._reach: dict[tuple[str, str], list[str]] = {}
        self._included: dict[tuple[str, str], list[str]] = {}
        self._defined: dict[tuple[str, str], list[tuple[str, str, str]]] = {}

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
        key = (posixpath.dirname(path), inc)               # all of a folder's files see the same
        if key not in self._included:
            self._included[key] = self._find(*key)
        return self._included[key]

    def _find(self, d: str, inc: str) -> list[str]:
        m = re.match(r"""["<]([^">]+)[">]""", inc)
        if m is None:
            return []
        root = self.x.c.root.rstrip("/")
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
                for name, params, body in self._own(f, side):
                    out[name].append((params, body))
            self._macros[(path, side)] = dict(out)
        return self._macros[(path, side)]

    def _own(self, path: str, side: str) -> list[tuple[str, str, str]]:
        """The macros one file itself defines, each on one line and without its strings."""
        if (path, side) not in self._defined:
            self._defined[(path, side)] = [
                (name, params, _QUOTED.sub(" ", body.replace("\\\r\n", " ").replace("\\\n", " ")))
                for name, params, body in _DEFINE.findall(self.src.text(path, side))]
        return self._defined[(path, side)]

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
