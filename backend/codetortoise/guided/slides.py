"""A stored guided read as slides (spec 2026-12-27-issue-then-solution §3 to §5): for each batch the issue, then the solution, with
its code and its scene, and for the review's creator what they should look at.

A reviewer gets no finding, open check, verdict or point, no word on what became of one, and no text that a model wrote for the
creator. So `_Slide.shared` makes a slide by naming each thing that everybody may see, and `Own.added` makes what is added to
it. Nothing is made whole first and then cut. Whatever is new in a read stays unseen until somebody names it here.

Texts are data, raw, and shown as text, as `shapes.py` says."""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Iterable, Set
from typing import Literal

from pydantic import BaseModel, Field

from codetortoise.guided import shapes
from codetortoise.guided.answers import asks_for, bare, described, message, unsaid, with_answers, worded
from codetortoise.guided.drawing import (
    _changelists,
    _effect,
    _left_out,
    _Lines,
    _named,
    _new_key,
    _quoted,
    _result,
    _seen_of,
    also_rows,
    chapter_keys,
    closest,
    code_round,
    folds_of,
    met_by,
    named_in,
    own_keys,
    system_rows,
    told_notes,
    words,
    words_of,
)
from codetortoise.guided.facts import no_test_line
from codetortoise.guided.gaps import on_taken_back, read_from_code
from codetortoise.guided.model import (
    Also,
    Batch,
    Chapter,
    ChapterKind,
    Connection,
    GuidedRead,
    Kind,
    Passes,
    Point,
    PointKind,
    TakenOut,
    Topic,
    Verdict,
)
from codetortoise.guided.parts import Side
from codetortoise.guided.places import Place
from codetortoise.guided.scenes import ChapterScene, tag_of
from codetortoise.guided.shapes import (
    NO_PLACE,
    AlsoRows,
    CheckRow,
    ClRow,
    CodeRow,
    FileAt,
    FileRow,
    Fold,
    SystemRow,
    UnjudgedRow,
    UnknownRow,
)
from codetortoise.guided.stacks import Stack
from codetortoise.llm.chapter_answer import said_in
from codetortoise.llm.texts import shorten
from codetortoise.reading import KIND_LABEL
from codetortoise.scenes.model import Scene

Role = Literal["creator", "reviewer"]
PointState = Literal["open", "fixing", "fine", "asked", "answered"]
KEY = "slide-"                        # how a slide's key begins
ORDER: tuple[PointKind, ...] = ("fix", "check", "reason", "note")
ANSWERED = "What the change's creator says"                 # the title of an issue that is only that
FAR_OFF = 3                           # `Own.far` of a finding that nothing of the batch is near
TOLD = 3                              # functions without a test named in a line
CODE = 60                             # characters of a line of code that tells two links apart
# to the change's creator alone, of an issue
TAKEN_BACK = ("its issue was written with a reason that you took back. Reviewers still read that text. Try again, or run the "
              "review again, to have it written without it.")
BY_HAND = ("its issue was written with a reason that you took back. Reviewers still read that text, which you edited. Edit it "
           "once more, or show the new text if one waits.")                    # no run replaces it


# ------------------------------------------------------------------ what people did
class PointMark(BaseModel):
    """What the creator did with a point."""
    state: Literal["fixing", "fine", "asked"]
    user: str
    text: str = ""                    # their own words
    again: bool = False               # it was to be fixed, and the code still has it: it is open again


def sign_of(state: PointState, by: str, said: str) -> str:
    """What became of a point, or what was answered, as whoever changes it names what they have before them; "" while it is open."""
    return hashlib.sha256(repr((state, by, said)).encode("utf-8", "replace")).hexdigest()[:16] if state != "open" else ""


class SceneMark(BaseModel):
    """What the creator did with a scene."""
    state: Literal["used", "removed", "redrawn"]
    user: str


class People(BaseModel):
    """What the store holds beside the read. For a reviewer only `reviewed`, `scenes`, `given` and `notes` are looked at."""
    reviewed: dict[str, list[str]] = Field(default_factory=dict)          # a slide's key -> who marked it "Looks good"
    points: dict[str, PointMark] = Field(default_factory=dict)            # by the point's key
    why_fine: dict[str, str] = Field(default_factory=dict)                # by the point's key: what they took back of that
    marked: set[str] = Field(default_factory=set)          # the checks that somebody marked "Looks fine"
    given: list[dict] | None = None   # what creators answered (`Store.reasons_given`); None: what the read has of it
    unjudged: list[UnjudgedRow] = Field(default_factory=list)             # findings no model judged, which no batch's checks hold
    scenes: dict[str, SceneMark] = Field(default_factory=dict)            # by the scene's key
    checks: dict[str, Also] = Field(default_factory=dict)  # the review's open checks in words, by their keys
    notes: list[str] = Field(default_factory=list)         # what code says of the review's own state, to everybody


# ------------------------------------------------------------------ the data
class LineAt(BaseModel):
    """A line that a text rests on."""
    path: str
    side: Side
    line: int
    says: str                         # by code: the effect that starts there, what is done there, or the function


class Quote(BaseModel):
    """What somebody says of a change, word for word."""
    text: str
    by: str                           # the creator who was asked; "": the description of the changelist says it
    cl: int
    kind: Kind | Literal[""]          # what of why it was made this says
    about: str                        # `kind` "": the words of the changelist's message that the creator was asked about
    question: str = ""                # what they were asked; "": nobody was
    sign: str = ""                    # `sign_of` of the answer; "": it is none


class TopicView(BaseModel):
    """What a reviewer is told: what was wrong or missing, or how the change answers it."""
    name: str                         # "The issue", "The need" or "The solution"
    title: str
    what: str
    hit: str
    quotes: list[Quote]               # why the change was made, in the words of its description, then of its creators
    inferred: bool                    # nobody says why the change was made: this was read from the code
    lines: list[LineAt]
    tag: str = ""                     # of the text, by which its creator says which one they looked at; "": only answers
    by: str = ""                      # the creator who wrote it by hand; "": a model did


class SceneView(shapes.SceneView):
    key: str
    stacks: list[Stack]               # the call paths its lines name, by id; a line that names none has none known
    by: str = ""                      # who confirmed it; "": a model suggested it, and nobody has
    tag: str = ""                     # of the drawing, by which its creator says which one they looked at


class Reached(BaseModel):
    """Code that the batch reaches, as far as rules can tell."""
    label: str                        # its function, else its file
    path: str
    line: int
    changed: bool                     # the review changes this function too
    how: str                          # what it does with what it gets: "result not used"; "": not known
    rows: list[CodeRow]
    folds: list[Fold]


class ReadView(BaseModel):
    """What everybody reads or sees of something that a point tells: a sentence of a text, or that of an animation's last step."""
    of: Literal["issue", "solution", "animation"]
    text: str


class PointView(BaseModel):
    """Something the creator should look at."""
    key: str
    kind: PointKind
    title: str
    what: str
    hit: str
    ask: str
    lines: list[LineAt]
    checks: list[str]                 # keys of the open checks it rests on; one of two points stands with the first
    known: list[str]                  # what code knows of its lines, in sentences
    scene: SceneView | None
    state: PointState                 # "fine" without `by`: each of its checks was marked "Looks fine"; "answered": `said` is
                                      # what its creator answered, which stands in the issue
    by: str
    said: str
    again: bool
    cl: int | None                    # of a "reason", and of a "check" of a message that the code contradicts: the changelist whose
                                      # creator is asked; None: nobody can answer it
    about: Kind | Literal[""]         # and what of the reason; "": words of its message that the code contradicts
    reads: list[ReadView]             # what reviewers read of it, for they aren't told of the point
    shown: str = ""                   # the question that everybody reads above an answer to it; "": it has no answer
    sign: str = ""                    # `sign_of`, which whoever does something else with it has to name
    note: str = ""                    # why it was fine, in the creator's words, before they took that back


class EffectRow(BaseModel):
    """What a model says goes wrong, or may, at a place that no check and no point is about. Nobody confirmed it."""
    key: str                          # what a "Looks fine" on it goes by
    label: str                        # its function, else its file; NO_PLACE: the read doesn't describe it
    path: str
    line: int | None
    verdict: Verdict                  # "side_effect" or "unclear"
    text: str


class More(BaseModel):
    """What no point holds: more places to look over."""
    rows: list[AlsoRows]              # open checks
    effects: list[EffectRow]
    unjudged: list[UnjudgedRow]
    look: list[str]                   # where to look for what the model wasn't shown
    left_out: list[str]               # what that is: "12 more callers of `uart_send`"
    unknown: list[UnknownRow]         # what the descriptions leave unsaid
    marked: list[str]                 # those of the checks and effects above that somebody marked "Looks fine"
    taken_out: list[TakenOut]         # what a second look took out, which is no place to look over: nobody confirmed it


class Slide(BaseModel):
    n: int
    key: str                          # what a reader's marks go by: made from what every reader sees of it alone
    title: str
    short: str
    kind: ChapterKind
    changelists: list[ClRow]
    files: list[FileRow]
    reached: list[Reached]
    issue: TopicView | None
    solution: TopicView | None        # neither: the batch has no explanation
    scene: SceneView | None
    reviewed_by: list[str]
    points: list[PointView] | None = None                  # these two: None for a reviewer
    more: More | None = None


class Added(BaseModel):
    """What only the creator gets of a slide."""
    points: list[PointView]
    more: More


class SlidesView(BaseModel):
    role: Role
    headline: str
    systems: list[SystemRow]
    passes: list[Passes]
    batches: list[Slide]
    files: dict[str, FileAt] = Field(default_factory=dict)      # by the path used above; filled in by served.py
    stray: list[FileRow]              # changed lines of no batch
    notes: list[str]


# ------------------------------------------------------------------ the whole
def slides(read: GuidedRead, scenes: list[ChapterScene], role: Role, people: People) -> SlidesView:
    """The read as one of the two may see it. Any role but the creator's gets what a reviewer gets."""
    v, own = halves(read, scenes, role, people)
    for b, a in zip(v.batches, added(own, people)):        # noqa: B905  (a reviewer has none)
        b.points, b.more = a.points, a.more
    return v


def halves(read: GuidedRead, scenes: list[ChapterScene], role: Role, people: People) -> tuple[SlidesView, list[Own]]:
    """The slides without `points` and `more`, which stay as they are whatever becomes of findings, checks and marks; and for the
    creator what `added` makes these two from, for each slide."""
    now, answers = (read, {}) if people.given is None else with_answers(read, people.given)
    lines, seen = _Lines(read), set()
    drawn = {(s.batch, s.point): s for s in scenes}
    chapters, stored = ({c.batch: c for c in reversed(x.chapters)} for x in (now, read))
    mine = [_Slide(now, n, b, chapters.get(b.id) or Chapter(batch=b.id, source="none"), lines, stored.get(b.id))
            for n, b in enumerate(read.batches, 1)]
    out, own, notes = [s.shared(seen, drawn.get((s.b.id, "")), people) for s in mine], [], list(people.notes)
    if role == "creator":
        keys = chapter_keys(read, lines)                   # the batches' come first
        own = [Own(s, v, drawn, key, answers) for s, v, (_, key) in zip(mine, out, keys[:len(mine)], strict=True)]
        for s, v in zip(mine, out, strict=True):
            if v.scene is not None:                        # with what it asks them to confirm
                v.scene.scene = drawn[(s.b.id, "")].scene
        notes += told_notes(read)
        if (given := people.given) is not None:
            notes += [f"Batch {s.n}: {BY_HAND if s.ch.issue and s.ch.issue.by else TAKEN_BACK}"
                      for s in mine if on_taken_back(s.b, s.ch, now.reasons, given)]
    return SlidesView(role="creator" if role == "creator" else "reviewer", headline=read.headline, systems=system_rows(read),
                      passes=read.passes, batches=out, stray=[lines.file(p, None) for p in lines.runs if lines.of(p, None)],
                      notes=notes), own


def added(own: list[Own], people: People) -> list[Added]:
    """`points` and `more` of each of the creator's slides. A finding that no model judged goes to the batch that changes its line,
    else its file, else that reaches the file, else to the last: one that seemed to belong nowhere would be hidden."""
    out = [o.added(people) for o in own]
    for u in people.unjudged if out else ():
        far = [o.far(u) for o in own]
        more = out[far.index(min(far)) if min(far) < FAR_OFF else -1].more
        more.unjudged.append(u)
        more.marked += [k for k in u.checks if k in people.marked]
    return out


def paths_of(v: SlidesView) -> set[str]:
    """The files that these slides name, and no other: which files the creator's points are in is theirs too."""
    out = {f.path for f in v.stray}
    for b in v.batches:
        out |= _scene_paths(b.scene) | {x.path for t in (b.issue, b.solution) if t for x in t.lines}
        out |= {x.path for x in (*b.files, *b.reached)}
        if b.points is not None and b.more is not None:
            out |= paths_added(Added(points=b.points, more=b.more))
    return out - {""}


def paths_added(a: Added) -> set[str]:
    """The files that the creator's part of a slide names."""
    out = {x.path for x in (*(r for rows in a.more.rows for r in rows.rows), *a.more.unjudged, *a.more.effects)}
    for p in a.points:
        out |= _scene_paths(p.scene) | {x.path for x in p.lines}
    return out - {""}


def _scene_paths(s: SceneView | None) -> set[str]:
    return {e.path for e in s.scene.code} | {f.path for k in s.stacks for f in k.frames} if s is not None else set()


def held_by(read: GuidedRead) -> set[str]:
    """The checks that the creator's slides show."""
    listed = {b.id for b in read.batches}
    return {k for c in read.chapters if c.batch in listed for k in (
        *(k for x in (*c.points, *c.connections, *c.unknown) for k in x.checks), *(a.check for a in (*c.also, *c.untested)))}


def text_tag(t: Topic) -> str:
    """Of an issue or a solution, by what everybody reads of it."""
    return hashlib.sha256(repr((t.title, t.what, t.hit, *([t.by] if t.by else []))).encode("utf-8", "replace")).hexdigest()[:16]


# ------------------------------------------------------------------ one slide
class _Cited:
    """A line that a text rests on, with what stands there."""

    def __init__(self, at: LineAt, code: str, label: str):
        self.at, self.code = at, code
        self.has = words_of(f"{code} {label}")   # what it names, and what it is in


class _Slide:
    """One batch being turned into its slide."""

    def __init__(self, read: GuidedRead, n: int, b: Batch, ch: Chapter, lines: _Lines, stored: Chapter | None = None):
        """`stored`: the chapter without what was answered since, by which the slide is known."""
        self.read, self.n, self.b, self.ch, self.lines, self.stored = read, n, b, ch, lines, stored or ch
        self.places = {p.id: p for p in ch.places}
        self.causes = {c.id: c for c in ch.causes}

    # -------------------------------------------------------------- for everybody
    def shared(self, seen: set[str], drawn: ChapterScene | None, people: People) -> Slide:
        """What every reader gets. `seen`: the keys given so far."""
        b, ch = self.b, self.ch
        paths = dict.fromkeys([*b.files, *(p for p in self.lines.runs if self.lines.of(p, self.n))])
        name = "The need" if ch.kind == "new" else "The issue"
        issue = self.topic(name, ch.issue, self.quotes(ch, people.given))
        solution = self.topic("The solution", ch.solution)
        known = issue if self.stored is ch else self.topic(name, ch.issue, self.quotes(self.stored))
        key = self.key(known, solution, list(paths), seen)
        return Slide(n=self.n, key=key, title=b.title, short=b.short, kind=ch.kind, changelists=_changelists(self.read, b),
                     files=[self.lines.file(p, self.n) for p in paths], reached=self.reached(), issue=issue, solution=solution,
                     scene=_scene(drawn, people), reviewed_by=people.reviewed.get(key, []))

    def topic(self, name: str, t: Topic | None, why: list[Quote] | None = None) -> TopicView | None:
        """`why`: from `quotes`, for the one that says why the change was made."""
        first, quotes = why is not None, why or []
        tag = text_tag(t) if t is not None else ""
        if t is None:
            if not any(q.by for q in quotes):
                return None
            t = Topic(title=ANSWERED, what="")             # no model tells of it, so that is what a reader hears
        unsaid = first and t.what != "" and not t.by and all(q.kind in ("", "noticed") for q in quotes) \
            and read_from_code(self.b, self.ch, self.read.reasons, described(self.read))
        return TopicView(name=name, title=t.title, what=t.what, hit=t.hit, quotes=quotes, inferred=unsaid,
                         lines=self.cited(t.cites, f"{t.title} {t.what} {t.hit}", old=first), tag=tag, by=t.by)

    def quotes(self, ch: Chapter, given: Iterable[dict] | None = None) -> list[Quote]:
        """Why a description says the change was made, and then every answer of its creators, with what they were asked."""
        main, asked = self.read.mostly(self.b), {(g["cl"], g["kind"], bare(g["about"])): g["question"] for g in given or ()}
        why = ch.told(main)
        texts = [words(c.author_text) for c in self.b.cls if why and c.cl == why.cl]
        return [*([Quote(text=_quoted(why.quote, texts), by="", cl=why.cl, kind=why.kind, about="")] if why else []),
                *(Quote(text=r.quote, by=r.by, cl=r.cl, kind=kind, about=r.about,
                        question=worded(kind, r.about, asked.get((r.cl, kind, bare(r.about)), "")),
                        sign=sign_of("answered", r.by, r.quote))
                  for r in ch.answers(main) for kind in ["" if r.about else r.kind])]

    def key(self, issue: TopicView | None, solution: TopicView | None, paths: list[str], seen: set[str]) -> str:
        """Made from the kind, the texts, the quotes and the changed code: a mark lasts while these stay, and nothing that a
        reviewer can't see ends it, nor what was answered since the read was made, before the next read. A text that the creator
        had written again, or corrected by hand, counts as it was before. Slides that say the
        same get one each."""
        first = self.ch.first

        def told(t: TopicView | None, was: Topic | None) -> tuple | None:
            if t is not None and first is not None and was is None:            # their creator put one where there was none
                if not any(q.by for q in t.quotes):
                    return None
                was = Topic(title=ANSWERED, what="")
            if t is None:
                return None
            # as it was while there was one quote at most, where nobody was asked
            theirs = [(q.text, q.by, q.cl, q.about, *[q.kind] * (q.kind not in ("", "trigger"))) for q in t.quotes if q.by]
            x = was or t
            return x.title, x.what, x.hit, next((q.text for q in t.quotes if not q.by), ""), *([theirs] if theirs else [])
        said = repr((self.ch.kind, [told(t, was) for t, was in
                                     ((issue, first and first.issue), (solution, first and first.solution))],
                     [(p, [(r.side, r.rows) for r in self.lines.of(p, self.n)]) for p in sorted(paths)]))
        return _new_key(KEY, said, seen)

    def reached(self) -> list[Reached]:
        """Every place of the batch, with nothing that a model said of it."""
        around, out = {s.id: s for s in self.ch.snippets if s.id in self.places}, []
        for p in self.ch.places:
            rows, _ = code_round(p, around.get(p.id), self.lines)
            out.append(Reached(label=p.label, path=p.at.path, line=p.at.line, changed=p.changed, how=self.how(p.id), rows=rows,
                               folds=folds_of(rows, _seen_of(rows))))
        return out

    def how(self, place: str) -> str:
        p = self.places[place]
        return _result(p, met_by(self.ch, p, self.places))

    def cited(self, cites: Iterable[str], text: str, old: bool = False) -> list[LineAt]:
        """A line for each fact that a text rests on and that has one. Of a piece of code it is the changed line with most of what
        the text names. `old`: the text tells of the old code, so its lines go first."""
        out: dict[tuple, LineAt] = {}
        for i in dict.fromkeys(cites):
            for c in self.facts(i, [text], old):
                out.setdefault((c.at.path, c.at.side, c.at.line), c.at)
        return list(out.values())

    def facts(self, i: str, texts: list[str], old: bool) -> list[_Cited]:
        """The lines of one fact. A piece of code may be in several stretches, with one line in each: the one with most
        of what the first of the `texts` names that names any of it."""
        if (p := self.places.get(i)) is not None:
            how = self.how(i)
            return [_Cited(LineAt(path=p.at.path, side="after", line=p.at.line, says=_named(p.label) + (f": {how}" if how else "")),
                           p.at.text, p.label)]
        if (c := self.causes.get(i)) is not None:
            side: Side = "before" if c.kind == "removed" else "after"
            return [_Cited(LineAt(path=c.at.path, side=side, line=c.at.line, says=_effect(c)), c.at.text, "")]
        out = []
        for s in (s for s in (*self.ch.snippets, *self.ch.behind) if s.id == i):
            names = [n for n in s.label.split(", ") if n]
            if at := _line_of(self.lines.rows(s, self.n), texts, set(names), old):
                out.append(_Cited(LineAt(path=s.path, side=at[0], line=at[1], says=", ".join(map(_named, names))), at[2], s.label))
        return out

    def about(self, p: Point) -> list[LineAt]:
        """The lines of a point, one for each fact, and the one it is about first: in the batch's own code if it has any, the one
        with most of what its title names, or else of what it says happens. What it asks may name code that is right, so that
        counts only where nothing else names any. No two say the same: where they would, each says what stands there."""
        told, mine = [p.title, p.what, p.hit], set(self.b.files)

        def fits(x: _Cited) -> tuple:
            title, what, hit = (len(named_in(t) & x.has) for t in told)
            return x.at.path not in mine, -title, -what, -hit, x.at.side == "before"
        found: dict[tuple, _Cited] = {}
        for i in dict.fromkeys([*p.cites, *p.places]):
            if some := self.facts(i, [" ".join(told), p.ask], False):
                x = min(some, key=fits)
                found.setdefault((x.at.path, x.at.side, x.at.line), x)
        out, says = sorted(found.values(), key=fits), Counter(x.at.says for x in found.values())
        for x in out:
            if (says[x.at.says] > 1 or not x.at.says) and (code := shorten(" ".join(x.code.replace("`", "'").split()), CODE)):
                x.at.says += f"{': ' if x.at.says else ''}`{code}`"
        return [x.at for x in out]


# ------------------------------------------------------------------ for the creator alone
class Own:
    """What the creator's part of a slide is made from, as far as the read tells it. It is kept while people settle checks, so it
    holds none of the changed lines."""

    def __init__(self, s: _Slide, v: Slide, drawn: dict[tuple[str, str], ChapterScene], key: str,
                 answers: dict[str, dict]):
        """`key`: the chapter's, from `chapter_keys`; `answers`: to its points, by theirs."""
        ch = self.ch = s.ch
        self.answers = answers
        self.points = [(p, s.about(p), drawn.get((s.b.id, p.key)))
                       for p in sorted(ch.points, key=lambda p: ORDER.index(kind_of(p)))]
        self.reads = _reads(ch, drawn.get((s.b.id, "")))
        self.behind = [_unworded(k, s, c.place) for c in ch.connections for k in c.checks]   # by this if the review has no words
        named = {i for p in ch.points for i in p.places}   # what a point only cites is not said to do harm there (R18)
        self.effects = [_effect_row(k, c, s.places.get(c.place)) for c, k in zip(ch.connections, own_keys(ch, key), strict=True)
                        if k and c.place not in named]
        self.changed = [(f.path, r.first, r.last) for f in v.files for r in s.lines.of(f.path, s.n) if r.side == "after"]
        self.files, self.reached = {f.path for f in v.files}, {r.path for r in v.reached}

    def far(self, u: UnjudgedRow) -> int:
        """How far a finding is from what the batch changes: up to FAR_OFF, where it has nothing to do with it."""
        return next((i for i, near in enumerate((
            any(path == u.path and first <= u.line <= last for path, first, last in self.changed) if u.line else False,
            u.path in self.files, u.path in self.reached)) if near), FAR_OFF)

    def added(self, people: People) -> Added:
        """Each open check stands once: in the first point that rests on it, else among the other places. Each verdict of harm is
        at a place that a point names, behind a check, or among the effects."""
        ch, taken = self.ch, set()

        def left(keys: Iterable[str]) -> list[str]:
            out = [k for k in dict.fromkeys(keys) if k not in taken]
            taken.update(out)
            return out
        points = [_point(ch, p, lines, left(p.checks), scene, people, self.answers.get(p.key), self.reads.get(p.key, []))
                  for p, lines, scene in self.points]
        of_points = set(taken)
        unknown = [UnknownRow(at=f"unknown-{i}", text=s.text, checks=left(s.checks)) for i, s in enumerate(ch.unknown, 1)]
        untested = [a for a in ch.untested if left([a.check])]
        rows = also_rows([a for a in (*ch.also, *(people.checks.get(a.check) or a for a in self.behind)) if left([a.check])])
        if untested:
            rows.append(AlsoRows(label=KIND_LABEL["untested"], at="untested-1", text=no_test_line([a.text for a in untested]),
                                 rows=[CheckRow(check=a.check, text=a.text, path=a.path, line=a.line) for a in untested],
                                 shown=min(TOLD, len(untested))))
        here = (taken - of_points) | {e.key for e in self.effects}
        return Added(points=points, more=More(
            rows=rows, effects=self.effects, unjudged=[], look=[s.text for s in ch.to_check], left_out=_left_out(ch.left_out),
            unknown=unknown, marked=sorted(here & people.marked), taken_out=ch.taken_out))


def _effect_row(key: str, c: Connection, p: Place | None) -> EffectRow:
    return EffectRow(key=key, label=p.label if p else NO_PLACE, path=p.at.path if p else "", line=p.at.line if p else None,
                     verdict=c.verdict, text=c.text)


def _unworded(check: str, s: _Slide, place: str) -> Also:
    """An open check whose words the review doesn't have any more: where it is, and what is done there."""
    p, kind = s.places.get(place), check.partition("|")[0]
    how = s.how(place) if p else ""
    return Also(check=check, kind=kind, text=(f"{_named(p.label)}: {how}." if how else f"{_named(p.label)}.") if p else
                KIND_LABEL.get(kind, "To check"), path=p.at.path if p else "", line=p.at.line if p else None)


def stands(checks: Iterable[str], mark: PointMark | None, marked: Set[str]) -> PointState:
    """What became of a point that rests on these checks: what its creator did with it, or else whether each of them looks fine."""
    if mark is not None:
        return "open" if mark.again else mark.state
    return "fine" if (rests := set(checks)) and marked >= rests else "open"


def kind_of(p: Point) -> PointKind:
    """What a point is to its creator. Of a message that the code contradicts no reason is missing: one of the two is wrong, which
    they check. In the read it stands with the reasons, for its answer is kept as theirs are."""
    return "check" if p.kind == "reason" and p.cites else p.kind


def _reads(ch: Chapter, drawn: ChapterScene | None) -> dict[str, list[ReadView]]:
    """What stands for everybody of each point, by its key: the sentences of the issue and of the solution, then the end of the
    animation."""
    out: dict[str, list[ReadView]] = {}
    for of in ("issue", "solution"):
        for text in said_in(getattr(ch, of)):
            for key in dict.fromkeys(t.point for t in ch.touches if t.text == text):
                out.setdefault(key, []).append(ReadView(of=of, text=text))
    if drawn is not None and drawn.scene is not None and drawn.scene.now.steps:
        for key in drawn.against:
            out.setdefault(key, []).append(ReadView(of="animation", text=drawn.scene.now.steps[-1].text))
    return out


def _point(ch: Chapter, p: Point, lines: list[LineAt], checks: list[str], drawn: ChapterScene | None, people: People,
           answer: dict | None, reads: list[ReadView]) -> PointView:
    if not lines:
        lines = [LineAt(path=k.path, side="after", line=k.line, says=k.text) for key in p.checks
                 if (k := people.checks.get(key)) and k.path and k.line]
    mark = people.points.get(p.key)
    scene = _scene(drawn, people)
    if scene is not None:
        scene.scene = drawn.scene
    state, by, said = stands(p.checks, mark, people.marked), mark.user if mark else "", mark.text if mark else ""
    if answer is not None:
        state, by, said = "answered", answer["user"], answer["text"]
    what, hit = unsaid(p), p.hit
    if kind_of(p) != p.kind:                               # the point has only as much of either as there was room for
        quote, text = message(ch, p)
        what, hit = f"The message says “{quote}”" + "." * (quote[-1:] not in ".!?"), text
    return PointView(key=p.key, kind=kind_of(p), title=p.title, what=what, hit=hit, ask=p.ask, lines=lines, checks=checks,
                     known=p.known, scene=scene, state=state, by=by, said=said,
                     again=bool(mark and mark.again),
                     cl=p.cl if p.kind == "reason" else None, about=asks_for(p), reads=reads,
                     shown=worded(asks_for(p), message(ch, p)[0] if p.cites else "", p.ask) if p.kind == "reason" and p.cl else "",
                     sign=sign_of(state, by, said), note=people.why_fine.get(p.key, ""))


# ------------------------------------------------------------------ lines and scenes
_REMARK = re.compile(r"\s*(/[/*]|\*)")     # how a line that is only a comment begins


def _line_of(rows: list[CodeRow], texts: list[str], names: set[str], old: bool) -> tuple[Side, int, str] | None:
    """The line of some code that a text is about, and what it is: a changed one where there is any, and on the side it tells of
    where the code has one there. The first of the `texts` that names any of it says which."""
    for changed in (True, False):
        for side in ("before", "after") if old else ("after", "before"):
            mark = "del" if side == "before" else "add"
            some = [(r.text, n) for r in rows if (n := r.old if side == "before" else r.new) is not None and r.text.strip()
                    and (r.mark == mark or not changed)]
            if some:
                has = [(code, names) for code, _ in some]
                code, n = some[next((i for t in texts if (i := closest(t, has)) is not None),
                                   next((i for i, (code, _) in enumerate(some) if not _REMARK.match(code)), 0))]
                return side, n, code
    return None


def _scene(drawn: ChapterScene | None, people: People) -> SceneView | None:
    """A scene for everybody: without what it asks the creator to confirm, and without the notes on its making or on why there is
    none, which are in a model's words."""
    if drawn is None or drawn.scene is None:
        return None
    s, mark = drawn.scene, people.scenes.get(drawn.key)
    return SceneView(scene=Scene(name=s.name, pitch=s.pitch, layout=s.layout, code=s.code, before=s.before, now=s.now, confirm=[]),
                     rows=drawn.rows, key=drawn.key, stacks=drawn.stacks, by=mark.user if mark and mark.state == "used" else "",
                     tag=tag_of(drawn))
