"""Staged review pipeline and background job runner."""
from __future__ import annotations

import hashlib
import logging
import queue
import threading
import time
import traceback
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from codetortoise import boardstore, filestore
from codetortoise.attribution import changed_functions, unparsed
from codetortoise.board import BoardContext, analyse, build_boards, is_test_path
from codetortoise.brief import Brief, cache_key
from codetortoise.cltext import prompt_text
from codetortoise.config import Config, seed_name
from codetortoise.design import build_design
from codetortoise.design_context import BLOB as CONTEXT
from codetortoise.design_context import context_text, load_context
from codetortoise.design_pins import BLOB as PINS
from codetortoise.design_pins import apply_pins, load_pins, story_pieces, story_titles
from codetortoise.detectors.base import DetectorContext, renumber, run_detectors
from codetortoise.diffmap import DiffMap, map_changes
from codetortoise.facts.model import Facts, relative_records
from codetortoise.facts.runner import build_requests, parse_summary, run_extraction
from codetortoise.facts.treesitter_extractor import extract_tu_treesitter
from codetortoise.facts_prep import prepare_facts
from codetortoise.grouping import StoryPlan, rules_plan
from codetortoise.guided.blobs import ASKED as READ_ASKED
from codetortoise.guided.blobs import BLOB as GUIDED_READ
from codetortoise.guided.blobs import CALLERS as READ_CALLERS
from codetortoise.guided.blobs import CALLS_FROM, OWN_MARK
from codetortoise.guided.blobs import REPLIES as READ_REPLIES
from codetortoise.guided.blobs import SCENES as READ_SCENES
from codetortoise.guided.blobs import STATE as READ_STATE
from codetortoise.impact import ImpactModel, build_impact
from codetortoise.layers import LayerModel
from codetortoise.llm.account import write_accounts
from codetortoise.llm.brief_context import brief_context
from codetortoise.llm.design import apply_chosen, apply_design_text, design_key, design_text, write_design
from codetortoise.llm.design import prompt as design_prompt
from codetortoise.llm.intro import INTRO_VERSION, write_intro
from codetortoise.llm.intro import prompt as intro_prompt
from codetortoise.llm.review import apply_verdicts, review_stories
from codetortoise.llm.stories import STORY_RULES_VERSION, form_stories
from codetortoise.llm.storyboard import AiContext, build_storyboard, judge_side_effects
from codetortoise.llm.threads import prompt as threads_prompt
from codetortoise.llm.threads import write_threads
from codetortoise.paths import canon
from codetortoise.pieces import build_pieces
from codetortoise.provenance import finding_files, impact_node_files, local_files
from codetortoise.reading import (
    READING_VERSION,
    Reading,
    RouteStep,
    StoryReading,
    build_reading,
    fixed_introduction,
    fixed_whole,
    headline_facts,
    thread_files,
)
from codetortoise.repeated import find_repeated
from codetortoise.running import alone
from codetortoise.sequence import file_lines
from codetortoise.services import Services
from codetortoise.sinks import marks as sink_marks
from codetortoise.stories import build_stories
from codetortoise.swarm import SwarmError
from codetortoise.targets import resolve_targets
from codetortoise.tu_select import TuSelection, field_follow_up, select_tus
from codetortoise.vcs.model import ChangeSet

if TYPE_CHECKING:
    from codetortoise.guided.making import Making

log = logging.getLogger(__name__)


def _read_text(path: str) -> str | None:
    """A workspace file's text, for the header facts' search of files outside the change."""
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return None

STAGES = ["ingest", "swarm_read", "diffmap", "tu_select", "layers", "facts", "impact", "detectors", "pieces", "stories",
          "review", "verdicts", "board", "llm", "reading", "design", "finalize"]
CHANGES_STAGES = ["ingest", "swarm_read", "finalize"]          # a run that reads the changes and stops
DEPS = {"swarm_read": ["ingest"], "diffmap": ["ingest"], "tu_select": ["diffmap"], "facts": ["tu_select"],
        "impact": ["facts", "tu_select", "diffmap"], "detectors": ["impact"], "pieces": ["impact", "detectors"],
        "stories": ["pieces"], "review": ["stories"], "verdicts": ["detectors"], "board": ["impact", "detectors"],
        "llm": ["detectors"], "reading": ["board"], "design": ["reading"]}


class Degraded(Exception):
    """Stage completed with a warning; its outputs are usable."""


def _snippet(text: str, start: int, end: int, max_lines: int = 120) -> str:
    lines = text.splitlines()
    chunk = lines[max(0, start - 1): min(len(lines), end, start - 1 + max_lines)]
    return "\n".join(f"{start + i:5d} {l}" for i, l in enumerate(chunk))


def collect_snippets(impact: ImpactModel, cs: ChangeSet, before: list[Facts], after: list[Facts],
                     limit: int = 40) -> dict[str, str]:
    """Node id -> its function's numbered lines: the after side's, or the before side's for a removed one."""
    old, new = ({f.local: f.before for f in cs.files}, {f.local: f.after for f in cs.files})
    # by definition, not usr alone: tree-sitter gives every definition of a name in a file one usr
    old_ends, new_ends = ({(f.usr, f.file, f.start_line): f.end_line for facts in side for f in facts.functions}
                          for side in (before, after))
    wanted = list(impact.changed) + [b.node for b in impact.blast[:limit]]
    out = {}
    for nid in wanted:
        n = impact.nodes[nid]
        if n.kind != "function" or not n.file or not n.line:
            continue
        texts, ends = (old, old_ends) if n.status == "removed" else (new, new_ends)
        text = texts.get(n.file)
        if text is None:
            p = Path(n.file)
            text = p.read_text(errors="replace") if p.exists() else ""
        out[nid] = _snippet(text, n.line, ends.get((n.key, n.file, n.line), n.line + 40))
    return out


def depot_resolver(source, cs: ChangeSet, root: str, notes: list[str]):
    """Board depot-path lookup: changed files from the change set, other workspace files from the source in one
    call. Paths outside the workspace (system headers, toolchain) are never sent; a failed lookup is noted and
    leaves those nodes without a depot path (no context code on demand for them)."""
    prefix = canon(str(root)).rstrip("/") + "/"

    known = {f.local: f.depot for f in cs.files}
    asked: set[str] = set()                 # each workspace file is looked up once, found or not

    def resolve(locals_: list[str]) -> dict[str, str]:
        rest = sorted({p for p in locals_ if p not in known and p not in asked and p.startswith(prefix)})
        if rest:
            asked.update(rest)
            try:
                known.update(source.depots_for(rest))
            except Exception as e:  # board still useful without depot paths for context nodes
                note = f"depot paths unavailable for context nodes: {type(e).__name__}: {e}"
                if note not in notes:
                    notes.append(note)
        return {p: known[p] for p in locals_ if p in known}
    return resolve



SYSTEM_DIRS = ("/usr/include", "/usr/local/include", "/usr/lib/gcc", "/usr/lib/clang")


def system_include_dirs(toolchain) -> list[str]:
    """Directories whose headers are not under Perforce: the usual system ones and the toolchain driver's."""
    dirs = list(SYSTEM_DIRS)
    for info in getattr(toolchain, "driver", {}).values():
        dirs += [*info.include_dirs, *([info.resource_dir] if info.resource_dir else [])]
    return dirs

def _intro_text(svc: Services, rid: int, r: Reading, ss, cls_text: dict[int, str], context: str,
                fresh: bool) -> tuple[str, list[str]]:
    """The strong model's introduction of reading `r` (spec 2026-10-09), written into it: the answer kept for this
    prompt, or a new one, kept when it passes. `context` is the design context's text (spec 2026-11-02 §8). Returns what
    the stage says of it, and its notes."""
    store, strong = svc.store, svc.cfg.llm.strong
    ikey = hashlib.sha256(f"{INTRO_VERSION}|{strong.model}|{intro_prompt(r, ss, cls_text, context)}".encode()).hexdigest()
    icached = store.get_blob(rid, "intro_text")
    said: list[str] = []
    if icached and icached.get("key") == ikey and not fresh:
        iby: str | None = strong.model
        r.whole, r.whole_source = icached["whole"], icached["whole_source"]
        for t in r.threads:
            t.intro, t.intro_source = icached["threads"].get(t.id, (t.intro, t.intro_source))
        r.route, r.route_source = [RouteStep(**s) for s in icached["route"]], icached["route_source"]
    else:
        said, iby = write_intro(svc.strong, svc.ledger, rid, r, ss, cls_text, weak=svc.llm, context=context)
        if not said:
            store.put_blob(rid, "intro_text", {
                "key": ikey, "whole": r.whole, "whole_source": r.whole_source,
                "threads": {t.id: (t.intro, t.intro_source) for t in r.threads},
                "route": [s.model_dump() for s in r.route], "route_source": r.route_source})
    told = (f"; introduction by {iby}" if iby == strong.model else
            f"; introduction by {iby} (the strong model failed)" if iby else "; fixed introduction")
    return told, said


def _design_text(svc: Services, rid: int, d, r: Reading, ss, context: str, fresh: bool):
    """The strong model's parts of design `d` (spec 2026-11-02 §10), written on a copy: the text kept for this prompt,
    or a new answer, and over it what readers chose for this prompt (blob `design_chosen`). Returns what the stage
    says, its notes and the design."""
    store, strong = svc.store, svc.cfg.llm.strong
    d = d.model_copy(deep=True)
    key = design_key(strong.model, design_prompt(d, r, ss, context))
    kept = store.get_blob(rid, "design_text")
    if kept and kept.get("key") == key and not fresh:
        apply_design_text(d, kept)
        notes, told = [], f"; design text by {strong.model}"
    else:
        notes, by = write_design(svc.strong, svc.ledger, rid, d, r, ss, weak=svc.llm, context=context)
        if not notes:                                      # the model's own answer, kept only when it passed every check
            store.put_blob(rid, "design_text", {"key": key, **design_text(d)})
        told = (f"; design text by {by}" if by == strong.model else
                f"; design text by {by} (the strong model failed)" if by else "; fixed design text")
    chosen = store.get_blob(rid, "design_chosen")
    if chosen and chosen.get("key") == key:
        apply_chosen(d, chosen)
    return told, notes, d


def design_part(svc: Services, rid: int, x, ss, details, r: Reading, per, *, lines, read_text, fresh: bool = False,
                intro: str = "") -> tuple[str, list[str]]:
    """The design stage's work on review `rid`'s reading (spec 2026-11-02 §4–§10): the rules' design with the review's
    design context (§8), then the strong model's parts; any failure of the model's part leaves the rules' design exactly
    (§15). Stores blob `reading_design`; returns the stage's message and its notes. A design the rules can't build
    leaves none. The owner's pins (codetortoise.design_pins) go back on the model's words; one that no longer fits is
    dropped and said. `intro` is what a design-only re-run says of the introduction it asked again."""
    store, cfg = svc.store, svc.cfg
    dc = load_context(store, rid)
    try:
        d = build_design(x, ss, details, r, per, lines=lines, read_text=read_text, context=dc)
    except Exception:
        store.replace_blobs(rid, ["reading_design"], [], {})
        raise
    told, notes = "", []
    if svc.strong is not None and cfg.llm.strong is not None and r.threads:
        try:
            told, notes, d = _design_text(svc, rid, d, r, ss, context_text(dc), fresh)
        except Exception as e:  # the rules' design stands
            notes = [f"design text: {type(e).__name__}: {e}"[:200]]
    kept, dropped = (apply_pins(d, r, story_titles(ss), pins, story_pieces(ss, details)) if (pins := load_pins(store, rid))
                     else ([], []))
    store.replace_blobs(rid, ["reading_design"], [], {"reading_design": d} | ({PINS: kept} if dropped else {}))
    msg = f"{len(d.components)} component(s), {len(d.walks)} walk-through(s), {len(d.gates)} condition(s)" + told + intro
    if d.context_notes:
        msg += "; design context: " + "; ".join(d.context_notes)
    if dropped:                                  # said, not degraded: the design is whole, only a pin let go
        msg += "; " + "; ".join(dropped)
    return msg, notes


Mode = Literal["changes", "full"]


def mode_of(cfg: Config, svc: Services | None) -> Mode:
    """What a review queued in a workspace of this configuration runs: the analysis when a model is configured or
    `analysis.without_ai` asks for it, else the changes alone. `svc`: its bundle, None while it has none."""
    return "full" if has_model(cfg, svc) else cfg.analysis.without_ai


def has_model(cfg: Config, svc: Services | None) -> bool:
    """Whether a model is configured, the weak or the strong one: what the bundle holds, else what it would be built
    with (services.make_llm, make_strong)."""
    if svc is not None:
        return svc.llm is not None or svc.strong is not None
    return bool(cfg.llm.base_url) or cfg.llm.strong is not None


def read_follows(cfg: Config, svc: Services | None) -> bool:
    """Whether a full run in a workspace of this configuration is followed by a guided read (guided/making.py)."""
    return cfg.analysis.guided_read and has_model(cfg, svc)


def run_mode(svc: Services) -> Mode:
    return mode_of(svc.cfg, svc)


# the blobs a changes run keeps, beside each file's: its own, what people wrote or chose, and the guided read's answers,
# which are looked up by what they were asked, so an old one is never shown for new code, and what it asked the creator
CHANGES_KEEP = {"mode", "changeset", filestore.LISTING, CONTEXT, PINS, "design_chosen", READ_ASKED}
CHANGES_KEEP_PREFIXES = (filestore.FILE, READ_REPLIES)


class RunsAlready(Exception):
    """Another process runs the review: a second run beside it would mix its stages and results with that one's."""


def run_review(rid: int, svc: Services, fresh: bool = False, mode: Mode = "full") -> None:
    """Run every stage of review `rid`, or with `mode` "changes" only those that read its changelists. `fresh`: the
    strong model forms the stories again, even for a change it has seen (no cached brief). Raises RunsAlready, with nothing
    changed, while another process runs it."""
    with alone(svc.store, rid, "run") as mine:             # it is known to be under way, whichever process runs it
        if not mine:
            raise RunsAlready(f"review {rid} is being run already, by a server or another command")
        _run_stages(rid, svc, fresh, mode)


def _run_stages(rid: int, svc: Services, fresh: bool, mode: Mode) -> None:
    store, cfg = svc.store, svc.cfg
    names = CHANGES_STAGES if mode == "changes" else STAGES
    # the guided read explains the last run's facts, so it goes before anything that may break; none is stored from here on. The
    # queue has said that one waits for this run
    waits = mode == "full" and (store.get_blob(rid, READ_STATE) or {}).get("state") == "waiting"
    drop = [GUIDED_READ, READ_SCENES, READ_CALLERS] + [READ_STATE] * (not waits)
    if store.get_review(rid)["findings_open"]:
        drop.append("file_summaries")          # everybody reads them, and one from before may rest on what becomes the creator's
    from codetortoise.guided.keeping import put_aside  # so does it
    from codetortoise.guided.marking import note_lines  # it imports this module
    note_lines(store, rid)
    store.start_run(rid, names, drop, {
        **put_aside(store, rid),               # what the next read keeps of it
        "mode": mode,                          # submit_review has said it already; a direct caller has not
        CALLS_FROM: store.last_call()})        # the read of this run has an allowance of its own (R42)
    if svc.ledger:
        svc.ledger.prune()                      # logged requests past llm.request_log_days
    if mode == "full":
        store.clear_ticks(rid)                 # a re-run starts every reader's reading plan over
    store.set_review_status(rid, "running")
    status: dict[str, str] = {}
    ctx: dict = {}
    cls = store.get_review(rid)["cls"]

    def stage(name: str, fn) -> None:
        if any(status.get(d) not in ("ok", "degraded") for d in DEPS.get(name, [])):
            status[name] = "skipped"
            store.set_stage(rid, name, "skipped", "missing inputs")
            if name == "reading":
                drop_reading()
            elif name == "design":
                drop_design()
            return
        store.set_stage(rid, name, "running")
        try:
            msg = fn() or ""
            status[name] = "ok"
            store.set_stage(rid, name, "ok", msg)
        except Degraded as e:
            status[name] = "degraded"
            store.set_stage(rid, name, "degraded", str(e))
        except Exception as e:  # stage isolation: record and continue
            log.error("stage %s failed: %s", name, traceback.format_exc())
            status[name] = "failed"
            store.set_stage(rid, name, "failed", f"{type(e).__name__}: {e}")

    def ingest():
        cs = svc.source.load(cls)
        ctx["cs"] = cs
        for meta in cs.cls:
            store.upsert_cl(rid, meta)
        filestore.save(store, rid, cs)
        if mode == "changes":                  # only now: a failed ingest leaves the review what it had
            store.drop_analysis(rid, CHANGES_KEEP, CHANGES_KEEP_PREFIXES)     # with the ticks: a re-run starts readers over
        msg = f"{len(cs.files)} file(s), {len(cs.drift)} drift warning(s)"
        if cs.warnings:
            more = f" (+{len(cs.warnings) - 5} more)" if len(cs.warnings) > 5 else ""
            raise Degraded(f"{msg}; {len(cs.warnings)} file warning(s): {'; '.join(cs.warnings[:5])}{more}")
        return msg

    def swarm_read():
        client = svc.swarm()
        if client is None:
            missing = "Swarm not configured or owner not logged in"
            if mode == "changes":              # nothing here depends on Swarm, so its absence is no fault
                return missing
            raise Degraded(missing)
        errors = []
        for meta in ctx["cs"].cls:
            try:
                store.set_cl_swarm(rid, meta.cl, client.get_review_for_change(meta.cl))
            except SwarmError as e:
                errors.append(str(e))
        if errors:
            raise Degraded("; ".join(errors))

    def diffmap():
        dm = map_changes(ctx["cs"])
        ctx["dm"] = dm
        store.put_blob(rid, "diffmap", dm)
        msg = f"{len(dm.functions)} function change(s), {len(dm.types)} type/macro/decl change(s)"
        if dm.flattened:
            msg += f"; {len(dm.flattened)} file(s) read with one branch of each #if to find their functions"
        misread = [c for c in dm.functions if c.misread]
        if misread:
            names = ", ".join(c.qualname for c in misread[:5]) + (f" (+{len(misread) - 5} more)" if len(misread) > 5 else "")
            raise Degraded(f"{msg}; {len(misread)} function(s) the parser may have misread, shown as added or removed: "
                           f"{names}")
        return msg

    def tu_select():
        if svc.index.generation() == 0:
            svc.build_index()
        sel = select_tus(ctx["dm"], svc.index, svc.cdb, cfg.analysis)
        # build_requests parses a new or deleted source whatever the budget, so tree-sitter never has to read it
        always = {f.local for f in ctx["cs"].files if f.action in ("add", "delete")}
        sel.ts_only = [p for p in sel.ts_only if p not in always]
        ctx["sel"] = sel
        store.put_blob(rid, "selection", sel)
        msg = f"{len(sel.selected)} TU(s) selected, {sel.over_budget} over budget"
        if sel.ts_only:
            depot = {f.local: f.depot for f in ctx["cs"].files}
            names = ", ".join(depot.get(p, p) for p in sel.ts_only[:5])
            more = f" (+{len(sel.ts_only) - 5} more)" if len(sel.ts_only) > 5 else ""
            raise Degraded(f"{msg}; {len(sel.ts_only)} changed source file(s) over the TU budget, read by tree-sitter "
                           f"only: {names}{more}")
        return msg

    def layers():
        model = svc.layers.get()
        ctx["layers"] = model
        if model is None:
            raise Degraded("symbol index not built yet")
        store.put_blob(rid, "layers", model)
        return f"{len(model.layers)} layer(s)"

    def extract(reqs):
        """Each library's requests run in workers that load that library (spec 2026-10-02 toolchains §5)."""
        out = []
        for lib in sorted({r.libclang for r in reqs}, key=lambda p: p or ""):
            out += run_extraction([r for r in reqs if r.libclang == lib], lib, cfg.analysis.workers)
        return out

    def facts():
        svc.toolchain.prepare()
        before = extract(build_requests(ctx["sel"], ctx["cs"], svc.toolchain, "before"))
        after = extract(build_requests(ctx["sel"], ctx["cs"], svc.toolchain, "after"))
        if ctx["sel"].ts_only:      # changed sources over the budget: tree-sitter, so their functions still count
            parsed = {f.tu.file for f in before + after}
            over = TuSelection(selected=ctx["sel"].ts_only)
            for variant, out in (("before", before), ("after", after)):
                out += [extract_tu_treesitter(r, reason="over the TU budget")
                        for r in build_requests(over, ctx["cs"], svc.toolchain, variant) if r.file not in parsed]
        note = ""
        changed = changed_functions(before, after, ctx["cs"])
        extra = field_follow_up(set(changed), after, svc.index, svc.cdb, ctx["sel"], cfg.analysis)
        if extra:
            parsed = {f.tu.file for f in before + after}
            follow = TuSelection(selected=extra)
            for variant, out in (("before", before), ("after", after)):
                reqs = [r for r in build_requests(follow, ctx["cs"], svc.toolchain, variant) if r.file not in parsed]
                out += extract(reqs)
            ctx["sel"].selected += extra
            ctx["sel"].hops.update({p: 1 for p in extra})
            store.put_blob(rid, "selection", ctx["sel"])
            note = f"; {len(extra)} follow-up TU(s) for fields written by the change"
        relative_records(before + after, canon(str(cfg.workspace.root)))
        ctx["before"], ctx["after"] = before, after
        store.put_blob(rid, "facts_before", before)
        store.put_blob(rid, "facts_after", after)
        learned = sorted({f for facts in before + after for f in facts.tu.stripped_flags} - svc.toolchain.strip)
        if learned:
            svc.remember_stripped(learned)
            note += f"; stripped flags learned for this workspace: {' '.join(learned)}"
        summary = parse_summary(before + after) + note
        if any(f.tu.confidence != "precise" for f in before + after):
            raise Degraded(summary)
        return summary

    def impact():
        im = build_impact(ctx["before"], ctx["after"], ctx["cs"], ctx["sel"], svc.index, ctx.get("layers"), cfg.analysis,
                          marked=sink_marks(store, svc.scope))
        ctx["impact"] = im
        store.put_blob(rid, "impact", im)
        msg = (f"{len(im.nodes)} node(s), {len(im.edges)} edge(s), blast {len(im.blast)}"
               + (f", {len(im.sinks)} shared sink(s)" if im.sinks else ""))
        missed = unparsed(ctx["dm"], ctx["before"], ctx["after"])
        if missed:
            names = ", ".join(c.qualname for c in missed[:5]) + (f" (+{len(missed) - 5} more)" if len(missed) > 5 else "")
            raise Degraded(f"{msg}; {len(missed)} changed function(s) in no parse (an #if this configuration leaves out, "
                           f"or a file no parse reached): {names}")
        return msg

    def detectors():
        findings = run_detectors(DetectorContext(ctx["before"], ctx["after"], ctx["dm"], ctx["impact"], cfg.analysis))
        ctx["findings"] = findings
        store.put_findings(rid, findings)
        return f"{len(findings)} finding(s)"

    def board_context(notes: list[str]) -> BoardContext:
        resolve = depot_resolver(svc.source, ctx["cs"], cfg.workspace.root, notes)
        return BoardContext(ctx["cs"], ctx["dm"], ctx["before"], ctx["after"], ctx["impact"], ctx["findings"],
                            ctx.get("layers"), cfg.analysis, resolve, root=canon(str(cfg.workspace.root)))

    def pieces():
        """The change cut into pieces, by target and CL, with links and cards (spec 2026-10-05-two-tier-stories §3)."""
        bctx = board_context([])
        a = analyse(bctx)
        rep = find_repeated(bctx, a.x)
        files = sorted({f.local for f in ctx["cs"].files if f.local} | {t.file for t in ctx["dm"].types})

        def triple(f: str) -> str | None:
            g = svc.toolchain.group_of(f)
            return g.target if g else None
        ws = cfg.workspace

        def resolve(paths: list[str]) -> dict[str, list[str]]:
            return resolve_targets(paths, cfg.targets, bctx.root, svc.cdb, str(ws.build_root) if ws.build_root else None,
                                   triple, svc.index.transitive_includers)
        targets = resolve(files)
        ctx["resolve_targets"] = resolve        # the review's facts resolve call sites in files without a piece
        ps = build_pieces(bctx, a, targets, svc.index.transitive_includers, rep)
        ctx["pieces"], ctx["repeated"], ctx["analysis"] = ps, rep, a
        store.put_blob(rid, "pieces", ps)
        names = sorted({t for p in ps.pieces for t in p.targets})
        return f"{len(ps.pieces)} piece(s), {len(ps.links)} link(s); target(s): {', '.join(names) or 'none'}"

    def stories():
        """Which pieces form which story: the strong model's plan (spec §4), reused for a change it has seen, or the
        rules' (§6). The plan is stored as the review's brief."""
        ps, strong = ctx["pieces"], cfg.llm.strong
        if svc.strong is None or strong is None:
            plan = StoryPlan(stories=rules_plan(ps))
            brief = Brief(overview=ps.overview, pieces=ps, plan=plan)
            msg = f"{len(plan.stories)} stories from {len(ps.pieces)} piece(s), by the rules (no strong model configured)"
        else:
            key = cache_key(ps, strong.model, STORY_RULES_VERSION, strong.agree,
                            [s.label for s in ctx["impact"].sinks.values()])
            hit = None if fresh else store.find_brief(key)
            if hit is not None:
                brief = Brief.model_validate(hit)
                brief.pieces, brief.overview, plan = ps, ps.overview, brief.plan
            else:
                plan = form_stories(svc.strong, svc.ledger, rid, ps, ctx["analysis"].x, strong,
                                    [f for f in ctx["findings"] if not f.sink],
                                    weak=svc.llm)
                brief = Brief(key=key, model=strong.model, complete=plan.complete, overview=ps.overview, pieces=ps,
                              plan=plan)
            unsorted = sum(len(s.placements) for s in plan.stories if s.unsorted)
            formed = [s for s in plan.stories if not s.unsorted]
            msg = (f"{len(formed)} stories formed by {strong.model}" + (" (reused: this change was seen before)" if hit else "")
                   + f", {sum(len(s.placements) for s in formed)} piece(s) placed, {unsorted} unsorted")
        ctx["plan"], ctx["brief"] = plan, brief
        store.put_brief(rid, brief.key, brief)
        store.put_blob(rid, "story_findings", ctx["findings"])   # as tier 1 saw them, before the review renumbers them
        if plan.notes:
            raise Degraded(msg + "; " + "; ".join(plan.notes))
        return msg

    def review():
        """The strong model judges each story's findings against facts code prepared for them (spec §5); a reused brief
        brings its verdicts. Findings take the verdicts' severities before the board is drawn."""
        brief, findings, ps, strong = ctx["brief"], ctx["findings"], ctx["pieces"], cfg.llm.strong
        x = ctx["analysis"].x
        quiet = [f for f in findings if not f.sink]   # shared sinks are never judged (spec 2026-10-09 §4)
        brief.facts = prepare_facts(x, quiet, ps.targets, svc.index.transitive_includers, _read_text,
                                    ctx.get("resolve_targets"))
        if svc.strong is None or strong is None:
            store.put_brief(rid, brief.key, brief)
            return f"no strong model: {len(findings)} finding(s) left to the detectors and the AI's side-effect pass"
        got = review_stories(svc.strong, svc.ledger, rid, ctx["plan"], ps, x, strong, quiet, brief.facts,
                             skip=set(brief.reviewed), weak=svc.llm)
        brief.verdicts.update(got.verdicts)
        brief.reviewed = list(dict.fromkeys(brief.reviewed + got.reviewed))
        apply_verdicts(findings, brief.verdicts)
        store.put_findings(rid, findings)
        store.put_brief(rid, brief.key, brief)
        mine = [f for f in findings if f.verdict_source == "tier1"]
        msg = (f"{len(mine)} finding(s) judged by {strong.model}: {sum(f.verdict == 'hazard' for f in mine)} hazard(s), "
               f"{sum(f.verdict == 'needs_review' for f in mine)} to confirm, {sum(f.verdict == 'no_hazard' for f in mine)} "
               "no hazard")
        if got.notes:
            raise Degraded(msg + "; " + "; ".join(got.notes))
        return msg

    def verdicts():
        """The AI judges side effects before the board is drawn, so flows and stories take the verdicts' colours.
        Side effects the strong model already judged are left alone."""
        findings = ctx["findings"]
        effects = [f for f in findings if f.side_effect]
        todo = [f for f in effects if f.verdict_source != "tier1"]
        if not effects:
            return "no side effects"
        if not todo:
            return f"all {len(effects)} side effect(s) judged by the strong model"
        if svc.llm is None:
            return f"no LLM: {len(todo)} side effect(s) not assessed (shown neutral)"
        snippets = collect_snippets(ctx["impact"], ctx["cs"], ctx["before"], ctx["after"])
        aictx = AiContext(ctx["impact"], findings, snippets, cfg.llm.max_context_tokens)
        judged, error = judge_side_effects(svc.llm, aictx, findings, cfg.llm.upfront_side_effects, ledger=svc.ledger, rid=rid)
        renumber(findings)                     # a hazard is now high: ids follow severity again
        store.put_findings(rid, findings)
        hazards = sum(f.verdict == "hazard" for f in todo)
        msg = f"{judged} of {len(todo)} side effect(s) judged, {hazards} hazard(s)"
        if error:
            raise Degraded(f"{msg}; {error}")
        return msg + ("" if judged == len(todo) else "; the rest not assessed (shown neutral)")

    def board():
        notes: list[str] = []
        bctx = board_context(notes)
        resolve = bctx.depots_for
        bs = build_boards(bctx)
        try:                                   # change stories (spec 2026-10-04); the boards stand without them
            bs.stories, bs.story_details = build_stories(bctx, bs.home or None, bs.analysis, plan=ctx.get("plan"),
                                                         pieces=ctx.get("pieces"), rep=ctx.get("repeated"))
        except Exception as e:
            notes.append(f"stories failed: {type(e).__name__}: {e}")
        # file tags (spec §14.3): every graph node and finding, from one more lookup of the files not yet resolved
        findings, im = ctx["findings"], ctx["impact"]
        decl = {f"field:{a.field}": a.record_file for fx in ctx["before"] + ctx["after"] for a in fx.fields if a.record_file}
        locals_ = sorted({n.file for n in im.nodes.values() if n.file} | set(decl.values())
                         | {e.file for f in findings for e in f.evidence if e.file})
        by_local = local_files(locals_, resolve(locals_), str(cfg.workspace.root), system_include_dirs(svc.toolchain))
        node_files = impact_node_files(im, by_local, decl)
        for f in findings:
            f.files = finding_files(f, node_files, by_local)
        store.put_findings(rid, findings)
        ctx["node_files"], ctx["local_files"] = node_files, by_local
        store.put_blob(rid, "node_files", node_files)          # on-demand AI tags its text with these
        boardstore.save(store, rid, bs, {f.id: f.files for f in findings})
        ctx["boards"] = bs
        if bs.note:
            notes.append(bs.note)
        if notes:
            raise Degraded("; ".join(notes))
        if bs.board is not None:
            b = bs.board
            return f"{len(b.nodes)} node(s), {len(b.flows)} flow(s), {len(b.impacts)} annotation(s)"
        return (f"{len(bs.clusters)} cluster board(s), up to {max(len(b.nodes) for b in bs.clusters.values())} node(s) "
                f"each, {sum(len(b.flows) for b in bs.clusters.values())} flow(s)")

    def llm():
        findings = store.list_findings(rid)

        def brief_for(kind: str, target: str) -> str:
            """The brief's part for an up-front job's target (spec 2026-10-05-two-tier-stories §8)."""
            if kind == "finding":
                f = next((f for f in findings if f.id == target), None)
                return brief_context(store, rid, finding=f) if f is not None else ""
            return brief_context(store, rid, **{kind: target})
        snippets = collect_snippets(ctx["impact"], ctx["cs"], ctx["before"], ctx["after"])
        bs = ctx.get("boards")
        b = None if bs is None else bs.board or boardstore.merge(list(bs.clusters.values()), bs.overview.about)
        top = [] if bs is None or bs.stories is None else [   # the riskiest behaviour stories get AI titles up front
            bs.story_details[s.id] for s in bs.stories.stories
            if s.kind == "behaviour" and not s.collapsed and s.source != "tier1"]      # tier 1 wrote its own
        sb = build_storyboard(ctx["impact"], findings, ctx.get("layers"), snippets, svc.llm, cfg.llm.max_context_tokens,
                              board=b, concurrency=cfg.llm.concurrency, upfront_flows=cfg.llm.upfront_flows,
                              node_files=ctx.get("node_files"), ledger=svc.ledger, rid=rid, stories=top,
                              upfront_stories=cfg.llm.upfront_stories,
                              upfront_findings=cfg.llm.upfront_findings, brief_for=brief_for)
        if bs is not None and bs.stories is not None:          # the list shows the retold titles too
            bs.stories.stories = [bs.story_details[s.id].story for s in bs.stories.stories]
        store.put_findings(rid, findings)
        store.put_blob(rid, "storyboard", sb)
        if bs is not None:                     # the AI pass rewrote flows and the summary on the stored boards' objects
            boardstore.save(store, rid, bs, {f.id: f.files for f in findings})
        ctx["storyboard"] = sb
        if svc.llm is None:
            raise Degraded("no LLM configured; deterministic storyboard only")
        if sb.llm_error:
            raise Degraded(sb.llm_error)
        if sb.style_dropped:
            return f"{sb.style_dropped} AI output(s) broke the house style and were dropped"

    def drop_reading() -> None:
        """A run that builds no reading leaves none: the last run's would read as this one's."""
        store.replace_blobs(rid, ["reading", "reading_head", "lines", "reading_design"], ["story_reading:"], {})

    def reading():
        """How the review reads (spec 2026-10-07-review-reading): threads, connections, To check, each story's tiles."""
        try:
            return read()
        except Exception:                      # Degraded too, unless it only notes what the stored reading lacks
            if not ctx.get("reading_stored"):
                drop_reading()
            raise

    def read():
        bs = ctx.get("boards")
        if bs is None or bs.stories is None or bs.analysis is None:
            raise Degraded("no stories to read")
        x = bs.analysis.x
        root = x.c.root.rstrip("/") + "/"

        def rel(p: str) -> str:
            return p[len(root):] if p.startswith(root) else p
        ps = ctx.get("pieces")
        targets = dict(ps.targets) if ps is not None else {}
        resolve = ctx.get("resolve_targets")
        missing = sorted({c.file for c in x.calls_after if c.file not in targets})
        if resolve is not None and missing:
            targets.update(resolve(missing))
        texts: dict[str, str | None] = {}

        def read_text(path: str) -> str | None:
            if path not in texts:
                texts[path] = _read_text(path)
            return texts[path]
        has_tests = any(is_test_path(rel(f)) for f in svc.index.files()) or \
            any(is_test_path(rel(f.local)) for f in ctx["cs"].files)
        lines = file_lines(ctx["cs"])
        r, per = build_reading(bs.stories, x.c, details=bs.story_details, analysis=bs.analysis, pieces=ps,
                               targets=targets, has_tests=has_tests, includers=svc.index.transitive_includers,
                               test_callers=lambda name: {c.path for c in svc.index.callers_of(name)
                                                          if is_test_path(rel(c.path))},
                               read_text=read_text, lines=lines)
        notes: list[str] = []
        strong = cfg.llm.strong
        if svc.strong is None or strong is None:
            told = "fixed thread text (no strong model)"
        else:
            cls_text = {m.cl: prompt_text(m.description) for m in ctx["cs"].cls}   # no HTML for the model to echo
            files = thread_files(r.threads, per)
            key = hashlib.sha256(f"{READING_VERSION}|{strong.model}|{threads_prompt(r, bs.stories, cls_text, files)}"
                                 .encode()).hexdigest()
            cached = store.get_blob(rid, "thread_text")
            if cached and cached.get("key") == key and not fresh:
                by: str | None = strong.model
                for t in r.threads:
                    t.name, t.purpose, t.text_source = cached["threads"].get(t.id, (t.name, t.purpose, t.text_source))
                    t.files, t.modules, t.files_source = cached["picks"].get(t.id, (t.files, t.modules, t.files_source))
                r.whole, r.whole_source = cached["whole"], cached["whole_source"]
                for k in r.connections:
                    cached_text = cached["connections"].get(f"{k.a}-{k.b}", k.text)
                    if cached_text != k.text:  # the key was made from the rules' words, so words that differ are the model's
                        k.fixed, k.text, k.text_source = k.text, cached_text, "llm"
            else:
                notes, by = write_threads(svc.strong, svc.ledger, rid, r, bs.stories, cls_text, weak=svc.llm, files=files)
                if not notes:
                    store.put_blob(rid, "thread_text", {
                        "key": key, "threads": {t.id: (t.name, t.purpose, t.text_source) for t in r.threads},
                        "picks": {t.id: (t.files, t.modules, t.files_source) for t in r.threads},
                        "whole": r.whole, "whole_source": r.whole_source,
                        "connections": {f"{k.a}-{k.b}": k.text for k in r.connections}})
            fixed_introduction(r, bs.stories)          # the fixed intros name the modules the threads call picked
            told = (f"thread text by {by}" if by == strong.model else
                    f"thread text by {by} (the strong model failed)" if by else "fixed thread text (the AI's answer failed)")
            if r.threads:
                itold, inotes = _intro_text(svc, rid, r, bs.stories, cls_text, context_text(load_context(store, rid)),
                                            fresh)
                notes = notes + inotes
                told += itold
        if svc.llm is not None:                # each behaviour story's account (spec 2026-10-12 §1.4)
            snippets = collect_snippets(ctx["impact"], ctx["cs"], ctx["before"], ctx["after"])
            aictx = AiContext(ctx["impact"], x.c.findings, snippets, cfg.llm.max_context_tokens, ctx.get("node_files"))
            accounts, dropped, said = write_accounts(svc.llm, aictx, bs.story_details, per,
                                                     store.get_blob(rid, "story_account") or {}, fresh=fresh,
                                                     concurrency=cfg.llm.concurrency, ledger=svc.ledger, rid=rid)
            store.put_blob(rid, "story_account", accounts)
            written = sum(bool(per[sid].account) for sid in accounts)
            told += f"; {written} story account(s)"
            if dropped:
                told += f"; {dropped} account section(s) broke the house style and were dropped"
            if said and not written:
                notes = notes + said           # not one account: the stage is degraded
            elif said:
                told += "; " + said[0]
        store.replace_blobs(rid, ["reading", "reading_head", "lines", "reading_design"], ["story_reading:"],
                            {"reading": r, "reading_head": headline_facts(r, x.c.findings),
                             "lines": {d: fl.model_dump() for d, fl in lines.items()},
                             **{f"story_reading:{sid}": sr for sid, sr in per.items()}})
        ctx["reading_stored"] = True
        ctx["reading"], ctx["story_readings"], ctx["lines"], ctx["read_text"] = r, per, lines, read_text
        store.prune_marks(rid, {k.key for k in r.checks + r.cleared} |
                          {k for k in store.list_marks(rid) if k.startswith(OWN_MARK)})    # those go by the read, which comes later
        msg = (f"{len(r.threads)} thread(s), {sum(k.shown for k in r.connections)} connection(s) shown, "
               f"{len(r.checks)} check(s); {told}")
        if notes:
            raise Degraded(msg + "; " + "; ".join(notes))
        return msg

    def drop_design() -> None:
        """A run that builds no design leaves none: the overview is then exactly as before the design (spec 2026-11-02
        §9)."""
        store.replace_blobs(rid, ["reading_design"], [], {})

    def design():
        """The design overview (spec 2026-11-02 §4–§10): components, walk-throughs and conditions by rules (R16), then
        the strong model's verdict, concerns, ownership, titles and false cases, with the review's design context."""
        if not cfg.analysis.design:
            drop_design()
            return "off (analysis.design: false)"
        bs, r, per = ctx.get("boards"), ctx.get("reading"), ctx.get("story_readings")
        if bs is None or bs.analysis is None or r is None or per is None:
            drop_design()
            return "no reading to describe"
        msg, notes = design_part(svc, rid, bs.analysis.x, bs.stories, bs.story_details, r, per, lines=ctx.get("lines"),
                                 read_text=ctx.get("read_text"), fresh=fresh)
        if notes:
            raise Degraded(msg + "; " + "; ".join(notes))
        return msg

    def finalize():
        sb = ctx.get("storyboard")
        if status.get("ingest") not in ("ok", "degraded"):
            store.set_review_status(rid, "failed")
        elif mode == "changes":                # whatever Swarm answered, the changes are whole
            store.set_review_status(rid, "done" if status["ingest"] == "ok" else "degraded")
        elif all(status.get(s) == "ok" for s in STAGES if s != "finalize"):
            store.set_review_status(rid, "done", sb.risk if sb else None)
        else:
            store.set_review_status(rid, "degraded", sb.risk if sb else None)

    from codetortoise.llm.ondemand import _lock
    # an explanation still writing this review's board or findings finishes first; new ones wait for the run
    with _lock(rid):
        if mode == "full":
            store.put_blob(rid, "file_summaries", {})   # they describe the old diff
        for name, fn in [("ingest", ingest), ("swarm_read", swarm_read), ("diffmap", diffmap), ("tu_select", tu_select),
                         ("layers", layers), ("facts", facts), ("impact", impact), ("detectors", detectors),
                         ("pieces", pieces), ("stories", stories), ("review", review),
                         ("verdicts", verdicts), ("board", board), ("llm", llm), ("reading", reading),
                         ("design", design), ("finalize", finalize)]:
            if name in names:
                stage(name, fn)


LOST = "interrupted: CodeTortoise restarted before the review's run ended; run it again"


def settle_run(store, rid: int, why: str) -> None:
    """A run of review `rid` that was lost, or broke outside its stages, ends here: the review gets a status that ends it, and
    a stage says why, so its owner can run it again. The stages there are belong to the last run that got as far as resetting
    them. Only when that run's own last stage ended ("ok", or "degraded" by an earlier call of this) is the review what one
    run made: a later run was lost before it touched anything, and the review keeps what it has. Otherwise it holds parts of
    two runs, or of none, and stays failed however often this is called. The status goes first, as the stages may be what
    can't be stored."""
    st = {s["name"]: s["status"] for s in store.list_stages(rid)}
    whole = st.get("finalize") in ("ok", "degraded")
    store.set_review_status(rid, "degraded" if whole and st.get("ingest") != "failed" else "failed")
    if st:                                     # the mode is that of the run they belong to, not of the one that was lost
        store.put_blob(rid, "mode", "changes" if set(st) <= set(CHANGES_STAGES) else "full")
    else:
        store.reset_stages(rid, CHANGES_STAGES if store.review_mode(rid) == "changes" else STAGES)
        st = {s["name"]: s["status"] for s in store.list_stages(rid)}
    if whole:
        store.set_stage(rid, "finalize", "degraded", why)
        return
    left = [n for n, s in st.items() if s in ("pending", "running")]
    at = next((n for n in left if st[n] == "running"), left[0] if left else "finalize")     # none: it was cut before this one
    store.ensure_stage(rid, at)
    store.set_stage(rid, at, "failed", why)
    for n in left:
        if n != at:
            store.set_stage(rid, n, "skipped", "the run ended before it")


def end_lost_runs(store) -> list[int]:
    """At startup, before `end_design_reruns`: the reviews that a stopped server left queued or running are settled, for its queue
    is gone. One that another process is running, as the command line may, is left alone. Returns those that were settled."""
    lost = []
    for rid in store.unfinished_reviews():
        with alone(store, rid, "run") as nobody:
            if nobody:
                settle_run(store, rid, LOST)
                lost.append(rid)
    return lost


RUN_AGAIN = 1.0                       # seconds between looks whether another process's run of the review has ended
QUEUED = "queued: the design context changed"


def run_design(rid: int, svc: Services, waiting: Callable[[], bool] = lambda: False) -> None:
    """Run review `rid`'s design stage again, alone (spec 2026-11-02 §8, §18.9), as saving a design context does: the
    introduction is asked again with the context, and the design built again from the reading the last run stored; the
    stories, flows and checks stay as they are. Only the design stage's row changes, and the review's status moves only
    between done and degraded (`_settle`), so its page stays readable meanwhile. A re-run that breaks leaves no design,
    as a run's design stage that breaks does (§9). `waiting`: whether another re-run of the review waits in the queue;
    the stage then stays pending, so the page waits on for it, and the review's status is left for it to settle. A changes
    review has no design to make again."""
    from codetortoise.llm.ondemand import _lock
    store = svc.store
    with _lock(rid):
        if store.review_mode(rid) == "changes":
            return
        store.ensure_stage(rid, "design")          # a review last run before the design stage existed has no row
        store.set_stage(rid, "design", "running")
        try:
            msg, notes = _design_again(rid, svc)
            status, said = ("degraded", msg + "; " + "; ".join(notes)) if notes else ("ok", msg)
        except Exception as e:  # recorded as run_review records a stage's failure
            log.error("design re-run of review %s failed: %s", rid, traceback.format_exc())
            store.replace_blobs(rid, ["reading_design"], [], {})
            status, said = "failed", f"{type(e).__name__}: {e}"
        if waiting():
            store.set_stage(rid, "design", "pending", QUEUED)
            return
        store.set_stage(rid, "design", status, said)
        _settle(store, rid)


INTERRUPTED = "interrupted: CodeTortoise restarted before the design stage ran again; save the design context again"


def end_design_reruns(store) -> int:
    """At startup: a design stage re-run that a stopped server left waiting or running is lost with its queue (saving a
    design context queues the stage alone, §8), so it fails with INTERRUPTED and its review settles; the page stops
    waiting for it, and the design the last run stored stays. Returns how many were ended."""
    rids = store.waiting_reruns("design")
    for rid in rids:
        store.set_stage(rid, "design", "failed", INTERRUPTED)
        _settle(store, rid)
    return len(rids)


def _settle(store, rid: int) -> None:
    """A finished review's status once a stage ran again: done when every stage is ok, else degraded. A review that is
    not finished (queued, running, failed) is left alone: its own run settles it."""
    if store.get_review(rid)["status"] not in ("done", "degraded"):
        return
    st = {s["name"]: s["status"] for s in store.list_stages(rid)}
    store.set_review_status(rid, "done" if all(st.get(s) == "ok" for s in STAGES if s != "finalize") else "degraded")


def _intro_from_fixed(store, rid: int, r: Reading, ss) -> None:
    """Reading `r` as it stood before its introduction was asked, which a re-run asks again (phase 3 minor 7): each
    thread's fixed intro and the fixed route, and the whole as the thread text left it (the fixed whole when the stored
    thread text is not the reading's), so a part the call fails shows the fixed text the stage says stays."""
    tt = store.get_blob(rid, "thread_text") or {}
    if tt.get("threads") == {t.id: [t.name, t.purpose, t.text_source] for t in r.threads}:
        r.whole, r.whole_source = tt["whole"], tt["whole_source"]
    else:
        r.whole, r.whole_source = fixed_whole(r.threads, r.connections), "template"
    for t in r.threads:
        t.intro_source = "template"
    r.route_source = "template"
    fixed_introduction(r, ss)


def stored_analysis(store, svc: Services, rid: int):
    """The review's change as its last run stored it, analysed again: (the lookups, the stories, their details, the reading,
    its stories', the files' lines, a reader of the workspace's files). The run stored a reading and a change set."""
    cfg = svc.cfg
    ss, r = boardstore.stories(store, rid), Reading.model_validate(store.get_blob(rid, "reading"))
    per = {s.id: StoryReading.model_validate(v) for s in ss.stories if (v := store.get_blob(rid, f"story_reading:{s.id}"))}
    details = {s.id: d for s in ss.stories if (d := boardstore.story(store, rid, s.id)) is not None}
    cs = ChangeSet.model_validate(store.get_blob(rid, "changeset"))
    lines = file_lines(cs)                       # as the run made them
    layers = store.get_blob(rid, "layers")
    bctx = BoardContext(cs, DiffMap.model_validate(store.get_blob(rid, "diffmap")),
                        [Facts.model_validate(f) for f in store.get_blob(rid, "facts_before") or []],
                        [Facts.model_validate(f) for f in store.get_blob(rid, "facts_after") or []],
                        ImpactModel.model_validate(store.get_blob(rid, "impact")), store.list_findings(rid),
                        LayerModel.model_validate(layers) if layers else None, cfg.analysis, lambda paths: {},
                        root=canon(str(cfg.workspace.root)))
    x = analyse(bctx).x
    texts: dict[str, str | None] = {}

    def read_text(path: str) -> str | None:
        if path not in texts:
            texts[path] = _read_text(path)
        return texts[path]
    return x, ss, details, r, per, lines, read_text


def _design_again(rid: int, svc: Services) -> tuple[str, list[str]]:
    """The design stage's work on what the review's last run stored (`stored_analysis`), after its introduction is asked
    again."""
    store, cfg = svc.store, svc.cfg
    ss, raw, rcs = boardstore.stories(store, rid), store.get_blob(rid, "reading"), store.get_blob(rid, "changeset")
    r = Reading.model_validate(raw) if ss is not None and raw and rcs else None
    told, notes = "", []
    if r is not None and svc.strong is not None and cfg.llm.strong is not None and r.threads:
        cls_text = {m.cl: prompt_text(m.description) for m in ChangeSet.model_validate(rcs).cls}
        _intro_from_fixed(store, rid, r, ss)
        told, notes = _intro_text(svc, rid, r, ss, cls_text, context_text(load_context(store, rid)), fresh=False)
        store.put_blob(rid, "reading", r)
    if not cfg.analysis.design:                  # the context reaches the introduction all the same (phase 3 minor 6)
        store.replace_blobs(rid, ["reading_design"], [], {})
        return "off (analysis.design: false)" + told, notes
    if r is None:
        store.replace_blobs(rid, ["reading_design"], [], {})
        return "no reading to describe", []
    x, ss, details, r, per, lines, read_text = stored_analysis(store, svc, rid)
    msg, more = design_part(svc, rid, x, ss, details, r, per, lines=lines, read_text=read_text, intro=told)
    return msg, notes + more


class AiPool:
    """The AI worker pool and its job registry, shared by every workspace's queue so `llm.concurrency` stays a
    server-wide limit (spec 2026-10-31 §6). Review ids are global, so jobs are kept by review."""

    def __init__(self, workers: int):
        self.executor = ThreadPoolExecutor(max(1, workers), thread_name_prefix="tortoise-ai")
        self.jobs: dict[int, list[dict]] = {}
        self.ids: dict[int, int] = {}
        self.reads: dict[int, Making] = {}               # the guided read each review's job makes, or goes on with next
        self.lock = threading.Lock()


class JobRunner:
    """A workspace's background worker: its reviews and index rebuilds run one at a time."""

    def __init__(self, svc: Services, pool: AiPool | None = None):
        self.svc = svc
        self._q: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="tortoise-jobs")
        self.index_building = False
        # AI jobs (explanations, @tortoise) run beside reviews, not behind them, in the pool every workspace shares
        self.pool = pool if pool is not None else AiPool(svc.cfg.llm.concurrency)
        self.ai_jobs = self.pool.jobs
        self._pending: Counter[str] = Counter()          # jobs queued or running, by kind
        self._reviews: Counter[int] = Counter()          # runs queued and not yet started, by review
        self._designs: Counter[int] = Counter()          # design re-runs queued and not yet started, by review
        self._pending_lock = threading.Lock()
        self._stop = threading.Event()                   # set by stop(): an index build ends early

    def submit_ai(self, rid: int, user: str, kind: str, target: str, fn: Callable[[], None],
                  alone: bool = False) -> dict | None:
        """Queue one AI job for review `rid`; its status ("running", "done", "failed", "refused") is kept in
        `ai_jobs` for the review's AI view. `alone`: none (None) while a job of the same kind and target runs for the
        review, decided with the queueing as one step."""
        with self.pool.lock:
            jobs = self.ai_jobs.setdefault(rid, [])
            if alone and any(j["status"] == "running" and (j["kind"], j["target"]) == (kind, target) for j in jobs):
                return None
            self.pool.ids[rid] = self.pool.ids.get(rid, 0) + 1    # never reused, though only the last 50 are kept
            job = {"id": self.pool.ids[rid], "user": user, "kind": kind, "target": target, "status": "running",
                   "error": None}
            jobs.append(job)
            del jobs[:-50]
        try:
            self._dispatch_ai(job, fn)
        except Exception as e:  # the pool takes no more
            job["status"], job["error"] = "failed", f"{type(e).__name__}: {e}"[:300]
            raise
        return job

    def _dispatch_ai(self, job: dict, fn: Callable[[], None]) -> None:
        self.pool.executor.submit(self._run_ai, job, fn)

    @staticmethod
    def _run_ai(job: dict, fn: Callable[[], None]) -> None:
        from codetortoise.llm.client import in_plain_words
        from codetortoise.llm.ledger import Refused
        from codetortoise.llm.ondemand import Changed, Unchecked
        try:
            fn()
            job["status"] = "done"
        except Refused as e:
            job["status"], job["error"] = "refused", e.reason
        except (Unchecked, Changed) as e:
            job["status"], job["error"] = "failed", str(e)
        except Exception as e:  # shown to whoever asked
            job["status"], job["error"] = "failed", in_plain_words(e) or f"{type(e).__name__}: {e}"[:300]
            log.warning("AI job %s failed: %s", job, e)

    def start(self) -> None:
        self._thread.start()

    def _count(self, kind: str, n: int) -> None:
        with self._pending_lock:
            self._pending[kind] += n

    def busy(self) -> str | None:
        """Why this workspace's bundle can't be replaced now (an edit swaps it, spec 2026-10-31 §6), or None: a review
        waits or runs. An index build is stopped instead (final review M3)."""
        with self._pending_lock:
            if self._pending["review"]:
                return "a review is running in this workspace; try again when it finishes"
            if self._pending["design"]:
                return "a design overview is being made again in this workspace; try again when it finishes"
        return None

    def submit_review(self, rid: int, fresh: bool = False) -> None:
        mode = run_mode(self.svc)
        self.svc.store.put_blob(rid, "mode", mode)      # before it runs, so a queued review opens on the right page
        if mode == "full":
            self._read_waits(rid)
        self.svc.store.set_review_status(rid, "queued")
        with self._pending_lock:
            self._reviews[rid] += 1
        self._count("review", 1)
        self._q.put(("review", (rid, fresh, mode)))

    def _read_waits(self, rid: int) -> bool:
        """Says that review `rid` gets a guided read once its run ends, so that it never looks as if it had none, and that
        whatever is made for the run before is for nobody. Whether it gets one; a state that can't be stored stops no run."""
        if not read_follows(self.svc.cfg, self.svc):
            return False
        try:
            was = self.svc.store.get_blob(rid, READ_STATE) or {}
            scenes = "ready" if was.get("scenes") == "ready" else "none"       # they stand, with their read, until the run starts
            self.svc.store.put_blob(rid, READ_STATE, {"state": "waiting", "scenes": scenes})
        except Exception:
            log.exception("the state of review %s's guided read couldn't be stored", rid)
        return True

    def submit_design(self, rid: int) -> bool:
        """Queue a re-run of review `rid`'s design stage alone (spec 2026-11-02 §8): its design context changed. The
        stage reads pending at once, so the page knows to wait for it. False, with nothing queued, for a changes review:
        its next full run reads the context."""
        if self.svc.store.review_mode(rid) == "changes":
            return False
        self.svc.store.ensure_stage(rid, "design")      # a review last run before the design stage existed has no row
        self.svc.store.set_stage(rid, "design", "pending", QUEUED)
        with self._pending_lock:
            self._designs[rid] += 1
        self._count("design", 1)
        self._q.put(("design", rid))
        return True

    def submit_index(self) -> None:
        self._count("index", 1)
        self._q.put(("index", None))

    def stop(self) -> None:
        """End the queue: an index build under way stops at its next file, and those still queued are dropped (final
        review M3); reviews still queued run first."""
        self._stop.set()
        self._q.put(None)

    def join(self, timeout: float | None = None) -> bool:
        """Wait for the queue to end once stopped; False while it still runs after `timeout` seconds."""
        if self._thread.is_alive():
            self._thread.join(timeout)
        return not self._thread.is_alive()

    def _loop(self) -> None:
        while True:
            job = self._q.get()
            if job is None:
                return
            self._run(*job)

    def run_waits(self, rid: int) -> bool:
        """Whether a run of the review is queued behind the one under way, or the last. The run that ends sets the review's
        status, so that can't tell."""
        with self._pending_lock:
            return self._reviews[rid] > 0

    def _run_review(self, rid: int, fresh: bool, mode: Mode) -> None:
        """A review's run and, for one with a guided read, what follows it. One that breaks outside its stages leaves nothing
        waiting for it."""
        with self._pending_lock:
            self._reviews[rid] -= 1
        reads = mode == "full" and self._read_waits(rid)     # said again: the run before may have ended since
        why = ""
        try:
            while True:
                try:
                    run_review(rid, self.svc, fresh=fresh, mode=mode)
                    break
                except RunsAlready:                          # the command line's: this one was asked for later, so it follows
                    time.sleep(RUN_AGAIN)
            if self.svc.store.get_review(rid)["status"] == "running":         # its last stage failed, which says why
                raise RuntimeError("the review's status couldn't be stored")
        except Exception as e:
            log.error("workspace %s: the run of review %s broke off: %s", seed_name(self.svc.cfg), rid, traceback.format_exc())
            why = f"{type(e).__name__}: {e}"[:300]
            try:
                settle_run(self.svc.store, rid, f"the run broke off: {why}")
            except Exception:
                log.exception("review %s couldn't be settled", rid)
        if reads:
            from codetortoise.guided.making import after_run  # it imports this module
            after_run(self, rid, why)

    def _waiting(self, rid: int) -> bool:
        with self._pending_lock:
            return self._designs[rid] > 0

    def _run(self, kind: str, arg) -> None:
        """Run one job the queue took."""
        try:
            if kind == "review":
                self._run_review(*arg)
            elif kind == "design":
                with self._pending_lock:
                    self._designs[arg] -= 1
                run_design(arg, self.svc, waiting=lambda: self._waiting(arg))
            elif kind == "index" and not self._stop.is_set():
                self.index_building = True
                self.svc.build_index(cancel=self._stop)
        except Exception as e:
            if kind == "index" and self._stop.is_set():
                # a removal stops the queue, then takes the folder away under the build, which may then break: not
                # said as the workspace's error (final review of branch deferred-minors-4, declined item 1)
                log.debug("workspace %s: its index build ended as its queue was stopped: %s: %s",
                          seed_name(self.svc.cfg), type(e).__name__, e)
            else:
                log.error("workspace %s: job %s failed: %s", seed_name(self.svc.cfg), (kind, arg), traceback.format_exc())
        finally:
            self.index_building = False
            self._count(kind, -1)
