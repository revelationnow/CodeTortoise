"""The guided read as the page gets it (spec 2026-12-24-guided-read §9). Every reader's return to the page asks for it again, and of
a large change it takes seconds to make, so what was made is kept for as long as nothing it was made from has changed.

The store stamps what it was made from (`Store.stamps`). A stamp is taken before what it stands for is read, so what is kept
under one can't be older than it. Nothing here depends on who asks: whether they may, and whether the read can be shown, the
caller asks each time."""
from __future__ import annotations

import gzip
import hashlib
import json
import threading
from collections import OrderedDict
from dataclasses import dataclass

from codetortoise.guided.blobs import BLOB, SCENES
from codetortoise.guided.making import shown
from codetortoise.guided.scenes import stored_scenes
from codetortoise.guided.settling import files_of, list_unjudged
from codetortoise.guided.shapes import OpenRow, ReadView
from codetortoise.guided.view import view
from codetortoise.store import Store

MOST = 4                              # reviews whose read is kept; one of 100,000 changed lines takes some 13 MB
_FINDINGS = {"unjudged", "checklist"}            # the fields that change with what people do to findings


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


_made: OrderedDict[tuple, _Made] = OrderedDict()
_answers: dict[tuple, tuple[tuple, Answer]] = {}           # of the same reviews: the stamps it is of, and the answer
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


def answer(store: Store, rid: int, root: str) -> Answer | None:
    """The read there is, as the page gets it. None: none that this code can show."""
    key, stamps = (str(store.path), rid), store.stamps(rid)
    now = (root, stamps)
    if (kept := _answers.get(key)) is not None and kept[0] == now:
        return kept[1]
    with _lock:
        stamps = store.stamps(rid)                         # who waited finds what was made meanwhile
        now = (root, stamps)
        made = _whole(store, rid, root, stamps)
        if made is None:
            return None
        if (kept := _answers.get(key)) is not None and kept[0] == now:
            return kept[1]
        body = _joined(store, rid, root, made)
        got = Answer(gzip.compress(body, 6, mtime=0), hashlib.sha256(body).hexdigest()[:32])
        _answers[key] = now, got
        return got


def as_shown(store: Store, rid: int, root: str) -> ReadView | None:
    """The view that the page shows, for whoever says something of it."""
    with _lock:
        made = _whole(store, rid, root, store.stamps(rid))
    return ReadView.model_validate_json(_joined(store, rid, root, made)) if made is not None else None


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
