import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from codetortoise.detectors.base import Finding
from codetortoise.store import Store
from codetortoise.vcs.model import ClMeta


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


def test_reviews_and_cls(store):
    rid = store.create_review("t", "anoop", [5, 3, 5])
    assert store.get_review(rid)["cls"] == [3, 5]
    store.upsert_cl(rid, ClMeta(cl=3, status="pending", user="bob", description="d"))
    store.set_cl_swarm(rid, 3, {"id": 42})
    rows = store.list_cls(rid)
    assert rows[0]["status"] == "pending" and rows[0]["swarm"] == {"id": 42} and rows[1]["swarm"] is None
    store.set_review_status(rid, "done", "high")
    assert store.list_reviews()[0]["risk"] == "high"
    assert store.get_review(999) is None


def test_stages_and_blobs(store):
    rid = store.create_review("t", "a", [1])
    store.reset_stages(rid, ["ingest", "facts"])
    store.set_stage(rid, "ingest", "running")
    store.set_stage(rid, "ingest", "ok", "4 files")
    st = store.list_stages(rid)
    assert [(s["name"], s["status"]) for s in st] == [("ingest", "ok"), ("facts", "pending")]
    assert st[0]["started_at"] and st[0]["finished_at"]
    store.put_blob(rid, "k", {"a": [1, 2]})
    store.put_blob(rid, "m", [Finding(kind="x", severity="low", title="t", summary="s")])
    assert store.get_blob(rid, "k") == {"a": [1, 2]}
    assert store.get_blob(rid, "m")[0]["title"] == "t"
    assert store.get_blob(rid, "missing") is None


def test_has_blob_says_whether_a_blob_is_stored(store):
    store.put_blob(1, "reading", {"checks": []})
    assert store.has_blob(1, "reading")
    assert not store.has_blob(1, "reading_head") and not store.has_blob(2, "reading")


def test_finding_state_survives_rerun(store):
    rid = store.create_review("t", "a", [1])
    store.put_findings(rid, [Finding(id="F1", kind="contract", severity="high", title="a", summary="s")])
    assert store.set_finding_state(rid, "F1", "dismissed")
    store.put_findings(rid, [Finding(id="F1", kind="contract", severity="high", title="a", summary="s"),
                             Finding(id="F2", kind="contract", severity="low", title="b", summary="s")])
    assert [(f.id, f.state) for f in store.list_findings(rid)] == [("F1", "dismissed"), ("F2", "open")]
    assert not store.set_finding_state(rid, "F9", "ack")


def test_comments(store):
    rid = store.create_review("t", "a", [1])
    c = store.add_comment(rid, "bob", "hi", "line", {"depot": "//d/a.c", "line": 3})
    r = store.add_comment(rid, "amy", "re", "line", {"depot": "//d/a.c", "line": 3}, parent_id=c["id"])
    assert c["anchor"] == {"depot": "//d/a.c", "line": 3} and c["resolved"] is False
    assert store.update_comment(c["id"], resolved=True)["resolved"] is True
    assert store.update_comment(c["id"], body="hello")["edited_at"]
    store.delete_comment(c["id"])
    assert store.list_comments(rid) == [] and store.get_comment(r["id"]) is None
    with pytest.raises(ValueError):
        store.add_comment(rid, "bob", "x", "bogus", {})


def test_a_session_holds_one_sign_in_per_server(store):
    tok = store.open_session()
    assert store.session_logins(tok) == {}
    store.add_login(tok, "local", "amy")
    store.add_login(tok, "second:1666", "bob")
    store.add_login(tok, "local", "carol")                         # signing in there again replaces it
    assert store.session_logins(tok) == {"local": "carol", "second:1666": "bob"}
    assert store.session_logins("nope") is None and store.session_logins(None) is None
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    store._exec("UPDATE sessions SET expires_at=?", (past,))
    assert store.session_logins(tok) is None                       # expired
    tok2 = store.open_session()
    store.add_login(tok2, "local", "amy")
    store.delete_session(tok2)
    assert store.session_logins(tok2) is None
    assert store._all("SELECT * FROM session_logins WHERE server='local' AND user='amy'") == []


def test_sign_ins_from_before_per_server_sign_in_end(tmp_path):
    db = sqlite3.connect(tmp_path / "old.db")
    db.execute("CREATE TABLE sessions(token_hash TEXT PRIMARY KEY, user TEXT, created_at TEXT, expires_at TEXT)")
    db.execute("INSERT INTO sessions VALUES('h', 'amy', '2026-10-30', '2099-01-01')")
    db.commit()
    db.close()
    store = Store(tmp_path / "old.db")
    assert store._all("SELECT * FROM sessions") == []               # people sign in again (spec 2026-10-31 §12)
    tok = store.open_session()
    store.add_login(tok, "local", "amy")
    assert Store(tmp_path / "old.db").session_logins(tok) == {"local": "amy"}   # a later start keeps new ones


def test_swarm_posts_and_kv(store):
    store.record_swarm_post(1, 7, "summary", "99", 42)
    assert [(p["kind"], p["swarm_id"]) for p in store.swarm_posts(1, 7)] == [("summary", "99")]
    assert store.summary_posted(1, 42) and not store.summary_posted(1, 43) and not store.summary_posted(2, 42)
    store.record_swarm_post(1, 7, "create", "43", 43)
    assert not store.summary_posted(1, 43)                          # a review that was made has no summary yet
    store.record_swarm_post(1, 7, "summary", "100", "42")           # a second one there
    assert store.summary_posted(1, 42) and len(store.swarm_posts(1, 7)) == 3
    store.kv_put("x", {"a": 1})
    assert store.kv_get("x") == {"a": 1} and store.kv_get("y") is None


def test_an_existing_database_gains_ai_meta(tmp_path):
    import sqlite3

    from codetortoise.store import Store
    db = tmp_path / "old.db"
    s = Store(db)
    rid = s.create_review("old", "owner", [101])
    s.add_comment(rid, "bob", "a comment from before @tortoise", "review", {}, None)
    s._db.close()
    with sqlite3.connect(db) as raw:                          # the table as databases made before @tortoise had it
        raw.execute("ALTER TABLE comments DROP COLUMN ai_meta")
    s = Store(db)
    [c] = s.list_comments(rid)
    assert c["body"] == "a comment from before @tortoise" and c["ai_meta"] is None
    assert s.set_ai_reply(c["id"], "x", {"pending": False})["ai_meta"] == {"pending": False}


OLD_POST = "INSERT INTO swarm_posts VALUES(?,?,?,?,'2026-12-01')"       # word for word what the version before sends


def _from_before(db, extra=""):
    """A database as versions before the Swarm review's number was kept left it, with `extra` columns; its review."""
    s = Store(db)
    rid = s.create_review("old", "owner", [101, 102, 103])
    s.set_cl_swarm(rid, 101, {"id": 42})
    s.set_cl_swarm(rid, 103, {"id": 44})
    s._db.close()
    with sqlite3.connect(db) as raw:
        raw.execute("DROP TABLE swarm_posts")
        raw.execute("DROP TABLE IF EXISTS swarm_summaries")
        raw.execute(f"CREATE TABLE swarm_posts(review_id INTEGER, cl INTEGER, kind TEXT, swarm_id TEXT, posted_at TEXT{extra})")
    return rid


def test_an_older_summary_counts_for_the_swarm_review_its_changelist_had_at_the_upgrade(tmp_path):
    db = tmp_path / "old.db"
    rid = _from_before(db)
    with sqlite3.connect(db) as raw:
        raw.executemany(OLD_POST, [(rid, 101, "summary", "c1"), (rid, 101, "summary", "c3"), (rid, 102, "summary", "c2"),
                                   (rid, 103, "create", "44")])
    s = Store(db)
    assert s.summary_posted(rid, 42) and not s.summary_posted(rid, 44)
    assert [len(s.swarm_posts(rid, cl)) for cl in (101, 102, 103)] == [2, 1, 1]
    s.set_cl_swarm(rid, 101, {"id": 99})
    s.set_cl_swarm(rid, 102, {"id": 99})
    s._db.close()
    s = Store(db)                                             # a later start guesses nothing anew
    assert s.summary_posted(rid, 42) and not s.summary_posted(rid, 99)


def test_the_version_before_can_still_record_a_post(tmp_path):
    """D1: it does so after the comment went to Swarm, so an insert that fails makes each retry post another copy."""
    for name, upgraded in (("new.db", False), ("old.db", True)):
        db = tmp_path / name
        if upgraded:
            _from_before(db)
        s = Store(db)
        s.record_swarm_post(1, 101, "summary", "c1", 42)
        s._db.close()
        with sqlite3.connect(db) as raw:
            raw.execute(OLD_POST, (1, 101, "summary", "c2"))
        assert [p["swarm_id"] for p in Store(db).swarm_posts(1, 101)] == ["c1", "c2"]


def test_a_database_with_the_sixth_column_opens_and_posts(tmp_path):
    """As one version, never released, left it: it knows where each summary went."""
    db = tmp_path / "six.db"
    rid = _from_before(db, ", swarm_review TEXT")
    with sqlite3.connect(db) as raw:
        raw.executemany("INSERT INTO swarm_posts VALUES(?,?,?,?,'2026-12-20',?)",
                        [(rid, 101, "summary", "c1", "41"), (rid, 102, "summary", "c2", None), (rid, 103, "create", "44", "44")])
    s = Store(db)
    assert s.summary_posted(rid, 41) and not s.summary_posted(rid, 42) and not s.summary_posted(rid, 44)
    s.record_swarm_post(rid, 101, "summary", "c4", 42)
    assert s.summary_posted(rid, 42) and [p["swarm_id"] for p in s.swarm_posts(rid, 101)] == ["c1", "c4"]


def test_check_marks_are_per_review_shared_and_pruned_to_the_keys_found_again(store):
    rid = store.create_review("t", "a", [1])
    m = store.set_mark(rid, "caller|a.c|f|g", "bob", "g(1);")
    assert (m["key"], m["user"], m["source_line"]) == ("caller|a.c|f|g", "bob", "g(1);") and m["at"]
    store.set_mark(rid, "reader|b.c|r|w", "ana", "x = u->n;")
    store.set_mark(rid, "caller|a.c|f|g", "ana", "g(2);")                      # marking again replaces the mark
    assert {k: (v["user"], v["source_line"]) for k, v in store.list_marks(rid).items()} == {
        "caller|a.c|f|g": ("ana", "g(2);"), "reader|b.c|r|w": ("ana", "x = u->n;")}
    store.prune_marks(rid, {"reader|b.c|r|w", "new|c.c|h|h"})
    assert list(store.list_marks(rid)) == ["reader|b.c|r|w"]
    store.clear_mark(rid, "reader|b.c|r|w")
    assert store.list_marks(rid) == {} and store.list_marks(rid + 1) == {}


def test_clear_marks_reopens_every_key_in_one_transaction_or_none(store):
    import sqlite3
    rid, other = store.create_review("t", "a", [1]), store.create_review("t", "a", [2])
    for key in ("caller|a.c|f|g", "result|a.c|f|g", "reader|b.c|r|w"):
        store.set_mark(rid, key, "ana", "x")
    store.set_mark(other, "caller|a.c|f|g", "ana", "x")
    store.clear_marks(rid, ["caller|a.c|f|g", "result|a.c|f|g", "never|marked|k|k"])       # a key never marked is no error
    assert list(store.list_marks(rid)) == ["reader|b.c|r|w"] and list(store.list_marks(other)) == ["caller|a.c|f|g"]
    store.clear_marks(rid, [])
    assert list(store.list_marks(rid)) == ["reader|b.c|r|w"]
    with pytest.raises(sqlite3.Error):                                    # the second key cannot be bound: the first stays marked
        store.clear_marks(rid, ["reader|b.c|r|w", {"not": "a key"}])
    assert list(store.list_marks(rid)) == ["reader|b.c|r|w"]


def test_read_ticks_belong_to_one_reader_and_a_run_clears_all_but_those_on_batches(store):
    rid = store.create_review("t", "a", [1])
    store.set_tick(rid, "ana", "story", "S1")
    store.set_tick(rid, "ana", "check", "caller|a.c|f|g")
    store.set_tick(rid, "ana", "story", "S1")                                  # ticking again changes nothing
    store.set_tick(rid, "bob", "story", "S2")
    store.set_tick(rid, "bob", "file", "1|//d/a.c")
    store.set_tick(rid, "bob", "batch", "k1")                                 # its key changes with what the batch says
    assert store.list_ticks(rid, "ana") == {"stories": ["S1"], "checks": ["caller|a.c|f|g"], "files": [], "batches": []}
    assert store.list_ticks(rid, "bob") == {"stories": ["S2"], "checks": [], "files": ["1|//d/a.c"], "batches": ["k1"]}
    store.clear_tick(rid, "ana", "story", "S1")
    assert store.list_ticks(rid, "ana") == {"stories": [], "checks": ["caller|a.c|f|g"], "files": [], "batches": []}
    store.clear_ticks(rid)
    none = {"stories": [], "checks": [], "files": [], "batches": []}
    assert store.list_ticks(rid, "ana") == none and store.list_ticks(rid, "bob") == {**none, "batches": ["k1"]}

def test_comments_can_be_anchored_to_a_check(store):
    rid = store.create_review("t", "a", [1])
    c = store.add_comment(rid, "bob", "is this fine?", "check", {"key": "caller|a.c|f|g"})
    assert c["anchor_kind"] == "check" and c["anchor"] == {"key": "caller|a.c|f|g"}


WS = {"name": "fw", "vcs": "git", "p4port": None, "client": None, "p4user": "amy", "root": "/w/fw",
      "compile_commands": '"auto"', "build_root": None, "swarm_url": None, "settings": ""}


def test_workspaces_are_stored_with_unique_names_and_roots_and_ids_never_repeat(store):
    a = store.add_workspace(WS, "config", "amy")
    b = store.add_workspace({**WS, "name": "dsp", "root": "/w/dsp"}, "ui", "amy")
    assert [w["name"] for w in store.list_workspaces()] == ["dsp", "fw"]
    assert store.get_workspace(a)["source"] == "config" and store.seed_workspace()["id"] == a
    assert store.get_workspace(b)["created_by"] == "amy"
    with pytest.raises(sqlite3.IntegrityError):
        store.add_workspace({**WS, "root": "/w/other"}, "ui", "amy")             # the name is taken
    with pytest.raises(sqlite3.IntegrityError):
        store.add_workspace({**WS, "name": "other"}, "ui", "amy")                # the root is taken
    store.update_workspace(b, {**WS, "name": "dsp2", "root": "/w/dsp"})
    assert store.get_workspace(b)["name"] == "dsp2"
    store.delete_workspace(b)
    assert store.get_workspace(b) is None
    assert store.add_workspace({**WS, "name": "new", "root": "/w/new"}, "ui", "amy") > b


def test_reviews_belong_to_a_workspace_and_older_ones_are_adopted(store):
    wid = store.add_workspace(WS, "config", "amy")
    old = store.create_review("t", "amy", [1])                                  # made before workspaces
    new = store.create_review("t", "amy", [2], workspace_id=wid)
    assert store.get_review(old)["workspace_id"] is None and store.get_review(new)["workspace_id"] == wid
    assert store.adopt_reviews(wid) == 1 and store.get_review(old)["workspace_id"] == wid
    assert store.adopt_reviews(wid) == 0 and store.review_count(wid) == 2


def test_a_database_made_before_workspaces_gets_the_column(tmp_path):
    db = sqlite3.connect(tmp_path / "old.db")
    db.execute("CREATE TABLE reviews(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, created_by TEXT, "
               "created_at TEXT, status TEXT, risk TEXT)")
    db.execute("INSERT INTO reviews(title, created_by, status) VALUES('t', 'amy', 'done')")
    db.commit()
    db.close()
    store = Store(tmp_path / "old.db")
    assert store.get_review(1)["workspace_id"] is None


def test_a_workspaces_store_entries_go_with_it(store):
    keys = ["strip_flags:ws1", "sink_marks:ws1", "layers:v3:ws1:4", "sink_marks:ws12", "sink_marks", "strip_flags:/w/ws1"]
    for key in keys:
        store.kv_put(key, [1])
    store.kv_delete_scope("ws1")
    assert [k for k in keys if store.kv_get(k) is not None] == ["sink_marks:ws12", "sink_marks", "strip_flags:/w/ws1"]


def test_dropping_an_analysis_is_all_or_nothing(tmp_path):
    """A stop part way must not leave findings or a risk without the analysis they came from."""
    store = Store(tmp_path / "t.db")
    rid = store.create_review("t", "owner", [1])
    store.put_blob(rid, "impact", {})
    store.put_blob(rid, "kept", 1)
    store.put_blob(rid, "changed_file:a", 1)
    store.put_blob(rid, "guided_answer:b", 1)
    store.put_findings(rid, [Finding(id="F1", kind="contract", severity="high", title="a", summary="s")])
    store.set_review_status(rid, "done", "high")
    store.set_tick(rid, "bob", "story", "S1")
    store._db.execute("CREATE TRIGGER no BEFORE DELETE ON read_ticks BEGIN SELECT RAISE(ABORT, 'stopped'); END")
    with pytest.raises(sqlite3.IntegrityError, match="stopped"):
        store.drop_analysis(rid, {"kept"}, ("changed_file:", "guided_answer:"))
    assert store.blob_keys(rid, "") == ["changed_file:a", "guided_answer:b", "impact", "kept"]
    assert len(store.list_findings(rid)) == 1
    assert store.get_review(rid)["risk"] == "high" and store.list_ticks(rid, "bob")["stories"] == ["S1"]
    store._db.execute("DROP TRIGGER no")
    store.drop_analysis(rid, {"kept"}, ("changed_file:", "guided_answer:"))
    assert store.blob_keys(rid, "") == ["changed_file:a", "guided_answer:b", "kept"] and not store.list_findings(rid)
    assert store.get_review(rid)["risk"] is None and store.list_ticks(rid, "bob")["stories"] == []


def test_a_blob_stored_under_a_condition_is_one_step(tmp_path):
    """Nothing another process writes may come between the check and the store."""
    store, other = Store(tmp_path / "t.db"), Store(tmp_path / "t.db")
    other._db.execute("PRAGMA busy_timeout=10")
    rid = store.create_review("t", "owner", [1])

    def fine():
        assert store.get_review(rid)["title"] == "t"
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            other.set_review_status(rid, "running")
    store.put_blob_if(rid, "a", 1, fine)
    assert other.get_blob(rid, "a") == 1
    with pytest.raises(ZeroDivisionError):
        store.put_blob_if(rid, "a", 2, lambda: 1 / 0)
    other.set_review_status(rid, "running")
    assert store.get_blob(rid, "a") == 1


def test_blobs_are_found_by_name_across_reviews(tmp_path):
    store = Store(tmp_path / "t.db")
    a, b, c = (store.create_review(t, "owner", [1]) for t in "abc")
    store.put_blob(a, "x", 1)
    store.put_blob(c, "x", {"y": 2})
    store.put_blob(b, "xx", 3)
    assert store.blobs_named("x") == {a: 1, c: {"y": 2}}


def test_stages_are_reset_all_or_none(tmp_path):
    """A review never has some of a run's stages: their names tell which run they are of."""
    store = Store(tmp_path / "t.db")
    rid = store.create_review("t", "owner", [1])
    store.reset_stages(rid, ["a", "b"])
    with pytest.raises(sqlite3.Error):
        store.reset_stages(rid, ["c", "c"])
    assert [s["name"] for s in store.list_stages(rid)] == ["a", "b"]
