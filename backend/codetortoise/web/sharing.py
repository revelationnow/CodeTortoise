"""What a reviewer gets of a review (spec 2026-12-27-issue-then-solution §4). What the AI and the rules found in it, the verdicts,
the risk, the creator's points and what became of them are for the creator alone: they never leave the server for anybody else.

Both rules here are lists of what may be seen. A route that isn't in `ROUTES` is refused to a reviewer, and a field that isn't in
its answer's shape is left out of it, so what somebody adds stays the creator's until it is put here.

The exception is a review last run before this was so (`findings_open`): it shows everybody what it did until its next run."""
from __future__ import annotations

from typing import Any

from codetortoise.llm.tortoise import AUTHOR
from codetortoise.store import PUBLIC_KINDS

CREATOR_ONLY = "Only the review's creator sees this."
NOT_SHARED = "Not shared yet"
HIDDEN = "hidden"                     # the kind of what a thread is on that a reviewer may read and isn't told the place of

_R, _CL = "/api/reviews/{rid}", "/api/comments/{cid}"
ROUTES = frozenset({
    ("GET", _R), ("GET", _R + "/drift"), ("GET", _R + "/slides"), ("GET", _R + "/callers"), ("GET", _R + "/design-context"),
    ("GET", _R + "/events"), ("GET", _R + "/overview"), ("GET", _R + "/board"), ("GET", _R + "/stories"),
    ("GET", _R + "/stories/{sid}"), ("GET", _R + "/reading"), ("GET", _R + "/ticks"),
    ("PUT", _R + "/ticks/{kind}/{key:path}"), ("DELETE", _R + "/ticks/{kind}/{key:path}"),
    ("GET", _R + "/locate"), ("GET", _R + "/names"), ("GET", _R + "/nodes/{nid}/neighbours"), ("GET", _R + "/source"),
    ("GET", _R + "/files"), ("GET", _R + "/file"), ("POST", _R + "/explain"), ("GET", _R + "/ai"),
    ("GET", _R + "/comments"), ("POST", _R + "/comments"), ("PATCH", _CL), ("DELETE", _CL)})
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
_ABOUT = {"intent": _Is(""), "intent_source": _Is("template"), "intent_files": _Is(None), "why": _Is([]),
          "cls": _fields("cl user description file_count files"),
          "tree": _fields("dir", files=_fields("path name action cls add rem files")), "drift": _fields("text files kind severity")}
_LAYER = _fields("level name files")
_FLOW = _fields("id path cause files", tag=_Is("state"), lands=_Is(""), fx_at=_Is(None), severity=_Is("info"), findings=_Is([]),
                text=_Is(""), title=_Is(""), what=_Is(""), effect=_Is(""), check=_Is(""), what_source=_Is("template"),
                what_files=_Is(None))
_BOARD = {"nodes": _fields("id key label kind layer path local range x files home more_callers more_callees",
                           change=_fields("kind add rem"), warn=_Is(0), note=_Is(None), fields=_fields("id label")),
          "edges": _fields("src dst kind status confidence files"), "flows": _FLOW, "impacts": _Is([]), "layers": _LAYER,
          "about": _ABOUT, "hidden_nodes": PLAIN, "cluster": _fields("id name")}
_STORY = _fields("id kind cls nodes")
SHAPES: dict[str, Any] = {
    "reviews": _ROW,
    "review": {"review": _REVIEW, "mode": PLAIN, "stages": _STAGE, "guided": _fields("state scenes read kept", why=_Is("")),
               "cls": _fields("review_id cl status user description",
                              swarm=_fields("id state state_label author url", votes=_Each(PLAIN))),
               "workspace": _fields("id name server ai model"), "viewer": _fields("user is_owner")},
    "events": {"review": _REVIEW, "stages": _STAGE},
    "reading": {"rewrites": _fields("by of file function lines line"), "gaps": _fields("file after_cl before_cl same_base")},
    "overview": {"about": _ABOUT, "clusters": _fields("id name level also test files changed nodes", risk=_Is(None), flows=_Is(0),
                                                      findings=_Is(0), finding_ids=_Is([])),
                 "links": _fields("src dst calls fields"), "layers": _LAYER,
                 "totals": _fields("files clusters changed", flows=_Is(0), findings=_Is(0)), "merged_over_limit": PLAIN},
    "board": _BOARD,
    "stories": {"summary": _Is(""), "stories": _STORY, "node_story": _Is({}), "flow_story": _Is({}), "finding_story": _Is({})},
    "story": {"story": _STORY, "board": _BOARD, "graph": _BOARD, "reading": _Is(None)},
    "names": _Each(_fields("label kind path line", story=_Is(None))),
    "design-context": {"context": _fields("notes", documents=_fields("name text url"), components=_fields("name globs"),
                                          conditions=_fields("remove", add=_fields("test function"))),
                       **_fields("chars cap links design")},
    "ticks": _fields("files batches", stories=_Is([]), checks=_Is([])),
    "locate": _fields("cluster", story=_Is(None)),
    "ai": _fields("used budget llm strong me_today me_limit per_mention is_owner", tier1=_Is(None), read=_Is(None),
                  scenes=_Is(None), by_person=_Each(PLAIN), by_purpose=_Is({}), jobs=_fields("id user kind target status error"),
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


def for_reviewer(kind: str, answer: Any) -> Any:
    """The answer of this kind, a dict or a list of them, with the listed fields alone."""
    return _only(_BEFORE.get(kind, lambda a: a)(answer), SHAPES[kind])


# ------------------------------------------------------------------ what goes by what a row says, or by the order of rows
def _stages(a: dict) -> dict:
    return {**a, "stages": [s if s["name"] in _SAYS else {**s, "message": ""} for s in a["stages"]]}


def _board(a: dict) -> dict:
    """Flows are kept with the riskiest first, one for each effect: a reviewer gets each course once, in the order of the code."""
    return {**a, "flows": [*{tuple(f["path"]): f for f in sorted(a["flows"], key=lambda f: (f["path"], f["id"]))}.values()]}


def _overview(a: dict) -> dict:
    return {**a, "clusters": sorted(a["clusters"], key=lambda c: (c["name"], c["id"]))}


def _story(a: dict) -> dict:
    return {**a, **{k: _board(a[k]) for k in ("board", "graph") if a[k] is not None}}


_BEFORE = {"review": _stages, "events": _stages, "board": _board, "overview": _overview, "story": _story,
           "ai": lambda a: {**a, "jobs": [j for j in a["jobs"] if j["kind"] in _JOBS]}}


# ------------------------------------------------------------------ comments
def _by_ai(c: dict) -> bool:
    return c["author"] == AUTHOR or c["ai_meta"] is not None


def _reads(c: dict, root: dict) -> bool:
    """Whether a reviewer reads this comment of the thread that `root` begins. Of one on what only the creator sees: what people
    say, if it was begun while everybody saw that. An answer that the AI gave then may rest on findings, wherever it is."""
    if _by_ai(c):
        return root["anchor_kind"] in PUBLIC_KINDS and not c["was_open"]
    return root["anchor_kind"] in PUBLIC_KINDS or root["was_open"]


def comment_for_reviewer(c: dict, root: dict) -> dict | None:
    """The comment as a reviewer gets it; None: they get none of it."""
    if not _reads(c, root):
        return None
    if root["anchor_kind"] not in PUBLIC_KINDS:
        c = {**c, "anchor_kind": HIDDEN, "anchor": {}}
    elif c["anchor_kind"] == "batch" and c["was_open"]:    # the page then showed questions and reasons that are the creator's now
        c = {**c, "anchor": {**c["anchor"], "text": ""}}
    return for_reviewer("comments", c)


def comments_for_reviewer(comments: list[dict]) -> list[dict]:
    """Those of a review that a reviewer gets. An answer whose thread is gone goes with it."""
    by = {c["id"]: c for c in comments}
    roots = ((c, by.get(c["parent_id"] or c["id"])) for c in comments)
    return [r for c, root in roots if root is not None and (r := comment_for_reviewer(c, root)) is not None]


def may_begin(kind: str) -> bool:
    """Whether a reviewer can comment on this kind of thing."""
    return kind in PUBLIC_KINDS
