"""A guided read as one HTML file (spec 2026-12-24-guided-read §5.1, §5.3, §10 step 2): to read it, often on a phone, and
to judge each of its chapters. It asks nothing of a network. All it shows comes from the stored read, no file is read.

Every string of the read is data, written by an author, a model or a compiler: `_e`, `_prose` and `_codes` are the only
ways into the page. The style sheet and the script are in `report_page.py`; the page's policy allows those two alone."""
from __future__ import annotations

import base64
import hashlib
import html
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from itertools import groupby

from codetortoise.guided.facts import no_test_line
from codetortoise.guided.model import (
    ASKED,
    KIND_TOLD,
    Also,
    Batch,
    Chapter,
    ClReasons,
    Connection,
    GuidedRead,
    Question,
    Reason,
    Snippet,
)
from codetortoise.guided.parts import Run, Side
from codetortoise.guided.places import MOST_REACHED, Cause, Expr, Place, joins
from codetortoise.guided.report_page import SCRIPT, STYLE
from codetortoise.reading import KIND_LABEL

FAR = 3                               # lines kept each side of a change when a long function is folded
LONG = 24                             # a changed function of more lines than this has some folded
HEAD = 4                              # lines of its start kept, up to the one with its brace
SEEN = 6                              # lines of one highlighted expression kept
OPEN = 3                              # places shown at once when a model connected none
NAMED = 3                             # effects named for one place
COLORS = 4
GAP = 6                               # fewer lines than this are not worth a fold
LOST = '<p class="s muted">Something was left out here because it couldn\'t be confirmed.</p>'
ASKS = 3                              # questions for the creator in one chapter
ALIKE = 3                             # checks of one kind shown before the rest fold
TOLD = 3                              # functions without a test named before the rest fold
FILES = 4                             # files named for a batch; its changes name them all
AUTHOR = 240                          # characters of an author's first line in the list of batches
WORDS = 140                           # characters of an author's words shown before the rest fold: 3 lines on a phone
LINES = 3                             # or that many lines of them
INLINE = 90                           # characters of an expression named in a sentence
VERDICT = {"copes": "Copes", "ignores": "Ignores it", "side_effect": "Side effect", "unclear": "Unclear"}
COUNT = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"]
# control characters, those that reorder a line as it is read, invisible ones, and halves of a character
_HIDDEN = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ud800-\udfff]")


# ------------------------------------------------------------------ text
def _e(text: str) -> str:
    """Text for the page, in an element or a quoted attribute. A character nobody could see is spelled out."""
    return html.escape(_HIDDEN.sub(lambda m: f"‹U+{ord(m[0]):04X}›", text), quote=True)


def _prose(text: str) -> str:
    """A sentence, with what stands between backticks as code."""
    return re.sub(r"`([^`\n]+)`", r"<code>\1</code>", _e(text))


def _words(text: str) -> str:
    """An author's words, whichever way their lines end."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _codes(text: str) -> str:
    """An expression named in a sentence: on one line, and cut when it is long."""
    flat = " ".join(text.split())
    return f"<code>{_e(flat if len(flat) <= INLINE else flat[:INLINE - 1] + '…')}</code>"


def _ai(on: bool) -> str:
    """The faint edge at the left of a model's text."""
    return ' class="ai"' if on else ""


def _many(n: int, noun: str) -> str:
    return f"{n:,} {noun}{'es' if noun.endswith('ch') else 's'}" if n != 1 else f"1 {noun}"


def _spelled(n: int, noun: str) -> str:
    return _many(n, noun).replace(f"{n}", COUNT[n], 1) if n < len(COUNT) else _many(n, noun)


def _fold(cls: str, summary: str, body: str) -> str:
    return f'<details class="{cls}"><summary>{summary}</summary>{body}</details>'


def _items(texts: Iterable[str], cls: str) -> str:
    return f'<ul class="{cls}">' + "".join(f"<li>{t}</li>" for t in texts) + "</ul>"


# ------------------------------------------------------------------ code
@dataclass
class _Row:
    """A line of code as shown. `marks`: (first character, the one past the last, number of the effect; 0: it has none)."""
    n: int
    text: str
    sign: str = " "                   # "+", "−", or "~" for a line that another batch changes
    marks: list[tuple[int, int, int]] = field(default_factory=list)
    cl: str = ""                      # a heading over it: the changelist


SIGNS = {"+": " a", "−": " d", "~": " o", " ": ""}


def _at(row: str, col: int) -> int:
    """The character of a line that a UTF-16 column stands at."""
    return len(row.encode("utf-16-le", "surrogatepass")[:max(col, 0) * 2].decode("utf-16-le", "surrogatepass"))


def _find(at: Expr, s: Snippet) -> dict[int, tuple[int, int]]:
    """Where an expression stands in a snippet: line -> its characters, for the lines that are shown. Nothing unless
    each of these reads just as the expression does: wrong text is never highlighted."""
    rows, out = at.text.split("\n"), {}
    if not at.text.strip() or at.path != s.path or len(rows) != at.end_line - at.line + 1:
        return {}
    for i, want in enumerate(rows):
        k = at.line + i - s.first
        if not 0 <= k < len(s.rows):
            continue
        row = s.rows[k]
        a = _at(row, at.col) if i == 0 else 0
        b = _at(row, at.end_col) if i == len(rows) - 1 else len(row)
        if row[a:b] != want:
            return {}
        a += len(want) - len(want.lstrip())
        if want.strip():
            out[at.line + i] = (a, b)
    return out


def _marked(r: _Row, cut: int, seen: set[int]) -> str:
    """A line's text from character `cut` on, its expressions highlighted, each number before its expression's start."""
    ends = sorted({cut, len(r.text), *(max(c, cut) for a, b, _ in r.marks for c in (a, b))})
    out = []
    for a, b in zip(ends, ends[1:], strict=False):
        on = [(q - p, k) for p, q, k in r.marks if p <= a and b <= q]
        for _, k in on:
            if k and k not in seen:
                seen.add(k)
                out.append(_number(k))
        text = _e(r.text[a:b])
        out.append(f'<mark class="{_color(min(on, key=lambda m: m[0])[1])}">{text}</mark>' if on else text)
    return "".join(out)


def _number(k: int) -> str:
    return f'<b class="k">{k}</b>' if k else ""


def _color(k: int) -> str:
    """The class of an effect's color; a neutral one when it has no number."""
    return f"k{(k - 1) % COLORS + 1}" if k else "k0"


def _kept(rows: list[_Row]) -> set[int]:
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
        for _, _, k in r.marks:
            count[k] += 1
            marked += [i] * (count[k] <= SEEN)

    def near(hits: list[int]) -> set[int]:
        return head | {k for i in hits for k in range(i - FAR, i + FAR + 1) if 0 <= k < len(rows)}
    changed = [i for i, r in enumerate(rows) if r.sign in "+−"]
    kept = near(marked + changed)
    return kept if len(kept) <= LONG else near(marked or changed[:1])


def _code(rows: list[_Row], kept: set[int] | None = None) -> str:
    """Lines of code in a box that scrolls sideways, without the indentation they share. Those not in `kept` are folded."""
    lead = [r.text[:len(r.text) - len(r.text.lstrip())] for r in rows if r.text.strip()]
    cut = 0
    while lead and all(len(t) > cut and t[cut] == lead[0][cut] for t in lead):
        cut += 1
    seen: set[int] = set()
    lines = []
    for r in rows:
        head = f'<div class="h">{_e(r.cl)}</div>' if r.cl else ""
        text = _marked(r, min(cut, len(r.text)), seen)
        lines.append(f'{head}<div class="l{SIGNS[r.sign]}"><i>{r.n or ""} {r.sign}</i>{text}</div>')
    if kept is not None:
        out, i = [], 0
        while i < len(rows):
            j = i
            while j < len(rows) and j not in kept:
                j += 1
            hidden = "".join(lines[i:j])
            out.append(_fold("gap", _more_lines(rows[i:j]), hidden) if j - i >= GAP else hidden)
            out += lines[j:j + 1]
            i = j + 1
        lines = out
    return '<div class="code">' + "".join(lines) + "</div>"


def _more_lines(rows: list[_Row]) -> str:
    changed = sum(r.sign in "+−" for r in rows)
    if changed == len(rows):
        return f"{changed} more changed lines"
    return f"{len(rows)} more lines" + (f", {changed} of them changed" if changed else "")


class _Lines:
    """Every changed line: who owns it, and where a removed one stood among those that stay."""

    def __init__(self, read: GuidedRead):
        self.batch = {pid: n for n, b in enumerate(read.batches, 1) for pid in b.parts}
        self.owner: dict[tuple[str, Side], dict[int, Run]] = defaultdict(dict)
        self.runs: dict[str, list[Run]] = defaultdict(list)
        for r in read.runs:
            self.runs[r.path].append(r)
            self.owner[(r.path, r.side)].update({n: r for n in range(r.first, r.last + 1)})
        self.above: dict[int, int] = {}                    # a run -> how many lines that stay are above it in its file
        for runs in self.runs.values():
            gone = {"before": 0, "after": 0}
            for r in sorted(runs, key=lambda r: r.first):
                self.above[id(r)] = r.first - 1 - gone[r.side]
                gone[r.side] += r.last - r.first + 1
            runs.sort(key=lambda r: (self.above[id(r)], r.side == "after", r.first))

    def of(self, path: str, n: int | None) -> list[Run]:
        """The runs of a batch in a file, in the order they are read. None: those of no batch."""
        return [r for r in self.runs[path] if self.batch.get(r.part) == n]

    def others(self, s: Snippet) -> list[int]:
        """The batches that change the lines of a snippet marked as others'."""
        there = self.owner[(s.path, s.side)]
        return sorted({n for k in s.others if k in there and (n := self.batch.get(there[k].part))})

    def rows(self, s: Snippet, n: int | None = None) -> list[_Row]:
        """A snippet's lines; with those batch `n` removed there, when it is given."""
        mine, others = set(s.changed), set(s.others)
        sign = "−" if s.side == "before" else "+"
        gone = [r for r in self.of(s.path, n) if r.side == "before"] if n and s.side == "after" else []
        there = self.owner[(s.path, "after")]
        new = sum(1 for k in there if k < s.first)
        out = []
        for i, text in enumerate(s.rows):
            line = s.first + i
            above = line - 1 - new                         # the lines that stay above this one
            new += line in there
            while gone and self.above[id(gone[0])] <= above:
                r = gone.pop(0)
                if i or self.above[id(r)] == above and line in mine:      # not what was removed above the snippet
                    out += [_Row(0, t, "−") for t in r.rows]
            out.append(_Row(line, text, sign if line in mine else "~" if line in others else " "))
        return out


# ------------------------------------------------------------------ the opening
def _link(n: int, text: str) -> str:
    return f'<a class="tap" href="#batch-{n}">{text}</a>'


def _cl_names(read: GuidedRead, b: Batch) -> list[str]:
    """A batch's changelists, each with the batches that hold the rest of it."""
    out = []
    for c in b.cls:
        also = [str(n) for n, o in enumerate(read.batches, 1) if o is not b and any(d.cl == c.cl for d in o.cls)]
        rest = "some of it" if not also else f"also in {len(also)} other batches" if len(also) > 3 else \
            f"also in batch{'es' * (len(also) > 1)} {', '.join(also)}"
        out.append(f"CL {c.cl}" + (f" ({rest})" if c.part else ""))
    return out


def _reach(b: Batch) -> str:
    if b.reach >= MOST_REACHED:
        return f"Reaches {MOST_REACHED} or more functions that it leaves unchanged"
    if b.reach:
        return f"Reaches {_many(b.reach, 'function')} that it leaves unchanged"
    return "No unchanged function was found that uses it"


def _files(b: Batch) -> list[str]:
    more = len(b.files) - FILES
    return [f"<code>{_e(f)}</code>" for f in b.files[:FILES]] + ([f"{more} more"] if more > 0 else [])


def _batches(read: GuidedRead) -> str:
    rows, by = [], {c.batch: c for c in reversed(read.chapters)}
    for n, b in enumerate(read.batches, 1):
        why = by[b.id].reason() if b.id in by else ""
        words = "".join(f'<p class="s muted">{_e(name)}{": " * bool(c.author_text)}{_e(_first_line(c.author_text))}</p>'
                        for name, c in zip(_cl_names(read, b), b.cls, strict=True))
        rows.append(f'<li><span class="n">{n}</span><div{_ai(not b.other)}>'
                    f'<a class="go" href="#batch-{n}">{_prose(b.title)}</a>{words}{f"<p>{_prose(why)}</p>" if why else ""}</div>'
                    f'<div class="side s">{"".join(_files(b))}</div><div class="side s">{_reach(b)}</div></li>')
    known = {c.cl for b in read.batches for c in b.cls}
    batches = _spelled(len(read.batches), "batch")
    title = f"{_spelled(len(known), 'changelist')}, in {batches[0].lower() + batches[1:]}" if known else batches
    return f'<h2>{title}</h2><ol class="batches">{"".join(rows)}</ol>'


def _first_line(text: str) -> str:
    line = _words(text).split("\n")[0]
    return line if len(line) <= AUTHOR else line[:AUTHOR - 1] + "…"


def _first_lines(text: str) -> str:
    """What is shown at once of an author's words."""
    some = "\n".join(_words(text).split("\n")[:LINES]).rstrip()
    return some if len(some) <= WORDS else some[:WORDS - 1] + "…"


def _question(text: str, before: str = "") -> str:
    return f"<p{_ai(text != ASKED)}>{before}{_prose(text)}</p>"


def _creator(read: GuidedRead) -> str:
    """What was found on each changelist, and what its creator would be asked."""
    if not read.reasons:
        return ""
    found = {c.cl: c for c in read.reasons}
    rows = []
    for cl in sorted(found.keys() | {c.cl for b in read.batches for c in b.cls}):
        c = found.get(cl)
        told = c.found() if c else "not looked at"
        asked = "".join(_question(q.text) for q in c.questions) or "<p>Nothing to ask.</p>" if c else ""
        rows.append(f'<li class="cl"><b>CL {cl}</b><p class="s muted">{_e(told[0].upper() + told[1:])}.</p>{asked}</li>')
    return ('<section class="creator"><h2>What the creator would be asked while the review is being built</h2>'
            f'<p>This screen isn\'t built yet.</p><ul class="rows">{"".join(rows)}</ul></section>')


def _systems(read: GuidedRead) -> str:
    """The systems in their order, what passes between neighbours between them, and any other passes in a list."""
    if not read.systems:
        return ""
    number = {b.id: n for n, b in enumerate(read.batches, 1)}
    out, left = [], list(read.passes)
    for i, s in enumerate(read.systems):
        if i:
            before = read.systems[i - 1].name
            for arrow, ends in (("→", (before, s.name)), ("←", (s.name, before))):
                for p in [p for p in left if (p.src, p.dst) == ends]:
                    left = [q for q in left if q is not p]
                    out.append(f'<div class="pass"><b>{arrow}</b>{_prose(p.text)}</div>')
        links = "".join(_link(number[b], f"Batch {number[b]}") for b in s.batches if b in number)
        out.append(f'<div class="box{" on" * bool(links)}"><strong>{_e(s.name)}</strong><span>{_prose(s.does)}</span>'
                   f"{f'<div>{links}</div>' if links else ''}</div>")
    rest = _items((f"<b>{_e(p.src)}</b> → <b>{_e(p.dst)}</b>: {_prose(p.text)}" for p in left), "passes s") if left else ""
    tall = " tall" * (len(read.systems) > 4)
    return ('<h2>How this code works, and where the batches land</h2><div class="ai picture">'
            f'<div class="systems{tall}">{"".join(out)}</div>{rest}</div>')


# ------------------------------------------------------------------ connected code
def _where(path: str, line: int | None) -> str:
    return _e(path) + (f", line {line}" if line else "")


def _lost(at: Expr) -> str:
    """An expression that isn't in the code beside it, in words."""
    return f"{_codes(at.text)} in {_where(at.path, at.line)}" if at.text.strip() else _where(at.path, at.line)


def _others(lines: _Lines, s: Snippet) -> str:
    found = lines.others(s)
    return f"lines with ~ change in batch{'es' * (len(found) > 1)} {', '.join(map(str, found))}" if found else ""


def _highlight(rows: list[_Row], spans: dict[int, tuple[int, int]], k: int) -> None:
    for r in rows:
        if r.n in spans:
            r.marks.append((*spans[r.n], k))


def _effect(c: Cause) -> str:
    """An effect in words: its expression, and when it happens."""
    when = f" when {_codes(c.when)}" + ", among other conditions" * c.conditional if c.when else \
        " under some conditions" * c.conditional
    return (_codes(c.at.text) if c.at.text.strip() else "the change") + when


def _result(p: Place, met: list[Cause]) -> str:
    """How a place uses what it meets, where that is known."""
    if p.kind != "call":
        return "reads it" if p.kind == "reads" else "names it"
    if p.handling == "unknown" or p.handling == "ignored" and all(c.kind != "returns" for c in met):
        return ""                                          # a function without a result has none to ignore
    return "result " + _e({"ignored": "not used"}.get(p.handling, p.handling))


@dataclass
class _Group:
    """Places that meet the same effects."""
    met: list[Cause]
    ruled_out: list[Cause]
    places: list[Place] = field(default_factory=list)


def _file(lines: _Lines, path: str, runs: list[Run], links: str = "") -> str:
    """Changed lines of a file, each hunk under its changelist."""
    rows: list[_Row] = []
    last = None
    for r in runs:
        here = (lines.above[id(r)], r.cl)
        new = [_Row(r.first + i, t, "+" if r.side == "after" else "−") for i, t in enumerate(r.rows)]
        if new and here != last:
            new[0] = replace(new[0], cl=f"CL {r.cl}" if r.cl is not None else "changelist not known")
            last = here
        rows += new
    body = _code(rows) if rows else '<p class="lost">No changed lines to show.</p>'
    return f'<div class="snip"><header><h4>{_e(path)}</h4>{links}</header>{body}</div>'


def _about(q: Question) -> str:
    """The functions a question's checks are at, read from the start of their keys: kind|file|function|…. A name that has
    the separator in it can't be read back."""
    found = [k.split("|")[1:3] for k in q.checks if k.count("|") >= 3]
    told = dict.fromkeys(f"<code>{_e(name)}</code>, {_e(path)}" for path, name in found
                         if path and name and not name.endswith("operator"))
    return f'<p class="s muted">about {"; ".join(told)}</p>' if told else ""


class _Chapter:
    """One chapter being written."""

    def __init__(self, n: int, b: Batch, ch: Chapter, lines: _Lines, found: dict[int, ClReasons] | None = None):
        self.found = found or {}                           # by changelist; one that nobody looked at isn't there
        self.n, self.b, self.ch, self.lines = n, b, ch, lines
        self.causes = {c.id: c for c in ch.causes}
        self.places = {p.id: p for p in ch.places}
        self.around = {s.id: s for s in ch.snippets if s.id in self.places}
        self.own = [s for s in ch.snippets if s.id not in self.places]
        self.number = {c: k for k, c in enumerate(dict.fromkeys(c.cause for c in ch.connections), 1)}
        self.groups = [self.grouped(differs) for differs in (True, False)]
        if not ch.connections:                             # nothing is connected: the effects its places meet are numbered
            self.groups = [sorted(self.groups[0] + self.groups[1], key=lambda g: not g.met)]
            met = dict.fromkeys(c.id for g in self.groups[0] for c in g.met[:NAMED])
            self.number = {c: k for k, c in enumerate(met, 1)}

    def grouped(self, differs: bool) -> list[_Group]:
        """The places not opened that are, or aren't, unlike the open ones, by the effects they meet."""
        by: dict[tuple, _Group] = {}
        for i in dict.fromkeys(i for m in self.ch.more if m.differs is differs for i in m.places):
            if (p := self.places.get(i)) is not None:
                g = self.meets(p)
                by.setdefault((tuple(c.id for c in g.met), tuple(c.id for c in g.ruled_out)), g).places.append(p)
        return list(by.values())

    def meets(self, p: Place) -> _Group:
        """The effects a place meets, by the rule its facts were gathered with, and those its own arguments rule out. What
        comes through another call is that call's result, so only what may change a result comes that way."""
        via = self.places.get(p.via or "")
        by_call = via is not None and via.kind == "call"
        found = [c for c in self.ch.causes if joins(c, p, via)
                 and (not by_call or c.kind in ("returns", "body") or p.about in (c.node, c.field))]
        found.sort(key=lambda c: self.number.get(c.id, len(found) + COLORS))       # the first few are named: those numbered
        return _Group([c for c in found if c.id not in p.unreachable], [c for c in found if c.id in p.unreachable])

    # -------------------------------------------------------------- the changed code
    def home(self, c: Cause | None) -> int | None:
        """The snippet of the batch's code that shows an effect."""
        side = "before" if c is not None and c.kind == "removed" else "after"
        return next((i for i, s in enumerate(self.own) if c is not None and s.side == side and _find(c.at, s)), None)

    def changed_code(self, i: int | None, causes: list[str]) -> str:
        if i is None:                                      # the code isn't shown
            told = "".join(f"<p>{_number(self.number.get(c, 0))} {_lost(self.causes[c].at)}</p>" for c in causes
                           if c in self.causes)
            return f'<div class="snip from-code"><header><b class="f">What changed</b>{told}</header></div>'
        s = self.own[i]
        rows = self.lines.rows(s, self.n)
        for c in causes:
            _highlight(rows, _find(self.causes[c].at, s), self.number[c])
        cls = {cl for n, cl in enumerate(s.cls, s.first) if cl is not None and n in s.changed}
        about = [_e(s.path) if s.label else "", *(f"CL {cl}" for cl in sorted(cls)),
                 "before the change" if s.side == "before" else "", _others(self.lines, s)]
        head = f'<b class="f">{_e(s.label or s.path)}</b><p>{" · ".join(a for a in about if a)}</p>'
        return f'<div class="snip from-code"><header>{head}</header>{_code(rows, _kept(rows))}</div>'

    # -------------------------------------------------------------- the places
    def place_code(self, p: Place, numbers: list[int]) -> str:
        """The lines round a place, highlighted with the numbers of what it meets; what isn't found in them is told."""
        s = self.around.get(p.id)
        spans = _find(p.at, s) if s is not None else {}
        rows = self.lines.rows(s) if s is not None else []
        while rows and not rows[0].text.strip():
            rows.pop(0)
        while rows and not rows[-1].text.strip():
            rows.pop()
        for k in numbers or [0]:
            _highlight(rows, spans, k)
        lost = "" if spans else f'<p class="lost">{"".join(map(_number, numbers))} {_lost(p.at)}</p>'
        return (_code(rows) if rows else "") + lost

    def header(self, p: Place, tag: str, how: str = "") -> str:
        s = self.around.get(p.id)
        via = self.places.get(p.via or "")
        about = [_where(p.at.path, p.at.line) if p.label != p.at.path else f"line {p.at.line}",
                 "also changed" if p.changed else "unchanged", how,
                 f"gets it through <code>{_e(via.label)}</code>" if via else "", _others(self.lines, s) if s else ""]
        return f'<header><{tag} class="f">{_e(p.label)}</{tag}><p>{" · ".join(a for a in about if a)}</p></header>'

    def why(self, c: Cause) -> str:
        return f'<p class="why">{_number(self.number[c.id])} from {_effect(c)}</p>'

    def card(self, c: Connection) -> str:
        cause, p = self.causes.get(c.cause), self.places.get(c.place)
        k = self.number[c.cause]
        head = self.header(p, "h4") if p else "<header><h4>A place not shown</h4></header>"
        said = f'<p class="ai"><b class="{c.verdict}">{VERDICT[c.verdict]}.</b> {_prose(c.text)}</p>'
        return (f'<article class="snip">{head}{self.why(cause) if cause else ""}{self.place_code(p, [k]) if p else ""}'
                f'<div class="say">{said}{LOST if c.cut else ""}</div></article>')

    def connected(self) -> str:
        by: dict[int | None, list[Connection]] = defaultdict(list)       # beside the code that holds their effect
        for c in self.ch.connections:
            by[self.home(self.causes.get(c.cause))].append(c)
        pairs = "".join(f'<div class="pair">{self.changed_code(i, list(dict.fromkeys(c.cause for c in cs)))}'
                        f'<div class="right">{"".join(map(self.card, cs))}</div></div>' for i, cs in by.items())
        more = self.more() if pairs else self.unconnected()
        if not pairs and not more:
            return ""
        tell = '<p class="s muted">Equal numbers join a change to the code that meets it.</p>' if self.number else ""
        return f"<h3>Connected code</h3>{tell}{pairs}{more}"

    def why_all(self, g: _Group) -> str:
        """What the places of a group meet; nothing when that isn't known."""
        def line(word: str, causes: list[Cause]) -> list[str]:
            return [f"<p>{_number(self.number.get(c.id, 0)) if causes is g.met else ''} {word} {_effect(c)}</p>"
                    for c in causes[:NAMED]] + ([f"<p>and {len(causes) - NAMED} more</p>"] if len(causes) > NAMED else [])
        told = "".join(line("from", g.met) + line("its arguments rule out", g.ruled_out))
        return f'<div class="why">{told}</div>' if told else ""

    def cards(self, g: _Group, places: list[Place]) -> str:
        numbers = [k for c in g.met[:NAMED] if (k := self.number.get(c.id))]
        return "".join(f'<div class="snip">{self.header(p, "b", _result(p, g.met))}{self.place_code(p, numbers)}</div>'
                       for p in places)

    def more(self) -> str:
        """The places a model left unopened: those unlike the open ones, then those like them."""
        out = []
        for groups, title in zip(self.groups, ("more, used differently", "more like this"), strict=True):
            if groups:
                out.append(_fold("fold more", f"{sum(len(g.places) for g in groups)} {title}", "".join(
                    f'<div class="group">{self.why_all(g)}{self.cards(g, g.places)}</div>' for g in groups)))
        return "".join(out)

    def unconnected(self) -> str:
        """The places of a chapter where no connection is open, beside the changed code: the first few to be seen at once."""
        out = []
        for i, g in enumerate(self.groups[0]):
            some = g.places if i else g.places[:OPEN]
            rest = g.places[len(some):]
            right = self.why_all(g) + self.cards(g, some)
            if rest:
                right += _fold("fold", f"{len(rest)} more like this", self.cards(g, rest))
            by: dict[int | None, list[str]] = defaultdict(list)
            for c in g.met[:NAMED]:
                by[self.home(c)].append(c.id)
            left = "".join(self.changed_code(at, causes) for at, causes in by.items())
            body = f'<div class="group">{right}</div>'
            if left:
                body = f'<div class="pair"><div class="left">{left}</div>{body}</div>'
            if i:
                n = len(g.places)
                what = " and ".join(_codes(c.at.text) if c.at.text.strip() else "the change" for c in g.met[:2])
                if len(g.met) > 2:
                    what += f" and {len(g.met) - 2} more"
                verb = f"that meet{'s' * (n == 1)} {what}" if g.met else \
                    "whose arguments rule the change out" if g.ruled_out else "that may use the change"
                body = _fold("fold", f"<span>{_many(n, 'place')} {verb}</span>", body)
            out.append(body)
        return "".join(out)

    def missing(self) -> str:
        """What the chapter holds and nothing above shows: places nobody listed, and places listed but not there. Called
        once the chapter is written: its numbers mean nothing away from it."""
        self.number = {}
        listed = [i for m in self.ch.more for i in m.places]
        loose = [p for p in self.ch.places if p.id not in {*listed, *(c.place for c in self.ch.connections)}]
        out = "".join(f'<div class="group">{self.why_all(g)}{self.cards(g, [p])}</div>' for p in loose for g in [self.meets(p)])
        if out and self.n:
            out = f"<h3>Places of batch {self.n} that it doesn't show</h3>{out}"
        gone = len({i for i in listed if i not in self.places})
        whose = f"batch {self.n}" if self.n else "this explanation"
        return out + (f"<p>{_many(gone, 'place')} named for {whose}, but not described.</p>" if gone else "")

    # -------------------------------------------------------------- the texts
    def top(self, names: list[str]) -> str:
        files = ", ".join(_files(self.b))
        words = []
        for name, c in zip(names, self.b.cls, strict=True):
            text = _words(c.author_text)
            short = _first_lines(text)
            if not text:
                words.append(f'<p class="author">{_e(name)}</p>')
            elif short == text:
                words.append(f'<p class="author">{_e(name)}, the author wrote: “{_e(text)}”</p>')
            else:
                words.append(f'<p class="author">{_e(name)}, the author wrote: “{_e(short)}”</p>'
                             + _fold("words", "All the author wrote", f'<p class="author">{_e(text)}</p>'))
        title = f'<h2 id="title-{self.n}">{self.n}. {_prose(self.b.title)}</h2>'
        edge = "" if self.b.other else " ai"
        return f'<div class="top{edge}">{title}</div><p class="facts">{files}</p>{"".join(words)}'

    def exists(self) -> str:
        """Why the change exists: a person's words, then what was read from the code. That no reason is given is said only
        when every description of the batch was read whole, and has none that wasn't confirmed or that is about other parts."""
        def rows(mine: list[Reason]) -> str:
            out = []
            for kind, some in groupby(mine, key=lambda r: r.kind):
                said = "".join((f'<p class="ai">{_prose(r.text)}</p>' if r.text else "")
                               + f'<p class="quote">“{_e(r.quote)}” <span>'
                               f"{f'CL {r.cl}&#x27;s description' if r.source == 'description' else f'CL {r.cl}, changed lines'}"
                               "</span></p>" for r in some)
                out.append(f"<li><b>{KIND_TOLD[kind]}</b>{said}</li>")
            return f'<ul class="reasons">{"".join(out)}</ul>' if out else ""
        people, code = ([r for r in self.ch.why if (r.source == "code") is c] for c in (False, True))
        out = ""
        if not {r.kind for r in people} & {"trigger", "problem"} and self.b.cls and all(c.cl in self.found for c in self.b.cls):
            asks = [sorted(self.found[c.cl].questions, key=lambda q: q.about != "trigger")[:1] for c in self.b.cls]
            asks = list(dict.fromkeys(q.text for some in asks for q in some))
            mine = [self.found[c.cl] for c in self.b.cls]
            said = [f"CL {c.cl}'s description gives a reason only for other parts of it." for c in mine if c.given()]
            if any(c.unsure for c in mine):
                said.append("The description may give a reason, but it couldn't be confirmed.")
            if not said and not any(c.told_by_owner for c in mine):
                said = ["No reason given."]
            out = "".join(f"<p><b>{_e(t)}</b></p>" for t in said)
            out += "".join(_question(t, "The creator would be asked: ") for t in asks[:ASKS])
            if len(asks) > ASKS:
                out += f'<p class="s muted">and {_many(len(asks) - ASKS, "more question")}, listed near the top of this page</p>'
        out += rows(people) + (f"<h4>Inferred from the code</h4>{rows(code)}" if code else "")
        return f'<div class="exists"><h3>Why this change exists</h3>{out}</div>' if out else ""

    def told(self) -> str:
        """Before and now, what the later changelists rewrote, and what the text was written without."""
        ch = self.ch
        rows = []                                          # whether a model wrote it, and the line
        for slot, name, s in (("before", "Before", ch.before), ("now", "Now", ch.now)):
            rows += [(True, f"<p><b>{name}.</b> {_prose(s.text)}</p>")] if s else []
            rows += [(False, LOST if s else LOST.replace(">", f"><b>{name}.</b> ", 1))] if slot in ch.lost else []
        out = "".join(f'<div class="ai now">{"".join(t for _, t in some)}</div>' if ai else "".join(t for _, t in some)
                      for ai, some in groupby(rows, key=lambda r: r[0]))
        if ch.source == "none":
            out += '<p class="none"><b>This batch has no explanation.</b> All its changes are below.</p>'
        if ch.left_out:
            out += '<p class="s muted"><b>Written without seeing everything.</b> Left out for length: ' + \
                   "; ".join(map(_prose, ch.left_out)) + ".</p>"
        return out + (_items(map(_prose, ch.rewritten), "aside") if ch.rewritten else "")

    def also(self) -> str:
        """The open checks nothing above speaks of, by kind."""
        if not self.ch.also:
            return ""
        by: dict[str, list[Also]] = defaultdict(list)
        for a in self.ch.also:
            by[a.label or KIND_LABEL.get(a.kind, "To check")].append(a)
        out = []
        for label, rows in by.items():
            told = [f'<span class="tag">{_e(label)}</span><p>{_prose(a.text)}</p>'
                    + (f'<p class="s muted">{_where(a.path, a.line)}</p>' if a.path else "") for a in rows]
            some = len(told) if len(told) <= ALIKE + 1 else ALIKE
            out.append(_items(told[:some], "rows"))
            if told[some:]:
                out.append(_fold("fold", f"{len(told) - some} more like this", _items(told[some:], "rows")))
        return "<h3>Also affected</h3>" + "".join(out)

    def open_ends(self) -> str:
        out = ""
        if self.ch.questions:
            asked = _items((f'<p class="ai">{_prose(q.text)}</p>{_about(q)}' for q in self.ch.questions), "settle")
            out += f'<div class="ask"><h3>To settle</h3>{asked}</div>'
        if self.ch.to_check:
            out += "<h3>Worth checking</h3>" + _items((f'<p class="ai">{_prose(s.text)}</p>' for s in self.ch.to_check), "rows")
        # what a check stands for is worded by code, not by a model
        rows = [f"<p{_ai(not s.checks)}>{_prose(s.text)}</p>" for s in self.ch.unknown]
        if names := [a.text for a in self.ch.untested]:
            rest = names[TOLD:]
            rows.append(f"<p>{_prose(no_test_line(names))}</p>"
                        + (_fold("fold", f"The other {len(rest)}", f"<p>{_prose(', '.join(rest))}</p>") if rest else ""))
        return out + ("<h3>Not known</h3>" + _items(rows, "rows") if rows else "")

    def changes(self) -> str:
        """Every line the batch changes, by file; a hunk names its changelist, a file the batches that change it too."""
        paths = dict.fromkeys([*self.b.files, *(p for p in self.lines.runs if self.lines.of(p, self.n))])
        size = {"after": 0, "before": 0}
        out = []
        for path in paths:
            runs = self.lines.of(path, self.n)
            for r in runs:
                size[r.side] += len(r.rows)
            also = sorted({m for r in self.lines.runs.get(path, [])
                           if (m := self.lines.batch.get(r.part)) and m != self.n})
            out.append(_file(self.lines, path, runs, "".join(_link(m, f"Also changed in batch {m}") for m in also)))
        told = f'<span class="s">{_many(len(out), "file")}, +{size["after"]} −{size["before"]}</span>'
        return _fold("changes", f"<h3>All changes in this batch</h3>{told}", "".join(out))

    def key(self, title: str, seen: set[str]) -> str:
        """What this chapter's judgement is kept under in the browser: the review and what the chapter says, so that it
        lasts while they stay the same. Ids, line numbers and the batch's place in the list change without it. `seen`:
        the keys given so far; chapters that say the same get one each."""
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
            [(s.path, s.side, s.rows, [n - s.first for n in s.changed]) for s in self.own]))
        for i in range(len(seen) + 1):
            key = "guided-read-" + hashlib.sha256(f"{i}{said}".encode("utf-8", "replace")).hexdigest()[:20]
            if key not in seen:
                break
        seen.add(key)
        return key

    def judge(self, key: str) -> str:
        def choice(name: str, legend: str, values: tuple[str, ...]) -> str:
            seg = "".join(f'<label><input type="radio" name="{name}-{self.n}" value="{v}"><span>{v}</span></label>'
                          for v in values)
            return f'<fieldset><legend>{legend}</legend><div class="seg">{seg}</div></fieldset>'
        return ('<div class="judge" data-key="' + key + '"><h3>Your judgement</h3>'
                + choice("good", "Is this explanation right, thin or wrong?", ("Right", "Thin", "Wrong"))
                + choice("teaches", "Does it teach something the diff doesn't?", ("Yes", "No"))
                + choice("clear", "Is it clear why this change was made?", ("Yes", "Partly", "No"))
                + f'<label class="note" for="note-{self.n}">Note, if you like</label>'
                f'<textarea id="note-{self.n}" rows="3"></textarea></div>')

    def html(self, names: list[str], after: Batch | None, key: str) -> str:
        to, title = (f"batch-{self.n + 1}", f"{self.n + 1}. {_prose(after.title)}") if after else ("answers", "your answers")
        body = "".join((self.top(names), self.exists(), self.told(), self.connected(), self.also(), self.open_ends(),
                        self.changes(), self.judge(key)))
        return (f'<section class="chap" id="batch-{self.n}" aria-labelledby="title-{self.n}">{body}'
                f'<a class="go next" href="#{to}">Next: {title}</a></section>')


# ------------------------------------------------------------------ the page
def _rest(read: GuidedRead, lines: _Lines, shown: list[_Chapter]) -> str:
    """What no chapter shows: nothing of a read goes missing without a word."""
    out = "".join(c.missing() for c in shown)
    if stray := [p for p in lines.runs if lines.of(p, None)]:
        out += "<h3>Changed lines of no batch</h3>" + "".join(_file(lines, p, lines.of(p, None)) for p in stray)
    used = {id(c.ch) for c in shown}
    for ch in read.chapters:
        if id(ch) not in used:
            c = _Chapter(0, Batch(id="", title="", parts=[]), ch, lines)
            out += "<h3>An explanation of a batch that isn't listed</h3>" + \
                   "".join((c.exists(), c.told(), c.connected(), c.also(), c.open_ends(), c.missing()))
    return f'<section class="chap" id="rest"><h2>Not shown above</h2>{out}</section>' if out else ""


def _made(read: GuidedRead) -> str:
    """How the read came about, in the words and ids of whoever works on it."""
    by = {c.batch: c for c in reversed(read.chapters)}
    rows = [f"Batch {n}, dropped: {_prose(d)}" for n, b in enumerate(read.batches, 1) if b.id in by for d in by[b.id].dropped]
    rows += [_prose(t) for t in read.notes]
    sent, got = read.tokens
    rows.append(f"{_many(read.calls, 'call')} by {_e(read.model)}, {sent:,} tokens sent and {got:,} received."
                " An answer kept from an earlier run costs nothing.")
    return f'<details id="made"><summary>How this was made, and what was dropped</summary>{_items(rows, "made")}</details>'


def _hash(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def render(read: GuidedRead, title: str) -> str:
    """The page. `title` names the review; judgements are kept in the browser under it and what their chapter says."""
    by = {c.batch: c for c in reversed(read.chapters)}
    lines, found = _Lines(read), {c.cl: c for c in read.reasons}
    shown = [_Chapter(n, b, by.get(b.id) or Chapter(batch=b.id, source="none"), lines, found)
             for n, b in enumerate(read.batches, 1)]
    keys: set[str] = set()
    chapters = "".join(c.html(_cl_names(read, c.b), after, c.key(title, keys))
                       for c, after in zip(shown, [*read.batches[1:], None], strict=False))
    noted = f'<p><a class="tap s" href="#made">{_many(len(read.notes), "note")} on how this was made</a></p>' if read.notes else ""
    policy = f"default-src 'none'; style-src {_hash(STYLE)}; script-src {_hash(SCRIPT)}; base-uri 'none'; form-action 'none'"
    whole = f"<p>{_prose(read.whole)}</p>" if read.whole else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{_e(title)}</title><style>{STYLE}</style></head>
<body><main><p class="name">{_e(title)}</p>
<noscript><p>Open this file in a browser to keep and copy your answers.</p></noscript>
<div class="ai"><h1>{_prose(read.headline)}</h1>{whole}</div>{LOST if read.whole_cut else ""}{noted}
{_batches(read)}
{_systems(read)}
{_creator(read)}
{chapters}
{_rest(read, lines, shown)}
<section class="answers" id="answers"><h2>Your answers</h2><p id="count"></p>
<p id="unkept" hidden>This browser doesn't keep your answers when the page is closed. Copy them before you leave.</p>
<button id="copy" type="button">Copy all answers</button><p id="told" role="status"></p>
<textarea id="copied" rows="12" readonly hidden aria-label="All answers as text"></textarea></section>
{_made(read)}</main><script>{SCRIPT}</script></body></html>
"""
