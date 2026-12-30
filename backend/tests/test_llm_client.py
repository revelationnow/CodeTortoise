import base64
import hashlib
import itertools
import json
import re
import threading
import traceback
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from pydantic import BaseModel

from codetortoise.config import LlmBudget
from codetortoise.llm.client import LlmClient, LlmError, LlmInvalid, LlmRefused, LlmTruncated, LlmUnreachable
from codetortoise.llm.ledger import Ledger
from codetortoise.llm.replies import Call, _key
from codetortoise.llm.tiers import failure_text
from codetortoise.store import Store


class Out(BaseModel):
    answer: str
    n: int


def reply(content, status=200):
    return httpx.Response(status, json={"choices": [{"message": {"content": content}}]})


def client(handler, **kw):
    return LlmClient("http://llm/v1", "sk-test", "m", transport=httpx.MockTransport(handler), sleep=lambda s: None, **kw)


def test_parses_json_and_sends_auth_and_response_format():
    seen = {}

    def handler(req):
        seen["auth"] = req.headers["authorization"]
        seen["body"] = json.loads(req.content)
        return reply('{"answer": "ok", "n": 2}')

    out = client(handler).complete_json("sys", "user", Out)
    assert out == Out(answer="ok", n=2)
    assert seen["auth"] == "Bearer sk-test"
    assert seen["body"]["response_format"] == {"type": "json_object"}
    assert seen["body"]["messages"][1] == {"role": "user", "content": "user"}
    assert "temperature" not in seen["body"]          # some servers reject it; each model's own default applies


def test_accepts_fenced_json():
    out = client(lambda r: reply('Here:\n```json\n{"answer": "x", "n": 1}\n```')).complete_json("s", "u", Out)
    assert out.n == 1


def test_repairs_invalid_json_once():
    replies = iter(['{"answer": "x"}', '{"answer": "x", "n": 3}'])
    prompts = []

    def handler(req):
        prompts.append(json.loads(req.content)["messages"][1]["content"])
        return reply(next(replies))

    assert client(handler).complete_json("s", "u", Out).n == 3
    assert "invalid" in prompts[1]


def test_invalid_twice_raises():
    with pytest.raises(LlmError, match="invalid JSON twice"):
        client(lambda r: reply("not json")).complete_json("s", "u", Out)


def test_retries_5xx_then_succeeds():
    codes = iter([500, 503, 200])

    def handler(req):
        c = next(codes)
        return reply('{"answer": "a", "n": 1}') if c == 200 else httpx.Response(c, text="busy")

    assert client(handler).complete_json("s", "u", Out).answer == "a"


def test_gives_up_after_retries():
    with pytest.raises(LlmError, match="after 3 attempts"):
        client(lambda r: httpx.Response(502)).chat("s", "u")


def test_an_endpoint_that_never_answers_is_unreachable():
    def handler(req):
        raise httpx.ReadTimeout("timed out", request=req)
    with pytest.raises(LlmUnreachable, match="after 3 attempts: timed out"):
        client(handler).chat("s", "u")
    with pytest.raises(LlmUnreachable):
        client(lambda r: httpx.Response(503)).chat("s", "u")


def test_falls_back_when_response_format_unsupported():
    bodies = []

    def handler(req):
        body = json.loads(req.content)
        bodies.append(body)
        if "response_format" in body:
            return httpx.Response(400, text="unknown field response_format")
        return reply('{"answer": "a", "n": 1}')

    assert client(handler).complete_json("s", "u", Out).n == 1
    assert "response_format" not in bodies[-1]


def test_4xx_is_not_retried():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(401, text="bad key")

    with pytest.raises(LlmError, match="401"):
        client(handler).chat("s", "u")
    assert len(calls) == 1


@pytest.mark.parametrize("body", [{"choices": [{"message": None}]}, {"choices": None}, [1, 2], {"choices": [{}]}])
def test_malformed_success_bodies_raise_llm_error(body):
    with pytest.raises(LlmError, match="unexpected LLM response"):
        client(lambda r: httpx.Response(200, json=body)).chat("s", "u")


def test_switches_to_json_schema_when_server_requires_it():
    bodies = []

    def handler(req):
        body = json.loads(req.content)
        bodies.append(body)
        rf = body.get("response_format", {})
        if rf.get("type") == "json_object":
            return httpx.Response(400, json={"error": "'response_format.type' must be 'json_schema' or 'text'"})
        return reply('{"answer": "a", "n": 1}')

    c = client(handler)
    assert c.complete_json("s", "u", Out).n == 1
    rf = bodies[-1]["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["name"] == "Out"
    assert rf["json_schema"]["schema"]["required"] == ["answer", "n"]
    c.complete_json("s", "u", Out)
    assert len(bodies) == 3  # the mode is remembered: no second rejected request


def test_a_temperature_is_sent_only_when_set():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return reply('{"answer": "ok", "n": 2}')
    client(handler, temperature=0).complete_json("s", "u", Out)
    client(handler).complete_json("s", "u", Out)
    assert seen[0]["temperature"] == 0 and "temperature" not in seen[1]


def responses_reply(text, usage=None):
    return httpx.Response(200, json={"output": [{"type": "reasoning", "summary": []},
                                                {"type": "message", "content": [{"type": "output_text", "text": text}]}],
                                     "usage": usage or {}})


def messages_reply(text, usage=None):
    return httpx.Response(200, json={"content": [{"type": "text", "text": text}], "usage": usage or {}})


def test_the_responses_api_sends_instructions_and_input_and_reads_the_output_message():
    seen = {}

    def handler(req):
        seen.update(path=req.url.path, auth=req.headers["authorization"], body=json.loads(req.content))
        return responses_reply('{"answer": "ok", "n": 2}', {"input_tokens": 120, "output_tokens": 30})

    c = client(handler, api="responses", temperature=0)
    c.start_usage()
    assert c.complete_json("sys", "user", Out) == Out(answer="ok", n=2)
    assert (seen["path"], seen["auth"]) == ("/v1/responses", "Bearer sk-test")
    body = seen["body"]
    assert body["model"] == "m" and body["input"] == "user" and body["instructions"].startswith("sys")
    assert body["text"] == {"format": {"type": "json_object"}} and body["temperature"] == 0
    assert "messages" not in body and "response_format" not in body and "max_output_tokens" not in body
    assert c.take_usage() == (120, 30)


def test_the_responses_api_moves_to_a_json_schema_then_to_plain_text_as_the_server_rejects_formats():
    bodies = []

    def handler(req):
        body = json.loads(req.content)
        bodies.append(body)
        fmt = body.get("text", {}).get("format", {}).get("type")
        if fmt == "json_object":
            return httpx.Response(400, json={"error": {"message": "Invalid 'text.format': use json_schema"}})
        if fmt == "json_schema":
            return httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'text.format'"}})
        return responses_reply('{"answer": "a", "n": 1}')

    assert client(handler, api="responses").complete_json("s", "u", Out).n == 1
    assert bodies[1]["text"]["format"]["name"] == "Out" and bodies[1]["text"]["format"]["schema"]["required"] == ["answer", "n"]
    assert "text" not in bodies[2]


def test_the_messages_api_sends_the_key_its_version_and_a_token_limit_and_reads_the_text_blocks():
    seen = {}

    def handler(req):
        seen.update(path=req.url.path, headers=req.headers, body=json.loads(req.content))
        return httpx.Response(200, json={"content": [{"type": "thinking", "thinking": "hm"},
                                                     {"type": "text", "text": '{"answer": "ok",'},
                                                     {"type": "text", "text": ' "n": 2}'}],
                                         "usage": {"input_tokens": 50, "output_tokens": 9}})

    c = client(handler, api="messages")
    c.start_usage()
    assert c.complete_json("sys", "user", Out) == Out(answer="ok", n=2)
    assert seen["path"] == "/v1/messages" and "authorization" not in seen["headers"]
    assert (seen["headers"]["x-api-key"], seen["headers"]["anthropic-version"]) == ("sk-test", "2023-06-01")
    body = seen["body"]
    assert body["system"].startswith("sys") and body["messages"] == [{"role": "user", "content": "user"}]
    assert body["max_tokens"] == 8192 and "response_format" not in body and "temperature" not in body
    assert c.take_usage() == (50, 9)
    client(handler, api="messages", max_output_tokens=2000).chat("s", "u")
    assert seen["body"]["max_tokens"] == 2000


def test_a_token_limit_goes_to_the_responses_api_as_max_output_tokens():
    seen = {}

    def handler(req):
        seen.update(json.loads(req.content))
        return responses_reply("hi")
    assert client(handler, api="responses", max_output_tokens=3000).chat("s", "u") == "hi"
    assert seen["max_output_tokens"] == 3000


@pytest.mark.parametrize("api,body", [("responses", {"output": None}), ("responses", {"output": [{"type": "message"}]}),
                                      ("messages", {"content": None}), ("messages", [1])])
def test_malformed_responses_and_messages_bodies_raise_llm_error(api, body):
    with pytest.raises(LlmError, match="unexpected LLM response"):
        client(lambda r: httpx.Response(200, json=body), api=api).chat("s", "u")


def cut(content="{", completion=7):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": "length"}],
                                     "usage": {"prompt_tokens": 10, "completion_tokens": completion}})


def test_a_reply_cut_off_by_the_limit_is_sent_again_with_double_the_limit_and_no_repair():
    bodies = []

    def handler(req):
        body = json.loads(req.content)
        bodies.append(body)
        return cut('{"answer": "x"') if body["max_tokens"] < 4000 else reply('{"answer": "x", "n": 1}')
    assert client(handler, max_output_tokens=1000).complete_json("s", "u", Out).n == 1
    assert [b["max_tokens"] for b in bodies] == [1000, 2000, 4000]
    assert all(b["messages"][1]["content"] == "u" for b in bodies)        # sent again as it was: no repair round


def test_a_short_reply_cut_off_by_the_limit_is_still_cut_off():
    # a reasoning model spends the limit thinking: two visible tokens, cut off all the same
    with pytest.raises(LlmTruncated):
        client(lambda r: cut("{", completion=2), max_output_tokens=1000, cap=1000).complete_json("s", "u", Out)


def test_a_reply_cut_off_at_the_cap_fails_with_llm_truncated():
    with pytest.raises(LlmTruncated, match="reply cut off at 2000 tokens") as e:
        client(lambda r: cut(), max_output_tokens=1000, cap=2000).complete_json("s", "u", Out)
    assert (e.value.limit, e.value.completion) == (2000, 7)


def test_with_no_limit_set_a_cut_off_reply_is_sent_again_from_the_base():
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return cut() if len(bodies) == 1 else reply('{"answer": "x", "n": 1}')
    assert client(handler).complete_json("s", "u", Out).n == 1
    assert "max_tokens" not in bodies[0] and bodies[1]["max_tokens"] == 16384


def test_a_complete_but_invalid_reply_is_repaired_with_double_the_limit():
    replies = iter(['{"answer": "x"}', '{"answer": "x", "n": 3}'])
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return reply(next(replies))
    assert client(handler, max_output_tokens=1000).complete_json("s", "u", Out).n == 3
    assert [b["max_tokens"] for b in bodies] == [1000, 2000] and "invalid" in bodies[1]["messages"][1]["content"]


@pytest.mark.parametrize("api,data", [
    ("chat", {"choices": [{"message": {"content": "{"}, "finish_reason": "length"}]}),
    ("messages", {"content": [{"type": "text", "text": "{"}], "stop_reason": "max_tokens"}),
    ("responses", {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
                   "output": [{"type": "message", "content": [{"type": "output_text", "text": "{"}]}]}),
])
def test_each_api_says_when_a_reply_was_cut_off(api, data):
    with pytest.raises(LlmTruncated):
        client(lambda r: httpx.Response(200, json=data), api=api, max_output_tokens=1000).chat("s", "u")


@pytest.mark.parametrize("api,data", [
    ("chat", {"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]}),
    ("messages", {"content": [{"type": "text", "text": "hi"}], "stop_reason": "end_turn"}),
    ("responses", {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": "hi"}]}]}),
])
def test_other_stop_reasons_change_nothing(api, data):
    assert client(lambda r: httpx.Response(200, json=data), api=api).chat("s", "u") == "hi"


def test_the_chat_api_sends_its_limit_as_max_tokens_and_moves_to_max_completion_tokens_when_told():
    bodies = []

    def handler(req):
        body = json.loads(req.content)
        bodies.append(body)
        if "max_tokens" in body:
            return httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'max_tokens' is not supported "
                                                                  "with this model. Use 'max_completion_tokens' instead."}})
        return reply("hi")
    c = client(handler, max_output_tokens=3000)
    assert c.chat("s", "u") == "hi" and c.chat("s", "u") == "hi"
    assert [("max_tokens" in b, b.get("max_completion_tokens")) for b in bodies] == [(True, None), (False, 3000), (False, 3000)]


def test_each_http_attempt_is_recorded_without_the_key():
    n = itertools.count()

    def handler(req):
        if next(n) == 0:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"answer": "x", "n": 1}'},
                                                      "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 11, "completion_tokens": 4}})
    c = client(handler, max_output_tokens=500)
    c.start_log()
    c.complete_json("s", "u", Out)
    recs = c.take_log()
    assert [(r["seq"], r["status"], r["stop_reason"], r["truncated"], r["repair"]) for r in recs] == [
        (1, 503, None, False, False), (2, 200, "stop", False, False)]
    r = recs[1]
    assert set(r) == {"seq", "sent_at", "elapsed_ms", "url", "model", "status", "error", "stop_reason", "truncated",
                      "repair", "max_output_tokens", "prompt_tokens", "completion_tokens", "request", "response"}
    assert (r["url"], r["model"], r["max_output_tokens"]) == ("/v1/chat/completions", "m", 500)
    assert (r["prompt_tokens"], r["completion_tokens"]) == (11, 4) and r["request"]["messages"][1]["content"] == "u"
    assert json.loads(r["response"])["choices"][0]["finish_reason"] == "stop"
    assert r["elapsed_ms"] >= 0 and r["sent_at"].startswith("20") and recs[0]["response"] == "busy"
    assert "sk-test" not in json.dumps(recs)
    assert c.take_log() == []                                                # taken: cleared


def test_a_network_error_a_cut_off_reply_and_a_repair_are_recorded():
    n = itertools.count()

    def handler(req):
        i = next(n)
        if i == 0:
            raise httpx.ConnectError("refused")
        if i == 1:
            return cut()
        if i == 2:
            return reply('{"answer": "x"}')
        return reply('{"answer": "x", "n": 1}')
    c = client(handler, max_output_tokens=1000)
    c.start_log()
    c.complete_json("s", "u", Out)
    recs = c.take_log()
    assert [(r["status"], r["truncated"], r["repair"], r["max_output_tokens"]) for r in recs] == [
        (None, False, False, 1000), (200, True, False, 1000), (200, False, False, 2000), (200, False, True, 4000)]
    assert recs[0]["error"] == "ConnectError: refused" and recs[0]["response"] is None
    assert recs[1]["stop_reason"] == "length"


def test_nothing_is_recorded_unless_a_log_was_started():
    c = client(lambda r: reply('{"answer": "x", "n": 1}'))
    c.complete_json("s", "u", Out)
    assert c.take_log() == []


def test_a_view_shares_the_log_and_keeps_a_raised_limit_for_the_rest_of_its_try():
    bodies = []

    def handler(req):
        body = json.loads(req.content)
        bodies.append(body["max_tokens"])
        return cut() if body["max_tokens"] < 2000 else reply('{"answer": "x", "n": 1}')
    c = client(handler, max_output_tokens=1000)
    v = c.with_start(1000)
    c.start_log()
    v.complete_json("s", "u", Out)
    v.complete_json("s", "u", Out)
    assert bodies == [1000, 2000, 2000] and len(c.take_log()) == 3
    bodies.clear()
    c.complete_json("s", "u", Out)
    c.complete_json("s", "u", Out)
    assert bodies == [1000, 2000, 1000, 2000] and c.max_output_tokens == 1000     # the shared client keeps its own


def test_a_step_down_learned_in_one_try_holds_for_the_next():
    bodies = []

    def handler(req):
        body = json.loads(req.content)
        bodies.append(body)
        if "max_tokens" in body:
            return httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'max_tokens'. Use "
                                                                  "'max_completion_tokens' instead."}})
        return reply("hi")
    c = client(handler, max_output_tokens=3000)
    assert c.with_start(3000).chat("s", "u") == "hi" and c.with_start(6000).chat("s", "u") == "hi"
    assert [("max_tokens" in b, b.get("max_completion_tokens")) for b in bodies] == [(True, None), (False, 3000), (False, 6000)]


def test_a_step_down_costs_no_attempt():
    n = itertools.count()

    def handler(req):
        i = next(n)
        if i == 0:
            return httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'max_tokens'. Use "
                                                                  "'max_completion_tokens' instead."}})
        return httpx.Response(429) if i < 3 else reply("hi")
    assert client(handler, max_output_tokens=3000).chat("s", "u") == "hi"      # step-down, 429, 429, answer


def test_a_raised_limit_the_server_rejects_is_sent_again_at_the_clients_own_limit():
    bodies = []

    def handler(req):
        body = json.loads(req.content)
        bodies.append(body.get("max_tokens"))
        if (body.get("max_tokens") or 0) > 16384:
            return httpx.Response(400, json={"error": {"message": "max_tokens is too large: 32768. This model supports "
                                                                  "at most 16384 completion tokens."}})
        return cut() if len(bodies) == 2 else reply('{"answer": "x", "n": 1}')
    v = client(handler).with_start(32768)
    with pytest.raises(LlmTruncated):        # sent again with no limit, cut off: no more raising in this call
        v.complete_json("s", "u", Out)
    assert bodies == [32768, None]


@pytest.mark.parametrize("content", [[], None, [{"type": "text", "text": "I can't help with that."}]])
def test_a_refused_request_fails_at_once_without_a_repair(content):
    sent = []

    def handler(req):
        sent.append(req)
        return httpx.Response(200, json={"content": content, "stop_reason": "refusal"})
    c = client(handler, api="messages")
    c.start_log()
    with pytest.raises(LlmError, match="^the model declined the request$"):
        c.complete_json("s", "u", Out)
    assert len(sent) == 1 and c.take_log()[0]["stop_reason"] == "refusal"


# ------------------------------------------------------------------ one reply, whatever it is
def _counted(answer):
    sent = []

    def handler(req):
        sent.append(req)
        return answer(req)
    return sent, handler


def test_once_a_reply_cut_off_is_not_asked_for_again_and_keeps_its_text():
    sent, handler = _counted(lambda r: httpx.Response(200, json={"choices": [
        {"message": {"content": '{"answer": "x'}, "finish_reason": "length"}]}))
    with pytest.raises(LlmTruncated) as e:
        client(handler, max_output_tokens=100).complete_json("s", "u", Out, once=True)
    assert len(sent) == 1 and e.value.text == '{"answer": "x'


def test_once_an_invalid_reply_is_not_repaired_and_keeps_its_text():
    sent, handler = _counted(lambda r: reply("not json"))
    with pytest.raises(LlmInvalid) as e:
        client(handler).complete_json("s", "u", Out, once=True)
    assert len(sent) == 1 and e.value.text == "not json"


@pytest.mark.parametrize(("lost", "says"), [
    (httpx.ReadTimeout, "no reply in time"), (httpx.ReadError, "connection was lost"),
    (httpx.RemoteProtocolError, "connection was lost")])
def test_once_a_reply_that_may_have_been_written_is_not_asked_for_again(lost, says):
    def late(req):
        raise lost("late")
    sent, handler = _counted(late)
    with pytest.raises(LlmError, match=says) as e:
        client(handler).complete_json("s", "u", Out, once=True)
    assert len(sent) == 1 and not isinstance(e.value, LlmUnreachable)


def test_once_a_model_that_was_never_reached_is_tried_again():
    def refused(req):
        raise httpx.ConnectError("refused")
    sent, handler = _counted(refused)
    with pytest.raises(LlmUnreachable):
        client(handler).complete_json("s", "u", Out, once=True)
    assert len(sent) == 3


# ------------------------------------------------------------------ images beside the text
PNGS = (b"\x89PNG\r\n one", b"\x89PNG\r\n two")
REPLIES = {"chat": reply, "responses": responses_reply, "messages": messages_reply}


def _sent(api, images, answers=('{"answer": "x", "n": 1}',), **kw):
    """The raw bodies of one call, and the client that sent them."""
    bodies, left = [], iter(answers)
    c = client(lambda r: bodies.append(r.content) or REPLIES[api](next(left)), api=api, max_output_tokens=500, temperature=0, **kw)
    c.start_log()
    c.complete_json("sys", "user", Out, images)
    return bodies, c


@pytest.mark.parametrize(("api", "text", "image"), [
    ("messages", lambda t: {"type": "text", "text": t},
     lambda b: {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b}}),
    ("chat", lambda t: {"type": "text", "text": t},
     lambda b: {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b}"}}),
    ("responses", lambda t: {"type": "input_text", "text": t},
     lambda b: {"type": "input_image", "image_url": f"data:image/png;base64,{b}"})])
def test_images_are_sent_as_each_api_wants_them(api, text, image):
    """Before the text, each with its number."""
    (raw,), _ = _sent(api, PNGS)
    body, coded = json.loads(raw), [base64.b64encode(p).decode() for p in PNGS]
    user = body["input"][0] if api == "responses" else body["messages"][-1]
    assert user == {"role": "user", "content": [text("Image 1:"), image(coded[0]), text("Image 2:"), image(coded[1]), text("user")]}


@pytest.mark.parametrize(("api", "want"), [
    ("chat", "7a5927ddc902734adcb45cf8ad6dda0142bb3f5bf5ec6e901483aa841dc0e10f"),
    ("responses", "5bff43737d25760ad799f65bfb3c2e693b829c6bca95eb8943734cd52674f79a"),
    ("messages", "d65371862620315034c6065e56af602af42d6f454e04757660fd0647b3838b0b")])
def test_a_request_without_images_is_unchanged(api, want):
    """The hashes were taken before there were images."""
    (raw,), _ = _sent(api, ())
    assert hashlib.sha256(raw).hexdigest() == want


def test_a_kept_reply_is_found_by_its_images_only_when_there_are_any():
    def key(*images):
        return _key("m", Call("p", "t", "n", "d", "sys", Out, images), "user")
    assert key() == "guided_answer:29757febe6f254939403ec79244d9544a6314b8c79820a4b13781355f9ec6e9a"
    assert len({key(), key(PNGS[0]), key(PNGS[1]), key(*PNGS), key(*reversed(PNGS))}) == 5


@pytest.mark.parametrize("api", ["chat", "responses", "messages"])
def test_the_log_holds_no_image(api):
    _, c = _sent(api, PNGS)
    (rec,), coded = c.take_log(), [base64.b64encode(p).decode() for p in PNGS]
    logged = json.dumps(rec)
    assert not any(b in logged for b in coded) and logged.count(f"<image, {len(PNGS[0])} bytes>") == 2 and "Image 2:" in logged
    assert rec["max_output_tokens"] == 500


def test_a_server_that_sends_the_image_back_in_its_refusal_leaves_none_either():
    c = client(lambda r: httpx.Response(422, text=f"bad input: {r.content.decode()}"))
    c.start_log()
    with pytest.raises(LlmError) as e:
        c.complete_json("", "", Out, PNGS)
    kept = json.dumps(c.take_log()) + str(e.value)
    assert not any(base64.b64encode(p).decode() in kept for p in PNGS) and "bad input" in kept


def test_a_repair_shows_the_images_again():
    bodies, _ = _sent("messages", PNGS, ("no", '{"answer": "x", "n": 1}'))
    first, second = (json.loads(b)["messages"][0]["content"] for b in bodies)
    assert first[:4] == second[:4] and "It was invalid" in second[4]["text"]


@pytest.mark.parametrize("echo", [
    lambda b: b, lambda b: b.replace("/", "\\/"),
    lambda b: b.replace("+", "\\u002b").replace("/", "\\u002F").replace("=", "\\u003d"),
    lambda b: b[:40] + "...", lambda b: b[5:300] + "…", lambda b: "\\n".join(b[i:i + 76] for i in range(0, len(b), 76))])
def test_no_echo_of_an_image_stays_in_the_log_however_it_is_written(echo):
    image = b"\x89PNG\r\n\x1a\n" + bytes(i * i % 251 for i in range(3000))
    coded = echo(base64.b64encode(image).decode())
    c = client(lambda r: httpx.Response(422, text=f'{{"error": "bad input: {coded}", "at": "/v1/images"}}'))
    c.start_log()
    with pytest.raises(LlmError) as e:
        c.complete_json("", "", Out, (image,))
    for kept in (c.take_log()[0]["response"], str(e.value)):
        assert "bad input" in kept and not re.search(r"[A-Za-z0-9+/]{30}", kept), kept
    c.start_log()                                                            # without images nothing is taken for one
    with pytest.raises(LlmError):
        c.complete_json("", "", Out)
    assert coded in c.take_log()[0]["response"]


def test_words_in_an_answer_about_images_stay_in_the_log():
    said = json.dumps({"answer": "a/long/path/" * 12 + " and " + "n" * 200, "n": 1})
    c = client(lambda r: reply(said))
    c.start_log()
    c.complete_json("", "", Out, PNGS)
    assert json.loads(c.take_log()[0]["response"])["choices"][0]["message"]["content"] == said


# ------------------------------------------------------------------ the key
KEY = "sk-test/0123\"456789"


@pytest.fixture
def server():
    """A real one, which sends back the headers it got as `answer` makes of them."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            status, body = self.server.answer(self.headers)
            self.send_response(status)
            self.send_header("Content-Length", str(len(body.encode())))
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass
    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, args=(0.01,), daemon=True).start()
    yield http
    http.shutdown()
    http.server_close()


def _answers():
    def said(headers):
        return f"bad key {headers.get('x-api-key') or headers.get('Authorization')}"
    return {"plain": lambda h: (401, said(h)), "json": lambda h: (401, json.dumps({"error": {"message": said(h)}})),
            "json in json": lambda h: (400, json.dumps({"error": json.dumps({"m": said(h)}).replace("/", "\\/")})),
            "odd": lambda h: (200, json.dumps({"said": said(h)})), "down": lambda h: (503, said(h)),
            "a reply": lambda h: (200, json.dumps({"content": [{"type": "text", "text": said(h)}], "stop_reason": said(h)})),
            "odd count": lambda h: (200, json.dumps({"content": [], "usage": {"input_tokens": said(h)}}))}


def _held(e):
    """All that an exception holds and its traceback shows."""
    return "".join(traceback.format_exception(e)) + repr(e) + repr(vars(e))


@pytest.mark.parametrize("answer", _answers())
@pytest.mark.parametrize("key", [KEY + "\n", "  " + KEY + "\r\n", KEY[:9] + "\n" + KEY[9:]])
def test_nothing_holds_the_key(server, answer, key, tmp_path, caplog):
    """The last key can't be sent at all, and the HTTP library's error quotes it (as does its own log, when that is turned on)."""
    caplog.set_level("DEBUG", "codetortoise")
    server.answer, seen = _answers()[answer], []

    def handler(headers, answer=server.answer):
        seen.append(headers.get("x-api-key"))
        return answer(headers)

    server.answer = handler
    store = Store(tmp_path / "t.db")
    rid = store.create_review("t", "u", [1])
    c = LlmClient(f"http://127.0.0.1:{server.server_port}", key, "m", api="messages", retries=0)
    ledger = Ledger(store, LlmBudget())
    with pytest.raises(LlmError) as e:
        ledger.call(c, rid, None, "p", "t", lambda llm: llm.complete_json("s", "u", Out, once=True))
    assert seen == ([] if "\n" in key.strip() else [KEY])
    rows = "".join(str([zlib.decompress(c).decode() if isinstance(c, bytes) else c for c in r.values()])
                   for t in ("llm_calls", "llm_requests") for r in store._all(f"SELECT * FROM {t}"))
    assert "/messages" in rows
    for held in (_held(e.value), rows, failure_text(e.value), caplog.text):
        assert "0123" not in held and "456789" not in held, held


def test_an_empty_key_is_no_key(server):
    seen = []
    server.answer = lambda h: seen.append((h.get("Authorization"), h.get("x-api-key"))) or (400, "no")
    for api in ("chat", "messages"):
        with pytest.raises(LlmError):
            LlmClient(f"http://127.0.0.1:{server.server_port}", " \n", "m", api=api, retries=0).chat("s", "u")
    assert seen == [(None, None)] * 2


@pytest.mark.parametrize("status, error, kind", [
    (401, {"type": "authentication_error"}, "key"), (403, {"type": "permission_error"}, "key"),
    (402, {"type": "billing_error"}, "credit"), (404, {"type": "not_found_error"}, "model"),
    (400, {"type": "invalid_request_error", "message": "prompt is too long"}, "request"),
    (400, {"type": "invalid_request_error", "message": "Your credit balance is too low to use the API."}, "credit"),
    (429, {"type": "rate_limit_error"}, "busy"),
    (429, {"type": "rate_limit_error", "details": {"error_code": "enforced_spend_limit_reached"}}, "credit"),
    (429, {"code": "insufficient_quota", "message": "You exceeded your current quota."}, "credit"),
    (529, {"type": "overloaded_error"}, "overloaded"), (503, {}, "overloaded"), (500, {}, "down"), (502, None, "down")])
def test_what_a_refusal_means(status, error, kind):
    text = "<html>" if error is None else json.dumps({"error": error})
    llm = client(lambda r: httpx.Response(status, text=text))
    with pytest.raises(LlmError, match=f"LLM HTTP {status}") as e:
        llm.chat("s", "u")
    assert (e.value.kind, e.value.unwritten) == (kind, True)
    assert isinstance(e.value, LlmUnreachable if status in (429, 500, 502, 503, 529) else LlmRefused)


@pytest.mark.parametrize("fails, unwritten", [
    (httpx.ConnectError, True), (httpx.ConnectTimeout, True), (httpx.ReadTimeout, False), (httpx.ReadError, False)])
def test_only_what_never_reached_the_model_is_known_to_be_unwritten(fails, unwritten):
    def handler(req):
        raise fails("no", request=req)
    for once in (False, True):
        with pytest.raises(LlmError) as e:
            client(handler).complete_json("s", "u", Out, once=once)
        assert e.value.unwritten is unwritten


@pytest.mark.parametrize("first, status, unwritten", [
    (504, 402, False), (504, 401, False), (None, 402, False), (503, 402, True), (429, 401, True)])
def test_a_refusal_after_a_try_that_the_model_may_have_answered_counts(first, status, unwritten):
    answers = iter([first, status])

    def handler(req):
        if (now := next(answers)) is None:
            raise httpx.ReadTimeout("no", request=req)
        return httpx.Response(now, text="{}")
    with pytest.raises(LlmRefused) as e:
        client(handler).chat("s", "u")
    assert e.value.unwritten is unwritten
