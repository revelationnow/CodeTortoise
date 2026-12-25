"""What the descriptions of a batch's changelists leave unsaid about why it exists (spec 2026-12-24-guided-read §5.6)."""
from __future__ import annotations

from dataclasses import dataclass

from codetortoise.guided.model import Ask, Batch, ClReasons

_UNSAID = {"trigger": "what triggered it", "noticed": "who noticed"}


@dataclass
class Gap:
    """What one changelist leaves open, in a sentence, and what its creator would be asked. "": only the questions."""
    text: str
    questions: list[Ask]


def gaps(b: Batch, reasons: list[ClReasons]) -> list[Gap]:
    """A row for each changelist of the batch that leaves something open about its parts there. A row names its changelist when
    the batch has several. "No reason given." is said once, for all of them, and only when each was looked at."""
    found = {c.cl: c for c in reasons}
    mine = [found[c.cl] for c in b.cls if c.cl in found]
    told = {c.cl: {r.kind for r in c.reasons if r.source == "description" and set(r.parts) & set(b.parts)} for c in mine}
    if not any(kinds - {"noticed"} for kinds in told.values()):
        if not mine or len(mine) < len(b.cls):
            return []
        if all(c.plain or not (c.given() or c.unsure or c.told_by_owner) for c in mine):
            return [Gap("No reason given.", [q for c in mine for q in c.questions])]
    rows = [_gap(c, told[c.cl], len(b.cls) > 1) for c in mine if not c.plain]
    return [g for g in rows if g.text or g.questions]


def _gap(c: ClReasons, kinds: set[str], named: bool) -> Gap:
    missing = [told for kind, told in _UNSAID.items() if kind not in kinds]
    if kinds - {"noticed"}:
        sure = missing and not c.unsure and not c.told_by_owner
        text = f"{f'CL {c.cl}, not said' if named else 'Not said'}: {', or '.join(missing)}." if sure else ""
    elif c.given():
        text = f"CL {c.cl}'s description gives a reason only for other parts of it."
    elif c.unsure:
        whose = f"CL {c.cl}'s" if named else "The"
        text = f"{whose} description may give a reason, but it couldn't be confirmed."
    else:
        text = "" if c.told_by_owner else f"CL {c.cl}: no reason given."
    return Gap(text, c.questions if missing else [])
