"""A stored guided read turned into data to draw (spec 2026-12-24-guided-read §5.1, §5.3). The web page and the report
(`report.py`) both draw it, so what is grouped, highlighted, folded or said to be missing is worked out once, here. What the
data looks like, and what whoever draws it has to do, is in `shapes.py`."""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator

from codetortoise.guided import model
from codetortoise.guided.blobs import OWN_MARK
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
    Point,
    Snippet,
)
from codetortoise.guided.parts import Run, Side
from codetortoise.guided.places import MOST_REACHED, Cause, Expr, Place, joins
from codetortoise.guided.scenes import ChapterScene
from codetortoise.guided.shapes import (
    NO_PLACE,
    About,
    AlsoRows,
    Ask,
    BatchRow,
    ChangedCode,
    ChapterView,
    CheckRow,
    Cite,
    CitedCode,
    ClRow,
    CodeRow,
    DisputeRow,
    Effect,
    FileRow,
    Fold,
    GapRow,
    Group,
    Hunk,
    Mark,
    OpenRow,
    PlaceRow,
    PlaceSet,
    QuestionRow,
    ReadView,
    ReasonRow,
    Risk,
    SceneView,
    SystemRow,
    TopicRow,
    UnknownRow,
    Untested,
    Why,
)
from codetortoise.llm.chapter_words import sentences
from codetortoise.llm.passages import passage
from codetortoise.reading import KIND_LABEL

FAR = 3                               # lines kept each side of a change when a long function is folded
LONG = 24                             # a changed function of more lines than this has some folded
HEAD = 4                              # lines of its start kept, up to the one with its brace
SEEN = 6                              # lines of one highlighted expression kept
GAP = 6                               # fewer lines than this are not worth a fold
OPEN = 3                              # places shown at once when a model connected none
NAMED = 3                             # effects named for one place
COLORS = 4                            # that tell the numbers of effects apart
ASKS = 3                              # questions for the creator in one chapter
ALIKE = 3                             # checks that say the same shown before the rest fold
UNLIKE = 8                            # and of those that say different things
TOLD = 3                              # functions without a test named before the rest fold
INLINE = 90                           # characters of an expression named in a sentence
WHOLE = 200                           # a sentence of an author under this is quoted whole
NO_REASON = "No reason given."
NO_REASONS = "No changelist says why it was made."
COUNT = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"]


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


def _reach(b: Batch, ch: ChapterView) -> str:
    if b.reach >= MOST_REACHED:
        return f"Reaches {MOST_REACHED} or more functions that it leaves unchanged"
    if b.reach:
        return f"Reaches {many(b.reach, 'function')} that it leaves unchanged"
    if any(p.verdict and p.path and not p.changed for g in ch.groups for s in g.sets for p in s.places):
        return "Reaches code that it leaves unchanged"     # none was counted, but the chapter shows some
    return "No unchanged function was found that uses it"


def _quoted(quote: str, texts: list[str]) -> str:
    """An author's words between our quotation marks: their whole sentence when it is short, since half of one can lose what it
    claims, else "..." before them where they begin inside it. `texts`: all the author wrote; words that aren't there as they stand
    stay as they are."""
    flat = " ".join(quote.split())
    whole = next((w for t in texts if (w := passage(t, flat))), "")
    if not whole or whole.removesuffix(".") == flat.removesuffix(".") or flat.startswith((".", "…")):
        return quote
    if len(whole) < WHOLE:
        return whole
    before = whole.partition(flat)[0].rstrip()
    return quote if not before or before.endswith(":") else f"... {quote}"


_AN = re.compile(r"\b([Aa]) (?=`(?:[aeioAEIO]|[uU](?:n(?!i)|[pglm])))")
_SO_MANY = re.compile(r"(\d[\d,]*) (more )?(.*)", re.S)


def _left_out(notes: list[str]) -> list[str]:
    """What a text was written without, each said once (R36): of those that differ only in how many, the most stands for all."""
    # what it is, "1 place that uses" as "2 places that use" -> how many, whether others name fewer, and its words
    out: dict[str, tuple[int, bool, str]] = {}
    for note in notes:
        text = _AN.sub(r"\1n ", note)
        m = _SO_MANY.fullmatch(text)
        n, rest = (int(m[1].replace(",", "")), m[3]) if m else (0, text)
        what = "`".join(t if i % 2 else re.sub(r"s\b", "", t) for i, t in enumerate(rest.split("`"))) if m else text
        had = out.get(what)
        out[what] = (n, False, text) if had is None else (max(n, had[0]), had[1] or n != had[0], text if n > had[0] else had[2])
    return [_SO_MANY.sub(r"\g<1> or more \g<3>", text) if fewer else text for n, fewer, text in out.values()]


# checks that say the same, told in one line (R35): what each says, with the function it is about and, where they differ in what is
# done there, that; then what all of them say
_ALIKE = {"caller": [(r"`[^`]+` calls `([^`]+)` and was not updated for its new signature",
                      "{n} places call {names} and weren't updated for {its} new signature{s}.")],
          "result": [(r"`[^`]+` ignores the result of `([^`]+)`, which can now return (.+)",
                      "{n} places ignore the result{s} of {names}{, which can now return }."),
                     (r"`[^`]+` compares the result of `([^`]+)` only with (?P<done>.+?); it can now return (.+)",
                      "{n} places compare the result{s} of {names} only with {done}{; it can now return }.")],
          "target": [(r"`[^`]+` calls `([^`]+)` but is built only for .*",
                      "{n} places call {names} and are built only for other targets.")],
          "unanalysed": [(r"`[^`]+` calls `([^`]+)` from a file outside every compile database",
                          "{n} places call {names} from files outside every compile database.")]}
_READER = re.compile(r"(`[^`]+` reads `(?:([^`]+)::)?[^`:]+`), which `([^`]+)` now writes", re.S)
ANOTHERS = "; it may read another object's."
NAMES = 2                             # functions named in such a line


def _row(a: Also) -> str:
    """What a check says. That a field is read which the change now writes doesn't tell whether it is the same object's (T16)."""
    m = _READER.fullmatch(a.text) if a.kind == "reader" else None
    return f"{m[1]}, a field that `{m[3]}` now writes{ANOTHERS}" if m and m[2] else a.text


def _sort(a: Also) -> tuple | None:
    """What a check has in common with those told in one line with it: its kind, and what is done there (R35). None: it
    stands alone."""
    if a.label:
        return None
    if a.kind == "reader":
        m = _READER.fullmatch(a.text)
        return m and ("reader", bool(m[2]))
    for i, (said, _) in enumerate(_ALIKE.get(a.kind, ())):
        if m := re.fullmatch(said, a.text, re.S):
            return a.kind, i, m.groupdict().get("done")
    return None


def _listed(names: Iterable[str]) -> tuple[str, int]:
    """Functions in a sentence, the first two by name, and how many there are."""
    found = list(dict.fromkeys(names))
    some, more = [f"`{x}`" for x in found[:NAMES]], len(found) - NAMES
    return (" and ".join(some) if more <= 0 else f"{', '.join(some)} and {many(more, 'more function')}"), len(found)


def _alike(rows: list[Also]) -> str:
    """What rows of one sort say, in one line."""
    kind, n = _sort(rows[0]), f"{len(rows):,}"
    if kind[0] == "reader":
        found = [_READER.fullmatch(a.text) for a in rows]
        (writers, k), of = _listed(m[3] for m in found), {m[2] for m in found}
        what = "fields" + (f" of `{of.pop()}`" if len(of) == 1 else "") if kind[1] else "variables"
        return f"{n} places read {what} that {writers} now write{'s' * (k == 1)}" + (
            "; some may read another object's." if kind[1] else ".")
    said, told = _ALIKE[kind[0]][kind[1]]
    found = [re.fullmatch(said, a.text, re.S) for a in rows]
    names, k = _listed(m[1] for m in found)
    if kind[0] == "result":                                # the new values, where they are the same for all
        now = {m[m.re.groups] for m in found}
        told = re.sub(r"\{([,;] [^}]+)\}", lambda m: m[1] + now.pop() if len(now) == 1 else "", told)
    slots = {"n": n, "names": names, "its": "its" if k == 1 else "their", "s": "s" * (k > 1), "done": kind[2] or ""}
    return re.sub(r"\{(\w+)\}", lambda m: slots[m[1]], told)


_DETAILS = {": left out of the answer: ": ": some of the answer was left out",
            ": problems in the answer used: ": ": some of the answer had problems"}
_CHAPTER = re.compile(r"chapter (B\d+)(?=:)")           # the start of a note on a chapter's answer
_UNASKED = re.compile(r"(?<=; no explanation for )(?:B\d+|the opening)(?:, (?:B\d+|the opening))*$")
_JUDGED = re.compile(r'(reasons: CL \d+, \w+, (?:only its passage is shown|left out): ".*?"): .*', re.S)
_ABOUT = {"opening": "the opening", "reasons": "the reasons", "batches": "the batches"}
# how a note ends whose middle holds a server's or a model's own words -> what a reader is told; {} is what it is about. The
# first five say that something is missing
_ENDS = {"it has no explanation": "{} could not be explained.",
         "the first batch's title stands for the headline":
             "{} could not be written; the first batch's title stands for the headline.",
         "nobody looked why the changes were made": "Nobody looked why the changes were made.",
         "what was found couldn't be checked, so none of it is shown":
             "The reasons that were found couldn't be checked, so none of them is shown.",
         "no explanation for ": "Nothing more could be asked, so there is no explanation for {}.",
         "the first answer's valid parts stand": "{} {} not written anew; what was right in the first answer stands.",
         "the first answer stands": "{} {} not made anew; the first answer stands."}
_MISSING = tuple(_ENDS)[:5]
_DONE = {"explained the batch": "explained", "wrote the opening": "written", "grouped the changes": "made",
         "checked the reasons": "checked", "looked for the reasons": "looked for"}
_BY_ANOTHER = re.compile(rf"; [^;]* ({'|'.join(_DONE)})(?: on a fresh try)?$")


def troubles(read: GuidedRead) -> list[str]:
    """What is missing from a read, with what the servers and models said of it: for the review's owner."""
    number = {b.id: n for n, b in enumerate(read.batches, 1)}
    return [_numbered(t, number) for t in read.notes if any(f"; {end}" in t for end in _MISSING)]


def _numbered(text: str, number: dict[str, int]) -> str:
    """A note with the numbers of batches for their ids, which stand in known positions alone."""
    def batch(m: re.Match) -> str:
        return f"batch {number[m[1]]}" if m[1] in number else "a batch that isn't listed"
    text = _CHAPTER.sub(batch, text, count=1) if text.startswith("chapter ") else text
    return _UNASKED.sub(lambda m: re.sub(r"(B\d+)", batch, m[0]), text)


def _note(text: str, number: dict[str, int]) -> str:
    """A note on how the read was made, for a reader: without ids, what a model or a check says in ids, or why a call failed
    (`troubles` has that). All else, such as a quoted text, stays."""
    told = _numbered(text, number)
    about = told.partition(":")[0]
    about, were = _ABOUT.get(about, about), "were" if about in ("reasons", "batches") else "was"
    about = about[0].upper() + about[1:]
    if m := _BY_ANOTHER.search(told):
        return f"{about} {were} {_DONE[m[1]]} by another model than the first."
    for end, plain in _ENDS.items():
        if f"; {end}" in told and (told.endswith(end) or end.endswith(" ")):
            return plain.format(told.rpartition(end)[2] if end.endswith(" ") else about, were)
    for details, told in _DETAILS.items():
        if details in text:
            text = text.partition(details)[0] + told
    if m := _JUDGED.match(text):
        text = m[1]
    return _numbered(text, number)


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


def _first_change(rows: list[CodeRow], side: Side, line: int, k: int) -> None:
    """Highlights the first of the changed lines nearest to a line that has no text itself: an effect at a blank line is of the
    lines that were removed there."""
    here = next((i for i, r in enumerate(rows) if (r.old if side == "before" else r.new) == line), 0)
    changed = [i for i, r in enumerate(rows) if r.mark in ("add", "del") and r.text.strip()]
    if changed:
        i = min(changed, key=lambda i: abs(i - here))
        while i - 1 in changed:
            i -= 1
        text = rows[i].text
        rows[i].marks.append(Mark(from_=_units(text[:len(text) - len(text.lstrip())]), to=_units(text.rstrip()), n=k))


def _remarks(rows: list[CodeRow]) -> set[int]:
    """Which lines are nothing but comment, also of one that begins above them."""
    end = next((i for i, r in enumerate(rows) if "*/" in r.text), None)
    inside, out = end is not None and not any("/*" in r.text for r in rows[:end + 1]), set()
    for i, r in enumerate(rows):
        t = r.text.strip()
        if inside or t.startswith(("//", "/*")):
            begun, inside = inside, not t.startswith("//") if not inside else True
            if inside and "*/" in (t if begun else t[2:]):
                inside = False
                if t.rpartition("*/")[2].strip():
                    continue                               # code follows it
            out.add(i)
    return out


def _seen_of(rows: list[CodeRow]) -> set[int]:
    """Which lines round a place stay in sight: all but comments, and of those what is near the marked expression or a change."""
    hits = [i for i, r in enumerate(rows) if r.marks or r.mark in ("add", "del")]
    return (set(range(len(rows))) - _remarks(rows)) | {k for i in hits for k in range(i - FAR, i + FAR + 1) if 0 <= k < len(rows)}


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


def _folds(rows: list[CodeRow], kept: set[int]) -> list[Fold]:
    """The lines that may be hidden, where they are enough to be worth it."""
    ends = [-1, *sorted(kept), len(rows)]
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
    """One chapter being turned into data. `main`: the changelist that wrote most of it. `asked`: where the chapters above ask what
    of whom. `report`: for the report, which groups and words folded places its own way, asks in every chapter and has no marks."""

    def __init__(self, n: int, b: Batch, ch: Chapter, lines: _Lines, left_open: list[Gap], main: int | None,
                 asked: dict[tuple[int, str], int], report: bool):
        self.n, self.b, self.ch, self.lines, self.gaps, self.report = n, b, ch, lines, left_open, report
        self.main, self.asked, self.marked = main, asked, set()
        self.causes = {c.id: c for c in ch.causes}
        self.places = {p.id: p for p in ch.places}
        self.around = {s.id: s for s in ch.snippets if s.id in self.places}
        self.own = [s for s in ch.snippets if s.id not in self.places]
        self.number = {c: k for k, c in enumerate(dict.fromkeys(c.cause for c in ch.connections), 1)}
        self.alike = [self.grouped(differs) for differs in (True, False)]
        if not ch.connections:                             # nothing is connected: the effects its places meet are numbered
            every = self.alike[0] + self.alike[1]          # those unlike the others first
            self.alike = [sorted(every if report else self.merged(every), key=lambda g: not g.met)]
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

    @staticmethod
    def merged(some: list[_Met]) -> list[_Met]:
        """One group for each set of effects."""
        by: dict[tuple, _Met] = {}
        for g in some:
            had = by.setdefault((tuple(c.id for c in g.met), tuple(c.id for c in g.ruled_out)), g)
            if had is not g:
                had.places += g.places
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

        def has(s: Snippet) -> bool:
            if c.at.text.strip():
                return bool(_find(c.at, s))
            return (s.path == c.at.path and s.first <= c.at.line < s.first + len(s.rows)           # a blank line now
                    and any(r.mark in ("add", "del") and r.text.strip() for r in self.lines.rows(s, self.n)))
        return next((i for i, s in enumerate(self.own) if c is not None and s.side == side and has(s)), None)

    # -------------------------------------------------------------- code
    def code(self, i: int | None, causes: Iterable[str]) -> ChangedCode:
        """The batch's code in one snippet, with some effects highlighted; None: it isn't there."""
        if i is None:
            return ChangedCode(missing=[Effect(n=self.number.get(c, 0), text=_lost(self.causes[c].at)) for c in causes
                                        if c in self.causes])
        s = self.own[i]
        rows = self.lines.rows(s, self.n)
        for c in causes:
            if (at := self.causes[c].at).text.strip():
                _highlight(rows, s.side, _find(at, s), self.number[c])
            else:
                _first_change(rows, s.side, at.line, self.number[c])
        cls = {cl for n, cl in enumerate(s.cls, s.first) if cl is not None and n in s.changed}
        return ChangedCode(path=s.path, label=s.label, side=s.side, cls=sorted(cls), others=self.lines.others(s), rows=rows,
                           folds=_folds(rows, _kept(rows)))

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
                        others=self.lines.others(s) if s else [], numbers=numbers, rows=rows, folds=_folds(rows, _seen_of(rows)),
                        missing="" if spans else _lost(p.at))

    # -------------------------------------------------------------- connected code
    def connected(self, c: Connection) -> PlaceRow:
        cause, p, k = self.causes.get(c.cause), self.places.get(c.place), self.number[c.cause]
        row = self.place(p, [k]) if p is not None else PlaceRow(label=NO_PLACE)
        checks = c.checks or ([self.own_mark(c, p)] if c.verdict in ("side_effect", "unclear") and not self.report else [])
        return row.model_copy(update={"verdict": c.verdict, "text": c.text, "cut": c.cut, "checks": checks,
                                      "effect": Effect(n=k, text=_effect(cause)) if cause is not None else None})

    def own_mark(self, c: Connection, p: Place | None) -> str:
        """The key of the mark that settles a place without a check (R34): made from what is said of it, without a line number, so a
        new read that says the same keeps the mark. Two that say the same get one each."""
        said = repr((self.said, p and (p.label, p.at.path, p.at.text), c.verdict, c.text))
        i = 0
        while (key := OWN_MARK + hashlib.sha256(f"{i}{said}".encode("utf-8", "replace")).hexdigest()[:20]) in self.marked:
            i += 1
        self.marked.add(key)
        return key

    def told(self, g: _Met, places: list[Place], shown: int | None = None, folded: str = "") -> PlaceSet:
        numbers = [k for c in g.met[:NAMED] if (k := self.number.get(c.id))]
        rows = [self.place(p, numbers, _result(p, g.met)) for p in places]
        return PlaceSet(
            meets=[Effect(n=self.number.get(c.id, 0), text=_effect(c)) for c in g.met[:NAMED]],
            meets_more=max(0, len(g.met) - NAMED),
            ruled_out=[Effect(n=0, text=_effect(c)) for c in g.ruled_out[:NAMED]],
            ruled_out_more=max(0, len(g.ruled_out) - NAMED),
            places=rows, shown=len(rows) if shown is None else min(shown, len(rows)), folded=folded)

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
        n = 0                                              # an address finds the open ones by their place on the page
        for p in (p for g in out for s in g.sets for p in s.places):
            p.at = f"place-{(n := n + 1)}"
        for some, differs in zip(self.alike, (True, False), strict=True):
            if some:
                out.append(Group(title=self.left(some, differs),
                                 sets=[self.told(g, g.places) for g in some]))
        return out

    def left(self, some: list[_Met], differs: bool) -> str:
        """What the fold of the places that a model left says. Those unlike the open ones meet another change than these do, or use
        the same in another way: with other arguments, say, or another use of the result."""
        places = [p for g in some for p in g.places]
        n = len(places)
        if not differs or self.report:
            return f"{n} more, used differently" if differs else f"{n} more like this"

        def used(p: Place) -> set[str]:
            via = self.places.get(p.via or "")
            return {p.about, via.about} if via is not None else {p.about}
        above = {a for c in self.ch.connections if (p := self.places.get(c.place)) is not None for a in used(p)}
        same = sum(not above.isdisjoint(used(p)) for p in places)
        reached = f"reached by {'another change' if n - same == 1 else 'other changes'} in this batch"
        use = "the same changed code in another way"
        if same and same < n:
            return f"{many(n, 'more place')}: {n - same} {reached}, {same} that use{'s' * (same == 1)} {use}"
        return f"{many(n, 'more place')}, " + (f"which use{'s' * (n == 1)} {use}" if same else reached)

    def unconnected(self) -> list[Group]:
        """The places of a chapter where no connection is open, beside the changed code. Nothing was said about them, so the
        page folds them all under the code (R20); the report shows the first few."""
        out = []
        for i, g in enumerate(self.alike[0]):
            by: dict[int | None, list[str]] = defaultdict(list)
            for c in g.met[:NAMED]:
                by[self.home(c)].append(c.id)
            code = [self.code(at, causes) for at, causes in by.items()]
            if i or self.report:
                out.append(Group(title=self.title(g) if i else "", code=code, sets=[self.told(g, g.places, None if i else OPEN)]))
            else:
                out.append(Group(code=code or [self.code(k, []) for k in range(len(self.own[:OPEN]))],
                                 sets=[self.told(g, g.places, 0, self.unsaid(g))]))
        return out

    @staticmethod
    def unsaid(g: _Met) -> str:
        """What the fold of the places right under the changed code says."""
        n = len(g.places)
        verb = f"use{'s' * (n == 1)} {'it' if len(g.met) == 1 else 'them'}" if g.met else \
            f"can't meet the change: {'its' if n == 1 else 'their'} arguments rule it out" if g.ruled_out else "may use the change"
        return f"{many(n, 'place')} {verb}; nothing was said about {'it' if n == 1 else 'them'}"

    def title(self, g: _Met) -> str:
        """What a fold of places that meet the same effects says."""
        n = len(g.places)
        what = " and ".join(map(_change, g.met[:2])) + (f" and {len(g.met) - 2} more" if len(g.met) > 2 else "")
        verb = f"that {'meet' if self.report else 'use'}{'s' * (n == 1)} {what}" if g.met else \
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
        """A person's words, what the descriptions leave open, then what was read from the code; of each the main changelist's
        first, and those of one kind together. What a chapter above asks the same creator isn't asked again."""
        why = sorted(self.ch.why, key=lambda r: (r.source == "code", r.cl != self.main))
        kinds = list(dict.fromkeys((r.source, r.kind) for r in why))
        texts = {c.cl: words(c.author_text) for c in self.b.cls}
        reasons = [ReasonRow(kind=r.kind, told=KIND_TOLD[r.kind], text=r.text, cl=r.cl, source=r.source,
                             quote=_quoted(r.quote, [texts.get(r.cl, "")]) if r.source == "description" else r.quote)
                   for r in sorted(why, key=lambda r: kinds.index((r.source, r.kind)))]
        rows, asked, seen = [], 0, set()                   # `seen`: what this chapter asks itself
        for g in self.gaps:
            some, above = [], set()
            for q, cl in zip(g.questions, g.cls, strict=True):
                if q.text not in seen:
                    if (there := self.asked.get((cl, q.text))) is not None:
                        above.add(there)
                        continue
                    seen.add(q.text)
                    if (asked := asked + 1) <= ASKS:
                        some.append(asked_of(q))
                        if not self.report:
                            self.asked[cl, q.text] = self.n
            if g.text or some or above:
                rows.append(GapRow(text=g.text, asked=some, asked_in=sorted(above)))
        return Why(reasons=reasons, disputes=[self.disputed(i, d) for i, d in enumerate(self.ch.disputes, 1)],
                   open=rows, asked_more=max(0, asked - ASKS))

    def disputed(self, i: int, d: Dispute) -> DisputeRow:
        """What the author says and the code contradicts, with the code."""
        cited = [s for s in (*self.ch.behind, *self.ch.snippets) if s.id in d.cites]
        quote = _quoted(d.quote, [words(c.author_text) for c in self.b.cls])
        quote = quote if quote.endswith("..") else quote.removesuffix(".")             # the sentence round it ends in a full stop
        return DisputeRow(at=f"dispute-{i}", quote=quote, text=d.text, asks=STILL_RIGHT,
                          code=[CitedCode(path=s.path, line=s.first, side=s.side, rows=self.lines.rows(s)) for s in cited])

    def also(self) -> list[AlsoRows]:
        """The checks by kind. Many that say the same are one line; one of their kind that says something else stands before
        them, by itself, in sight unless there are many of those. The report has them by kind alone."""
        by: dict[str, list[Also]] = defaultdict(list)
        for a in self.ch.also:
            by[a.label or KIND_LABEL.get(a.kind, "To check")].append(a)
        out, n = [], 0
        for label, some in by.items():
            sorts: dict[tuple, list[Also]] = defaultdict(list)
            for a in some:
                if not self.report and (sort := _sort(a)) is not None:
                    sorts[sort].append(a)
            lines = [mine for mine in sorts.values() if len(mine) > ALIKE + 1]
            told = {id(a) for mine in lines for a in mine}
            # those of a sort of their own before those that say the same as another
            few = sorted((a for a in some if id(a) not in told), key=lambda a: len(sorts.get(_sort(a), "1")))
            for mine in (some if self.report else few, *lines):
                if not mine:
                    continue
                rows = [CheckRow(at=f"also-{n + k}", check=a.check, text=_row(a), path=a.path, line=a.line)
                        for k, a in enumerate(mine, 1)]
                n += len(rows)
                text = _alike(mine) if id(mine[0]) in told else ""
                most = ALIKE if text or self.report else UNLIKE
                shown = most if len(rows) > most + 1 else len(rows)
                if text and all(r.text.endswith(ANOTHERS) for r in rows):
                    shown = 0                              # three guesses say no more than their line does
                at = f"also-group-{len(out) + 1}" if text else ""
                out.append(AlsoRows(label=label, rows=rows, shown=shown, text=text, at=at))
        return out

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
            title, self.b.title, ch.source, ch.kind, [t and (t.title, t.what, t.hit) for t in (ch.issue, ch.solution)],
            [(c.verdict, c.text, effect(self.causes.get(c.cause)), place(self.places.get(c.place))) for c in ch.connections],
            [(m.differs, [place(self.places.get(i)) for i in m.places]) for m in ch.more],
            [(a.kind, a.text, a.path, a.label) for a in ch.also], [_asks(p) for p in _asking(ch)], [s.text for s in ch.unknown],
            ch.rewritten, ch.left_out, *([unseen] if (unseen := self.unseen()) else []), *([ch.lost] if ch.lost else []),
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

    def unseen(self) -> list[tuple[str, Side, str]]:
        """The batch's changed lines outside its code above, which only "All changes in this batch" shows: a reader who has read the
        chapter hasn't read them once they change. The report keeps the keys it has."""
        if self.report:
            return []
        shown = {(s.path, s.side, n) for s in self.own for n in s.changed}
        return [(r.path, r.side, text) for path in sorted(self.lines.runs) for r in self.lines.of(path, self.n)
                for n, text in enumerate(r.rows, r.first) if (r.path, r.side, n) not in shown]

    def evidence(self, cites: list[str]) -> Iterator[tuple[Cite, str, set[str]]]:
        """The lines that facts mark: a place, where an effect starts, and the changed lines of the batch's code. With the text of
        each, and the functions it stands in: they say where, not which line."""
        for i in cites:
            if i in self.around:
                p = self.places[i]
                yield Cite(path=p.at.path, side="after", line=p.at.line), p.at.text, {p.label}
            elif (s := next((s for s in self.own if s.id == i), None)) is not None:
                for n in s.changed:
                    yield Cite(path=s.path, side=s.side, line=n), s.rows[n - s.first], set(s.label.split(", "))
            elif (c := self.causes.get(i)) is not None and (home := self.home(c)) is not None:
                yield Cite(path=c.at.path, side=self.own[home].side, line=c.at.line), c.at.text, set()

    def named(self, text: str, cites: list[str]) -> Cite | None:
        """The first of the lines that have most of what a text names in code; a name that few of them have says more."""
        lines = [(at, set(_WORDS.findall(code)) - of) for at, code, of in self.evidence(cites)]
        names = {n for said in re.findall(r"`([^`\n]+)`", text) for n in _WORDS.findall(said)} - {"NULL"}
        rare = {n: 1 / k for n in names if (k := sum(n in there for _, there in lines))}
        score, i = max(((sum(rare.get(n, 0) for n in there), -i) for i, (_, there) in enumerate(lines)), default=(0, 0))
        return lines[-i][0] if score else None

    def cited(self, q: Point) -> Cite | None:
        """The line a point is about, where a comment on it goes (R39): one with what it names, else the place or the effect it
        rests on, else what the side effect that rests on the same marks; at last the first changed line of what it rests on."""
        text, cites = _asks(q), [*q.cites, *q.places]
        if at := self.named(text, cites):
            return at
        marks = [i for i in cites if i in self.around or i in self.causes]
        if at := next(self.evidence(marks), None):
            return at[0]

        def shared(c: Connection) -> int:
            home = self.home(self.causes.get(c.cause))
            return len({c.cause, c.place, *c.cites, *([self.own[home].id] if home is not None else [])} & set(cites))
        wrong = [c for c in self.ch.connections if c.verdict in ("side_effect", "unclear") and shared(c)]
        if wrong:
            c = max(wrong, key=shared)
            if at := self.named(c.text, cites):
                return at
            home = self.home(self.causes.get(c.cause))
            first = [c.cause, c.place] if home is not None and self.own[home].id in cites else [c.place, c.cause]
            if at := next(self.evidence(first), None):
                return at[0]
        return next((at for at, *_ in self.evidence(cites)), None)

    def view(self, title: str, seen: set[str], cls: list[ClRow], drawn: ChapterScene | None) -> ChapterView:
        ch, self.said = self.ch, self.key(title, seen)
        paths = dict.fromkeys([*self.b.files, *(p for p in self.lines.runs if self.lines.of(p, self.n))])
        changes = [self.lines.file(p, self.n) for p in paths]
        marks = [r.mark for f in changes for h in f.hunks for r in h.rows]
        scene = None
        if drawn is not None and drawn.scenes:
            best = drawn.best if 0 <= drawn.best < len(drawn.scenes) else 0
            scene = SceneView(scene=drawn.scenes[best], rows=drawn.rows[best])
        return ChapterView(
            n=self.n, key=self.said, title=self.b.title, ai=not self.b.other, changelists=cls, files=self.b.files,
            source=ch.source, why=self.why(), first="The need" if ch.kind == "new" else "The issue",
            issue=_topic(ch.issue), solution=_topic(ch.solution), lost=ch.lost,
            left_out=_left_out(ch.left_out), rewritten=ch.rewritten, numbers=len(self.number), groups=self.groups(),
            also=self.also(),
            questions=[QuestionRow(at=f"question-{i}", text=_asks(q), checks=q.checks, about=_about(q), cites=self.cited(q))
                       for i, q in enumerate(_asking(ch), 1)],
            to_check=[s.text for s in ch.to_check], unknown=[UnknownRow(at=f"unknown-{i}", text=s.text, checks=s.checks)
                                                             for i, s in enumerate(ch.unknown, 1)],
            untested=self.untested(), changes=changes, added=marks.count("add"), removed=marks.count("del"),
            loose=self.loose(), gone=len({i for m in ch.more for i in m.places if i not in self.places}),
            scene=scene, none_because=drawn.none_because if drawn is not None and scene is None else "")


_WORDS = re.compile(r"[A-Za-z_]\w*")


def asked_of(q: model.Ask) -> Ask:
    """A question to the creator; code words the one that is always the same."""
    return Ask(text=q.text, ai=q.text != ASKED)


def _check(a: Also) -> CheckRow:
    return CheckRow(check=a.check, text=a.text, path=a.path, line=a.line)


def _topic(t: model.Topic | None) -> TopicRow | None:
    return t and TopicRow(title=t.title, what=t.what, hit=t.hit)


def _asking(ch: Chapter) -> list[Point]:
    """The points this page lists as questions. One on a missing reason stands with the reasons, and one that is only good to know
    is left out, unless open checks rest on it: those stand nowhere else."""
    return [p for p in ch.points if p.kind in ("fix", "check") or p.kind == "note" and p.checks]


def _asks(p: Point) -> str:
    return p.ask or p.title


def _about(q: Point) -> list[About]:
    """The functions a point's checks are at, read from the start of their keys: kind|file|function|…. A name that has
    the separator in it can't be read back."""
    found = dict.fromkeys(tuple(k.split("|")[1:3]) for k in q.checks if k.count("|") >= 3)
    return [About(name=name, path=path) for path, name in found if path and name and not name.endswith("operator")]


# ------------------------------------------------------------------ the whole
def _checklist(chapters: list[tuple[int, ChapterView]]) -> list[OpenRow]:
    """Every row that people settle (R24): what may go wrong first, then the questions, what else is affected, and the rest."""
    first: dict[str, list[OpenRow]] = {"place": [], "question": [], "also": [], "other": []}

    def add(n: int, row: PlaceRow | DisputeRow | QuestionRow | CheckRow | UnknownRow | Untested, kind: str, checks: list[str],
            **more) -> None:
        first[kind].append(OpenRow(n=n, at=row.at, kind=kind, text=row.text, checks=checks, **more))
    for n, ch in chapters:
        for p in (p for g in ch.groups for s in g.sets for p in s.places if p.checks):
            wrong = p.verdict in ("side_effect", "unclear")
            add(n, p, "place" if wrong else "other", p.checks, verdict=p.verdict, path=p.path, line=p.line)
        for d in ch.why.disputes:
            add(n, d, "question", [], asks=d.asks)
        for q in ch.questions:
            add(n, q, "question", q.checks)
        for a in ch.also:
            if a.text:                                     # as one line (R35)
                first["also"].append(OpenRow(n=n, at=a.at, kind="also", text=a.text, checks=[r.check for r in a.rows]))
                continue
            for r in a.rows:
                add(n, r, "also", [r.check], path=r.path, line=r.line)
        for u in (u for u in ch.unknown if u.checks):
            add(n, u, "other", u.checks)
        if ch.untested is not None:
            add(n, ch.untested, "other", [r.check for r in ch.untested.rows])
    return [row for rows in first.values() for row in rows]


def _changelists(read: GuidedRead, b: Batch) -> list[ClRow]:
    """A batch's changelists, each with the batches that hold the rest of it."""
    return [ClRow(cl=c.cl, part=c.part, author_text=words(c.author_text), elsewhere=[
        n for n, o in enumerate(read.batches, 1) if o is not b and any(d.cl == c.cl for d in o.cls)]) for c in b.cls]


def _risk(ch: ChapterView) -> Risk | None:
    """The first side effect in the order of the page, else the questions."""
    bad = [p for g in ch.groups for s in g.sets for p in s.places if p.verdict == "side_effect"]
    if bad:
        return Risk(kind="side_effect", text=next(iter(sentences(bad[0].text)), ""), at=bad[0].at, more=len(bad) - 1)
    if ch.questions:
        return Risk(kind="question", text=f"{many(len(ch.questions), 'question')} to settle", at=ch.questions[0].at)
    return None


def _why_line(b: Batch, ch: Chapter, left_open: list[Gap], main: int | None) -> str:
    """Why a batch's change was made, in a line, or what is known of that: that no reason is given, or couldn't be confirmed.
    "" when nobody looked, or only the review's owner told it: then nobody can say that none is given."""
    texts = {c.cl: [words(c.author_text)] for c in b.cls}

    def quoted(r: model.Reason) -> str:
        return _quoted(r.quote, texts.get(r.cl, [])) if r.source == "description" else r.quote
    return ch.reason(main, quoted) or " ".join(g.text for g in left_open if g.text)


def _count(read: GuidedRead) -> str:
    known = {c.cl for b in read.batches for c in b.cls}
    batches = spelled(len(read.batches), "batch")
    return f"{spelled(len(known), 'changelist')}, in {batches[0].lower() + batches[1:]}" if known else batches


def view(read: GuidedRead, scenes: list[ChapterScene], title: str = "", report: bool = False) -> ReadView:
    """The read as data. `scenes`: those made for it so far. `title` goes into the chapters' keys, for the report, whose
    readers keep the marks of all reviews in one browser. `report`: folded places and missing reasons as the report has them;
    the rulings R18, R20 and R21 are for the page alone."""
    by = {c.batch: c for c in reversed(read.chapters)}
    drawn = {s.batch: s for s in scenes}
    number = {b.id: n for n, b in enumerate(read.batches, 1)}
    lines, seen, asked = _Lines(read), set(), {}
    batches, chapters = [], []
    for n, b in enumerate(read.batches, 1):
        ch, left_open = by.get(b.id) or Chapter(batch=b.id, source="none"), gaps(b, read.reasons)
        cls, main = _changelists(read, b), read.mostly(b)
        chapters.append(_Chapter(n, b, ch, lines, left_open, main, asked, report).view(title, seen, cls, drawn.get(b.id)))
        batches.append(BatchRow(n=n, key=chapters[-1].key, title=b.title, ai=not b.other, changelists=cls, files=b.files,
                                reach=_reach(b, chapters[-1]), why=_why_line(b, ch, left_open, main), risk=_risk(chapters[-1]),
                                disputed=next((d.at for d in chapters[-1].why.disputes), "")))
    none = not report and bool(batches) and all(b.why == NO_REASON for b in batches)
    for b in batches:
        b.why = "" if none else b.why
    used = {id(by[b.id]) for b in read.batches if b.id in by}
    unlisted = [_Chapter(0, Batch(id="", title="", parts=[]), ch, lines, [], None, asked, report).view(title, seen, [], None)
                for ch in read.chapters if id(ch) not in used]
    return ReadView(
        headline=read.headline, count=_count(read),
        why=NO_REASONS if none else "", passes=read.passes,
        systems=[SystemRow(name=s.name, does=s.does, batches=[number[b] for b in s.batches if b in number]) for s in read.systems],
        batches=batches, chapters=chapters, stray=[lines.file(p, None) for p in lines.runs if lines.of(p, None)],
        unlisted=unlisted, notes=[_note(t, number) for t in read.notes],
        checklist=_checklist([*((ch.n, ch) for ch in chapters), *((-1 - i, ch) for i, ch in enumerate(unlisted))]))
