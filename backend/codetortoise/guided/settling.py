"""What a reader does with the guided read (spec 2026-12-24-guided-read §5.3, §5.4): where a comment on a line belongs, what
is still open, and which batches and steps a tick or a comment can still find."""
from __future__ import annotations

import re
from collections.abc import Set

from codetortoise import filestore
from codetortoise.boardstore import PREFIX
from codetortoise.cparse import is_source
from codetortoise.guided.background import functions
from codetortoise.guided.blobs import BLOB, SCENES
from codetortoise.guided.drawing import _Lines, chapter_keys, own_keys, where
from codetortoise.guided.making import shown
from codetortoise.guided.parts import as_lines
from codetortoise.guided.scenes import stored_scenes
from codetortoise.guided.shapes import HIDDEN, ChapterView, FileAt, FnAt, OpenRow, PlaceRow, ReadView, UnjudgedRow
from codetortoise.guided.slides import People, slides
from codetortoise.guided.view import view
from codetortoise.reading import Reading, marks_seen
from codetortoise.sequence import line_maps
from codetortoise.store import Store
from codetortoise.tidy import tidy
from codetortoise.vcs.model import FileChange

KNOWN = 200                           # reads whose chapters are remembered
KEPT = 4000                           # characters of the words it is about that a comment keeps
LISTED = 10                           # open things named in the summary for Swarm
VERDICT = {"copes": "Copes", "ignores": "Ignores it", "side_effect": "Side effect", "unclear": "Unclear"}       # as on the page
_HIDDEN = re.compile(HIDDEN)

Steps = dict[tuple[str, int], str]    # of a chapter's scene: ("before" or "now", the step from 0) -> its sentence
_known: dict[tuple, tuple[dict[str, Steps], frozenset[str]]] = {}            # by the review and the stamp of its read


def kept_in(store: Store, rid: int) -> dict[str, Steps]:
    """The slides of the review's stored read by their key, and its chapters by theirs, each with the steps of its scene: what a
    tick or a comment finds again."""
    return _kept(store, rid)[0]


def own_marks(store: Store, rid: int) -> frozenset[str]:
    """The keys of the marks that settle the places of the review's stored read that have no check (R34)."""
    return _kept(store, rid)[1]


def _kept(store: Store, rid: int) -> tuple[dict[str, Steps], frozenset[str]]:
    """`kept_in` and `own_marks`. Remembered, since every look at the comments or the marks may ask."""
    key = str(store.path), rid, store.stamps(rid).get("read")
    if (known := _known.get(key)) is None:
        chapters, own, found = {}, frozenset(), store.get_blobs(rid, [BLOB, SCENES])
        if (made := shown(found.get(BLOB))) is not None:
            drawn = stored_scenes(found.get(SCENES) or [], rid)
            v = view(made, drawn)
            own = frozenset(k for ch, key in chapter_keys(made, _Lines(made)) for k in own_keys(ch, key) if k)
            for ch in (*v.chapters, *slides(made, drawn, "reviewer", People()).batches):
                acts = {a: getattr(ch.scene.scene, a) for a in ("before", "now")} if ch.scene is not None else {}
                chapters[ch.key] = {(a, i): s.text for a, act in acts.items() if act for i, s in enumerate(act.steps)}
        if len(_known) >= KNOWN:
            _known.clear()
        known = _known[key] = chapters, own
    return known


def marks_on(store: Store, rid: int, r: Reading) -> dict[str, dict]:
    """The marks as the page sees them: of the reading's checks, and of the places without one, which go by what is said and not
    by a line of code: none has changed."""
    marks, own = store.list_marks(rid), own_marks(store, rid)
    return {**marks_seen(r, marks), **{k: {**m, "changed": False} for k, m in marks.items() if k in own}}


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
    return files_at(store, rid, root, _paths(v))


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
    return {p: out.get(p) or FileAt(depot=p) for p in sorted(paths)}


def functions_in(path: str, before: str, after: str) -> list[FnAt]:
    """Every function of a changed file, for the page to name the one that is being read. `files_at` knows only those on a board."""
    return [FnAt(name=f.qualname, side=side, first=f.start_line, last=f.end_line)
            for side, text in (("before", before), ("after", after)) if is_source(path) for f in functions(path, text)]


# ------------------------------------------------------------------ what is still open
def _plain(title: str) -> str:
    """A finding's title for a reader who doesn't know what a TU is (T17). Explore keeps it as it is stored."""
    def files(m: re.Match) -> str:
        return f"{m[1]} file that includes it" if m[1] == "1" else f"{m[1]} files that include it"
    return re.sub(r"\b([\d,]+) TUs?\b", files, tidy(title))


def list_unjudged(store: Store, rid: int, root: str, v: ReadView) -> None:
    """Lists them (`unjudged`) at the end of the page."""
    v.unjudged += unjudged(store, rid, root, {k for r in v.checklist for k in r.checks})
    first = sum(r.kind == "place" for r in v.checklist)
    v.checklist[first:first] = [OpenRow(n=0, kind="unjudged", **u.model_dump(include={"at", "text", "path", "line", "checks"}))
                                for u in v.unjudged]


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


def _cut(text: str) -> str:
    """The words of the page that a comment keeps, as its `cut` makes them (frontend/src/lib/anchors.ts): so long at most, in the
    units a browser counts, and no half of a character."""
    raw = text.encode("utf-16-le", "surrogatepass")
    kept = raw[:KEPT * 2].decode("utf-16-le", "surrogatepass")
    if len(raw) > KEPT * 2 and "\ud800" <= kept[-1] <= "\udbff":
        kept = kept[:-1]
    return re.sub("[\ud800-\udfff]", "\ufffd", kept)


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


def left_open(v: ReadView, settled: Set[str], comments: list[dict]) -> tuple[list[OpenRow], list[dict]]:
    """What is open: rows, and the comments awaiting an answer that ask about none of those. `leftOpen` of
    frontend/src/guided/end.ts says the same on the page; both go through the cases of backend/tests/guided_open.json."""
    roots = [c for c in comments if c["parent_id"] is None]
    ch_of = {**{ch.n: ch for ch in v.chapters}, **{-1 - i: ch for i, ch in enumerate(v.unlisted)}}

    def asked_on(ch: ChapterView, text: str) -> list[dict]:
        """What came of a question, or of what is said of a place: under it, or at a line, which keeps the batch too."""
        words = _cut(text)
        return [c for c in roots if (a := c["anchor"]) is not None and (
            c["anchor_kind"] == "batch" and (a.get("key"), a.get("text")) == (ch.key, words)
            or c["anchor_kind"] == "line" and a.get("question") == words and (a.get("batch") or ch.key) == ch.key)]

    def asked_at(ch: ChapterView, p: PlaceRow) -> list[dict]:
        """Of those at a line only its own lines count: another place in the batch can say the same."""
        rows = {(p.path, *(("old", r.old) if r.new is None or r.mark == "del" else ("new", r.new))): _cut(r.text) for r in p.rows}

        def here(a: dict) -> bool:
            at = _line_of(a, v.files)
            return at in rows and (not isinstance(a.get("text"), str) or a["text"] == rows[at])
        return [c for c in asked_on(ch, p.text) if c["anchor_kind"] != "line" or here(c["anchor"])]

    rows, above = [], set()
    for r in v.checklist:
        asked = []
        if r.kind == "question":
            asked = asked_on(ch_of[r.n], r.text)
        elif r.kind == "place":
            ch = ch_of[r.n]
            asked = next(asked_at(ch, p) for g in ch.groups for s in g.sets for p in s.places if p.at == r.at)
        if r.checks:
            is_open = not settled >= set(r.checks)
        elif r.kind == "unjudged":
            is_open = next(u for u in v.unjudged if u.at == r.at).state == "open"
        else:                                              # talk is all that can settle one without checks
            is_open = not asked or any(not c["resolved"] for c in asked)
        if is_open:
            rows.append(r)
            above |= {c["id"] for c in asked}
    return rows, [c for c in roots if not c["resolved"] and c["id"] not in above]


def quiet(text: str) -> str:
    """What a model, code or a changelist's author wrote, for a comment in Swarm: an `@name` in it notifies nobody, and no words
    in it hide where a link leads. Only spaces are added, so the owner reads beforehand what is posted. Names may count in code
    too; links don't, between backticks, as long as it is sure where those end."""
    text = re.sub(r"@(?=\S)", "@ ", text)
    spans = text.split("`") if text.count("`") % 2 == 0 and not re.search(r"``|\\`", text) else [text]
    for i in range(0, len(spans), 2):
        spans[i] = re.sub(r"<(?=[A-Za-z/!?])", "< ", re.sub(r"\](?=[(\[:])", "] ", spans[i]))
    return "`".join(spans)


def summary(v: ReadView, settled: Set[str], comments: list[dict]) -> str:
    """The headline and what is still open, as the end of the page lists it; `settled`: the checks somebody marked. Of comments
    only their number: what people wrote here stays here."""
    def told(text: str) -> str:
        return _HIDDEN.sub(lambda m: f"‹U+{ord(m[0]):04X}›", " ".join(text.split()))

    def line(r: OpenRow) -> str:
        name = f"{VERDICT[r.verdict]}: " if r.verdict else "Not judged: " if r.kind == "unjudged" else r.asks and f"{r.asks} "
        done = len(settled & set(r.checks)) if r.kind == "also" else 0
        return quiet(name + told(r.text) + (f" ({told(where(r.path, r.line))})" if r.path else "")
                     + (f" ({done} of {len(r.checks)} checked)" if done else ""))
    left, comments_left = left_open(v, settled, comments)
    rows = [line(r) for r in left]
    more, waiting = len(rows) - LISTED, len(comments_left)
    rows = rows[:LISTED] + ([f"and {more} more"] if more > 0 else [])
    if waiting:
        rows.append(f"{waiting} comment{'s' * (waiting != 1)} awaiting an answer")
    left_text = "Still open:\n" + "\n".join(f"- {r}" for r in rows) if rows else "Nothing is left open."
    return f"{quiet(told(v.headline))}\n\n{left_text}"
