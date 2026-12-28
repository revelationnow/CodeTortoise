"""The call paths that lead to a function (spec 2026-12-27-issue-then-solution §6): what stands beside the code while a line of
it runs.

A path is evidence, so none is guessed. It is read from the calls that the analysis found in the version it is of; in a file that
wasn't parsed there, from that version's text, and then only where one function alone can be meant. Where the search stopped,
the path says so (`goes_on`)."""
from __future__ import annotations

import fnmatch
import functools
import os
from collections import defaultdict, deque
from collections.abc import Collection, Iterable, Iterator, Mapping

from pydantic import BaseModel

from codetortoise.board import _Ctx, is_test_path
from codetortoise.cparse import _txt, is_header, is_source, parse_source
from codetortoise.facts.clang_extractor import TuRequest
from codetortoise.facts.model import CallEdge, Facts, Function
from codetortoise.facts.treesitter_extractor import extract_tu_treesitter
from codetortoise.gates import Sources
from codetortoise.guided.parts import Side
from codetortoise.guided.source import _call_of, _Code, _declared_by
from codetortoise.index.symbols import SymbolIndex
from codetortoise.reading import rel_path

MOST = 3                              # paths of one function
FRAMES = 8                            # shown of a path, the fold among them
START = 3                             # those before the fold
ALIKE = 8                             # files read to see whether a function of the same name is another one
READ = 150                            # files read for the paths of one version that the analysis didn't parse
CLIMBED = 5000                        # functions looked at for one question; those behind them count as not searched


class Frame(BaseModel):
    """A function on the way."""
    name: str                         # "3 more" for the fold; "" for lines of a header outside its functions
    path: str                         # workspace-relative; "" for the fold
    line: int | None                  # where it calls the next one; None in the last


class Stack(BaseModel):
    """One way to reach the last frame's function, from the outermost caller found."""
    id: str                           # "S1"
    side: Side                        # the version whose calls these are
    goes_on: bool                     # others may call the first frame: the search stopped there, or a call was left out that
                                      # may mean another function of its name
    included_by: str = ""             # when the last frame is in a header: a source file that includes it
    frames: list[Frame]


At = tuple[str, int]                  # a function: its file and first line. A key may stand for several


class FactSet:
    """What a review's analysis knows of the calls in both versions. Each is put in order once, when it is first asked for."""

    def __init__(self, x: _Ctx, index: SymbolIndex | None = None):
        self.x, self.index = x, index
        self._sides: dict[Side, _Calls] = {}

    def calls(self, src: Sources, side: Side) -> _Calls:
        if side not in self._sides:
            self._sides[side] = _Calls(self, src, side)
        return self._sides[side]


def stacks_to(facts: FactSet, src: Sources, functions: list[str], side: Side, most: int = MOST) -> list[Stack]:
    """The ways to reach each of these functions, given by their keys, in one version: the shortest first, each by another direct
    caller, at most `most` for a function. One that nothing is known to call has a path of its own frame alone."""
    calls = facts.calls(src, side)
    return _numbered(s for ways in _paths(calls, [at for key in functions for at in calls.of_key.get(key, ())], most) for s in ways)


Lines = Mapping[str, tuple[Collection[int], Collection[int]]]         # by path, those of the old version and of the new


def stacks_for(facts: FactSet, src: Sources, shown: Lines, most: int = MOST, first: Lines | None = None) -> list[Stack]:
    """The ways to reach every function that has one of the lines `shown`. Whoever has little room cuts the end, so the functions
    with one of the lines `first` come first, and of these, as of the others, each has one path before any has a second. A
    header's lines outside functions have a path too, which only names a file that includes it; a build file has none."""
    root = facts.x.c.root.rstrip("/")
    ranked: list[tuple[bool, int, Stack]] = []             # whether it isn't among the first, and its place among its function's
    for n, side in ((1, "after"), (0, "before")):
        calls = facts.calls(src, side)
        ends: list[At] = []
        soon: set[At] = set()
        for path, lines in shown.items():
            if not lines[n] or not is_source(path):
                continue
            file = path if path.startswith("/") or not root else f"{root}/{path}"
            calls.read(file)
            inside = {line: calls.holding(file, line) for line in lines[n]}
            ends += sorted({at for at in inside.values() if at})
            early = {inside.get(line) for line in (first or {}).get(path, ((), ()))[n] if line in inside}
            soon |= early - {None}
            if is_header(path) and None in inside.values():
                ranked.append((None not in early, 0, Stack(id="", side=side, goes_on=False, included_by=calls.includer(file),
                                                       frames=[Frame(name="", path=path, line=None)])))
        for late in (False, True):
            for ways in _paths(calls, [at for at in ends if (at not in soon) is late], most):
                ranked += [(late, n, s) for n, s in enumerate(ways)]
    return _numbered(s for *_, s in sorted(ranked, key=lambda r: r[:2]))


def _numbered(stacks: Iterable[Stack]) -> list[Stack]:
    return [s.model_copy(update={"id": f"S{n}"}) for n, s in enumerate(stacks, 1)]


# ------------------------------------------------------------------ the calls of one version
class _Calls:
    """The functions of one version and the calls between them, by what is called."""

    def __init__(self, facts: FactSet, src: Sources, side: Side):
        self.x, self.index, self.src, self.side = facts.x, facts.index, src, side
        cfg = facts.x.c.cfg
        self.hops, self.fan_in, self.entries = cfg.caller_hops, cfg.heuristic_fanin_cap, cfg.entrypoint_patterns
        self.fns: dict[At, Function] = {}
        self.of_key: dict[str, list[At]] = defaultdict(list)
        self.named: dict[str, list[At]] = defaultdict(list)          # by the last part of its name
        self.in_file: dict[str, list[At]] = defaultdict(list)
        self.sites: dict[str, list[CallEdge]] = defaultdict(list)    # by the last part of the name called
        self.known: set[str] = set()                                 # the files whose functions and calls are here
        self.left = READ
        self._codes: dict[str, _Code] = {}
        self._callers: dict[At, list[tuple[At, int]]] = {}
        self._lines: dict[tuple[At, At], int] = {}   # of those in `_callers`, by the one called and its caller: lines that call it
        self._unsure: set[At] = set()                # of those in `_callers`: a call may mean it, or another function
        self._alike: dict[At, tuple[list[At], bool]] = {}
        mine, other = (self.x.c.after, self.x.c.before) if side == "after" else (self.x.c.before, self.x.c.after)
        self._add(mine)
        # a file that the change leaves alone reads the same in the other version, and so do its calls
        self._add(other, without=self.known | self.x.texts.keys())
        for path in self.x.texts:
            self.read(path, counted=False)

    def _add(self, facts: list[Facts], without: Collection[str] = ()) -> None:
        without = {*without}
        for fx in facts:
            for f in fx.functions:
                if f.file in without:
                    continue
                at = (f.file, f.start_line)
                if at not in self.fns:
                    self.fns[at] = f
                    self.named[_last(f.qualname)].append(at)
                    self.in_file[f.file].append(at)
                if at not in self.of_key[f.usr]:
                    self.of_key[f.usr].append(at)
                self.known.add(f.file)
            for e in fx.calls:
                if e.file not in without:
                    self.sites[_last(e.callee_name)].append(e)
            if fx.tu.file not in without:
                self.known.add(fx.tu.file)

    def read(self, path: str, counted: bool = True) -> bool:
        """Makes sure that a file's functions and calls are here, from its text if need be. False when there is no room for it."""
        if path in self.known or not is_source(path):
            return True
        if counted and self.left <= 0:
            return False
        self.left -= counted
        self._add([extract_tu_treesitter(TuRequest(file=path, args=[], variant=self.side,
                                                   unsaved={path: self.src.text(path, self.side)}))])
        self.known.add(path)
        for found in (self._callers, self._unsure, self._alike):
            found.clear()
        return True

    def holding(self, path: str, line: int) -> At | None:
        """The innermost function that a line is in."""
        inside = [at for at in self.in_file.get(path, ()) if at[1] <= line <= self.fns[at].end_line]
        return max(inside, key=lambda at: (at[1], -self.fns[at].end_line), default=None)

    def is_test(self, path: str) -> bool:
        return is_test_path(rel_path(self.x, path))

    def is_entry(self, at: At) -> bool:
        return any(fnmatch.fnmatchcase(_last(self.fns[at].qualname), p) for p in self.entries)

    # ---- who calls
    def callers(self, at: At) -> list[tuple[At, int]]:
        """The functions outside tests known to call one, each with the first line that does. A function's calls of itself don't
        count."""
        if at not in self._callers:
            found: dict[At, set[int]] = defaultdict(set)
            unsure = False
            for e in list(self.sites.get(_last(self.fns[at].qualname), ())):
                if self.is_test(e.file) or (by := self._caller(e)) in (None, at):
                    continue
                some, sure = self._called(e)
                if at in some and sure:
                    found[by].add(e.line)
                unsure |= at in some and not sure
            if unsure:
                self._unsure.add(at)
            self._callers[at] = sorted(((by, min(lines)) for by, lines in found.items()), key=lambda c: (c[0][0], c[1]))
            self._lines |= {(at, by): len(lines) for by, lines in found.items()}
        return self._callers[at]

    def lines(self, at: At, by: At) -> int:
        """On how many lines one of a function's `callers` is known to call it."""
        self.callers(at)
        return self._lines[at, by]

    def _caller(self, e: CallEdge) -> At | None:
        mine = [at for at in self.of_key.get(e.caller, ()) if at[0] == e.file]
        return next((at for at in mine if at[1] <= e.line <= self.fns[at].end_line), None)

    def _called(self, e: CallEdge) -> tuple[list[At], bool]:
        """The functions that a call may reach, and whether that is sure: only one can be meant."""
        if known := self.of_key.get(e.callee):
            here = [at for at in known if at[0] == e.file] or known
            return (here, False) if len(here) > 1 else (here, True) if here[0][0] == e.file else self._and_alike(here[0])
        by_text, name = e.callee.startswith("name:"), _last(e.callee_name)
        if not self._all_named(name):
            return self.named[name], False
        some = [at for at in self.named[name] if by_text or self.fns[at].qualname == e.callee_name]
        some = [at for at in some if at[0] == e.file] or \
            [at for at in some if not self.fns[at].is_static and not self.is_test(at[0])]
        return [at for at in some if not by_text or self._says(e, name, self.fns[at].qualname)], len(some) == 1

    def _and_alike(self, at: At) -> tuple[list[At], bool]:
        """A parsed function that a call elsewhere names, with those of the same name in files that weren't parsed: the call may
        be of another program, which has that one."""
        if at not in self._alike:
            f, name = self.fns[at], _last(self.fns[at].qualname)
            whole = f.is_static or self._all_named(name, f.qualname)
            others = [] if f.is_static else [
                o for o in self.named[name] if o != at and self.fns[o].qualname == f.qualname
                and self.fns[o].usr.startswith("ts:") and not self.fns[o].is_static and not self.is_test(o[0])]
            self._alike[at] = [at, *others], whole and not others
        return self._alike[at]

    def _all_named(self, name: str, qualname: str = "") -> bool:
        """Reads the files that define a function of this name too, or of this whole name. False when there are too many to tell
        which one is meant."""
        paths = {d.path for d in self.index.defs(name) if not self.is_test(d.path) and qualname in ("", d.qualname)} - self.known \
            if self.index else set()
        return len(paths) <= ALIKE and all([self.read(p) for p in sorted(paths)])

    def _says(self, e: CallEdge, name: str, qualname: str) -> bool:
        """Whether a line, by its text alone, calls the function `qualname`: not through a pointer or an object, whose type
        nobody knows here, and not something of the file's own that has the same name."""
        if (code := self._codes.get(e.file)) is None:
            code = self._codes[e.file] = _Code(self.src, e.file, rel_path(self.x, e.file), self.side)
        scope = self.fns[self._caller(e)].qualname.split("::")[:-1]
        may = {"::".join([*scope[:n], ""]) for n in range(len(scope) + 1)}
        called = [_txt(code.src, c.child_by_field_name("function")).replace(" ", "").removeprefix("::")
                  for n in code.mentions(name, e.line) if (c := _call_of(n)) is not None]
        return any(before + text == qualname for before in may for text in called) and not _own(code, name)

    def near(self, ends: Iterable[At]) -> None:
        """Reads the files that the index names as callers of these functions, and of their callers, as many calls away as the
        analysis itself looks for them."""
        seen, level = {*ends}, sorted({*ends})
        for _ in range(self.hops if self.index is not None else 0):
            for at in level:
                rows = self._elsewhere(at)
                if len(rows) <= self.fan_in:
                    for path in sorted(rows):
                        self.read(path)
            level = sorted({by for at in level for by, _ in self.callers(at)} - seen)
            seen.update(level)

    def _elsewhere(self, at: At) -> set[str]:
        """The files not read that hold a call of a function's name."""
        f = self.fns[at]
        if self.index is None or f.is_static and not is_header(f.file):
            return set()
        return {r.path for r in self.index.callers_of(_last(f.qualname)) if r.caller and not self.is_test(r.path)} - self.known

    def goes_on(self, at: At) -> bool:
        return not self.is_entry(at) and self.unsettled(at)

    def unsettled(self, at: At) -> bool:
        """Whether there are signs of a call that isn't among its callers, whatever its name says."""
        self.callers(at)
        return at in self._unsure or bool(self._elsewhere(at))

    def forget_code(self) -> None:
        """Lets go of the syntax trees, which take much room."""
        self._codes.clear()

    # ---- who includes
    def includer(self, header: str) -> str:
        """A source file outside tests that includes a header, over the fewest others; "" when none is known."""
        seen, level = {header}, [header]
        while level:
            found = sorted({p for h in level for p in self._includes(h)} - seen)
            if by := next((p for p in found if not is_header(p) and is_source(p) and not self.is_test(p)), None):
                return rel_path(self.x, by)
            seen.update(found)
            level = found
        return ""

    def _includes(self, header: str) -> Iterator[str]:
        """The index tells it of one version, so a changed file's own text is asked."""
        if self.index is not None:
            yield from (p for p in self.index.includers_of(header) if p not in self.x.texts)
        yield from (p for p, names in self._included.items() if any(
            header in (os.path.normpath(os.path.join(os.path.dirname(p), n)),) or header.endswith("/" + os.path.normpath(n))
            for n in names))

    @functools.cached_property
    def _included(self) -> dict[str, list[str]]:
        return {p: parse_source(p, self.src.text(p, self.side)).includes for p in self.x.texts if is_source(p)}


def _last(name: str) -> str:
    return name.split("::")[-1]


def _own(code: _Code, name: str) -> bool:
    """Whether a file has a variable, a parameter or a macro of this name: a call by the name may be of that."""
    for n, row in enumerate(code.rows, 1):
        if name in row:
            for node in code.mentions(name, n):
                of = _declared_by(node) if node.type == "identifier" else None
                if of is not None and of.type not in ("function_declarator", "function_definition"):
                    return True
    return False


# ------------------------------------------------------------------ the paths
def _paths(calls: _Calls, ends: list[At], most: int) -> list[list[Stack]]:
    """The paths to each of these functions, the shortest first."""
    try:
        calls.near(ends)
        up, unseen = _climb(calls, ends)
        first = _from_outside(calls, up, unseen)
        out = []
        for end in dict.fromkeys(ends):
            ways = []
            for by, line in up[end]:
                way = [(by, line)]
                while (before := first[way[0][0]][0]) is not None:
                    way.insert(0, before)
                if end not in (at for at, _ in way):       # else it only comes round to itself
                    ways.append((first[by][1], way))
            ways = ways or [(False, [call]) for call in up[end]]      # functions that only call each other
            ways.sort(key=lambda w: (w[0], len(w[1]), w[1][-1]))
            out.append([_stack(calls, [*way, (end, None)], stopped) for stopped, way in ways[:most]] or [
                _stack(calls, [(end, None)], end in unseen or calls.goes_on(end))])
        return out
    finally:
        calls.forget_code()


def _climb(calls: _Calls, ends: list[At]) -> tuple[dict[At, list[tuple[At, int]]], set[At]]:
    """The callers of these functions, of those, and so on up, nearest first, and the functions whose callers nobody looked for.
    An entry point's aren't: a path starts there."""
    up: dict[At, list[tuple[At, int]]] = {}
    unseen: set[At] = set()
    todo = deque(dict.fromkeys(ends))
    ends_ = {*ends}
    seen = {*ends}
    while todo:
        at = todo.popleft()
        if len(up) >= CLIMBED and at not in ends_:
            up[at] = []
            unseen.add(at)
            continue
        up[at] = calls.callers(at) if at in ends_ or not calls.is_entry(at) else []
        for by, _ in up[at]:
            if by not in seen:
                seen.add(by)
                todo.append(by)
    return up, unseen


# by function: the call before it on the shortest path from outside, None at its start; and whether the search stopped there
First = dict[At, tuple[tuple[At, int] | None, bool]]


def _from_outside(calls: _Calls, up: dict[At, list[tuple[At, int]]], unseen: set[At]) -> First:
    """The shortest path to each function, from one that nothing calls or that is an entry point; else from where the search
    stopped; else, where functions only call each other, from one of these."""
    down: dict[At, list[tuple[At, int]]] = defaultdict(list)
    for at in sorted(up):
        for by, line in up[at]:
            down[by].append((at, line))
    out: First = {}

    def spread(starts: Iterable[At], stopped: bool) -> None:
        todo = deque()
        for at in starts:
            if at not in out:
                out[at] = (None, stopped)
                todo.append(at)
        while todo:
            by = todo.popleft()
            for at, line in down.get(by, ()):
                if at not in out:
                    out[at] = ((by, line), stopped)
                    todo.append(at)
    outside = [at for at in sorted(up) if calls.is_entry(at) or not up[at]]
    stopped = {at for at in outside if at in unseen or calls.goes_on(at)}
    spread([at for at in outside if at not in stopped], False)
    spread([at for at in outside if at in stopped], True)
    for at in _callers_first([at for at in sorted(up) if at not in out], down):
        spread([at], calls.goes_on(at))
    return out


def _callers_first(some: list[At], down: dict[At, list[tuple[At, int]]]) -> list[At]:
    """These functions, so that whichever of them only calls the others comes before them."""
    mine, seen, done = {*some}, set(), []
    for start in some:
        if start in seen:
            continue
        seen.add(start)
        way = [(start, iter(down.get(start, ())))]
        while way:
            at, rest = way[-1]
            if (to := next((n for n, _ in rest if n in mine and n not in seen), None)) is None:
                done.append(at)
                way.pop()
            else:
                seen.add(to)
                way.append((to, iter(down.get(to, ()))))
    return done[::-1]


def _stack(calls: _Calls, way: list[tuple[At, int | None]], stopped: bool) -> Stack:
    frames = [Frame(name=calls.fns[at].qualname, path=rel_path(calls.x, at[0]), line=line) for at, line in way]
    if len(frames) > FRAMES:
        end = FRAMES - START - 1
        frames = [*frames[:START], Frame(name=f"{len(frames) - START - end} more", path="", line=None), *frames[-end:]]
    last = way[-1][0][0]
    return Stack(id="", side=calls.side, goes_on=stopped, included_by=calls.includer(last) if is_header(last) else "",
                 frames=frames)
