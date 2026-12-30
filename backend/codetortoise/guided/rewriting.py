"""What the creator of a review does with the two texts of a batch, its issue and its solution (spec
2026-12-27-issue-then-solution §5): "Edit the text…", "Write it again…", "Show it" and Undo. All of it is for the creator alone.
What others get of it is the text that stands, and who wrote it by hand.

That one is always in the review's read (`blobs.BLOB`), so whoever shows or counts texts needs to know nothing of this. A row
(`Store.text_marks`) keeps the versions before it, which Undo brings back, and what was asked for: a new text changes nothing by
itself, and waits until "Show it" puts it in place for everybody at once.

In a read made anew a row goes with its batch, which its changed lines tell (`Placer.home`). It holds while all of these are the
same, and the reasons that creators gave for the batch too; else it ends, and says so. A text that its creator wrote by hand is
never replaced unseen: after a new reason it stands, and what the AI wrote since waits; when the code was changed it goes, for it
may be false now, and is kept until they put it back or write another. These rows aren't those of the animations
(`marking.py`): a drawing holds while the lines that it shows do, and is known by a key that they make."""
from __future__ import annotations

import functools
import hashlib
import logging
import secrets
from collections.abc import Callable, Collection, Iterable, Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from codetortoise.cparse import norm_ws
from codetortoise.guided.answers import on_messages, with_answers
from codetortoise.guided.blobs import BLOB
from codetortoise.guided.build import ReadFailed, _limit, gathered
from codetortoise.guided.facts import ChapterFacts
from codetortoise.guided.gaps import _as_made, _knew, on_taken_back, rests_by_hand, told_with
from codetortoise.guided.keeping import TEXTS, as_told
from codetortoise.guided.making import shown
from codetortoise.guided.marking import BUSY, DOWN, CantDo, NoScene, Placer, _changed_texts, calls_kept
from codetortoise.guided.model import Batch, Chapter, First, GuidedRead, Reason, Snippet, Topic, Touch
from codetortoise.guided.places import Cause, Place
from codetortoise.guided.scenes import NO_CALLS, lines_of
from codetortoise.guided.settling import kept_in
from codetortoise.guided.slides import text_tag
from codetortoise.llm.chapter_answer import said_in
from codetortoise.llm.client import REFUSED, UNUSABLE
from codetortoise.llm.ledger import REWRITE_CALLS as CALLS
from codetortoise.llm.replies import Asker
from codetortoise.llm.rewrite import PURPOSE, TopicName, WhyNot, write_again
from codetortoise.pipeline import JobRunner
from codetortoise.services import Services
from codetortoise.store import Rows, Store

log = logging.getLogger(__name__)
Do = Literal["show", "undo", "mine"]
TOPICS: tuple[TopicName, ...] = ("issue", "solution")
MOST_TITLE, MOST_TEXT = 60, 440       # characters of what a creator writes by hand: as many as a model's title, and its two parts
JOB = "text"                          # the kind of its jobs, which only the creator is told of

WRITING = "It is being written. Wait until that is done."
OTHER = "This text has changed meanwhile. Look at it again."
OFF = "No texts are written here now."
NO_READ = "There is no explanation at the moment. The new text waits for the next one."
NO_EDIT = "There is no explanation at the moment. Save your text when the next one is there."
NONE_NEW = "There is no new text any more."
NONE_MINE = "There is no text of yours to put back any more."
ENDED = "The server was started again before the text was written. Ask for it once more."
BROKE = "Something went wrong while it was written; the server's log says what."
RERUN = "The review is being run again, so nothing was written."
LOST = "The batch that it was asked for is gone."
UNTRUE = "The code shown says otherwise, so this text stays."
UNKNOWN = "Nothing shown here says that. If you know it, give it as a reason under Your points."
PROBLEM = "That is about a problem in the new code, which reviewers aren't told of here. So this text stays."
WRONG = "The new text was not right when it was checked, so this text stays."
SAME = "The AI wrote the same again."
WHY: dict[WhyNot, str] = {"untrue": UNTRUE, "unknown": UNKNOWN, "problem": PROBLEM, "wrong": WRONG, "none": UNUSABLE, "same": SAME}
# what each says at the start of a sentence, where there is no more room; "": it is read whole
SHORT = dict.fromkeys(REFUSED.values(), "") | {
         ENDED: "The server was started again", BROKE: "Something went wrong", RERUN: "The review is being run again",
         LOST: "Its batch is gone", UNTRUE: "The code shown says otherwise", UNKNOWN: "",
         PROBLEM: "That is about a problem in the new code", WRONG: "The new text was wrong", SAME: "The AI wrote the same again",
         DOWN: "The AI can't be reached", UNUSABLE: "The AI gave no usable answer", NO_CALLS: "No AI calls are left for this"}
REPLACED = "The code was changed, so your text was replaced."
CODE_CHANGED, REASON_GIVEN = "The code was changed, so ", "You gave a reason, so this batch was explained anew, and "


NOTHING = Topic(title="", what="")    # of a batch that had no such text before its creator put theirs there


class Version(BaseModel):
    """One wording of a text, with what its chapter has for its sake."""
    topic: Topic
    behind: list[Snippet] = Field(default_factory=list)    # the code behind the change that it cites
    lost: bool = False                # as `Chapter.lost`
    facts: dict[str, str] = Field(default_factory=dict)    # what each id in its `cites` names, by which that is found again
    at: str = ""                      # when it was put in place; "": with the read
    wish: str = ""                    # what it was written for
    knew: bool | None = None          # whether a creator's answer on why it was made was among its reasons; None: not known
    rests: list[str] | None = None    # as `Chapter.rests`
    touches: list[Touch] = Field(default_factory=list)     # as `Chapter.touches`, of its sentences


class Rewrite(BaseModel):
    """What was done with one text of a batch."""
    batch: str                        # in the read that stands, or stood last
    topic: TopicName
    own: list[str]                    # the batch's changed lines, by which it is found again (`scenes.lines_of`)
    whole: str                        # of all of them: another one says that some line was changed
    files: list[str]                  # the batch's, where none of its lines is left
    reasons: str                      # of what creators gave as reasons for it
    versions: list[Version] = Field(default_factory=list)  # the last stands; with one alone, or none, nothing was put in place
    state: Literal["", "writing", "ready", "failed"] = ""  # of what was asked for last
    job: str = ""
    wish: str = ""
    new: Version | None = None        # what waits for "Show it"
    why: str = ""                     # why there is none
    gone: str = ""                    # what became of a rewrite that ended with the read before this one
    mine: list[Version] = Field(default_factory=list)      # what its creator wrote by hand and a change of the code replaced; the
                                      # last is offered

    @property
    def key(self) -> str:
        return f"{self.batch}:{self.topic}"

    @property
    def rewritten(self) -> bool:
        return len(self.versions) > 1

    @property
    def by_hand(self) -> bool:
        """Whether what stands is what its creator wrote by hand."""
        return self.rewritten and self.versions[-1].topic.by != ""

    @property
    def says(self) -> bool:
        """Whether there is anything to keep."""
        return bool(self.rewritten or self.state or self.gone or self.mine)


def _hash(*what: Any) -> str:
    return hashlib.sha256(repr(what).encode("utf-8", "replace")).hexdigest()[:16]


def _read(raw: Rows) -> dict[str, Rewrite]:
    """The stored rows. One that this code can't read is none."""
    out = {}
    for key, r in raw.items():
        try:
            out[key] = Rewrite.model_validate(r)
        except ValueError as e:
            log.warning("what was done with the text %s can't be read: %s", key, e)
    return out


def _rows(some: Mapping[str, Rewrite]) -> Rows:
    return {r.key: r.model_dump(mode="json") for r in some.values() if r.says}


# ------------------------------------------------------------------ a batch, and a text of it
def own_lines(read: GuidedRead, b: Batch, texts: Mapping[str, tuple[list[str], list[str]]]) -> tuple[list[str], str]:
    """The changed lines of a batch, as `Rewrite.own` and `Rewrite.whole`."""
    every = sorted((r.path, r.side, norm_ws(x)) for r in read.runs if r.part in b.parts and r.path in texts
                   for x in texts[r.path][r.side == "after"][r.first - 1:r.last] if x.strip())
    return lines_of(read, b, texts), _hash(every)


def _reasons(ch: Chapter) -> str:
    return _hash(sorted((r.cl, r.about, r.kind, r.text, r.quote) for r in ch.why if r.source == "creator"))


def _named(f: ChapterFacts) -> dict[str, str]:
    """What the ids of a batch's facts name, without the numbers of lines. Of two alike the second is known by that."""
    return _names(f.code, f.behind, f.causes, f.places, f.why, f.batch, ((a.id, ("known", a.kind, a.text)) for a in f.covered))


def _named_in(ch: Chapter, b: Batch) -> dict[str, str]:
    """The same of a stored chapter, which has all that its texts cite but the tests, whose ids lead to no line."""
    places = {p.id for p in ch.places}
    return _names([s for s in ch.snippets if s.id not in places], ch.behind, ch.causes, ch.places, ch.why, b)


def _names(code: Iterable[Snippet], behind: Iterable[Snippet], causes: Iterable[Cause], places: Iterable[Place],
           why: Iterable[Reason], b: Batch, known: Iterable[tuple[str, tuple]] = ()) -> dict[str, str]:
    all_ = [*((s.id, ("code", s.path, s.side, s.label, *map(norm_ws, s.rows))) for s in code),
            *((s.id, ("behind", s.path, s.label, *map(norm_ws, s.rows))) for s in behind),
            *((c.id, ("effect", c.kind, c.at.path, norm_ws(c.at.text), c.when)) for c in causes),
            *((p.id, ("place", p.kind, p.at.path, p.label, norm_ws(p.at.text))) for p in places),
            *known,
            *((f"R{i}", ("reason", r.cl, r.quote)) for i, r in enumerate(why, 1)),
            *((f"D{i}", ("description", c.cl)) for i, c in enumerate(b.cls, 1))]
    out: dict[str, str] = {}
    seen: dict[str, int] = {}
    for i, what in all_:
        if i not in out:                                   # several pieces of code behind the change can share an id
            n = seen[_hash(what)] = seen.get(_hash(what), 0) + 1
            out[i] = _hash(what, n)
    return out


def _version(topic: Topic, lost: bool, behind: Iterable[Snippet], names: dict[str, str], at: str = "", wish: str = "") -> Version:
    """`behind`: the code behind the change, by these ids; `names`: from `_named`."""
    cited = {*topic.cites}
    return Version(topic=topic, lost=lost, at=at, wish=wish, behind=[s for s in behind if s.id in cited],
                   facts={i: names[i] for i in topic.cites if i in names})


def _standing(ch: Chapter, topic: TopicName, behind: Iterable[Snippet], names: dict[str, str]) -> Version:
    """The text that stands in a chapter, with what that has for its sake, for Undo to bring back."""
    t = getattr(ch, topic) or NOTHING
    return _version(t, topic in ch.lost, behind, names).model_copy(update={"touches": _touching(ch, t), **(
        {"knew": _knew(ch), "rests": ch.rests if _as_made(ch) else ch.rests_again} if topic == "issue" else {})})


def _touching(ch: Chapter, t: Topic) -> list[Touch]:
    """What is noted at points of the sentences that this text has, word for word."""
    says = {*said_in(t)}
    return [x for x in ch.touches if x.text in says]


def _words(t: Topic) -> tuple[str, str, str]:
    """What it says, without who wrote it, as an edit is stored."""
    return " ".join(t.title.split()), *in_two(f"{t.what}\n{t.hit}")


def in_two(text: str) -> tuple[str, str]:
    """A text as a page's field has it, in the two parts that it is stored in and shown as: its first paragraph, and the rest."""
    what, *more = [" ".join(p.split()) for p in text.splitlines() if p.strip()] or [""]
    return what, " ".join(more)


def _moved(v: Version, f: ChapterFacts, names: dict[str, str]) -> Version:
    """A version with the ids and the code that its facts have in these. One that isn't there any more is cited no longer."""
    by = {name: i for i, name in names.items()}
    cites = [by[name] for i in v.topic.cites if (name := v.facts.get(i)) in by]
    return _version(v.topic.model_copy(update={"cites": cites}), v.lost, f.behind, names, v.at, v.wish).model_copy(
        update={"knew": v.knew, "rests": v.rests, "touches": v.touches})


def _stands(read: GuidedRead, batch: str, topic: TopicName) -> tuple[Chapter, Topic] | None:
    """The chapter with this text, when it has one: a model wrote it, or its creator in the place of that."""
    ch = next((c for c in read.chapters if c.batch == batch), None)
    return (ch, t) if ch is not None and (t := getattr(ch, topic)) is not None and (ch.source != "none" or t.by) else None


def _put(read: GuidedRead, batch: str, topic: TopicName, v: Version) -> GuidedRead:
    """The read with this version in place."""
    def of(ch: Chapter) -> Chapter:
        if ch.batch != batch:
            return ch
        new = ch.model_copy(update={topic: v.topic if v.topic.title else None,
                                    "lost": [x for x in ch.lost if x != topic] + [topic] * v.lost})
        some = (new.issue, new.solution, *new.points, *new.connections, *new.disputes, *new.to_check, *new.unknown)
        cited = {i for p in some if p is not None for i in p.cites}
        behind = {(s.id, s.path, s.side, s.first): s for s in (*ch.behind, *v.behind) if s.id in cited}
        was = ch.first or First(issue=ch.issue, solution=ch.solution, lost=ch.lost)
        new.first = was if (was.issue, was.solution, was.lost) != (new.issue, new.solution, new.lost) else None
        if topic == "issue":
            new.knew_again, new.rests_again = v.knew, v.rests
        new.touches = [*ch.touches, *(t for t in v.touches if t not in ch.touches)]          # one whose text is gone says nothing
        new.behind = sorted(behind.values(), key=lambda s: (len(s.id), s.id))        # those of one id stay in their order
        return new
    return read.model_copy(update={"chapters": [of(ch) for ch in read.chapters]})


# ------------------------------------------------------------------ in a read made anew
def carrier(read: GuidedRead, facts: Mapping[str, ChapterFacts],
            stays: Collection[str] = ()) -> Callable[[Rows], tuple[GuidedRead, Rows]]:
    """What makes of the stored rows the new read, with the rewrites that still hold in the place of what was written for it, and
    the rows that are left. What it works out it keeps: whoever asks before they take the store's lock is answered at once under
    it. `stays`: the batches whose chapter wasn't written anew: whatever was given as a reason since, their rewrites hold. The
    read stands without this."""
    placer, by = Placer(facts), {b.id: b for b in read.batches}
    lines = functools.cache(lambda batch: own_lines(read, by[batch], facts[batch].texts))
    names = functools.cache(lambda batch: _named(facts[batch]))

    def carry(raw: Rows) -> tuple[GuidedRead, Rows]:
        try:
            return _carried(raw, read, facts, placer, lines, names, stays) if raw else (read, raw)
        except Exception:
            log.exception("what became of the rewritten texts couldn't be carried over")
            return read, raw
    return carry


def _carried(raw: Rows, read: GuidedRead, facts: Mapping[str, ChapterFacts], placer: Placer,
             lines: Callable[[str], tuple[list[str], str]], names: Callable[[str], dict[str, str]],
             stays: Collection[str]) -> tuple[GuidedRead, Rows]:
    out: dict[str, Rewrite] = {}
    held: set[str] = set()                                 # those of them whose code is the same
    chapters = {ch.batch: ch for ch in read.chapters}
    homes = [(r, placer.home(read, r.own) or _by_files(read, r)) for r in _read(raw).values()]
    for r, home in sorted(homes, key=lambda x: x[1] is None or x[0].whole != lines(x[1])[1]):          # those that hold go first
        words = [*r.mine, *([r.versions[-1]] if r.by_hand else [])]
        if home is None or (key := f"{home}:{r.topic}") in out:              # nothing of its batch is in the change any more, or
            if words and home is not None and key not in held:               # another holds there
                out[key].mine[:0] = [_moved(v, facts[home], names(home)) for v in words]
            elif words:                                    # no page shows them; they are there when the code is again
                away = Rewrite(batch=f"-{_hash(r.own, r.whole)}", topic=r.topic, own=r.own, whole=r.whole, files=r.files,
                               reasons=r.reasons, mine=words)
                out[away.key] = away
            continue
        own, whole = lines(home)
        same, ch = r.whole == whole, chapters[home]
        given = same and home not in stays and ch.source != "none" and _reasons(ch) != r.reasons
        if same:
            held.add(key)
        if not same or given and not r.by_hand:
            words = r.mine if same else words
            ended = "your rewritten text is gone." if r.rewritten else "the new text you asked for is gone." \
                if r.state in ("ready", "writing") else ""
            r = Rewrite(batch=home, topic=r.topic, own=own, whole=whole, files=_files(read, home),
                        reasons=_reasons(ch), gone=ended and (REASON_GIVEN if given else CODE_CHANGED) + ended,
                        mine=[_moved(v, facts[home], names(home)) for v in words],
                        wish=(r.wish or (r.versions[-1].wish if r.versions else "")) if ended and given else "")
        else:
            r.batch, r.own, r.gone = home, own, ""
            r.mine = [_moved(v, facts[home], names(home)) for v in r.mine]
            if given:                                      # their own words stand; what was written without the reason goes
                r.gone = f"{REASON_GIVEN}the new text you asked for is gone." * (r.state != "failed" and r.wish != "")
                r.state, r.why, r.new, r.reasons = "", "", None, _reasons(ch)
            if r.rewritten:
                r.versions = [_moved(v, facts[home], names(home)) for v in r.versions]
            else:                                          # what Undo brings back is what this read says
                stands = _stands(read, home, r.topic)
                r.versions = [_standing(ch, r.topic, facts[home].behind, names(home))] if stands else []
                if r.new and not r.wish and home not in stays:       # it waited beside an edit that was undone; a newer stands
                    r.state, r.new = "", None
            r.new = r.new and _moved(r.new, facts[home], names(home))
            if r.state == "failed":                        # said of the read that is gone
                r.state, r.why = "", ""
            if r.by_hand and home not in stays and ch.source != "none":
                _offer(r, ch, facts[home], names(home))
            if not r.state and not r.gone:
                r.wish = ""
            if r.rewritten and (ch.source != "none" or r.by_hand):
                read = _put(read, home, r.topic, r.versions[-1])
        out[r.key] = r
    return read, _rows(out)


def _offer(r: Rewrite, ch: Chapter, f: ChapterFacts, names: dict[str, str]) -> None:
    """What the AI wrote anew waits beside what the creator wrote by hand, unless they had it before them already, or have asked for
    another."""
    if (now := getattr(ch, r.topic)) is None or r.wish and r.state in ("writing", "ready"):
        return
    r.state, r.new = "", None
    if _words(now) not in [_words(v.topic) for v in r.versions]:
        r.state, r.new, r.gone, r.wish = "ready", _standing(ch, r.topic, f.behind, names), "", ""


def _files(read: GuidedRead, batch: str) -> list[str]:
    return next(b.files for b in read.batches if b.id == batch)


def _by_files(read: GuidedRead, r: Rewrite) -> str | None:
    """Where every line of a batch was changed: the batch that changes its files now, to tell its creator there."""
    return next((b.id for b in read.batches if {*b.files} & {*r.files}), None)


def but_texts(raw: Any) -> Any:
    """A stored read without what "Show it" and Undo change of it: by this it is known to be the same read."""
    return raw and {**raw, "chapters": [{k: v for k, v in ch.items() if k not in TEXTS}
                                        for ch in raw["chapters"]]}


# ------------------------------------------------------------------ what the creator does at once
class TextNow(BaseModel):
    """The text that stands."""
    title: str
    what: str
    hit: str
    by: str
    tag: str


class Meanwhile(Exception):
    """Another text stands there than the one that was corrected: `now`. Nothing was changed."""

    def __init__(self, t: Topic):
        super().__init__("This text was changed meanwhile, in another window.")
        self.now = TextNow(title=t.title, what=t.what, hit=t.hit, by=t.by, tag=text_tag(t))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def edit(store: Store, rid: int, user: str, batch: str, topic: TopicName, title: str, text: str, tag: str) -> None:
    """Puts what the creator wrote by hand in place, for everybody at once. `text`: as `in_two` takes it; `tag`: of the text that
    they corrected. The same words change nothing. Raises NoScene, CantDo or Meanwhile; nothing is changed then."""
    says, done = (" ".join(title.split()), *in_two(text)), False
    while not done:
        stamp, read = store.stamps(rid).get("read"), shown(store.get_blob(rid, BLOB))
        if read is None:
            raise CantDo(NO_EDIT)
        if (at := _stands(read, batch, topic)) is None:
            raise NoScene
        ch, was = at
        if says == _words(was):
            return
        if tag != text_tag(was):
            raise Meanwhile(was)
        b, given = next(b for b in read.batches if b.id == batch), store.reasons_given(rid)
        own, whole = own_lines(read, b, _changed_texts(store, rid, {r.path for r in read.runs}))
        told_ = next(c for c in with_answers(read, given)[0].chapters if c.batch == batch)
        names, new = _named_in(ch, b), Topic(title=says[0], what=says[1], hit=says[2], cites=was.cites, by=user)
        made = _version(new, False, ch.behind, names, _now()).model_copy(update={"touches": _touching(ch, new), **(
            {"knew": _knew(told_), "rests": rests_by_hand(told_, given)} if topic == "issue" else {})})

        def change(_: Any, rows: Rows, stamp: str | None = stamp, read: GuidedRead = read, ch: Chapter = ch, b: Batch = b,
                   made: Version = made, row: tuple = (own, whole, names)) -> tuple[GuidedRead, Rows] | None:
            nonlocal done
            if store.stamps(rid).get("read") != stamp:     # its batch may have another name in the read that came
                return None
            some, done = _read(rows), True
            r = some.get(f"{batch}:{topic}") or Rewrite(batch=batch, topic=topic, own=row[0], whole=row[1], files=b.files,
                                                        reasons=_reasons(ch))
            r.versions = [*(r.versions or [_standing(ch, topic, ch.behind, row[2])]), made]
            if r.state == "failed":                        # what is written, or waits, still comes, and is theirs to show
                r.state, r.why, r.wish = "", "", ""
            r.gone, r.mine = "", []
            return _put(read, batch, topic, made), _rows(some | {r.key: r})
        store.change_texts(rid, BLOB, change)


def act(store: Store, rid: int, batch: str, topic: TopicName, do: Do, tag: str, step: str | None = None, over: str = "") -> None:
    """Puts what was written since in place, or what they wrote by hand before the code was changed ("mine"), or takes back what was
    put there last. `tag`: of the text that they were offered, or that they looked at. `step`: what was done last, as `TextRow.step`
    told them. `over`: the tag of the text that they saw there; nothing takes the place of one that was written by hand without it.
    Raises NoScene or CantDo; nothing is changed then."""
    def change(raw: Any, rows: Rows) -> tuple[GuidedRead, Rows]:
        if (read := shown(raw)) is None:
            raise CantDo(NO_READ)
        at, ch = _stands(read, batch, topic), next((c for c in read.chapters if c.batch == batch), None)
        if ch is None or at is None and do != "mine":      # theirs may be all that there is, when the code was changed
            raise NoScene
        some = _read(rows)
        r = some.get(f"{batch}:{topic}")
        if r is not None and r.state == "writing":
            raise CantDo(WRITING)
        if do != "undo" and at is not None and at[1].by and over != text_tag(at[1]):
            raise CantDo(OTHER)
        if do == "mine":
            if r is None or not r.mine or tag != text_tag(r.mine[-1].topic):
                raise CantDo(NONE_MINE)
            if not r.versions:
                b = next(b for b in read.batches if b.id == batch)
                r.versions = [_standing(ch, topic, ch.behind, _named_in(ch, b))]
            r.versions.append(r.mine.pop().model_copy(update={"at": _now()}))
        elif do == "show":
            if r is None or r.new is None:
                raise CantDo(NONE_NEW)
            if tag != text_tag(r.new.topic):
                raise CantDo(OTHER)
            r.versions.append(r.new.model_copy(update={"at": _now(), "wish": r.wish}))
        else:
            if r is None or not r.rewritten:
                raise CantDo("There is nothing to take back.")
            if tag != text_tag(at[1]) or step != r.versions[-1].at:
                raise CantDo(OTHER)
            was = r.versions.pop()
            if not r.versions[-1].topic.title:             # no text is under it: it is offered again, for it would be gone
                r.mine.append(was)
        if do == "show" or r.state != "ready":
            r.state, r.new, r.why, r.wish = "", None, "", ""
        r.gone = ""
        return _put(read, batch, topic, r.versions[-1]), _rows(some)
    store.change_texts(rid, BLOB, change)


# ------------------------------------------------------------------ written again, in the background
def ask(runner: JobRunner, rid: int, user: str, batch: str, topic: TopicName, wish: str, tag: str) -> None:
    """Has a text written again, as `wish` says what is wrong with it. What stands stays, and the new one waits until "Show it".
    `tag`: of the text that they looked at. Raises NoScene or CantDo; nothing is asked for then."""
    svc, store, job = runner.svc, runner.svc.store, secrets.token_hex(8)
    stamp, read = store.stamps(rid).get("read"), shown(store.get_blob(rid, BLOB))
    if read is None or (at := _stands(read, batch, topic)) is None:
        raise NoScene
    if tag != text_tag(at[1]):
        raise CantDo(OTHER)
    if svc.strong is None:
        raise CantDo(OFF)
    b = next(b for b in read.batches if b.id == batch)
    own, whole = own_lines(read, b, _changed_texts(store, rid, {r.path for r in read.runs}))
    noted = False

    def change(_: Any, rows: Rows) -> tuple[None, Rows] | None:
        nonlocal noted
        if store.stamps(rid).get("read") != stamp:         # its batch may have another name in the read that came
            return None
        some = _read(rows)
        was = some.get(f"{batch}:{topic}")
        if was is not None and was.state == "writing":
            raise CantDo(WRITING)
        left = svc.ledger.redraws_left(rid)
        if left < CALLS:
            raise CantDo(NO_CALLS)
        if left < CALLS + calls_kept(store, rid):
            raise CantDo(BUSY)
        r = Rewrite(batch=batch, topic=topic, own=own, whole=whole, files=b.files, reasons=_reasons(at[0]),
                    versions=was.versions if was is not None else [], state="writing", job=job, wish=wish,
                    mine=was.mine if was is not None else [])
        noted = True
        return None, _rows(some | {r.key: r})
    store.change_texts(rid, BLOB, change)
    if not noted:
        return ask(runner, rid, user, batch, topic, wish, tag)
    try:
        runner.submit_ai(rid, user, JOB, f"{batch} {topic}", lambda: _work(svc, rid, job))
    except Exception:
        _end(store, rid, job, BROKE)
        raise


def after_restart(store: Store) -> int:
    """At startup: what a stopped server was writing ends here, and says so."""
    some = store.texts_under_way()
    for rid in some:
        _end(store, rid, "", ENDED)
    return len(some)


def _end(store: Store, rid: int, job: str, why: str) -> None:
    """The request brought nothing, unless it has ended already. `job` "": whichever is under way."""
    def change(_: Any, rows: Rows) -> tuple[None, Rows] | None:
        some = _read(rows)
        mine = [r for r in some.values() if r.state == "writing" and job in ("", r.job)]
        for r in mine:
            r.state, r.why = "failed", why
        return (None, _rows(some)) if mine else None
    store.change_texts(rid, BLOB, change)


def _work(svc: Services, rid: int, job: str) -> None:
    why = BROKE
    try:
        why = _write(svc, rid, job)
    except ReadFailed:
        why = RERUN
    except Exception:
        log.exception("a text that the creator of review %s wanted written again", rid)
    finally:                                               # nobody waits for it any longer
        _end(svc.store, rid, job, why)


def _write(svc: Services, rid: int, job: str) -> str:
    """Writes it and keeps it for its creator; why that brought nothing, "" when it did."""
    store = svc.store

    def look() -> tuple[str | None, Rewrite, Chapter, ChapterFacts] | None:
        """The request, and what the read has for it now. None: it has ended, or its text is gone."""
        stamp, c = store.stamps(rid).get("read"), gathered(svc, rid)
        read = shown(store.get_blob(rid, BLOB))
        r = next((r for r in _read(store.text_marks(rid)).values() if r.job == job and r.state == "writing"), None)
        if read is None or r is None or (at := _stands(read, r.batch, r.topic)) is None:
            return None
        b = next(b for b in read.batches if b.id == r.batch)
        f = c.facts(b, read.reasons, answers=on_messages(store.reasons_given(rid), read.batches))
        return stamp, r, at[0], as_told(at[0], f)          # what its texts cite stands there
    if (at := look()) is None:
        return LOST
    _, r, chapter, facts = at
    knew = any(w.source == "creator" and w.kind != "noticed" and not w.about for w in facts.why)
    # a kept reply would be the same text again
    asker = Asker(svc.strong, svc.ledger, rid, store=store, fresh=True, purpose=PURPOSE)
    new, lost, why, touches = write_again(asker, facts, chapter, r.topic, r.wish, _limit(svc))
    if new is None:
        if asker.trouble in REFUSED:
            return REFUSED[asker.trouble]
        return DOWN if asker.down else NO_CALLS if asker.refused else WHY[why]
    made = _version(new, lost, facts.behind, _named(facts)).model_copy(
        update={"knew": knew, "rests": told_with(facts.why), "touches": touches})
    while not _keep(store, rid, job, at, made):            # the ids of its facts are of the read before
        if (at := look()) is None:
            return LOST
        made = _moved(made, at[3], _named(at[3]))
    return ""


def _keep(store: Store, rid: int, job: str, at: tuple[str | None, Rewrite, Chapter, ChapterFacts], made: Version) -> bool:
    """What was written waits for its creator, unless the request has ended already. False, and nothing is kept: the read isn't the
    one that `at` was looked up in any more."""
    stamp, asked, ch, facts = at
    now, kept = _standing(ch, asked.topic, facts.behind, _named(facts)), False

    def change(_: Any, rows: Rows) -> tuple[None, Rows] | None:
        nonlocal kept
        if store.stamps(rid).get("read") != stamp:
            return None
        kept, some = True, _read(rows)
        r = some.get(asked.key)
        if r is None or r.job != job or r.state != "writing":
            return None
        if not r.rewritten:                                # what Undo brings back is what stands
            r.versions = [now]
        r.state, r.new = "ready", made
        return None, _rows(some)
    store.change_texts(rid, BLOB, change)
    return kept


# ------------------------------------------------------------------ what the creator's page is told
class TextRow(BaseModel):
    """How far one text of a batch is, for whoever can have it written again."""
    slide: str                        # the key of its batch's slide
    batch: str                        # with `topic`: where it is acted on
    topic: TopicName
    tag: str                          # of the text that stands; "": there is none, only `mine`
    undo: bool = False                # whether a rewrite stands, which can be taken back
    step: str = ""                    # which one, as Undo names it
    writing: bool = False
    ready: str = ""                   # the tag of a new text that waits for "Show it"
    asked: str = ""                   # what they said was wrong, until the new one stands
    why: str = ""                     # why that brought nothing
    short: str = ""                   # the same as the start of a sentence
    gone: str = ""                    # that a rewrite ended with the read before this one, and why
    mine: str = ""                    # the tag of what they wrote by hand before the code was changed, which can be put back
    before: list[str] = Field(default_factory=list)        # who reviewed the batch before this text stood there
    taken_back: bool = False          # an issue that was written with a reason which its creator took back


def told(store: Store, rid: int) -> list[TextRow]:
    """Each text that a model wrote, or its creator in the place of that; and where none stands, what they wrote before the code was
    changed."""
    if (read := shown(store.get_blob(rid, BLOB))) is None:
        return []
    slide, some, out = kept_in(store, rid), _read(store.text_marks(rid)), []
    reviewed = store.reviewed(rid)
    now, _ = with_answers(read, given := store.reasons_given(rid))
    rests = {ch.batch for b, ch in zip(read.batches, now.chapters, strict=False) if on_taken_back(b, ch, now.reasons, given)}
    for b, key in zip(read.batches, slide, strict=False):  # both in the order of the page
        for topic in TOPICS:
            at, r = _stands(read, b.id, topic), some.get(f"{b.id}:{topic}")
            if at is None and not (r and r.mine):
                continue
            r = r or Rewrite(batch=b.id, topic=topic, own=[], whole="", files=[], reasons="")
            since = r.versions[-1].at if r.rewritten else ""
            out.append(TextRow(slide=key, batch=b.id, topic=topic, tag=text_tag(at[1]) if at else "", undo=r.rewritten,
                               step=since, writing=r.state == "writing",
                               ready=text_tag(r.new.topic) if r.state == "ready" and r.new else "", asked=r.wish, why=r.why,
                               short=SHORT.get(r.why, r.why.rstrip(".")), gone=REPLACED if r.mine else r.gone,
                               mine=text_tag(r.mine[-1].topic) if r.mine else "",
                               before=[u for u, when in reviewed.get(key, {}).items() if when < since],
                               taken_back=topic == "issue" and b.id in rests))
    return out

