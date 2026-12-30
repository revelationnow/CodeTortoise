"""The guided read's stored shapes (spec 2026-12-24-guided-read §5). The parts of a change are in `parts.py`."""
from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, Field

from codetortoise.guided.parts import Run
from codetortoise.guided.places import Cause, Place

Verdict = Literal["copes", "ignores", "side_effect", "unclear"]
SHORT = 22                            # characters of a batch's short name


class BatchCl(BaseModel):
    """A changelist of a batch."""
    cl: int
    part: bool = False                # it also has changed lines in another batch: "CL 104, part"
    author_text: str = ""             # its description, the author's own words


class Batch(BaseModel):
    """Changes that serve one purpose, read together (§5.2)."""
    id: str                           # "B1", in reading order
    title: str
    short: str = ""                   # its name on a tab, at most SHORT characters; no two of a read are the same
    parts: list[str]
    cls: list[BatchCl] = Field(default_factory=list)       # those that are known
    files: list[str] = Field(default_factory=list)         # workspace-relative
    reach: int = 0                    # how many functions the change leaves alone it reaches; MOST_REACHED: that or more
    other: bool = False               # "Other changes": what no other batch holds


# ------------------------------------------------------------------ why the change exists (§5.6)
Kind = Literal["trigger", "noticed", "origin", "problem"]  # "origin": what made the old code wrong, not what made anybody act


class Reason(BaseModel):
    """One thing that made somebody want a change, with the words it rests on: code has found them in their source."""
    cl: int                           # whose description or lines these are
    kind: Kind
    text: str                         # "": the passage doesn't say quite what the text did, so it speaks for itself
    quote: str                        # the whole sentence, or comment, exact but on one line
    source: Literal["creator", "description", "code"]      # "creator": the answer to what they were asked
    parts: list[str]                  # the changelist's parts it is about
    names_who: bool = False           # its passage says who noticed, reported or asked for it, or nobody could rule that out
    by: str = ""                      # the person who gave it, word for word; "": the changelist's description or lines
    about: str = ""                   # what a creator answered on these words of the message, which the code contradicts. It is no
                                      # reason for the change, whatever `kind` says


class Ask(BaseModel):
    """What the creator would be asked."""
    text: str
    about: Kind


ASKED = "What made you change this?"   # asked by code, where nothing says what triggered a change and no model asks
KIND_TOLD = {"trigger": "What triggered it", "noticed": "Who noticed", "origin": "How it came about",
             "problem": "What went wrong before"}          # to a reader, in this order


class ClReasons(BaseModel):
    """What was found on one changelist. One that nobody could look at has none of these: its silence says nothing."""
    cl: int
    reasons: list[Reason] = Field(default_factory=list)
    questions: list[Ask] = Field(default_factory=list)
    parts: list[str] = Field(default_factory=list)         # all of its parts
    plain: bool = False               # it explains itself, such as a typo
    unsure: bool = False              # its description may hold a reason that couldn't be read, or wasn't confirmed
    told_by_owner: bool = False       # what triggered it stands in the text of the review's owner, and only there

    def given(self) -> bool:
        """Whether its creator or its description says why, of any of its parts."""
        return any(r.source != "code" and r.kind != "noticed" for r in self.reasons)

    def found(self) -> str:
        """What was found, in a line."""
        def kinds(source: str) -> str:
            about: dict[str, set[str]] = {}
            for r in self.reasons:
                if r.source == source:
                    about.setdefault(r.kind, set()).update(r.parts)
            return ", ".join(told[0].lower() + told[1:] + " (for part of the change)" * (not about[k] >= set(self.parts))
                             for k, told in KIND_TOLD.items() if k in about)
        said = [f"{where}: {told}" for source, where in (("creator", "told by its creator"), ("description", "in its description"),
                                                          ("code", "inferred from the code"))
                if (told := kinds(source))]
        if self.unsure and not said:
            return "the description may give a reason, but it couldn't be confirmed"
        if self.told_by_owner and not said:
            return "told in the text of the review's owner"
        return "; ".join(said) or ("no reason found, but it explains itself" if self.plain else "no reason found")


# ------------------------------------------------------------------ a chapter (§5.3)
ChapterKind = Literal["fix", "new", "changed", "cleanup"]
PointKind = Literal["fix", "check", "reason", "note"]


class Topic(BaseModel):
    """What a reviewer is told: the issue, or the solution (spec 2026-12-27-issue-then-solution §4)."""
    title: str                        # at most 60 characters
    what: str                         # this and `hit`: at most 2 sentences and 220 characters each
    hit: str = ""                     # whom it hurt, or what is different for them now; "": the code doesn't show it
    cites: list[str] = Field(default_factory=list)         # C, H, E, L, A, K, D or R ids of the chapter's facts
    by: str = ""                      # the creator who wrote it by hand; "": a model did


class Point(BaseModel):
    """Something the review's creator should look at. A reviewer never sees one."""
    key: str                          # `point_key`
    kind: PointKind                   # "reason": made by code; the others a model wrote
    title: str
    what: str
    hit: str = ""                     # whom it hurts
    ask: str = ""                     # one question to the creator; "": there is nothing to decide
    cites: list[str] = Field(default_factory=list)
    checks: list[str] = Field(default_factory=list)        # keys of the open checks it rests on
    places: list[str] = Field(default_factory=list)        # L ids: the places where it does harm
    cl: int | None = None             # of a reason: whose description it is about
    known: list[str] = Field(default_factory=list)         # what code knows of the lines it rests on, in sentences: `known_of`


class TakenOut(BaseModel):
    """A text that a second look found wrong, and what it says the code does instead: for the review's creator alone, and
    unconfirmed, since a model says so. A reviewer never sees one."""
    of: Literal["batch", "issue", "solution", "point", "question", "dispute", "to_check", "unknown"]
                                      # where it stood; "batch": its name; "question": what a point asks, though the point is right
    text: str                         # as it stood there
    why: str = ""                     # at most 2 sentences and 220 characters; "": it said nothing that can be shown
    instead: str = ""                 # the sentence that stands there now; "": none does


class Touch(BaseModel):
    """What reviewers read about something that a point tells: for the review's creator alone, who sees it at the point."""
    text: str                         # a sentence of the issue or the solution, or a title, as it stood when that was found
    point: str                        # the point's key


class Said(BaseModel):
    """One to three sentences, with the ids of the facts they rest on."""
    text: str
    cites: list[str] = Field(default_factory=list)         # C, H, E, L, A, K or D ids of the chapter's facts
    checks: list[str] = Field(default_factory=list)        # under "Not known": keys of the checks this stands for


class Connection(BaseModel):
    """What one cause does at one place."""
    cause: str                        # "E2"
    place: str                        # "L3"
    verdict: Verdict
    text: str
    checks: list[str] = Field(default_factory=list)        # keys of the open checks it explains
    cites: list[str] = Field(default_factory=list)         # further facts it rests on
    cut: bool = False                 # the end of its text was left out: it couldn't be confirmed


class Dispute(BaseModel):
    """Something the author says of the code that the code shown contradicts. It is asked of the author, not judged."""
    quote: str                        # the author's own words, on one line
    text: str                         # what the code shows
    cites: list[str] = Field(default_factory=list)

    def asks(self) -> str:
        return f"The change's message says “{self.quote}”. {self.text} {STILL_RIGHT}"


STILL_RIGHT = "Is the message still right?"


class Also(BaseModel):
    """An open check that no connection or point names. Of one in `Chapter.untested`, `text` is the function."""
    check: str                        # its key
    kind: str
    text: str
    path: str
    line: int | None
    label: str = ""                   # "Not judged": a finding no model has judged


class More(BaseModel):
    """The places not opened, of one shape."""
    places: list[str]
    differs: bool                     # no open connection has this shape


class Snippet(BaseModel):
    """Consecutive lines of one side of a file."""
    id: str                           # "C1" for the batch's own code; a place's id for the lines round it; "H1" for
                                      # code behind the change, where several snippets of one function share it
    path: str
    side: Literal["before", "after"]
    first: int
    rows: list[str]
    cls: list[int | None]             # per row: the changelist that wrote or removed it; None: unchanged, or not known
    changed: list[int] = Field(default_factory=list)       # line numbers this batch changes
    others: list[int] = Field(default_factory=list)        # line numbers another batch changes
    label: str = ""                   # the changed functions in it


class First(BaseModel):
    """The texts that a chapter was made with."""
    issue: Topic | None = None
    solution: Topic | None = None
    lost: list[Literal["issue", "solution"]] = Field(default_factory=list)


class Chapter(BaseModel):
    """One batch explained. The model wrote the texts and picked the ids; everything else is cut and counted by code."""
    batch: str
    why: list[Reason] = Field(default_factory=list)        # §5.6, by code: those of its changelists' parts in the batch
    disputes: list[Dispute] = Field(default_factory=list)  # shown near `why`
    kind: ChapterKind = "changed"
    issue: Topic | None = None        # told of the old code; None: a clean-up without one, or it couldn't be told
    solution: Topic | None = None
    points: list[Point] = Field(default_factory=list)      # the model's, most harmful first, then code's on missing reasons
    connections: list[Connection] = Field(default_factory=list)
    more: list[More] = Field(default_factory=list)         # every other place, those unlike the connections first
    also: list[Also] = Field(default_factory=list)
    to_check: list[Said] = Field(default_factory=list)     # "Worth checking": where to look for what the model wasn't shown
    unknown: list[Said] = Field(default_factory=list)      # "Not known": what the changelists' descriptions leave unsaid
    answered: list[Point] = Field(default_factory=list)    # what its creator was asked and has answered, for "Take it back"
    untested: list[Also] = Field(default_factory=list)     # the changed functions that no test calls directly
    rewritten: list[str] = Field(default_factory=list)
    left_out: list[str] = Field(default_factory=list)      # what the model wasn't shown: "12 more callers of `uart_send`"
    causes: list[Cause] = Field(default_factory=list)
    places: list[Place] = Field(default_factory=list)
    snippets: list[Snippet] = Field(default_factory=list)  # the batch's code, then the lines round each place
    behind: list[Snippet] = Field(default_factory=list)    # code the batch leaves alone (H), as far as a text cites it
    dropped: list[str] = Field(default_factory=list)       # what failed its check, and why
    lost: list[Literal["issue", "solution"]] = Field(default_factory=list)   # those not told whole: some of it isn't confirmed
    taken_out: list[TakenOut] = Field(default_factory=list)          # what a second look found wrong; only for the creator
    touches: list[Touch] = Field(default_factory=list)     # so too: what reviewers read of a point. One whose text or point is gone
                                      # says nothing
    looked: str | None = None         # the text a second look judged, by `keeping.mark_of`; "": it wasn't had; None: not known
    knew: bool | None = None          # whether its issue may rest on a creator's answer on why it was made; None: not known
    knew_again: bool | None = None    # the same of the issue that stands, once its creator had it written again
    rests: list[str] | None = None    # the answers of creators, of any kind, that its issue may rest on (`gaps.told_with`); None:
    rests_again: list[str] | None = None                    # not known. The second as `knew_again`
    source: Literal["model", "none"] = "model"             # "none": "This batch has no explanation"
    first: First | None = None        # where its creator had a text written again: what the marks on the chapter still go by

    def reason(self, main: int | None = None, quoted: Callable[[Reason], str] = lambda r: r.quote) -> str:
        """Why the change was made, in a line; "" when nobody says. A person's words go before those read from the code. `main`:
        the changelist whose change this mostly is. Its reason goes before any other's, whose changelist is then named. `quoted`:
        how the words of a reason without a text are shown."""
        for of, some in (("", [r for r in self.why if main in (None, r.cl)]), (" (CL {})", self.why)):
            for source, name in (("creator", "Why"), ("description", "Why"), ("code", "Why, inferred from the code")):
                mine = _by_kind(some, source)
                if mine:
                    best = next((r for r in mine if r.text), mine[0])
                    return f"{name}{of.format(best.cl)}: " + (best.text or f"“{quoted(best)}”")
        return ""

    def told(self, main: int | None = None) -> Reason | None:
        """The reason that a description gives, that of the changelist `main` before any other's; None: none does."""
        mine = _by_kind([r for r in self.why if r.cl == main], "description")
        return next(iter(mine or _by_kind(self.why, "description")), None)

    def answers(self, main: int | None = None) -> list[Reason]:
        """All that creators answered, that on the changelist `main` first, and of each why it was made first, in the order
        of `KIND_TOLD`."""
        return sorted((r for r in self.why if r.source == "creator"), key=lambda r: (
            r.cl != main, r.cl, r.about, [*KIND_TOLD].index(r.kind)))


def _by_kind(reasons: list[Reason], source: str) -> list[Reason]:
    """Those of one source that say why, what triggered the change first."""
    return [r for kind in ("trigger", "problem", "origin") for r in reasons
            if (r.source, r.kind) == (source, kind) and not r.about]


def point_key(chapter: Chapter, p: Point) -> str:
    """What a point is known by in the chapter, and in a read made anew: the code it rests on, and not its kind or a model's
    wording. A missing reason goes by its changelist and by what is asked, as code words that at the end of `title`, and a
    contradicted message by the author's words in `ask`. Of two alike the second ends in "-2": by their checks, then by where the
    code is, since a model gives them in any order."""
    def rests(q: Point) -> list[tuple]:
        if q.kind == "reason":
            return [("reason", str(q.cl), q.ask if q.cites else q.title.partition(": ")[2])]
        return sorted({(path, side, text) for path, side, text, _ in _cited(chapter, q)})
    mine = rests(p)
    every = chapter.points if any(q is p for q in chapter.points) else [*chapter.points, p]
    alike = [q for q in every if q is p or rests(q) == mine]
    order = sorted(alike, key=lambda q: (sorted(q.checks), sorted((path, line) for path, _, _, line in _cited(chapter, q))))
    n = next(i for i, q in enumerate(order, 1) if q is p)
    return "point-" + hashlib.sha256(repr(mine).encode("utf-8", "replace")).hexdigest()[:20] + (f"-{n}" if n > 1 else "")


def _cited(chapter: Chapter, p: Point) -> list[tuple[str, str, str, int]]:
    """The code a point rests on: path, side, text and line of each."""
    cited, places = {*p.cites, *p.places}, {q.id for q in chapter.places}
    return [*((s.path, s.side, "\n".join(s.rows), s.first) for s in (*chapter.snippets, *chapter.behind)
              if s.id in cited - places),
            *((x.at.path, "", x.at.text, x.at.line) for x in (*chapter.causes, *chapter.places) if x.id in cited)]


# ------------------------------------------------------------------ the whole read (§5.1)
class System(BaseModel):
    """A component of the code, as the opening's picture shows it."""
    name: str
    does: str
    batches: list[str] = Field(default_factory=list)       # those that change its files, by code


class Passes(BaseModel):
    """What passes from one system of the picture to another."""
    src: str
    dst: str
    text: str


class GuidedRead(BaseModel):
    """A review explained: the opening, then a chapter for each batch, both in reading order."""
    version: int
    model: str                        # the model asked first; `notes` say where another answered
    headline: str
    systems: list[System] = Field(default_factory=list)
    passes: list[Passes] = Field(default_factory=list)
    reasons: list[ClReasons] = Field(default_factory=list)          # of each changelist that was looked at, in their order
    found: list[ClReasons] = Field(default_factory=list)   # the same without what creators answered
    batches: list[Batch]
    chapters: list[Chapter]
    runs: list[Run]                   # every changed line, with the part that holds it
    notes: list[str] = Field(default_factory=list)         # what went wrong on the way
    lacks: list[str] = Field(default_factory=list)         # what couldn't be written: ids of batches, and words of `keeping.py`
    cause: str = ""                   # why, in plain words
    calls: int = 0                    # spent on this read; an answer kept from an earlier one costs nothing
    tokens: tuple[int, int] = (0, 0)  # sent and got

    def mostly(self, b: Batch) -> int | None:
        """The changelist that wrote or removed most of a batch's changed lines; of equals the first it lists."""
        wrote: Counter[int | None] = Counter()
        for r in self.runs:
            if r.part in b.parts:
                wrote[r.cl] += r.last - r.first + 1
        return max((c.cl for c in b.cls), key=lambda cl: wrote[cl], default=None)
