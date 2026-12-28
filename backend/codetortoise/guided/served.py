"""The guided read as the page gets it (spec 2026-12-24-guided-read §9). Every reader's return to the page asks for it again, and of
a large change it takes seconds to make, so what was made is kept for as long as nothing it was made from has changed.

The store stamps what it was made from (`Store.stamps`). A stamp is taken before what it stands for is read, so what is kept
under one can't be older than it. Whether somebody may have it, and whether the read can be shown, the caller asks each time.

The slides are another answer for the review's creator than for a reviewer (`Role`). Each is kept under its own role, and a
reviewer's is made without looking at findings, marks or points at all, so that nothing of these can be in it or be told by
when it changes."""
from __future__ import annotations

import gzip
import hashlib
import json
import threading
from collections import OrderedDict
from contextlib import suppress
from dataclasses import dataclass, replace

from codetortoise.guided.blobs import BLOB, SCENES
from codetortoise.guided.making import State, shown
from codetortoise.guided.model import Also
from codetortoise.guided.scenes import stored_scenes
from codetortoise.guided.settling import files_at, files_of, list_unjudged, marks_on, unjudged
from codetortoise.guided.shapes import OpenRow, ReadView
from codetortoise.guided.slides import Added, Own, People, Role, SlidesView, added, halves, held_by, paths_added, paths_of
from codetortoise.guided.view import view
from codetortoise.llm.chapter_prompt import label_of
from codetortoise.reading import Reading
from codetortoise.store import Store

MOST = 4                              # reviews whose read is kept; one of 100,000 changed lines takes some 13 MB
_FINDINGS = {"unjudged", "checklist"}            # the fields that change with what people do to findings
_OF_READ = ("read", "code", "findings")          # the stamps of what `ReadView` is made from
_OF_SLIDES = ("read", "code")                    # and those of what everybody gets of the slides,
_OF_ADDED: dict[Role, tuple[str, ...]] = {"creator": ("findings", "marks"), "reviewer": ()}      # and of what is added to it
_NOTHING = b'"points":null,"more":null'                 # what is added to a slide for a reviewer


@dataclass
class _Made:
    stamps: tuple
    rest: bytes                       # the view as JSON, all but `_FINDINGS`
    checklist: list[OpenRow]          # without the findings


@dataclass
class Answer:
    zipped: bytes                     # as most browsers get it
    tag: str                          # of what it says, so it holds in another process or version too

    def body(self) -> bytes:
        return gzip.decompress(self.zipped)


@dataclass(frozen=True)
class _Slides:
    now: tuple | None                 # what `answer` is of: `made_of`, then the stamps of `_OF_ADDED`, then that of the ticks
    made_of: tuple                    # what the next four are of
    rest: bytes                       # the view as JSON, all but its files and slides
    each: list[tuple[str, bytes]]     # the slides, by their keys, without who reviewed them and what the creator alone gets
    paths: set[str]                   # the files that these name
    own: tuple[list[Own], set[str]] | None       # for the creator: what their part is made from, and the checks the slides hold
    added: list[bytes]                # the creator's part of each slide, as the rest of its JSON
    named: set[str]                   # the files that `paths` and `added` name
    files: tuple[set[str], bytes]     # `files` as JSON, and which it is of
    answer: Answer


_made: OrderedDict[tuple, _Made] = OrderedDict()
_answers: dict[tuple, tuple[tuple, Answer]] = {}           # of the same reviews: the stamps it is of, and the answer
_slides: OrderedDict[tuple, _Slides] = OrderedDict()       # by the review and the role
_lock = threading.Lock()                         # readers who come at once wait for one of them to make it


def _whole(store: Store, rid: int, root: str, stamps: dict[str, str]) -> _Made | None:
    """The part no finding changes. The caller holds the lock."""
    key, now = (str(store.path), rid), (root, stamps.get("read"), stamps.get("code"))
    if (made := _made.get(key)) is None or made.stamps != now:
        _made.pop(key, None)
        _answers.pop(key, None)
        found = store.get_blobs(rid, [BLOB, SCENES])
        if (read := shown(found.get(BLOB))) is None:
            return None
        v = view(read, stored_scenes(found.get(SCENES) or [], rid))
        v.files = files_of(store, rid, root, v)
        made = _made[key] = _Made(now, v.model_dump_json(by_alias=True, exclude=_FINDINGS).encode(), v.checklist)
        while len(_made) > MOST:
            _answers.pop(_made.popitem(last=False)[0], None)
    _made.move_to_end(key)
    return made


def _joined(store: Store, rid: int, root: str, made: _Made) -> bytes:
    v = ReadView.model_construct(unjudged=[], checklist=list(made.checklist))
    list_unjudged(store, rid, root, v)
    rows = {name: [r.model_dump(by_alias=True) for r in getattr(v, name)] for name in sorted(_FINDINGS)}
    return made.rest[:-1] + b"," + json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()[1:]


def _stamps(store: Store, rid: int) -> dict[str, str]:
    return {what: stamp for what, stamp in store.stamps(rid).items() if what in _OF_READ}


def packed(body: bytes) -> Answer:
    return Answer(gzip.compress(body, 6, mtime=0), hashlib.sha256(body).hexdigest()[:32])


def answer(store: Store, rid: int, root: str) -> Answer | None:
    """The read there is, as the page gets it. None: none that this code can show."""
    key, now = (str(store.path), rid), (root, _stamps(store, rid))
    if (kept := _answers.get(key)) is not None and kept[0] == now:
        return kept[1]
    with _lock:
        stamps = _stamps(store, rid)                       # who waited finds what was made meanwhile
        now = (root, stamps)
        made = _whole(store, rid, root, stamps)
        if made is None:
            return None
        if (kept := _answers.get(key)) is not None and kept[0] == now:
            return kept[1]
        got = packed(_joined(store, rid, root, made))
        _answers[key] = now, got
        return got


# ------------------------------------------------------------------ the slides
def slides_answer(store: Store, rid: int, root: str, role: Role, notes: list[str]) -> Answer | None:
    """The slides as this role gets them; any but the creator's gets a reviewer's. `notes`: from `state_notes`. None: there is no
    read that this code can show. When somebody settles a check, only the creator's part of the slides is made again."""
    role = "creator" if role == "creator" else "reviewer"
    key = str(store.path), rid, role

    def stamped() -> tuple[tuple, tuple]:
        stamps = store.stamps(rid)
        made_of = (root, tuple(notes), *(stamps.get(s) for s in _OF_SLIDES))
        return made_of, (*made_of, *(stamps.get(s) for s in _OF_ADDED[role]), stamps.get("ticks"))
    if (had := _slides.get(key)) is not None and had.now == stamped()[1]:
        with suppress(KeyError):                           # another reader's may just have pushed it out
            _slides.move_to_end(key)
        return had.answer
    with _lock:
        made_of, now = stamped()                           # who waited finds what was made meanwhile
        had = _slides.get(key)
        if had is None or had.made_of != made_of:
            _slides.pop(key, None)
            if (had := _whole_slides(store, rid, role, notes, made_of)) is None:
                return None
        if had.now != now:
            if role == "creator" and (had.now is None or had.now[:-1] != now[:-1]):
                had = _with_added(store, rid, root, had)
            if had.files[0] != had.named:
                files = {p: f.model_dump(by_alias=True) for p, f in files_at(store, rid, root, had.named).items()}
                had = replace(had, files=(had.named, _json(files)))
            _slides[key] = had = replace(had, now=now, answer=_with_ticks(store, rid, had))
            while len(_slides) > 2 * MOST:
                _slides.popitem(last=False)
        _slides.move_to_end(key)
        return had.answer


def as_shown(store: Store, rid: int, root: str, notes: list[str]) -> SlidesView | None:
    """The slides as a reviewer has them, for whoever says something of the review to others."""
    got = slides_answer(store, rid, root, "reviewer", notes)
    return SlidesView.model_validate_json(got.body()) if got is not None else None


def _whole_slides(store: Store, rid: int, role: Role, notes: list[str], made_of: tuple) -> _Slides | None:
    """The part that stays while people settle checks. Nothing of the findings or marks is read here."""
    found = store.get_blobs(rid, [BLOB, SCENES])
    if (read := shown(found.get(BLOB))) is None:
        return None
    v, own = halves(read, stored_scenes(found.get(SCENES) or [], rid), role, People(notes=notes))
    paths = paths_of(v)
    each = [(b.key, b.model_dump_json(by_alias=True, exclude={"reviewed_by", *Added.model_fields}).encode()) for b in v.batches]
    rest = v.model_dump_json(by_alias=True, exclude={"batches", "files"}).encode()
    return _Slides(now=None, made_of=made_of, rest=rest, each=each, paths=paths,
                   own=(own, held_by(read)) if role == "creator" else None, added=[_NOTHING] * len(each), named=paths,
                   files=(set(), b"{}"), answer=Answer(b"", ""))


def _with_added(store: Store, rid: int, root: str, had: _Slides) -> _Slides:
    """With the creator's part as the findings and marks are now."""
    own, held = had.own
    parts = added(own, _of_creator(store, rid, root, held))
    return replace(had, added=[a.model_dump_json(by_alias=True).encode()[1:-1] for a in parts],
                   named=had.paths.union(*map(paths_added, parts)))


def _of_creator(store: Store, rid: int, root: str, held: set[str]) -> People:
    """What only the creator's slides are made from. `held`: from `held_by`."""
    r = Reading.model_validate(store.get_blob(rid, "reading") or {})
    return People(marked={k for k, m in marks_on(store, rid, r).items() if not m["changed"]},
                  unjudged=unjudged(store, rid, root, held),
                  checks={k.key: Also(check=k.key, kind=k.kind, text=k.text, path=k.path, line=k.line, label=label_of(k))
                          for k in r.checks})


def _with_ticks(store: Store, rid: int, s: _Slides) -> Answer:
    who = store.all_ticks(rid, "batch")
    batches = [b[:-1] + b"," + more + b',"reviewed_by":' + _json(who.get(key, [])) + b"}"
               for (key, b), more in zip(s.each, s.added, strict=True)]
    return packed(s.rest[:-1] + b',"files":' + s.files[1] + b',"batches":[' + b",".join(batches) + b"]}")


def _json(what: object) -> bytes:
    return json.dumps(what, ensure_ascii=False, separators=(",", ":")).encode()


def state_notes(state: State) -> list[str]:
    """What everybody is told of how far the review's explanation is: by code, without why something failed."""
    if state.state in ("waiting", "making"):
        return ["A new explanation is being written. Until it is ready, this is the one before."]
    if state.state == "off":
        return ["No model writes explanations here now. This is the last one."]
    return ["A later try to explain this review failed. This is the one before."] * state.kept + \
        ["The animations are still being made."] * (state.scenes == "making")


# ------------------------------------------------------------------ what a browser asks
def knows(header: str | None, tag: str) -> bool:
    """Whether an `If-None-Match` names this answer."""
    names = [t.strip().removeprefix("W/") for t in (header or "").split(",")]
    return "*" in names or f'"{tag}"' in names


def unzips(header: str | None) -> bool:
    """Whether an `Accept-Encoding` takes gzip."""
    for one in (header or "").lower().split(","):
        name, _, q = one.partition(";")
        if name.strip() in ("gzip", "*"):
            try:
                return float(q.strip().removeprefix("q=") or 1) > 0
            except ValueError:
                return False
    return False
