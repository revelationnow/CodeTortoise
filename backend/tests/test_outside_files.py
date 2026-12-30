"""A file outside the change is edited after the review ran, and an answer has the explanation written again on what it rested on
(ruling R71). No animation then shows or lights another line than the one it names, and nothing that was confirmed is lost."""
import json
import os
import re
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from scripted_llm import read_step, uart_scene
from test_guided_build import reviewed  # noqa: F401  (a fixture)
from test_guided_keeping import FIRST, LOGGER, R, Stops, _answer, _edited, _points, _slides, again, explained, model  # noqa: F401
from test_guided_making import DRAWS

from codetortoise.guided import build, marking
from codetortoise.guided.blobs import BLOB, SCENES
from codetortoise.guided.build import build_read
from codetortoise.guided.keeping import as_told
from codetortoise.guided.making import shown
from codetortoise.guided.model import Snippet
from codetortoise.guided.scenes import make_scenes, redraw, stored_scenes, wanted
from codetortoise.llm.replies import Asker

MAIN = "app/main.c"
CALL = "return uart_errors(&g_uart);"  # its line 13, which calls into the change
PADS = {"a line": "// a new first line\n", "a function": "static int pad(int n)\n{\n    return n;\n}\n"}


def with_main(system, user):
    """As `model`, but the animations of the first batch also show and light line 13 of main.c, until that is refused."""
    if system not in DRAWS or "THE SCENE TO CHECK:" in user or FIRST not in user or "not all of them are among" in user:
        return model(system, user)
    point = "WHAT STILL GOES WRONG" in user
    scene = uart_scene("With main", point)
    scene["code"].append({"path": MAIN, "old": [13, 13], "new": [13, 13]})
    for act in ("now",) if point else ("before", "now"):
        step = scene[act]["steps"][-1]
        step["runs"] = [{**step["runs"][0], "excerpt": 1, "line": 13}]
    return {"none_because": "", "scene": scene}


def _scenes(svc, who="owner"):
    b = _slides(svc, who)[FIRST]
    return [s for s in (b["scene"], *(p["scene"] for p in _points(b).values())) if s]


def _of_main(scene):
    return [(r["old"], r["new"], r["text"].strip()) for r in scene["rows"] if scene["scene"]["code"][r["excerpt"]]["path"] == MAIN]


def _as_code(prompt):
    """The rows of code that show the line: everything else says of which file and line it is."""
    return [r for r in prompt.split("\n") if CALL in r and MAIN not in r]


def _drawn(svc, n=0):
    return [u for s, u in svc.big.answer.answered[n:] if s in DRAWS and "THE SCENE TO CHECK:" not in u and FIRST in u]


@pytest.fixture(params=[(p, old) for p in PADS for old in (False, True)], ids=lambda p: f"{p[0]}{', an old date' * p[1]}")
def edit(request, fx):
    """`edit(svc)`: while it lasts main.c has something above its lines. An old date: as when a copy is put back."""
    pad, old = request.param
    f = Path(fx.root) / MAIN
    was = f.stat()

    class Edit:
        def __init__(self, svc):
            self.it = _edited(fx, svc, PADS[pad])

        def __enter__(self):
            self.it.__enter__()
            if old:
                os.utime(f, (1, 1))

        def __exit__(self, *a):
            self.it.__exit__(*a)
            os.utime(f, ns=(was.st_atime_ns, was.st_mtime_ns))
    return Edit


def test_the_line_is_drawn_while_the_file_is_as_it_was(again):  # noqa: F811
    svc = again(Stops(None, answer=with_main))
    _answer(svc)
    assert all(_as_code(u) for u in _drawn(svc))
    assert [_of_main(s) for s in _scenes(svc)] == [[], [(13, 13, CALL)]]         # the first is confirmed, and stays


def test_an_animation_drawn_after_an_edit_shows_no_line_of_the_file(again, edit):  # noqa: F811
    svc = again(Stops(None, answer=with_main))
    with edit(svc):
        _answer(svc)
        scenes, asked = _scenes(svc), _drawn(svc)
        reached = [r for p in _slides(svc)[FIRST]["reached"] if p["path"] == MAIN for r in p["rows"]]
    assert len(scenes) == 2 and all(_of_main(s) == [] for s in scenes)
    assert (13, CALL) in [(r["new"], r["text"].strip()) for r in reached]        # what the run found there still stands
    assert asked and not any(_as_code(u) for u in asked) and all(f"No line of {MAIN} can be in" in u for u in asked)


def _changed(svc, wish="Show main"):
    """The first batch's animation drawn again at a wish, and put in place."""
    slide = _slides(svc)[FIRST]
    key = slide["scene"]["key"]
    assert svc.owner.post(f"{R}/scenes/{key}/redraw", json={"wish": wish}).status_code == 202
    [row] = [s for s in svc.owner.get(R + "/scenes").json()["scenes"] if (s["slide"], s["point"]) == (slide["key"], "")]
    r = svc.owner.put(f"{R}/scenes/{row['key']}", json={"do": "show", "tag": row["ready"]})
    assert r.status_code == 200, row
    return _slides(svc, "bob")[FIRST]["scene"]


def test_one_that_its_creator_chose_stays_as_it_was(again, edit):  # noqa: F811
    svc = again(Stops(None, answer=with_main))
    was = _changed(svc)
    assert _of_main(was) == [(13, 13, CALL)]
    with edit(svc):
        _answer(svc)
        assert _slides(svc, "bob")[FIRST]["scene"] == was
        assert [s["state"] for s in svc.owner.get(R + "/scenes").json()["scenes"] if s["key"] == was["key"]] == ["redrawn"]


def test_one_that_its_creator_chose_keeps_its_line_when_it_is_changed(again, edit):  # noqa: F811
    """What it shows stands in the drawing itself, wherever the file has that line by now."""
    def larger(system, user):
        if system in DRAWS and "THE SCENE TO DRAW AGAIN:\n" in user and "Larger" in user:
            scene = json.loads(user.split("THE SCENE TO DRAW AGAIN:\n")[1].split("\n")[0])
            return {"changed": "It is larger.", "scene": {**scene, "name": f"{scene['name']}, larger"}}
        return with_main(system, user)
    svc = again(Stops(None, answer=larger))
    was, n = _changed(svc), len(svc.big.answer.answered)
    with edit(svc):
        now = _changed(svc, "Larger boxes")
    assert _of_main(was) == _of_main(now) == [(13, 13, CALL)] and now["scene"]["name"] == f"{was['scene']['name']}, larger"
    asked = _drawn(svc, n)
    assert asked and all([r.split()[0] for r in _as_code(u) if r.split()[0].isdigit()] == ["13"] for u in asked)


def test_one_changed_at_a_wish_shows_no_line_of_the_file_either(again, edit):  # noqa: F811
    svc = again(Stops(None, answer=with_main))
    n = len(svc.big.answer.answered)
    with edit(svc):
        now = _changed(svc)
    assert _of_main(now) == [] and _drawn(svc, n)
    assert all(f"No line of {MAIN} can be in" in u and not _as_code(u) for u in _drawn(svc, n))


def test_a_text_written_again_rests_on_what_its_batch_does(again, edit):  # noqa: F811
    svc = again(Stops(None))
    n = len(svc.big.answer.answered)
    with edit(svc):
        tag = _slides(svc)[FIRST]["issue"]["tag"]
        assert svc.owner.post(f"{R}/texts/B1/issue/rewrite", json={"wish": "Shorter.", "tag": tag}).status_code == 202
    asked = svc.big.answer.answered[n][1]                  # then it is checked
    assert [r.split()[0] for r in _as_code(asked)] == ["13"] and f"{MAIN} line 13" in asked


def _notes(svc):
    return [n for n in svc.store.get_blob(1, BLOB)["notes"] if "outside the change" in n]


def test_a_note_names_the_file_and_says_whose_lines_are_shown(again, edit):  # noqa: F811
    svc = again(Stops(None))
    assert _notes(svc) == []
    for n in range(2):                                     # also when the lines are kept once more
        with edit(svc):
            _answer(svc, f"Answer {n}.")
        [note] = _notes(svc)
        assert note.endswith(f": {MAIN}") and "the lines shown are those of the run" in note and "as they are now" not in note
    _answer(svc)                                           # it is as it was again
    assert _notes(svc) == []


def test_it_does_not_call_the_lines_of_a_first_explanation_those_of_the_run(again, fx):  # noqa: F811
    svc = again(Stops(None))
    with _edited(fx, svc):                                 # so what the run found is told of the lines as they are then
        svc.store.replace_blobs(1, [BLOB], [], {})
        build_read(svc, 1, say=lambda _: None)
    with _edited(fx, svc, "// one\n// two\n"):
        for n in range(2):
            _answer(svc, f"Answer {n}.")
            assert ["that the first explanation read" in n for n in _notes(svc)] == [True]


def test_the_batches_are_used_again_whatever_model_is_configured(again):  # noqa: F811
    """Ruling R76: a model that would group them otherwise is asked for the texts alone, until everything is asked anew."""
    def other(system, user):
        out = model(system, user)
        if read_step(user) == "batches":
            first = out["batches"][0]
            first["items"] += out["batches"].pop()["items"]
        return out
    svc = again(Stops(None))
    was = [b["parts"] for b in svc.store.get_blob(1, BLOB)["batches"]]
    svc.big.model, svc.big.answer = "another", Stops(None, answer=other)
    for text in ("One.", "Two."):
        _answer(svc, text)
        read = svc.store.get_blob(1, BLOB)
        assert [b["parts"] for b in read["batches"]] == was and read["model"] == "another"
    steps = [read_step(u) for _, u in svc.big.answer.answered]
    assert "batches" not in steps and {FIRST, LOGGER} <= {*steps}                 # the texts are the other model's
    build_read(svc, 1, fresh=True, say=lambda _: None)
    assert len(svc.store.get_blob(1, BLOB)["batches"]) == len(was) - 1


# ------------------------------------------------------------------ a file that is no place of the change (fix round 3)
# a file of another batch of the demo's change, of which nothing meets the first one. The fixture gives it to that batch as a file
# that nobody changed: the same text for the old code and the new
REGS = "hal/regs.c"


def _function(root):
    """The last function of that file as it is now: its first line, and its rows."""
    rows = (Path(root) / REGS).read_text().splitlines()
    first = max(n for n, r in enumerate(rows, 1) if r.startswith("{")) - 1
    return first, rows[first - 1:], rows


@pytest.fixture
def behind(monkeypatch, fx, again):  # noqa: F811
    """`behind(cited)`: a server where that function is code behind the change of the first batch, `cited` by its text or not, and
    the model draws a line of it. The number of that line, and its text."""
    first, rows, _ = _function(fx.root)
    n = first + 2                                          # the first line of its body
    real = build.with_background

    def with_regs(facts, look):
        out = real(facts, look)
        if "driver/uart.c" not in facts.batch.files:
            return out
        at, now, every = _function(fx.root)
        s = Snippet(id="H9", path=REGS, side="after", first=at, rows=now, cls=[None] * len(now), label="regs")
        return out.model_copy(update={"behind": [*out.behind, s], "texts": out.texts | {REGS: (every, every)}})
    monkeypatch.setattr(build, "with_background", with_regs)

    def answer(system, user):
        if system not in DRAWS or "THE SCENE TO CHECK:" in user or FIRST not in user:
            return model(system, user)
        point = "WHAT STILL GOES WRONG" in user
        if "THE SCENE TO DRAW AGAIN:\n" in user:           # it keeps all that nobody finds wrong
            scene = json.loads(user.split("THE SCENE TO DRAW AGAIN:\n")[1].split("\n")[0])
            if "not all of them are among" in user:
                scene = uart_scene("Without it", point)
            scene["name"] = f"{scene['name']}, larger"
            return {"changed": "It is larger.", "scene": scene}
        scene = uart_scene("With regs", point)
        scene["code"].append({"path": REGS, "old": [n, n], "new": [n, n]})
        for act in ("now",) if point else ("before", "now"):
            step = scene[act]["steps"][-1]
            step["runs"] = [{**step["runs"][0], "excerpt": 1, "line": n}]
        return {"none_because": "", "scene": scene}

    def make(cited):
        svc = again(Stops(None, answer=answer))
        if cited:
            read = svc.store.get_blob(1, BLOB)
            ch = next(c for c in read["chapters"] if c["batch"] == "B1")
            ch["behind"].append(Snippet(id="H9", path=REGS, side="after", first=first, rows=rows, cls=[None] * len(rows),
                                        label="regs").model_dump())
            svc.store.put_blob(1, BLOB, read)
        return svc
    return SimpleNamespace(make=make, line=(n, n, rows[2].strip()))


@pytest.fixture(params=[*PADS.values()], ids=[*PADS])          # after one line the old number is still in the function
def moved(request, fx):
    """While it lasts, something stands above that function."""
    @contextmanager
    def edited():
        f = Path(fx.root) / REGS
        was = f.read_text()
        f.write_text(request.param + was)
        try:
            yield
        finally:
            f.write_text(was)
    return edited


def _of_regs(scene):
    return [(r["old"], r["new"], r["text"].strip()) for r in scene["rows"] if scene["scene"]["code"][r["excerpt"]]["path"] == REGS]


def _place(svc, point):
    b = _slides(svc)[FIRST]
    return next(p for p in _points(b).values() if p["kind"] == "fix") if point else b


def _ask(svc, point, wish="Larger boxes"):
    """The animation of the batch, or of its point, is changed and put in place, or its row when nothing came."""
    key = _place(svc, point)["scene"]["key"]
    assert svc.owner.post(f"{R}/scenes/{key}/redraw", json={"wish": wish}).status_code == 202
    [row] = [s for s in svc.owner.get(R + "/scenes").json()["scenes"] if s["key"] == key]
    if row["ready"]:
        assert svc.owner.put(f"{R}/scenes/{key}", json={"do": "show", "tag": row["ready"]}).status_code == 200
        return _place(svc, point)["scene"]
    return row


def _with_regs(svc, point):
    """Its animation is one with that line."""
    raw = svc.store.get_blob(1, SCENES)
    keep = [s for s in raw if bool(s["point"]) != point or s["batch"] != "B1"]
    svc.store.put_blob(1, SCENES, keep)
    read = shown(svc.store.get_blob(1, BLOB))
    c = build.gathered(svc, 1)
    but = {(ch.batch, p.key if p else "") for ch, p in wanted(read) if ch.batch != "B1" or bool(p) != point}
    facts = {b.id: marking._facts(c, svc, 1, read, b.id) for b in read.batches}
    drawn = make_scenes(Asker(svc.strong, svc.ledger, 1, store=svc.store, fresh=True), read, facts, but=but)
    svc.store.put_blob(1, SCENES, [*(s.model_dump(mode="json") for s in drawn), *keep])
    return _place(svc, point)["scene"]


@pytest.mark.parametrize("wish", ["Larger boxes", ""])
@pytest.mark.parametrize("edited", [False, True])
@pytest.mark.parametrize("point", [False, True])
@pytest.mark.parametrize("cited", [False, True])
def test_a_changed_animation_keeps_its_lines_whatever_became_of_their_file(behind, moved, cited, point, edited, wish):
    """`cited`: the file is code behind the change as well, else only the drawing shows it."""
    svc = behind.make(cited)
    was = _with_regs(svc, point)
    assert _of_regs(was) == [behind.line]
    n = len(svc.big.answer.answered)
    with moved() if edited else nullcontext():
        now = _ask(svc, point, wish)
        again = _ask(svc, point, wish)                     # and once more from there
    assert _of_regs(now) == _of_regs(again) == [behind.line] and again["scene"]["name"] == "With regs, larger, larger"
    asked = svc.big.answer.answered[n:]
    assert len(asked) == 4                                 # a drawing and a look at it, both times
    text = behind.line[2]
    assert all(re.search(rf"^ *{behind.line[0]} +\| +{re.escape(text)}", u, re.M) for _, u in asked)
    others = [r for _, u in asked for r in u.split("\n") if re.match(rf" *\d+ +\| +{re.escape(text)}", r)]
    assert {r.split()[0] for r in others} == {str(behind.line[0])}
    if edited:
        assert all(f"Of {REGS} only these lines can be in" in u for _, u in asked)
    else:
        assert not any("only these lines can be in" in u or "No line of" in u for _, u in asked)


@pytest.mark.parametrize("edited", [False, True])
@pytest.mark.parametrize("point", [False, True])
def test_one_without_such_a_line_gets_none_of_a_file_that_only_the_text_cites(behind, moved, point, edited):
    svc = behind.make(True)
    n = len(svc.big.answer.answered)
    with moved() if edited else nullcontext():
        first = _with_regs(svc, point)
    assert _of_regs(first) == ([] if edited else [behind.line])
    asked = [u for s, u in svc.big.answer.answered[n:] if s in DRAWS and "THE SCENE TO CHECK:" not in u]
    assert any(re.search(rf"^ *\d+ +\| +{re.escape(behind.line[2])}", u, re.M) for u in asked) is not edited


def test_an_animation_on_code_of_the_change_that_is_another_now_costs_no_call(again):  # noqa: F811
    svc = again(Stops(None))
    raw = svc.store.get_blob(1, SCENES)
    s = next(s for s in raw if s["batch"] == "B1" and not s["point"])
    next(r for r in s["rows"] if r["new"])["text"] = "something_else();"
    svc.store.put_blob(1, SCENES, raw)
    n = len(svc.big.answer.answered)
    row = _ask(svc, False)
    assert row["why"] == "The code that this animation shows has changed, so it can't be drawn again."
    assert svc.big.answer.answered[n:] == []


def test_a_text_written_again_keeps_what_the_other_cites(behind, moved):
    """P3: the file is only code behind the change."""
    svc = behind.make(True)
    with moved():
        tag = _slides(svc)[FIRST]["issue"]["tag"]
        assert svc.owner.post(f"{R}/texts/B1/issue/rewrite", json={"wish": "Shorter.", "tag": tag}).status_code == 202
    rows = [r for r in svc.big.answer.answered[0][1].split("\n") if re.match(rf" *\d+ +\| +{re.escape(behind.line[2])}", r)]
    assert [r.split()[0] for r in rows] == [str(behind.line[0])]


def _bit(i, path, first, *rows):
    return Snippet(id=i, path=path, side="after", first=first, rows=[*rows], cls=[None] * len(rows))


def test_the_facts_lose_nothing_of_the_files_that_are_as_they_were(again):  # noqa: F811
    """A function behind the change is in several pieces under one id, of which a text may cite one, and another file was edited."""
    svc = again(Stops(None))
    read, c = shown(svc.store.get_blob(1, BLOB)), build.gathered(svc, 1)
    f = marking._facts(c, svc, 1, read, "B1")
    lines, now = ["a;", "", "b;", "", "c;"], ["new;", "x;"]
    pieces = [_bit("H1", "x/kept.c", 1, "a;"), _bit("H1", "x/kept.c", 3, "b;"), _bit("H2", "x/kept.c", 5, "c;")]
    f = f.model_copy(update={"behind": [*pieces, _bit("H3", "x/edited.c", 2, "x;")],
                             "texts": f.texts | {"x/kept.c": (lines, lines), "x/edited.c": (now, now)}})
    ch = next(ch for ch in read.chapters if ch.batch == "B1")
    ch = ch.model_copy(update={"behind": [pieces[0], _bit("H3", "x/edited.c", 1, "x;")]})
    out = as_told(ch, f)
    assert sorted(out.behind, key=lambda s: (s.id, s.first)) == [*pieces, _bit("H3", "x/edited.c", 1, "x;")]
    assert "x/edited.c" not in out.texts and out.texts["x/kept.c"] == (lines, lines)


def test_a_drawing_goes_on_with_lines_that_the_facts_do_not_give_any_more(again):  # noqa: F811
    svc = again(Stops(None))
    read, c = shown(svc.store.get_blob(1, BLOB)), build.gathered(svc, 1)
    s = next(s for s in stored_scenes(svc.store.get_blob(1, SCENES), 1) if s.batch == "B1" and not s.point)
    f = marking._facts(c, svc, 1, read, "B1").model_copy(update={"code": [], "fuller": [], "around": []})
    new = redraw(Asker(svc.strong, svc.ledger, 1, store=svc.store, fresh=True), f, read.chapters[0], s, "Larger boxes")
    assert new.scene and new.scene.code == s.scene.code and new.rows == s.rows
