"""The AI call ledger (spec 2026-10-03 §2): every call is reserved against the limits, recorded, and finished.

Limits are in calls. A reservation checks the review's budget and the person's daily limit and records the call in
one step under the store's lock, so concurrent requests can't overrun a budget. Failed calls count, for they may have cost
tokens; refused ones are recorded but cost nothing. Of the calls that a review's creator asks for (`REDRAWS`) those that the
model's service refused before the model wrote anything (`unwritten`) don't count either. The pipeline
(user None) doesn't count against anyone's daily limit.
"""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TypeVar

from codetortoise.config import LlmBudget
from codetortoise.guided.blobs import CALLS_FROM
from codetortoise.llm import request_log as rlog
from codetortoise.llm.client import LlmClient
from codetortoise.store import Store

T = TypeVar("T")
PIPELINE = "pipeline"
# strong-model calls: their own budget (spec 2026-10-05 §9)
TIER1 = ("stories", "stories_merge", "review", "threads", "intro", "design")
# the guided read's, of either model: an allowance of their own for each run of the review, so that neither the read nor the
# analysis takes the other's (spec 2026-12-24-guided-read §7, R42)
READ = ("read_reasons", "check_reasons", "read_batches", "read_chapter", "check_points", "read_opening")
# animated scenes: another of their own, so that they never take a call from the chapters (spec 2026-12-25-animated-scenes §7)
SCENES = ("draw_scenes", "check_scenes")
# what the review's creator asks for, each with its check: a scene drawn again, one for a point, or a text written again. For all
# runs of a review together (spec 2026-12-27-issue-then-solution §5)
REDRAWS = ("redraw_scene", "draw_point", "rewrite_text")
REDRAWS_PER_REVIEW = 20
REWRITE_CALLS = 2                     # what a text written again may cost: one call to write it, and one to check it


def _sql(purposes: tuple[str, ...]) -> str:
    return "(" + ",".join(f"'{p}'" for p in purposes) + ")"


class Refused(Exception):
    """A call over a limit: not made. `reason` is shown to the person who asked."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Ledger:
    def __init__(self, store: Store, budget: LlmBudget, request_log: str = "all", request_log_days: int = 14):
        self.store, self.limits = store, budget
        self.request_log, self.request_log_days = request_log, request_log_days

    # ---- limits
    def budget(self, rid: int) -> int:
        rows = self.store._all("SELECT budget FROM llm_budget WHERE review_id=? ORDER BY rowid DESC LIMIT 1", (rid,))
        return rows[0]["budget"] if rows else self.limits.per_review

    def raise_budget(self, rid: int, total: int, by: str) -> None:
        self.store._exec("INSERT INTO llm_budget VALUES(?,?,?,?)", (rid, int(total), by, _now()))

    def rounds(self, rid: int) -> int:
        """Rounds one @tortoise answer on review `rid` may take (the whole answer is one call)."""
        rows = self.store._all("SELECT rounds FROM llm_rounds WHERE review_id=? ORDER BY rowid DESC LIMIT 1", (rid,))
        return rows[0]["rounds"] if rows else self.limits.per_mention

    def set_rounds(self, rid: int, rounds: int, by: str) -> None:
        self.store._exec("INSERT INTO llm_rounds VALUES(?,?,?,?)", (rid, int(rounds), by, _now()))

    def used(self, rid: int) -> int:
        """Tier-2 calls on the review: everyone's and the pipeline's, not the strong model's or the guided read's."""
        return self._count(rid, f"NOT IN {_sql(TIER1 + READ + SCENES + REDRAWS)}")

    def tier1_used(self, rid: int) -> int:
        return self._count(rid, f"IN {_sql(TIER1)}")

    def read_used(self, rid: int) -> int:
        """Calls for the guided read since the review's last run started. Trying again within a run goes on counting."""
        return self._count(rid, f"IN {_sql(READ)}", self._run_from(rid))

    def _run_from(self, rid: int) -> int:
        """The last call recorded before the review's last run. A run of a version that didn't note it is known by the time its
        first stage started; without that every call counts."""
        if (noted := self.store.get_blob(rid, CALLS_FROM)) is not None:
            return int(noted)
        started = min((s["started_at"] for s in self.store.list_stages(rid) if s["started_at"]), default="")
        return self.store._all("SELECT COALESCE(MAX(id), 0) AS n FROM llm_calls WHERE review_id=? AND started_at < ?",
                               (rid, started))[0]["n"]

    def scenes_left(self, rid: int) -> int:
        """How many more calls the animated scenes may take in the review's last run."""
        return max(0, self.limits.scenes_per_review - self._scenes_used(rid))

    def _scenes_used(self, rid: int) -> int:
        return self._count(rid, f"IN {_sql(SCENES)}", self._run_from(rid))

    def redraws_left(self, rid: int) -> int:
        """How many more calls the review's creator may have made for changes to its animations and texts."""
        return max(0, REDRAWS_PER_REVIEW - self._count(rid, f"IN {_sql(REDRAWS)} AND NOT unwritten"))

    def _count(self, rid: int, purposes: str, after: int = 0) -> int:
        """`after`: only calls newer than this one."""
        return self.store._all("SELECT COUNT(*) AS n FROM llm_calls WHERE review_id=? AND outcome != 'refused' AND id > ? "
                               f"AND purpose {purposes}", (rid, after))[0]["n"]

    def person_today(self, user: str) -> int:
        day = datetime.now(UTC).date().isoformat()
        return self.store._all("SELECT COUNT(*) AS n FROM llm_calls WHERE user=? AND outcome != 'refused' "
                               "AND started_at >= ?", (user, day))[0]["n"]

    def check(self, rid: int | None, user: str | None, purpose: str | None = None) -> str | None:
        """Why a call by `user` on review `rid` would be refused now, or None."""
        if rid is not None and purpose in TIER1:
            n = self.limits.tier1_per_review
            return f"this review has used its {n} AI calls for analysis" if self.tier1_used(rid) >= n else None
        if rid is not None and purpose in READ:
            n = self.limits.read_per_review
            if n <= 0:
                return "the explanation gets no AI calls: llm.budget.read_per_review is 0"
            return (f"this run of the review has used its {n} AI calls for the explanation (llm.budget.read_per_review)"
                    if self.read_used(rid) >= n else None)
        if rid is not None and purpose in SCENES:
            n = self.limits.scenes_per_review
            return f"this run of the review has used its {n} AI calls for scenes" if not self.scenes_left(rid) else None
        if rid is not None and purpose in REDRAWS:
            n = REDRAWS_PER_REVIEW
            return (f"this review has used its {n} AI calls for changing animations and texts" if not self.redraws_left(rid)
                    else None)
        if rid is not None:
            budget = self.budget(rid)
            if self.used(rid) >= budget:
                return f"this review has used its {budget} AI calls; the owner can raise it"
        if user and self.person_today(user) >= self.limits.per_person_daily:
            return f"you've used your {self.limits.per_person_daily} AI calls today"
        return None

    # ---- calls
    def reserve(self, rid: int | None, user: str | None, purpose: str, target: str, model: str | None = None) -> int:
        """Record a call about to be made and return its id, or raise Refused (recording the refusal)."""
        with self.store._lock:
            reason = self.check(rid, user, purpose)
            cur = self.store._exec(
                "INSERT INTO llm_calls(review_id, user, purpose, target, started_at, outcome, error, model) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (rid, user or PIPELINE, purpose, target, _now(), "refused" if reason else "running", reason, model))
            if reason:
                raise Refused(reason)
            return int(cur.lastrowid)

    def finish(self, call_id: int, outcome: str, usage: tuple[int, int] | None = None, error: str | None = None,
               unwritten: bool = False) -> None:
        """`unwritten`: it failed before the model wrote anything."""
        p, c = usage if usage else (None, None)
        self.store._exec("UPDATE llm_calls SET finished_at=?, outcome=?, prompt_tokens=?, completion_tokens=?, error=?, "
                         "unwritten=? WHERE id=?", (_now(), outcome, p, c, error, unwritten, call_id))

    def call(self, llm: LlmClient, rid: int | None, user: str | None, purpose: str, target: str,
             fn: Callable[[LlmClient], T]) -> T:
        """Reserve, run `fn(llm)` (one AI call, its retries included), and record the outcome, tokens and, as
        `llm.request_log` says, its HTTP requests."""
        call_id = self.reserve(rid, user, purpose, target, llm.model)
        llm.start_usage()
        llm.start_log()
        try:
            out = fn(llm)
        except Exception as e:
            used = llm.take_usage()                        # one call may be several requests, of which the last was refused
            self.finish(call_id, "failed", used, f"{type(e).__name__}: {e}"[:500], used is None and getattr(e, "unwritten", False))
            self._log(call_id, rid, llm.take_log(), failed=True)
            raise
        except KeyboardInterrupt:                          # it may have cost tokens, and must not read as running for good
            self.finish(call_id, "failed", llm.take_usage(), "interrupted")
            self._log(call_id, rid, llm.take_log(), failed=True)
            raise
        self.finish(call_id, "ok", llm.take_usage())
        self._log(call_id, rid, llm.take_log(), failed=False)
        return out

    def _log(self, call_id: int, rid: int | None, records: list[dict], failed: bool) -> None:
        if rlog.keep(self.request_log, failed, records):
            rlog.write(self.store, call_id, rid, records)

    def prune(self, now: datetime | None = None) -> int:
        """Deletes logged requests older than `llm.request_log_days`."""
        return rlog.prune(self.store, self.request_log_days, now)

    def fail_running(self) -> None:
        """At startup: calls a stopped server left running count as failed (they may have cost tokens)."""
        self.store._exec("UPDATE llm_calls SET finished_at=?, outcome='failed', error='interrupted by a restart' "
                         "WHERE outcome='running'", (_now(),))

    # ---- reporting
    def workspace_calls(self) -> int:
        """Calls made for the workspace rather than a review (layer naming)."""
        return self.store._all("SELECT COUNT(*) AS n FROM llm_calls WHERE review_id IS NULL AND outcome != 'refused'"
                               )[0]["n"]

    def usage(self, rid: int, but: tuple[str, ...] = ()) -> dict:
        """`but`: without a trace of the calls for these purposes."""
        calls = self.store._all("SELECT id, user, purpose, target, model, started_at, finished_at, prompt_tokens, "
                                "completion_tokens, outcome, error, (SELECT COUNT(*) FROM llm_requests r "
                                "WHERE r.call_id = llm_calls.id) AS requests FROM llm_calls WHERE review_id=? "
                                "ORDER BY id", (rid,))
        calls = [c for c in calls if c["purpose"] not in but]
        counted = [c for c in calls if c["outcome"] != "refused"]
        tier1 = [c for c in counted if c["purpose"] in TIER1]
        scenes, read = ([c for c in counted if c["purpose"] in some] for some in (SCENES + REDRAWS, READ))
        return {"used": len(counted) - len(tier1) - len(scenes) - len(read), "budget": self.budget(rid),
                "tier1": {"used": len(tier1), "budget": self.limits.tier1_per_review},
                "read": {"used": self.read_used(rid), "budget": self.limits.read_per_review},      # of the last run
                "scenes": {"used": self._scenes_used(rid), "budget": self.limits.scenes_per_review},       # of the last run
                "redraws": {"used": REDRAWS_PER_REVIEW - self.redraws_left(rid), "budget": REDRAWS_PER_REVIEW},
                "by_person": dict(Counter(c["user"] for c in counted)),
                "by_purpose": dict(Counter(c["purpose"] for c in counted)), "calls": calls}


class Counted(Ledger):
    """The same ledger, which also knows the calls made through it: what one piece of work cost, whoever else is asking."""

    def __init__(self, ledger: Ledger):
        super().__init__(ledger.store, ledger.limits, ledger.request_log, ledger.request_log_days)
        self.ids: list[int] = []

    def reserve(self, rid: int | None, user: str | None, purpose: str, target: str, model: str | None = None) -> int:
        self.ids.append(super().reserve(rid, user, purpose, target, model))
        return self.ids[-1]

    def spent(self) -> tuple[int, tuple[int, int]]:
        """How many calls, failed ones too, and the tokens they sent and got."""
        [r] = self.store._all("SELECT COALESCE(SUM(prompt_tokens), 0) AS sent, COALESCE(SUM(completion_tokens), 0) AS got "
                              "FROM llm_calls WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(self.ids),))
        return len(self.ids), (r["sent"], r["got"])
