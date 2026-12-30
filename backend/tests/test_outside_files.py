"""A file outside the change is edited after the review ran, and an answer has the explanation written again on what it rested on
(ruling R71). No animation then shows or lights another line than the one it names, and nothing that was confirmed is lost."""
import os
from pathlib import Path

import pytest
from scripted_llm import read_step, uart_scene
from test_guided_build import reviewed  # noqa: F401  (a fixture)
from test_guided_keeping import FIRST, LOGGER, R, Stops, _answer, _edited, _points, _slides, again, explained, model  # noqa: F401
from test_guided_making import DRAWS

from codetortoise.guided.blobs import BLOB
from codetortoise.guided.build import build_read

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


def _changed(svc):
    """The first batch's animation drawn again at a wish, and put in place."""
    slide = _slides(svc)[FIRST]
    key = slide["scene"]["key"]
    assert svc.owner.post(f"{R}/scenes/{key}/redraw", json={"wish": "Show main"}).status_code == 202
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
