"""What a creator answers to the questions of a guided read, and where it stands (spec 2026-12-27-issue-then-solution §5; rulings
R25 to R28). A changelist has several questions: what triggered it, who noticed, how it came about, what went wrong before, and of
each words of its message that the code contradicts, whether they are still right. Each has an answer of its own, which is kept with
it (`Store.reasons_given`) and stands word for word in the issue of each batch where it was asked.

The batches are grouped anew for every read, so an answer also keeps what those were made of."""
from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Literal, NamedTuple

from pydantic import BaseModel, Field

from codetortoise.guided.gaps import answered, lines_of, rank, told_before, with_given
from codetortoise.guided.model import KIND_TOLD, Batch, Chapter, ClReasons, GuidedRead, Kind, Point, Reason
from codetortoise.guided.parts import Run

WORDED: dict[Kind, str] = {"trigger": "Why was it made?", "noticed": "Who noticed it?", "origin": "How did it come about?",
                           "problem": "What went wrong before?"}


class Question(BaseModel):
    """What the creator of a changelist was asked."""
    cl: int
    kind: Kind | Literal[""]          # what of why it was made; "": it is about words of its message instead
    about: str = ""                   # these words, which the code contradicts
    question: str = ""                # in the words it was asked in; "": code has them (`worded`)
    points: list[str] = Field(default_factory=list)        # the keys of the points that ask it
    places: list[list[str]] = Field(default_factory=list)  # of each batch where it was asked, what `_made_of` says


def bare(words: str) -> str:
    """A quotation without what may differ between two of the same words."""
    return " ".join(words.replace("`", "").split())


def worded(kind: Kind | Literal[""], about: str, question: str = "") -> str:
    """A question for whoever reads its answer. One on a message has the author's words and nothing of what the code says. What a
    model asked gives way to code's words where it lets on that there is something to find: no look has read it for that."""
    from codetortoise.llm.instead import hints  # which rests on this module

    if about:
        return f"Is “{about}” still right?"
    return question if question and not hints(question.rstrip("? "), "", "") else WORDED[kind or "trigger"]


def asks_for(p: Point) -> Kind | Literal[""]:
    """What a point on a reason asks its creator, as `Question.kind` has it; "" too for any other point."""
    return _kind(p) if p.kind == "reason" and not p.cites else ""


def _kind(p: Point) -> Kind:
    """What of a reason a point asks for, which code words at the end of its title."""
    told = p.title.partition(": ")[2]
    return next((k for k, t in KIND_TOLD.items() if t.lower() == told.lower()), "trigger")


_UNSAID: dict[Kind, str] = {"trigger": "what triggered", "noticed": "who noticed"}      # as `gaps` has it


def unsaid(p: Point) -> str:
    """What stands under the title of a point on a missing reason: that this one thing is missing, though `what` may name others
    that its changelist's description leaves unsaid, which have points of their own."""
    kind, _, open_ = asks_for(p), *p.what.partition("ot said: ")[1:]
    if not kind or not open_ and (kind == "trigger" or "o reason given." not in p.what):
        return p.what
    said = _UNSAID.get(kind)
    if said is None or open_ and said not in open_:
        return "The description doesn't answer this."
    if f"{said} the rest of it" in open_:
        return f"The description says {said} a part of it, and not the rest."
    return f"The description doesn't say {said}{' it' * (kind == 'trigger')}."


def message(ch: Chapter, p: Point) -> tuple[str, str]:
    """The author's words that a point on a contradicted message is about, and what the code shows instead, both whole. The point
    has only the beginning of long ones."""
    asked = bare(p.ask.partition("“")[2].rpartition("”")[0])
    mine = [d for d in ch.disputes if d.cites == p.cites]
    same = [d for d in mine if bare(d.quote) == asked] or [
        d for d in mine if asked.endswith("…") and bare(d.quote).startswith(asked.rstrip("… "))]
    same.sort(key=lambda d: not bare(d.text).startswith(bare(p.what)))           # of long ones that begin alike: what it says of it
    return (same[0].quote, same[0].text) if same else (asked, p.what)


def given_to(ch: Chapter, p: Point, given: Sequence[dict]) -> dict | None:
    """What was answered to a point, word for word on the same."""
    if p.kind != "reason" or p.cl is None:
        return None
    kind, about = asks_for(p), bare(message(ch, p)[0]) if p.cites else ""
    return next((g for g in given if (g["cl"], g["kind"], bare(g["about"])) == (p.cl, kind, about)), None)


def _made_of(b: Batch, runs: Sequence[Run]) -> list[str]:
    """What a batch can be known by in another read: its changed code, and its files."""
    code = {hashlib.sha256(repr((r.path, r.side, r.rows)).encode("utf-8", "replace")).hexdigest()[:16]
            for r in runs if r.part in b.parts}
    return [*sorted(f"code:{c}" for c in code), *(f"file:{f}" for f in b.files)]


def questions(read: GuidedRead) -> list[Question]:
    """The questions that a read asks its creator, or that they have answered, each once: they are the same only when they are of
    one kind and on the very same words."""
    out: dict[tuple, Question] = {}
    chapters = {ch.batch: ch for ch in read.chapters}
    for b in read.batches:
        ch = chapters.get(b.id) or Chapter(batch=b.id)
        for p in (*ch.points, *ch.answered):
            if p.kind != "reason" or p.cl is None:
                continue
            kind, about = ("", message(ch, p)[0]) if p.cites else (_kind(p), "")
            q = out.setdefault((p.cl, kind, bare(about)), Question(
                cl=p.cl, kind=kind, about=about, question="" if about else p.ask))
            q.points += [p.key] * (p.key not in q.points)
            place = _made_of(b, read.runs)
            q.places += [place] * (place not in q.places)
    return [*out.values()]


def on_messages(given: Sequence[dict], batches: Sequence[Batch]) -> list[Reason]:
    """The answers about words of a message, as long as that still says them."""
    says = {c.cl: bare(c.author_text) for b in batches for c in b.cls}
    return [Reason(cl=g["cl"], kind="trigger", text="", quote=g["text"], source="creator", parts=[], by=g["user"], about=g["about"])
            for g in given if g["about"] and bare(g["about"]) in says.get(g["cl"], "")]


def settle(batches: Sequence[Batch], chapters: Sequence[Chapter], runs: Sequence[Run], given: Sequence[dict]) -> None:
    """Once the chapters are written, takes out the points on messages that are answered, and leaves each answer in the chapters
    where its question is asked, or else was, or would be."""
    at, settled = _homes(batches, chapters, runs, given)
    for n, ch in enumerate(chapters):
        mine = [p for (cl, _), words in settled.items() for p in _about(ch, cl, words)]
        ch.points = [p for p in ch.points if not any(p is q for q in mine)]
        ch.answered += mine
        ch.why = [r for r in ch.why if r.source != "creator" or n in at.get((r.cl, "" if r.about else r.kind, r.about), ())]


def _homes(batches: Sequence[Batch], chapters: Sequence[Chapter], runs: Sequence[Run],
           given: Sequence[dict]) -> tuple[dict[tuple, set[int]], dict[tuple[int, str], str]]:
    """The batches where each answer stands, by its changelist, kind and `about`; and from `_answered`, what each on a message
    settles."""
    lines, stands = lines_of(runs), {}
    said = {(r.cl, r.about) for r in on_messages(given, batches)}
    given = [g for g in given if not g["about"] or (g["cl"], g["about"]) in said]
    answered = _answered(chapters, [g for g in given if g["about"]])
    for g in given:
        its = [n for n, b in enumerate(batches) if g["cl"] in [c.cl for c in b.cls]]
        if not its:
            continue
        at = {n for n in its if (words := answered.get((g["cl"], g["about"]))) and _about(chapters[n], g["cl"], words)}
        again = bool(at)
        for place in g["places"]:
            made = {n: {*_made_of(batches[n], runs)} & {*place} for n in its}
            score = {n: (sum(x.startswith("code:") for x in m), len(m)) for n, m in made.items()}
            best = max(its, key=lambda n: score[n])        # of equals the first
            at |= {best} if score[best][0 if again else 1] else set()            # a file in common is little to go by
        stands[g["cl"], g["kind"], g["about"]] = at or {min(its, key=lambda n: rank(batches[n], chapters[n], g["cl"], lines, n))}
    return stands, answered


class _Part(NamedTuple):
    id: str
    cls: list[int]


def with_answers(read: GuidedRead, given: Sequence[dict]) -> tuple[GuidedRead, dict[str, dict]]:
    """The read as it is to be shown now, and what was answered to each point, by the point's key: what its creators have answered
    since it was made stands in its batches, and what they took back is gone. Its points are all that it asks or has asked, so
    that an answer can be changed. The texts are those of the read. A copy; what is stored stays as it is."""
    by = {ch.batch: ch for ch in reversed(read.chapters)}
    mine = [ch.model_copy(update={"points": [*ch.points, *ch.answered], "answered": []})
            for ch in (by.get(b.id) or Chapter(batch=b.id, source="none") for b in read.batches)]
    for b, ch in zip(read.batches, mine, strict=True):
        ch.knew = answered(b, read.reasons) if ch.knew is None else ch.knew
        ch.rests = told_before(read, b, ch)
    at, settled = _homes(read.batches, mine, read.runs, given)
    on = {(r.cl, r.about): r for r in on_messages(given, read.batches)}

    def reason(g: dict) -> Reason:
        return on[g["cl"], g["about"]] if g["about"] else Reason(
            cl=g["cl"], kind=g["kind"], text="", quote=g["text"], source="creator", parts=[], by=g["user"])
    answers = {}
    for n, ch in enumerate(mine):
        answers |= {p.key: g for p in ch.points if (g := given_to(ch, p, given)) is not None}
        for g in given:
            if g["about"] and (words := settled.get((g["cl"], g["about"]))):
                answers |= {p.key: g for p in _about(ch, g["cl"], words)}
        why = [reason(g) for g in given if n in at.get((g["cl"], g["kind"], g["about"]), ())]
        ch.why = [*why, *(r for r in ch.why if r.source != "creator")]
    parts: dict[str, list[int]] = {}
    for r in read.runs:
        if r.cl is not None and r.cl not in parts.setdefault(r.part, []):
            parts[r.part].append(r.cl)
    found, known = described(read), {ch.batch for ch in mine}
    return read.model_copy(update={
        "chapters": [*mine, *(ch for ch in read.chapters if ch.batch not in known)],
        "reasons": with_given(found, [_Part(i, cls) for i, cls in parts.items()], given)}), answers


def described(read: GuidedRead) -> list[ClReasons]:
    """What was found on the changelists, without their creators' answers."""
    return read.found or [c.model_copy(update={"reasons": [r for r in c.reasons if r.source != "creator"]}) for c in read.reasons]


def _on_message(ch: Chapter) -> list[Point]:
    return [p for p in ch.points if p.kind == "reason" and p.cites and p.cl is not None]


def _answered(chapters: Sequence[Chapter], given: Sequence[dict]) -> dict[tuple[int, str], str]:
    """Which question about a message each of these answers is for: its changelist and `about` -> the words asked about now. These
    are the same, or, since a model may quote more or less of a message the next time, the only ones that hold them or are held by
    them. An answer that would fit several questions is for none, and so is one whose question another answers word for word."""
    asked = {(p.cl, bare(message(ch, p)[0])) for ch in chapters for p in _on_message(ch)}
    exact = {(g["cl"], bare(g["about"])) for g in given} & asked
    out = {}
    for g in given:
        cl, words = g["cl"], bare(g["about"])
        near = [w for c, w in asked if c == cl and (w in words or words in w)]
        if (cl, words) in exact:
            out[cl, g["about"]] = words
        elif len(near) == 1 and (cl, near[0]) not in exact:
            out[cl, g["about"]] = near[0]
    return out


def _about(ch: Chapter, cl: int, words: str) -> list[Point]:
    """The points of a chapter that ask about these words of a message."""
    return [p for p in _on_message(ch) if p.cl == cl and bare(message(ch, p)[0]) == words]
