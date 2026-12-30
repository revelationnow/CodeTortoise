"""LLM client with JSON output, retries, a raised limit for cut-off replies and one repair round.

It speaks one of three APIs: OpenAI-compatible chat completions ("chat"), the OpenAI Responses API ("responses") or the
Anthropic Messages API ("messages"), each at `base_url` plus its path."""
from __future__ import annotations

import base64
import copy
import json
import logging
import re
import threading
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Literal, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)
Api = Literal["chat", "responses", "messages"]
_PATHS = {"chat": "/chat/completions", "responses": "/responses", "messages": "/messages"}
_FORMAT_PARAM = {"chat": "response_format", "responses": "format"}   # the word a server's rejection names
# what base64 may look like when a server sends it back: broken into lines, and "/", "+" and "=" escaped
_CODED = r"(?:[A-Za-z0-9+/=\r\n]|\\{1,4}(?:[/rn]|u00(?:2[bBfF]|3[dD])))"
_ECHO = re.compile(rf"iVBORw0KGgo{_CODED}*|{_CODED}{{64,}}")          # a PNG's first letters, or any long run
ANTHROPIC_VERSION = "2023-06-01"
MESSAGES_MAX_TOKENS = 8192            # the Messages API requires a limit; used when none is configured
DEFAULT_BASE = 8192                   # the doubling base when no limit is configured (spec 2026-10-08-llm-robustness §4.3)
DEFAULT_CAP = 32768


# why the model's service answers nothing. "key": it doesn't accept the key; "credit": the account has none, or is at its limit;
# "model": it doesn't know the model; "busy": too many requests; "overloaded"; "request": it refuses this one; "down": it can't be
# reached, or fails
Refusal = Literal["key", "credit", "model", "busy", "overloaded", "request", "down"]


# what people read of that, in the words of code: a service's own may hold anything
REFUSED: dict[str, str] = {
    "key": "The AI's key wasn't accepted: ask whoever runs this server.",
    "credit": "The AI account has no credit left: ask whoever runs this server.",
    "model": "The AI's service didn't know the model: ask whoever runs this server.",
    "busy": "The AI got too many requests: try again later.",
    "overloaded": "The AI was overloaded: try again later.",
    "request": "The AI's service refused the request: ask whoever runs this server."}
UNREACHED = "The AI couldn't be reached."
UNUSABLE = "The AI gave no answer that can be used."
_UNEXPECTED = "unexpected LLM response: "


class LlmError(RuntimeError):
    kind: Refusal | None = None       # None: it isn't the service that refused
    unwritten = False                 # whether it is known that the model wrote nothing, so that nobody pays


class LlmUnreachable(LlmError):
    """Every attempt failed to reach the endpoint or got a server error: later calls this run will fare no better."""

    def __init__(self, text: str = "", kind: Refusal = "down", unwritten: bool = True):
        super().__init__(text)
        self.kind, self.unwritten = kind, unwritten


class LlmRefused(LlmError):
    """The service answered with an error that another try won't mend. `unwritten`: False where an earlier attempt may have had a
    reply written."""

    def __init__(self, status: int, text: str, unwritten: bool = True):
        super().__init__(f"LLM HTTP {status}: {text[:600]}")
        self.kind, self.unwritten = refusal(status, text), unwritten


class LlmLimitRejected(LlmError):
    """HTTP 400 on a request whose output limit was raised above the client's own: the model may allow no more."""

    def __init__(self, limit: int, text: str):
        super().__init__(f"LLM rejected a limit of {limit} tokens: {text[:300]}")
        self.limit = limit


class LlmTruncated(LlmError):
    """The reply stopped at its output-token limit (spec 2026-10-08-llm-robustness §4.1)."""

    def __init__(self, limit: int | None, completion: int | None, text: str = ""):
        super().__init__(f"reply cut off at {limit} tokens" if limit else "reply cut off at the server's limit")
        self.limit, self.completion, self.text = limit, completion, text


class LlmInvalid(LlmError):
    """A complete reply that isn't the JSON asked for, when no other is asked for (`once`)."""

    def __init__(self, text: str):
        super().__init__("LLM returned invalid JSON")
        self.text = text


def in_plain_words(e: Exception) -> str:
    """What everybody may read of a call that failed; "": `e` isn't in a service's words."""
    if isinstance(e, LlmError) and e.kind:
        return REFUSED.get(e.kind, UNREACHED)
    return UNUSABLE if isinstance(e, LlmError) and str(e).startswith(_UNEXPECTED) else ""


_NO_CREDIT = {"billing_error", "insufficient_quota", "enforced_spend_limit_reached", "billing_hard_limit_reached"}
_SAYS_NO_CREDIT = re.compile(r"credit balance|usage limits|spend(?:ing)? limit|exceeded your current quota|"
                             r"insufficient (?:credit|quota|fund)", re.IGNORECASE)


def refusal(status: int, text: str) -> Refusal:
    """What an error answer of a service means. The codes tell more than the status does; some say only in words that an account
    is at its limit."""
    try:
        e = json.loads(text)["error"]
        details = e.get("details")
        codes = {str(e.get("type")), str(e.get("code")), str(details.get("error_code") if isinstance(details, dict) else "")}
        said = str(e.get("message") or "")
    except (ValueError, KeyError, TypeError, AttributeError):
        codes, said = set(), text
    if status == 402 or codes & _NO_CREDIT or status in (400, 403, 429) and _SAYS_NO_CREDIT.search(said):
        return "credit"
    if status in (503, 529) or "overloaded_error" in codes:
        return "overloaded"
    return {401: "key", 403: "key", 404: "model", 429: "busy"}.get(status, "down" if status >= 500 else "request")


def _escaped(c: str) -> str:
    """A pattern for a character as it is, or as JSON or Python writes it in a string, or in a string in one."""
    short = {"\n": "n", "\r": "r", "\t": "t"}.get(c)
    return rf"\\*(?:{re.escape(c)}|u(?i:{ord(c):04x}){f'|{short}' if short else ''})"


def _no_images(text: str, coded: Sequence[str], marks: Sequence[str]) -> str:
    """A server's answer without the images it may send back, whole, shortened or escaped. `marks`: what stands for each."""
    for data, mark in zip(coded, marks, strict=True):
        text = text.replace(data, mark)

    def cut(m: re.Match) -> str:
        run = m[0]
        image = run.startswith("iVBOR") or all(re.search(kind, run) for kind in ("[a-z]", "[A-Z]", "[0-9]"))
        return "<image data>" if image else run            # a long word or path isn't one
    return _ECHO.sub(cut, text) if coded else text


def _extract_json(text: str) -> str:
    text = _FENCE.sub("", text.strip())
    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if start != -1 and end > start else text


class LlmClient:
    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 120,
                 transport: httpx.BaseTransport | None = None, retries: int = 2,
                 sleep: Callable[[float], None] = time.sleep, temperature: float | None = None,
                 api: Api = "chat", max_output_tokens: int | None = None, cap: int = DEFAULT_CAP):
        self.model = model
        self.api = api
        key = (api_key or "").strip()             # a line end from a file or a shell isn't part of it
        # a server or an exception may repeat it, also escaped; a shorter one is a stand-in, like "none"
        self._key = re.compile("".join(map(_escaped, key))) if len(key) >= 8 else None
        self.max_output_tokens = max_output_tokens
        self._own = max_output_tokens             # the configured limit: a view falls back to it (with_start)
        self.cap = cap
        self._view = False                        # a per-try view keeps a raised limit (with_start)
        self.temperature = temperature           # None: the model's own default (some servers reject it)
        self.retries = retries
        self._sleep = sleep
        # what servers rejected, shared by every view (with_start): the format steps down to "json_schema" (e.g. LM
        # Studio) or "none" (the Messages API has none to ask for); the chat limit to "max_completion_tokens"
        self._learned = {"format": "none" if api == "messages" else "json_object", "limit_param": "max_tokens"}
        headers = {"anthropic-version": ANTHROPIC_VERSION} if api == "messages" else {}
        if key:
            headers |= {"x-api-key": key} if api == "messages" else {"Authorization": f"Bearer {key}"}
        self._http = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport, headers=headers)
        self._usage = threading.local()          # tokens reported by the responses of this thread's current call
        self._log = threading.local()            # this thread's HTTP attempts for the current call (start_log)
        self._url = self._http.base_url.path.rstrip("/")

    def _hidden(self, text: str) -> str:
        """Text from a server or an exception, without the key: all of it goes through here before it is used at all."""
        return self._key.sub("<key>", text) if self._key else text

    @property
    def base(self) -> int:
        """The limit a raise doubles from when none was sent."""
        return self.max_output_tokens or DEFAULT_BASE

    def with_start(self, limit: int | None) -> LlmClient:
        """A view for one try: the same connection, usage and log, its own starting limit, which stays raised once a
        cut-off reply raises it (spec 2026-10-08-llm-robustness §4.3, §5)."""
        v = copy.copy(self)
        v.max_output_tokens, v._view = limit, True
        return v

    def _raised(self, limit: int | None) -> int | None:
        """The limit after `limit`: doubled (from the base when none was sent) and capped; None when already at the cap."""
        nxt = min(self.cap, 2 * (limit or self.base))
        return nxt if limit is None or nxt > limit else None

    @staticmethod
    def _sent(body: dict) -> int | None:
        return body.get("max_tokens") or body.get("max_completion_tokens") or body.get("max_output_tokens")

    def _stop(self, data: dict) -> tuple[str | None, bool]:
        """The reply's stop reason as the API words it, and whether the output limit cut it off."""
        if self.api == "messages":
            stop = data.get("stop_reason")
            return stop, stop == "max_tokens"
        if self.api == "responses":
            status = data.get("status")
            reason = (data.get("incomplete_details") or {}).get("reason")
            return (reason or status) if status == "incomplete" else status, \
                status == "incomplete" and reason == "max_output_tokens"
        stop = data["choices"][0].get("finish_reason")
        return stop, stop == "length"

    def _response_format(self, schema: type[BaseModel] | None) -> dict | None:
        if self._learned["format"] == "json_object":
            return {"type": "json_object"}
        if self._learned["format"] == "json_schema" and schema is not None:
            return {"type": "json_schema",
                    "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()}}
        return None

    def _content(self, user: str, images: Sequence[str]) -> str | list[dict]:
        """The user's message: its text alone, or each image (a PNG in base64) with its number, and then the text. Models read
        images best before the text that asks about them."""
        if not images:
            return user
        words = "input_text" if self.api == "responses" else "text"
        out = []
        for n, data in enumerate(images, 1):
            if self.api == "messages":
                image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}
            elif self.api == "responses":
                image = {"type": "input_image", "image_url": f"data:image/png;base64,{data}"}
            else:
                image = {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}}
            out += [{"type": words, "text": f"Image {n}:"}, image]
        return [*out, {"type": words, "text": user}]

    def _body(self, system: str, user: str, rf: dict | None, limit: int | None, images: Sequence[str] = ()) -> dict:
        content = self._content(user, images)
        if self.api == "messages":
            body = {"model": self.model, "system": system, "messages": [{"role": "user", "content": content}],
                    "max_tokens": limit or MESSAGES_MAX_TOKENS}
        elif self.api == "responses":
            body = {"model": self.model, "instructions": system,
                    "input": [{"role": "user", "content": content}] if images else user}
            if rf is not None:   # the Responses API takes the json_schema fields flat
                body["text"] = {"format": rf if rf["type"] == "json_object" else {"type": "json_schema", **rf["json_schema"]}}
            if limit:
                body["max_output_tokens"] = limit
        else:
            body = {"model": self.model,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
            if rf is not None:
                body["response_format"] = rf
            if limit:
                body[self._learned["limit_param"]] = limit
        if self.temperature is not None:
            body["temperature"] = self.temperature
        return body

    def _text(self, data: dict) -> str:
        if self.api == "messages":
            return "".join(b["text"] for b in data["content"] if b.get("type") == "text")
        if self.api == "responses":
            return "".join(c["text"] for item in data["output"] if item.get("type") == "message"
                           for c in item["content"] if c.get("type") == "output_text")
        return data["choices"][0]["message"]["content"] or ""

    def chat(self, system: str, user: str, schema: type[BaseModel] | None = None) -> str:
        return self._chat(system, user, schema, self.max_output_tokens)

    def _chat(self, system: str, user: str, schema: type[BaseModel] | None, limit: int | None,
              repair: bool = False, once: bool = False, images: Sequence[bytes] = ()) -> str:
        coded = [base64.b64encode(i).decode() for i in images]
        marks = [f"<image, {len(i)} bytes>" for i in images]           # what the log keeps in their place
        last, kind, unwritten = "", "down", True
        attempt = steps = 0                       # a step-down (format, limit field) costs no attempt
        while attempt <= self.retries:
            rf = self._response_format(schema)
            body = self._body(system, user, rf, limit, coded)
            rec = self._record(self._body(system, user, rf, limit, marks) if images else body, repair)
            t0 = time.monotonic()
            try:
                r = self._http.post(_PATHS[self.api], json=body)
            except httpx.HTTPError as e:
                last, kind = self._hidden(str(e)), "down"
                unwritten = unwritten and isinstance(e, httpx.ConnectError | httpx.ConnectTimeout | httpx.PoolTimeout)
                if rec is not None:
                    rec.update(elapsed_ms=int((time.monotonic() - t0) * 1000), error=f"{type(e).__name__}: {last}")
                if once and isinstance(e, httpx.ReadTimeout | httpx.ReadError | httpx.RemoteProtocolError):
                    # the model may have written its reply, and is paid for it
                    raise LlmError("no reply in time" if isinstance(e, httpx.ReadTimeout) else "the connection was lost") from None
            else:
                got = self._hidden(r.text)
                said = _no_images(got, coded, marks)
                if rec is not None:
                    rec.update(elapsed_ms=int((time.monotonic() - t0) * 1000), status=r.status_code, response=said)
                if (r.status_code == 400 and self.api == "chat" and limit and steps < 3
                        and self._learned["limit_param"] == "max_tokens"
                        and "max_tokens" in got and "max_completion_tokens" in got):
                    self._learned["limit_param"] = "max_completion_tokens"      # OpenAI's newer models name it so
                    steps += 1
                    continue
                if r.status_code == 400 and rf is not None and _FORMAT_PARAM[self.api] in got and steps < 3:
                    # server rejects this structured-output form: prefer json_schema if it asks for it, else plain text
                    wants_schema = self._learned["format"] == "json_object" and "json_schema" in got
                    self._learned["format"] = "json_schema" if wants_schema else "none"
                    steps += 1
                    continue
                if r.status_code < 500 and r.status_code != 429:
                    if r.status_code == 400 and limit and limit > (self._own or DEFAULT_BASE):
                        raise LlmLimitRejected(limit, said)
                    if r.status_code >= 400:
                        raise LlmRefused(r.status_code, said, unwritten)
                    try:
                        # JSON is UTF-8, whatever the headers say
                        data = json.loads(self._hidden(r.content.decode("utf-8-sig", "replace")))
                        tokens = self._count(data)
                        stop, cut = self._stop(data)
                        refused = self.api == "messages" and stop == "refusal"
                        text = "" if refused else self._text(data)
                    except (KeyError, IndexError, ValueError, TypeError, AttributeError) as e:
                        raise LlmError(f"{_UNEXPECTED}{said[:300]}") from e
                    if rec is not None:
                        rec.update(stop_reason=stop, truncated=cut, prompt_tokens=tokens[0] if tokens else None,
                                   completion_tokens=tokens[1] if tokens else None)
                    if refused:             # asking again, or for a repair, gets the same answer
                        raise LlmError("the model declined the request")
                    if cut:
                        raise LlmTruncated(self._sent(body), tokens[1] if tokens else None, text)
                    return text
                last, kind = f"LLM HTTP {r.status_code}", refusal(r.status_code, said)
                unwritten = unwritten and r.status_code != 504       # it gave up waiting for what the model may have written
            if attempt < self.retries:
                self._sleep(2 ** attempt)
            attempt += 1
        raise LlmUnreachable(f"LLM request failed after {self.retries + 1} attempts: {last}", kind, unwritten)

    def _count(self, data: dict) -> tuple[int, int] | None:
        """Adds the reply's reported tokens to this thread's usage; returns them (prompt, completion), or None."""
        u = data.get("usage") if isinstance(data, dict) else None
        if not isinstance(u, dict):
            return None
        got = (int(u.get("prompt_tokens") or u.get("input_tokens") or 0),
               int(u.get("completion_tokens") or u.get("output_tokens") or 0))
        p, c = getattr(self._usage, "tokens", None) or (0, 0)
        self._usage.tokens = (p + got[0], c + got[1])
        return got

    def complete_json(self, system: str, user: str, schema: type[T], images: Sequence[bytes] = (),
                      once: bool = False) -> T:
        """One JSON answer. A reply cut off by the limit is sent again at double the limit (spec
        2026-10-08-llm-robustness §4.3); a complete but invalid one gets one repair round, also at double the limit.
        `images`: PNGs, sent before the text as "Image 1:", "Image 2:" and so on. `once`: no second
        reply is paid for; LlmTruncated and LlmInvalid then hold the text of the first."""
        system = system + "\n\nReply with a single JSON object matching this JSON schema:\n" + \
            json.dumps(schema.model_json_schema())
        limit, prompt, repaired, raising = self.max_output_tokens, user, False, True
        while True:
            try:
                text = self._chat(system, prompt, schema, limit, repaired, once, images)
            except LlmLimitRejected:
                # the model allows no more: send it again at the client's own limit, and raise no further this call
                limit, raising = self._own, False
                continue
            except LlmTruncated:
                nxt = self._raised(limit) if raising and not once else None
                if nxt is None:
                    raise
                limit = nxt
                continue
            try:
                out = schema.model_validate_json(_extract_json(text))
            except ValidationError as e:
                if once:
                    raise LlmInvalid(text) from e
                if repaired:
                    raise LlmError(f"LLM returned invalid JSON twice: {str(e)[:300]}") from e
                log.debug("LLM JSON invalid, repairing: %s", e)
                repaired = True
                prompt = (user + "\n\nYour previous reply was:\n" + text[:4000] +
                          f"\n\nIt was invalid: {str(e)[:1000]}\nReply again with valid JSON only.")
                limit = (self._raised(limit) if raising else None) or limit
                continue
            if self._view:
                self.max_output_tokens = limit
            return out

    def start_log(self) -> None:
        self._log.records = []

    def take_log(self) -> list[dict]:
        """The HTTP attempts since start_log, on this thread (spec 2026-10-08-llm-robustness §4.4); [] if none was
        started. Headers are never recorded."""
        recs = getattr(self._log, "records", None) or []
        self._log.records = None
        return recs

    def _record(self, body: dict, repair: bool) -> dict | None:
        recs = getattr(self._log, "records", None)
        if recs is None:
            return None
        rec = {"seq": len(recs) + 1, "sent_at": datetime.now(UTC).isoformat(timespec="seconds"), "elapsed_ms": None,
               "url": self._url + _PATHS[self.api], "model": self.model, "status": None, "error": None,
               "stop_reason": None, "truncated": False, "repair": repair, "max_output_tokens": self._sent(body),
               "prompt_tokens": None, "completion_tokens": None, "request": body, "response": None}
        recs.append(rec)
        return rec

    def start_usage(self) -> None:
        self._usage.tokens = None

    def take_usage(self) -> tuple[int, int] | None:
        """(prompt, completion) tokens the responses reported since start_usage, on this thread; None if none did."""
        t = getattr(self._usage, "tokens", None)
        self._usage.tokens = None
        return t

    def ping(self) -> bool:
        try:
            return self._http.get("/models").status_code < 500
        except httpx.HTTPError:
            return False
