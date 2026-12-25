"""One batch explained by one strong-model call (spec 2026-12-24-guided-read §5.3, §7): it picks from numbered facts, and
each part of its answer is checked. The parts with problems are asked for once more, with the reasons; then a wrong
sentence is cut, or a wrong part dropped alone, and a slip of style is kept.

The facts are gathered in `guided/facts.py`, the prompt is made in `chapter_prompt.py`, the answer is checked in
`chapter_answer.py`. What other steps need of them can be imported from here."""
from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from pydantic import BaseModel

from codetortoise.guided.facts import ChapterFacts, chapter_checks, gather
from codetortoise.guided.model import Chapter
from codetortoise.llm.batches import ANSWER_CHARS, LIMIT, PROBLEM_CHARS
from codetortoise.llm.chapter_answer import Answer, Checker, Piece, Problem, assemble, check_answer, cut
from codetortoise.llm.chapter_prompt import SYSTEM, Asked, flat, prompt
from codetortoise.llm.chapter_words import sentences
from codetortoise.llm.ledger import Refused
from codetortoise.llm.replies import Asker, Call
from codetortoise.llm.tiers import done_text, failure_text, tried_note

__all__ = ["Answer", "ChapterFacts", "Problem", "chapter_checks", "check_answer", "gather", "plain_chapter", "prompt",
           "write_chapter"]

PURPOSE = "read_chapter"              # in the ledger


def plain_chapter(facts: ChapterFacts) -> Chapter:
    """The chapter of a batch no model explained: its code, places and open checks."""
    return assemble([], facts, Asked("", [], set(), ""))


def write_chapter(asker: Asker, facts: ChapterFacts, limit: int = LIMIT) -> tuple[Chapter, list[str]]:
    """The batch's chapter, and notes on what went wrong. An answer with problems is asked for once more, of the model
    that gave it; if that fails, the first answer's valid parts stand. Raises as `Asker.ask` does."""
    call = Call(PURPOSE, facts.batch.id, f"chapter {facts.batch.id}", "explained the batch", SYSTEM, Answer)
    pieces, asked, notes = ask_twice(asker, call, lambda most: prompt(facts, most),
                                     lambda asked: Checker(facts, asked), limit)
    chapter = assemble(pieces, facts, asked)
    return chapter, notes + left_out(call, chapter.dropped)


def left_out(call: Call, dropped: list[str]) -> list[str]:
    """The note on an answer's parts that were dropped."""
    return [f"{call.name}: left out of the answer: " + "; ".join(flat(d, PROBLEM_CHARS) for d in dropped)] if dropped else []


class Reader[A](Protocol):
    """Checks an answer to one prompt."""
    def pieces(self, out: A) -> list[Piece]: ...

    def check(self, p: Piece) -> None: ...


def ask_twice[A: BaseModel](asker: Asker, call: Call[A], make: Callable[[int], Asked], reader: Callable[[Asked], Reader[A]],
                            limit: int) -> tuple[list[Piece], Asked, list[str]]:
    """The parts of an answer, each checked; the first prompt; and notes. An answer with problems is asked for once more, of
    the model that gave it, within `limit` too. `make`: the prompt in at most so many characters. Raises as `Asker.ask`
    does. A kept reply goes through the same checks, and is used only if it, or its kept second one, has something right. A
    text that is still wrong after both loses only its wrong sentences, when the rest can stand (R43)."""
    asked = make(limit)
    mine = reader(asked)

    def more(answer: A, pieces: list[Piece]) -> tuple[Asked, str]:
        extra = _again(answer, pieces, limit)
        again = asked if len(asked.text) + len(extra) <= limit else make(limit - len(extra))
        return again, again.text + extra

    def right(pieces: list[Piece], reader: Reader[A]) -> bool:
        return any(p.rank < 3 or cut(p, reader.check) for p in pieces)

    def led(pieces: list[Piece], answer: A) -> bool:
        again, text = more(answer, pieces)
        second = asker.kept(call, text)
        return second is not None and right((its := reader(again)).pieces(second), its)
    tried = asker.ask(call, asked.text, lambda answer: right(p := mine.pieces(answer), mine) or led(p, answer))
    client, answer = tried.value
    notes = [] if tried.tier == "strong" else [tried_note(call.name, tried.failures, done_text(tried, call.did))]
    pieces = mine.pieces(answer)
    if any(p.problems for p in pieces):
        again, text = more(answer, pieces)
        its, new = reader(again), []
        try:                                               # a kept one is asked for again only if neither gives anything right
            second = asker.again(client, call, text, lambda a: right(pieces, mine) or right(its.pieces(a), its))
            new = its.pieces(second)
            pieces = _mend(pieces, new)
        except Refused:
            notes.append(f"{call.name}: {asker.stopped}; the first answer's valid parts stand")
        except Exception as e:  # what is right in the first answer is kept
            notes.append(f"{call.name}: asked again: {failure_text(e)}; the first answer's valid parts stand")
        pieces = _without_wrong(pieces, mine, new, its)
    return pieces, asked, notes


def _without_wrong(pieces: list[Piece], first: Reader, new: list[Piece], second: Reader) -> list[Piece]:
    """The parts, each that can't be kept replaced by what is left of it, or of the retry's wording of it, without the wrong
    sentences: whichever says more, the retry's when both say as much."""
    out, seen = [], {p.same for p in pieces if p.rank < 3}
    for p in pieces:
        if p.rank == 3:
            left = [cut(q, second.check) for q in new if p.said is not None and q.answers(p)] + [cut(p, first.check)]
            left = [q for q in left if q is not None and q.same not in seen]
            if left:
                best = max(left, key=lambda q: len(sentences(q.said.text)))
                best.cut = p.name + best.cut[len(best.name):]
                best.name, p = p.name, best
                seen.add(p.same)
        out.append(p)
    return out


def _again(answer: BaseModel, pieces: list[Piece], limit: int) -> str:
    """What the retry adds to the prompt: the answer and what is wrong with it, each within an eighth of `limit`."""
    rows, room = [], limit // 8
    for p in pieces:
        if p.problems:
            rows.append(f"- {p.name}: " + flat("; ".join(q.reason for q in p.problems), PROBLEM_CHARS))
            room -= len(rows[-1]) + 1
            if room < 0:
                rows[-1] = "- and more"
                break
    return "\n".join(["", "", "Your previous answer was:", flat(answer.model_dump_json(), min(ANSWER_CHARS, limit // 8)),
                      "", "These entries of it have problems:", *rows,
                      "Reply again with the same JSON object, holding only those entries, put right. The others are kept "
                      "as they are. Leave out an entry that nothing above supports."])


def _mend(first: list[Piece], second: list[Piece]) -> list[Piece]:
    """The first answer with each part that had problems replaced by the second's, when that one is better. A part of the
    second that repeats one already right is passed over: only what was asked for again may change. A true part with a mere
    slip gives way only to another wording of itself."""
    right = {p.same for p in first if not p.problems}
    pool = [p for p in second if p.said is not None and p.same not in right]
    better: dict[int, Piece] = {}
    todo = [p for p in first if p.problems]
    for again in (True, False):                             # the same part again first, then one put in a wrong one's place
        for p in todo:
            if id(p) in better or not again and p.rank < 3:
                continue
            new = next((q for q in pool if (q.answers(p) if again else q.slot == p.slot)), None)
            if new is not None:
                pool.remove(new)
                better[id(p)] = new
    out, seen = [], {p.same for p in first if p.rank < 3}
    for p in first:
        new = better.get(id(p))
        if new is not None and new.rank < p.rank and (new.same == p.same or new.same not in seen):
            seen.add(new.same)
            new.name = p.name
            p = new
        out.append(p)
    return out
