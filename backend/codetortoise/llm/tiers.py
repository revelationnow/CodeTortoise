"""Tries for one piece of strong-model work (spec 2026-10-08-llm-robustness §5): the strong model, the strong model in
a fresh conversation at double its limit, then the weak model at four times, each its own ledger call. The stage
decides its own last resort when every try fails."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from codetortoise.llm.client import LlmClient, LlmError, LlmInvalid, LlmTruncated, LlmUnreachable, in_plain_words
from codetortoise.llm.ledger import Ledger, Refused

Tier = Literal["strong", "fresh", "weak"]


@dataclass
class Tried[T]:
    value: T
    tier: Tier
    model: str
    failures: list[str] = field(default_factory=list)   # the tries before it, worded for a note
    strong_unreachable: bool = False


class TiersFailed(Exception):
    """`failures`: why each try failed, some in a service's own words. `plain`: the same for everybody (`client.in_plain_words`), of
    the first that has such words; "": none has."""

    def __init__(self, failures: list[str], strong_unreachable: bool, plain: str = ""):
        super().__init__("; ".join(failures) or "no model to try")
        self.failures, self.strong_unreachable, self.plain = failures, strong_unreachable, plain


TOLD = 300                            # characters of a provider's message: what is wrong, and what to do about it


def failure_text(e: Exception) -> str:
    """Why a call failed, on one line."""
    if isinstance(e, LlmUnreachable):
        return "unreachable"
    if isinstance(e, LlmTruncated):
        return str(e)
    s = " ".join(str(e).split())
    if s.startswith("LLM returned invalid JSON twice"):
        return "invalid JSON twice"
    if isinstance(e, LlmInvalid):
        return "invalid JSON"
    if s.startswith("LLM HTTP "):
        return s[4:4 + TOLD]
    return f"{type(e).__name__}: {s}"[:TOLD if isinstance(e, LlmError) else 120]


def tried_note(prefix: str, failures: list[str], outcome: str) -> str:
    return f"{prefix}: " + "; ".join([*failures, outcome])


def done_text(t: Tried, verb: str) -> str:
    """Who did the work: "small grouped its pieces", or "big … on a fresh try"."""
    return f"{t.model} {verb}" + (" on a fresh try" if t.tier == "fresh" else "")


def try_tiers[T](ledger: Ledger | None, rid: int | None, purpose: str, target: str, fn: Callable[[LlmClient], T],
              strong: LlmClient, weak: LlmClient | None, skip_strong: bool = False, user: str | None = None,
              once: bool = False) -> Tried[T]:
    """`fn` on each try in turn until one answers. Refused (the budget) stops at once; an unreachable strong model
    is not tried fresh; `skip_strong` starts at the weak model; `once` tries the strong model alone, one call (a
    reader's rewrite). `user`: whom the calls are charged to (None: the pipeline). Raises TiersFailed when every try
    failed."""
    tries: list[tuple[Tier, LlmClient, str, str]] = []
    if not skip_strong:
        tries.append(("strong", strong.with_start(strong.max_output_tokens), target, strong.model))
        if not once:
            tries.append(("fresh", strong.with_start(min(strong.cap, 2 * strong.base)), f"{target} (fresh)", "fresh try"))
    if weak is not None and not once:
        tries.append(("weak", weak.with_start(min(weak.cap, 4 * max(weak.base, strong.base))), f"{target} (weak)",
                      weak.model))
    failures: list[str] = []
    unreachable, plain = False, ""
    for tier, llm, tgt, label in tries:
        if tier == "fresh" and unreachable:
            continue
        try:
            value = ledger.call(llm, rid, user, purpose, tgt, fn) if ledger is not None else fn(llm)
        except Refused:
            raise
        except Exception as e:  # this try failed: the next one goes on
            failures.append(f"{label}: {failure_text(e)}")
            plain = plain or in_plain_words(e)
            unreachable = unreachable or (tier == "strong" and isinstance(e, LlmUnreachable))
            continue
        return Tried(value, tier, llm.model, failures, unreachable)
    raise TiersFailed(failures, unreachable, plain)
