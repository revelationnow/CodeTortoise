"""Animated scenes as data (spec 2026-12-25-animated-scenes §3, §5): the six samples, and each fault code can name."""
import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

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


def small(code, value, lineno=1):
    """What is wrong with a scene in which line `lineno` of `code` (all added) runs and n is said to be `value`."""
    new = code.split("\n")
    step = {"text": "It runs.", "takes": 1, "source": "code", "runs": [{"line": lineno}],
            "moves": [{"thing": "a", "do": "look", "to": "good"}],
            "values": [{"name": "n", "value": value, "code": "n", "source": "code"}]}
    scene = {"name": "Small", "pitch": "Small.", "layout": {"kind": "graph"},
             "code": [{"path": "a.c", "old": None, "new": [1, len(new)]}],
             "before": None, "now": {"things": [{"id": "a", "kind": "dot", "at": "0,0"}], "steps": [step] * 3},
             "confirm": ["It is so."]}
    return problems(*made({"files": {"old": {}, "new": {"a.c": new}}, "scene": scene}))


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
    scene["now"]["steps"][0]["values"] += [{"name": f"v{i}", "value": "1", "source": "field"} for i in range(5)]


def many_lines(scene):
    scene["code"] *= 3


def many_actors(scene):
    scene["now"]["steps"][0]["runs"] += [{"actor": a, "line": None} for a in "CDE"]


def still(scene):
    for step in scene["now"]["steps"]:
        step["moves"] = []


def crowd(scene):
    scene["now"]["things"] += [{"id": f"w{i}", "kind": "box", "at": "waiting"} for i in range(5)]


def run_nothing(scene):
    for run in scene["now"]["steps"][1]["runs"]:
        run["line"] = None


SPOILS = [
    # limits
    ("an act over 30 seconds", "rebase-graph", edit("before.steps.0.takes", 25), "Before: it lasts 35.4 seconds"),
    ("over 60 things", "radio-packet", many_things, "Now: it has 62 things"),
    ("over 8 state rows", "radio-packet", many_rows, "The scene: it lists 9 values"),
    ("over 14 code lines", "radio-lanes", many_lines, "The scene: it shows 21 lines"),
    ("too few steps", "rebase-graph", lambda s: s["now"]["steps"].__delitem__(slice(2, None)), "Now: it has 2 steps"),
    ("too many steps", "rebase-graph", lambda s: s["now"]["steps"].extend(s["now"]["steps"][3:4] * 4),
     "Now: it has 9 steps"),
    ("nothing to confirm", "rebase-graph", edit("confirm", []), "The scene: it has 0 sentences to confirm"),
    ("too much to confirm", "rebase-graph", edit("confirm", ["Yes."] * 5), "The scene: it has 5 sentences to confirm"),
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
    # labels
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
def test_a_change_that_only_adds_needs_no_before():
    def only_adds(s):
        s["before"] = None
        s["code"][0]["old"] = None
    assert problems(*spoiled("rebase-graph", only_adds)) == []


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
