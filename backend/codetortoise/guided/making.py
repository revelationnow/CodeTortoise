"""Making a review's guided read, then its animated scenes, in the background after each full run (spec 2026-12-24-guided-read §3,
§7, 2026-12-25-animated-scenes §7), and the state the page shows meanwhile.

The state is a blob of the review, so it outlives the server. Each making has a key, kept with the state: a run that starts, or
is queued, takes the key away, and whatever is still being made for the run before then stops and is never stored. A review has
one job at most (`AiPool.reads`); one that is overtaken goes on with the read asked for last."""
from __future__ import annotations

import json
import logging
import secrets
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from codetortoise.config import Config
from codetortoise.guided.blobs import BLOB, SCENES, STATE
from codetortoise.guided.build import VERSION, Progress, ReadFailed, make_read
from codetortoise.guided.callers import callers
from codetortoise.guided.drawing import troubles
from codetortoise.guided.facts import ChapterFacts
from codetortoise.guided.model import GuidedRead, Kind
from codetortoise.guided.scenes import ChapterScene, make_scenes, scenes_on, stored_scenes, wanted
from codetortoise.llm.ledger import PIPELINE
from codetortoise.llm.replies import Asker
from codetortoise.pipeline import JobRunner, read_follows
from codetortoise.services import Services
from codetortoise.store import Rows, Store

log = logging.getLogger(__name__)
RESTARTED = "interrupted by a restart"
LOST = f"the review's run was {RESTARTED}; run the review again"

MOST_SAID = 600                       # characters of what is missing
PARTLY = "some of it couldn't be written"         # of a ready read, before what is missing and why
OF_SCENES = "the animated scenes"        # how `why` of a ready read begins when only its scenes couldn't be made
KNOWN = 256                           # reads remembered as fit to show, or not
RUN_FAILED = "the review's run failed; run the review again"


class _Told(BaseModel):
    state: Literal["off", "old", "waiting", "making", "ready", "failed"]
    why: str = ""                     # why it failed; of a ready one, what is missing (PARTLY) or couldn't be made after it
    scenes: Literal["none", "making", "ready"] = "none"    # "ready": at least one chapter has a scene


class State(_Told):
    """How far a review's guided read is. "off": its runs get none; "old": its last run had none to follow it, or
    one that this code can't show."""
    read: bool = False                # one of the review's last run is stored and can be shown, whatever `state` says
    kept: bool = False                # that one is from before: a later try failed

    def told(self, owner: bool) -> State:
        """The state as a session of the review may know it: `why` is in a server's or a model's words, for the owner alone."""
        return self if owner else self.model_copy(update={"why": ""})


class _Stored(_Told):
    key: str = ""                     # of the making it tells of; "": of none


class _Overtaken(Exception):
    """The review was run or queued again, or its read replaced: this work is for nobody."""


@dataclass
class Making:
    """The read a review's job makes, or goes on with next."""
    svc: Services
    key: str
    progress: Progress = field(default_factory=Progress)


# ------------------------------------------------------------------ the state
def _stored(store: Store, rid: int) -> _Stored | None:
    raw = store.get_blob(rid, STATE)
    return _Stored.model_validate(raw) if raw else None


def shown(raw: Any) -> GuidedRead | None:
    """A stored read, unless this code can't show it: it is of another version, or broken."""
    try:
        read = GuidedRead.model_validate(raw)
    except ValidationError:
        return None
    return read if read.version == VERSION else None


_known: dict[tuple, bool] = {}         # by the review and the stamp of its read: whether it can be shown. A page asks often
_scenes: dict[tuple, bool] = {}        # so too whether one of its batches has a scene


def has_read(store: Store, rid: int) -> bool:
    """Whether the review has a read that can be shown. One that can't counts as none, so that a new one is offered."""
    key = str(store.path), rid, store.stamps(rid).get("read")
    if (known := _known.get(key)) is None:
        if len(_known) >= KNOWN:
            _known.clear()
        raw = store.get_blob(rid, BLOB)
        known = _known[key] = shown(raw) is not None
        if raw is not None and not known:
            log.warning("the guided read of review %s can't be shown: it is of another version, or broken", rid)
    return known


def state_of(svc: Services, rid: int) -> State:
    return state_in(svc.store, rid, svc.cfg, svc)


def state_in(store: Store, rid: int, cfg: Config, svc: Services | None) -> State:
    """`state_of` for a workspace whose bundle may not be built yet (`svc` None)."""
    if store.review_mode(rid) == "changes":
        return State(state="off")
    read = has_read(store, rid)
    if not read_follows(cfg, svc):
        return State(state="off", read=read)
    s = _stored(store, rid)
    if read and (s is None or s.state == "failed"):        # the command line made it
        return State(state="ready", read=True)
    if s is None or s.state == "ready" and not read:       # also while a run goes on: nobody said that a read follows it
        return State(state="old")
    scenes = s.scenes if s.scenes == "making" else _drawn(store, rid) if read else "none"      # one may be removed since
    kept = read and s.state == "ready" and bool(s.why) and not s.why.startswith((PARTLY, OF_SCENES))
    return State(state=s.state, why=s.why, scenes=scenes, read=read, kept=kept)


def _check(store: Store, rid: int, key: str) -> None:
    s = _stored(store, rid)
    if s is None or s.key != key:
        raise _Overtaken


def _put(store: Store, rid: int, s: _Stored, puts: dict[str, Any] | None = None, check: Callable[[], None] | None = None) -> bool:
    """Stores a making's new state, with `puts`, unless it was overtaken. Whether it did; never raises, for a state that can't be
    stored changes nothing else."""
    def still() -> None:
        _check(store, rid, s.key)
        if check is not None:
            check()
    try:
        store.replace_blobs(rid, [], [], {**(puts or {}), STATE: s}, check=still)
        return True
    except _Overtaken:
        return False
    except Exception:
        log.exception("the state of review %s's guided read couldn't be stored", rid)
        return False


def _ended(store: Store, rid: int, key: str, why: str) -> _Stored:
    """What is left when a making ends without a new read: the read and scenes made before it for the same run, if any."""
    if not has_read(store, rid):
        return _Stored(state="failed", why=why, key=key)
    return _Stored(state="ready", why=why, scenes=_drawn(store, rid), key=key)


def _drawn(store: Store, rid: int) -> Literal["none", "ready"]:
    key = str(store.path), rid, store.stamps(rid).get("read")
    if (some := _scenes.get(key)) is None:
        if len(_scenes) >= KNOWN:
            _scenes.clear()
        some = _scenes[key] = _some(stored_scenes(store.get_blob(rid, SCENES) or [], rid))
    return "ready" if some else "none"


def _some(scenes: list[ChapterScene]) -> bool:
    """Whether a chapter has a scene. One for a point is its creator's alone, and a state is told to everybody."""
    return any(c.scene is not None and not c.point for c in scenes)


class Asked(BaseModel):
    """A question on why a changelist was made, which its creator can answer before the read is there."""
    cl: int
    about: Kind
    text: str
    said: str                         # what they answered; "": nothing yet


class Told(BaseModel):
    """How far the read being made is, and what it asks already."""
    step: Literal["", "reasons", "batches", "chapters", "points", "opening"]
    done: int
    of: int
    asks: list[Asked]


def progress(runner: JobRunner, rid: int) -> Told | None:
    """None: none is being made here. It lives as long as the making, which no restart outlives either."""
    if (m := runner.pool.reads.get(rid)) is None:
        return None
    p, said = m.progress, {(g["cl"], g["kind"]): g["text"] for g in runner.svc.store.reasons_given(rid) if not g["about"]}
    return Told(step=p.step, done=p.done, of=p.of,
                asks=[Asked(cl=cl, about=q.about, text=q.text, said=said.get((cl, q.about), "")) for cl, q in p.asks])


# ------------------------------------------------------------------ starting one
def start(runner: JobRunner, rid: int, user: str, anew: bool = False) -> bool:
    """Makes the read of a finished review, and then its scenes, in the AI pool. False when one is being made; `anew`: that one
    is overtaken instead, since what it is made from has changed, and what was answered for it is used again. Raises when its
    state can't be stored, or no job can be started; nothing is made then. The read there is stays, with its scenes, until the
    new one is stored."""
    store, pool = runner.svc.store, runner.pool
    if store.get_review(rid) is None:
        return False
    mine = Making(runner.svc, secrets.token_hex(8))
    with pool.lock:
        under_way = pool.reads.get(rid)
        if under_way is not None:                          # what it asks stays while the next one looks for it again
            mine.progress.asks = under_way.progress.asks
        if not anew and under_way is not None and (s := _stored(store, rid)) is not None and s.key == under_way.key:
            return False
        store.put_blob(rid, STATE, _Stored(state="making", scenes=_drawn(store, rid), key=mine.key))
        pool.reads[rid] = mine
    if under_way is not None:                              # its job was overtaken, and goes on with this one
        return True
    try:
        runner.submit_ai(rid, user, "guided", "read", lambda: _work(runner, rid))
    except Exception as e:
        with pool.lock:
            pool.reads.pop(rid, None)
        _put(store, rid, _ended(store, rid, mine.key, f"it couldn't be started: {type(e).__name__}: {e}"[:300]))
        raise
    return True


def after_run(runner: JobRunner, rid: int, broke: str = "") -> None:
    """What follows a full run; `broke`: why it broke off, if it did. Never raises: the review stands whatever becomes of its
    read."""
    store = runner.svc.store
    if runner.run_waits(rid):                              # that one has its own read
        return
    try:
        if broke:
            store.put_blob(rid, STATE, _ended(store, rid, "", f"the review's run broke off: {broke}"))
        elif store.get_review(rid)["status"] == "failed":
            store.put_blob(rid, STATE, _Stored(state="failed", why=RUN_FAILED))
        else:
            start(runner, rid, PIPELINE)
    except Exception as e:
        log.exception("the guided read of review %s couldn't be started", rid)
        try:                                               # it must not read as waiting for good
            s = _stored(store, rid)
            if s is None or s.state == "waiting":
                store.put_blob(rid, STATE, _Stored(state="failed", why=f"it couldn't be started: {type(e).__name__}: {e}"[:300]))
        except Exception:
            log.exception("the state of review %s's guided read couldn't be stored", rid)


def after_restart(store: Store, lost: Collection[int] = ()) -> int:
    """At startup: what a stopped server left waiting or being made is lost with its queue, so it ends here, and the owner can
    try again. `lost`: the reviews whose run was lost too (`pipeline.end_lost_runs`), which have to be run again first. Returns
    how many there were."""
    n = 0
    for rid in lost:
        store.put_blob(rid, STATE, _ended(store, rid, "", LOST))
        n += 1
    for rid, raw in store.blobs_named(STATE).items():
        if rid in lost:
            continue
        s = _Stored.model_validate(raw)
        if s.state in ("waiting", "making"):
            store.put_blob(rid, STATE, _ended(store, rid, "", RESTARTED))
        elif s.scenes == "making":
            store.put_blob(rid, STATE, _Stored(state="ready", why=s.why or f"{OF_SCENES}: {RESTARTED}"))
        else:
            continue
        n += 1
    return n


# ------------------------------------------------------------------ the job
def _work(runner: JobRunner, rid: int) -> None:
    """Makes the read asked for last, until no other was asked for meanwhile."""
    pool = runner.pool
    while True:
        with pool.lock:
            m = pool.reads[rid]
        try:
            _make(m.svc, rid, m.key, m.progress)
        except Exception:
            log.exception("the guided read of review %s broke off", rid)
        _leave_nothing_open(m.svc.store, rid, m.key)
        with pool.lock:
            if pool.reads[rid] is m:
                del pool.reads[rid]
                break
    try:                                                   # so that the page has them at once
        if has_read(m.svc.store, rid):
            callers(m.svc, rid)
    except Exception:
        log.exception("who calls the functions of review %s couldn't be kept", rid)


def _leave_nothing_open(store: Store, rid: int, key: str) -> None:
    """Whatever ended the work, nobody waits for it any longer."""
    try:
        s = _stored(store, rid)
        if s is not None and s.key == key and "making" in (s.state, s.scenes):
            _put(store, rid, _ended(store, rid, key, "it broke off; the server's log says why"))
    except Exception:
        log.exception("the state of review %s's guided read couldn't be read", rid)


def _make(svc: Services, rid: int, key: str, now: Progress) -> None:
    store = svc.store

    def step(said: str = "") -> None:
        _check(store, rid, key)
    try:
        read, facts = make_read(svc, rid, say=step, progress=now)
    except _Overtaken:
        return
    except Exception as e:
        if not isinstance(e, ReadFailed):
            log.exception("the guided read of review %s failed", rid)
        why = str(e) if isinstance(e, ReadFailed) else f"{type(e).__name__}: {e}"[:300]
        _put(store, rid, _ended(store, rid, key, why))
        return
    draws = scenes_on(svc) and bool(wanted(read))
    lacks = "; ".join(troubles(read))
    why = f"{PARTLY}: {lacks}"[:MOST_SAID] if lacks else ""
    if _put(store, rid, _Stored(state="ready", why=why, scenes="making" if draws else "none", key=key)) and draws:
        _draw(svc, rid, key, read, facts, step, why)


def _draw(svc: Services, rid: int, key: str, read: GuidedRead, facts: dict[str, ChapterFacts], step: Callable[[], None],
          lacks: str) -> None:
    """The scenes of the read just stored; whatever goes wrong, it stays ready. `lacks`: what is missing from the read, which goes
    before what became of its scenes."""
    from codetortoise.guided.marking import Placer, carried  # it imports this module
    from codetortoise.guided.rewriting import but_texts  # so does it
    store, asker = svc.store, Asker(svc.strong, svc.ledger, rid, store=svc.store)

    lost, mine = f"{OF_SCENES} couldn't be stored; the server's log says why", but_texts(json.loads(read.model_dump_json()))

    def same_read() -> None:
        nonlocal lost
        _check(store, rid, key)
        if but_texts(store.get_blob(rid, BLOB)) != mine:   # the command line made it
            lost = f"{OF_SCENES}: another read was stored meanwhile"
            raise _Overtaken
    try:
        there = stored_scenes(store.get_blob(rid, SCENES) or [], rid)                # its creator's, of an earlier read
        drawn = make_scenes(asker, read, facts, step, {(s.batch, s.point) for s in there})
    except _Overtaken:
        return
    except Exception as e:
        log.exception("the scenes of review %s failed", rid)
        _put(store, rid, _Stored(state="ready", why=lacks or f"{OF_SCENES}: {type(e).__name__}: {e}"[:300], key=key))
        return

    placer = Placer(facts)

    def with_creators(raw: Any, marks: Rows, asked: Rows) -> tuple[list[ChapterScene] | None, Rows, Rows]:
        all_ = {(s.batch, s.point): s for s in (*drawn, *stored_scenes(raw or [], rid))}        # what they did meanwhile stands
        return carried([*all_.values()], marks, asked, read, placer)

    def done(scenes: list[ChapterScene] | None) -> dict[str, Any]:
        some = _some(scenes or [])
        why = lacks or (f"{OF_SCENES}: {asker.stopped}" if asker.stopped and not some else "")
        return {STATE: _Stored(state="ready", why=why, scenes="ready" if some else "none", key=key)}
    try:
        with_creators(store.get_blob(rid, SCENES), store.scene_marks(rid), store.scene_requests(rid))      # out of the store's lock
        store.change_scenes(rid, SCENES, with_creators, done, same_read)
        return
    except _Overtaken:
        pass
    except Exception:
        log.exception("the scenes of review %s couldn't be stored", rid)
    _put(store, rid, _Stored(state="ready", why=lacks or lost, key=key))
