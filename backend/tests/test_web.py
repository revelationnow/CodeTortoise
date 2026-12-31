import json

import pytest
from fastapi.testclient import TestClient
from helpers import make_app, make_services, shown_to_all

from codetortoise import boardstore
from codetortoise.pipeline import JobRunner, run_mode, run_review
from codetortoise.web.app import make_authenticator
from codetortoise.workspaces import Registry


class InlineRunner(JobRunner):
    """Runs jobs synchronously so tests are deterministic."""

    def submit_review(self, rid, fresh=False):
        run_review(rid, self.svc, fresh=fresh)

    def submit_design(self, rid):
        from codetortoise.pipeline import run_design
        run_design(rid, self.svc)
        return True

    def submit_index(self):
        self.svc.build_index()

    def _dispatch_ai(self, job, fn):
        self._run_ai(job, fn)


class ModeRunner(InlineRunner):
    """Runs each review in its workspace's mode, as the real queue does."""

    def submit_review(self, rid, fresh=False):
        run_review(rid, self.svc, fresh=fresh, mode=run_mode(self.svc))

    submit_design = JobRunner.submit_design


class FakeSwarm:
    def __init__(self):
        self.posts = []

    def get_review_for_change(self, cl):
        return {"id": 42, "state": "needsReview", "url": "https://swarm/reviews/42", "votes": {}}

    def create_review(self, cl, desc):
        return {"id": 77, "state": "needsReview", "url": "https://swarm/reviews/77", "votes": {}}

    def post_comment(self, review_id, body):
        self.posts.append((review_id, body))
        return "c1"


@pytest.fixture
def env(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    swarm = FakeSwarm()
    svc.swarm_override = lambda: swarm
    app = make_app(svc, InlineRunner(svc))
    return svc, app, swarm


@pytest.fixture
def changes_env(env):
    """A server without AI, whose reviews read their changes only."""
    svc, _, swarm = env
    svc.cfg.analysis.without_ai = "changes"
    return svc, make_app(svc, ModeRunner(svc)), swarm


def login(app, user):
    c = TestClient(app)
    assert c.post("/api/login", json={"user": user, "password": "x"}).status_code == 200
    return c


def test_auth_required_and_me(env):
    _, app, _ = env
    assert TestClient(app).get("/api/reviews").status_code == 401
    c = login(app, "owner")
    assert c.get("/api/me").json() == {"logins": [{"server": "local", "user": "owner"}], "owner_of": [1]}
    c.post("/api/logout")
    assert c.get("/api/me").status_code == 401


def test_owner_creates_review_others_view_and_comment(env):
    svc, app, _ = env
    owner, bob = login(app, "owner"), login(app, "bob")
    assert bob.post("/api/reviews", json={"cls": [101]}).status_code == 403
    r = owner.post("/api/reviews", json={"cls": [102, 101]})
    assert r.status_code == 200 and r.json()["title"] == "CLs 101, 102"
    rid = r.json()["id"]
    shown_to_all(svc)
    detail = bob.get(f"/api/reviews/{rid}").json()
    assert detail["review"]["status"] == "degraded" and len(detail["stages"]) == 17
    assert detail["review"]["risk"] == "high"
    # the raw storyboard and impact graph are not served: the board replaced them (spec §14.4)
    assert bob.get(f"/api/reviews/{rid}/storyboard").status_code == 404
    assert bob.get(f"/api/reviews/{rid}/impact").status_code == 404
    found = bob.get(f"/api/reviews/{rid}/findings").json()
    assert len(found) == 6
    fan = next(f for f in found if f["kind"] == "header_fanout")                # paths in the text are workspace-relative
    assert fan["summary"].startswith("Changes in include/") and "{'" not in str([e["text"] for e in fan["evidence"]])
    assert [f["depot"] for f in bob.get(f"/api/reviews/{rid}/files").json()][0] == "//fixture/driver/uart.c"
    ev = bob.get(f"/api/reviews/{rid}/events")
    assert ev.status_code == 200 and ev.text.startswith("data: ")

    c = bob.post(f"/api/reviews/{rid}/comments",
                 json={"body": "why -2?", "anchor_kind": "line", "anchor": {"depot": "//fixture/driver/uart.c", "line": 18}})
    cid = c.json()["id"]
    assert c.json()["author"] == "bob"
    reply = owner.post(f"/api/reviews/{rid}/comments",
                       json={"body": "overflow", "anchor_kind": "line", "anchor": {}, "parent_id": cid})
    assert reply.json()["parent_id"] == cid
    assert owner.patch(f"/api/comments/{cid}", json={"body": "hijack"}).status_code == 403
    assert owner.patch(f"/api/comments/{cid}", json={"resolved": True}).json()["resolved"] is True
    assert bob.delete(f"/api/comments/{reply.json()['id']}").status_code == 403
    assert owner.delete(f"/api/comments/{cid}?answers={reply.json()['id']}").status_code == 200
    assert bob.get(f"/api/reviews/{rid}/comments").json() == []


def test_a_comment_is_not_deleted_with_an_answer_that_whoever_deletes_it_has_not_seen(env):
    svc, app, _ = env
    owner, bob = login(app, "owner"), login(app, "bob")
    rid = owner.post("/api/reviews", json={"cls": [101]}).json()["id"]
    url = f"/api/reviews/{rid}/comments"

    def say(who, body, to=None):
        return who.post(url, json={"body": body, "anchor_kind": "review", "anchor": {}, "parent_id": to}).json()["id"]
    root = say(bob, "Ship it?")
    seen, late = say(owner, "Yes.", root), say(owner, "No, wait.", root)
    for named in ("", f"?answers={seen}"):
        r = bob.delete(f"/api/comments/{root}{named}")
        assert (r.status_code, r.json()["detail"]) == (409, "An answer has come that you had not seen.")
    assert [c["id"] for c in bob.get(url).json()] == [root, seen, late]          # nothing went
    assert bob.delete(f"/api/comments/{root}?answers=x").status_code == 422
    assert owner.delete(f"/api/comments/{seen}").status_code == 200               # an answer has none of its own
    assert bob.delete(f"/api/comments/{root}?answers={seen},{late}").status_code == 200     # one that is gone may be named
    assert bob.get(url).json() == []


def test_a_run_that_ends_while_the_stream_reads_it_still_sends_its_end(env, monkeypatch):
    """The progress stream ends on the review it sent: a run that ends just after the stream read it still reaches the
    page as ended, so the page never waits on an end that was never sent."""
    svc, app, _ = env
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [101]}).json()["id"]
    svc.store.set_review_status(rid, "running")
    stages = svc.store.list_stages

    def run_ends(r):                                      # the run ends between the stream's read and its check
        svc.store.set_review_status(rid, "degraded")
        return stages(r)

    monkeypatch.setattr(svc.store, "list_stages", run_ends)
    text = owner.get(f"/api/reviews/{rid}/events").text
    sent = [json.loads(line.removeprefix("data: ")) for line in text.splitlines() if line.startswith("data: ")]
    assert [p["review"]["status"] for p in sent] == ["running", "degraded"]


def test_finding_state_owner_only(env):
    _, app, _ = env
    owner, bob = login(app, "owner"), login(app, "bob")
    rid = owner.post("/api/reviews", json={"cls": [101]}).json()["id"]
    assert bob.patch(f"/api/reviews/{rid}/findings/F1", json={"state": "ack"}).status_code == 403
    assert owner.patch(f"/api/reviews/{rid}/findings/F1", json={"state": "ack"}).status_code == 200
    assert owner.get(f"/api/reviews/{rid}/findings").json()[0]["state"] == "ack"
    assert owner.patch(f"/api/reviews/{rid}/findings/F99", json={"state": "ack"}).status_code == 404


def test_swarm_actions(env):
    svc, app, swarm = env
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [101]}).json()["id"]
    cls = owner.get(f"/api/reviews/{rid}").json()["cls"]
    assert cls[0]["swarm"]["id"] == 42  # swarm_read stage used the (fake) client
    assert owner.post(f"/api/reviews/{rid}/cls/101/swarm/create").status_code == 409  # submitted CL
    owner.post(f"/api/reviews/{rid}/comments", json={"body": "As @alice wrote [here](http://e).", "anchor_kind": "review",
                                                     "anchor": {}})
    assert ": As @ alice wrote [here] (http://e).\n" in owner.get(f"/api/reviews/{rid}/cls/101/swarm/summary").json()["text"]
    shown = {"text": owner.get(f"/api/reviews/{rid}/cls/101/swarm/summary").json()["text"], "swarm": 42}
    r = owner.post(f"/api/reviews/{rid}/cls/101/swarm/post", json=shown)
    assert r.status_code == 200 and swarm.posts[0][0] == 42
    assert "http://tortoise.local:8765/r/" + str(rid) in swarm.posts[0][1]
    assert owner.post(f"/api/reviews/{rid}/cls/101/swarm/post", json=shown).status_code == 409
    assert owner.post(f"/api/reviews/{rid}/cls/101/swarm/post", json={**shown, "confirm_repeat": True}).status_code == 200
    assert owner.post(f"/api/reviews/{rid}/cls/555/swarm/refresh").status_code == 404


def test_health(env):
    svc, app, _ = env
    owner = login(app, "owner")
    svc.cfg.workspace.p4_sources = {"p4port": "P4CONFIG file /w/.p4config"}   # as load_config records it
    wid = owner.get("/api/me").json()["owner_of"][0]
    h = owner.get(f"/api/workspaces/{wid}/health").json()
    assert h["ready"] is True and h["index_building"] is False
    assert h["p4_sources"] == {"p4port": "P4CONFIG file /w/.p4config"}
    assert {c["name"] for c in h["checks"]} >= {"workspace root", "compile_commands", "libclang"}
    assert login(app, "bob").get(f"/api/workspaces/{wid}/health").status_code == 403


def test_review_creation_blocked_when_not_ready(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    svc.cdb.entries.clear()  # hard check fails: empty compile DB
    app = make_app(svc, InlineRunner(svc))
    owner = login(app, "owner")
    assert owner.post("/api/reviews", json={"cls": [101]}).status_code == 409


def test_spa_fallback_and_api_404(env):
    _, app, _ = env
    c = TestClient(app)
    assert c.get("/r/1").status_code == 200
    assert c.get("/api/nope").status_code in (401, 404)


def test_p4_authenticator_rejects_without_runner(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    svc.cfg.auth.mode = "p4"
    auth = make_authenticator(Registry.single(svc, InlineRunner(svc)))
    assert auth("local", "bob", "pw") is None                  # a git workspace's server: nothing checks the password


def test_owner_login_requests_host_unlocked_ticket_for_swarm(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    svc.cfg.auth.mode = "p4"
    calls = []

    class P4:
        def login_check(self, user, password, all_hosts=False):
            calls.append((user, all_hosts))
            return "TICKET"

    auth = make_authenticator(Registry.single(svc, InlineRunner(svc)), runner_for=lambda server: P4())
    assert auth("local", "owner", "pw") == "TICKET" and auth("local", "bob", "pw") == "TICKET"
    assert calls == [("owner", True), ("bob", False)]


def test_expired_p4_password_is_explained_but_other_failures_stay_generic(fx, tmp_path):
    from codetortoise.vcs.p4runner import P4Error
    svc = make_services(fx, tmp_path)
    svc.cfg.auth.mode = "p4"

    class P4:
        def login_check(self, user, password, all_hosts=False):
            if user == "bob":
                raise P4Error("p4 login failed: Your password has expired, please change your password.")
            raise P4Error("p4 login failed: User carol doesn't exist.")

    app = make_app(svc, InlineRunner(svc), runner_for=lambda server: P4())
    c = TestClient(app)
    r = c.post("/api/login", json={"user": "bob", "password": "x"})
    assert r.status_code == 401 and "expired" in r.json()["detail"] and "p4 passwd" in r.json()["detail"]
    r = c.post("/api/login", json={"user": "carol", "password": "x"})
    assert r.status_code == 401 and r.json()["detail"] == "invalid credentials"


def _review(app):
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [101, 102]}).json()["id"]
    return owner, rid


def test_board_endpoint_serves_the_board(env):
    svc, app, _ = env
    owner, rid = _review(app)
    assert owner.get("/api/reviews/999/board").status_code == 404
    board = owner.get(f"/api/reviews/{rid}/board").json()
    assert [f["id"] for f in board["flows"]] == ["FL1", "FL2", "FL3"]
    svc.store.put_blob(rid, "board", None)
    r = owner.get(f"/api/reviews/{rid}/board")
    assert r.status_code == 404 and "not built" in r.json()["detail"]


def test_the_layer_rename_route_is_gone_and_stored_names_no_longer_apply(env):
    svc, app, _ = env
    owner, rid = _review(app)
    assert owner.put("/api/layers/2", json={"name": "Drivers"}).status_code in (404, 405)
    levels = [l["level"] for l in owner.get(f"/api/reviews/{rid}/board").json()["layers"]]
    svc.store.kv_put("layer_overrides", {str(level): "Drivers" for level in levels})    # what the route once stored
    assert "Drivers" not in {l["name"] for l in owner.get(f"/api/reviews/{rid}/board").json()["layers"]}
    assert "Drivers" not in {l.name for l in svc.layers.get().layers}


def test_source_endpoint_serves_changed_and_unchanged_files(env):
    svc, app, _ = env
    owner, rid = _review(app)
    bob = login(app, "bob")
    new = bob.get(f"/api/reviews/{rid}/source", params={"path": "//fixture/driver/uart.c", "side": "after"}).json()
    old = bob.get(f"/api/reviews/{rid}/source", params={"path": "//fixture/driver/uart.c", "side": "before"}).json()
    assert new["changed"] and "err" in new["text"] and new["text"] != old["text"]
    ctx = bob.get(f"/api/reviews/{rid}/source", params={"path": "//fixture/service/logger.c"}).json()
    assert not ctx["changed"] and ctx["rev"] == "workspace" and "logger_flush" in ctx["text"]
    assert svc.store.get_blob(rid, "tracked://fixture/service/logger.c")["text"] == ctx["text"]


def test_source_of_a_changed_file_reads_its_record_not_the_change_set(env, monkeypatch):
    svc, app, _ = env
    owner, rid = _review(app)
    real, keys = svc.store.get_blob, []
    monkeypatch.setattr(svc.store, "get_blob", lambda r, k: keys.append(k) or real(r, k))
    new = owner.get(f"/api/reviews/{rid}/source", params={"path": "//fixture/driver/uart.c", "side": "after"}).json()
    assert new["changed"] and "err" in new["text"] and "changeset" not in keys


def test_files_list_the_changed_files_without_their_text(env):
    svc, app, _ = env
    owner, rid = _review(app)
    files = owner.get(f"/api/reviews/{rid}/files").json()
    uart = next(f for f in files if f["depot"] == "//fixture/driver/uart.c")
    assert set(uart) == {"depot", "local", "action", "base_rev", "cls", "per_cl"} and set(uart["cls"]) <= {101, 102} and uart["cls"]
    assert all(set(f) == set(uart) for f in files)


def test_a_changed_files_text_comes_from_its_own_record(env, monkeypatch):
    svc, app, _ = env
    owner, rid = _review(app)
    assert TestClient(app).get(f"/api/reviews/{rid}/file", params={"path": "//fixture/driver/uart.c"}).status_code == 401
    real, keys = svc.store.get_blob, []
    monkeypatch.setattr(svc.store, "get_blob", lambda r, k: keys.append(k) or real(r, k))
    f = owner.get(f"/api/reviews/{rid}/file", params={"path": "//fixture/driver/uart.c"}).json()
    assert "err" in f["after"] and f["after"] != f["before"] and f["per_cl"] and f["action"]
    assert "changeset" not in keys
    r = owner.get(f"/api/reviews/{rid}/file", params={"path": "//fixture/service/logger.c"})     # not in CLs 101+102
    assert r.status_code == 404 and r.json()["detail"] == "//fixture/service/logger.c is not a changed file of this review"


def test_a_changed_files_text_can_come_with_every_function_in_it(env):
    _, app, _ = env
    owner, rid = _review(app)
    get = lambda **more: owner.get(f"/api/reviews/{rid}/file", params={"path": "//fixture/driver/uart.c", **more}).json()  # noqa: E731
    assert "functions" not in get()
    f = get(functions=True)
    for side, text in (("before", f["before"]), ("after", f["after"])):
        lines, mine = text.split("\n"), [x for x in f["functions"] if x["side"] == side]
        assert [x["name"] for x in mine] == ["uart_init", "uart_send", "uart_errors"][:len(mine)] and len(mine) >= 2
        assert all(x["name"] in lines[x["first"] - 1] and lines[x["last"] - 1] == "}" for x in mine)


def test_a_review_stored_before_the_file_records_gets_them_on_first_use(env):
    from codetortoise import filestore
    svc, app, _ = env
    owner, rid = _review(app)
    want = owner.get(f"/api/reviews/{rid}/files").json()
    svc.store.replace_blobs(rid, [filestore.LISTING], [filestore.FILE], {})       # as an older version stored the review
    assert owner.get(f"/api/reviews/{rid}/files").json() == want
    assert svc.store.blob_keys(rid, filestore.FILE) == sorted(filestore.FILE + f["depot"] for f in want)
    svc.store.replace_blobs(rid, [filestore.LISTING], [filestore.FILE], {})
    assert "err" in owner.get(f"/api/reviews/{rid}/file", params={"path": "//fixture/driver/uart.c"}).json()["after"]
    assert owner.get(f"/api/reviews/{rid}/files").json() == want


@pytest.mark.parametrize("path,status", [("//fixture/../../etc/passwd", 403), ("//other/x.c", 403),
                                         ("//fixture/nope.c", 403), ("../../etc/passwd", 403), ("/etc/passwd", 403),
                                         ("service/nope.c", 403), ("service/../../x.c", 403), ("", 403), ("service", 403)])
def test_source_endpoint_refuses_paths_outside_the_workspace(env, path, status):
    _, app, _ = env
    owner, rid = _review(app)
    assert owner.get(f"/api/reviews/{rid}/source", params={"path": path}).status_code == status


def test_nobody_gets_a_file_of_the_workspace_that_is_not_under_version_control(env, request):
    """Nor one that an older version gave out and kept with the review."""
    svc, app, _ = env
    owner, rid = _review(app)
    notes = svc.source.repo / "notes.txt"                   # the workspace is that of all tests
    request.addfinalizer(notes.unlink)
    notes.write_text("mine alone")
    for path in (".git/config", "//fixture/.git/config", "notes.txt", "//fixture/notes.txt"):
        old = {"path": path, "depot": path, "rev": "workspace", "text": "kept", "changed": False}
        svc.store.put_blob(rid, f"source:{path}", old)
        for who in (owner, login(app, "bob")):
            r = who.get(f"/api/reviews/{rid}/source", params={"path": path})
            assert r.status_code == 403 and "kept" not in r.text, path


def test_a_file_is_had_by_its_path_in_the_workspace_too(env):
    """By which the explanation, its callers and its call paths name it."""
    _, app, _ = env
    owner, rid = _review(app)

    def text(path, **more):
        r = owner.get(f"/api/reviews/{rid}/source", params={"path": path, **more})
        assert r.status_code == 200, r.text
        return {k: v for k, v in r.json().items() if k != "path"}
    assert text("service/logger.c") == text("//fixture/service/logger.c")            # left alone by the change
    for side in ("before", "after"):
        assert text("driver/uart.c", side=side) == text("//fixture/driver/uart.c", side=side)


@pytest.mark.parametrize("exc,status", [("SourceBinary", 415), ("SourceTooLarge", 413)])
def test_source_endpoint_maps_unreadable_files(env, monkeypatch, exc, status):
    from codetortoise.vcs import source
    svc, app, _ = env
    owner, rid = _review(app)

    def refuse(depot):
        raise getattr(source, exc)(depot)
    monkeypatch.setattr(svc.source, "read", refuse)
    r = owner.get(f"/api/reviews/{rid}/source", params={"path": "//fixture/service/logger.c"})
    assert r.status_code == status


def test_board_stored_by_an_older_version_gets_current_defaults(env):
    svc, app, _ = env
    owner, rid = _review(app)
    old = svc.store.get_blob(rid, "board")
    del old["about"]["drift"]
    for i in old["impacts"]:
        del i["cause"], i["landing"]
    for f in old["flows"]:
        del f["title"]
    svc.store.put_blob(rid, "board", old)
    b = owner.get(f"/api/reviews/{rid}/board").json()
    assert b["about"]["drift"] == []
    assert all(i["landing"] is False and i["cause"] is None for i in b["impacts"])
    assert len(b["flows"]) == 3
    assert [f["title"] for f in b["flows"]] == ["-2 ignored", "signature changed", "affects uart_errors"]


def test_board_stored_before_file_tags_gets_them_on_load(env):
    svc, app, _ = env
    owner, rid = _review(app)
    old = svc.store.get_blob(rid, "board")
    for item in [*old["nodes"], *old["edges"], *old["impacts"], *old["layers"], *old["about"]["why"],
                 *(f for d in old["about"]["tree"] for f in d["files"])]:
        item.pop("files")
    for f in old["flows"]:
        f.pop("files"), f.pop("what_files")
    for c in old["about"]["cls"]:
        c["files"] = c.pop("file_count")
    old["about"].pop("intent_files")
    svc.store.put_blob(rid, "board", old)
    b = owner.get(f"/api/reviews/{rid}/board").json()
    assert all(n["files"] for n in b["nodes"]) and all(f["files"] == f["what_files"] for f in b["flows"])
    assert [c["file_count"] for c in b["about"]["cls"]] == [1, 3] and all(c["files"] for c in b["about"]["cls"])


def test_session_cookie_is_secure_only_when_https_is_configured(fx, tmp_path):
    from pathlib import Path
    svc = make_services(fx, tmp_path)
    plain = TestClient(make_app(svc, InlineRunner(svc)))
    r = plain.post("/api/login", json={"user": "anoop", "password": "x"})
    assert "secure" not in r.headers["set-cookie"].lower()
    svc.cfg.server.tls_cert, svc.cfg.server.tls_key = Path("/c.pem"), Path("/c.key")
    tls = TestClient(make_app(svc, InlineRunner(svc)))
    r = tls.post("/api/login", json={"user": "anoop", "password": "x"})
    assert "secure" in r.headers["set-cookie"].lower()


def test_story_endpoints_serve_the_list_and_each_story(env):
    svc, app, _ = env
    owner, rid = _review(app)
    assert TestClient(app).get(f"/api/reviews/{rid}/stories").status_code == 401
    assert TestClient(app).get(f"/api/reviews/{rid}/stories/S1").status_code == 401
    ss = owner.get(f"/api/reviews/{rid}/stories").json()
    assert ss["summary"] == "2 behaviour stories." and [s["id"] for s in ss["stories"]] == ["S1", "S2"]
    s1 = owner.get(f"/api/reviews/{rid}/stories/S1").json()
    assert s1["story"]["title"].startswith("`uart_send` can now return -2")
    assert len(s1["graph"]["nodes"]) <= 12 and s1["board"]["flows"]
    assert all(n["path"] is None or n["path"].startswith("//") for n in s1["graph"]["nodes"])
    send = next(n["id"] for n in s1["graph"]["nodes"] if n["label"] == "uart_send")
    asked = owner.get(f"/api/reviews/{rid}/stories/S1", params={"expand": f"{send}:callers"}).json()
    assert asked["graph"] == s1["graph"]                                   # graphs no longer grow by `expand`
    r = owner.get(f"/api/reviews/{rid}/stories/S9")
    assert r.status_code == 404 and r.json()["detail"] == "That story no longer exists after the re-run."
    svc.store.replace_blobs(rid, ["stories"], [boardstore.STORY], {})     # a review run before stories
    for url in (f"/api/reviews/{rid}/stories", f"/api/reviews/{rid}/stories/S1"):
        r = owner.get(url)
        assert r.status_code == 404 and r.json()["detail"] == "this review has no stories: re-run it"


def test_locate_names_the_story_of_a_node_flow_or_finding(env):
    svc, app, _ = env
    owner, rid = _review(app)
    ss = owner.get(f"/api/reviews/{rid}/stories").json()
    s1 = owner.get(f"/api/reviews/{rid}/stories/S1").json()
    send = next(n["id"] for n in s1["board"]["nodes"] if n["label"] == "uart_send")
    assert owner.get(f"/api/reviews/{rid}/locate", params={"node": send}).json() == {"cluster": None, "story": "S1"}
    fl = ss["stories"][1]["flows"][0]
    assert owner.get(f"/api/reviews/{rid}/locate", params={"flow": fl}).json() == {"cluster": None, "story": "S2"}
    fid = ss["stories"][0]["findings"][0]
    assert owner.get(f"/api/reviews/{rid}/locate", params={"finding": fid}).json()["story"] == "S1"
    assert owner.get(f"/api/reviews/{rid}/locate", params={"node": "N999"}).json() == {"cluster": None, "story": None}


def test_names_give_the_ui_a_name_for_every_node_it_can_show(env):
    svc, app, _ = env
    owner, rid = _review(app)
    assert TestClient(app).get(f"/api/reviews/{rid}/names").status_code == 401
    names = owner.get(f"/api/reviews/{rid}/names").json()
    s1 = owner.get(f"/api/reviews/{rid}/stories/S1").json()
    send = next(n["id"] for n in s1["board"]["nodes"] if n["label"] == "uart_send")
    assert names[send] == {"label": "uart_send", "kind": "function", "path": "//fixture/driver/uart.c",
                           "line": names[send]["line"], "story": "S1"}
    findings = owner.get(f"/api/reviews/{rid}/findings").json()
    assert {n for f in findings for n in f["nodes"]} <= set(names)
    assert all(n.startswith("N") for n in names) and len(names) < 200        # what the UI shows, not the whole graph


def test_names_read_each_board_and_story_once(env, monkeypatch):
    from collections import Counter
    svc, app, _ = env
    owner, rid = _review(app)
    assert len(owner.get(f"/api/reviews/{rid}/stories").json()["stories"]) > 1       # several stories, one board
    real, reads = svc.store.get_blob, Counter()
    monkeypatch.setattr(svc.store, "get_blob", lambda r, k: reads.update([k]) or real(r, k))
    assert owner.get(f"/api/reviews/{rid}/names").json()
    assert reads["board"] == 1 and max(reads.values()) == 1, reads


def test_names_build_the_nodes_they_name_not_the_whole_graph(env, monkeypatch):
    from codetortoise.impact import ImpactModel
    svc, app, _ = env
    owner, rid = _review(app)
    want = owner.get(f"/api/reviews/{rid}/names").json()

    def whole(*_):
        raise AssertionError("the whole impact graph was built")
    monkeypatch.setattr(ImpactModel, "model_validate", whole)
    assert owner.get(f"/api/reviews/{rid}/names").json() == want


def test_neighbours_list_a_nodes_callers_and_callees(env):
    svc, app, _ = env
    owner, rid = _review(app)
    names = owner.get(f"/api/reviews/{rid}/names").json()
    send = next(k for k, v in names.items() if v["label"] == "uart_send")
    assert TestClient(app).get(f"/api/reviews/{rid}/nodes/{send}/neighbours").status_code == 401
    nb = owner.get(f"/api/reviews/{rid}/nodes/{send}/neighbours").json()
    assert nb["node"]["label"] == "uart_send" and nb["node"]["changed"] is True
    assert "logger_flush" in [i["label"] for i in nb["callers"]["items"]]
    assert nb["callers"]["total"] >= len(nb["callers"]["items"])
    one = owner.get(f"/api/reviews/{rid}/nodes/{send}/neighbours", params={"limit": 1}).json()
    assert len(one["callers"]["items"]) == 1
    own = owner.get(f"/api/reviews/{rid}/nodes/{send}/neighbours", params={"limit": 1, "callers": 50}).json()
    assert len(own["callers"]["items"]) == min(50, own["callers"]["total"]) and len(own["callees"]["items"]) <= 1
    r = owner.get(f"/api/reviews/{rid}/nodes/N99999/neighbours")
    assert r.status_code == 404 and r.json()["detail"] == "no node N99999 in this review"


def test_the_owner_reruns_stories_fresh_and_the_ai_view_shows_tier_1(env):
    from test_pipeline import _one_story_per_cl, _strong
    svc, app, _ = env
    llm = _strong(svc, _one_story_per_cl)
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [101, 102]}).json()["id"]
    calls = len(llm.prompts)
    assert owner.post(f"/api/reviews/{rid}/rerun").json() == {"queued": True}
    assert len(llm.prompts) == calls                                   # the brief was reused
    assert owner.post(f"/api/reviews/{rid}/rerun?fresh=true").json() == {"queued": True}
    assert len(llm.prompts) == 2 * calls                               # fresh: the strong model was asked again
    ai = owner.get(f"/api/reviews/{rid}/ai").json()
    assert ai["strong"] == "big" and ai["tier1"]["budget"] == 40
    assert login(app, "bob").post(f"/api/reviews/{rid}/rerun?fresh=true").status_code == 403


def test_the_reading_endpoint_serves_threads_checks_and_marks_and_the_story_its_tiles(env):
    svc, app, _ = env
    owner, rid = _review(app)
    assert TestClient(app).get(f"/api/reviews/{rid}/reading").status_code == 401
    r = owner.get(f"/api/reviews/{rid}/reading").json()
    assert [t["stories"] for t in r["threads"]] == [["S2", "S1"]] and r["marks"] == {}
    assert r["headline"] == {"text": "Medium risk", "tone": "confirm", "rules_only": True}
    assert [w["id"] for w in r["design"]["walks"]] == ["W1", "W2", "W3"] and r["design"]["gates"][0]["test"] == "len > 64"
    s1 = owner.get(f"/api/reviews/{rid}/stories/S1").json()
    assert s1["reading"]["thread"] == "T1" and s1["reading"]["position"] == 2
    assert {k["kind"] for k in s1["reading"]["checks"]} >= {"result", "reader"}


def test_a_reading_stored_with_the_old_intro_is_served_with_the_new_one_and_the_strong_models_stays(env):
    svc, app, _ = env
    owner, rid = _review(app)
    old = svc.store.get_blob(rid, "reading")
    t = old["threads"][0]
    assert t["intro_source"] == "template"
    t["intro"] = ("2 stories in `driver/` and `hal/` across CL 101 and CL 102. 5 checks open: Confirm, Caller not updated, "
                  "Result handled the old way and 1 more. Starts with “a story”.")
    svc.store.put_blob(rid, "reading", old)
    intro = owner.get(f"/api/reviews/{rid}/reading").json()["threads"][0]["intro"]
    assert intro == ("2 stories in `driver/` and `hal/` across CL 101 and CL 102. Checks open: Caller not updated, "
                     "Result handled the old way, Unchanged reader. Starts with “`hal_write`'s signature changed; `uart_init` "
                     "calls it”.")
    t["intro"], t["intro_source"] = "Mine. 5 checks open.", "llm"
    svc.store.put_blob(rid, "reading", old)
    assert owner.get(f"/api/reviews/{rid}/reading").json()["threads"][0]["intro"] == "Mine. 5 checks open."


def test_a_reading_stored_with_the_old_lead_is_served_without_the_thread_count_and_the_strong_models_stays(env):
    svc, app, _ = env
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [101, 102, 103, 104]}).json()["id"]
    lead = "A and B: both run inside `main`; B and C: nothing besides arriving in CL 104."
    assert owner.get(f"/api/reviews/{rid}/reading").json()["whole"] == lead
    old = svc.store.get_blob(rid, "reading")
    old["whole"] = "3 threads: " + lead                                           # stored when the lead repeated the heading
    svc.store.put_blob(rid, "reading", old)
    assert owner.get(f"/api/reviews/{rid}/reading").json()["whole"] == lead
    old["whole"], old["whole_source"] = "The change reworks the UART driver.", "llm"
    svc.store.put_blob(rid, "reading", old)
    assert owner.get(f"/api/reviews/{rid}/reading").json()["whole"] == "The change reworks the UART driver."


def test_the_lead_of_a_review_of_one_thread_is_empty_however_it_was_stored(env):
    svc, app, _ = env
    owner, rid = _review(app)
    r = owner.get(f"/api/reviews/{rid}/reading").json()
    assert len(r["threads"]) == 1 and r["whole"] == "" and r["whole_source"] == "template"
    old = svc.store.get_blob(rid, "reading")
    old["whole"] = "One thread: `hal_write` in hal."
    svc.store.put_blob(rid, "reading", old)
    assert owner.get(f"/api/reviews/{rid}/reading").json()["whole"] == ""


def test_any_viewer_marks_a_check_and_a_rerun_keeps_drops_or_reopens_it(env):
    from urllib.parse import quote
    svc, app, _ = env
    owner, rid = _review(app)
    bob = login(app, "bob")
    shown_to_all(svc)
    checks = owner.get(f"/api/reviews/{rid}/reading").json()["checks"]
    caller = next(k for k in checks if k["kind"] == "caller")
    reader = next(k for k in checks if k["kind"] == "reader")
    for k in (caller, reader):
        m = bob.post(f"/api/reviews/{rid}/checks/{quote(k['key'], safe='')}/mark").json()
        assert m["user"] == "bob" and m["source_line"] == k["source_line"]
    assert bob.post(f"/api/reviews/{rid}/checks/nope/mark").status_code == 404
    r = owner.get(f"/api/reviews/{rid}/reading").json()
    assert r["marks"][caller["key"]]["user"] == "bob" and not r["marks"][caller["key"]]["changed"]
    t1 = r["threads"][0]
    assert t1["open_checks"] == len(checks) - 2
    assert " Checks open: Result handled the old way. Starts with " in t1["intro"]       # not the marked kinds, nor Confirm
    assert r["route"][0]["reason"].startswith(f"{len(checks) - 2} ")
    svc.store.set_mark(rid, reader["key"], "bob", "an older line")             # the line changed since it was marked
    svc.store.set_mark(rid, "caller|gone.c|f|g", "bob", "x")                   # a check the re-run will not find
    owner.post(f"/api/reviews/{rid}/rerun")
    r = owner.get(f"/api/reviews/{rid}/reading").json()
    assert set(r["marks"]) == {caller["key"], reader["key"]}
    assert r["marks"][reader["key"]]["changed"] and not r["marks"][caller["key"]]["changed"]
    assert r["threads"][0]["open_checks"] == len(checks) - 1
    shown_to_all(svc)
    assert bob.delete(f"/api/reviews/{rid}/checks/{quote(caller['key'], safe='')}/mark").json() == {"ok": True}
    assert set(owner.get(f"/api/reviews/{rid}/reading").json()["marks"]) == {reader["key"]}
    c = bob.post(f"/api/reviews/{rid}/comments", json={"body": "fine?", "anchor_kind": "check",
                                                         "anchor": {"key": caller["key"]}})
    assert c.status_code == 200 and c.json()["anchor"] == {"key": caller["key"]}


def test_the_reviews_list_shows_each_reviews_headline(env):
    svc, app, _ = env
    owner, rid = _review(app)
    (item,) = owner.get("/api/reviews").json()
    assert item["headline"] == {"text": "Medium risk", "tone": "confirm", "rules_only": True}
    svc.store.replace_blobs(rid, ["reading", "reading_head"], ["story_reading:"], {})   # a review run before the reading
    assert owner.get("/api/reviews").json()[0]["headline"] is None
    r = owner.get(f"/api/reviews/{rid}/reading")
    assert r.status_code == 404 and r.json()["detail"] == "this review has no reading: re-run it"
    assert owner.get(f"/api/reviews/{rid}/stories/S1").json()["reading"] is None


def test_the_reviews_list_says_no_risk_of_a_changes_review_even_when_its_run_failed(env, monkeypatch):
    svc, app, _ = env
    owner, rid = _review(app)
    (item,) = owner.get("/api/reviews").json()
    assert item["risk"] and item["headline"]

    def load(cls):
        raise RuntimeError("no such changelist")
    monkeypatch.setattr(svc.source, "load", load)
    run_review(rid, svc, mode="changes")                      # it keeps the earlier analysis, which its page doesn't show
    (item,) = owner.get("/api/reviews").json()
    assert (item["status"], item["risk"], item["headline"]) == ("failed", None, None) and svc.store.get_review(rid)["risk"]


def test_the_reviews_list_reads_only_each_reviews_small_headline_blob_and_survives_one_it_cannot_read(env):
    from urllib.parse import quote
    svc, app, _ = env
    owner, rid = _review(app)
    r = owner.get(f"/api/reviews/{rid}/reading").json()
    assert "links" not in r                                                    # the browser never uses them
    confirm = [k for k in r["checks"] if k["finding"]]
    for k in confirm:
        owner.post(f"/api/reviews/{rid}/checks/{quote(k['key'], safe='')}/mark")
    after = owner.get(f"/api/reviews/{rid}/reading").json()["headline"]
    svc.store.replace_blobs(rid, ["reading"], [], {})                         # the list never opens the full reading
    assert owner.get("/api/reviews").json()[0]["headline"] == after
    svc.store.put_blob(rid, "reading_head", {"checks": "not a list"})
    rid2 = owner.post("/api/reviews", json={"cls": [101]}).json()["id"]
    items = {i["id"]: i for i in owner.get("/api/reviews").json()}
    assert items[rid]["headline"] is None and items[rid2]["headline"]


def test_a_mark_on_a_check_judged_no_hazard_survives_a_rerun(env):
    from urllib.parse import quote

    from test_pipeline import _one_story_per_cl, _strong
    svc, app, _ = env
    _strong(svc, _one_story_per_cl)
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [101, 102]}).json()["id"]
    cleared = owner.get(f"/api/reviews/{rid}/reading").json()["cleared"]
    assert cleared
    assert owner.post(f"/api/reviews/{rid}/checks/{quote(cleared[0]['key'], safe='')}/mark").status_code == 200
    owner.post(f"/api/reviews/{rid}/rerun")
    assert set(owner.get(f"/api/reviews/{rid}/reading").json()["marks"]) == {cleared[0]["key"]}


def test_a_file_several_cls_edit_comes_with_who_wrote_each_line(env):
    svc, app, _ = env
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [103, 104, 105]}).json()["id"]
    depots = [f["depot"] for f in owner.get(f"/api/reviews/{rid}/files").json()]
    files = {d: owner.get(f"/api/reviews/{rid}/file", params={"path": d}).json() for d in depots}
    logger = files["//fixture/service/logger.c"]["lines"]
    assert logger["wrote"][6] == 105 and logger["over"][6] == 103 and logger["rewritten"] == {"103": {"7": 105}}
    assert [d for d, f in files.items() if "lines" in f] == ["//fixture/service/logger.c"]


def test_read_ticks_are_each_readers_own_looks_fine_ticks_the_check_and_a_rerun_clears_them(env):
    from urllib.parse import quote
    svc, app, _ = env
    owner, rid = _review(app)
    bob = login(app, "bob")
    shown_to_all(svc)
    r = owner.get(f"/api/reviews/{rid}/reading").json()
    story, check = r["order"][0], r["checks"][0]["key"]
    assert TestClient(app).get(f"/api/reviews/{rid}/ticks").status_code == 401
    assert owner.put(f"/api/reviews/{rid}/ticks/story/{story}").json() == {"ok": True}
    assert owner.put(f"/api/reviews/{rid}/ticks/check/{quote(check, safe='')}").status_code == 200
    assert owner.get(f"/api/reviews/{rid}/ticks").json() == {"stories": [story], "checks": [check], "files": [], "batches": []}
    # private to each reader
    assert bob.get(f"/api/reviews/{rid}/ticks").json() == {"stories": [], "checks": [], "files": [], "batches": []}
    other = r["checks"][1]["key"]
    bob.post(f"/api/reviews/{rid}/checks/{quote(other, safe='')}/mark")                    # Looks fine: read by bob
    assert bob.get(f"/api/reviews/{rid}/ticks").json() == {"stories": [], "checks": [other], "files": [], "batches": []}
    bob.delete(f"/api/reviews/{rid}/checks/{quote(other, safe='')}/mark")                  # undoing it keeps the tick
    assert bob.get(f"/api/reviews/{rid}/ticks").json()["checks"] == [other]
    assert owner.delete(f"/api/reviews/{rid}/ticks/story/{story}").json() == {"ok": True}
    assert owner.get(f"/api/reviews/{rid}/ticks").json()["stories"] == []
    bad = owner.put(f"/api/reviews/{rid}/ticks/story/S99")
    assert bad.status_code == 404 and bad.json()["detail"] == "That story or check is not in this review's reading."
    assert owner.put(f"/api/reviews/{rid}/ticks/flow/F1").status_code == 422
    assert owner.delete(f"/api/reviews/{rid}/ticks/story/S99").status_code == 404           # review M4: as PUT
    owner.post(f"/api/reviews/{rid}/rerun")
    assert owner.get(f"/api/reviews/{rid}/ticks").json() == {"stories": [], "checks": [], "files": [], "batches": []}
    assert bob.get(f"/api/reviews/{rid}/ticks").json() == {"stories": [], "checks": [], "files": [], "batches": []}
    svc.store.replace_blobs(rid, ["reading", "reading_head"], ["story_reading:"], {})        # a review run before the reading
    assert owner.get(f"/api/reviews/{rid}/ticks").json() == {"stories": [], "checks": [], "files": [], "batches": []}
    assert owner.put(f"/api/reviews/{rid}/ticks/story/{story}").status_code == 404


def test_ticks_do_not_load_the_reading(env, monkeypatch):
    svc, app, _ = env
    owner, rid = _review(app)
    real, keys = svc.store.get_blob, []
    monkeypatch.setattr(svc.store, "get_blob", lambda r, k: keys.append(k) or real(r, k))
    assert owner.get(f"/api/reviews/{rid}/ticks").json() == {"stories": [], "checks": [], "files": [], "batches": []}
    assert "reading" not in keys


def test_the_request_log_downloads_as_a_zip_and_the_calls_say_how_many_requests_they_hold(env):
    import io
    import zipfile

    from codetortoise.llm import request_log
    svc, app, _ = env
    rid = svc.store.create_review("t", "owner", [101])
    call = svc.ledger.reserve(rid, None, "threads", "threads", "big")
    svc.ledger.finish(call, "ok")
    request_log.write(svc.store, call, rid, [{"seq": 1, "sent_at": "2026-10-08T10:00:00+00:00", "elapsed_ms": 5,
                                              "url": "/v1/chat/completions", "model": "big", "status": 200, "error": None,
                                              "stop_reason": "stop", "truncated": False, "repair": False,
                                              "max_output_tokens": None, "prompt_tokens": 1, "completion_tokens": 1,
                                              "request": {"model": "big"}, "response": "{}"}])
    c = login(app, "owner")
    [row] = c.get(f"/api/reviews/{rid}/ai/calls").json()
    assert (row["model"], row["requests"]) == ("big", 1)
    r = c.get(f"/api/reviews/{rid}/ai/requests.zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert f'filename="review-{rid}-requests.zip"' in r.headers["content-disposition"]
    assert zipfile.ZipFile(io.BytesIO(r.content)).namelist() == [f"call-{call}/1.json"]
    one = c.get(f"/api/reviews/{rid}/ai/requests.zip?call={call}")
    assert f'filename="review-{rid}-call-{call}-requests.zip"' in one.headers["content-disposition"]
    assert c.get(f"/api/reviews/{rid}/ai/requests.zip?call={call + 1}").status_code == 404


SINKS = "/api/workspaces/1/sinks"


def test_the_owner_marks_and_unmarks_shared_sinks_for_every_review(env):
    svc, app, _ = env
    owner, bob = login(app, "owner"), login(app, "bob")
    assert TestClient(app).get(SINKS).status_code == 401
    assert bob.get(SINKS).status_code == 403                       # the owner's (spec 2026-10-31 §7)
    assert owner.get(SINKS).json() == {"threshold": 20, "patterns": [], "marked": []}
    assert bob.put(f"{SINKS}/Uart%3A%3Aerrors").status_code == 403
    assert owner.put(f"{SINKS}/Uart%3A%3Aerrors").json()["marked"] == ["Uart::errors"]
    assert owner.put(f"{SINKS}/log_t%3A%3Abuf").json()["marked"] == ["Uart::errors", "log_t::buf"]
    assert bob.delete(f"{SINKS}/log_t%3A%3Abuf").status_code == 403
    assert owner.delete(f"{SINKS}/log_t%3A%3Abuf").json()["marked"] == ["Uart::errors"]
    assert svc.store.kv_get("sink_marks") == ["Uart::errors"]     # a bundle built on its own keeps its one entry
    rid = owner.post("/api/reviews", json={"cls": [101, 102]}).json()["id"]
    sinks = owner.get(f"/api/reviews/{rid}/reading").json()["sinks"]
    assert [(h["label"], h["why"]) for h in sinks] == [("Uart::errors", "marked")]
    assert any(f["sink"] for f in owner.get(f"/api/reviews/{rid}/findings").json())


def test_a_label_with_a_slash_or_percent_is_stored_as_given(env):
    _, app, _ = env
    owner = login(app, "owner")
    assert owner.put(f"{SINKS}/a%2Fb%3A%3Ac%25d").json()["marked"] == ["a/b::c%d"]
    assert owner.put(f"{SINKS}/" + "x" * 301).status_code == 422


def test_a_reading_stored_before_causes_is_served_without_causes_not_with_none_to_check(env):
    svc, app, _ = env
    owner, rid = _review(app)
    fresh = owner.get(f"/api/reviews/{rid}/reading").json()
    assert isinstance(fresh["causes"], list) and fresh["causes"]
    old = svc.store.get_blob(rid, "reading")
    del old["causes"]
    svc.store.put_blob(rid, "reading", old)
    assert owner.get(f"/api/reviews/{rid}/reading").json()["causes"] is None


def test_checks_name_the_changed_function_that_raised_them_and_a_reading_stored_before_still_serves(env):
    svc, app, _ = env
    owner, rid = _review(app)
    checks = owner.get(f"/api/reviews/{rid}/reading").json()["checks"]
    caller = next(k for k in checks if k["kind"] == "caller")
    assert caller["related"] and caller["related"].startswith("N")         # a node id, never shown, matched to a flow
    s1 = owner.get(f"/api/reviews/{rid}/stories/S1").json()["reading"]
    assert s1["checks"] and all("related" in k for k in s1["checks"])
    old = svc.store.get_blob(rid, "reading")                               # a reading stored before `related`
    for k in old["checks"]:
        del k["related"]
    svc.store.put_blob(rid, "reading", old)
    r = owner.get(f"/api/reviews/{rid}/reading")
    assert r.status_code == 200 and all(k["related"] is None for k in r.json()["checks"])


def test_a_story_stored_before_checks_named_their_change_is_served_whole_and_its_checks_read_as_stored_before(env):
    svc, app, _ = env
    owner, rid = _review(app)
    for sid in ("S1", "S2"):
        old = svc.store.get_blob(rid, f"story_reading:{sid}")      # served as stored, so a missing `related` stays missing
        assert old["checks"] and any(k["related"] for k in old["checks"])   # a row that has one to lose
        for k in old["checks"]:
            del k["related"]
        svc.store.put_blob(rid, f"story_reading:{sid}", old)
        r = owner.get(f"/api/reviews/{rid}/stories/{sid}")
        assert r.status_code == 200
        reading = r.json()["reading"]
        assert [k["key"] for k in reading["checks"]] == [k["key"] for k in old["checks"]]
        assert all(k.get("related") is None for k in reading["checks"])      # absent or null: the browser reads both alike


def test_a_fresh_reading_sends_related_null_on_a_row_with_no_changed_function_behind_it(env):
    svc, app, _ = env
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [101, 102, 103, 104]}).json()["id"]    # CL 104 joins the rest by its bundle
    checks = owner.get(f"/api/reviews/{rid}/reading").json()["checks"]
    (ask,) = [k for k in checks if k["kind"] == "ask"]
    assert "related" in ask and ask["related"] is None
    assert all(k["related"] for k in checks if k["kind"] != "ask")           # every other row names the function that raised it


def test_all_look_fine_marks_every_place_of_a_cause_in_one_request_or_none(env):
    svc, app, _ = env
    owner, rid = _review(app)
    bob = login(app, "bob")
    shown_to_all(svc)
    r = owner.get(f"/api/reviews/{rid}/reading").json()
    keys = [k["key"] for k in r["checks"]][:2]
    assert TestClient(app).post(f"/api/reviews/{rid}/checks/marks", json={"keys": keys}).status_code == 401
    assert bob.post(f"/api/reviews/{rid}/checks/marks", json={"keys": [*keys, "nope"]}).status_code == 404
    assert owner.get(f"/api/reviews/{rid}/reading").json()["marks"] == {}
    out = bob.post(f"/api/reviews/{rid}/checks/marks", json={"keys": keys}).json()
    assert [m["user"] for m in out["marked"]] == ["bob", "bob"]
    assert set(owner.get(f"/api/reviews/{rid}/reading").json()["marks"]) == set(keys)
    assert set(bob.get(f"/api/reviews/{rid}/ticks").json()["checks"]) >= set(keys)


def test_reopen_unmarks_every_place_in_one_request_or_none(env):
    svc, app, _ = env
    owner, rid = _review(app)
    bob = login(app, "bob")
    shown_to_all(svc)
    keys = [k["key"] for k in owner.get(f"/api/reviews/{rid}/reading").json()["checks"]][:3]

    def marked() -> set[str]:
        return set(owner.get(f"/api/reviews/{rid}/reading").json()["marks"])

    def unmark(who, to_rid, ks):
        return who.post(f"/api/reviews/{to_rid}/checks/unmarks", json={"keys": ks})

    owner.post(f"/api/reviews/{rid}/checks/marks", json={"keys": keys})
    assert marked() == set(keys)
    assert unmark(TestClient(app), rid, keys).status_code == 401
    refused = unmark(bob, rid, [keys[0], keys[1], "nope"])
    assert refused.status_code == 404 and refused.json()["detail"] == "That check no longer exists after the re-run."
    assert marked() == set(keys)                                          # one key unknown: none is cleared
    assert unmark(bob, rid, [keys[0], keys[1], keys[0]]).json() == {"ok": True}
    assert marked() == {keys[2]}                                          # anyone may reopen; a key given twice is no trouble
    assert unmark(bob, rid, [keys[0]]).status_code == 200                # a place already open is no error
    assert unmark(bob, rid, []).json() == {"ok": True}
    assert unmark(bob, rid + 1, keys).status_code == 404                  # no such review
    assert marked() == {keys[2]}
    assert set(owner.get(f"/api/reviews/{rid}/ticks").json()["checks"]) >= set(keys)    # what the owner has read stays read


def test_all_look_fine_reads_the_reading_once_and_marks_a_repeated_key_once(env, monkeypatch):
    from codetortoise.reading import Reading
    svc, app, _ = env
    owner, rid = _review(app)
    k0, k1 = [k["key"] for k in owner.get(f"/api/reviews/{rid}/reading").json()["checks"]][:2]
    validate, calls = Reading.model_validate, []
    monkeypatch.setattr(Reading, "model_validate", lambda raw, **kw: calls.append(1) or validate(raw, **kw))
    out = owner.post(f"/api/reviews/{rid}/checks/marks", json={"keys": [k1, k0, k1, k0]}).json()
    assert [m["key"] for m in out["marked"]] == [k1, k0] and len(calls) == 1
    assert svc.store.list_ticks(rid, "owner")["checks"].count(k1) == 1


def test_a_perforce_server_that_cannot_be_reached_says_so_at_sign_in(fx, tmp_path):
    """Spec 2026-10-31 §11: sign-in to a server that is down fails with Perforce's message, not as a wrong password;
    p4 that cannot run says so too (final review I1)."""
    from codetortoise.vcs.p4runner import P4Error
    svc = make_services(fx, tmp_path)
    svc.cfg.auth.mode = "p4"

    class P4:
        def login_check(self, user, password, all_hosts=False):
            if user == "bob":
                raise P4Error("p4 login failed: Perforce client error:\n\tConnect to server failed; check $P4PORT.\n"
                              "\tTCP connect to p4:1666 failed.")
            raise P4Error("p4 login: [Errno 2] No such file or directory: 'p4'")

    app = make_app(svc, InlineRunner(svc), runner_for=lambda server: P4())
    c = TestClient(app)
    r = c.post("/api/login", json={"user": "bob", "password": "x"})
    assert r.status_code == 401 and "Connect to server failed" in r.json()["detail"], r.text
    assert r.json()["detail"].startswith("Could not sign in to local: ")
    r = c.post("/api/login", json={"user": "carol", "password": "x"})
    assert r.status_code == 401 and "No such file or directory" in r.json()["detail"], r.text


def test_the_owner_saves_a_design_context_and_the_design_stage_runs_again(env):
    svc, app, _ = env
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [101, 102]}).json()["id"]
    assert owner.get(f"/api/reviews/{rid}/design-context").json() == {
        "context": {"notes": "", "documents": [], "conditions": {"add": [], "remove": []}, "components": []},
        "chars": 0, "cap": 12000, "links": False, "design": True}
    body = {"notes": "Never drop a byte.", "documents": [{"name": "Design note", "text": "Long writes are refused."}],
            "conditions": {"add": [{"test": "reg == REG_CTRL", "function": "hal_write"}], "remove": []}}
    r = owner.put(f"/api/reviews/{rid}/design-context", json=body)
    assert r.status_code == 202 and (r.json()["queued"], r.json()["chars"]) == (True, 66)
    got = owner.get(f"/api/reviews/{rid}/design-context").json()
    assert got["context"]["notes"] == "Never drop a byte." and got["chars"] == 66
    d = svc.store.get_blob(rid, "reading_design")
    assert d["gates"][0]["source"] == "context" and d["context_hash"]


def test_only_the_owner_saves_a_design_context_and_anyone_in_the_review_reads_it(env):
    _, app, _ = env
    owner, bob = login(app, "owner"), login(app, "bob")
    rid = owner.post("/api/reviews", json={"cls": [101]}).json()["id"]
    assert bob.put(f"/api/reviews/{rid}/design-context", json={"notes": "mine"}).status_code == 403
    assert bob.get(f"/api/reviews/{rid}/design-context").status_code == 200


def test_a_design_context_over_its_cap_is_refused(env):
    _, app, _ = env
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [101]}).json()["id"]
    assert owner.put(f"/api/reviews/{rid}/design-context", json={"notes": "x" * 12001}).status_code == 422
    r = owner.put(f"/api/reviews/{rid}/design-context",
                  json={"notes": "x" * 6000, "documents": [{"name": "d", "text": "y" * 6000}]})
    assert r.status_code == 422 and r.json()["detail"].startswith("The design context is 12,014 characters")


def test_a_link_is_read_only_when_the_host_lists_its_site(env, monkeypatch):
    from codetortoise.web import app as web
    svc, app, _ = env
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [101]}).json()["id"]
    link = {"documents": [{"name": "Design note", "url": "https://wiki.example.com/design/uart.md"}]}
    r = owner.put(f"/api/reviews/{rid}/design-context", json=link)
    assert r.status_code == 422 and r.json()["detail"].startswith("Design note: This server reads no links")
    svc.cfg.server.design_links = ["https://wiki.example.com/design/"]
    seen = []
    monkeypatch.setattr(web, "read_link", lambda url, sites: seen.append((url, sites)) or "Never drop a byte.")
    assert owner.get(f"/api/reviews/{rid}/design-context").json()["links"] is True
    assert owner.put(f"/api/reviews/{rid}/design-context", json=link).status_code == 202
    assert seen == [("https://wiki.example.com/design/uart.md", ["https://wiki.example.com/design/"])]
    doc = owner.get(f"/api/reviews/{rid}/design-context").json()["context"]["documents"][0]
    assert (doc["text"], doc["url"]) == ("Never drop a byte.", "https://wiki.example.com/design/uart.md")
    assert owner.put(f"/api/reviews/{rid}/design-context", json={"documents": [doc]}).status_code == 202
    assert len(seen) == 1                                           # a document with its text is not read again


def test_saving_a_context_answers_with_what_was_stored_and_the_view_says_if_the_design_is_on(env, monkeypatch):
    """Phase 3 minors 1, 5 and 6: the save answers with the context as stored, a link's read text included, so the
    panel holds what the server holds; a link whose host is no valid name is refused in words; and the view says whether
    the design is on."""
    from codetortoise.web import app as web
    svc, app, _ = env
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [101]}).json()["id"]
    svc.cfg.server.design_links = ["https://wiki.example.com/design/"]
    bad = {"documents": [{"name": "Design note", "url": "https://xn--wiki-.example.com/design/uart.md"}]}
    r = owner.put(f"/api/reviews/{rid}/design-context", json=bad)
    assert (r.status_code, r.json()["detail"]) == (422, "Design note: The link's host is not a valid name.")
    monkeypatch.setattr(web, "read_link", lambda url, sites: "Never drop a byte.")
    link = {"notes": "Short.", "documents": [{"name": "Design note", "url": "https://wiki.example.com/design/uart.md"}]}
    r = owner.put(f"/api/reviews/{rid}/design-context", json=link)
    assert r.status_code == 202 and r.json()["context"]["documents"][0]["text"] == "Never drop a byte."
    got = owner.get(f"/api/reviews/{rid}/design-context").json()
    assert r.json()["context"] == got["context"] and got["design"] is True
    svc.cfg.analysis.design = False
    assert owner.get(f"/api/reviews/{rid}/design-context").json()["design"] is False


def test_a_review_started_with_a_design_context_reads_it_from_its_first_run(env):
    svc, app, _ = env
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [101], "design_context": "  Never drop a byte. "}).json()["id"]
    assert owner.get(f"/api/reviews/{rid}/design-context").json()["context"]["notes"] == "Never drop a byte."
    assert owner.post("/api/reviews", json={"cls": [101], "design_context": "x" * 12001}).status_code == 422


def test_a_design_re_run_cut_off_by_a_restart_is_failed_at_startup_and_its_review_settles(fx, tmp_path):
    """Saving a design context queues the design stage alone; a restart drops the queue, so a finished review's design
    stage left pending or running would wait for ever (final review I3). A full run cut off is settled as a run: its owner is
    not asked to save the context again."""
    from codetortoise.pipeline import INTERRUPTED, LOST
    svc = make_services(fx, tmp_path)
    queued, cut, full = (svc.store.create_review("t", "owner", [101]) for _ in range(3))
    for rid, design, status in ((queued, "pending", "done"), (cut, "running", "degraded"), (full, "pending", "running")):
        svc.store.reset_stages(rid, ["ingest", "design"])
        svc.store.set_stage(rid, "ingest", "ok")
        svc.store.set_stage(rid, "design", design)
        svc.store.set_review_status(rid, status)
    make_app(svc, InlineRunner(svc))                                   # the server starts again
    for rid in (queued, cut):
        st = {s["name"]: (s["status"], s["message"]) for s in svc.store.list_stages(rid)}
        assert st["design"] == ("failed", INTERRUPTED)
        assert svc.store.get_review(rid)["status"] == "degraded"
    assert {s["name"]: (s["status"], s["message"]) for s in svc.store.list_stages(full)}["design"] == ("failed", LOST)
    assert svc.store.get_review(full)["status"] == "failed"


def test_a_field_over_its_own_limit_is_refused_in_a_sentence_without_the_text_sent(env):
    """Pydantic's limits answer before the route runs; its 422 lists each fault with the value sent, pages of the owner's
    own text, which the page showed as JSON (final review I4). The answer names the field and its limit instead."""
    _, app, _ = env
    owner = login(app, "owner")
    r = owner.post("/api/reviews", json={"cls": [101], "design_context": "x" * 12001})
    assert (r.status_code, r.json()) == (422, {"detail": "Design context is longer than 12,000 characters."})
    assert owner.post("/api/reviews", json={"cls": []}).json()["detail"] == "Cls needs at least 1 item."
    rid = owner.post("/api/reviews", json={"cls": [101]}).json()["id"]
    put = lambda body: owner.put(f"/api/reviews/{rid}/design-context", json=body)   # noqa: E731
    r = put({"documents": [{"name": f"d{i}", "text": "y" * 500} for i in range(11)]})
    assert (r.status_code, r.json()["detail"]) == (422, "Documents holds more than 10 items.")
    r = put({"documents": [{"name": "n" * 201, "text": "y"}], "conditions": {"add": [{"test": ""}]}})
    assert r.json()["detail"] == "Documents #1 name is longer than 200 characters; conditions add #1 test is empty."
    assert put({"notes": 5}).json()["detail"] == "Notes: Input should be a valid string."
    assert owner.put(f"/api/reviews/{rid}/design-context", content=b"{", headers={"content-type": "application/json"}
                     ).json()["detail"] == "The request is not valid JSON."


UART = "//fixture/driver/uart.c"


def _file_tick(rid: int, key: str) -> str:
    """The address the page's `api.tick` sends: the key goes through encodeURIComponent."""
    from urllib.parse import quote
    return f"/api/reviews/{rid}/ticks/file/{quote(key, safe='')}"


def test_a_review_says_its_mode_and_one_stored_before_modes_is_full(changes_env):
    svc, app, _ = changes_env
    owner, rid = _review(app)
    assert owner.get(f"/api/reviews/{rid}").json()["mode"] == "changes"
    svc.store.replace_blobs(rid, ["mode"], [], {})
    assert owner.get(f"/api/reviews/{rid}").json()["mode"] == "full"


def test_a_review_says_whether_a_re_run_would_analyse_it_and_whether_by_a_model(changes_env):
    svc, app, _ = changes_env
    owner, rid = _review(app)

    def said():
        w = owner.get(f"/api/reviews/{rid}").json()["workspace"]
        return w["ai"], w["model"]
    assert said() == (False, False)
    svc.cfg.analysis.without_ai = "full"
    assert said() == (True, False)
    svc.cfg.analysis.without_ai, svc.strong = "changes", object()
    assert said() == (True, True)


def test_a_changes_review_has_files_but_no_analysis_to_serve(changes_env):
    _, app, _ = changes_env
    owner, rid = _review(app)
    for part in ("reading", "stories", "stories/S1", "board", "overview"):
        assert owner.get(f"/api/reviews/{rid}/{part}").status_code == 404, part
    assert owner.get(f"/api/reviews/{rid}/findings").json() == []
    assert owner.get(f"/api/reviews/{rid}/names").json() == {}
    uart = next(f for f in owner.get(f"/api/reviews/{rid}/files").json() if f["depot"] == UART)
    assert uart["per_cl"] == [{"cl": 101, "add": 9, "rem": 1}]


def test_a_viewed_file_is_ticked_for_its_reader_only_and_a_rerun_clears_it(changes_env):
    _, app, _ = changes_env
    owner, rid = _review(app)
    bob = login(app, "bob")
    ticks, key = f"/api/reviews/{rid}/ticks", f"101|{UART}"
    none = {"stories": [], "checks": [], "files": [], "batches": []}
    assert "%7C%2F%2F" in _file_tick(rid, key)
    assert TestClient(app).put(_file_tick(rid, key)).status_code == 401
    r = bob.put(_file_tick(rid, key))
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert bob.get(ticks).json() == none | {"files": [key]} and owner.get(ticks).json() == none
    for bad in (f"102|{UART}", "101|//fixture/nope.c", UART, "101"):              # not in that CL, or no file's key
        assert bob.put(_file_tick(rid, bad)).status_code == bob.delete(_file_tick(rid, bad)).status_code == 404, bad
    assert bob.put(_file_tick(rid, f"102|{UART}")).json()["detail"] == "That file is not in that changelist of this review."
    assert owner.put(f"{ticks}/story/S1").status_code == owner.put(f"{ticks}/check/k").status_code == 404
    assert bob.put(f"{ticks}/story/S1").status_code == bob.put(f"{ticks}/check/k").status_code == 403
    assert bob.delete(_file_tick(rid, key)).status_code == 200 and bob.get(ticks).json() == none
    bob.put(_file_tick(rid, key))
    owner.post(f"/api/reviews/{rid}/rerun")
    assert bob.get(ticks).json() == none


def test_a_full_review_lists_viewed_files_beside_its_stories(env):
    svc, app, _ = env
    owner, rid = _review(app)
    key = f"101|{UART}"
    owner.put(f"/api/reviews/{rid}/ticks/story/S1")
    assert owner.put(_file_tick(rid, key)).status_code == 200
    assert owner.get(f"/api/reviews/{rid}/ticks").json() == {"stories": ["S1"], "checks": [], "files": [key], "batches": []}
    svc.store.replace_blobs(rid, ["reading", "reading_head"], ["story_reading:"], {})     # no reading: its files still are
    assert owner.get(f"/api/reviews/{rid}/ticks").json() == {"stories": [], "checks": [], "files": [key], "batches": []}


def test_the_swarm_post_of_a_changes_review_and_a_full_ones_names_its_changelists_and_no_risk(changes_env):
    svc, app, swarm = changes_env
    owner = login(app, "owner")
    rid = owner.post("/api/reviews", json={"cls": [102, 101], "title": "UART stats"}).json()["id"]
    link = f"http://tortoise.local:8765/r/{rid}"

    def post():
        text = owner.get(f"/api/reviews/{rid}/cls/101/swarm/summary").json()["text"]
        body = {"text": text, "swarm": 42, "confirm_repeat": True}
        return owner.post(f"/api/reviews/{rid}/cls/101/swarm/post", json=body).status_code
    assert post() == 200
    text = f"Review in CodeTortoise: UART stats\nChangelists: 101, 102\n\n{link}"
    assert swarm.posts[-1] == (42, text)
    run_review(rid, svc)
    assert post() == 200
    assert svc.store.get_blob(rid, "storyboard")["risk"] == "high" and swarm.posts[-1] == (42, text)


def test_a_design_context_saved_on_a_changes_review_is_stored_and_says_nothing_was_queued(changes_env):
    _, app, _ = changes_env
    owner, rid = _review(app)
    r = owner.put(f"/api/reviews/{rid}/design-context", json={"notes": "Never drop a byte."})
    assert r.status_code == 202 and r.json()["queued"] is False
    assert owner.get(f"/api/reviews/{rid}/design-context").json()["context"]["notes"] == "Never drop a byte."


def test_where_the_workspace_differs_is_told_without_a_board(env):
    svc, app, _ = env
    c, rid = _review(app)
    assert c.get(f"/api/reviews/{rid}/drift").json() == []
    cs = svc.store.get_blob(rid, "changeset")
    cs["drift"] = [{"depot": "//d/a.c", "local": "/w/a.c", "expected": "#4", "actual": "#3"}]
    svc.store.put_blob(rid, "changeset", cs)
    assert [(d["text"], d["severity"]) for d in c.get(f"/api/reviews/{rid}/drift").json()] == [
        ("//d/a.c (base #4, workspace #3)", "warn")]
