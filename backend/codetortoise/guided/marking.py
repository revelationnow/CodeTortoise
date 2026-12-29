"""What the creator of a review does with its animations (spec 2026-12-27-issue-then-solution §5): "Use this", Remove, "Change
something", "Another idea", "Animate it", and Undo. All of it is for the creator alone. What others get of it is the version that
stands, and the name of whoever confirmed that.

The version that stands is always the one among the review's scenes (`blobs.SCENES`), so whoever shows, counts or comments on
them needs to know nothing of this. A mark (`Store.scene_marks`) keeps what was done, with that version and with the mark before
it, which Undo brings back. It goes by the scene's key, and holds in a read made anew while the lines of the key and of the drawing
are in the code as they were."""
from __future__ import annotations

import hashlib
import logging
import secrets
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from codetortoise.cparse import norm_ws
from codetortoise.guided.answers import on_messages
from codetortoise.guided.blobs import BLOB, SCENES
from codetortoise.guided.build import Change, ReadFailed, _ready, gathered
from codetortoise.guided.callers import callers
from codetortoise.guided.facts import ChapterFacts
from codetortoise.guided.making import shown, state_of
from codetortoise.guided.model import GuidedRead
from codetortoise.guided.scenes import CALLS, NO_CALLS, ChapterScene, draw, redraw, scenes_on, stored_scenes
from codetortoise.guided.settling import kept_in
from codetortoise.guided.stacks import Stack
from codetortoise.llm.ledger import REDRAWS_PER_REVIEW
from codetortoise.llm.replies import Asker
from codetortoise.pipeline import JobRunner
from codetortoise.scenes import check
from codetortoise.scenes.model import Act, Scene
from codetortoise.services import Services
from codetortoise.store import Store

log = logging.getLogger(__name__)
Do = Literal["use", "remove", "undo"]
MOST_WISH = 300                       # characters of what the creator wants to see changed
JOB = "scene"                         # the kind of its jobs, which only the creator is told of

DRAWING = "It is being drawn. Wait until that is done."
BUSY = "The AI calls that are left are kept for what is being drawn now. Try again when that is done."
OTHER = "This animation has changed meanwhile. Look at it again."
OFF = "No animations are drawn here now."
ENDED = "The server was started again before the drawing was done. Ask for it once more."
BROKE = "Something went wrong while it was drawn; the server's log says what."
RERUN = "The review is being run again, so nothing was drawn."


class NoScene(Exception):
    """The review has no such animation, or no such point."""


class CantDo(Exception):
    """Not now; the text says why."""


class Mark(BaseModel):
    """What was done with a scene last. `state` "": nothing, it is as it was first drawn."""
    state: Literal["", "used", "removed", "redrawn"]
    user: str = ""
    at: str = ""
    wish: str = ""                    # of a redrawn one: what its creator asked for; "": another idea, or a first drawing
    drawn: ChapterScene               # the version that stands, or stood before it was removed
    before: Mark | None = None        # what Undo goes back to; None: there is nothing before this

    def stands(self, batch: str, key: str) -> ChapterScene:
        """The scene as the review has it now, in this batch, under the key it is known by."""
        now = self.drawn.model_copy(update={"batch": batch, "key": key})
        return now if self.state != "removed" else ChapterScene(batch=batch, point=now.point, key=key)

    def row(self, key: str) -> dict:
        return {"key": key, **self.model_dump(mode="json")}


def _marks(raw: Mapping[str, dict]) -> dict[str, Mark]:
    """The stored marks, the last made first. One that this code can't read is none."""
    out = {}
    for key, r in raw.items():
        try:
            out[key] = Mark.model_validate({k: v for k, v in r.items() if k != "key"})
        except ValueError as e:
            log.warning("what was done with the scene %s can't be read: %s", key, e)
    return out


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")          # so that the last one is known



# ------------------------------------------------------------------ in a read made anew
def _place(first: int, block: list[str], lines: list[str]) -> int | None:
    """Where a block of lines, once at `first` (from 1), is in a file now: there, or in the one other place that has it."""
    def at(i: int) -> bool:
        return [norm_ws(x) for x in lines[i:i + len(block)]] == block
    if at(first - 1):
        return first
    some = [i + 1 for i in range(len(lines) - len(block) + 1) if norm_ws(lines[i]) == block[0] and at(i)]
    return some[0] if len(some) == 1 else None


def _moved(s: ChapterScene, files: check.Files) -> ChapterScene | None:
    """A drawing with the numbers that its lines have now, and the call paths; None: a line of it was changed, or can't be told from
    another."""
    if s.scene is None:
        return s
    code, by = [], {"old": {}, "new": {}}
    for n, e in enumerate(s.scene.code):
        spans = {}
        for side, texts in (("old", files.old), ("new", files.new)):
            if (span := getattr(e, side)) is None:
                spans[side] = None
                continue
            block = [norm_ws(r.text) for r in s.rows if r.excerpt == n and getattr(r, side) is not None]
            first = _place(span[0], block, texts.get(e.path, [])) if len(block) == span[1] - span[0] + 1 else None
            if first is None:
                return None
            by[side][n] = first - span[0]
            spans[side] = first, first + len(block) - 1
        code.append(e.model_copy(update=spans))

    paths = {_way(k): k for k in files.stacks}
    stacks = {k.id: now.model_copy(update={"id": k.id}) for k in s.stacks if (now := paths.get(_way(k))) is not None}

    def act(a: Act | None, side: str) -> Act | None:
        return a and a.model_copy(update={"steps": [step.model_copy(update={"runs": [r.model_copy(update={
            "line": r.line if r.line is None else r.line + by[side].get(r.excerpt, 0),
            "stack": r.stack if r.stack in stacks else ""}) for r in step.runs]}) for step in a.steps]})
    scene: Scene = s.scene.model_copy(update={"code": code, "before": act(s.scene.before, "old"), "now": act(s.scene.now, "new")})
    rows = check.rows(scene, files)
    if [_says(r) for r in rows] != [_says(r) for r in s.rows]:
        return None
    return s.model_copy(update={"scene": scene, "rows": rows, "stacks": [*stacks.values()]})


def _way(s: Stack) -> tuple:
    """A call path without its lines, by which it is found again."""
    return s.side, s.included_by, s.goes_on, tuple((f.name, f.path) for f in s.frames)


def _says(r: check.Row) -> tuple:
    return r.excerpt, r.old is not None, r.new is not None, r.text


def _in_code(m: Mark, files: check.Files) -> Mark | None:
    """A mark with its drawings where their lines are now. None: it holds no longer, for a line of the drawing that stands, or of
    the first, whose key it goes by, was changed. An older version between them just can't be gone back to then."""
    chain: list[Mark] = [m]
    while chain[-1].before is not None:
        chain.append(chain[-1].before)
    drawn = [_moved(x.drawn, files) for x in chain]
    if drawn[0] is None or drawn[-1] is None:
        return None
    out: Mark | None = None
    for x, d in zip(reversed(chain), reversed(drawn), strict=True):
        if d is not None:
            out = x.model_copy(update={"drawn": d, "before": out})
    return out


def _files(facts: Iterable[ChapterFacts]) -> check.Files:
    """All the files that chapters show, as they are now, with the call paths."""
    out = check.Files({}, {}, {})
    for f in facts:
        for path, (old, new) in f.texts.items():
            out.old[path], out.new[path] = old, new
        out.stacks += f.stacks
    return out


def _home(s: ChapterScene, read: GuidedRead) -> str | None:
    """The batch that has all the changed lines which a scene shows."""
    on = {(r.path, r.side, n): r.part for r in read.runs for n in range(r.first, r.last + 1)}
    parts = {on.get((s.scene.code[r.excerpt].path, "before" if r.new is None else "after", r.old or r.new))
             for r in s.rows if (r.old is None) != (r.new is None)} if s.scene else set()
    homes = [b.id for b in read.batches if parts <= {*b.parts}]
    return homes[0] if parts and homes else None


def carried(drawn: list[ChapterScene], marks: dict[str, dict], read: GuidedRead,
            facts: dict[str, ChapterFacts]) -> tuple[list[ChapterScene] | None, dict[str, dict]]:
    """The scenes of a read, `drawn` for it, with what its creator did with those of the reads before: a version of theirs that
    still holds stands in the place of what was drawn. And the marks that are left. One on a point goes with the point, but a batch
    that couldn't be explained says nothing of its points."""
    if not marks:
        return drawn or None, marks
    by, keyed = {(s.batch, s.point): s for s in drawn}, {s.key: (s.batch, s.point) for s in drawn}
    points, whole = {p.key: ch.batch for ch in read.chapters for p in ch.points}, all(ch.source != "none" for ch in read.chapters)
    files, out, taken = _files(facts.values()), {}, set()
    for key, m in _marks(marks).items():
        point = m.drawn.point
        if point and point not in points:
            if not whole:
                out[key] = marks[key]
            continue
        if (now := _in_code(m, files)) is None:
            continue
        if point:
            slot = points[point], point
        elif (slot := keyed.get(key)) is None:
            first = now
            while first.before is not None:
                first = first.before
            slot = (home, "") if (home := _home(first.drawn, read) or _home(now.drawn, read)) else None
        if slot in taken:
            continue
        out[key] = now.row(key)
        if slot is not None:                               # else its lines are now in several batches: it waits
            taken.add(slot)
            by[slot] = now.stands(slot[0], key)
    return [*by.values()] or None, out


# ------------------------------------------------------------------ what the creator does at once
def _tag(s: ChapterScene) -> str:
    """Of a drawing: another one has another."""
    return hashlib.sha256(s.scene.model_dump_json().encode("utf-8", "replace")).hexdigest()[:16] if s.scene else ""


def _at(scenes: list[ChapterScene], key: str) -> int:
    if (n := next((n for n, s in enumerate(scenes) if s.key == key), None)) is None:
        raise NoScene
    return n


def act(store: Store, rid: int, key: str, do: Do, user: str, tag: str = "") -> None:
    """Confirms a scene, removes it, or takes back what was done with it last. `tag`: of the drawing that they looked at; "": they
    don't say. What is done already changes nothing. Raises NoScene or CantDo; nothing is changed then."""
    def change(raw: Any, rows: dict[str, dict]) -> tuple[list[ChapterScene], dict[str, dict]] | None:
        scenes = stored_scenes(raw or [], rid)
        n = _at(scenes, key)
        now, m = scenes[n], _marks({k: r for k, r in rows.items() if k == key}).get(key)
        done = m.state if m is not None else ""
        if done == {"use": "used", "remove": "removed"}.get(do):
            return None
        if any(r["state"] == "drawing" for k, r in store.scene_requests(rid).items() if k in (key, now.point)):
            raise CantDo(DRAWING)
        if do == "undo":
            if m is None or m.before is None:
                raise CantDo("There is nothing to take back.")
            new = m.before
        elif done == "removed" or now.scene is None:
            raise CantDo("There is no animation. Undo its removal first." if done else "There is no animation.")
        elif do == "use" and now.point:
            raise CantDo("Only you see this animation, so there is nothing to confirm.")
        elif tag and tag != _tag(now):
            raise CantDo(OTHER)
        else:
            new = Mark(state="used" if do == "use" else "removed", user=user, at=_now(), drawn=now,
                       before=m or Mark(state="", drawn=now))
        scenes[n] = new.stands(now.batch, key)
        rest = {k: r for k, r in rows.items() if k != key}
        return scenes, rest | ({key: new.row(key)} if new.state else {})
    store.change_scenes(rid, SCENES, change)
    store.forget_scene_requests(rid, key)


# ------------------------------------------------------------------ drawn as the creator asks, in the background
def ask(runner: JobRunner, rid: int, user: str, key: str = "", point: str = "", wish: str = "") -> None:
    """Has a scene drawn again (`key`), as `wish` says or, without one, in a different way; or one for a `point` that has none. What
    stands stays until the new one is there. Raises NoScene or CantDo; nothing is asked for then."""
    svc, store = runner.svc, runner.svc.store
    if (read := shown(store.get_blob(rid, BLOB))) is None:
        raise NoScene
    scenes = stored_scenes(store.get_blob(rid, SCENES) or [], rid)
    if point:
        p = next((p for ch in read.chapters for p in ch.points if p.key == point), None)
        if p is None:
            raise NoScene
        had = next((s for s in scenes if s.point == point), None)
        if had is not None and (had.scene is not None or had.key in store.scene_marks(rid)):
            raise CantDo("This point has an animation." if had.scene else "You removed its animation. Undo that first.")
        if p.kind == "fix" and state_of(svc, rid).scenes == "making":
            raise CantDo("The animations are still being made. This point gets one too.")
    elif scenes[_at(scenes, key)].scene is None:
        raise CantDo("There is no animation to change.")
    if not scenes_on(svc):
        raise CantDo(OFF)

    def may(others: int) -> None:
        left = svc.ledger.redraws_left(rid)
        if left < CALLS:
            raise CantDo(NO_CALLS)
        if left < CALLS * (others + 1):
            raise CantDo(BUSY)
    job = secrets.token_hex(8)
    if not store.ask_scene(rid, key or point, job, may):
        raise CantDo(DRAWING)
    try:
        runner.submit_ai(rid, user, JOB, key or point, lambda: _work(svc, rid, user, key, point, wish, job))
    except Exception:
        store.end_scene(rid, key or point, job, BROKE)
        raise


def after_restart(store: Store) -> int:
    """At startup: what a stopped server was drawing ends here, and says so."""
    return store.end_all_scenes(ENDED)


def _work(svc: Services, rid: int, user: str, key: str, point: str, wish: str, job: str) -> None:
    why = BROKE
    try:
        why = _draw(svc, rid, user, key, point, wish, job)
    except ReadFailed:
        why = RERUN
    except Exception:
        log.exception("a scene that the creator of review %s asked for", rid)
    finally:                                               # nobody waits for it any longer
        svc.store.end_scene(rid, key or point, job, why)
    try:                                                   # so that the page has them at once
        callers(svc, rid)
    except Exception:
        log.exception("who calls the functions of review %s couldn't be kept", rid)


class _RunAgain(Exception):
    """The code was read anew since the drawing was begun."""


def _facts(c: Change, svc: Services, rid: int, read: GuidedRead, batch: str) -> ChapterFacts:
    return c.facts(next(b for b in read.batches if b.id == batch), read.reasons, paths=True,
                   answers=on_messages(svc.store.reasons_given(rid), read.batches))


def _slot(read: GuidedRead | None, raw: Any, rid: int, key: str, point: str) -> tuple[str, ChapterScene | None] | None:
    """The batch of what is drawn, and the scene that stands there now. None: what it was asked for is gone."""
    if read is None:
        return None
    scenes = stored_scenes(raw or [], rid)
    if point:
        batch = next((ch.batch for ch in read.chapters for p in ch.points if p.key == point), None)
        return (batch, next((s for s in scenes if s.point == point), None)) if batch else None
    had = next((s for s in scenes if s.key == key and s.scene is not None), None)
    return (had.batch, had) if had else None


def _draw(svc: Services, rid: int, user: str, key: str, point: str, wish: str, job: str) -> str:
    """Draws it and puts it in its place; why that brought nothing, "" when it did, or when nobody has the place any more."""
    store = svc.store
    c = gathered(svc, rid)
    read = shown(store.get_blob(rid, BLOB))
    if (at := _slot(read, store.get_blob(rid, SCENES), rid, key, point)) is None:
        return "What it was asked for is gone."
    batch, had = at
    chapter, facts = next(ch for ch in read.chapters if ch.batch == batch), _facts(c, svc, rid, read, batch)
    # a kept reply would be the same drawing again
    asker = Asker(svc.strong, svc.ledger, rid, store=store, fresh=True, purpose="draw_point" if point else "redraw_scene")
    new = draw(asker, facts, chapter, next(p for p in chapter.points if p.key == point)) if point \
        else redraw(asker, facts, chapter, had, wish)
    if new.scene is None:
        return _why(asker, new)

    def change(raw: Any, rows: dict[str, dict]) -> tuple[list[ChapterScene], dict[str, dict]] | None:
        if _ready(svc, rid) != c.ran:
            raise _RunAgain
        at = _slot(shown(store.get_blob(rid, BLOB)), raw, rid, key, point)
        if at is None or point and at[1] is not None and at[1].scene is not None:
            return None
        batch, had = at
        mark = Mark(state="redrawn", user=user, at=_now(), wish=wish, drawn=new)
        if had is not None and not point:
            mark.before = _marks({k: r for k, r in rows.items() if k == key}).get(key) or Mark(state="", drawn=had)
        scenes = [s for s in stored_scenes(raw or [], rid) if s is not had and (not point or s.point != point) and s.key != key]
        rest = {k: r for k, r in rows.items() if k != new.key and (not point or r["drawn"]["point"] != point)}
        return [*scenes, mark.stands(batch, new.key)], {new.key: mark.row(new.key), **rest}
    while True:
        try:
            store.change_scenes(rid, SCENES, change, ends=(key or point, job))
            return ""
        except _RunAgain:                                  # the numbers of its lines are of the run before
            c = gathered(svc, rid)
            read = shown(store.get_blob(rid, BLOB))
            at = _slot(read, store.get_blob(rid, SCENES), rid, key, point)
            moved = _moved(new, _files([_facts(c, svc, rid, read, at[0])])) if at else None
            if moved is None:
                return "The code was changed meanwhile, so the new drawing isn't right any more."
            new = moved


def _why(asker: Asker, new: ChapterScene) -> str:
    """Why nothing new came, in the words of code: a model's notes aren't checked."""
    said = " ".join(new.notes)
    if asker.down:
        return "The AI can't be reached."
    if asker.refused:
        return NO_CALLS
    if "came back unchanged" in said:
        return "The AI drew the same again."
    if "was given up" in said:
        return "The AI found no true way to show that."
    if new.none_because:
        return "The AI found nothing here that an animation would show."
    if asker.unanswered:
        return "The AI gave no answer that can be used."
    return "The new drawing was not right when it was checked."


# ------------------------------------------------------------------ what the creator's page is told
class SceneRow(BaseModel):
    """How far the animation of one batch, or of one point, is."""
    slide: str                        # the key of its batch's slide
    point: str = ""                   # the key of the point; "": the batch
    key: str = ""                     # of the scene; "": there is none
    state: Literal["", "used", "removed", "redrawn"] = ""
    by: str = ""
    wish: str = ""                    # what was asked for in the version that stands
    undo: bool = False                # whether something can be taken back
    tag: str = ""                     # of the drawing that stands
    drawing: bool = False             # another is being drawn, or a first one
    why: str = ""                     # why the last one that was asked for brought nothing


class Scenes(BaseModel):
    """The animations of a review as its creator can change them."""
    on: bool                          # whether anything can be drawn
    left: int                         # AI calls that this may still take
    needs: int = CALLS                # what a drawing needs of them
    of: int = REDRAWS_PER_REVIEW
    scenes: list[SceneRow] = Field(default_factory=list)


def told(svc: Services | None, store: Store, rid: int, left: int) -> Scenes:
    """`svc`: None while the workspace's bundle isn't built."""
    out = Scenes(on=svc is not None and scenes_on(svc), left=left)
    found = store.get_blobs(rid, [BLOB, SCENES])
    if (read := shown(found.get(BLOB))) is None:
        return out
    slide = dict(zip((b.id for b in read.batches), kept_in(store, rid), strict=False))         # both in the order of the page
    marks, asked = store.scene_marks(rid), store.scene_requests(rid)

    def row(batch: str, point: str, s: ChapterScene | None) -> SceneRow:
        m, r = marks.get(s.key) if s else None, asked.get(s.key if s else "") or asked.get(point)
        return SceneRow(slide=slide[batch], point=point, key=s.key if s and (s.scene or m) else "", tag=_tag(s) if s else "",
                        **({"state": m["state"], "by": m["user"], "wish": m["wish"], "undo": m["before"] is not None} if m else {}),
                        drawing=bool(r) and r["state"] == "drawing", why=r["why"] if r else "")
    scenes = {(s.batch, s.point): s for s in stored_scenes(found.get(SCENES) or [], rid) if s.batch in slide}
    for ch in (ch for ch in read.chapters if ch.batch in slide):
        for p in ("", *(p.key for p in ch.points)):
            if (s := scenes.get((ch.batch, p))) is not None or p in asked:
                out.scenes.append(row(ch.batch, p, s))
    return out


