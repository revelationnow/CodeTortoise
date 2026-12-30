"""What the creator of a review does with its animations (spec 2026-12-27-issue-then-solution §5): "Use this", Remove, "Change
something", "Another idea", "Animate this point", "Show it", and Undo. All of it is for the creator alone. What others get of it is
the version that stands, and the name of whoever confirmed that.

The version that stands is always the one among the review's scenes (`blobs.SCENES`), so whoever shows, counts or comments on
them needs to know nothing of this. A mark (`Store.scene_marks`) keeps what was done, with that version and with the mark before
it, which Undo brings back. It goes by the scene's key, and holds in a read made anew while the lines of the key and of the drawing
are in the code as they were.

What is drawn on request changes nothing by itself. It waits with its request (`Store.scene_requests`), over restarts and reads
made anew as marks do, until "Show it" puts it in place for everybody at once."""
from __future__ import annotations

import logging
import secrets
from collections import Counter
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from codetortoise import linediff
from codetortoise.cparse import norm_ws
from codetortoise.guided.answers import on_messages
from codetortoise.guided.blobs import BLOB, SCENES, STATE
from codetortoise.guided.build import Change, ReadFailed, gathered
from codetortoise.guided.facts import ChapterFacts
from codetortoise.guided.keeping import as_told
from codetortoise.guided.making import shown, state_of
from codetortoise.guided.model import Batch, GuidedRead
from codetortoise.guided.scenes import (
    CALLS,
    NO_CALLS,
    OFF,
    TOO_FEW,
    ChapterScene,
    declined,
    draw,
    line_id,
    lines_of,
    redraw,
    scenes_on,
    stored_scenes,
    tag_of,
    wanted,
)
from codetortoise.guided.settling import kept_in
from codetortoise.guided.stacks import Stack
from codetortoise.llm.client import REFUSED, UNUSABLE
from codetortoise.llm.ledger import REDRAWS_PER_REVIEW, REWRITE_CALLS
from codetortoise.llm.replies import Asker
from codetortoise.pipeline import JobRunner
from codetortoise.scenes import check
from codetortoise.scenes.model import Act, Scene
from codetortoise.services import Services
from codetortoise.store import Rows, Store

log = logging.getLogger(__name__)
Do = Literal["use", "remove", "undo", "show"]
MOST_WISH = 300                       # characters of what the creator wants to see changed
JOB = "scene"                         # the kind of its jobs, which only the creator is told of

DRAWING = "It is being drawn. Wait until that is done."
BUSY = "The AI calls that are left are kept for what the AI is doing now. Try again when that is done."
OTHER = "This animation has changed meanwhile. Look at it again."
NO_READ = "There is no explanation at the moment. The new animation waits for the next one."
MAKING = "The animations are still being made. The new one waits until that is done."
ENDED = "The server was started again before the drawing was done. Ask for it once more."
BROKE = "Something went wrong while it was drawn; the server's log says what."
RERUN = "The review is being run again, so nothing was drawn."
GONE = "The code was changed, so the new drawing isn't right any more."
LOST = "What it was asked for is gone."
DOWN = "The AI can't be reached."
SAME = "The AI drew the same again."
UNTRUE = "The AI found no true way to show that."
NOTHING = "The AI found nothing here that an animation would show."
WRONG = "The new drawing was not right when it was checked."
# what each says at the start of a sentence, where there is no more room; "": it is read whole
SHORT = dict.fromkeys(REFUSED.values(), "") | {
         ENDED: "The server was started again", BROKE: "Something went wrong", RERUN: "The review is being run again",
         GONE: "The code was changed", LOST: "What it was asked for is gone", DOWN: "The AI can't be reached",
         SAME: "The AI drew the same again", UNTRUE: "The AI found no true way to show that",
         NOTHING: "The AI found nothing to show", UNUSABLE: "The AI gave no usable answer", WRONG: "The new drawing was wrong",
         NO_CALLS: "No AI calls are left for this"}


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


class Asked(BaseModel):
    """What a drawing was asked for. `batch` "": the one it belongs to isn't known in this read."""
    batch: str = ""
    point: str = ""
    user: str = ""
    wish: str = ""                    # "": another idea, or a first drawing
    own: list[str] = Field(default_factory=list)           # as `ChapterScene.own`


def _marks(raw: Rows) -> dict[str, Mark]:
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


def _lines(at: Mapping[int | None, str]) -> list[str]:
    """A file of which only these lines are known, by their numbers."""
    return [at.get(n, "") for n in range(1, max((n for n in at if n), default=0) + 1)]


class Placer:
    """Where drawings are in the code of a read. What it found it keeps: whoever asks before they take the store's lock is answered
    at once under it."""

    def __init__(self, facts: Mapping[str, ChapterFacts], same_run: GuidedRead | None = None):
        """`same_run`: a read of the run that the drawings are of too. Then a line outside its change is where the drawing has it,
        whatever became of its file since."""
        self._changed = None if same_run is None else {r.path for r in same_run.runs}
        self._files = check.Files({}, {}, {})              # all that chapters show, as they are now, with the call paths
        for f in facts.values():
            for path, (old, new) in f.texts.items():
                self._files.old[path], self._files.new[path] = old, new
            self._files.stacks += f.stacks
        self._moved: dict[str, ChapterScene | None] = {}
        self._own: dict[str, list[str]] = {}

    def moved(self, s: ChapterScene) -> ChapterScene | None:
        """As `_moved`."""
        of = s.model_dump_json()
        if of not in self._moved:
            self._moved[of] = _moved(s, self._with_own(s))
        return self._moved[of]

    def _with_own(self, s: ChapterScene) -> check.Files:
        """The files, with those outside the change as the drawing has them."""
        paths = {e.path for e in s.scene.code} - self._changed if s.scene is not None and self._changed is not None else ()
        if not paths:
            return self._files
        old, new = dict(self._files.old), dict(self._files.new)
        for path in paths:
            rows = [r for r in s.rows if s.scene.code[r.excerpt].path == path]
            old[path], new[path] = _lines({r.old: r.text for r in rows}), _lines({r.new: r.text for r in rows})
        return check.Files(old, new, {}, stacks=self._files.stacks)

    def own(self, read: GuidedRead, b: Batch) -> list[str]:
        """As `ChapterScene.own`."""
        if b.id not in self._own:
            old, new = self._files.old, self._files.new
            self._own[b.id] = lines_of(read, b, {p: (old[p], new[p]) for p in old})
        return self._own[b.id]

    def home(self, read: GuidedRead, own: Collection[str], *drawn: ChapterScene) -> str | None:
        """The batch that drawings belong to, whose changed lines were `own`: the one with most of those that they show, then with
        most of all. What else they show is another's, or nobody changed it. None: no batch has any of them."""
        on = {(r.path, r.side, n): r.part for r in read.runs for n in range(r.first, r.last + 1)}
        parts, ours = Counter[str | None](), {*own}
        for s in drawn:
            for r in s.rows if s.scene else ():
                path, side = s.scene.code[r.excerpt].path, "before" if r.new is None else "after"
                if (r.old is None) != (r.new is None) and (not ours or line_id(path, side, r.text) in ours):
                    parts[on.get((path, side, r.old or r.new))] += 1
        found = [(sum(parts[p] for p in {*b.parts}), len(ours & {*self.own(read, b)}), b.id) for b in read.batches]
        best = max(found, key=lambda f: f[:2], default=(0, 0, ""))                   # of equals the first
        return best[2] if any(best[:2]) else None


def _in_code(m: Mark, placer: Placer) -> Mark | None:
    """A mark with its drawings where their lines are now. None: it holds no longer, for a line of the drawing that stands, or of
    the first, whose key it goes by, was changed. An older version between them just can't be gone back to then."""
    chain = _chain(m)
    drawn = [placer.moved(x.drawn) for x in chain]
    if drawn[0] is None or drawn[-1] is None:
        return None
    out: Mark | None = None
    for x, d in zip(reversed(chain), reversed(drawn), strict=True):
        if d is not None:
            out = x.model_copy(update={"drawn": d, "before": out})
    return out


def _chain(m: Mark) -> list[Mark]:
    """A mark and those before it, down to the first."""
    out = [m]
    while out[-1].before is not None:
        out.append(out[-1].before)
    return out


def carried(drawn: list[ChapterScene], marks: Rows, asked: Rows, read: GuidedRead,
            placer: Placer) -> tuple[list[ChapterScene] | None, Rows, Rows]:
    """The scenes of a read, `drawn` for it, with what its creator did with those of the reads before: a version of theirs that
    still holds stands in the place of what was drawn. And the marks that are left, and what they asked for. What is on a point
    goes with the point, but a batch that couldn't be explained says nothing of its points."""
    if not marks and not asked:
        return drawn or None, marks, asked
    by, keyed = {(s.batch, s.point): s for s in drawn}, {s.key: (s.batch, s.point) for s in drawn}
    points, whole = {p.key: ch.batch for ch in read.chapters for p in ch.points}, all(ch.source != "none" for ch in read.chapters)
    batches, out, taken = {b.id: b for b in read.batches}, {}, set()
    for key, m in _marks(marks).items():
        point = m.drawn.point
        if point and point not in points:
            if not whole:
                out[key] = marks[key]
            continue
        if (now := _in_code(m, placer)) is None:
            continue
        if point:
            slot = points[point], point
        elif (slot := keyed.get(key)) is None:
            home = placer.home(read, now.drawn.own, _chain(now)[-1].drawn, now.drawn)
            slot = (home, "") if home else None
        if slot in taken:
            continue
        if slot is not None:                               # else its batch isn't in this read: it waits
            taken.add(slot)
            if not point:
                now.drawn = now.drawn.model_copy(update={"own": placer.own(read, batches[slot[0]])})
            by[slot], keyed[key] = now.stands(slot[0], key), slot
        out[key] = now.row(key)
    left = {}
    for key, r in asked.items():
        a = Asked.model_validate(r["asked"])
        if r["state"] == "failed" or a.point and a.point not in points:
            if r["state"] != "ready" or not whole:
                left[key] = r
            continue
        if r["state"] == "ready":
            now = placer.moved(ChapterScene.model_validate(r["drawn"]))
            r = r | ({"drawn": now.model_dump(mode="json")} if now else {"state": "failed", "why": GONE, "drawn": None})
        else:
            now = None
        if a.point:
            a.batch = points[a.point]
        else:
            a.batch = keyed[key][0] if key in keyed else placer.home(read, a.own, *([now] if now else [])) or ""
            a.own = placer.own(read, batches[a.batch]) if a.batch else a.own
        left[key] = r | {"asked": a.model_dump(mode="json")}
    return [*by.values()] or None, out, left


def note_lines(store: Store, rid: int) -> None:
    """Before the read of a review goes: the marks and requests that were stored without their batch's lines (`ChapterScene.own`)
    get them, for only this read can tell which these are. Whatever goes wrong, what needs the read's place goes on."""
    try:
        if store.scene_marks(rid) or store.scene_requests(rid):
            while not _note_lines(store, rid):             # something came between
                pass
    except Exception:
        log.exception("the lines that the animations of review %s belong to couldn't be noted", rid)


def _note_lines(store: Store, rid: int) -> bool:
    """The lines are worked out before the store is taken, which every request needs, and filled in under it. False, and nothing is
    noted: by then the read, or what was done with its scenes, isn't what they were worked out from."""
    def lacking(raw: Any, marks: Rows, asked: Rows) -> dict[str, str]:
        """The batches of those without lines, by the key."""
        home = {s["key"]: s["batch"] for s in raw or [] if not s.get("point")}
        home |= {k: r["asked"]["batch"] for k, r in asked.items() if r["asked"].get("batch")}
        return {k: home[k] for rows, what in ((marks, "drawn"), (asked, "asked")) for k, r in rows.items()
                if k in home and lacks(r[what])}

    def lacks(drawn: dict) -> bool:
        return not drawn.get("point") and not drawn.get("own")

    def change(raw: Any, marks: Rows, asked: Rows) -> tuple[Any, Rows, Rows] | None:
        some = lacking(raw, marks, asked)
        if store.stamps(rid).get("read") != stamp or {*some.values()} - own.keys():
            return None

        def noted(rows: Rows, what: str) -> Rows:
            return {k: r | {what: r[what] | {"own": own[some[k]]}} if k in some and lacks(r[what]) else r for k, r in rows.items()}
        done.append(True)
        return raw, noted(marks, "drawn"), noted(asked, "asked")
    stamp, read, done = store.stamps(rid).get("read"), shown(store.get_blob(rid, BLOB)), []
    some = {*lacking(store.get_blob(rid, SCENES), store.scene_marks(rid), store.scene_requests(rid)).values()}
    if read is None or not some:
        return True
    texts = _changed_texts(store, rid, {r.path for r in read.runs})
    own = dict.fromkeys(some, []) | {b.id: lines_of(read, b, texts) for b in read.batches if b.id in some}
    store.change_scenes(rid, SCENES, change)
    return bool(done)


def _changed_texts(store: Store, rid: int, paths: Collection[str]) -> dict[str, tuple[list[str], list[str]]]:
    """The old and the new lines of changed files, by the path that a read names them by: in the workspace, or in the depot."""
    paths, by = {*paths}, {}
    for f in (store.get_blob(rid, "changeset") or {}).get("files", []):
        local, depot = f["local"] or "", f["depot"]
        ends = (local[n + 1:] for n, c in enumerate(local) if c == "/")
        for path in paths & {local, depot, *ends}:         # all are under one root, so the shortest is the file itself
            if path not in by or len(local) < by[path][0]:
                by[path] = len(local), f
    return {path: (linediff.lines(f["before"]), linediff.lines(f["after"])) for path, (_, f) in by.items()}


# ------------------------------------------------------------------ what the creator does at once
def _at(scenes: list[ChapterScene], key: str) -> int:
    if (n := next((n for n, s in enumerate(scenes) if s.key == key), None)) is None:
        raise NoScene
    return n


def _asked_at(asked: Rows, batch: str, point: str) -> str | None:
    """The key of what was asked for in this place."""
    return next((k for k, r in asked.items() if (r["asked"].get("batch"), r["asked"].get("point")) == (batch, point)), None)


def act(store: Store, rid: int, key: str, do: Do, user: str, tag: str = "", step: str | None = None) -> None:
    """Confirms a scene, removes it, takes back what was done with it last, or puts what was drawn since in its place. `key`: of the
    scene, or of the request where there is none. `tag`: of the drawing that they looked at or were offered; "": they don't say.
    `step`: what was done last, as `SceneRow.step` told them. What is done already changes nothing. Raises NoScene or CantDo;
    nothing is changed then."""
    def change(raw: Any, rows: Rows, asked: Rows) -> tuple[list[ChapterScene], Rows, Rows] | None:
        scenes = stored_scenes(raw or [], rid)
        read = shown(store.get_blob(rid, BLOB)) if do == "show" else None
        if do == "show" and read is None:
            raise CantDo(NO_READ)
        if read is not None and key in asked and all(s.key != key for s in scenes):
            a = Asked.model_validate(asked[key]["asked"])
            n = next((n for n, s in enumerate(scenes) if (s.batch, s.point) == (a.batch, a.point)), None)
            if not a.batch:
                raise NoScene
            if n is None and _comes(store, rid, read, a):          # Undo has to bring that one back
                raise CantDo(MAKING)
        else:
            n = _at(scenes, key)
        now = scenes[n] if n is not None else ChapterScene(batch=a.batch, point=a.point, key=key)
        m = _marks({k: r for k, r in rows.items() if k == now.key}).get(now.key)
        done, waits = m.state if m is not None else "", _asked_at(asked, now.batch, now.point)
        if done == {"use": "used", "remove": "removed"}.get(do):
            return None
        if waits is not None and asked[waits]["state"] == "drawing":
            raise CantDo(DRAWING)
        left = {k: r for k, r in asked.items() if k != waits or r["state"] == "ready" and do != "show"}
        if do == "show":
            new = _offered(asked.get(waits or ""), tag)
            if m is not None or now.scene is not None:
                new.before = m or Mark(state="", drawn=now)
            here = now.key if new.before is not None else new.drawn.key
        else:
            new, here = _done(do, now, m, user, tag, step), key
        stands = new.stands(now.batch, here)
        scenes = [*scenes, stands] if n is None else [*scenes[:n], stands, *scenes[n + 1:]]
        rest = {k: r for k, r in rows.items() if k != here}
        return scenes, rest | ({here: new.row(here)} if new.state else {}), left
    store.change_scenes(rid, SCENES, change)


def _comes(store: Store, rid: int, read: GuidedRead, a: Asked) -> bool:
    """Whether a scene for this place is still being made, with those of its read or of the next."""
    s = store.get_blob(rid, STATE) or {}
    return "making" in (s.get("state"), s.get("scenes")) and any(
        (ch.batch, p.key if p else "") == (a.batch, a.point) for ch, p in wanted(read))


def _offered(r: dict | None, tag: str) -> Mark:
    """What waits to be put in place."""
    if r is None or r["state"] != "ready":
        raise CantDo("There is no new drawing any more.")
    a, drawn = Asked.model_validate(r["asked"]), ChapterScene.model_validate(r["drawn"])
    if tag and tag != tag_of(drawn):
        raise CantDo(OTHER)
    return Mark(state="redrawn", user=a.user, at=_now(), wish=a.wish, drawn=drawn.model_copy(update={"own": a.own}))


def _done(do: Do, now: ChapterScene, m: Mark | None, user: str, tag: str, step: str | None) -> Mark:
    """What "Use this", Remove or Undo makes of the scene that stands."""
    if tag and tag != tag_of(now) or step is not None and step != (m.at if m is not None else ""):
        raise CantDo(OTHER)
    if do == "undo":
        if m is None or m.before is None:
            raise CantDo("There is nothing to take back.")
        return m.before
    if now.scene is None:
        raise CantDo("There is no animation. Undo its removal first." if m is not None else "There is no animation.")
    if do == "use" and now.point:
        raise CantDo("Only you see this animation, so there is nothing to confirm.")
    return Mark(state="used" if do == "use" else "removed", user=user, at=_now(), drawn=now, before=m or Mark(state="", drawn=now))


# ------------------------------------------------------------------ drawn as the creator asks, in the background
def ask(runner: JobRunner, rid: int, user: str, key: str = "", point: str = "", wish: str = "") -> None:
    """Has a scene drawn again (`key`), as `wish` says or, without one, in a different way; or one for a `point` that has none. What
    stands stays, and the new one waits until "Show it". Raises NoScene or CantDo; nothing is asked for then."""
    svc, store = runner.svc, runner.svc.store
    stamp = store.stamps(rid).get("read")
    if (read := shown(store.get_blob(rid, BLOB))) is None:
        raise NoScene
    scenes = stored_scenes(store.get_blob(rid, SCENES) or [], rid)
    if point:
        batch, p = next(((ch.batch, p) for ch in read.chapters for p in ch.points if p.key == point), ("", None))
        if p is None:
            raise NoScene
        a = Asked(batch=batch, point=point, user=user)
        had = next((s for s in scenes if s.point == point), None)
        if had is not None and (had.scene is not None or had.key in store.scene_marks(rid)):
            raise CantDo("This point has an animation." if had.scene else "You removed its animation. Undo that first.")
        if p.kind == "fix" and state_of(svc, rid).scenes == "making":
            raise CantDo("The animations are still being made. This point gets one too.")
    else:
        now = scenes[_at(scenes, key)]
        if now.scene is None:
            raise CantDo("There is no animation to change.")
        a = Asked(batch=now.batch, point=now.point, user=user, wish=wish, own=now.own)
    if not scenes_on(svc):
        raise CantDo(OFF)

    def may() -> None:
        left = svc.ledger.redraws_left(rid)
        if left < CALLS:
            raise CantDo(NO_CALLS if left < REWRITE_CALLS else TOO_FEW)
        if left < CALLS + calls_kept(store, rid):
            raise CantDo(BUSY)
    job, name = secrets.token_hex(8), _asked_at(store.scene_requests(rid), a.batch, a.point) or key or point
    noted = store.ask_scene(rid, name, job, a.model_dump(mode="json"), may, stamp)
    if noted is None:                                      # its batch may have another name in the read that came
        return ask(runner, rid, user, key, point, wish)
    if not noted:
        raise CantDo(DRAWING)
    try:
        runner.submit_ai(rid, user, JOB, key or point, lambda: _work(svc, rid, name, key, point, wish, job))
    except Exception:
        store.end_scene(rid, name, job, BROKE)
        raise


def calls_kept(store: Store, rid: int) -> int:
    """How many of the calls left are for what is being drawn and written now."""
    return CALLS * sum(r["state"] == "drawing" for r in store.scene_requests(rid).values()) + \
        REWRITE_CALLS * sum(r["state"] == "writing" for r in store.text_marks(rid).values())


def after_restart(store: Store) -> int:
    """At startup: what a stopped server was drawing ends here, and says so."""
    return store.end_all_scenes(ENDED)


def _work(svc: Services, rid: int, name: str, key: str, point: str, wish: str, job: str) -> None:
    """`name`: the key of the request."""
    why = BROKE
    try:
        why = _draw(svc, rid, name, key, point, wish, job)
    except ReadFailed:
        why = RERUN
    except Exception:
        log.exception("a scene that the creator of review %s asked for", rid)
    finally:                                               # nobody waits for it any longer
        svc.store.end_scene(rid, name, job, why)


def _facts(c: Change, svc: Services, rid: int, read: GuidedRead, batch: str) -> ChapterFacts:
    """Those that the batch's chapter rests on, for what is drawn stands beside it."""
    f = c.facts(next(b for b in read.batches if b.id == batch), read.reasons, paths=True,
                answers=on_messages(svc.store.reasons_given(rid), read.batches))
    ch = next((ch for ch in read.chapters if ch.batch == batch), None)
    return as_told(ch, f) if ch is not None else f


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


def _draw(svc: Services, rid: int, name: str, key: str, point: str, wish: str, job: str) -> str:
    """Draws it and keeps it for its creator; why that brought nothing, "" when it did."""
    store = svc.store
    stamp, c = store.stamps(rid).get("read"), gathered(svc, rid)
    read = shown(store.get_blob(rid, BLOB))
    if (at := _slot(read, store.get_blob(rid, SCENES), rid, key, point)) is None:
        return LOST
    batch, had = at
    chapter, facts = next(ch for ch in read.chapters if ch.batch == batch), _facts(c, svc, rid, read, batch)
    # a kept reply would be the same drawing again
    asker = Asker(svc.strong, svc.ledger, rid, store=store, fresh=True, purpose="draw_point" if point else "redraw_scene")
    new = draw(asker, facts, chapter, next(p for p in chapter.points if p.key == point)) if point \
        else redraw(asker, facts, chapter, had, wish)
    if new.scene is None:
        return _why(asker, new)
    while not store.keep_scene(rid, name, job, new, stamp):          # the numbers of its lines are of the read before
        stamp = store.stamps(rid).get("read")
        if (read := shown(store.get_blob(rid, BLOB))) is not None:   # without one the next finds them (`carried`)
            ran, c = c.ran, gathered(svc, rid)
            placer = Placer({b.id: _facts(c, svc, rid, read, b.id) for b in read.batches}, read if c.ran == ran else None)
            if (moved := placer.moved(new)) is None:
                return GONE
            new = moved
    return ""


def _why(asker: Asker, new: ChapterScene) -> str:
    """Why nothing new came, in the words of code: a model's notes aren't checked."""
    said = " ".join(new.notes)
    if asker.trouble in REFUSED:
        return REFUSED[asker.trouble]
    if asker.down:
        return DOWN
    if asker.refused:
        return NO_CALLS
    if "came back unchanged" in said:
        return SAME
    if "was given up" in said:
        return UNTRUE
    if new.none_because:
        return NOTHING
    if asker.unanswered:
        return UNUSABLE
    return WRONG


# ------------------------------------------------------------------ what the creator's page is told
class SceneRow(BaseModel):
    """How far the animation of one batch, or of one point, is."""
    slide: str                        # the key of its batch's slide
    point: str = ""                   # the key of the point; "": the batch
    key: str = ""                     # of the scene, or of the new drawing where there is none; "": there is neither
    state: Literal["", "used", "removed", "redrawn"] = ""
    by: str = ""
    wish: str = ""                    # what was asked for in the version that stands
    undo: bool = False                # whether something can be taken back
    tag: str = ""                     # of the drawing that stands
    step: str = ""                    # what was done last, which Undo names; "": nothing
    drawing: bool = False             # another is being drawn, or a first one
    ready: str = ""                   # the tag of a new drawing that waits for "Show it"
    asked: str = ""                   # the wish of the last one that was asked for, until it stands
    why: str = ""                     # why that one brought nothing
    short: str = ""                   # the same as the start of a sentence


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
        m, name = marks.get(s.key) if s else None, _asked_at(asked, batch, point)
        r = asked.get(name or "") or {"state": "", "why": "", "asked": {}}
        ready = tag_of(ChapterScene.model_validate(r["drawn"])) if r["state"] == "ready" else ""
        why = r["why"] or (NOTHING if s and s.again and not m and declined(s) else "")
        return SceneRow(slide=slide[batch], point=point, key=s.key if s and (s.scene or m) else name if ready else "",
                        tag=tag_of(s) if s else "", drawing=r["state"] == "drawing", ready=ready, asked=r["asked"].get("wish", ""),
                        why=why, short=SHORT.get(why, why.rstrip(".")), **(
                            {"state": m["state"], "by": m["user"], "wish": m["wish"], "undo": m["before"] is not None,
                             "step": m["at"]} if m else {}))
    scenes = {(s.batch, s.point): s for s in stored_scenes(found.get(SCENES) or [], rid) if s.batch in slide}
    for ch in (ch for ch in read.chapters if ch.batch in slide):
        for p in ("", *(p.key for p in ch.points)):
            if (s := scenes.get((ch.batch, p))) is not None or _asked_at(asked, ch.batch, p) is not None:
                out.scenes.append(row(ch.batch, p, s))
    return out
