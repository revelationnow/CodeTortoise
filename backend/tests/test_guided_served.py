"""The guided read as it is served (spec 2026-12-24-guided-read §9, I3 of the branch review): made once, sent once, never stale,
and never to whoever may not have it."""
import gzip
import json
import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient
from helpers import make_app
from test_guided_build import _read as built
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_making import Inline, _login
from test_scene_ideas import idea

from codetortoise.guided import making, served, settling
from codetortoise.guided.blobs import BLOB, SCENES, STATE
from codetortoise.guided.scenes import ChapterScene, stored_scenes
from codetortoise.guided.view import view
from codetortoise.paths import canon
from codetortoise.scenes.model import Scene
from codetortoise.store import Store

URL = "/api/reviews/1/guided"


@pytest.fixture
def server(open_):  # noqa: F811
    svc = open_()
    svc.read = built(svc)
    svc.app = make_app(svc, Inline(svc))
    svc.owner, svc.bob = _login(svc.app, "owner"), _login(svc.app, "bob")
    return svc


@pytest.fixture
def made(monkeypatch):
    """How often a view is made for the page."""
    n = []
    monkeypatch.setattr(served, "view", lambda *a: n.append(1) or view(*a))
    return n


def _fresh(svc):
    """The answer made from nothing but what is stored."""
    s, root = svc.store, canon(str(svc.cfg.workspace.root))
    v = view(making.shown(s.get_blob(1, BLOB)), stored_scenes(s.get_blob(1, SCENES) or [], 1))
    v.files = settling.files_of(s, 1, root, v)
    settling.list_unjudged(s, 1, root, v)
    return json.loads(v.model_dump_json(by_alias=True))


def _ask(c, tag=None, **more):
    return c.get(URL, headers={**({"If-None-Match": tag} if tag else {}), **more})


# ------------------------------------------------------------------ once
def test_the_answer_is_what_is_stored_and_is_made_once(server, made):
    first = _ask(server.owner)
    assert first.json() == _fresh(server) and first.headers["content-type"] == "application/json"
    assert first.headers["cache-control"] == "private, no-cache" and "Cookie" in first.headers["vary"]
    again = _ask(server.owner)
    assert (again.content, again.headers["etag"]) == (first.content, first.headers["etag"]) and len(made) == 1


def test_who_has_it_gets_nothing_again(server):
    tag = _ask(server.owner).headers["etag"]
    for names in (tag, tag.removeprefix("W/"), f'"x", {tag}', "*"):
        r = _ask(server.owner, names)
        assert (r.status_code, r.content, r.headers["etag"]) == (304, b"", tag), names
    for names in ('"x"', "", tag.strip('W/"'), 'W/""'):
        assert _ask(server.owner, names).status_code == 200, names


@pytest.mark.parametrize("takes,zipped", [("gzip, deflate, br", True), ("*", True), ("gzip;q=0.5", True), ("GZIP", True),
                                          ("identity", False), ("gzip;q=0", False), ("br", False), ("gzip;q=x", False)])
def test_it_is_sent_small_to_whoever_can_unzip_it(server, takes, zipped):
    with server.owner.stream("GET", URL, headers={"Accept-Encoding": takes}) as r:
        raw = b"".join(r.iter_raw())
    assert (r.headers.get("content-encoding") == "gzip") is zipped and "Accept-Encoding" in r.headers["vary"]
    assert json.loads(gzip.decompress(raw) if zipped else raw) == _fresh(server)


def test_readers_who_come_at_once_wait_for_one_making(server, made):
    got, at = [], threading.Barrier(6)

    def ask():
        at.wait()
        got.append(served.answer(server.store, 1, "/w").tag)
    readers = [threading.Thread(target=ask) for _ in range(6)]
    for t in readers:
        t.start()
    for t in readers:
        t.join()
    assert len(set(got)) == 1 and len(got) == 6 and len(made) == 1


def test_a_few_reviews_are_kept(server, made):
    store = server.store
    rids = [1, *(store.create_review("more", "owner", [101]) for _ in range(served.MOST))]
    for rid in rids:
        store.put_blob(rid, BLOB, server.read)
        assert served.answer(store, rid, "/w")
    assert len(made) == served.MOST + 1
    mine = [k for k in served._made if k[0] == str(store.path)]
    assert [rid for _, rid in mine] == rids[1:] and len(served._made) == served.MOST and set(served._answers) <= set(served._made)
    served.answer(store, rids[1], "/w")
    assert len(made) == served.MOST + 1                    # those are still there; the first is made again
    served.answer(store, 1, "/w")
    assert len(made) == served.MOST + 2


# ------------------------------------------------------------------ never stale
def _settle(s):
    # not one that some chapter holds: that says nothing of what people did to it
    s.set_finding_state(1, next(f.id for f in s.list_findings(1) if f.verdict is None and f.severity in ("high", "medium")), "ack")


def _scene(svc):
    scene = Scene.model_validate(idea("One"))
    svc.store.put_blob(1, SCENES, [ChapterScene(batch=b.id, scenes=[scene], rows=[[]]) for b in svc.read.batches])


def _another(svc):
    svc.store.replace_blobs(1, [], [], {BLOB: svc.read.model_copy(update={"headline": "Another"})})


def _board(svc):
    b = svc.store.get_blob(1, "board")
    for n in b["nodes"]:
        n["label"] += "_renamed"
    svc.store.put_blob(1, "board", b)


def _files(svc):
    listing = svc.store.get_blob(1, "changed_files")
    for f in listing:
        f["cls"] = f["cls"][:1]
    svc.store.put_blob(1, "changed_files", listing)


def _judged(svc):
    svc.store.put_findings(1, [f.model_copy(update={"verdict": "no_hazard"}) for f in svc.store.list_findings(1)])


CHANGES = {"a finding settled": lambda svc: _settle(svc.store), "another read": _another, "the boards": _board,
           "the changed files": _files, "a finding judged": _judged,
           "the checks": lambda svc: svc.store.replace_blobs(1, ["reading"], [], {})}


@pytest.mark.parametrize("what", list(CHANGES))
def test_whatever_it_is_made_from_changes_it(server, what):
    was = _ask(server.owner)
    CHANGES[what](server)
    now = _ask(server.owner, was.headers["etag"])
    assert now.status_code == 200, what
    assert now.json() == _fresh(server) != was.json() and now.headers["etag"] != was.headers["etag"]
    assert _ask(server.bob, now.headers["etag"]).status_code == 304


def test_scenes_that_are_stored_and_dropped_show_and_go(server):
    was = _ask(server.owner)
    _scene(server)
    now = _ask(server.owner, was.headers["etag"])
    assert now.status_code == 200 and now.json() == _fresh(server)
    assert all(c["scene"]["scene"]["name"] == "One" for c in now.json()["chapters"])
    server.store.replace_blobs(1, [SCENES], [], {})
    back = _ask(server.owner, now.headers["etag"])
    assert back.status_code == 200 and back.content == was.content and back.headers["etag"] == was.headers["etag"]


def test_a_settled_finding_does_not_make_the_whole_again(server, made):
    _ask(server.owner)
    _settle(server.store)
    assert "ack" in [u["state"] for u in _ask(server.owner).json()["unjudged"]] and len(made) == 1


def test_a_read_dropped_kept_and_replaced_between_two_requests(server):
    store, tag = server.store, _ask(server.owner).headers["etag"]
    store.put_blob(1, STATE, {"state": "ready", "why": "the model is down"})                 # a later try failed: this one stays
    assert server.owner.get("/api/reviews/1").json()["guided"]["kept"] is True
    assert _ask(server.owner, tag).status_code == 304
    store.replace_blobs(1, [BLOB, SCENES], [], {})
    assert _ask(server.owner, tag).status_code == 404 and _ask(server.owner, "*").status_code == 404
    assert server.owner.get("/api/reviews/1").json()["guided"]["read"] is False
    store.put_blob(1, BLOB, server.read)                                                     # one that says the same
    assert _ask(server.owner, tag).status_code == 304
    _another(server)
    assert _ask(server.owner, tag).json()["headline"] == "Another"
    store.put_blob(1, "mode", "changes")
    assert _ask(server.owner, tag).status_code == 404


def test_a_read_this_code_cannot_show_is_none_until_it_is_replaced(server):
    tag = _ask(server.owner).headers["etag"]
    server.store.put_blob(1, BLOB, server.read.model_copy(update={"version": making.VERSION + 1}))
    for _ in range(2):
        assert _ask(server.owner, tag).status_code == 404 and not making.has_read(server.store, 1)
    server.store.put_blob(1, BLOB, server.read)
    assert _ask(server.owner, tag).status_code == 304 and making.has_read(server.store, 1)


def test_a_change_while_it_is_made_is_not_missed(server, monkeypatch):
    """What is made then may be of either; the next request must not get it."""
    files = served.files_of

    def slow(*a):
        monkeypatch.setattr(served, "files_of", files)
        _another(server)
        _settle(server.store)
        return files(*a)
    monkeypatch.setattr(served, "files_of", slow)
    first = _ask(server.owner)
    now = _ask(server.owner, first.headers["etag"])
    assert now.status_code == 200 and now.json() == _fresh(server) and now.json()["headline"] == "Another"


def test_another_folder_of_the_workspace_is_another_answer(server):
    a, b = (served.answer(server.store, 1, root) for root in (canon(str(server.cfg.workspace.root)), "/elsewhere"))
    assert a.tag != b.tag and b"/elsewhere" not in b.body()


# ------------------------------------------------------------------ to whom
def test_nobody_gets_it_by_its_tag(server):
    """An owner's request, then a guest's, then one of nobody, on the same review."""
    server.store.put_blob(1, STATE, {"state": "ready", "why": "https://model.internal refused"})
    tag = _ask(server.owner).headers["etag"]
    mine, his = _ask(server.owner), _ask(server.bob)
    assert mine.content == his.content and b"model.internal" not in mine.content             # nothing in it is for one reader
    for tag_ in (None, tag, "*"):
        r = _ask(TestClient(server.app), tag_)
        assert r.status_code == 401 and "etag" not in r.headers and b"headline" not in r.content
    told = [c.get("/api/reviews/1").json()["guided"]["why"] for c in (server.owner, server.bob, server.owner)]
    assert told == ["https://model.internal refused", "", "https://model.internal refused"]


# ------------------------------------------------------------------ the stamps
def test_each_write_of_what_it_is_made_from_has_its_own_stamp(tmp_path):
    s = Store(tmp_path / "t.db")
    rid, other = (s.create_review("t", "owner", [n]) for n in (1, 2))
    assert s.stamps(rid) == {}
    seen = [s.stamps(rid)]

    def moved(what):
        was, now = seen[-1], s.stamps(rid)
        seen.append(now)
        return {k for k in was.keys() | now.keys() if was.get(k) != now.get(k)} == set(what)
    s.put_blob(rid, "guided_read", 1)
    assert moved(["read"])
    s.put_blob(rid, "guided_read", 1)                      # the same again is another one: nobody has to compare
    assert moved(["read"])
    s.replace_blobs(rid, [], [], {"guided_scenes": []})
    assert moved(["read"])
    s.put_blob(rid, "board:c1", {})
    assert moved(["code"])
    s.put_blob(rid, "changed_file://d/a.c", {})
    assert moved(["code"])
    for key in ("guided_state", "guided_answer:x", "storyboard", "boards"):
        s.put_blob(rid, key, {})
        assert moved([]), key
    s.put_blob(other, "guided_read", 1)
    assert moved([])
    s.put_blob(rid, "reading", {})
    assert moved(["findings"])
    s.start_run(rid, ["ingest"], ["guided_read", "guided_scenes"], {"mode": "full"})
    assert moved(["read"])
    stamps = [x for one in seen for x in one.values()]
    assert len({(k, v) for one in seen for k, v in one.items()}) == 7 and all(len(x) == 32 for x in stamps)


def test_a_write_that_is_taken_back_keeps_the_stamp(tmp_path):
    s = Store(tmp_path / "t.db")
    rid = s.create_review("t", "owner", [1])
    s.put_blob(rid, "guided_read", 1)
    was = s.stamps(rid)

    def no():
        raise RuntimeError
    with pytest.raises(RuntimeError):
        s.replace_blobs(rid, ["guided_read"], [], {"guided_scenes": 1}, check=no)
    with pytest.raises(sqlite3.IntegrityError):
        s.start_run(rid, ["a", "a"], ["guided_read"], {})
    assert s.stamps(rid) == was and s.get_blob(rid, "guided_read") == 1


def test_a_writer_that_knows_nothing_of_stamps_changes_them_too(server):
    """An older version on the same database after a downgrade, or the command line beside the server."""
    tag = _ask(server.owner).headers["etag"]
    text = server.read.model_copy(update={"headline": "By another"}).model_dump_json()
    db = sqlite3.connect(server.store.path)
    with db:
        db.execute("INSERT OR REPLACE INTO blobs(review_id, key, json) VALUES(1, 'guided_read', ?)", (text,))
    db.close()
    assert _ask(server.owner, tag).json()["headline"] == "By another"


def test_a_database_from_before_the_stamps_is_served_and_stamped_from_then_on(server):
    path = server.store.path
    db = sqlite3.connect(path)
    with db:
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall():
            db.execute(f"DROP TRIGGER {name}")
        db.execute("DROP TABLE stamps")
    db.close()
    s = Store(path)
    served._made.clear()
    served._answers.clear()
    root = canon(str(server.cfg.workspace.root))
    was = served.answer(s, 1, root)
    assert s.stamps(1) == {} and was == served.answer(s, 1, root) and making.has_read(s, 1)
    _settle(s)
    now = served.answer(s, 1, root)
    assert now.tag != was.tag and list(s.stamps(1)) == ["findings"]
    s.put_blob(1, BLOB, server.read.model_copy(update={"headline": "New"}))
    assert b'"headline":"New"' in served.answer(s, 1, root).body()


def test_what_a_tick_or_a_comment_finds_goes_by_the_stamp(server):
    keys = set(settling.kept_in(server.store, 1))
    assert keys == {c["key"] for c in _fresh(server)["chapters"]}
    server.store.replace_blobs(1, [BLOB], [], {})
    assert settling.kept_in(server.store, 1) == {} and settling.own_marks(server.store, 1) == frozenset()
    server.store.put_blob(1, BLOB, server.read)
    assert set(settling.kept_in(server.store, 1)) == keys
