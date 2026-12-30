"""How a guided read asks its models, and the replies it keeps (spec 2026-12-24-guided-read §7).

Each reply is stored as it arrives, one blob each, before anything is checked: a paid answer is never lost. It is kept
under exactly what was asked, and says nothing about the code: whoever uses it again checks it against today's facts, as
if it had just come. A kept reply costs no call."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ValidationError

from codetortoise.guided.blobs import REPLIES
from codetortoise.llm.client import (
    UNREACHED,
    UNUSABLE,
    LlmClient,
    LlmError,
    LlmInvalid,
    LlmTruncated,
    LlmUnreachable,
    Refusal,
    in_plain_words,
)
from codetortoise.llm.ledger import Ledger, Refused
from codetortoise.llm.tiers import TiersFailed, Tried, failure_text, try_tiers
from codetortoise.store import Store

NO_CALLS = "This run of the review has used its AI calls: run the review again for more."
VERSION = 1                           # raised when a reply no longer means what it did: older ones are asked for again


@dataclass
class Call[A: BaseModel]:
    """One answer to ask for."""
    purpose: str                      # in the ledger
    target: str
    name: str                         # in a note
    did: str                          # what a model that answered did
    system: str
    schema: type[A]
    images: tuple[bytes, ...] = ()    # PNGs, shown with the text
    usable: Callable[[A], bool] = lambda answer: True      # `once`: whether there is anything in it to go on with


def _key(model: str, call: Call, text: str) -> str:
    asked = [VERSION, model, call.system, text, *([[hashlib.sha256(i).hexdigest() for i in call.images]] if call.images else [])]
    return REPLIES + hashlib.sha256(json.dumps(asked).encode()).hexdigest()


class Asker:
    """The models of one read, asked in turn. `llm` None: `weak` does it all. Only the replies of the model asked first are
    used again, so that a better model is never passed over for what a weaker one said. `store` None: none is kept.
    `fresh`: none is used again, and new ones take their place. `purpose`: what the calls are for in the ledger, whatever the
    calls say themselves."""

    def __init__(self, llm: LlmClient | None, ledger: Ledger | None = None, rid: int | None = None,
                 weak: LlmClient | None = None, store: Store | None = None, fresh: bool = False, purpose: str = ""):
        self.purpose = purpose
        self.first, self.fallback = (llm, weak) if llm is not None else (weak, None)
        self.ledger, self.rid, self.store, self.fresh = ledger, rid, store, fresh
        self.down = False                                  # the first model couldn't be reached: it is asked no more
        self.stopped = ""                                  # why nothing more is asked
        self.sent = 0                                      # how many calls were made
        self.failed = 0                                    # how many brought no answer, those that weren't made too
        self.cause = ""                                    # why the first of these did, in plain words
        self.refused = 0                                   # how many calls weren't made for that
        self.trouble: Refusal | Literal["", "calls"] = ""  # why the last `once` call got no answer; "calls": none is left
        self.unanswered: list[str] = []                    # the names of those `once` calls that brought nothing usable

    def kept[A: BaseModel](self, call: Call[A], text: str) -> A | None:
        """The first model's reply to this very prompt, from an earlier read."""
        if self.store is None or self.fresh or self.first is None:
            return None
        blob = self.store.get_blob(self.rid, _key(self.first.model, call, text))
        try:
            return call.schema.model_validate(blob["reply"]) if blob is not None else None
        except (KeyError, TypeError, ValidationError):
            return None

    def _send[A: BaseModel](self, client: LlmClient, call: Call[A], text: str) -> A:
        return self._store(client, call, text, client.complete_json(call.system, text, call.schema, call.images))

    def _store[A: BaseModel](self, client: LlmClient, call: Call[A], text: str, out: A, cut: str = "") -> A:
        """`cut`: why the reply isn't whole."""
        if self.store is not None:
            self.store.put_blob(self.rid, _key(client.model, call, text),
                                {"purpose": self.purpose or call.purpose, "model": client.model,
                                 "reply": out.model_dump(mode="json")} | ({"cut": cut} if cut else {}))
        return out

    def _paid[A: BaseModel](self, call: Call[A], text: str) -> A | None:
        """The second model's reply to this very prompt: used where the first gives none, before that one is asked again."""
        if self.fallback is None or self.store is None or self.fresh:
            return None
        blob = self.store.get_blob(self.rid, _key(self.fallback.model, call, text))
        try:
            return call.schema.model_validate(blob["reply"]) if blob is not None else None
        except (KeyError, TypeError, ValidationError):
            return None

    def _nothing(self, e: Exception) -> None:
        """A call brought no answer."""
        self.failed += 1
        plain = NO_CALLS if isinstance(e, Refused) and not self.down else UNREACHED if isinstance(e, Refused) else \
            e.plain if isinstance(e, TiersFailed) else in_plain_words(e)
        self.cause = self.cause or plain or UNUSABLE

    def _unreachable(self) -> None:
        self.down = True
        if self.fallback is None:
            self.stopped = f"{self.first.model} can't be reached"

    def ask[A: BaseModel](self, call: Call[A], text: str, right: Callable[[A], bool]) -> Tried[tuple[LlmClient, A]]:
        """An answer, with the client as the try that gave it used it, its raised limit kept. A kept reply is used when
        `right`, with today's checks, finds something in it. Raises TiersFailed when no model answers, and Refused when
        the budget allows no call or none is worth making (`stopped`)."""
        if self.first is None:
            raise TiersFailed([], False)
        old = self.kept(call, text)
        if old is not None and right(old):
            return Tried((self.first.with_start(self.first.max_output_tokens), old), "strong", self.first.model)
        if (paid := self._paid(call, text)) is not None and not right(paid):
            paid = None

        def second(why: list[str]) -> Tried[tuple[LlmClient, A]]:
            return Tried((self.fallback, paid), "weak", self.fallback.model, why)
        if paid is not None and (self.stopped or self.down):
            return second([f"{self.first.model}: not asked"])
        if self.stopped:
            self.refused += 1
            self._nothing(e := Refused(self.stopped))
            raise e
        self.sent += 1
        try:
            tried = try_tiers(self.ledger, self.rid, self.purpose or call.purpose, call.target,
                              lambda c: (c, self._send(c, call, text)), self.first,
                              self.fallback if paid is None else None, skip_strong=self.down)
        except Refused as e:
            self.stopped = f"AI budget: {e.reason}"
            if paid is not None:
                return second([f"{self.first.model}: not asked"])
            self.refused += 1
            self._nothing(e)
            raise
        except TiersFailed as e:
            if e.strong_unreachable:
                self._unreachable()
            if paid is not None:
                return second(e.failures)
            self._nothing(e)
            raise
        if tried.strong_unreachable:
            self._unreachable()
        return tried

    def again[A: BaseModel](self, client: LlmClient, call: Call[A], text: str, right: Callable[[A], bool]) -> A:
        """The second answer of the model that gave the first, asked for with its problems (`text`). A kept one is used when
        `right`: whatever it holds if the first has something right, for asking again would only pay for it again. Raises
        Refused as `ask` does, and whatever keeps the model from answering."""
        mine = client.model == self.first.model
        old = self.kept(call, text) if mine else self._paid(call, text)
        if old is not None and right(old):
            return old
        if self.stopped:
            self.refused += 1
            self._nothing(e := Refused(self.stopped))
            raise e
        if mine and self.down:
            self._nothing(e := LlmUnreachable(f"{client.model} can't be reached"))
            raise e
        self.sent += 1
        try:
            if self.ledger is None:
                return self._send(client, call, text)
            return self.ledger.call(client, self.rid, None, self.purpose or call.purpose, f"{call.target} (again)",
                                    lambda c: self._send(c, call, text))
        except Refused as e:
            self.stopped = f"AI budget: {e.reason}"
            self.refused += 1
            self._nothing(e)
            raise
        except Exception as e:
            self._nothing(e)
            if mine and isinstance(e, LlmUnreachable):
                self._unreachable()
            raise

    def once[A: BaseModel](self, call: Call[A], text: str, save: Callable[[str], A | None]) -> tuple[A, str]:
        """An answer for one reply at most, whatever comes back: no fresh try, no repair, no second model. It may be as long as
        the model's cap allows, for it can't be asked for again. `save` reads what it can from a reply that is cut off or no
        JSON; the second value says so then. A kept reply is used when it is `usable`. The second model is asked only when the
        first is known to be down. Raises TiersFailed when there is no model, Refused as `ask` does, and whatever keeps the
        model from answering."""
        if self.first is None:
            raise TiersFailed([], False)
        old = self.kept(call, text)
        if old is not None and call.usable(old):
            return old, self.store.get_blob(self.rid, _key(self.first.model, call, text)).get("cut", "")
        if self.stopped:
            self.refused += 1
            raise Refused(self.stopped)
        model = self.fallback if self.down and self.fallback is not None else self.first

        def send(client: LlmClient) -> tuple[A, str]:
            try:
                out = client.complete_json(call.system, text, call.schema, call.images, once=True)
                return self._store(client, call, text, out), ""
            except (LlmTruncated, LlmInvalid) as e:
                out = save(e.text)
                if out is None:
                    raise
                return self._store(client, call, text, out, failure_text(e)), failure_text(e)
        client = model.with_start(model.cap)
        try:
            if self.ledger is None:
                got = send(client)
            else:
                got = self.ledger.call(client, self.rid, None, self.purpose or call.purpose, call.target, send)
            self.trouble = ""
            return got
        except Refused as e:
            self.stopped, self.trouble = f"AI budget: {e.reason}", "calls"
            self.refused += 1
            raise
        except LlmError as e:
            self.trouble = e.kind or ""
            if isinstance(e, LlmUnreachable) and model is self.first:
                self._unreachable()
            raise
