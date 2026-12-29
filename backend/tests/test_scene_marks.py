"""What a review's creator does with its animations: "Use this", Remove, "Change something", "Another idea", "Animate it" and Undo
(spec 2026-12-27-issue-then-solution §5)."""
import json

import pytest
from fastapi.testclient import TestClient
from helpers import make_app, shown_to_all
from scripted_llm import READ_TITLES, read_step, scene_answer
from test_guided_build import _run_again, _with_text, open_, reviewed  # noqa: F401  (fixtures)
from test_guided_making import DRAWS, Held, Inline, _idle, _login, _until, answered

from codetortoise.guided import build, marking
from codetortoise.guided import scenes as scenes_of
from codetortoise.guided.blobs import BLOB, SCENES
from codetortoise.guided.making import start, state_of
from codetortoise.guided.model import GuidedRead
from codetortoise.llm.client import LlmError, LlmUnreachable
from codetortoise.llm.ledger import REDRAWS, REDRAWS_PER_REVIEW
from codetortoise.pipeline import JobRunner

R = "/api/reviews/1"
POINT = "One long line fails the whole program"
SPENT = "This review has used its AI calls for changing animations."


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
        "point": "", "state": "", "by": "", "wish": "", "undo": False, "drawing": False, "why": ""}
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
    _ok(_redraw(server, "Slower."))
    _no(_do(server, "use", tag=tag), "This animation has changed meanwhile. Look at it again.")
    assert _seen(server)["by"] == "" and _ok(_do(server, "use", tag=_told(server)[""]["tag"]))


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
        _ok(_redraw(server))
        assert "ASKS FOR ANOTHER IDEA" in server.big.prompts[-2] and _name(server) == "Another idea"
        assert server.ledger.redraws_left(1) == REDRAWS_PER_REVIEW - 2 * n           # no kept reply: that is the one they had
        _ok(_do(server, "undo"))
    assert _name(server) == "A long write"


@pytest.mark.parametrize("answer, why", [
    (lambda user: {"changed": "The code forbids it.", "scene": None}, "The AI found no true way to show that."),
    (lambda user: LlmUnreachable("down"), "The AI can't be reached."),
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


# ------------------------------------------------------------------ the calls
def test_what_the_creator_asks_for_has_an_allowance_of_its_own(server):
    ledger = server.ledger
    was = ledger.scenes_left(1), ledger.read_used(1), ledger.used(1), ledger.tier1_used(1)
    _ok(_redraw(server, "Slower."))
    _ok(_animate(server))
    purposes = [c["purpose"] for c in ledger.usage(1)["calls"]][-4:]
    assert purposes == ["redraw_scene"] * 2 + ["draw_point"] * 2 and {*purposes} == {*REDRAWS}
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
    _spend(server, 1)
    asked, left = len(server.big.prompts), server.ledger.scenes_left(1)
    for r in (_redraw(server, "Faster."), _animate(server, point)):
        _no(r, SPENT)
    assert len(server.big.prompts) == asked and server.ledger.scenes_left(1) == left > 4
    assert _ok(_do(server, "use")) and _ok(_do(server, "remove")) and _ok(_do(server, "undo")) and _ok(_do(server, "undo"))


def test_a_drawing_under_way_keeps_its_calls(open_):  # noqa: F811
    svc, held = _held(open_, "THE SCENE TO DRAW AGAIN:")
    _spend(svc, 13)
    assert _redraw(svc, "Slower.").status_code == 202 and held.reached.wait(30)
    _no(_animate(svc), "The AI calls that are left are kept for what is being drawn now. Try again when that is done.")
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
        _ok(_redraw(server, "Slower."))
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
    _ok(_redraw(server, "Slower.") if do == "wish" else _do(server, do))
    server.cfg.llm.budget.scenes_per_review = 0            # the model of this test draws the code as it was
    _other_code(server, lambda text: text.replace("return -2;", "return -3;"))
    _read_anew(server)
    assert _seen(server) is None and server.store.scene_marks(1) == {} and server.store.get_blob(1, SCENES) is None


@pytest.mark.parametrize("wider", ["the first", "the one that stands"])
def test_a_line_that_only_one_of_the_two_drawings_shows_ends_it_too(server, wider):
    """The key names the lines of the first drawing, and the one drawn again can show others."""
    def with_head(system, user):
        out = model(system, user)
        if system in DRAWS and out.get("scene") and ("THE SCENE TO DRAW AGAIN:" in user) == (wider != "the first"):
            out["scene"]["code"][0] |= {"old": [12, 16], "new": [12, 24]}
        return out
    server.store._exec("DELETE FROM blobs WHERE key LIKE 'guided_answer:%'")
    _read_anew(server, with_head)
    first = [12, 24] if wider == "the first" else [13, 24]
    assert _seen(server)["scene"]["code"][0]["new"] == first
    _ok(_redraw(server, "Slower."))
    assert _name(server) == "Slower." and _seen(server)["scene"]["code"][0]["new"] == ([12, 24] if first[0] == 13 else [13, 24])
    server.cfg.llm.budget.scenes_per_review = 0
    _other_code(server, lambda text: text.replace("const char *buf, int len)\n{", "const char *buf, int len)\n{ /* checked */"))
    _read_anew(server)
    assert _seen(server) is None and server.store.scene_marks(1) == {}


def test_lines_that_only_moved_keep_it_with_their_new_numbers(server):
    _ok(_redraw(server, "Slower."))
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


def test_what_was_done_waits_while_its_lines_are_in_several_batches(server):
    _ok(_do(server, "use"))
    [row] = server.store.scene_marks(1).values()
    read = GuidedRead.model_validate(server.store.get_blob(1, BLOB))
    c = build.gathered(server, 1)
    facts = {b.id: c.facts(b, read.reasons, paths=True) for b in read.batches}
    split, n = read.model_copy(deep=True), 0
    for r in split.runs:
        if r.path == "driver/uart.c":
            r.part, n = f"P9{n % 2}", n + 1
    split.batches[0].parts, split.batches[1].parts = ["P90"], ["P91"]
    assert marking.carried([], {row["key"]: row}, split, facts) == (None, {row["key"]: row})
    [stands], left = marking.carried([], {row["key"]: row}, read, facts)
    assert (stands.batch, stands.scene.name, [*left]) == ("B1", "A long write", [row["key"]])


@pytest.mark.parametrize("gone", [False, True])
def test_a_redraw_that_meets_a_new_read_goes_to_the_scene_with_that_key_or_nowhere(open_, gone):  # noqa: F811
    svc, held = _held(open_, "THE SCENE TO DRAW AGAIN:")
    _redraw(svc, "Slower.")
    assert held.reached.wait(30)
    if gone:
        svc.cfg.llm.budget.scenes_per_review = 0
    start(svc.runner, 1, "owner", anew=True)
    _idle(svc.runner)
    read = svc.store.get_blob(1, BLOB)
    assert _name(svc) == (None if gone else "A long write")
    held.go.set()
    _until(lambda: all(j["status"] != "running" for j in svc.runner.ai_jobs[1]))
    assert _name(svc) == (None if gone else "Slower.") and svc.store.get_blob(1, BLOB) == read
    assert svc.store.scene_requests(1) == {}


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
    assert _name(svc) == "Slower." and _seen(svc)["rows"][0]["new"] == rows[0]["new"] + 1


def test_what_is_done_while_the_other_scenes_are_drawn_stands(open_):  # noqa: F811
    svc = open_(model, scenes_per_review=48)
    _served(svc)
    _ok(_do(svc, "use"))
    svc.store._exec("DELETE FROM blobs WHERE key LIKE 'guided_answer:%'")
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
    scene = _point(server)["scene"]
    assert scene["scene"]["name"] == "A long write" and scene["scene"]["before"] is None and scene["by"] == ""
    assert [server.bob.get(R + a).text for a in ("", "/slides", "/ai")] == before
    row = _told(server)[_point(server)["key"]]
    assert (row["key"], row["state"], row["undo"], row["wish"]) == (scene["key"], "redrawn", False, "")
    _no(_animate(server), "This point has an animation.")
    _no(_do(server, "use", scene["key"]), "Only you see this animation, so there is nothing to confirm.")
    _ok(_redraw(server, "Slower.", scene["key"]))
    assert _point(server)["scene"]["scene"]["name"] == "Slower."
    _ok(_do(server, "remove", scene["key"]))
    assert _point(server)["scene"] is None
    _no(_animate(server), "You removed its animation. Undo that first.")
    _ok(_do(server, "undo", scene["key"]))
    _ok(_do(server, "undo", scene["key"]))
    assert _point(server)["scene"] == scene
    assert [server.bob.get(R + a).text for a in ("", "/slides", "/ai")] == before


def test_a_points_animation_stays_with_it_and_goes_with_it(server):
    _ok(_animate(server))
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
