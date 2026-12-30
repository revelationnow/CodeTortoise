"""What became of a point, and the reasons that a creator gives (spec 2026-12-27-issue-then-solution §5)."""
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient
from helpers import make_app, put_seen, shown_to_all
from scripted_llm import READ_TITLES, read_step
from test_guided_build import _described, _run_again, _steps, lacking, open_, reviewed  # noqa: F401  (fixtures)
from test_guided_build import _read as built
from test_guided_making import Held, Inline, _idle, _login, _run, answered

from codetortoise import filestore
from codetortoise.guided import gaps, making
from codetortoise.guided.blobs import ASKED, BLOB
from codetortoise.guided.model import Batch, BatchCl, Chapter, ClReasons, Reason
from codetortoise.guided.parts import Part
from codetortoise.guided.report import render
from codetortoise.guided.settling import _line_of, files_at
from codetortoise.guided.shapes import FileAt
from codetortoise.guided.slides import LineAt
from codetortoise.llm.client import LlmError
from codetortoise.paths import canon
from codetortoise.pipeline import CHANGES_KEEP, CHANGES_KEEP_PREFIXES, JobRunner
from codetortoise.points import carry_over, on_line
from codetortoise.sequence import ClLines
from codetortoise.store import Store
from codetortoise.web.app import LineAnchor

POINT = "One long line fails the whole program"
ANSWER = "A customer's log stopped after one long line.\nWe saw it on two boards; see “UART-7”."


def _two(kind="check", keep=lambda user: True):
    """The demo's read, whose one point that a model wrote rests on two checks. `keep`: whether it is written at all."""
    def answer(system, user):
        out = answered(system, user)
        if read_step(user) == READ_TITLES[0] and isinstance(out, dict) and "points" in out:
            if not keep(user):
                return {**out, "points": []}
            if "We saw it on two boards" in user:          # it tells of the issue otherwise once it knows the reason
                out["issue"] |= {"hit": "Callers could check the result, which told them nothing at all."}
            [p] = out["points"]
            reader = re.search(r"^(K\d+) \| Unchanged reader", user, re.M)[1]
            return {**out, "points": [{**p, "kind": kind, "checks": [*p["checks"], reader]}]}
        return out
    return answer


@pytest.fixture
def server(open_):  # noqa: F811
    return _served(open_(_two()))


def _served(svc, runner=Inline):
    svc.read = built(svc)
    svc.runner = runner(svc)
    svc.app = make_app(svc, svc.runner)
    svc.owner, svc.bob = _login(svc.app, "owner"), _login(svc.app, "bob")
    return svc


def _points(svc):
    """The creator's points, as their page gets them, by title."""
    v = svc.owner.get("/api/reviews/1/slides").json()
    return {p["title"]: p for b in v["batches"] for p in b["points"]}


def _point(svc):
    return _points(svc)[POINT]


def _put(svc, state, text="", key=None, who="owner"):
    key = key or next(p.key for ch in svc.read.chapters for p in ch.points if p.title == POINT)
    return put_seen(getattr(svc, who), f"/api/reviews/1/points/{key}", {"state": state, "text": text})


def _undo(svc, key=None):
    r = svc.owner.delete(f"/api/reviews/1/points/{key or _point(svc)['key']}")
    assert r.status_code == 200
    return r.json()


def _marks(svc):
    """What Explore shows as looking fine: the check -> who said so."""
    return {k: m["user"] for k, m in svc.owner.get("/api/reviews/1/checks/marks").json().items() if not m["changed"]}


def _look_fine(svc, who, *keys):
    """As the creator does, or as somebody else could while the review showed them its checks."""
    shown_to_all(svc, who != "owner")
    assert getattr(svc, who).post("/api/reviews/1/checks/marks", json={"keys": keys}).status_code == 200
    shown_to_all(svc, False)


def _again(svc, answer=None):
    """The review is run again, and explained."""
    if answer is not None:
        svc.big.answer = answer
    _run_again(svc)
    svc.read = built(svc)


# ------------------------------------------------------------------ fine as it is
def test_fine_marks_the_points_checks_too_and_undo_takes_them_back(server):
    p = _point(server)
    assert len(p["checks"]) == 2 and p["state"] == "open" and _marks(server) == {}
    r = _put(server, "fine", "Such lines are never logged.")
    assert r.status_code == 200
    assert r.json() == {"key": p["key"], "state": "fine", "by": "owner", "said": "Such lines are never logged.", "again": False,
                        "comment": None, "sign": r.json()["sign"], "note": ""}
    now = _point(server)
    assert now == {**p, "state": "fine", "by": "owner", "said": "Such lines are never logged.", "sign": r.json()["sign"]}
    assert _marks(server) == dict.fromkeys(p["checks"], "owner")
    assert set(server.owner.get("/api/reviews/1/ticks").json()["checks"]) >= {*p["checks"]}               # as "Looks fine" does
    note = {"sign": "", "note": "Such lines are never logged."}                          # which stands in the box the next time
    assert _undo(server) == {"key": p["key"], "state": "open", "by": "", "said": "", "again": False, "comment": None, **note}
    assert _point(server) == {**p, **note} and _marks(server) == {}


def test_undo_leaves_what_somebody_marked_themselves(server):
    first, second = _point(server)["checks"]
    _look_fine(server, "bob", first)
    _put(server, "fine")
    assert _marks(server) == {first: "bob", second: "owner"}
    _undo(server)
    assert _marks(server) == {first: "bob"}
    _put(server, "fine")
    _look_fine(server, "owner", second)                    # said in Explore, of the check alone
    assert _undo(server)["state"] == "fine" and _marks(server) == {first: "bob", second: "owner"}


def test_a_point_that_is_to_be_fixed_after_all_has_no_marked_checks(server):
    _put(server, "fine", "Rare.")
    assert _put(server, "fixing").json()["state"] == "fixing" and _marks(server) == {}
    p = _point(server)
    assert (p["state"], p["by"], p["said"], p["again"]) == ("fixing", "owner", "", False)


def test_another_sentence_for_a_fine_point_changes_nothing_else(server):
    _put(server, "fine", "Rare.")
    _put(server, "fine", "Never.")
    assert _point(server)["said"] == "Never." and len(_marks(server)) == 2
    _undo(server)
    assert _marks(server) == {}


def test_a_check_of_two_fine_points_stays_marked_until_both_are_undone(server):
    ch = server.read.chapters[0]
    p = next(p for p in ch.points if p.title == POINT)
    ch.points.append(p.model_copy(update={"key": "point-" + "0" * 20, "title": "Another", "checks": p.checks[:1]}))
    server.store.put_blob(1, BLOB, server.read)
    for key in (p.key, ch.points[-1].key):
        assert _put(server, "fine", key=key).status_code == 200
    _undo(server, p.key)
    assert _marks(server) == {p.checks[0]: "owner"}
    _undo(server, ch.points[-1].key)
    assert _marks(server) == {}


def test_undo_opens_a_point_that_its_checks_settled(server):
    p = _point(server)
    _look_fine(server, "bob", p["checks"][0])
    assert _undo(server)["state"] == "open" and _marks(server) == {p["checks"][0]: "bob"}             # it was open
    _look_fine(server, "owner", *p["checks"])
    assert (_point(server)["state"], _point(server)["by"]) == ("fine", "")
    assert _undo(server)["state"] == "open"
    assert _point(server) == p and _marks(server) == {}


# ------------------------------------------------------------------ after a re-run
@pytest.mark.parametrize("kind", ["check", "note"])
def test_the_same_code_keeps_a_fine_point_whatever_its_kind_is_now(server, kind):
    _put(server, "fine", "Rare.")
    was = _point(server)
    _again(server, _two(kind))
    server.store.replace_blobs(1, [], ["guided_answer:"], {})
    lacking(server)
    server.read = built(server)                            # asked anew, so that another kind can come
    now = _point(server)
    assert now["kind"] == kind and {**now, "kind": was["kind"], "ask": was["ask"]} == was
    assert (now["state"], now["said"]) == ("fine", "Rare.") and _marks(server) == dict.fromkeys(was["checks"], "owner")
    _undo(server)
    assert _marks(server) == {}


def test_what_was_to_be_fixed_is_open_again_when_the_code_still_has_it(server):
    _put(server, "fixing", "On it.")
    server.read = built(server)                            # another read of the same run: nothing was tried yet
    assert (_point(server)["state"], _point(server)["again"]) == ("fixing", False)
    _again(server)
    p = _point(server)
    assert (p["state"], p["again"], p["by"], p["said"]) == ("open", True, "owner", "On it.")
    assert _put(server, "fixing").json()["again"] is False and _point(server)["state"] == "fixing"
    _again(server)
    assert _point(server)["again"] is True
    _undo(server)
    assert (_point(server)["state"], _point(server)["again"]) == ("open", False)


def test_a_point_that_is_gone_takes_its_mark_with_it(server):
    _put(server, "fixing")
    key = _point(server)["key"]
    server.store.replace_blobs(1, [], ["guided_answer:"], {})
    _again(server, _two(keep=lambda user: False))
    assert POINT not in _points(server) and server.store.point_marks(1) == {}
    server.store.replace_blobs(1, [], ["guided_answer:"], {})
    _again(server, _two())
    assert (_point(server)["key"], _point(server)["state"], _point(server)["again"]) == (key, "open", False)


def test_a_batch_that_could_not_be_explained_loses_no_mark(server):
    _put(server, "fine", "Rare.")
    server.store.replace_blobs(1, [BLOB], ["guided_answer:"], {})              # nor is there a text from before
    _again(server, lambda system, user: LlmError("busy") if read_step(user) == READ_TITLES[0] else _two()(system, user))
    assert server.read.chapters[0].source == "none" and POINT not in _points(server)
    _again(server, _two())
    assert (_point(server)["state"], _point(server)["said"]) == ("fine", "Rare.")


def test_a_check_that_a_fine_point_gains_is_marked_too_and_one_reopened_since_is_not(server):
    one, two = _point(server)["checks"]
    [p] = [p for ch in server.read.chapters for p in ch.points if p.title == POINT]
    p.checks = [one]
    server.read.chapters[0].looked = ""                    # another text is judged in its place
    server.store.put_blob(1, BLOB, server.read)
    _put(server, "fine")
    assert _marks(server) == {one: "owner"}
    assert server.owner.post("/api/reviews/1/checks/unmarks", json={"keys": [one]}).status_code == 200
    server.read = built(server)
    assert _marks(server) == {two: "owner"} and _point(server)["state"] == "fine"
    [p] = [p for ch in server.read.chapters for p in ch.points if p.title == POINT]
    for checks in ([two], [one, two]):                     # it is gone for a run, and then found anew
        p.checks = checks
        carry_over(server.store, 1, server.read)
    assert _marks(server) == {one: "owner", two: "owner"}


# ------------------------------------------------------------------ meanwhile
def test_a_mark_made_while_the_review_runs_is_kept(server):
    """The page still shows the points of before, though their read is gone."""
    _put(server, "fixing")
    key, load = _point(server)["key"], server.source.load
    said = []

    def loading(cls):
        assert server.store.get_blob(1, BLOB) is None
        said.append(_put(server, "fine", "Rare.", key=key))
        said.append(_put(server, "asked", "What do you think?", key=key))
        return load(cls)
    server.source.load = loading
    _run_again(server)
    server.source.load = load
    assert [r.status_code for r in said] == [200, 409] and said[0].json()["state"] == "fine"
    server.read = built(server)
    p = _point(server)
    assert (p["state"], p["said"], p["again"]) == ("fine", "Rare.", False) and _marks(server) == dict.fromkeys(p["checks"], "owner")


def test_what_is_promised_while_the_review_runs_is_not_called_broken(server):
    key, load = _point(server)["key"], server.source.load
    server.source.load = lambda cls: (_put(server, "fixing", key=key), load(cls))[1]
    _run_again(server)
    server.source.load, server.read = load, built(server)
    assert (_point(server)["state"], _point(server)["again"]) == ("fixing", False)


def test_a_mark_that_meets_a_new_read_is_made_on_that_one(server, monkeypatch):
    """The read is replaced between the look at it and the writing."""
    from codetortoise import points
    p, real, met = _point(server), points._look, []

    def look(*args):
        out = real(*args)
        if not met:
            met.append(1)
            [q] = [q for ch in server.read.chapters for q in ch.points if q.title == POINT]
            q.checks = q.checks[:1]
            server.store.put_blob(1, BLOB, server.read)
        return out
    monkeypatch.setattr(points, "_look", look)
    assert _put(server, "fine").status_code == 200
    assert _marks(server) == {p["checks"][0]: "owner"}


def test_no_mark_without_such_a_point(server):
    gone = "point-" + "0" * 20
    assert _put(server, "fine", key=gone).status_code == 404 and server.store.point_marks(1) == {}
    assert server.owner.delete(f"/api/reviews/1/points/{gone}").status_code == 404
    server.store.replace_blobs(1, [BLOB], [], {})
    assert _put(server, "fine").status_code == 404                              # no run is under way that brings it back
    server.store.set_review_status(1, "running")
    assert _put(server, "fine", key="nonsense").status_code == 404
    assert _put(server, "open").status_code == _put(server, "fine", "x" * 4001).status_code == 422


# ------------------------------------------------------------------ ask the reviewers
def test_asking_makes_a_line_comment_with_the_text_they_saw(server):
    p, text = _point(server), "Should one long log line make the program fail?"
    r = _put(server, "asked", text)
    [c] = server.bob.get("/api/reviews/1/comments").json()
    assert r.json()["comment"]["id"] == c["id"] and r.json()["state"] == "asked"
    assert (c["author"], c["body"], c["anchor_kind"], c["parent_id"]) == ("owner", text, "line", None)
    assert set(c["anchor"]) <= {"path", "cl", "side", "line", "text"} and c["anchor"]["cl"] == 101
    files = {k: FileAt.model_validate(f) for k, f in server.owner.get("/api/reviews/1/slides").json()["files"].items()}
    at = p["lines"][0]
    assert _line_of(c["anchor"], files) == (at["path"], "new", at["line"]) and "*err += 1" in c["anchor"]["text"]
    assert p["key"] not in str(c) and POINT not in str(c)
    assert (_point(server)["state"], _point(server)["said"]) == ("asked", text)
    assert _put(server, "asked", text).json()["comment"] is None and len(server.store.list_comments(1)) == 1
    _undo(server)
    assert _point(server) == p and len(server.store.list_comments(1)) == 1                  # it is a comment like any other


def test_a_line_that_stays_is_named_as_the_page_names_it(server):
    [p] = [p for ch in server.read.chapters for p in ch.points if p.title == POINT]
    [place] = [q for q in server.read.chapters[0].places if q.id in p.places]
    p.cites = []
    server.store.put_blob(1, BLOB, server.read)
    key = next(q["key"] for q in _points(server).values() if q["title"] == POINT)
    a = _put(server, "asked", "Hm?", key=key).json()["comment"]["anchor"]
    assert (a["side"], a["line"]) == ("new", place.at.line) and place.at.text in a["text"] and "cl" not in a


def test_the_line_of_a_comment_is_found_again_whoever_changed_it(server):
    read = server.read
    files = files_at(server.store, 1, canon(str(server.cfg.workspace.root)), {r.path for r in read.runs})
    assert any(len(f.cls) > 1 and f.maps for f in files.values())                            # each with numbers of its own
    n = 0
    for r in read.runs:
        for k, text in enumerate(r.rows):
            a = on_line(read, LineAt(path=r.path, side=r.side, line=r.first + k, says=""), files[r.path])
            LineAnchor.model_validate(a)
            assert _line_of(a, files) == (r.path, "old" if r.side == "before" else "new", r.first + k) and a["text"] == text
            n += "cl" in a
    assert n > 20
    r = next(r for r in read.runs if r.side == "after" and r.cl)
    moved = FileAt(depot="//d/x.c", cls=[r.cl, r.cl + 1], maps={r.cl: ClLines(old=[], new=[(7, r.first, len(r.rows))])})
    a = on_line(read, LineAt(path=r.path, side="after", line=r.last, says=""), moved)
    assert (a["cl"], a["line"]) == (r.cl, 7 + r.last - r.first)                 # by its number in that changelist's own diff
    text = filestore.one(server.store, 1, files["driver/uart.c"].depot)
    old, new = (len(text[k].splitlines()) for k in ("before", "after"))
    stays = on_line(read, LineAt(path="driver/uart.c", side="before", line=old, says=""), files["driver/uart.c"])
    assert old != new and (stays["side"], stays["line"]) == ("new", new)        # it is of the new text, as `rowKey` has it


def test_nothing_is_asked_without_words_or_a_line(server):
    assert _put(server, "asked", "  ").status_code == 422
    reason = next(p for p in _points(server).values() if p["kind"] == "reason")
    assert reason["lines"] == [] and _put(server, "asked", "Hm?", key=reason["key"]).status_code == 409
    assert server.store.list_comments(1) == [] and server.store.point_marks(1) == {}


def test_a_question_to_the_ai_is_answered_there_as_in_any_comment(server):
    _put(server, "asked", "@tortoise is that so?")
    assert [c["author"] for c in server.store.list_comments(1)] == ["owner", "tortoise"]


# ------------------------------------------------------------------ whose they are
@pytest.mark.parametrize("method, url, body", [
    ("PUT", "/api/reviews/1/points/{key}", {"state": "fine", "text": ""}), ("DELETE", "/api/reviews/1/points/{key}", None),
    ("PUT", "/api/reviews/1/reasons/102", {"text": "Because."})])
def test_only_the_creator_may(server, method, url, body):
    url = url.format(key=_point(server)["key"])
    assert server.bob.request(method, url, json=body).status_code == 403
    assert TestClient(server.app).request(method, url, json=body).status_code == 401
    assert (server.store.point_marks(1), server.store.reasons_given(1)) == ({}, [])


def _all_that(svc, who):
    """Every answer of the review that a GET without more in its address gives: its address -> what it says."""
    urls = {r.path.replace("{rid}", "1") for r in svc.app.routes if "GET" in (getattr(r, "methods", None) or ())}
    return {u: r.content.decode("utf-8", "replace") + str(r.headers) for u in urls if u.startswith("/api/") and "{" not in u
            for r in [getattr(svc, who).get(u)]}


def test_nobody_else_is_told_what_became_of_a_point(server):
    before = _all_that(server, "bob")
    assert len(before) > 15 and "/api/reviews/1/slides" in before
    key, reason = _point(server)["key"], next(p["key"] for p in _points(server).values() if p["kind"] == "reason")
    _put(server, "fine", "HIDDEN sentence")
    _put(server, "fixing", "HIDDEN promise", key=reason)
    said = _all_that(server, "bob")
    assert [u for u, text in said.items() if any(w in text for w in ("HIDDEN", key, reason))] == []
    assert said["/api/reviews/1/slides"] == before["/api/reviews/1/slides"]                  # not even that something changed
    assert "HIDDEN" in _all_that(server, "owner")["/api/reviews/1/slides"]
    _put(server, "asked", "ASKED")
    assert {u for u, text in _all_that(server, "bob").items() if "ASKED" in text} == {"/api/reviews/1/comments"}
    server.cfg.analysis.guided_read = False                # no explanation follows, and it is told all the same (R68)
    _give(server, 102, "TOLD reason")
    assert {u for u, text in _all_that(server, "bob").items() if "TOLD" in text} == {"/api/reviews/1/slides"}


def test_a_database_from_before_opens_with_its_marks(tmp_path):
    path = tmp_path / "old.db"
    s = Store(path)
    s.set_mark(1, "k", "bob", "x = 1;")
    s._db.close()
    db = sqlite3.connect(path)
    with db:
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall():
            db.execute(f"DROP TRIGGER {name}")
        db.execute("DROP TABLE point_marks")
        db.execute("DROP TABLE reasons_given")
        db.execute("ALTER TABLE check_marks DROP COLUMN point")
    db.close()
    s = Store(path)
    assert s.list_marks(1)["k"]["user"] == "bob" and (s.point_marks(1), s.reasons_given(1)) == ({}, [])
    s.give_reason(1, "owner", "Because.", 7)
    assert [(g["cl"], g["text"]) for g in s.reasons_given(1)] == [(7, "Because.")]


# ------------------------------------------------------------------ the reasons they give
def _batches_of(read, cl):
    return [b.title for b in read.batches if cl in [c.cl for c in b.cls]]


def _slides(svc, who="bob"):
    return {b["title"]: b for b in getattr(svc, who).get("/api/reviews/1/slides").json()["batches"]}


def _give(svc, cl, text):
    return put_seen(svc.owner, f"/api/reviews/1/reasons/{cl}", {"text": text})


def _alone(read):
    """A changelist that is all of one batch, whose title is given too."""
    return next((b.cls[0].cl, b.title) for b, ch in zip(read.batches, read.chapters, strict=True) if len(b.cls) == 1 and ch.issue)


def test_a_reason_given_is_the_issues_quote_and_asks_only_for_its_batches(server):
    cl, title = _alone(server.read)
    assert any(p["title"].startswith("Missing") and p["kind"] == "reason" for p in _slides(server, "owner")[title]["points"])
    assert _slides(server)[title]["issue"]["inferred"] and _quotes(_slides(server)[title]["issue"]) == []
    n = len(server.big.prompts)
    r = _give(server, cl, f"  {ANSWER}\n")
    assert r.status_code == 202
    said = {k: v for k, v in r.json().items() if k not in ("at", "sign")}
    assert said == {"cl": cl, "kind": "trigger", "about": "", "text": ANSWER, "by": "owner", "queued": True}
    now = _slides(server)[title]["issue"]
    assert (_quotes(now), now["inferred"]) == ([(ANSWER, "owner", cl, "")], False)
    assert _steps(server.big, n) == [*_batches_of(server.read, cl), "points", "opening"]              # none of them twice
    assert {p["state"] for p in _slides(server, "owner")[title]["points"] if p["kind"] == "reason"} == {"answered"}
    [prompt] = [p for p in server.big.prompts[n:] if read_step(p) == title]
    assert "We saw it on two boards; see “UART-7”." in prompt and "Nobody says why" not in prompt

    n = len(server.big.prompts)
    _again(server)                                         # it stands after a re-run, and nobody is asked for it again
    assert _slides(server)[title]["issue"] == now and len(server.big.prompts) == n
    assert _give(server, cl, "No, it was a request.").json()["queued"] is True
    assert _slides(server)[title]["issue"]["quotes"][0]["text"] == "No, it was a request."


def test_a_reason_given_while_the_read_is_made_or_the_review_runs_is_not_lost(open_):  # noqa: F811
    svc = _served(open_(_two()), JobRunner)
    cl, title = _alone(svc.read)
    svc.store.replace_blobs(1, [], ["guided_answer:"], {})
    lacking(svc)
    held = Held(_two(), lambda system, user: read_step(user) == "opening")
    svc.big.answer = held
    assert svc.owner.post("/api/reviews/1/guided").status_code == 202 and held.reached.wait(60)
    assert _give(svc, cl, ANSWER).json()["queued"] is True          # the chapters of the one under way are written already
    held.go.set()
    _idle(svc.runner)
    assert _slides(svc)[title]["issue"]["quotes"][0]["text"] == ANSWER and making.state_of(svc, 1).state == "ready"

    load, said = svc.source.load, []
    svc.source.load = lambda cls: (said.append(_give(svc, cl, "It was asked for.").json()["queued"]), load(cls))[1]
    _run(svc.runner)
    _idle(svc.runner)
    assert said == [True] and _slides(svc)[title]["issue"]["quotes"][0]["text"] == "It was asked for."


def test_a_reason_given_as_a_run_ends_is_not_lost(server, monkeypatch):
    """Its read may have looked for reasons just before this one was written."""
    cl, title = _alone(server.read)
    give = server.store.give_reason
    server.store.set_review_status(1, "running")
    monkeypatch.setattr(server.store, "give_reason", lambda *a: (server.store.set_review_status(1, "done"), give(*a))[1])
    assert _give(server, cl, ANSWER).json()["queued"] is True and _slides(server)[title]["issue"]["quotes"][0]["text"] == ANSWER


def test_a_reason_is_kept_where_nothing_can_be_written(server):
    cl, _ = _alone(server.read)
    server.cfg.analysis.guided_read = False
    n = len(server.big.prompts)
    r = _give(server, cl, ANSWER)
    assert (r.status_code, r.json()["queued"]) == (202, False) and len(server.big.prompts) == n
    assert [(g["cl"], g["text"]) for g in server.store.reasons_given(1)] == [(cl, ANSWER)]
    assert _give(server, cl, " \n").status_code == _give(server, cl, "x" * 1001).status_code == 422
    assert _give(server, 999, ANSWER).status_code == 404 and len(server.store.reasons_given(1)) == 1


# ------------------------------------------------------------------ several of them, and other questions
LOGGER, ENGINE = READ_TITLES[1], READ_TITLES[3]           # of 103, 104 and 105; of the rest of 104
FIRST = {"quote": "logger: start at log level 1", "cites": ["C1"], "text": "`logger_init` sets `level` to 2."}       # by 103
STEP = {"quote": "engine: step by three", "cites": ["C1"], "text": "`svc::Engine::step` adds 3 to `r.n` once."}     # by 104


def _demo(edit):
    """The demo's read with some chapters as `edit` leaves them: a batch's title -> what is other in its answer."""
    def answer(system, user):
        out = answered(system, user)
        return {**out, **edit.get(read_step(user), {})} if isinstance(out, dict) else out
    return answer


def _quotes(issue):
    """Whose words stand in an issue: the words, who said them, of which changelist, and about which words of its message."""
    if issue is None:
        return None
    return [(q["text"], q["by"], q["cl"], q["about"]) for q in issue["quotes"]]


def _asks(svc, title):
    """The open questions of a batch's reason points: their keys, by changelist and whether they are about a message."""
    return {(p["title"].partition(",")[0], p["title"].startswith("The code doesn't")): p["key"]
            for p in _slides(svc, "owner")[title]["points"] if (p["kind"] == "reason" or p["cl"]) and p["state"] != "answered"}


def _answer(svc, cl, text, point):
    return put_seen(svc.owner, f"/api/reviews/1/reasons/{cl}", {"text": text, "point": point})


def _anew(svc, answer):
    """The review is run again, and the model asked anew for all of it."""
    svc.store.replace_blobs(1, [], ["guided_answer:"], {})
    _again(svc, answer)


def test_every_answer_of_a_batch_stands_in_its_issue(server):
    b = _slides(server)[LOGGER]
    assert len(_asks(server, LOGGER)) == 3 and _quotes(b["issue"]) == []
    given, keys = [], [b["key"]]
    for cl in (103, 104, 105):
        n = len(server.big.prompts)
        assert _give(server, cl, f"Because of {cl}.").json()["queued"]
        given.append((f"Because of {cl}.", "owner", cl, ""))
        b = _slides(server)[LOGGER]
        assert sorted(_quotes(b["issue"])) == given and len(_asks(server, LOGGER)) == 3 - len(given)
        assert b["issue"]["what"] and b["issue"]["title"] == "No log level" and not b["issue"]["inferred"]
        keys.append(b["key"])
        asked = [s for s in _steps(server.big, n) if s in READ_TITLES]
        assert sorted(asked) == sorted(_batches_of(server.read, cl))
    assert len(set(keys)) == 4                             # "Looks good" was said of fewer words
    n = len(server.big.prompts)
    _again(server)
    assert _slides(server)[LOGGER]["issue"] == b["issue"] and len(server.big.prompts) == n
    _give(server, 103, "Because of 105.")                  # the same words of another changelist are said twice
    assert len(_quotes(_slides(server)[LOGGER]["issue"])) == 3


def test_an_answer_stands_beside_a_reason_that_a_description_gives(open_):  # noqa: F811
    svc = open_(_two())
    why = "Support reported that the boot log says too much."
    _described(svc, cl104=f"logger: read the level back; engine: step by three\n\n{why}")
    svc = _served(svc)
    main = _slides(svc)[LOGGER]["issue"]
    assert _quotes(main)[0][0] == why
    _give(svc, 103, ANSWER)
    got = _quotes(_slides(svc)[LOGGER]["issue"])
    assert [q[0] for q in got] == [why, ANSWER] and [q[1] for q in got][1] == "owner"


@pytest.mark.parametrize("edit", [{"kind": "cleanup", "issue": None}, {"kind": "changed", "issue": None}, None])
def test_an_answer_stands_in_a_batch_without_an_issue(open_, edit):  # noqa: F811
    lost = lambda system, user: LlmError("busy") if read_step(user) == LOGGER else answered(system, user)          # noqa: E731
    svc = _served(open_(_demo({LOGGER: edit}) if edit else lost))
    b = _slides(svc)[LOGGER]
    assert b["issue"] is None and _asks(svc, LOGGER)
    for cl in (103, 105):
        _give(svc, cl, f"Because of {cl}.")
    now = _slides(svc)[LOGGER]
    assert sorted(_quotes(now["issue"]) or []) == [("Because of 103.", "owner", 103, ""), ("Because of 105.", "owner", 105, "")]
    issue = now["issue"]
    assert 0 < len(issue["title"]) <= 60 and (issue["what"], issue["hit"], issue["lines"], issue["inferred"]) == ("", "", [], False)
    assert now["solution"] == b["solution"] and now["key"] != b["key"]


def test_a_question_about_a_message_is_answered_alone(open_):  # noqa: F811
    svc = _served(open_(_demo({LOGGER: {"disputes": [FIRST]}})))
    asks = _asks(svc, LOGGER)
    message = asks.pop(("The code doesn't do what the message says", True))
    assert len(asks) == 3
    n = len(svc.big.prompts)
    r = _answer(svc, 103, "It counted from 1 then.", message)
    assert (r.status_code, r.json()["queued"]) == (202, True)
    assert _asks(svc, LOGGER) == asks                      # why 103 was made is still asked
    said = ("It counted from 1 then.", "owner", 103, FIRST["quote"])
    assert _quotes(_slides(svc)[LOGGER]["issue"]) == [said]
    assert [s for s in _steps(svc.big, n) if s in READ_TITLES] == [LOGGER]
    assert _slides(svc)[LOGGER]["issue"]["inferred"] is True        # nobody has said why the change was made
    _answer(svc, 103, "Users asked.", asks["CL 103", False])
    why = ("Users asked.", "owner", 103, "")
    assert sorted(_quotes(_slides(svc)[LOGGER]["issue"])) == sorted([said, why]) and len(_asks(svc, LOGGER)) == 2
    _answer(svc, 103, "It starts at 2 now.", message)      # the page may still have the point
    _give(svc, 103, "Two users asked.")
    said, why = ("It starts at 2 now.", *said[1:]), ("Two users asked.", *why[1:])
    assert sorted(_quotes(_slides(svc)[LOGGER]["issue"])) == sorted([said, why])

    _again(svc)                                            # the same question comes again, and stays answered
    assert sorted(_quotes(_slides(svc)[LOGGER]["issue"])) == sorted([said, why]) and len(_asks(svc, LOGGER)) == 2
    _anew(svc, _demo({}))                                  # the model finds nothing wrong in the message now
    assert sorted(_quotes(_slides(svc)[LOGGER]["issue"])) == sorted([said, why])
    _described(svc, cl103="logger: start at level 2")
    svc.read = built(svc)                                  # and now it doesn't say those words any more
    assert _quotes(_slides(svc)[LOGGER]["issue"]) == [why]


def test_an_answer_stands_only_where_its_question_was_asked(open_):  # noqa: F811
    """104 is of two batches."""
    svc = _served(open_(_demo({ENGINE: {"disputes": [STEP]}})))
    assert ("CL 104", False) in _asks(svc, LOGGER) and [k[1] for k in _asks(svc, ENGINE)] == [True]
    [message] = _asks(svc, ENGINE).values()
    _give(svc, 104, "Users asked.")
    now = _slides(svc)
    assert _quotes(now[LOGGER]["issue"]) == [("Users asked.", "owner", 104, "")] and _quotes(now[ENGINE]["issue"]) == []
    assert now[ENGINE]["issue"]["inferred"] is True        # its text came out as it was, so it still rests on the code alone
    assert _answer(svc, 104, "By three each time.", message).status_code == 202
    said = [("By three each time.", "owner", 104, STEP["quote"])]
    assert _quotes(_slides(svc)[ENGINE]["issue"]) == said and len(_quotes(_slides(svc)[LOGGER]["issue"])) == 1
    _anew(svc, _demo({}))
    assert _quotes(_slides(svc)[ENGINE]["issue"]) == said and len(_quotes(_slides(svc)[LOGGER]["issue"])) == 1
    more = {"quote": "logger: read the level back; engine: step by three", "cites": ["C2"],
            "text": "`logger_level` returns `level`."}
    _anew(svc, _demo({LOGGER: {"disputes": [more]}}))      # the same words are asked about in the other batch now
    now = _slides(svc)
    assert _quotes(now[ENGINE]["issue"]) == said and said[0] in _quotes(now[LOGGER]["issue"])
    assert not any(about for _, about in _asks(svc, LOGGER))


def test_a_point_that_is_not_of_the_changelist_takes_no_answer(open_):  # noqa: F811
    svc = _served(open_(_demo({LOGGER: {"disputes": [FIRST]}})))
    asks, was = _asks(svc, LOGGER), _slides(svc)
    fix = next(p["key"] for p in _slides(svc, "owner")[READ_TITLES[0]]["points"] if p["title"] == POINT)
    for key in (asks["CL 105", False], fix, "point-" + "0" * 20, "nonsense"):
        assert _answer(svc, 103, ANSWER, key).status_code == 422, key
    assert _answer(svc, 105, ANSWER, asks["The code doesn't do what the message says", True]).status_code == 422
    assert _slides(svc) == was


def test_an_answer_to_a_message_given_while_the_review_runs_is_kept(open_):  # noqa: F811
    svc = _served(open_(_demo({LOGGER: {"disputes": [FIRST]}})))
    asks, load, said = _asks(svc, LOGGER), svc.source.load, []
    message = asks.pop(("The code doesn't do what the message says", True))

    def loading(cls):
        assert svc.store.get_blob(1, BLOB) is None
        said.extend([_answer(svc, 103, "It counted from 1 then.", message), _answer(svc, 105, "No.", message)])
        return load(cls)
    svc.source.load = loading
    _run_again(svc)
    svc.source.load, svc.read = load, built(svc)
    assert [r.status_code for r in said] == [202, 422] and _asks(svc, LOGGER) == asks
    assert _quotes(_slides(svc)[LOGGER]["issue"]) == [("It counted from 1 then.", "owner", 103, FIRST["quote"])]
    svc.store.replace_blobs(1, [BLOB], [], {})
    assert _answer(svc, 103, "No.", message).status_code == 404                 # none is on its way, as for a mark
    svc.store.set_review_status(1, "running")              # a run of the changelists alone keeps what was asked
    svc.store.drop_analysis(1, CHANGES_KEEP, CHANGES_KEEP_PREFIXES)
    assert svc.store.get_blob(1, BLOB) is None and svc.store.get_blob(1, ASKED)
    assert _answer(svc, 103, "Maybe.", message).status_code == 202 and _answer(svc, 105, "No.", message).status_code == 422
    svc.store.replace_blobs(1, [ASKED], [], {})            # as with a read of a version that didn't keep that
    svc.store.replace_blobs(1, [BLOB], [], {})
    assert _answer(svc, 105, "No.", asks["CL 105", False]).status_code == 404
    assert _give(svc, 105, "Yes.").status_code == 202


def test_an_answer_is_text_in_the_report_too(open_):  # noqa: F811
    svc = _served(open_(_demo({LOGGER: {"disputes": [FIRST]}})))
    message = _asks(svc, LOGGER)["The code doesn't do what the message says", True]
    _answer(svc, 103, "<img src=x onerror=alert(1)> of 103", message)
    _give(svc, 105, "<b>bold</b> of 105")
    page = render(making.shown(svc.store.get_blob(1, BLOB)), "T")
    assert "<img src=x" not in page and "<b>bold" not in page
    assert page.count("&lt;img src=x onerror=alert(1)&gt; of 103") >= 1 and page.count("&lt;b&gt;bold&lt;/b&gt; of 105") >= 1
    assert "owner, on CL 103" in page and f"“{FIRST['quote']}”" in page


# ------------------------------------------------------------------ each question has its own answer (ruling R28)
WHO = "Who saw it first?"
WIDE, NARROW = FIRST, {**FIRST, "quote": "start at log level"}                   # both of 103's message, one in the other


def _asking(edit=None, **kinds):
    """The demo's read, where the creators of these changelists, "cl103", are asked more: the kinds of these questions."""
    write = _demo(edit or {})

    def answer(system, user):
        out = write(system, user)
        if read_step(user) == "reasons" and isinstance(out, dict):
            for e in out["changelists"]:
                e["questions"] += [{"text": WHO if k == "noticed" else f"And the {k}?", "about": k}
                                   for k in kinds.get(f"cl{e['cl']}", ())]
        return out
    return answer


def _open(svc, cl, title=LOGGER):
    """What the creator of a changelist is still asked in a batch: the keys, by what code words the question as."""
    return {p["ask"] if p["title"].startswith("The code doesn't") else p["title"].partition("missing: ")[2]: p["key"]
            for p in _slides(svc, "owner")[title]["points"] if (p["kind"] == "reason" or p["cl"]) and p["state"] != "answered" and (
                f"CL {cl}," in p["title"] or p["title"].startswith("The code doesn't"))}


def _kept(svc):
    return {(g["cl"], g["kind"], g["about"]): g["text"] for g in svc.store.reasons_given(1)}


def _told(svc, title=LOGGER):
    """What the model was last told of why a batch was made: the kind of each reason, and its words."""
    prompt = [p for p in svc.big.prompts if read_step(p) == title][-1]
    return re.findall(r"^R\d+ \| ([^|]*) \| [^|]* \| (.*)$", prompt, re.M)


TRIGGER, NOTICED = "what triggered it", "who noticed"
SAID = {TRIGGER: ("The log was empty.", "trigger"), NOTICED: ("Ann from support.", "noticed")}


@pytest.mark.parametrize("order", [(TRIGGER, NOTICED), (NOTICED, TRIGGER)])
def test_two_questions_on_why_are_answered_apart_in_any_order(open_, order):  # noqa: F811
    svc = _served(open_(_asking(cl103=["noticed"])))
    asks = _open(svc, 103)
    assert set(asks) == {TRIGGER, NOTICED}
    first, last = order
    n = len(svc.big.prompts)
    r = _answer(svc, 103, SAID[first][0], asks[first])
    assert (r.status_code, r.json()["kind"], r.json()["about"]) == (202, SAID[first][1], "")
    assert _steps(svc.big, n) == [LOGGER, "points"]        # nothing else is asked anew, as nothing else is told of it
    assert _open(svc, 103) == {last: asks[last]}
    issue = _slides(svc)[LOGGER]["issue"]
    assert [(q["text"], q["kind"]) for q in issue["quotes"]] == [SAID[first]]
    assert issue["inferred"] is (first == NOTICED)         # who noticed it is no reason
    label = {TRIGGER: "What triggered it", NOTICED: "Who noticed"}
    assert _told(svc) == [(label[first], SAID[first][0])]
    n = len(svc.big.prompts)
    _again(svc)                                            # after a re-run too, and that asks nobody
    assert _open(svc, 103) == {last: asks[last]} and len(svc.big.prompts) == n
    _anew(svc, _asking(cl103=["noticed"]))
    assert _open(svc, 103) == {last: asks[last]}

    _answer(svc, 103, SAID[last][0], asks[last])
    assert _kept(svc) == {(103, kind, ""): text for text, kind in SAID.values()}
    assert _told(svc) == [(label[k], SAID[k][0]) for k in (TRIGGER, NOTICED)] and _open(svc, 103) == {}
    assert [(q["text"], q["kind"]) for q in _slides(svc)[LOGGER]["issue"]["quotes"]] == [SAID[TRIGGER], SAID[NOTICED]]
    _answer(svc, 103, "Bob.", asks[NOTICED])               # each is said again alone
    _give(svc, 103, "It was full.")
    assert _kept(svc) == {(103, "trigger", ""): "It was full.", (103, "noticed", ""): "Bob."}


def test_the_reason_without_a_point_is_what_triggered_it(open_):  # noqa: F811
    svc = _served(open_(_asking(cl103=["origin"])))
    asks = _open(svc, 103)
    assert _give(svc, 103, ANSWER).json()["kind"] == "trigger"
    assert _open(svc, 103) == {"how it came about": asks["how it came about"]}
    _answer(svc, 103, "It was copied.", asks["how it came about"])
    assert _told(svc) == [("What triggered it", " ".join(ANSWER.split())), ("How it came about", "It was copied.")]
    page = render(making.shown(svc.store.get_blob(1, BLOB)), "T")
    assert "<b>How it came about</b>" in page and "“It was copied.”" in page


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_two_quotations_one_in_the_other_are_answered_apart(open_, order):  # noqa: F811
    svc = _served(open_(_demo({LOGGER: {"disputes": [WIDE, NARROW]}})))
    quotes = [WIDE["quote"], NARROW["quote"]]
    asks = _open(svc, 103)
    keys = [asks[f"Is “{q}” still right?"] for q in quotes]
    first, last = order
    _answer(svc, 103, f"Of {first}.", keys[first])
    left = _open(svc, 103)
    assert keys[last] in left.values() and keys[first] not in left.values()
    _again(svc)
    assert _open(svc, 103) == left
    _answer(svc, 103, f"Of {last}.", keys[last])
    assert _kept(svc) == {(103, "", quotes[i]): f"Of {i}." for i in (0, 1)}
    assert set(_quotes(_slides(svc)[LOGGER]["issue"])) == {(f"Of {i}.", "owner", 103, quotes[i]) for i in (0, 1)}
    assert set(_open(svc, 103)) == {TRIGGER}


@pytest.mark.parametrize("was, now, asked", [(NARROW, [WIDE], 0), (WIDE, [NARROW], 0),
                                             ({**FIRST, "quote": "log level 1"}, [WIDE, NARROW], 1),
                                             (WIDE, [NARROW, {**FIRST, "quote": "logger: start at log"}], 2)])
def test_a_stored_answer_meets_a_question_that_quotes_more_or_less(open_, was, now, asked):  # noqa: F811
    """`asked`: how many of the later questions stay open. An answer that would fit two of them settles neither."""
    svc = _served(open_(_demo({LOGGER: {"disputes": [was]}})))
    [key] = [k for ask, k in _open(svc, 103).items() if ask.startswith("Is ")]
    _answer(svc, 103, "Yes.", key)
    _anew(svc, _demo({LOGGER: {"disputes": now}}))
    assert len([ask for ask in _open(svc, 103) if ask.startswith("Is ")]) == asked
    assert _kept(svc) == {(103, "", was["quote"]): "Yes."}
    assert _quotes(_slides(svc)[LOGGER]["issue"]) == [("Yes.", "owner", 103, was["quote"])]


def test_databases_of_the_versions_before_give_a_changelists_trigger(tmp_path):
    """As 4e4459e made it; that of 8e62d7d is tested above."""
    path = tmp_path / "old.db"
    Store(path)._db.close()
    db = sqlite3.connect(path)
    with db:
        db.execute("DROP TABLE reasons_given")
        db.execute("CREATE TABLE reasons_given(review_id INTEGER, cl INTEGER, about TEXT NOT NULL DEFAULT '', user TEXT, at TEXT, "
                   "text TEXT, points TEXT NOT NULL DEFAULT '[]', places TEXT NOT NULL DEFAULT '[]', "
                   "PRIMARY KEY(review_id, cl, about))")
        db.executemany("INSERT INTO reasons_given VALUES(1, 7, ?, 'ann', 'T', ?, ?, '[[\"file:a.c\"]]')",
                       [("", "Because.", '["k1", "k2"]'), ("a b c", "Yes.", '["k3"]'), ("d e f", "No.", '["k4", "k5"]')])
    db.close()
    for _ in range(2):
        s = Store(path)
        assert [(g["kind"], g["about"], g["user"], g["at"], g["text"], g["points"], g["places"]) for g in s.reasons_given(1)] == [
            ("", "a b c", "ann", "T", "Yes.", ["k3"], [["file:a.c"]]),
            ("", "d e f", "ann", "T", "No.", [], [["file:a.c"]]),               # one row may hold the keys of two questions
            ("trigger", "", "ann", "T", "Because.", [], [["file:a.c"]])]
        s._db.close()


def test_what_the_version_before_kept_of_its_questions_is_not_trusted(open_):  # noqa: F811
    """It held all on why a changelist was made as one, so nobody can tell which of them a point asks."""
    svc = _served(open_(_asking(cl103=["noticed"])))
    asks = _open(svc, 103)
    old = [{"cl": 103, "about": "", "points": [*asks.values()], "places": []}]
    svc.store.replace_blobs(1, [BLOB], [], {ASKED: old})
    svc.store.set_review_status(1, "running")
    assert _answer(svc, 103, "Ann.", asks[NOTICED]).status_code == 404 and _give(svc, 103, "Yes.").status_code == 202


# ------------------------------------------------------------------ at the same time
def test_two_undos_at_once_leave_somebody_elses_marks(server, monkeypatch):
    from codetortoise import points
    first, second = _point(server)["checks"]
    _look_fine(server, "bob", first)
    _put(server, "fine")
    real, met = points._look, []

    def look(*args):
        out = real(*args)
        if not met:                                        # the other Undo is through before this one writes
            met.append(1)
            _undo(server, args[2])
            _look_fine(server, "bob", second)
        return out
    monkeypatch.setattr(points, "_look", look)
    _undo(server, _point(server)["key"])
    assert _marks(server) == {first: "bob", second: "bob"}


def test_a_shared_check_stays_marked_also_while_the_review_runs(server):
    ch = server.read.chapters[0]
    p = next(p for p in ch.points if p.title == POINT)
    ch.points.append(p.model_copy(update={"key": "point-" + "0" * 20, "title": "Another", "checks": p.checks[:1]}))
    server.store.put_blob(1, BLOB, server.read)
    for key in (p.key, ch.points[-1].key):
        assert _put(server, "fine", key=key).status_code == 200
    server.store.replace_blobs(1, [BLOB], [], {})
    server.store.set_review_status(1, "running")
    assert _put(server, "fixing", key=p.key).status_code == 200
    assert {k: m["user"] for k, m in server.store.list_marks(1).items()} == {p.checks[0]: "owner"}


def test_a_database_with_one_answer_for_each_changelist_opens(tmp_path):
    path = tmp_path / "old.db"
    Store(path)._db.close()
    db = sqlite3.connect(path)
    with db:                                               # as 8e62d7d made it
        db.execute("DROP TABLE reasons_given")
        db.execute("CREATE TABLE reasons_given(review_id INTEGER, cl INTEGER, user TEXT, at TEXT, text TEXT, "
                   "PRIMARY KEY(review_id, cl))")
        db.execute("INSERT INTO reasons_given VALUES(1, 7, 'ann', '2026-12-28T10:00:00+00:00', 'Because.')")
    db.close()
    for _ in range(2):
        s = Store(path)
        [g] = s.reasons_given(1)
        assert (g["cl"], g["about"], g["user"], g["at"], g["text"]) == (7, "", "ann", "2026-12-28T10:00:00+00:00", "Because.")
        s._db.close()


@pytest.mark.parametrize("about", ["", "about TEXT NOT NULL DEFAULT '', points TEXT NOT NULL DEFAULT '[]', "
                                       "places TEXT NOT NULL DEFAULT '[]', "])
def test_a_database_that_is_made_over_tells_of_the_next_answer_at_once(tmp_path, about):
    """The slides are made again when the stamp of their marks changes, which the triggers of the table see to."""
    path = tmp_path / "old.db"
    Store(path)._db.close()
    db = sqlite3.connect(path)
    with db:
        db.execute("DROP TABLE reasons_given")
        db.execute(f"CREATE TABLE reasons_given(review_id INTEGER, cl INTEGER, {about}user TEXT, at TEXT, text TEXT)")
    db.close()
    s = Store(path)                                        # opened once: no restart comes before the answer
    was = s.stamps(1).get("marks")
    s.give_reason(1, "owner", "Because.", 7)
    assert s.stamps(1).get("marks") != was
    s._db.close()


# ------------------------------------------------------------------ among the other reasons
def _reason(cl, source, text, parts=("P1",), by=""):
    return Reason(cl=cl, kind="trigger", text="", quote=text, source=source, parts=[*parts], by=by)


def test_an_answer_joins_what_was_found_and_leaves_nothing_to_ask():
    from codetortoise.guided.model import Ask
    parts = [Part(id=i, kind="functions", names=[], files=["a.c"], cls=cls) for i, cls in (("P1", [1]), ("P2", [1, 2]))]
    found = [ClReasons(cl=1, reasons=[_reason(1, "description", "It failed.")], parts=["P1", "P2"], unsure=True,
                       questions=[Ask(text="Why?", about="trigger")])]
    given = [{"cl": n, "kind": "" if about else "trigger", "about": about, "text": f"Of {n}.", "user": "ann"}
             for n, about in ((1, ""), (2, ""), (2, "x y z"), (9, ""))]
    one, two = gaps.with_given(found, parts, given)                             # 9 has no part: nothing to say it of
    assert [(r.source, r.quote, r.by, r.parts) for r in one.reasons] == [
        ("creator", "Of 1.", "ann", ["P1", "P2"]), ("description", "It failed.", "", ["P1"])]
    assert (one.questions, one.unsure, two.cl, two.parts, two.reasons[0].quote) == ([], False, 2, ["P2"], "Of 2.")
    assert found[0].unsure and one.found() == "told by its creator: what triggered it; in its description: what triggered it " \
        "(for part of the change)"
    b = Batch(id="B1", title="T", parts=["P1", "P2"], cls=[BatchCl(cl=1), BatchCl(cl=2)])
    assert gaps.gaps(b, [one, two]) == [] and gaps.gaps(b, found) != []
    assert gaps.with_given(found, parts, []) == found


def test_the_answers_of_a_batch_stand_in_order_and_an_answer_on_a_message_is_no_reason():
    said = _reason(2, "creator", "Of its words", by="ann").model_copy(update={"about": "a b c"})
    ch = Chapter(batch="B1", why=[said, _reason(1, "creator", "Said 1", by="ann"), _reason(2, "creator", "Said 2", by="ann"),
                                  _reason(3, "description", "Desc 3")])
    assert [r.quote for r in ch.answers(2)] == ["Said 2", "Of its words", "Said 1"]
    assert [r.quote for r in ch.answers()] == ["Said 1", "Said 2", "Of its words"]
    assert ch.told(2).quote == "Desc 3" and ch.reason(2) == "Why: “Said 2”"
    ch.why = [said]
    assert ch.told(2) is None and ch.reason(2) == ""


# ------------------------------------------------------------------ while the read is made
def test_the_creator_is_told_how_far_it_is_and_asked_at_once(open_):  # noqa: F811
    """The questions on why come with the first step, and what is answered then isn't asked again."""
    svc = _served(open_(_two()), JobRunner)
    now = lambda who="owner": getattr(svc, who).get("/api/reviews/1/making")  # noqa: E731
    assert now().json() is None and now("bob").status_code == 403
    svc.store.replace_blobs(1, [], ["guided_answer:"], {})
    lacking(svc)
    first, last = (Held(_two(), lambda system, user, s=s: read_step(user) == s) for s in ("reasons", READ_TITLES[1]))
    svc.big.answer = first
    assert svc.owner.post("/api/reviews/1/guided").status_code == 202 and first.reached.wait(60)
    assert now().json() == {"step": "reasons", "done": 0, "of": 0, "asks": []}
    svc.big.answer = last
    first.go.set()
    assert last.reached.wait(60)
    told = now().json()
    assert (told["step"], told["of"], told["done"] < 4) == ("chapters", 4, True)
    assert [(q["cl"], q["about"], q["said"]) for q in told["asks"]] == [(cl, "trigger", "") for cl in range(101, 106)]
    assert told["asks"][0]["text"].startswith("What made you change the")
    r = svc.owner.put("/api/reviews/1/reasons/103", json={"text": ANSWER, "about": "trigger"})
    assert r.json()["queued"] and [q["said"] for q in now().json()["asks"]] == ["", "", ANSWER, "", ""]            # none is lost
    last.go.set()
    _idle(svc.runner)
    assert now().json() is None
    assert ("CL 103", False) not in _asks(svc, LOGGER) and (ANSWER, "owner", 103, "") in _quotes(_slides(svc)[LOGGER]["issue"])


def test_what_is_asked_early_is_answered_by_its_kind(server):
    r = server.owner.put("/api/reviews/1/reasons/104", json={"text": "A tester did.", "about": "noticed"})
    assert (r.json()["kind"], r.json()["about"]) == ("noticed", "")
    assert [(g["cl"], g["kind"]) for g in server.store.reasons_given(1)] == [(104, "noticed")]
    assert server.owner.put("/api/reviews/1/reasons/104", json={"text": "x", "about": "whim"}).status_code == 422


def test_a_point_says_whose_answer_it_wants_and_what_of(open_):  # noqa: F811
    svc = _served(open_(_demo({LOGGER: {"disputes": [FIRST]}})))
    all_ = _slides(svc, "owner")
    assert sorted((p["cl"], p["about"]) for p in all_[LOGGER]["points"]) == [
        (103, ""), (103, "trigger"), (104, "trigger"), (105, "trigger")]
    assert [(p["cl"], p["about"]) for p in all_[READ_TITLES[0]]["points"] if p["kind"] != "reason"] == [(None, "")]
    r = _answer(svc, 103, "No.", "point-" + "0" * 20)
    assert (r.status_code, r.json()["detail"]) == (422, "This isn't asked any more.")


def test_a_point_that_was_answered_says_so_until_it_is_gone(open_):  # noqa: F811
    """So that a page that is loaded again while the new texts are written doesn't ask again."""
    svc = _served(open_(_demo({LOGGER: {"disputes": [FIRST]}})), JobRunner)
    asks = _asks(svc, LOGGER)
    held = Held(_demo({LOGGER: {"disputes": [FIRST]}}))
    svc.big.answer = held
    for (_, message), key in asks.items():
        if message:
            assert _answer(svc, 103, "It counted from 1 then.", key).status_code == 202
            told = {p["key"]: p for p in _slides(svc, "owner")[LOGGER]["points"]}
            assert [(p["state"], p["by"], p["said"]) for k, p in told.items() if k != key] == [("open", "", "")] * 3
            assert (told[key]["state"], told[key]["by"], told[key]["said"]) == ("answered", "owner", "It counted from 1 then.")
    held.go.set()
    _idle(svc.runner)
    assert not any(message for _, message in _asks(svc, LOGGER))
