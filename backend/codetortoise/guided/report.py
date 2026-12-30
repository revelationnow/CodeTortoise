"""A guided read as one HTML file (spec 2026-12-24-guided-read §5.1, §5.3, §10 step 2): to read it, often on a phone, and
to judge each of its chapters. It asks nothing of a network. All it shows comes from the stored read, no file is read: what is
grouped, highlighted and folded is worked out in `view.py`, and drawn here.

Every string of the read is data, written by an author, a model or a compiler: `_e` and `_prose` are the only ways into the
page. The style sheet and the script are in `report_page.py`; the page's policy allows those two alone."""
from __future__ import annotations

import base64
import hashlib
import html
import re
from collections.abc import Iterable
from itertools import groupby

from codetortoise.guided.drawing import at_unit, many, where
from codetortoise.guided.model import GuidedRead
from codetortoise.guided.parts import Side
from codetortoise.guided.report_page import SCRIPT, STYLE
from codetortoise.guided.shapes import (
    HIDDEN,
    Ask,
    BatchRow,
    ChangedCode,
    ChapterView,
    ClRow,
    CodeRow,
    DisputeRow,
    Effect,
    FileRow,
    Fold,
    Group,
    PlaceRow,
    PlaceSet,
    ReadView,
    ReasonRow,
)
from codetortoise.guided.view import COLORS, asked_of, view

LOST = '<p class="s muted">Something was left out here because it couldn\'t be confirmed.</p>'
FILES = 4                             # files named for a batch; its changes name them all
AUTHOR = 240                          # characters of an author's first line in the list of batches
WORDS = 140                           # characters of an author's words shown before the rest fold: 3 lines on a phone
LINES = 3                             # or that many lines of them
VERDICT = {"copes": "Copes", "ignores": "Ignores it", "side_effect": "Side effect", "unclear": "Unclear"}
_HIDDEN = re.compile(HIDDEN)


# ------------------------------------------------------------------ text
def _e(text: str) -> str:
    """Text for the page, in an element or a quoted attribute. A character nobody could see is spelled out."""
    return html.escape(_HIDDEN.sub(lambda m: f"‹U+{ord(m[0]):04X}›", text), quote=True)


def _prose(text: str) -> str:
    """A sentence, with what stands between backticks as code."""
    return re.sub(r"`([^`\n]+)`", r"<code>\1</code>", _e(text))


def _ai(on: bool) -> str:
    """The faint edge at the left of a model's text."""
    return ' class="ai"' if on else ""


def _fold(cls: str, summary: str, body: str) -> str:
    return f'<details class="{cls}"><summary>{summary}</summary>{body}</details>'


def _items(texts: Iterable[str], cls: str) -> str:
    return f'<ul class="{cls}">' + "".join(f"<li>{t}</li>" for t in texts) + "</ul>"


# ------------------------------------------------------------------ code
SIGNS = {"add": ("+", " a"), "del": ("−", " d"), "other": ("~", " o"), "": (" ", "")}


def _marked(r: CodeRow, cut: int, seen: set[int]) -> str:
    """A line's text from character `cut` on, its expressions highlighted, each number before its expression's start."""
    marks = [(at_unit(r.text, m.from_), at_unit(r.text, m.to), m.n) for m in r.marks]
    ends = sorted({cut, len(r.text), *(max(c, cut) for a, b, _ in marks for c in (a, b))})
    out = []
    for a, b in zip(ends, ends[1:], strict=False):
        on = [(q - p, k) for p, q, k in marks if p <= a and b <= q]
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


def _code(rows: list[CodeRow], side: Side | None = "after", folds: Iterable[Fold] = (), heads: dict[int, str] | None = None) -> str:
    """Lines of code in a box that scrolls sideways, without the indentation they share, numbered as in the version `side`;
    None: each as in its own. `heads`: what stands above a row."""
    lead = [r.text[:len(r.text) - len(r.text.lstrip())] for r in rows if r.text.strip()]
    cut = 0
    while lead and all(len(t) > cut and t[cut] == lead[0][cut] for t in lead):
        cut += 1
    seen: set[int] = set()
    lines = []
    for i, r in enumerate(rows):
        head = f'<div class="h">{_e(heads[i])}</div>' if heads and i in heads else ""
        sign, cls = SIGNS[r.mark]
        n = r.old if side == "before" else r.new if side else r.new or r.old
        lines.append(f'{head}<div class="l{cls}"><i>{n or ""} {sign}</i>{_marked(r, min(cut, len(r.text)), seen)}</div>')
    for f in reversed(list(folds)):
        lines[f.first:f.last] = [_fold("gap", f.text, "".join(lines[f.first:f.last]))]
    return '<div class="code">' + "".join(lines) + "</div>"


def _file(f: FileRow) -> str:
    """Changed lines of a file, each hunk under its changelist."""
    rows, heads = [], {}
    for h in f.hunks:
        heads[len(rows)] = f"CL {h.cl}" if h.cl is not None else "changelist not known"
        rows += h.rows
    body = _code(rows, None, heads=heads) if rows else '<p class="lost">No changed lines to show.</p>'
    links = "".join(_link(m, f"Also changed in batch {m}") for m in f.also)
    return f'<div class="snip"><header><h4>{_e(f.path)}</h4>{links}</header>{body}</div>'


# ------------------------------------------------------------------ the opening
def _link(n: int, text: str) -> str:
    return f'<a class="tap" href="#batch-{n}">{text}</a>'


def _cl_name(c: ClRow) -> str:
    """A changelist, with the batches that hold the rest of it."""
    also = c.elsewhere
    rest = "some of it" if not also else f"also in {len(also)} other batches" if len(also) > 3 else \
        f"also in batch{'es' * (len(also) > 1)} {', '.join(map(str, also))}"
    return f"CL {c.cl}" + (f" ({rest})" if c.part else "")


def _files(files: list[str]) -> list[str]:
    more = len(files) - FILES
    return [f"<code>{_e(f)}</code>" for f in files[:FILES]] + ([f"{more} more"] if more > 0 else [])


def _batch(b: BatchRow) -> str:
    said = "".join(f'<p class="s muted">{_e(_cl_name(c))}{": " * bool(c.author_text)}{_e(_first_line(c.author_text))}</p>'
                   for c in b.changelists)
    return (f'<li><span class="n">{b.n}</span><div{_ai(b.ai)}>'
            f'<a class="go" href="#batch-{b.n}">{_prose(b.title)}</a>{said}{f"<p>{_prose(b.why)}</p>" if b.why else ""}</div>'
            f'<div class="side s">{"".join(_files(b.files))}</div><div class="side s">{b.reach}</div></li>')


def _first_line(text: str) -> str:
    line = text.split("\n")[0]
    return line if len(line) <= AUTHOR else line[:AUTHOR - 1] + "…"


def _first_lines(text: str) -> str:
    """What is shown at once of an author's words."""
    some = "\n".join(text.split("\n")[:LINES]).rstrip()
    return some if len(some) <= WORDS else some[:WORDS - 1] + "…"


def _question(q: Ask, before: str = "") -> str:
    return f"<p{_ai(q.ai)}>{before}{_prose(q.text)}</p>"


def _creator(read: GuidedRead) -> str:
    """What was found on each changelist, and what its creator would be asked."""
    if not read.reasons:
        return ""
    found = {c.cl: c for c in read.reasons}
    rows = []
    for cl in sorted(found.keys() | {c.cl for b in read.batches for c in b.cls}):
        c = found.get(cl)
        told = c.found() if c else "not looked at"
        asked = "".join(_question(asked_of(q)) for q in c.questions) or "<p>Nothing to ask.</p>" if c else ""
        rows.append(f'<li class="cl"><b>CL {cl}</b><p class="s muted">{_e(told[0].upper() + told[1:])}.</p>{asked}</li>')
    return ('<section class="creator"><h2>What the creator would be asked while the review is being built</h2>'
            f'<p>This screen isn\'t built yet.</p><ul class="rows">{"".join(rows)}</ul></section>')


def _systems(v: ReadView) -> str:
    """The systems in their order, what passes between neighbours between them, and any other passes in a list."""
    if not v.systems:
        return ""
    out, left = [], list(v.passes)
    for i, s in enumerate(v.systems):
        if i:
            before = v.systems[i - 1].name
            for arrow, ends in (("→", (before, s.name)), ("←", (s.name, before))):
                for p in [p for p in left if (p.src, p.dst) == ends]:
                    left = [q for q in left if q is not p]
                    out.append(f'<div class="pass"><b>{arrow}</b>{_prose(p.text)}</div>')
        links = "".join(_link(n, f"Batch {n}") for n in s.batches)
        out.append(f'<div class="box{" on" * bool(links)}"><strong>{_e(s.name)}</strong><span>{_prose(s.does)}</span>'
                   f"{f'<div>{links}</div>' if links else ''}</div>")
    rest = _items((f"<b>{_e(p.src)}</b> → <b>{_e(p.dst)}</b>: {_prose(p.text)}" for p in left), "passes s") if left else ""
    tall = " tall" * (len(v.systems) > 4)
    return ('<h2>How this code works, and where the batches land</h2><div class="ai picture">'
            f'<div class="systems{tall}">{"".join(out)}</div>{rest}</div>')


# ------------------------------------------------------------------ connected code
def _others(batches: list[int]) -> str:
    return f"lines with ~ change in batch{'es' * (len(batches) > 1)} {', '.join(map(str, batches))}" if batches else ""


def _changed_code(c: ChangedCode) -> str:
    if not c.rows:                                         # the code isn't shown
        told = "".join(f"<p>{_number(e.n)} {_prose(e.text)}</p>" for e in c.missing)
        return f'<div class="snip from-code"><header><b class="f">What changed</b>{told}</header></div>'
    about = [_e(c.path) if c.label else "", *(f"CL {cl}" for cl in c.cls), "before the change" if c.side == "before" else "",
             _others(c.others)]
    head = f'<b class="f">{_e(c.label or c.path)}</b><p>{" · ".join(a for a in about if a)}</p>'
    return f'<div class="snip from-code"><header>{head}</header>{_code(c.rows, c.side, c.folds)}</div>'


def _place_code(p: PlaceRow) -> str:
    """The lines round a place; what isn't found in them is told."""
    lost = f'<p class="lost">{"".join(map(_number, p.numbers))} {_prose(p.missing)}</p>' if p.missing else ""
    return (_code(p.rows, folds=p.folds) if p.rows else "") + lost


def _header(p: PlaceRow, tag: str) -> str:
    if not p.path:
        return f"<header><{tag}>{_e(p.label)}</{tag}></header>"
    about = [_e(where(p.path, p.line)) if p.label != p.path else f"line {p.line}", "also changed" if p.changed else "unchanged",
             _e(p.how), f"gets it through <code>{_e(p.via)}</code>" if p.via else "", _others(p.others)]
    return f'<header><{tag} class="f">{_e(p.label)}</{tag}><p>{" · ".join(a for a in about if a)}</p></header>'


def _connection(p: PlaceRow) -> str:
    why = f'<p class="why">{_number(p.effect.n)} from {_prose(p.effect.text)}</p>' if p.effect else ""
    said = f'<p class="ai"><b class="{p.verdict}">{VERDICT[p.verdict]}.</b> {_prose(p.text)}</p>'
    return (f'<article class="snip">{_header(p, "h4")}{why}{_place_code(p)}'
            f'<div class="say">{said}{LOST if p.cut else ""}</div></article>')


def _meets(s: PlaceSet) -> str:
    """What the places of a set meet; nothing when that isn't known."""
    def line(word: str, some: list[Effect], more: int) -> str:
        return "".join(f"<p>{_number(e.n)} {word} {_prose(e.text)}</p>" for e in some) + (f"<p>and {more} more</p>" if more else "")
    told = line("from", s.meets, s.meets_more) + line("its arguments rule out", s.ruled_out, s.ruled_out_more)
    return f'<div class="why">{told}</div>' if told else ""


def _cards(places: list[PlaceRow]) -> str:
    return "".join(f'<div class="snip">{_header(p, "b")}{_place_code(p)}</div>' for p in places)


def _set(s: PlaceSet) -> str:
    rest = s.places[s.shown:]
    more = _fold("fold", f"{len(rest)} more like this", _cards(rest)) if rest else ""
    return f'<div class="group">{_meets(s)}{_cards(s.places[:s.shown])}{more}</div>'


def _connected(ch: ChapterView) -> str:
    """The changed code beside what it reaches: what a model connected to it, else the places it is known to reach."""
    out = ""
    by_model = any(p.verdict for g in ch.groups for s in g.sets for p in s.places)
    for g in ch.groups:
        out += _pair(g) if by_model and not g.title else _more(g) if by_model else _beside(g)
    if not out:
        return ""
    tell = '<p class="s muted">Equal numbers join a change to the code that meets it.</p>' if ch.numbers else ""
    return f"<h3>Connected code</h3>{tell}{out}"


def _pair(g: Group) -> str:
    return (f'<div class="pair">{"".join(map(_changed_code, g.code))}'
            f'<div class="right">{"".join(_connection(p) for s in g.sets for p in s.places)}</div></div>')


def _more(g: Group) -> str:
    return _fold("fold more", _prose(g.title), "".join(map(_set, g.sets)))


def _beside(g: Group) -> str:
    body = "".join(map(_set, g.sets))
    if g.code:
        body = f'<div class="pair"><div class="left">{"".join(map(_changed_code, g.code))}</div>{body}</div>'
    return _fold("fold", f"<span>{_prose(g.title)}</span>", body) if g.title else body


# ------------------------------------------------------------------ a chapter's texts
def _top(ch: ChapterView) -> str:
    said = []
    for c in ch.changelists:
        name, text = _e(_cl_name(c)), c.author_text
        short = _first_lines(text)
        if not text:
            said.append(f'<p class="author">{name}</p>')
        elif short == text:
            said.append(f'<p class="author">{name}, the author wrote: “{_e(text)}”</p>')
        else:
            said.append(f'<p class="author">{name}, the author wrote: “{_e(short)}”</p>'
                        + _fold("words", "All the author wrote", f'<p class="author">{_e(text)}</p>'))
    title = f'<h2 id="title-{ch.n}">{ch.n}. {_prose(ch.title)}</h2>'
    return f'<div class="top{" ai" * ch.ai}">{title}</div><p class="facts">{", ".join(_files(ch.files))}</p>{"".join(said)}'


def _whose(r: ReasonRow) -> str:
    return _e(f"{r.by}, on CL {r.cl}" if r.source == "creator" else f"CL {r.cl}'s description" if r.source == "description"
              else f"CL {r.cl}, changed lines")


def _reasons(mine: list[ReasonRow]) -> str:
    out = []
    for told, some in groupby(mine, key=lambda r: r.told):
        said = "".join((f'<p class="ai">{_prose(r.text)}</p>' if r.text else "")
                       + f'<p class="quote">“{_e(r.quote)}” <span>'
                       f"{_whose(r)}"
                       "</span></p>" for r in some)
        out.append(f"<li><b>{_e(told)}</b>{said}</li>")
    return f'<ul class="reasons">{"".join(out)}</ul>' if out else ""


def _exists(ch: ChapterView) -> str:
    """Why the change exists: a person's words, what the descriptions leave open, then what was read from the code."""
    why = ch.why
    people, code = ([r for r in why.reasons if (r.source == "code") is c] for c in (False, True))
    left = "".join((f"<p><b>{_e(g.text)}</b></p>" if g.text else "")
                   + "".join(_question(q, "The creator would be asked: ") for q in g.asked) for g in why.open)
    if why.asked_more:
        left += f'<p class="s muted">and {many(why.asked_more, "more question")}, listed near the top of this page</p>'
    out = _reasons(people) + "".join(map(_disputed, why.disputes)) + left + (
        f"<h4>Inferred from the code</h4>{_reasons(code)}" if code else "")
    return f'<div class="exists"><h3>Why this change exists</h3>{out}</div>' if out else ""


def _disputed(d: DisputeRow) -> str:
    """What the author says and the code contradicts, as a question to them, with the code."""
    code = "".join(_fold("fold", _e(where(c.path, c.line)), _code(c.rows, c.side)) for c in d.code)
    return (f'<div class="ask"><p class="quote">The change\'s message says “{_e(d.quote)}”.</p>'
            f'<p class="ai">{_prose(d.text)}</p><p>{d.asks}</p>{code}</div>')


def _told(ch: ChapterView) -> str:
    """The issue and the solution, what the later changelists rewrote, and what the text was written without."""
    rows = []                                              # whether a model wrote it, and the line
    for slot, name, t in (("issue", ch.first, ch.issue), ("solution", "The solution", ch.solution)):
        by = f'<p class="s muted">Edited by {_e(t.by)}</p>' if t and t.by else ""
        rows += [(not by, f"<p><b>{name}: {_prose(t.title)}</b><br>{_prose(f'{t.what} {t.hit}'.rstrip())}</p>{by}")] if t else []
        rows += [(False, LOST if t else LOST.replace(">", f"><b>{name}.</b> ", 1))] if slot in ch.lost else []
    out = "".join(f'<div class="ai now">{"".join(t for _, t in some)}</div>' if ai else "".join(t for _, t in some)
                  for ai, some in groupby(rows, key=lambda r: r[0]))
    if ch.source == "none":
        out += '<p class="none"><b>This batch has no explanation.</b> All its changes are below.</p>'
    if ch.left_out:
        out += '<p class="s muted"><b>Written without seeing everything.</b></p>' + \
               _fold("fold", "What was left out for length", _items(map(_prose, ch.left_out), "rows"))
    return out + (_items(map(_prose, ch.rewritten), "aside") if ch.rewritten else "")


def _also(ch: ChapterView) -> str:
    """The open checks nothing above speaks of, by kind."""
    out = []
    for a in ch.also:
        told = [f'<span class="tag">{_e(a.label)}</span><p>{_prose(r.text)}</p>'
                + (f'<p class="s muted">{_e(where(r.path, r.line))}</p>' if r.path else "") for r in a.rows]
        out.append(_items(told[:a.shown], "rows"))
        if told[a.shown:]:
            more = "more like this" if a.text else "more places"        # they are alike only where one text stands for all
            out.append(_fold("fold", f"{len(told) - a.shown} {more}", _items(told[a.shown:], "rows")))
    return "<h3>Also affected</h3>" + "".join(out) if out else ""


def _open_ends(ch: ChapterView) -> str:
    out = ""
    if ch.questions:
        asked = []
        for q in ch.questions:
            about = "; ".join(f"<code>{_e(a.name)}</code>, {_e(a.path)}" for a in q.about)
            asked.append(f'<p class="ai">{_prose(q.text)}</p>' + (f'<p class="s muted">about {about}</p>' if about else ""))
        out += f'<div class="ask"><h3>To settle</h3>{_items(asked, "settle")}</div>'
    if ch.to_check:
        out += "<h3>Worth checking</h3>" + _items((f'<p class="ai">{_prose(t)}</p>' for t in ch.to_check), "rows")
    # what a check stands for is worded by code, not by a model
    rows = [f"<p{_ai(not u.checks)}>{_prose(u.text)}</p>" for u in ch.unknown]
    if ch.untested:
        rest = [r.text for r in ch.untested.rows[ch.untested.shown:]]
        rows.append(f"<p>{_prose(ch.untested.text)}</p>"
                    + (_fold("fold", f"The other {len(rest)}", f"<p>{_prose(', '.join(rest))}</p>") if rest else ""))
    return out + ("<h3>Not known</h3>" + _items(rows, "rows") if rows else "")


def _changes(ch: ChapterView) -> str:
    """Every line the batch changes, by file; a hunk names its changelist, a file the batches that change it too."""
    told = f'<span class="s">{many(len(ch.changes), "file")}, +{ch.added} −{ch.removed}</span>'
    return _fold("changes", f"<h3>All changes in this batch</h3>{told}", "".join(map(_file, ch.changes)))


def _judge(ch: ChapterView) -> str:
    def choice(name: str, legend: str, values: tuple[str, ...]) -> str:
        seg = "".join(f'<label><input type="radio" name="{name}-{ch.n}" value="{v}"><span>{v}</span></label>'
                      for v in values)
        return f'<fieldset><legend>{legend}</legend><div class="seg">{seg}</div></fieldset>'
    return ('<div class="judge" data-key="' + ch.key + '"><h3>Your judgement</h3>'
            + choice("good", "Is this explanation right, thin or wrong?", ("Right", "Thin", "Wrong"))
            + choice("teaches", "Does it teach something the diff doesn't?", ("Yes", "No"))
            + choice("clear", "Is it clear why this change was made?", ("Yes", "Partly", "No"))
            + f'<label class="note" for="note-{ch.n}">Note, if you like</label>'
            f'<textarea id="note-{ch.n}" rows="3"></textarea></div>')


def _chapter(ch: ChapterView, after: ChapterView | None) -> str:
    to, title = (f"batch-{after.n}", f"{after.n}. {_prose(after.title)}") if after else ("answers", "your answers")
    body = "".join((_top(ch), _exists(ch), _told(ch), _connected(ch), _also(ch), _open_ends(ch), _changes(ch), _judge(ch)))
    return (f'<section class="chap" id="batch-{ch.n}" aria-labelledby="title-{ch.n}">{body}'
            f'<a class="go next" href="#{to}">Next: {title}</a></section>')


# ------------------------------------------------------------------ the page
def _missing(ch: ChapterView) -> str:
    """What the chapter holds and doesn't show: places nobody listed, and places listed but not there."""
    out = "".join(map(_set, ch.loose))
    if out and ch.n:
        out = f"<h3>Places of batch {ch.n} that it doesn't show</h3>{out}"
    whose = f"batch {ch.n}" if ch.n else "this explanation"
    return out + (f"<p>{many(ch.gone, 'place')} named for {whose}, but not described.</p>" if ch.gone else "")


def _rest(v: ReadView) -> str:
    """What no chapter shows: nothing of a read goes missing without a word."""
    out = "".join(map(_missing, v.chapters))
    if v.stray:
        out += "<h3>Changed lines of no batch</h3>" + "".join(map(_file, v.stray))
    for ch in v.unlisted:
        out += "<h3>An explanation of a batch that isn't listed</h3>" + \
               "".join(f(ch) for f in (_exists, _told, _connected, _also, _open_ends, _missing))
    return f'<section class="chap" id="rest"><h2>Not shown above</h2>{out}</section>' if out else ""


def _made(read: GuidedRead) -> str:
    """How the read came about, in the words and ids of whoever works on it."""
    by = {c.batch: c for c in reversed(read.chapters)}
    rows = [f"Batch {n}, dropped: {_prose(d)}" for n, b in enumerate(read.batches, 1) if b.id in by for d in by[b.id].dropped]
    rows += [_prose(t) for t in read.notes]
    sent, got = read.tokens
    rows.append(f"{many(read.calls, 'call')} by {_e(read.model)}, {sent:,} tokens sent and {got:,} received."
                " An answer kept from an earlier run costs nothing.")
    return f'<details id="made"><summary>How this was made, and what was dropped</summary>{_items(rows, "made")}</details>'


def _hash(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def render(read: GuidedRead, title: str) -> str:
    """The page. `title` names the review; judgements are kept in the browser under it and what their chapter says."""
    v = view(read, title)
    chapters = "".join(_chapter(c, after) for c, after in zip(v.chapters, [*v.chapters[1:], None], strict=False))
    noted = f'<p><a class="tap s" href="#made">{many(len(read.notes), "note")} on how this was made</a></p>' if read.notes else ""
    policy = f"default-src 'none'; style-src {_hash(STYLE)}; script-src {_hash(SCRIPT)}; base-uri 'none'; form-action 'none'"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{_e(title)}</title><style>{STYLE}</style></head>
<body><main><p class="name">{_e(title)}</p>
<noscript><p>Open this file in a browser to keep and copy your answers.</p></noscript>
<div class="ai"><h1>{_prose(v.headline)}</h1></div>{noted}
<h2>{v.count}</h2><ol class="batches">{"".join(map(_batch, v.batches))}</ol>
{_systems(v)}
{_creator(read)}
{chapters}
{_rest(v)}
<section class="answers" id="answers"><h2>Your answers</h2><p id="count"></p>
<p id="unkept" hidden>This browser doesn't keep your answers when the page is closed. Copy them before you leave.</p>
<button id="copy" type="button">Copy all answers</button><p id="told" role="status"></p>
<textarea id="copied" rows="12" readonly hidden aria-label="All answers as text"></textarea></section>
{_made(read)}</main><script>{SCRIPT}</script></body></html>
"""
