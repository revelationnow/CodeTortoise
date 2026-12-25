"""The change as parts, and which part owns each changed line (spec 2026-12-24-guided-read §5.2: every changed function,
declaration and other changed file is in exactly one batch). Batches group whole parts, so a line with one part has one
batch. Rules only, no AI.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import groupby, zip_longest
from typing import Literal

from pydantic import BaseModel, Field

from codetortoise import linediff
from codetortoise.board import _Ctx
from codetortoise.pieces import PieceSet
from codetortoise.reading import rel_path
from codetortoise.sequence import FileLines
from codetortoise.stories import StorySet
from codetortoise.vcs.model import FileChange

Side = Literal["before", "after"]
Span = tuple[int, int]                # first and last line, 1-based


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


def _line_cls(x: _Ctx, fc: FileChange, side: Side, walked: FileLines | None) -> list[int | None]:
    """The changelist that wrote (after) or removed (before) each line of one side, as `gates.line_cl` finds it: the
    walk's record for a file several changelists edit, else the file's one changelist. The walk breaks lines at a newline
    only, so a row of it holding a lone carriage return is several lines here; it can't say which of them a changelist
    touched, so they get None."""
    text = fc.before if side == "before" else fc.after
    if walked is None:
        cls = {p.cl for p in fc.per_cl} or {m.cl for m in x.c.cs.cls}
        return [next(iter(cls)) if len(cls) == 1 else None] * len(linediff.lines(text))
    out: list[int | None] = []
    for row, cl in zip(text.split("\n"), walked.removed if side == "before" else walked.wrote, strict=False):
        n = len(linediff.lines(row + "\n"))
        out += [cl if n == 1 else None] * n
    return out


def _gap(a: Span, b: Span) -> int:
    """How many lines apart two spans are, 0 when they meet."""
    return max(a[0] - b[1], b[0] - a[1], 0)


class _File:
    """Who owns each changed line of one file."""

    def __init__(self, fns: list[_Fn], held: list[tuple[str, int | None, bool]]):
        self.fns = sorted(fns, key=lambda f: min(f.at.values()))
        self.held = held              # the pieces of the file: (id, changelist, whether it is declarations)

    def owners(self, edit: dict[Side, Span], cls: dict[Side, list[int | None]]) -> dict[Side, list[str]]:
        """The part owning each line of an edit, in a file some piece holds. `edit` is the lines it takes up on each side
        (first after last where it takes none), `cls` the changelist of each. Lines no function or declarations hold go
        by block, consecutive lines of one changelist, so that a comment stays whole; a block that another replaces goes
        where its replacement goes, so that a rewording stays whole too."""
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
        for cl, of in blocks.items():
            for old, new in zip_longest(of["before"], of["after"]):
                pid = self._nearest("after", new, edit, cl) if new else self._nearest("before", old, edit, cl)
                for side, block in (("before", old), ("after", new)):
                    if block:
                        lo, hi = (n - edit[side][0] for n in block)
                        out[side][lo:hi + 1] = [pid] * (hi - lo + 1)
        return out

    def _holder(self, side: Side, n: int, cl: int | None) -> str | None:
        """The part of the changed function holding line n or, outside functions, of the file's declarations."""
        inside = [f for f in self.fns if side in f.at and f.at[side][0] <= n <= f.at[side][1]]
        changed = [f for f in inside if f.part]
        if changed:
            return min(changed, key=lambda f: f.at[side][1] - f.at[side][0]).part       # the innermost
        decls = [(p, c) for p, c, is_decl in self.held if is_decl]
        if decls and not inside:
            return next((p for p, c in decls if c == cl), decls[0][0])
        return None

    def _nearest(self, side: Side, block: Span, edit: dict[Side, Span], cl: int | None) -> str:
        """The part of the changed function nearest to a block, one of its changelist first; of two as near, the one that
        follows it, which a comment introduces. A function that is only on the other side is measured from where the edit
        stands there."""
        def far(f: _Fn) -> tuple[int, bool]:
            there = side if side in f.at else next(iter(f.at))
            here = block if there == side else edit[there]
            return _gap(here, f.at[there]), f.at[there][0] <= here[1]        # False, a function below, comes first
        fns = [f for f in self.fns if f.part]
        near = [f for f in fns if f.cl == cl] or fns
        if near:
            return min(near, key=far).part
        return next((p for p, c, _ in self.held if c == cl), self.held[0][0])


def split_change(x: _Ctx, ps: PieceSet, ss: StorySet, lines: dict[str, FileLines]) -> tuple[list[Part], list[Run]]:
    """The parts of the change, the pieces first and then each file no piece holds, and its changed lines as runs, by
    file and place. A changed line goes to the first of: the changed function holding it; outside functions, the file's
    declarations, those of its changelist first; the changed function of the file nearest to the line's block, one of its
    changelist first; the file itself. `lines` is `sequence.file_lines` of the change set."""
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
        if not file.held and not any(f.part for f in file.fns):
            alone = Part(id=f"X{len(parts) - len(ps.pieces) + 1}", cls=sorted({s.cl for s in fc.per_cl}), files=[path],
                         names=[], kind="file")
            parts.append(alone)
            by_id[alone.id] = alone
        rows = {"before": linediff.lines(fc.before), "after": linediff.lines(fc.after)}
        cls = {side: _line_cls(x, fc, side, lines.get(fc.depot)) for side in rows}
        for tag, i1, i2, j1, j2 in linediff.opcodes(fc.before, fc.after):
            if tag == "equal":
                continue
            edit = {"before": (i1 + 1, i2), "after": (j1 + 1, j2)}
            wrote = {"before": cls["before"][i1:i2], "after": cls["after"][j1:j2]}
            owners = {s: [alone.id] * len(c) for s, c in wrote.items()} if alone else file.owners(edit, wrote)
            for side, (n, _) in edit.items():
                for (cl, pid), same in groupby(zip(wrote[side], owners[side], strict=True)):
                    k = len(list(same))
                    runs.append(Run(path=path, side=side, first=n, last=n + k - 1, cl=cl, part=pid,
                                    rows=rows[side][n - 1:n - 1 + k]))
                    n += k
    for r in runs:
        p = by_id[r.part]
        p.cls = sorted({*p.cls, r.cl} - {None})
        p.files = sorted({*p.files, r.path})
    return parts, runs
