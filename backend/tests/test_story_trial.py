"""lab/story_trial.py runs the guided read and its scenes on a copy of a finished review, under a money limit (design
2026-12-27-issue-then-solution §7). A scripted model stands in for the real one: no network, no key."""
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import sqlite3
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
from scripted_llm import READ_TITLES, agreed, read_answer, read_step
from test_guided_build import reviewed  # noqa: F401  (a fixture)
from test_scene_judge import verdicts

from codetortoise.llm.ledger import Refused
from codetortoise.scenes.model import Act

SCRIPT = Path(__file__).resolve().parents[2] / "lab" / "story_trial.py"
spec = importlib.util.spec_from_file_location("story_trial", SCRIPT)
story = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = story
spec.loader.exec_module(story)

KEY = "sk-test-0123456789"
NONE = {"none_because": "It changes a name.", "scene": None}
ENGINE = READ_TITLES[-1]                                   # B4, the smallest


def scene(user, path=True):
    """A right scene of the engine's change, whose lines name the paths offered."""
    offered = {v: i for i, v in re.findall(r"^(S\d+) \| (OLD|NEW) \| svc::Engine::step", user, re.M)}

    def act(version, n):
        def run(line):
            return {"line": line} | ({"stack": offered[version]} if path else {})
        return {"things": [{"id": "n", "kind": "box", "label": "n is 0", "at": "1,1"},
                           {"id": "end", "kind": "label", "label": "done", "at": "3,1", "shown": False}],
                "steps": [{"text": "One step begins.", "takes": 3, "source": "code", "runs": [run(20)],
                           "values": [{"name": "n", "value": "0", "source": "illustration"}]},
                          {"text": f"This line adds {n}.", "takes": 3, "source": "code", "runs": [run(21)],
                           "moves": [{"thing": "n", "do": "label", "to": f"n is {n}"}, {"thing": "n", "do": "look", "to": "good"}],
                           "values": [{"name": "n", "value": str(n), "code": "n", "source": "code"}]},
                          {"text": f"The step ends {n} ahead.", "takes": 3, "source": "code", "runs": [run(23)],
                           "moves": [{"thing": "end", "do": "appear"}]}]}
    return {"name": "One step", "pitch": "Watch one step.", "layout": {"kind": "graph"},
            "code": [{"path": "cpp/engine.cpp", "old": [18, 24], "new": [18, 24]}],
            "before": act("OLD", 2), "now": act("NEW", 3), "confirm": ["One step is one call."]}


class Model:
    """The scripted model behind the wire. `asked`: (what, batch title) of each request; `change`: other answers, by what."""

    def __init__(self, out_tokens=1000, **change):
        self.asked, self.limits, self.prompts, self.change, self.out_tokens = [], [], [], change, out_tokens

    def __call__(self, _change):
        return httpx.MockTransport(self.answer)

    def answer(self, request):
        body = json.loads(request.content)
        assert request.headers["x-api-key"] == KEY and body["model"] == "claude-opus-5-6"
        system, user = body["system"], body["messages"][0]["content"]
        title = re.search(r"^THE BATCH: (.*)$", user, re.M)
        what = "look" if "THE SCENE TO CHECK:" in user else "again" if "THE SCENE TO DRAW AGAIN:" in user else \
            "scene" if "WHAT THE SCENE HAS TO SHOW" in user else read_step(user)
        what = "text" if what in READ_TITLES else what
        self.asked.append((what, title[1] if title and what in ("text", "scene", "look", "again") else ""))
        self.limits.append(body["max_tokens"])
        self.prompts.append(user)
        out = self.change.get(what)
        if out is None:
            out = verdicts(user) if what == "look" else read_answer(system, user) if what not in ("scene", "again") else \
                {"none_because": "", "scene": scene(user)} if title[1] == ENGINE else NONE
        out = out(user) if callable(out) else out
        if isinstance(out, BaseException):
            raise out
        if isinstance(out, httpx.Response):
            return out
        return reply(out, len(user) // 2, self.out_tokens)

    def of(self, what):
        return [title for w, title in self.asked if w == what]


def reply(out, sent=1000, got=1000, stop="end_turn"):
    text = out if isinstance(out, str) else json.dumps(out)
    return httpx.Response(200, json={"content": [{"type": "text", "text": text}], "stop_reason": stop,
                                     "usage": {"input_tokens": sent, "output_tokens": got}})


def tree(folder):
    return {str(p.relative_to(folder)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in sorted(folder.rglob("*")) if p.is_file()}


@pytest.fixture
def lab(fx, reviewed, tmp_path, monkeypatch, capsys):  # noqa: F811
    config, out, mine = tmp_path / "lab.yaml", tmp_path / "out", tmp_path / "source"
    shutil.copytree(reviewed, mine)                        # the server that made it may still hold it open, and write there
    config.write_text(json.dumps({
        "owner": "owner", "server": {"data_dir": str(tmp_path / "elsewhere")}, "auth": {"mode": "dev"},
        "workspace": {"vcs": "git", "root": str(fx.root), "compile_commands": str(fx.compile_commands)},
        "llm": {"base_url": "https://quick.test/v1", "budget": {"scenes_per_review": 0},
                "strong": {"base_url": "https://other.test/v1", "model": "other", "context_tokens": 100_000}},
        "analysis": {"module_min_files": 1, "workers": 1, "without_ai": "full"}}))
    monkeypatch.setattr("time.sleep", lambda s: None)

    class Lab:
        folder, data = out, mine

        def __call__(self, model, *args, limit="20"):
            """Runs the script; what it printed."""
            monkeypatch.setenv("TORTOISE_STRONG_KEY", KEY)
            story.main([str(self.data), "1", str(out), "--config", str(config), *(["--limit", limit] if limit else []), *args],
                       model)
            return capsys.readouterr().out

        def costs(self):
            rows = {}
            for line in (out / "costs.jsonl").read_text().splitlines():
                row = json.loads(line)
                rows.setdefault(row["request"], {}).update(row)
            return list(rows.values())

        def spent(self):
            return sum(r.get("cost", r["largest"]) for r in self.costs())

        def facts(self):
            return json.loads((out / "story.json").read_text())

        def page(self):
            return (out / "page.html").read_text()

        def batch(self, name):
            return next(b for b in self.facts()["batches"] if b["id"] == name)
    return Lab()


def test_the_whole_read_and_its_scenes_are_made_on_a_copy_and_a_second_run_sends_nothing(lab):
    before, model = tree(lab.data), Model()
    said = lab(model)
    assert sorted(w for w, _ in model.asked) == sorted(
        ["reasons", "check", "batches", *["text"] * 4, "points", "opening", *["scene"] * 4, "look"])
    assert tree(lab.data) == before                        # nothing was written there, not even beside its database
    assert set(model.limits) == {32768}
    facts = lab.facts()
    assert [b["name"] for b in facts["batches"]] == READ_TITLES and facts["missed"] == []
    assert f"Spent ${lab.spent():.2f} of $20.00" in said
    again = Model()
    lab(again)
    assert again.asked == [] and lab.facts()["batches"] == facts["batches"]


def test_the_page_and_the_file_hold_everything_a_checker_needs(lab):
    lab(Model())
    b = lab.batch("B4")
    assert (b["kind"], b["issue"]["title"], b["solution"]["what"]) == ("fix", "Steps were too short", "Each step adds 3.")
    [cite] = b["issue"]["cites"]
    assert cite["id"] == "C1" and cite["code"][0]["path"] == "cpp/engine.cpp" and cite["code"][0]["version"] == "old"
    assert {"line": 21, "mark": "-", "text": "    r.n += 2;"} in cite["code"][0]["lines"]
    [s] = b["scenes"]
    assert (s["name"], s["runs"], s["runs_without_path"], len(s["before"]), len(s["now"])) == ("One step", 6, 0, 3, 3)
    step = s["now"][1]
    assert step["text"] == "This line adds 3." and step["source"] == "code"
    [run] = step["lines"]
    assert (run["line"], run["code"], run["path"]) == (21, "    r.n += 3;", "cpp/engine.cpp")
    assert "svc::Engine::step (cpp/engine.cpp)" in run["call_path"] and step["values"][0]["value"] == "3"
    assert step["picture"] == ['box "n is 3" at 1,1, good'] and s["now"][2]["picture"][1] == 'label "done" at 3,1, plain'
    assert [o[:9] for o in s["offered"]] == ["new code:", "old code:"] and s["confirm"] == ["One step is one call."]
    first = lab.batch("B1")
    [point] = [p for p in first["points"] if p["kind"] != "reason"]
    assert {c["id"][0] for c in point["cites"]} == {"E", "K", "L"} and all(c["says"] or c["code"] for c in point["cites"])
    assert first["scenes"][0]["none_because"] == "It changes a name."
    page = lab.page()
    for text in ("Steps were too short", "This line adds 3.", "r.n += 3;", "n is 3", "One step is one call.",
                 "One long line fails the whole program", "It changes a name.", "logger: read the level back"):
        assert text in page
    assert "<script" not in page and "http" not in page and "Check what somebody wrote" not in page
    assert all(str(p) not in page + json.dumps(lab.facts()) for p in (lab.data, lab.folder))


def test_what_was_left_out_is_told_with_who_refused_it(lab):
    def look(user):
        out = agreed(user)
        next(v for v in out["sentences"] if v["id"] == engine_sentence(user))["right"] = False
        return out

    def text(user):
        out = read_answer("", user)
        if read_step(user) == ENGINE:
            out["points"] = [{"kind": "check", "title": "It is odd", "what": "It is odd.", "hit": "", "ask": "", "cites": ["C99"],
                              "checks": [], "places": []}]
        return out
    lab(Model(points=look, text=text))
    b = lab.batch("B4")
    by = {d["by"]: d["what"] for d in b["dropped"]}
    assert "C99" in by["the product's rules"] and "Each step adds 3." in by["the second look"]
    assert "By the second look: " in lab.page() and "By the product&#x27;s rules: " in lab.page()


def engine_sentence(user):
    return re.search(r"^(S\d+) \| Each step adds 3\.$", user, re.M)[1]


# ------------------------------------------------------------------ the first batch
def test_the_first_batch_alone_and_then_the_rest_pays_nothing_twice(lab):
    first = Model()
    said = lab(first, "--first", "B4")
    assert first.asked == [("reasons", ""), ("check", ""), ("batches", ""), ("text", ENGINE), ("points", ""), ("scene", ENGINE),
                           ("look", ENGINE)]
    assert "WRITTEN OF BATCH B4" in first.prompts[4] and first.prompts[4].count("WRITTEN OF BATCH") == 1
    assert f"Spent ${lab.spent():.2f} of $20.00" in said
    assert re.search(r"The rest: \$\d+\.\d\d to \$\d+\.\d\d", said)
    facts = lab.facts()
    assert [b["id"] for b in facts["batches"]] == ["B4"] and facts["batches"][0]["scenes"][0]["name"] == "One step"
    rest = Model()
    lab(rest)
    assert not set(rest.prompts) & set(first.prompts)
    assert sorted(w for w, _ in rest.asked) == sorted([*["text"] * 3, "points", "opening", *["scene"] * 3])
    assert "WRITTEN OF BATCH B4" not in next(p for p in rest.prompts if read_step(p) == "points")
    assert lab.batch("B4") == facts["batches"][0]


def test_a_batch_that_isnt_there_costs_no_text(lab, capsys):
    model = Model()
    with pytest.raises(SystemExit):
        lab(model, "--first", "B9")
    said = capsys.readouterr()
    assert "no batch B9" in said.err and f"B4 {ENGINE} (CL 104; cpp/engine.cpp)" in said.out and not model.of("text")
    after = Model()                                        # who only wants to know them asks for the list
    assert f"B4 {ENGINE}" in lab(after, "--first", "list") and after.asked == [] and not (lab.folder / "page.html").exists()


def test_the_estimate_of_the_rest_uses_what_the_first_batch_really_took(lab):
    cheap = lab(Model(out_tokens=10), "--first", "B4")
    low = float(re.search(r"The rest: \$(\d+\.\d\d)", cheap)[1])
    for row in (rows := lab.costs()):
        row["output"] = 20_000
    (lab.folder / "costs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    dear = lab(Model(), "--first", "B4")
    assert float(re.search(r"The rest: \$(\d+\.\d\d)", dear)[1]) > low + 2


# ------------------------------------------------------------------ the order
def test_scenes_go_from_the_smallest_prompt_to_the_largest_and_those_of_points_last(lab):
    def text(user):
        out = read_answer("", user)
        for p in out["points"]:
            p["kind"] = "fix"
        return out
    model = Model(text=text)
    lab(model)
    drawn = [p for p, (w, _) in zip(model.prompts, model.asked, strict=True) if w == "scene"]
    batches = [p for p in drawn if "WHAT STILL GOES WRONG" not in p]
    assert len(batches) == 4 and drawn[:4] == batches and [len(p) for p in batches] == sorted(map(len, batches))
    assert len(drawn) == 5                                 # and the point's
    words = [w for w, _ in model.asked]
    assert max(i for i, w in enumerate(words) if w in ("text", "points", "opening")) < words.index("scene")


# ------------------------------------------------------------------ the money
def test_it_stops_before_the_call_that_could_pass_the_limit_and_goes_on_with_more(lab):
    model = Model(out_tokens=9000)
    said = lab(model, limit="1.5")
    n = len(model.asked)
    assert 3 < n < 13 and lab.spent() <= 1.5 and "Stopped: " in said and "$1.50" in said
    missed = lab.facts()["missed"]
    assert missed and all(m["batch"] in said and m["what"] in said for m in missed)
    assert any(m["batch"] == "B4" and "scene" in m["what"] for m in missed) and "What the money didn't reach" in lab.page()
    same = Model(out_tokens=9000)
    lab(same, limit="1.5")                                 # the limit holds for all runs together
    assert same.asked == [] and lab.spent() <= 1.5
    more = Model()
    lab(more, limit="20")
    assert lab.facts()["missed"] == [] and not set(more.prompts) & set(model.prompts)


def test_every_call_is_written_down_before_and_after(lab):
    seen = []

    def text(user):
        seen.append(json.loads((lab.folder / "costs.jsonl").read_text().splitlines()[-1]))
        return read_answer("", user)
    lab(Model(text=text), "--first", "B4")
    assert seen[0]["reply_limit"] == 32768 and "cost" not in seen[0]
    rows = lab.costs()
    assert all(r["how"] == "reported" and r["cost"] < r["largest"] for r in rows)
    assert [r["what"].split()[0] for r in rows] == ["read_reasons", "check_reasons", "read_batches", "read_chapter", "check_points",
                                                    "draw_scenes", "check_scenes"]


class Crash(BaseException):
    pass


def test_a_call_that_a_crash_cut_off_counts_with_its_largest_cost(lab, monkeypatch):
    with monkeypatch.context() as m:
        def dies(self, *a, **kw):
            raise Crash
        m.setattr(story.Budget, "book", dies)
        with pytest.raises(Crash):
            lab(Model())
    [row] = lab.costs()
    assert "cost" not in row and row["largest"] > 0.6
    model = Model()
    with pytest.raises(SystemExit):                        # too little is left for a reply of 12,000 tokens, and nothing to show
        lab(model, limit=str(row["largest"] + 0.1))
    assert model.asked == []
    said = lab(model, limit=str(row["largest"] + 20))
    assert model.asked and lab.spent() > row["largest"] and f"Spent ${lab.spent():.2f} of" in said


def wire(tmp_path, limit, answer, name="costs.jsonl"):
    budget = story.Budget(tmp_path / name, limit)
    return budget, story.Capped(httpx.MockTransport(answer), budget, KEY, lambda: "x y")


def post(sender, chars=3000, most=32768):
    return sender.handle_request(httpx.Request("POST", "https://model.test", json={
        "system": "", "messages": [{"role": "user", "content": "x" * chars}], "max_tokens": most}))


@pytest.mark.parametrize("left, allowed", [(1.0, 32768), (0.5, 24_000), (0.27, 12_600), (0.25, None)])
def test_a_reply_limit_is_lowered_to_what_is_left_but_never_below_12000(left, allowed, tmp_path):
    sent = []

    def answer(request):
        assert int(request.headers["content-length"]) == len(request.content)
        sent.append(json.loads(request.content)["max_tokens"])
        return reply({}, 1000, 10)
    budget, sender = wire(tmp_path, left, answer)
    if allowed is None:
        with pytest.raises(Refused, match="12000"):
            post(sender)
        return
    post(sender)
    [got] = sent
    assert got == pytest.approx(allowed, rel=0.05) and 12000 <= got <= 32768
    row = budget.rows[1]
    assert row["reply_limit"] == got and row["largest"] <= left


def test_a_lowered_reply_that_is_cut_off_ends_the_run(tmp_path):
    """Asked again it would be cut off again, and paid for."""
    budget, sender = wire(tmp_path, 0.5, lambda r: reply("{", 1000, 100, "max_tokens"))
    post(sender)
    with pytest.raises(Refused, match="cut off"):
        post(sender)


def test_a_call_that_costs_more_than_was_set_aside_ends_the_run(tmp_path):
    budget, sender = wire(tmp_path, 5, lambda r: reply({}, 900_000, 10))
    post(sender)
    with pytest.raises(Refused, match="more than"):
        post(sender)


def test_the_input_is_estimated_on_the_safe_side():
    """Of what was counted, the densest text had 2.06 bytes to a token."""
    assert story.input_cost(206_000) >= 100_000 * 4 / 1e6 * 1.3


def test_calls_side_by_side_never_pass_the_limit(tmp_path):
    going, most, lock = [], [], threading.Lock()

    def answer(request):
        with lock:
            going.append(json.loads(request.content)["max_tokens"])
            most.append(budget.spent + sum(budget.largest.values()))
        time.sleep(0.01)
        return reply({}, 1000, 8000)
    budget, sender = wire(tmp_path, 3.0, answer)

    def one():
        try:
            for _ in range(10):
                post(sender)
        except Refused:
            pass
    threads = [threading.Thread(target=one) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert not any(t.is_alive() for t in threads)
    assert max(most) <= 3.0 + 1e-6 and 2.6 < budget.spent <= 3.0
    assert min(going) >= 12000 and going.count(32768) > 5  # it waited for room before it lowered a limit


# ------------------------------------------------------------------ what it never does
def test_dry_run_sends_nothing_needs_no_key_and_tells_what_is_kept(lab, monkeypatch):
    model = Model()
    said = lab(model, "--dry-run", limit=None)
    assert model.asked == [] and not (lab.folder / "costs.jsonl").exists()
    assert "those that the rules make" in said and "B1 scene: " in said
    assert "bytes" in said and re.search(r"In all: \$\d+\.\d\d to \$\d+\.\d\d", said)
    lab(Model(), "--first", "B4")
    real = Model()
    after = lab(real, "--dry-run", limit=None)
    assert real.asked == []
    for kept in ("reasons: kept", "batches: kept", "B4 text: kept", "B4 scene: kept", "B4 second look: kept"):
        assert kept in after
    size = int(re.search(r"B1 text: ([\d,]+) bytes", after)[1].replace(",", ""))
    lab(real)
    sent = next(p for p in real.prompts if read_step(p) == READ_TITLES[0])
    assert len(sent.encode()) < size < len(sent.encode()) + 20_000            # with its instructions and the form of the answer


def test_dry_run_takes_the_batches_of_an_older_read_when_todays_arent_there(lab):
    lab(Model())
    with contextlib.closing(sqlite3.connect(lab.folder / "data" / "tortoise.db")) as db, db:
        assert db.execute("DELETE FROM blobs WHERE key LIKE 'guided_answer:%'").rowcount > 5
    said = lab(Model(), "--dry-run", limit=None)
    assert "those of the review's last read" in said and "B4 text: " in said and "B5" not in said


def test_a_step_that_would_need_the_quick_model_ends_the_run(lab):
    model = Model(text=reply("no JSON"))
    said = lab(model)
    assert "Stopped: " in said and "the quick model" in said and "read_chapter" in said
    assert not model.of("scene") and len(model.of("text")) <= 4                # a repair and a fresh try, of the first batch
    assert len(set(model.of("text"))) == 1


def test_nothing_kept_or_printed_holds_the_key(lab):
    bad = httpx.Response(400, json={"error": {"message": f"bad key {KEY}"}})
    said = lab(Model(opening=bad))
    for p in lab.folder.rglob("*"):
        if p.is_file():
            assert KEY.encode() not in p.read_bytes(), p.name
    assert KEY not in said


def test_a_run_needs_a_key_and_a_limit(lab, monkeypatch, capsys):
    for limit in (None, "0", "nan"):
        with pytest.raises(SystemExit):
            lab(Model(), limit=limit)
    assert "limit" in capsys.readouterr().err
    monkeypatch.delenv("TORTOISE_STRONG_KEY", raising=False)
    with pytest.raises(SystemExit):
        story.main([str(lab.data), "1", str(lab.folder), "--config", str(lab.folder.parent / "lab.yaml"), "--limit", "1"], Model())
    assert "TORTOISE_STRONG_KEY is not set" in capsys.readouterr().err


def test_a_folder_belongs_to_one_review_and_one_run(lab, tmp_path, capsys):
    lab(Model(), "--first", "B4")
    lab.data = tmp_path / "other"
    lab.data.mkdir()
    (lab.data / "tortoise.db").write_bytes(b"")
    with pytest.raises(SystemExit):
        lab(Model())
    assert "another" in capsys.readouterr().err


def test_ctrl_c_waits_for_the_reply_that_is_paid_for(lab):
    def text(user):
        os.kill(os.getpid(), signal.SIGINT)
        return read_answer("", user)
    model = Model(text=text)
    with pytest.raises(SystemExit) as e:
        lab(model)
    assert e.value.code == 130 and len(model.of("text")) == 1 and lab.costs()[-1]["how"] == "reported"
    after = Model()
    lab(after)
    assert len(after.of("text")) == 3


# ------------------------------------------------------------------ the machine's checks
def test_the_checks_hold_for_a_good_run(lab):
    said = lab(Model())
    checks = lab.facts()["checks"]
    assert [c["ok"] for c in checks] == [True] * 4
    assert all(c["check"] in said and c["check"] in lab.page() for c in checks)


def good():
    topic = {"title": "It is short", "what": "One thing. And another.", "hit": "", "cites": []}
    step = {"text": "It runs.", "values": [{"name": "n", "actor": ""}]}
    return {"descriptions": [{"cl": 7, "text": "lift: take the\nnearest call first"}], "batches": [{
        "id": "B1", "name": "The lift", "short": "Lift", "issue": topic, "solution": dict(topic), "points": [], "others": [],
        "reasons": [{"cl": 7, "source": "description", "quote": "take the nearest call first"}], "disputes": [],
        "scenes": [{"point": "", "name": "One", "before": [step] * 3, "now": [step] * 3, "runs": 2, "runs_without_path": 1,
                    "offered": ["S1"]}]}]}


@pytest.mark.parametrize("n, break_it", [
    (0, lambda b: b["reasons"][0].update(quote="take the farthest call first")),
    (0, lambda b: b["disputes"].append({"quote": "take a call"})),
    (0, lambda b: b["issue"].update(what='The author says "take any call at all".')),
    (1, lambda b: b["issue"].update(title="x" * 61)),
    (1, lambda b: b["solution"].update(what="One. Two. Three.")),
    (1, lambda b: b["solution"].update(hit="x" * 221)),
    (1, lambda b: b.update(short="x" * 23)),
    (1, lambda b: b["points"].extend([{"kind": "check", "title": "x", "what": "x.", "hit": ""}] * 4)),
    (1, lambda b: b["scenes"][0].update(now=[{"text": "x" * 91, "values": []}] * 3)),
    (1, lambda b: b["scenes"][0].update(now=[{"text": "x", "values": []}] * 2)),
    (1, lambda b: b["scenes"][0].update(now=[{"text": "x", "values": [{"name": str(i), "actor": ""} for i in range(5)]}] * 3)),
    (2, lambda b: b["scenes"][0].update(offered=[])),
    (3, lambda b: b["scenes"][0].update(runs_without_path=2)),
    (3, lambda b: b.update(scenes=[]))])
def test_each_check_finds_its_fault(n, break_it):
    facts = good()
    assert all(c["ok"] for c in story.checks_of(facts))
    break_it(facts["batches"][0])
    found = story.checks_of(facts)
    assert not found[n]["ok"] and found[n]["faults"]


def test_the_picture_is_what_stands_there_at_the_end_of_each_step():
    act = Act.model_validate({"things": [
        {"id": "a", "kind": "box", "label": "A", "at": "left"}, {"id": "b", "kind": "dot", "at": "left", "shown": False},
        {"id": "l", "kind": "link", "ends": ["a", "b"], "shown": False}],
        "steps": [{"text": "1", "takes": 2, "source": "code", "moves": [
            {"thing": "b", "after": 1, "do": "go", "to": "right"}, {"thing": "b", "after": 0, "do": "appear"},
            {"thing": "l", "do": "appear"}]},
            {"text": "2", "takes": 2, "source": "code", "moves": [{"thing": "a", "do": "disappear"},
                                                                  {"thing": "b", "do": "label", "to": "new"}]}]})
    assert story.pictures(act, {"left": "Left lane", "right": "Right lane"}) == [
        ['box "A" at Left lane, plain', "dot b at Right lane, plain", "link from A to b, plain"],
        ['dot "new" at Right lane, plain', "link from A to new, plain"]]
