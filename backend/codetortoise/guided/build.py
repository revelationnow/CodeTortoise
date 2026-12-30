"""The guided read of a finished review, made in one go (spec 2026-12-24-guided-read §5, §7): the change in batches, a chapter
for each, the widest reach first, a second look at what the chapters say, then the opening. It works on what the review's last
run stored.

Each reply of a model is kept as it arrives (`llm/replies.py`), so that stopping half way loses nothing and a second read
asks only for what changed."""
from __future__ import annotations

import functools
import json
import logging
import os
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from codetortoise.board import _Ctx
from codetortoise.cltext import prompt_text
from codetortoise.components import build_components
from codetortoise.design_context import context_text, load_context
from codetortoise.gates import Sources
from codetortoise.guided.answers import on_messages, questions, settle
from codetortoise.guided.background import Analysed, with_background
from codetortoise.guided.blobs import ASKED, BEFORE, BLOB, OWN_MARK, SCENES
from codetortoise.guided.facts import ChapterFacts, chapter_checks, gather
from codetortoise.guided.gaps import answered, ask_once, gaps, nobody_says, still_told, told_with, with_given
from codetortoise.guided.keeping import (
    BATCHES,
    LOOK,
    OPENING,
    REASONS,
    Last,
    as_cause,
    keep,
    keep_scenes,
    last_read,
    mark_of,
    with_texts,
)
from codetortoise.guided.lookup import Look
from codetortoise.guided.model import Ask, Batch, Chapter, ClReasons, GuidedRead, Reason
from codetortoise.guided.parts import Part, Run, split_change
from codetortoise.guided.places import Cause, Place, complete, count_users, find_causes, find_places, function_id
from codetortoise.guided.scenes import scenes_on, stored_scenes
from codetortoise.guided.stacks import FactSet, Stack, stacks_for
from codetortoise.index.symbols import SymbolIndex, iter_source_files
from codetortoise.llm import batches as grouping
from codetortoise.llm import chapter_prompt, chapters, opening, points, reason_check
from codetortoise.llm import reasons as motives
from codetortoise.llm.batches import as_before, by_story, make_batches
from codetortoise.llm.chapter_answer import answered_reasons
from codetortoise.llm.chapters import plain_chapter, write_chapter
from codetortoise.llm.ledger import Counted, Refused
from codetortoise.llm.opening import Opening, OpeningFacts, opening_facts, plain_opening, write_opening
from codetortoise.llm.points import check_points
from codetortoise.llm.reasons import find_reasons, why
from codetortoise.llm.replies import Asker
from codetortoise.llm.scene_prompt import files_of, lines_of
from codetortoise.llm.stories import CHUNK_SHARE
from codetortoise.llm.tiers import TiersFailed
from codetortoise.pieces import PieceSet
from codetortoise.pipeline import stored_analysis
from codetortoise.reading import Check, Reading, StoryReading, rel_path
from codetortoise.running import alone
from codetortoise.sequence import FileLines
from codetortoise.services import Services
from codetortoise.store import Rows, Store
from codetortoise.stories import StoryDetail, StorySet

if TYPE_CHECKING:
    from codetortoise.guided.marking import Placer

log = logging.getLogger(__name__)
VERSION = 2                           # of the stored read's form
STORED = ("reading", "stories", "changeset", "pieces", "diffmap", "impact", "facts_before", "facts_after")
NAMED = 5                             # files named in a note
TOKEN_CHARS = 2.2                     # characters to a token of code and JSON, roughly: 2.05 to 2.3 where it was counted
CHAPTER_CHARS = 1500                  # what a chapter adds to the opening's prompt, roughly


class ReadFailed(Exception):
    """No read could be made; its text says why. `lacks`: what couldn't be written, as `GuidedRead.lacks`."""

    def __init__(self, why: str, lacks: Sequence[str] = ()):
        super().__init__(why)
        self.lacks = [*lacks]


# ------------------------------------------------------------------ what the review stored
@dataclass
class Change:
    """A stored review's change, split into parts, with all that its batches' facts are gathered from."""
    ran: str                          # when its run parsed the code, "" when that isn't known
    x: _Ctx
    ss: StorySet
    ps: PieceSet
    details: dict[str, StoryDetail]
    reading: Reading
    per: dict[str, StoryReading]
    lines: dict[str, FileLines]
    parts: list[Part]
    runs: list[Run]
    files: list[str]                  # every C and C++ file of the workspace
    cls_text: dict[int, str]          # changelist -> its author's words
    context: str                      # what the review's owner says the change is for
    look: Look                        # what the rules look up, made once for every part and batch
    includers: Callable[[str], set[str]]
    read_text: Callable[[str], str | None]
    from_disk: set[str]               # the files read as they are now, the run having stored no text of them
    reach: dict[str, set[str]]        # part -> the functions the change leaves alone that call it, read what it writes or
                                      # name what it declares, however many a chapter lists, up to
                                      # MOST_REACHED
    uses: set[tuple[str, str]]        # (a part, the part it depends on)
    index: SymbolIndex | None = None  # what the workspace's files define and name

    def found(self, parts: list[str], checks: list[Check]) -> tuple[list[str], list[Cause], list[Place]]:
        """The changed functions of some parts, what they and the parts' declarations do, and the places that meets."""
        nodes = [n for n, pid in self.ps.node_piece.items() if pid in parts]
        mine = [p for p in self.parts if p.id in parts and p.kind == "declarations"]
        decls = [t for t in self.x.c.dm.types if any(t.name in p.names and rel_path(self.x, t.file) in p.files for p in mine)]
        causes = find_causes(self.x, self.src, nodes, decls, self.files, self.look)
        return nodes, causes, find_places(self.x, self.src, causes, checks, self.includers, self.read_text, self.files, self.look)

    @property
    def src(self) -> Sources:
        return self.look.src

    @functools.cached_property
    def calls(self) -> FactSet:
        """The calls of both versions, for the paths that lead to a batch's code."""
        return FactSet(self.x, self.index)

    def facts(self, batch: Batch, reasons: Sequence[ClReasons] = (), paths: bool = False,
              answers: Sequence[Reason] = ()) -> ChapterFacts:
        """Everything the batch's chapter may rest on. `answers`: from `on_messages`. `paths`: with the call paths, which only a
        scene needs."""
        checks = chapter_checks(batch, self.reading, self.x.c.findings, self.parts, self.ps.node_piece)
        nodes, causes, places = self.found(batch.parts, checks[0])
        known = {n for n in nodes if complete(self.x, n, self.src, self.files, self.look)}
        facts = gather(self.x, self.src, batch, self.runs, causes, places, checks, known, self.lines, self.context)
        reasons_given = [*why(batch, reasons), *(r for r in answers if r.cl in {c.cl for c in batch.cls})]
        facts = facts.model_copy(update={"why": reasons_given, "gaps": gaps(batch, list(reasons)),
                                         "silent": nobody_says(batch, reasons)})
        changed: dict[tuple[str, str], set[int]] = defaultdict(set)
        for r in self.runs:
            if r.part in batch.parts:
                changed[(r.path, r.side)].update(range(r.first, r.last + 1))
        with self.look.passing():                          # it looks through many files, and keeps lines alone
            facts = with_background(facts, Analysed(self.x, self.look, self.index, self.files, changed))
            return facts.model_copy(update={"stacks": self._stacks(facts)}) if paths else facts

    def _stacks(self, facts: ChapterFacts) -> list[Stack]:
        """The ways to the functions shown, the batch's own first. Never raises: a chapter is whole without them."""
        try:
            return stacks_for(self.calls, self.src, files_of(facts).given, first=lines_of(facts, facts.code))
        except Exception:
            log.exception("the call paths of batch %s", facts.batch.id)
            return []


def _ready(svc: Services, rid: int) -> str:
    """When the review's last run parsed the code. Raises ReadFailed unless that run finished with a reading."""
    review = svc.store.get_review(rid)
    if review is None:
        raise ReadFailed(f"there is no review {rid}")
    if review["status"] not in ("done", "degraded"):
        raise ReadFailed(f"review {rid} is {review['status']}: a guided read needs a finished run")
    stages = {s["name"]: s for s in svc.store.list_stages(rid)}
    if svc.store.review_mode(rid) == "changes" or stages.get("pieces", {}).get("status") not in ("ok", "degraded") or not all(
            svc.store.has_blob(rid, k) for k in STORED):   # a stage that failed leaves what an older run stored
        raise ReadFailed(f"review {rid} has no analysis to explain: run it again with the analysis (configure a model, or set "
                         "analysis.without_ai: full)")
    return stages.get("facts", {}).get("started_at") or ""


def gathered(svc: Services, rid: int) -> Change:
    """The change of a finished review as its last run stored it."""
    ran = _ready(svc, rid)
    store = svc.store
    x, ss, details, reading, per, lines, on_disk = stored_analysis(store, svc, rid)
    from_disk: set[str] = set()

    def read_text(path: str) -> str | None:
        from_disk.add(path)
        return on_disk(path)
    ps = PieceSet.model_validate(store.get_blob(rid, "pieces"))
    parts, runs = split_change(x, ps, ss)
    files = iter_source_files(svc.cfg.workspace.root, also=(".inc",))
    c = Change(ran=ran, x=x, ss=ss, ps=ps, details=details, reading=reading, per=per, lines=lines, parts=parts, runs=runs,
               files=files,
               cls_text={m.cl: prompt_text(m.description) for m in x.c.cs.cls},
               context=context_text(load_context(store, rid)), look=Look(x, Sources(x, read_text), files),
               includers=svc.index.transitive_includers, read_text=read_text, from_disk=from_disk, reach={}, uses=set(),
               index=svc.index)
    writers: dict[str, set[str]] = defaultdict(set)         # a newly written field's key -> the parts writing it
    for p in parts:
        _, causes, places = c.found([p.id], [])
        near = {function_id(q.node, q.at.path, q.label) for q in places     # a use outside functions is labelled by its file
                if not q.changed and (q.node or q.label != q.at.path)}
        c.reach[p.id] = count_users(x, c.src, causes, near, c.includers, read_text, c.files, c.look)
        for e in causes:
            if e.field is not None:
                writers[x.im.nodes[e.field].key].add(p.id)
    c.uses = _uses(c, writers)
    return c


def _uses(c: Change, writers: dict[str, set[str]]) -> set[tuple[str, str]]:
    """(a part, the part it depends on): a line it changes calls a changed function of the other, or reads a field the other
    newly writes. What a line that stays does is no reason to read one after the other."""
    x = c.x
    on = {(r.path, n): r.part for r in c.runs if r.side == "after" for n in range(r.first, r.last + 1)}
    home = {x.im.nodes[n].key: pid for n, pid in c.ps.node_piece.items()}
    pairs = [(on.get((rel_path(x, e.file), e.line)), home.get(e.callee)) for e in x.calls_after]
    pairs += [(on.get((rel_path(x, a.file), a.line)), w) for a in x.fields_after
              if a.mode == "read" and a.confidence != "heuristic" for w in writers.get(f"field:{a.field}", ())]
    return {(a, b) for a, b in pairs if a and b and a != b}


def _newer(c: Change) -> list[str]:
    """The files outside the change that were read as they are now and are newer than the run's parse, or gone since. A file put
    back with an old date can't be told."""
    if not c.ran:
        return []
    ran = datetime.fromisoformat(c.ran).timestamp() + 1     # it is cut to the second
    parsed = {fx.tu.file for fx in c.x.c.after}
    found = []
    for path in sorted(c.from_disk - c.x.texts.keys()):
        try:
            newer = os.stat(path).st_mtime > ran
        except OSError:
            newer = path in parsed
        if newer:
            found.append(rel_path(c.x, path))
    return found


MAY = "these files outside the change may have changed since the review ran"
AS_NOW = f"{MAY}, and were read as they are now: "
OF_RUN, OF_FIRST = (f"{MAY}; the lines shown are those {of}: " for of in ("of the run", "that the first explanation read"))


def _since(c: Change, last: Last | None) -> list[str]:
    """A note naming them, and those whose lines aren't what the last read of the same run shows, whatever their date. It says whose
    lines are shown: a read whose batches rest on what they did has those of the run, unless its first one came after the edit."""
    held = last is not None and last.held
    if not (found := sorted({*_newer(c), *(last.outside if held else ())})):
        return []
    late = held and any(n.startswith((AS_NOW, OF_FIRST)) for n in last.read.notes)
    more = f" and {len(found) - NAMED} more" if len(found) > NAMED else ""
    return [(OF_FIRST if late else OF_RUN if held else AS_NOW) + ", ".join(found[:NAMED]) + more]


# ------------------------------------------------------------------ the read
def _limit(svc: Services) -> int:
    """How many characters a prompt may have: a share of the context of the model that is asked first."""
    llm = svc.cfg.llm
    tokens = llm.strong.context_tokens if svc.strong is not None and llm.strong is not None else llm.max_context_tokens
    return int(tokens * 4 * CHUNK_SHARE)


@dataclass
class Progress:
    """How far a read being made is, for the page of its creator. Whoever wants to know hands one in, and it is kept up to date."""
    step: Literal["", "reasons", "batches", "chapters", "points", "opening"] = ""          # "": the code is being read
    done: int = 0                     # chapters written
    of: int = 0                       # and how many there will be; 0: not known yet
    asks: list[tuple[int, Ask]] = field(default_factory=list)       # what the creators of the changelists can say already


class _Reader:
    """One guided read being made."""

    reuses = True                                          # lab/story_trial.py, which tries other prompts, turns it off

    def __init__(self, svc: Services, rid: int, fresh: bool, say: Callable[[str], None]):
        self.say = say
        self.last = last_read(svc.store, rid)
        self.limit = _limit(svc)
        self.c = gathered(svc, rid)
        self.ledger = Counted(svc.ledger) if svc.ledger is not None else None
        self.asker = Asker(svc.strong, self.ledger, rid, weak=svc.llm, store=svc.store, fresh=fresh)
        self.model = self.asker.first.model
        self.lacks: list[str] = []                         # what couldn't be written, as `GuidedRead.lacks`
        self.stays: set[str] = set()                       # the batches whose chapter is the one they had
        self.unasked: list[str] = []                       # what nothing was asked for, the budget or the model being gone
        self.notes: list[str] = []
        self.fine = {k for k, m in svc.store.point_marks(rid).items() if m["state"] == "fine"}          # as their creator says
        # what stands of the same run is used again without asking (R71)
        self.rests = self.reuses and not fresh and self.last is not None and self.last.same_run

    @property
    def alike(self) -> bool:
        """Whether what was written stands too, for the same model would be asked. The batches do whatever model it is (R76)."""
        return self.rests and self.last.read.model == self.model

    def told[T](self, name: str, step: Callable[[], T]) -> T:
        """A step's result. Whoever waits is told that it starts, and when no model was asked: it needed none, or
        the call couldn't be made."""
        before, refused = len(self.ledger.ids) if self.ledger is not None else -1, self.asker.refused
        self.say(f"{name} …")
        out = step()
        if self.ledger is not None and len(self.ledger.ids) == before:
            self.say(f"{name}: nothing was asked" if self.asker.refused == refused else f"{name}: not asked: {self.asker.stopped}")
        return out

    def reasons(self) -> list[ClReasons]:
        """Why each changelist was made. Without it the read goes on, and says of no changelist that it gives no reason."""
        c, failed, last = self.c, self.asker.failed, self.last
        if self.alike and last.read.found and REASONS not in last.read.lacks:
            self.notes += _notes_of(last.read, "reasons")
            return last.read.found
        try:
            out, notes = find_reasons(self.asker, c.parts, c.runs, c.cls_text, c.context, self.limit)
        except (TiersFailed, Refused) as e:
            out, notes = [], [f"reasons: {self.asker.stopped if isinstance(e, Refused) else e}; nobody looked why the changes were "
                              "made"]
        self.notes += notes
        if self.asker.failed > failed:
            self.lacks.append(REASONS)
            if last is not None and not last.same_run:     # what was found of the same code and words still holds
                has = {r.cl for r in out}
                out = sorted([*out, *(r for r in last.reasons(c.parts, c.runs, c.cls_text) if r.cl not in has)], key=lambda r: r.cl)
        return out

    def batches(self) -> list[Batch]:
        c, last = self.c, self.last
        if self.rests and BATCHES not in last.read.lacks and (there := last.batches(c.parts)) is not None:
            self.notes += _notes_of(last.read, "batches")
            return there
        try:
            out, notes = make_batches(self.asker, c.parts, c.ss, c.ps, c.runs, c.reach, c.uses, c.cls_text, c.context, self.limit)
        except (TiersFailed, Refused) as e:
            log.warning("the change of review %s could not be grouped into batches: %s", self.asker.rid, e)
            there = None if last is None else last.batches(c.parts) if last.same_run else \
                as_before(was, c.parts, c.runs, c.reach, c.cls_text) if (was := last.cut(c.runs)) else None
            if not there:
                raise ReadFailed(self.no_batches()) from e
            self.lacks.append(BATCHES)
            self.notes.append(f"batches: {as_cause(self.asker.cause)}; they are those of the explanation before")
            return there
        self.notes += notes
        return out

    def no_batches(self) -> str:
        return f"the changes could not be put in batches: {as_cause(self.asker.cause)}"

    def chapter(self, facts: ChapterFacts) -> Chapter:
        try:
            out, notes = write_chapter(self.asker, facts, self.limit)
        except TiersFailed as e:
            self.notes.append(f"chapter {facts.batch.id}: {e}; it has no explanation")
            return plain_chapter(facts)
        except Refused:
            self.unasked.append(facts.batch.id)
            return plain_chapter(facts)
        self.notes += notes
        return out

    def or_kept(self, facts: ChapterFacts, last: Last | None, reasons: Sequence[ClReasons]) -> Chapter:
        """The batch's chapter: written now, or the one it had, when that couldn't be, or when it says the same, or when nothing
        was answered since that it could say. `reasons`: those of now."""
        if self.alike and last.told_alike(facts, reasons):
            self.stays.add(facts.batch.id)
            return keep(last.of[facts.batch.id], facts)
        sent, failed, old = self.asker.sent, self.asker.failed, last.of.get(facts.batch.id) if last is not None else None
        noted = len(self.notes)
        out = self.chapter(facts)
        out.looked, out.knew, out.rests = mark_of(out, facts.batch), answered(facts.batch, reasons), told_with(facts.why)
        if old is not None and out.issue is not None and out.issue == (old.first or old).issue:        # the answer told it nothing
            out.knew = bool(out.knew and old.knew)
            out.rests = out.rests if old.rests is None else still_told(out.rests, old.rests)
        told = old is not None and old.source == "model"
        if (short := self.asker.failed > failed) and (told or out.source == "none"):
            self.lacks.append(facts.batch.id)
        if old is None or not (short and told or last.looked_at(old, out.looked, self.asker.sent == sent, facts)):
            return out
        if short and told:
            del self.notes[noted:]
            self.unasked = [i for i in self.unasked if i != facts.batch.id]
            self.notes.append(f"chapter {facts.batch.id}: {as_cause(self.asker.cause)}; it keeps the explanation it had")
        self.stays.add(facts.batch.id)
        was = last.batch(old)
        facts.batch.title, facts.batch.short = was.title, was.short             # a look may have given it others
        return keep(old, facts)

    def points(self, chapters: list[Chapter], facts: list[ChapterFacts], last: Last | None = None) -> None:
        """Takes out of the chapters what a second look finds wrong in them. It has judged those that stay already."""
        failed, new = self.asker.failed, [ch for ch in chapters if ch.batch not in self.stays]
        before = last.of if last is not None else None
        self.notes += check_points(self.asker, new, {f.batch.id: f for f in facts}, self.limit, before, self.fine)
        self.lacks += [LOOK] * (self.asker.failed > failed and any(ch.source != "none" for ch in new))

    def or_last(self, last: Last | None, whole: bool, f: Callable[[], OpeningFacts]) -> tuple[Opening, bool]:
        """The opening, and whether it was written now. `whole`: the batches are all those of the last read, whose opening stands
        when there can't be another, or when nothing that it tells of could be written."""
        old = Opening(headline=last.read.headline, systems=last.read.systems, passes=last.read.passes) \
            if last is not None and whole and last.read.systems else None
        if old is not None and {*last.of} == self.stays and (self.lacks or self.alike and OPENING not in last.read.lacks):
            return old, False
        failed, noted = self.asker.failed, len(self.notes)
        out = self.opening(f())
        if self.asker.failed == failed:
            return out, True
        self.lacks.append(OPENING)
        if old is None:
            return out, False
        del self.notes[noted:]
        self.unasked = [i for i in self.unasked if i != "the opening"]
        self.notes.append(f"opening: {as_cause(self.asker.cause)}; it stays as it was")
        return old, False

    def opening(self, f: OpeningFacts) -> Opening:
        try:
            out, notes = write_opening(self.asker, f, self.limit)
        except TiersFailed as e:
            out, notes = None, [f"opening: {e}; the first batch's title stands for the headline"]
        except Refused:
            self.unasked.append("the opening")
            out, notes = None, []
        self.notes += notes
        return out or plain_opening(f.batches)

    def stop_note(self) -> list[str]:
        """What went unasked, in reading order, and why."""
        if not self.unasked:
            return []
        return [f"{self.asker.stopped}; no explanation for " + ", ".join(sorted(self.unasked, key=lambda i: (len(i), i)))]


def _notes_of(read: GuidedRead, step: str) -> list[str]:
    return [n for n in read.notes if n.startswith(f"{step}: ")]


def _opening_facts(c: Change, batches: list[Batch], chapters: list[Chapter], facts: list[ChapterFacts]) -> OpeningFacts:
    comps, node_comp = build_components(c.x, c.ss, c.reading, c.per, details=c.details)
    return opening_facts(c.x, comps, node_comp, batches, chapters, facts)


def build_read(svc: Services, rid: int, fresh: bool = False, say: Callable[[str], None] = print) -> GuidedRead:
    """The guided read of a finished review, stored as blob `guided_read`. `fresh`: ask again also for what was answered
    before. `say` is told of each step. A chapter that fails, or that no call is left for, is a plain one, the smallest
    reach first. Raises ReadFailed, and stores no read, when there is nothing to read, no model, no batches, or when another
    read of the review is being made."""
    return make_read(svc, rid, fresh, say)[0]


def make_read(svc: Services, rid: int, fresh: bool = False, say: Callable[[str], None] = print,
              progress: Progress | None = None) -> tuple[GuidedRead, dict[str, ChapterFacts]]:
    """`build_read`, with the facts of each batch, by its id, for whoever goes on from there. What `say` raises ends it."""
    if svc.strong is None and svc.llm is None:
        raise ReadFailed("no model is configured (llm, or llm.strong)")
    with alone(svc.store, rid) as mine:
        if not mine:
            raise ReadFailed(f"a guided read of review {rid} is already being made")
        return _build(svc, rid, fresh, say, progress or Progress())


def _build(svc: Services, rid: int, fresh: bool, say: Callable[[str], None],
           now: Progress) -> tuple[GuidedRead, dict[str, ChapterFacts]]:
    from codetortoise.guided.making import shown  # it imports this module
    stamp = svc.store.stamps(rid).get("read")              # before what it stands for is read
    r = _Reader(svc, rid, fresh, say)
    now.step, last = "reasons", r.last
    reasons = r.told("reasons", r.reasons) if r.c.parts else []
    if r.lacks and last is not None and last.same_run and last.read.reasons:         # else its texts would be told without them
        raise ReadFailed(as_cause(r.asker.cause))
    now.step, now.asks = "batches", [(c.cl, q) for c in reasons if not c.plain for q in c.questions]
    batches = r.told("batches", r.batches)
    if not batches:
        raise ReadFailed(f"review {rid} changes nothing to explain")
    # what their creators were asked for joins them only here, so that neither the reasons nor the batches are asked about again
    given = svc.store.reasons_given(rid)
    found = reasons
    reasons, answers = with_given(found, r.c.parts, given), on_messages(given, batches)
    draws = scenes_on(svc) or bool(svc.store.scene_marks(rid) or svc.store.scene_requests(rid))
    facts = [r.c.facts(b, reasons, paths=draws, answers=answers) for b in batches]
    if last is not None:
        last.meet(facts)
        facts = [last.facts(f) for f in facts]
    if BATCHES in r.lacks and not any(ch.source != "none" for ch in last.of.values()):
        raise ReadFailed(r.no_batches())                   # they would be empty
    now.step, now.of, done = "chapters", len(facts), {}
    for f in sorted(facts, key=lambda f: -f.batch.reach):
        done[f.batch.id] = r.told(f"chapter {f.batch.id}", lambda f=f: r.or_kept(f, last, reasons))
        now.done += 1
    chapters = [done[b.id] for b in batches]
    ask_once(batches, chapters, r.c.runs)
    for ch, f in zip(chapters, facts, strict=True):
        ch.answered = answered_reasons(f, found, {(g["cl"], g["kind"]) for g in given if not g["about"]})
    ask_once(batches, chapters, r.c.runs, "answered")
    now.step = "points"
    r.told("points", lambda: r.points(chapters, facts, last))        # before the opening, which rests on them
    settle(batches, chapters, r.c.runs, given)
    now.step = "opening"
    grouped = last is not None and last.grouped(batches, r.c.runs)
    first, new = r.told("opening", lambda: r.or_last(last, grouped and len(last.of) == len(batches) or grouped and last.same_run,
                                                     lambda: _opening_facts(r.c, batches, chapters, facts)))
    if r.lacks and last is not None and last.same_run and (not grouped or not new and len(r.stays) == len(batches)):
        raise ReadFailed(as_cause(r.asker.cause), r.lacks)           # what is there is the same, or whole while this one isn't
    calls, tokens = r.ledger.spent() if r.ledger is not None else (0, (0, 0))
    read = GuidedRead(version=VERSION, model=r.model, **{k: getattr(first, k) for k in Opening.model_fields}, reasons=reasons,
                      found=found, batches=batches, chapters=chapters, runs=r.c.runs,
                      notes=r.notes + r.stop_note() + _since(r.c, last), lacks=r.lacks,
                      cause=as_cause(r.asker.cause) if r.lacks else "", calls=calls, tokens=tokens)

    def same_run() -> None:
        if _ready(svc, rid) != r.c.ran:
            raise ReadFailed(f"review {rid} was run again meanwhile, so this read explains old facts; its answers are kept")
    by = {f.batch.id: f for f in facts}
    # scenes are of the read they were drawn for, but those that its creator confirmed or changed stay with the lines they show
    from codetortoise.guided.marking import Placer, note_lines  # it imports this module
    note_lines(svc.store, rid)
    placer = Placer(by, read if last is not None and last.same_run else None)
    kept = _kept_scenes(rid, read, placer, last, r.stays)
    # whole files are gone through here, not below
    kept(svc.store.get_blob(rid, SCENES), svc.store.scene_marks(rid), svc.store.scene_requests(rid))
    from codetortoise.guided.rewriting import carrier  # it imports this module
    carry = carrier(read, by, r.stays)
    carry(svc.store.text_marks(rid))                       # so too

    def texts(rows: Rows) -> Rows:
        nonlocal read, carry
        if r.stays and last.same_run and svc.store.stamps(rid).get("read") != stamp and (
                at := shown(svc.store.get_blob(rid, BLOB))) is not None:             # their creator did something with a text
            read = with_texts(read, last, at, r.stays, by)
            carry = carrier(read, by, r.stays)
        read, rows = carry(rows)
        return rows
    aside = {BEFORE: None} if last is not None and not last.same_run else {}
    svc.store.change_scenes(rid, SCENES, kept, lambda _: {BLOB: read, ASKED: questions(read), **aside}, same_run, texts)
    _drop_marks(svc.store, rid)
    _carry_over(svc.store, rid, read)
    return read, by


def _kept_scenes(rid: int, read: GuidedRead, placer: Placer, last: Last | None,
                 stays: set[str]) -> Callable[[Any, Rows, Rows], tuple[Any, Rows, Rows]]:
    """The scenes of the last read that hold in this one, with what the creator did with them, and asked for there. The read stands
    without this."""
    from codetortoise.guided.marking import carried  # it imports this module

    def kept(raw: Any, marks: Rows, asked: Rows) -> tuple[Any, Rows, Rows]:
        asked = {k: r for k, r in asked.items() if r["state"] != "failed"}           # said of the read that is gone
        try:
            there = stored_scenes(raw or [], rid) if last is not None and last.same_run else last.scenes if last is not None else []
            return carried(keep_scenes(last, there, read, stays, placer) if last is not None else [], marks, asked, read, placer)
        except Exception:
            log.exception("what became of the animations of review %s couldn't be carried over", rid)
            return None, marks, asked
    return kept


def _drop_marks(store: Store, rid: int) -> None:
    """The marks of places that the read stored now doesn't name find nothing any more (R34). The read stands without this."""
    from codetortoise.guided.settling import own_marks  # it imports this module
    try:
        if mine := [k for k in store.list_marks(rid) if k.startswith(OWN_MARK)]:
            named = own_marks(store, rid)
            store.clear_marks(rid, [k for k in mine if k not in named])
    except Exception:
        log.exception("the marks of the last guided read of review %s couldn't be dropped", rid)


def _carry_over(store: Store, rid: int, read: GuidedRead) -> None:
    """What the creator did with the points of the last read, on those of this one. The read stands without this."""
    from codetortoise.points import carry_over  # it imports this module
    try:
        carry_over(store, rid, read)
    except Exception:
        log.exception("what became of the points of review %s couldn't be carried over", rid)


# ------------------------------------------------------------------ what is printed
def _outcome(ch: Chapter) -> str:
    if ch.source == "none":
        return "no explanation"
    n = len(ch.dropped)
    return f"{n} part{'s' * (n > 1)} dropped or cut" if n else "whole"


def summary(read: GuidedRead) -> list[str]:
    """The read in a few lines: how each chapter came out, what went wrong, and what it cost."""
    by = {c.batch: c for c in read.chapters}
    out = [read.headline, ""]
    for b in read.batches:
        cls = ", ".join(f"CL {c.cl}" + " part" * c.part for c in b.cls) or "no changelist"
        out.append(f"{b.id}  {b.title}  ({cls}): {_outcome(by[b.id])}")
        out += [f"    {why}"] if (why := by[b.id].reason(read.mostly(b))) else []
        out += [f"    {g.text}" for g in gaps(b, read.reasons) if g.text]
    out += ["", *(f"CL {c.cl}  why: {c.found()}" + "".join(f'; would ask: "{q.text}"' for q in c.questions)
                  for c in read.reasons)]
    out += ["", *(f"note: {n}" for n in read.notes)]
    sent, got = read.tokens
    return [*out, f"{read.calls} calls by {read.model}, {sent} tokens in, {got} out"]


def dry_run(svc: Services, rid: int, say: Callable[[str], None] = print) -> None:
    """Tells the change's parts and how much a read would send, and sends nothing. What a chapter's prompt holds is known only
    once a model has grouped the change, so the groups that the rules made count as the batches."""
    c, limit = gathered(svc, rid), _limit(svc)
    for p in c.parts:
        cls = ", ".join(f"CL {n}" for n in p.cls) or "no changelist"
        say(f"{p.id}  {cls}  {', '.join(p.files)}" + (f": {', '.join(p.names)}" if p.names else ""))
    first = len(grouping.prompt(c.parts, c.ss, c.ps, c.runs, c.cls_text, c.context, limit)[0])
    asked = len(motives.prompt(c.parts, c.runs, c.cls_text, c.context, limit).text)
    checked = len(reason_check.prompt([reason_check.Claims(n, [], []) for n in sorted(c.cls_text)], c.cls_text, c.context, limit))
    say(f"{len(c.parts)} parts; the prompt on the reasons has {asked} characters, the one that checks them {checked} and what "
        f"was found, the batching prompt has {first} characters")
    batches = by_story(c.parts, c.ss, c.runs, c.reach, c.uses, c.cls_text)
    if not batches:
        return
    facts = [c.facts(b) for b in batches]
    each = [len(chapter_prompt.prompt(f, limit).text) for f in facts]
    last = len(opening.prompt(_opening_facts(c, batches, [plain_chapter(f) for f in facts], facts), limit).text)
    last = min(limit, last + CHAPTER_CHARS * len(batches))
    looked = points.facts_size(facts, limit) + CHAPTER_CHARS * len(batches)
    fixed = [(motives.SYSTEM, motives.Answer), (reason_check.SYSTEM, reason_check.Answer),
             (grouping.SYSTEM, grouping.Answer),
             *[(chapter_prompt.SYSTEM, chapters.Answer)] * len(each), (points.SYSTEM, points.Answer),
             (opening.SYSTEM, opening.Answer)]
    total = asked + checked + first + sum(each) + looked + last
    total += sum(len(s) + len(json.dumps(a.model_json_schema())) for s, a in fixed)
    say(f"an estimate of the whole read, with the changes grouped by the rules instead of a model: {len(each) + 5} calls, "
        f"of {svc.cfg.llm.budget.read_per_review} that a run of the review allows (llm.budget.read_per_review); the "
        f"{len(each)} chapter prompts have {sum(each)} characters ({min(each)} to {max(each)}), the one that checks "
        f"them about {looked}, the opening's about {last}")
    say(f"about {round(total / TOKEN_CHARS, -2):.0f} input tokens with instructions, an estimate at "
        f"{TOKEN_CHARS} characters a token, if every answer is right at once; answers are not counted")
