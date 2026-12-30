"""What reviewers read of a point, on the pages of both (spec 2026-12-27-issue-then-solution §5, §6): its creator sees that at the
point, and a reviewer gets nothing of it, however the text came about."""
import json
import re

import pytest
from helpers import put_seen
from scripted_llm import read_step
from test_guided_build import reviewed  # noqa: F401  (a fixture)
from test_guided_keeping import FIRST, POINT, R, Stops, _points, _slides, _state, _view, again, explained, model  # noqa: F401
from test_points import ENGINE

from codetortoise.guided.blobs import BLOB, SCENES
from codetortoise.guided.making import start
from codetortoise.llm.client import LlmUnreachable

SHORTER = "Shorter writes go out as before, and each byte is tallied."
TRUE = "A shorter write adds to `tx` for each byte."
OWN = "`uart_send` returns `-2` for a write over 64 bytes."
NEW = {"touches", "instead", "against", "knew", "knew_again", "rests", "rests_again"}


def _against(start_, points=("P1",), text="", cites=(), then=model):
    """The demo's model, whose second look says this of the sentence with these words."""
    def answer(system, user):
        out = then(system, user)
        if read_step(user) == "points" and (at := re.search(rf"^(S\d+) \| (?:title \| )?.*{re.escape(start_)}", user, re.M)):
            out["against"] = [{"id": at[1], "points": [*points], "instead": text, "cites": [*cites]}]
        return out
    return answer


def _anew(svc):
    """The explanation made anew, by the model asked for everything again."""
    svc.store.replace_blobs(1, [BLOB, SCENES], ["guided_answer:"], {})
    for table in ("text_marks", "scene_marks"):
        svc.store._exec(f"DELETE FROM {table}")
    assert start(svc.runner, 1, "owner"), _state(svc)
    return _slides(svc)[FIRST]


def _reads(b):
    return [(r["of"], r["text"]) for r in _points(b)[POINT]["reads"]]


def _nothing_of_it(svc):
    """What a reviewer gets holds no field for it, and no word that only the point has."""
    body = json.dumps(_view(svc, "bob"))
    assert not re.search(r'"(?:reads|touches|instead|taken_out|against)"', body)
    for words in (POINT, "exit status", "nonzero", "Should one long"):
        assert words not in body


@pytest.mark.parametrize("text, now", [(TRUE, TRUE), ("One long line makes the exit status nonzero.", SHORTER), ("", SHORTER)])
def test_the_creator_sees_at_the_point_what_reviewers_read(again, text, now):  # noqa: F811
    svc = again(_against("Shorter writes go out", text=text, cites=["E3"]))
    b = _anew(svc)
    assert _reads(b) == [("solution", now)]
    for who in ("owner", "bob"):
        t = _slides(svc, who)[FIRST]["solution"]
        assert now in f"{t['what']} {t['hit']}" and (SHORTER in t["hit"]) == (now == SHORTER)
    out = [(t["text"], t["instead"]) for t in b["more"]["taken_out"]]
    assert out == ([(SHORTER, TRUE)] if now == TRUE else [])
    _nothing_of_it(svc)


def test_a_look_that_fails_leaves_the_text_and_shows_what_is_nearest(again):  # noqa: F811
    svc = again(lambda system, user: LlmUnreachable("no route") if read_step(user) == "points" else model(system, user))
    b = _anew(svc)
    assert b["solution"]["hit"] == SHORTER and _reads(b) == [("solution", "It adds 1 to `errors` and returns `-2`.")]
    _nothing_of_it(svc)


def test_whatever_became_of_a_point_its_creator_is_told_what_reviewers_read(again):  # noqa: F811
    """The page leaves it out while the point is fine, and has it again at once when that is undone."""
    svc = again(_against("Shorter writes go out"))
    key = _points(_anew(svc))[POINT]["key"]
    assert put_seen(svc.owner, f"{R}/points/{key}", {"state": "fine", "text": ""}).status_code == 200
    assert _reads(_slides(svc)[FIRST]) == [("solution", SHORTER)]


# ------------------------------------------------------------------ a text that the creator had written again
def _own_text(svc, start_="returns `-2` for", topic="solution"):
    """The creator has it written again, and puts that in place. The look at it says that the point goes against it."""
    def writes(system, user):
        out = _against(start_)(system, user)
        if read_step(user) == "rewrite":
            out["text"] |= {"title": "Long writes are turned away", "what": OWN, "hit": ""}
        return out
    svc.big.answer = writes
    tag = _slides(svc)[FIRST][topic]["tag"]
    assert svc.owner.post(f"{R}/texts/B1/{topic}/rewrite", json={"wish": "Shorter.", "tag": tag}).status_code == 202
    return _put(svc, "show", topic)


def _put(svc, do, topic="solution"):
    row = next(t for t in svc.owner.get(R + "/scenes").json()["texts"] if (t["batch"], t["topic"]) == ("B1", topic))
    said = {"tag": row["ready"]} if do == "show" else {"tag": row["tag"], "step": row["step"]}
    r = svc.owner.put(f"{R}/texts/B1/{topic}", json={"do": do, **said})
    assert r.status_code == 200, (r.text, row)
    return _slides(svc)[FIRST]


def test_a_text_that_the_creator_had_written_again_only_has_its_line(again):  # noqa: F811
    svc = again(_against("Shorter writes go out"))
    _anew(svc)
    b = _own_text(svc)
    assert b["solution"]["what"] == OWN and _reads(b) == [("solution", OWN)]
    _nothing_of_it(svc)
    b = _put(svc, "undo")
    assert _reads(b) == [("solution", SHORTER)]
    _nothing_of_it(svc)


def test_no_later_look_changes_it(again):  # noqa: F811
    """The explanation is made anew, with another text that the look puts right. The creator's stays, word for word."""
    svc = again()
    _anew(svc)
    _own_text(svc)

    def other(system, user):
        out = _against("Shorter writes go out", text=TRUE, cites=["E3"])(system, user)
        if read_step(user) == FIRST:
            out["solution"]["title"] = "Writes over 64 bytes are refused"
        return out
    svc.big.answer = other
    read = svc.store.get_blob(1, BLOB)
    svc.store.replace_blobs(1, [], ["guided_answer:"], {BLOB: read | {"lacks": ["B1"]}})
    assert start(svc.runner, 1, "owner"), _state(svc)
    first = svc.store.get_blob(1, BLOB)["chapters"][0]["first"]["solution"]
    assert first["title"] == "Writes over 64 bytes are refused" and first["hit"].endswith(TRUE)
    b = _slides(svc)[FIRST]
    assert b["solution"]["what"] == OWN and _reads(b) == [("solution", OWN)]
    _nothing_of_it(svc)


# ------------------------------------------------------------------ the end of an animation
def test_the_end_of_an_animation_that_a_point_goes_against_is_at_the_point_too(again):  # noqa: F811
    asked = []

    def judge(system, user):
        out = model(system, user)
        if "THE SCENE TO CHECK:" in user:
            asked.append(user)
            out["against"] = ["P1", "P7"]
        return out
    svc = again(judge)
    b = _anew(svc)
    assert _reads(b) == [("animation", b["scene"]["scene"]["now"]["steps"][-1]["text"])]
    told = {"WHAT STILL GOES WRONG" in u: "WHAT THE CHANGE'S CREATOR IS TOLD" in u for u in asked}
    assert told == {False: True, True: False}              # the scene of a point is about it anyway
    was = svc.bob.get(R + "/slides").json()["batches"][0]["scene"]
    assert was["scene"] == b["scene"]["scene"] | {"confirm": []}
    _nothing_of_it(svc)


# ------------------------------------------------------------------ what was stored before this
def _without(x):
    if isinstance(x, dict):
        return {k: _without(v) for k, v in x.items() if k not in NEW}
    return [_without(v) for v in x] if isinstance(x, list) else x


def test_a_read_from_before_this_is_read_and_paid_for_no_more(again):  # noqa: F811
    svc = again(Stops(None))
    for blob in (BLOB, SCENES):
        svc.store.put_blob(1, blob, _without(svc.store.get_blob(1, blob)))
    was = {who: _view(svc, who) for who in ("owner", "bob")}
    assert all(p["reads"] == [] for b in was["owner"]["batches"] for p in b["points"])
    start(svc.runner, 1, "owner")
    assert svc.big.answer.answered == [] and {who: _view(svc, who) for who in was} == was


# ------------------------------------------------------------------ "Read from the code."
def _answer(svc, text=None):
    r = put_seen(svc.owner, f"{R}/reasons/104", {"text": text}) if text else \
        svc.owner.delete(f"{R}/reasons/104", params={"kind": "trigger"})
    assert r.status_code == 202, r.text


def _rewrite(svc, topic):
    b = _slides(svc)[ENGINE]
    batch = next(t["batch"] for t in svc.owner.get(R + "/scenes").json()["texts"] if t["slide"] == b["key"])
    said = {"wish": "Shorter.", "tag": b[topic]["tag"]}
    assert svc.owner.post(f"{R}/texts/{batch}/{topic}/rewrite", json=said).status_code == 202
    row = next(t for t in svc.owner.get(R + "/scenes").json()["texts"] if (t["batch"], t["topic"]) == (batch, topic))
    assert svc.owner.put(f"{R}/texts/{batch}/{topic}", json={"do": "show", "tag": row["ready"]}).status_code == 200
    return batch


def _inferred(svc):
    return _slides(svc, "bob")[ENGINE]["issue"]["inferred"]


def test_an_issue_written_again_with_an_answer_known_never_says_it_was_read_from_the_code(again):  # noqa: F811
    svc = again(Stops(None))
    assert _inferred(svc)
    _answer(svc, "Users asked.")
    batch = _rewrite(svc, "issue")
    assert not _inferred(svc)
    _answer(svc)
    assert not _inferred(svc)
    row = next(t for t in svc.owner.get(R + "/scenes").json()["texts"] if (t["batch"], t["topic"]) == (batch, "issue"))
    svc.owner.put(f"{R}/texts/{batch}/issue", json={"do": "undo", "tag": row["tag"], "step": row["step"]})
    assert _inferred(svc)                                  # the first text was told without it


def test_an_issue_written_again_without_an_answer_goes_on_saying_so(again):  # noqa: F811
    svc = again(Stops(None))
    _rewrite(svc, "issue")
    assert _inferred(svc)
    _answer(svc, "Users asked.")
    assert _inferred(svc)


def test_an_untouched_issue_goes_on_saying_so_when_the_solution_is_written_again(again):  # noqa: F811
    svc = again(Stops(None))
    _answer(svc, "Users asked.")
    assert _inferred(svc)
    _rewrite(svc, "solution")
    assert _inferred(svc)
