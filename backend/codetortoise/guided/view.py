"""A guided read as data to draw (spec 2026-12-24-guided-read §5.1, §5.3): the web page and the report (`report.py`) both draw
this, so what is grouped, highlighted, folded or said to be missing is worked out once, here.

Texts are plain, with code between backticks. They are data, written by an author, a model or a compiler: whoever draws them
shows them as text. No id of the read is among them, and keys of checks stand in fields of their own (`check`, `checks`). A
number `n` of a batch is its place in the list, from 1; a number `n` of an effect joins it to the places it reaches."""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from codetortoise.guided import model
from codetortoise.guided.facts import no_test_line
from codetortoise.guided.gaps import Gap, gaps
from codetortoise.guided.model import (
    ASKED,
    KIND_TOLD,
    STILL_RIGHT,
    Also,
    Batch,
    Chapter,
    Connection,
    Dispute,
    GuidedRead,
    Kind,
    Passes,
    Question,
    Snippet,
    Verdict,
)
from codetortoise.guided.parts import Run, Side
from codetortoise.guided.places import MOST_REACHED, Cause, Expr, Place, joins
from codetortoise.guided.scenes import ChapterScene
from codetortoise.reading import KIND_LABEL
from codetortoise.scenes import check
from codetortoise.scenes.model import Scene

FAR = 3                               # lines kept each side of a change when a long function is folded
LONG = 24                             # a changed function of more lines than this has some folded
HEAD = 4                              # lines of its start kept, up to the one with its brace
SEEN = 6                              # lines of one highlighted expression kept
GAP = 6                               # fewer lines than this are not worth a fold
OPEN = 3                              # places shown at once when a model connected none
NAMED = 3                             # effects named for one place
COLORS = 4                            # that tell the numbers of effects apart
ASKS = 3                              # questions for the creator in one chapter
ALIKE = 3                             # checks of one kind shown before the rest fold
TOLD = 3                              # functions without a test named before the rest fold
INLINE = 90                           # characters of an expression named in a sentence
NO_REASON = "No reason given."
NO_PLACE = "A place not shown"
COUNT = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"]


# ------------------------------------------------------------------ code
class Mark(BaseModel):
    """A highlighted expression, or its share of a line. Several may overlap: the shortest is the innermost."""
    model_config = ConfigDict(populate_by_name=True)
    from_: int = Field(alias="from")  # in UTF-16 units, as a browser counts; `to` is the one past the last
    to: int
    n: int                            # the number of the effect; 0: it has none


class CodeRow(BaseModel):
    """A line of code, with its numbers in the old and the new file; None where that version doesn't have it."""
    old: int | None
    new: int | None
    text: str
    mark: Literal["", "add", "del", "other"] = ""          # "other": another batch changes it
    cl: int | None = None             # wrote or removed it; None: unchanged, or not known
    marks: list[Mark] = Field(default_factory=list)


class Fold(BaseModel):
    """Lines of a long function that may be hidden at first: from row `first` on, up to the one before `last`."""
    first: int
    last: int
    text: str                         # "57 more lines, 30 of them changed"


class Effect(BaseModel):
    n: int                            # 0: it has no number
    text: str


class ChangedCode(BaseModel):
    """Lines of the batch's own code. Without `rows` the code isn't there, and `missing` tells the effects in words."""
    path: str = ""
    label: str = ""                   # the changed functions in it
    side: Side = "after"              # "before": it is gone now
    cls: list[int] = Field(default_factory=list)           # that wrote its changed lines
    others: list[int] = Field(default_factory=list)        # the batches that change its lines marked "other"
    rows: list[CodeRow] = Field(default_factory=list)
    folds: list[Fold] = Field(default_factory=list)
    missing: list[Effect] = Field(default_factory=list)


class CitedCode(BaseModel):
    path: str
    line: int                         # its first
    side: Side
    rows: list[CodeRow]


class PlaceRow(BaseModel):
    """Code that a change reaches."""
    label: str                        # its function, else its file; NO_PLACE: the read doesn't describe it
    path: str = ""
    line: int | None = None
    changed: bool = False             # the review changes this function too
    how: str = ""                     # what it does with what it meets: "result not used"
    via: str = ""                     # the function it gets it through
    others: list[int] = Field(default_factory=list)
    numbers: list[int] = Field(default_factory=list)       # of the effects it meets
    rows: list[CodeRow] = Field(default_factory=list)
    missing: str = ""                 # its expression in words, where that isn't found in `rows`
    # of a connection, which a model explained:
    verdict: Verdict | None = None
    text: str = ""
    cut: bool = False                 # the end of the text was left out: it couldn't be confirmed
    effect: Effect | None = None      # what reaches it; None: the read doesn't describe that
    checks: list[str] = Field(default_factory=list)


class PlaceSet(BaseModel):
    """Places that meet the same effects."""
    meets: list[Effect] = Field(default_factory=list)      # the first few; none: not known, or told at each place
    meets_more: int = 0
    ruled_out: list[Effect] = Field(default_factory=list)  # what their own arguments rule out
    ruled_out_more: int = 0
    places: list[PlaceRow]
    shown: int                        # how many are seen at once; the rest fold


class Group(BaseModel):
    """Changed code, and beside it the places it reaches."""
    title: str = ""                   # of the fold it stands in; "": it is open
    code: list[ChangedCode] = Field(default_factory=list)  # none: it stands in an open group, or isn't known
    sets: list[PlaceSet]


# ------------------------------------------------------------------ texts
class Ask(BaseModel):
    text: str
    ai: bool                          # a model worded it


class ReasonRow(BaseModel):
    kind: Kind
    told: str                         # the kind, to a reader
    text: str                         # by a model; "": the quote speaks for itself
    quote: str
    cl: int
    source: Literal["description", "code"]                 # "code": shown apart, as "Inferred from the code"


class GapRow(BaseModel):
    text: str                         # what isn't said; "": only the questions
    asked: list[Ask]                  # what the creator would be asked


class DisputeRow(BaseModel):
    """The author's words that the code contradicts, as a question to them."""
    quote: str
    text: str                         # what the code shows
    asks: str
    code: list[CitedCode]


class Why(BaseModel):
    """Why the change exists (§5.6)."""
    reasons: list[ReasonRow] = Field(default_factory=list)      # a person's words first; those of one kind together
    disputes: list[DisputeRow] = Field(default_factory=list)
    open: list[GapRow] = Field(default_factory=list)
    asked_more: int = 0               # questions past the first few


class CheckRow(BaseModel):
    check: str                        # its key
    text: str
    path: str
    line: int | None


class AlsoRows(BaseModel):
    """The open checks of one kind that no connection or question holds."""
    label: str
    rows: list[CheckRow]
    shown: int


class About(BaseModel):
    name: str
    path: str


class QuestionRow(BaseModel):
    text: str
    checks: list[str]                 # none: it rests on no check, and can't be settled
    about: list[About]                # the functions its checks are at


class UnknownRow(BaseModel):
    text: str
    checks: list[str]                 # those it stands for; code words these, a model the others


class Untested(BaseModel):
    """The changed functions that no test calls directly."""
    text: str                         # the first few in a sentence
    rows: list[CheckRow]
    shown: int                        # how many of them `text` names


# ------------------------------------------------------------------ changes, batches, chapters
class Hunk(BaseModel):
    cl: int | None                    # None: not known
    rows: list[CodeRow]


class FileRow(BaseModel):
    """The lines a batch changes in a file; none: the file has no text to show."""
    path: str
    hunks: list[Hunk]
    also: list[int]                   # the batches that change it too


class ClRow(BaseModel):
    cl: int
    part: bool                        # some of it is in no batch, or in those of `elsewhere`: "CL 104, part"
    elsewhere: list[int]
    author_text: str                  # the author's own words


class BatchRow(BaseModel):
    n: int
    key: str                          # its chapter's
    title: str
    ai: bool                          # a model gave the title
    changelists: list[ClRow]
    files: list[str]
    reach: str
    why: str                          # "": nobody looked, or the review's owner told it


class SystemRow(BaseModel):
    name: str
    does: str
    batches: list[int]


class SceneView(BaseModel):
    scene: Scene
    rows: list[check.Row]             # its code as a diff


class ChapterView(BaseModel):
    n: int                            # its batch; 0: that isn't listed
    key: str                          # made from what it says alone: a comment or a tick finds it again in a read made anew
    title: str
    ai: bool
    changelists: list[ClRow]
    files: list[str]
    source: Literal["model", "none"]  # "none": "This batch has no explanation"
    why: Why
    before: str | None
    now: str | None
    lost: list[Literal["before", "now"]]                   # those with something left out: it couldn't be confirmed
    left_out: list[str]               # what the text was written without
    rewritten: list[str]
    numbers: int                      # how many effects have a number
    groups: list[Group]               # connected code: the open ones, then folded places, those unlike the open ones first
    also: list[AlsoRows]
    questions: list[QuestionRow]
    to_check: list[str]
    unknown: list[UnknownRow]
    untested: Untested | None
    changes: list[FileRow]
    added: int
    removed: int
    loose: list[PlaceSet]             # places the chapter has and lists nowhere
    gone: int                         # places it lists and doesn't have
    scene: SceneView | None = None    # the suggested one
    none_because: str = ""            # why a model drew none


class ReadView(BaseModel):
    headline: str
    whole: str
    whole_cut: bool                   # something was left out there: it couldn't be confirmed
    count: str                        # "Five changelists, in four batches"
    systems: list[SystemRow]
    passes: list[Passes]
    batches: list[BatchRow]
    chapters: list[ChapterView]       # one for each batch, in their order
    stray: list[FileRow]              # changed lines of no batch
    unlisted: list[ChapterView]       # chapters of batches that aren't listed
    notes: list[str]                  # what went wrong on the way


# ------------------------------------------------------------------ words
def words(text: str) -> str:
    """An author's words, whichever way their lines end."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def many(n: int, noun: str) -> str:
    return f"{n:,} {noun}{'es' if noun.endswith('ch') else 's'}" if n != 1 else f"1 {noun}"


def spelled(n: int, noun: str) -> str:
    return many(n, noun).replace(f"{n}", COUNT[n], 1) if n < len(COUNT) else many(n, noun)


def where(path: str, line: int | None) -> str:
    return path + (f", line {line}" if line else "")


def _named(text: str) -> str:
    """An expression named in a sentence: on one line, and cut when it is long. One with a backtick of its own has none round it."""
    flat = " ".join(text.split())
    flat = flat if len(flat) <= INLINE else flat[:INLINE - 1] + "…"
    return flat if "`" in flat else f"`{flat}`"


def _change(c: Cause) -> str:
    return _named(c.at.text) if c.at.text.strip() else "the change"


def _effect(c: Cause) -> str:
    """An effect in words: its expression, and when it happens."""
    when = f" when {_named(c.when)}" + ", among other conditions" * c.conditional if c.when else \
        " under some conditions" * c.conditional
    return _change(c) + when


def _lost(at: Expr) -> str:
    """An expression that isn't in the code beside it, in words."""
    return f"{_named(at.text)} in {where(at.path, at.line)}" if at.text.strip() else where(at.path, at.line)


def _result(p: Place, met: list[Cause]) -> str:
    """How a place uses what it meets, where that is known."""
    if p.kind != "call":
        return "reads it" if p.kind == "reads" else "names it"
    if p.handling == "unknown" or p.handling == "ignored" and all(c.kind != "returns" for c in met):
        return ""                                          # a function without a result has none to ignore
    return "result " + {"ignored": "not used"}.get(p.handling, p.handling)


def _reach(b: Batch) -> str:
    if b.reach >= MOST_REACHED:
        return f"Reaches {MOST_REACHED} or more functions that it leaves unchanged"
    if b.reach:
        return f"Reaches {many(b.reach, 'function')} that it leaves unchanged"
    return "No unchanged function was found that uses it"


_ID = re.compile(r"(?<![\w./-])[A-Z]\d+(?![\w/-]|\.\w)")
_DETAILS = {": left out of the answer: ": ": some of the answer was left out",
            ": problems in the answer used: ": ": some of the answer had problems"}


def _note(text: str, number: dict[str, int]) -> str:
    """A note on how the read was made, for a reader: batches by their numbers, and nothing from the first other id on, since
    ids stand in what only whoever works on the read can use."""
    text = text.replace("the first answer's valid parts stand", "what was right in the first answer stands")
    for details, told in _DETAILS.items():
        if details in text:
            text = text.partition(details)[0] + told
    text = _ID.sub(lambda m: f"batch {number[m[0]]}" if m[0] in number else m[0], text).replace("chapter batch ", "batch ")
    other = _ID.search(text)
    return text[:other.start()].rstrip(" :;,(") + " …" if other else text


# ------------------------------------------------------------------ highlights
def _units(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def at_unit(row: str, col: int) -> int:
    """The character of a line that a UTF-16 column stands at."""
    return len(row.encode("utf-16-le", "surrogatepass")[:max(col, 0) * 2].decode("utf-16-le", "surrogatepass"))


def _find(at: Expr, s: Snippet) -> dict[int, tuple[int, int]]:
    """Where an expression stands in a snippet: line -> its columns, for the lines that are shown. Nothing unless each of
    these reads just as the expression does: wrong text is never highlighted."""
    rows, out = at.text.split("\n"), {}
    if not at.text.strip() or at.path != s.path or len(rows) != at.end_line - at.line + 1:
        return {}
    for i, want in enumerate(rows):
        k = at.line + i - s.first
        if not 0 <= k < len(s.rows):
            continue
        row = s.rows[k]
        a = at_unit(row, at.col) if i == 0 else 0
        b = at_unit(row, at.end_col) if i == len(rows) - 1 else len(row)
        if row[a:b] != want:
            return {}
        a += len(want) - len(want.lstrip())
        if want.strip():
            out[at.line + i] = (_units(row[:a]), _units(row[:b]))
    return out


def _highlight(rows: list[CodeRow], side: Side, spans: dict[int, tuple[int, int]], k: int) -> None:
    for r in rows:
        if (span := spans.get(r.old if side == "before" else r.new)) is not None:
            r.marks.append(Mark(from_=span[0], to=span[1], n=k))


def _kept(rows: list[CodeRow]) -> set[int]:
    """Which lines of a changed function stay in sight, by their place in `rows`: all of a short one; of a long one its
    start and the lines near a highlight or a change, or without the changes when that is still long: a new function is
    nothing but changes, and on a phone they would hide the code it affects."""
    if len(rows) <= LONG:
        return set(range(len(rows)))
    start, inside = 0, False                               # the comment above it is no part of its start
    for r in rows:
        t = r.text.strip()
        if not inside and not t.startswith(("//", "/*")):
            break
        start, inside = start + 1, "*/" not in t if inside or t.startswith("/*") else False
    brace = next((i for i, r in enumerate(rows[start:start + HEAD], start) if "{" in r.text), start + 1)
    head = {i for i in range(start, brace + 1) if i < len(rows)}
    count: dict[int, int] = defaultdict(int)               # a highlighted expression may itself be long
    marked = []
    for i, r in enumerate(rows):
        for m in r.marks:
            count[m.n] += 1
            marked += [i] * (count[m.n] <= SEEN)

    def near(hits: list[int]) -> set[int]:
        return head | {k for i in hits for k in range(i - FAR, i + FAR + 1) if 0 <= k < len(rows)}
    changed = [i for i, r in enumerate(rows) if r.mark in ("add", "del")]
    kept = near(marked + changed)
    return kept if len(kept) <= LONG else near(marked or changed[:1])


def _folds(rows: list[CodeRow]) -> list[Fold]:
    """The lines of a changed function that may be hidden, where they are enough to be worth it."""
    ends = [-1, *sorted(_kept(rows)), len(rows)]
    return [Fold(first=a + 1, last=b, text=_more_lines(rows[a + 1:b])) for a, b in zip(ends, ends[1:], strict=False) if b - a > GAP]


def _more_lines(rows: list[CodeRow]) -> str:
    changed = sum(r.mark in ("add", "del") for r in rows)
    if changed == len(rows):
        return f"{changed} more changed lines"
    return f"{len(rows)} more lines" + (f", {changed} of them changed" if changed else "")


# ------------------------------------------------------------------ lines
class _Lines:
    """Every changed line: who owns it, and where a removed one stood among those that stay."""

    def __init__(self, read: GuidedRead):
        self.batch = {pid: n for n, b in enumerate(read.batches, 1) for pid in b.parts}
        self.owner: dict[tuple[str, Side], dict[int, Run]] = defaultdict(dict)
        self.runs: dict[str, list[Run]] = defaultdict(list)
        for r in read.runs:
            self.runs[r.path].append(r)
            self.owner[(r.path, r.side)].update({n: r for n in range(r.first, r.last + 1)})
        self.changed = {k: sorted(there) for k, there in self.owner.items()}
        self.above: dict[int, int] = {}                    # a run -> how many lines that stay are above it in its file
        for runs in self.runs.values():
            gone = {"before": 0, "after": 0}
            for r in sorted(runs, key=lambda r: r.first):
                self.above[id(r)] = r.first - 1 - gone[r.side]
                gone[r.side] += r.last - r.first + 1
            runs.sort(key=lambda r: (self.above[id(r)], r.side == "after", r.first))

    def of(self, path: str, n: int | None) -> list[Run]:
        """The runs of a batch in a file, in the order they are read. None: those of no batch."""
        return [r for r in self.runs.get(path, ()) if self.batch.get(r.part) == n]

    def batches(self, path: str) -> set[int]:
        """The batches that change a file."""
        return {n for r in self.runs.get(path, ()) if (n := self.batch.get(r.part))}

    def others(self, s: Snippet) -> list[int]:
        """The batches that change the lines of a snippet marked as others'."""
        there = self.owner.get((s.path, s.side), {})
        return sorted({n for k in s.others if k in there and (n := self.batch.get(there[k].part))})

    def _across(self, path: str, side: Side, first: int, last: int) -> Iterator[tuple[int, int | None]]:
        """Of each line from `first` to `last`: how many lines that stay are above it, and its number in the other version, None
        when it isn't there."""
        here = self.owner.get((path, side), {})
        there = self.changed.get((path, "after" if side == "before" else "before"), [])
        gone, j = sum(1 for k in here if k < first), 0
        for line in range(first, last + 1):
            above = line - 1 - gone
            if line in here:
                gone += 1
                yield above, None
                continue
            while j < len(there) and there[j] <= above + 1 + j:
                j += 1
            yield above, above + 1 + j

    def rows(self, s: Snippet, n: int | None = None) -> list[CodeRow]:
        """A snippet's lines; with those batch `n` removed there, when it is given."""
        mine, others, old = set(s.changed), set(s.others), s.side == "before"
        gone = [r for r in self.of(s.path, n) if r.side == "before"] if n and not old else []
        out = []
        for i, (above, across) in enumerate(self._across(s.path, s.side, s.first, s.first + len(s.rows) - 1)):
            line = s.first + i
            while gone and self.above[id(gone[0])] <= above:
                r = gone.pop(0)
                if i or self.above[id(r)] == above and line in mine:      # not what was removed above the snippet
                    out += _run_rows(r)
            across = None if line in mine else across
            out.append(CodeRow(old=line if old else across, new=across if old else line, text=s.rows[i],
                               mark=("del" if old else "add") if line in mine else "other" if line in others else "",
                               cl=s.cls[i] if i < len(s.cls) else None))
        return out

    def file(self, path: str, n: int | None) -> FileRow:
        """The lines a batch changes in a file, those of one place and one changelist together."""
        hunks: list[Hunk] = []
        last = None
        for r in self.of(path, n):
            here = (self.above[id(r)], r.cl)
            if r.rows and here != last:
                hunks.append(Hunk(cl=r.cl, rows=[]))
                last = here
            if r.rows:
                hunks[-1].rows += _run_rows(r)
        return FileRow(path=path, hunks=hunks, also=sorted(self.batches(path) - {n}) if n else [])


def _run_rows(r: Run) -> list[CodeRow]:
    if r.side == "before":
        return [CodeRow(old=r.first + i, new=None, text=t, mark="del", cl=r.cl) for i, t in enumerate(r.rows)]
    return [CodeRow(old=None, new=r.first + i, text=t, mark="add", cl=r.cl) for i, t in enumerate(r.rows)]


# ------------------------------------------------------------------ a chapter
class _Met:
    """Places that meet the same effects."""

    def __init__(self, met: list[Cause], ruled_out: list[Cause]):
        self.met, self.ruled_out = met, ruled_out
        self.places: list[Place] = []


class _Chapter:
    """One chapter being turned into data."""

    def __init__(self, n: int, b: Batch, ch: Chapter, lines: _Lines, left_open: list[Gap]):
        self.n, self.b, self.ch, self.lines, self.gaps = n, b, ch, lines, left_open
        self.causes = {c.id: c for c in ch.causes}
        self.places = {p.id: p for p in ch.places}
        self.around = {s.id: s for s in ch.snippets if s.id in self.places}
        self.own = [s for s in ch.snippets if s.id not in self.places]
        self.number = {c: k for k, c in enumerate(dict.fromkeys(c.cause for c in ch.connections), 1)}
        self.alike = [self.grouped(differs) for differs in (True, False)]
        if not ch.connections:                             # nothing is connected: the effects its places meet are numbered
            self.alike = [sorted(self.alike[0] + self.alike[1], key=lambda g: not g.met)]
            met = dict.fromkeys(c.id for g in self.alike[0] for c in g.met[:NAMED])
            self.number = {c: k for k, c in enumerate(met, 1)}

    # -------------------------------------------------------------- which effects reach which places
    def grouped(self, differs: bool) -> list[_Met]:
        """The places not opened that are, or aren't, unlike the open ones, by the effects they meet."""
        by: dict[tuple, _Met] = {}
        for i in dict.fromkeys(i for m in self.ch.more if m.differs is differs for i in m.places):
            if (p := self.places.get(i)) is not None:
                g = self.meets(p)
                by.setdefault((tuple(c.id for c in g.met), tuple(c.id for c in g.ruled_out)), g).places.append(p)
        return list(by.values())

    def meets(self, p: Place) -> _Met:
        """The effects a place meets, by the rule its facts were gathered with, and those its own arguments rule out. What
        comes through another call is that call's result, so only what may change a result comes that way."""
        via = self.places.get(p.via or "")
        by_call = via is not None and via.kind == "call"
        found = [c for c in self.ch.causes if joins(c, p, via)
                 and (not by_call or c.kind in ("returns", "body") or p.about in (c.node, c.field))]
        found.sort(key=lambda c: self.number.get(c.id, len(found) + COLORS))       # the first few are named: those numbered
        return _Met([c for c in found if c.id not in p.unreachable], [c for c in found if c.id in p.unreachable])

    def home(self, c: Cause | None) -> int | None:
        """The snippet of the batch's code that shows an effect."""
        side = "before" if c is not None and c.kind == "removed" else "after"
        return next((i for i, s in enumerate(self.own) if c is not None and s.side == side and _find(c.at, s)), None)

    # -------------------------------------------------------------- code
    def code(self, i: int | None, causes: Iterable[str]) -> ChangedCode:
        """The batch's code in one snippet, with some effects highlighted; None: it isn't there."""
        if i is None:
            return ChangedCode(missing=[Effect(n=self.number.get(c, 0), text=_lost(self.causes[c].at)) for c in causes
                                        if c in self.causes])
        s = self.own[i]
        rows = self.lines.rows(s, self.n)
        for c in causes:
            _highlight(rows, s.side, _find(self.causes[c].at, s), self.number[c])
        cls = {cl for n, cl in enumerate(s.cls, s.first) if cl is not None and n in s.changed}
        return ChangedCode(path=s.path, label=s.label, side=s.side, cls=sorted(cls), others=self.lines.others(s), rows=rows,
                           folds=_folds(rows))

    def place(self, p: Place, numbers: list[int], how: str = "") -> PlaceRow:
        """A place with the lines round it, highlighted with the numbers of what it meets."""
        s = self.around.get(p.id)
        spans = _find(p.at, s) if s is not None else {}
        rows = self.lines.rows(s) if s is not None else []
        while rows and not rows[0].text.strip():
            rows.pop(0)
        while rows and not rows[-1].text.strip():
            rows.pop()
        for k in numbers or [0]:
            _highlight(rows, "after", spans, k)
        via = self.places.get(p.via or "")
        return PlaceRow(label=p.label, path=p.at.path, line=p.at.line, changed=p.changed, how=how, via=via.label if via else "",
                        others=self.lines.others(s) if s else [], numbers=numbers, rows=rows, missing="" if spans else _lost(p.at))

    # -------------------------------------------------------------- connected code
    def connected(self, c: Connection) -> PlaceRow:
        cause, p, k = self.causes.get(c.cause), self.places.get(c.place), self.number[c.cause]
        row = self.place(p, [k]) if p is not None else PlaceRow(label=NO_PLACE)
        return row.model_copy(update={"verdict": c.verdict, "text": c.text, "cut": c.cut, "checks": c.checks,
                                      "effect": Effect(n=k, text=_effect(cause)) if cause is not None else None})

    def told(self, g: _Met, places: list[Place], shown: int | None = None) -> PlaceSet:
        numbers = [k for c in g.met[:NAMED] if (k := self.number.get(c.id))]
        rows = [self.place(p, numbers, _result(p, g.met)) for p in places]
        return PlaceSet(
            meets=[Effect(n=self.number.get(c.id, 0), text=_effect(c)) for c in g.met[:NAMED]],
            meets_more=max(0, len(g.met) - NAMED),
            ruled_out=[Effect(n=0, text=_effect(c)) for c in g.ruled_out[:NAMED]],
            ruled_out_more=max(0, len(g.ruled_out) - NAMED),
            places=rows, shown=len(rows) if shown is None else min(shown, len(rows)))

    def groups(self) -> list[Group]:
        """Each changed code with the places a model connected to it; then, folded, the places it left: those unlike the open
        ones, then those like them."""
        if not self.ch.connections:
            return self.unconnected()
        by: dict[int | None, list[Connection]] = defaultdict(list)       # beside the code that holds their effect
        for c in self.ch.connections:
            by[self.home(self.causes.get(c.cause))].append(c)
        out = [Group(code=[self.code(i, dict.fromkeys(c.cause for c in cs))],
                     sets=[PlaceSet(places=[self.connected(c) for c in cs], shown=len(cs))]) for i, cs in by.items()]
        for some, title in zip(self.alike, ("more, used differently", "more like this"), strict=True):
            if some:
                out.append(Group(title=f"{sum(len(g.places) for g in some)} {title}", sets=[self.told(g, g.places) for g in some]))
        return out

    def unconnected(self) -> list[Group]:
        """The places of a chapter where no connection is open, beside the changed code: the first few to be seen at once."""
        out = []
        for i, g in enumerate(self.alike[0]):
            by: dict[int | None, list[str]] = defaultdict(list)
            for c in g.met[:NAMED]:
                by[self.home(c)].append(c.id)
            out.append(Group(title=self.title(g) if i else "", code=[self.code(at, causes) for at, causes in by.items()],
                             sets=[self.told(g, g.places, None if i else OPEN)]))
        return out

    def title(self, g: _Met) -> str:
        """What a fold of places that meet the same effects says."""
        n = len(g.places)
        what = " and ".join(map(_change, g.met[:2])) + (f" and {len(g.met) - 2} more" if len(g.met) > 2 else "")
        verb = f"that meet{'s' * (n == 1)} {what}" if g.met else \
            "whose arguments rule the change out" if g.ruled_out else "that may use the change"
        return f"{many(n, 'place')} {verb}"

    def loose(self) -> list[PlaceSet]:
        """The places nobody listed. Away from the chapter's connected code its numbers mean nothing, so they get none."""
        listed = {*(i for m in self.ch.more for i in m.places), *(c.place for c in self.ch.connections)}
        numbers, self.number = self.number, {}
        out = [self.told(self.meets(p), [p]) for p in self.ch.places if p.id not in listed]
        self.number = numbers
        return out

    # -------------------------------------------------------------- the texts
    def why(self) -> Why:
        """A person's words, what the descriptions leave open, then what was read from the code."""
        reasons = [ReasonRow(kind=r.kind, told=KIND_TOLD[r.kind], text=r.text, quote=r.quote, cl=r.cl, source=r.source)
                   for r in sorted(self.ch.why, key=lambda r: r.source == "code")]
        rows, asked, seen = [], 0, set()
        for g in self.gaps:
            some = []
            for q in g.questions:
                if q.text not in seen and (asked := asked + 1) <= ASKS:
                    some.append(asked_of(q))
                seen.add(q.text)
            if g.text or some:
                rows.append(GapRow(text=g.text, asked=some))
        return Why(reasons=reasons, disputes=[self.disputed(d) for d in self.ch.disputes], open=rows,
                   asked_more=max(0, asked - ASKS))

    def disputed(self, d: Dispute) -> DisputeRow:
        """What the author says and the code contradicts, with the code."""
        cited = [s for s in (*self.ch.behind, *self.ch.snippets) if s.id in d.cites]
        return DisputeRow(quote=d.quote, text=d.text, asks=STILL_RIGHT,
                          code=[CitedCode(path=s.path, line=s.first, side=s.side, rows=self.lines.rows(s)) for s in cited])

    def also(self) -> list[AlsoRows]:
        by: dict[str, list[CheckRow]] = defaultdict(list)
        for a in self.ch.also:
            by[a.label or KIND_LABEL.get(a.kind, "To check")].append(_check(a))
        return [AlsoRows(label=label, rows=rows, shown=len(rows) if len(rows) <= ALIKE + 1 else ALIKE)
                for label, rows in by.items()]

    def untested(self) -> Untested | None:
        rows = [_check(a) for a in self.ch.untested]
        return Untested(text=no_test_line([r.text for r in rows]), rows=rows, shown=min(TOLD, len(rows))) if rows else None

    def key(self, title: str, seen: set[str]) -> str:
        """What a reader's marks on this chapter are kept under: what the chapter says, so that they last while it says the
        same, and `title`, for a place that several reviews share. Ids, line numbers and the batch's place in the list change
        without it. `seen`: the keys given so far; chapters that say the same get one each."""
        ch = self.ch

        def effect(c: Cause | None) -> tuple:
            return (c.kind, c.at.path, c.at.text, c.when, c.conditional) if c else ()

        def place(p: Place | None) -> tuple:
            return (p.label, p.at.path, p.at.text, p.kind, p.handling, p.changed) if p else ()
        said = repr((
            title, self.b.title, ch.source, [s and s.text for s in (ch.before, ch.now)],
            [(c.verdict, c.text, effect(self.causes.get(c.cause)), place(self.places.get(c.place))) for c in ch.connections],
            [(m.differs, [place(self.places.get(i)) for i in m.places]) for m in ch.more],
            [(a.kind, a.text, a.path, a.label) for a in ch.also], [q.text for q in ch.questions], [s.text for s in ch.unknown],
            ch.rewritten, ch.left_out, *([ch.lost] if ch.lost else []),
            *([[s.text for s in ch.to_check]] if ch.to_check else []), *([[a.text for a in ch.untested]] if ch.untested else []),
            *([[(r.kind, r.text, r.quote, r.source) for r in ch.why]] if ch.why else []),
            *([[(d.quote, d.text) for d in ch.disputes]] if ch.disputes else []),
            [(s.path, s.side, s.rows, [n - s.first for n in s.changed]) for s in self.own]))
        for i in range(len(seen) + 1):
            key = "guided-read-" + hashlib.sha256(f"{i}{said}".encode("utf-8", "replace")).hexdigest()[:20]
            if key not in seen:
                break
        seen.add(key)
        return key

    def view(self, title: str, seen: set[str], cls: list[ClRow], drawn: ChapterScene | None) -> ChapterView:
        ch = self.ch
        paths = dict.fromkeys([*self.b.files, *(p for p in self.lines.runs if self.lines.of(p, self.n))])
        changes = [self.lines.file(p, self.n) for p in paths]
        marks = [r.mark for f in changes for h in f.hunks for r in h.rows]
        scene = None
        if drawn is not None and drawn.scenes:
            best = drawn.best if 0 <= drawn.best < len(drawn.scenes) else 0
            scene = SceneView(scene=drawn.scenes[best], rows=drawn.rows[best])
        return ChapterView(
            n=self.n, key=self.key(title, seen), title=self.b.title, ai=not self.b.other, changelists=cls, files=self.b.files,
            source=ch.source, why=self.why(), before=ch.before and ch.before.text, now=ch.now and ch.now.text, lost=ch.lost,
            left_out=ch.left_out, rewritten=ch.rewritten, numbers=len(self.number), groups=self.groups(), also=self.also(),
            questions=[QuestionRow(text=q.text, checks=q.checks, about=_about(q)) for q in ch.questions],
            to_check=[s.text for s in ch.to_check], unknown=[UnknownRow(text=s.text, checks=s.checks) for s in ch.unknown],
            untested=self.untested(), changes=changes, added=marks.count("add"), removed=marks.count("del"),
            loose=self.loose(), gone=len({i for m in ch.more for i in m.places if i not in self.places}),
            scene=scene, none_because=drawn.none_because if drawn is not None and scene is None else "")


def asked_of(q: model.Ask) -> Ask:
    """A question to the creator; code words the one that is always the same."""
    return Ask(text=q.text, ai=q.text != ASKED)


def _check(a: Also) -> CheckRow:
    return CheckRow(check=a.check, text=a.text, path=a.path, line=a.line)


def _about(q: Question) -> list[About]:
    """The functions a question's checks are at, read from the start of their keys: kind|file|function|…. A name that has
    the separator in it can't be read back."""
    found = dict.fromkeys(tuple(k.split("|")[1:3]) for k in q.checks if k.count("|") >= 3)
    return [About(name=name, path=path) for path, name in found if path and name and not name.endswith("operator")]


# ------------------------------------------------------------------ the whole
def _changelists(read: GuidedRead, b: Batch) -> list[ClRow]:
    """A batch's changelists, each with the batches that hold the rest of it."""
    return [ClRow(cl=c.cl, part=c.part, author_text=words(c.author_text), elsewhere=[
        n for n, o in enumerate(read.batches, 1) if o is not b and any(d.cl == c.cl for d in o.cls)]) for c in b.cls]


def _why_line(ch: Chapter, left_open: list[Gap]) -> str:
    """Why a batch's change was made, in a line, or what is known of that: that no reason is given, or couldn't be confirmed.
    "" when nobody looked, or only the review's owner told it: then nobody can say that none is given."""
    return ch.reason() or " ".join(g.text for g in left_open if g.text)


def _count(read: GuidedRead) -> str:
    known = {c.cl for b in read.batches for c in b.cls}
    batches = spelled(len(read.batches), "batch")
    return f"{spelled(len(known), 'changelist')}, in {batches[0].lower() + batches[1:]}" if known else batches


def view(read: GuidedRead, scenes: list[ChapterScene], title: str = "") -> ReadView:
    """The read as data. `scenes`: those made for it so far. `title` goes into the chapters' keys, for the report, whose
    readers keep the marks of all reviews in one browser."""
    by = {c.batch: c for c in reversed(read.chapters)}
    drawn = {s.batch: s for s in scenes}
    number = {b.id: n for n, b in enumerate(read.batches, 1)}
    lines, seen = _Lines(read), set()
    batches, chapters = [], []
    for n, b in enumerate(read.batches, 1):
        ch, left_open = by.get(b.id) or Chapter(batch=b.id, source="none"), gaps(b, read.reasons)
        cls = _changelists(read, b)
        chapters.append(_Chapter(n, b, ch, lines, left_open).view(title, seen, cls, drawn.get(b.id)))
        batches.append(BatchRow(n=n, key=chapters[-1].key, title=b.title, ai=not b.other, changelists=cls, files=b.files,
                                reach=_reach(b), why=_why_line(ch, left_open)))
    used = {id(by[b.id]) for b in read.batches if b.id in by}
    unlisted = [_Chapter(0, Batch(id="", title="", parts=[]), ch, lines, []).view(title, seen, [], None)
                for ch in read.chapters if id(ch) not in used]
    return ReadView(
        headline=read.headline, whole=read.whole, whole_cut=read.whole_cut, count=_count(read), passes=read.passes,
        systems=[SystemRow(name=s.name, does=s.does, batches=[number[b] for b in s.batches if b in number]) for s in read.systems],
        batches=batches, chapters=chapters, stray=[lines.file(p, None) for p in lines.runs if lines.of(p, None)],
        unlisted=unlisted, notes=[_note(t, number) for t in read.notes])
