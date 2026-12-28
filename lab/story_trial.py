#!/usr/bin/env python3
"""Makes the guided read of a finished public review, and its scenes, with the real model under a money limit, and one page to
judge them by (design 2026-12-27-issue-then-solution §7). See lab/README.md, "Issue, solution, points and scenes on a real review".

  lab/story_trial.py DATA REVIEW OUT --config FILE --limit DOLLARS [--first B4|list]
  lab/story_trial.py DATA REVIEW OUT --config FILE --dry-run

DATA is the data folder of a server that finished the review. It is copied to OUT once and only read. Every text is written and
judged by the product's own code; this script only orders the work, limits it, and tells what came of it. The key comes from the
environment variable TORTOISE_STRONG_KEY, and is never written anywhere. OUT is no place for commits.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import json
import math
import re
import shutil
import signal
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.append(str(Path(__file__).resolve().parent))

import httpx  # noqa: E402
from scene_trial import (  # noqa: E402
    BY_HAND,
    IN,
    OUT,
    OVERHEAD,
    TIMEOUT,
    Budget,
    Metered,
    Sender,
    alone,
    die,
    key_of,
    send,
    write_json,
)

from codetortoise.config import Config, ConfigError, LlmBudget, LlmConfig, StrongLlmConfig, load_config  # noqa: E402
from codetortoise.guided import build, scenes  # noqa: E402
from codetortoise.guided.facts import ChapterFacts  # noqa: E402
from codetortoise.guided.model import Batch, Chapter, GuidedRead, Point, Snippet, Topic  # noqa: E402
from codetortoise.guided.scenes import ChapterScene  # noqa: E402
from codetortoise.guided.stacks import Stack  # noqa: E402
from codetortoise.llm import chapter_prompt, scene_judge, scene_prompt  # noqa: E402
from codetortoise.llm.chapter_prompt import check_ids  # noqa: E402
from codetortoise.llm.chapter_words import sentences  # noqa: E402
from codetortoise.llm.chapters import plain_chapter  # noqa: E402
from codetortoise.llm.client import LlmClient  # noqa: E402
from codetortoise.llm.ledger import Refused  # noqa: E402
from codetortoise.llm.replies import Asker  # noqa: E402
from codetortoise.llm.scene_prompt import Subject  # noqa: E402
from codetortoise.scenes.model import Act, Scene, Step  # noqa: E402
from codetortoise.services import build_services  # noqa: E402
from codetortoise.store import Store  # noqa: E402
from codetortoise.workspaces import scope_of  # noqa: E402

MODEL, KEY_ENV, SCENE_CALLS = "claude-opus-5-6", "TORTOISE_STRONG_KEY", 48
READ_CALLS = 1000                     # none that counts: the money is the limit, and older reads of the review used some
REPLY, LEAST = 32768, 12000           # tokens of a reply, and the fewest that a call is still sent with
DENSE = 1.5                           # bytes to a token at the least, for the largest cost: the densest text counted had 2.06

# guesses for an estimate, until calls of this folder tell better: from earlier runs on the same kind of code
BYTES = 2.15                          # to a token
GOT = {"read_reasons": 2300, "check_reasons": 1500, "read_batches": 900, "read_chapter": 2700, "check_points": 2500,
       "read_opening": 1500, "draw_scenes": 15000, "check_scenes": 5000}         # tokens of a reply; of check_points, for a batch
CHECK_REASONS = 13_000                # bytes of the prompt that checks the reasons, which is known only when there are any
SCENE = 8000                          # bytes that a scene adds to the prompt that judges it or has it drawn again

TITLE, TEXT, TOLD, SHORT = 60, 220, 2, 22                  # the limits that the machine's checks hold the texts to
LIST = "list"                         # stands for a batch's name: only group the change, and tell the batches
STEPS, STEP, VALUES, POINTS = (3, 6), 90, 4, 3
RULES, LOOK = "the product's rules", "the second look"     # who left something out


def say(text: str = "") -> None:
    print(text, flush=True)


# ------------------------------------------------------------------ money
def input_cost(size: int) -> float:
    """What a prompt of so many bytes may cost at most."""
    return (size / DENSE + OVERHEAD) * IN / 1e6


def _size(body: dict) -> int:
    texts = [body.get("system", ""), *(m["content"] for m in body["messages"])]
    if not all(isinstance(t, str) for t in texts):
        raise Refused("only text is sent here, and this request has something else")
    return sum(len(t.encode("utf-8", "replace")) for t in texts)


class Capped(Metered):
    """Sends a request only when the most it may cost fits into what is left. When its whole reply doesn't, the reply gets a lower
    limit, down to LEAST. `what`: what the request is for."""

    def __init__(self, inner: httpx.BaseTransport, budget: Budget, key: str, what: Callable[[], str]):
        super().__init__(inner, budget, "story", key)
        self.purpose = what

    def reserve(self, request: httpx.Request) -> tuple[int, httpx.Request]:
        body, b = json.loads(request.content), self.budget
        size, most = _size(body), body["max_tokens"]
        sent, reply = input_cost(size), most
        with b.room:
            while not b.refused:
                left = b.limit - b.spent - sum(b.largest.values()) - sent
                reply = min(most, int(left * 1e6 / OUT) - 1)
                if reply == most:
                    break
                if b.largest:                              # those on their way may yet leave room
                    b.room.wait()
                elif reply < min(LEAST, most):
                    needs = sent + LEAST * OUT / 1e6
                    b.stop(f"${b.spent:.2f} is spent, and the next request may cost ${needs:.2f} with a reply of only {LEAST} "
                           f"tokens, which could pass the limit of ${b.limit:.2f}")
                else:
                    break
            n = b.reserve(self.change, self.purpose(), sent + reply * OUT / 1e6)
            batches = body["messages"][0]["content"].count("\nWRITTEN OF BATCH ") or 1
            b._write({"request": n, "bytes": size, "reply_limit": reply, "lowered": reply < most, "batches": batches})
        if reply == most:
            return n, request
        headers = [(k, v) for k, v in request.headers.items() if k != "content-length"]
        return n, httpx.Request(request.method, request.url, headers=headers, extensions=request.extensions,
                                content=json.dumps(body | {"max_tokens": reply}).encode())

    def booked(self, n: int, answer: bytes) -> None:
        row = self.budget.rows[n]
        if row["cost"] > row["largest"]:
            self.budget.stop(f"a request cost ${row['cost']:.2f}, more than the ${row['largest']:.2f} set aside for it: the "
                             "estimate of its input isn't safe")
        with contextlib.suppress(ValueError, AttributeError):
            if row["lowered"] and json.loads(answer).get("stop_reason") == "max_tokens":
                self.budget.stop(f"the money left allowed a reply of only {row['reply_limit']} tokens, and it was cut off there")


class NoQuick(httpx.BaseTransport):
    """Stands where the quick model would be: who needs it ends the run."""

    def __init__(self, budget: Budget, why: Callable[[], str]):
        self.budget, self.why = budget, why

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.budget.stop(f"a step would need the quick model, which isn't used here: {self.why()}")
        raise Refused(self.budget.refused)


class Probe(httpx.BaseTransport):
    """Notes what would be sent, and sends nothing."""

    def __init__(self) -> None:
        self.seen: list[tuple[int, bool]] = []             # its bytes, and whether it judges a scene

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.seen.append((_size(body), body["system"].startswith(scene_judge.SYSTEM)))
        raise Refused("nothing is sent")


# ------------------------------------------------------------------ what the rest may cost
@dataclass
class Ahead:
    """A step of the work, and the calls it may take."""
    name: str
    size: int = 0                     # bytes of its prompt; 0: what is kept answers it, or nothing is asked
    low: list[tuple[str, int, int]] = field(default_factory=list)      # when all is right at once: purpose, bytes, batches
    high: list[tuple[str, int, int]] = field(default_factory=list)     # when each answer is asked for once more


class Rates:
    """What a call takes: by the calls that this folder has seen, or else by a guess."""

    def __init__(self, rows: Iterable[dict] = ()):
        seen = [r for r in rows if r.get("how") == "reported" and "bytes" in r]
        self.bytes = sum(r["bytes"] for r in seen) / sum(r["input"] for r in seen) if seen else BYTES
        took: dict[str, list[float]] = defaultdict(list)
        for r in seen:
            purpose = r["what"].split(" ")[0]
            if "(again)" not in r["what"] or purpose in ("draw_scenes", "check_scenes"):
                took[purpose].append(r["output"] / r["batches"])
        self.got = GOT | {k: sum(v) / len(v) for k, v in took.items()}

    def cost(self, calls: list[tuple[str, int, int]]) -> float:
        return sum(size / self.bytes * IN + self.got[purpose] * batches * OUT for purpose, size, batches in calls) / 1e6


def _asked(name: str, purpose: str, size: int, batches: int = 1) -> Ahead:
    call = (purpose, size, batches)
    return Ahead(name, size, [call], [call, call]) if size else Ahead(name)


def _scene(name: str, seen: list[tuple[int, bool]]) -> Ahead:
    if not seen:
        return Ahead(name)
    [(size, judged), *_] = seen
    draw, look = ("draw_scenes", size, 1), ("check_scenes", size + SCENE, 1)
    more = [("draw_scenes", size + SCENE, 1), look]
    return Ahead(name, size, [("check_scenes", size, 1)], [("check_scenes", size, 1), *more]) if judged else \
        Ahead(name, size, [draw, look], [draw, look, *more])


def _stand_in(facts: ChapterFacts) -> Chapter:
    """As long as a chapter may be, to know how long the prompts about it are."""
    text = "The code takes 1 of 2 ways here, and the value that its caller passes in tells which. " * 2
    cites = [s.id for s in facts.code[:2]]
    topic = Topic(title="What the old code did with this value", what=text, hit=text, cites=cites)
    points = [Point(key=f"p{n}", kind="check", title=topic.title, what=text, hit=text, ask=text, cites=cites) for n in (1, 2)]
    return plain_chapter(facts).model_copy(update={"source": "model", "kind": "fix", "issue": topic, "solution": topic,
                                                   "points": points})


# ------------------------------------------------------------------ the work
@dataclass
class Made:
    """What there is to show."""
    batches: list[Batch]
    chapters: list[Chapter]
    facts: dict[str, ChapterFacts]
    notes: list[str]
    read: GuidedRead | None = None    # None: only the first batch was asked for
    scenes: list[ChapterScene] = field(default_factory=list)


class Trial:
    def __init__(self, cfg: Config, out: Path, rid: int, key: str = "", limit: float = 1.0, sender: Sender = send):
        self.out, self.rid, self.store = out, rid, Store(cfg.server.data_dir / "tortoise.db")
        self.budget, self.probe = Budget(out / "costs.jsonl", limit), Probe()
        review = self.store.get_review(rid) or die(f"there is no review {rid} in this data folder")
        s = cfg.llm.strong

        def client(transport: httpx.BaseTransport) -> LlmClient:              # as `make_strong` does it
            return LlmClient(s.base_url, key, s.model, timeout=s.timeout_s, temperature=s.temperature, api=s.api,
                             max_output_tokens=s.max_output_tokens, cap=cfg.llm.max_output_tokens_cap, transport=transport)
        self.quiet = client(self.probe)
        wid = review["workspace_id"]
        home = cfg.server.data_dir / "workspaces" / str(wid)
        of = {"home": home, "scope": scope_of(wid)} if home.is_dir() else {}
        self.svc = build_services(cfg, store=self.store, strong=client(Capped(sender("story"), self.budget, key, self._call)), **of)
        self.svc.llm = LlmClient("http://quick.invalid", "", "the quick model", transport=NoQuick(self.budget, self._last_failure))
        self.svc.ledger.fail_running()                     # those of a run that broke off
        self.state = json.loads((out / "state.json").read_text())
        self.missed: list[dict[str, str]] = []             # what wasn't asked for: the batch, what, and why
        self.own: dict[str, int] = {}                      # batch -> how many things its text had lost before the second look

    # ---- what a request is for
    def _call(self) -> str:
        """Calls go one by one, so it is the one that the ledger wrote down last."""
        [row] = self.store._all("SELECT purpose, target FROM llm_calls WHERE outcome='running' ORDER BY id DESC LIMIT 1")
        return f"{row['purpose']} {row['target']}"

    def _last_failure(self) -> str:
        rows = self.store._all("SELECT purpose, target, error FROM llm_calls WHERE review_id=? AND outcome='failed' "
                               "ORDER BY id DESC LIMIT 1", (self.rid,))
        return " ".join(str(rows[0][k]) for k in ("purpose", "target", "error")) if rows else "no call failed before it"

    # ---- the product's steps
    def _watch(self, asker: Asker, batches: Iterable[str], what: str, step: Callable[..., Any], *args: Any) -> Any:
        """A step of the product as it is. What it couldn't ask is noted."""
        refused = asker.refused
        try:
            return step(asker, *args)
        finally:
            if asker.refused > refused:
                self.missed += [{"batch": b, "what": what, "why": asker.stopped} for b in batches]

    def _groups(self, chapters: list[Chapter]) -> list[list[Chapter]]:
        """The chapters that a second look was asked about alone keep that answer; the others are looked at together."""
        alone_ = self.state["alone"]
        return [g for g in (*([c] for c in chapters if c.batch in alone_), [c for c in chapters if c.batch not in alone_]) if g]

    @contextlib.contextmanager
    def _product(self) -> Iterator[None]:
        """The read's steps, watched, and its second look in the groups of `_groups`."""
        real = {k: getattr(build, k) for k in ("find_reasons", "make_batches", "write_chapter", "check_points", "write_opening")}

        def look(asker: Asker, chapters: list[Chapter], facts: dict[str, ChapterFacts], limit: int) -> list[str]:
            notes = []
            for some in self._groups(chapters):
                self.own |= {c.batch: len(c.dropped) for c in some}
                notes += self._watch(asker, [c.batch for c in some], "the second look at its text", real["check_points"], some,
                                     facts, limit)
            return notes
        build.find_reasons = lambda a, *more: self._watch(a, ["all"], "the reasons", real["find_reasons"], *more)
        build.make_batches = lambda a, *more: self._watch(a, ["all"], "the batches", real["make_batches"], *more)
        build.write_chapter = lambda a, f, *more: self._watch(a, [f.batch.id], "its text", real["write_chapter"], f, *more)
        build.write_opening = lambda a, *more: self._watch(a, ["all"], "the opening", real["write_opening"], *more)
        build.check_points = look
        try:
            yield
        finally:
            for name, step in real.items():
                setattr(build, name, step)

    def _draw(self, made: Made, todo: list[tuple[Chapter, Point | None]]) -> None:
        asker = Asker(self.svc.strong, self.svc.ledger, self.rid, store=self.store)
        for chapter, point in todo:
            what = f"the scene of its point “{point.title}”" if point else "its scene"
            say(f"{chapter.batch}: {what} …")
            made.scenes.append(self._watch(asker, [chapter.batch], what, scenes.draw, made.facts[chapter.batch], chapter, point))
        self.missed += [{"batch": m["batch"], "what": "its scene", "why": "it has no text to show"}
                        for m in self.missed if m["what"] == "its text" and all(c.batch != m["batch"] for c in made.scenes)]

    def first(self, name: str) -> Made | None:
        """One batch, up to its scene; for LIST only which batches there are."""
        with self._product():
            r = build._Reader(self.svc, self.rid, False, say)
            reasons = r.told("reasons", r.reasons) if r.c.parts else []
            batches = r.told("batches", r.batches)
            if (batch := next((b for b in batches if b.id == name), None)) is None:
                say("The batches:")
                for b in batches:
                    say(f"  {b.id} {b.title} (CL {', '.join(str(c.cl) for c in b.cls)}; {', '.join(b.files)})")
                return None if name == LIST else die(f"there is no batch {name}")
            facts = r.c.facts(batch, reasons, paths=True)
            chapter = r.told(f"chapter {name}", lambda: r.chapter(facts))
            if name not in self.state["alone"]:
                self.state["alone"].append(name)
                write_json(self.out / "state.json", self.state)
            r.told("points", lambda: r.points([chapter], [facts]))
        made = Made([batch], [chapter], {name: facts}, r.notes + r.stop_note())
        self._draw(made, [w for w in scenes.wanted(made) if w[1] is None])
        return made

    def whole(self) -> Made:
        """The read, then the scenes of its batches from the smallest prompt to the largest, then those of points."""
        with self._product():
            read, facts = build.make_read(self.svc, self.rid, say=say)
        made = Made(read.batches, read.chapters, facts, read.notes, read)

        def order(w: tuple[Chapter, Point | None]) -> tuple[bool, int]:
            return w[1] is not None, len(scene_prompt.prompt(Subject(facts[w[0].batch], *w)))
        self._draw(made, sorted(scenes.wanted(read), key=order))
        return made

    # ---- what is ahead
    def ahead(self) -> list[Ahead]:
        """Every step with the prompt it would send now, found by the product's own code. A text that isn't there yet is taken to
        be as long as it may be."""
        out: list[Ahead] = []
        r = build._Reader(self.svc, self.rid, False, lambda said: None)

        def tried[T](step: Callable[[], T]) -> tuple[T, int]:
            """What a step gives with the kept replies alone, and the bytes that it would send first."""
            self.probe.seen, r.asker = [], self._offline()
            got = step()
            return got, self.probe.seen[0][0] if self.probe.seen else 0
        reasons, size = tried(r.reasons)
        told = _asked("reasons", "read_reasons", size)
        told.low += [("check_reasons", CHECK_REASONS, 1)] * bool(size)
        told.high += [("check_reasons", CHECK_REASONS, 1)] * 2 * bool(size)
        out.append(told)

        instead = ""

        def batches_() -> list[Batch]:
            nonlocal instead
            try:
                return r.batches()
            except build.ReadFailed:
                c, last = r.c, self.store.get_blob(self.rid, build.BLOB) or {}
                old = [Batch.model_validate(b) for b in last.get("batches", [])]
                instead = " (below stand those of the review's last read; the new ones may differ)"
                if sorted(p for b in old for p in b.parts) == sorted(p.id for p in c.parts):
                    return old
                instead = " (below stand those that the rules make; the new ones will differ)"
                return build.by_story(c.parts, c.ss, c.runs, c.reach, c.uses, c.cls_text)
        batches, size = tried(batches_)
        out.append(_asked("batches" + instead, "read_batches", size))
        facts = {b.id: r.c.facts(b, reasons, paths=True) for b in batches}
        chapters = []
        for b in batches:
            chapter, size = tried(lambda b=b: r.chapter(facts[b.id]))
            out.append(_asked(f"{b.id} text", "read_chapter", size))
            chapters.append(chapter if chapter.source == "model" or not size else _stand_in(facts[b.id]))
        for some in self._groups(chapters):
            looked = copy.deepcopy(some)
            _, size = tried(lambda looked=looked: build.check_points(r.asker, looked, facts, r.limit))
            out.append(_asked(f"{', '.join(c.batch for c in some)} second look", "check_points", size, len(some)))
            if not size:
                chapters = [next((n for n in looked if n.batch == c.batch), c) for c in chapters]
        _, size = tried(lambda: r.opening(build._opening_facts(r.c, batches, chapters, list(facts.values()))))
        out.append(_asked("opening", "read_opening", size))
        for chapter, point in scenes.wanted(SimpleNamespace(batches=batches, chapters=chapters)):
            tried(lambda c=chapter, p=point: scenes.draw(r.asker, facts[c.batch], c, p))
            out.append(_scene(f"{chapter.batch} scene" + " of a point" * (point is not None), self.probe.seen))
        return out

    def _offline(self) -> Asker:
        return Asker(self.quiet, None, self.rid, store=self.store)

    def told_ahead(self, name: str) -> None:
        """Prints what is ahead, step by step, and its cost."""
        rates, low, high = Rates(self.budget.rows.values()), 0.0, 0.0
        for a in self.ahead():
            least, most = rates.cost(a.low), rates.cost(a.high)
            low, high = low + least, high + most
            say(f"  {a.name}: " + (f"{a.size:,} bytes, ${least:.2f} to ${most:.2f}" if a.size else "kept"))
        point = [("draw_scenes", 60_000, 1), ("check_scenes", 60_000 + SCENE, 1)]
        say(f"{name}: ${low:.2f} to ${high:.2f}, an estimate: the first if every answer is right at once, the second if each is "
            f"asked for once more. Each point to fix that isn't known yet adds a scene of about ${rates.cost(point):.2f} to "
            f"${2 * rates.cost(point):.2f}. By {rates.bytes:.2f} bytes to a token, and replies of "
            + ", ".join(f"{rates.got[k]:,.0f} ({k})" for k in ("read_chapter", "check_points", "draw_scenes", "check_scenes")))


# ------------------------------------------------------------------ what a checker needs
def _lines(s: Snippet) -> dict:
    mark = "-" if s.side == "before" else "+"
    return {"path": s.path, "version": "old" if s.side == "before" else "new", "lines": [
        {"line": n, "mark": mark if n in s.changed else "~" if n in s.others else " ", "text": row}
        for n, row in enumerate(s.rows, s.first)]}


def cited(facts: ChapterFacts, ids: Iterable[str], checks: Iterable[str] = ()) -> list[dict]:
    """What a text rests on, whole: the code, or what is known. `checks`: the keys of open checks."""
    known = check_ids(facts)
    keys = {c.key: i for i, c in known.items()}
    says = {c.id: chapter_prompt._cause(c, facts) for c in facts.causes} | {a.id: a.text for a in facts.covered}
    says |= {p.id: chapter_prompt._place(p, facts, facts.causes, keys) for p in facts.places}
    says |= {i: chapter_prompt._check(i, c) for i, c in known.items()}
    says |= {f"R{n}": f"CL {r.cl}, {r.source}: {r.quote}" for n, r in enumerate(facts.why, 1)}
    says |= {f"D{n}": f"The description of CL {c.cl}" for n, c in enumerate(facts.batch.cls, 1)}
    code = [*facts.code, *facts.fuller, *facts.around, *facts.behind]
    out = []
    for i in dict.fromkeys([*ids, *(keys[k] for k in checks if k in keys)]):
        out.append({"id": i, "says": says.get(i, ""), "code": [_lines(s) for s in code if s.id == i]})
    return out


def path_told(s: Stack) -> str:
    """A call path, the outermost caller first."""
    named = [f"{f.name or 'outside its functions'} ({f.path}{f':{f.line}' if f.line else ''})" if f.path else f.name
             for f in s.frames]
    return " > ".join([*["…"] * s.goes_on, *named]) + (f"; {s.included_by} includes it" if s.included_by else "")


def pictures(act: Act, slots: dict[str, str]) -> list[list[str]]:
    """What stands in the picture at the end of each step."""
    things = {t.id: t.model_copy() for t in act.things}

    def name(i: str) -> str:
        return (things[i].label or i) if i in things else i

    def told(i: str) -> str:
        t = things[i]
        what = f"link from {name(t.ends[0])} to {name(t.ends[1])}" if t.ends else \
            f"{t.kind} " + (f'"{t.label}"' if t.label else i) + f" at {slots.get(t.at, t.at)}"
        return f"{what}, {t.look}"
    out = []
    for step in act.steps:
        for m in sorted(step.moves, key=lambda m: m.after):
            if (t := things.get(m.thing)) is None:
                continue
            if m.do in ("appear", "disappear"):
                t.shown = m.do == "appear"
            elif m.do != "grow":
                setattr(t, {"go": "at"}.get(m.do, m.do), m.to)
        out.append([told(i) for i, t in things.items() if t.shown])
    return out


def _act(scene: Scene, act: Act | None, version: str, about: Subject, paths: dict[str, str]) -> list[dict]:
    if act is None:
        return []
    files = about.files.old if version == "old" else about.files.new

    def lines(step: Step) -> Iterator[dict]:
        for r in sorted((r for r in step.runs if r.line is not None), key=lambda r: r.after):
            path = scene.code[r.excerpt].path
            yield {"after": r.after, "actor": r.actor, "path": path, "version": version, "line": r.line,
                   "code": files[path][r.line - 1], "call_path": paths.get(r.stack, "")}
    shown = pictures(act, {s.id: s.name for s in scene.layout.slots})
    return [{"text": s.text, "source": s.source, "lines": [*lines(s)],
             "values": [v.model_dump(exclude_defaults=True) for v in s.values], "picture": picture}
            for s, picture in zip(act.steps, shown, strict=True)]


def _scene_told(c: ChapterScene, facts: ChapterFacts, chapter: Chapter) -> dict:
    point = next((p for p in chapter.points if p.key == c.point), None) if c.point else None
    about = Subject(facts, chapter, point)
    out = {"point": point.title if point else "", "none_because": c.none_because, "notes": c.notes, "name": "",
           "offered": [f"{'old' if s.side == 'before' else 'new'} code: {path_told(s)}" for s in about.files.stacks]}
    if (s := c.scene) is None:
        return out
    paths = {p.id: path_told(p) for p in about.files.stacks}
    acts = {k: _act(s, act, version, about, paths) for k, act, version in (("before", s.before, "old"), ("now", s.now, "new"))}
    runs = [r for act in acts.values() for step in act for r in step["lines"]]
    return out | {"name": s.name, "pitch": s.pitch, "confirm": s.confirm, **acts, "runs": len(runs),
                  "runs_without_path": sum(not r["call_path"] for r in runs),
                  "code": [{"path": s.code[r.excerpt].path, "old": r.old, "new": r.new, "text": r.text} for r in c.rows]}


def facts_told(made: Made, trial: Trial) -> dict:
    """All that is on the page."""
    descriptions, batches = {}, []
    for batch, ch in zip(made.batches, made.chapters, strict=True):
        f = made.facts[batch.id]
        descriptions |= {c.cl: c.author_text for c in batch.cls}

        def topic(t: Topic | Point | None, f: ChapterFacts = f) -> dict | None:
            if t is None:
                return None
            more = {"kind": t.kind, "ask": t.ask} if isinstance(t, Point) else {}
            ids = [*t.cites, *t.places] if isinstance(t, Point) else t.cites
            return {**more, "title": t.title, "what": t.what, "hit": t.hit,
                    "cites": cited(f, ids, t.checks if isinstance(t, Point) else ())}
        others = [("At a place that meets the change", c.text, [c.cause, c.place, *c.cites], c.checks) for c in ch.connections]
        others += [("Worth checking", s.text, s.cites, ()) for s in ch.to_check]
        others += [("Not known", s.text, s.cites, ()) for s in ch.unknown]
        n = trial.own.get(batch.id, len(ch.dropped))
        batches.append({
            "id": batch.id, "name": batch.title, "short": batch.short, "kind": ch.kind, "explained": ch.source == "model",
            "changelists": [c.cl for c in batch.cls], "files": batch.files,
            "issue": topic(ch.issue), "solution": topic(ch.solution),
            "points": [topic(p) for p in ch.points],
            "reasons": [r.model_dump(include={"cl", "kind", "text", "quote", "source"}) for r in ch.why],
            "disputes": [{"quote": d.quote, "text": d.text, "cites": cited(f, d.cites)} for d in ch.disputes],
            "others": [{"about": about, "text": text, "cites": cited(f, ids, keys)} for about, text, ids, keys in others],
            "dropped": [{"by": LOOK if k >= n else RULES, "what": d} for k, d in enumerate(ch.dropped)],
            "notes": [x for x in made.notes if re.search(rf"\b{batch.id}\b", x)],
            "code": [_lines(s) for s in f.code],
            "scenes": [_scene_told(c, f, ch) for c in made.scenes if c.batch == batch.id]})
    read = made.read
    out = {"model": MODEL, "batches": batches, "missed": trial.missed, "stopped": trial.budget.refused,
           "opening": read and {"headline": read.headline, "systems": [s.model_dump() for s in read.systems],
                                "passes": [p.model_dump() for p in read.passes]},
           "notes": [x for x in made.notes if not any(re.search(rf"\b{b.id}\b", x) for b in made.batches)],
           "descriptions": [{"cl": cl, "text": text} for cl, text in sorted(descriptions.items())]}
    return out | {"checks": checks_of(out)}


# ------------------------------------------------------------------ the machine's checks
_QUOTED = re.compile(r'"([^"]+)"|“([^”]+)”')


def _flat(text: str) -> str:
    return " ".join(text.split())


def _bare(text: str) -> str:
    """Without the marks of comments, which a quote from code leaves out."""
    return " ".join(re.sub(r"[/*]+", " ", text).split())


def _quotes(facts: dict) -> Iterator[str]:
    said = {d["cl"]: _flat(d["text"]) for d in facts["descriptions"]}
    every = "\n".join(said.values())
    for b in facts["batches"]:
        code = _bare("\n".join(x["text"] for s in b.get("code", []) for x in s["lines"]))
        for r in b["reasons"]:
            if r["source"] == "description" and _flat(r["quote"]) not in said.get(r["cl"], ""):
                yield f"{b['id']}, a reason: “{r['quote']}” isn't in the description of CL {r['cl']}"
            elif r["source"] == "code" and _bare(r["quote"]) not in code:
                yield f"{b['id']}, a reason: “{r['quote']}” isn't in the code of the batch"
        for d in b["disputes"]:
            if _flat(d["quote"]) not in every:
                yield f"{b['id']}, a contradicted message: “{d['quote']}” is in no description"
        for t in (b["issue"], b["solution"], *b["points"]):
            for m in _QUOTED.finditer(" ".join(t.get(k, "") for k in ("title", "what", "hit", "ask")) if t else ""):
                quote = _flat(m[1] or m[2])
                if len(quote.split()) >= 3 and quote.rstrip(".,") not in every and _bare(quote) not in code:
                    yield f"{b['id']}: “{quote}” is in no description, and not in its code"


def _too_long(facts: dict) -> Iterator[str]:
    for b in facts["batches"]:
        if len(b["short"]) > SHORT:
            yield f"{b['id']}: its short name has {len(b['short'])} characters"
        written = [p for p in b["points"] if p["kind"] != "reason"]
        if len(written) > POINTS:
            yield f"{b['id']}: {len(written)} points"
        for name, t in (("the issue", b["issue"]), ("the solution", b["solution"]), *(("a point", p) for p in written)):
            if t is None:
                continue
            if len(t["title"]) > TITLE:
                yield f"{b['id']}, {name}: a title of {len(t['title'])} characters"
            for text in (t["what"], t["hit"]):
                if len(text) > TEXT or len(sentences(text)) > TOLD:
                    yield f"{b['id']}, {name}: {len(sentences(text))} sentences and {len(text)} characters"
        for s in (s for s in b["scenes"] if s["name"]):
            listed = {(v.get("actor", ""), v["name"]) for act in ("before", "now") for step in s[act] for v in step["values"]}
            if len(listed) > VALUES:
                yield f"{b['id']}, a scene: {len(listed)} values"
            for act in ("before", "now"):
                if s[act] and not STEPS[0] <= len(s[act]) <= STEPS[1]:
                    yield f"{b['id']}, a scene: {len(s[act])} steps {act}"
                for n, step in enumerate(s[act], 1):
                    if len(step["text"]) > STEP:
                        yield f"{b['id']}, a scene, {act}, step {n}: {len(step['text'])} characters"


def checks_of(facts: dict) -> list[dict]:
    every = [s for b in facts["batches"] for s in b["scenes"]]
    shown = [s for s in every if s["name"]]
    out = [("Every quote stands in its description", [*_quotes(facts)]),
           ("Every text is within its limits", [*_too_long(facts)]),
           ("Call paths were offered", [] if any(s["offered"] for s in every) else ["no scene had any to choose from"]),
           ("A shown scene names a call path", [] if any(s["runs"] > s["runs_without_path"] for s in shown) else
            [f"none of the {len(shown)} scenes shown does"])]
    return [{"check": name, "ok": not faults, "faults": faults} for name, faults in out]


# ------------------------------------------------------------------ the page
STYLE = """:root{color-scheme:light dark}body{font:16px/1.5 system-ui,sans-serif;max-width:1100px;margin:0 auto;padding:1rem}
h2{margin-top:3rem;border-top:3px solid}h3{margin:2rem 0 .5rem}h4{margin:1rem 0 .2rem}p{margin:.3rem 0}
pre{font:13px/1.45 ui-monospace,monospace;overflow:auto;max-height:28rem;margin:.3rem 0;padding:.5rem;border:1px solid #8886}
.cites{margin:.3rem 0 .8rem 1rem;padding-left:.8rem;border-left:2px solid #8886;font-size:.9rem}.quiet{opacity:.75;font-size:.9rem}
table{border-collapse:collapse;width:100%;font-size:.9rem}
td,th{border:1px solid #8886;padding:.4rem;text-align:left;vertical-align:top}
code{font-family:ui-monospace,monospace;white-space:pre-wrap}.bad{color:#c22;font-weight:600}"""


def _p(text: object, kind: str = "") -> str:
    return f"<p{f' class={kind}' if kind else ''}>{escape(str(text))}</p>" if text else ""


def _list(items: Iterable[str]) -> str:
    return "<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>"


def _code_html(code: dict) -> str:
    rows = "\n".join(f"{x['line']:>6} {x['mark']} {x['text']}" for x in code["lines"])
    return f"<p class=quiet>{escape(code['path'])}, {code['version']} code</p><pre>{escape(rows)}</pre>"


def _cites_html(cites: list[dict]) -> str:
    return "".join(f"<div class=cites><b>{escape(c['id'])}</b> {escape(c['says'])}{''.join(map(_code_html, c['code']))}</div>"
                   for c in cites)


def _topic_html(name: str, t: dict | None) -> str:
    if t is None:
        return f"<h3>{name}</h3>" + _p("None is told.")
    return f"<h3>{name}: {escape(t['title'])}</h3>" + _p(t["what"]) + _p(t["hit"]) + \
        (_p(f"It asks: {t['ask']}") if t.get("ask") else "") + _cites_html(t["cites"])


def _step_html(n: int, s: dict) -> str:
    lines = "<br>".join(f"<code>{escape(r['path'])}:{r['line']} | {escape(r['code'])}</code><br><span class=quiet>"
                        + escape((f"{r['actor']}, " if r["actor"] else "") + f"after {r['after']:g} s, by: "
                                 + (r["call_path"] or "call path not known")) + "</span>" for r in s["lines"])
    values = "<br>".join(escape((f"{v['actor']}: " if v.get("actor") else "") + f"{v['name']} = {v['value']}"
                                + (f" (in the code: {v['code']})" if v.get("code") else "") + f" [{v['source']}]")
                         for v in s["values"])
    return f"<tr><td>{n}</td><td>{escape(s['text'])}<br><span class=quiet>[{s['source']}]</span></td><td>{lines}</td>" \
           f"<td>{values}</td><td>{'<br>'.join(map(escape, s['picture']))}</td></tr>"


def _scene_html(s: dict) -> str:
    of = f"Scene of the point “{escape(s['point'])}”" if s["point"] else "Scene"
    out = [f"<h3>{of}: {escape(s['name'] or 'none')}</h3>", _p(s["none_because"])]
    if s["name"]:
        out.append(_p(s["pitch"]))
        for title, act in (("Before, in the old code", s["before"]), ("Now, in the new code", s["now"])):
            if act:
                out.append(f"<h4>{title}</h4><table><tr><th></th><th>Sentence</th><th>Lines that run</th><th>Values</th>"
                           f"<th>Picture at the end</th></tr>{''.join(_step_html(n, x) for n, x in enumerate(act, 1))}</table>")
        rows = "\n".join(f"{x['old'] or '':>6} {x['new'] or '':>6} "
                         f"{'-' if not x['new'] else '+' if not x['old'] else ' '} {x['text']}" for x in s["code"])
        out += [_p(f"{s['runs_without_path']} of the {s['runs']} lines that run have no call path."),
                "<h4>To confirm by the change's creator</h4>", _list(map(escape, s["confirm"])),
                f"<h4>The code beside it (old line, new line)</h4><pre>{escape(rows)}</pre>"]
    out.append("<h4>Call paths it could choose from</h4>" + (_list(map(escape, s["offered"])) if s["offered"] else _p("None.")))
    return "".join(out) + ("<h4>Notes</h4>" + _list(map(escape, s["notes"])) if s["notes"] else "")


def _batch_html(b: dict) -> str:
    out = [f"<h2 id={b['id']}>{b['id']}: {escape(b['name'])}</h2>",
           _p(f"{b['kind']}, “{b['short']}”, CL {', '.join(map(str, b['changelists']))}: {', '.join(b['files'])}", "quiet"),
           "" if b["explained"] else _p("It has no explanation.", "bad"),
           _topic_html("The issue", b["issue"]), _topic_html("The solution", b["solution"])]
    out += [_topic_html(f"Point ({p['kind']})", p) for p in b["points"]]
    if b["reasons"]:
        out.append("<h3>Why the change was made</h3>" + _list(
            escape(f"CL {r['cl']}, {r['source']}, {r['kind']}: {r['text']} “{r['quote']}”") for r in b["reasons"]))
    out += [f"<h3>The code contradicts the author: “{escape(d['quote'])}”</h3>" + _p(d["text"]) + _cites_html(d["cites"])
            for d in b["disputes"]]
    out += [f"<h4>{o['about']}</h4>" + _p(o["text"]) + _cites_html(o["cites"]) for o in b["others"]]
    out += [_scene_html(s) for s in b["scenes"]]
    if b["dropped"]:
        out.append("<h3>Left out, and by whom</h3>" + _list(escape(f"By {d['by']}: {d['what']}") for d in b["dropped"]))
    if b["notes"]:
        out.append("<h3>Notes</h3>" + _list(map(escape, b["notes"])))
    return "".join(out) + "<h3>All of its code</h3>" + "".join(map(_code_html, b["code"]))


def page(facts: dict) -> str:
    out = ["<!DOCTYPE html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'>"
           f"<title>Issue, solution, points and scenes</title><style>{STYLE}</style><h1>Issue, solution, points and scenes</h1>",
           _p("Everything below was written by AI. Judge every sentence, step, value and call path: true, misleading or false. "
              "The code it rests on stands beside it; “+”, “-” and “~” mark lines that this batch adds, that it removes, "
              "and that another batch changes."),
           _list(f"<a href='#{b['id']}'>{b['id']}: {escape(b['name'])}</a>" for b in facts["batches"]),
           "<h3>The machine's checks</h3>", _list(
               f"{escape(c['check'])}: " + ("yes" if c["ok"] else "<span class=bad>no</span>" + _list(map(escape, c["faults"])))
               for c in facts["checks"])]
    if facts["missed"]:
        out.append("<h3>What the money didn't reach, wholly or in part</h3>" + _list(
            escape(f"{m['batch']}: {m['what']} ({m['why']})") for m in facts["missed"]))
    if o := facts["opening"]:
        out.append(f"<h3>The opening: {escape(o['headline'])}</h3>" + _list(
            [*(escape(f"{s['name']}: {s['does']}") for s in o["systems"]),
             *(escape(f"{p['src']} to {p['dst']}: {p['text']}") for p in o["passes"])]))
    if facts["notes"]:
        out.append("<h3>Notes on the whole</h3>" + _list(map(escape, facts["notes"])))
    out += map(_batch_html, facts["batches"])
    out += ["<h2>The descriptions, as their authors wrote them</h2>",
            *(f"<h3>CL {d['cl']}</h3><pre>{escape(d['text'])}</pre>" for d in facts["descriptions"])]
    return "".join(out).encode("utf-8", "replace").decode()


# ------------------------------------------------------------------ the command
def configured(path: Path, data: Path) -> Config:
    """The lab's workspace and analysis, with this script's model and limits. Of its model only the size of a prompt is taken, so
    that replies kept from older reads fit."""
    try:
        cfg = load_config(path)
    except ConfigError as e:
        die(str(e))
    if cfg.workspace is None:
        die("the config names no workspace")
    strong = StrongLlmConfig(base_url="https://api.anthropic.com/v1", api="messages", model=MODEL, key_env=KEY_ENV,
                             max_output_tokens=REPLY, temperature=None, timeout_s=TIMEOUT)
    if cfg.llm.strong is not None:
        strong.context_tokens = cfg.llm.strong.context_tokens
    cfg.llm = LlmConfig(strong=strong, max_output_tokens_cap=REPLY,
                        budget=LlmBudget(scenes_per_review=SCENE_CALLS, read_per_review=READ_CALLS))
    cfg.server.data_dir = data
    return cfg


def _stamps(data: Path) -> list[tuple[int, int]]:
    return [(s.st_mtime_ns, s.st_size) for n in ("tortoise.db", "tortoise.db-wal") if (p := data / n).exists() for s in [p.stat()]]


def copied(data: Path, rid: int, out: Path) -> Path:
    """DATA as it was when this folder was first used. Even a reader of the database would write beside it, so all work is on the
    copy."""
    state, mine = out / "state.json", out / "data"
    if state.exists():
        was = json.loads(state.read_text())
        if (was["data"], was["review"]) != (str(data.resolve()), rid):
            die("this folder belongs to another data folder or review")
        return mine
    if not (data / "tortoise.db").is_file():
        die("DATA has no tortoise.db: it isn't the data folder of a server")
    if out.resolve().is_relative_to(data.resolve()):
        die("OUT can't be inside DATA, which is only read")
    shutil.rmtree(mine, ignore_errors=True)                # a copy that broke off
    before = _stamps(data)
    shutil.copytree(data, mine, ignore=shutil.ignore_patterns("*-shm", "*.lock"))
    if _stamps(data) != before:
        die("DATA changed while it was copied: is a server using it?")
    write_json(state, {"data": str(data.resolve()), "review": rid, "alone": []})
    return mine


def main(argv: list[str] | None = None, sender: Sender = send) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("data", type=Path, help="the data folder of a server that finished the review; only read")
    ap.add_argument("review", type=int, help="its number")
    ap.add_argument("out", type=Path, help="the folder that keeps everything")
    ap.add_argument("--config", type=Path, required=True, help="the tortoise.yaml of that server: its workspace is used")
    ap.add_argument("--limit", type=float, metavar="DOLLARS", help="for all runs in this folder together")
    ap.add_argument("--first", metavar="BATCH", help="this batch alone, such as B4: its text, the check of it, and its scene; "
                    f"“{LIST}” only groups the change and tells which batches there are")
    ap.add_argument("--dry-run", action="store_true", help="tell what would be sent and what it may cost, and send nothing")
    args = ap.parse_args(argv)
    key = ""
    if not args.dry_run:
        if args.limit is None or not (math.isfinite(args.limit) and args.limit > 0):
            die("give a limit in dollars: --limit 5")
        key = key_of(KEY_ENV)
    with alone(args.out):
        cfg = configured(args.config, copied(args.data, args.review, args.out).resolve())
        trial = Trial(cfg, args.out, args.review, key, args.limit or 1.0, sender)
        budget = trial.budget
        if args.dry_run:
            try:
                return trial.told_ahead("In all")
            except build.ReadFailed as e:
                die(str(e))
        say(f"The limit is ${budget.limit:.2f} for all runs in this folder; ${budget.spent:.2f} of it is spent")

        def by_hand(*_: object) -> None:
            """Ctrl-C: the reply on its way is paid for, so it is waited for. A second one ends the script."""
            signal.signal(signal.SIGINT, was)
            budget.stop(BY_HAND)
            say("Stopping once the reply on its way is here")
        was = signal.signal(signal.SIGINT, by_hand)
        made, failed = None, ""
        try:
            made = trial.first(args.first) if args.first else trial.whole()
        except build.ReadFailed as e:
            failed = str(e)
        finally:
            signal.signal(signal.SIGINT, was)
        if made:
            facts = facts_told(made, trial)
            write_json(args.out / "story.json", facts)
            (args.out / "page.html").write_text(page(facts), encoding="utf-8")
            for c in facts["checks"]:
                say(f"{c['check']}: {'yes' if c['ok'] else 'NO: ' + '; '.join(c['faults'])}")
        for m in trial.missed:
            say(f"Not reached: {m['batch']}, {m['what']}")
        unknown = sum(r.get("how", "").startswith("largest") for r in budget.rows.values())
        say(f"Spent ${budget.spent:.2f} of ${budget.limit:.2f} in {len(budget.rows)} requests"
            + (f"; {unknown} reported no tokens and count with the most they could cost" if unknown else ""))
        if budget.refused:
            say(f"Stopped: {budget.refused}")
        if failed:
            die(failed)
        if made and args.first and not budget.refused:
            say("What is ahead:")
            trial.told_ahead("The rest")
        if made:
            say(f"{args.out / 'page.html'} and story.json beside it")
        if budget.refused == BY_HAND:
            sys.exit(130)


if __name__ == "__main__":
    main()
