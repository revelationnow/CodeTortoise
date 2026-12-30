"""What a review's creator does with the texts of a batch, the issue and the solution: "Write it again…", "Show it" and Undo (spec
2026-12-27-issue-then-solution §5)."""
import json
import re
import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient
from helpers import make_app, put_seen, shown_to_all
from scripted_llm import READ_TITLES, ScriptedLlm, read_step
from test_guided_build import _run_again, open_, reviewed  # noqa: F401  (fixtures)
from test_guided_making import Held, Inline, _idle, _until, answered
from test_scene_marks import _no, _ok, _other_code, _read_anew, _redraw, _served, _spend, model

from codetortoise.guided import making, rewriting
from codetortoise.guided.blobs import BLOB, SCENES, STATE
from codetortoise.guided.model import GuidedRead
from codetortoise.llm.client import LlmError, LlmRefused, LlmUnreachable
from codetortoise.llm.ledger import REDRAWS
from codetortoise.pipeline import JobRunner
from codetortoise.store import Store

R = "/api/reviews/1"
OTHER = "This text has changed meanwhile. Look at it again."
WRITING = "It is being written. Wait until that is done."
UNTRUE = "The code shown says otherwise, so this text stays."
SPENT = "This review has used its AI calls for changing animations and texts."
UNKNOWN = "Nothing shown here says that. If you know it, give it as a reason under Your points."
WRONG = "The new text was not right when it was checked, so this text stays."
WISH = "Say it in shorter words."
TITLE = "Say it in shorter words"
FIRST = {"issue": "Every write looked like a success", "solution": "Long writes are refused and counted"}


@pytest.fixture
def server(open_):  # noqa: F811
    return _served(open_(answered))


def _row(svc, topic="issue", batch="B1"):
    return next(t for t in svc.owner.get(R + "/scenes").json()["texts"] if (t["batch"], t["topic"]) == (batch, topic))


def _text(svc, topic="issue", who="bob", n=0):
    return getattr(svc, who).get(R + "/slides").json()["batches"][n][topic]


def _title(svc, topic="issue", who="bob", n=0):
    return _text(svc, topic, who, n)["title"]


def _ask(svc, wish=WISH, topic="issue", batch="B1", tag=None):
    tag = _row(svc, topic, batch)["tag"] if tag is None else tag
    return svc.owner.post(f"{R}/texts/{batch}/{topic}/rewrite", json={"wish": wish, "tag": tag})


def _do(svc, do, topic="issue", batch="B1", **more):
    row = _row(svc, topic, batch)
    said = {"tag": row["ready"]} if do == "show" else {"tag": row["tag"], "step": row["step"]}
    return svc.owner.put(f"{R}/texts/{batch}/{topic}", json={"do": do, **said, **more})


def _changed(svc, wish=WISH, topic="issue", batch="B1"):
    _ok(_ask(svc, wish, topic, batch))
    return _ok(_do(svc, "show", topic, batch))


def _says(svc, answer):
    """What the model says to a text that is to be written again; `answer` gets what it would say."""
    def says(system, user):
        out = model(system, user)
        return answer(user, out) if read_step(user) == "rewrite" else out
    svc.big.answer = says


def _judges(svc, verdict):
    """What the second look says of the rewritten text, and of nothing else."""
    def says(system, user):
        out = model(system, user)
        if read_step(user) == "points" and '"problem" is true' in user:
            out["sentences"] = [s | verdict for s in out["sentences"]]
        return out
    svc.big.answer = says


# ------------------------------------------------------------------ written again, shown, and taken back
@pytest.mark.parametrize("topic", ["issue", "solution"])
def test_a_text_is_written_again_waits_and_is_put_in_place_for_everybody(server, topic):
    first, scene = _text(server, topic), server.store.get_blob(1, SCENES)
    before = server.bob.get(R + "/slides").content
    r = _ask(server, topic=topic)
    assert r.status_code == 202 and server.bob.get(R + "/slides").content == before
    row = _row(server, topic)
    assert (row["asked"], bool(row["ready"]), row["undo"], row["writing"], row["why"]) == (WISH, True, False, False, "")
    _ok(_do(server, "show", topic))
    assert _title(server, topic) == _title(server, topic, "owner") == TITLE
    now = _text(server, topic)
    assert now["tag"] == row["ready"] == _row(server, topic)["tag"] and now["lines"] and now["what"] == first["what"]
    assert _row(server, topic)["ready"] == "" and _row(server, topic)["undo"]
    assert server.store.get_blob(1, SCENES) == scene       # the animation isn't changed by it
    _no(_do(server, "show", topic, tag="x"), "There is no new text any more.")
    _ok(_do(server, "undo", topic))
    assert server.bob.get(R + "/slides").content == before and server.store.text_marks(1) == {}
    _no(_do(server, "undo", topic), "There is nothing to take back.")


def test_what_people_said_and_marked_on_the_batch_stays(server):
    """They know the batch by its slide's key, which goes by the text that the read was made with."""
    [slide, *_] = server.bob.get(R + "/slides").json()["batches"]
    server.bob.put(f"{R}/ticks/batch/{slide['key']}")
    before = _text(server)
    _changed(server)
    assert (now := server.bob.get(R + "/slides").json()["batches"][0])["key"] == slide["key"]
    assert now["reviewed_by"] == ["bob"] and slide["scene"] == now["scene"]
    assert before["title"] not in server.bob.get(R + "/slides").text                       # and it says nothing of the one before
    _run_again(server)
    _read_anew(server, model)
    assert server.bob.get(R + "/slides").json()["batches"][0]["key"] == slide["key"] and _title(server) == TITLE


def test_an_approval_from_before_the_text_that_stands_is_told_to_the_creator_alone(server):
    [slide, *_] = server.bob.get(R + "/slides").json()["batches"]
    tick = f"{R}/ticks/batch/{slide['key']}"
    server.bob.put(tick)
    server.store.set_tick(1, "owner", "batch", slide["key"])                               # the creator's own is no approval
    assert _row(server, "solution")["before"] == []
    _changed(server, topic="solution")
    assert (_row(server, "solution")["before"], _row(server)["before"]) == (["bob"], [])     # the other text is the one they saw
    assert '"before"' not in json.dumps([b["reviewed_by"] for b in server.bob.get(R + "/slides").json()["batches"]])
    server.bob.delete(tick)
    server.bob.put(tick)
    assert _row(server, "solution")["before"] == []
    _changed(server, "Say more.", topic="solution")
    assert _row(server, "solution")["before"] == ["bob"]
    _ok(_do(server, "undo", topic="solution"))
    assert _row(server, "solution")["before"] == []        # the one that they approved stands again


def test_a_question_in_an_older_thread_goes_out_with_the_text_that_stands(server):
    server.llm = ScriptedLlm(lambda system, user: {"action": "answer", "text": "It is so.", "cites": ["N1"]}, "small")
    [slide, *_] = server.bob.get(R + "/slides").json()["batches"]
    words = f"The issue: {FIRST['issue']}"
    anchor = {"key": slide["key"], "title": slide["title"], "text": words}
    c = server.bob.post(R + "/comments", json={"body": "Is it?", "anchor_kind": "batch", "anchor": anchor}).json()
    _changed(server)
    ask = {"body": "@tortoise why?", "anchor_kind": "batch", "anchor": anchor}
    for more in ({"parent_id": c["id"]}, {}):              # in the thread, and from a box that was open since before
        r = server.bob.post(R + "/comments", json=ask | more)
        assert r.status_code == 200, r.text
        _idle(server.runner)
        prompt = server.llm.prompts[-1]
        assert f"THE COMMENT IS ABOUT: The issue: {TITLE}" in prompt and FIRST["issue"] not in prompt
    assert server.bob.get(R + "/comments").json()[0]["anchor"]["text"] == words              # which they wrote it on


def test_each_undo_takes_back_one_rewrite(server):
    _changed(server, "First words.")
    _changed(server, "Second words.")
    assert _title(server) == "Second words"
    _ok(_do(server, "undo"))
    assert _title(server) == "First words" and _row(server)["undo"]
    _ok(_do(server, "undo"))
    assert _title(server) == FIRST["issue"] and not _row(server)["undo"]


def test_a_new_text_may_cite_code_of_a_file_that_no_slide_names(server, monkeypatch):
    """The slides then name a file more, and one less after Undo."""
    of = type(rewriting.gathered(server, 1))
    real = of.facts

    def facts(*args, **kw):
        f = real(*args, **kw)
        return f.model_copy(update={"behind": [*f.behind, f.behind[0].model_copy(update={"id": "H9", "path": "service/other.c"})]})
    monkeypatch.setattr(of, "facts", facts)
    before = server.bob.get(R + "/slides").json()
    _says(server, lambda user, out: {"why_not": "", "text": out["text"] | {"cites": [*out["text"]["cites"], "H9"]}})
    _changed(server)
    now = server.bob.get(R + "/slides").json()
    assert now["files"].keys() - before["files"].keys() == {"service/other.c"} and _title(server) == TITLE
    _ok(_do(server, "undo"))
    assert server.bob.get(R + "/slides").json()["files"] == before["files"]


def test_the_two_texts_of_a_batch_are_apart(server):
    _changed(server, "First words.")
    _ok(_ask(server, "Other words.", "solution"))
    assert (_title(server), _title(server, "solution")) == ("First words", FIRST["solution"])
    _ok(_do(server, "undo"))
    _ok(_do(server, "show", "solution"))
    assert (_title(server), _title(server, "solution")) == (FIRST["issue"], "Other words")


def test_the_same_facts_go_with_both_texts_and_the_wish_as_data(server):
    _ok(_ask(server, "Say why.\nTHE BATCH: none"))
    write, look = server.big.prompts[-2:]
    assert "\n> Say why.\n> THE BATCH: none" in write and f"\ntitle: {FIRST['issue']}\n" in write
    assert FIRST["solution"] in write and "CODE OF THE BATCH (C" in write and "It is no source" in write
    assert "Say why.\n" not in look and "The solution, on the new code" not in look and "What the batch is called" not in look
    for sent in ("CODE OF THE BATCH (C", "in its author's words", "K1 |"):                 # what README says of both calls
        assert sent in write and sent in look
    rests = re.search(r"It rests on (.*):", look)[1].split(", ")
    uncited = {*re.findall(r"^([HL]\d+) \|", look, re.M)} - {*rests}
    assert uncited and uncited <= {*re.findall(r"^([HL]\d+) \|", write, re.M)}               # the other code, too
    calls = server.ledger.usage(1)["calls"][-2:]
    assert [(c["purpose"], c["target"], c["outcome"]) for c in calls] == [("rewrite_text", "B1", "ok")] * 2
    assert server.ledger.redraws_left(1) == 18


# ------------------------------------------------------------------ held to the truth
def _with(**changes):
    return lambda user, out: {"why_not": "", "text": out["text"] | changes}


@pytest.mark.parametrize("answer, why", [
    (lambda user, out: {"why_not": "untrue", "text": None}, UNTRUE),
    (lambda user, out: {"why_not": "unknown", "text": None}, UNKNOWN),
    (lambda user, out: {"why_not": "problem", "text": None},
     "That is about a problem in the new code, which reviewers aren't told of here. So this text stays."),
    (_with(what="The driver called `flush_all` first."), WRONG),
    (_with(what="It took 4096 bytes at once."), WRONG),
    (_with(what='The author said "nobody ever needed any limit here".'), WRONG),
    (_with(what="Support complained about lost lines."), WRONG),
    (_with(cites=["C99"]), WRONG),
    (lambda user, out: {"why_not": "", "text": {"title": FIRST["issue"], "what": out["text"]["what"], "hit": out["text"]["hit"],
                                                "cites": out["text"]["cites"]}}, "The AI wrote the same again."),
    (lambda user, out: {}, "The AI gave no answer that can be used."),
    (lambda user, out: LlmError("half an answer"), "The AI gave no answer that can be used."),
    (lambda user, out: LlmUnreachable("down"), "The AI can't be reached."),
    (lambda user, out: LlmUnreachable("LLM HTTP 529", "overloaded"), "The AI was overloaded: try again later."),
    (lambda user, out: LlmRefused(402, "for sk-1"),
     "The AI account has no credit left: ask whoever runs this server."),
    (lambda user, out: 1 / 0, "The AI gave no answer that can be used."),
])
def test_what_is_not_so_is_not_written(server, answer, why):
    _says(server, answer)
    before = server.bob.get(R + "/slides").content
    _ok(_ask(server, "It is wrong."))
    row = _row(server)
    assert (row["why"], row["ready"], row["writing"], row["asked"]) == (why, "", False, "It is wrong.")
    assert len(row["short"]) <= 45 and not row["short"].endswith(".") and bool(row["short"]) == (why != UNKNOWN and ":" not in why)
    assert server.bob.get(R + "/slides").content == before


@pytest.mark.parametrize("verdict, why", [
    ({"right": False}, WRONG), ({"invented": True}, WRONG), ({"problem": True}, WRONG),
    ({"id": "S99"}, "The AI gave no answer that can be used.")])
def test_a_second_look_that_finds_it_wrong_keeps_it_away(server, verdict, why):
    """And doesn't say it as if the wish were at fault."""
    _judges(server, verdict)
    _ok(_ask(server))
    assert (_row(server)["why"], _row(server)["ready"], _title(server)) == (why, "", FIRST["issue"])


def test_what_only_the_wish_says_counts_for_nothing(server):
    """A name and a number that the creator wrote, and nobody shows."""
    for wish, what in (("Say that `drain_all` lost them.", "`drain_all` lost every byte."),
                       ("Say that 9000 got lost.", "It lost 9000.")):
        _says(server, _with(what=what))
        _ok(_ask(server, wish))
        assert _row(server)["why"] == WRONG


def test_a_text_too_long_is_cut_as_at_the_first_writing(server):
    _says(server, _with(title="A title that goes on and on, well past what there is room for on a slide", what="It sent all. " * 3))
    _changed(server)
    t = _text(server)
    assert len(t["title"]) <= 60 and t["what"].count(".") == 2


def test_no_wish_or_a_long_one_is_refused(server):
    for wish in ("", "  ", "x" * 301):
        assert _ask(server, wish).status_code == 422
    assert server.owner.post(f"{R}/texts/B1/issue/rewrite", json={"wish": "x"}).status_code == 422      # of which text?
    assert server.owner.put(f"{R}/texts/B1/issue", json={"do": "show"}).status_code == 422
    assert server.owner.put(f"{R}/texts/B1/headline", json={"do": "show", "tag": "x"}).status_code == 422


# ------------------------------------------------------------------ the calls
def test_the_20_calls_are_shared_with_the_animations(server):
    assert "rewrite_text" in REDRAWS
    _spend(server, 18)
    _ok(_ask(server))
    assert server.ledger.redraws_left(1) == 0
    asked = len(server.big.prompts)
    _no(_ask(server), SPENT)
    assert len(server.big.prompts) == asked and _row(server)["ready"]
    _ok(_do(server, "show"))
    _ok(_do(server, "undo"))


def test_one_call_left_is_too_few(server):
    _spend(server, 19)
    asked = len(server.big.prompts)
    _no(_ask(server), SPENT)
    assert len(server.big.prompts) == asked


def _held(open_, **kw):  # noqa: F811
    held = Held(model, lambda system, user: read_step(user) == "rewrite")
    return _served(open_(held, **kw), JobRunner), held


BUSY = "The AI calls that are left are kept for what the AI is doing now. Try again when that is done."


def test_what_is_under_way_keeps_its_calls(open_):  # noqa: F811
    svc, held = _held(open_, scenes_per_review=48)
    _spend(svc, 15)                                        # 5 left: a text and 3 more, too few for an animation
    assert _ask(svc).status_code == 202 and held.reached.wait(30)
    _no(_redraw(svc, "Slower."), BUSY)
    _spend(svc, 2)
    _no(_ask(svc, topic="solution"), BUSY)
    held.go.set()
    _until(lambda: not _row(svc)["writing"])
    assert _row(svc)["ready"]


def test_a_text_that_never_comes_costs_two_calls_at_most(server):
    for answer in (_with(what="It called `flush_all`."), lambda user, out: LlmError("no"), lambda user, out: out):
        left = server.ledger.redraws_left(1)
        _says(server, answer)
        _ok(_ask(server))
        assert left - server.ledger.redraws_left(1) <= rewriting.CALLS == 2


def test_without_a_strong_model_nothing_is_written_and_the_rest_works(server):
    _changed(server)
    _ok(_ask(server))
    server.strong = None
    assert server.owner.get(R + "/scenes").json()["writes"] is False
    _no(_ask(server), "No texts are written here now.")
    _ok(_do(server, "undo"))
    assert _title(server) == FIRST["issue"]


# ------------------------------------------------------------------ one at a time, and only what is on the screen
def test_one_at_a_time_and_nobody_else_hears_of_it(open_):  # noqa: F811
    svc, held = _held(open_)
    _until(lambda: all(j["status"] != "running" for j in svc.runner.ai_jobs[1]))   # one works out the callers at its end
    asks = ["", "/slides", "/ai", "/comments", "/callers"]

    def heard():
        return [svc.bob.get(R + a).text for a in asks]
    for open_to_all in (True, False):
        shown_to_all(svc, open_to_all)
        before = heard()
        if open_to_all:
            assert _ask(svc).status_code == 202 and held.reached.wait(30)
        assert _row(svc)["writing"] and heard() == before
        _no(_ask(svc, "Other words."), WRITING)
        _no(_do(svc, "undo"), WRITING)
        _no(_do(svc, "show", tag="x"), WRITING)
    held.go.set()
    _until(lambda: not _row(svc)["writing"])
    assert heard() == before and WISH not in "".join(before)
    _ok(_do(svc, "show"))
    after = svc.bob.get(R + "/ai").text
    assert "rewrite" not in after and '"text"' not in after and _title(svc) == TITLE


def test_what_is_not_on_the_screen_is_not_acted_on(server):
    """A second window did something meanwhile."""
    tag = _row(server)["tag"]
    _ok(_ask(server))
    waits = _row(server)["ready"]
    _ok(_ask(server, "Other words."))
    _no(_do(server, "show", tag=waits), OTHER)
    assert _do(server, "show", tag="").status_code == 422
    assert _title(server) == FIRST["issue"]
    _ok(_do(server, "show"))
    _no(_ask(server, tag=tag), OTHER)
    _no(_do(server, "undo", tag=tag), OTHER)
    _no(_do(server, "undo", step="x"), OTHER)
    _no(_do(server, "undo", tag="x", batch="B1"), OTHER)
    assert server.owner.put(f"{R}/texts/B99/issue", json={"do": "undo", "tag": tag}).status_code == 404
    assert _title(server) == "Other words"


def test_a_new_request_takes_the_place_of_a_waiting_text(server):
    _ok(_ask(server))
    _ok(_ask(server, "Say what is untrue."))
    row = _row(server)
    assert (row["ready"], row["why"], row["asked"]) == ("", UNTRUE, "Say what is untrue.")


# ------------------------------------------------------------------ restarts, runs and reads
def test_a_restart_ends_the_writing_and_keeps_what_waits(open_):  # noqa: F811
    svc, held = _held(open_)
    _ask(svc)
    assert held.reached.wait(30)
    make_app(svc, Inline(svc))
    row = _row(svc)
    assert (row["writing"], row["why"]) == (
        False, "The server was started again before the text was written. Ask for it once more.")
    held.go.set()
    _until(lambda: all(j["status"] != "running" for j in svc.runner.ai_jobs[1]))
    assert _row(svc)["why"] == row["why"] and _title(svc) == FIRST["issue"]
    _ok(_ask(svc))
    _until(lambda: not _row(svc)["writing"])
    make_app(svc, Inline(svc))
    assert _row(svc)["ready"]


def _other(system, user):
    """Another explanation."""
    out = model(system, user)
    if read_step(user) == READ_TITLES[0] and "issue" in out:
        out["issue"]["title"] = "Written anew"
    return out


@pytest.mark.parametrize("shown", [True, False])
def test_it_stays_over_a_new_read_of_the_same_lines(server, shown):
    _changed(server) if shown else _ok(_ask(server))
    text = _text(server)
    _run_again(server)
    assert server.bob.get(R + "/slides").status_code != 200
    _no(server.owner.put(f"{R}/texts/B1/issue", json={"do": "show", "tag": "x"}),
        "There is no explanation at the moment. The new text waits for the next one.")
    server.store._exec("DELETE FROM blobs WHERE key LIKE 'guided_answer:%'")
    _read_anew(server, _other)
    if shown:
        assert _text(server) == text and _row(server)["undo"]
        _ok(_do(server, "undo"))
        assert _title(server) == FIRST["issue"]            # exactly the text before
    else:
        assert _title(server) == "Written anew" and _row(server)["ready"]
        _ok(_do(server, "show"))
        assert _title(server) == TITLE
        _ok(_do(server, "undo"))
        assert _title(server) == "Written anew"


@pytest.mark.parametrize("shown", [True, False])
def test_it_ends_when_a_line_of_the_batch_changes_and_the_creator_is_told(server, shown):
    _changed(server) if shown else _ok(_ask(server))
    _other_code(server, lambda text: text.replace("return -2;", "return  -2 ;/* no */"))
    _read_anew(server)
    row = _row(server)
    assert (_title(server), row["ready"], row["undo"]) == (FIRST["issue"], "", False)
    assert row["gone"] == ("The code was changed, so your rewritten text is gone." if shown else
                           "The code was changed, so the new text you asked for is gone.")
    assert "rewritten" not in server.bob.get(R + "/slides").text
    _ok(_ask(server))
    assert _row(server)["gone"] == ""
    _read_anew(server)
    assert _row(server)["ready"]


def test_it_stays_when_lines_only_move(server):
    _changed(server)
    line = _text(server)["lines"][0]["line"]
    load = server.source.load

    def lower(cls):
        cs = load(cls)
        for t in (t for f in cs.files if f.local.endswith("uart.c") for t in (f, *f.per_cl)):
            t.before, t.after = ("/* one more */\n\n" + x for x in (t.before, t.after))
        return cs
    server.source.load = lower
    _run_again(server)
    _read_anew(server)
    assert _title(server) == TITLE and _row(server)["undo"]
    assert _text(server)["lines"][0]["line"] == line + 2


def test_it_goes_with_its_batch_when_the_batches_change_places(server):
    """A new read has them under other ids, in another order."""
    _changed(server)

    def turned(system, user):
        out = model(system, user)
        return {"batches": out["batches"][::-1]} if read_step(user) == "batches" else out
    server.store._exec("DELETE FROM blobs WHERE key LIKE 'guided_answer:%'")
    read = GuidedRead.model_validate(server.store.get_blob(1, BLOB))
    server.store.put_blob(1, BLOB, read.model_dump(mode="json") | {"lacks": ["batches"]})         # so they are asked for again
    order = [*range(1, 4), 0]
    was = server.store.text_marks
    from codetortoise.guided import build
    real = build.make_batches

    def moved(*args):
        batches, notes = real(*args)
        batches = [batches[i] for i in order]
        for n, b in enumerate(batches, 1):
            b.id = f"B{n}"
        return batches, notes
    build.make_batches = moved
    try:
        _read_anew(server, turned)
    finally:
        build.make_batches = real
    assert _title(server, n=3) == TITLE and _title(server, n=0) != TITLE and [*was(1)] == ["B4:issue"]
    assert read.batches[0].id == "B1" and _row(server, batch="B4")["undo"]
    _ok(_do(server, "undo", batch="B4"))
    assert _title(server, n=3) == FIRST["issue"]


def _reason(svc, text="A field unit hung."):
    return put_seen(svc.owner, R + "/reasons/101", {"text": text})


@pytest.mark.parametrize("shown, rerun", [(True, False), (False, False), (True, True), (False, True)])
def test_a_new_reason_for_its_batch_ends_it_and_the_creator_is_told(server, shown, rerun):
    for batch in ("B1", "B4"):                             # the other batch is of another changelist
        _changed(server, batch=batch) if shown else _ok(_ask(server, batch=batch))
    if rerun:
        _run_again(server)
        _read_anew(server)
    cl = next(c["cl"] for c in server.bob.get(R + "/slides").json()["batches"][0]["changelists"])
    _ok(server.owner.put(f"{R}/reasons/{cl}", json={"text": "A field unit hung."}))
    _idle(server.runner)
    row = _row(server)
    assert (_title(server), row["ready"], row["undo"]) == (FIRST["issue"], "", False)
    assert row["gone"] == ("You gave a reason, so this batch was explained anew, and your rewritten text is gone." if shown else
                           "You gave a reason, so this batch was explained anew, and the new text you asked for is gone.")
    assert row["asked"] == WISH                            # to be read, and sent again
    other = _row(server, batch="B4")
    assert other["undo"] == shown and bool(other["ready"]) == (not shown) and other["gone"] == ""


def test_a_new_read_while_it_is_written_finds_its_batch(open_):  # noqa: F811
    svc, held = _held(open_)
    _ask(svc)
    assert held.reached.wait(30)
    _read_anew(svc)
    assert _row(svc)["writing"]
    held.go.set()
    _until(lambda: not _row(svc)["writing"])
    assert _row(svc)["ready"]
    _ok(_do(svc, "show"))
    assert _title(svc) == TITLE and _text(svc)["lines"]


def test_a_read_that_comes_between_looking_and_asking_is_looked_at(server, monkeypatch):
    """The batch has another place in it."""
    real, came = rewriting.own_lines, []

    def own(*args):
        if not came:
            came.append(True)
            raw = server.store.get_blob(1, BLOB)
            raw["batches"][0]["id"], raw["batches"][3]["id"] = "B4", "B1"
            raw["chapters"][0]["batch"], raw["chapters"][3]["batch"] = "B4", "B1"
            server.store.put_blob(1, BLOB, raw)
        return real(*args)
    monkeypatch.setattr(rewriting, "own_lines", own)
    r = _ask(server)
    assert came
    _no(r, OTHER)
    assert server.store.text_marks(1) == {}


def test_show_it_while_the_animations_are_made_costs_them_nothing(open_):  # noqa: F811
    from test_guided_making import DRAWS
    svc = _served(open_(model, scenes_per_review=48), JobRunner)
    _until(lambda: making.state_of(svc, 1).scenes == "ready")
    _ask(svc)
    _until(lambda: _row(svc)["ready"])
    held = Held(model, lambda system, user: system in DRAWS)
    svc.store.replace_blobs(1, [SCENES], ["guided_answer:"], {})               # the same text would keep its own
    svc.big.answer = held
    assert making.start(svc.runner, 1, "owner") and held.reached.wait(30)
    _ok(_do(svc, "show"))
    held.go.set()
    _idle(svc.runner)
    assert _title(svc) == TITLE and making.state_of(svc, 1).scenes == "ready" and svc.store.get_blob(1, STATE)["why"] == ""


def test_what_breaks_the_work_does_not_stay_writing(server, monkeypatch):
    monkeypatch.setattr(rewriting, "gathered", lambda svc, rid: 1 / 0)
    _ok(_ask(server))
    assert (_row(server)["writing"], _row(server)["why"]) == (
        False, "Something went wrong while it was written; the server's log says what.")


def test_a_batch_without_an_explanation_has_none_to_write_again(open_):  # noqa: F811
    def unexplained(system, user):
        return LlmError("no") if read_step(user) == READ_TITLES[0] else model(system, user)
    svc = _served(open_(unexplained))
    assert {t["batch"] for t in svc.owner.get(R + "/scenes").json()["texts"]} == {"B2", "B3", "B4"}
    r = svc.owner.post(f"{R}/texts/B1/issue/rewrite", json={"wish": "x", "tag": "x"})
    _no(r, "this text isn't there any more", 404)


def test_it_waits_while_its_batch_has_no_explanation(server):
    _changed(server)

    def unexplained(system, user):
        return LlmError("no") if read_step(user) == READ_TITLES[0] else model(system, user)
    for answer, title in ((unexplained, None), (model, TITLE)):
        server.store.replace_blobs(1, [BLOB], ["guided_answer:"], {})          # there is none from before to keep
        _read_anew(server, answer)
        assert (_text(server) or {"title": None})["title"] == title


def test_a_database_without_the_table_gets_it(server, tmp_path):
    server.store._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    path = tmp_path / "old.db"
    shutil.copy(server.store.path, path)
    db = sqlite3.connect(path)
    db.execute("DROP TABLE text_marks")
    db.commit()
    db.close()
    store = Store(path)
    assert store.text_marks(1) == {} and rewriting.after_restart(store) == 0
    store._db.close()


# ------------------------------------------------------------------ the wall
def test_all_of_it_is_the_creators(server):
    _ok(_ask(server))
    tag, nobody, asked = _row(server)["ready"], TestClient(server.app), len(server.big.prompts)
    for open_to_all, says in ((False, "Only the review's creator sees this."), (True, "owner only")):
        shown_to_all(server, open_to_all)
        for method, path, body in (("PUT", "/texts/B1/issue", {"do": "show", "tag": tag}), ("GET", "/scenes", None),
                                   ("POST", "/texts/B1/issue/rewrite", {"wish": "x", "tag": tag})):
            _no(server.bob.request(method, R + path, json=body), says, 403)
            assert nobody.request(method, R + path, json=body).status_code == 401
    assert len(server.big.prompts) == asked and _title(server) == FIRST["issue"]


def test_no_answer_to_a_reviewer_tells_of_a_text_that_waits_or_failed(server):
    asks = ["", "/slides", "/comments", "/callers", "/ai"]
    before = {o: (shown_to_all(server, o), [server.bob.get(R + a).text for a in asks])[1] for o in (True, False)}
    for wish in (WISH, "Say what is untrue."):
        _ok(_ask(server, wish))
        for o in (True, False):
            shown_to_all(server, o)
            assert [server.bob.get(R + a).text for a in asks] == before[o]
    _changed(server)
    assert "tag" in _text(server) and json.dumps(WISH)[1:-1] not in "".join(server.bob.get(R + a).text for a in asks)


