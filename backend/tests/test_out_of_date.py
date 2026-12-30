"""What somebody does on a page that is out of date never replaces what was done meanwhile without a word (spec
2026-12-27-issue-then-solution §5): the server refuses it and tells what stands there."""
import threading

import pytest
from test_answers_at_once import MESSAGE, _quotes
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_keeping import ANSWER, CL, FIRST, POINT, R, Stops, _points, _slides, again, explained  # noqa: F401
from test_points import FIRST as DISPUTE
from test_points import LOGGER, _demo, _served


def _point(svc, title=POINT, batch=FIRST):
    return next(p for p in _slides(svc)[batch]["points"] if p["title"] == title)


def _reason(svc):
    return next(p for p in _slides(svc)[FIRST]["points"] if p["kind"] == "reason")


def _settle(svc, p, state, was, text=""):
    return svc.owner.put(f"{R}/points/{p['key']}", json={"state": state, "text": text, "was": was})


def _answer(svc, text, was, cl=CL, **more):
    return svc.owner.put(f"{R}/reasons/{cl}", json={"text": text, "was": was, **more})


def test_a_reason_given_on_a_page_that_is_out_of_date_is_refused_with_the_one_that_stands(again):  # noqa: F811
    svc = again(Stops(0))
    was = _reason(svc)
    assert was["sign"] == ""
    assert _answer(svc, ANSWER, "").status_code == 202
    now = _reason(svc)
    for sent in ({"was": was["sign"]}, {}):                 # a page from before it could be told says nothing of what it shows
        r = svc.owner.put(f"{R}/reasons/{CL}", json={"text": "Another.", **sent})
        assert r.status_code == 409 and "meanwhile" in r.json()["detail"]
        assert {k: r.json()["now"][k] for k in ("key", "state", "by", "said", "sign")} == {
            "key": now["key"], "state": "answered", "by": "owner", "said": ANSWER, "sign": now["sign"]}
    assert [q[0] for q in _quotes(_slides(svc, "bob")[FIRST])] == [ANSWER]
    assert _answer(svc, ANSWER, "").status_code == 202     # the same again, as from a page that never heard that it had arrived
    assert _answer(svc, "Another.", now["sign"]).status_code == 202                   # who has read it decides
    assert [q[0] for q in _quotes(_slides(svc, "bob")[FIRST])] == ["Another."]


def test_an_answer_is_known_by_the_same_where_it_stands(again):  # noqa: F811
    """The creator changes it, or takes it back, in the issue too."""
    svc = again(Stops(0))
    _answer(svc, ANSWER, "")
    [q] = [q for q in _slides(svc, "bob")[FIRST]["issue"]["quotes"] if q["by"]]
    assert q["sign"] == _reason(svc)["sign"] != ""
    _answer(svc, "Another.", q["sign"])
    r = svc.owner.delete(f"{R}/reasons/{CL}", params={"kind": "trigger", "was": q["sign"]})
    assert r.status_code == 409 and r.json()["now"]["said"] == "Another."
    assert len(svc.store.reasons_given(1)) == 1
    ok = svc.owner.delete(f"{R}/reasons/{CL}", params={"kind": "trigger", "was": r.json()["now"]["sign"]})
    assert ok.status_code == 202 and _reason(svc)["sign"] == ""
    gone = _answer(svc, "Another, changed.", r.json()["now"]["sign"])                 # taken back meanwhile
    assert gone.status_code == 409 and gone.json()["now"] == {**gone.json()["now"], "state": "open", "said": "", "sign": ""}


def test_nothing_to_add_and_a_reason_never_replace_each_other(again):  # noqa: F811
    svc = again(Stops(0))
    p = _reason(svc)
    assert _settle(svc, p, "fine", "").status_code == 200
    r = _answer(svc, ANSWER, "")
    assert r.status_code == 409 and r.json()["now"]["state"] == "fine" and svc.store.reasons_given(1) == []
    assert svc.owner.delete(f"{R}/points/{p['key']}", params={"was": r.json()["now"]["sign"]}).status_code == 200
    assert _answer(svc, ANSWER, "").status_code == 202
    r = _settle(svc, p, "fine", "")
    assert r.status_code == 409 and (r.json()["now"]["state"], r.json()["now"]["said"]) == ("answered", ANSWER)


def test_so_is_what_was_decided_at_a_point(again):  # noqa: F811
    svc = again(Stops(0))
    p = _point(svc)
    assert p["state"] == "fixing" and p["sign"]
    r = _settle(svc, p, "fine", "", "It ends anyway.")
    assert r.status_code == 409 and r.json()["now"] == {k: r.json()["now"][k] for k in r.json()["now"]} | {
        "key": p["key"], "state": "fixing", "by": "owner", "sign": p["sign"]}
    assert _point(svc)["state"] == "fixing"
    r = _settle(svc, p, "fine", p["sign"], "It ends anyway.")
    assert r.status_code == 200 and r.json()["sign"] == _point(svc)["sign"] != p["sign"]
    assert _settle(svc, p, "fine", "", "It ends anyway.").status_code == 200         # sent twice
    r = svc.owner.delete(f"{R}/points/{p['key']}", params={"was": p["sign"]})
    assert r.status_code == 409 and r.json()["now"]["said"] == "It ends anyway."
    assert _point(svc)["state"] == "fine"


def test_and_an_answer_about_the_words_of_a_message(open_):  # noqa: F811
    svc = _served(open_(_demo({LOGGER: {"disputes": [DISPUTE]}})))
    key = _point(svc, MESSAGE, LOGGER)["key"]
    assert _answer(svc, "Nearly.", "", 103, point=key).status_code == 202
    for how in ({"point": key}, {"message": DISPUTE["quote"]}):
        r = _answer(svc, "No.", "", 103, **how)
        assert r.status_code == 409 and r.json()["now"]["said"] == "Nearly."


@pytest.mark.parametrize("what", ["reason", "point"])
def test_of_two_at_once_one_is_refused(again, what):  # noqa: F811
    svc = again(Stops(0))
    p = _reason(svc) if what == "reason" else _point(svc)
    if p["sign"]:
        assert svc.owner.delete(f"{R}/points/{p['key']}", params={"was": p["sign"]}).status_code == 200
    got, start = [], threading.Barrier(2)

    def one(n):
        start.wait()
        r = _answer(svc, f"Reason {n}.", "") if what == "reason" else _settle(svc, p, "fine", "", f"Reason {n}.")
        got.append(r.status_code)
    both = [threading.Thread(target=one, args=(n,)) for n in (1, 2)]
    [t.start() for t in both]
    [t.join() for t in both]
    assert sorted(got) == [202 if what == "reason" else 200, 409]


def test_undo_keeps_why_it_was_fine(again):  # noqa: F811
    """Pressed again, it stands in the box; nobody has to write it twice."""
    svc = again(Stops(0))
    p = _point(svc)
    assert p["note"] == ""
    _settle(svc, p, "fine", p["sign"], "It ends anyway.")
    r = svc.owner.delete(f"{R}/points/{p['key']}", params={"was": _point(svc)["sign"]})
    assert (r.json()["state"], r.json()["said"], r.json()["note"]) == ("open", "", "It ends anyway.")
    assert _point(svc)["note"] == "It ends anyway." and "ends anyway" not in svc.bob.get(R + "/slides").text
    r = _settle(svc, p, "fine", "")
    assert (r.json()["said"], r.json()["note"]) == ("", "It ends anyway.")           # it is offered, not said
    _settle(svc, p, "fine", r.json()["sign"], "Nobody calls it.")
    assert _points(_slides(svc)[FIRST])[POINT]["note"] == ""
