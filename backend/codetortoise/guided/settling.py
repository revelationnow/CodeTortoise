"""What a reader does with a review's slides (spec 2026-12-24-guided-read §5.3, §5.4): where a comment on a line belongs, which
batches and steps a tick or a comment can still find, and what goes to Swarm."""
from __future__ import annotations

import re
from collections.abc import Set

from codetortoise import filestore
from codetortoise.boardstore import PREFIX
from codetortoise.cparse import is_source
from codetortoise.guided.background import functions
from codetortoise.guided.blobs import BLOB, SCENES
from codetortoise.guided.drawing import _Lines, chapter_keys, own_keys
from codetortoise.guided.making import shown
from codetortoise.guided.parts import as_lines
from codetortoise.guided.scenes import stored_scenes
from codetortoise.guided.shapes import HIDDEN, FileAt, FnAt, UnjudgedRow
from codetortoise.guided.slides import People, PointMark, SlidesView, slides
from codetortoise.llm.tortoise import mentions
from codetortoise.reading import Reading, marks_seen
from codetortoise.sequence import line_maps
from codetortoise.store import Store
from codetortoise.tidy import tidy
from codetortoise.vcs.model import FileChange

KNOWN = 200                           # reads whose slides are remembered
LISTED, SAID = 20, 300                # comments in the review for Swarm, and characters of each
_HIDDEN = re.compile(HIDDEN)

Steps = dict[tuple[str, int], str]    # of a slide's scene: ("before" or "now", the step from 0) -> its sentence
_known: dict[tuple, tuple[dict[str, Steps], frozenset[str]]] = {}            # by the review and the stamp of its read


def kept_in(store: Store, rid: int) -> dict[str, Steps]:
    """The slides of the review's stored read by their key, each with the steps of its scene: what a tick or a comment finds
    again."""
    return _kept(store, rid)[0]


def present_text(store: Store, rid: int, key: str, name: str) -> str | None:
    """What the topic with this name, "The issue", says by now on the slide with this key, in the words a comment on it is known by.
    None: there is no such slide or topic, or no model wrote it."""
    if (read := shown(store.get_blob(rid, BLOB))) is None:
        return None
    batch = next((b.id for b, k in zip(read.batches, kept_in(store, rid), strict=False) if k == key), None)      # both in order
    ch = next((ch for ch in read.chapters if ch.batch == batch), None)
    t = getattr(ch, {"The issue": "issue", "The need": "issue", "The solution": "solution"}.get(name, ""), None)
    return f"{name}: {t.title}" if t is not None else None


def own_marks(store: Store, rid: int) -> frozenset[str]:
    """The keys of the marks that settle the places of the review's stored read that have no check (R34)."""
    return _kept(store, rid)[1]


def _kept(store: Store, rid: int) -> tuple[dict[str, Steps], frozenset[str]]:
    """`kept_in` and `own_marks`. Remembered, since every look at the comments or the marks may ask."""
    key = str(store.path), rid, store.stamps(rid).get("read")
    if (known := _known.get(key)) is None:
        kept, own, found = {}, frozenset(), store.get_blobs(rid, [BLOB, SCENES])
        if (made := shown(found.get(BLOB))) is not None:
            v = slides(made, stored_scenes(found.get(SCENES) or [], rid), "reviewer", People())
            own = frozenset(k for ch, key in chapter_keys(made, _Lines(made)) for k in own_keys(ch, key) if k)
            for b in v.batches:
                acts = {a: getattr(b.scene.scene, a) for a in ("before", "now")} if b.scene is not None else {}
                kept[b.key] = {(a, i): s.text for a, act in acts.items() if act for i, s in enumerate(act.steps)}
        if len(_known) >= KNOWN:
            _known.clear()
        known = _known[key] = kept, own
    return known


def marks_on(store: Store, rid: int, r: Reading) -> dict[str, dict]:
    """The marks as the page sees them: of the reading's checks, and of the places without one, which go by what is said and not
    by a line of code: none has changed."""
    marks, own = store.list_marks(rid), own_marks(store, rid)
    return {**marks_seen(r, marks), **{k: {**m, "changed": False} for k, m in marks.items() if k in own}}


def point_marks(store: Store, rid: int) -> dict[str, PointMark]:
    """What the creator did with the points, by their keys. For the creator alone."""
    return {k: PointMark(state=m["state"], user=m["user"], text=m["text"], again=m["again"])
            for k, m in store.point_marks(rid).items()}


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
def files_at(store: Store, rid: int, root: str, paths: Set[str]) -> dict[str, FileAt]:
    """Each of these files of the read with its depot path, by which comments go, and whose lines are whose. A file that neither the
    change nor a board holds keeps the path it has here. Of a changed file also where its functions are, as the boards know them."""
    root, out = root.rstrip("/") + "/", {}
    for f in filestore.listing(store, rid):
        path = f["local"].removeprefix(root) or f["depot"]
        if path in paths:
            maps = {}
            if len(set(f["cls"])) > 1 and (text := filestore.one(store, rid, f["depot"])) is not None:
                maps = line_maps(as_lines(FileChange.model_validate(text)))
            out[path] = FileAt(depot=f["depot"], cls=f["cls"], maps=maps)
    for key in ("board", *store.blob_keys(rid, PREFIX)):
        for n in (store.get_blob(rid, key) or {}).get("nodes", []):
            path = (n.get("local") or "").removeprefix(root)
            if not n.get("path") or path not in paths:
                continue
            at = out.setdefault(path, FileAt(depot=n["path"]))
            if at.cls and n.get("range") and n.get("kind", "function") == "function":
                side = "before" if (n.get("change") or {}).get("kind") == "removed" else "after"
                fn = FnAt(name=n["label"], side=side, first=n["range"][0], last=n["range"][1])
                if fn not in at.functions:                 # a node may stand on several boards
                    at.functions.append(fn)
    for at in out.values():                                # as they stand in the file: boards go by risk, untold to reviewers
        at.functions.sort(key=lambda f: (f.first, f.last, f.side, f.name))
    return {p: out.get(p) or FileAt(depot=p) for p in sorted(paths)}


def functions_in(path: str, before: str, after: str) -> list[FnAt]:
    """Every function of a changed file, for the page to name the one that is being read. `files_at` knows only those on a board."""
    return [FnAt(name=f.qualname, side=side, first=f.start_line, last=f.end_line)
            for side, text in (("before", before), ("after", after)) if is_source(path) for f in functions(path, text)]


# ------------------------------------------------------------------ findings no model judged
def _plain(title: str) -> str:
    """A finding's title for a reader who doesn't know what a TU is (T17). Explore keeps it as it is stored."""
    def files(m: re.Match) -> str:
        return f"{m[1]} file that includes it" if m[1] == "1" else f"{m[1]} files that include it"
    return re.sub(r"\b([\d,]+) TUs?\b", files, tidy(title))


def unjudged(store: Store, rid: int, root: str, held: Set[str]) -> list[UnjudgedRow]:
    """The high and medium findings that no model has judged, and whose check isn't among those `held` by a chapter (§5.3). How far
    a changed header reaches is one that has no check at all, so no chapter gets it."""
    root, out = root.rstrip("/") + "/", []
    checks = {k["finding"]: k["key"] for k in (store.get_blob(rid, "reading") or {}).get("checks", []) if k.get("finding")}
    for f in store.list_findings(rid):
        key = checks.get(f.id)
        if f.verdict is None and f.severity in ("high", "medium") and not f.sink and key not in held:
            at = next((e for e in f.evidence if e.file and e.line), None) or next((e for e in f.evidence if e.file), None)
            out.append(UnjudgedRow(
                at=f"unjudged-{len(out) + 1}", finding=f.id, text=_plain(f.title),
                path=at.file.removeprefix(root) if at else "", line=at.line if at else None,
                checks=[key] if key else [], state=f.state))
    return out


def _line_of(a: dict, files: dict[str, FileAt]) -> tuple[str, str, int] | None:
    """The line of the read that a comment is on: its path, side and number there. None: there is none (`lineOf` of anchors.ts)."""
    depot, cl, side, line = a.get("path") or a.get("depot"), a.get("cl"), a.get("side"), a.get("line")
    path = next((p for p, f in files.items() if f.depot == depot), None)
    if path is None or side not in ("new", "old") or not isinstance(line, int):
        return None
    f = files[path]
    if cl is not None:
        if cl not in f.cls:
            return None
        if (maps := f.maps.get(cl)) is not None:
            line = next((line - m + n for m, n, k in getattr(maps, side) if m <= line < m + k), None)
        elif len(f.cls) != 1:
            return None
    return None if line is None else (path, side, line)


# ------------------------------------------------------------------ the review for Swarm
def quiet(text: str) -> str:
    """What a model, code or a changelist's author wrote, for a comment in Swarm: an `@name` in it notifies nobody, and no words
    in it hide where a link leads. Only spaces are added, so the owner reads beforehand what is posted. Names may count in code
    too; links don't, between backticks, as long as it is sure where those end."""
    text = re.sub(r"@(?=\S)", "@ ", text)
    spans = text.split("`") if text.count("`") % 2 == 0 and not re.search(r"``|\\`", text) else [text]
    for i in range(0, len(spans), 2):
        spans[i] = re.sub(r"<(?=[A-Za-z/!?])", "< ", re.sub(r"\](?=[(\[:])", "] ", spans[i]))
    return "`".join(spans)


def told(text: str) -> str:
    """On one line, with every character to be seen."""
    return quiet(_HIDDEN.sub(lambda m: f"‹U+{ord(m[0]):04X}›", " ".join(text.split())))


def _said_on(c: dict, v: SlidesView | None) -> str | None:
    """What a comment is on, in the words of the page, if there is one; None: something the reviewers aren't shown there."""
    a, kind = c["anchor"], c["anchor_kind"]
    if kind == "review":
        return "On the whole review"
    if kind in ("batch", "scene"):
        b = next((b for b in (v.batches if v else []) if b.key == a["key"]), None)
        topic = a["text"].partition(":")[0] if kind == "batch" else "the animation"
        if b is None:
            return a.get("title") or "On an earlier batch"
        return f"{b.short}, {topic[:1].lower()}{topic[1:]}" if topic else b.short
    if kind == "file":
        return str(a.get("path") or "a file").rpartition("/")[2]
    if kind != "line" or a.get("question"):
        return None
    name = str(a.get("path") or a.get("depot") or "a file").rpartition("/")[2]
    path, side, line = _line_of(a, v.files if v else {}) or (name, a.get("side"), a.get("line"))
    return f"{path}, {'old ' if side == 'old' else ''}line {line}" if line else path


def own_comments(v: SlidesView | None, user: str, comments: list[dict]) -> list[str]:
    """The open comments of `user`, as a paragraph, if there are any. Not what others wrote, nor what is said of a finding or a
    check; a question to the AI isn't for Swarm."""
    said = [f"{on}: {body if len(body) <= SAID else body[:SAID - 1] + '…'}" for c in comments
            if c["author"] == user and c["parent_id"] is None and not c["resolved"] and not mentions(c["body"])
            and (on := _said_on(c, v)) is not None and (body := " ".join(c["body"].split()))]
    more = len(said) - LISTED
    rows = [told(r) for r in said[:LISTED]] + ([f"and {more} more"] if more > 0 else [])
    return ["\n- ".join([f"Open comments by {told(user)}:", *rows])] if rows else []


def summary(v: SlidesView, user: str, comments: list[dict]) -> str:
    """The review that `user` posts to Swarm (spec 2026-12-27-issue-then-solution §4): the headline, which is the AI's and says so,
    which batches they marked, and their own open comments. Nothing of a finding, a check or a verdict."""
    mine, n = [b.short for b in v.batches if user in b.reviewed_by], len(v.batches)
    batches = f"{n} batch{'es' * (n != 1)}"
    marks = (f"{user} has marked none of the {batches} as reviewed." if not mine
             else f"Reviewed by {user}: all {batches}." if len(mine) == n and n > 1
             else f"Reviewed by {user}, {len(mine)} of {batches}: {'; '.join(mine)}.")
    return "\n\n".join([f"Written by AI: {told(v.headline)}", told(marks), *own_comments(v, user, comments)])
