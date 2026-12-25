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

from codetortoise.guided.model import Also, Batch, Chapter, Connection, GuidedRead, Snippet
from codetortoise.guided.parts import Run, Side
from codetortoise.guided.places import MOST_REACHED, Cause, Expr, Place
from codetortoise.guided.report_page import SCRIPT, STYLE
from codetortoise.reading import KIND_LABEL

FAR = 3                               # lines kept each side of a change when a long function is folded
LONG = 24                             # a changed function of more lines than this has the far ones folded
GAP = 6                               # fewer lines than this are not worth a fold
ALIKE = 3                             # checks of one kind shown before the rest fold
FILES = 4                             # files named for a batch; its changes name them all
AUTHOR = 240                          # characters of an author's words shown before the rest fold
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
    """A line of code as shown. `marks`: (first character, the one past the last, number of the effect or 0)."""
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
        on = [k for p, q, k in r.marks if p <= a and b <= q]
        for k in on:
            if k and k not in seen:
                seen.add(k)
                out.append(_number(k))
        text = _e(r.text[a:b])
        out.append(f'<mark class="k{on[-1] or 1}">{text}</mark>' if on else text)
    return "".join(out)


def _number(k: int) -> str:
    return f'<b class="k">{k}</b>'


def _code(rows: list[_Row], fold: bool = False) -> str:
    """Lines of code in a box that scrolls sideways, without the indentation they share. `fold`: in a long run of them, the
    lines far from any change or highlight are folded."""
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
    if fold:
        near = {k for i, r in enumerate(rows) if r.marks or r.sign in "+−" for k in range(i - FAR, i + FAR + 1)} | {0, 1}
        out, i = [], 0
        while i < len(rows):
            j = i
            while j < len(rows) and j not in near:
                j += 1
            hidden = "".join(lines[i:j])
            out.append(_fold("gap", f"{j - i} more lines", hidden) if j - i >= GAP else hidden)
            out += lines[j:j + 1]
            i = j + 1
        lines = out
    return '<div class="code">' + "".join(lines) + "</div>"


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

    def of(self, path: str, n: int) -> list[Run]:
        """The runs of a batch in a file, in the order they are read."""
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
    rows = []
    for n, b in enumerate(read.batches, 1):
        words = "".join(f'<p class="s muted">{_e(name)}{": " * bool(c.author_text)}{_e(_first_line(c.author_text))}</p>'
                        for name, c in zip(_cl_names(read, b), b.cls, strict=True))
        rows.append(f'<li><span class="n">{n}</span><div{_ai(not b.other)}>'
                    f'<a class="go" href="#batch-{n}">{_e(b.title)}</a>{words}</div>'
                    f'<div class="side s">{"".join(_files(b))}</div><div class="side s">{_reach(b)}</div></li>')
    known = {c.cl for b in read.batches for c in b.cls}
    batches = _spelled(len(read.batches), "batch")
    title = f"{_spelled(len(known), 'changelist')}, in {batches[0].lower() + batches[1:]}" if known else batches
    return f'<h2>{title}</h2><ol class="batches">{"".join(rows)}</ol>'


def _first_line(text: str) -> str:
    line = text.strip().split("\n")[0]
    return line if len(line) <= AUTHOR else line[:AUTHOR - 1] + "…"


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


class _Chapter:
    """One chapter being written."""

    def __init__(self, n: int, b: Batch, ch: Chapter, lines: _Lines):
        self.n, self.b, self.ch, self.lines = n, b, ch, lines
        self.causes = {c.id: c for c in ch.causes}
        self.places = {p.id: p for p in ch.places}
        self.around = {s.id: s for s in ch.snippets if s.id in self.places}
        self.own = [s for s in ch.snippets if s.id not in self.places]
        self.number = {c: k for k, c in enumerate(dict.fromkeys(c.cause for c in ch.connections), 1)}

    # -------------------------------------------------------------- the changed code
    def home(self, c: Cause | None) -> int | None:
        """The snippet of the batch's code that shows an effect."""
        side = "before" if c is not None and c.kind == "removed" else "after"
        return next((i for i, s in enumerate(self.own) if c is not None and s.side == side and _find(c.at, s)), None)

    def changed_code(self, i: int | None, causes: list[str]) -> str:
        if i is None:                                      # the code isn't shown
            told = "".join(f"<p>{_number(self.number[c])} {_lost(self.causes[c].at)}</p>" for c in causes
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
        return f'<div class="snip from-code"><header>{head}</header>{_code(rows, fold=len(rows) > LONG)}</div>'

    # -------------------------------------------------------------- the places
    def place_code(self, p: Place, k: int) -> str:
        """The lines round a place; what isn't found in them is told."""
        s = self.around.get(p.id)
        spans = _find(p.at, s) if s is not None else {}
        rows = self.lines.rows(s) if s is not None else []
        while rows and not rows[0].text.strip():
            rows.pop(0)
        while rows and not rows[-1].text.strip():
            rows.pop()
        _highlight(rows, spans, k)
        lost = "" if spans else f'<p class="lost">{_number(k) if k else ""} {_lost(p.at)}</p>'
        return (_code(rows) if rows else "") + lost

    def header(self, p: Place, tag: str) -> str:
        s = self.around.get(p.id)
        via = self.places.get(p.via or "")
        about = [_where(p.at.path, p.at.line) if p.label != p.at.path else f"line {p.at.line}",
                 "also changed" if p.changed else "unchanged",
                 f"gets it through <code>{_e(via.label)}</code>" if via else "", _others(self.lines, s) if s else ""]
        return f'<header><{tag} class="f">{_e(p.label)}</{tag}><p>{" · ".join(a for a in about if a)}</p></header>'

    def why(self, c: Cause) -> str:
        when = f" when {_codes(c.when)}" + ", among other conditions" * c.conditional if c.when else ""
        what = _codes(c.at.text) if c.at.text.strip() else "the change"
        return f'<p class="why">{_number(self.number[c.id])} from {what}{when}</p>'

    def card(self, c: Connection) -> str:
        cause, p = self.causes.get(c.cause), self.places.get(c.place)
        k = self.number[c.cause]
        head = self.header(p, "h4") if p else "<header><h4>A place not shown</h4></header>"
        said = f'<p class="ai"><b class="{c.verdict}">{VERDICT[c.verdict]}.</b> {_prose(c.text)}</p>'
        return (f'<article class="snip">{head}{self.why(cause) if cause else ""}{self.place_code(p, k) if p else ""}'
                f'<div class="say">{said}</div></article>')

    def connected(self) -> str:
        by: dict[int | None, list[Connection]] = defaultdict(list)       # beside the code that holds their effect
        for c in self.ch.connections:
            by[self.home(self.causes.get(c.cause))].append(c)
        pairs = "".join(f'<div class="pair">{self.changed_code(i, list(dict.fromkeys(c.cause for c in cs)))}'
                        f'<div class="right">{"".join(map(self.card, cs))}</div></div>' for i, cs in by.items())
        more = self.more()
        if not pairs and not more:
            return ""
        tell = '<p class="s muted">Equal numbers join a change to the code that meets it.</p>' if pairs else ""
        return f"<h3>Connected code</h3>{tell}{pairs}{more}"

    def more(self) -> str:
        out = []
        for differs in (True, False):
            found = [self.places[i] for m in self.ch.more if m.differs is differs for i in m.places if i in self.places]
            if not found:
                continue
            n = len(found)
            title = f"{n} more like this" if not differs else f"{n} more, used differently" if self.ch.connections else \
                "1 place that meets this change" if n == 1 else f"{n} places that meet this change"
            out.append(_fold("fold more", title, "".join(
                f'<div class="snip">{self.header(p, "b")}{self.place_code(p, 0)}</div>' for p in found)))
        return "".join(out)

    # -------------------------------------------------------------- the texts
    def top(self, names: list[str]) -> str:
        files = ", ".join(_files(self.b))
        words = []
        for name, c in zip(names, self.b.cls, strict=True):
            text = c.author_text.replace("\r\n", "\n").strip()
            short = _first_line(text)
            if not text:
                words.append(f'<p class="author">{_e(name)}</p>')
            elif short == text:
                words.append(f'<p class="author">{_e(name)}, the author wrote: “{_e(text)}”</p>')
            else:
                words.append(f'<p class="author">{_e(name)}, the author wrote: “{_e(short)}”</p>'
                             + _fold("words", "All the author wrote", f'<p class="author">{_e(text)}</p>'))
        title = f'<h2 id="title-{self.n}">{self.n}. {_e(self.b.title)}</h2>'
        edge = "" if self.b.other else " ai"
        return f'<div class="top{edge}">{title}</div><p class="facts">{files}</p>{"".join(words)}'

    def told(self) -> str:
        """Before and now, what the later changelists rewrote, and what the text was written without."""
        ch = self.ch
        said = "".join(f"<p><b>{name}.</b> {_prose(s.text)}</p>"
                       for name, s in (("Before", ch.before), ("Now", ch.now)) if s)
        out = f'<div class="ai now">{said}</div>' if said else ""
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
            asked = _items((f'<p class="ai">{_prose(q.text)}</p>' for q in self.ch.questions), "settle")
            out += f'<div class="ask"><h3>To settle</h3>{asked}</div>'
        if self.ch.unknown:                                # what a check stands for is worded by code, not by a model
            out += "<h3>Not known from the code</h3>" + _items(
                (f"<p{_ai(not s.checks)}>{_prose(s.text)}</p>" for s in self.ch.unknown), "rows")
        return out

    def changes(self) -> str:
        """Every line the batch changes, by file; a hunk names its changelist, a file the batches that change it too."""
        plus = minus = 0
        out = []
        for path in dict.fromkeys([*self.b.files, *(p for p in self.lines.runs if self.lines.of(p, self.n))]):
            runs = self.lines.of(path, self.n)
            rows: list[_Row] = []
            last = None
            for r in runs:
                here = (self.lines.above[id(r)], r.cl)
                new = [_Row(r.first + i, t, "+" if r.side == "after" else "−") for i, t in enumerate(r.rows)]
                if new and here != last:
                    new[0] = replace(new[0], cl=f"CL {r.cl}" if r.cl is not None else "changelist not known")
                    last = here
                rows += new
                plus, minus = plus + len(new) * (r.side == "after"), minus + len(new) * (r.side == "before")
            also = sorted({m for r in self.lines.runs.get(path, [])
                           if (m := self.lines.batch.get(r.part)) and m != self.n})
            links = "".join(_link(m, f"Also changed in batch {m}") for m in also)
            body = _code(rows) if rows else '<p class="lost">No changed lines to show.</p>'
            out.append(f'<div class="snip"><header><h4>{_e(path)}</h4>{links}</header>{body}</div>')
        size = f'<span class="s">{_many(len(out), "file")}, +{plus} −{minus}</span>'
        return _fold("changes", f"<h3>All changes in this batch</h3>{size}", "".join(out))

    def judge(self) -> str:
        def choice(name: str, legend: str, values: tuple[str, ...]) -> str:
            seg = "".join(f'<label><input type="radio" name="{name}-{self.n}" value="{v}"><span>{v}</span></label>'
                          for v in values)
            return f'<fieldset><legend>{legend}</legend><div class="seg">{seg}</div></fieldset>'
        return ('<div class="judge"><h3>Your judgement</h3>'
                + choice("good", "Is this explanation right, thin or wrong?", ("Right", "Thin", "Wrong"))
                + choice("teaches", "Does it teach something the diff doesn't?", ("Yes", "No"))
                + f'<label class="note" for="note-{self.n}">Note, if you like</label>'
                f'<textarea id="note-{self.n}" rows="3"></textarea></div>')

    def html(self, names: list[str], after: Batch | None) -> str:
        to, title = (f"batch-{self.n + 1}", f"{self.n + 1}. {_e(after.title)}") if after else ("answers", "your answers")
        body = "".join((self.top(names), self.told(), self.connected(), self.also(), self.open_ends(), self.changes(),
                        self.judge()))
        return (f'<section class="chap" id="batch-{self.n}" aria-labelledby="title-{self.n}">{body}'
                f'<a class="go next" href="#{to}">Next: {title}</a></section>')


# ------------------------------------------------------------------ the page
def _made(read: GuidedRead) -> str:
    """How the read came about, in the words and ids of whoever works on it."""
    by = {c.batch: c for c in read.chapters}
    rows = [f"Batch {n}, dropped: {_prose(d)}" for n, b in enumerate(read.batches, 1) if b.id in by for d in by[b.id].dropped]
    rows += [_prose(t) for t in read.notes]
    sent, got = read.tokens
    rows.append(f"{_many(read.calls, 'call')} by {_e(read.model)}, {sent:,} tokens sent and {got:,} received."
                " An answer kept from an earlier run costs nothing.")
    return f'<details id="made"><summary>How this was made, and what was dropped</summary>{_items(rows, "made")}</details>'


def _hash(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def render(read: GuidedRead, title: str) -> str:
    """The page. `title` names the review; judgements are kept in the browser under it and what the read says."""
    said = repr((title, read.model_copy(update={"calls": 0, "tokens": (0, 0)})))
    key = "guided-read-" + hashlib.sha256(said.encode("utf-8", "replace")).hexdigest()[:20]
    by = {c.batch: c for c in read.chapters}
    lines = _Lines(read)
    chapters = "".join(
        _Chapter(n, b, by.get(b.id) or Chapter(batch=b.id, source="none"), lines).html(
            _cl_names(read, b), read.batches[n] if n < len(read.batches) else None)
        for n, b in enumerate(read.batches, 1))
    noted = f'<p><a class="tap s" href="#made">{_many(len(read.notes), "note")} on how this was made</a></p>' if read.notes else ""
    policy = f"default-src 'none'; style-src {_hash(STYLE)}; script-src {_hash(SCRIPT)}; base-uri 'none'; form-action 'none'"
    whole = f"<p>{_prose(read.whole)}</p>" if read.whole else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{_e(title)}</title><style>{STYLE}</style></head>
<body data-key="{key}"><main><p class="name">{_e(title)}</p>
<div class="ai"><h1>{_prose(read.headline)}</h1>{whole}</div>{noted}
{_batches(read)}
{_systems(read)}
{chapters}
<section class="answers" id="answers"><h2>Your answers</h2><p id="count"></p>
<p id="unkept" hidden>This browser doesn't keep your answers when the page is closed. Copy them before you leave.</p>
<button id="copy" type="button">Copy all answers</button><p id="told" role="status"></p>
<textarea id="copied" rows="12" readonly hidden aria-label="All answers as text"></textarea></section>
{_made(read)}</main><script>{SCRIPT}</script></body></html>
"""
