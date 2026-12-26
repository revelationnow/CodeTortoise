"""What a reader does with the guided read (spec 2026-12-24-guided-read §5.3, §5.4): where a comment on a line belongs, what
is still open, and which batches and steps a tick or a comment can still find."""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Collection

from codetortoise import filestore
from codetortoise.boardstore import PREFIX
from codetortoise.guided.blobs import BLOB, SCENES
from codetortoise.guided.making import shown
from codetortoise.guided.parts import as_lines
from codetortoise.guided.scenes import stored_scenes
from codetortoise.guided.shapes import HIDDEN, ChapterView, FileAt, OpenRow, QuestionRow, ReadView
from codetortoise.guided.view import view, where
from codetortoise.sequence import line_maps
from codetortoise.store import Store
from codetortoise.vcs.model import FileChange

KNOWN = 200                           # reads whose chapters are remembered
LISTED = 10                           # open things named in the summary for Swarm
VERDICT = {"copes": "Copes", "ignores": "Ignores it", "side_effect": "Side effect", "unclear": "Unclear"}       # as on the page
_HIDDEN = re.compile(HIDDEN)

Steps = dict[tuple[str, int], str]    # of a chapter's scene: ("before" or "now", the step from 0) -> its sentence
_known: dict[bytes, dict[str, Steps]] = {}                 # by the hash of a stored read and its scenes


def kept_in(store: Store, rid: int) -> dict[str, Steps]:
    """The chapters of the review's stored read by their key, each with the steps of its scene: what a tick or a comment finds
    again. Remembered, since every look at the comments may ask."""
    read, scenes = store.blob_text(rid, BLOB), store.blob_text(rid, SCENES)
    if read is None:
        return {}
    digest = hashlib.sha256(json.dumps([read, scenes]).encode()).digest()
    if (known := _known.get(digest)) is None:
        known = {}
        if (made := shown(json.loads(read))) is not None:
            for ch in view(made, stored_scenes(json.loads(scenes or "[]"), rid)).chapters:
                acts = {a: getattr(ch.scene.scene, a) for a in ("before", "now")} if ch.scene is not None else {}
                known[ch.key] = {(a, i): s.text for a, act in acts.items() if act for i, s in enumerate(act.steps)}
        if len(_known) >= KNOWN:
            _known.clear()
        _known[digest] = known
    return known


def with_gone(store: Store, rid: int, comments: list[dict]) -> list[dict]:
    """The comments as readers get them: one on a scene says whether its step is `gone`."""
    on_scenes = [c for c in comments if c["anchor_kind"] == "scene"]
    if on_scenes:
        known = kept_in(store, rid)
        for c in on_scenes:
            a = c["anchor"]
            c["gone"] = known.get(a["key"], {}).get((a["act"], a["step"])) != a["text"]
    return comments


# ------------------------------------------------------------------ where the read's files are
def _paths(v: ReadView) -> set[str]:
    chapters = [*v.chapters, *v.unlisted]
    places = [p for c in chapters for s in (*(s for g in c.groups for s in g.sets), *c.loose) for p in s.places]
    return {x.path for x in (*(c for ch in chapters for g in ch.groups for c in g.code), *places,
                             *(c for ch in chapters for d in ch.why.disputes for c in d.code),
                             *(f for ch in chapters for f in ch.changes), *v.stray)} - {""}


def files_of(store: Store, rid: int, root: str, v: ReadView) -> dict[str, FileAt]:
    """Each file of the read with its depot path, by which comments go, and whose lines are whose. A file that neither the
    change nor a board holds keeps the path it has here."""
    root = root.rstrip("/") + "/"
    paths, out = _paths(v), {}
    for f in filestore.listing(store, rid):
        path = f["local"].removeprefix(root) or f["depot"]
        if path in paths:
            maps = {}
            if len(set(f["cls"])) > 1 and (text := filestore.one(store, rid, f["depot"])) is not None:
                maps = line_maps(as_lines(FileChange.model_validate(text)))
            out[path] = FileAt(depot=f["depot"], cls=f["cls"], maps=maps)
    if paths - out.keys():
        for key in ("board", *store.blob_keys(rid, PREFIX)):
            for n in (store.get_blob(rid, key) or {}).get("nodes", []):
                path = (n.get("local") or "").removeprefix(root)
                if n.get("path") and path in paths and path not in out:
                    out[path] = FileAt(depot=n["path"])
    return {p: out.get(p) or FileAt(depot=p) for p in sorted(paths)}


# ------------------------------------------------------------------ what is still open
def _asked_and_answered(ch: ChapterView, q: QuestionRow, roots: list[dict]) -> bool:
    """Whether people talked about a question and every such comment is resolved: all that can settle one without checks."""
    on = [c for c in roots if (c["anchor_kind"], c["anchor"].get("key"), c["anchor"].get("text")) == ("batch", ch.key, q.text)
          or c["anchor_kind"] == "line" and c["anchor"].get("question") == q.text and c["anchor"].get("batch", ch.key) == ch.key]
    return bool(on) and all(c["resolved"] for c in on)


def summary(v: ReadView, settled: Collection[str], comments: list[dict]) -> str:
    """The headline and what is still open, as the end of the page lists it; `settled`: the checks somebody marked. Of comments
    only their number: what people wrote here stays here."""
    def told(text: str) -> str:
        return _HIDDEN.sub(lambda m: f"‹U+{ord(m[0]):04X}›", " ".join(text.split()))
    roots = [c for c in comments if c["parent_id"] is None]
    ch_of = {**{ch.n: ch for ch in v.chapters}, **{-1 - i: ch for i, ch in enumerate(v.unlisted)}}

    def is_open(r: OpenRow) -> bool:
        if r.checks:
            return not settled >= set(r.checks)
        return not _asked_and_answered(ch_of[r.n], next(q for q in ch_of[r.n].questions if q.at == r.at), roots)
    rows = [f"{VERDICT[r.verdict] + ': ' if r.verdict else ''}{told(r.text)}{f' ({told(where(r.path, r.line))})' if r.path else ''}"
            for r in v.checklist if is_open(r)]
    more, waiting = len(rows) - LISTED, sum(not c["resolved"] for c in roots)
    rows = rows[:LISTED] + ([f"and {more} more"] if more > 0 else [])
    if waiting:
        rows.append(f"{waiting} comment{'s' * (waiting != 1)} awaiting an answer")
    left = "Still open:\n" + "\n".join(f"- {r}" for r in rows) if rows else "Nothing is left open."
    return f"{told(v.headline)}\n\n{left}"
