"""The animated scenes of a guided read (spec 2026-12-27-issue-then-solution §5 and §6): one for each batch that repairs, adds or
changes something, then one for each point that its creator has to repair. They have an allowance of their own, so they never take
a call from the chapters, and a read is whole without them."""
from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Any

from pydantic import BaseModel, Field

from codetortoise.cparse import norm_ws
from codetortoise.guided.facts import ChapterFacts
from codetortoise.guided.model import Batch, Chapter, GuidedRead, Point
from codetortoise.guided.stacks import Stack
from codetortoise.llm.client import REFUSED, UNREACHED, UNUSABLE
from codetortoise.llm.ledger import REDRAWS
from codetortoise.llm.replies import Asker
from codetortoise.llm.scene_judge import Drawn, checked
from codetortoise.llm.scene_prompt import Subject, with_drawing
from codetortoise.scenes import check
from codetortoise.scenes.model import Scene
from codetortoise.services import Services

log = logging.getLogger(__name__)
CALLS = 4                             # what a scene may cost: fewer would leave a drawing that nobody checked
MOST_OWN = 300                        # lines that a scene keeps of its batch
NO_ISSUE = "What was wrong before could not be confirmed, so there is nothing for Before to show."
NO_CALLS = "This review has used its AI calls for changing animations and texts."
TOO_FEW = "Not enough AI calls are left for changing an animation."                # but for a text, which needs fewer
LASTING = ("key", "credit", "model")  # those that would meet each further call too
OTHER_CODE = "its lines of the change aren't what they were"               # a note
OFF = "No animations are drawn here now."
# why an animation is missing, by `ChapterScene.missing`
MISSING = REFUSED | {"down": UNREACHED, "calls": "This run of the review has used its AI calls for animations.",
                     "unusable": UNUSABLE, "broke": "Something went wrong; the server's log says what.",
                     "restart": "The server was started again meanwhile."}
NO_TEXT = "No text of this change could be confirmed, so there is nothing to show."


class ChapterScene(BaseModel):
    """What was drawn for one batch, or for one point of it: the scene that a second look confirmed, or why there is none."""
    batch: str
    point: str = ""                   # the key of the point it is for, which only the review's creator may see; "": the batch
    key: str                          # what it is known by, also in a read made anew: what it is about, and the lines it rests on
    scene: Scene | None = None
    rows: list[check.Row] = Field(default_factory=list)    # its code as a diff
    stacks: list[Stack] = Field(default_factory=list)      # the call paths that its lines name
    none_because: str = ""            # why there is none; "" when there is one, or when none could be kept: see `notes`
    missing: str = ""                 # why there is none though nobody found that there should be none: a key of MISSING
    stale: bool = False               # its text was written anew since, and nothing was drawn for that yet
    again: bool = False               # it was missing, and its creator had it drawn
    notes: list[str] = Field(default_factory=list)         # what went wrong on the way, and which drawings were left out
    against: list[str] = Field(default_factory=list)       # the keys of the points that its end goes against, for the creator alone
    own: list[str] = Field(default_factory=list)           # its batch's changed lines (`lines_of`), by which that is found again


def scenes_on(svc: Services) -> bool:
    """Whether scenes are drawn at all: there is a strong model, and calls enough for one."""
    return svc.strong is not None and svc.cfg.llm.budget.scenes_per_review >= CALLS


def wanted(read: GuidedRead) -> list[tuple[Chapter, Point | None]]:
    """What gets a scene, in this order: the batches that a model explained and that do more than clean up, the widest reach first;
    then, batch by batch, what their creator has to repair."""
    by = {c.batch: c for c in read.chapters if c.source == "model"}
    chapters = [by[b.id] for b in sorted(read.batches, key=lambda b: -b.reach) if b.id in by]
    return [*((c, None) for c in chapters if c.kind != "cleanup"), *((c, p) for c in chapters for p in c.points if p.kind == "fix")]


def make_scenes(asker: Asker, read: GuidedRead, facts: dict[str, ChapterFacts],
                step: Callable[[], None] = lambda: None, but: Collection[tuple[str, str]] = ()) -> list[ChapterScene]:
    """The scenes of a read. `step` is called before each; what it raises ends the work. `but`: a batch and a point ("" for the
    batch itself) that have one already."""
    out = []
    for chapter, point in wanted(read):
        step()
        if (chapter.batch, _name(point)) not in but:
            about = facts[chapter.batch]
            out.append(draw(asker, about, chapter, point))
            if point is None:
                out[-1].own = lines_of(read, about.batch, about.texts)
    return out


def draw(asker: Asker, facts: ChapterFacts, chapter: Chapter, point: Point | None = None) -> ChapterScene:
    """A scene for a batch, or for a point of it. When fewer calls are left than it may cost, it gets only what kept replies give,
    which cost nothing: so a re-run on unchanged code has its scenes again. Never raises."""
    about = Subject(facts, chapter, point)
    none = NO_TEXT if not about.before and not about.now else \
        NO_ISSUE if point is None and chapter.kind == "fix" and not about.before else ""
    if none:
        return ChapterScene(batch=chapter.batch, point=_name(point), key=_key(about, None), none_because=none)
    return _kept(asker, about, lambda: checked(asker, about))


def redraw(asker: Asker, facts: ChapterFacts, chapter: Chapter, scene: ChapterScene, wish: str) -> ChapterScene:
    """The scene drawn again as its creator wishes, under the same key; none when that can't be had, and `notes` say why. Whoever
    asks keeps the old one then. Never raises."""
    point = next((p for p in chapter.points if p.key == scene.point), None) if scene.point else None
    lost = "its point is gone" if scene.point and point is None else "there is no scene to draw again"
    if scene.point and point is None or scene.scene is None:
        return ChapterScene(batch=scene.batch, point=scene.point, key=scene.key, notes=[f"scene of {scene.batch}: {lost}"])
    if (about := with_drawing(Subject(facts, chapter, point), scene.scene, scene.rows, scene.stacks)) is None:
        return ChapterScene(batch=scene.batch, point=scene.point, key=scene.key, notes=[f"scene of {scene.batch}: {OTHER_CODE}"])
    new = _kept(asker, about, lambda: checked(asker, about, was=scene.scene, wish=wish))
    return new.model_copy(update={"key": scene.key, "own": scene.own})


def line_id(path: str, side: str, text: str) -> str:
    """Of a line of code, wherever in its file it is."""
    return hashlib.sha256(repr((path, side, norm_ws(text))).encode("utf-8", "replace")).hexdigest()[:12]


def lines_of(read: GuidedRead, batch: Batch, texts: Mapping[str, tuple[list[str], list[str]]]) -> list[str]:
    """The lines that a batch changes, by `line_id`, or as many of them as tell it from others. `texts`: by path, the old and the
    new lines."""
    out: dict[str, None] = {}
    for r in read.runs:
        if r.part in batch.parts and r.path in texts:
            for text in texts[r.path][r.side == "after"][r.first - 1:r.last]:
                if text.strip():
                    out[line_id(r.path, r.side, text)] = None
                if len(out) >= MOST_OWN:
                    return [*out]
    return [*out]


def declined(s: ChapterScene) -> bool:
    """Whether it was the model that found nothing to draw, and not code."""
    return s.scene is None and not s.missing and s.none_because not in ("", NO_TEXT, NO_ISSUE)


def tag_of(s: ChapterScene) -> str:
    """Of a drawing, by what everybody gets of it, the code beside it included: another one has another."""
    if s.scene is None:
        return ""
    told = s.scene.model_dump_json(exclude={"confirm"}) + "".join(r.model_dump_json() for r in s.rows)
    return hashlib.sha256(told.encode("utf-8", "replace")).hexdigest()[:16]


def stored_scenes(raw: list[Any], rid: int) -> list[ChapterScene]:
    """The stored scenes of a review's read. One that can't be read costs its chapter the scene, and nothing else."""
    out = []
    for n, r in enumerate(raw):
        try:
            out.append(ChapterScene.model_validate(r))
        except ValueError as e:                            # pydantic's is one too
            log.warning("stored scene %s of review %s can't be shown: %s", n, rid, e)
    return out


def _kept(asker: Asker, about: Subject, work: Callable[[], Drawn]) -> ChapterScene:
    """What the work gives, with all that belongs to it."""
    out = ChapterScene(batch=about.chapter.batch, point=_name(about.point), key=_key(about, None))
    if asker.ledger is not None and not asker.stopped:
        if asker.purpose in REDRAWS:
            if asker.ledger.redraws_left(asker.rid) < CALLS:
                asker.stopped = NO_CALLS.rstrip(".")
        elif asker.ledger.scenes_left(asker.rid) < CALLS:
            n, asker.trouble = asker.ledger.limits.scenes_per_review, "calls"
            asker.stopped = f"this run of the review has fewer than {CALLS} of its {n} AI calls for scenes left"
    refused, unanswered = asker.refused, len(asker.unanswered)
    if not asker.stopped:                                  # else that is why
        asker.trouble = ""
    try:
        drawn = work()
        out.scene, out.none_because, out.notes, out.against = drawn.scene, drawn.none_because, drawn.notes, drawn.against
        if out.scene is not None:
            out.key, out.rows = _key(about, out.scene), check.rows(out.scene, about.files)
            named = {r.stack for act in (out.scene.before, out.scene.now) if act for s in act.steps for r in s.runs}
            out.stacks = [s for s in about.files.stacks if s.id in named]
        elif not out.none_because and len(asker.unanswered) > unanswered:
            out.missing = asker.trouble or "unusable"
            if asker.refused > refused and asker.stopped:  # nobody was asked, so nobody can say more
                out.none_because = f"{asker.stopped[0].upper()}{asker.stopped[1:]}."
        if asker.trouble in LASTING and not asker.stopped:
            asker.stopped = f"{asker.first.model} can't be asked"
    except Exception as e:  # it costs this scene, and nothing else
        log.exception("the %s", about.name)
        out.scene, out.rows, out.stacks, out.missing = None, [], [], "broke"
        out.notes = [*out.notes, f"{about.name}: {type(e).__name__}: {e}"[:300]]
    return out


def _name(point: Point | None) -> str:
    return point.key if point else ""


def _key(about: Subject, scene: Scene | None) -> str:
    """By the lines that the scene shows; without one, by those that its text cites."""
    lines: Iterable[tuple]
    if scene is not None:
        rows = check.rows(scene, about.files)
        lines = {(scene.code[r.excerpt].path, r.old is not None, r.new is not None, r.text) for r in rows}
    else:
        texts = [about.point] if about.point else [about.chapter.issue, about.chapter.solution]
        cited = {i for t in texts if t for i in t.cites}
        lines = {(s.path, s.side, "\n".join(s.rows)) for s in about.facts.code if s.id in cited}
    rests = (_name(about.point) or "batch", sorted(lines))
    return "scene-" + hashlib.sha256(repr(rests).encode("utf-8", "replace")).hexdigest()[:20]
