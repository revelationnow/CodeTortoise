"""lab/scene_trial.py tries animated scenes on public changes (spec 2026-12-25-animated-scenes §8): which it picks, what the model
is given, what it may cost, and what stays on the page. No network, no key, no browser."""
import gc
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

import httpx
import pytest
from test_scene_ideas import ACTOR, again, drew, idea
from test_scene_judge import redone, says

from codetortoise.llm import chapter_prompt
from codetortoise.llm.ledger import Refused
from codetortoise.llm.scene_prompt import files_of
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


def test_tests_under_t_are_no_code(repo):
    assert repo.why(repo.commit(f"a: fix it\n\n{WHY}", t__helper__x_c=many(9))) == "changes no code outside tests"
    assert repo.why(repo.commit(f"a: fix it\n\n{WHY}", src__t__x_c=many(9))) == ""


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
    assert [(s.id, s.label) for s in f.around] == [("L1", "user, calls a_"), ("L2", "helper, is called by a_")]
    assert f.whole == ["a_"] and f.causes == f.places == f.offered == f.covered == []
    old, new = f.texts["a.c"]
    assert "\treturn helper(a);" in old and "\treturn helper(a) + 1;" in new and len(new) == 20
    assert f.batch.cls[0].author_text == "fix"
    asked = chapter_prompt.prompt(f)
    assert "L1 | NEW | a.c lines 6 to 9 | user, calls a_" in asked.text and "\treturn a_(a);" in asked.text
    assert "far" not in asked.text
    assert {"C1", "C2", "L1", "L2", "D1"} <= asked.ids
    assert "the unchanged functions round them" in chapter_prompt.prompt(f, 1000).text


def neighbours(repo, before, after, **more):
    """What is said of the functions round a change of a.cc."""
    repo.commit("base2", a_cc=before, **more)
    repo.commit("fix", a_cc=after)
    return [s.label for s in repo.facts().around]


def test_a_function_that_reads_as_before_is_not_changed(repo):
    """A diff may take the end of the function before a new one for new."""
    old, new = "int old(int a)\n{\n\treturn a;\n}\n", "\nint fresh(int a)\n{\n\ta = old(a);\n\treturn a;\n}\n"
    repo.commit("base2", a_c=old)
    repo.commit("fix", a_c=old + new)
    file = trial._File("a.c", old, old + new)
    file.changed["after"] = {4, *range(5, 10)}              # as such a diff would have it
    assert file.names() == {"fresh"}
    f = repo.facts()
    assert f.whole == ["fresh"] and [s.label for s in f.around] == ["old, is called by fresh"]


def test_a_call_on_another_object_makes_no_neighbour(repo):
    def code(n):
        return (f"int Log::Recover(Status s) {{\n  s.status();\n  s->status();\n  this->Own();\n  Free();\n  return {n};\n}}\n\n"
                "int Cursor::status() {\n  return 1;\n}\n\nint Log::Own() {\n  return 2;\n}\n\nint Free() {\n  return 3;\n}\n\n"
                "int Set::Shrink() {\n  versions.Recover(1);\n  versions->Recover(1);\n}\n\n"
                "int Log::Open() {\n  return Recover(1);\n}\n\nint main() {\n  Log::Recover(1);\n  Set::Recover(1);\n}\n")
    assert neighbours(repo, code(1), code(2)) == [
        "Log::Open, calls Log::Recover", "main, calls Log::Recover", "Log::Own, is called by Log::Recover",
        "Free, is called by Log::Recover"]


@pytest.mark.parametrize("call, own", [
    ("x->\n      Own();", False), ("x.  // the other\n      Own();", False), ("x-> /* the\n other */\n\n  Own();", False),
    ('at("http://x")->Own();', False), ("Set<int>::Own();", False), ("Set ::Own();", False),
    ("this->\n      Own();", True), ("Log ::Own();", True), ("x = 1;  // x->\n  Own();", True)])
def test_what_a_call_is_on_may_stand_on_the_line_before(repo, call, own):
    def code(n):
        return (f"int Log::Go() {{\n  {call}\n  return {n};\n}}\n\n"
                "int Log::Own() {\n  return 2;\n}\n\nint Own() {\n  return 3;\n}\n")
    assert neighbours(repo, code(1), code(2)) == ["Log::Own, is called by Log::Go"] * own


@pytest.mark.parametrize("call", ["return ::Own();", "if (n) n++; else ::Own();", "return n + ::Own();"])
def test_a_call_from_the_outermost_scope_makes_a_neighbour(repo, call):
    def code(n):
        return (f"int Log::Go(int n) {{\n  n += {n};\n  {call}\n}}\n\n"
                "int Log::Own() {\n  return 2;\n}\n\nint Own() {\n  return 3;\n}\n")
    assert neighbours(repo, code(1), code(2)) == ["Own, is called by Log::Go"]


def test_a_name_with_several_owners_makes_no_neighbour(repo):
    def code(n):
        return (f"int New::Go() {{\n  Reset();\n  Old::Go();\n  Twice();\n  return {n};\n}}\n\n"
                "int Old::Go() {\n  return 1;\n}\n\nint Old::Run() {\n  return Go();\n}\n\n"
                "int Other::Run() {\n  return Go();\n}\n\n"
                "int Old::Reset() {\n  return 1;\n}\n\nint Reset() {\n  return 1;\n}\n\n"
                "int Twice(int a) {\n  return 1;\n}\n\nint Twice() {\n  return 1;\n}\n")
    assert neighbours(repo, code(1), code(2)) == ["Old::Go, is called by New::Go"]


def test_a_parameter_a_macro_or_another_file_s_static_is_no_neighbour(repo):
    def code(n):
        return (f"#define wrap(x) (x)\nstatic int go(int (*hash)(int)) {{\n  hash(1);\n  wrap(1);\n  "
                f"hidden();\n  open_();\n  return {n};\n}}\n\nint hash(int a) {{\n  return 1;\n}}\n\n"
                f"int wrap(int a) {{\n  return 1;\n}}\n")
    other = "static int hidden() {\n  return 1;\n}\n\nint open_() {\n  return go(0);\n}\n\nint z = %d;\n"
    repo.commit("base2", a_cc=code(1), b_cc=other % 1)
    repo.commit("fix", a_cc=code(2), b_cc=other % 2)
    assert [s.label for s in repo.facts().around] == ["open_, is called by go"]            # it calls the static go of its own file


def test_a_name_that_is_read_with_its_type_loses_the_type():
    pf = trial.parse_source("a.h", "", "auto")
    pf.functions = [trial.FuncDef("XXH_errorcode\nupdate", "XXH_errorcode\nupdate", 1, 2, "", "")]
    pf.calls = [trial.CallSite("XXH_errorcode\nupdate", "x", 1)]
    trial.name_only(pf)
    assert (pf.functions[0].qualname, pf.functions[0].name, pf.calls[0].caller) == ("update", "update", "update")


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
def _told():
    return {"kind": "changed",
            "issue": {"title": "Oldest call first", "what": "The lift took the oldest call first.", "hit": "", "cites": ["C1"]},
            "solution": {"title": "Nearest call first", "what": "It takes the nearest call.", "hit": "", "cites": ["C2"]}}


FAULTY = {"scene": drew(idea("One", ACTOR))}               # it goes back once


def scripted(**change):
    """Answers each kind of request; `change` gives another answer to one kind: a dict, a response or an exception."""
    def answer(request):
        body = json.loads(request.content)
        assert request.headers["x-api-key"] == KEY
        user, system = body["messages"][0]["content"], body["system"]
        images = isinstance(user, list)
        user = user[-1]["text"] if images else user
        kind = "chapter" if system.startswith("You are a senior") else "judge" if system.startswith("You check") else \
            "again" if "THE SCENE TO DRAW AGAIN:" in user else "scene"
        asked.append((kind, images))
        out = {"chapter": _told(), "scene": drew(idea("One")), "again": again(redone("Better")), "judge": says()}[kind]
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
    assert asked == [("chapter", False), ("scene", False), ("judge", True)] * 2
    said = capsys.readouterr().out
    assert "Spent in all $0.84 of $15.00, in 6 requests" in said               # 6 times 10,000 in and 5,000 out
    n = len(asked)
    lab(sender)
    lab(sender, "--again")                                                    # the kept replies answer the same prompts
    assert len(asked) == n
    folder = lab.folder / lab.ids[0]
    assert {p.name for p in folder.iterdir()} >= {"facts.json", "change.json", "result.json", "calls", "sheets"}
    assert {p.name for p in (folder / "sheets").iterdir()} == {"scene-look1.png"}
    first = json.loads((folder / "calls" / "call-1" / "1.json").read_text())
    assert first["request"]["system"].startswith("You are a senior") and "oldest call first" in json.dumps(first["response"])
    item = lab.data()["items"][0]
    assert [t["name"] for t in item["told"]] == ["The issue", "The solution"]
    [scene] = item["scenes"]
    assert scene["marked"] and scene["rows"] and scene["scene"]["name"] == "One" and item["left"] == []
    assert item["message"] == [WHY] and item["link"].startswith("https://github.com/x/lift/commit/")


def test_a_scene_that_is_wrong_goes_back_once(lab):
    sender, asked = scripted(**FAULTY)
    lab(sender, "--only", lab.ids[0])
    assert [k for k, _ in asked] == ["chapter", "scene", "again", "judge"]
    assert [s["scene"]["name"] for s in lab.data()["items"][0]["scenes"]] == ["Better"]
    lab(scripted(**FAULTY, again=again(idea("One", ACTOR)))[0], "--only", lab.ids[1])
    item = lab.data()["items"][1]
    assert item["scenes"] == [] and item["left"][0].startswith('"One" is left out: ')
    assert item["none"] == "The scene did not hold up when it was checked."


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
    assert "Draw 1 animated scene" in (lab.folder / lab.ids[0] / "dry-run" / "scene.txt").read_text()
    assert [i["status"] for i in lab.data()["items"]] == ["Not run yet."] * 2


def test_the_limit_stops_before_the_call_that_could_pass_it(lab, capsys):
    sender, asked = scripted()
    lab(sender, "--limit-usd", "1.0")                       # a scene's call may cost over $0.70, and $0.14 is spent on each
    assert asked == [("chapter", False), ("scene", False), ("judge", True)][:len(asked)] and 1 <= len(asked) < 4
    spent = sum(r.get("cost", 0) for r in lab.costs())
    refused = 0.14 * len(asked)
    assert spent == pytest.approx(refused) and "Stopped: " in capsys.readouterr().out
    items = lab.data()["items"]
    assert "spending limit" in items[0]["status"] and items[0]["told"] and items[1]["status"] == "Not run yet."
    lab(sender)                                             # with more room it goes on, and pays for nothing twice
    assert [k for k, _ in asked].count("chapter") == 2 and [i["status"] for i in lab.data()["items"]] == ["", ""]


def test_the_limit_in_force_is_said_before_anything_is_sent(lab, tmp_path, capsys):
    config = tmp_path / "config.yaml"
    config.write_text(config.read_text().replace("scene_trial: {", "scene_trial: {limit_usd: 9, "))
    for args, limit in (((), "9.00"), (("--limit", "2.5"), "2.50"), (("--limit", "20"), "20.00")):
        lab(scripted()[0], *args)
        assert capsys.readouterr().out.startswith(f"The limit is ${limit} for all runs in this folder; $")
    assert "$0.84 of it is spent" in [lab(scripted()[0]), capsys.readouterr().out][1]


@pytest.mark.parametrize("bad", ["nan", "inf", "0", "-1"])
@pytest.mark.parametrize("where", ["command", "config"])
def test_a_limit_that_limits_nothing_is_refused(bad, where, lab, tmp_path, capsys):
    config = tmp_path / "config.yaml"
    if where == "config":
        config.write_text(config.read_text().replace("scene_trial: {", f"scene_trial: {{limit_usd: '{bad}', "))
    sender, asked = scripted()
    with pytest.raises(SystemExit):
        lab(sender, *([f"--limit={bad}"] if where == "command" else []))
    assert not asked and "limit" in capsys.readouterr().err


def test_chapter_texts_of_an_older_folder_are_used_again(lab, tmp_path, capsys):
    lab(scripted()[0])
    old = lab.folder

    def there():
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in old.rglob("*") if p.is_file()}
    gc.collect()                                                              # closes the first run's database, which writes to it
    before, new = there(), tmp_path / "new"
    new.mkdir()
    shutil.copy(old / "changes.json", new)
    capsys.readouterr()
    args = ("--out", str(new), "--texts-from", str(old))
    sender, asked = scripted()
    lab(sender, *args)
    said = capsys.readouterr().out
    assert [k for k, _ in asked] == ["scene", "judge"] * 2                     # the scenes are asked for anew
    assert all(f"{i}: its chapter text is used again" in said for i in lab.ids)
    assert there() == before
    first = json.loads((new / lab.ids[0] / "result.json").read_text())
    assert first["chapter"] == lab.result(0)["chapter"] and first["state"] == "done"
    assert sum(r.get("cost", 0) for r in map(json.loads, (new / "costs.jsonl").read_text().splitlines())) == pytest.approx(0.56)


def test_a_chapter_text_for_another_prompt_or_none_is_written_anew(lab, tmp_path, monkeypatch, capsys):
    lab(scripted()[0], "--only", lab.ids[0])
    new = tmp_path / "new"
    new.mkdir()
    shutil.copy(lab.folder / "changes.json", new)
    monkeypatch.setattr("codetortoise.llm.chapters.SYSTEM", "You are a senior engineer.")
    capsys.readouterr()
    sender, asked = scripted()
    lab(sender, "--out", str(new), "--texts-from", str(lab.folder))
    said = capsys.readouterr().out
    assert [k for k, _ in asked].count("chapter") == 2
    assert f"{lab.ids[0]}: its chapter text is written anew: the older one doesn't answer today's prompt" in said
    assert f"{lab.ids[1]}: its chapter text is written anew: the older folder has none" in said


def test_texts_can_t_come_from_a_folder_without_any(lab, tmp_path, capsys):
    sender, asked = scripted()
    for folder in (tmp_path / "none", lab.folder):
        with pytest.raises(SystemExit):
            lab(sender, "--texts-from", str(folder))
    assert not asked and not (tmp_path / "none").exists()


def test_a_spare_runs_only_by_its_id(lab):
    path = lab.folder / "changes.json"
    found = json.loads(path.read_text())
    found[1]["state"] = "spare"
    path.write_text(json.dumps(found))
    lab(scripted()[0])
    assert not (lab.folder / lab.ids[1] / "result.json").exists()
    lab(scripted()[0], "--only", lab.ids[1])
    assert lab.result(1)["state"] == "done" and len(lab.data()["items"]) == 2


def test_one_failing_change_leaves_the_others(lab):
    def chapter(user):
        return httpx.ReadTimeout("late") if "<b>one" in user else _told()
    lab(scripted(chapter=chapter)[0])
    assert [lab.result(n)["state"] for n in (0, 1)] == ["done", "failed"]
    assert len(lab.data()["items"][0]["scenes"]) == 1 and "Something went wrong" in lab.data()["items"][1]["status"]


def test_a_reply_that_never_came_counts_with_its_largest_cost(lab, capsys):
    lab(scripted(scene=httpx.ReadTimeout("late"))[0], "--only", lab.ids[0])
    sent, booked = [r for r in lab.costs() if r["request"] == 2]
    assert sent["what"] == "draw_scenes B1" and booked["cost"] == sent["largest"] > 32768 * 20 / 1e6
    assert "ReadTimeout" in booked["how"]
    assert "1 of them reported no tokens" in capsys.readouterr().out


def reply(text, stop="end_turn"):
    return lambda user: httpx.Response(200, json={"content": [{"type": "text", "text": text}], "stop_reason": stop,
                                                  "usage": {"input_tokens": 10_000, "output_tokens": 5_000}})


BAD = {"timeout": lambda user: httpx.ReadTimeout("late"), "cut off": reply('{"scene": {"na', "max_tokens"),
       "refusal": reply("", "refusal"), "no JSON": reply("I would rather not."), "nothing": reply("{}"),
       "400": lambda user: httpx.Response(400, json={"error": {"message": "nope"}})}


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("kind", ["scene", "judge", "again"])
def test_a_call_with_no_usable_answer_is_a_failure_and_goes_again(lab, kind, bad):
    first = FAULTY if kind == "again" else {}
    lab(scripted(**first, **{kind: BAD[bad]})[0], "--only", lab.ids[0])
    item = lab.data()["items"][0]
    assert lab.result(0)["state"] == "failed" and not item["none"] and item["told"]
    said = {"scene": "asked for a scene", "judge": "could not be checked", "again": "could not be drawn again"}[kind]
    assert said in item["status"]
    assert item["scenes"] == []
    sender, asked = scripted(**first)
    lab(sender, "--only", lab.ids[0])
    missing = {"scene": ["scene", "judge"], "judge": ["judge"], "again": ["again", "judge"]}[kind]
    assert [k for k, _ in asked] == missing
    assert lab.result(0)["state"] == "done" and len(lab.data()["items"][0]["scenes"]) == 1


def test_a_first_look_that_fails_is_made_good_by_the_second(lab):
    looks = iter([httpx.ReadTimeout("late")])

    def judge(user):
        for bad in looks:
            return bad
        return says()(user)
    lab(scripted(judge=judge)[0], "--only", lab.ids[0])
    assert lab.result(0)["state"] == "done" and len(lab.result(0)["scenes"]) == 1


def test_a_scene_that_stands_whole_in_a_cut_off_reply_is_kept(lab):
    text = json.dumps(drew(idea("One")))
    lab(scripted(scene=reply(text[:-1], "max_tokens"))[0], "--only", lab.ids[0])
    result = lab.result(0)
    assert (result["state"], [s["name"] for s in result["scenes"]]) == ("done", ["One"])
    assert any("used where it stands whole" in n for n in result["notes"])


SLOW = again(redone("Slow"), "It is slower.")


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("kind", ["again", "judge"])
def test_a_wish_with_no_usable_answer_goes_again(lab, kind, bad):
    lab(scripted()[0])
    lab(scripted(**{"again": SLOW, kind: BAD[bad]})[0], "--only", lab.ids[0], "--text", "Slower.", command="wish")
    [w] = json.loads((lab.folder / "wishes.json").read_text())
    [shown] = lab.data()["items"][0]["wishes"]
    assert w["state"] == "failed" and shown["again"] is None
    assert ("could not be checked" if kind == "judge" else "could not be drawn again") in shown["status"]
    sender, asked = scripted(again=SLOW)
    lab(sender, command="wish")
    assert [k for k, _ in asked] == (["judge"] if kind == "judge" else ["again", "judge"])
    [shown] = lab.data()["items"][0]["wishes"]
    assert shown["again"] and not shown["status"] and not shown["notes"]


def test_no_other_change_is_started_when_the_server_keeps_failing(lab, capsys):
    sender, asked = scripted(chapter=httpx.Response(529, json={"error": {"message": "Overloaded"}}))
    lab(sender)
    assert {k for k, _ in asked} == {"chapter"} and not (lab.folder / lab.ids[1] / "result.json").exists()
    assert sum(r.get("cost", 0) for r in lab.costs()) == 0                      # it said that it did nothing
    said = capsys.readouterr().out
    assert "the server can't be reached or keeps failing" in said and "1 change was not started" in said
    lab(scripted()[0])
    assert [lab.result(n)["state"] for n in (0, 1)] == ["done", "done"]


@pytest.mark.parametrize("status, cost", [(503, 0), (529, 0), (429, 0), (500, None), (502, None)])
def test_only_an_answer_that_says_overloaded_costs_nothing(status, cost, tmp_path):
    budget = trial.Budget(tmp_path / "costs.jsonl", 5)
    sender = trial.Metered(httpx.MockTransport(lambda r: httpx.Response(status, text="no")), budget, "a", KEY)
    sender.handle_request(httpx.Request("POST", "https://model.test", json=body()))
    assert budget.spent == (budget.rows[1]["largest"] if cost is None else 0)


def test_ctrl_c_ends_the_calls_of_the_running_change(lab, capsys):
    def interrupt(user):
        os.kill(os.getpid(), signal.SIGINT)     # as from a terminal: to the process, not to this thread
        time_to_stop.wait(60)                              # the main thread has said stop before this reply is there
        return _told()
    time_to_stop, stop = threading.Event(), trial.Budget.stop

    def told(self, why):
        stop(self, why)
        time_to_stop.set()
    trial.Budget.stop = told
    # a shell that starts the tests with "&" has them ignore Ctrl-C, and Python leaves it so
    was = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        sender, asked = scripted(chapter=interrupt)
        with pytest.raises(SystemExit) as e:
            lab(sender)
    finally:
        trial.Budget.stop = stop
        signal.signal(signal.SIGINT, was)
    assert e.value.code == 130 and asked == [("chapter", False)]
    assert lab.costs()[-1]["how"] == "reported" and "by hand" in lab.data()["items"][0]["status"]
    sender, asked = scripted()
    lab(sender)
    assert [k for k, _ in asked].count("chapter") == 1       # the reply that was on its way was kept


def test_again_asks_only_for_replies_with_nothing_usable(lab):
    lab(scripted(judge=reply("{}"))[0], "--only", lab.ids[0])
    sender, asked = scripted()
    lab(sender, "--only", lab.ids[0], "--again")
    assert asked == [("judge", True)]
    lab(sender, "--only", lab.ids[0], "--again")
    assert len(asked) == 1


def test_an_answer_belongs_to_the_scenes_that_were_shown(lab):
    lab(scripted()[0])
    first = [i["shown"] for i in lab.data()["items"]]
    trial.make_page(lab.folder)
    assert [i["shown"] for i in lab.data()["items"]] == first and first[0]
    lab(scripted(again=SLOW)[0], "--only", lab.ids[0], "--text", "Slower.", command="wish")
    now = [i["shown"] for i in lab.data()["items"]]
    assert now[0] != first[0] and now[1] == first[1]


def test_the_page_says_what_was_checked_and_what_was_not(lab):
    lab(scripted()[0])
    said = " ".join(lab.data()["about"])
    assert "second AI call checked each scene against the code" in said and "usual analysis" in said
    assert "no checks" not in said


def test_the_page_asks_the_author_about_words_the_code_contradicts(lab):
    said = _told() | {"disputes": [{"quote": "took the oldest call first", "text": "`next` is the nearest call.", "cites": ["C2"]}]}
    lab(scripted(chapter=said)[0])
    [first, *rest] = lab.data()["items"][0]["told"]
    assert first == {"name": "A question for the author", "text": "The change's message says “took the oldest call first”. `next` "
                     "is the nearest call. Is the message still right?"}
    assert [t["name"] for t in rest] == ["The issue", "The solution"]


def test_a_wish_without_a_drawing_leaves_the_answer(lab):
    lab(scripted()[0])
    first = lab.data()["items"][0]["shown"]
    lab(scripted(again=BAD["timeout"])[0], "--only", lab.ids[0], "--text", "Slower.", command="wish")
    item = lab.data()["items"][0]
    assert item["wishes"][0]["again"] is None and item["shown"] == first


def test_a_spare_that_took_a_place_is_marked():
    def c(i, state, project="x/a"):
        return {"id": i, "project": project, "sha": i, "state": state}
    marks = trial.places_taken([c("a1", "chosen"), c("a2", "spare"), c("a3", "spare"), c("a4", "chosen"), c("a5", "spare"),
                               c("b1", "chosen", "x/b"), c("b2", "chosen", "x/b"), c("t", "typo")])
    assert marks == {"a2": "a4 took its place.", "a4": "This was a spare. It took the place of a2.",
                     "a3": "This is a spare, shown beside the chosen ones.", "a5": "This is a spare, shown beside the chosen ones."}


def test_none_is_shown_with_its_reason(lab):
    lab(scripted(scene=drew(None, "It only renames a variable."))[0])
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


def form(v):
    """What a JSON value is made of, whatever it says."""
    return {k: form(x) for k, x in v.items()} if isinstance(v, dict) else [form(x) for x in v] if isinstance(v, list) else type(v)


def test_without_pictures_no_browser_starts_and_all_else_is_as_before(lab, monkeypatch, capsys):
    def all_of():
        lab(*with_, "--only", lab.ids[0])
        lab(scripted(again=SLOW)[0], *with_[1:], "--only", lab.ids[0], "--text", "Slower.", command="wish")
        return lab.result(0), lab.data()["items"][0], json.loads((lab.folder / "wishes.json").read_text())
    with_ = [scripted()[0]]
    seen = all_of()
    shutil.rmtree(lab.folder / lab.ids[0])
    for name in ("trial.db", "wishes.json", "costs.jsonl"):
        (lab.folder / name).unlink()

    def never(*_, **__):
        raise AssertionError("a browser started")
    monkeypatch.setattr(trial.Browser, "sheets", never)
    sender, asked = scripted()
    with_ = [sender, "--no-stills"]
    blind = all_of()
    assert ("judge", False) in asked and ("judge", True) not in asked
    assert form(blind) == form(seen) and "pictures" not in json.dumps(blind)
    assert not (lab.folder / lab.ids[0] / "sheets").exists() and "checked without pictures" in capsys.readouterr().out


def test_a_wish_s_judge_gets_no_picture_either(lab):
    lab(scripted()[0], "--no-stills")
    sender, asked = scripted(again=SLOW)
    lab(sender, "--no-stills", "--only", lab.ids[0], "--text", "Slower.", command="wish")
    assert asked == [("again", False), ("judge", False)]


def test_a_wish_takes_the_sources_that_the_judge_puts_right(lab):
    def judge(user):
        return says(sources=[{"id": "N2", "source": "field"}])(user)
    lab(scripted()[0])
    lab(scripted(again=SLOW, judge=judge)[0], "--only", lab.ids[0], "--text", "Slower.", command="wish")
    [w] = json.loads((lab.folder / "wishes.json").read_text())
    before = SLOW["scene"]["now"]["steps"]
    assert before[1]["source"] == "code" and [s["source"] for s in w["again"]["now"]["steps"]] == [
        "field" if n == 1 else s["source"] for n, s in enumerate(before)]


def test_a_wish_is_sent_once_and_shown_beside_the_first_drawing(lab):
    lab(scripted()[0])
    sender, asked = scripted(again=SLOW)
    lab(sender, "--only", lab.ids[0], "--text", "Slower, please.", command="wish")
    lab(sender, command="wish")
    assert asked == [("again", False), ("judge", True)]
    [w] = lab.data()["items"][0]["wishes"]
    assert (w["wish"], w["changed"], w["notes"]) == ("Slower, please.", "It is slower.", [])
    assert (w["first"]["scene"]["name"], w["again"]["scene"]["name"]) == ("One", "Slow")


def test_a_wish_that_fails_the_check_says_why(lab):
    lab(scripted()[0])
    lab(scripted(again=SLOW, judge=says(["B2"]))[0], "--only", lab.ids[0], "--text", "Down first.", command="wish")
    [w] = lab.data()["items"][0]["wishes"]
    assert w["first"]["scene"]["name"] == "One" and w["again"] is None
    assert any('"Slow" is left out' in n and "Before, step 2" in n for n in w["notes"])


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


@pytest.mark.parametrize("torn, spent", [
    ('{"request": 3, "at": "2026", "change": "b", "what": "x", "largest": 0.7}', 1.3),       # whole but for the line's end
    ('{"request": 3, "at": "2026", "change": "b", "what": "x", "larg', 1.1),                 # a start: as the largest so far
    ('{"request": 2, "cost": 0.0', 0.6),                                                     # an end: its start counts
    ('{"requ', 0.6)])
def test_a_half_written_last_row_stops_nothing(tmp_path, torn, spent):
    path = tmp_path / "costs.jsonl"
    first = trial.Budget(path, 5.0)
    first.book(first.reserve("a", "x", 0.5), 0.1, "reported")
    first.reserve("a", "x", 0.5)
    with path.open("a") as f:
        f.write(torn)
    for _ in range(2):
        assert trial.Budget(path, 5.0).spent == pytest.approx(spent)
    again = trial.Budget(path, 5.0)
    again.book(again.reserve("a", "x", 0.5), 0.2, "reported")
    assert trial.Budget(path, 5.0).spent == pytest.approx(spent + 0.2)


def full_disk(monkeypatch, part=0):
    """From now on a row can't be written; `part`: so many letters of it get there."""
    def fails(_):
        raise OSError(28, "No space left on device")
    real = Path.open

    def opened(self, *a, **kw):
        f = real(self, *a, **kw)
        if self.name == "costs.jsonl" and part:
            write = f.write
            f.write = lambda text: write(text[:part])
        return f
    monkeypatch.setattr(Path, "open", opened)
    monkeypatch.setattr(trial.os, "fsync", fails)


def test_a_cost_that_cant_be_written_still_counts_and_ends_the_run(tmp_path, monkeypatch):
    budget = trial.Budget(tmp_path / "costs.jsonl", 1.0)
    n = budget.reserve("a", "x", 0.9)
    with monkeypatch.context() as m:
        full_disk(m)
        with pytest.raises(OSError):
            budget.book(n, 0.8, "reported")
    assert budget.spent == 0.8 and not budget.largest
    with pytest.raises(Refused, match="costs.jsonl"):      # though the disk has room again
        budget.reserve("a", "x", 0.01)


def test_a_request_that_cant_be_written_down_isnt_sent(tmp_path, monkeypatch):
    sent, budget = [], trial.Budget(tmp_path / "costs.jsonl", 5)
    sender = trial.Metered(httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200, text="{}")), budget, "a", KEY)
    with monkeypatch.context() as m:
        full_disk(m)
        with pytest.raises(OSError):
            sender.handle_request(httpx.Request("POST", "https://model.test", json=body()))
    with pytest.raises(Refused):
        sender.handle_request(httpx.Request("POST", "https://model.test", json=body()))
    assert sent == []


@pytest.mark.parametrize("part", [9, 25])
def test_a_half_written_row_doesnt_swallow_the_next(tmp_path, monkeypatch, part):
    """Two are on their way; the row of the first is cut off, and the second still has its own."""
    path = tmp_path / "costs.jsonl"
    budget = trial.Budget(path, 5.0)
    one, two = budget.reserve("a", "x", 0.5), budget.reserve("b", "x", 0.5)
    with monkeypatch.context() as m:
        full_disk(m, part)
        with pytest.raises(OSError):
            budget.book(one, 0.1, "reported")
    budget.book(two, 0.2, "reported")
    assert budget.spent == pytest.approx(0.3)
    assert trial.Budget(path, 5.0).spent == pytest.approx(0.5 + 0.2)           # nobody can read what the first cost


def test_an_empty_line_is_no_request(tmp_path):
    path = tmp_path / "costs.jsonl"
    budget = trial.Budget(path, 5.0)
    budget.book(budget.reserve("a", "x", 0.5), 0.1, "reported")
    path.write_text(path.read_text() + "\n\n")
    assert len(trial.Budget(path, 5.0).rows) == 1


def test_code_between_fences_stays_whole_and_loses_its_marks():
    assert trial.unwrapped("See\nthis:\n```c\nint a;\n\nint b;\n```\nAnd\nthat.\n\n~~~\nopen") == [
        "See this:", {"code": "int a;\n\nint b;"}, "And that.", {"code": "open"}]


def test_only_one_run_at_a_time_uses_a_folder(tmp_path, capsys):
    with trial.alone(tmp_path), pytest.raises(SystemExit), trial.alone(tmp_path):
        pass
    assert "another run" in capsys.readouterr().err


def test_an_author_s_lines_are_joined_but_not_a_list():
    assert trial.unwrapped("One\ntwo.\n\n- a\n- b\n\n    code();\n") == ["One two.", "- a\n- b", "    code();"]
