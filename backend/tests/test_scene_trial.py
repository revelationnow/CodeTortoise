"""lab/scene_trial.py tries animated scenes on public changes (spec 2026-12-25-animated-scenes §8): which it picks, what the model
is given, what it may cost, and what stays on the page. No network, no key, no browser."""
import importlib.util
import json
import re
import subprocess
import sys
import threading
from pathlib import Path

import httpx
import pytest
from test_scene_ideas import idea

from codetortoise.llm import chapter_prompt
from codetortoise.llm.ledger import Refused
from codetortoise.llm.scene_ideas import files_of
from codetortoise.scenes.check import problems
from codetortoise.scenes.model import Scene

SCRIPT = Path(__file__).resolve().parents[2] / "lab" / "scene_trial.py"
spec = importlib.util.spec_from_file_location("scene_trial", SCRIPT)
trial = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = trial
spec.loader.exec_module(trial)

KEY = "sk-test-0123456789"
WHY = "The lift took the oldest call first. People on the way had to watch it pass."


def lift(line):
    """The code of the prompt's own example, so that its scene is right for a change of it."""
    return "".join(f"/* line {n} */\n" for n in range(1, 18)) + f"""\
void serve(struct calls *calls, int floor)
{{
while (waiting(calls)) {{
    next = {line};
    move_to(next);
    open_doors();
    forget(calls, next);
}}
}}
"""


def function(name, body, lines=0):
    return f"int {name}(int a)\n{{\n" + "".join(f"\ta += {n};\n" for n in range(lines)) + f"\t{body}\n}}\n\n"


class Repo:
    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "lab@example.com")
        self.git("config", "user.name", "lab")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.folder), *args], check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, message, **files):
        """`files`: "a__b_c" is a/b.c; None deletes it."""
        for name, text in files.items():
            path = self.folder / re.sub(r"_(?=[a-z]+$)", ".", name.replace("__", "/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink() if text is None else path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def facts(self, sha="HEAD"):
        git = trial.Git(self.folder)
        return trial.facts_of(git, trial.commit(git, {"sha": sha}))

    def why(self, sha):
        git = trial.Git(self.folder)
        return trial.passed_over(git, trial.commit(git, {"sha": sha}))


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path / "repos" / "lift")
    r.commit("base", lift_c=lift("oldest(calls)"), a_c=function("a", "return a;"))
    return r


def many(n, first=0):
    return "".join(f"int v{i};\n" for i in range(first, first + n))


# ------------------------------------------------------------------ the choice
def test_the_rule_passes_over_what_it_names(repo):
    ok = f"lift: fix the order\n\n{WHY}"
    n = iter(range(1000, 100000, 1000))

    def sha(message, count=6, **files):
        return repo.commit(message, **(files or {"a_c": many(count, next(n))}))
    repo.commit("room", a_c=many(3, 1))
    assert repo.why(sha(ok, x_c=many(6))) == ""
    assert repo.why(sha(f"lift: go up\n\n{WHY} This is a bugfix.", x_c=many(5, 50))) == ""
    assert repo.why(sha(f"lift: use a prefix\n\n{WHY}")) == 'doesn\'t say "fix"'
    assert repo.why(sha("lift: fix it\n\nOnly one sentence here.\n\nReviewed-by: Some <a@example.com>\nCc: Two. Three. Four.")) \
        == "its body has fewer than 2 sentences"
    assert repo.why(sha(f'Revert "lift: fix the order"\n\n{WHY}')) == "a revert"
    assert repo.why(sha(f"lift: fix by going back\n\nThis reverts commit 1234567. {WHY}")) == "a revert"
    assert repo.why(sha(ok, y_c=many(4))) == "changes fewer than 5 lines of code"
    assert repo.why(sha(ok, z_c=many(151))) == "changes more than 150 lines of code"
    assert repo.why(sha(ok, z_c=many(1), y_cc=many(150))) == "changes more than 150 lines of code"
    assert repo.why(sha(ok, **{f"f{i}_h": many(2) for i in range(5)})) == "changes more than 4 code files"
    assert repo.why(sha(ok, README_md=many(9), t__test_a_c=many(9), tests__b_c=many(9))) == "changes no code outside tests"
    assert repo.why(sha(ok, tests__b_c=many(400), y_cpp=many(9))) == ""                    # the tests aren't counted


def test_merges_and_commits_whose_parent_is_missing_are_passed_over(repo, tmp_path):
    repo.git("switch", "-qc", "side")
    repo.commit(f"a: fix it\n\n{WHY}", a_c=many(6))
    repo.git("switch", "-q", "main")
    repo.commit("other", other_c=many(1))
    repo.git("merge", "-q", "--no-ff", "side", "-m", f"Merge a fix\n\n{WHY}")
    assert repo.why("HEAD") == "a merge"
    repo.commit(f"a: fix it more\n\n{WHY}", a_c=many(12))
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{repo.folder}", str(shallow)], check=True)
    found, why = trial.pick_from(trial.Git(shallow), "x/lift")
    assert found == [] and why == {"its parent isn't in the clone": 1}


def test_a_change_whose_files_are_missing_is_passed_over_and_not_fetched(repo, tmp_path):
    repo.commit(f"a: fix it\n\n{WHY}", a_c=many(12))
    repo.git("config", "uploadpack.allowFilter", "true")
    bare = tmp_path / "bare"
    subprocess.run(["git", "clone", "-q", "--bare", "--filter=blob:none", f"file://{repo.folder}", str(bare)], check=True)
    assert trial.pick_from(trial.Git(bare), "x/lift")[1]["not all of it is in the clone"] == 1


def picked(repo, monkeypatch, out, projects=("x/lift",)):
    monkeypatch.setattr(trial, "PROJECTS", list(projects))
    monkeypatch.setattr(trial, "TYPO_IN", projects[0])
    trial.main(["pick", "--out", str(out), "--repos", str(repo.folder.parent)])
    return json.loads((out / "changes.json").read_text())


def test_the_newest_two_are_chosen_the_next_five_are_spares_and_one_typo(repo, tmp_path, monkeypatch, capsys):
    repo.commit("a: fix a typo", a_c=function("a", "return a; /* the lfit */"))
    old = repo.commit("a: a typo", a_c=function("a", "return a; /* the lift */"))
    shas = [repo.commit(f"a: fix number {i}\n\n{WHY}", a_c=many(6, i * 100)) for i in range(9)]
    repo.commit("docs: no code")
    found = picked(repo, monkeypatch, tmp_path / "out")
    assert [c["sha"] for c in found] == [*reversed(shas[2:]), old]
    assert [c["state"] for c in found] == ["chosen"] * 2 + ["spare"] * 5 + ["typo"]
    assert set(found[0]) == {"id", "project", "sha", "state"} and found[0]["id"] == f"lift-{shas[8][:8]}"
    said = capsys.readouterr().out
    assert f"https://github.com/x/lift/commit/{shas[8]}" in said and "a: fix number 8" in said and '1 doesn\'t say "fix"' in said
    (tmp_path / "out" / "changes.json").write_text(json.dumps(found[:1]))               # a choice changed by hand stays
    assert picked(repo, monkeypatch, tmp_path / "out") == found[:1]


def test_a_missing_clone_is_told_and_nothing_is_fetched(repo, tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit):
        picked(repo, monkeypatch, tmp_path / "out", ["x/lift", "x/gone"])
    assert "no clone of x/gone" in capsys.readouterr().err and not (tmp_path / "out" / "changes.json").exists()


# ------------------------------------------------------------------ the input
def test_both_versions_of_a_changed_function_are_given_and_what_calls_it(repo):
    rest = function("user", "return a_(a);") + function("helper", "return 1;") + function("far", "return 2;")
    repo.commit("base2", a_c=function("a_", "return helper(a);") + rest)
    repo.commit("fix", a_c=function("a_", "return helper(a) + 1;") + rest)
    f = repo.facts()
    assert [(s.id, s.side, s.first, len(s.rows), s.changed, s.label) for s in f.code] == [
        ("C1", "before", 1, 4, [3], "a_"), ("C2", "after", 1, 4, [3], "a_")]
    assert [(s.id, s.label) for s in f.around] == [("L1", "user, calls a_"), ("L2", "helper, is called by the changed code")]
    assert f.whole == ["a_"] and f.causes == f.places == f.offered == f.covered == []
    old, new = f.texts["a.c"]
    assert "\treturn helper(a);" in old and "\treturn helper(a) + 1;" in new and len(new) == 20
    assert f.batch.cls[0].author_text == "fix"
    asked = chapter_prompt.prompt(f)
    assert "L1 | NEW | a.c lines 6 to 9 | user, calls a_" in asked.text and "\treturn a_(a);" in asked.text
    assert "far" not in asked.text
    assert {"C1", "C2", "L1", "L2", "D1"} <= asked.ids
    assert "the unchanged functions round them" in chapter_prompt.prompt(f, 1000).text


def test_a_function_that_only_gains_lines_is_given_in_both_versions(repo):
    repo.commit("base2", a_c=function("a", "return a;"))
    repo.commit("fix", a_c=function("a", "if (a < 0)\n\t\treturn 0;\n\treturn a;"))
    f = repo.facts()
    assert [(s.side, s.changed) for s in f.code] == [("before", []), ("after", [3, 4])]


def test_a_long_function_is_cut_to_the_lines_round_the_changes(repo):
    old = function("a", "return a;", 400)
    repo.commit("base2", a_c=old)
    repo.commit("fix", a_c=old.replace("a += 200;", "a += 2;\n\ta += 3;"))
    f = repo.facts()
    for side in ("before", "after"):
        mine = [s for s in f.code if s.side == side]
        assert 100 < sum(len(s.rows) for s in mine) <= 120 and mine[0].first == 1
        assert any(s.first < 180 and s.first + len(s.rows) > 220 or 203 in range(s.first, s.first + len(s.rows)) for s in mine)
    assert f.whole == []


def test_the_functions_round_a_change_are_limited(repo):
    rest = "".join(function(f"user{i}", "return a_(a);", 50) for i in range(9)) + function("long", "return a_(a);", 300)
    repo.commit("base2", a_c=function("a_", "return 1;") + rest)
    repo.commit("fix", a_c=function("a_", "return 2;") + rest)
    around = repo.facts().around
    assert 100 < sum(len(s.rows) for s in around) <= 200 and len({s.id for s in around}) == len(around)


def test_a_renamed_a_new_and_a_deleted_file(repo):
    body = function("a", "return a;", 12)
    repo.commit("base2", a_c=body, gone_c=many(9))
    repo.commit("fix", a_c=None, b_c=body.replace("return a;", "return -a;"), gone_c=None, new_c=function("new", "return a;"))
    f = repo.facts()
    assert set(f.texts) == {"b.c", "gone.c", "new.c"}
    assert f.texts["b.c"][0] != f.texts["b.c"][1] and f.texts["gone.c"][1] == [] and f.texts["new.c"][0] == []
    sides = {(s.path, s.side) for s in f.code}
    assert sides == {("b.c", "before"), ("b.c", "after"), ("gone.c", "before"), ("new.c", "after")}


def test_a_change_outside_functions_is_given_with_a_few_lines(repo):
    repo.commit("base2", a_h=many(30))
    repo.commit("fix", a_h=many(30).replace("int v15;", "long v15;"))
    assert [(s.side, s.first, len(s.rows), s.changed) for s in repo.facts().code] == [
        ("before", 13, 7, [16]), ("after", 13, 7, [16])]


def test_a_scene_can_be_right_for_what_is_given(repo):
    repo.commit(f"lift: fix the order\n\n{WHY}", lift_c=lift("nearest_ahead(calls, floor)"))
    assert problems(Scene.model_validate(idea("One")), files_of(repo.facts())) == []


# ------------------------------------------------------------------ a run, with a scripted model behind the real client
def scripted(**change):
    """Answers each kind of request; `change` gives another answer to one kind: a dict, a response or an exception."""
    def answer(request):
        body = json.loads(request.content)
        assert request.headers["x-api-key"] == KEY
        user, system = body["messages"][0]["content"], body["system"]
        images = isinstance(user, list)
        user = user[-1]["text"] if images else user
        kind = "chapter" if system.startswith("You are a senior") else "judge" if system.startswith("You check") else \
            "again" if "SCENES TO DRAW AGAIN:" in user else "scenes"
        asked.append((kind, images))
        ids = re.findall(r"^ *(\d+\.[A-Z]\S*) \| ", user, re.M)
        out = {"chapter": {"before": {"text": "The lift took the oldest call first.", "cites": ["C1"]},
                           "now": {"text": "It takes the nearest call.", "cites": ["C2"]}},
               "scenes": {"best": 1, "scenes": [idea("One"), idea("Two"), idea("Three", ("now.steps.1.runs.0.line", 99))]},
               "again": {"scenes": []},
               "judge": {"verdicts": [{"id": i, "why": "", "right": True} for i in ids]}}[kind]
        out = change.get(kind, out)
        out = out(user) if callable(out) else out
        if isinstance(out, Exception):
            raise out
        if isinstance(out, httpx.Response):
            return out
        return httpx.Response(200, json={"content": [{"type": "text", "text": json.dumps(out)}], "stop_reason": "end_turn",
                                         "usage": {"input_tokens": 10_000, "output_tokens": 5_000}})
    asked = []
    return lambda change: httpx.MockTransport(answer), asked


@pytest.fixture
def lab(repo, tmp_path, monkeypatch):
    """Two changes that are picked, and a way to run the script on them."""
    repo.commit(f"lift: fix </script><b>one\n\n{WHY}", lift_c=lift("nearest_ahead(calls, floor)"))
    repo.commit("back", lift_c=lift("oldest(calls)"))
    repo.commit(f"lift: fix two\n\n{WHY}", lift_c=lift("nearest_ahead(calls, floor)"))
    out, config = tmp_path / "out", tmp_path / "config.yaml"
    config.write_text(f"""llm:
  strong: {{base_url: "https://model.test/v1", api: messages, model: big, key_env: LAB_KEY, temperature: null}}
scene_trial: {{repos: "{repo.folder.parent}"}}
""")
    player = tmp_path / "scenes.js"
    player.write_text("/* the player */")
    monkeypatch.setattr(trial, "SCRIPT", player)
    monkeypatch.setattr(trial.Browser, "sheets",
                        lambda self, drawings: [b"\x89PNG " + d["scene"]["name"].encode() for d in drawings])
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(trial, "CHANGED", (2, 150))
    found = picked(repo, monkeypatch, out)

    class Lab:
        folder, ids = out, [c["id"] for c in found]

        def __call__(self, sender, *args, command="run"):
            monkeypatch.setenv("LAB_KEY", KEY)
            trial.main([command, "--out", str(out), "--config", str(config), *args], sender)

        def result(self, n):
            return json.loads((out / self.ids[n] / "result.json").read_text())

        def page(self):
            return (out / "page.html").read_text()

        def data(self):
            return json.loads(re.search(r'id="data">(.*?)</script>', self.page(), re.S)[1])

        def costs(self):
            return [json.loads(row) for row in (out / "costs.jsonl").read_text().splitlines()]
    return Lab()


def test_a_run_keeps_all_and_a_second_one_sends_nothing(lab, repo, capsys):
    sender, asked = scripted()
    lab(sender)
    assert asked == [("chapter", False), ("scenes", False), ("judge", True), ("again", False)] * 2
    said = capsys.readouterr().out
    assert "Spent in all $1.12 of $15.00, in 8 requests" in said               # 8 times 10,000 in and 5,000 out
    n = len(asked)
    lab(sender)
    lab(sender, "--again")                                                    # the kept replies answer the same prompts
    assert len(asked) == n
    folder = lab.folder / lab.ids[0]
    assert {p.name for p in folder.iterdir()} >= {"facts.json", "change.json", "result.json", "calls", "sheets"}
    assert {p.name for p in (folder / "sheets").iterdir()} == {"ideas-look1-1.png", "ideas-look1-2.png"}
    first = json.loads((folder / "calls" / "call-1" / "1.json").read_text())
    assert first["request"]["system"].startswith("You are a senior") and "oldest call first" in json.dumps(first["response"])
    item = lab.data()["items"][0]
    assert [t["name"] for t in item["told"]] == ["Before", "Now"] and [s["marked"] for s in item["scenes"]] == [False, True]
    assert len(item["left"]) == 1 and item["left"][0].startswith('"Three" is left out: ') and item["scenes"][0]["rows"]
    assert item["message"] == [WHY] and item["link"].startswith("https://github.com/x/lift/commit/")


def test_nothing_kept_holds_the_key_or_a_path_of_this_machine(lab, repo, capsys):
    said = httpx.Response(401, json={"error": {"message": f"bad key {KEY}, that is sk-te...789"}})
    lab(scripted(chapter=said)[0])
    lab(scripted()[0])
    out = "".join(capsys.readouterr())
    kept = [p for p in lab.folder.rglob("*") if p.is_file()]
    assert KEY not in out and "sk-te" not in out and "<key>" in out and len(kept) > 10
    for p in kept:
        assert KEY.encode() not in p.read_bytes(), p
    assert str(repo.folder.parent.parent) not in lab.page()


@pytest.mark.parametrize("bad", ["", "sk-a\nb", "sk-é", "sk a"])
def test_a_key_that_can_t_be_one_is_never_shown(bad, lab, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LAB_KEY", bad)
    with pytest.raises(SystemExit):
        trial.main(["run", "--out", str(lab.folder), "--config", str(tmp_path / "config.yaml")], scripted()[0])
    said = "".join(capsys.readouterr())
    assert "LAB_KEY" in said and (not bad or bad not in said)


def test_dry_run_and_page_need_no_key_and_send_nothing(lab, monkeypatch, capsys):
    monkeypatch.delenv("LAB_KEY", raising=False)

    def never(change):
        raise AssertionError("it asked")
    for command in ("dry-run", "page"):
        trial.main([command, "--out", str(lab.folder), "--config", str(lab.folder.parent / "config.yaml")], never)
    said = capsys.readouterr().out
    assert lab.ids[0] in said and "Together about $" in said and "Nothing was sent" in said
    assert "Suggest animated scenes" in (lab.folder / lab.ids[0] / "dry-run" / "scenes.txt").read_text()
    assert [i["status"] for i in lab.data()["items"]] == ["Not run yet."] * 2


def test_the_limit_stops_before_the_call_that_could_pass_it(lab, capsys):
    sender, asked = scripted()
    lab(sender, "--limit-usd", "1.0")                       # a scenes call may cost over $0.70, and $0.14 is spent on each
    assert asked == [("chapter", False), ("scenes", False), ("judge", True)][:len(asked)] and 1 <= len(asked) < 4
    spent = sum(r.get("cost", 0) for r in lab.costs())
    refused = 0.14 * len(asked)
    assert spent == pytest.approx(refused) and "Stopped: " in capsys.readouterr().out
    items = lab.data()["items"]
    assert "spending limit" in items[0]["status"] and items[0]["told"] and items[1]["status"] == "Not run yet."
    lab(sender)                                             # with more room it goes on, and pays for nothing twice
    assert [k for k, _ in asked].count("chapter") == 2 and [i["status"] for i in lab.data()["items"]] == ["", ""]


def test_one_failing_change_leaves_the_others(lab):
    def chapter(user):
        return httpx.ReadTimeout("late") if "<b>one" in user else {"before": {"text": "It took the oldest call.", "cites": ["C1"]},
                                                                  "now": {"text": "It takes the nearest call.", "cites": ["C2"]}}
    lab(scripted(chapter=chapter)[0])
    assert [lab.result(n)["state"] for n in (0, 1)] == ["done", "failed"]
    assert len(lab.data()["items"][0]["scenes"]) == 2 and "Something went wrong" in lab.data()["items"][1]["status"]


def test_a_reply_that_never_came_counts_with_its_largest_cost(lab, capsys):
    lab(scripted(scenes=httpx.ReadTimeout("late"))[0], "--only", lab.ids[0])
    sent, booked = [r for r in lab.costs() if r["request"] == 2]
    assert sent["what"] == "draw_scenes B1" and booked["cost"] == sent["largest"] > 32768 * 20 / 1e6
    assert "ReadTimeout" in booked["how"]
    assert "1 of them reported no tokens" in capsys.readouterr().out


def test_none_is_shown_with_its_reason(lab):
    lab(scripted(scenes={"none_because": "It only renames a variable.", "scenes": []})[0])
    assert [(i["none"], i["scenes"], i["status"]) for i in lab.data()["items"]] == [("It only renames a variable.", [], "")] * 2


def test_a_script_s_end_in_a_message_stays_text(lab):
    lab(scripted()[0])
    assert lab.data()["items"][1]["heading"] == "lift: fix </script><b>one"
    assert lab.page().count("</script>") == 2 and "<b>" not in lab.page()


def test_without_a_browser_the_code_is_still_judged(lab, monkeypatch):
    def broken(self, drawings):
        raise RuntimeError("no browser")
    monkeypatch.setattr(trial.Browser, "sheets", broken)
    sender, asked = scripted()
    lab(sender)
    assert ("judge", False) in asked and ("judge", True) not in asked
    assert "nobody looked at the pictures (RuntimeError: no browser)" in lab.data()["items"][0]["more"][0]


def test_a_wish_is_sent_once_and_shown_beside_the_first_drawing(lab):
    lab(scripted()[0])
    new = {"scenes": [{"scene_number": 0, "changed": "It is slower.", "scene": idea("Slow", ("now.steps.0.takes", 3.8))}]}
    sender, asked = scripted(again=new)
    lab(sender, "--only", lab.ids[0], "--text", "Slower, please.", command="wish")
    lab(sender, command="wish")
    assert asked == [("again", False), ("judge", True)]
    [w] = lab.data()["items"][0]["wishes"]
    assert (w["wish"], w["changed"], w["notes"]) == ("Slower, please.", "It is slower.", [])
    assert (w["first"]["scene"]["name"], w["again"]["scene"]["name"]) == ("Two", "Slow")


def test_a_wish_that_fails_the_check_is_shown_with_what_was_said(lab):
    lab(scripted()[0])
    lab(scripted(again={"scenes": [{"scene_number": 0, "changed": "", "scene": idea("Slow")}]},
                 judge=lambda user: {"verdicts": [{"id": "1.B2", "why": "It climbs.", "right": False}]})[0],
        "--only", lab.ids[0], "--text", "Down first.", "--scene", "1", command="wish")
    [w] = lab.data()["items"][0]["wishes"]
    assert w["first"]["scene"]["name"] == "One" and w["again"]
    assert "A second look found this wrong: Before, step 2: It climbs." in w["notes"] and "said nothing of" in w["notes"][1]


# ------------------------------------------------------------------ money
def body(limit=32768, content="x" * 3000):
    return {"max_tokens": limit, "messages": [{"role": "user", "content": content}]}


def test_the_largest_cost_counts_images_and_the_whole_output():
    plain = trial._largest(body())
    assert plain > (3000 * 4 + 32768 * 20) / 1e6
    image = {"type": "image", "source": {"type": "base64", "data": "A" * 10**6}}
    assert trial._largest(body(content=[image, image, {"type": "text", "text": "x" * 3000}])) - plain == pytest.approx(
        2 * 4784 * 4 / 1e6, abs=1e-4)
    with pytest.raises(Refused):
        trial._largest(body(None))


def test_cost_is_what_the_api_bills():
    def of(**usage):
        return trial._reported(json.dumps({"usage": usage}).encode())
    million = 1_000_000
    assert of(input_tokens=million, output_tokens=million)[0] == 24
    cached = of(input_tokens=0, output_tokens=0, cache_read_input_tokens=million, cache_creation_input_tokens=million)
    assert cached[0] == pytest.approx(8.2)
    # in the other two APIs, what was cached is part of the input, and thinking part of the output
    assert of(prompt_tokens=million, completion_tokens=million, completion_tokens_details={"reasoning_tokens": 9})[0] == 24
    assert of() is None and trial._reported(b"no JSON") is None and trial._reported(b"[]") is None


def test_requests_side_by_side_never_pass_the_limit(tmp_path):
    budget, going, most = trial.Budget(tmp_path / "costs.jsonl", 1.0), [], []

    def one():
        try:
            for _ in range(10):
                n = budget.reserve("a", "x", 0.3)
                going.append(n)
                most.append(len(going))
                going.remove(n)
                budget.book(n, 0.05, "reported")
        except Refused:
            pass
    threads = [threading.Thread(target=one) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert not any(t.is_alive() for t in threads)
    assert max(most) <= 3 and 0.7 < budget.spent <= 1.0            # it waited for room, and only stopped when there was none


def test_what_was_sent_before_a_crash_is_counted(tmp_path):
    path = tmp_path / "costs.jsonl"
    trial.Budget(path, 1.0).reserve("a", "x", 0.6)          # and then nothing
    again = trial.Budget(path, 1.0)
    assert again.spent == again.of("a") == 0.6
    assert again.reserve("b", "x", 0.3) == 2
    again.book(2, 0.1, "reported")
    with pytest.raises(Refused, match=r"\$0.70 is spent"):
        again.reserve("b", "x", 0.6)
    with pytest.raises(Refused):                            # and none after it, however small
        again.reserve("b", "x", 0.01)


def test_only_one_run_at_a_time_uses_a_folder(tmp_path, capsys):
    with trial.alone(tmp_path), pytest.raises(SystemExit), trial.alone(tmp_path):
        pass
    assert "another run" in capsys.readouterr().err


def test_an_author_s_lines_are_joined_but_not_a_list():
    assert trial.unwrapped("One\ntwo.\n\n- a\n- b\n\n    code();\n") == ["One two.", "- a\n- b", "    code();"]
