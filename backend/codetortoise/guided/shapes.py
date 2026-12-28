"""The guided read as data to draw (spec 2026-12-24-guided-read §5.1, §5.3): what `view.py` makes of a stored read, for the web
page and the report.

Texts are plain, with code between backticks. They are data, written by an author, a model or a compiler: whoever draws them
shows them as text, never as markup. They are raw, since the columns of marks are counted in the raw text (R14): whoever draws them
also spells out the characters nobody could see or that reorder a line, as "‹U+202E›": `HIDDEN` lists them.

No id of the read is among the texts, and keys of checks stand in fields of their own (`check`, `checks`). A number `n` of a
batch is its place in the list, from 1; a number `n` of an effect joins it to the places it reaches."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from codetortoise.guided.model import Kind, Passes, Verdict
from codetortoise.guided.parts import Side
from codetortoise.scenes import check
from codetortoise.scenes.model import Scene
from codetortoise.sequence import ClLines

NO_PLACE = "A place not shown"
# control characters but tab and line feed, those that reorder a line as it is read, invisible ones, and halves of a character
HIDDEN = "[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ud800-\udfff]"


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
    folds: list[Fold] = Field(default_factory=list)        # long comments
    missing: str = ""                 # its expression in words, where that isn't found in `rows`
    # of a connection, which a model explained; one of a place without a verdict isn't drawn open (R20):
    at: str = ""                      # what an address calls it: "place-1"
    verdict: Verdict | None = None
    text: str = ""
    cut: bool = False                 # the end of the text was left out: it couldn't be confirmed
    effect: Effect | None = None      # what reaches it; None: the read doesn't describe that
    checks: list[str] = Field(default_factory=list)        # without any, one that may do harm has a key of its own


class PlaceSet(BaseModel):
    """Places that meet the same effects."""
    meets: list[Effect] = Field(default_factory=list)      # the first few; none: not known, or told at each place
    meets_more: int = 0
    ruled_out: list[Effect] = Field(default_factory=list)  # what their own arguments rule out
    ruled_out_more: int = 0
    places: list[PlaceRow]
    shown: int                        # how many are seen at once; the rest fold
    folded: str = ""                  # what that fold says; "": "3 more like this"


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
    asked_in: list[int] = Field(default_factory=list)      # the batches above that ask the rest; none in the report


class DisputeRow(BaseModel):
    """The author's words that the code contradicts, as a question to them. It stays open until it was asked and all of that is
    resolved, as a question without checks does."""
    at: str                           # what an address calls it: "dispute-1"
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
    at: str = ""                      # what an address calls it, on this page, as "also-2"; "": it is no row of its own
    check: str                        # its key
    text: str
    path: str
    line: int | None


class AlsoRows(BaseModel):
    """The open checks of one kind that no connection or question holds."""
    label: str
    rows: list[CheckRow]
    shown: int                        # how many are seen at once; 0: the line below stands for all of them
    at: str = ""                      # what an address calls the line below: "also-group-1"
    text: str = ""                    # what they all say, in one line (R35); "": few, or not alike, which no fold says they are


class About(BaseModel):
    name: str
    path: str


class Cite(BaseModel):
    path: str
    side: Side
    line: int


class TopicRow(BaseModel):
    """The issue, or the solution."""
    title: str
    what: str
    hit: str


class QuestionRow(BaseModel):
    """What a point asks the creator."""
    at: str                           # what an address calls it: "question-1"
    text: str
    checks: list[str]                 # none: it rests on no check, and can't be settled
    about: list[About]                # the functions its checks are at
    cites: Cite | None = None         # the line it is about (R39): where a comment on it goes


class UnknownRow(BaseModel):
    at: str                           # what an address calls it: "unknown-1"
    text: str
    checks: list[str]                 # those it stands for; code words these, a model the others


class Untested(BaseModel):
    """The changed functions that no test calls directly."""
    at: str = "untested-1"            # what an address calls it; a chapter has one at most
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


class Risk(BaseModel):
    """What is most worth knowing of a batch (R19): its first side effect, else how many questions it leaves."""
    kind: Literal["side_effect", "question"]
    text: str                         # a side effect's by a model: its first sentence, the place has the rest
    at: str                           # where that stands in the chapter: a place's or a question's `at`
    more: int = 0                     # side effects past the first


class BatchRow(BaseModel):
    n: int
    key: str                          # its chapter's
    title: str
    ai: bool                          # a model gave the title
    changelists: list[ClRow]
    files: list[str]
    reach: str
    why: str                          # "": nobody looked, the review's owner told it, or ReadView.why says it for all
    risk: Risk | None = None
    disputed: str = ""                # where its first contradicted message stands ("dispute-1"), whatever `risk` says; "": none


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
    first: str                        # what the first topic is called: "The issue", or "The need"
    issue: TopicRow | None
    solution: TopicRow | None
    lost: list[Literal["issue", "solution"]]               # those with something left out: it couldn't be confirmed
    left_out: list[str]               # what the text was written without, each said once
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
    none_because: str = ""            # why a model drew none; "" without a scene: the page shows nothing about scenes there


class OpenRow(BaseModel):
    """A row of the page that stays open until its checks are marked, or, without any, until what was asked on it is resolved.
    A contradicted message is a "question" too."""
    n: int                            # its batch; 0: a row of `unjudged`; -1, -2…: of `unlisted` chapters, without an address
    at: str
    kind: Literal["place", "unjudged", "question", "also", "other"]     # "place": a side effect or an unclear one
    verdict: Verdict | None = None    # of a place
    asks: str = ""                    # what is asked of a contradicted message, for in front of `text`, which says why
    text: str
    path: str = ""
    line: int | None = None
    checks: list[str]


class UnjudgedRow(BaseModel):
    """A high or medium finding no model has judged, which no chapter holds: the end of the page lists it."""
    at: str                           # what an address calls it: "unjudged-1"
    finding: str                      # its id, for the way to it in Explore
    text: str
    path: str
    line: int | None
    checks: list[str]                 # none: it has no check, and is settled in Explore, by its state
    state: Literal["open", "ack", "dismissed"]


class FnAt(BaseModel):
    """The lines of a function in one version of a file."""
    name: str
    side: Side
    first: int
    last: int


class FileAt(BaseModel):
    """Where a file named in the read is, for the comments on its lines."""
    depot: str
    cls: list[int] = Field(default_factory=list)           # the changelists that change it; none: the review leaves it alone
    maps: dict[int, ClLines] = Field(default_factory=dict)  # with several of them, where the lines of each one's own diff are
    functions: list[FnAt] = Field(default_factory=list)    # of a file the review changes: those the analysis knows


class ReadView(BaseModel):
    headline: str
    count: str                        # "Five changelists, in four batches"
    why: str = ""                     # under it: that no batch has a reason; "" when one has, or that isn't known
    systems: list[SystemRow]
    passes: list[Passes]
    batches: list[BatchRow]
    chapters: list[ChapterView]       # one for each batch, in their order
    stray: list[FileRow]              # changed lines of no batch
    unlisted: list[ChapterView]       # chapters of batches that aren't listed
    unjudged: list[UnjudgedRow] = Field(default_factory=list)       # filled in by the route (settling.py), as `files` is
    checklist: list[OpenRow]          # what the end of the page and the summary for Swarm go by (R24), in their order
    notes: list[str]                  # what went wrong on the way, without a server's or a model's own words
    files: dict[str, FileAt] = Field(default_factory=dict)  # by the path used above; filled in by the route (settling.py)
