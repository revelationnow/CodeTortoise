"""What the descriptions of a batch's changelists leave unsaid about why it exists (spec 2026-12-24-guided-read §5.6)."""
from __future__ import annotations

from dataclasses import dataclass, field

from codetortoise.guided.model import Ask, Batch, ClReasons


@dataclass
class Gap:
    """What one changelist leaves open, in a sentence, and what its creator would be asked. "": only the questions."""
    text: str
    questions: list[Ask]
    cls: list[int]                    # whose creator each of the questions is for
    cl: int | None = field(default=None, compare=False)    # whose description it is about; None: that of several


def gaps(b: Batch, reasons: list[ClReasons]) -> list[Gap]:
    """A row for each changelist of the batch that leaves something open about its parts there. A row names its changelist when
    the batch has several. "No reason given." is said once, for all of them, and only when that is true of each. One that
    nobody looked at has no row."""
    found = {c.cl: c for c in reasons}
    mine = [found[c.cl] for c in b.cls if c.cl in found]
    if len(mine) == len(b.cls) > 0 and not any(c.given() or c.unsure or c.told_by_owner for c in mine):
        return [Gap("No reason given.", [q for c in mine for q in c.questions], [c.cl for c in mine for _ in c.questions],
                    mine[0].cl if len(mine) == 1 else None)]
    rows = [Gap(_unsaid(c, set(b.parts), len(b.cls) > 1), c.questions, [c.cl] * len(c.questions), c.cl)
            for c in mine if not c.plain]
    return [g for g in rows if g.text or g.questions]


def _unsaid(c: ClReasons, parts: set[str], named: bool) -> str:
    """What its description doesn't say about those of its parts, in a sentence; "" when that is nothing, or can't be told."""
    mine = [r for r in c.reasons if r.source == "description" and parts & set(r.parts)]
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
