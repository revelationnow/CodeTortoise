"""One batch explained by one strong-model call (spec 2026-12-24-guided-read §5.3, §7): it picks from numbered facts, and
each part of its answer is checked. The parts with problems are asked for once more, with the reasons; then a wrong part is
dropped alone, and a slip of style is kept.

The facts are gathered in `guided/facts.py`, the prompt is made in `chapter_prompt.py`, the answer is checked in
`chapter_answer.py`. What other steps need of them can be imported from here."""
from __future__ import annotations

from codetortoise.guided.facts import ChapterFacts, chapter_checks, gather
from codetortoise.guided.model import Chapter
from codetortoise.llm.batches import ANSWER_CHARS, LIMIT, PROBLEM_CHARS
from codetortoise.llm.chapter_answer import Answer, Piece, Problem, assemble, check_answer, read
from codetortoise.llm.chapter_prompt import SYSTEM, Asked, flat, prompt
from codetortoise.llm.client import LlmClient
from codetortoise.llm.ledger import Ledger, Refused
from codetortoise.llm.tiers import TiersFailed, done_text, failure_text, tried_note, try_tiers

__all__ = ["Answer", "ChapterFacts", "Problem", "chapter_checks", "check_answer", "gather", "plain_chapter", "prompt",
           "write_chapter"]

PURPOSE = "read_chapter"              # in the ledger


def plain_chapter(facts: ChapterFacts) -> Chapter:
    """The chapter of a batch no model explained: its code, places and open checks."""
    return assemble([], facts, Asked("", [], set(), ""))


def write_chapter(llm: LlmClient | None, ledger: Ledger | None, rid: int | None, facts: ChapterFacts, limit: int = LIMIT,
                  weak: LlmClient | None = None) -> tuple[Chapter, list[str]]:
    """The batch's chapter, and notes on what went wrong. An answer with problems is asked for once more, of the model
    that gave it; if that fails, the first answer's valid parts stand. Raises TiersFailed when no model answers and
    Refused when the budget allows no call. `llm` None: `weak` does it."""
    strong, fallback = (llm, weak) if llm is not None else (weak, None)
    if strong is None:
        raise TiersFailed([], False)
    name = f"chapter {facts.batch.id}"
    asked = prompt(facts, limit)
    tried = try_tiers(ledger, rid, PURPOSE, facts.batch.id, lambda c: (c, c.complete_json(SYSTEM, asked.text, Answer)),
                      strong, fallback)
    client, answer = tried.value                            # the client as that try used it, its raised limit kept
    notes = [] if tried.tier == "strong" else [tried_note(name, tried.failures, done_text(tried, "explained the batch"))]
    pieces = read(answer, facts, asked)
    if any(p.problems for p in pieces):
        extra = _again(answer, pieces, limit)
        again = asked if len(asked.text) + len(extra) <= limit else prompt(facts, limit - len(extra))

        def ask(c: LlmClient) -> Answer:
            return c.complete_json(SYSTEM, again.text + extra, Answer)
        try:
            second = ledger.call(client, rid, None, PURPOSE, f"{facts.batch.id} (again)", ask) if ledger is not None \
                else ask(client)
            pieces = _mend(pieces, read(second, facts, again))
        except Refused as e:
            notes.append(f"{name}: AI budget: {e.reason}; the first answer's valid parts stand")
        except Exception as e:  # what is right in the first answer is kept
            notes.append(f"{name}: asked again: {failure_text(e)}; the first answer's valid parts stand")
    chapter = assemble(pieces, facts, asked)
    if chapter.dropped:
        notes.append(f"{name}: left out of the answer: " + "; ".join(flat(d, PROBLEM_CHARS) for d in chapter.dropped))
    return chapter, notes


def _again(answer: Answer, pieces: list[Piece], limit: int) -> str:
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
                      "as they are. Leave out an entry that the facts can't support."])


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
