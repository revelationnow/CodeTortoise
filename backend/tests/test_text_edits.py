"""The creator corrects the issue or the solution of a batch by hand: "Edit the text…", Undo and "Put mine back" (spec
2026-12-27-issue-then-solution §5). It is one more version of the text, beside those of test_text_marks.py."""
import json

import pytest
from fastapi.testclient import TestClient
from helpers import shown_to_all
from scripted_llm import READ_TITLES, read_step
from test_answers_at_once import LOGGER, SAID, _back, _cls, _quoting, _still
from test_answers_at_once import _put as _give
from test_answers_at_once import _slides as _by_title
from test_guided_build import _run_again, open_, reviewed  # noqa: F401  (fixtures)
from test_guided_keeping import FIRST as BATCH
from test_guided_keeping import POINT, _points, again, explained  # noqa: F401
from test_guided_making import _idle, _until
from test_guided_reads_at_points import SHORTER, _against, _anew, _reads
from test_scene_marks import _no, _ok, _other_code, _read_anew, _spend, model
from test_text_marks import (  # noqa: F401
    FIRST,
    OTHER,
    TITLE,
    WISH,
    R,
    _ask,
    _changed,
    _do,
    _held,
    _reason,
    _row,
    _text,
    _title,
    server,
)

from codetortoise.guided import marking, rewriting
from codetortoise.guided.blobs import BLOB, SCENES
from codetortoise.guided.model import GuidedRead
from codetortoise.guided.report import render
from codetortoise.llm.client import LlmUnreachable

MINE = {"title": "A long write looked fine", "text": "The caller of `uart_send` heard nothing.\n\nWhat it sent was lost."}
REPLACED = "The code was changed, so your text was replaced."


def _edit(svc, topic="issue", batch="B1", who="owner", **more):
    tag = more.pop("tag", None) or _row(svc, topic, batch)["tag"]
    return getattr(svc, who).put(f"{R}/texts/{batch}/{topic}/words", json={**MINE, "tag": tag, **more})


def _says(t):
    return t["title"], t["what"], t["hit"], t["by"]


HAND = (MINE["title"], "The caller of `uart_send` heard nothing.", "What it sent was lost.", "owner")


def _other(title="Written anew", what=None):
    """Another explanation of the first batch."""
    def says(system, user):
        out = model(system, user)
        if read_step(user) == READ_TITLES[0] and "issue" in out:
            out["issue"]["title"] = title
        return out
    return says


def _explained_anew(svc, answer):
    """The same run, with a model that is asked for everything again."""
    read = svc.store.get_blob(1, BLOB)
    svc.store.replace_blobs(1, [], ["guided_answer:"], {BLOB: read | {"lacks": ["B1"]}})
    _read_anew(svc, answer)


# ------------------------------------------------------------------ in place at once, and taken back
@pytest.mark.parametrize("topic", ["issue", "solution"])
def test_what_the_creator_writes_stands_for_everybody_at_once_under_their_name(server, topic):  # noqa: F811
    before, first, scene = server.bob.get(R + "/slides").content, _text(server, topic), server.store.get_blob(1, SCENES)
    [slide, *_] = server.bob.get(R + "/slides").json()["batches"]
    asked, left = len(server.big.prompts), server.ledger.redraws_left(1)
    _ok(_edit(server, topic))
    for who in ("owner", "bob"):
        assert _says(_text(server, topic, who)) == HAND
    now, row = _text(server, topic), _row(server, topic)
    assert now["tag"] == row["tag"] != first["tag"] and not now["inferred"]
    assert row["undo"] and (row["ready"], row["why"], row["gone"], row["mine"]) == ("", "", "", "")
    assert now["lines"] and now["quotes"] == first["quotes"]
    [after, *_] = server.bob.get(R + "/slides").json()["batches"]
    assert after["key"] == slide["key"] and after["scene"] == slide["scene"] and server.store.get_blob(1, SCENES) == scene
    assert len(server.big.prompts) == asked and server.ledger.redraws_left(1) == left
    _ok(_do(server, "undo", topic))
    assert server.bob.get(R + "/slides").content == before and server.store.text_marks(1) == {}


def test_each_undo_takes_back_one_edit_and_a_text_of_the_ais_is_beneath(server):  # noqa: F811
    _changed(server)
    _ok(_edit(server))
    _ok(_edit(server, title="Once more"))
    for title, by in ((MINE["title"], "owner"), (TITLE, ""), (FIRST["issue"], "")):
        _ok(_do(server, "undo"))
        assert (_title(server), _text(server)["by"]) == (title, by)
    assert not _row(server)["undo"]


def test_it_needs_no_model_and_no_calls(server):  # noqa: F811
    _spend(server, 20)
    server.strong = None
    _ok(_edit(server))
    _ok(_edit(server, "solution"))
    assert _title(server) == _title(server, "solution") == MINE["title"]
    server.big.answer = lambda system, user: LlmUnreachable("no route")
    _ok(_do(server, "undo"))
    assert _title(server) == FIRST["issue"]


def test_saving_the_same_words_saves_nothing(server):  # noqa: F811
    was, read = _text(server), server.store._raw(1, BLOB)
    same = {"title": f" {was['title']} ", "text": f"{was['what']}\n\n{was['hit']}\n"}
    _ok(_edit(server, **same))
    assert server.store._raw(1, BLOB) == read and server.store.text_marks(1) == {}
    _ok(_edit(server))
    mine = _row(server)
    _ok(_edit(server))
    assert _row(server) == mine


def test_an_approval_from_before_it_is_told_to_the_creator(server):  # noqa: F811
    [slide, *_] = server.bob.get(R + "/slides").json()["batches"]
    server.bob.put(f"{R}/ticks/batch/{slide['key']}")
    _ok(_edit(server))
    assert _row(server)["before"] == ["bob"] and _row(server, "solution")["before"] == []
    assert server.bob.get(R + "/slides").json()["batches"][0]["reviewed_by"] == ["bob"]


# ------------------------------------------------------------------ what can be saved
def test_limits_are_the_stored_ones(server):  # noqa: F811
    for wrong in ({"title": ""}, {"title": " \n "}, {"text": ""}, {"text": " \n\n "}, {"title": "x" * 61}, {"text": "x" * 441},
                  {"text": "x" * 220 + "\n\n" + "y" * 221}, {"tag": "x" * 65}):
        assert _edit(server, **wrong).status_code == 422, wrong
    assert "at most 60 characters; this has 61" in _edit(server, title="x" * 61).json()["detail"]
    assert server.store.text_marks(1) == {}
    _ok(_edit(server, title="é" * 60, text="x" * 220 + " \r\n\r\n " + "y" * 220))
    assert (len(_text(server)["what"]), len(_text(server)["hit"])) == (220, 220)
    _ok(_edit(server, text="x" * 440))                     # one field, whose parts nobody has to know
    assert (len(_text(server)["what"]), _text(server)["hit"]) == (440, "")
    _ok(_edit(server, text="One\ntwo\n\nthree  <b>`four`</b>"))
    assert (_text(server)["what"], _text(server)["hit"]) == ("One", "two three <b>`four`</b>")


def test_only_its_creator_edits_it(server):  # noqa: F811
    tag = _row(server)["tag"]
    for open_to_all in (False, True):
        shown_to_all(server, open_to_all)
        assert _edit(server, who="bob", tag=tag).status_code == 403
        assert TestClient(server.app).put(f"{R}/texts/B1/issue/words", json={**MINE, "tag": tag}).status_code == 401
    assert _title(server) == FIRST["issue"]
    assert server.owner.put(f"{R}/texts/B99/issue/words", json={**MINE, "tag": tag}).status_code == 404


def test_a_reviewer_gets_who_wrote_it_and_nothing_of_what_was_there(server):  # noqa: F811
    _changed(server)
    _ok(_edit(server))
    _ok(_ask(server, "Say it in other words."))
    said = "".join(server.bob.get(R + a).text for a in ("", "/slides", "/comments", "/callers", "/ai"))
    for hidden in (FIRST["issue"], TITLE, "Say it in other words", "versions", '"mine"', '"undo"'):
        assert hidden not in said
    assert '"by":"owner"' in said


# ------------------------------------------------------------------ two windows
def test_an_edit_of_a_text_that_is_another_by_now_is_refused_with_that_one(server):  # noqa: F811
    tag = _row(server)["tag"]
    _ok(_edit(server))
    r = _edit(server, tag=tag, title="From the other window")
    assert r.status_code == 409 and "changed meanwhile" in r.json()["detail"]
    now = r.json()["now"]
    assert _says(now) == HAND and now["tag"] == _row(server)["tag"] and _title(server) == MINE["title"]
    _ok(_edit(server, tag=tag))                            # the same words, as from a page that never heard that they had arrived
    _ok(_edit(server, tag=now["tag"], title="From the other window"))
    assert _title(server) == "From the other window"
    _ok(_do(server, "undo"))
    assert _title(server) == MINE["title"]


def test_nothing_takes_the_place_of_a_hand_made_text_that_the_page_did_not_show(server):  # noqa: F811
    _ok(_ask(server))
    tag = _row(server)["tag"]
    _ok(_edit(server))                                     # in another window; what waits goes on waiting
    assert _row(server)["ready"]
    _no(_do(server, "show"), OTHER)
    _no(_do(server, "show", over=tag), OTHER)
    assert _title(server) == MINE["title"]
    _ok(_do(server, "show", over=_row(server)["tag"]))
    assert _says(_text(server))[::3] == (TITLE, "")
    _ok(_do(server, "undo"))
    assert _title(server) == MINE["title"]


def test_an_edit_while_a_text_is_written_stands_and_that_one_waits(open_):  # noqa: F811
    svc, held = _held(open_)
    assert _ask(svc).status_code == 202 and held.reached.wait(30)
    _ok(_edit(svc))
    assert _row(svc)["writing"] and _title(svc) == MINE["title"]
    held.go.set()
    _until(lambda: not _row(svc)["writing"])
    assert _row(svc)["ready"] and _title(svc) == MINE["title"]
    _ok(_do(svc, "show", over=_row(svc)["tag"]))
    assert _title(svc) == TITLE


# ------------------------------------------------------------------ explained anew
@pytest.mark.parametrize("how", ["an answer", "a run", "the explanation alone"])
def test_a_new_explanation_of_the_same_code_waits_beside_it(server, how):  # noqa: F811
    _ok(_edit(server))
    lines = _text(server)["lines"]
    if how == "an answer":
        server.store.replace_blobs(1, [], ["guided_answer:"], {})
        server.big.answer = _other()
        _ok(_reason(server))
        _idle(server.runner)
    elif how == "a run":
        _run_again(server)
        server.store.replace_blobs(1, [], ["guided_answer:"], {})
        _read_anew(server, _other())
    else:
        _explained_anew(server, _other())
    row = _row(server)
    assert _says(_text(server)) == HAND and _text(server)["lines"] == lines and not _text(server)["inferred"]
    assert (bool(row["ready"]), row["undo"], row["gone"], row["mine"], row["asked"]) == (True, True, "", "", "")
    assert "Written anew" not in server.bob.get(R + "/slides").text
    _read_anew(server)                                     # nothing is new since: it goes on waiting
    assert _row(server) == row
    _ok(_do(server, "show", over=row["tag"]))
    assert _says(_text(server))[::3] == ("Written anew", "")
    _ok(_do(server, "undo"))
    assert _says(_text(server)) == HAND
    _ok(_do(server, "undo"))
    assert _title(server) == FIRST["issue"]


def test_one_that_says_what_they_had_before_them_is_not_offered(server):  # noqa: F811
    _ok(_edit(server))
    _explained_anew(server, model)
    assert (_title(server), _row(server)["ready"]) == (MINE["title"], "")
    _explained_anew(server, _other())
    assert _row(server)["ready"]
    _explained_anew(server, _other("Written once more"))   # the newest is the one that waits
    _ok(_do(server, "show", over=_row(server)["tag"]))
    assert _title(server) == "Written once more"
    _ok(_do(server, "undo"))
    _explained_anew(server, model)
    assert _row(server)["ready"] == ""


def test_what_they_asked_for_keeps_waiting_after_a_run_and_goes_with_a_reason(server):  # noqa: F811
    _ok(_edit(server))
    _ok(_ask(server))
    waits = _row(server)["ready"]
    _explained_anew(server, _other())
    assert _row(server)["ready"] == waits and _row(server)["asked"] == WISH
    _ok(_reason(server))
    _idle(server.runner)
    row = _row(server)
    assert _title(server) == MINE["title"] and row["ready"] != waits


def test_after_undo_the_newest_explanation_stands_and_no_older_one_waits(server):  # noqa: F811
    _ok(_edit(server))
    _explained_anew(server, _other())
    _ok(_do(server, "undo"))
    assert _title(server) == FIRST["issue"] and _row(server)["ready"]
    _explained_anew(server, _other("Written once more"))   # nothing by hand stands, so this does, and the older one is past
    assert (_title(server), _row(server)["ready"]) == ("Written once more", "")


def test_a_second_look_changes_no_sentence_of_it(again):  # noqa: F811
    """It takes out a sentence that the creator kept, in the text that the AI writes anew. Theirs stays, word for word."""
    svc = again(_against("Shorter writes go out"))
    was = _anew(svc)["solution"]
    kept = {"title": "Long writes are turned away", "text": f"{was['what']}\n\n{was['hit']}"}
    _ok(_edit(svc, "solution", **kept))

    def judge(system, user):
        out = model(system, user)
        if read_step(user) == "points":
            out["sentences"] = [s | {"right": False} if f"{s['id']} | " in user and SHORTER in next(
                x for x in user.splitlines() if x.startswith(f"{s['id']} | ")) else s for s in out["sentences"]]
        return out
    _explained_anew(svc, judge)
    now = _by_title(svc, "bob")[BATCH]["solution"]
    assert _says(now) == (kept["title"], was["what"], was["hit"], "owner")
    first = svc.store.get_blob(1, BLOB)["chapters"][0]["first"]
    assert SHORTER not in first["solution"]["hit"] and _row(svc, "solution")["ready"]


# ------------------------------------------------------------------ other code
def _changed_code(svc):
    _other_code(svc, lambda text: text.replace("return -2;", "return  -2 ;/* no */"))
    _read_anew(svc)


def test_when_the_code_changed_the_new_text_stands_and_theirs_can_be_put_back(server):  # noqa: F811
    _ok(_edit(server))
    _changed_code(server)
    row = _row(server)
    assert _says(_text(server))[::3] == (FIRST["issue"], "") and (row["gone"], row["undo"]) == (REPLACED, False)
    assert row["mine"] and MINE["title"] not in server.bob.get(R + "/slides").text
    _run_again(server)                                     # it is theirs until they decide
    _read_anew(server)
    assert (_row(server)["gone"], _row(server)["mine"]) == (REPLACED, row["mine"])
    put = {"do": "mine", "tag": row["mine"]}
    assert server.bob.put(f"{R}/texts/B1/issue", json=put).status_code == 403
    _no(server.owner.put(f"{R}/texts/B1/issue", json=put | {"tag": "x"}), "There is no text of yours to put back any more.")
    _ok(server.owner.put(f"{R}/texts/B1/issue", json=put))
    assert _says(_text(server)) == HAND and _text(server)["lines"]
    assert (_row(server)["gone"], _row(server)["mine"], _row(server)["undo"]) == ("", "", True)
    _no(server.owner.put(f"{R}/texts/B1/issue", json=put | {"over": _row(server)["tag"]}),
        "There is no text of yours to put back any more.")
    _run_again(server)
    _read_anew(server)
    assert _says(_text(server)) == HAND
    _ok(_do(server, "undo"))
    assert _title(server) == FIRST["issue"]


def test_asking_the_ai_again_does_not_lose_theirs_and_another_edit_settles_it(server):  # noqa: F811
    _ok(_edit(server))
    _changed_code(server)
    mine = _row(server)["mine"]
    _changed(server)
    assert (_title(server), _row(server)["mine"]) == (TITLE, mine)
    _changed_code(server)
    assert _row(server)["mine"] == mine
    _ok(_edit(server, title="For the new code"))
    assert (_row(server)["mine"], _row(server)["gone"], _title(server)) == ("", "", "For the new code")


def _without_solution(system, user):
    """The model's text goes against the new code, so the batch has none."""
    out = model(system, user)
    if read_step(user) == READ_TITLES[0] and "solution" in out:
        out["solution"] = {"title": "It refuses `no_such_name`", "what": "It calls `no_such_name`.", "hit": "", "cites": ["C1"]}
    return out


def _nothing(system, user):
    """No explanation of the first batch."""
    return LlmUnreachable("no route") if read_step(user) == READ_TITLES[0] else model(system, user)


@pytest.mark.parametrize("answer, topics", [(_without_solution, ["solution"]), (_nothing, ["issue", "solution"])])
def test_theirs_is_told_of_where_the_changed_code_has_no_such_text(server, answer, topics):  # noqa: F811
    for topic in topics:
        _ok(_edit(server, topic))
    _other_code(server, lambda text: text.replace("len > 64", "len > 99"))
    _read_anew(server, answer)
    [slide, *_] = server.owner.get(R + "/slides").json()["batches"]
    before = server.bob.get(R + "/slides").content
    for topic in topics:
        row = _row(server, topic)
        assert slide[topic] is None and row["slide"] == slide["key"]
        assert (row["gone"], row["tag"], row["undo"]) == (REPLACED, "", False) and row["mine"]
    assert MINE["title"].encode() not in before and b"your text" not in before
    for topic in topics:
        put = {"do": "mine", "tag": _row(server, topic)["mine"]}
        assert server.bob.put(f"{R}/texts/B1/{topic}", json=put).status_code == 403
        _ok(server.owner.put(f"{R}/texts/B1/{topic}", json=put))
        for who in ("owner", "bob"):
            assert _says(_text(server, topic, who)) == HAND
        assert (_row(server, topic)["mine"], _row(server, topic)["gone"]) == ("", "")
    assert server.bob.get(R + "/slides").json()["batches"][0]["key"] == slide["key"]     # approvals stay with it
    _run_again(server)                                     # the same code: it stands
    _read_anew(server)
    for topic in topics:
        assert _says(_text(server, topic)) == HAND
        _ok(_edit(server, topic, title="Once more"))
        _ok(_do(server, "undo", topic))
        _ok(_do(server, "undo", topic))                    # there was no text before it: theirs is offered again, not lost
        assert _row(server, topic)["mine"] and (_row(server, topic)["tag"], _row(server, topic)["gone"]) == ("", REPLACED)
    assert server.bob.get(R + "/slides").content == before


def test_words_whose_code_left_the_change_are_kept_for_when_it_is_back(server):  # noqa: F811
    _ok(_edit(server))
    raw, read = server.store.text_marks(1), GuidedRead.model_validate(server.store.get_blob(1, BLOB))
    facts = {b.id: marking._facts(rewriting.gathered(server, 1), server, 1, read, b.id) for b in read.batches}
    left = read.model_copy(update={k: getattr(read, k)[1:] for k in ("batches", "chapters")})
    for b in left.batches:                                 # nor does another batch change its files
        b.files = [f"{f}.other" for f in b.files]
    _, away = rewriting.carrier(left, facts)(raw)
    assert [k.startswith("-") for k in away] == [True] and MINE["title"] in json.dumps(away)
    whole = GuidedRead.model_validate(server.store.get_blob(1, BLOB))
    _, back = rewriting.carrier(whole, facts)(away)
    assert [*back] == ["B1:issue"] and back["B1:issue"]["mine"][0]["topic"]["title"] == MINE["title"]


# ------------------------------------------------------------------ what it rests on, and what is said at points
@pytest.fixture
def two(again):  # noqa: F811
    """The logger's issue, written with an answer on each of two of its changelists; and nobody writes any more."""
    svc = again(_quoting)
    one, other = _cls(svc)[:2]
    _give(svc, one, SAID[0])
    _give(svc, other, SAID[1])
    svc.store.replace_blobs(1, [], ["guided_answer:"], {})
    svc.big.answer = lambda system, user: LlmUnreachable("no route")
    return svc, one, other


def test_an_edit_rests_on_the_reasons_that_are_still_given(two):
    svc, one, other = two
    _back(svc, one, kind="trigger")
    assert _still(svc)[1] == [("B2", "issue")]
    _ok(_edit(svc, batch="B2"))
    assert _says(_by_title(svc, "bob")[LOGGER]["issue"]) == HAND and _still(svc) == ([], [])
    _give(svc, one, SAID[2])                               # which this text wasn't written with
    _back(svc, one, kind="trigger")
    assert _still(svc) == ([], [])
    _back(svc, other, kind="trigger")
    assert _still(svc)[1] == [("B2", "issue")]
    _ok(_edit(svc, batch="B2", title="Without either"))
    assert _still(svc) == ([], [])
    _ok(_do(svc, "undo", batch="B2"))
    assert _still(svc)[1] == [("B2", "issue")]


def test_an_edit_after_a_reason_was_corrected_rests_on_it_as_it_is_now(two):
    svc, one, _ = two
    _give(svc, one, SAID[2])
    assert _still(svc)[1] == [("B2", "issue")]
    _ok(_edit(svc, batch="B2"))
    assert _still(svc) == ([], [])
    _back(svc, one, kind="trigger")
    assert _still(svc)[1] == [("B2", "issue")]


def test_an_edit_of_a_read_from_before_its_reasons_were_kept_does_so_too(two):
    svc, one, _ = two
    read = svc.store.get_blob(1, BLOB)
    for ch in read["chapters"]:
        ch.pop("rests"), ch.pop("rests_again")
    svc.store.put_blob(1, BLOB, read)
    _ok(_edit(svc, batch="B2"))
    assert _still(svc) == ([], [])
    _back(svc, one, kind="trigger")
    assert _still(svc)[1] == [("B2", "issue")]


@pytest.mark.parametrize("anew", [False, True])
def test_a_line_at_a_point_stays_for_a_sentence_left_word_for_word(again, anew):  # noqa: F811
    svc = again(_against("Shorter writes go out"))
    was = _anew(svc)["solution"]
    assert _reads(_by_title(svc)[BATCH]) == [("solution", SHORTER)]
    _ok(_edit(svc, "solution", text=f"The driver refuses them now. {SHORTER}"))
    if anew:
        _explained_anew(svc, _against("Shorter writes go out", then=_other()))
    assert _reads(_by_title(svc)[BATCH]) == [("solution", SHORTER)]
    _ok(_edit(svc, "solution", text="The driver refuses them, with `errors` and `-2`. Shorter writes go out."))
    if anew:                                               # nor does a guess hold it against their words
        _explained_anew(svc, _against("Shorter writes go out", then=_other("Once more")))
    assert _points(_by_title(svc)[BATCH])[POINT]["reads"] == []
    _ok(_do(svc, "undo", "solution"))
    _ok(_do(svc, "undo", "solution"))
    assert _by_title(svc)[BATCH]["solution"]["hit"] == was["hit"] and _reads(_by_title(svc)[BATCH]) == [("solution", SHORTER)]


# ------------------------------------------------------------------ the rest, and what was stored before
def test_the_rest_goes_on_with_it(server):  # noqa: F811
    """The lines, the model's prompts, the report and the text for Swarm."""
    _ok(_edit(server))
    server.big.answer = model
    _ok(_ask(server))
    write = next(p for p in reversed(server.big.prompts) if "THE TEXT TO WRITE AGAIN" in p)
    assert f"\ntitle: {MINE['title']}\n" in write
    read = GuidedRead.model_validate(server.store.get_blob(1, BLOB))
    assert read.chapters[0].issue.by == "owner" and read.chapters[0].first.issue.by == ""


def test_the_report_says_who_wrote_it(server):  # noqa: F811
    _ok(_edit(server))
    read = GuidedRead.model_validate(server.store.get_blob(1, BLOB))
    html = render(read, "A change")
    at = html.index(MINE["title"])
    assert "Edited by owner" in html[at:at + 400] and 'class="ai now"' not in html[at - 60:at]


def test_a_read_and_a_rewrite_stored_before_this_open_as_they_were(server):  # noqa: F811
    def without(x):
        if isinstance(x, dict):
            return {k: without(v) for k, v in x.items() if k not in ("mine",) and (k, v) != ("by", "")}
        return [without(v) for v in x] if isinstance(x, list) else x
    _changed(server)
    _ok(_ask(server, topic="solution"))
    was = [server.owner.get(R + a).content for a in ("/slides", "/scenes")], server.bob.get(R + "/slides").content
    server.store.put_blob(1, BLOB, without(server.store.get_blob(1, BLOB)))
    for key, row in server.store.text_marks(1).items():
        server.store._exec("UPDATE text_marks SET mark=? WHERE key=?", (json.dumps(without(row)), key))
    assert ([server.owner.get(R + a).content for a in ("/slides", "/scenes")], server.bob.get(R + "/slides").content) == was
    _ok(_do(server, "show", "solution"))
    _ok(_edit(server))
    assert _says(_text(server)) == HAND
