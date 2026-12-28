"""Everything the explanation of one batch may rest on (spec 2026-12-24-guided-read §5.3, §7), gathered by rules: its old
and new code, what the change does that other code may notice, the places that notice, the open checks, and what is known
for certain about all callers or readers. A model picks from these by id; what isn't here can't be cited."""
from __future__ import annotations

import fnmatch
import re
from collections import defaultdict
from collections.abc import Collection, Iterable
from typing import Literal

from pydantic import BaseModel, Field

from codetortoise import linediff
from codetortoise.board import _Ctx, is_test_path
from codetortoise.cparse import is_header, norm_ws
from codetortoise.detectors.base import Finding
from codetortoise.gates import Sources
from codetortoise.guided.gaps import Gap
from codetortoise.guided.model import Batch, Point, Reason, Snippet
from codetortoise.guided.parts import Part, Run, Side
from codetortoise.guided.places import Cause, Place, declaration_key, joins
from codetortoise.guided.stacks import Stack
from codetortoise.reading import Check, Reading, rel_path
from codetortoise.sequence import FileLines

WHOLE = 80                            # a changed function of at most this many lines is shown whole
NEAR = 12                             # in a longer one, the lines kept each side of a change
HEAD = 3                              # and those kept from its start
AROUND = 3                            # lines kept round a place, and round a change outside functions
SMALL = 40                            # a function that holds a place is shown whole up to this many lines
COMMENT = 40                          # so is a comment that an excerpt meets; a longer one from or to the end of a sentence
SIGNATURE = 10                        # lines a declaration may start above its changed line
LONG_CALL = 8                         # lines of a place's own expression that are kept
REWRITES = 12                         # rewritten lines told
NAMED = 3                             # names in a fixed sentence
NOT_KNOWN = ("untested", "ask")       # checks that are gaps, not places to look at


class Coverage(BaseModel):
    """Something known about all callers or readers, or all old return values: what "nobody", "never" and "always" need."""
    id: str                           # "A1"
    kind: Literal["callers", "returns", "reads"]
    about: str                        # the node id of the function or field
    names: list[str]                  # its full name: a sentence it covers has to name it
    text: str


class ChapterFacts(BaseModel):
    """What one batch's prompt is made of and its answer is checked against."""
    batch: Batch                      # with its changelists' texts, the authors' own words
    context: str = ""                 # what the review's owner says the change is for
    why: list[Reason] = Field(default_factory=list)        # why the change exists: R1… in the prompt
    gaps: list[Gap] = Field(default_factory=list)          # what the descriptions leave unsaid of that
    silent: bool = False                                   # when `why` is empty: nobody says why, so far as is known
    code: list[Snippet] = Field(default_factory=list)      # C1…: the old and new code of its changes
    extra: dict[str, list[int]] = Field(default_factory=dict)        # the lines of `code` and `around` that only complete a
                                                           # comment, by snippet: the first to go when a prompt is too long
    whole: list[str] = Field(default_factory=list)         # the changed functions whose new code is there from end to end
    causes: list[Cause] = Field(default_factory=list)      # E1…
    new_type: list[str] = Field(default_factory=list)      # those that change a function's return type: a changed signature
                                                           # or declaration is about the result only then
    places: list[Place] = Field(default_factory=list)      # L1…, one of each shape first
    around: list[Snippet] = Field(default_factory=list)    # the lines round each place, under the place's id
    fuller: list[Snippet] = Field(default_factory=list)    # the whole function round a place, where it is small and not in `code`
    behind: list[Snippet] = Field(default_factory=list)    # H1…: code the change leaves alone and its story runs through
                                                           # (`background.py`); those with one id are of one function
    behind_left: list[str] = Field(default_factory=list)   # what of it isn't there: "7 more places that read `errors`"
    names: dict[str, str] = Field(default_factory=dict)    # a cause's `node` or `field`, or a place's `about` -> its name
    rewritten: list[str] = Field(default_factory=list)     # lines of one changelist that a later one replaces
    offered: list[Check] = Field(default_factory=list)     # K1…: the open checks a connection or point may name
    unknown: list[Check] = Field(default_factory=list)     # those for "Not known", their text as the reader sees it
    covered: list[Coverage] = Field(default_factory=list)  # A1…
    uncalled: dict[str, bool] = Field(default_factory=dict)          # the batch's functions that nothing outside tests calls, by
                                                           # name; True: a test does. One whose callers may not all be known, or
                                                           # that is there for others to call, isn't here
    touched: dict[str, list[tuple[int, int]]] = Field(default_factory=dict)        # by path: the new lines that the whole review
                                                           # changes, first and last of each edit
    texts: dict[str, tuple[list[str], list[str]]] = Field(default_factory=dict)    # by path: every line of each file above, old and
                                                           # new. For animated scenes, which number unchanged lines in both
    stacks: list[Stack] = Field(default_factory=list)      # S1…: the calls that lead to the functions shown, also for scenes

    def place(self, pid: str | None) -> Place | None:
        return next((p for p in self.places if p.id == pid), None)

    def cause(self, cid: str) -> Cause | None:
        return next((c for c in self.causes if c.id == cid), None)

    def joins(self, c: Cause, p: Place) -> bool:
        """`places.joins`, by the place's own `via`."""
        return joins(c, p, self.place(p.via))


# ------------------------------------------------------------------ checks
def _home(k: Check, reading: Reading, parts: list[Part], node_part: dict[str, str]) -> str:
    """The one part a check belongs to: its changed function's; else, of its story's parts (or its group's), the one
    changing the file it is about; else the first of them."""
    if k.related in node_part:
        return node_part[k.related]
    group = next((t for t in reading.threads if t.id == k.thread), None)
    stories = [k.story] if k.story else group.stories if group is not None else []
    pool = [p for p in parts if p.story in stories] or parts
    about = {k.path, k.key.split("|")[3].split("#")[0] if k.key.count("|") >= 3 else ""}    # a header's row names it last
    return next((p for p in pool if about & set(p.files)), pool[0]).id


def _listed(names: list[str]) -> str:
    names = list(dict.fromkeys(names))
    shown = [f"`{n}`" for n in names[:NAMED]] + ([f"{len(names) - NAMED} more"] if len(names) > NAMED else [])
    return ", ".join(shown[:-1]) + " and " + shown[-1] if len(shown) > 1 else "".join(shown)


def no_test_line(names: list[str]) -> str:
    """What is said of the functions that no test calls: tests may still reach them through others."""
    if len(names) == 1:
        return f"No test calls {names[0]} directly."
    return "No test calls these directly: " + ", ".join(names[:NAMED]) + (
        f" and {len(names) - NAMED} more" if len(names) > NAMED else "") + "."


def function_of(k: Check) -> str:
    """The function an "untested" check is about, in backticks as its text names it."""
    m = re.search(r"`[^`]+`", k.text)
    return m.group() if m else k.text


def _untied(k: Check, batch: Batch, reading: Reading, parts: list[Part]) -> str:
    """An "ask" row in the reader's words. It is about one group of changes: when the batch isn't that very group, the
    sentence names it, since the batch's other changes may well be tied to something."""
    group = next((t for t in reading.threads if t.id == k.thread), None)
    mine = [p for p in parts if group is not None and p.story in group.stories]
    if not mine or {p.id for p in mine} == set(batch.parts):
        return "Nothing in the code ties these changes to the rest of the review."
    named = _listed([n for p in mine for n in p.names] or [f for p in mine for f in p.files])
    return f"Nothing in the code ties the changes to {named} to the rest of the review."


def chapter_checks(batch: Batch, reading: Reading, findings: list[Finding], parts: list[Part],
                   node_part: dict[str, str]) -> tuple[list[Check], list[Check]]:
    """The batch's open checks: those to offer, and those for "Not known", worded for the reader. `parts` are all of the
    change's, so that each check is in exactly one batch; `node_part` is `PieceSet.node_piece`. A finding a model judged
    Confirm is in neither (§5.4), nor is one that can't be found: nothing says it wasn't judged."""
    judged = {f.id: f.verdict for f in findings}
    offered, unknown = [], []
    for k in reading.checks:
        if k.kind == "cleared" or judged.get(k.finding) == "needs_review" or k.kind == "confirm" and k.finding not in judged:
            continue
        if not parts or _home(k, reading, parts, node_part) not in batch.parts:
            continue
        if k.kind == "ask":
            unknown.append(k.model_copy(update={"text": _untied(k, batch, reading, parts)}))
        elif k.kind in NOT_KNOWN:
            unknown.append(k.model_copy(update={"text": k.text.rstrip(".") + "."}))
        else:
            offered.append(k)
    return offered, unknown


# ------------------------------------------------------------------ comments
_C_FILE = re.compile(r"\.(?:c|h|cc|cpp|cxx|hh|hpp|hxx|inc|inl|ipp|m|mm)$", re.I)
_STOPS = re.compile(r"[.!?:][\"')\]]*\s*(?:\*/)?\s*$|^[\s/*#]*$")     # a comment's line that ends a sentence, or says nothing


def _comments(rows: list[str], path: str) -> list[tuple[int, int]]:
    """The first and last line number of each run of lines that hold nothing but a comment."""
    lines, inside, hashes = [], False, not _C_FILE.search(path)
    for n, row in enumerate(rows, 1):
        t = row.strip()
        if inside:
            lines.append(n)
            inside = "*/" not in t
        elif t.startswith("//") or hashes and t.startswith("#"):
            lines.append(n)
        elif t.startswith("/*") and ("*/" not in t[2:] or t.endswith("*/")):
            lines.append(n)
            inside = "*/" not in t[2:]
        elif not hashes and t.rfind("/*") > max(t.rfind("*/"), t.rfind("//")) and t.count('"') % 2 == 0:
            inside = True                                  # it starts behind code: the lines that go on with it count
    out: list[tuple[int, int]] = []
    for n in lines:
        if out and out[-1][1] == n - 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return out


def _completed(keep: set[int], starts: Iterable[int], rows: list[str], path: str) -> set[int]:
    """The lines that complete the comments `keep` cuts, and the comment right above each declaration in `starts`."""
    out: set[int] = set()
    starts = set(starts)
    for a, b in _comments(rows, path):
        here = [n for n in range(a, b + 1) if n in keep]
        if b + 1 in starts and not here:
            here = [b]
        if not here:
            continue
        first, last = here[0], here[-1]
        if b - a < COMMENT:
            first, last = a, b
        else:
            while first > a and not _STOPS.search(rows[first - 2]):
                first -= 1
            while last < b and not _STOPS.search(rows[last - 1]):
                last += 1
        out.update(range(first, last + 1))
    return out - keep


def _start_of(rows: list[str], n: int, comments: set[int]) -> int:
    """The line a declaration outside functions starts on, from one of its lines."""
    for _ in range(SIGNATURE):
        above = rows[n - 2].strip() if n > 1 else ""
        if not above or n - 1 in comments or above.endswith((";", "{", "}", ":")) or above.startswith("#"):
            break
        n -= 1
    return n


# ------------------------------------------------------------------ code
class _Rows:
    """Each changed file's lines on both sides, and what the review did to them."""

    def __init__(self, x: _Ctx, src: Sources, batch: Batch, runs: list[Run]):
        self.x, self.src = x, src
        self.files = {rel_path(x, f.local) or f.depot: f for f in x.c.cs.files}
        self.cl: dict[tuple[str, Side], dict[int, int | None]] = defaultdict(dict)      # changed line -> its changelist
        self.mine: dict[tuple[str, Side], set[int]] = defaultdict(set)
        for r in runs:
            for n in range(r.first, r.last + 1):
                self.cl[(r.path, r.side)][n] = r.cl
                if r.part in batch.parts:
                    self.mine[(r.path, r.side)].add(n)

    def text(self, path: str, side: Side) -> list[str]:
        fc = self.files.get(path)
        if fc is not None:
            return linediff.lines(getattr(fc, side))
        root = self.x.c.root.rstrip("/")
        return self.src.rows(path if path.startswith("/") or not root else f"{root}/{path}")

    def cut(self, sid: str, path: str, side: Side, first: int, last: int, label: str = "") -> Snippet:
        rows = self.text(path, side)
        first, last = max(first, 1), min(last, len(rows))
        cl, mine = self.cl[(path, side)], self.mine[(path, side)]
        lines = range(first, last + 1)
        return Snippet(id=sid, path=path, side=side, first=first, rows=rows[first - 1:last], cls=[cl.get(n) for n in lines],
                       changed=[n for n in lines if n in mine], others=[n for n in lines if n in cl and n not in mine],
                       label=label)

    def functions(self, side: Side) -> dict[str, tuple[str, int, int, str]]:
        """Key -> (file, first line, last line, name) of the functions in the changed files."""
        fns = self.x.fb if side == "before" else self.x.fa
        return {k: (path, f.start_line, f.end_line, f.qualname) for k, f in fns.items()
                if (path := rel_path(self.x, f.file)) in self.files}


def _spans(lines: Iterable[int]) -> list[tuple[int, int]]:
    """Runs of line numbers. A single line between two of them is not left out."""
    spans: list[list[int]] = []
    for n in sorted(lines):
        if spans and n - spans[-1][1] <= 2:
            spans[-1][1] = n
        else:
            spans.append([n, n])
    return [(a, b) for a, b in spans]


def _code(rows: _Rows) -> tuple[list[Snippet], list[str], dict[str, list[int]]]:
    """The batch's changes with what is round them: a changed function whole, or its start and the lines near each change
    when it is long; elsewhere a few lines. A function's old code is given only where the batch removes lines of it: else
    the old code is the new without its added lines. Comments are not cut in the middle of a sentence, and one right above a
    changed declaration is given with it. Also the functions whose new code is whole, and the lines there for a comment only."""
    keep: dict[tuple[str, Side], set[int]] = defaultdict(set)
    names: dict[tuple[str, Side], list[tuple[int, str]]] = defaultdict(list)
    fns: dict[Side, dict] = {"before": rows.functions("before"), "after": rows.functions("after")}
    touched: dict[str, set[Side]] = defaultdict(set)
    starts: dict[tuple[str, Side], set[int]] = defaultdict(set)      # of changed functions and declarations
    for side, there in fns.items():
        in_file = defaultdict(list)
        for key, (path, a, b, _) in there.items():
            in_file[path].append((b - a, a, b, key))
        for (path, s), lines in rows.mine.items():
            if s != side:
                continue
            spans, text = sorted(in_file[path]), rows.text(path, side)
            comments = {n for a, b in _comments(text, path) for n in range(a, b + 1)}
            for n in lines:
                inner = next((key for _, a, b, key in spans if a <= n <= b), None)       # the innermost
                if inner is None:
                    keep[(path, side)].update(range(n - AROUND, n + AROUND + 1))
                    if n not in comments:
                        starts[(path, side)].add(_start_of(text, n, comments))
                else:
                    touched[inner].add(side)
    whole: list[str] = []
    for key, sides in touched.items():
        for side in ("before", "after"):
            if key not in fns[side] or side == "before" and side not in sides and key in fns["after"]:
                continue
            path, a, b, name = fns[side][key]
            near = {m for n in rows.mine[(path, side)] if a <= n <= b for m in range(max(a, n - NEAR), min(b, n + NEAR) + 1)}
            if b - a < WHOLE:
                near = set(range(a, b + 1))
                whole += [name] * (side == "after")
            elif near:
                near |= set(range(a, a + HEAD))
            keep[(path, side)] |= near
            if near:
                starts[(path, side)].add(a)
            names[(path, side)].append((a, name))
    out: list[Snippet] = []
    extra: dict[str, list[int]] = {}
    for path, side in sorted(keep, key=lambda t: (t[0], t[1] == "after")):
        text = rows.text(path, side)
        mine = {n for n in keep[(path, side)] if 1 <= n <= len(text)}
        plain = {n for a, b in _spans(mine) for n in range(a, b + 1)}
        spans = _spans(plain | _completed(plain, starts[(path, side)], text, path))
        ends = {key: b for key, (p, _, b, _) in fns[side].items() if p == path}
        for a, b in spans:
            held = [name for start, name in sorted(names[(path, side)]) if start <= b and any(
                e >= a for key, e in ends.items() if fns[side][key][1] == start)]
            out.append(rows.cut(f"C{len(out) + 1}", path, side, a, b, ", ".join(dict.fromkeys(held))))
            if more := [n for n in range(a, b + 1) if n not in plain]:
                extra[out[-1].id] = more
    return out, whole, extra


def _round(rows: _Rows, places: list[Place], whole: list[str]) -> tuple[list[Snippet], list[Snippet], dict[str, list[int]]]:
    """The lines round each place, the whole function where it is small, and which of the former only complete a comment."""
    near, fuller, extra = [], [], {}
    for p in places:
        text = rows.text(p.at.path, "after")
        first = max(1, p.at.line - AROUND)
        last = min(len(text), min(p.at.end_line, p.at.line + LONG_CALL) + AROUND)
        plain = set(range(first, last + 1))
        more = _completed(plain, (), text, p.at.path)
        near.append(rows.cut(p.id, p.at.path, "after", min(plain | more, default=first), max(plain | more, default=last)))
        if more:
            extra[p.id] = sorted(more)
        node = rows.x.im.nodes.get(p.node) if p.node else None
        fn = rows.x.fa.get(node.key) if node is not None else None
        if fn is None or rel_path(rows.x, fn.file) != p.at.path or not fn.start_line <= p.at.line <= fn.end_line:
            continue
        if fn.end_line - fn.start_line < SMALL and not (p.changed and p.label in whole):
            fuller.append(rows.cut(p.id, p.at.path, "after", min(first, fn.start_line), max(last, fn.end_line)))
    return near, fuller, extra


def _texts(rows: _Rows, snippets: list[Snippet]) -> dict[str, tuple[list[str], list[str]]]:
    return {path: (rows.text(path, "before"), rows.text(path, "after")) for path in dict.fromkeys(s.path for s in snippets)}


# ------------------------------------------------------------------ rewritten lines, and what is known of all
def _rewritten(rows: _Rows, batch: Batch, runs: list[Run], lines: dict[str, FileLines]) -> list[str]:
    """What a later changelist did to an earlier one's lines in the batch: with what stands there now only when that later
    one wrote it, else only that the line is gone."""
    owner = {(r.path, n): r.part for r in runs if r.side == "after" for n in range(r.first, r.last + 1)}
    out: list[str] = []
    for depot, fl in lines.items():
        path = rel_path(rows.x, fl.local) or depot
        fc = rows.files.get(path)
        if fc is None or path not in batch.files:
            continue
        texts = {p.cl: linediff.lines(p.after) for p in fc.per_cl}
        now = linediff.lines(fc.after)
        events: dict[tuple[int, int, int | None, int | None], list[str]] = defaultdict(list)
        for i, (a, m, by, line) in enumerate(fl.replaced):
            near = fl.near[i] if i < len(fl.near) else None
            part = owner.get((path, line or near or 0))
            if part is not None and part not in batch.parts or not 0 < m <= len(texts.get(a, ())):
                continue
            wrote = line is not None and line <= len(fl.wrote) and fl.wrote[line - 1] == by
            events[(a, by, line if wrote else None, None if wrote else i)].append(norm_ws(texts[a][m - 1]))
        for (a, by, line, _), old in events.items():
            old = [t for t in old if t]
            if not old:
                continue
            new = []
            for n in range(line or 0, len(fl.wrote) + 1 if line else 0):
                if fl.wrote[n - 1] != by or fl.over[n - 1] != a or n > len(now):
                    break
                new.append(norm_ws(now[n - 1]))
            new = [t for t in new if t]
            if not new:
                out += [f"CL {by} takes out `{t}` (CL {a})" for t in old]
            elif len(old) == len(new) == 1:
                out.append(f"CL {by} replaces `{old[0]}` (CL {a}) with `{new[0]}`")
            else:
                out.append(f"CL {by} replaces {len(old)} line{'s' * (len(old) > 1)} of CL {a}, starting with `{old[0]}`, "
                           f"with {len(new)} line{'s' * (len(new) > 1)}, starting with `{new[0]}`")
    return out[:REWRITES]


def _unread(x: _Ctx, src: Sources, field: str) -> bool:
    """Whether no parsed code outside the tests reads a field by its name, whatever struct it is in. A write that is part
    of a larger expression (`n = p->tx++`) reads it too, so each has to be a statement of its own."""
    name = x.label(field).split("::")[-1]
    word = re.compile(rf"\b{re.escape(name)}\b")
    alone = re.compile(rf"\s*(\+\+|--)?[(*]*[\w.>\-\[\]]*{word.pattern}[\])]*\s*(\+\+|--|([-+*/%&|^]|<<|>>)?=(?!=).*)?;")
    mine = [a for a in x.fields_after if a.field_name == name and not is_test_path(rel_path(x, a.file))]
    rows = [src.line(a.file, a.line) for a in mine]
    return bool(mine) and all(a.mode == "write" for a in mine) and all(alone.match(r) and len(word.findall(r)) == 1 for r in rows)


def _covered(x: _Ctx, src: Sources, causes: list[Cause], complete: Collection[str], names: dict[str, str]) -> list[Coverage]:
    out: list[Coverage] = []

    def add(kind: str, about: str, text: str) -> None:
        if all(a.text != text for a in out):
            out.append(Coverage(id=f"A{len(out) + 1}", kind=kind, about=about, names=[names[about]], text=text))
    for c in causes:
        if c.node in complete:                             # only a function with a cause has its callers listed
            add("callers", c.node, f"every caller of `{names[c.node]}` outside tests is listed")
        if c.kind == "returns" and c.new_value:
            add("returns", c.node, f"before this change, `{names[c.node]}` returned known constants only, and never the "
                                   f"value in `{norm_ws(c.at.text)}`")
        if c.field is not None and _unread(x, src, c.field):
            add("reads", c.field, f"no code outside tests reads `{names[c.field]}` by name, in the code this "
                                "review has read")
    return out


_MARKED = re.compile(r"\b__\w+|\[\[")                  # "__attribute__((constructor))", "[[gnu::used]]", "__irq"


def _uncalled(x: _Ctx, src: Sources, complete: Collection[str], files: Collection[str]) -> dict[str, bool]:
    """The functions in `complete` that no code calls but tests and themselves, by name, and whether a test does. Left out is what
    others may well call: an entry point, one with an attribute, and one that a header names, which code outside this
    workspace can include."""
    out: dict[str, bool] = {}
    for n in sorted(complete):
        key = x.im.nodes[n].key
        fn = x.fa.get(key)
        if fn is None or not files or any(fnmatch.fnmatchcase(fn.name, p) for p in x.c.cfg.entrypoint_patterns):
            continue
        by = [e for e in x.calls_after if e.callee == key and e.caller != key]
        if any(not is_test_path(rel_path(x, e.file)) for e in by):
            continue
        word, rows = re.compile(rf"\b{re.escape(fn.name)}\b"), src.rows(fn.file)
        if any(_MARKED.search(near) for i, row in enumerate(rows) if word.search(row) for near in rows[max(0, i - 1):i + 1]):
            continue
        if is_header(fn.file) or not fn.is_static and any(
                word.search(src.text(f)) for f in {*files, *x.texts} if is_header(f)):
            continue
        out[fn.qualname] = bool(by)
    return out


def _touched(x: _Ctx) -> dict[str, list[tuple[int, int]]]:
    edits = {rel_path(x, f.local) or f.depot: linediff.edits(f.before, f.after, "after") for f in x.c.cs.files}
    return {path: list(spans) for path, spans in edits.items() if spans}


def known_of(p: Point, facts: ChapterFacts) -> list[str]:
    """What code knows of the lines a point rests on, for its creator: that nothing calls the changed function they lie in, and that
    the review changes none of them. Nothing is said when it isn't certain."""
    ids = {*p.cites, *p.places}
    checks = [k for i, k in enumerate(facts.offered, 1) if k.key in p.checks or f"K{i}" in ids]
    code = [s for s in (*facts.code, *facts.behind) if s.id in ids]
    causes, places = [c for c in facts.causes if c.id in ids], [q for q in facts.places if q.id in ids]
    changed = [*(n for s in code if s.id[0] == "C" for n in s.label.split(", ") if n),
               *(facts.names.get(c.node, "") for c in causes), *(q.label for q in places if q.changed)]
    names = list(dict.fromkeys(changed))
    out = [f"Nothing in the code read calls `{n}`{' outside tests' * facts.uncalled[n]}." for n in names
           ] if all(n in facts.uncalled for n in names) else []
    lines = [*((s.path, s.first, s.first + len(s.rows) - 1) for s in code),
             *((q.at.path, q.at.line, q.at.end_line) for q in places), *((k.path, k.line, k.line) for k in checks if k.line)]
    if lines and not causes and not any(s.side == "before" for s in code) and not any(
            a <= last and first <= b for path, first, last in lines for a, b in facts.touched.get(path, ())):
        out.append("This change doesn't touch these lines.")
    return out


def _new_type(x: _Ctx, causes: list[Cause]) -> list[str]:
    """The changed signatures and declarations whose return type changed."""
    out = []
    decls = {declaration_key(x, t): t for t in x.c.dm.types if t.kind.startswith("decl")}
    for c in causes:
        if c.kind == "signature":
            key = x.im.nodes[c.node].key
            was, now = x.fb.get(key), x.fa.get(key)
            differs = was is not None and now is not None and norm_ws(was.return_type) != norm_ws(now.return_type)
        elif c.kind == "declaration" and (t := decls.get(c.node)) is not None and t.before and t.after:
            before = re.compile(rf"(.*?)\b{re.escape(t.name.split('::')[-1])}\s*\(")
            was, now = before.match(t.before), before.match(t.after)
            differs = was is not None and now is not None and norm_ws(was.group(1)) != norm_ws(now.group(1))
        else:
            continue
        out += [c.id] * differs
    return out


def gather(x: _Ctx, src: Sources, batch: Batch, runs: list[Run], causes: list[Cause], places: list[Place],
           checks: tuple[list[Check], list[Check]], complete: Collection[str], lines: dict[str, FileLines],
           context: str = "", files: Collection[str] = ()) -> ChapterFacts:
    """The facts of one batch. `runs`: the whole change's. `causes` and `places`: `find_causes` and `find_places` for the
    batch's functions and declarations. `checks`: from `chapter_checks`. `complete`: the node ids of its functions
    that `complete` holds for. `lines`: `sequence.file_lines`. `files`: every C and C++ file of the workspace, without which no
    function is known to be uncalled."""
    rows = _Rows(x, src, batch, runs)
    offered, unknown = checks
    open_keys = {k.key for k in (*offered, *unknown)}
    code, whole, extra = _code(rows)
    around, fuller, more = _round(rows, places, whole)
    names = {i: x.label(i) if i in x.im.nodes else i.rsplit("#", 1)[-1] for i in _ids(causes, places)}
    return ChapterFacts(
        batch=batch, context=context, code=code, extra=extra | more, whole=whole,
        causes=causes, new_type=_new_type(x, causes), names=names,
        places=[p.model_copy(update={"checks": [k for k in p.checks if k in open_keys]}) for p in places],
        around=around, fuller=fuller,
        rewritten=_rewritten(rows, batch, runs, lines), offered=offered, unknown=unknown,
        covered=_covered(x, src, causes, complete, names), uncalled=_uncalled(x, src, complete, files), touched=_touched(x),
        texts=_texts(rows, [*code, *around, *fuller]))


def _ids(causes: list[Cause], places: list[Place]) -> Iterable[str]:
    return dict.fromkeys(i for i in (*(c.node for c in causes), *(c.field for c in causes), *(p.about for p in places)) if i)
