"""What the creator of a review does with the points of its guided read (spec 2026-12-27-issue-then-solution §5): "I'll fix it",
"Fine as it is", ask the reviewers, and Undo. All of it is for the creator alone, but for the comment that asking makes.

A mark goes by the point's key, which comes from the code it rests on (`model.point_key`), so a read made anew finds it again. Reads
are made in the background, so each mark is written only while the read it was looked up in is still the review's."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from codetortoise.guided.blobs import BLOB
from codetortoise.guided.drawing import _Lines
from codetortoise.guided.making import shown
from codetortoise.guided.model import GuidedRead, Point
from codetortoise.guided.served import slides_answer
from codetortoise.guided.settling import marks_on, point_marks
from codetortoise.guided.shapes import FileAt
from codetortoise.guided.slides import LineAt, PointState, stands
from codetortoise.reading import Reading
from codetortoise.store import Store

KEY = re.compile(r"point-[0-9a-f]{20}(-\d{1,6})?")         # as `point_key` makes them
MOST_TEXT = 4000                      # characters of a line that a comment keeps
To = Literal["fixing", "fine", "asked"]


class NoPoint(Exception):
    """The review has no such point."""


class CantAsk(Exception):
    """No comment can be made of it now; the text says why."""


class Became(BaseModel):
    """What became of a point, in the words of `slides.PointView`."""
    key: str
    state: PointState
    by: str = ""
    said: str = ""
    again: bool = False
    comment: dict | None = None       # the one that asking made just now


@dataclass
class _Found:
    """What a mark is written from."""
    stamp: str | None                 # of the read
    read: GuidedRead | None = None    # None: there is none that can be shown
    point: Point | None = None
    lines: dict[str, str] = field(default_factory=dict)    # the open checks the point rests on -> the line of code each is at
    heirs: dict[str, str] = field(default_factory=dict)    # of these, those that another fine point rests on too -> its key


def _points(read: GuidedRead | None) -> dict[str, Point]:
    return {p.key: p for ch in (read.chapters if read is not None else []) for p in ch.points}


def _reading(store: Store, rid: int) -> Reading:
    return Reading.model_validate(store.get_blob(rid, "reading") or {})


def _lines(p: Point, r: Reading) -> dict[str, str]:
    """The checks a point rests on, those that the reading has, and the line of code each is at."""
    known = {k.key: k.source_line for k in r.checks + r.cleared}
    return {k: known[k] for k in p.checks if k in known}


def _look(store: Store, rid: int, key: str) -> _Found:
    stamp = store.stamps(rid).get("read")                  # before what it stands for is read
    read = shown(store.get_blob(rid, BLOB))
    points = _points(read)
    if (p := points.get(key)) is None:
        return _Found(stamp, read)
    fine = [q for k, m in store.point_marks(rid).items() if m["state"] == "fine" and k != key and (q := points.get(k))]
    return _Found(stamp, read, p, _lines(p, _reading(store, rid)), {k: q.key for q in fine for k in q.checks if k in p.checks})


def settle(store: Store, rid: int, root: str, key: str, to: To, user: str, text: str, notes: list[str], coming: bool) -> Became:
    """Does with a point what its creator says. `notes`: as for `slides_answer`. `coming`: a new read is on its way, or the run it
    follows; the one before may be gone already while a page still shows its points. What is said of these is kept for the new read.
    Raises NoPoint, or CantAsk; nothing is changed then."""
    while True:
        found, anchor = _look(store, rid, key), None
        if found.point is None and not (found.read is None and coming and KEY.fullmatch(key)):
            raise NoPoint
        if to == "asked":
            if found.point is None:
                raise CantAsk("the review is being explained anew; ask when that is done")
            if (anchor := _anchor(store, rid, root, found.read, key, notes)) is None:
                raise CantAsk("this point names no line of code, so there is none to ask at")
        written, cid = store.mark_point(rid, key, to, user, text, found.lines, found.heirs, found.stamp, anchor)
        if written:                                        # else another read came meanwhile: look there
            return Became(key=key, state=to, by=user, said=text, comment=store.get_comment(cid) if cid is not None else None)


def reopen(store: Store, rid: int, key: str) -> Became:
    """Undo: takes back what the creator did with a point, or, of one that was settled through its checks, their marks. Raises
    NoPoint."""
    found, had = _look(store, rid, key), key in store.point_marks(rid)
    if found.point is None and not had:
        raise NoPoint
    rests = found.point.checks if found.point is not None else []
    if had or stands(rests, None, _marked(store, rid)) != "open":
        store.reopen_point(rid, key, rests, found.heirs)
    return Became(key=key, state=stands(rests, None, _marked(store, rid)))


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
