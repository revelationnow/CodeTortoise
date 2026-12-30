"""What a review's creator does with its animations: "Use this", Remove, "Change something", "Another idea", "Animate it" and Undo
(spec 2026-12-27-issue-then-solution §5)."""
import json
import shutil
import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient
from helpers import make_app, shown_to_all
from scripted_llm import READ_TITLES, read_step, scene_answer
from test_guided_build import _run_again, _with_text, lacking, open_, reviewed  # noqa: F401  (fixtures)
from test_guided_making import DRAWS, Held, Inline, _idle, _login, _until, answered

from codetortoise.guided import build, making, marking
from codetortoise.guided import scenes as scenes_of
from codetortoise.guided.blobs import BLOB, SCENES
from codetortoise.guided.making import start, state_of
from codetortoise.guided.model import GuidedRead
from codetortoise.llm.client import LlmError, LlmRefused, LlmUnreachable
from codetortoise.llm.ledger import REDRAWS, REDRAWS_PER_REVIEW
from codetortoise.pipeline import JobRunner
from codetortoise.scenes import check
from codetortoise.store import Store

R = "/api/reviews/1"
POINT = "One long line fails the whole program"
GONE = "this animation isn't there any more"
SPENT = "This review has used its AI calls for changing animations and texts."


def model(system, user):
    """The demo's read, with an animation of its first batch."""
    return scene_answer(user) if system in DRAWS else answered(system, user)


@pytest.fixture
def server(open_):  # noqa: F811
    return _served(open_(model, scenes_per_review=48))


def _served(svc, runner=Inline):
    svc.runner = runner(svc)
    _read_anew(svc)
    svc.store.share(1)
    svc.app = make_app(svc, svc.runner)
    svc.owner, svc.bob = _login(svc.app, "owner"), _login(svc.app, "bob")
    return svc


def _read_anew(svc, answer=None):
    """The review is explained again, from the replies that are kept where nothing else is asked."""
    if answer is not None:
        svc.big.answer = answer
    assert start(svc.runner, 1, "owner")
    _idle(svc.runner)


def _told(svc):
    """What the creator's page is told, by the point; "": the first batch."""
    v = svc.owner.get(R + "/scenes").json()
    first = svc.bob.get(R + "/slides").json()["batches"][0]["key"]
    return {s["point"]: s for s in v["scenes"] if s["slide"] == first}


def _seen(svc, who="bob"):
    """The first batch's animation as somebody gets it."""
    return getattr(svc, who).get(R + "/slides").json()["batches"][0]["scene"]


def _name(svc, who="bob"):
    return (_seen(svc, who) or {"scene": {"name": None}})["scene"]["name"]


def _key(svc):
    return next(s["key"] for s in svc.store.get_blob(1, SCENES) if s["batch"] == "B1" and not s["point"])


def _do(svc, do, key=None, **more):
    return svc.owner.put(f"{R}/scenes/{key or _key(svc)}", json={"do": do, **more})


def _redraw(svc, wish="", key=None):
    return svc.owner.post(f"{R}/scenes/{key or _key(svc)}/redraw", json={"wish": wish})


def _show(svc, key=None, point="", **more):
    """The creator presses "Show it"."""
    return _do(svc, "show", key or _told(svc)[point]["key"], **more)


def _changed(svc, wish="", key=None, point=""):
    """Drawn again, and put in place."""
    _ok(_redraw(svc, wish, key))
    return _ok(_show(svc, key, point))


def _animated(svc):
    """The point has its first drawing."""
    key = _point(svc)["key"]
    _ok(_animate(svc))
    return _ok(_show(svc, point=key))


def _none_kept(svc):
    svc.store._exec("DELETE FROM blobs WHERE key LIKE 'guided_answer:%'")


def _point(svc):
    return next(p for b in svc.owner.get(R + "/slides").json()["batches"] for p in b["points"] if p["title"] == POINT)


def _animate(svc, key=None):
    return svc.owner.post(f"{R}/points/{key or _point(svc)['key']}/scene")


def _ok(r):
    assert r.is_success, r.text
    return r.json()


def _no(r, says, status=409):
    assert (r.status_code, r.json()["detail"]) == (status, says)


# ------------------------------------------------------------------ "Use this", Remove and Undo
def test_use_this_puts_the_creators_name_on_it_for_everybody(server):
    assert _seen(server)["by"] == "" and {k: v for k, v in _told(server)[""].items() if k not in ("key", "slide", "tag")} == {
        "point": "", "state": "", "by": "", "wish": "", "undo": False, "step": "", "drawing": False, "ready": "", "asked": "",
        "why": "", "short": ""}
    _ok(_do(server, "use", tag=_told(server)[""]["tag"]))
    assert (_seen(server)["by"], _seen(server, "owner")["by"]) == ("owner", "owner")
    assert (_told(server)[""]["state"], _told(server)[""]["undo"]) == ("used", True)
    assert server.owner.get(R + "/slides?as=reviewer").content == server.bob.get(R + "/slides").content
    _ok(_do(server, "use"))                                # pressed twice
    _ok(_do(server, "undo"))
    assert _seen(server)["by"] == "" and _told(server)[""]["state"] == "" and server.store.scene_marks(1) == {}
    _no(_do(server, "undo"), "There is nothing to take back.")


def test_a_drawing_that_the_creator_did_not_see_is_not_confirmed(server):
    tag = _told(server)[""]["tag"]
    _changed(server, "Slower.")
    _no(_do(server, "use", tag=tag), "This animation has changed meanwhile. Look at it again.")
    assert _seen(server)["by"] == "" and _ok(_do(server, "use", tag=_told(server)[""]["tag"]))


def test_the_same_picture_over_other_code_is_not_confirmed_unseen(server):
    """A line that the batch didn't write was changed, and the model drew the same: the page had the old line beside it."""
    was, old = _told(server)[""], _seen(server)
    first, *rest = server.store.get_blob(1, SCENES)
    n = next(n for n, r in enumerate(first["rows"]) if r["old"] is not None and r["new"] is not None)
    first["rows"][n]["text"] += " /* other */"
    server.store.put_blob(1, SCENES, [first, *rest])
    now = _seen(server)
    assert now["scene"] == old["scene"] and now["rows"] != old["rows"]
    assert now["tag"] == _told(server)[""]["tag"] != old["tag"] == was["tag"]
    for do in ("use", "remove"):
        _no(_do(server, do, tag=old["tag"], step=was["step"]), "This animation has changed meanwhile. Look at it again.")
    assert _seen(server)["by"] == "" and _ok(_do(server, "use", tag=now["tag"]))


def test_a_removed_animation_is_none_to_a_reviewer_and_comes_back(server):
    before, key = _seen(server), _key(server)
    said = {"key": server.bob.get(R + "/slides").json()["batches"][0]["key"], "act": "now", "step": 1,
            "text": before["scene"]["now"]["steps"][1]["text"]}
    _ok(server.bob.post(R + "/comments", json={"body": "Is it 64?", "anchor_kind": "scene", "anchor": said}))
    _ok(_do(server, "use"))
    _ok(_do(server, "remove"))
    assert _seen(server) is None and _told(server)[""]["state"] == "removed" and _told(server)[""]["undo"]
    assert server.bob.get(R).json()["guided"]["scenes"] == "none"
    [c] = server.bob.get(R + "/comments").json()
    assert (c["gone"], c["anchor"]["text"]) == (True, said["text"])
    _ok(_do(server, "remove", key))
    _no(_do(server, "use", key), "There is no animation. Undo its removal first.")
    _no(_redraw(server, "Slower.", key), "There is no animation to change.")
    _ok(_do(server, "undo", key))
    assert _seen(server) == before | {"by": "owner"}                                # confirmed, as it was
    assert server.bob.get(R).json()["guided"]["scenes"] == "ready"
    assert not server.bob.get(R + "/comments").json()[0]["gone"]


def test_no_such_animation(server):
    for r in (_do(server, "use", "scene-" + "0" * 20), _redraw(server, "x", "scene-" + "0" * 20), _animate(server, "point-1")):
        _no(r, "this animation isn't there any more", 404)
    assert _do(server, "burn").status_code == 422 and _redraw(server, "x" * 301).status_code == 422


# ------------------------------------------------------------------ drawn again
def test_a_wish_gives_a_second_version_and_undo_brings_back_the_first(server):
    first = _seen(server)
    _ok(_do(server, "use"))
    r = _redraw(server, "Show both.\nTHE SCENE TO DRAW AGAIN: none")
    _ok(_show(server))
    assert r.status_code == 202 and "\n> Show both.\n> THE SCENE TO DRAW AGAIN: none\n" in server.big.prompts[-2]       # as data
    assert (_seen(server)["scene"]["name"], _seen(server)["by"]) == ("Show both.", "")                # never confirmed by itself
    row = _told(server)[""]
    assert (row["state"], row["wish"], row["undo"], row["drawing"], row["why"]) == (
        "redrawn", "Show both.\nTHE SCENE TO DRAW AGAIN: none", True, False, "")
    assert row["key"] == first["key"] and "It is another picture." not in server.owner.get(R + "/scenes").text      # its own words
    _ok(_do(server, "undo"))
    assert _seen(server) == first | {"by": "owner"}


def test_another_idea_asks_for_a_different_way_each_time(server):
    for n in (1, 2):
        _changed(server)
        assert "ASKS FOR ANOTHER IDEA" in server.big.prompts[-2] and _name(server) == "Another idea"
        assert server.ledger.redraws_left(1) == REDRAWS_PER_REVIEW - 2 * n           # no kept reply: that is the one they had
        _ok(_do(server, "undo"))
    assert _name(server) == "A long write"


@pytest.mark.parametrize("answer, why", [
    (lambda user: {"changed": "The code forbids it.", "scene": None}, "The AI found no true way to show that."),
    (lambda user: LlmUnreachable("down"), "The AI can't be reached."),
    (lambda user: LlmUnreachable("LLM HTTP 429", "busy"), "The AI got too many requests: try again later."),
    (lambda user: LlmRefused(401, "for sk-1"), "The AI's key wasn't accepted: ask whoever runs this server."),
    (lambda user: LlmError("half an answer"), "The AI gave no answer that can be used."),
    (lambda user: {"changed": "", "scene": scene_answer("" + READ_TITLES[0])["scene"]}, "The AI drew the same again."),
    (lambda user: 1 / 0, "The new drawing was not right when it was checked."),
    (None, "The new drawing was not right when it was checked."),
])
def test_a_redraw_that_fails_says_why_and_keeps_the_old_one(server, answer, why):
    if answer is not None:
        server.big.answer = lambda system, user: answer(user) if "THE SCENE TO DRAW AGAIN:" in user else model(system, user)
    first = server.bob.get(R + "/slides").content
    _ok(_redraw(server, "Show what is untrue."))
    row = _told(server)[""]
    if answer is not None and why.startswith("The new drawing was"):
        assert row["why"] and "ZeroDivision" not in row["why"]
    else:
        assert row["why"] == why
    assert (row["state"], row["drawing"]) == ("", False) and server.bob.get(R + "/slides").content == first
    _ok(_do(server, "use"))
    assert _told(server)[""]["why"] == ""                  # what they do next is not about that any more


def test_a_drawing_that_breaks_the_work_does_not_stay_drawing(server, monkeypatch):
    monkeypatch.setattr(marking, "gathered", lambda svc, rid: 1 / 0)
    _ok(_redraw(server, "Slower."))
    row = _told(server)[""]
    assert (row["drawing"], row["why"]) == (False, "Something went wrong while it was drawn; the server's log says what.")


def _held(open_, at):  # noqa: F811
    """A server on which the drawing that somebody asks for waits."""
    held = Held(model, lambda system, user: at in user)
    svc = open_(held, scenes_per_review=48)
    return _served(svc, JobRunner), held


def test_one_at_a_time_and_nobody_else_hears_of_it(open_):  # noqa: F811
    svc, held = _held(open_, "THE SCENE TO DRAW AGAIN:")
    asks = [R, R + "/slides", R + "/ai", R + "/events", R + "/comments", R + "/callers"]

    def heard():
        return [svc.bob.get(a).text for a in asks if not a.endswith("events")]
    for open_to_all in (True, False):                      # a review of before tells everybody more, but not this
        shown_to_all(svc, open_to_all)
        before = heard()
        if open_to_all:
            assert _redraw(svc, "Slower.").status_code == 202 and held.reached.wait(30)
        assert _told(svc)[""]["drawing"] and heard() == before
        _no(_redraw(svc, "Faster."), "It is being drawn. Wait until that is done.")
        for do in ("use", "remove", "undo"):
            _no(_do(svc, do), "It is being drawn. Wait until that is done.")
    assert _name(svc) == "A long write"
    held.go.set()
    _until(lambda: not _told(svc)[""]["drawing"])
    assert _name(svc) == "A long write" and heard()[:2] == before[:2]
    _ok(_show(svc))
    assert _name(svc) == "Slower."
    after = svc.bob.get(R + "/ai").text
    assert "scene" not in after.replace('"scenes":null', "") and "redraw" not in after and '"pipeline"' in after
    assert svc.bob.get(R + "/ai").json()["by_person"] == json.loads(before[2])["by_person"]


def test_a_restart_ends_what_was_being_drawn_and_says_so(open_):  # noqa: F811
    svc, held = _held(open_, "THE SCENE TO DRAW AGAIN:")
    _redraw(svc, "Slower.")
    assert held.reached.wait(30)
    make_app(svc, Inline(svc))
    row = _told(svc)[""]
    assert (row["drawing"], row["why"]) == (
        False, "The server was started again before the drawing was done. Ask for it once more.")
    held.go.set()                                          # the old one is for nobody now
    _until(lambda: all(j["status"] != "running" for j in svc.runner.ai_jobs[1]))
    assert _name(svc) == "A long write" and _told(svc)[""]["why"] == row["why"]


# ------------------------------------------------------------------ a finished drawing waits for its creator
def test_a_finished_drawing_is_nobodys_until_its_creator_shows_it(server):
    asks = ("", "/slides", "/comments", "/callers", "/ai")
    _ok(_do(server, "use"))
    for open_to_all in (False, True):
        shown_to_all(server, open_to_all)
        before = [server.bob.get(R + a).text for a in asks]
        _ok(_redraw(server, "Slower."))
        assert [server.bob.get(R + a).text for a in asks] == before
        assert server.owner.get(R + "/slides?as=reviewer").content == server.bob.get(R + "/slides").content
    shown_to_all(server, False)
    row = _told(server)[""]
    assert (row["state"], row["by"], row["asked"], bool(row["ready"])) == ("used", "owner", "Slower.", True)
    assert "at once" not in server.owner.get(R + "/scenes").text                     # what it shows is told when it stands
    _no(_show(server, tag="another"), "This animation has changed meanwhile. Look at it again.")
    _ok(_show(server, tag=row["ready"]))
    assert (_name(server), _seen(server)["by"]) == ("Slower.", "")
    assert _seen(server)["tag"] == row["ready"] == _told(server)[""]["tag"]
    row = _told(server)[""]
    assert (row["state"], row["wish"], row["ready"], row["undo"]) == ("redrawn", "Slower.", "", True)
    _no(_show(server), "There is no new drawing any more.")
    _ok(_do(server, "undo"))
    assert (_name(server), _seen(server)["by"]) == ("A long write", "owner")


def test_a_waiting_drawing_outlasts_a_restart_and_what_is_done_with_the_present_one(server):
    _ok(_redraw(server, "Slower."))
    make_app(server, Inline(server))
    for do in ("use", "undo", "remove"):
        _ok(_do(server, do, _told(server)[""]["key"]))
        assert _told(server)[""]["ready"], do
    _ok(_show(server))
    assert _name(server) == "Slower."
    _ok(_do(server, "undo"))
    assert _seen(server) is None and _told(server)[""]["state"] == "removed"


def test_a_new_request_takes_the_place_of_a_waiting_drawing(server):
    _ok(_redraw(server, "Slower."))
    _ok(_redraw(server, "Faster."))
    assert _told(server)[""]["asked"] == "Faster." and len(server.store.scene_requests(1)) == 1
    _ok(_redraw(server, "Show what is untrue."))
    row = _told(server)[""]
    assert (row["ready"], row["asked"], bool(row["why"])) == ("", "Show what is untrue.", True)


@pytest.mark.parametrize("stand", [True, False])
@pytest.mark.parametrize("point", [False, True])
def test_a_waiting_drawing_goes_on_waiting_while_its_lines_stand(server, point, stand):
    at = _point(server)["key"] if point else ""
    _ok(_animate(server) if point else _redraw(server, "Slower."))
    server.cfg.llm.budget.scenes_per_review = 0
    # a line that the drawing shows; one that the point itself rests on would end the point
    _other_code(server, lambda text: "/* one more */\n" + text if stand else text.replace("    int i;\n", "    int i = 0;\n"))
    _read_anew(server)
    row = _told(server)[at]
    if stand:
        assert row["ready"]
        _ok(_show(server, point=at))
        assert (_point(server)["scene"] if point else _seen(server))["rows"][0]["new"] == 14
    else:
        assert (row["ready"], row["why"], row["short"]) == (
            "", "The code was changed, so the new drawing isn't right any more.", "The code was changed")
        _no(_show(server, at or "scene-" + "0" * 20), "There is no new drawing any more." if point else GONE, 409 if point else 404)


def test_undo_takes_back_only_the_step_that_was_seen(server):
    """A second window took back what its user never saw."""
    first = _told(server)[""]
    _ok(_do(server, "use", tag=first["tag"], step=first["step"]))
    used = _told(server)[""]
    _ok(_do(server, "remove", tag=used["tag"], step=used["step"]))
    for tag in ("", used["tag"]):
        _no(_do(server, "undo", used["key"], tag=tag, step=used["step"]),
            "This animation has changed meanwhile. Look at it again.")
    assert _told(server)[""]["state"] == "removed"
    _ok(_do(server, "undo", used["key"], step=_told(server)[""]["step"]))
    assert _told(server)[""] == used


def test_a_failure_is_also_told_in_short(server):
    _ok(_redraw(server, "Show what is untrue."))
    row = _told(server)[""]
    assert row["short"] == "The new drawing was wrong" and row["asked"] == "Show what is untrue."
    assert all(len(short) <= 40 and not short.endswith(".") for short in marking.SHORT.values())


def test_a_database_without_the_tables_gets_them(server, tmp_path):
    """One of before this, and one of its first version, whose requests had no drawing."""
    server.store._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for table in (None, "CREATE TABLE scene_requests(review_id INTEGER, key TEXT, job TEXT, state TEXT, why TEXT NOT NULL "
                        "DEFAULT '', PRIMARY KEY(review_id, key))"):
        path = tmp_path / f"{bool(table)}.db"
        shutil.copy(server.store.path, path)
        db = sqlite3.connect(path)
        for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='scene_marks'").fetchall():
            db.execute(f"DROP TRIGGER {t}")
        db.execute("DROP TABLE scene_marks")
        db.execute("DROP TABLE scene_requests")
        if table:
            db.execute(table)
            db.execute("INSERT INTO scene_requests VALUES(1, 'k', 'j', 'drawing', '')")
        db.commit()
        db.close()
        store = Store(path)
        assert marking.after_restart(store) == bool(table) and store.scene_marks(1) == {}
        key, was = store.get_blob(1, SCENES)[0]["key"], store.stamps(1).get("scenes")
        marking.act(store, 1, key, "use", "owner")
        assert store.scene_marks(1)[key]["state"] == "used" and store.stamps(1)["scenes"] != was
        assert marking.told(None, store, 1, 20).scenes[0].state == "used"
        store._db.close()


# ------------------------------------------------------------------ the calls
def test_what_the_creator_asks_for_has_an_allowance_of_its_own(server):
    ledger = server.ledger
    was = ledger.scenes_left(1), ledger.read_used(1), ledger.used(1), ledger.tier1_used(1)
    _ok(_redraw(server, "Slower."))
    _ok(_animate(server))
    purposes = [c["purpose"] for c in ledger.usage(1)["calls"]][-4:]
    assert purposes == ["redraw_scene"] * 2 + ["draw_point"] * 2 and {*purposes} == {*REDRAWS} - {"rewrite_text"}
    assert (ledger.scenes_left(1), ledger.read_used(1), ledger.used(1), ledger.tier1_used(1)) == was
    assert ledger.redraws_left(1) == 16 and server.owner.get(R + "/scenes").json()["left"] == 16
    _run_again(server)                                     # another run brings no more of them
    assert ledger.redraws_left(1) == 16


def _spend(svc, n):
    for _ in range(n):
        svc.store._exec("INSERT INTO llm_calls(review_id, user, purpose, target, started_at, outcome) "
                        "VALUES(1, 'pipeline', 'redraw_scene', 'B1', '2027-01-01', 'ok')")


def test_with_fewer_than_four_calls_left_nothing_is_asked_and_the_rest_works(server):
    _spend(server, 16)
    point = _point(server)["key"]
    assert _redraw(server, "Slower.").status_code == 202   # four are left
    asked, left = len(server.big.prompts), server.ledger.scenes_left(1)                     # and two now
    for r in (_redraw(server, "Faster."), _animate(server, point)):
        _no(r, "Not enough AI calls are left for changing an animation.")                   # but for a text
    _spend(server, 1)
    for r in (_redraw(server, "Faster."), _animate(server, point)):
        _no(r, SPENT)
    assert len(server.big.prompts) == asked and server.ledger.scenes_left(1) == left > 4
    for do in ("use", "remove", "undo", "undo", "show"):
        _ok(_do(server, do, _told(server)[""]["key"]))
    assert _name(server) == "Slower."


def test_a_drawing_under_way_keeps_its_calls(open_):  # noqa: F811
    svc, held = _held(open_, "THE SCENE TO DRAW AGAIN:")
    _spend(svc, 13)
    assert _redraw(svc, "Slower.").status_code == 202 and held.reached.wait(30)
    _no(_animate(svc), "The AI calls that are left are kept for what the AI is doing now. Try again when that is done.")
    held.go.set()
    _until(lambda: not _told(svc)[""]["drawing"])
    assert _animate(svc).status_code == 202


def test_without_scenes_nothing_is_drawn_and_the_rest_works(server):
    _ok(_do(server, "use"))
    server.cfg.llm.budget.scenes_per_review = 0
    assert server.owner.get(R + "/scenes").json()["on"] is False
    for r in (_redraw(server, "Slower."), _animate(server)):
        _no(r, "No animations are drawn here now.")
    assert _ok(_do(server, "remove")) and _ok(_do(server, "undo"))
    _read_anew(server)                                     # what they confirmed stays theirs
    assert _seen(server)["by"] == "owner" and state_of(server, 1).scenes == "ready"


# ------------------------------------------------------------------ in a read made anew
def _other(system, user):
    """Another drawing of the same lines, and another explanation."""
    if system in DRAWS:
        out = scene_answer(user)
        return out | {"scene": out["scene"] | {"name": "Drawn anew"}} if out.get("scene") else out
    out = answered(system, user)
    if read_step(user) == READ_TITLES[0] and "issue" in out:
        out["issue"]["hit"] = "Callers could check the result, which told them nothing at all."
    return out


@pytest.mark.parametrize("do, by, name", [("use", "owner", "A long write"), ("wish", "", "Slower."), ("remove", None, None),
                                          (None, "", "Drawn anew")])
def test_a_new_read_with_the_same_lines_keeps_what_the_creator_did(server, do, by, name):
    if do == "wish":
        _changed(server, "Slower.")
    elif do:
        _ok(_do(server, do))
    _run_again(server)
    server.store._exec("DELETE FROM blobs WHERE key LIKE 'guided_answer:%'")
    _read_anew(server, _other)
    assert _name(server) == name and (_seen(server) or {"by": None})["by"] == by
    assert _told(server)[""]["state"] == {"wish": "redrawn", "use": "used", "remove": "removed", None: ""}[do]


def _other_code(svc, edit):
    """The review is run again on another uart.c: `edit` makes its text from what it was."""
    _with_text(svc, lambda path, text: edit(text) if path.endswith("uart.c") else text)
    _run_again(svc)


@pytest.mark.parametrize("do", ["use", "remove", "wish"])
def test_a_line_of_it_that_changes_ends_what_the_creator_did(server, do):
    _changed(server, "Slower.") if do == "wish" else _ok(_do(server, do))
    server.cfg.llm.budget.scenes_per_review = 0            # the model of this test draws the code as it was
    _other_code(server, lambda text: text.replace("return -2;", "return -3;"))
    _read_anew(server)
    assert _seen(server) is None and server.store.scene_marks(1) == {}
    assert not any(s["scene"] for s in server.store.get_blob(1, SCENES))


@pytest.mark.parametrize("wider", ["the first", "the one that stands"])
def test_a_line_that_only_one_of_the_two_drawings_shows_ends_it_too(server, wider):
    """The key names the lines of the first drawing, and the one drawn again can show others."""
    def with_head(system, user):
        out = model(system, user)
        if system in DRAWS and out.get("scene") and ("THE SCENE TO DRAW AGAIN:" in user) == (wider != "the first"):
            out["scene"]["code"][0] |= {"old": [12, 16], "new": [12, 24]}
        return out
    _forget(server)
    _read_anew(server, with_head)
    first = [12, 24] if wider == "the first" else [13, 24]
    assert _seen(server)["scene"]["code"][0]["new"] == first
    _changed(server, "Slower.")
    assert _name(server) == "Slower." and _seen(server)["scene"]["code"][0]["new"] == ([12, 24] if first[0] == 13 else [13, 24])
    server.cfg.llm.budget.scenes_per_review = 0
    _other_code(server, lambda text: text.replace("const char *buf, int len)\n{", "const char *buf, int len)\n{ /* checked */"))
    _read_anew(server)
    assert _seen(server) is None and server.store.scene_marks(1) == {}


def _forget(svc):
    """No reply is of use again, and no animation is there: the same text would keep its own."""
    svc.store.replace_blobs(1, [SCENES], ["guided_answer:"], {})


def _free(store):
    """Whether another thread can use the store now."""
    got = []

    def look():
        if store._lock.acquire(timeout=0.2):
            store._lock.release()
            got.append(True)
    t = threading.Thread(target=look)
    t.start()
    t.join()
    return bool(got)


def test_the_store_is_free_while_the_lines_are_looked_for(server, monkeypatch):
    """Every other request waited while whole files were gone through."""
    _ok(_do(server, "use"))
    real, free = marking._moved, []

    def moved(*args):
        free.append(_free(server.store))
        return real(*args)
    monkeypatch.setattr(marking, "_moved", moved)
    _other_code(server, lambda text: "/* one more */\n" + text)
    _read_anew(server)
    assert free and all(free) and _seen(server)["by"] == "owner"


def test_lines_that_only_moved_keep_it_with_their_new_numbers(server):
    _changed(server, "Slower.")
    _ok(_do(server, "use"))
    first = _seen(server)
    server.cfg.llm.budget.scenes_per_review = 0
    _other_code(server, lambda text: "/* one more */\n\n" + text)
    _read_anew(server)
    now = _seen(server)
    assert now["by"] == "owner" and now["key"] == first["key"]
    for act, more in (("before", 0), ("now", 2)):
        lines = [[r["line"] for s in v["scene"][act]["steps"] for r in s.get("runs", [])] for v in (first, now)]
        assert lines[1] == [n + more for n in lines[0]] != []
    [was], [is_] = first["scene"]["code"], now["scene"]["code"]
    assert is_["new"] == [n + 2 for n in was["new"]] and is_["old"] == was["old"]
    assert [(r["old"], r["new"]) for r in now["rows"]] == [(r["old"], r["new"] and r["new"] + 2) for r in first["rows"]]
    _ok(_do(server, "undo"))
    _ok(_do(server, "undo"))
    assert _name(server) == "A long write" and _seen(server)["rows"] == now["rows"]


def test_a_batch_with_a_scene_of_its_creators_is_not_drawn_again(server):
    _ok(_do(server, "use"))
    _run_again(server)
    server.store._exec("DELETE FROM blobs WHERE key LIKE 'guided_answer:%'")
    asked = len(server.big.prompts)
    _read_anew(server)
    assert len([p for p in server.big.prompts[asked:] if "THE SCENE TO CHECK:" in p]) == 0 and _name(server) == "A long write"


def _facts(svc):
    read, c = GuidedRead.model_validate(svc.store.get_blob(1, BLOB)), build.gathered(svc, 1)
    return read, {b.id: c.facts(b, read.reasons, paths=True) for b in read.batches}


def test_what_was_done_goes_with_the_batch_that_has_most_of_its_lines(server):
    _ok(_do(server, "use"))
    [row], (read, facts) = server.store.scene_marks(1).values(), _facts(server)
    shown = {("before" if r["new"] is None else "after", r["old"] or r["new"]) for r in row["drawn"]["rows"]
             if (r["old"] is None) != (r["new"] is None)}
    for most in (0, 1):
        split = read.model_copy(deep=True)
        runs = sorted((r for r in split.runs if r.path == "driver/uart.c"),
                      key=lambda r: sum((r.side, n) in shown for n in range(r.first, r.last + 1)))
        for r in runs:
            r.part = f"P9{most if r is runs[-1] else 1 - most}"
        split.batches[0].parts, split.batches[1].parts = ["P90"], ["P91"]
        [stands], left, _ = marking.carried([], {row["key"]: row}, {}, split, marking.Placer(facts))
        assert (stands.batch, stands.scene.name, [*left]) == (split.batches[most].id, "A long write", [row["key"]])
    for r in split.runs:                                   # no batch has any of them: it waits, and is no other batch's
        r.part = "P99"
    assert marking.carried([], {row["key"]: row}, {}, split, marking.Placer(facts))[:2] == (None, {row["key"]: row})


# lines of its batch and of another's, or none that the change wrote
ELSEWHERE = {"of another batch, too": [("driver/uart.c", [14, 16], [14, 24]), ("service/logger.c", None, [24, 25])],
             "none that was changed": [("service/logger.c", [12, 15], [13, 16])]}


def _shows(svc, lines, raw, key="scene-elsewhere"):
    """A stored drawing, as if it showed these lines."""
    s, texts = scenes_of.ChapterScene.model_validate(raw), {}
    for f in _facts(svc)[1].values():
        texts |= f.texts
    bare = {a: act and act.model_copy(update={"steps": [x.model_copy(update={"runs": []}) for x in act.steps]})
            for a, act in (("before", s.scene.before), ("now", s.scene.now))}
    code = [type(s.scene.code[0])(path=p, old=old, new=new) for p, old, new in ELSEWHERE[lines]]
    s.scene = s.scene.model_copy(update={"code": code, **bare})
    s.rows = check.rows(s.scene, check.Files({p: t[0] for p, t in texts.items()}, {p: t[1] for p, t in texts.items()}, {}))
    return s.model_dump(mode="json") | {"key": key}


@pytest.mark.parametrize("on", [True, False])
@pytest.mark.parametrize("do", ["use", "remove", "waiting"])
@pytest.mark.parametrize("lines", ELSEWHERE)
def test_a_new_read_on_the_same_code_keeps_it_whatever_lines_it_shows(server, lines, do, on):
    first, *rest = server.store.get_blob(1, SCENES)
    server.store.put_blob(1, SCENES, [_shows(server, lines, first), *rest])
    if do == "waiting":
        _ok(_redraw(server, "Slower."))
        [r] = server.store.scene_requests(1).values()
        server.store._exec("UPDATE scene_requests SET drawn=?", (json.dumps(_shows(server, lines, r["drawn"])),))
    else:
        _ok(_do(server, do))
    _none_kept(server)
    if not on:
        server.cfg.llm.budget.scenes_per_review = 0
    for _ in range(2):                                     # and the run after that
        _run_again(server)
        _read_anew(server, _other)
    row = _told(server)[""]
    if do == "waiting":
        assert _name(server) == ("Drawn anew" if on else "A long write") and row["ready"]
        _ok(_show(server))
        assert _name(server) == "Slower."
    else:
        assert (_name(server), row["state"]) == (("A long write", "used") if do == "use" else (None, "removed"))
        assert do == "remove" or _seen(server)["by"] == "owner"


@pytest.mark.parametrize("run", [True, False])
@pytest.mark.parametrize("do", ["use", "remove", "waiting"])
@pytest.mark.parametrize("lines", ELSEWHERE)
def test_what_was_stored_without_its_batchs_lines_gets_them_before_its_read_goes(server, lines, do, run):
    first, *rest = server.store.get_blob(1, SCENES)
    server.store.put_blob(1, SCENES, [{k: v for k, v in _shows(server, lines, first).items() if k != "own"}, *rest])
    if do == "waiting":
        _ok(_redraw(server, "Slower."))
        [r] = server.store.scene_requests(1).values()
        assert r["asked"]["own"] == []
        server.store._exec("UPDATE scene_requests SET drawn=?", (json.dumps(_shows(server, lines, r["drawn"])),))
    else:
        _ok(_do(server, do))
    _none_kept(server)
    if run:
        _run_again(server)
    _read_anew(server, _other)
    row = _told(server)[""]
    if do == "waiting":
        # on the same run nothing is asked
        assert _name(server) == ("Drawn anew" if run else "A long write") and row["ready"]
    else:
        assert (_name(server), row["state"]) == (("A long write", "used") if do == "use" else (None, "removed"))


def _without_lines(svc):
    """The first animation is confirmed, as it was stored before its batch's lines were kept with it."""
    first, *rest = svc.store.get_blob(1, SCENES)
    svc.store.put_blob(1, SCENES, [{k: v for k, v in first.items() if k != "own"}, *rest])
    _ok(_do(svc, "use"))


def _noted(svc):
    [m] = svc.store.scene_marks(1).values()
    return m["drawn"].get("own")


def test_the_store_is_free_while_the_lines_of_a_batch_are_worked_out(server, monkeypatch):
    """Every other request waited while all the files of a change were gone through."""
    _without_lines(server)
    free = []

    def watched(real):
        def call(*args):
            free.append(_free(server.store))
            return real(*args)
        return call
    monkeypatch.setattr(marking, "_changed_texts", watched(marking._changed_texts))
    monkeypatch.setattr(marking, "lines_of", watched(marking.lines_of))
    marking.note_lines(server.store, 1)
    assert free == [True, True] and _noted(server)


def test_lines_worked_out_from_a_read_that_went_are_not_noted(server, monkeypatch):
    """The batches of the next read can have the same names, and other lines."""
    _without_lines(server)
    real, read, came = marking._changed_texts, server.store.get_blob(1, BLOB), []

    def meanwhile(*args):
        out = real(*args)
        if not came:
            first, second, *_ = other = [dict(b) for b in read["batches"]]
            first["parts"], second["parts"] = second["parts"], first["parts"]
            came.append(server.store.put_blob(1, BLOB, read | {"batches": other}))
        return out
    monkeypatch.setattr(marking, "_changed_texts", meanwhile)
    marking.note_lines(server.store, 1)
    now, facts = _facts(server)
    texts = {p: t for f in facts.values() for p, t in f.texts.items()}
    was = GuidedRead.model_validate(read)
    assert _noted(server) == scenes_of.lines_of(now, now.batches[0], texts) != scenes_of.lines_of(was, was.batches[0], texts)


def test_what_is_confirmed_while_the_lines_are_worked_out_gets_its_own_too(server, monkeypatch):
    _without_lines(server)
    marks, real = server.store.scene_marks(1), marking._changed_texts
    raw = [{k: v for k, v in s.items() if k != "own"} for s in server.store.get_blob(1, SCENES)]
    second = raw[0] | {"batch": "B2", "key": "scene-second"}
    server.store.put_blob(1, SCENES, [raw[0], second])

    def meanwhile(*args):
        if len(server.store.scene_marks(1)) == len(marks):
            marking.act(server.store, 1, "scene-second", "use", "owner")
        return real(*args)
    monkeypatch.setattr(marking, "_changed_texts", meanwhile)
    marking.note_lines(server.store, 1)
    own = {k: m["drawn"]["own"] for k, m in server.store.scene_marks(1).items()}
    assert len(own) == 2 and all(own.values()) and own[raw[0]["key"]] != own["scene-second"]


def test_changed_files_are_found_by_the_path_that_a_read_names():
    """In one go: with every path held against every file, 3,000 files took seconds."""
    asked = []

    class File(dict):
        def __getitem__(self, k):
            asked.append(k)
            return super().__getitem__(k)

    def file(local, depot, text):
        return File(local=local, depot=depot, before=text, after=text + "\nmore")
    files = [file("/w/lib/a.c", "//d/lib/a.c", "deeper"), file("/w/a.c", "//d/a.c", "a"), file(None, "//d/gone.c", "gone"),
             file("/w/ba.c", "//d/ba.c", "ba"), *(file(f"/w/x/{n}.c", f"//d/x/{n}.c", str(n)) for n in range(200))]

    class Kept:
        def get_blob(self, rid, key):
            return {"files": files}
    paths = {"a.c", "lib/a.c", "//d/gone.c", "/w/ba.c", "nowhere.c", *(f"x/{n}.c" for n in range(200))}
    got = marking._changed_texts(Kept(), 1, paths)
    assert {p: got[p][0] for p in ("a.c", "lib/a.c", "//d/gone.c", "/w/ba.c", "x/7.c")} == {
        "a.c": ["a"], "lib/a.c": ["deeper"], "//d/gone.c": ["gone"], "/w/ba.c": ["ba"], "x/7.c": ["7"]}
    assert got["a.c"][1] == ["a", "more"] and got.keys() == paths - {"nowhere.c"}
    assert len(asked) < 10 * len(files)


@pytest.mark.parametrize("gone", [False, True])
def test_a_redraw_that_meets_a_new_read_waits_at_its_place_there(open_, gone):  # noqa: F811
    svc, held = _held(open_, "THE SCENE TO DRAW AGAIN:")
    _redraw(svc, "Slower.")
    assert held.reached.wait(30)
    if gone:
        svc.cfg.llm.budget.scenes_per_review = 0
    start(svc.runner, 1, "owner", anew=True)
    _idle(svc.runner)
    read = svc.store.get_blob(1, BLOB)
    assert _name(svc) == "A long write" and _told(svc)[""]["drawing"]
    held.go.set()
    _until(lambda: all(j["status"] != "running" for j in svc.runner.ai_jobs[1]))
    assert _name(svc) == "A long write" and _told(svc)[""]["ready"]
    _ok(_show(svc))
    assert _name(svc) == "Slower." and svc.store.get_blob(1, BLOB) == read and svc.store.scene_requests(1) == {}


def test_a_redraw_that_ends_before_the_new_scenes_are_there_is_not_lost(open_, monkeypatch):  # noqa: F811
    """Its calls were spent, and nobody heard of it."""
    svc, held = _held(open_, "THE SCENE TO DRAW AGAIN:")
    _redraw(svc, "Slower.")
    assert held.reached.wait(30)
    _none_kept(svc)
    at, go, real = threading.Event(), threading.Event(), making.make_scenes

    def slow(*args):
        at.set()
        go.wait(30)
        return real(*args)
    monkeypatch.setattr(making, "make_scenes", slow)
    start(svc.runner, 1, "owner", anew=True)
    assert at.wait(60)
    held.go.set()
    _until(lambda: all(r["state"] != "drawing" for r in svc.store.scene_requests(1).values()))
    assert _told(svc)[""]["ready"]
    go.set()
    _idle(svc.runner)
    assert _name(svc) == "A long write" and _told(svc)[""]["ready"]
    _ok(_show(svc))
    assert _name(svc) == "Slower."
    _ok(_do(svc, "undo"))
    assert _name(svc) == "A long write"


@pytest.mark.parametrize("marked", [False, True])
def test_nothing_is_shown_while_there_is_no_read(server, marked):
    """Its drawing was put in place of nothing, and Undo couldn't bring the first one back."""
    if marked:
        _ok(_do(server, "use"))
    key = _key(server)
    _ok(_redraw(server, "Slower."))
    _run_again(server)
    assert not server.store.has_blob(1, BLOB)
    _no(_do(server, "show", key), "There is no explanation at the moment. The new animation waits for the next one.")
    assert server.store.get_blob(1, SCENES) is None
    _read_anew(server)
    assert _name(server) == "A long write"
    _ok(_show(server))
    assert _name(server) == "Slower."
    _ok(_do(server, "undo"))
    assert _name(server) == "A long write" and (_seen(server)["by"] == "owner") == marked


def test_nothing_is_shown_while_the_scene_of_its_batch_is_being_made(open_):  # noqa: F811
    svc = open_(model, scenes_per_review=48)
    _served(svc)
    point = _point(svc)["key"]
    _ok(_redraw(svc, "Slower."))
    _ok(_animate(svc))
    key = _told(svc)[""]["key"]
    _forget(svc)
    held = Held(model, lambda system, user: system in DRAWS)
    svc.big.answer, svc.runner = held, JobRunner(svc, svc.runner.pool)
    start(svc.runner, 1, "owner")
    assert held.reached.wait(30) and state_of(svc, 1).scenes == "making" and _told(svc)[""]["ready"]
    _no(_do(svc, "show", key), "The animations are still being made. The new one waits until that is done.")
    assert _told(svc)[""]["ready"] and _seen(svc) is None
    _ok(_show(svc, point=point))                           # none is being made for this one
    held.go.set()
    _idle(svc.runner)
    assert _name(svc) == "A long write"
    _ok(_show(svc))
    assert _name(svc) == "Slower."
    _ok(_do(svc, "undo"))
    assert _name(svc) == "A long write"


def test_a_request_that_meets_a_new_read_is_for_its_batch_there(server, monkeypatch):
    """The batches have other names in the new read, so the drawing was offered at another batch and could not be shown."""
    real, key, n = server.store.ask_scene, _key(server), []

    def late(*args):
        if not n:
            n.append(1)
            names, text = {"B1": "B2", "B2": "B1"}, json.dumps(server.store.get_blob(1, BLOB))
            for a, b in (("B1", "B@"), ("B2", "B1"), ("B@", "B2")):
                text = text.replace(f'"{a}"', f'"{b}"')
            read, scenes = json.loads(text), server.store.get_blob(1, SCENES)
            server.store.put_blob(1, BLOB, read)
            server.store.put_blob(1, SCENES, [s | {"batch": names.get(s["batch"], s["batch"])} for s in scenes])
        return real(*args)
    monkeypatch.setattr(server.store, "ask_scene", late)
    _ok(_redraw(server, "Slower.", key))
    [r] = server.store.scene_requests(1).values()
    assert (r["state"], r["asked"]["batch"]) == ("ready", "B2")
    _ok(_do(server, "show", key))
    assert [s["scene"]["name"] for s in server.store.get_blob(1, SCENES) if s["key"] == key] == ["Slower."]


def test_a_redraw_that_ends_while_the_review_has_no_read_waits_for_the_next(open_):  # noqa: F811
    """It said that the code was changed, which it wasn't."""
    svc, held = _held(open_, "THE SCENE TO DRAW AGAIN:")
    _redraw(svc, "Slower.")
    assert held.reached.wait(30)
    _run_again(svc)
    assert not svc.store.has_blob(1, BLOB)
    held.go.set()
    _until(lambda: all(j["status"] != "running" for j in svc.runner.ai_jobs[1]))
    _read_anew(svc)
    assert (_told(svc)[""]["why"], _name(svc)) == ("", "A long write") and _told(svc)[""]["ready"]


def test_a_redraw_that_meets_another_run_has_the_lines_as_they_are_then(open_):  # noqa: F811
    svc, held = _held(open_, "THE SCENE TO DRAW AGAIN:")
    _ok(_do(svc, "use"))
    _redraw(svc, "Slower.")
    assert held.reached.wait(30)
    rows = _seen(svc)["rows"]
    svc.cfg.llm.budget.scenes_per_review = 0
    _other_code(svc, lambda text: "/* one more */\n" + text)
    _read_anew(svc)
    assert _name(svc) == "A long write"
    held.go.set()
    _until(lambda: all(j["status"] != "running" for j in svc.runner.ai_jobs[1]))
    _ok(_show(svc))
    assert _name(svc) == "Slower." and _seen(svc)["rows"][0]["new"] == rows[0]["new"] + 1


def test_what_is_done_while_the_other_scenes_are_drawn_stands(open_):  # noqa: F811
    svc = open_(model, scenes_per_review=48)
    _served(svc)
    _ok(_do(svc, "use"))
    _forget(svc)
    held = Held(model, lambda system, user: system in DRAWS)
    svc.big.answer, svc.runner = held, JobRunner(svc, svc.runner.pool)
    start(svc.runner, 1, "owner")
    assert held.reached.wait(30) and state_of(svc, 1).scenes == "making" and _seen(svc)["by"] == "owner"       # there at once
    _ok(_do(svc, "remove"))
    held.go.set()
    _idle(svc.runner)
    assert _seen(svc) is None and _told(svc)[""]["state"] == "removed" and state_of(svc, 1).scenes == "none"


# ------------------------------------------------------------------ a point's
def test_a_point_is_animated_for_its_creator_alone(server):
    before = [server.bob.get(R + a).text for a in ("", "/slides", "/ai")]
    assert _point(server)["scene"] is None
    assert _animate(server).status_code == 202
    key = _point(server)["key"]
    assert _point(server)["scene"] is None and _told(server)[key]["ready"]                # it waits, too
    assert [server.bob.get(R + a).text for a in ("", "/slides", "/ai")] == before
    _ok(_show(server, point=key))
    scene = _point(server)["scene"]
    assert scene["scene"]["name"] == "A long write" and scene["scene"]["before"] is None and scene["by"] == ""
    assert [server.bob.get(R + a).text for a in ("", "/slides", "/ai")] == before
    row = _told(server)[_point(server)["key"]]
    assert (row["key"], row["state"], row["undo"], row["wish"]) == (scene["key"], "redrawn", False, "")
    _no(_animate(server), "This point has an animation.")
    _no(_do(server, "use", scene["key"]), "Only you see this animation, so there is nothing to confirm.")
    _changed(server, "Slower.", scene["key"])
    assert _point(server)["scene"]["scene"]["name"] == "Slower."
    _ok(_do(server, "remove", scene["key"]))
    assert _point(server)["scene"] is None
    _no(_animate(server), "You removed its animation. Undo that first.")
    _ok(_do(server, "undo", scene["key"]))
    _ok(_do(server, "undo", scene["key"]))
    assert _point(server)["scene"] == scene
    assert [server.bob.get(R + a).text for a in ("", "/slides", "/ai")] == before


def test_a_points_animation_stays_with_it_and_goes_with_it(server):
    _animated(server)
    scene = _point(server)["scene"]
    _run_again(server)
    _read_anew(server)
    assert _point(server)["scene"] == scene

    def pointless(system, user):
        out = model(system, user)
        return out | {"points": []} if read_step(user) == READ_TITLES[0] and "points" in out else out

    def unexplained(system, user):
        return LlmError("no") if read_step(user) == READ_TITLES[0] and system not in DRAWS else model(system, user)
    for answer, left in ((unexplained, 1), (model, 1), (pointless, 0)):              # a batch without a text says nothing of points
        server.store._exec("DELETE FROM blobs WHERE key LIKE 'guided_answer:%'")
        lacking(server)
        _read_anew(server, answer)
        assert len(server.store.scene_marks(1)) == left


def test_a_point_whose_drawing_fails_says_why(server, monkeypatch):
    monkeypatch.setattr(scenes_of, "checked", lambda asker, about: 1 / 0)
    key = _point(server)["key"]
    _ok(_animate(server))
    row = _told(server)[key]
    assert (row["key"], row["drawing"], row["why"]) == ("", False, "The new drawing was not right when it was checked.")
    _read_anew(server)
    assert key not in _told(server)                        # said of a read that is gone


# ------------------------------------------------------------------ the wall
def test_all_of_it_is_the_creators(server):
    key, point = _key(server), _point(server)["key"]
    asks = [("GET", "/scenes", None), ("PUT", f"/scenes/{key}", {"do": "remove"}), ("POST", f"/scenes/{key}/redraw", {"wish": "x"}),
            ("POST", f"/points/{point}/scene", None)]
    nobody, asked = TestClient(server.app), len(server.big.prompts)
    for open_to_all, says in ((False, "Only the review's creator sees this."), (True, "owner only")):
        shown_to_all(server, open_to_all)
        for method, path, body in asks:
            _no(server.bob.request(method, R + path, json=body), says, 403)
            assert nobody.request(method, R + path, json=body).status_code == 401
    assert len(server.big.prompts) == asked and server.store.scene_marks(1) == {}
