"""What a new explanation keeps of the one that it replaces (spec 2026-12-27-issue-then-solution §6; ruling R67). A batch whose text
couldn't be written anew keeps the chapter it had, as long as all that code knows of it is the same; so does one whose text came out
as it was, for a second look has judged it already. A text on other code is never kept.

On the same run of the review the code is the same, so the batches are those that there are, and all that wasn't answered anew is as
it was, whatever became of the files outside the change meanwhile (ruling R71)."""
from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from codetortoise.guided.blobs import BEFORE, BLOB, SCENES
from codetortoise.guided.facts import ChapterFacts, fits
from codetortoise.guided.gaps import answered, gaps, told_before
from codetortoise.guided.model import Batch, Chapter, ClReasons, First, GuidedRead, Snippet
from codetortoise.guided.parts import Part, Run
from codetortoise.guided.scenes import ChapterScene, stored_scenes, wanted
from codetortoise.llm.chapter_answer import missing_reasons, settle
from codetortoise.llm.client import UNUSABLE
from codetortoise.llm.reasons import why as reasons_of
from codetortoise.store import Store

NOT_LOOKED = "nobody checked the issues, solutions and points"       # in a note, of a second look that wasn't had
NUMBERS = {"node", "field", "about", "shape"}              # what names a node of the change: another run counts them anew
# beside the ids of batches in `GuidedRead.lacks`. BATCHES: no model put the change in batches, so they are as they were, or as code
# has them
OPENING, LOOK, REASONS, BATCHES = "opening", "look", "reasons", "batches"
# what "Show it" and Undo change of a chapter
TEXTS = ("issue", "solution", "lost", "behind", "first", "touches", "knew_again", "rests_again")


# ------------------------------------------------------------------ the read before
@dataclass
class Last:
    """The read that a new one replaces, and its scenes. `same_run`: of the same run of the review, so of the same code."""
    read: GuidedRead
    scenes: list[ChapterScene]
    same_run: bool
    of: dict[str, Chapter] = field(default_factory=dict)   # by the id of the batch now: its chapter before
    outside: set[str] = field(default_factory=set)         # the files whose lines aren't those that its chapters show any more
    held: bool = False                                     # whether a batch rests on what it did, and not on what is there now

    def meet(self, facts: Sequence[ChapterFacts]) -> None:
        """Finds the batches again: on the same run by their parts, else those of which all that code knows is the same."""
        for ch in self.read.chapters:
            if ch.knew is None:                            # it is from before this was kept
                ch.knew = any(b.id == ch.batch and answered(b, self.read.reasons) for b in self.read.batches)
            ch.rests = next((told_before(self.read, b, ch) for b in self.read.batches if b.id == ch.batch), ch.rests)
        if self.same_run:
            by = {tuple(b.parts): b.id for b in self.read.batches}
            there = {ch.batch: ch for ch in self.read.chapters}
            self.of = {f.batch.id: ch for f in facts if (ch := there.get(by.get(tuple(f.batch.parts), ""))) is not None}
            return
        there = [*self.read.chapters]
        for f in facts:
            if (ch := next((ch for ch in there if _same(ch, f)), None)) is not None:
                there.remove(ch)
                self.of[f.batch.id] = ch

    def facts(self, f: ChapterFacts) -> ChapterFacts:
        """What the batch's chapter rests on: on the same run what it rested on."""
        old = self.of.get(f.batch.id)
        if not self.same_run or old is None or (out := as_told(old, f)) is f:
            return f
        self.held = True
        self.outside |= f.texts.keys() - out.texts.keys()
        return out

    def batch(self, ch: Chapter) -> Batch:
        return next(b for b in self.read.batches if b.id == ch.batch)

    def grouped(self, batches: Sequence[Batch], runs: Sequence[Run]) -> bool:
        """Whether these are its batches. `runs`: of the change now."""
        if self.same_run:
            return [b.parts for b in batches] == [b.parts for b in self.read.batches]
        same = _found(self.read.runs, runs).same
        return [{*b.parts} for b in batches] == [{same.get(i, "") for i in b.parts} for b in self.read.batches]

    def batches(self, parts: Sequence[Part]) -> list[Batch] | None:
        """Its batches, to be used again. None: they aren't those of these parts."""
        if not self.same_run or sorted(i for b in self.read.batches for i in b.parts) != sorted(p.id for p in parts):
            return None
        return [b.model_copy(deep=True) for b in self.read.batches]

    def cut(self, runs: Sequence[Run]) -> list[tuple[Batch, list[str], bool]]:
        """After a new run, its batches with the parts of now that they still have, and whether all their code is the same."""
        at = _found(self.read.runs, runs)
        return [(b, mine, all(i in at.same for i in b.parts)) for b in self.read.batches
                if (mine := [at.now[i] for i in b.parts if i in at.now])]

    def reasons(self, parts: Sequence[Part], runs: Sequence[Run], cls_text: Mapping[int, str]) -> list[ClReasons]:
        """What was found on the changelists whose description is the same, as far as it is about the same code. What their creators
        would be asked goes when any of a changelist's code is another: code asks then."""
        same = _found(self.read.runs, runs).same
        said = {c.cl: c.author_text for b in self.read.batches for c in b.cls}
        out = []
        for c in self.read.found:
            mine = [p.id for p in parts if c.cl in p.cls]
            if not mine or cls_text.get(c.cl, "") != said.get(c.cl):
                continue
            some = [r.model_copy(update={"parts": [same[i] for i in r.parts if i in same]}) for r in c.reasons]
            whole = {same.get(i, "") for i in c.parts} == {*mine}
            out.append(c.model_copy(update={"parts": mine, "reasons": [r for r in some if r.parts], "plain": c.plain and whole,
                                            "questions": c.questions if whole else []}))
        return out

    def told_alike(self, f: ChapterFacts, reasons: Sequence[ClReasons]) -> bool:
        """On the same run: whether the batch's chapter, which is there and was looked at, was made with the same reasons as it
        would be now, so that there is nothing to ask. One of which something is noted may come out better. `reasons`: those of
        now."""
        old = self.of.get(f.batch.id)
        if not self.same_run or old is None or old.source != "model" or old.batch in self.read.lacks or old.looked == "" or any(
                n.startswith(f"chapter {old.batch}: ") for n in self.read.notes) or (
                old.looked is None and any(NOT_LOOKED in n for n in self.read.notes)):
            return False
        b, cls = self.batch(old), {c.cl for c in f.batch.cls}
        about = [r for ch in self.read.chapters for r in ch.why if r.about and r.cl in cls]
        was = [*reasons_of(b, self.read.reasons), *about]
        return {*map(repr, was)} == {*map(repr, f.why)} and gaps(b, self.read.reasons) == gaps(b, [*reasons])

    def looked_at(self, ch: Chapter, mark: str, from_kept: bool, facts: ChapterFacts) -> bool:
        """Whether a second look has judged this very text. `from_kept`: no model was asked for what it was made of now, which
        tells it of a chapter from before `looked` was kept."""
        if ch.looked is not None:
            return ch.looked == mark
        return from_kept and [_why(r) for r in ch.why] == [_why(r) for r in facts.why] and not any(
            NOT_LOOKED in n for n in self.read.notes)


def last_read(store: Store, rid: int) -> Last | None:
    from codetortoise.guided.making import shown  # it imports this module
    found = store.get_blobs(rid, [BLOB, SCENES])
    if (read := shown(found.get(BLOB))) is not None:
        return Last(read, stored_scenes(found.get(SCENES) or [], rid), True)
    before = store.get_blob(rid, BEFORE) or {}
    if (read := shown(before.get("read"))) is not None:
        return Last(read, stored_scenes(before.get("scenes") or [], rid), False)
    return None


def put_aside(store: Store, rid: int) -> dict[str, Any]:
    """What a run of the review keeps of the read that it drops: the blob to store, if there is a read."""
    found = store.get_blobs(rid, [BLOB, SCENES])
    return {BEFORE: {"read": found[BLOB], "scenes": found.get(SCENES)}} if found.get(BLOB) is not None else {}


def as_told(ch: Chapter, f: ChapterFacts) -> ChapterFacts:
    """The facts that a chapter rests on, of the same run as `f`, which are those of now. They differ when a file outside the change
    says something else by now: what the run found there isn't on those lines any more. The facts of the chapter have no text of
    such a file, whatever its date, for by its lines another would be shown (`texts`)."""
    if _same(ch, f) and all(fits(s, f.texts) for s in ch.behind):
        return f
    places = {p.id: p for p in ch.places}
    texts = {path: t for path, t in f.texts.items() if all(fits(s, f.texts) for s in (*ch.snippets, *ch.behind) if s.path == path)}

    there = {(s.id, s.path, s.first, *s.rows) for s in f.behind if s.path in texts}
    moved = {s.id for s in ch.behind if (s.id, s.path, s.first, *s.rows) not in there}         # the others name what they did

    def round_it(s: Snippet) -> bool:
        p = places.get(s.id)                               # another place may have its id by now
        return p is not None and p.at.path == s.path and s.first <= p.at.line < s.first + len(s.rows)
    return f.model_copy(update={
        "causes": ch.causes, "places": ch.places, "texts": texts,
        "code": [s for s in ch.snippets if s.id not in places], "around": [s for s in ch.snippets if s.id in places],
        "fuller": [s for s in f.fuller if s.path in texts and round_it(s)],
        "behind": [*(s for s in ch.behind if s.id in moved),
                   *(s for s in f.behind if s.id not in moved and s.path in texts)]})


def _bare(some: Sequence[Any]) -> list[dict]:
    return [x.model_dump(exclude=NUMBERS) for x in some]


def _same(ch: Chapter, f: ChapterFacts) -> bool:
    keys = {k.key for k in (*f.offered, *f.unknown)}
    known = {k for p in (*ch.points, *ch.connections, *ch.unknown) for k in p.checks} | {a.check for a in (*ch.also, *ch.untested)}
    return (ch.snippets == [*f.code, *f.around] and _bare(ch.causes) == _bare(f.causes) and _bare(ch.places) == _bare(f.places)
            and known == keys)


@dataclass
class _Again:
    """The parts of a run in the next one: each part of then -> that of now."""
    now: dict[str, str]                                    # those that still have a line of theirs, or all of it
    same: dict[str, str]                                   # and those with the very same lines


def _found(old: Sequence[Run], new: Sequence[Run]) -> _Again:
    """Their numbers say nothing: another run counts the parts anew. A part is known by the lines that it changes."""
    def lines(runs: Sequence[Run]) -> dict[str, Counter[tuple]]:
        out: dict[str, Counter[tuple]] = {}
        for r in runs:
            out.setdefault(r.part, Counter()).update((r.path, r.side, row) for row in r.rows)
        return out
    was, now = lines(old), lines(new)
    pairs = sorted(((-(both.total() == a.total() == b.total()), -sum(n for (_, _, row), n in both.items() if row.strip()), i, j)
                    for i, a in was.items() for j, b in now.items() if (both := a & b)), key=lambda p: p[:2])
    out = _Again({}, {})
    for same, n, i, j in pairs:                            # the very same first, then those with most lines in common
        if i in out.now or j in out.now.values() or not (same or n):
            continue
        out.now[i] = j
        if same:
            out.same[i] = j
    return out


# ------------------------------------------------------------------ a chapter
def _why(r: Any) -> tuple:
    return r.cl, r.kind, r.about, r.quote, r.source


def mark_of(ch: Chapter, b: Batch) -> str:
    """What a second look judges of a batch: its names, and all that a model wrote of it."""
    said = [b.title, b.short, ch.kind, *(t and (t.title, t.what, t.hit, t.cites) for t in (ch.issue, ch.solution)), ch.lost,
            [(p.kind, p.title, p.what, p.hit, p.ask, p.cites, p.places, p.checks) for p in ch.points if p.kind != "reason"],
            [(d.quote, d.text, d.cites) for d in ch.disputes], [(c.cause, c.place, c.verdict, c.text) for c in ch.connections],
            [(s.text, s.cites) for s in ch.to_check], [(s.text, s.cites) for s in ch.unknown if not s.checks],
            [_why(r) for r in ch.why]]
    return hashlib.sha256(repr(said).encode("utf-8", "replace")).hexdigest()[:16]


def keep(old: Chapter, f: ChapterFacts) -> Chapter:
    """The chapter a batch had, whole, on its facts of now: only what the ids of its texts name, and what code says of the reasons
    that are missing, is told anew."""
    ids, extra = _ids(old, f)

    def cites(x: Any) -> Any:
        return x and x.model_copy(update={"cites": [ids.get(i, i) for i in x.cites if ids.get(i, i)]})
    new = old.model_copy(deep=True, update={
        "batch": f.batch.id, "why": f.why, "rewritten": f.rewritten, "causes": f.causes, "places": f.places,
        "snippets": [*f.code, *f.around]})
    new.issue, new.solution = cites(old.issue), cites(old.solution)
    for slot in ("connections", "disputes", "to_check", "unknown"):
        setattr(new, slot, [cites(x) for x in getattr(old, slot)])
    new.points = [cites(p) for p in old.points if p.kind != "reason"]
    new.points += missing_reasons(f, new.disputes)
    if old.first is not None:
        new.first = First(issue=cites(old.first.issue), solution=cites(old.first.solution), lost=old.first.lost)
    settle(new, f)
    new.behind += extra
    return new


def _ids(old: Chapter, f: ChapterFacts) -> tuple[dict[str, str], list[Snippet]]:
    """What the ids of code behind the change and of reasons are now, "" for one that names nothing any more; and the code behind
    the change that isn't among the facts of now. All others are the same."""
    def says(s: Snippet) -> tuple:
        return s.path, s.side, s.first, tuple(s.rows)
    now, taken = {says(s): s.id for s in f.behind}, {s.id for s in f.behind}
    ids, extra = {}, []
    for i in dict.fromkeys(s.id for s in old.behind):
        mine = [s for s in old.behind if s.id == i]
        if (at := next((now[says(s)] for s in mine if says(s) in now), None)) is None:
            at = next(f"H{n}" for n in range(1, len(taken) + 2) if f"H{n}" not in taken)
            taken.add(at)
            extra += [s.model_copy(update={"id": at}) for s in mine]
        ids[i] = at
    reasons = {_why(r): f"R{n}" for n, r in reversed([*enumerate(f.why, 1)])}
    return ids | {f"R{n}": reasons.get(_why(r), "") for n, r in enumerate(old.why, 1)}, extra


def with_texts(read: GuidedRead, last: Last, now: GuidedRead, stays: Collection[str],
               facts: Mapping[str, ChapterFacts]) -> GuidedRead:
    """The read, whose batches that stay have the texts that these have by now: their creator may have changed one meanwhile."""
    there = {ch.batch: ch for ch in now.chapters}

    def of(ch: Chapter) -> Chapter:
        if ch.batch not in stays or (mine := there.get(last.of[ch.batch].batch)) is None:
            return ch
        kept = keep(mine, facts[ch.batch])
        return ch.model_copy(update={k: getattr(kept, k) for k in TEXTS})
    return read.model_copy(update={"chapters": [of(ch) for ch in read.chapters]})


# ------------------------------------------------------------------ the scenes
def keep_scenes(last: Last, scenes: Sequence[ChapterScene], read: GuidedRead, stays: Collection[str],
                placer: Any) -> list[ChapterScene]:
    """The scenes of the last read that this one still wants. Where the text is another they are `stale`: they stand until a new one
    is drawn."""
    home, wants = {ch.batch: b for b, ch in last.of.items()}, {(ch.batch, p.key if p else "") for ch, p in wanted(read)}
    out = []
    for s in scenes:
        batch = home.get(s.batch, "")
        if (batch, s.point) not in wants or s.scene is None and (s.missing or batch not in stays):
            continue
        if (now := s if last.same_run else placer.moved(s)) is not None:
            out.append(now.model_copy(update={"batch": batch, "stale": batch not in stays or s.stale}))
    return out


# ------------------------------------------------------------------ what is said of it
def as_cause(plain: str) -> str:
    """Why a model gave nothing, after a colon."""
    text = (plain or UNUSABLE).rstrip(".").replace(": ", "; ")
    return text[0].lower() + text[1:]


def _some(numbers: list[int]) -> str:
    said = [str(n) for n in numbers]
    return ("batch " if len(said) == 1 else "batches ") + (", ".join(said[:-1]) + " and " + said[-1] if len(said) > 1 else said[0])


def lacking(read: GuidedRead) -> str:
    """What is missing from a read, why, and what stands instead, in a sentence or two for its creator; "": nothing is."""
    if not read.lacks:
        return ""
    lacks, told = {*read.lacks}, {ch.batch: ch.source != "none" for ch in read.chapters}
    kept = [n for n, b in enumerate(read.batches, 1) if b.id in lacks and told[b.id]]
    none = [n for n, b in enumerate(read.batches, 1) if b.id in lacks and not told[b.id]]
    rows = []
    if kept:
        rows.append(f"{_some(kept)} {'keeps the explanation it' if len(kept) == 1 else 'keep the explanations they'} had")
    if none:
        rows.append("no batch has an explanation" if len(none) == len(read.batches)
                    else f"{_some(none)} {'has' if len(none) == 1 else 'have'} no explanation")
    if OPENING in lacks:
        rows.append("the overview says what it said before" if read.systems else "the overview has only the name of a batch")
    if LOOK in lacks:
        rows.append("nobody checked the new texts")
    if BATCHES in lacks:
        rows.append("the changes are in the batches that they were in before")
    if REASONS in lacks:
        rows.append("nobody looked again why they were made" if read.found and BATCHES in lacks else
                    f"nobody looked {'again ' * bool(read.found)}why the changes were made")
    text = ", ".join(rows[:-1]) + " and " + rows[-1] if len(rows) > 1 else rows[0]
    return f"{read.cause}. {text[0].upper()}{text[1:]}."
