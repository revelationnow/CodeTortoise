"""What the descriptions of a batch's changelists leave unsaid about why it exists (spec 2026-12-24-guided-read §5.6)."""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from codetortoise.guided.model import ASKED, Ask, Batch, Chapter, ClReasons, GuidedRead, Point, Reason, point_key
from codetortoise.guided.parts import Run


@dataclass
class Gap:
    """What one changelist leaves open, in a sentence, and what its creator would be asked. "": only the questions."""
    text: str
    questions: list[Ask]
    cls: list[int]                    # whose creator each of the questions is for
    cl: int | None = field(default=None, compare=False)    # whose description it is about; None: that of several
    plain: bool = field(default=False, compare=False)      # the changes explain themselves: nobody has to be asked
    of: list[int] = field(default_factory=list, compare=False)       # the changelists that it is about and don't explain themselves


class _Part(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def cls(self) -> list[int]: ...


def with_given(found: list[ClReasons], parts: Sequence[_Part], given: Sequence[dict]) -> list[ClReasons]:
    """What was found on each changelist, with what its creator says of why it was made (`Store.reasons_given`): word for word, of
    all its parts, and before anything else. What they answered isn't asked again, and the rest still is. What was answered about
    its message isn't among it. A new list; `found` stays as it is."""
    out = {c.cl: c for c in found}
    for g in given:
        cl = g["cl"]
        if not g["about"] and (mine := [p.id for p in parts if cl in p.cls]):
            said = Reason(cl=cl, kind=g["kind"], text="", quote=g["text"], source="creator", parts=mine, by=g["user"])
            c = out.get(cl) or ClReasons(cl=cl, parts=mine)
            out[cl] = c.model_copy(update={"reasons": [said, *c.reasons],
                                           "questions": [q for q in c.questions if q.about != said.kind],
                                           "unsure": c.unsure and said.kind != "trigger"})
    return [out[cl] for cl in sorted(out)]


def gaps(b: Batch, reasons: list[ClReasons]) -> list[Gap]:
    """A row for each changelist of the batch that leaves something open about its parts there. A row names its changelist when
    the batch has several. "No reason given." is said once, for all of them, and only when that is true of each. One that
    nobody looked at has no row."""
    found = {c.cl: c for c in reasons}
    mine = [found[c.cl] for c in b.cls if c.cl in found]
    if nobody_says(b, reasons) and not any(c.given() for c in mine):
        return [Gap("No reason given.", [q for c in mine for q in c.questions], [c.cl for c in mine for _ in c.questions],
                    mine[0].cl if len(mine) == 1 else None, all(c.plain for c in mine), [c.cl for c in mine if not c.plain])]
    rows = [Gap(_unsaid(c, set(b.parts), len(b.cls) > 1), c.questions, [c.cl] * len(c.questions), c.cl, of=[c.cl])
            for c in mine if not c.plain]
    return [g for g in rows if g.text or g.questions]


def lines_of(runs: Sequence[Run]) -> Counter[tuple[int | None, str]]:
    """How many lines of each part a changelist changes."""
    lines: Counter[tuple[int | None, str]] = Counter()
    for r in runs:
        lines[(r.cl, r.part)] += r.last - r.first + 1
    return lines


def rank(b: Batch, ch: Chapter, cl: int | None, lines: Counter[tuple[int | None, str]], n: int) -> tuple[bool, int, int]:
    """How fit the `n`th batch is for a question on a changelist's reason; the least is the fittest."""
    return ch.kind == "cleanup", -sum(lines[(cl, i)] for i in b.parts), n


def ask_once(batches: Sequence[Batch], chapters: Sequence[Chapter], runs: Sequence[Run],
             slot: Literal["points", "answered"] = "points") -> None:
    """Leaves each question on a changelist's reason in one chapter alone, of those that ask it: the one whose texts tell of
    what it asks, where that is plain (`_CLEARLY`), else where most of the changelist's changed lines are, of equals the first in
    reading order. A clean-up asks only when no other batch would. What `gaps` says of a batch stays with each. `slot`: which of
    the chapters' questions."""
    lines, tells = lines_of(runs), [_words(" ".join(t for s in (ch.issue, ch.solution) if s for t in (s.title, s.what, s.hit)))
                                    for ch in chapters]

    def asks(p: Point) -> bool:
        return p.kind == "reason" and not p.cites and p.cl is not None         # one with cites is about a contradicted message
    who: dict[tuple[int | None, str], list[tuple[bool, int, int]]] = {}
    for n, (b, ch) in enumerate(zip(batches, chapters, strict=True)):
        for p in filter(asks, getattr(ch, slot)):
            who.setdefault((p.cl, p.ask), []).append(rank(b, ch, p.cl, lines, n))
    best = {}
    for (cl, ask), some in who.items():
        first, word = min(some), _words(ask) if ask != ASKED else set()
        told = {r: len(word & tells[r[2]]) for r in some if r[0] == first[0]}
        most = min(told, key=lambda r: (-told[r], r))
        best[(cl, ask)] = most if told[most] >= told[first] + _CLEARLY else first
    for n, ch in enumerate(chapters):
        setattr(ch, slot, [p for p in getattr(ch, slot) if not asks(p) or best[(p.cl, p.ask)][2] == n])
        for p in getattr(ch, slot):
            p.key = point_key(ch, p)                       # one that lost its like is known as if alone


_CLEARLY = 2                          # words of a question that one batch's texts have more of than the other's


def _words(text: str) -> set[str]:
    """The words of a text that tell what it is about: names of the code, and any other of five letters or more."""
    return {w.lower() for w in re.findall(r"\w+", text) if len(w) > 4 or "_" in w}


def nobody_says(b: Batch, reasons: Sequence[ClReasons]) -> bool:
    """Whether a batch without a reason has none that anybody gave: each of its changelists was looked at, and nothing in its
    description, or in the text of the review's owner, may be one, nor did its creator give one, which may stand elsewhere."""
    found = {c.cl: c for c in reasons}
    return bool(b.cls) and all(c.cl in found and not found[c.cl].unsure and not found[c.cl].told_by_owner
                               and all(r.source != "creator" or r.kind == "noticed" for r in found[c.cl].reasons) for c in b.cls)


def answered(b: Batch, reasons: Sequence[ClReasons]) -> bool:
    """Whether a creator said why one of the batch's changelists was made."""
    cls = {c.cl for c in b.cls}
    return any(r.source == "creator" and r.kind != "noticed" for c in reasons if c.cl in cls for r in c.reasons)


def _knew(ch: Chapter) -> bool | None:
    """Whether the issue that stands may rest on a creator's answer; None: not known."""
    return ch.knew if _as_made(ch) else ch.knew_again


def _as_made(ch: Chapter) -> bool:
    """Whether its issue is the one that it was made with."""
    return ch.first is None or ch.first.issue == ch.issue


def told_with(reasons: Iterable[Reason]) -> list[str]:
    """What a text that is written with these reasons may rest on, by which that is found again: each answer of a creator, by its
    question and its words."""
    return sorted({_answer(r.cl, r.kind, r.about, r.quote) for r in reasons if r.source == "creator"})


def _answer(cl: int, kind: str, about: str, text: str) -> str:
    question = cl, "" if about else kind, " ".join(about.replace("`", "").split())
    return "-".join(hashlib.sha256(repr(x).encode("utf-8", "replace")).hexdigest()[:16] for x in (question, text.strip()))


def still_told(now: Iterable[str], before: Iterable[str]) -> list[str]:
    """Those of `now` (`told_with`) whose question had an answer `before` too, be it in other words: a text that says the same
    after an answer was corrected rests on it as it is now."""
    asked = {x.split("-")[0] for x in before}
    return [x for x in now if x.split("-")[0] in asked]


def told_before(read: GuidedRead, b: Batch, ch: Chapter) -> list[str] | None:
    """The same of a stored chapter's issue. One from before this was kept was written with what the read has, unless it is older
    than that: None then."""
    if ch.rests is not None:
        return ch.rests
    if ch.knew is None or b.id in read.lacks:
        return None
    cls = {c.cl for c in b.cls}
    return told_with([*(r for c in read.reasons if c.cl in cls for r in c.reasons), *ch.why]) if ch.knew else []


def on_taken_back(b: Batch, ch: Chapter, reasons: Sequence[ClReasons], given: Sequence[dict]) -> bool:
    """Whether a batch's issue was written with a creator's answer that isn't given any more, whatever else is. `reasons`: as they
    are now; `given`: all the answers that there are (`Store.reasons_given`)."""
    if ch.issue is None:
        return False
    if (told := ch.rests if _as_made(ch) else ch.rests_again) is None:
        return bool(_knew(ch)) and not answered(b, reasons)
    return bool({*told} - {*_all(given)})


def _all(given: Sequence[dict]) -> list[str]:
    """All the answers that there are, as `told_with` names them."""
    return sorted({_answer(g["cl"], g["kind"], g["about"], g["text"]) for g in given})


def rests_by_hand(ch: Chapter, given: Sequence[dict]) -> list[str]:
    """The answers that an issue may rest on once its creator has corrected it by hand: those that the text before did, as they are
    now, and none that is taken back. `ch`, as `with_answers` makes it."""
    if (told := ch.rests if _as_made(ch) else ch.rests_again) is None:                     # it is from before this was kept
        told = told_with(ch.why) if _knew(ch) else []
    return still_told(_all(given), told)


def read_from_code(b: Batch, ch: Chapter, reasons: Sequence[ClReasons], found: Sequence[ClReasons]) -> bool:
    """Whether a batch's issue was read from the code, for nobody gives a reason for it. An answer that stands with another batch
    may be what its text rests on, unless that was written without it. `found`: what the descriptions say alone."""
    knew = _knew(ch)
    if knew or knew is None and answered(b, reasons):
        return False
    return nobody_says(b, found)


def _unsaid(c: ClReasons, parts: set[str], named: bool) -> str:
    """What its description doesn't say about those of its parts, in a sentence; "" when that is nothing, or can't be told, or
    when its creator was asked what triggered it and has answered."""
    if any((r.source, r.kind) == ("creator", "trigger") for r in c.reasons):
        return ""
    mine = [r for r in c.reasons if r.source != "code" and parts & set(r.parts)]
    if not any(r.kind != "noticed" for r in mine):
        if c.unsure:                                       # what couldn't be confirmed may be about these parts
            whose = f"CL {c.cl}'s" if named else "The"
            return f"{whose} description may give a reason, but it couldn't be confirmed."
        if c.given():
            return f"CL {c.cl}'s description gives a reason only for other changes in it."
        return "" if c.told_by_owner else f"CL {c.cl}: no reason given."
    if c.unsure or c.told_by_owner:
        return ""
    own = parts & set(c.parts)

    def told(kind: str) -> set[str]:
        return {i for r in mine if r.kind == kind for i in r.parts}
    missing = []
    if not own <= told("trigger") or not told("trigger"):
        missing.append("what triggered the rest of it" if own & told("trigger") else "what triggered it")
    if not any(r.names_who for r in mine) and (not own <= told("noticed") or not told("noticed")):
        missing.append("who noticed the rest of it" if own & told("noticed") else "who noticed")
    return f"{f'CL {c.cl}, not said' if named else 'Not said'}: {', or '.join(missing)}." if missing else ""
