"""What the creator of a review does with the points of its guided read (spec 2026-12-27-issue-then-solution §5): "I'll fix it",
"Fine as it is", ask the reviewers, "Write the reason", and Undo. All of it is for the creator alone, but for the comment that
asking makes and the reasons, which stand in the issues.

A mark goes by the point's key, which comes from the code it rests on (`model.point_key`), so a read made anew finds it again. Reads
are made in the background, so each mark is written only while the read it was looked up in is still the review's."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from codetortoise.guided.answers import Question, bare, questions, with_answers
from codetortoise.guided.blobs import ASKED, BLOB
from codetortoise.guided.drawing import _Lines
from codetortoise.guided.making import shown
from codetortoise.guided.model import GuidedRead, Kind, Point
from codetortoise.guided.served import slides_answer
from codetortoise.guided.settling import marks_on, point_marks
from codetortoise.guided.shapes import FileAt
from codetortoise.guided.slides import LineAt, PointMark, PointState, sign_of, stands
from codetortoise.reading import Reading
from codetortoise.store import Store

KEY = re.compile(r"point-[0-9a-f]{20}(-\d{1,6})?")         # as `point_key` makes them
MOST_TEXT = 4000                      # characters of a line that a comment keeps
To = Literal["fixing", "fine", "asked"]


class NoPoint(Exception):
    """The review has no such point."""


class NotOfIt(Exception):
    """The point asks nothing about that changelist."""


class CantAsk(Exception):
    """No comment can be made of it now; the text says why."""


class Became(BaseModel):
    """What became of a point, in the words of `slides.PointView`."""
    key: str
    state: PointState
    by: str = ""
    said: str = ""
    again: bool = False
    sign: str = ""
    note: str = ""
    comment: dict | None = None       # the one that asking made just now


class Changed(Exception):
    """Something else was done there than whoever asks has before them: `now`. Nothing was changed."""

    def __init__(self, now: Became):
        super().__init__("Something was decided here meanwhile, in another window." if now.state != "answered" else
                         "This was answered meanwhile, in another window.")
        self.now = now


@dataclass
class _Found:
    """What a mark is written from."""
    stamp: str | None                 # of the read
    read: GuidedRead | None = None    # None: there is none that can be shown
    point: Point | None = None
    lines: dict[str, str] = field(default_factory=dict)    # the open checks the point rests on -> the line of code each is at


def _points(read: GuidedRead | None) -> dict[str, Point]:
    return {p.key: p for ch in (read.chapters if read is not None else []) for p in (*ch.answered, *ch.points)}


def _reading(store: Store, rid: int) -> Reading:
    return Reading.model_validate(store.get_blob(rid, "reading") or {})


def _lines(p: Point, r: Reading) -> dict[str, str]:
    """The checks a point rests on, those that the reading has, and the line of code each is at."""
    known = {k.key: k.source_line for k in r.checks + r.cleared}
    return {k: known[k] for k in p.checks if k in known}


def _look(store: Store, rid: int, key: str) -> _Found:
    stamp = store.stamps(rid).get("read")                  # before what it stands for is read
    read = shown(store.get_blob(rid, BLOB))
    if (p := _points(read).get(key)) is None:
        return _Found(stamp, read)
    return _Found(stamp, read, p, _lines(p, _reading(store, rid)))


def _became(store: Store, rid: int, key: str, found: _Found, given: list[dict]) -> Became:
    """What became of a point, as its creator's slides show it."""
    mark, note = point_marks(store, rid).get(key), store.point_notes(rid).get(key, "")
    g = with_answers(found.read, given)[1].get(key) if found.read is not None and given else None
    if g is not None:
        state, by, said = "answered", g["user"], g["text"]
    else:
        state = stands(found.point.checks if found.point is not None else [], mark, _marked(store, rid))
        by, said = (mark.user, mark.text) if mark is not None else ("", "")
    return Became(key=key, state=state, by=by, said=said, again=bool(mark and mark.again), sign=sign_of(state, by, said), note=note)


def settle(store: Store, rid: int, root: str, key: str, to: To, user: str, text: str, notes: list[str], coming: bool,
           was: str = "") -> Became:
    """Does with a point what its creator says. `notes`: as for `slides_answer`. `coming`: a new read is on its way, or the run
    it follows; the one before may be gone already while a page still shows its points. What is said of these is kept for the
    new read. `was`: the `sign` of what became of it, as they saw that. Raises NoPoint, CantAsk or Changed; nothing is changed
    then."""
    while True:
        rows = store.point_marks(rid).get(key), store.reasons_given(rid)             # before all that is looked up by them
        found, anchor = _look(store, rid, key), None
        if found.point is None and not (found.read is None and coming and KEY.fullmatch(key)):
            raise NoPoint
        now = _became(store, rid, key, found, rows[1])
        if now.sign != was and (now.state, now.by, now.said) != (to, user, text):      # the same once more changes nothing
            raise Changed(now)
        if to == "asked":
            if found.point is None:
                raise CantAsk("the review is being explained anew; ask when that is done")
            if (anchor := _anchor(store, rid, root, found.read, key, notes)) is None:
                raise CantAsk("this point names no line of code, so there is none to ask at")
        written, cid = store.mark_point(rid, key, to, user, text, found.lines, found.stamp, anchor,
                                        lambda rows=rows: (store.point_marks(rid).get(key), store.reasons_given(rid)) == rows)
        if written:                                        # else another read or decision came meanwhile: look there
            return _became(store, rid, key, found, []).model_copy(update={
                "state": to, "by": user, "said": text, "again": False, "sign": sign_of(to, user, text),
                "comment": store.get_comment(cid) if cid is not None else None})


def reopen(store: Store, rid: int, key: str, was: str | None = None) -> Became:
    """Undo: takes back what the creator did with a point, or, of one that was settled through its checks, their marks. `was`: as
    for `settle`; None: whatever it is. Raises NoPoint or Changed."""
    had = key in store.point_marks(rid)                    # before the rest is looked up: another Undo may come between
    found = _look(store, rid, key)
    if found.point is None and not had:
        raise NoPoint
    now = _became(store, rid, key, found, store.reasons_given(rid))
    if was is not None and now.sign != was and now.state != "open":
        raise Changed(now)
    rests = found.point.checks if found.point is not None else []
    if had or stands(rests, None, _marked(store, rid)) != "open":
        store.reopen_point(rid, key, rests, had)
    state = stands(rests, None, _marked(store, rid))
    return Became(key=key, state=state, sign=sign_of(state, "", ""), note=store.point_notes(rid).get(key, ""))


def answer(store: Store, rid: int, cl: int, key: str | None, user: str, text: str, coming: bool, kind: Kind = "trigger",
           about: str = "", question: str = "", was: str = "") -> dict:
    """Keeps what the creator of a changelist answers. `key`: of the point they answer; None: `kind` of why it was made, in the
    words `question` if the read being made has asked it, or, with `about`, what they were asked on these words of its
    message. `coming`: as for `settle`; what the read before asked is still known then. An answer to the same question goes, if
    it is the one that they saw: `was`, as for `settle`. Raises NotOfIt, Changed, or NoPoint when there is no read; nothing is
    changed then."""
    while True:
        q, had, done = _asked(store, rid, cl, key, coming, kind, about, question)
        now = Became(key=key or next(iter(q.points), ""), state="open")
        if had is not None:
            now = now.model_copy(update={"state": "answered", "by": had["user"], "said": had["text"]})
        elif done:                                         # "Nothing to add"
            now = now.model_copy(update={"key": done[0], "state": done[1].state, "by": done[1].user, "said": done[1].text})
        now.sign = sign_of(now.state, now.by, now.said)
        if now.sign != was and (now.state, now.by, now.said) != ("answered", user, text):
            raise Changed(now)
        said = store.give_reason(rid, user, text, q.cl, q.kind, q.about, q.points, q.places, q.question,
                                 lambda had=had, q=q, done=done: (_given(store, rid, cl, q), _done(store, rid, q)) == (had, done))
        if said is not None:                               # else something came between
            return said | {"sign": sign_of("answered", user, text)}


def _given(store: Store, rid: int, cl: int, q: Question) -> dict | None:
    """The answer to a question."""
    asked = cl, q.kind, bare(q.about)
    return next((g for g in store.reasons_given(rid) if (g["cl"], g["kind"], bare(g["about"])) == asked), None)


def _done(store: Store, rid: int, q: Question) -> tuple[str, PointMark] | None:
    """What was decided at a point that asks it, instead of an answer."""
    marks = point_marks(store, rid)
    return next(((k, marks[k]) for k in q.points if k in marks and not marks[k].again), None)


def _asked(store: Store, rid: int, cl: int, key: str | None, coming: bool, kind: Kind, about: str,
           question: str) -> tuple[Question, dict | None, tuple[str, PointMark] | None]:
    """The question that `answer` is about, with what is kept of it, what was answered to it, and else decided."""
    read = shown(store.get_blob(rid, BLOB))
    kept = store.get_blob(rid, ASKED) if read is None else None                # None too after a read of an older version,
    if kept is not None and not all("kind" in q for q in kept):                 # or one that didn't tell its questions apart
        kept = None
    if read is None and key is not None and (kept is None or not coming):
        raise NoPoint
    asked = [q for q in (questions(read) if read is not None else [Question.model_validate(q) for q in kept or []]) if q.cl == cl]
    before = [g for g in store.reasons_given(rid) if g["cl"] == cl]             # these aren't asked any more
    if key is None and about:
        q = next((q for q in asked if q.about == about), None) or next(
            (Question.model_validate(g) for g in before if g["about"] == about), None)
        if q is None:
            raise NotOfIt
    elif key is None:
        q = next((q for q in asked if q.kind == kind), Question(cl=cl, kind=kind, question=question))
    else:
        q = next((q for q in asked if key in q.points), None) or next(
            (Question.model_validate(g) for g in before if key in g["points"]), None)
        if q is None:
            raise NotOfIt
    if (had := _given(store, rid, cl, q)) is not None:
        q = q.model_copy(update={"about": had["about"], "question": q.question or had["question"],
                                 **({} if q.places else {k: had[k] for k in ("points", "places")})})
    return q, had, _done(store, rid, q)                    # of the points that it has now, as `answer` looks again


def take_back(store: Store, rid: int, cl: int, key: str | None, kind: str, about: str, was: str | None = None) -> None:
    """What the creator of a changelist answered is gone, and asked again: the answer to the point `key`, or that of this kind and
    `about`. `was`: as for `reopen`. Raises NotOfIt: they answered nothing there; or Changed."""
    if key is not None:
        read = shown(store.get_blob(rid, BLOB))
        g = with_answers(read, store.reasons_given(rid))[1].get(key) if read is not None else None
        if g is None or g["cl"] != cl:
            raise NotOfIt
        kind, about = g["kind"], g["about"]
    g = next((g for g in store.reasons_given(rid) if (g["cl"], g["kind"], g["about"]) == (cl, kind, about)), None)
    if g is not None and was is not None and (sign := sign_of("answered", g["user"], g["text"])) != was:
        raise Changed(Became(key=key or "", state="answered", by=g["user"], said=g["text"], sign=sign))
    if not store.take_reason_back(rid, cl, kind, about):
        raise NotOfIt


def _marked(store: Store, rid: int) -> set[str]:
    return {k for k, m in marks_on(store, rid, _reading(store, rid)).items() if not m["changed"]}


def carry_over(store: Store, rid: int, read: GuidedRead) -> None:
    """After a new read was stored: a point that is gone takes its mark with it, and the checks that a fine one rests on only now
    look fine too. A batch that couldn't be explained says nothing of its points, so none is taken for gone then."""
    points, marks = _points(read), point_marks(store, rid)
    if all(ch.source != "none" for ch in read.chapters):
        store.drop_point_marks(rid, marks.keys() - points.keys())
    if fine := [points[k] for k, m in marks.items() if m.state == "fine" and k in points]:
        r = _reading(store, rid)
        for p in fine:
            store.widen_point(rid, p.key, _lines(p, r))


# ------------------------------------------------------------------ the line that a comment goes to
def _anchor(store: Store, rid: int, root: str, read: GuidedRead, key: str, notes: list[str]) -> dict | None:
    """What a comment on the first line of a point is anchored to, as the creator's page shows that; None: it has none."""
    if (made := slides_answer(store, rid, root, "creator", notes)) is None:
        return None
    v = json.loads(made.body())
    lines = next((p["lines"] for b in v["batches"] for p in b["points"] if p["key"] == key), None)
    if not lines:
        return None
    at = LineAt.model_validate(lines[0])
    return on_line(read, at, FileAt.model_validate(v["files"][at.path]))


def on_line(read: GuidedRead, at: LineAt, f: FileAt) -> dict:
    """What a comment on a line of the read is anchored to, as `rowAnchor` of anchors.ts has it: a changed line's belongs to its
    changelist, by its number in that one's own diff; one that stays goes by its number in the new text."""
    side, line = at.side, at.line
    run = next((r for r in read.runs if (r.path, r.side) == (at.path, side) and r.first <= line <= r.last), None)
    if run is None and side == "before":
        [(_, new)] = _Lines(read)._across(at.path, side, line, line)
        side, line = ("after", new) if new is not None else (side, line)
    shown_at = [(run.first, run.rows)] if run is not None else [
        (s.first, s.rows) for ch in read.chapters for s in (*ch.snippets, *ch.behind) if (s.path, s.side) == (at.path, side)]
    text = next((rows[line - first] for first, rows in shown_at if first <= line < first + len(rows)), "")
    on: Literal["old", "new"] = "old" if side == "before" else "new"
    if run is not None and run.cl in f.cls:
        maps = f.maps.get(run.cl)
        own = next((line - n + m for m, n, k in getattr(maps, on) if n <= line < n + k), None) if maps is not None \
            else line if len(f.cls) == 1 else None
        if own is not None:
            return {"path": f.depot, "cl": run.cl, "side": on, "line": own, "text": text[:MOST_TEXT]}
    return {"path": f.depot, "side": on, "line": line, "text": text[:MOST_TEXT]}
