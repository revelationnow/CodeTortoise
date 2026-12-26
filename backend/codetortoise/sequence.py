"""CLs as a sequence (spec 2026-10-07-review-reading-phase2 §4): for a file several CLs of a review edit, which CL wrote
each line of its final text, which CL removed each base line, and which later CL rewrote lines an earlier one added."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from pydantic import BaseModel, Field

from codetortoise.facts.model import Function
from codetortoise.linediff import matched_opcodes
from codetortoise.vcs.model import ChangeSet, FileChange


class Gap(BaseModel):
    """A CL outside the review changed `file` between review CLs `after_cl` and `before_cl` — or, with `same_base`,
    `before_cl` was made against the base, not on top of `after_cl` (two CLs shelved against one revision)."""
    file: str
    after_cl: int
    before_cl: int
    same_base: bool = False


class Rewrite(BaseModel):
    """CL `by` replaced or deleted `lines` lines CL `of` added to `file` (a depot path); `line` is the first final line
    written in their place and `function` the function holding it (None when nothing of `by` stands there)."""
    by: int
    of: int
    file: str
    function: str | None = None
    lines: int
    line: int | None = None


class FileLines(BaseModel):
    depot: str
    local: str = ""
    wrote: list[int | None] = Field(default_factory=list)      # per final line: the CL that wrote it
    over: list[int | None] = Field(default_factory=list)       # per final line: the earlier CL whose lines it replaced
    removed: list[int | None] = Field(default_factory=list)    # per base line: the CL that removed it
    rewritten: dict[int, dict[int, int]] = Field(default_factory=dict)  # [cl a][its after line m] = the CL replacing it
    replaced: list[tuple[int, int, int, int | None]] = Field(default_factory=list)  # (a, m, by, final line in its place)
    near: list[int | None] = Field(default_factory=list)   # per replaced row: its final line, or above a pure deletion
    gaps: list[Gap] = Field(default_factory=list)


class ClLines(BaseModel):
    """Where the lines of one CL's own two texts are: runs of (its line, that line in the review's text, how many follow each
    other). `new`: of its after text, in the final text; `old`: of its before text, in the base. A line in no run isn't there."""
    new: list[tuple[int, int, int]] = Field(default_factory=list)
    old: list[tuple[int, int, int]] = Field(default_factory=list)


@dataclass
class _Line:
    id: int
    origin: tuple[int, int] | None      # (CL, line in that CL's after text); None: the base or outside the review
    over: int | None
    base: int | None                    # its line in the base text, while it is still the base's


def _split(text: str) -> list[str]:
    """Lines as the browser's diff counts them (`codeRows.ts`): split on "\n" only, so a form feed or lone CR stays
    inside its line and line n here is row n there."""
    lines = text.split("\n")
    return lines[:-1] if lines and lines[-1] == "" else lines


def walk(fc: FileChange) -> FileLines:
    """Walk the file's CLs in order (§4.2): each CL's diff from its before to its after moves the lines' origins along;
    a CL whose before is not the previous after had an outside change first (a gap, whose lines carry no CL)."""
    return _walk(fc)[0]


def line_maps(fc: FileChange) -> dict[int, ClLines]:
    """Where the lines of each CL's texts are in the review's, by that walk: a comment made on one is found on the other."""
    return _walk(fc)[1]


def _runs(pairs: list[tuple[int, int]]) -> list[tuple[int, int, int]]:
    out: list[tuple[int, int, int]] = []
    for m, n in pairs:
        if out and (m, n) == (out[-1][0] + out[-1][2], out[-1][1] + out[-1][2]):
            out[-1] = (*out[-1][:2], out[-1][2] + 1)
        else:
            out.append((m, n, 1))
    return out


def _walk(fc: FileChange) -> tuple[FileLines, dict[int, ClLines]]:
    cur = base = _split(fc.before)
    ids = iter(range(1 << 62))
    attrs = [_Line(next(ids), None, None, i) for i in range(len(cur))]
    removed: list[int | None] = [None] * len(cur)
    rewritten: dict[int, dict[int, int]] = defaultdict(dict)
    events: list[tuple[int, int, int, int | None, int | None]] = []   # (a, m, by, first put id, id where it happened)
    succ: dict[int, int] = {}                                 # a replaced line's id → the first line put in its place
    gaps: list[Gap] = []
    prev: int | None = None
    texts: dict[int, tuple[list[_Line], list[_Line]]] = {}    # each CL's before and after, as lines

    def apply(new: list[str], cl: int | None) -> None:
        nonlocal cur, attrs
        out: list[_Line] = []
        for tag, i1, i2, j1, j2 in matched_opcodes(cur, new):
            if tag == "equal":
                out += attrs[i1:i2]
                continue
            gone = attrs[i1:i2]
            put = [_Line(next(ids), (cl, j + 1) if cl is not None else None, None, None) for j in range(j1, j2)]
            if cl is not None:
                earlier = [g.origin[0] for g in gone if g.origin is not None]
                for p in put:
                    p.over = max(earlier) if earlier else None
                for g in gone:
                    if g.origin is not None:
                        rewritten[g.origin[0]][g.origin[1]] = cl
                        events.append((g.origin[0], g.origin[1], cl, put[0].id if put else None,
                                       put[0].id if put else out[-1].id if out else None))
                    elif g.base is not None:
                        removed[g.base] = cl
            for g in gone:
                if put:
                    succ[g.id] = put[0].id
            out += put
        cur, attrs = new, out

    for st in sorted(fc.per_cl, key=lambda s: s.cl):
        before = _split(st.before)
        if before != cur:
            if prev is not None:
                gaps.append(Gap(file=fc.depot, after_cl=prev, before_cl=st.cl, same_base=before == base))
            apply(before, None)
        was = attrs
        apply(_split(st.after), st.cl)
        texts[st.cl] = (was, attrs)
        prev = st.cl
    at = {a.id: i + 1 for i, a in enumerate(attrs)}

    def stands(i: int | None) -> int | None:
        """Where line `i` stands in the final text — or, when a later CL replaced it, what replaced it (review M9)."""
        while i is not None and i not in at:
            i = succ.get(i)
        return at.get(i) if i is not None else None
    maps = {cl: ClLines(new=_runs([(m, at[a.id]) for m, a in enumerate(new, 1) if a.id in at]),
                        old=_runs([(m, a.base + 1) for m, a in enumerate(old, 1) if a.base is not None]))
            for cl, (old, new) in texts.items()}
    lines = FileLines(depot=fc.depot, local=fc.local, wrote=[a.origin[0] if a.origin else None for a in attrs],
                      over=[a.over for a in attrs], removed=removed, rewritten=dict(rewritten),
                      replaced=[(a, m, by, stands(put)) for a, m, by, put, _ in events],
                      near=[stands(here) for *_, here in events], gaps=gaps)
    return lines, maps


def _holding(fns: list[Function], local: str, line: int | None) -> str | None:
    """The innermost function of `local` whose lines hold `line`."""
    if line is None:
        return None
    inside = [f for f in fns if f.file == local and f.start_line <= line <= f.end_line]
    return min(inside, key=lambda f: f.end_line - f.start_line).qualname if inside else None


def rewrites(lines: dict[str, FileLines], fns: list[Function]) -> list[Rewrite]:
    """The review's rewrites (§4.3), one per file, CL pair and function; `fns` are the after facts' functions."""
    rows: dict[tuple[str, int, int, str | None], Rewrite] = {}
    for depot, fl in lines.items():
        for a, _, by, line in fl.replaced:
            fn = _holding(fns, fl.local, line)
            r = rows.setdefault((depot, by, a, fn), Rewrite(by=by, of=a, file=depot, function=fn, lines=0, line=line))
            r.lines += 1
            if line is not None and (r.line is None or line < r.line):
                r.line = line
    return sorted(rows.values(), key=lambda r: (r.file, r.of, r.by, r.line or 0, r.function or ""))


def file_lines(cs: ChangeSet) -> dict[str, FileLines]:
    """Each file more than one CL of the change set touches, walked; a file one CL touches needs no walk (§4.1)."""
    return {f.depot: walk(f) for f in cs.files if len({p.cl for p in f.per_cl}) > 1}
