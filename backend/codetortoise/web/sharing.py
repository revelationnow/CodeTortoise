"""What a reviewer gets of a review (spec 2026-12-27-issue-then-solution §4). What the AI and the rules found in it, the verdicts,
the risk, the creator's points and what became of them are for the creator alone: they never leave the server for anybody else.

Both rules here are lists of what may be seen. A route that isn't in `ROUTES` is refused to a reviewer, and a field that isn't in
its answer's shape is left out of it, so what somebody adds stays the creator's until it is put here.

The exception is a review last run before this was so (`findings_open`): it shows everybody what it did until its next run."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from typing import Any

from codetortoise import boardstore
from codetortoise.llm.tortoise import AUTHOR
from codetortoise.store import PUBLIC_KINDS, Store, told_anchor

CREATOR_ONLY = "Only the review's creator sees this."
NOT_SHARED = "Not shared"
CLOSED = "This discussion is closed, since only the creator sees what it is on."
KEPT = "This discussion is closed, so what was written in it stays as it is."
KEPT_FOR_CREATOR = "Reviewers can read this comment, so it stays as it is. A reply under it is yours alone."
WITHDRAWN = "Deleted by its author."      # what stays of a reviewer's comment that the creator has answered out of their sight
HIDDEN = "hidden"                     # the kind of what a thread is on that a reviewer may read and isn't told the place of

_R, _CL = "/api/reviews/{rid}", "/api/comments/{cid}"
ROUTES = frozenset({
    ("GET", _R), ("GET", _R + "/drift"), ("GET", _R + "/slides"), ("GET", _R + "/callers"), ("GET", _R + "/design-context"),
    ("GET", _R + "/events"), ("GET", _R + "/overview"), ("GET", _R + "/board"), ("GET", _R + "/reading"),
    ("GET", _R + "/ticks"),
    ("PUT", _R + "/ticks/{kind}/{key:path}"), ("DELETE", _R + "/ticks/{kind}/{key:path}"),
    ("GET", _R + "/locate"), ("GET", _R + "/names"), ("GET", _R + "/nodes/{nid}/neighbours"), ("GET", _R + "/source"),
    ("GET", _R + "/files"), ("GET", _R + "/file"), ("POST", _R + "/explain"), ("GET", _R + "/ai"),
    ("GET", _R + "/comments"), ("POST", _R + "/comments"), ("PATCH", _CL), ("DELETE", _CL)})
OWN_KINDS = frozenset({"point"})        # what only the creator talks about, whatever a review shows
EXPLAINED = frozenset({"file"})                  # what everybody may have the AI explain: made without findings (llm/ondemand.py)
TICKED = frozenset({"file", "batch"})
_SAYS = frozenset({"ingest", "swarm_read"})      # the stages that tell of the changelists alone, not of what was found
_JOBS = frozenset({"file", "mention"})


# ------------------------------------------------------------------ the shapes of the answers
class _Is:
    """A field that a reviewer gets with this value, whatever it holds: the page needs it to be there."""

    def __init__(self, value: Any):
        self.value = value


class _Each:
    """An object with names of its own, whose every value has this shape."""

    def __init__(self, shape: Any):
        self.shape = shape


PLAIN = object()                      # a word, a number, or a list of them: anything with fields in it has a shape of its own


def _fields(names: str, **more: Any) -> dict[str, Any]:
    return {**dict.fromkeys(names.split(), PLAIN), **more}


_STAGE = _fields("name status started_at finished_at message")
_ROW = _fields("id title created_by created_at status workspace_id cls shared_at findings_open", risk=_Is(None), headline=_Is(None),
               workspace=_fields("id name server"))
_REVIEW = {k: v for k, v in _ROW.items() if k not in ("headline", "workspace")}
_DRIFT = _fields("text files kind severity")
_ABOUT = {"intent": _Is(""), "intent_source": _Is("template"), "intent_files": _Is(None), "why": _Is([]),
          "cls": _fields("cl user description file_count files"),
          "tree": _fields("dir", files=_fields("path name action cls add rem files")), "drift": _DRIFT}
_LAYER = _fields("level name files")
_FLOW = _fields("id path cause files", tag=_Is("state"), lands=_Is(""), fx_at=_Is(None), severity=_Is("info"), findings=_Is([]),
                text=_Is(""), title=_Is(""), what=_Is(""), effect=_Is(""), check=_Is(""), what_source=_Is("template"),
                what_files=_Is(None))
_BOARD = {"nodes": _fields("id key label kind layer path local range x files home more_callers more_callees",
                           change=_fields("kind add rem"), warn=_Is(0), note=_Is(None), fields=_fields("id label")),
          "edges": _fields("src dst kind status confidence files"), "flows": _FLOW, "impacts": _Is([]), "layers": _LAYER,
          "about": _ABOUT, "hidden_nodes": PLAIN, "partial": PLAIN, "cluster": _fields("id name")}
_JOB = _fields("id user kind target status error")
_GAP = _fields("file after_cl before_cl same_base")
_FILE = _fields("depot local action base_rev")
SHAPES: dict[str, Any] = {
    "reviews": _ROW,
    "review": {"review": _REVIEW, "mode": PLAIN, "stages": _STAGE, "guided": _fields("state scenes read kept", why=_Is("")),
               "cls": _fields("review_id cl status user description",
                              swarm=_fields("id state state_label author url", votes=_Each(PLAIN))),
               "workspace": _fields("id name server ai model answers"), "viewer": _fields("user is_owner")},
    "events": {"review": _REVIEW, "stages": _STAGE, "now": _fields("slides comments ticks guided")},
    "reading": {"rewrites": _fields("by of file function lines line"), "gaps": _GAP},
    "overview": {"about": _ABOUT, "clusters": _fields("id name level also test files changed nodes", risk=_Is(None), flows=_Is(0),
                                                      findings=_Is(0), finding_ids=_Is([])),
                 "links": _fields("src dst calls fields"), "layers": _LAYER,
                 "totals": _fields("files clusters changed", flows=_Is(0), findings=_Is(0)), "merged_over_limit": PLAIN},
    "board": _BOARD,
    "drift": _DRIFT,
    "files": {**_FILE, "cls": PLAIN, "per_cl": _fields("cl add rem")},
    "file": {**_FILE, **_fields("before after"), "per_cl": _fields("cl before after"), "functions": _fields("name side first last"),
             "lines": {**_fields("depot local wrote over removed replaced near"), "rewritten": _Each(_Each(PLAIN)), "gaps": _GAP}},
    "source": _fields("path depot rev text changed"),
    "explain": _JOB,
    "names": _Each(_fields("label kind path line", story=_Is(None))),
    "design-context": {"context": _fields("notes", documents=_fields("name text url"), components=_fields("name globs"),
                                          conditions=_fields("remove", add=_fields("test function"))),
                       **_fields("chars cap links design")},
    "ticks": _fields("files batches", stories=_Is([]), checks=_Is([])),
    "locate": _fields("cluster", story=_Is(None)),
    "ai": _fields("used budget llm strong me_today me_limit per_mention is_owner", tier1=_Is(None), read=_Is(None),
                  scenes=_Is(None), by_person=_Each(PLAIN), by_purpose=_Is({}), jobs=_JOB,
                  file_summaries=_Each(_fields("summary check files by at"))),
    "comments": _fields("id review_id parent_id author body anchor_kind resolved created_at edited_at gone",
                        anchor=_fields("path depot cl side line text batch key title act step"),
                        ai_meta=_fields("pending round of read files calls error")),
}
_NEAR = _fields("id label kind path line changed test", story=_Is(None))
SHAPES["neighbours"] = {"node": _NEAR, **dict.fromkeys(("callers", "callees"), _fields("total", items=_NEAR))}


def _only(x: Any, shape: Any) -> Any:
    if isinstance(x, list):
        return [_only(v, shape) for v in x if shape is not PLAIN or not isinstance(v, dict)]
    if shape is PLAIN:
        return None if isinstance(x, dict) else x
    if not isinstance(x, dict):
        return None
    if isinstance(shape, _Each):
        return {k: _only(v, shape.shape) for k, v in x.items()}
    return {k: s.value if isinstance(s, _Is) else _only(x[k], s) for k, s in shape.items() if k in x or isinstance(s, _Is)}


def for_reviewer(kind: str, answer: Any, parts: Mapping[str, str] | None = None) -> Any:
    """The answer of this kind, a dict or a list of them, with the listed fields alone. `parts`: a reviewer's id for each part of
    the review (`part_ids`), for the answers that name one."""
    return _only(_BEFORE.get(kind, lambda a, _: a)(answer, parts or {}), SHAPES[kind])


# ------------------------------------------------------------------ ids that tell nothing
# The creator's go by risk: FL1 is the riskiest flow and C1 the riskiest part. A reviewer's are made of what the thing is, so they
# are the same however grave what was found on it is. They look unlike the creator's, which are unknown when a reviewer sends one.
def _id(letter: str, *of: Any) -> str:
    return letter + hashlib.sha256(json.dumps(of).encode()).hexdigest()[:12]


def flow_id(path: list[str]) -> str:
    """A reviewer's id for the flow with this course: they get each course once."""
    return _id("w", path)


def _told(part: dict) -> str:
    """A part's name for a reviewer: the creator's numbers the parts of a large function by their risk."""
    return part.get("told") or part["name"]


def part_ids(store: Store, rid: int) -> dict[str, str]:
    """A reviewer's id for each part of a split review, by the creator's; none for a review on one board."""
    parts = (store.get_blob(rid, "overview") or {}).get("clusters", [])
    of = {c["id"]: [_told(c), sorted(c["nodes"])] for c in parts}
    said = [*of.values()]
    for cid in [cid for cid, what in of.items() if said.count(what) > 1]:        # further boards of two functions of one name
        b = store.get_blob(rid, boardstore.PREFIX + cid) or {}
        of[cid] = [*of[cid], sorted(n["id"] for n in b.get("nodes", []))]
    return {cid: _id("p", *what) for cid, what in of.items()}


# ------------------------------------------------------------------ what goes by what a row says, or by the order of rows
def _stages(a: dict, _: Mapping[str, str]) -> dict:
    return {**a, "stages": [s if s["name"] in _SAYS else {**s, "message": ""} for s in a["stages"]]}


def _board(a: dict, parts: Mapping[str, str]) -> dict:
    """Flows are kept with the riskiest first, one for each effect, and the nodes in the order of the flows: a reviewer gets each
    course once, and all in the order of the code."""
    flows = sorted(a["flows"], key=lambda f: (f["path"], f["cause"] or "", f["files"] or []))
    at = a["cluster"]
    return {**a, "flows": [*{tuple(f["path"]): {**f, "id": flow_id(f["path"])} for f in flows}.values()],
            "nodes": [{**n, "home": parts.get(n["home"])} for n in sorted(a["nodes"], key=lambda n: (len(n["id"]), n["id"]))],
            "cluster": at and {**at, "id": parts.get(at["id"]), "name": _told(at)}}


def _overview(a: dict, parts: Mapping[str, str]) -> dict:
    links = [{**k, "src": parts.get(k["src"]), "dst": parts.get(k["dst"])} for k in a["links"]]
    clusters = [{**c, "id": parts.get(c["id"]), "name": _told(c)} for c in a["clusters"]]
    return {**a, "clusters": sorted(clusters, key=lambda c: (c["name"], c["id"] or "")),
            "links": sorted(links, key=lambda k: (k["src"] or "", k["dst"] or ""))}


_BEFORE: dict[str, Callable[[Any, Mapping[str, str]], Any]] = {
    "review": _stages, "events": _stages, "board": _board, "overview": _overview,
    "locate": lambda a, parts: {**a, "cluster": parts.get(a["cluster"])},
    "ai": lambda a, _: {**a, "jobs": [j for j in a["jobs"] if j["kind"] in _JOBS]}}


# ------------------------------------------------------------------ comments
def _by_ai(c: dict) -> bool:
    return c["author"] == AUTHOR or c["ai_meta"] is not None


def _reads(c: dict, root: dict) -> bool:
    """Whether a reviewer reads this comment of the thread that `root` begins. Of one on what only the creator sees: what people
    said while everybody saw that, and nothing since. An answer that the AI gave then may rest on findings, wherever it is."""
    if _by_ai(c):
        return root["anchor_kind"] in PUBLIC_KINDS and not c["was_open"]
    return root["anchor_kind"] in PUBLIC_KINDS or c["was_open"] and c["body"] != WITHDRAWN


def comment_for_reviewer(c: dict, root: dict | None) -> dict | None:
    """The comment as a reviewer gets it; None: they get none of it. What it is on is told by the comment that begins its thread:
    each answer keeps a copy of that, which was made at another time. An answer whose thread is gone goes with it."""
    if root is None or not _reads(root, root) or not _reads(c, root):
        return None
    if root["anchor_kind"] in PUBLIC_KINDS:
        return for_reviewer("comments", {**c, "anchor_kind": root["anchor_kind"], "anchor": told_anchor(root)})
    c = {k: v for k, v in c.items() if k != "resolved"}                # that would tell what became of the finding
    return for_reviewer("comments", {**c, "anchor_kind": HIDDEN, "anchor": {}})


def _roots(comments: list[dict]) -> Callable[[dict | None], dict | None]:
    """What tells the comment that begins the thread of one of these; None: it is gone."""
    by = {c["id"]: c for c in comments}

    def root(c: dict | None) -> dict | None:
        while c is not None and c["parent_id"] is not None:
            c = by.get(c["parent_id"])
        return c
    return root


def comments_for_reviewer(comments: list[dict]) -> list[dict]:
    """Those of a review that a reviewer gets."""
    root = _roots(comments)
    return [r for c in comments if (r := comment_for_reviewer(c, root(c))) is not None]


def is_kept(c: dict, root: dict | None) -> bool:
    """Whether nobody edits this comment of the thread that `root` begins, in a review whose findings are its creator's: it was
    written while everybody saw what it is on, and reviewers read it. Another text would be something said since."""
    return c["was_open"] and root is not None and root["anchor_kind"] not in PUBLIC_KINDS


def comments_for_creator(comments: list[dict]) -> list[dict]:
    """All of a review's, as they are. `kept`: it can't be edited; `undo`: what to say that one is on when it is brought back after
    it was deleted, which makes a new one, that everybody reads."""
    root = _roots(comments)
    return [{**c, **({"kept": True} if is_kept(c, root(c)) else {}),
             **({"undo": told} if (told := told_anchor(c)) != c["anchor"] else {})} for c in comments]


def never_shown(root: dict | None) -> bool:
    """Whether the thread that `root` begins is its creator's alone also in a review that shows everybody what was found (R33): what
    it is on came after that."""
    return root is not None and root["anchor_kind"] in OWN_KINDS


def shown_to_all(comments: list[dict]) -> list[dict]:
    """Those of a review that shows everybody what was found, for a reviewer."""
    root = _roots(comments)
    return [c for c in comments if not never_shown(root(c))]


def may_begin(kind: str) -> bool:
    """Whether a reviewer can comment on this kind of thing."""
    return kind in PUBLIC_KINDS
