"""The slides as they are served (spec 2026-12-24-guided-read §9, I3 of the branch review): made once, sent once, never stale,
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
from test_guided_slides import _tainted
from test_scene_ideas import idea

from codetortoise.guided import drawing, making, served, settling
from codetortoise.guided.blobs import BLOB, SCENES, STATE
from codetortoise.guided.scenes import ChapterScene, stored_scenes
from codetortoise.guided.slides import People, halves, held_by, paths_added, paths_of, slides
from codetortoise.paths import canon
from codetortoise.scenes.model import Scene
from codetortoise.store import Store

URL = "/api/reviews/1/slides"


@pytest.fixture
def server(open_):  # noqa: F811
    svc = open_()
    svc.read = built(svc)
    svc.app = make_app(svc, Inline(svc))
    svc.owner, svc.bob = _login(svc.app, "owner"), _login(svc.app, "bob")
    return svc


@pytest.fixture
def made(monkeypatch):
    """How often the slides are made for the page."""
    n = []
    monkeypatch.setattr(served, "halves", lambda *a: n.append(1) or halves(*a))
    return n


def _fresh(svc, role="creator"):
    """The answer made from nothing but what is stored."""
    s, root = svc.store, canon(str(svc.cfg.workspace.root))
    read = making.shown(s.get_blob(1, BLOB))
    people = served._of_creator(s, 1, root, held_by(read)) if role == "creator" else People()
    v = slides(read, stored_scenes(s.get_blob(1, SCENES) or [], 1), role, people)
    v.files = settling.files_at(s, 1, root, paths_of(v).union(*(paths_added(b) for b in v.batches if role == "creator")))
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
        got.append(served.slides_answer(server.store, 1, "/w", "creator", []).tag)
    readers = [threading.Thread(target=ask) for _ in range(6)]
    for t in readers:
        t.start()
    for t in readers:
        t.join()
    assert len(set(got)) == 1 and len(got) == 6 and len(made) == 1


# ------------------------------------------------------------------ never stale
def _settle(s):
    # not one that some chapter holds: that says nothing of what people did to it
    s.set_finding_state(1, next(f.id for f in s.list_findings(1) if f.verdict is None and f.severity in ("high", "medium")), "ack")


def _scene(svc):
    scene = Scene.model_validate(idea("One"))
    svc.store.put_blob(1, SCENES, [ChapterScene(batch=b.id, key="k", scene=scene) for b in svc.read.batches])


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
    assert _ask(server.owner, now.headers["etag"]).status_code == 304 and _ask(server.bob).json() == _fresh(server, "reviewer")


def test_scenes_that_are_stored_and_dropped_show_and_go(server):
    was = _ask(server.owner)
    _scene(server)
    now = _ask(server.owner, was.headers["etag"])
    assert now.status_code == 200 and now.json() == _fresh(server)
    assert all(b["scene"]["scene"]["name"] == "One" for b in now.json()["batches"])
    server.store.replace_blobs(1, [SCENES], [], {})
    back = _ask(server.owner, now.headers["etag"])
    assert back.status_code == 200 and back.content == was.content and back.headers["etag"] == was.headers["etag"]


def test_a_read_dropped_kept_and_replaced_between_two_requests(server):
    store, tag = server.store, _ask(server.owner).headers["etag"]
    store.put_blob(1, STATE, {"state": "ready", "why": "the model is down"})                 # a later try failed: this one stays
    assert server.owner.get("/api/reviews/1").json()["guided"]["kept"] is True
    now = _ask(server.owner, tag)
    assert now.status_code == 200 and now.json()["notes"] == ["A later try to explain this review failed. This is the one before."]
    tag = now.headers["etag"]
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
    files = served.files_at

    def slow(*a):
        monkeypatch.setattr(served, "files_at", files)
        _another(server)
        _settle(server.store)
        return files(*a)
    monkeypatch.setattr(served, "files_at", slow)
    first = _ask(server.owner)
    now = _ask(server.owner, first.headers["etag"])
    assert now.status_code == 200 and now.json() == _fresh(server) and now.json()["headline"] == "Another"


def test_another_folder_of_the_workspace_is_another_answer(server):
    a, b = (served.slides_answer(server.store, 1, root, "creator", [])
            for root in (canon(str(server.cfg.workspace.root)), "/elsewhere"))
    assert a.tag != b.tag and b"/elsewhere" not in b.body()


# ------------------------------------------------------------------ to whom
def test_nobody_gets_it_by_its_tag(server):
    """An owner's request, then a guest's, then one of nobody, on the same review."""
    server.store.put_blob(1, STATE, {"state": "ready", "why": "https://model.internal refused"})
    tag = _ask(server.owner).headers["etag"]
    assert not any(b"model.internal" in _ask(c).content for c in (server.owner, server.bob))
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
    served._slides.clear()
    root = canon(str(server.cfg.workspace.root))

    def answer():
        return served.slides_answer(s, 1, root, "creator", [])
    was = answer()
    assert s.stamps(1) == {} and was == answer() and making.has_read(s, 1)
    _settle(s)
    now = answer()
    assert now.tag != was.tag and list(s.stamps(1)) == ["findings"]
    s.put_blob(1, BLOB, server.read.model_copy(update={"headline": "New"}))
    assert b'"headline":"New"' in answer().body()


def test_what_a_tick_or_a_comment_finds_goes_by_the_stamp(server):
    keys = set(settling.kept_in(server.store, 1))
    assert keys == {b["key"] for b in _ask(server.bob).json()["batches"]}
    server.store.replace_blobs(1, [BLOB], [], {})
    assert settling.kept_in(server.store, 1) == {} and settling.own_marks(server.store, 1) == frozenset()
    server.store.put_blob(1, BLOB, server.read)
    assert set(settling.kept_in(server.store, 1)) == keys


# ------------------------------------------------------------------ the slides, each role its own
MARKER = "MARKER"


def _mark(svc):
    """Everything that only the creator may see holds the marker, in the read, its scenes and the rest of the store."""
    read, scenes = _tainted(svc.read)
    svc.store.replace_blobs(1, [], [], {BLOB: read, SCENES: scenes, STATE: {"state": "ready", "why": MARKER}})
    reading = svc.store.get_blob(1, "reading")
    for k in reading["checks"]:
        k.update(text=MARKER, key=f"{MARKER}|{k['key']}")
    svc.store.put_blob(1, "reading", reading)
    svc.store.put_findings(1, [f.model_copy(update={"title": f"{MARKER} {n}", "id": f"{MARKER}{n}", "verdict": None})
                               for n, f in enumerate(svc.store.list_findings(1))])
    svc.store.set_mark(1, f"{MARKER}|1", "owner", MARKER)
    stamp = svc.store.stamps(1)["read"]
    for key, state in (("fix", "fixing"), ("check", "fine"), ("note", "asked")):
        assert svc.store.mark_point(1, f"{MARKER}-{key}", state, MARKER, MARKER, {f"{MARKER}|1": ""}, stamp)[0]
    svc.store.give_reason(1, MARKER, MARKER, 101, "", MARKER)


def test_nothing_of_the_creators_is_in_a_reviewers_bytes(server):
    _mark(server)
    his, mine = _ask(server.bob), _ask(server.owner)
    assert his.status_code == mine.status_code == 200
    assert MARKER not in his.text and MARKER not in str(his.headers) and MARKER in mine.text
    assert (his.json()["role"], mine.json()["role"]) == ("reviewer", "creator")
    assert mine.json()["batches"][0]["more"]["unjudged"]
    became = {(p["state"], p["said"]) for p in mine.json()["batches"][0]["points"]}
    assert became >= {(state, MARKER) for state in ("fixing", "fine", "asked")}


@pytest.mark.parametrize("first,second", [("owner", "bob"), ("bob", "owner")])
def test_neither_role_gets_what_is_kept_for_the_other(server, first, second):
    _mark(server)
    a, b = _ask(getattr(server, first)), _ask(getattr(server, second))
    assert a.headers["etag"] != b.headers["etag"] and a.content != b.content
    for c, own, other in ((getattr(server, first), a, b), (getattr(server, second), b, a)):
        assert _ask(c, own.headers["etag"]).status_code == 304
        again = _ask(c, other.headers["etag"])
        assert (again.status_code, again.content) == (200, own.content)
        assert again.headers["cache-control"] == "private, no-cache" and "Cookie" in again.headers["vary"]
    nobody = TestClient(server.app).get(URL, headers={"If-None-Match": a.headers["etag"]})
    assert nobody.status_code == 401 and "etag" not in nobody.headers and b"batches" not in nobody.content


def test_a_role_nobody_knows_gets_what_a_reviewer_gets(server):
    root = canon(str(server.cfg.workspace.root))
    odd, his = (served.slides_answer(server.store, 1, root, role, []) for role in ("", "reviewer"))
    assert odd.body() == his.body() and b'"points":null' in his.body()


def test_the_creators_answer_has_every_open_check_and_finding_nobody_judged(server):
    v = _ask(server.owner).json()
    reading = server.store.get_blob(1, "reading")["checks"]
    texts = {k["key"]: k["text"] for k in reading if k["kind"] != "cleared"}
    rows = [r for b in v["batches"] for a in b["more"]["rows"] for r in a["rows"]]
    found = [*(k for b in v["batches"] for p in b["points"] for k in p["checks"]), *(r["check"] for r in rows),
             *(k for b in v["batches"] for u in b["more"]["unknown"] for k in u["checks"])]
    assert sorted(found) == sorted(texts)
    assert {r["text"] for r in rows if r["check"].startswith("result|")} == {t for k, t in texts.items() if k.startswith("result|")}
    mine = [u["finding"] for b in v["batches"] for u in b["more"]["unjudged"]]
    held = held_by(making.shown(server.store.get_blob(1, BLOB)))
    assert mine and sorted(mine) == sorted(u.finding for u in settling.unjudged(server.store, 1, "/w", held))


def _costly(monkeypatch):
    """What takes long in making slides, each time it is done: the files, and the lines of one file in one batch."""
    n = []
    monkeypatch.setattr(served, "files_at", lambda *a: n.append("files") or settling.files_at(*a))
    of_file = drawing._Lines.file
    monkeypatch.setattr(drawing._Lines, "file", lambda *a: n.append("lines") or of_file(*a))
    return n


def test_a_mark_makes_only_the_points_and_the_other_places_again(server, monkeypatch):
    first, n = _ask(server.owner).json(), _costly(monkeypatch)
    server.store.set_mark(1, first["batches"][0]["points"][0]["checks"][0], "owner", "x")
    _settle(server.store)
    now = _ask(server.owner).json()
    assert now != first and n == []
    served._slides.clear()
    assert _ask(server.owner).json() == now and "files" in n                               # as if it were made anew


def test_what_is_kept_is_given_while_another_is_being_made(server):
    root, got = canon(str(server.cfg.workspace.root)), []
    want = served.slides_answer(server.store, 1, root, "reviewer", [])
    asks = threading.Thread(target=lambda: got.append(served.slides_answer(server.store, 1, root, "reviewer", [])), daemon=True)
    with served._lock:
        asks.start()
        asks.join(5)
        assert got == [want]


def test_a_verdict_without_a_check_is_settled_and_says_so(server):
    ch = server.read.chapters[0]
    [c] = [c for c in ch.connections if c.verdict == "side_effect"]
    c.checks, ch.points = [], []
    server.store.put_blob(1, BLOB, server.read)
    was = _ask(server.owner).json()["batches"][0]["more"]
    [e] = was["effects"]
    assert (e["label"], e["text"], was["marked"]) == ("main", c.text, []) and e["key"] in settling.own_marks(server.store, 1)
    server.store.set_mark(1, e["key"], "owner", "")
    assert _ask(server.owner).json()["batches"][0]["more"]["marked"] == [e["key"]]
    assert c.text not in _ask(server.bob).text


def test_a_tick_renews_the_slides_and_makes_nothing_again(server, monkeypatch):
    n = _costly(monkeypatch)
    was = {c: _ask(c) for c in (server.owner, server.bob)}
    lines = n.count("lines")
    key = was[server.bob].json()["batches"][1]["key"]
    assert server.bob.put(f"/api/reviews/1/ticks/batch/{key}").status_code == 200
    server.store.set_tick(1, "dana", "batch", key)
    server.store.set_tick(1, "owner", "batch", key)        # from before: who made the change doesn't review it
    for c, r in was.items():
        now = _ask(c, r.headers["etag"])
        assert now.status_code == 200 and [b["reviewed_by"] for b in now.json()["batches"]] == [[], ["bob", "dana"], [], []]
    assert n.count("files") == 2 and n.count("lines") == lines
    server.store.clear_tick(1, "dana", "batch", key)
    server.bob.delete(f"/api/reviews/1/ticks/batch/{key}")
    assert all(_ask(c, r.headers["etag"]).status_code == 304 for c, r in was.items())
    server.store.set_tick(1, "bob", "file", "x")           # says nothing of a batch
    assert server.store.stamps(1)["ticks"] and all(_ask(c, r.headers["etag"]).status_code == 304 for c, r in was.items())


def test_what_the_creator_does_renews_only_their_answer(server):
    was = {c: _ask(c) for c in (server.owner, server.bob)}
    [check] = [r["check"] for a in was[server.owner].json()["batches"][0]["more"]["rows"] for r in a["rows"]
               if r["check"].startswith("result|")]
    assert server.owner.post(f"/api/reviews/1/checks/{check}/mark").status_code == 200
    now = _ask(server.owner, was[server.owner].headers["etag"])
    assert now.status_code == 200 and now.json()["batches"][0]["more"]["marked"] == [check]
    _settle(server.store)
    now = _ask(server.owner, now.headers["etag"])
    assert "ack" in [u["state"] for b in now.json()["batches"] for u in b["more"]["unjudged"]]
    point = now.json()["batches"][0]["points"][0]["key"]
    assert server.owner.put(f"/api/reviews/1/points/{point}", json={"state": "fixing"}).status_code == 200
    now = _ask(server.owner, now.headers["etag"])
    assert now.status_code == 200 and now.json()["batches"][0]["points"][0]["state"] == "fixing"
    assert _ask(server.bob, was[server.bob].headers["etag"]).status_code == 304


@pytest.mark.parametrize("what", ["another read", "the boards", "the changed files"])
def test_the_slides_are_never_stale(server, what):
    was = {c: _ask(c) for c in (server.owner, server.bob)}
    CHANGES[what](server)
    for c, r in was.items():
        assert _ask(c, r.headers["etag"]).status_code == 200, what


def test_the_files_of_the_slides_are_those_they_name(server):
    whole = _fresh(server, "reviewer")["files"]
    his = _ask(server.bob).json()
    assert his["files"] == whole and his["files"]["app/main.c"]["depot"]
    assert set(his["files"]) >= {f["path"] for b in his["batches"] for f in (*b["files"], *b["reached"])}


def test_everybody_is_told_that_a_new_one_is_being_made(server, monkeypatch):
    assert _ask(server.bob).json()["notes"] == []
    server.store.put_blob(1, STATE, {"state": "making", "scenes": "making", "why": MARKER})
    assert _ask(server.bob).json()["notes"] == ["A new explanation is being written. Until it is ready, this is the one before."]
    server.store.put_blob(1, STATE, {"state": "ready", "scenes": "making"})
    assert _ask(server.bob).json()["notes"] == ["The animations are still being made."]
    server.store.put_blob(1, STATE, {"state": "ready", "why": MARKER})
    assert _ask(server.bob).json()["notes"] == ["A later try to explain this review failed. This is the one before."]
    monkeypatch.setattr(making, "read_follows", lambda *a: False)
    assert _ask(server.bob).json()["notes"] == ["No model writes explanations here now. This is the last one."]
    server.store.replace_blobs(1, [BLOB, SCENES], [], {})
    assert _ask(server.bob).status_code == 404


def test_a_tick_and_a_comment_find_a_slide_by_its_key(server):
    _scene(server)
    b = _ask(server.bob).json()["batches"][0]
    assert settling.kept_in(server.store, 1)[b["key"]]["now", 0] == b["scene"]["scene"]["now"]["steps"][0]["text"]
    assert server.bob.get("/api/reviews/1/ticks").json()["batches"] == []
    assert server.bob.put("/api/reviews/1/ticks/batch/slide-0000").status_code == 404

    def say(kind, anchor):
        return server.bob.post("/api/reviews/1/comments", json={"body": "Hm", "anchor_kind": kind, "anchor": anchor})
    assert say("batch", {"key": b["key"], "title": b["title"], "text": b["issue"]["title"]}).status_code == 200
    on = {"key": b["key"], "act": "now", "step": 0, "text": b["scene"]["scene"]["now"]["steps"][0]["text"]}
    assert say("scene", on).status_code == say("scene", {**on, "text": "Another"}).status_code == 200
    assert say("batch", {"key": "slide-0", "title": "t", "text": ""}).status_code == 422
    assert [c.get("gone") for c in server.bob.get("/api/reviews/1/comments").json()] == [None, False, True]


def test_a_few_reviews_have_their_slides_kept(server, made):
    store = server.store
    for n in range(served.MOST + 2):
        rid = store.create_review("more", "owner", [101]) if n else 1
        store.put_blob(rid, BLOB, server.read)
        assert all(served.slides_answer(store, rid, "/w", role, []) for role in ("creator", "reviewer"))
    assert len(served._slides) == 2 * served.MOST and len(made) == 2 * (served.MOST + 2)
    served.slides_answer(store, rid, "/w", "creator", [])
    assert len(made) == 2 * (served.MOST + 2)              # that is still there; the first is made again
    served.slides_answer(store, 1, "/w", "creator", [])
    assert len(made) == 2 * (served.MOST + 2) + 1


def test_everyones_ticks_by_what_they_are_on(tmp_path):
    s = Store(tmp_path / "t.db")
    rid = s.create_review("t", "owner", [1])
    for user, kind, key in (("bob", "batch", "a"), ("ann", "batch", "a"), ("ann", "batch", "b"), ("ann", "file", "a")):
        s.set_tick(rid, user, kind, key)
    assert {k: [*who] for k, who in s.reviewed(rid).items()} == {"a": ["ann", "bob"], "b": ["ann"]} and s.reviewed(rid + 1) == {}
