"""Animated scenes as data (spec 2026-12-25-animated-scenes §3, §5): the six samples, and each fault code can name."""
import copy
import json
import re
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from codetortoise.guided.stacks import Frame, Stack
from codetortoise.scenes import room
from codetortoise.scenes.check import Files, Row, problems, rows
from codetortoise.scenes.model import Scene

FOLDER = Path(__file__).parents[2] / "frontend/src/scenes/samples"
SAMPLES = ["rebase-graph", "rebase-disk", "rebase-fetch", "radio-lanes", "radio-packet", "radio-busy"]


def raw(name):
    return json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))


def made(data):
    """The scene and its files, as if the model had been shown every line."""
    old, new = data["files"]["old"], data["files"]["new"]
    given = {p: tuple(set(range(1, len(side.get(p, [])) + 1)) for side in (old, new)) for p in {*old, *new}}
    return Scene.model_validate(data["scene"]), Files(old, new, given)


def load(name):
    return made(raw(name))


def spoiled(name, change):
    """A right sample after `change(scene as JSON)`."""
    data = raw(name)
    change(data["scene"])
    return made(data)


def small(code, value, lineno=1, path="a.c", **more):
    """What is wrong with a scene in which line `lineno` of `code` (all added) runs and n is said to be `value`. `more`
    replaces fields of its steps."""
    new = code.split("\n")
    step = {"text": "It runs.", "takes": 1, "source": "code", "runs": [{"line": lineno}],
            "moves": [{"thing": "a", "do": "look", "to": "good"}],
            "values": [{"name": "n", "value": value, "code": "n", "source": "code"}]}
    scene = {"name": "Small", "pitch": "Small.", "layout": {"kind": "graph"},
             "code": [{"path": path, "old": None, "new": [1, len(new)]}],
             "before": None, "now": {"things": [{"id": "a", "kind": "dot", "at": "0,0"}], "steps": [step | more] * 3},
             "confirm": ["It is so."]}
    return problems(*made({"files": {"old": {}, "new": {path: new}}, "scene": scene}))


@pytest.mark.parametrize("name", SAMPLES)
def test_a_sample_is_right(name):
    assert problems(*load(name)) == []


def test_rows_are_the_diff_of_the_two_ranges():
    got = rows(*load("radio-lanes"))
    assert [(r.old, r.new) for r in got] == [(1, 1), (2, 2), (3, 3), (4, None), (None, 4), (None, 5), (5, 6)]
    assert got[3] == Row(excerpt=0, old=4, new=None, text="wait_slots(FIXED_GAP);")


def test_rows_keep_the_files_line_numbers_and_say_which_excerpt_they_are_of():
    def cut(s):
        s["code"] = [{"path": "mac_tx.c", "old": [5, 5], "new": [6, 6]},
                     {"path": "mac_tx.c", "old": [4, 4], "new": None}]
    assert rows(*spoiled("radio-lanes", cut)) == [Row(excerpt=0, old=5, new=6, text="tx_start(p);"),
                                                 Row(excerpt=1, old=4, new=None, text="wait_slots(FIXED_GAP);")]


# ------------------------------------------------------------------ one test for each refusal
def edit(path, value):
    """Sets one place in a scene: "before.steps.1.takes"."""
    def change(scene):
        *way, last = [int(k) if k.isdecimal() else k for k in path.split(".")]
        for k in way:
            scene = scene[k]
        scene[last] = value
    return change


def add(path, *items):
    def change(scene):
        for k in path.split("."):
            scene = scene.setdefault(k, []) if isinstance(scene, dict) else scene[int(k)]
        scene.extend(copy.deepcopy(items))
    return change


def many_things(scene):
    scene["now"]["things"] += [{"id": f"more{i}", "kind": "label", "at": "panel", "shown": False} for i in range(60)]


def many_rows(scene):
    scene["now"]["steps"][0]["values"].append({"name": "more", "value": "1", "source": "field"})


def many_lines(scene):
    scene["code"] *= 3


def many_actors(scene):
    scene["now"]["steps"][0]["runs"] += [{"actor": a, "line": None} for a in "CDE"]


def still(scene):
    for step in scene["now"]["steps"]:
        step["moves"] = []


def crowd(scene):
    scene["now"]["things"] += [{"id": f"w{i}", "kind": "box", "at": "waiting"} for i in range(5)]


def crowd_a_lane(scene):
    scene["now"]["things"] += [{"id": f"w{i}", "kind": "label", "label": "said", "at": "dana"} for i in range(9)]


def crowd_the_lanes(scene):
    scene["layout"]["slots"] += [{"id": f"l{i}", "name": "Lane"} for i in range(4)]
    scene["now"]["things"] += [{"id": f"w{i}", "kind": "label", "label": "said", "at": f"l{i % 4}"} for i in range(24)]


def side_by_side(n, label, layout="graph", **more):
    """Puts `n` boxes in a row, in an act of a sample that has another layout."""
    def change(scene):
        slots = [{"id": f"s{i}", "name": "Place", "col": i} for i in range(n)]
        scene["layout"] = {"kind": layout} | ({"slots": slots} if layout == "places" else {}) | more
        scene["before"] = None
        at = {"graph": "{},0", "places": "s{}", "grid": "{}"}[layout]
        scene["now"]["things"] = [{"id": f"t{i}", "kind": "box", "label": label, "at": at.format(i)} for i in range(n)]
        for step in scene["now"]["steps"]:
            step["moves"] = [{"thing": "t0", "do": "look", "to": "good"}]
            for run in step.get("runs", []):
                run["thing"] = ""
    return change


def run_nothing(scene):
    for step in scene["now"]["steps"][:2]:
        for run in step.get("runs", []):
            run["line"] = None


SPOILS = [
    # limits
    ("an act over 30 seconds", "rebase-graph", edit("before.steps.0.takes", 25), "Before: it lasts 35.4 seconds"),
    ("over 60 things", "radio-packet", many_things, "Now: it has 62 things"),
    ("over 4 values", "radio-packet", many_rows, "The scene: it lists 5 values"),
    ("a long sentence", "rebase-graph", edit("now.steps.1.text", "x" * 91), "Now, step 2: its text has 91 characters"),
    ("over 14 code lines", "radio-lanes", many_lines, "The scene: it shows 21 lines"),
    ("too few steps", "rebase-graph", lambda s: s["now"]["steps"].__delitem__(slice(2, None)), "Now: it has 2 steps"),
    ("too many steps", "rebase-graph", lambda s: s["now"]["steps"].extend(s["now"]["steps"][3:4] * 2),
     "Now: it has 7 steps"),
    ("nothing to confirm", "rebase-graph", edit("confirm", []), "The scene: it has 0 sentences to confirm"),
    ("a sentence to confirm twice", "rebase-graph", edit("confirm", ["It is so.", "Yes.", "it is  so"]),
     'The scene: it asks twice to confirm "it is  so"'),
    ("too much to confirm", "rebase-graph", edit("confirm", list("abcde")), "The scene: it has 5 sentences to confirm"),
    ("over 4 actors", "radio-lanes", many_actors, "Now: 5 actors run code"),
    # names
    ("two things with one id", "rebase-graph", add("now.things", {"id": "A", "kind": "dot", "at": "7,4"}),
     'Now: two things have the id "A"'),
    ("two slots with one id", "rebase-disk", edit("layout.slots.1.id", "branch"),
     'The scene: two slots have the id "branch"'),
    ("a move of an unknown thing", "rebase-graph", edit("now.steps.1.moves.0.thing", "Q"),
     'Now, step 2: there is no thing "Q"'),
    ("a run on an unknown thing", "rebase-graph", edit("now.steps.1.runs.0.thing", "Q"),
     'Now, step 2: there is no thing "Q"'),
    ("a thing in an unknown lane", "rebase-fetch", edit("now.things.0.at", "robin"), 'Now: "copy-x" is at "robin"'),
    ("a thing in no slot", "rebase-disk", edit("now.things.0.at", ""), 'Now: "names" is at ""'),
    ("a move to an unknown place", "radio-packet", edit("now.steps.0.moves.0.to", "moon"),
     'Now, step 1: "packet" goes to "moon"'),
    ("a panel the layout doesn't have", "radio-packet", edit("layout.panel", ""), 'Now: "tries" is at "panel"'),
    ("a run without an actor beside others", "radio-lanes", lambda s: s["now"]["steps"][1]["runs"][0].pop("actor"),
     "Now, step 2: a run names no actor"),
    # links
    ("a link to an unknown thing", "rebase-graph", edit("now.things.0.ends", ["A", "Q"]),
     'Now: the link "A-B" ends at "Q"'),
    ("a link to a link", "rebase-graph", edit("now.things.0.ends", ["A", "B-C"]), 'Now: the link "A-B" ends at "B-C"'),
    ("a link to a hidden thing", "rebase-graph", edit("now.things.5.shown", True),
     'Now, step 1: the link "C-X2" is shown, but its end "X2" isn\'t'),
    # the board
    ("a thing off the board", "rebase-graph", edit("now.things.8.at", "8,0"), 'Now: "A" is at "8,0"'),
    ("a move off the board", "rebase-graph", edit("now.steps.1.moves.2.to", "3,5"), 'Now, step 2: "X2" goes to "3,5"'),
    ("a cell the grid doesn't have", "radio-busy", edit("now.things.0.at", "40"), 'Now: "m0" is at "40"'),
    ("a place off the board", "rebase-disk", edit("layout.slots.0.row", 5),
     'The scene: the place "branch" is off the board'),
    # one on top of another
    ("two in one graph cell", "rebase-graph", edit("now.steps.1.moves.2.to", "2,1"),
     'Now, step 2: "C" and "X2" are both at "2,1"'),
    ("two in one grid cell", "radio-busy", edit("now.things.1.at", "0"), 'Now, step 1: "m0" and "m1" are both at "0"'),
    ("five in one place", "radio-packet", crowd, 'Now, step 1: 5 things rest at "waiting"'),
    ("two places in one", "rebase-disk", edit("layout.slots.1.col", 0),
     'The scene: the places "branch" and "rebase" are both at col 0, row 0'),
    ("a grid too large to see", "radio-busy", edit("layout.cells", 101), "The scene: the grid has 101 cells"),
    ("too many lanes to see", "rebase-fetch", add("layout.slots", *({"id": f"l{i}", "name": "Lane"} for i in range(7))),
     "The scene: it has 9 lanes"),
    ("a crowded panel", "radio-packet",
     add("now.things", *({"id": f"p{i}", "kind": "label", "label": "said", "at": "panel"} for i in range(8))),
     "Now, step 1: 9 things rest in the panel"),
    ("a crowded lane", "rebase-fetch", crowd_a_lane, 'Now, step 1: 9 things rest in the lane "dana"'),
    ("crowded lanes", "rebase-fetch", crowd_the_lanes, "Now, step 1: 25 things rest in the lanes"),
    ("a link from a thing to itself", "rebase-graph", edit("now.things.0.ends", ["A", "A"]),
     'Now: the link "A-B" has "A" at both ends'),
    ("counts without a grid", "rebase-graph", edit("layout.counts", {"good": "Safe"}),
     "The scene: only a grid counts looks, and this is a graph"),
    # words that would be torn
    ("wide words in a row of boxes", "rebase-graph", side_by_side(8, "configuration"),
     'The scene: 8 columns are too narrow for the words "configuration"'),
    ("wide words in a row of places", "rebase-graph", side_by_side(8, "configuration", "places"),
     'The scene: 8 columns are too narrow for the words "configuration"'),
    ("a wide word in a grid", "rebase-graph", side_by_side(8, "W" * 12, "grid", cells=8),
     'The scene: a cell of the grid is too narrow for "WWWWWWWWWWWW"'),
    ("a wide word in a lane", "rebase-fetch", edit("now.things.0.label", "W" * 40),
     'The scene: a lane is too narrow for'),
    ("a wide name of a lane", "rebase-fetch", edit("layout.slots.0.name", "W" * 20), "The scene: the names of lanes"),
    ("a wide word in the panel", "radio-packet",
     add("now.things", {"id": "p", "kind": "label", "label": "W" * 40, "at": "panel"}),
     "The scene: the panel is too narrow for"),
    # labels
    ("a long name of a lane", "rebase-fetch", edit("layout.slots.0.name", "x" * 41), "The scene: the name"),
    ("a long title of the panel", "radio-packet", edit("layout.panel", "x" * 41), "The scene: the panel's title"),
    ("a long word for a count", "radio-busy", edit("layout.counts.good", "x" * 41), "The scene: the count"),
    ("a long label on a bar", "rebase-fetch", edit("now.things.0.label", "x" * 41), "Now: the label"),
    ("a label on a link", "rebase-graph", edit("now.things.0.label", "parent"), 'Now: the link "A-B" has a label'),
    ("a link that gets a label", "rebase-graph",
     add("now.steps.0.moves", {"thing": "A-B", "do": "label", "to": "parent"}),
     'Now, step 1: the link "A-B" gets a label'),
    ("a box that grows", "rebase-graph", add("now.steps.0.moves", {"thing": "main", "do": "grow"}),
     'Now, step 1: "main" is a box, which can\'t grow'),
    ("a long label on a box", "rebase-graph", edit("now.things.19.label", "The power fails"),
     'Now: the label "The power fails"'),
    ("a long label on a dot", "rebase-graph", edit("now.things.8.label", "A1234"), 'Now: the label "A1234"'),
    ("a long label on a label", "rebase-disk", edit("now.things.0.label", "x" * 41), "Now: the label"),
    ("a label that grows too long", "rebase-disk", edit("before.steps.1.moves.4.to", "x" * 41),
     "Before, step 2: the label"),
    # code
    ("a run outside the excerpt", "rebase-graph", edit("now.steps.1.runs.0.line", 7),
     "Now, step 2: line 7 isn't among"),
    ("a run in an excerpt there isn't", "rebase-graph", edit("now.steps.1.runs.0.excerpt", 1),
     "Now, step 2: there is no excerpt 1"),
    ("a step from the code that runs nothing", "rebase-disk", run_nothing,
     "Now, step 2: its source is code, but no line runs"),
    ("a name the code doesn't have", "rebase-graph", edit("now.steps.0.values.0.code", "index"),
     'Now, step 1: "index" isn\'t a name'),
    ("a value from the code without its name", "rebase-graph", lambda s: s["now"]["steps"][1]["values"][0].pop("code"),
     'Now, step 2: the value "id" comes from the code, but has no code name'),
    # time
    ("a move that outlasts its step", "rebase-graph", edit("now.steps.1.moves.0.takes", 5.1),
     'Now, step 2: a move of "X2" ends'),
    ("a run after its step", "rebase-graph", edit("now.steps.1.runs.0.after", 6), "Now, step 2: a run starts"),
    ("a value after its step", "rebase-graph", edit("now.steps.1.values.0.after", 6),
     'Now, step 2: the value "id" starts'),
    # the rest
    ("a step from the creator", "rebase-graph", edit("now.steps.0.source", "creator"), "Now, step 1: only the creator"),
    ("a value from the creator", "rebase-graph", edit("now.steps.0.values.0.source", "creator"),
     "Now, step 1: only the creator"),
    ("no Before", "rebase-graph", edit("before", None), "The scene: Before is missing"),
    ("an act in which nothing moves", "rebase-graph", still, "Now: nothing moves"),
]


@pytest.mark.parametrize(("name", "change", "says"), [s[1:] for s in SPOILS], ids=[s[0] for s in SPOILS])
def test_each_fault_is_named(name, change, says):
    found = problems(*spoiled(name, change))
    assert any(p.startswith(says) for p in found), found


@pytest.mark.parametrize("excerpt", [
    {"path": "other.c", "old": [1, 5], "new": [1, 6]},
    {"path": "mac_tx.c", "old": [1, 5], "new": [1, 7]},
    {"path": "mac_tx.c", "old": [0, 5], "new": [1, 6]},
    {"path": "mac_tx.c", "old": [1, 5], "new": [6, 1]},
    {"path": "mac_tx.c", "old": None, "new": None},
    {"path": "mac_tx.c", "old": [1, 5], "new": [1, 10**12]},
])
def test_an_excerpt_is_of_lines_the_model_was_shown(excerpt):
    found = problems(*spoiled("radio-lanes", edit("code.0", excerpt)))
    assert any(p.startswith("The scene: excerpt 0 ") for p in found), found


def test_a_line_of_the_file_that_the_model_was_not_shown_is_refused():
    scene, files = load("radio-lanes")
    files.given["mac_tx.c"][1].remove(3)
    assert problems(scene, files) == ["The scene: excerpt 0 has new lines 1 to 6 of mac_tx.c, and not all of them are "
                                      "among the lines you were given."]


# ------------------------------------------------------------------ what is not a fault
def test_a_step_from_the_code_may_tell_what_came_of_lines_that_ran_before_it():
    def told(first, last):
        scene, files = load("rebase-graph")
        for s in scene.now.steps:
            s.source = "illustration"
        for s in scene.now.steps[:first]:
            for r in s.runs:
                r.line = None
        step = scene.now.steps[last]
        step.source, step.runs = "code", []
        return [p for p in problems(scene, files) if "its source is code" in p]
    assert told(0, -1) == []
    assert told(1, 0) == ["Now, step 1: its source is code, but no line runs in it or before it."]


def test_a_change_that_only_adds_needs_no_before():
    data = raw("rebase-graph")
    data["files"]["old"] = {}                                           # a new file
    data["scene"]["before"] = data["scene"]["code"][0]["old"] = None
    assert problems(*made(data)) == []


@pytest.mark.parametrize("case", json.loads((FOLDER.parent / "limits.json").read_text(encoding="utf-8")),
                         ids=lambda c: c["name"])
def test_the_page_and_the_check_agree_on_which_words_fit(case):
    """layout.test.ts draws the same cases."""
    scene = json.loads((FOLDER / "rebase-graph.json").read_text(encoding="utf-8"))["scene"]
    scene |= {"layout": case["layout"], "before": None, "now": {"things": case["things"], "steps": []}}
    said = [p for p in problems(*made(raw("rebase-graph") | {"scene": scene})) if "too narrow" in p]
    assert bool(said) == case["torn"], said


def test_the_page_and_the_check_reckon_letters_alike():
    code = (FOLDER.parent / "words.ts").read_text(encoding="utf-8")
    table = re.findall(r'\["((?:[^"\\]|\\.)*)", ([\d.]+)\]', code[code.index("WIDTHS"):code.index("const EM")])
    assert [(json.loads(f'"{letters}"'), float(em)) for letters, em in table] == room.WIDTHS


def test_things_may_pass_through_one_cell_while_they_move():
    scene, files = load("rebase-graph")
    assert scene.now.things[14].at == scene.now.things[11].at                    # X′ comes out of X
    assert problems(scene, files) == []


# ------------------------------------------------------------------ values against the running line
@pytest.mark.parametrize(("line", "value"), [
    ("n = 3;", "4"), ("int n = 3;", "4"), ("const unsigned n = 3u;", "4"), ("int m, n = 3;", "4"),
    ("void f(void) { m = 1, n = 3; }", "4"),
    ("n = -1;", "1"), ("n = 0x10;", "10"), ("n = 1.5f;", "1"), ("n = 3;", "none"), ("n = 3;", "4 slots"),
    ('n = "up";', "down"), ('const char *n = "up";', "down"), ("n = 1; n = 3;", "1"),
    ("if (on)\n    n = 3;", "4"),
])
def test_a_value_that_differs_from_the_literal_its_line_assigns_is_refused(line, value):
    found = small(line, value, lineno=line.count("\n") + 1)
    assert any(p.startswith(f'Now, step 1: the value "n" is "{value}", but line ') for p in found), found


@pytest.mark.parametrize(("line", "value"), [
    ("n = 3;", "3"), ("n = 3;", "3 slots"), ("n = 0x10;", "16"), ("n = 0x10;", "0x10"), ("n = 1000;", "1,000"),
    ("n = -1;", "-1"),
    ("n = 1.5f;", "1.5"), ("n = 010;", "8"), ('n = "up";', "up"), ('n = "up";', '"up"'),
])
def test_a_value_that_says_what_its_line_assigns_is_right(line, value):
    assert small(line, value) == []


@pytest.mark.parametrize("line", [
    "n = min(n * 2, 3);", "n = 3 + m;", "n += 3;", "n = m = 3;", "n = LIMIT;", "n = (long)3;",
    "for (n = 0; n < 9; n++) {", "for (int n = 0; n < 9; n++) {",      # 0 the first time only
    # the line runs, the assignment perhaps not
    "if (on) n = 3;", "if (on) use(m);\nelse n = 3;", "case 3: n = 3;", "if (on) { n = 3; }", "while (n) n = 3;",
    "static int n = 3;", "n = 3; n++;", "*n = 3;", "n[0] = 3;", "s.n = 3;", "s->n = 3;", "m = 3; use(n);",
])
def test_a_computed_or_uncertain_value_is_left_alone(line):
    assert small(line, "7", lineno=line.count("\n") + 1) == []


def test_a_computed_value_is_left_to_the_judge():
    scene, files = load("radio-lanes")
    win = [v for s in scene.now.steps for v in s.values if v.code == "win" and v.source == "code"]
    assert {v.value for v in win} == {"8 slots"} and files.new["mac_tx.c"][3] == "win = min(win * 2, WIN_MAX);"
    assert problems(scene, files) == []


@pytest.mark.parametrize(("line", "lineno"), [
    ("use(n); // n = 3;", 1), ("use(n); /* n = 3; */", 1), ('use(n, "n = 3;");', 1),
    ("use(n);\n/* first\nn = 3;\n*/", 3),
])
def test_a_literal_in_a_comment_or_string_assigns_nothing(line, lineno):
    assert small(line, "7", lineno=lineno) == []


def test_a_word_in_a_comment_or_string_is_no_name_of_the_code():
    found = small('use(m, "n"); // n\n/* n\n n */', "7")
    assert any(p.startswith('Now, step 1: "n" isn\'t a name') for p in found), found


def test_a_value_is_held_against_the_line_its_own_actor_runs():
    data = raw("radio-lanes")
    data["files"]["new"]["mac_tx.c"][0] = "tries = 7;"                 # both run it from 2.583, and both say 1 then
    data["scene"]["now"]["steps"][0]["runs"][2]["line"] = 2             # but now A runs another line
    found = [p for p in problems(*made(data)) if p.startswith("Now")]
    assert found == ['Now, step 1: the value "tries" of B is "1", but line 1, which runs then, sets tries to 7.']


# ------------------------------------------------------------------ the calls that lead to a line
FREES = ["static struct job *job_new(void)", "{", "    return calloc(1, sizeof(struct job));", "}", "",
         "void job_free(struct job *j)", "{", "    free(j->name);", "    free(j);", "}"]


def path_to(name, id_="S1", side="after", path="job.c", included_by=""):
    return Stack(id=id_, side=side, goes_on=False, included_by=included_by,
                 frames=[Frame(name="main", path="app.c", line=4), Frame(name=name, path=path, line=None)])


def with_paths(runs, stacks, path="job.c", rows=FREES, before=None):
    """What is wrong with a scene of an added file whose steps run these (line, stack) pairs."""
    step = {"text": "It runs.", "takes": 1, "source": "code", "moves": [{"thing": "a", "do": "look", "to": "good"}],
            "runs": [{"after": n / 10, "line": line, "stack": stack} for n, (line, stack) in enumerate(runs)]}
    scene = {"name": "Small", "pitch": "Small.", "layout": {"kind": "graph"},
             "code": [{"path": path, "old": None, "new": [1, len(rows)]}],
             "before": None, "now": {"things": [{"id": "a", "kind": "dot", "at": "0,0"}], "steps": [step] * 3}, "confirm": ["So."]}
    scene, files = made({"files": {"old": {}, "new": {path: rows}}, "scene": scene})
    files.stacks, files.before = stacks, before
    return problems(scene, files)


OR_NONE = ' if this situation gets there by it, or leave "stack" out.'
BOTH = [path_to("job_new"), path_to("job_free", "S2")]


def test_an_act_may_run_lines_of_several_functions_each_with_its_own_path():
    assert with_paths([(3, "S1"), (8, "S2"), (9, "S2"), (None, "")], BOTH) == []


@pytest.mark.parametrize(("run", "says"), [
    ((8, "S9"), 'there is no call path "S9" for line 8 of job.c in the new code. Use "S2"' + OR_NONE),
    ((8, "S1"), 'line 8 of job.c is not in job_new, where the call path "S1" ends. Use "S2"' + OR_NONE),
    ((8, "S3"), 'there is no call path "S3" for line 8 of job.c in the new code. Use "S2"' + OR_NONE),    # one of the old code
    ((5, "S2"), 'line 5 of job.c is not in job_free, where the call path "S2" ends. Leave "stack" out.'),
    ((None, "S2"), 'no line runs, and yet there is a call path, "S2". Leave "stack" out.'),
])
def test_a_line_s_path_ends_in_its_own_function(run, says):
    found = with_paths([(3, "S1"), run], [*BOTH, path_to("job_free", "S3", "before")])
    assert found == [f"Now, step 1: {says} The same in steps 2 and 3."]


def test_a_path_in_another_file_is_none_of_this_line_s():
    [found] = with_paths([(8, "S2")], [path_to("job_free", "S2", path="other.c"), path_to("job_free", "S4")])
    assert 'line 8 of job.c is not in job_free of other.c, where the call path "S2" ends. Use "S4" if' in found


def test_a_line_may_do_without_a_path_though_one_is_offered():
    """The paths offered are a few of those there are. This situation may come by another, and a false path is worse than none."""
    assert with_paths([(3, ""), (8, "")], BOTH) == with_paths([(3, "S1"), (8, "")], BOTH) == []


def test_where_no_path_was_offered_none_is_asked_for():
    assert with_paths([(3, ""), (8, "")], []) == []
    assert with_paths([(3, "S1"), (8, "")], BOTH[:1]) == []                    # none leads to job_free


def test_a_method_is_known_by_its_whole_name():
    rows = ["int A::go() {", "    return 1;", "}", "int B::go() {", "    return 2;", "}"]
    stacks = [path_to("n::A::go", "S1", path="m.cpp"), path_to("n::B::go", "S2", path="m.cpp")]
    assert with_paths([(2, "S1"), (5, "S2")], stacks, "m.cpp", rows) == []
    assert "is not in n::A::go" in with_paths([(5, "S1")], stacks, "m.cpp", rows)[0]


def test_a_header_s_line_outside_functions_has_the_path_of_its_header():
    rows = ["#define N 1", "static inline int n(void)", "{", "    return N;", "}"]
    top = Stack(id="S1", side="after", goes_on=False, included_by="a.c", frames=[Frame(name="", path="n.h", line=None)])
    stacks = [top, path_to("n", "S2", path="n.h", included_by="a.c")]
    assert with_paths([(1, "S1"), (4, "S2")], stacks, "n.h", rows) == []
    assert "Use \"S1\" if" in with_paths([(1, "S2")], stacks, "n.h", rows)[0]
    assert "Use \"S2\" if" in with_paths([(4, "S1")], stacks, "n.h", rows)[0]


def test_a_batch_that_repairs_or_changes_has_both_acts():
    says = "The scene: Before is missing. Show the same situation in the old code first."
    assert with_paths([(3, "")], [], before=True) == [says]
    assert with_paths([(3, "")], [], before=False) == with_paths([(3, "")], []) == []
    scene, files = spoiled("rebase-graph", edit("before", None))               # removed lines are shown
    assert problems(scene, files) == ["The scene: Before is missing, though the code shown has removed lines."]
    files.before = False
    assert problems(scene, files) == []
    files.before = True
    assert problems(scene, files) == [says]


# ------------------------------------------------------------------ what is no scene at all
@pytest.mark.parametrize(("path", "value"), [
    ("now.steps", "soon"), ("now.steps.0.takes", 0), ("now.steps.0.takes", float("inf")),
    ("now.steps.1.moves.0.after", -1),
    ("now.steps.1.moves.0.do", "explode"), ("now.steps.1.moves.0.until", 3), ("now.things.0.look", "purple"),
    ("now.things.0.ends", None), ("now.things.8.ends", ["A", "B"]), ("now.steps.4.moves.5.to", "purple"),
    ("now.steps.0.source", "a hunch"), ("now.steps.0.text", ""), ("code.0.new", [1]), ("layout.kind", "tree"),
])
def test_what_makes_no_sense_is_no_scene(path, value):
    with pytest.raises(ValidationError):
        spoiled("rebase-graph", edit(path, value))


# ------------------------------------------------------------------ the two ranges of an excerpt belong together
def diffed(old, new, excerpt):
    """A radio-lanes scene over other files: only what is said of the scene as a whole counts."""
    data = raw("radio-lanes")
    data["files"] = {"old": {"a.c": old}, "new": {"a.c": new}}
    data["scene"]["code"] = [{"path": "a.c", **excerpt}]
    return made(data)


def of_ranges(found):
    return [p for p in found if "is unchanged" in p]


def test_a_range_that_leaves_out_the_other_side_of_an_unchanged_line_is_refused():
    found = problems(*spoiled("rebase-graph", edit("code.0.old", None)))
    assert of_ranges(found) == ["The scene: new line 1 is unchanged; it is old line 1, which excerpt 0 leaves out. "
                                "Give old lines 1 to 6."]
    found = problems(*spoiled("rebase-graph", edit("code.0.new", [1, 4])))
    assert of_ranges(found) == ["The scene: old line 6 is unchanged; it is new line 5, which excerpt 0 leaves out. "
                                "Give new lines 1 to 5."]


def test_the_ranges_it_asks_for_are_right():
    old = [f"line {i};" for i in range(1, 21)]
    new = ["first;", *old[:8], *old[10:]]                                 # one added at the top, old 9 and 10 removed
    scene, files = diffed(old, new, {"old": [7, 9], "new": [11, 12]})
    assert of_ranges(problems(scene, files)) == [
        "The scene: old line 7 is unchanged; it is new line 8, which excerpt 0 leaves out. "
        "Give old lines 7 to 13 and new lines 8 to 12."]
    assert of_ranges(problems(*diffed(old, new, {"old": [7, 13], "new": [8, 12]}))) == []


def test_ranges_it_can_not_offer_are_not_asked_for():
    scene, files = spoiled("rebase-graph", edit("code.0.old", None))
    files.given["rebase.c"][0].remove(2)
    assert of_ranges(problems(scene, files))[0].endswith("Give ranges that both hold every unchanged line.")


ONE = ["/**", " * One.", " */", "int one(void) {", "    return 1;", "}", ""]
TWO = ["/**", " * Two.", " */", "int two(void) {", "    return 2;", "}", ""]


@pytest.mark.parametrize("first", [1, 8])
def test_a_function_put_in_beside_one_that_opens_alike_is_all_added(first):
    old, new = (TWO, ONE + TWO) if first == 1 else (ONE, ONE + TWO)
    scene, files = diffed(old, new, {"old": None, "new": [first, first + 6]})
    assert of_ranges(problems(scene, files)) == []
    assert [(r.old, r.new) for r in rows(scene, files)] == [(None, n) for n in range(first, first + 7)]


def test_a_function_taken_out_beside_one_that_opens_alike_is_all_removed():
    scene, files = diffed(ONE + TWO, TWO, {"old": [1, 7], "new": None})
    assert of_ranges(problems(scene, files)) == []
    assert [(r.old, r.new) for r in rows(scene, files)] == [(n, None) for n in range(1, 8)]


# ------------------------------------------------------------------ which value a line is held against
def said(*values):
    return [{"after": after, "name": "n", "value": value, "code": "n", "source": "code"} | more
            for after, value, more in values]


def test_an_old_value_may_still_stand_when_its_line_starts():
    assert small("n = 3;", "", values=said((0, "9", {}), (0.5, "3", {}))) == []
    found = small("n = 3;", "", values=said((0, "3", {}), (0.5, "9", {})))
    assert found and all('"n" is "9"' in p for p in found)


def test_a_value_at_the_moment_of_the_next_run_belongs_to_that_run():
    assert small("n = 3;\nn = f(n);", "", runs=[{"line": 1}, {"after": 0.5, "line": 2}],
                 values=said((0.1, "3", {}), (0.5, "9", {}))) == []


def test_a_value_without_an_actor_is_held_against_the_only_one():
    runs = [{"actor": "A", "line": 1}]
    assert small("n = 3;", "", runs=runs, values=said((0, "3", {}))) == []
    assert any('"n" is "9"' in p for p in small("n = 3;", "", runs=runs, values=said((0, "9", {}))))
    two = [*runs, {"actor": "B", "line": 2}]                              # whose n it is, nobody says
    assert small("n = 3;\nn = f(n);", "", runs=two, values=said((0, "9", {}))) == []


def test_a_code_value_of_an_actor_that_runs_nothing_is_refused():
    values = said((0, "3", {"actor": "B"}))
    for runs in ([{"actor": "A", "line": 1}], [{"line": 1}], [{"actor": "A", "line": 1}, {"actor": "B", "line": None}]):
        found = small("n = 3;", "", runs=runs, values=values)
        says = 'Now, step 1: the value "n" of B has a code name, but B runs no line'
        assert any(p.startswith(says) for p in found), found


# ------------------------------------------------------------------ ways to write one value
@pytest.mark.parametrize(("literal", "value"), [
    ("0", "NULL"), ("0", "false"), ("0", "none"), ("0", "nullptr"), ("0.5", ".5"), ("0.5", "0,5"), (".5", "0.5"),
    ("-1", "\u22121"), ("-1", "\u20131"), ("1'000", "1'000"), ("1'000", "1000"), ("1000000", "1 000 000"),
    ("1000000", "1\u202f000\u202f000"), ("1000000", "1_000_000"), ("5", "0b101"), ("1024", "1 KB"), ("1024", "1 KiB"),
    ("30000", "30 s"), ("1024", "2^10"), ("1024", "1 << 10"), ("30", "was 0, now 30"), ("30", "0 \u2192 30"),
    ("0xFFFFFFFF", "-1"), ("3.14159", "3.14"), ("2", "connected"), ("3", "three"), ("3", ""), ("0644", "0644"),
    ('""', "empty"), ('""', ""), ('""', '""'), ('"up\\n"', "up"), ('"up\\n"', "up\\n"), ('"up\\n"', '"up\\n"'),
    ('L"up"', "up"),
    ('"Up"', "\u201cUp\u201d"), ('"a long message"', "a long\u2026"), ('"a long message"', "the usual greeting"),
])
def test_a_literal_may_be_written_in_any_right_way(literal, value):
    assert small(f"n = {literal};", value, path="a.cpp") == []


@pytest.mark.parametrize(("literal", "value"), [
    ("3", "13"), ("3", "-3"), ("3", "\u22123"), ("3", "5, later"), ("0.5", "0,6"), ("3", "none"), ("3", "4 slots"),
    ("1000", "1 001"), ("0", "1"), ("0.5", ".6"), ("3.14159", "3.15"),
    ('"up"', "down"), ('"up"', '"going down"'), ('"up"', '""'), ('""', '"up"'),
])
def test_a_literal_that_is_surely_another_is_refused(literal, value):
    found = small(f"n = {literal};", value)
    assert any(p.startswith(f'Now, step 1: the value "n" is "{value}", but line 1') for p in found), found


@pytest.mark.parametrize("text", [
    "1e1000000", "-1e1000000", "1e-1000000", "9" * 400_000, "1," * 200_000, "1 000" * 80_000, "." * 400_000,
    "-" * 400_000,
    "0x" + "f" * 400_000, "1e" + "9" * 400_000, "\u0663", "\u00b3", "\ud800", "0x", "1e", "1.", "'" * 100_000,
    '"', "\\" * 100_000,
], ids=lambda t: t[:4].encode("ascii", "backslashreplace").decode())
def test_no_value_makes_the_check_crash_or_crawl(text):
    began = time.monotonic()
    for line in ("n = 3;", "n = 1e999999999;", 'n = "up";', "n = 0;", "n = 0.5;"):
        small(line, text)
    small("n = 3;", "3", values=said((0, "3", {"code": text})))
    small(f"n = {text[:4000]}; // \ud800", "3")
    assert time.monotonic() - began < 5


# ------------------------------------------------------------------ names of the code
@pytest.mark.parametrize(("line", "code", "path"), [
    ("s->len = f(s);", "s->len", "a.c"), ("s.len = f(s);", "s.len", "a.c"), ("q->a[0] = f(q);", "q->a[0]", "a.c"),
    ("q->a[i] = f(q);", "q->a[i]", "a.c"), ("*p = f(p);", "*p", "a.c"), ("this->n = f();", "this->n", "a.cpp"),
    ("n = 1'000 + left + f('x');", "left", "a.cpp"), ("c = u8'a' + left;", "left", "a.cpp"),
    ("new = f(new);", "new", "a.c"),                                      # no keyword of C
    ("x = a // b", "b", "a.py"), ("it's = left + 'x'", "left", "a.txt"), ("for n in 1..end", "end", "a.rs"),
])
def test_a_name_or_path_of_the_code_is_known(line, code, path):
    assert small(line, "7", path=path, values=said((0, "7", {"code": code}))) == []


@pytest.mark.parametrize(("line", "code", "says"), [
    ("s->len = f(s);", "s->size", '"size" isn\'t a name'), ("n = 0xff + 3u;", "xff", '"xff" isn\'t a name'),
    ("n = 0xff + 3u;", "u", '"u" isn\'t a name'), ("return n;", "return", '"return" isn\'t a name'),
    ("int n;", "int", '"int" isn\'t a name'), ("n = f(m);", "f(m)", '"f(m)" is no name'),
    ("n = 3;", "3", '"3" is no name'),
    ('n = R"(left)";', "left", '"left" isn\'t a name'),
])
def test_what_is_no_name_of_the_code_is_refused(line, code, says):
    found = small(line, "7", path="a.cpp", values=said((0, "7", {"code": code})))
    assert any(p.startswith(f"Now, step 1: {says}") for p in found), found


@pytest.mark.parametrize("line", [
    "n = 3; reset(&n);", "reset(&n); n = 3;", "void f(int n) { n = 3; return; }", "goto out; n = 3;", "n = 3, *p = 4;",
])
def test_a_line_that_does_more_is_left_to_the_judge(line):
    assert small(line, "7") == []


# ------------------------------------------------------------------ each fault once, in words that help
def test_a_layout_without_cells_or_slots_is_named_once():
    assert problems(*spoiled("radio-busy", edit("layout.cells", 0))) == ["The scene: a grid needs cells: say how many."]
    found = problems(*spoiled("rebase-fetch", edit("layout.slots", [])))
    assert found == ["The scene: lanes needs slots, and has none."]


def test_a_slot_can_not_be_called_panel():
    def rename(s):
        s["layout"]["slots"][0]["id"] = "panel"
        for act in ("before", "now"):
            s[act]["things"][0]["at"] = "panel"
    found = problems(*spoiled("rebase-disk", rename))
    assert found[0] == 'The scene: a slot can\'t have the id "panel", which means the panel of text.'
    assert not [p for p in found if 'is at "panel"' in p]


def test_a_scene_without_code_is_told_so_once():
    assert problems(*spoiled("rebase-graph", edit("code", []))) == [
        "The scene: its code is empty, but lines run or values name the code. Give at least one excerpt."]


def test_a_bad_range_is_named_once():
    found = problems(*spoiled("radio-lanes", edit("code.0.new", [6, 1])))
    assert found == ["The scene: excerpt 0 has new lines 6 to 1 of mac_tx.c: the first is after the last."]


def test_a_fault_in_several_steps_is_told_once_with_the_steps():
    found = small("n = 3;", "3", moves=[{"thing": "q", "do": "appear"}, {"thing": "q", "do": "disappear"}])
    assert found == ['Now, step 1: there is no thing "q" in this act. The same in steps 2 and 3.']


# ------------------------------------------------------------------ moves that can't be drawn
def test_a_dot_does_not_grow_and_a_link_goes_nowhere():
    found = problems(*spoiled("rebase-graph", add("now.steps.0.moves", {"thing": "A", "do": "grow"},
                                                  {"thing": "A-B", "do": "go", "to": "0,0"})))
    assert found == ['Now, step 1: "A" is a dot, which can\'t grow. Only a bar gets longer.',
                     'Now, step 1: "A-B" is a link, which goes nowhere itself. Move its ends.']


@pytest.mark.parametrize(("after", "right"), [(0, False), (0.3, False), (0.6, True), (0.8, True)])
def test_two_moves_of_one_kind_on_one_thing_do_not_overlap(after, right):
    moves = [{"thing": "a", "do": "go", "to": "1,1"},
             {"thing": "a", "after": after, "takes": 0.1, "do": "go", "to": "2,2"},
             {"thing": "a", "after": 0.1, "takes": 0.5, "do": "look", "to": "bad"}]          # another kind may
    found = small("n = 3;", "3", moves=moves)
    assert (found == []) == right
    assert right or found[0].startswith('Now, step 1: two "go" moves of "a" overlap')


# ------------------------------------------------------------------ what was refused, or let through, by mistake
def test_code_the_parser_can_not_read_elsewhere_leaves_a_plain_line_checked():
    """Branches of an #ifdef that split a statement make one ERROR of the whole file."""
    code = "void f(void)\n{\n#ifdef A\n    if (a) {\n#else\n    if (b) {\n#endif\n    n = 3;\n    }\n}\n}\n}}"
    assert small(code, "3", lineno=8) == []
    assert any('line 8, which runs then, sets n to 3' in p for p in small(code, "4", lineno=8))
    assert small("n = 3; ) ] use n;", "4") == []                         # here nobody knows what the line does


def test_a_field_after_a_number_is_a_name():
    assert small("let n = self.0.flags;", "7", path="a.rs", values=said((0, "7", {"code": "flags"}))) == []
    found = small("n = 1.f + 2.e5 + 0x1.fp3 + 1.5e-3f;", "7", values=said((0, "7", {"code": "f"}), (0.5, "7", {"code": "e5"}),
                                                                        (0.7, "7", {"code": "fp3"})))
    assert [p.split(":")[1].split()[0] for p in found] == ['"f"', '"e5"', '"fp3"']


def test_minus_one_may_stand_for_none():
    for value in ("none", "NULL"):
        assert small("n = -1;", value) == []
    assert small("n = -1;", "false") and small("n = -2;", "none")


def test_a_character_may_be_said_as_its_code():
    for value in ("5", "'5'", "53", "0x35"):
        assert small("n = '5';", value) == [], value
    assert small("n = '5';", "54") and small("n = 5;", "53")


def test_an_index_may_have_an_index():
    assert small("q->a[h[i]] = f(q);", "7", values=said((0, "7", {"code": "q->a[h[i]]"}))) == []
    assert small("q->a[h[i]] = f(q);", "7", values=said((0, "7", {"code": "q->a[h[i]"})))


def test_before_is_not_missed_while_a_range_is_torn():
    """The removed line is only what the torn range makes of an unchanged one: asked for a Before, a model invents one."""
    old = [f"line {i};" for i in range(1, 6)]
    scene, files = diffed(old, [*old[:2], "added;", *old[2:]], {"old": [1, 5], "new": [1, 3]})
    scene.before = None
    found = problems(scene, files)
    assert of_ranges(found) and not [p for p in found if "Before is missing" in p]


def test_fewer_links_are_offered_where_links_take_the_room():
    def said_of(joined):
        def change(scene):
            side_by_side(5, "configuration")(scene)
            scene["now"]["things"] += [{"id": f"l{i}", "kind": "link", "ends": [f"t{i}", f"t{i + 1}"]} for i in range(joined)]
        return [p for p in problems(*spoiled("rebase-graph", change)) if "too narrow" in p]
    assert said_of(0) == []
    assert said_of(4)[0].endswith("Use shorter words, fewer columns or fewer links side by side.")
    six = problems(*spoiled("rebase-graph", side_by_side(6, "configuration")))
    assert any(p.endswith("Use shorter words or fewer columns.") for p in six)
