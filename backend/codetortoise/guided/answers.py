"""What a creator answers to the questions of a guided read, and where it stands (spec 2026-12-27-issue-then-solution §5; rulings
R25 to R27). A changelist has two kinds of questions: why it was made, however that is asked, and whether words of its message,
which the code contradicts, are still right. Each answer is kept with its question (`Store.reasons_given`) and
stands word for word in the issue of each batch where that was asked.

The batches are grouped anew for every read, so an answer also keeps what those were made of."""
from __future__ import annotations

import hashlib
from collections.abc import Sequence

from pydantic import BaseModel, Field

from codetortoise.guided.gaps import lines_of, rank
from codetortoise.guided.model import Batch, Chapter, GuidedRead, Point, Reason
from codetortoise.guided.parts import Run


class Question(BaseModel):
    """What the creator of a changelist was asked."""
    cl: int
    about: str = ""                   # the words of its message that the code contradicts; "": why it was made
    points: list[str] = Field(default_factory=list)        # the keys of the points that ask it
    places: list[list[str]] = Field(default_factory=list)  # of each batch where it was asked, what `_made_of` says


def _bare(words: str) -> str:
    return " ".join(words.replace("`", "").split())


def same_words(a: str, b: str) -> bool:
    """Whether two quotations are of the same words: a model may quote more or less of a message the next time."""
    a, b = _bare(a), _bare(b)
    return a == b if not a or not b else a in b or b in a


def _message(ch: Chapter, p: Point) -> str:
    """The author's words that a point on a contradicted message is about. It quotes only the beginning of long ones."""
    asked = _bare(p.ask.partition("“")[2].rpartition("”")[0]).rstrip("… ")
    return next((d.quote for d in ch.disputes if d.cites == p.cites and _bare(d.quote).startswith(asked)), asked)


def _made_of(b: Batch, runs: Sequence[Run]) -> list[str]:
    """What a batch can be known by in another read: its changed code, and its files."""
    code = {hashlib.sha256(repr((r.path, r.side, r.rows)).encode("utf-8", "replace")).hexdigest()[:16]
            for r in runs if r.part in b.parts}
    return [*sorted(f"code:{c}" for c in code), *(f"file:{f}" for f in b.files)]


def questions(read: GuidedRead) -> list[Question]:
    """The questions that a read asks its creator, each once."""
    out: list[Question] = []
    chapters = {ch.batch: ch for ch in read.chapters}
    for b in read.batches:
        for p in (ch := chapters.get(b.id) or Chapter(batch=b.id)).points:
            if p.kind != "reason" or p.cl is None:
                continue
            about = _message(ch, p) if p.cites else ""
            q = next((q for q in out if q.cl == p.cl and same_words(q.about, about)), None)
            if q is None:
                out.append(q := Question(cl=p.cl, about=about))
            q.points += [p.key] * (p.key not in q.points)
            place = _made_of(b, read.runs)
            q.places += [place] * (place not in q.places)
    return out


def on_messages(given: Sequence[dict], batches: Sequence[Batch]) -> list[Reason]:
    """The answers about words of a message, as long as that still says them."""
    says = {c.cl: _bare(c.author_text) for b in batches for c in b.cls}
    return [Reason(cl=g["cl"], kind="trigger", text="", quote=g["text"], source="creator", parts=[], by=g["user"], about=g["about"])
            for g in given if g["about"] and _bare(g["about"]) in says.get(g["cl"], "")]


def settle(batches: Sequence[Batch], chapters: Sequence[Chapter], runs: Sequence[Run], given: Sequence[dict]) -> None:
    """Once the chapters are written, takes out the points on messages that are answered, and leaves each answer in the chapters
    where its question is asked, or else was, or would be."""
    lines, stands = lines_of(runs), {}
    messages = on_messages(given, batches)
    for g in given:
        its = [n for n, b in enumerate(batches) if g["cl"] in [c.cl for c in b.cls]]
        if not its or g["about"] and not any((r.cl, r.about) == (g["cl"], g["about"]) for r in messages):
            continue
        at = {n for n in its if g["about"] and _settle(chapters[n], g)}
        again = bool(at)
        for place in g["places"]:
            made = {n: {*_made_of(batches[n], runs)} & {*place} for n in its}
            score = {n: (sum(x.startswith("code:") for x in m), len(m)) for n, m in made.items()}
            best = max(its, key=lambda n: score[n])        # of equals the first
            at |= {best} if score[best][0 if again else 1] else set()            # a file in common is little to go by
        stands[g["cl"], g["about"]] = at or {min(its, key=lambda n: rank(batches[n], chapters[n], g["cl"], lines, n))}
    for n, ch in enumerate(chapters):
        ch.why = [r for r in ch.why if r.source != "creator" or n in stands.get((r.cl, r.about), ())]


def _settle(ch: Chapter, g: dict) -> bool:
    """Takes an answered question about a message out of a chapter. Whether it was there."""
    left = [p for p in ch.points if not (p.kind == "reason" and p.cites and p.cl == g["cl"]
                                         and same_words(_message(ch, p), g["about"]))]
    there, ch.points = len(left) < len(ch.points), left
    return there
