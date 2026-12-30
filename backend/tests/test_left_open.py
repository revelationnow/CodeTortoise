"""A page that is left open hears of what is done elsewhere (spec 2026-12-27-issue-then-solution §3), by the stream of events: that
something is another now, and never what, nor anything that this reader doesn't get."""
import json
import threading
import time

import pytest
from test_guided_build import reviewed  # noqa: F401  (a fixture)
from test_guided_keeping import ANSWER, CL, FIRST, POINT, R, Stops, _points, _slides, again, explained  # noqa: F401

from codetortoise.web import app as web


def _now(svc, who, monkeypatch):
    """What stands there for this reader, as a page that is just opened hears it."""
    monkeypatch.setattr(web, "FOLLOWS", 0.0)
    r = getattr(svc, who).get(R + "/events", params={"follow": "true"})
    [said] = [json.loads(line.removeprefix("data: ")) for line in r.text.splitlines() if line.startswith("data: ")]
    return said["now"]


def _changed(svc, monkeypatch, act):
    """What of it is another for the creator and for a reviewer once `act` was done."""
    was = {who: _now(svc, who, monkeypatch) for who in ("owner", "bob")}
    r = act()
    assert r.status_code in (200, 202), r.text
    return tuple({k for k, v in _now(svc, who, monkeypatch).items() if v != was[who][k]} for who in ("owner", "bob"))


def test_each_hears_of_what_they_get_and_a_reviewer_of_nothing_that_the_creator_settles(again, monkeypatch):  # noqa: F811
    svc = again(Stops(0))
    first = _slides(svc)[FIRST]
    fix, key = _points(first)[POINT], next(p["key"] for p in first["points"] if p["kind"] == "reason")
    scene = next(p["scene"] for p in first["points"] if p["scene"])
    owner, bob = svc.owner, svc.bob

    def say(who, kind, anchor):
        return lambda: who.post(R + "/comments", json={"body": "Is it?", "anchor_kind": kind, "anchor": anchor, "parent_id": None})
    point, reason = f"{R}/points/{fix['key']}", f"{R}/points/{key}"
    drawn = {"do": "remove", "tag": scene["tag"]}
    for act in (lambda: owner.delete(point), lambda: owner.put(point, json={"state": "fine", "text": "So."}),
                lambda: owner.put(reason, json={"state": "fine"}), lambda: owner.delete(reason),
                lambda: owner.put(f"{R}/scenes/{scene['key']}", json=drawn)):
        mine, theirs = _changed(svc, monkeypatch, act)
        assert "slides" in mine and theirs == set()
    on = {"key": fix["key"], "title": fix["title"], "text": fix["what"]}
    assert _changed(svc, monkeypatch, say(owner, "point", on)) == ({"comments"}, set())
    assert _changed(svc, monkeypatch, say(bob, "review", {})) == ({"comments"}, {"comments"})
    assert _changed(svc, monkeypatch, lambda: bob.put(f"{R}/ticks/batch/{first['key']}")) == ({"slides"}, {"slides", "ticks"})
    said = _changed(svc, monkeypatch, lambda: owner.put(f"{R}/reasons/{CL}", json={"text": ANSWER}))
    assert "slides" in said[0] and "slides" in said[1]     # it stands in the issue


def test_it_goes_on_after_the_run_and_ends_by_itself(again, monkeypatch):  # noqa: F811
    svc = again(Stops(0))
    monkeypatch.setattr(web, "FOLLOWS", 3.0)

    def say():
        time.sleep(1.2)
        svc.store.add_comment(1, "owner", "Is it?", "review", {}, None)
    t = threading.Thread(target=say)
    t.start()
    r = svc.bob.get(R + "/events", params={"follow": "true"})
    t.join()
    said = [json.loads(line.removeprefix("data: ")) for line in r.text.splitlines() if line.startswith("data: ")]
    assert len(said) == 2 and said[0]["now"]["comments"] != said[1]["now"]["comments"]
    assert said[0]["now"]["slides"] == said[1]["now"]["slides"]


@pytest.mark.parametrize("follow", [False, True])
def test_it_ends_when_the_review_is_not_shared_any_more(again, monkeypatch, follow):  # noqa: F811
    svc = again(Stops(0))
    if follow:
        monkeypatch.setattr(web, "FOLLOWS", 30.0)
        threading.Timer(1.2, lambda: svc.store.unshare(1)).start()
    began = time.monotonic()
    assert svc.bob.get(R + "/events", params={"follow": str(follow).lower()}).status_code == 200
    assert time.monotonic() - began < 10
