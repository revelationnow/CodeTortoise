"""Who sees what of a review (spec 2026-12-27-issue-then-solution §4): a review is a draft until its creator shares it, and what the
AI and the rules found goes to its creator alone."""
import json
import re
import shutil
import sqlite3
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from helpers import make_app, make_services
from scripted_llm import ScriptedLlm
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_making import Inline, _login, answered
from test_guided_slides import MARKER, _tainted
from test_points import _served, _two

from codetortoise.board import About, AboutCl, AboutWhy, ClusterInfo, Overview
from codetortoise.guided.blobs import ASKED, BLOB, SCENES, STATE
from codetortoise.guided.model import GuidedRead
from codetortoise.llm import tortoise
from codetortoise.pipeline import run_review
from codetortoise.store import ANCHOR_KINDS, PUBLIC_KINDS, Store
from codetortoise.web import sharing

CREATORS = "Only the review's creator sees this."
OPEN_KEYS = {"path", "local", "label", "description", "depot", "file"}       # what the code and the changelists say themselves
FIXED = {"source_line", "sign"}                                              # marks go by the one, the other is of a diff


# ------------------------------------------------------------------ the word in all that is the creator's
def _planted(x, key="", where=()):
    """`x` with the marker in every sentence, whatever its field is called: a new one is in it without a word here."""
    if isinstance(x, dict):
        return {k: _planted(v, k, (*where, key)) for k, v in x.items()}
    if isinstance(x, list):
        return [_planted(v, key, where) for v in x]
    names = key == "name" and {"layers", "clusters", "cluster", "tree", "files"} & {*where}
    if not isinstance(x, str) or key in OPEN_KEYS | FIXED or names or "drift" in where or key == "drift":
        return x
    return f"{x} {MARKER}" if " " in x or key in ("title", "what", "effect", "check", "text", "why", "summary", "purpose") else x


def _plant(svc):
    """A review in which all that is its creator's holds the word, and one public thing of each kind that doesn't."""
    s = svc.store
    for key in s.blob_keys(1, ""):
        if key.startswith(("board", "story", "stories", "overview", "reading", "design_", "node_story")):
            s.put_blob(1, key, _planted(s.get_blob(1, key)))
    found = s.list_findings(1)
    assert found
    for f in found:
        f.title, f.summary, f.verdict_reason, f.explanation = (f"{x or ''} {MARKER}" for x in
                                                               (f.title, f.summary, f.verdict_reason, f.explanation))
        f.verdict, f.verify_steps = "hazard", [MARKER]
        for e in f.evidence:
            e.text += f" {MARKER}"
    s.put_findings(1, found)
    if (made := s.get_blob(1, BLOB)) is not None:
        read, scenes = _tainted(GuidedRead.model_validate(made))
        s.put_blob(1, BLOB, read)
        s.put_blob(1, SCENES, [x.model_dump(by_alias=True) for x in scenes])
        s.put_blob(1, ASKED, [{"cl": 101, "kind": "trigger", "about": MARKER, "points": [MARKER], "places": []}])
        s.put_blob(1, STATE, {"state": "ready", **(s.get_blob(1, STATE) or {}), "why": MARKER})
        s.mark_point(1, f"{MARKER}-fix", "fine", "owner", f"{MARKER} said", {}, s.stamps(1).get("read"))
        s.give_reason(1, "owner", f"{MARKER} unquoted", 103, "trigger", MARKER)
    s.set_mark(1, f"{MARKER}|check", "owner", "x")
    s.set_review_status(1, "done", "high")
    for st in s.list_stages(1):
        if st["name"] not in ("ingest", "swarm_read"):                       # they tell of the changelists alone
            s.set_stage(1, st["name"], "degraded", f"{MARKER} 3 findings")
    if (brief := s.get_brief(1)) is not None:
        s._exec("UPDATE briefs SET json=? WHERE review_id=1", (json.dumps({**_planted(brief), "overview": brief["overview"]}),))
    call = s._exec("INSERT INTO llm_calls(review_id, user, purpose, target, started_at, outcome, error) "
                   "VALUES(1,'owner',?,?,'2026-01-01','ok',?)", (f"{MARKER} purpose", MARKER, MARKER)).lastrowid
    s._exec("INSERT INTO llm_requests(call_id, review_id, seq, sent_at, truncated, repair, url, error) "
            "VALUES(?,1,1,'2026-01-01',0,0,?,?)", (call, MARKER, MARKER))
    svc.runner.ai_jobs[1] = [{"id": 1, "user": "owner", "kind": k, "target": MARKER, "status": "failed", "error": MARKER}
                             for k in ("finding", "story", "flow", "design", "mention", "new")]


def _talk(svc):
    """What people and the AI said before anyone else came: on what only the creator sees, and on a line."""
    s, line = svc.store, {"path": "//depot/x.c", "side": "new", "line": 1, "text": "int x;"}
    hidden = [s.add_comment(1, "owner", f"{MARKER} on it", k, {"id": MARKER, "key": MARKER, "title": MARKER, "kind": MARKER})
              for k in sorted(ANCHOR_KINDS - PUBLIC_KINDS)]
    for c in hidden[:]:
        hidden.append(s.add_comment(1, tortoise.AUTHOR, f"{MARKER} says the AI", c["anchor_kind"], {}, c["id"]))
    seen = s.add_comment(1, "owner", "Look here.", "line", {**line, "question": f"{MARKER} asked"})
    return [c["id"] for c in hidden], seen["id"]


def _server(open_, answer=None):  # noqa: F811
    """The demo with its guided read, by a server with both models."""
    svc = open_(answer or _two())
    svc.llm = None
    _served(svc, Inline)
    svc.llm = ScriptedLlm(lambda system, user: {"action": "answer", "text": "It is so.", "cites": ["N1"]}, "small")
    return svc


# ------------------------------------------------------------------ every route of the app
BODIES = {
    ("PUT", "/api/reviews/{rid}/points/{key}"): {"state": "fine", "text": ""},
    ("PUT", "/api/reviews/{rid}/reasons/{cl}"): {"text": "Because."},
    ("PUT", "/api/reviews/{rid}/design-context"): {"notes": "x"},
    ("POST", "/api/reviews/{rid}/checks/marks"): {"keys": ["k"]},
    ("POST", "/api/reviews/{rid}/checks/unmarks"): {"keys": ["k"]},
    ("PATCH", "/api/reviews/{rid}/findings/{fid}"): {"state": "ack"},
    ("POST", "/api/reviews/{rid}/explain"): {"kind": "finding", "target": "F1"},
    ("POST", "/api/reviews/{rid}/design/{part}/rewrite"): {"instruction": ""},
    ("POST", "/api/reviews/{rid}/design/{part}/pin"): {"pinned": True},
    ("PUT", "/api/reviews/{rid}/ai/budget"): {"budget": 5},
    ("PUT", "/api/reviews/{rid}/ai/rounds"): {"rounds": 5},
    ("POST", "/api/reviews/{rid}/comments"): {"body": "Hm.", "anchor_kind": "review", "anchor": {}},
    ("PATCH", "/api/comments/{cid}"): {"resolved": True},
    ("POST", "/api/reviews/{rid}/cls/{cl}/swarm/post"): {"text": "x", "swarm": 1},
}


def _calls(svc, cids):
    """Every request that the app's own routes take on a review or a comment, once for each thing in the address and each part of
    the query. A route, a part of an address or a body that is new has to be told here what to be tried with."""
    s, out = svc.store, []
    board = next(iter(s.get_blob(1, k) for k in s.blob_keys(1, "board")), {"nodes": [{"id": "N1"}], "flows": [{"id": "C1"}]})
    file = s.get_blob(1, "changed_files")[0]["depot"]
    clusters = [k.removeprefix("board:") for k in s.blob_keys(1, "board:")] or ["C1"]
    key = next(iter(s.get_blob(1, "reading")["checks"]), {"key": "k"})["key"] if s.has_blob(1, "reading") else "k"
    values = {"rid": [1], "cid": cids, "cl": [101], "key": [key, f"{MARKER}-fix"], "sid": ["S1", "S99"], "part": ["verdict"],
              "fid": ["F1"], "nid": [board["nodes"][0]["id"]], "kind": ["story", "check", "file", "batch"]}
    flow = (board["flows"] or [{"id": "C1"}])[0]["id"]
    query = {"fresh": "true", "cluster": clusters[0], "node": board["nodes"][0]["id"], "flow": flow, "finding": "F1", "limit": "5",
             "callers": "3", "callees": "3", "path": file, "side": "before", "functions": "true", "call": "1", "answers": ""}
    for r in svc.app.routes:
        if "{rid}" not in r.path and "{cid}" not in r.path:
            continue
        urls = [r.path]
        for part in re.findall(r"\{[^}]+\}", r.path):
            urls = [u.replace(part, quote(str(v))) for u in urls for v in values[part.strip("{}").partition(":")[0]]
                    if ":path" in part or "/" not in str(v)]
        asks = {q.name: q.field_info.is_required() for q in r.dependant.query_params}
        must = {q: query[q] for q in asks if asks[q]}
        for method in sorted(r.methods):
            body = BODIES[method, r.path] if r.body_field is not None else None
            out += [(method, r.path, u, {**must, **more}, body) for u in dict.fromkeys(urls)
                    for more in ({}, *({q: query[q]} for q in asks if not asks[q]))]
    assert len({(m, p) for m, p, *_ in out}) > 45
    return sorted(out, key=lambda c: (c[0] != "GET", c[0] == "DELETE", "rerun" in c[1]))       # what changes something comes last


def _told(client, calls):
    """What each of them answers, headers too, with the list of reviews."""
    out = [("GET", "/api/reviews", client.get("/api/reviews"))]
    out += [(m, p, client.request(m, u, params=q, json=b)) for m, p, u, q, b in calls]
    return [(m, p, r.status_code, r.content.decode("utf-8", "replace") + str(r.headers)) for m, p, r in out]


def _leaks(told):
    return sorted({(m, p) for m, p, _, text in told if MARKER in text})


THE_CREATORS = {("GET", "/api/reviews/{rid}" + p) for p in (
    "", "/events", "/reading", "/board", "/stories", "/stories/{sid}", "/findings", "/comments", "/ai", "/ai/calls", "/slides")}


def test_no_answer_to_a_reviewer_holds_a_word_of_the_creators(open_):  # noqa: F811
    svc = _server(open_)
    _plant(svc)
    hidden, seen = _talk(svc)
    calls = _calls(svc, [*hidden, seen])
    svc.store.set_cl_swarm(1, 101, {"id": 9, "url": "http://swarm/reviews/9"})
    posts = svc.owner.get("/api/reviews/1/cls/101/swarm/summary").json()["text"]       # everybody in Swarm reads it
    assert posts and MARKER not in posts
    mine = _told(svc.owner, [c for c in calls if c[0] == "GET"])
    assert THE_CREATORS <= {*_leaks(mine)}
    asked = len(svc.llm.prompts), len(svc.big.prompts)
    told = _told(svc.bob, calls)
    assert _leaks(told) == []
    assert not any(MARKER in p for p in svc.llm.prompts[asked[0]:] + svc.big.prompts[asked[1]:])
    ok = {p for m, p, code, _ in told if code == 200 and m == "GET"}
    assert {"/api/reviews/{rid}" + p for p in ("", "/slides", "/board", "/files", "/file", "/source", "/names", "/comments", "/ai",
                                               "/events", "/nodes/{nid}/neighbours", "/ticks", "/drift", "/design-context")} <= ok
    [row], [own] = (c.get("/api/reviews").json() for c in (svc.bob, svc.owner))                # these two are no sentences
    assert (row["risk"], row["headline"]) == (None, None) and own["risk"] == "high" and own["headline"]["text"]


@pytest.mark.parametrize("why", ["without_ai", "guided_read", "changes"])
def test_nor_in_a_review_without_ai_or_without_an_explanation(open_, fx, why):  # noqa: F811
    """Such a review is open to everybody when it is made."""
    svc = open_(None if why != "guided_read" else answered)
    svc.cfg.analysis.guided_read = why != "guided_read"
    svc.cfg.analysis.without_ai = "changes" if why == "changes" else "full"
    svc.runner = Inline(svc)
    svc.app = make_app(svc, svc.runner)
    svc.owner, svc.bob = _login(svc.app, "owner"), _login(svc.app, "bob")
    svc.runner.submit_review = lambda rid, fresh=False: None
    rid = svc.owner.post("/api/reviews", json={"cls": [101]}).json()["id"]
    assert svc.store.get_review(rid)["shared_at"] and svc.bob.get(f"/api/reviews/{rid}").status_code == 200
    svc.store._exec("DELETE FROM reviews WHERE id=?", (rid,))
    if why == "changes":
        run_review(1, svc, mode="changes")
        assert svc.bob.get("/api/reviews/1/files").json() and svc.bob.get("/api/reviews/1").json()["mode"] == "changes"
    else:
        _plant(svc)
    hidden, seen = _talk(svc)
    calls = [c for c in _calls(svc, [*hidden, seen]) if "swarm" not in c[1] and "rerun" not in c[1]]
    assert _leaks(_told(svc.owner, [c for c in calls if c[0] == "GET"])) and _leaks(_told(svc.bob, calls)) == []


def test_a_split_review_tells_a_reviewer_its_parts_and_no_more():
    about = About(intent=MARKER, why=[AboutWhy(severity="high", text=MARKER, finding="F1")],
                  cls=[AboutCl(cl=7, user="ann", description="Say so", file_count=1)])
    parts = [ClusterInfo(id="C1", name="uart", risk="high", findings=3, flows=2, finding_ids=[MARKER], nodes=["N2"]),
             ClusterInfo(id="C2", name="hal", files=["//d/b.c"], nodes=["N1"])]
    got = sharing.for_reviewer("overview", Overview(about=about, clusters=parts, totals={"files": 2, "findings": 3, "flows": 2,
                                                                                         "new": 1}).model_dump())
    assert MARKER not in json.dumps(got) and got["totals"] == {"files": 2, "findings": 0, "flows": 0}
    assert [(c["id"], c["risk"], c["findings"], c["flows"], c["nodes"]) for c in got["clusters"]] == [
        ("C2", None, 0, 0, ["N1"]), ("C1", None, 0, 0, ["N2"])]                    # not in the order of their risk
    assert got["about"]["cls"][0]["description"] == "Say so"


def _with_new(x):
    """An answer with a field that nobody listed, in every object of it."""
    if isinstance(x, dict):
        return {**{k: _with_new(v) for k, v in x.items()}, "new": {"said": MARKER}}
    return [_with_new(v) for v in x] if isinstance(x, list) else x


def test_a_field_that_nobody_listed_is_left_out(open_):  # noqa: F811
    svc = _server(open_)
    _say(svc.owner, "@tortoise is it so?", "line", {"path": "//d/x.c", "side": "new", "line": 1})
    at = {"reviews": "", "review": "/1", "ticks": "/1/ticks", "reading": "/1/reading", "board": "/1/board", "stories": "/1/stories",
          "story": "/1/stories/S1", "names": "/1/names", "design-context": "/1/design-context", "ai": "/1/ai",
          "comments": "/1/comments", "neighbours": f"/1/nodes/{svc.store.get_blob(1, 'board')['nodes'][0]['id']}/neighbours"}
    whole = {k: svc.owner.get("/api/reviews" + u).json() for k, u in at.items()}
    whole |= {"events": whole["review"], "locate": {"cluster": "C1", "story": "S1"},
              "overview": Overview(about=About(intent="x"), clusters=[ClusterInfo(id="C1", name="a")]).model_dump()}
    assert whole.keys() == sharing.SHAPES.keys()
    for kind, answer in whole.items():
        more = _with_new(answer)
        assert MARKER in json.dumps(more) and MARKER not in json.dumps(sharing.for_reviewer(kind, more)), kind


def test_a_route_that_nobody_listed_is_the_creators(open_):  # noqa: F811
    """What a reviewer may ask for is a list, and every route of the app that isn't on it says whose its answer is."""
    svc = _server(open_)
    c = svc.store.add_comment(1, "owner", "Look here.", "review", {})
    there = _calls(svc, [c["id"]])
    assert {(m, p) for m, p, *_ in there} >= sharing.ROUTES
    for method, path, url, query, body in there:
        r = svc.bob.request(method, url, params=query, json=body) if (method, path) not in sharing.ROUTES else None
        assert r is None or (r.status_code, r.json()["detail"]) == (403, CREATORS), (method, path)
    for url in ("locate?finding=F1", "locate?finding=F99"):
        assert svc.bob.get(f"/api/reviews/1/{url}").json() == {"detail": CREATORS}
    for kind in ("finding", "story", "flow"):
        assert svc.bob.post("/api/reviews/1/explain", json={"kind": kind, "target": "F99"}).json() == {"detail": CREATORS}
    for kind in ("story", "check"):
        assert svc.bob.put(f"/api/reviews/1/ticks/{kind}/x").json() == {"detail": CREATORS}


# ------------------------------------------------------------------ a draft
def test_a_draft_is_its_creators_until_it_is_shared(open_):  # noqa: F811
    svc = _server(open_)
    svc.runner.submit_review = lambda rid, fresh=False: None
    made = svc.owner.post("/api/reviews", json={"cls": [101]}).json()
    assert made["shared_at"] is None
    svc.store._exec("UPDATE reviews SET shared_at=NULL")
    cid = svc.store.add_comment(1, "bob", "Hm.", "review", {})["id"]
    calls = _calls(svc, [cid])
    before = svc.store.list_comments(1)
    for method, path, url, query, body in calls:
        r = svc.bob.request(method, url, params=query, json=body)
        assert (r.status_code, r.json()) == (403, {"detail": "Not shared yet", "creator": "owner"}), (method, path)
    assert svc.store.list_comments(1) == before
    rows = svc.bob.get("/api/reviews").json()
    assert [r["id"] for r in rows] == [made["id"], 1]
    assert {(r["shared_at"], r["risk"], r["headline"]) for r in rows} == {(None, None, None)}
    assert TestClient(svc.app).get("/api/reviews/1").status_code == 401
    assert svc.owner.get("/api/reviews/1").json()["review"]["shared_at"] is None
    since = svc.owner.post("/api/reviews/1/share").json()["shared_at"]
    assert since and svc.owner.post("/api/reviews/1/share").json() == {"shared_at": since}
    assert svc.bob.get("/api/reviews/1").status_code == svc.bob.get("/api/reviews/1/slides").status_code == 200
    assert svc.bob.post(f"/api/reviews/{made['id']}/share").json()["detail"] == "Not shared yet"


def test_a_rerun_leaves_a_shared_review_open_and_a_draft_closed(open_):  # noqa: F811
    svc = _server(open_)
    svc.strong, big = None, svc.strong
    run_review(1, svc)
    svc.strong = big
    assert svc.bob.get("/api/reviews/1").status_code == 200
    svc.store._exec("UPDATE reviews SET shared_at=NULL")
    run_review(1, svc, mode="changes")
    assert svc.bob.get("/api/reviews/1").status_code == 403


# ------------------------------------------------------------------ what was said on what only the creator sees
def _say(client, body, kind="line", anchor=None, parent=None):
    said = {"body": body, "anchor_kind": kind, "anchor": anchor or {}, "parent_id": parent}
    return client.post("/api/reviews/1/comments", json=said)


def test_a_thread_of_before_stays_without_what_it_was_on(open_):  # noqa: F811
    svc = _server(open_)
    svc.store._exec("UPDATE reviews SET findings_open=1")
    f = svc.store.list_findings(1)[0]
    on = {"kind": f.kind, "title": f.title}
    old = _say(svc.bob, "Is it so?", "finding", on).json()
    assert (old["anchor_kind"], old["anchor"]) == ("finding", on)
    ai = svc.store.add_comment(1, tortoise.AUTHOR, f"{MARKER} it is", "finding", on, old["id"])
    line = _say(svc.bob, "And here?", "line", {"path": "//d/x.c", "side": "new", "line": 1, "question": MARKER}).json()
    svc.store.add_comment(1, tortoise.AUTHOR, f"{MARKER} here", "line", {}, line["id"])
    assert MARKER in svc.bob.get("/api/reviews/1/comments").text                  # as it was, until the next run
    svc.store.start_run(1, ["ingest"], [], {})
    svc.store.set_review_status(1, "done")
    new = _say(svc.owner, "Mine alone", "finding", on).json()
    kinds = ["check", "story", "point"]
    assert [_say(svc.owner, "x", k, on).json()["anchor_kind"] for k in kinds] == kinds
    reply = _say(svc.bob, "I still think so.", parent=old["id"])
    assert reply.status_code == 200 and (reply.json()["anchor_kind"], reply.json()["anchor"]) == ("hidden", {})
    got = svc.bob.get("/api/reviews/1/comments").json()
    assert [(c["id"], c["body"], c["anchor_kind"], c["anchor"]) for c in got] == [
        (old["id"], "Is it so?", "hidden", {}), (line["id"], "And here?", "line", {"path": "//d/x.c", "side": "new", "line": 1}),
        (reply.json()["id"], "I still think so.", "hidden", {})]
    asked = len(svc.llm.prompts)
    assert _say(svc.bob, "@tortoise is it?", parent=old["id"]).status_code == 409 and len(svc.llm.prompts) == asked
    # one that they can't see answers as one that isn't there, whatever is done with it
    for cid in (new["id"], ai["id"], 9999):
        assert _say(svc.bob, "Hm.", parent=cid).json() == {"detail": "bad parent_id"}
        assert svc.bob.patch(f"/api/comments/{cid}", json={"resolved": True}).json() == {"detail": "comment not found"}
        assert svc.bob.delete(f"/api/comments/{cid}").json() == {"detail": "comment not found"}
    for title in (f.title, "no such finding"):
        assert _say(svc.bob, "Hm.", "finding", {**on, "title": title}).json() == {"detail": CREATORS}
    assert svc.bob.delete(f"/api/comments/{line['id']}").json() == {"ok": True}    # an answer kept from them is no news to them
    assert len(svc.owner.get("/api/reviews/1/comments").json()) == 7


# ------------------------------------------------------------------ what the AI is told
@pytest.mark.parametrize("who", ["bob", "owner"])
def test_a_question_that_everybody_reads_is_asked_without_findings(open_, who):  # noqa: F811
    svc = _server(open_)
    _plant(svc)
    client, path = getattr(svc, who), svc.store.get_blob(1, "changed_files")[0]["depot"]
    fn = next(n for n in svc.store.get_blob(1, "board")["nodes"] if n["kind"] == "function")
    topic = {"key": "slide-" + "0" * 20, "title": "Uart", "text": "The issue"}
    kinds = {"line": {"path": path, "side": "new", "line": 17}, "file": {"path": path}, "function": {"key": fn["key"]},
             "review": {}, "batch": topic, "scene": {"key": topic["key"], "act": "now", "step": 0, "text": "It fills"}}
    assert kinds.keys() == PUBLIC_KINDS
    for kind, anchor in kinds.items():
        assert _say(client, "@tortoise why?", kind, anchor).status_code == 200
    assert client.post("/api/reviews/1/explain", json={"kind": "file", "target": path}).status_code == 202
    assert len(svc.llm.prompts) == 7 and not any(MARKER in p or "FINDING" in p for p in svc.llm.prompts)
    if who == "owner":                                     # where they alone see the answer, it is told
        f = svc.store.list_findings(1)[0]
        _say(client, "@tortoise why?", "finding", {"kind": f.kind, "title": f.title})
        assert MARKER in svc.llm.prompts[-1]


def test_what_is_explained_for_good_rests_on_no_finding(open_):  # noqa: F811
    svc = _server(open_)
    for f in (found := svc.store.list_findings(1)):
        f.title, f.summary = f"{MARKER} {f.title}", MARKER
    svc.store.put_findings(1, found)
    flow = svc.store.get_blob(1, "board")["flows"][0]["id"]
    for kind, target in (("flow", flow), ("story", "S1")):
        svc.owner.post("/api/reviews/1/explain", json={"kind": kind, "target": target})
    assert len(svc.llm.prompts) == 2 and not any(MARKER in p for p in svc.llm.prompts)


# ------------------------------------------------------------------ a database from before
BEFORE = Path(__file__).parent / "before_sharing.sql"


def test_reviews_of_before_stay_open_and_as_they_were_until_they_run_again(fx, reviewed, tmp_path):  # noqa: F811
    """`before_sharing.sql` is the schema that the version before this one made."""
    d = tmp_path / "data"
    shutil.copytree(reviewed, d)
    [path] = d.glob("tortoise.db")
    old, now = sqlite3.connect(tmp_path / "old.db"), sqlite3.connect(path)
    old.executescript(BEFORE.read_text())
    for (table,) in old.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
        cols = [r[1] for r in old.execute(f"PRAGMA table_info({table})")]
        rows = now.execute(f"SELECT {', '.join(cols)} FROM {table}").fetchall()
        old.execute(f"DELETE FROM {table}")
        old.executemany(f"INSERT INTO {table}({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})", rows)
    title = now.execute("SELECT kind, title FROM findings").fetchone()
    old.execute("INSERT INTO comments(review_id, author, body, anchor_kind, anchor_json, resolved, created_at) "
                "VALUES(1,'bob','Is it so?','finding',?,0,'2026-01-01')", (json.dumps({"kind": title[0], "title": title[1]}),))
    old.commit()
    old.close()
    now.close()
    for left in d.glob("*.db*"):
        left.unlink()
    shutil.move(tmp_path / "old.db", path)
    svc = make_services(fx, d)
    svc.app = make_app(svc, Inline(svc))
    owner, bob = _login(svc.app, "owner"), _login(svc.app, "bob")
    r = svc.store.get_review(1)
    assert r["shared_at"] and r["findings_open"] is True
    parts = "findings reading board stories stories/S1 comments names checks/marks"
    for u in ("", *("/1/" + p for p in parts.split())):
        mine, his = (c.get("/api/reviews" + u) for c in (owner, bob))
        assert his.status_code == 200 and his.json() == mine.json(), u
    key = bob.get("/api/reviews/1/reading").json()["checks"][0]["key"]
    assert bob.put(f"/api/reviews/1/ticks/check/{key}").status_code == 200
    run_review(1, svc)
    assert svc.store.get_review(1)["findings_open"] is False
    assert bob.get("/api/reviews/1/findings").json() == {"detail": CREATORS}
    [c] = bob.get("/api/reviews/1/comments").json()
    assert (c["body"], c["anchor_kind"], c["anchor"]) == ("Is it so?", "hidden", {})
    assert owner.get("/api/reviews/1/findings").status_code == 200
    Store(path)                                            # opened again, it opens nothing again
    assert svc.store.get_review(1)["findings_open"] is False


def test_what_is_listed_comes_whole(open_, monkeypatch):  # noqa: F811
    """A field listed as plain that holds fields of its own comes as nothing, which would leave a hole in a reviewer's page."""
    svc = _server(open_)
    swarm = {"id": 9, "state": "needsReview", "state_label": "Needs review", "author": "ann", "votes": {"ann": 1}, "url": "http://swarm/reviews/9"}
    svc.store.set_cl_swarm(1, 101, swarm)
    svc.store.share(1)
    holes, real = [], sharing._only

    def only(x, shape):
        if shape is sharing.PLAIN and any(isinstance(v, dict) for v in (x if isinstance(x, list) else [x])):
            holes.append(x)
        return real(x, shape)
    monkeypatch.setattr(sharing, "_only", only)
    assert {code for *_, code, _ in _told(svc.bob, [c for c in _calls(svc, [1]) if c[0] == "GET"])} >= {200}
    assert holes == []
    assert next(c for c in svc.bob.get("/api/reviews/1").json()["cls"] if c["cl"] == 101)["swarm"] == swarm
