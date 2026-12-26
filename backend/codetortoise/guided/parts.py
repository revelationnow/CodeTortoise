"""The change as parts, and which part owns each changed line (spec 2026-12-24-guided-read §5.2: every changed function,
declaration and other changed file is in exactly one batch). Batches group whole parts, so a line with one part has one
batch. Rules only, no AI.
"""
from __future__ import annotations

import bisect
import difflib
import re
from collections import defaultdict
from dataclasses import dataclass
from itertools import groupby
from typing import Literal

from pydantic import BaseModel, Field

from codetortoise import linediff
from codetortoise.board import _Ctx
from codetortoise.pieces import PieceSet
from codetortoise.reading import rel_path
from codetortoise.sequence import walk
from codetortoise.stories import StorySet
from codetortoise.vcs.model import FileChange, PerClText

Side = Literal["before", "after"]
Span = tuple[int, int]                # first and last line, 1-based
ALIKE = 0.5                           # how much of their words two blocks share when one replaces the other
BLOCK_WORDS = 200                     # the words of a block that are compared
MAX_PAIRS = 2500                      # an edit with more pairs of blocks than this is a rewrite: none are compared
_WORD = re.compile(r"\w+")


class Part(BaseModel):
    id: str                           # "P3" (a piece) or "X1" (a changed file no piece holds)
    cls: list[int]                    # the changelists of its lines, and the piece's own
    files: list[str]                  # workspace-relative
    names: list[str]                  # changed functions or declarations; [] for X
    story: str | None = None
    kind: str                         # the piece's kind, or "file"


class Run(BaseModel):
    """Consecutive changed lines with one owner and one changelist."""
    path: str                         # workspace-relative
    side: Side
    first: int
    last: int
    cl: int | None                    # wrote them (after) or removed them (before); None: not known
    part: str
    rows: list[str] = Field(default_factory=list)      # their text, first to last


@dataclass
class _Fn:
    """A function's lines in one file, on each side it stands there; `part` is None when the change leaves it alone."""
    part: str | None
    cl: int | None
    at: dict[Side, Span]


def _functions(x: _Ctx, ps: PieceSet) -> dict[str, list[_Fn]]:
    """Local file -> its functions. One the change moves to another file stands in both, on one side each."""
    cl_of = {p.id: p.cl for p in ps.pieces}
    part_of = {x.im.nodes[n].key: pid for n, pid in ps.node_piece.items()}
    out: dict[str, dict[str, _Fn]] = defaultdict(dict)
    for side, fns in (("before", x.fb), ("after", x.fa)):
        for key, f in fns.items():
            pid = part_of.get(key)
            fn = out[f.file].setdefault(key, _Fn(pid, cl_of.get(pid), {}))
            fn.at[side] = (f.start_line, f.end_line)
    return {path: list(fns.values()) for path, fns in out.items()}


def as_lines(fc: FileChange) -> FileChange:
    """The file with each text as the diff's own lines, so that a changelist which only changes line endings changes nothing."""
    def plain(text: str) -> str:
        return "".join(row + "\n" for row in linediff.lines(text))
    return fc.model_copy(update={
        "before": plain(fc.before), "after": plain(fc.after),
        "per_cl": [PerClText(cl=p.cl, before=plain(p.before), after=plain(p.after)) for p in fc.per_cl]})


def _line_cls(x: _Ctx, fc: FileChange) -> dict[Side, list[int | None]]:
    """The changelist that removed (before) or wrote (after) each line, as `gates.line_cl` finds it: the file's one
    changelist, else what a walk of its changelists records. The walk breaks lines at a newline only and compares them
    with their carriage returns, so it is given each text as the diff's own lines: a changelist that only changes line
    endings then changes nothing, as in the diff."""
    cls = {p.cl for p in fc.per_cl} or {m.cl for m in x.c.cs.cls}
    if len(cls) == 1 or not fc.per_cl:
        only = next(iter(cls)) if len(cls) == 1 else None
        return {"before": [only] * len(linediff.lines(fc.before)), "after": [only] * len(linediff.lines(fc.after))}
    fl = walk(as_lines(fc))
    return {"before": fl.removed, "after": fl.wrote}


def _alike(old: list[list[str]], new: list[list[str]]) -> dict[int, int]:
    """Old block -> the new one that replaces it, by their rows: the most alike first, never crossing another pair.
    Words are compared, not characters: any two comments share their marks and many letters."""
    if len(old) * len(new) > MAX_PAIRS:
        return {}
    a, b = ([_WORD.findall("\n".join(rows[:BLOCK_WORDS]))[:BLOCK_WORDS] for rows in side] for side in (old, new))
    found = []
    for j, words in enumerate(b):
        sm = difflib.SequenceMatcher(None, b=words, autojunk=False)
        for i, was in enumerate(a):
            sm.set_seq1(was)
            if was and words and sm.quick_ratio() >= ALIKE and (k := sm.ratio()) >= ALIKE:
                found.append((-k, i, j))
    out: dict[int, int] = {}
    for _, i, j in sorted(found):
        if all((i < p and j < q) or (i > p and j > q) for p, q in out.items()):
            out[i] = j
    return out


class _Near:
    """Some changed functions of one side of a file, to find the one nearest to a span."""

    def __init__(self, side: Side, fns: list[_Fn]):
        self.side = side
        self.by_start = sorted(fns, key=lambda f: f.at[side][0])
        self.by_end = sorted(fns, key=lambda f: f.at[side][1])
        self.starts = [f.at[side][0] for f in self.by_start]
        self.ends = [f.at[side][1] for f in self.by_end]

    def part(self, first: int, last: int) -> str:
        """Its part. Of two functions as near, the one below: a comment introduces what follows it."""
        i, j = bisect.bisect_right(self.starts, last), bisect.bisect_left(self.ends, first)
        if j < len(self.ends) and self.by_end[j].at[self.side][0] <= last:
            return self.by_end[j].part                      # it meets the span
        above = first - self.ends[j - 1] if j else None
        below = self.starts[i] - last if i < len(self.starts) else None
        if above is None or (below is not None and below <= above):
            return self.by_start[i].part
        return self.by_end[j - 1].part


class _File:
    """Who owns each changed line of one file."""

    def __init__(self, fns: list[_Fn], held: list[tuple[str, int | None, bool]]):
        self.changed = sorted((f for f in fns if f.part), key=lambda f: min(f.at.values()))
        self.held = held              # the pieces of the file: (id, changelist, whether it is declarations)
        self.decls = [(p, cl) for p, cl, is_decl in held if is_decl]
        self.inside: dict[Side, dict[int, str | None]] = {"before": {}, "after": {}}   # line -> its function's part
        for f in sorted(fns, key=lambda f: (f.part is not None, min(a - b for a, b in f.at.values()))):
            for side, (a, b) in f.at.items():               # the innermost changed function is written last
                self.inside[side].update(dict.fromkeys(range(a, b + 1), f.part))
        self.near: dict[int | None, dict[Side, _Near]] = {cl: self._sides([f for f in self.changed if f.cl == cl])
                                                          for cl in {f.cl for f in self.changed}}
        self.any = self._sides(self.changed)

    @staticmethod
    def _sides(fns: list[_Fn]) -> dict[Side, _Near]:
        return {side: _Near(side, there) for side in ("before", "after") if (there := [f for f in fns if side in f.at])}

    def owners(self, edit: dict[Side, Span], cls: dict[Side, list[int | None]],
               rows: dict[Side, list[str]]) -> dict[Side, list[str]]:
        """The part owning each line of an edit, in a file some piece holds. `edit` is the lines it takes up on each
        side (first after last where it takes none), `cls` and `rows` their changelists and text. Lines no function or
        declarations hold go by block, consecutive lines of one changelist, so that a comment stays whole; a block goes
        where the one that rewords it goes."""
        out: dict[Side, list[str | None]] = {}
        blocks: dict[int | None, dict[Side, list[Span]]] = defaultdict(lambda: {"before": [], "after": []})
        for side, (first, _) in edit.items():
            out[side] = [self._holder(side, n, cl) for n, cl in enumerate(cls[side], first)]
            n = first
            for (cl, pid), same in groupby(zip(cls[side], out[side], strict=True)):
                last = n + len(list(same)) - 1
                if pid is None:
                    blocks[cl][side].append((n, last))
                n = last + 1

        def at(side: Side, block: Span) -> slice:
            return slice(block[0] - edit[side][0], block[1] - edit[side][0] + 1)
        for cl, of in blocks.items():
            for side in ("after", "before"):
                for block in of[side]:
                    out[side][at(side, block)] = [self._nearest(side, block, edit, cl)] * (block[1] - block[0] + 1)
            old, new = ([rows[side][at(side, b)] for b in of[side]] for side in ("before", "after"))
            for i, j in _alike(old, new).items():
                was, now = of["before"][i], of["after"][j]
                out["before"][at("before", was)] = [out["after"][at("after", now)][0]] * (was[1] - was[0] + 1)
        return out

    def _holder(self, side: Side, n: int, cl: int | None) -> str | None:
        """The part of the changed function holding line n or, outside functions, of the file's declarations."""
        if n in self.inside[side]:
            return self.inside[side][n]
        return next((p for p, c in self.decls if c == cl), self.decls[0][0]) if self.decls else None

    def _nearest(self, side: Side, block: Span, edit: dict[Side, Span], cl: int | None) -> str:
        """The part of the changed function nearest to a block, one of its changelist first. Only when none of those
        stands on the block's side is it measured on the other, from where the edit stands there."""
        near = self.near.get(cl) or self.any
        if side in near:
            return near[side].part(*block)
        for there, fns in near.items():
            return fns.part(*edit[there])
        return next((p for p, c, _ in self.held if c == cl), self.held[0][0])


def split_change(x: _Ctx, ps: PieceSet, ss: StorySet) -> tuple[list[Part], list[Run]]:
    """The parts of the change, the pieces first and then each file no piece holds, and its changed lines as runs, by
    file and place. A changed line goes to the first of: the changed function holding it; outside functions, the file's
    declarations, those of its changelist first; the changed function of the file nearest to the line's block, one of
    its changelist first; the file itself."""
    fns = _functions(x, ps)
    held: dict[str, list[tuple[str, int | None, bool]]] = defaultdict(list)
    for p in ps.pieces:
        for f in p.files:
            held[f].append((p.id, p.cl, p.kind == "declarations"))
    story_of = {pid: s.id for s in ss.stories for pid in s.pieces}
    parts = [Part(id=p.id, cls=[p.cl] if p.cl is not None else [], files=[rel_path(x, f) for f in p.files],
                  names=p.names or [x.label(n) for n in p.nodes], story=story_of.get(p.id), kind=p.kind)
             for p in ps.pieces]
    by_id = {p.id: p for p in parts}
    runs: list[Run] = []
    # a file outside the client's view has no local path: it goes by its depot path
    for path, fc in sorted(((rel_path(x, f.local) or f.depot, f) for f in x.c.cs.files), key=lambda t: t[0]):
        file = _File(fns.get(fc.local, []), held.get(fc.local, []))
        alone = None
        if not file.held and not file.changed:
            alone = Part(id=f"X{len(parts) - len(ps.pieces) + 1}", cls=sorted({s.cl for s in fc.per_cl}), files=[path],
                         names=[], kind="file")
            parts.append(alone)
            by_id[alone.id] = alone
        elif not file.held and linediff.lines(fc.before) == linediff.lines(fc.after):
            by_id[file.changed[0].part].files.append(path)      # no line to place it by, only a function it held
        rows = {"before": linediff.lines(fc.before), "after": linediff.lines(fc.after)}
        cls = _line_cls(x, fc)
        for tag, i1, i2, j1, j2 in linediff.opcodes(fc.before, fc.after):
            if tag == "equal":
                continue
            edit = {"before": (i1 + 1, i2), "after": (j1 + 1, j2)}
            wrote = {"before": cls["before"][i1:i2], "after": cls["after"][j1:j2]}
            text = {"before": rows["before"][i1:i2], "after": rows["after"][j1:j2]}
            owners = {s: [alone.id] * len(c) for s, c in wrote.items()} if alone else file.owners(edit, wrote, text)
            for side, (n, _) in edit.items():
                for (cl, pid), same in groupby(zip(wrote[side], owners[side], strict=True)):
                    k = len(list(same))
                    runs.append(Run(path=path, side=side, first=n, last=n + k - 1, cl=cl, part=pid,
                                    rows=rows[side][n - 1:n - 1 + k]))
                    n += k
    for r in runs:
        p = by_id[r.part]
        p.cls = sorted({*p.cls, r.cl} - {None})
        p.files.append(r.path)
    for p in parts:
        p.files = sorted(set(p.files))
    return parts, runs
