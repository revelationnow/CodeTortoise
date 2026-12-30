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

from codetortoise import pipeline
from codetortoise.board import About, AboutCl, AboutWhy, ClusterInfo, Overview
from codetortoise.detectors.base import renumber
from codetortoise.guided.blobs import ASKED, BLOB, SCENES, STATE
from codetortoise.guided.callers import Callers
from codetortoise.guided.model import GuidedRead
from codetortoise.guided.slides import SlidesView
from codetortoise.llm import tortoise
from codetortoise.pipeline import run_review
from codetortoise.store import ANCHOR_KINDS, PUBLIC_KINDS, Store
from codetortoise.web import app as web
from codetortoise.web import sharing

CREATORS = "Only the review's creator sees this."
CLOSED = "This discussion is closed, since only the creator sees what it is on."
KEPT = "This discussion is closed, so what was written in it stays as it is."
KEPT_FOR_CREATOR = "Reviewers can read this comment, so it stays as it is. A reply under it is yours alone."
OPEN_KEYS = {"path", "local", "label", "description", "depot", "file"}       # what the code and the changelists say themselves
FIXED = {"source_line", "sign"}                                              # marks go by the one, the other is of a diff


# ------------------------------------------------------------------ the word in all that is the creator's
def _planted(x, key="", where=()):
    """`x` with the marker in every sentence, whatever its field is called: a new one is in it without a word here."""
    if isinstance(x, dict):
        return {k: _planted(v, k, (*where, key)) for k, v in x.items()}
    if isinstance(x, list):
        return [_planted(v, key, where) for v in x]
    names = key in ("name", "told") and {"layers", "clusters", "cluster", "tree", "files"} & {*where}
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
    _old_talk(svc)
    return [c["id"] for c in hidden], seen["id"]


def _old_talk(svc):
    """What was said before the review's last run, while everybody saw what it found, and since."""
    read = svc.store.get_blob(1, BLOB)
    s, key = svc.store, svc.owner.get("/api/reviews/1/slides").json()["batches"][0]["key"] if read else "slide-" + "0" * 20
    on = {"batch": {"key": key, "title": "Uart", "text": f"{MARKER} can the caller overflow?"},
          "scene": {"key": key, "act": "now", "step": 0, "text": f"{MARKER} it overflows"}}
    begun = {k: s.add_comment(1, who, f"It is the {k}.", k, on.get(k, {"id": MARKER, "title": MARKER}))["id"]
             for k, who in (("batch", "owner"), ("scene", "bob"), ("finding", "bob"))}
    s._exec(f"UPDATE comments SET was_open=1 WHERE id IN ({', '.join(map(str, begun.values()))})")
    for k, of in begun.items():                            # each answer keeps what its thread is on, as the first comment has it
        said = f"{MARKER} is real" if k == "finding" else "I looked."
        for who, ai in (("owner", None), (tortoise.AUTHOR, {"pending": False})):
            c = s.add_comment(1, who, said, k, s.get_comment(of)["anchor"], of)
            if ai:
                s.set_ai_reply(c["id"], said, ai)
            s.add_comment(1, who, said, k, c["anchor"], c["id"])          # and an answer to an answer
    return begun


def _server(open_, answer=None):  # noqa: F811
    """The demo with its guided read, by a server with both models."""
    svc = open_(answer or _two())
    svc.llm = None
    _served(svc, Inline)
    svc.llm = ScriptedLlm(lambda system, user: {"action": "answer", "text": "It is so.", "cites": ["N1"]}, "small")
    return svc


# ------------------------------------------------------------------ every route of the app
@pytest.fixture(autouse=True)
def _no_page_stays_open(monkeypatch):
    """A stream of events for a page that is left open says how things stand, and ends."""
    monkeypatch.setattr(web, "FOLLOWS", 0.0)


COMMENTS = "/api/reviews/{rid}/comments"
BODIES = {
    ("PUT", "/api/reviews/{rid}/points/{key}"): {"state": "fine", "text": ""},
    ("PUT", "/api/reviews/{rid}/reasons/{cl}"): {"text": "Because."},
    ("PUT", "/api/reviews/{rid}/scenes/{key}"): {"do": "remove"},
    ("POST", "/api/reviews/{rid}/scenes/{key}/redraw"): {"wish": "Slower."},
    ("PUT", "/api/reviews/{rid}/texts/{batch}/{topic}"): {"do": "show", "tag": "x"},
    ("PUT", "/api/reviews/{rid}/texts/{batch}/{topic}/words"): {"title": "A title", "text": "A text.", "tag": "x"},
    ("POST", "/api/reviews/{rid}/texts/{batch}/{topic}/rewrite"): {"wish": "Slower.", "tag": "x"},
    ("PUT", "/api/reviews/{rid}/design-context"): {"notes": "x"},
    ("POST", "/api/reviews/{rid}/checks/marks"): {"keys": ["k"]},
    ("POST", "/api/reviews/{rid}/checks/unmarks"): {"keys": ["k"]},
    ("PATCH", "/api/reviews/{rid}/findings/{fid}"): {"state": "ack"},
    ("POST", "/api/reviews/{rid}/explain"): {"kind": "finding", "target": "F1"},
    ("POST", "/api/reviews/{rid}/design/{part}/rewrite"): {"instruction": ""},
    ("POST", "/api/reviews/{rid}/design/{part}/pin"): {"pinned": True},
    ("PUT", "/api/reviews/{rid}/ai/budget"): {"budget": 5},
    ("PUT", "/api/reviews/{rid}/ai/rounds"): {"rounds": 5},
    ("POST", COMMENTS): {"body": "Hm.", "anchor_kind": "review", "anchor": {}},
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
    values = {"rid": [1], "cid": cids, "cl": [101], "batch": ["B1"], "topic": ["issue"], "key": [key, f"{MARKER}-fix"],
              "sid": ["S1", "S99"], "part": ["verdict"], "fid": ["F1"], "nid": [board["nodes"][0]["id"]],
              "kind": ["story", "check", "file", "batch"]}
    flow = (board["flows"] or [{"id": "C1"}])[0]["id"]
    query = {"fresh": "true", "cluster": clusters[0], "node": board["nodes"][0]["id"], "flow": flow, "finding": "F1", "limit": "5",
             "callers": "3", "as": "reviewer", "callees": "3", "was": "", "follow": "true",
             "path": file, "side": "before", "functions": "true", "call": "1",
             "answers": "", "kind": "trigger", "about": "", "point": "point-x"}
    for r in svc.app.routes:
        if "{rid}" not in r.path and "{cid}" not in r.path:
            continue
        urls = [r.path]
        for part in re.findall(r"\{[^}]+\}", r.path):
            urls = [u.replace(part, quote(str(v))) for u in urls for v in values[part.strip("{}").partition(":")[0]]
                    if ":path" in part or "/" not in str(v)]
        asks = {q.alias: q.field_info.is_required() for q in r.dependant.query_params}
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
    assert posts and MARKER.lower() not in posts.lower()
    mine = _told(svc.owner, [c for c in calls if c[0] == "GET"])
    assert THE_CREATORS <= {*_leaks(mine)}
    asked = len(svc.llm.prompts), len(svc.big.prompts)
    old = [c["id"] for c in svc.store.list_comments(1) if c["was_open"]]            # on a batch, a scene and a finding
    ask = {**BODIES["POST", COMMENTS], "body": "@tortoise why?"}
    asks = [("POST", COMMENTS, "/api/reviews/1/comments", {}, {**ask, "parent_id": c}) for c in old]
    told = _told(svc.bob, [*asks, *calls])
    assert _leaks(told) == []
    assert [code for *_, code, _ in told[1:4]] == [200, 200, 409] and len(svc.llm.prompts) >= asked[0] + 2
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
    assert [(c["name"], c["risk"], c["findings"], c["flows"], c["nodes"]) for c in got["clusters"]] == [
        ("hal", None, 0, 0, ["N1"]), ("uart", None, 0, 0, ["N2"])]                 # not in the order of their risk
    assert got["about"]["cls"][0]["description"] == "Say so"


def test_what_a_reviewer_gets_in_a_row_stands_in_no_order_of_the_creators():
    """Nodes are stored as the flows come, and links by the parts' ids: both the riskiest first."""
    node = {"id": "", "home": None}
    b = {"nodes": [{**node, "id": i} for i in ("N10", "N3", "N2")], "flows": [], "cluster": None}
    assert [n["id"] for n in sharing.for_reviewer("board", b)["nodes"]] == ["N2", "N3", "N10"]
    links = [{"src": "C1", "dst": "C2"}, {"src": "C2", "dst": "C1"}, {"src": "C2", "dst": "C3"}]
    got = sharing.for_reviewer("overview", {"clusters": [], "links": links}, {"C1": "pz", "C2": "pa", "C3": "pb"})["links"]
    assert [(k["src"], k["dst"]) for k in got] == [("pa", "pb"), ("pa", "pz"), ("pz", "pa")]


def _with_new(x):
    """An answer with a field that nobody listed, in every object of it."""
    if isinstance(x, dict):
        return {**{k: _with_new(v) for k, v in x.items()}, "new": {"said": MARKER}}
    return [_with_new(v) for v in x] if isinstance(x, list) else x


def test_a_field_that_nobody_listed_is_left_out(open_):  # noqa: F811
    svc = _server(open_)
    _say(svc.owner, "@tortoise is it so?", "line", {"path": "//d/x.c", "side": "new", "line": 1})
    path = svc.store.get_blob(1, "changed_files")[0]["depot"]
    at = {"reviews": "", "review": "/1", "ticks": "/1/ticks", "reading": "/1/reading", "board": "/1/board", "names": "/1/names",
          "design-context": "/1/design-context", "ai": "/1/ai", "drift": "/1/drift", "files": "/1/files",
          "file": f"/1/file?path={path}&functions=true", "source": f"/1/source?path={path}",
          "comments": "/1/comments", "neighbours": f"/1/nodes/{svc.store.get_blob(1, 'board')['nodes'][0]['id']}/neighbours"}
    whole = {k: svc.owner.get("/api/reviews" + u).json() for k, u in at.items()}
    whole["drift"] = whole["drift"] or [{"text": "x", "files": [], "kind": "behind", "severity": "warn"}]
    whole |= {"events": whole["review"], "explain": whole["ai"]["jobs"][0], "locate": {"cluster": "C1", "story": "S1"},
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
def test_a_creator_sees_the_very_bytes_that_a_reviewer_gets(open_):  # noqa: F811
    """ "See what reviewers see" asks the server for them, so that the two can't differ. Nobody becomes a creator by asking."""
    svc = _server(open_)
    key = next(p["key"] for b in svc.owner.get("/api/reviews/1/slides").json()["batches"] for p in b["points"])
    _say(svc.owner, "Mine alone", "point", {"key": key, "title": "Uart", "text": MARKER})
    _say(svc.bob, "Why 64?", "line", {"path": "//d/x.c", "side": "new", "line": 1, "question": MARKER})
    _old_talk(svc)
    for what in ("slides", "comments"):
        mine, seen, his = (c.get(f"/api/reviews/1/{what}{q}") for c, q in (
            (svc.owner, ""), (svc.owner, "?as=reviewer"), (svc.bob, "")))
        assert seen.content == his.content != mine.content and seen.is_success, what
        assert svc.bob.get(f"/api/reviews/1/{what}?as=reviewer").content == his.content
        assert svc.bob.get(f"/api/reviews/1/{what}?as=creator").status_code == 422
    assert seen.json() and MARKER not in seen.text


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
        assert (r.status_code, r.json()) == (403, {"detail": "Not shared", "creator": "owner"}), (method, path)
    assert svc.store.list_comments(1) == before
    rows = svc.bob.get("/api/reviews").json()
    assert [r["id"] for r in rows] == [made["id"], 1]
    assert {(r["shared_at"], r["risk"], r["headline"]) for r in rows} == {(None, None, None)}
    assert TestClient(svc.app).get("/api/reviews/1").status_code == 401
    assert svc.owner.get("/api/reviews/1").json()["review"]["shared_at"] is None
    since = svc.owner.post("/api/reviews/1/share").json()["shared_at"]
    assert since and svc.owner.post("/api/reviews/1/share").json() == {"shared_at": since}
    assert svc.bob.get("/api/reviews/1").status_code == svc.bob.get("/api/reviews/1/slides").status_code == 200
    assert svc.bob.post(f"/api/reviews/{made['id']}/share").json()["detail"] == "Not shared"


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
    since = _say(svc.owner, "It is real, I fix it.", parent=old["id"]).json()        # what is written there now is the creator's
    svc.owner.patch(f"/api/comments/{old['id']}", json={"resolved": True})
    kinds = ["check", "story", "point"]
    at = {"point": {"key": "point-" + "0" * 20, "title": "Uart", "text": MARKER}}
    assert [_say(svc.owner, "x", k, at.get(k, on)).json()["anchor_kind"] for k in kinds] == kinds
    assert _say(svc.owner, "x", "point", on).status_code == 422                    # it names no point
    got = svc.bob.get("/api/reviews/1/comments").json()
    assert [(c["id"], c["body"], c["anchor_kind"], c["anchor"], c.get("resolved")) for c in got] == [
        (old["id"], "Is it so?", "hidden", {}, None),              # nor that it is resolved, which says what became of the finding
        (line["id"], "And here?", "line", {"path": "//d/x.c", "side": "new", "line": 1}, False)]
    asked, n = len(svc.llm.prompts), len(svc.store.list_comments(1))
    for r in (_say(svc.bob, "I still think so.", parent=old["id"]), _say(svc.bob, "@tortoise is it?", parent=old["id"]),
              *(svc.bob.patch(f"/api/comments/{old['id']}", json={"resolved": on_, **more}) for on_ in (True, False)
                for more in ({}, {"body": "Never mind."}))):
        assert (r.status_code, r.json()) == (409, {"detail": CLOSED})
    assert (len(svc.llm.prompts), len(svc.store.list_comments(1))) == (asked, n)
    assert svc.store.get_comment(old["id"])["resolved"] is True and svc.store.get_comment(old["id"])["body"] == "Is it so?"
    r = svc.bob.patch(f"/api/comments/{old['id']}", json={"body": "Is it really so?"})
    assert (r.status_code, r.json()) == (409, {"detail": KEPT}) and svc.store.get_comment(old["id"])["body"] == "Is it so?"
    # one that they can't see answers as one that isn't there, whatever is done with it
    for cid in (new["id"], ai["id"], since["id"], 9999):
        assert _say(svc.bob, "Hm.", parent=cid).json() == {"detail": "bad parent_id"}
        assert svc.bob.patch(f"/api/comments/{cid}", json={"resolved": True}).json() == {"detail": "comment not found"}
        assert svc.bob.delete(f"/api/comments/{cid}").json() == {"detail": "comment not found"}
    for title in (f.title, "no such finding"):
        assert _say(svc.bob, "Hm.", "finding", {**on, "title": title}).json() == {"detail": CREATORS}
    assert svc.bob.delete(f"/api/comments/{line['id']}").json() == {"ok": True}    # an answer kept from them is no news to them
    # what the creator wrote there since isn't bob's to lose, nor to hear of: their own words go, and the creator's stay
    assert svc.bob.delete(f"/api/comments/{old['id']}").json() == {"ok": True}
    assert svc.bob.get("/api/reviews/1/comments").json() == []
    assert svc.bob.delete(f"/api/comments/{old['id']}").json() == {"detail": "comment not found"}
    kept = {c["id"]: c["body"] for c in svc.owner.get("/api/reviews/1/comments").json()}
    assert kept[old["id"]] == "Deleted by its author." and kept[since["id"]] == "It is real, I fix it." and len(kept) == 7


def test_a_reply_brings_back_no_question_that_is_the_creators_now(open_):  # noqa: F811
    """A reply keeps what its thread is on. The thread's first comment decides who gets that, for the answers as for itself."""
    svc = _server(open_)
    svc.store._exec("UPDATE reviews SET findings_open=1")
    batch = svc.owner.get("/api/reviews/1/slides").json()["batches"][0]
    on = {"key": batch["key"], "title": batch["title"], "text": f"{MARKER} can the caller overflow?"}
    old = _say(svc.owner, "I looked at it.", "batch", on).json()
    step = _say(svc.owner, "And here.", "scene", {"key": batch["key"], "act": "now", "step": 0, "text": MARKER}).json()
    assert _say(svc.bob, "@tortoise why?", parent=old["id"]).json()["anchor"] == on and MARKER in svc.llm.prompts[-1]
    svc.store.start_run(1, ["ingest"], [], {})
    svc.store.set_review_status(1, "done")
    svc.store.set_cl_swarm(1, 101, {"id": 9, "url": "http://swarm/reviews/9"})
    asked = len(svc.llm.prompts)
    for who in (svc.owner, svc.bob):
        for c in (old, step):
            first = _say(who, "@tortoise why?", parent=c["id"])
            again = _say(who, "@tortoise and then?", parent=first.json()["id"])                # an answer to an answer
            assert first.status_code == again.status_code == 200
            assert who is svc.owner or MARKER not in first.text + again.text
    assert len(svc.llm.prompts) == asked + 8 and not any(MARKER in p for p in svc.llm.prompts[asked:])
    got = svc.bob.get("/api/reviews/1/comments")
    assert MARKER not in got.text and len(got.json()) > 8 and {c["anchor"]["text"] for c in got.json()} == {""}
    assert MARKER.lower() not in svc.owner.get("/api/reviews/1/cls/101/swarm/summary").json()["text"].lower()
    assert next(c for c in svc.owner.get("/api/reviews/1/comments").json() if c["id"] == old["id"])["anchor"] == on


def test_an_old_review_that_isnt_shared_any_more_tells_the_list_nothing(open_):  # noqa: F811
    svc = _server(open_)
    svc.store._exec("UPDATE reviews SET findings_open=1, risk='high'")
    row = lambda who: {k: who.get("/api/reviews").json()[0][k] for k in ("risk", "headline")}  # noqa: E731
    before, none = row(svc.bob), {"risk": None, "headline": None}
    assert before == row(svc.owner) and before["risk"] == "high" and before["headline"]
    assert svc.owner.delete("/api/reviews/1/share").status_code == 200
    assert row(svc.bob) == none and row(svc.owner) == before
    assert svc.owner.post("/api/reviews/1/share").status_code == 200
    assert row(svc.bob) == before


def _rerun(svc):
    svc.store.start_run(1, ["ingest"], [], {})
    svc.store.set_review_status(1, "done")


def _before(svc):
    """A discussion on a finding, of the time when everybody saw those: what bob asked and what the creator answered."""
    svc.store._exec("UPDATE reviews SET findings_open=1")
    f = svc.store.list_findings(1)[0]
    on = {"kind": f.kind, "title": f.title}
    asked = _say(svc.bob, "Is it so?", "finding", on).json()["id"]
    return on, asked, _say(svc.owner, "I look at it.", parent=asked).json()["id"]


def test_what_was_written_in_a_closed_discussion_stays_as_it_is(open_):  # noqa: F811
    svc = _server(open_)
    on, asked, said = _before(svc)
    line = _say(svc.owner, "Here.", "line", {"path": "//d/x.c", "side": "new", "line": 1}).json()["id"]
    alone = _say(svc.owner, "And this.", "finding", on).json()["id"]                     # reviewers read it too
    edit = lambda who, cid, **more: who.patch(f"/api/comments/{cid}", json={"body": f"{MARKER} is real", **more})  # noqa: E731
    assert svc.owner.patch(f"/api/comments/{said}", json={"body": "I look at it now."}).status_code == 200       # still open
    _rerun(svc)
    was = svc.store.list_comments(1)
    for r, why in ((edit(svc.owner, said), KEPT_FOR_CREATOR), (edit(svc.owner, alone), KEPT_FOR_CREATOR),
                   (edit(svc.owner, alone, resolved=True), KEPT_FOR_CREATOR), (edit(svc.bob, asked), KEPT)):
        assert (r.status_code, r.json()) == (409, {"detail": why})
    assert edit(svc.owner, asked).json() == {"detail": "only the author can edit"}
    assert svc.store.list_comments(1) == was and MARKER not in svc.bob.get("/api/reviews/1/comments").text
    since = _say(svc.owner, "It is real.", parent=asked).json()["id"]
    new = _say(svc.owner, "Mine.", "finding", on).json()["id"]
    assert [edit(svc.owner, c).status_code for c in (since, new, line)] == [200] * 3
    assert svc.owner.patch(f"/api/comments/{asked}", json={"resolved": True}).status_code == 200
    # the page asks no one for an edit that is refused
    told = {c["id"]: c.get("kept") for c in svc.owner.get("/api/reviews/1/comments").json()}
    assert told == {asked: True, said: True, alone: True, line: None, since: None, new: None}
    assert svc.owner.delete(f"/api/comments/{said}").status_code == 200                  # one's own words can go


def test_a_comment_brought_back_brings_no_question_of_before(open_):  # noqa: F811
    svc = _server(open_)
    svc.store._exec("UPDATE reviews SET findings_open=1")
    key = svc.owner.get("/api/reviews/1/slides").json()["batches"][0]["key"]
    on = {"key": key, "title": "Uart", "text": f"{MARKER} can the caller overflow?"}
    old = [_say(svc.owner, "I looked.", "batch", on).json()["id"],
           _say(svc.owner, "And here.", "scene", {"key": key, "act": "now", "step": 0, "text": MARKER}).json()["id"]]
    line = _say(svc.owner, "Here.", "line", {"path": "//d/x.c", "side": "new", "line": 1, "text": "int x;"}).json()["id"]
    assert not any("undo" in c for c in svc.owner.get("/api/reviews/1/comments").json())
    _rerun(svc)
    svc.store.set_cl_swarm(1, 101, {"id": 9, "url": "http://swarm/reviews/9"})
    rows = {c["id"]: c for c in svc.owner.get("/api/reviews/1/comments").json()}
    assert rows[old[0]]["anchor"] == on and "undo" not in rows[line]                      # the creator reads on what it was
    # an answer keeps no copy of it either
    for who in (svc.owner, svc.bob):
        assert svc.store.get_comment(_say(who, "Hm.", parent=old[0]).json()["id"])["anchor"] == {**on, "text": ""}
    for cid in old:
        c = rows[cid]
        assert svc.owner.delete(f"/api/comments/{cid}?answers=" + ",".join(
            str(x["id"]) for x in svc.store.list_comments(1) if x["parent_id"] == cid)).status_code == 200
        assert c["undo"] == {**c["anchor"], "text": ""}
        back = _say(svc.owner, c["body"], c["anchor_kind"], c["undo"]).json()              # as the page's Undo does
        asked = len(svc.llm.prompts)
        assert MARKER not in _say(svc.bob, "@tortoise why?", parent=back["id"]).text
        assert len(svc.llm.prompts) > asked and not any(MARKER in p for p in svc.llm.prompts[asked:])
    assert MARKER not in svc.bob.get("/api/reviews/1/comments").text
    assert MARKER.lower() not in svc.owner.get("/api/reviews/1/cls/101/swarm/summary").text.lower()


@pytest.mark.parametrize("nested", [False, True])
def test_deleting_tells_a_reviewer_nothing_of_what_the_creator_wrote_there(open_, nested):  # noqa: F811
    """The answer is the same with and without it, and what the creator wrote is kept wherever in the thread it is."""
    told = []
    svc = _server(open_)
    for wrote in (False, True):
        _, asked, said = _before(svc)
        _rerun(svc)
        since = wrote and _say(svc.owner, "It is real.", parent=said if nested else asked).json()["id"]
        url = f"/api/comments/{asked}"
        told.append([(r.status_code, r.json()) for r in (
            svc.bob.delete(url), svc.bob.get("/api/reviews/1/comments"), svc.bob.delete(f"{url}?answers={said}"),
            svc.bob.get("/api/reviews/1/comments"), svc.bob.delete(url))])
        kept = {c["id"]: c["body"] for c in svc.store.list_comments(1)}
        assert kept == ({asked: "Deleted by its author.", said: "I look at it.", since: "It is real."} if wrote else {})
        if wrote:
            assert svc.owner.delete(f"{url}?answers={said}").status_code == 409          # nor is one lost to its creator unseen
            assert svc.owner.delete(f"{url}?answers={said},{since}").status_code == 200 and svc.store.list_comments(1) == []
    own = r'"(id|parent_id)": \d+|"created_at": "[^"]*"'
    first, second = ([(code, re.sub(own, "", json.dumps(x))) for code, x in t] for t in told)
    assert first == second and [code for code, _ in first] == [409, 200, 200, 200, 404]


# ------------------------------------------------------------------ the risk
PARTS = 4                             # nodes on a board, so that the demo doesn't fit on one


def _split(svc, risk=None, nodes=PARTS):
    """The demo run again, in parts, or on one board with more `nodes`; `risk`: what the rules make of each finding's severity."""
    svc.cfg.analysis.board_max_nodes = nodes
    real = pipeline.run_detectors

    def found(c):
        out = real(c)
        for i, f in enumerate(out):
            f.severity = risk(i, f)
        return renumber(out)
    with pytest.MonkeyPatch.context() as m:
        if risk is not None:
            m.setattr(pipeline, "run_detectors", found)
        run_review(1, svc)
    svc.store.share(1)
    assert svc.store.has_blob(1, "overview") is (nodes == PARTS)


TIMES = ("started_at", "finished_at", "created_at", "made_at")


def _still(x):
    if isinstance(x, dict):
        return {k: None if k in TIMES else _still(v) for k, v in x.items()}
    return [_still(v) for v in x] if isinstance(x, list) else x


def _whole(client):
    """All that a page can get of the review, as it comes: the order of things and of their fields too."""
    ov = client.get("/api/reviews/1/overview")
    parts = [f"/board?cluster={c['id']}" for c in ov.json()["clusters"]] if ov.is_success else []
    at = ["", "/drift", "/slides", "/callers", "/design-context", "/reading", "/ticks", "/names", "/files", "/ai", "/comments",
          "/board", "/overview", *parts]
    out = {u: client.get("/api/reviews/1" + u) for u in at}
    boards = [out[u].json() for u in parts or ["/board"]]
    nodes, flows = sorted({n["id"] for b in boards for n in b["nodes"]}), [f["id"] for b in boards for f in b["flows"]]
    more = [f"/{u}" for n in nodes for u in (f"nodes/{n}/neighbours", f"locate?node={n}")] + [f"/locate?flow={f}" for f in flows]
    out |= {u: client.get("/api/reviews/1" + u) for u in more}
    assert nodes and flows and {u for u, r in out.items() if not r.is_success} == {"/board" if parts else "/overview"}
    said = {u: r.json() for u, r in out.items()}
    for spent in ("used", "by_person"):                    # how many calls were made: each run here adds some to those before it
        del said["/ai"][spent]
    return {u: (out[u].status_code, json.dumps(_still(x))) for u, x in said.items()}


def _judged(svc):
    """The AI finds a side effect a hazard that the rules only noted: its finding, the boards and the stories follow."""
    f = next(f for f in svc.store.list_findings(1) if f.side_effect and f.severity != "high")
    svc.llm = ScriptedLlm(lambda system, user: {
        "explanation": "logger_flush drops it.", "verify_steps": ["Check it."], "hypotheses": [], "hazard": True,
        "reason": "logger_flush assumes that it only grows.", "cites": []}, "small")
    assert svc.owner.post("/api/reviews/1/explain", json={"kind": "finding", "target": f.id}).status_code == 202
    assert next(x for x in svc.store.list_findings(1) if x.id == f.id).severity == "high"
    svc.llm = None


@pytest.mark.parametrize("nodes", [PARTS, 30], ids=["in parts", "on one board"])
def test_nothing_that_a_reviewer_gets_follows_the_risk(open_, nodes):  # noqa: F811
    """The same change, explained, whose findings are as grave as they are, all the other way round, and each of another gravity;
    and once the AI has judged one."""
    svc = _server(open_)
    svc.llm, big = None, svc.strong
    up = {"high": "info", "medium": "low", "low": "medium", "info": "high"}
    seen, ids = [], []
    for risk in (None, lambda i, f: up[f.severity], lambda i, f: ("info", "high", "medium", "low")[i % 4],
                 lambda i, f: ("high", "low", "info")[i % 3]):
        svc.strong = None
        _split(svc, risk, nodes)
        svc.strong = big
        assert svc.owner.post("/api/reviews/1/guided").json()["read"]
        seen.append(_whole(svc.bob))
        ov = svc.owner.get("/api/reviews/1/overview")
        parts = ov.json()["clusters"] if ov.is_success else []
        if parts:                                          # and each flow and finding is on one part of the creator's
            total, on = ov.json()["totals"], [i for c in parts for i in c["finding_ids"]]
            changed = {n for c in parts for n in c["nodes"]}
            of_changed = [f.id for f in svc.store.list_findings(1) if changed & {*f.nodes}]
            assert sum(c["flows"] for c in parts) == total["flows"] and sorted(on) == sorted(of_changed) and on
        ids.append(([(c["id"], c["name"], c["risk"]) for c in parts], [(f["id"], f["path"]) for q in [
            f"?cluster={c['id']}" for c in parts] or [""] for f in svc.owner.get(f"/api/reviews/1/board{q}").json()["flows"]]))
    of_parts, of_flows = ({str(x) for x in xs} for xs in zip(*ids, strict=True))
    assert len(of_flows) > 1 and (nodes != PARTS or len(of_parts) > 1)                            # the creator's do follow it
    _judged(svc)
    seen.append(_whole(svc.bob))
    for other in seen[1:]:
        assert other.keys() == seen[0].keys()
        for u, answer in seen[0].items():
            assert other[u] == answer, u


def test_a_reviewers_ids_are_their_own(open_):  # noqa: F811
    """One of the creator's says nothing to a reviewer, who gets the same for it as for any that isn't there."""
    svc = _server(open_)
    svc.strong = svc.llm = None
    _split(svc)
    his, mine = (c.get("/api/reviews/1/overview").json() for c in (svc.bob, svc.owner))
    new = {next(c["id"] for c in his["clusters"] if (c["name"], c["nodes"]) == (m["told"], m["nodes"])): m["id"]
           for m in mine["clusters"]}
    assert len(new) == len(mine["clusters"]) and not {*new} & {*new.values()}
    assert {(new[k["src"]], new[k["dst"]], k["calls"], k["fields"]) for k in his["links"]} == {
        (k["src"], k["dst"], k["calls"], k["fields"]) for k in mine["links"]}
    homes, on = 0, {}
    for cid, was in new.items():
        b, own = (c.get(f"/api/reviews/1/board?cluster={x}").json() for c, x in ((svc.bob, cid), (svc.owner, was)))
        assert b["cluster"] == {"id": cid, "name": own["cluster"]["told"]}
        at = {n["id"]: n["home"] for n in own["nodes"]}
        assert {n["id"]: n["home"] and new[n["home"]] for n in b["nodes"]} == at
        homes += sum(h is not None for h in at.values())
        on[was] = {*at}
        for f in b["flows"]:
            assert svc.bob.get(f"/api/reviews/1/locate?flow={f['id']}").json() == {"cluster": cid, "story": None}
    assert homes
    for n in set().union(*on.values()):
        got, owns = (c.get(f"/api/reviews/1/locate?node={n}").json()["cluster"] for c in (svc.bob, svc.owner))
        assert n in on[new[got]] and (new[got] == owns or n not in on[owns])       # its home may have had no room for it
    for url in ("board?cluster=C1", "board?cluster=C99", "locate?flow=FL1", "locate?flow=FL99", "locate?node=N9999"):
        assert svc.bob.get(f"/api/reviews/1/{url}").status_code == 404, url
    assert svc.bob.get("/api/reviews/1/board?cluster=C1").json() == svc.bob.get("/api/reviews/1/board?cluster=C99").json()


def test_a_place_of_one_board_is_found_there_and_no_other_is(open_):  # noqa: F811
    svc = _server(open_)
    b = svc.bob.get("/api/reviews/1/board").json()
    assert b["nodes"] and b["flows"]
    for q in (*(f"node={n['id']}" for n in b["nodes"]), *(f"flow={f['id']}" for f in b["flows"])):
        r = svc.bob.get(f"/api/reviews/1/locate?{q}")
        assert (r.status_code, r.json()) == (200, {"cluster": None, "story": None}), q
    said = {svc.bob.get(f"/api/reviews/1/locate?{q}").text for q in ("node=N999", *(f"flow=FL{i}" for i in range(1, 9)))}
    assert said == {json.dumps({"detail": "not on any board of this review"}, separators=(",", ":"))}


# ------------------------------------------------------------------ what is listed is there to be had
def test_every_listed_route_answers_a_reviewer(open_):  # noqa: F811
    """Else a test that looks at what it answers looks at refusals. In a review on one board, and in one in parts."""
    svc = _server(open_)
    _plant(svc)
    path, rid = svc.store.get_blob(1, "changed_files")[0]["depot"], "/api/reviews/1"
    batch = svc.bob.get(rid + "/slides").json()["batches"][0]["key"]
    node = svc.bob.get(rid + "/board").json()["nodes"][0]["id"]
    mine = _say(svc.bob, "Hm.").json()["id"]
    cl = svc.store.get_blob(1, "changed_files")[0]["cls"][0]
    r_, c_, tick = "/api/reviews/{rid}", "/api/comments/{cid}", "/ticks/{kind}/{key:path}"
    ask = [("GET", r_ + p, rid + p, None) for p in (
        "", "/drift", "/slides", "/callers", "/design-context", "/events", "/board", "/reading", "/ticks", "/names", "/files",
        "/ai", "/comments")]
    ask += [("GET", r_ + p, rid + u, None) for p, u in (
        ("/locate", f"/locate?node={node}"), ("/nodes/{nid}/neighbours", f"/nodes/{node}/neighbours"),
        ("/source", f"/source?path={path}"), ("/file", f"/file?path={path}&functions=true"))]
    ask += [(m, r_ + tick, f"{rid}/ticks/{k}", None) for m in ("PUT", "DELETE") for k in (f"file/{cl}|{path}", f"batch/{batch}")]
    ask += [("POST", r_ + "/explain", rid + "/explain", {"kind": "file", "target": path}),
            ("POST", COMMENTS, rid + "/comments", BODIES["POST", COMMENTS]),
            ("PATCH", c_, f"/api/comments/{mine}", {"body": "Hm!", "resolved": True}),
            ("DELETE", c_, f"/api/comments/{mine}", None)]
    done = set()
    for method, route, url, body in ask:
        r = svc.bob.request(method, url, json=body)
        assert r.is_success and MARKER not in r.text, (method, url, r.text[:300])
        done.add((method, route))
    svc.strong = svc.llm = None
    _split(svc)
    _plant(svc)
    r = svc.bob.get(rid + "/overview")
    assert r.is_success and r.json()["clusters"] and MARKER not in r.text
    calls = _calls(svc, [_say(svc.bob, "Hm.").json()["id"]])
    assert _leaks(_told(svc.bob, [c for c in calls if "rerun" not in c[1]])) == []
    assert {*done, ("GET", r_ + "/overview")} == sharing.ROUTES


def test_the_creators_threads_on_points_are_theirs_while_a_review_shows_what_it_did(open_):  # noqa: F811
    """The final review's I1: an explanation can be made for a review that was last run before findings were the creator's."""
    svc = _server(open_)
    svc.store._exec("UPDATE reviews SET findings_open=1")
    p = next(p for b in svc.owner.get("/api/reviews/1/slides").json()["batches"] for p in b["points"])
    on = {"key": p["key"], "title": "Long writes", "text": p["title"]}
    asked = _say(svc.owner, "@tortoise SECRET question", "point", on)
    assert asked.status_code == 200
    reply = next(c["id"] for c in svc.store.list_comments(1) if c["parent_id"])
    line = _say(svc.owner, "Look here.", "line", {"path": "//depot/x.c", "side": "new", "line": 1})
    svc.runner.ai_jobs[1] = [{"id": 1, "user": "owner", "kind": "mention", "target": str(reply), "status": "done", "error": None}]
    assert {c["id"] for c in svc.owner.get("/api/reviews/1/comments").json()} == {asked.json()["id"], reply, line.json()["id"]}
    assert [c["id"] for c in svc.owner.get("/api/reviews/1/comments?as=reviewer").json()] == [line.json()["id"]]
    assert [c["id"] for c in svc.bob.get("/api/reviews/1/comments").json()] == [line.json()["id"]]
    assert _say(svc.bob, "Hm.", "point", on).status_code == 403
    assert _say(svc.bob, "Hm.", parent=asked.json()["id"]).status_code == 400
    for cid in (asked.json()["id"], reply):
        assert svc.bob.patch(f"/api/comments/{cid}", json={"resolved": True}).status_code == 404
        assert svc.bob.delete(f"/api/comments/{cid}").status_code == 404
    assert [len(c.get("/api/reviews/1/ai").json()["jobs"]) for c in (svc.owner, svc.bob)] == [1, 0]
    f = svc.store.list_findings(1)[0]                      # what it showed everybody it still shows
    assert _say(svc.bob, "Is it so?", "finding", {"kind": f.kind, "title": f.title}).status_code == 200


def test_a_review_that_is_no_longer_shared_is_closed_to_reviewers_and_opens_as_it_was(open_):  # noqa: F811
    svc = _server(open_)
    said = _say(svc.bob, "Is it so?").json()["id"]
    was = {u: svc.bob.get("/api/reviews/1" + u).text for u in ("", "/slides", "/comments", "/ticks")}
    assert svc.bob.delete("/api/reviews/1/share").status_code == 403
    assert svc.owner.delete("/api/reviews/1/share").json() == {"shared_at": None}
    before = svc.store.list_comments(1)
    for method, path, url, query, body in _calls(svc, [said]):
        r = svc.bob.request(method, url, params=query, json=body)
        assert (r.status_code, r.json()) == (403, {"detail": "Not shared", "creator": "owner"}), (method, path)
    assert svc.store.list_comments(1) == before and svc.owner.get("/api/reviews/1/comments").json()
    svc.owner.post("/api/reviews/1/share")
    now = {u: svc.bob.get("/api/reviews/1" + u).text for u in was}
    assert {u: now[u] == was[u] for u in was if u} == {"/slides": True, "/comments": True, "/ticks": True}


def test_the_request_log_is_the_creators_while_a_review_shows_what_it_did(open_):  # noqa: F811
    svc = _server(open_)
    _plant(svc)
    svc.store._exec("UPDATE reviews SET findings_open=1")
    assert {svc.bob.get(f"/api/reviews/1/{u}").status_code for u in ("checks/marks", "findings")} == {200}
    for method, url, body in (("GET", "ai/calls", None), ("GET", "ai/requests.zip", None),
                              ("PUT", "points/x", {"state": "fine", "text": ""}), ("DELETE", "points/x", None),
                              ("PUT", "reasons/101", {"text": "Because."})):
        assert svc.bob.request(method, f"/api/reviews/1/{url}", json=body).status_code == 403, url
        assert svc.owner.request(method, f"/api/reviews/1/{url}", json=body).status_code != 403, url


SLIDES = {
    "slides": "role headline systems passes batches files stray notes", "Act": "things steps",
    "AlsoRows": "label rows shown at text", "CheckRow": "at check text path line", "ClLines": "new old",
    "ClRow": "cl part elsewhere author_text", "CodeRow": "old new text mark cl marks",
    "EffectRow": "key label path line verdict text", "Excerpt": "path old new", "FileAt": "depot cls maps functions",
    "FileRow": "path hunks also", "FnAt": "name side first last", "Fold": "first last text", "Frame": "name path line",
    "Hunk": "cl rows", "Layout": "kind slots cells counts panel", "LineAt": "path side line says", "Mark": "from to n",
    "More": "rows effects unjudged look left_out unknown marked taken_out", "Move": "thing after takes do to",
    "Passes": "src dst text", "PointView": "key kind title what hit ask lines checks known scene state by said again cl about"
    " reads shown sign note",
    "Quote": "text by cl kind about question sign", "ReadView": "of text",
    "Reached": "label path line changed how rows folds", "Row": "excerpt old new text",
    "Run": "after actor excerpt line thing stack", "Scene": "name pitch layout code before now confirm",
    "SceneView": "scene rows key stacks by tag",
    "Slide": "n key title short kind changelists files reached issue solution scene reviewed_by points more",
    "Slot": "id name col row", "Stack": "id side goes_on included_by frames", "Step": "text takes source moves runs values",
    "SystemRow": "name does batches", "TakenOut": "of text why instead", "Thing": "id kind label look at ends shown",
    "TopicView": "name title what hit quotes inferred lines tag by", "UnjudgedRow": "at finding text path line checks state",
    "UnknownRow": "at text checks", "Value": "after actor name value code source", "callers": "functions included",
    "Called": "name path side first last entry callers more others pointer way goes_on cut", "Caller": "name path line lines",
}


def test_the_fields_of_the_slides_and_callers_are_those_that_were_looked_at():
    """These two have no shape in `sharing`: a reviewer's are made without findings. A field that is new comes here once somebody
    has seen that it holds nothing of the creator's for a reviewer."""
    for model, name in ((SlidesView, "slides"), (Callers, "callers")):
        s = model.model_json_schema(by_alias=True, mode="serialization")
        found = {name: s["properties"], **{k: v["properties"] for k, v in s["$defs"].items()}}
        assert {k: " ".join(v) for k, v in found.items()} == {k: SLIDES.get(k) for k in found}, name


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
