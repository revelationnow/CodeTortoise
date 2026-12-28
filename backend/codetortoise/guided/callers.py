"""Who calls the functions that the slides show (spec 2026-12-27-issue-then-solution §6): what the page answers "Who calls it?"
with, and what it shows of how a line is reached where the scene names no call path.

These are the calls that `stacks.py` finds, without a model, so they are facts of the code, the same for whoever may read the
review. A list of them is never said to be whole: a call through a pointer, or in a file that nobody looked at, isn't in it. Where
something says that there are others, `others` does. The `way` to a function goes up only as long as one call alone is known.

Finding them takes seconds, since the review's analysis has to be put in order for it. So they are found once for a read, after it
was made or when somebody first asks, and kept with the review."""
from __future__ import annotations

import logging
import re
import threading
from collections import defaultdict
from collections.abc import Iterable

from pydantic import BaseModel, Field

from codetortoise.cparse import is_header, is_source
from codetortoise.gates import Sources
from codetortoise.guided.blobs import BLOB, CALLERS, SCENES
from codetortoise.guided.parts import Side
from codetortoise.guided.scenes import stored_scenes
from codetortoise.guided.slides import People, SlidesView, halves
from codetortoise.guided.stacks import At, FactSet, Frame, _Calls
from codetortoise.pipeline import stored_analysis
from codetortoise.reading import rel_path
from codetortoise.services import Services

log = logging.getLogger(__name__)
NAMED = 12                            # callers of one function that are named
UP = 6                                # functions of a way
FUNCTIONS = 3000                      # of one version that are looked up, those with a line shown first
TEXTS = 400                           # files looked through for a function whose address is taken

Shown = dict[str, tuple[set[int], set[int]]]              # by path, the lines shown of the old version and of the new


class Called(BaseModel):
    """A function in one version, and the calls of it that are known."""
    name: str
    path: str                         # workspace-relative
    side: Side
    first: int
    last: int
    entry: bool                       # it is known to be an entry point: a program starts there
    callers: list[Frame]              # the functions known to call it, each with its line
    more: int                         # known callers beyond these
    others: bool                      # something says that there may be others
    way: list[Frame]                  # how it is reached, the outermost first, as long as one call alone is known; without itself
    goes_on: bool                     # of the way: its first function may be called by others, or by more than one


class Callers(BaseModel):
    functions: list[Called] = Field(default_factory=list)
    included: dict[str, str] = Field(default_factory=dict)      # a header -> a source file that includes it


class _Kept(Callers):
    of: str = ""                      # the stamp of the read they were found for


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
def callers_of(facts: FactSet, src: Sources, shown: Shown, changed: Iterable[str] = ()) -> Callers:
    """The known calls of every function that has one of the lines `shown`, and of the other functions of the files `changed`, whose
    lines a reader can open."""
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
            taken = _taken(calls, src)
            out.functions += [_called(calls, at, taken) for at in some]
        finally:
            calls.forget_code()
        for p, f in files.items():
            if is_header(p) and p not in out.included and (by := calls.includer(f)):
                out.included[p] = by
    return out


def _called(calls: _Calls, at: At, taken: set[str]) -> Called:
    f, known = calls.fns[at], calls.callers(at)

    def others(of: At) -> bool:
        return calls.goes_on(of) or calls.fns[of].name in taken

    def frame(of: At, line: int) -> Frame:
        return Frame(name=calls.fns[of].qualname, path=rel_path(calls.x, of[0]), line=line)
    way: list[Frame] = []
    top, seen = at, {at}
    while not calls.is_entry(top) and len(way) < UP and not others(top):
        if len(by := calls.callers(top)) != 1 or by[0][0] in seen:
            break
        way.insert(0, frame(*by[0]))
        top = by[0][0]
        seen.add(top)
    entry = calls.is_entry(at)
    return Called(name=f.qualname, path=rel_path(calls.x, at[0]), side=calls.side, first=at[1], last=f.end_line, entry=entry,
                  callers=[frame(*c) for c in known[:NAMED]], more=max(0, len(known) - NAMED), others=not entry and others(at),
                  way=way, goes_on=not calls.is_entry(top) and (others(top) or bool(calls.callers(top))))


_ASIDE = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"', re.S)
_NAMED = re.compile(r"[A-Za-z_]\w*(?!\w)(?!\s*\()")


def _taken(calls: _Calls, src: Sources) -> set[str]:
    """The names of functions that code uses without calling them, in the files read so far: who has the address may call it."""
    names, out = {f.name for f in calls.fns.values()}, set()
    for path in sorted(calls.known)[:TEXTS]:
        out |= names & set(_NAMED.findall(_ASIDE.sub(" ", src.text(path, calls.side))))
    return out


# ------------------------------------------------------------------ kept with the review
_finding = threading.Lock()                      # one review at a time: finding them takes much room


def callers(svc: Services, rid: int) -> Callers:
    """Those of the review's read, found now if nobody did before. What can't be found is none: a slide is whole without."""
    store = svc.store
    with _finding:
        of = store.stamps(rid).get("read") or ""
        kept = store.get_blob(rid, CALLERS)
        if kept and kept.get("of") == of:
            return Callers.model_validate(kept)
        try:
            found = _found(svc, rid)
        except Exception:
            log.exception("who calls the functions of review %s", rid)
            found = Callers()                    # asked again after the next run or restart, not at every look
        store.put_blob(rid, CALLERS, _Kept(of=of, functions=found.functions, included=found.included))
        return found


def _found(svc: Services, rid: int) -> Callers:
    from codetortoise.guided.making import shown as readable  # it uses this module
    found = svc.store.get_blobs(rid, [BLOB, SCENES])
    if (read := readable(found.get(BLOB))) is None:
        return Callers()
    v, _ = halves(read, stored_scenes(found.get(SCENES) or [], rid), "reviewer", People())
    x, *_, read_text = stored_analysis(svc.store, svc, rid)
    return callers_of(FactSet(x, svc.index), Sources(x, read_text), shown_in(v), {f.path for b in v.batches for f in b.files})
