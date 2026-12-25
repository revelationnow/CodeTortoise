"""The guided read of a finished review, made in one go (spec 2026-12-24-guided-read §5, §7): the change in batches, a chapter
for each, the widest reach first, then the opening. It works on what the review's last run stored.

Each checked answer is kept as it arrives, under what it was asked, so that stopping half way loses nothing and a second
read asks only for what changed. Only a model's answers are kept: what failed is tried again next time."""
from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel

from codetortoise.board import _Ctx
from codetortoise.cltext import prompt_text
from codetortoise.components import build_components
from codetortoise.design_context import context_text, load_context
from codetortoise.gates import Sources
from codetortoise.guided.facts import ChapterFacts, chapter_checks, gather
from codetortoise.guided.model import ANSWERS, BLOB, Batch, Chapter, GuidedRead
from codetortoise.guided.parts import Part, Run, split_change
from codetortoise.guided.places import Cause, Place, complete, declaration_key, find_causes, find_places
from codetortoise.index.symbols import iter_source_files
from codetortoise.llm import batches as grouping
from codetortoise.llm import chapter_prompt, chapters, opening
from codetortoise.llm.batches import by_story, make_batches
from codetortoise.llm.chapters import plain_chapter, write_chapter
from codetortoise.llm.ledger import Refused
from codetortoise.llm.opening import Opening, OpeningFacts, opening_facts, plain_opening, write_opening
from codetortoise.llm.stories import CHUNK_SHARE
from codetortoise.llm.tiers import TiersFailed
from codetortoise.pieces import PieceSet
from codetortoise.pipeline import stored_analysis
from codetortoise.reading import Check, Reading, StoryReading, rel_path
from codetortoise.sequence import FileLines
from codetortoise.services import Services
from codetortoise.stories import StoryDetail, StorySet

VERSION = 1                           # raised when a prompt's meaning or a check changes: older answers are asked again
PURPOSES = (grouping.PURPOSE, chapters.PURPOSE, opening.PURPOSE)
NAMED = 5                             # files named in a note
TOKEN_CHARS = 3.5                     # characters to a token, roughly
CHAPTER_CHARS = 1500                  # what a chapter adds to the opening's prompt, roughly


class ReadFailed(Exception):
    """No read could be made; its text says why."""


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
    src: Sources
    includers: Callable[[str], set[str]]
    read_text: Callable[[str], str | None]
    from_disk: set[str]               # the files read as they are now, the run having stored no text of them
    reach: dict[str, set[str]]        # part -> the functions the change leaves alone that call it, read what it writes or
                                      # name its macros
    uses: set[tuple[str, str]]        # (a part, the part it depends on)

    def found(self, parts: list[str], checks: list[Check]) -> tuple[list[str], list[Cause], list[Place]]:
        """The changed functions of some parts, what they and the parts' declarations do, and the places that meets."""
        nodes = [n for n, pid in self.ps.node_piece.items() if pid in parts]
        mine = [p for p in self.parts if p.id in parts and p.kind == "declarations"]
        decls = [t for t in self.x.c.dm.types if any(t.name in p.names and rel_path(self.x, t.file) in p.files for p in mine)]
        causes = find_causes(self.x, self.src, nodes, decls, self.files)
        return nodes, causes, find_places(self.x, self.src, causes, checks, self.includers, self.read_text, self.files)

    def facts(self, batch: Batch) -> ChapterFacts:
        """Everything the batch's chapter may rest on."""
        checks = chapter_checks(batch, self.reading, self.x.c.findings, self.parts, self.ps.node_piece)
        nodes, causes, places = self.found(batch.parts, checks[0])
        known = {n for n in nodes if complete(self.x, n, self.src, self.files)}
        return gather(self.x, self.src, batch, self.runs, causes, places, checks, known, self.lines, self.context)


def _ready(svc: Services, rid: int) -> str:
    """When the review's last run parsed the code. Raises ReadFailed unless that run finished with a reading."""
    review = svc.store.get_review(rid)
    if review is None:
        raise ReadFailed(f"there is no review {rid}")
    if review["status"] not in ("done", "degraded"):
        raise ReadFailed(f"review {rid} is {review['status']}: a guided read needs a finished run")
    if svc.store.review_mode(rid) == "changes" or not all(
            svc.store.has_blob(rid, k) for k in ("reading", "stories", "changeset", "pieces", "diffmap", "impact")):
        raise ReadFailed(f"review {rid} has no analysis to explain: run it again with the analysis (configure a model, or set "
                         "analysis.without_ai: full)")
    return next((s["started_at"] for s in svc.store.list_stages(rid) if s["name"] == "facts"), None) or ""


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
    c = Change(ran=ran, x=x, ss=ss, ps=ps, details=details, reading=reading, per=per, lines=lines, parts=parts, runs=runs,
               files=iter_source_files(svc.cfg.workspace.root, also=(".inc",)),
               cls_text={m.cl: prompt_text(m.description) for m in x.c.cs.cls},
               context=context_text(load_context(store, rid)), src=Sources(x, read_text),
               includers=svc.index.transitive_includers, read_text=read_text, from_disk=from_disk, reach={}, uses=set())
    writers: dict[str, set[str]] = defaultdict(set)         # a newly written field's key -> the parts writing it
    # who names a type or a declaration is only sampled, and mostly runs as before; a macro's value goes where it is named
    macros = {declaration_key(x, t) for t in x.c.dm.types if t.kind.startswith("macro")}
    for p in parts:
        _, causes, places = c.found([p.id], [])
        c.reach[p.id] = {q.node for q in places if q.node and not q.changed and (q.kind != "use" or q.about in macros)}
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


def _since(c: Change) -> list[str]:
    """A note naming the files outside the change that were read as they are now and are newer than the run's parse, or
    gone since. A file put back with an old date can't be told."""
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
    if not found:
        return []
    more = f" and {len(found) - NAMED} more" if len(found) > NAMED else ""
    return ["these files outside the change may have changed since the review ran, and were read as they are now: "
            + ", ".join(found[:NAMED]) + more]


# ------------------------------------------------------------------ the answers kept
def _key(model: str, text: str, *more: str) -> str:
    return hashlib.sha256("|".join([str(VERSION), model, text, *more]).encode()).hexdigest()


def chapter_key(model: str, text: str, facts: ChapterFacts) -> str:
    """What a chapter is kept under. It points at lines and places, so the prompt alone doesn't do: the same prompt about
    code that has moved is asked again. The batch's number is left out: a chapter stays right when others come before it."""
    return _key(model, text, facts.model_dump_json(exclude={"batch": {"id"}}))


def _batches_key(model: str, text: str, c: Change) -> str:
    """What the batches are kept under: the prompt shows only some changed lines, and neither the reach nor the uses that
    their order rests on."""
    return _key(model, text, json.dumps([[p.model_dump() for p in c.parts],
                                         [[r.path, r.side, r.cl, r.part, r.rows] for r in c.runs],
                                         {k: sorted(v) for k, v in sorted(c.reach.items())}, sorted(c.uses)]))


class _Kept:
    """The review's checked answers, each stored as it arrives."""

    def __init__(self, svc: Services, rid: int, fresh: bool):
        self.store, self.rid, self.fresh = svc.store, rid, fresh
        self.all: dict[str, dict] = svc.store.get_blob(rid, ANSWERS) or {}

    def get(self, key: str) -> dict | None:
        return None if self.fresh else self.all.get(key)

    def put(self, key: str, step: str, answer: BaseModel | list[Batch], notes: list[str]) -> None:
        said = [b.model_dump() for b in answer] if isinstance(answer, list) else answer.model_dump()
        self.all[key] = {"step": step, "answer": said, "notes": notes}
        self.store.put_blob(self.rid, ANSWERS, self.all)


# ------------------------------------------------------------------ the read
def _limit(svc: Services) -> int:
    """How many characters a prompt may have: a share of the context of the model that is asked first."""
    llm = svc.cfg.llm
    tokens = llm.strong.context_tokens if svc.strong is not None and llm.strong is not None else llm.max_context_tokens
    return int(tokens * 4 * CHUNK_SHARE)


class _Reader:
    """One guided read being made."""

    def __init__(self, svc: Services, rid: int, fresh: bool, say: Callable[[str], None]):
        self.svc, self.rid, self.say = svc, rid, say
        self.model = (svc.strong or svc.llm).model
        self.limit = _limit(svc)
        self.c = gathered(svc, rid)
        self.kept = _Kept(svc, rid, fresh)
        self.spent = ""                                    # why the budget allows no further call
        self.notes: list[str] = []

    def batches(self) -> list[Batch]:
        c, svc = self.c, self.svc
        text, _ = grouping.prompt(c.parts, c.ss, c.ps, c.runs, c.cls_text, c.context, self.limit)
        key = _batches_key(self.model, text, c)
        if (hit := self.kept.get(key)) is not None:
            self.say("batches: kept from an earlier read")
            self.notes += hit["notes"]
            return [Batch.model_validate(b) for b in hit["answer"]]
        self.say(f"batches: asking {self.model}")
        try:
            out, notes = make_batches(svc.strong, svc.ledger, self.rid, c.parts, c.ss, c.ps, c.runs, c.reach, c.uses, c.cls_text,
                                      c.context, weak=svc.llm, limit=self.limit)
        except TiersFailed as e:
            raise ReadFailed(f"the change could not be grouped into batches: {e}") from e
        except Refused as e:
            raise ReadFailed(f"the change could not be grouped into batches: AI budget: {e.reason}") from e
        if any(not b.other for b in out):                  # else the model placed nothing
            self.kept.put(key, "batches", out, notes)
        self.notes += notes
        return out

    def chapter(self, facts: ChapterFacts) -> Chapter:
        svc, bid = self.svc, facts.batch.id
        key = chapter_key(self.model, chapter_prompt.prompt(facts, self.limit).text, facts)
        if (hit := self.kept.get(key)) is not None:
            self.say(f"chapter {bid}: kept from an earlier read")
            was = Chapter.model_validate(hit["answer"])
            self.notes += [f"chapter {bid}:" + n.removeprefix(f"chapter {was.batch}:") for n in hit["notes"]]
            return was.model_copy(update={"batch": bid})
        if self.spent:
            return plain_chapter(facts)
        self.say(f"chapter {bid}: asking {self.model}")
        try:
            out, notes = write_chapter(svc.strong, svc.ledger, self.rid, facts, self.limit, weak=svc.llm)
        except TiersFailed as e:
            self.notes.append(f"chapter {bid}: {e}; it has no explanation")
            return plain_chapter(facts)
        except Refused as e:
            self.spent = e.reason
            return plain_chapter(facts)
        if out.source == "model":
            self.kept.put(key, "chapter", out, notes)
        self.notes += notes
        return out

    def opening(self, f: OpeningFacts) -> Opening:
        svc = self.svc
        key = _key(self.model, opening.prompt(f, self.limit).text)
        if (hit := self.kept.get(key)) is not None:
            self.say("opening: kept from an earlier read")
            self.notes += hit["notes"]
            return Opening.model_validate(hit["answer"])
        if self.spent:
            return plain_opening(f.batches)
        self.say(f"opening: asking {self.model}")
        try:
            out, notes = write_opening(svc.strong, svc.ledger, self.rid, f, self.limit, weak=svc.llm)
        except TiersFailed as e:
            out, notes = None, [f"opening: {e}; the first batch's title stands for the headline"]
        except Refused as e:
            self.spent, out, notes = e.reason, None, []
        if out is not None:
            self.kept.put(key, "opening", out, notes)
        self.notes += notes
        return out or plain_opening(f.batches)


def _opening_facts(c: Change, batches: list[Batch], chapters: list[Chapter], facts: list[ChapterFacts]) -> OpeningFacts:
    comps, node_comp = build_components(c.x, c.ss, c.reading, c.per, details=c.details)
    return opening_facts(c.x, comps, node_comp, batches, chapters, facts)


def build_read(svc: Services, rid: int, fresh: bool = False, say: Callable[[str], None] = print) -> GuidedRead:
    """The guided read of a finished review, stored as blob `guided_read`. `fresh`: ask again also for what was answered
    before. `say` is told of each step. A chapter that fails, or that the budget has no call for, is a plain one, the
    smallest reach first. Raises ReadFailed, and stores no read, when there is nothing to read, no model, or no batches."""
    if svc.strong is None and svc.llm is None:
        raise ReadFailed("no model is configured (llm, or llm.strong)")
    since = svc.ledger.last_call() if svc.ledger is not None else 0
    r = _Reader(svc, rid, fresh, say)
    batches = r.batches()
    if not batches:
        raise ReadFailed(f"review {rid} changes nothing to explain")
    facts = [r.c.facts(b) for b in batches]
    done = {f.batch.id: r.chapter(f) for f in sorted(facts, key=lambda f: -f.batch.reach)}
    chapters = [done[b.id] for b in batches]
    first = r.opening(_opening_facts(r.c, batches, chapters, facts))
    notes = r.notes + _budget_note(r.spent, chapters) + _since(r.c)
    calls, tokens = svc.ledger.spent(rid, PURPOSES, since) if svc.ledger is not None else (0, (0, 0))
    read = GuidedRead(version=VERSION, model=r.model, **{k: getattr(first, k) for k in Opening.model_fields}, batches=batches,
                      chapters=chapters, runs=r.c.runs, notes=notes, calls=calls, tokens=tokens)
    if _ready(svc, rid) != r.c.ran:
        raise ReadFailed(f"review {rid} was run again meanwhile, so this read explains old facts; its answers are kept")
    svc.store.put_blob(rid, BLOB, read)
    return read


def _budget_note(spent: str, chapters: list[Chapter]) -> list[str]:
    if not spent:
        return []
    plain = [c.batch for c in chapters if c.source == "none"]
    return [f"AI budget: {spent}; no explanation for " + ", ".join([*plain, "the opening"])]


# ------------------------------------------------------------------ what is printed
def _outcome(ch: Chapter) -> str:
    if ch.source == "none":
        return "no explanation"
    n = len(ch.dropped)
    return f"{n} part{'s' * (n > 1)} dropped" if n else "whole"


def summary(read: GuidedRead) -> list[str]:
    """The read in a few lines: how each chapter came out, what went wrong, and what it cost."""
    by = {c.batch: c for c in read.chapters}
    out = [read.headline, ""]
    for b in read.batches:
        cls = ", ".join(f"CL {c.cl}" + " part" * c.part for c in b.cls) or "no changelist"
        out.append(f"{b.id}  {b.title}  ({cls}): {_outcome(by[b.id])}")
    out += ["", *(f"note: {n}" for n in read.notes)]
    sent, got = read.tokens
    return [*out, f"{read.calls} calls by {read.model}, {sent} tokens in, {got} out"]


def dry_run(svc: Services, rid: int, say: Callable[[str], None] = print) -> None:
    """Tells the change's parts and how much a read would send, and sends nothing. What a chapter's prompt holds is known only
    once a model has grouped the change, so each story counts as a batch."""
    c, limit = gathered(svc, rid), _limit(svc)
    for p in c.parts:
        cls = ", ".join(f"CL {n}" for n in p.cls) or "no changelist"
        say(f"{p.id}  {cls}  {', '.join(p.files)}" + (f": {', '.join(p.names)}" if p.names else ""))
    first = len(grouping.prompt(c.parts, c.ss, c.ps, c.runs, c.cls_text, c.context, limit)[0])
    say(f"{len(c.parts)} parts; the batching prompt has {first} characters")
    batches = by_story(c.parts, c.ss, c.runs, c.reach, c.uses, c.cls_text)
    if not batches:
        return
    facts = [c.facts(b) for b in batches]
    each = [len(chapter_prompt.prompt(f, limit).text) for f in facts]
    last = len(opening.prompt(_opening_facts(c, batches, [plain_chapter(f) for f in facts], facts), limit).text)
    last = min(limit, last + CHAPTER_CHARS * len(batches))
    fixed = [(grouping.SYSTEM, grouping.Answer), *[(chapter_prompt.SYSTEM, chapters.Answer)] * len(each),
             (opening.SYSTEM, opening.Answer)]
    total = first + sum(each) + last + sum(len(s) + len(json.dumps(a.model_json_schema())) for s, a in fixed)
    say(f"an estimate of the whole read, as if each story were a batch: {len(each) + 2} calls; the {len(each)} chapter prompts "
        f"have {sum(each)} characters ({min(each)} to {max(each)}), the opening's about {last}")
    say(f"about {round(total / TOKEN_CHARS, -2):.0f} input tokens with instructions, if no answer is asked for again; answers are "
        "not counted")
