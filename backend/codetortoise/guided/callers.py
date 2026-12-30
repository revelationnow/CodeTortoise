"""Who calls the functions that the slides show (spec 2026-12-27-issue-then-solution §6): what the page answers "Who calls it?"
with, and what it shows of how a line is reached where the scene names no call path.

These are the calls that `stacks.py` finds, without a model, so they are facts of the code, the same for whoever may read the
review. A list of them is never said to be whole: a call from a test, through a pointer, or in a file that nobody looked at,
isn't in it. Where something says that there are others, `others` does. The `way` to a function goes up only as long as one call
alone is known.

Finding them takes seconds, since the review's analysis has to be put in order for it. So they are found once for a read, after it
was made or when somebody first asks, and kept with the review for as long as the symbol index is the same."""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import defaultdict
from collections.abc import Iterable
from typing import Literal
from weakref import WeakKeyDictionary

from pydantic import BaseModel, Field

from codetortoise.cparse import is_header, is_source
from codetortoise.gates import Sources
from codetortoise.guided.blobs import BLOB, CALLERS, SCENES
from codetortoise.guided.parts import Side
from codetortoise.guided.scenes import stored_scenes
from codetortoise.guided.slides import People, SlidesView, halves
from codetortoise.guided.stacks import At, FactSet, Frame, _Calls
from codetortoise.index.symbols import BUILDING, SymbolIndex
from codetortoise.pipeline import stored_analysis
from codetortoise.reading import rel_path
from codetortoise.services import Services
from codetortoise.store import Store

log = logging.getLogger(__name__)
NAMED = 12                            # callers of one function that are named
UP = 6                                # functions of a way
FUNCTIONS = 3000                      # of one version that are looked up, those with a line shown first
NAMES = 1000                          # of one version, called on the lines shown, that are looked up too
TEXTS = 400                           # files looked through for a function whose address is taken
MADE = 3                              # which version of this module found them: those of another are found again
AGAIN = 60.0                          # seconds until what failed is tried again

Shown = dict[str, tuple[set[int], set[int]]]              # by path, the lines shown of the old version and of the new


class Caller(Frame):
    lines: int = 1                    # that call it, as far as is known; `line` is the first of them


class Called(BaseModel):
    """A function in one version, and the calls of it that are known."""
    name: str
    path: str                         # workspace-relative
    side: Side
    first: int
    last: int
    entry: Literal["", "main", "name"]
    # "main": the program starts there; "name": its name is one of what is called from outside the code (`entrypoint_patterns`), as
    # a callback or an interrupt handler is. A method called `main` is neither
    callers: list[Caller]             # the functions outside tests known to call it
    more: int                         # known callers beyond these
    others: bool                      # something says that there may be others
    pointer: bool = True              # code uses its address, or may: a call through that is among no callers. False: nothing does
    way: list[Caller]                 # how it is reached, the outermost first, as long as one call alone is known; without itself
    goes_on: bool                     # of the way: its first function may be called by others, or by more than one
    cut: bool = False                 # it goes on only since it is followed no further: one call alone leads to its first function


class Callers(BaseModel):
    functions: list[Called] = Field(default_factory=list)
    included: dict[str, str] = Field(default_factory=dict)      # a header -> a source file that includes it


class _Kept(Callers):
    of: str = ""                      # the read and the index they were found for


# ------------------------------------------------------------------ what the slides show
def shown_in(v: SlidesView) -> Shown:
    """The lines of code on the slides."""
    out: Shown = defaultdict(lambda: (set(), set()))

    def add(path: str, old: int | None, new: int | None) -> None:
        out[path][0].update([old] if old else [])
        out[path][1].update([new] if new else [])
    for b in v.batches:
        for f in b.files:
            for r in (r for h in f.hunks for r in h.rows):
                add(f.path, r.old, r.new)
        for p in b.reached:
            for r in p.rows:
                add(p.path, r.old, r.new)
        for t in (t for t in (b.issue, b.solution) if t is not None):
            for x in t.lines:
                add(x.path, x.line if x.side == "before" else None, x.line if x.side == "after" else None)
        if b.scene is not None:
            for r in b.scene.rows:
                add(b.scene.scene.code[r.excerpt].path, r.old, r.new)
    return dict(out)


# ------------------------------------------------------------------ the calls
def callers_of(facts: FactSet, src: Sources, shown: Shown, changed: Iterable[str] = (), whole: bool = True) -> Callers:
    """The known calls of every function that has one of the lines `shown` or is called on one, and of the other functions of the
    files `changed`, whose lines a reader can open. `whole`: whether the index is; without, every function may have callers that
    nobody knows of."""
    root, out = facts.x.c.root.rstrip("/"), Callers()
    changed = set(changed)
    for n, side in ((1, "after"), (0, "before")):
        calls = facts.calls(src, side)
        files = {p: p if p.startswith("/") or not root else f"{root}/{p}" for p in shown if is_source(p) and shown[p][n]}
        for f in files.values():
            calls.read(f)
        ends = {at for p, f in files.items() for line in shown[p][n] if (at := calls.holding(f, line)) is not None}
        rest = {at for p, f in files.items() if p in changed for at in calls.in_file.get(f, ())} - ends
        some = [*sorted(ends), *sorted(rest)][:FUNCTIONS]
        try:
            calls.near(some)
            first = [*files.values(), *sorted(calls.known)]                  # those that the names below bring come after all these
            more = _named_on(calls, {f: None if p in changed else shown[p][n] for p, f in files.items()}) - {*some}
            calls.near(more)
            some += sorted(more)
            taken, looked = _taken(calls, src, first)
            out.functions += [_called(calls, at, taken, looked, whole) for at in some]
        finally:
            calls.forget_code()
        for p, f in files.items():
            if is_header(p) and p not in out.included and (by := calls.includer(f)):
                out.included[p] = by
    return out


def _named_on(calls: _Calls, lines: dict[str, set[int] | None]) -> set[At]:
    """The functions that are called on these lines, by file; None: on any. A reader who sees such a name may ask who else calls it.
    Only where it is sure which function is meant."""
    edges = {(e.file, e.callee): e for es in calls.sites.values() for e in es
             if e.file in lines and ((of := lines[e.file]) is None or e.line in of) and calls._caller(e) is not None}
    out: set[At] = set()
    for e in [e for _, e in sorted(edges.items())][:NAMES]:
        some, sure = calls._called(e)
        out.update(some if sure else ())
    return out


def _called(calls: _Calls, at: At, taken: set[str], looked: set[str], whole: bool) -> Called:
    f, known = calls.fns[at], calls.callers(at)

    def others(of: At) -> bool:
        return not whole or calls.unsettled(of) or calls.fns[of].name in taken

    def entry(of: At) -> Literal["", "main", "name"]:
        f = calls.fns[of]
        return "main" if f.qualname == "main" else "name" if f.name != "main" and calls.is_entry(of) else ""

    def caller(of: At, by: At, line: int) -> Caller:
        return Caller(name=calls.fns[by].qualname, path=rel_path(calls.x, by[0]), line=line, lines=calls.lines(of, by))
    way: list[Caller] = []
    top, seen = at, {at}
    while entry(top) != "main" and len(way) < UP and not others(top):
        if len(by := calls.callers(top)) != 1 or by[0][0] in seen:
            break
        way.insert(0, caller(top, *by[0]))
        top = by[0][0]
        seen.add(top)
    beyond = calls.callers(top)
    return Called(name=f.qualname, path=rel_path(calls.x, at[0]), side=calls.side, first=at[1], last=f.end_line, entry=entry(at),
                  callers=[caller(at, *c) for c in known[:NAMED]], more=max(0, len(known) - NAMED),
                  others=entry(at) != "main" and (entry(at) == "name" or others(at)), way=way,
                  pointer=not (whole and f.is_static and not is_header(at[0]) and at[0] in looked) or f.name in taken,
                  goes_on=entry(top) != "main" and (entry(top) == "name" or others(top) or bool(beyond)),
                  cut=len(way) == UP and entry(top) == "" and not others(top) and len(beyond) == 1)


_ASIDE = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"', re.S)
_NAMED = re.compile(r"[A-Za-z_]\w*(?!\w)(?!\s*\()")


def _taken(calls: _Calls, src: Sources, first: Iterable[str]) -> tuple[set[str], set[str]]:
    """The names of functions that code uses without calling them, in the files read so far, which come too: who has the address may
    call it. There may be more files than are looked through, so they begin with `first`."""
    names, out = {f.name for f in calls.fns.values()}, set()
    looked = [p for p in dict.fromkeys([*first, *sorted(calls.known)]) if p in calls.known][:TEXTS]
    for path in looked:
        out |= names & set(_NAMED.findall(_ASIDE.sub(" ", src.text(path, calls.side))))
    return out, set(looked)


# ------------------------------------------------------------------ kept with the review
_finding = threading.Lock()                      # one review at a time: finding them takes much room
_failed: WeakKeyDictionary[Store, dict[int, tuple[str, float]]] = WeakKeyDictionary()      # by review, for what it failed and when


def callers(svc: Services, rid: int) -> Callers:
    """Those of the review's read, found now if nobody did before. What can't be found is none, for a while: a slide is whole
    without."""
    if (kept := _kept(svc, rid)) is not None:              # one that is there waits for no other review's
        return kept
    with _finding:
        if (kept := _kept(svc, rid)) is not None:
            return kept
        of = _of(svc, rid)
        try:
            found = _found(svc, rid)
        except Exception:
            log.exception("who calls the functions of review %s", rid)
            _failed.setdefault(svc.store, {})[rid] = of, time.monotonic()
            return Callers()
        svc.store.put_blob(rid, CALLERS, _Kept(of=of, functions=found.functions, included=found.included))
        return found


def _of(svc: Services, rid: int) -> str:
    """What the answer hangs on: the read and the index. While that is being built it is another one than what it ends as."""
    whole = "whole" if _whole(svc.index) else "building"
    return f"{MADE} {svc.store.stamps(rid).get('read') or ''} {svc.index.generation()} {whole}"


def _whole(index: SymbolIndex) -> bool:
    return index.generation() > 0 and not (index.stamp() or "").startswith(BUILDING)


def _kept(svc: Services, rid: int) -> Callers | None:
    of, kept = _of(svc, rid), svc.store.get_blob(rid, CALLERS)
    if kept and kept.get("of") == of:
        return Callers.model_validate(kept)
    what, when = _failed.get(svc.store, {}).get(rid, ("", 0.0))
    return Callers() if what == of and time.monotonic() - when < AGAIN else None


def _found(svc: Services, rid: int) -> Callers:
    from codetortoise.guided.making import shown as readable  # it uses this module
    found = svc.store.get_blobs(rid, [BLOB, SCENES])
    if (read := readable(found.get(BLOB))) is None:
        return Callers()
    v, _ = halves(read, stored_scenes(found.get(SCENES) or [], rid), "reviewer", People())
    x, *_, read_text = stored_analysis(svc.store, svc, rid)
    changed = {f.path for b in v.batches for f in b.files}
    return callers_of(FactSet(x, svc.index), Sources(x, read_text), shown_in(v), changed, _whole(svc.index))
