"""What every way to draw a stored guided read shares: its words, its code as rows with what is highlighted and folded, whose lines
are whose, and the code round a place. The page's slides (`slides.py`), the page before them and the report (`view.py`) rest on it.
Nothing here chooses who may see what."""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator

from codetortoise.guided.blobs import OWN_MARK
from codetortoise.guided.model import Also, Batch, Chapter, Connection, GuidedRead, Point, Snippet
from codetortoise.guided.parts import Run, Side
from codetortoise.guided.places import Cause, Expr, Place, joins
from codetortoise.guided.shapes import AlsoRows, CheckRow, ClRow, CodeRow, FileRow, Fold, Hunk, Mark, SystemRow
from codetortoise.llm.passages import passage
from codetortoise.reading import KIND_LABEL

FAR = 3                               # lines kept each side of a change when a long function is folded
LONG = 24                             # a changed function of more lines than this has some folded
HEAD = 4                              # lines of its start kept, up to the one with its brace
SEEN = 6                              # lines of one highlighted expression kept
GAP = 6                               # fewer lines than this are not worth a fold
NAMED = 3                             # effects named for one place
ALIKE = 3                             # checks that say the same shown before the rest fold
UNLIKE = 8                            # and of those that say different things
INLINE = 90                           # characters of an expression named in a sentence
WHOLE = 200                           # a sentence of an author under this is quoted whole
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


def also_rows(also: list[Also], report: bool = False) -> list[AlsoRows]:
    """The checks by kind. Many that say the same are one line; one of their kind that says something else stands before
    them, by itself, in sight unless there are many of those. `report`: by kind alone."""
    by: dict[str, list[Also]] = defaultdict(list)
    for a in also:
        by[a.label or KIND_LABEL.get(a.kind, "To check")].append(a)
    out, n = [], 0
    for label, some in by.items():
        sorts: dict[tuple, list[Also]] = defaultdict(list)
        for a in some:
            if not report and (sort := _sort(a)) is not None:
                sorts[sort].append(a)
        lines = [mine for mine in sorts.values() if len(mine) > ALIKE + 1]
        told = {id(a) for mine in lines for a in mine}
        # those of a sort of their own before those that say the same as another
        few = sorted((a for a in some if id(a) not in told), key=lambda a: len(sorts.get(_sort(a), "1")))
        for mine in (some if report else few, *lines):
            if not mine:
                continue
            rows = [CheckRow(at=f"also-{n + k}", check=a.check, text=_row(a), path=a.path, line=a.line)
                    for k, a in enumerate(mine, 1)]
            n += len(rows)
            text = _alike(mine) if id(mine[0]) in told else ""
            most = ALIKE if text or report else UNLIKE
            shown = most if len(rows) > most + 1 else len(rows)
            if text and all(r.text.endswith(ANOTHERS) for r in rows):
                shown = 0                              # three guesses say no more than their line does
            at = f"also-group-{len(out) + 1}" if text else ""
            out.append(AlsoRows(label=label, rows=rows, shown=shown, text=text, at=at))
    return out


_DETAILS = {": left out of the answer: ": ": some of the answer was left out",
            ": problems in the answer used: ": ": some of the answer had problems"}
_CHAPTER = re.compile(r"chapter (B\d+)(?=:)")           # the start of a note on a chapter's answer
_UNASKED = re.compile(r"(?<=; no explanation for )(?:B\d+|the opening)(?:, (?:B\d+|the opening))*$")
_JUDGED = re.compile(r'(reasons: CL \d+, \w+, (?:only its passage is shown|left out): ".*?"): .*', re.S)
_ABOUT = {"opening": "the opening", "reasons": "the reasons", "batches": "the batches"}
_LOOKS = re.compile(r"second look(?: at ([^:]*))?:")   # the start of a note on a second look's call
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
         "the first answer stands": "{} {} not made anew; the first answer stands.",
         "the first answer's verdicts stand": "{} was not finished; what it said first stands.",
         "nobody checked the issues, solutions and points": "Nobody checked the issues, solutions and points{2}."}
_MISSING = tuple(_ENDS)[:5]
_DONE = {"explained the batch": "explained", "wrote the opening": "written", "grouped the changes": "made",
         "checked the reasons": "checked", "looked for the reasons": "looked for", "checked what was written": "made"}
_BY_ANOTHER = re.compile(rf"; [^;]* ({'|'.join(_DONE)})(?: on a fresh try)?$")


# what a second look did to a text, which stands in the note with what was said of it -> what everybody is told of so many
_DID = {"gave way to another": "replaced {}", "lost a sentence": "took out {}", "is left out": "took out {}",
        "is to check, not to fix": "found no proof for {}", "stays as it was": "said nothing of {}",
        "stands as it was": "found nothing better for {}",
        "stands, though a point goes against it": "let {} stand, though a point goes against it"}
_LOOK = re.compile(rf'chapter (B\d+): [^":]* ({"|".join(_DID)}): "')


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


def told_notes(read: GuidedRead) -> list[str]:
    """The notes on how a read was made, for a reader. Of a second look only what it did, and to how many texts of a batch: what
    it refused, and why, is the creator's alone and stands in the chapter."""
    number = {b.id: n for n, b in enumerate(read.batches, 1)}
    looks = [(m[1], _DID[m[2]]) if (m := _LOOK.match(t)) else None for t in read.notes]
    out: dict[object, str] = {}
    for i, (text, look) in enumerate(zip(read.notes, looks, strict=True)):
        out[look or i] = _numbered(f"chapter {look[0]}: a second look {look[1].format(many(looks.count(look), 'text'))}", number
                                   ) if look else _note(text, number)
    return list(out.values())


def _note(text: str, number: dict[str, int]) -> str:
    """A note on how the read was made, for a reader: without ids, what a model or a check says in ids, or why a call failed
    (`troubles` has that). All else, such as a quoted text, stays."""
    told = _numbered(text, number)
    about = told.partition(":")[0]
    of = ""
    if m := _LOOKS.match(text):
        some = ", ".join(_numbered(f"chapter {i}:", number)[:-1] for i in re.findall(r"B\d+", m[1] or ""))
        about, of = "the second look" + f" at {some}" * bool(some), f" of {some}" * bool(some)
    about, were = _ABOUT.get(about, about), "were" if about in ("reasons", "batches") else "was"
    about = about[0].upper() + about[1:]
    if m := _BY_ANOTHER.search(told):
        return f"{about} {were} {_DONE[m[1]]} by another model than the first."
    for end, plain in _ENDS.items():
        if f"; {end}" in told and (told.endswith(end) or end.endswith(" ")):
            about = "The check of the reasons" if about == "The reasons" and "verdicts" in end else about
            return plain.format(told.rpartition(end)[2] if end.endswith(" ") else about, were, of)
    for details, told in _DETAILS.items():
        if details in text:
            text = text.partition(details)[0] + told
    if m := _JUDGED.match(text):
        text = m[1]
    return _numbered(text, number)


_WORDS = re.compile(r"[A-Za-z_]\w*")


def named_in(text: str) -> set[str]:
    """What a text names in code."""
    return {n for said in re.findall(r"`([^`\n]+)`", text) for n in _WORDS.findall(said)} - {"NULL"}


def words_of(code: str) -> set[str]:
    return set(_WORDS.findall(code))


def closest(text: str, lines: list[tuple[str, set[str]]]) -> int | None:
    """Which of these lines has most of what a text names in code; a name that few of them have says more. The first of equals;
    None: none has any. Each comes with the names in it that don't count, such as the function it stands in."""
    has = [words_of(code) - of for code, of in lines]
    rare = {n: 1 / k for n in named_in(text) if (k := sum(n in there for there in has))}
    score, i = max(((sum(rare.get(n, 0) for n in there), -i) for i, there in enumerate(has)), default=(0, 0))
    return -i if score else None


def _changelists(read: GuidedRead, b: Batch) -> list[ClRow]:
    """A batch's changelists, each with the batches that hold the rest of it."""
    return [ClRow(cl=c.cl, part=c.part, author_text=words(c.author_text), elsewhere=[
        n for n, o in enumerate(read.batches, 1) if o is not b and any(d.cl == c.cl for d in o.cls)]) for c in b.cls]


def system_rows(read: GuidedRead) -> list[SystemRow]:
    number = {b.id: n for n, b in enumerate(read.batches, 1)}
    return [SystemRow(name=s.name, does=s.does, batches=[number[b] for b in s.batches if b in number]) for s in read.systems]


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


def folds_of(rows: list[CodeRow], kept: set[int]) -> list[Fold]:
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


# ------------------------------------------------------------------ places
def met_by(ch: Chapter, p: Place, places: dict[str, Place]) -> list[Cause]:
    """The effects a place meets, by the rule its facts were gathered with, those its own arguments rule out among them. What
    comes through another call is that call's result, so only what may change a result comes that way. `places`: the chapter's,
    by their ids."""
    via = places.get(p.via or "")
    by_call = via is not None and via.kind == "call"
    return [c for c in ch.causes if joins(c, p, via)
            and (not by_call or c.kind in ("returns", "body") or p.about in (c.node, c.field))]


def code_round(p: Place, s: Snippet | None, lines: _Lines, numbers: Iterable[int] = ()) -> tuple[list[CodeRow], bool]:
    """The lines round a place, with its expression highlighted, and whether that was found in them. `numbers`: those of what it
    meets."""
    spans = _find(p.at, s) if s is not None else {}
    rows = lines.rows(s) if s is not None else []
    while rows and not rows[0].text.strip():
        rows.pop(0)
    while rows and not rows[-1].text.strip():
        rows.pop()
    for k in numbers or [0]:
        _highlight(rows, "after", spans, k)
    return rows, bool(spans)


# ------------------------------------------------------------------ what marks go by
def _asking(ch: Chapter) -> list[Point]:
    """The points this page lists as questions. One on a missing reason stands with the reasons, and one that is only good to know
    is left out, unless open checks rest on it: those stand nowhere else."""
    return [p for p in ch.points if p.kind in ("fix", "check") or p.kind == "note" and p.checks]


def _asks(p: Point) -> str:
    return p.ask or p.title


def chapter_key(title: str, b: Batch, ch: Chapter, lines: _Lines, n: int, seen: set[str], report: bool = False) -> str:
    """What a reader's marks on this chapter are kept under: what the chapter says, so that they last while it says the
    same, and `title`, for a place that several reviews share. Ids, line numbers and the batch's place in the list change
    without it, and so does a text that its creator had written again: what people said and settled there stays. `n`: the
    batch's place, for its lines. `seen`: the keys given so far; chapters that say the same get one each.
    The report keeps the keys it has, which don't tell of `_unseen`."""
    causes, places = {c.id: c for c in ch.causes}, {p.id: p for p in ch.places}
    own, told = [s for s in ch.snippets if s.id not in places], ch.first or ch

    def effect(c: Cause | None) -> tuple:
        return (c.kind, c.at.path, c.at.text, c.when, c.conditional) if c else ()

    def place(p: Place | None) -> tuple:
        return (p.label, p.at.path, p.at.text, p.kind, p.handling, p.changed) if p else ()
    said = repr((
        title, b.title, ch.source, ch.kind, [t and (t.title, t.what, t.hit) for t in (told.issue, told.solution)],
        [(c.verdict, c.text, effect(causes.get(c.cause)), place(places.get(c.place))) for c in ch.connections],
        [(m.differs, [place(places.get(i)) for i in m.places]) for m in ch.more],
        [(a.kind, a.text, a.path, a.label) for a in ch.also], [_asks(p) for p in _asking(ch)], [s.text for s in ch.unknown],
        ch.rewritten, ch.left_out, *([unseen] if not report and (unseen := _unseen(own, lines, n)) else []),
        *([told.lost] if told.lost else []),
        *([[s.text for s in ch.to_check]] if ch.to_check else []), *([[a.text for a in ch.untested]] if ch.untested else []),
        *([[(r.kind, r.text, r.quote, r.source) for r in ch.why]] if ch.why else []),
        *([[(d.quote, d.text) for d in ch.disputes]] if ch.disputes else []),
        [(s.path, s.side, s.rows, [n - s.first for n in s.changed]) for s in own]))
    return _new_key("guided-read-", said, seen)


def _unseen(own: list[Snippet], lines: _Lines, n: int) -> list[tuple[str, Side, str]]:
    """The batch's changed lines outside its code above, which only "All changes in this batch" shows: a reader who has read the
    chapter hasn't read them once they change."""
    shown = {(s.path, s.side, k) for s in own for k in s.changed}
    return [(r.path, r.side, text) for path in sorted(lines.runs) for r in lines.of(path, n)
            for k, text in enumerate(r.rows, r.first) if (r.path, r.side, k) not in shown]


def _new_key(prefix: str, said: str, seen: set[str]) -> str:
    """A key made from what is said, and put among those `seen`: what says the same gets another."""
    i = 0
    while (key := prefix + hashlib.sha256(f"{i}{said}".encode("utf-8", "replace")).hexdigest()[:20]) in seen:
        i += 1
    seen.add(key)
    return key


def chapter_keys(read: GuidedRead, lines: _Lines) -> list[tuple[Chapter, str]]:
    """Each batch's chapter with its key, in the order of the batches, then the chapters of no batch with theirs."""
    by, seen = {c.batch: c for c in reversed(read.chapters)}, set()
    listed = [(n, b, by.get(b.id) or Chapter(batch=b.id, source="none")) for n, b in enumerate(read.batches, 1)]
    used = {id(ch) for _, _, ch in listed}
    rest = [(0, Batch(id="", title="", parts=[]), ch) for ch in read.chapters if id(ch) not in used]
    return [(ch, chapter_key("", b, ch, lines, n, seen)) for n, b, ch in (*listed, *rest)]


def own_keys(ch: Chapter, key: str) -> list[str]:
    """For each connection of a chapter with this key, the key of the mark that settles it when it tells of harm and has no check
    (R34), else "". It is made from what is said, without a line number, so a new read that says the same keeps the mark. Two that
    say the same get one each."""
    places, seen = {p.id: p for p in ch.places}, set()

    def said(c: Connection) -> str:
        p = places.get(c.place)
        return repr((key, p and (p.label, p.at.path, p.at.text), c.verdict, c.text))
    return [_new_key(OWN_MARK, said(c), seen) if c.verdict in ("side_effect", "unclear") and not c.checks else ""
            for c in ch.connections]
