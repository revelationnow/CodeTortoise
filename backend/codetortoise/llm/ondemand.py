"""On-demand AI (spec 2026-10-03 §4): explain one flow, finding, file or story when someone asks, once, for everyone.

Each explanation is one job (storyboard.Job) run through the ledger as the person who asked. Its context is rebuilt
from what the review stored; the result is stored with the review (the board, the findings, the file summaries).
"""
from __future__ import annotations

import difflib
import hashlib
import json
import threading
from datetime import UTC, datetime

from pydantic import BaseModel, Field

from codetortoise import boardstore
from codetortoise.board import Board
from codetortoise.design import ReadingDesign
from codetortoise.design_context import context_text, load_context
from codetortoise.design_pins import BLOB as PINS
from codetortoise.design_pins import load_pins, pin_of, story_pieces, story_titles, unpin
from codetortoise.detectors.base import Finding
from codetortoise.facts.model import Facts
from codetortoise.impact import ImpactModel
from codetortoise.llm.brief_context import brief_context
from codetortoise.llm.design import choose, design_key, has_part, put_part, rewrite_part
from codetortoise.llm.design import prompt as design_prompt
from codetortoise.llm.storyboard import (
    AiContext,
    Job,
    _facts_for_nodes,
    briefed_job,
    budget,
    finding_job,
    flow_job,
    run_job,
    story_job,
)
from codetortoise.llm.style import MODES, check_style
from codetortoise.llm.tiers import TiersFailed, tried_note
from codetortoise.provenance import merge, tag_board
from codetortoise.reading import Reading
from codetortoise.services import Services
from codetortoise.stories import StorySet
from codetortoise.vcs.model import ChangeSet

KINDS = ("flow", "finding", "file", "story")
_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()


class NotFound(LookupError):
    pass


class Unchecked(ValueError):
    """The AI answered, but its answer didn't cite the item's code or keep the house style; nothing is stored."""


class Changed(ValueError):
    """The review changed (a re-run) while the AI was answering; the answer is about the old change and isn't stored."""


class Pinned(ValueError):
    """The part is pinned: a rewrite would replace words its owner chose to keep."""


CHANGED = "the review changed while the AI was answering; nothing was changed. Ask again"
UNCHECKED = "the AI's answer didn't pass the checks (citations or house style); nothing was changed. Try again"
PINNED = "this part is pinned: its owner unpins it to rewrite it"


class _FileOut(BaseModel):
    summary: str
    check: list[str] = Field(default_factory=list)
    cites: list[str] = Field(default_factory=list)


def _lock(rid: int) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(rid, threading.Lock())


def context_for(svc: Services, rid: int) -> tuple[AiContext, Board, list[Finding], ChangeSet]:
    """The AI context of a review, from what its run stored."""
    from codetortoise.pipeline import collect_snippets
    store = svc.store
    impact = ImpactModel.model_validate(store.get_blob(rid, "impact") or {})
    cs = ChangeSet.model_validate(store.get_blob(rid, "changeset") or {"cls": [], "files": []})
    before, after = ([Facts.model_validate(f) for f in store.get_blob(rid, f"facts_{side}") or []]
                     for side in ("before", "after"))
    findings = store.list_findings(rid)
    board = boardstore.combined(store, rid) or Board(about={"intent": ""})    # a split review: all its boards
    snippets = collect_snippets(impact, cs, before, after) if impact.nodes else {}
    ctx = AiContext(impact, findings, snippets, svc.cfg.llm.max_context_tokens, store.get_blob(rid, "node_files"))
    return ctx, board, findings, cs


def file_job(ctx: AiContext, board: Board, cs: ChangeSet, path: str, summaries: dict, by: str) -> Job:
    """New: what changed in one file and what to check, from its diff, its functions' facts and its notes."""
    change = next((f for f in cs.files if f.depot == path), None)
    if change is None:
        raise NotFound(f"{path} is not in this change")
    nodes = [nid for nid, n in ctx.impact.nodes.items() if n.file == change.local and n.kind == "function"]
    diff = "\n".join(difflib.unified_diff(change.before.splitlines(), change.after.splitlines(), "before", "after",
                                          n=3, lineterm=""))
    notes = "\n".join(f"line {i.line} [{i.severity}] {i.title}: {i.text}" for i in board.impacts if i.path == path)
    parts = [f"FILE {path} ({change.action})\nDIFF:\n{diff}", "FUNCTIONS:\n" + _facts_for_nodes(ctx.impact, nodes),
             "NOTES:\n" + (notes or "none")]

    def apply(out: _FileOut) -> int:
        grounded = bool(set(out.cites) & (set(nodes) | {path}))   # it must cite the file or one of its functions
        ok = grounded and bool(out.summary.strip()) and not check_style(out.summary, "explanation")
        steps = [c for c in out.check if not check_style(c, "how-to")]
        summaries[path] = {"summary": out.summary if ok else "", "check": steps,
                           "files": merge([path], *(ctx.node_files.get(n) for n in nodes)) if ctx.node_files is not None
                           else None, "by": by, "at": datetime.now(UTC).isoformat(timespec="seconds")}
        return (0 if ok else 1) + len(out.check) - len(steps)
    prompt = ("Summarise this file for a reviewer: what changed and why it matters (summary), and what to check "
              "(check: a few steps). Cite the node ids you rely on, or the file's depot path.\n"
              f"Summary: {MODES['explanation']} Check: {MODES['how-to']}\n\n" + budget(parts, ctx.per_call))
    return Job("file", path, prompt, _FileOut, apply)


def explain(svc: Services, rid: int, user: str, kind: str, target: str) -> None:
    """Run one explanation as `user` and store it. Raises NotFound, Refused (over a limit), Unchecked, Changed or the
    LLM's error. The AI call runs without the review's lock (other explanations go on meanwhile); the result is
    stored under it, onto the review as it is then, and only if the change is still the one the AI saw."""
    if svc.llm is None or svc.ledger is None:
        raise RuntimeError("no LLM configured")
    ctx, board, findings, cs = context_for(svc, rid)
    seen = _fingerprint(svc, rid)
    if kind == "flow":
        fl = next((f for f in board.flows if f.id == target), None)
        if fl is None:
            raise NotFound(f"flow {target} not found")
        trial = fl.model_copy(update={"what_source": "template"})
        run_job(svc.llm, briefed_job(ctx, brief_context(svc.store, rid, flow=target), lambda: flow_job(ctx, trial)),
                svc.ledger, rid, user)
        if trial.what_source != "llm":
            raise Unchecked(UNCHECKED)
        with _lock(rid):
            _same(svc, rid, seen)
            held = boardstore.with_flow(svc.store, rid, target)          # the board holding the flow, as it is now
            now = next((f for f in held[1].flows if f.id == target and f.path == fl.path), None) if held else None
            if now is None:
                raise Changed(CHANGED)
            now.what, now.what_source, now.what_files, now.title = trial.what, "llm", trial.what_files, trial.title
            findings = svc.store.list_findings(rid)
            boardstore.put(svc.store, rid, held[0], tag_board(held[1], {f.id: f.files for f in findings}))
    elif kind == "finding":
        f = next((f for f in findings if f.id == target), None)
        if f is None:
            raise NotFound(f"finding {target} not found")
        trial = f.model_copy(update={"explanation": None})
        run_job(svc.llm, briefed_job(ctx, brief_context(svc.store, rid, finding=f), lambda: finding_job(ctx, trial)),
                svc.ledger, rid, user)
        if not trial.explanation:
            raise Unchecked(UNCHECKED)
        with _lock(rid):
            _same(svc, rid, seen)
            findings = svc.store.list_findings(rid)                     # as they are now (states may have changed)
            now = next((x for x in findings if x.id == target and x.kind == f.kind and x.title == f.title), None)
            if now is None:
                raise Changed(CHANGED)
            for k in ("explanation", "verify_steps", "hypotheses", "explain_files", "verdict", "verdict_reason", "severity"):
                setattr(now, k, getattr(trial, k))
            svc.store.put_findings(rid, findings)
            if f.severity != now.severity:            # a verdict on a side effect: its flows and stories follow
                boardstore.recolor(svc.store, rid, now, findings)
    elif kind == "story":
        d = boardstore.story(svc.store, rid, target)
        if d is None:
            raise NotFound(f"story {target} not found")
        if d.story.source == "tier1":
            raise NotFound(f"story {target} was written by the strong model; ask about it in a thread instead")
        trial = d.model_copy(deep=True)
        trial.story.text_source, trial.story.text_files = "template", None
        run_job(svc.llm, briefed_job(ctx, brief_context(svc.store, rid, story=target), lambda: story_job(ctx, trial)),
                svc.ledger, rid, user)
        if trial.story.text_source != "llm":
            raise Unchecked(UNCHECKED)
        with _lock(rid):
            _same(svc, rid, seen)
            now = boardstore.story(svc.store, rid, target)                # as stored now
            if now is None or now.story.nodes != d.story.nodes or now.story.flows != d.story.flows:
                raise Changed(CHANGED)
            now.story.title, now.story.summary, now.story.text_source = trial.story.title, trial.story.summary, "llm"
            now.story.text_files = trial.story.text_files
            boardstore.put_story(svc.store, rid, now)
    elif kind == "file":
        fresh: dict = {}
        change = next((c for c in cs.files if c.depot == target), None)
        nodes = [nid for nid, n in ctx.impact.nodes.items() if change and n.file == change.local and n.kind == "function"]
        run_job(svc.llm, briefed_job(ctx, brief_context(svc.store, rid, nodes=nodes),
                                     lambda: file_job(ctx, board, cs, target, fresh, user)), svc.ledger, rid, user)
        if not fresh.get(target, {}).get("summary"):
            raise Unchecked(UNCHECKED)
        with _lock(rid):
            _same(svc, rid, seen)
            summaries = svc.store.get_blob(rid, "file_summaries") or {}
            svc.store.put_blob(rid, "file_summaries", {**summaries, **fresh})
    else:
        raise NotFound(f"unknown kind {kind}")


def _fingerprint(svc: Services, rid: int) -> str:
    """What the AI was shown: the review's change set (a re-run on a new shelve changes it)."""
    return hashlib.sha256(json.dumps(svc.store.get_blob(rid, "changeset"), sort_keys=True).encode()).hexdigest()


def _same(svc: Services, rid: int, seen: str) -> None:
    if _fingerprint(svc, rid) != seen:
        raise Changed(CHANGED)


def check_target(svc: Services, rid: int, kind: str, target: str) -> None:
    """Fail fast (NotFound) before queueing an explanation of something that doesn't exist. A changes review has
    nothing to explain, its files included: an explanation builds on the analysis."""
    if svc.store.review_mode(rid) == "changes":
        raise NotFound("this review has no analysis: re-run it")
    if kind == "flow":
        if boardstore.with_flow(svc.store, rid, target) is None:
            raise NotFound(f"flow {target} not found")
    elif kind == "finding":
        if not any(f.id == target for f in svc.store.list_findings(rid)):
            raise NotFound(f"finding {target} not found")
    elif kind == "story":
        d = boardstore.story(svc.store, rid, target)
        if d is None:
            raise NotFound(f"story {target} not found")
        if d.story.source == "tier1":          # spec 2026-10-05-two-tier-stories §8: tier 2 never retells them
            raise NotFound(f"story {target} was written by the strong model; ask about it in a thread instead")
    elif kind == "file":
        cs = svc.store.get_blob(rid, "changeset") or {}
        if not any(f.get("depot") == target for f in cs.get("files", [])):
            raise NotFound(f"{target} is not in this change")
    else:
        raise NotFound(f"unknown kind {kind}")


def _design_now(svc: Services, rid: int) -> tuple[ReadingDesign, Reading, StorySet, str]:
    """Review `rid`'s design overview as stored now, and what its prompt reads: the reading, the stories and the design
    context's text. Raises NotFound when the review has none."""
    raw, read = svc.store.get_blob(rid, "reading_design"), svc.store.get_blob(rid, "reading")
    ss = boardstore.stories(svc.store, rid)
    if not raw or not read or ss is None:
        raise NotFound("the review has no design overview")
    return ReadingDesign.model_validate(raw), Reading.model_validate(read), ss, context_text(load_context(svc.store, rid))


def check_part(svc: Services, rid: int, part: str) -> None:
    """Fail fast before queueing a rewrite: NotFound for a part the design lacks, Pinned for a pinned one."""
    d = _design_now(svc, rid)[0]
    if not has_part(d, part):
        raise NotFound(f"{part} is not a part of the design overview")
    if d.sources.get(part) == "pinned":
        raise Pinned(PINNED)


def rewrite_design(svc: Services, rid: int, user: str, part: str, instruction: str = "") -> None:
    """Write part `part` of review `rid`'s design overview again as `user` (spec 2026-11-02 §10's AI menu), with their
    instruction when given, and store it for everyone. Raises NotFound, Refused (over a limit), Unchecked, Changed or
    the LLM's error. The AI call runs without the review's lock; the result lands under it on the design as it is then,
    only while that design is still the one the AI saw and the part is not pinned meanwhile. A later run of the same
    prompt keeps it (blob `design_chosen`)."""
    if svc.strong is None or svc.cfg.llm.strong is None:
        raise RuntimeError("no strong model is configured")
    model = svc.cfg.llm.strong.model
    d, r, ss, context = _design_now(svc, rid)
    if not has_part(d, part):
        raise NotFound(f"{part} is not a part of the design overview")
    if d.sources.get(part) == "pinned":                   # pinned while the job waited: no call spent on it
        raise Changed("the part was pinned while the rewrite waited; nothing was asked")
    seen = design_key(model, design_prompt(d, r, ss, context))
    try:
        new, _ = rewrite_part(svc.strong, svc.ledger, rid, user, d, r, ss, part, instruction, context)
    except TiersFailed as e:
        raise Unchecked(tried_note("the AI did not answer", e.failures, "nothing was changed. Try again")) from e
    if new is None:
        raise Unchecked(UNCHECKED)
    with _lock(rid):
        try:
            now, r, ss, context = _design_now(svc, rid)
        except NotFound:
            raise Changed(CHANGED) from None
        if design_key(model, design_prompt(now, r, ss, context)) != seen or not has_part(now, part):
            raise Changed(CHANGED)
        if now.sources.get(part) == "pinned":
            raise Changed("the part was pinned while the AI was answering; nothing was changed")
        put_part(now, new, part)
        chosen = choose(svc.store.get_blob(rid, "design_chosen"), seen, now, part)   # a re-run of this prompt keeps it
        svc.store.replace_blobs(rid, [], [], {"reading_design": now, "design_chosen": chosen})


def pin_design(svc: Services, rid: int, part: str, on: bool) -> None:
    """Pin part `part` of review `rid`'s design overview (`on`), or unpin it: a pin keeps the model's words through later
    runs of the design stage while they fit (codetortoise.design_pins); the words an unpin leaves showing are kept
    for later runs of the same prompt (blob `design_chosen`). Raises NotFound for a part the design lacks and
    Unchecked for one whose words are not the model's."""
    with _lock(rid):
        d, r, ss, context = _design_now(svc, rid)
        if not has_part(d, part):
            raise NotFound(f"{part} is not a part of the design overview")
        if on and d.sources.get(part) not in ("llm", "pinned"):
            raise Unchecked("only the AI's words are pinned; this part has none")
        held = {s.id: svc.store.get_blob(rid, boardstore.STORY + s.id) for s in ss.stories}   # stored, for their pieces
        pin = pin_of(d, part, story_titles(ss), story_pieces(ss, held))
        pins = unpin(d, load_pins(svc.store, rid), part) + ([pin] if on else [])   # however its pin was keyed
        puts: dict = {"reading_design": d, PINS: pins}
        if on:
            d.sources[part] = "pinned"
        elif d.sources.get(part) == "pinned":
            d.sources[part] = "llm"
            if svc.cfg.llm.strong is not None:
                key = design_key(svc.cfg.llm.strong.model, design_prompt(d, r, ss, context))
                puts["design_chosen"] = choose(svc.store.get_blob(rid, "design_chosen"), key, d, part)
        svc.store.replace_blobs(rid, [], [], puts)
