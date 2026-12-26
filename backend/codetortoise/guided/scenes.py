"""The animated scenes of a guided read (spec 2026-12-25-animated-scenes §7): which chapters get them, and what is kept of each.
They have an allowance of their own, so they never take a call from the chapters, and a read is whole without them."""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from codetortoise.guided.facts import ChapterFacts
from codetortoise.guided.model import Chapter, GuidedRead
from codetortoise.llm.replies import Asker
from codetortoise.llm.scene_ideas import files_of
from codetortoise.llm.scene_judge import checked_ideas
from codetortoise.scenes import check
from codetortoise.scenes.model import Scene

log = logging.getLogger(__name__)
CHAPTERS = 3                          # with a scene; more of them would be a film, not a read
CALLS = 4                             # what a chapter's scenes may cost: fewer would leave drawings that nobody checked


class ChapterScene(BaseModel):
    """What was drawn for one chapter: the scenes that a second look confirmed, or why there is none."""
    batch: str
    scenes: list[Scene] = Field(default_factory=list)
    rows: list[list[check.Row]] = Field(default_factory=list)        # of each scene: its code as a diff
    best: int = 0                     # which of `scenes` is suggested, from 0
    none_because: str = ""            # why the model gave none; "" when it gave some, also if none could be kept
    notes: list[str] = Field(default_factory=list)         # what went wrong on the way, and which drawings were left out


def make_scenes(asker: Asker, read: GuidedRead, facts: dict[str, ChapterFacts],
                step: Callable[[], None] = lambda: None) -> list[ChapterScene]:
    """Scenes for the chapters that a model wrote, the widest reach first, until enough of them have one. A chapter that fewer
    calls are left for than it may cost gets only what kept replies give, which cost nothing: so a re-run on unchanged code has
    its scenes again. `step` is called before each chapter; what it raises ends the work."""
    explained = {c.batch: c for c in read.chapters if c.source == "model"}
    out: list[ChapterScene] = []
    for b in sorted(read.batches, key=lambda b: -b.reach):
        if b.id not in explained:
            continue
        if sum(bool(c.scenes) for c in out) == CHAPTERS:
            break
        step()
        if asker.ledger is not None and not asker.stopped and asker.ledger.scenes_left(asker.rid) < CALLS:
            n = asker.ledger.limits.scenes_per_review
            asker.stopped = f"this review has fewer than {CALLS} of its {n} AI calls for scenes left"
        out.append(_of_chapter(asker, facts[b.id], explained[b.id]))
    return out


def stored_scenes(raw: list[Any], rid: int) -> list[ChapterScene]:
    """The stored scenes of a review's read. One that can't be read costs its chapter the scene, and nothing else."""
    out = []
    for n, r in enumerate(raw):
        try:
            c = ChapterScene.model_validate(r)
            if len(c.rows) != len(c.scenes):
                raise ValueError(f"{len(c.scenes)} scenes with the code of {len(c.rows)}")
            out.append(c)
        except ValueError as e:                            # pydantic's is one too
            log.warning("stored scenes %s of review %s can't be shown: %s", n, rid, e)
    return out


def _of_chapter(asker: Asker, facts: ChapterFacts, chapter: Chapter) -> ChapterScene:
    try:
        ideas = checked_ideas(asker, facts, chapter, None)
        files = files_of(facts)
        return ChapterScene(batch=chapter.batch, scenes=ideas.scenes, rows=[check.rows(s, files) for s in ideas.scenes],
                            best=ideas.best, none_because=ideas.none_because, notes=ideas.notes)
    except Exception as e:  # it costs this chapter its scenes, and nothing else
        log.exception("scenes of chapter %s", chapter.batch)
        return ChapterScene(batch=chapter.batch, notes=[f"scenes of {chapter.batch}: {type(e).__name__}: {e}"[:300]])
