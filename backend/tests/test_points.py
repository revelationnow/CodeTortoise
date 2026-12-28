"""What became of a point, and the reasons that a creator gives (spec 2026-12-27-issue-then-solution §5)."""
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient
from helpers import make_app
from scripted_llm import READ_TITLES, read_step
from test_guided_build import _read as built
from test_guided_build import _run_again, _steps, open_, reviewed  # noqa: F401  (fixtures)
from test_guided_making import Held, Inline, _idle, _login, _run, answered

from codetortoise import filestore
from codetortoise.guided import gaps, making
from codetortoise.guided.blobs import BLOB
from codetortoise.guided.model import Batch, BatchCl, Chapter, ClReasons, Reason
from codetortoise.guided.parts import Part
from codetortoise.guided.settling import _line_of, files_at
from codetortoise.guided.shapes import FileAt
from codetortoise.guided.slides import LineAt
from codetortoise.paths import canon
from codetortoise.pipeline import JobRunner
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
    return getattr(svc, who).put(f"/api/reviews/1/points/{key}", json={"state": state, "text": text})


def _undo(svc, key=None):
    r = svc.owner.delete(f"/api/reviews/1/points/{key or _point(svc)['key']}")
    assert r.status_code == 200
    return r.json()


def _marks(svc):
    """What Explore shows as looking fine: the check -> who said so."""
    return {k: m["user"] for k, m in svc.owner.get("/api/reviews/1/checks/marks").json().items() if not m["changed"]}


def _look_fine(svc, who, *keys):
    assert getattr(svc, who).post("/api/reviews/1/checks/marks", json={"keys": keys}).status_code == 200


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
                        "comment": None}
    now = _point(server)
    assert now == {**p, "state": "fine", "by": "owner", "said": "Such lines are never logged."}
    assert _marks(server) == dict.fromkeys(p["checks"], "owner")
    assert set(server.owner.get("/api/reviews/1/ticks").json()["checks"]) >= {*p["checks"]}               # as "Looks fine" does
    assert _undo(server) == {"key": p["key"], "state": "open", "by": "", "said": "", "again": False, "comment": None}
    assert _point(server) == p and _marks(server) == {}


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
    from codetortoise.llm.client import LlmError
    _put(server, "fine", "Rare.")
    server.store.replace_blobs(1, [], ["guided_answer:"], {})
    _again(server, lambda system, user: LlmError("busy") if read_step(user) == READ_TITLES[0] else _two()(system, user))
    assert server.read.chapters[0].source == "none" and POINT not in _points(server)
    _again(server, _two())
    assert (_point(server)["state"], _point(server)["said"]) == ("fine", "Rare.")


def test_a_check_that_a_fine_point_gains_is_marked_too_and_one_reopened_since_is_not(server):
    one, two = _point(server)["checks"]
    [p] = [p for ch in server.read.chapters for p in ch.points if p.title == POINT]
    p.checks = [one]
    server.store.put_blob(1, BLOB, server.read)
    _put(server, "fine")
    assert _marks(server) == {one: "owner"}
    assert server.bob.post("/api/reviews/1/checks/unmarks", json={"keys": [one]}).status_code == 200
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
    assert server.store.point_marks(1) == server.store.reasons_given(1) == {}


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
    server.cfg.analysis.guided_read = False                # it is kept, and not told yet
    _give(server, 102, "HIDDEN reason")
    server.cfg.analysis.guided_read = True
    said = _all_that(server, "bob")
    assert [u for u, text in said.items() if any(w in text for w in ("HIDDEN", key, reason))] == []
    assert said["/api/reviews/1/slides"] == before["/api/reviews/1/slides"]                  # not even that something changed
    assert "HIDDEN" in _all_that(server, "owner")["/api/reviews/1/slides"]
    _put(server, "asked", "ASKED")
    assert {u for u, text in _all_that(server, "bob").items() if "ASKED" in text} == {"/api/reviews/1/comments"}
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
    assert s.list_marks(1)["k"]["user"] == "bob" and s.point_marks(1) == s.reasons_given(1) == {}
    s.give_reason(1, 7, "owner", "Because.")
    assert s.reasons_given(1)[7]["text"] == "Because."


# ------------------------------------------------------------------ the reasons they give
def _batches_of(read, cl):
    return [b.title for b in read.batches if cl in [c.cl for c in b.cls]]


def _slides(svc, who="bob"):
    return {b["title"]: b for b in getattr(svc, who).get("/api/reviews/1/slides").json()["batches"]}


def _give(svc, cl, text):
    return svc.owner.put(f"/api/reviews/1/reasons/{cl}", json={"text": text})


def _alone(read):
    """A changelist that is all of one batch, whose title is given too."""
    return next((b.cls[0].cl, b.title) for b, ch in zip(read.batches, read.chapters, strict=True) if len(b.cls) == 1 and ch.issue)


def test_a_reason_given_is_the_issues_quote_and_asks_only_for_its_batches(server):
    cl, title = _alone(server.read)
    assert any(p["title"].startswith("Missing") and p["kind"] == "reason" for p in _slides(server, "owner")[title]["points"])
    assert _slides(server)[title]["issue"]["inferred"] and _slides(server)[title]["issue"]["quote"] == ""
    n = len(server.big.prompts)
    r = _give(server, cl, f"  {ANSWER}\n")
    assert r.status_code == 202
    assert {k: v for k, v in r.json().items() if k != "at"} == {"cl": cl, "text": ANSWER, "by": "owner", "queued": True}
    now = _slides(server)[title]["issue"]
    assert (now["quote"], now["by"], now["inferred"]) == (ANSWER, "owner", False)
    assert _steps(server.big, n) == [*_batches_of(server.read, cl), "points", "opening"]              # none of them twice
    assert not [p for p in _slides(server, "owner")[title]["points"] if p["kind"] == "reason"]
    [prompt] = [p for p in server.big.prompts[n:] if read_step(p) == title]
    assert "We saw it on two boards; see “UART-7”." in prompt and "Nobody says why" not in prompt

    n = len(server.big.prompts)
    _again(server)                                         # it stands after a re-run, and nobody is asked for it again
    assert _slides(server)[title]["issue"] == now and len(server.big.prompts) == n
    assert _give(server, cl, "No, it was a request.").json()["queued"] is True
    assert _slides(server)[title]["issue"]["quote"] == "No, it was a request."


def test_a_reason_given_while_the_read_is_made_or_the_review_runs_is_not_lost(open_):  # noqa: F811
    svc = _served(open_(_two()), JobRunner)
    cl, title = _alone(svc.read)
    svc.store.replace_blobs(1, [], ["guided_answer:"], {})
    held = Held(_two(), lambda system, user: read_step(user) == "points")
    svc.big.answer = held
    assert svc.owner.post("/api/reviews/1/guided").status_code == 202 and held.reached.wait(60)
    assert _give(svc, cl, ANSWER).json()["queued"] is True          # the chapters of the one under way are written already
    held.go.set()
    _idle(svc.runner)
    assert _slides(svc)[title]["issue"]["quote"] == ANSWER and making.state_of(svc, 1).state == "ready"

    load, said = svc.source.load, []
    svc.source.load = lambda cls: (said.append(_give(svc, cl, "It was asked for.").json()["queued"]), load(cls))[1]
    _run(svc.runner)
    _idle(svc.runner)
    assert said == [True] and _slides(svc)[title]["issue"]["quote"] == "It was asked for."


def test_a_reason_given_as_a_run_ends_is_not_lost(server, monkeypatch):
    """Its read may have looked for reasons just before this one was written."""
    cl, title = _alone(server.read)
    give = server.store.give_reason
    server.store.set_review_status(1, "running")
    monkeypatch.setattr(server.store, "give_reason", lambda *a: (server.store.set_review_status(1, "done"), give(*a))[1])
    assert _give(server, cl, ANSWER).json()["queued"] is True and _slides(server)[title]["issue"]["quote"] == ANSWER


def test_a_reason_is_kept_where_nothing_can_be_written(server):
    cl, _ = _alone(server.read)
    server.cfg.analysis.guided_read = False
    n = len(server.big.prompts)
    r = _give(server, cl, ANSWER)
    assert (r.status_code, r.json()["queued"]) == (202, False) and len(server.big.prompts) == n
    assert server.store.reasons_given(1)[cl]["text"] == ANSWER
    assert _give(server, cl, " \n").status_code == _give(server, cl, "x" * 1001).status_code == 422
    assert _give(server, 999, ANSWER).status_code == 404 and [*server.store.reasons_given(1)] == [cl]


# ------------------------------------------------------------------ among the other reasons
def _reason(cl, source, text, parts=("P1",), by=""):
    return Reason(cl=cl, kind="trigger", text="", quote=text, source=source, parts=[*parts], by=by)


def test_an_answer_joins_what_was_found_and_leaves_nothing_to_ask():
    from codetortoise.guided.model import Ask
    parts = [Part(id=i, kind="functions", names=[], files=["a.c"], cls=cls) for i, cls in (("P1", [1]), ("P2", [1, 2]))]
    found = [ClReasons(cl=1, reasons=[_reason(1, "description", "It failed.")], parts=["P1", "P2"], unsure=True,
                       questions=[Ask(text="Why?", about="trigger")])]
    given = {n: {"text": f"Of {n}.", "user": "ann", "at": ""} for n in (1, 2, 9)}
    one, two = gaps.with_given(found, parts, given)                             # 9 has no part: nothing to say it of
    assert [(r.source, r.quote, r.by, r.parts) for r in one.reasons] == [
        ("creator", "Of 1.", "ann", ["P1", "P2"]), ("description", "It failed.", "", ["P1"])]
    assert (one.questions, one.unsure, two.cl, two.parts, two.reasons[0].quote) == ([], False, 2, ["P2"], "Of 2.")
    assert found[0].unsure and one.found() == "told by its creator: what triggered it; in its description: what triggered it " \
        "(for part of the change)"
    b = Batch(id="B1", title="T", parts=["P1", "P2"], cls=[BatchCl(cl=1), BatchCl(cl=2)])
    assert gaps.gaps(b, [one, two]) == [] and gaps.gaps(b, found) != []
    assert gaps.with_given(found, parts, {}) == found


def test_the_creators_words_go_before_the_descriptions_of_their_changelist():
    ch = Chapter(batch="B1", why=[_reason(1, "description", "Desc 1"), _reason(1, "creator", "Said 1", by="ann"),
                                  _reason(2, "creator", "Said 2", by="ann")])
    assert [ch.told(main).quote for main in (1, 2, None)] == ["Said 1", "Said 2", "Said 1"]
    assert ch.reason(1) == "Why: “Said 1”"
    ch.why = ch.why[:1] + ch.why[2:]
    assert ch.told(1).quote == "Desc 1"                    # what the changelist it mostly is says itself
