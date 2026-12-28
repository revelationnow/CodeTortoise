"""Settling questions, commenting and keeping track of reading in the guided read (spec 2026-12-24-guided-read §5.3, §5.4)."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from helpers import make_app
from scripted_llm import READ_TITLES
from test_guided_build import _read as built
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_making import Inline, answered
from test_guided_report import _asks
from test_guided_view import _of, _read, _scene
from test_web import FakeSwarm

from codetortoise.guided.blobs import BLOB, SCENES
from codetortoise.guided.settling import kept_in
from codetortoise.guided.slides import KEY as SLIDE
from codetortoise.pipeline import run_review
from codetortoise.sequence import line_maps
from codetortoise.swarm import SwarmError, SwarmNoAnswer
from codetortoise.vcs.model import FileChange, PerClText

LOGGER, MAIN = "//fixture/service/logger.c", "//fixture/app/main.c"
KEY = "guided-read-" + "0a" * 10


@pytest.fixture
def server(open_):  # noqa: F811
    """The demo reviewed and explained: its bundle, the owner's and another reader's sessions, and the read as served."""
    svc = open_(answered)
    built(svc)
    svc.fake = FakeSwarm()
    svc.swarm_override = lambda: svc.fake
    svc.store.set_cl_swarm(1, 101, svc.fake.get_review_for_change(101))
    app = make_app(svc, Inline(svc))

    def login(user):
        c = TestClient(app)
        assert c.post("/api/login", json={"user": user, "password": "x"}).status_code == 200
        return c
    svc.app, svc.owner, svc.bob = app, login("owner"), login("bob")
    svc.seen = svc.owner.get("/api/reviews/1/guided").json()
    return svc


# ------------------------------------------------------------------ which changelist a line belongs to
def _change(*texts):
    """A file as changelists 1, 2, … left it, each on top of the one before, from `texts[0]`."""
    rows = ["".join(r + "\n" for r in t.split()) for t in texts]
    return FileChange(depot="//d/a.c", local="/ws/a.c", action="edit", before=rows[0], after=rows[-1],
                      per_cl=[PerClText(cl=n, before=a, after=b) for n, (a, b) in enumerate(zip(rows, rows[1:], strict=False), 1)])


def _lines(maps, cl, side):
    return {m + i: n + i for m, n, k in getattr(maps[cl], side) for i in range(k)}


def test_a_line_is_found_in_each_changelists_own_text():
    """CL 1 adds `x`, CL 2 puts two lines above it and removes `c`, CL 3 rewrites `x` as `y`."""
    maps = line_maps(_change("a b c d", "a x b c d", "p q a x b d", "p q a y b d"))
    # a line of its after text -> that of the final text; `x` and `c` are gone
    assert _lines(maps, 1, "new") == {1: 3, 3: 5, 5: 6}
    assert _lines(maps, 2, "new") == {1: 1, 2: 2, 3: 3, 5: 5, 6: 6}
    assert _lines(maps, 3, "new") == {n: n for n in range(1, 7)}
    assert _lines(maps, 1, "old") == {1: 1, 2: 2, 3: 3, 4: 4}            # line of its before text -> of the base
    assert _lines(maps, 2, "old") == {1: 1, 3: 2, 4: 3, 5: 4}


def test_the_read_says_where_each_file_is_and_whose_its_lines_are(server):
    files = server.seen["files"]
    assert files["service/logger.c"]["depot"] == LOGGER and files["service/logger.c"]["cls"] == [103, 104, 105]
    assert files["app/main.c"] == {"depot": MAIN, "cls": [], "maps": {}, "functions": []}      # no changelist touches it
    assert files["driver/uart.c"]["maps"] == {}            # one changelist: its text is the final one
    maps = files["service/logger.c"]["maps"]
    at = {cl: {m + i: n + i for m, n, k in of["new"] for i in range(k)} for cl, of in maps.items()}
    assert 7 not in at["103"] and at["105"][7] == 7        # 105 wrote line 7 anew: 103's is gone


# ------------------------------------------------------------------ what a question cites
@pytest.mark.parametrize(("cites", "at"), [
    ([], None), (["K1", "A1"], None), (["C9"], None), (["K1", "E1"], ("a.c", "after", 4)), (["L1"], ("b.c", "after", 13)),
    (["C1"], ("a.c", "after", 4))])          # where the side effect there starts, not the first changed line
def test_a_question_says_which_line_it_cites(cites, at):
    read = _read()
    read.chapters[0].points = [_asks("Right?", cites=cites)]
    got = _of(read).chapters[0].questions[0].cites
    assert (got and (got.path, got.side, got.line)) == at


def test_each_row_of_also_affected_has_an_address(server):
    rows = [[r["at"] for a in c["also"] for r in a["rows"]] for c in server.seen["chapters"]]
    assert rows == [[], [], ["also-1", "also-2"], []]


# ------------------------------------------------------------------ marks
def _marks(c):
    return c.get("/api/reviews/1/checks/marks").json()


def test_a_mark_is_the_same_in_the_guided_read_and_in_explore(server):
    keys = server.seen["chapters"][0]["questions"][0]["checks"]
    assert keys and _marks(server.owner) == {}
    assert TestClient(server.app).get("/api/reviews/1/checks/marks").status_code == 401
    assert server.owner.post("/api/reviews/1/checks/marks", json={"keys": keys}).status_code == 200
    got = _marks(server.bob)
    assert list(got) == keys and got[keys[0]]["user"] == "owner" and not got[keys[0]]["changed"]
    assert got == server.bob.get("/api/reviews/1/reading").json()["marks"]
    server.bob.post("/api/reviews/1/checks/unmarks", json={"keys": keys})
    assert _marks(server.owner) == {}


def test_a_mark_on_a_line_that_changed_since_says_so(server):
    key = server.seen["chapters"][0]["questions"][0]["checks"][0]
    server.store.set_mark(1, key, "ana", "another line")
    assert _marks(server.owner)[key]["changed"] is True


def test_a_review_without_a_reading_has_no_marks(server):
    server.store.replace_blobs(1, ["reading"], [], {})
    assert server.owner.get("/api/reviews/1/checks/marks").status_code == 404


# ------------------------------------------------------------------ comments
def _comment(c, kind, anchor, body="Why?", **kw):
    return c.post("/api/reviews/1/comments", json={"body": body, "anchor_kind": kind, "anchor": anchor, **kw})


BATCH = {"key": KEY, "title": "Long writes", "text": "Is this right?"}
LINE = {"path": LOGGER, "cl": 105, "side": "new", "line": 7}
SCENE = {"key": KEY, "act": "now", "step": 2, "text": "The write is refused."}


def test_a_comment_on_a_batch_and_on_a_step_is_kept_with_what_it_was_about(server):
    for kind, anchor in (("batch", BATCH), ("batch", {**BATCH, "text": ""}), ("scene", SCENE)):
        r = _comment(server.bob, kind, anchor)
        assert r.status_code == 200 and (r.json()["anchor_kind"], r.json()["anchor"]) == (kind, anchor)
    root = r.json()["id"]
    assert _comment(server.owner, "scene", SCENE, parent_id=root).json()["parent_id"] == root
    assert [c["anchor_kind"] for c in server.owner.get("/api/reviews/1/comments").json()] == ["batch", "batch", "scene", "scene"]
    assert _comment(TestClient(server.app), "batch", BATCH).status_code == 401


@pytest.mark.parametrize(("kind", "anchor"), [
    ("batch", {}), ("batch", {"key": KEY}), ("batch", {**BATCH, "key": "S1"}), ("batch", {**BATCH, "key": 7}),
    ("batch", {**BATCH, "key": KEY + "\n"}), ("batch", {**BATCH, "title": ["x"]}), ("batch", {**BATCH, "text": "x" * 4001}),
    ("batch", {**BATCH, "title": "x" * 1001}), ("batch", {**BATCH, "more": 1}), ("scene", {**SCENE, "act": "after"}),
    ("scene", {**SCENE, "step": -1}), ("scene", {**SCENE, "step": "1"}), ("scene", {**SCENE, "step": True}),
    ("scene", {**SCENE, "step": 1000}), ("scene", {**SCENE, "text": None}),
    ("scene", {k: v for k, v in SCENE.items() if k != "text"}), ("line", {**LINE, "text": "x" * 4001}),
    ("line", {**LINE, "text": 5}), ("line", {**LINE, "question": "x" * 4001})])
def test_an_anchor_of_another_shape_or_size_is_refused(server, kind, anchor):
    r = _comment(server.bob, kind, anchor)
    assert r.status_code == 422 and "x" * 50 not in r.text
    assert server.bob.get("/api/reviews/1/comments").json() == []


def test_a_lines_anchor_is_bounded_as_a_whole(server):
    """M9: no field of it, known or not, holds more than a page would send; what pages sent before is still taken."""
    for bad in ({"more": "x" * 200_000}, {"note": 1}, {"path": "x" * 5000}, {"side": "x" * 9}, {"line": "7"}, {"line": -1},
                {"cl": "x"}, {"batch": "S1"}):
        assert _comment(server.bob, "line", {**LINE, **bad}).status_code == 422, bad
    for anchor in ({"depot": LOGGER, "cl": None, "side": "old", "line": 7}, {"path": LOGGER},
                   {**LINE, "question": "q", "batch": KEY}):
        assert _comment(server.bob, "line", anchor).status_code == 200, anchor


def test_a_line_comment_keeps_the_text_of_its_line_and_one_without_is_taken_as_ever(server):
    for anchor in (LINE, {**LINE, "text": "    lg->level = 2;", "question": "Is 2 right?"},
                   {"depot": LOGGER, "side": "new", "line": 7, "cl": None}):
        assert _comment(server.bob, "line", anchor).json()["anchor"] == anchor


def test_markup_in_an_anchor_stays_text(server):
    evil = {**BATCH, "title": "<img src=x onerror=alert(1)>", "text": "`x` <b>"}
    assert _comment(server.bob, "batch", evil).json()["anchor"] == evil


def test_a_comment_on_a_step_says_whether_the_step_is_still_there(server):
    server.store.put_blob(1, SCENES, [_scene("B1")])
    seen = server.owner.get("/api/reviews/1/guided").json()["chapters"][0]
    act, steps = next((a, seen["scene"]["scene"][a]["steps"]) for a in ("now", "before") if seen["scene"]["scene"].get(a))
    there = {"key": seen["key"], "act": act, "step": 0, "text": steps[0]["text"]}
    for anchor in (there, {**there, "text": "Another sentence."}, {**there, "step": 99}, {**there, "key": KEY}):
        _comment(server.bob, "scene", anchor)
    _comment(server.bob, "batch", BATCH)

    def gone():
        return [c.get("gone") for c in server.bob.get("/api/reviews/1/comments").json()]
    assert gone() == [False, True, True, True, None]
    server.store.replace_blobs(1, [SCENES], [], {})
    assert gone() == [True, True, True, True, None]


# ------------------------------------------------------------------ read by this reader
def _tick(c, key, how="put"):
    return getattr(c, how)(f"/api/reviews/1/ticks/batch/{quote(key, safe='')}")


def _read_by(c):
    return c.get("/api/reviews/1/ticks").json()["batches"]


def test_a_batch_marked_as_read_is_read_by_that_reader_alone(server):
    first, second, *_ = [c["key"] for c in server.seen["chapters"]]
    assert _tick(TestClient(server.app), first).status_code == 401
    assert _tick(server.bob, first).status_code == 200
    assert _read_by(server.bob) == [first] and _read_by(server.owner) == []
    assert _tick(server.bob, KEY).status_code == _tick(server.bob, "S1").status_code == 404
    assert _read_by(server.bob) == [first]
    _tick(server.bob, second)
    assert _tick(server.bob, first, "delete").status_code == 200 and _read_by(server.bob) == [second]


def test_a_batch_that_says_the_same_after_a_re_run_stays_read(server):
    one, two, *_ = [c["key"] for c in server.seen["chapters"]]
    _tick(server.bob, one)
    server.bob.put("/api/reviews/1/ticks/story/S1")
    run_review(1, server)
    assert _tick(server.bob, two).status_code == 404       # there is no read until the new one is made
    read = built(server)
    read.chapters[1].solution.what = "It says something else."
    server.store.put_blob(1, BLOB, read)
    now = [c["key"] for c in server.owner.get("/api/reviews/1/guided").json()["chapters"]]
    assert now[0] == one and now[1] != two
    got = server.bob.get("/api/reviews/1/ticks").json()
    assert got["batches"] == [one] and got["stories"] == []
    assert _tick(server.bob, two).status_code == 404


def test_a_chapters_key_changes_with_a_changed_line_that_no_snippet_shows():
    """Else a reader would have read code that they never saw."""
    read = _read()
    was = _of(read).chapters[0].key
    shown = {(s.path, s.side, n) for s in read.chapters[0].snippets for n in s.changed}
    run = next(r for r in read.runs if r.part in read.batches[0].parts)
    more = run.model_copy(update={"path": "far.c", "first": 900, "last": 900, "rows": ["int far;"]})
    assert ("far.c", "after", 900) not in shown
    read.runs.append(more)
    other = _of(read).chapters[0].key
    more.rows = ["int near;"]
    assert len({was, other, _of(read).chapters[0].key}) == 3


# ------------------------------------------------------------------ the summary for Swarm
def _shown(server, cl=101):
    r = server.owner.get(f"/api/reviews/1/cls/{cl}/swarm/summary")
    assert r.status_code == 200, r.text
    return r.json()


def _post(server, text, cl=101, who=None, **kw):
    row = next(c for c in server.store.list_cls(1) if c["cl"] == cl)
    return (who or server.owner).post(f"/api/reviews/1/cls/{cl}/swarm/post", json={"text": text, "swarm": row["swarm"]["id"], **kw})


def _posted(server):
    r = _post(server, _shown(server)["text"], confirm_repeat=True)
    assert r.status_code == 200, r.text
    return server.fake.posts[-1][1]


def _open_checks(server):
    """How many checks Explore says are open, every kind shown."""
    r = server.owner.get("/api/reviews/1/reading").json()
    return sum(any(k not in r["marks"] or r["marks"][k]["changed"] for k in c["places"]) for c in r["causes"])


def _wide_headers_seen(server):
    """The demo's changed headers that many files include: findings without a check, which people settle in Explore."""
    fans = [f["id"] for f in server.owner.get("/api/reviews/1/findings").json() if f["kind"] == "header_fanout"]
    for f in fans:
        assert server.owner.patch(f"/api/reviews/1/findings/{f}", json={"state": "ack"}).status_code == 200
    return len(fans)


def test_nothing_is_said_to_be_settled_while_a_check_on_the_page_is_open(server):
    """R24: every row with an open check is listed, side effects first; the text for Swarm, the page's list and Explore agree, but
    for what Explore has no check for: some findings nobody judged, and some places (test_guided_real_change)."""
    v = server.owner.get("/api/reviews/1/guided").json()
    rows = v["checklist"]
    assert [(r["n"], r["at"], r["kind"], r["verdict"]) for r in rows] == [
        (1, "place-3", "place", "side_effect"),
        *((0, f"unjudged-{i}", "unjudged", None) for i in (1, 2, 3)), (1, "question-1", "question", None),
        (3, "also-1", "also", None), (3, "also-2", "also", None), (1, "place-2", "other", "ignores"),
        (4, "unknown-1", "other", None)]
    said = _posted(server)
    assert "- Side effect: A refused write now makes the program exit with an error. (app/main.c, line 13)" in said
    assert said.count("\n- ") == len(rows) == _open_checks(server) + 3 == 9
    assert _wide_headers_seen(server) == 3
    assert _posted(server).count("\n- ") == _open_checks(server) == 6
    asked = [k for r in rows if r["kind"] in ("question", "also") for k in r["checks"]]
    server.owner.post("/api/reviews/1/checks/marks", json={"keys": asked})
    said = _posted(server)
    assert "Nothing is left open" not in said and said.count("\n- ") == _open_checks(server) == 3
    server.owner.post("/api/reviews/1/checks/marks", json={"keys": [k for r in rows for k in r["checks"]]})
    assert _open_checks(server) == 0
    assert _posted(server) == f"{v['headline']}\n\nNothing is left open.\n\nhttp://tortoise.local:8765/r/1"


def test_a_comment_awaiting_an_answer_is_open_too_and_only_its_number_is_told(server):
    v = server.seen
    assert _posted(server).startswith(v["headline"] + "\n")
    cid = _comment(server.bob, "batch", {**BATCH, "key": v["chapters"][0]["key"]}, body="a private word").json()["id"]
    said = _posted(server)
    assert "- 1 comment awaiting an answer" in said and "a private word" not in said
    server.owner.patch(f"/api/comments/{cid}", json={"resolved": True})
    assert "comment" not in _posted(server)


def test_the_no_test_line_is_a_row_while_one_of_its_checks_is_open(server):
    read = built(server)
    read.chapters[3].untested = [read.chapters[2].also[0].model_copy(update={"check": k, "text": f"`{k}`"}) for k in ("t1", "t2")]
    server.store.put_blob(1, BLOB, read)
    row = server.owner.get("/api/reviews/1/guided").json()["checklist"][-1]
    assert (row["n"], row["at"], row["checks"]) == (4, "untested-1", ["t1", "t2"]) and row["text"] in _posted(server)


def test_the_owner_sees_the_text_before_it_is_sent_and_what_is_sent_is_what_was_shown(server):
    shown = _shown(server)
    assert shown["swarm"] == 42 and shown["posted"] is False and server.fake.posts == []
    assert server.bob.get("/api/reviews/1/cls/101/swarm/summary").status_code == 403
    assert _post(server, shown["text"], who=server.bob).status_code == 403
    server.bob.post("/api/reviews/1/checks/marks", json={"keys": server.seen["chapters"][0]["questions"][0]["checks"]})
    late = _post(server, shown["text"])                    # it changed between showing and posting
    assert late.status_code == 409 and "changed" in late.json()["detail"] and server.fake.posts == []
    now = _shown(server)["text"]
    assert now != shown["text"] and _post(server, now).status_code == 200 and server.fake.posts == [(42, now)]
    unseen = server.owner.post("/api/reviews/1/cls/101/swarm/post", json={"confirm_repeat": True})
    assert unseen.status_code == 422 and len(server.fake.posts) == 1


def test_the_summary_goes_to_the_swarm_review_that_was_shown_or_nowhere(server):
    """The changelist's review becomes another one between showing and posting."""
    shown = _shown(server)
    assert shown["swarm"] == 42
    server.store.set_cl_swarm(1, 101, {"id": 99, "state": "needsReview", "url": "https://swarm/reviews/99", "votes": {}})
    late = _post(server, shown["text"], swarm=42)
    assert server.fake.posts == [] and late.status_code == 409
    assert {k: late.json()[k] for k in ("text", "swarm", "url", "posted")} == {
        "text": shown["text"], "swarm": 99, "url": "https://swarm/reviews/99", "posted": False}
    assert _post(server, shown["text"], swarm=99).status_code == 200 and server.fake.posts == [(99, shown["text"])]


def test_of_two_summaries_posted_at_once_the_second_is_asked_about(server):
    """Also from two changelists of one Swarm review, whose server takes its time."""
    server.store.set_cl_swarm(1, 102, server.fake.get_review_for_change(102))
    text, post = _shown(server)["text"], server.fake.post_comment

    def slow(review, body):
        time.sleep(0.6)
        return post(review, body)
    server.fake.post_comment = slow
    with ThreadPoolExecutor(2) as pool:
        got = list(pool.map(lambda cl: _post(server, text, cl), (101, 102)))
    assert sorted(r.status_code for r in got) == [200, 409] and len(server.fake.posts) == 1
    assert next(r for r in got if r.status_code == 409).json()["posted"] is True


def test_the_page_counts_what_explore_shows_and_the_findings_no_model_judged(server):
    """Explore hides every check to confirm; the page has those of them that no model judged ("Not judged"), and no judged one."""
    listed = {k for r in server.owner.get("/api/reviews/1/guided").json()["checklist"] for k in r["checks"]}
    reading = server.owner.get("/api/reviews/1/reading").json()
    explore = {k for c in reading["causes"] if c["kind"] != "confirm" for k in c["places"]}
    more = [c for c in reading["checks"] if c["key"] in listed - explore]
    verdicts = {f["id"]: f["verdict"] for f in server.owner.get("/api/reviews/1/findings").json()}
    assert explore <= listed and len(explore) == 4
    assert [(c["kind"], verdicts[c["finding"]]) for c in more] == [("confirm", None)] * 2


def test_a_second_summary_is_asked_for_by_swarm_review_not_by_changelist(server):
    """M4: two changelists in one Swarm review have one button."""
    server.store.set_cl_swarm(1, 102, server.fake.get_review_for_change(102))
    server.store.set_cl_swarm(1, 103, {**server.fake.get_review_for_change(103), "id": 43})
    text = _shown(server)["text"]
    assert _post(server, text).status_code == 200
    assert _shown(server, 102)["posted"] is True and _post(server, text, 102).status_code == 409
    assert _shown(server, 103)["posted"] is False and _post(server, text, 103).status_code == 200
    assert _post(server, text, 102, confirm_repeat=True).status_code == 200 and [p[0] for p in server.fake.posts] == [42, 43, 42]


def test_whether_a_summary_is_there_goes_by_the_swarm_review_it_was_posted_to(server):
    """Also after a changelist moved to another Swarm review: that one has none yet, and the old one keeps its own."""
    def moves(cl, n):
        server.store.set_cl_swarm(1, cl, {**server.fake.get_review_for_change(cl), "id": n})
    text = _shown(server)["text"]
    assert _post(server, text).status_code == 200
    moves(101, 99)
    moves(102, 42)
    assert _shown(server)["posted"] is False and _shown(server, 102)["posted"] is True
    assert _post(server, text, 102).status_code == 409
    assert _post(server, text).status_code == 200 and [p[0] for p in server.fake.posts] == [42, 99]
    assert _shown(server)["posted"] is True


@pytest.mark.parametrize("error, warns", [
    (SwarmNoAnswer("swarm POST: timed out"), True), (SwarmError("swarm POST: HTTP 403"), False)])
def test_a_post_without_an_answer_says_that_it_may_have_arrived(server, error, warns):
    def fails(review, body):
        raise error
    server.fake.post_comment = fails
    r = _post(server, _shown(server)["text"])
    assert r.status_code == 502 and str(error) in r.json()["detail"]
    assert ("may have been posted all the same. Look at Swarm review #42 before you post again" in r.json()["detail"]) == warns
    assert _shown(server)["posted"] is False


@pytest.mark.parametrize("error, warns", [
    (SwarmNoAnswer("swarm POST: timed out"), True), (SwarmError("swarm POST: HTTP 403"), False)])
def test_a_swarm_review_made_without_an_answer_may_be_there_too(server, error, warns):
    server.store._exec("UPDATE review_cls SET status='pending' WHERE cl=105")
    server.store.set_cl_swarm(1, 105, None)

    def fails(cl, description):
        raise error
    server.fake.create_review = fails
    r = server.owner.post("/api/reviews/1/cls/105/swarm/create")
    assert r.status_code == 502 and str(error) in r.json()["detail"]
    assert ("may have been created all the same. Press Refresh before you create another" in r.json()["detail"]) == warns


def test_a_long_list_of_what_is_open_is_cut_and_hidden_characters_are_spelled_out(server):
    read = built(server)
    read.headline = "It\u202e turns\nround"
    ch = read.chapters[2]
    ch.also = [ch.also[0].model_copy(update={"check": f"k{i}", "text": f"place {i}"}) for i in range(30)]    # in place of one
    server.store.put_blob(1, BLOB, read)
    _wide_headers_seen(server)
    said = _posted(server)
    assert said.startswith("It‹U+202E› turns round\n") and "\n- and 25 more\n" in said and said.count("\n- ") == 11


def test_a_question_without_checks_is_open_until_what_was_asked_on_it_is_resolved(server):
    read = built(server)
    read.chapters[0].points = [_asks("Is 64 enough?")]
    server.store.put_blob(1, BLOB, read)
    key = server.owner.get("/api/reviews/1/guided").json()["chapters"][0]["key"]
    assert "Is 64 enough?" in _posted(server)
    one = _comment(server.bob, "batch", {"key": key, "title": "t", "text": "Is 64 enough?"}).json()["id"]
    assert "- Is 64 enough?" in _posted(server)
    server.owner.patch(f"/api/comments/{one}", json={"resolved": True})
    assert "Is 64 enough?" not in _posted(server)
    line = {"path": LOGGER, "side": "new", "line": 7, "question": "Is 64 enough?"}
    _comment(server.bob, "line", {**line, "batch": KEY})   # another batch asks the same: no word on this one
    assert "- Is 64 enough?" not in _posted(server)
    two = _comment(server.bob, "line", {**line, "batch": key}).json()["id"]
    assert "- Is 64 enough?" in _posted(server)
    server.owner.patch(f"/api/comments/{two}", json={"resolved": True})
    assert "Is 64 enough?" not in _posted(server)


def test_what_is_kept_of_a_read_is_worked_out_once(server, monkeypatch):
    was = kept_in(server.store, 1)
    assert {k for k in was if not k.startswith(SLIDE)} == {c["key"] for c in server.seen["chapters"]} and len(was) == 8
    monkeypatch.setattr("codetortoise.guided.settling.view", None)
    assert kept_in(server.store, 1) == was
    server.store.replace_blobs(1, [BLOB], [], {})
    assert kept_in(server.store, 1) == {}


# ------------------------------------------------------------------ @tortoise
def test_a_question_on_a_batch_tells_the_model_what_it_is_about(server):
    server.llm = server.big
    _comment(server.bob, "batch", {**BATCH, "title": READ_TITLES[0]}, body="@tortoise is it?")
    prompt = json.dumps(server.big.prompts[-1])
    assert "Is this right?" in prompt and READ_TITLES[0] in prompt
