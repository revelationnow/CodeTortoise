"""The review as slides (spec 2026-12-27-issue-then-solution §3 to §5): what a reviewer gets, and what its creator alone does."""
import json
import re

import pytest
from scripted_llm import READ_SHORTS, READ_TITLES, read_answer, read_step
from test_guided_build import _read as built
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_report import SEND, _cause, _place, _read, _snip, _topic
from test_scene_ideas import idea

from codetortoise.guided.blobs import OWN_MARK
from codetortoise.guided.drawing import _Lines, chapter_keys, own_keys
from codetortoise.guided.model import (
    Also,
    Ask,
    Batch,
    BatchCl,
    Chapter,
    ClReasons,
    Connection,
    Dispute,
    Point,
    Reason,
    Said,
    TakenOut,
    Touch,
)
from codetortoise.guided.parts import Run
from codetortoise.guided.scenes import ChapterScene
from codetortoise.guided.shapes import NO_PLACE, UnjudgedRow
from codetortoise.guided.slides import People, PointMark, SceneMark, SlidesView, slides
from codetortoise.guided.stacks import Frame, Stack
from codetortoise.llm.client import LlmError
from codetortoise.scenes.model import Scene

MARKER = "MARKER"


@pytest.fixture
def demo(open_):  # noqa: F811
    svc = open_()
    svc.read = built(svc)
    return svc


def _unexplained(system, user):
    """No chapter gets an answer."""
    return LlmError("no answer") if read_step(user) in READ_TITLES else read_answer(system, user)


def _of(read, drawn=(), role="reviewer", **people):
    return slides(read, list(drawn), role, People(**people))


def _drawn(batch, point="", **more):
    return ChapterScene(batch=batch, point=point, key=f"scene-{batch}{point}", scene=Scene.model_validate(idea("One")), **more)


def _checks(s):
    """The checks of a slide of the creator's, wherever they stand."""
    rows = [r.check for a in s.more.rows for r in a.rows]
    return [*(k for p in s.points for k in p.checks), *rows, *(k for u in s.more.unknown for k in u.checks)]


# ------------------------------------------------------------------ the batches
def test_the_batches_stand_in_order_with_what_they_change(demo):
    v = _of(demo.read)
    assert (v.role, v.headline) == ("reviewer", demo.read.headline)
    assert [(b.n, b.title, b.short) for b in v.batches] == list(zip((1, 2, 3, 4), READ_TITLES, READ_SHORTS, strict=True))
    assert [b.kind for b in v.batches] == ["changed", "new", "changed", "fix"] and len({b.key for b in v.batches}) == 4
    assert [(c.cl, c.part, c.elsewhere) for c in v.batches[1].changelists] == [(103, False, []), (104, True, [4]), (105, False, [])]
    assert [(s.name, s.batches) for s in v.systems] == [("app", []), ("service", [2]), ("driver", [1, 3]), ("hal", [3])]
    assert v.passes == demo.read.passes


@pytest.mark.parametrize("role", ["reviewer", "creator"])
def test_every_changed_line_is_in_one_slide_or_belongs_to_none(demo, role):
    lost = demo.read.batches.pop()                         # its lines are of no batch now
    v = _of(demo.read, role=role)
    shown = [(f.path, r.mark, r.old or r.new) for b in v.batches for f in b.files for h in f.hunks for r in h.rows]
    stray = [(f.path, r.mark, r.old or r.new) for f in v.stray for h in f.hunks for r in h.rows]
    every = [(r.path, "del" if r.side == "before" else "add", n) for r in demo.read.runs for n in range(r.first, r.last + 1)]
    assert sorted([*shown, *stray]) == sorted(every) and lost.files == [f.path for f in v.stray]


@pytest.mark.parametrize("answer", [read_answer, _unexplained])
def test_what_a_batch_reaches_is_told_by_rules_alone(open_, answer):  # noqa: F811
    read = built(open_(answer))
    v = _of(read)
    for b, ch in zip(v.batches, read.chapters, strict=True):
        assert [(r.label, r.path, r.line) for r in b.reached] == [(p.label, p.at.path, p.at.line) for p in ch.places]
        said = json.dumps([r.model_dump(by_alias=True) for r in b.reached])
        assert not any(c.text in said or f'"{c.verdict}"' in said for c in ch.connections)
    first = {r.label: r for r in v.batches[0].reached}
    assert first["logger_flush"].how == "result not used" and first["uart_errors"].how == "reads it"
    [marked] = [r for r in first["logger_flush"].rows if r.marks]
    assert "uart_send" in marked.text and [m.n for m in marked.marks] == [0]


def test_a_batch_without_an_explanation_has_its_code_alone(open_):  # noqa: F811
    v = _of(built(open_(_unexplained)))
    assert all((b.issue, b.solution, b.scene) == (None, None, None) and b.files for b in v.batches) and v.batches[0].reached


# ------------------------------------------------------------------ the topics
def test_the_first_topic_is_named_by_the_kind(demo):
    v = _of(demo.read)
    assert [b.issue.name for b in v.batches] == ["The issue", "The need", "The issue", "The issue"]
    assert {b.solution.name for b in v.batches} == {"The solution"}
    t = v.batches[0].issue
    assert (t.title, t.hit) == ("Every write looked like a success", "Callers could check the result, but it told them nothing.")


def test_a_topic_names_the_lines_it_rests_on(demo):
    first, *_, last = _of(demo.read).batches
    [old] = [x for x in last.issue.lines if x.side == "before"]
    assert (old.path, old.line, old.says) == ("cpp/engine.cpp", 21, "`svc::Engine::step`")
    assert [(x.side, x.line) for x in last.solution.lines] == [("before", 21)]                 # it cites the old lines alone
    assert "`return -2` when `len > 64`" in [x.says for x in first.solution.lines]
    assert all(x.line and x.path == "driver/uart.c" for x in first.solution.lines)


def _why(read, *reasons, **found):
    read.chapters[0].why = list(reasons)
    read.reasons = [ClReasons(cl=cl, reasons=[r for r in reasons if r.cl == cl], parts=["P1"], **found) for cl in (7, 8)]
    return _of(read).batches[0].issue


def _reason(cl=7, kind="trigger", **more):
    return Reason(**{"cl": cl, "kind": kind, "text": "", "quote": "A client saw it.", "source": "description", "parts": ["P1"],
                     **more})


def test_a_quote_says_whose_words_it_is():
    t = _why(_read(), _reason(text="By a model"))
    assert (_said(t), t.inferred) == ([("A client saw it.", "", 7, "")], False)
    t = _why(_read(), _reason(by="dana", quote="We saw it.", source="creator"))
    assert (_said(t), t.inferred) == ([("We saw it.", "dana", 7, "")], False)
    t = _why(_read(), _reason(kind="noticed"), _reason(8, "problem", quote="It broke."),
             _reason(8, quote="It is old.", source="code"))
    assert _said(t) == [("It broke.", "", 8, "")] and _of(_read()).batches[0].solution.quotes == []


def _said(t):
    return [(q.text, q.by, q.cl, q.about) for q in t.quotes]


def test_what_is_read_from_the_code_says_so_only_when_no_description_gives_a_reason():
    t = _why(_read(), _reason(source="code"))
    assert (t.quotes, t.inferred) == ([], True)
    assert _why(_read()).inferred
    assert not _why(_read(), unsure=True).inferred and not _why(_read(), told_by_owner=True).inferred
    assert not _of(_read(reasons=[])).batches[0].issue.inferred                               # nobody looked


# ------------------------------------------------------------------ the key
def test_a_key_lasts_until_something_a_reviewer_sees_is_another():
    def key(change=lambda ch, read: None):
        read = _read()
        change(read.chapters[0], read)
        out = [_of(read, role=role).batches[0].key for role in ("reviewer", "creator")]
        assert out[0] == out[1]
        return out[0]
    was = key()
    assert re.fullmatch(r"slide-[0-9a-f]{20}", was)

    def moved(ch, read):
        for r in read.runs:
            r.first, r.last = r.first + 5, r.last + 5
    same = [lambda ch, _: ch.points.clear(), lambda ch, _: ch.connections.clear(), lambda ch, _: ch.also.clear(),
            lambda ch, _: ch.untested.clear(), lambda ch, _: ch.unknown.clear(), lambda ch, _: ch.to_check.clear(),
            lambda _, read: setattr(read.batches[0], "title", "Another"), lambda _, read: read.batches.reverse(), moved]
    assert [key(c) if i != 7 else was for i, c in enumerate(same)] == [was] * len(same)
    other = [lambda ch, _: setattr(ch, "kind", "fix"), lambda ch, _: setattr(ch.issue, "hit", "Nobody."),
             lambda ch, _: setattr(ch, "solution", None), lambda ch, _: ch.why.append(_reason()),
             lambda _, read: read.runs[0].rows.__setitem__(0, "    other();")]
    assert len({was, *map(key, other)}) == len(other) + 1


def test_batches_that_say_the_same_have_keys_of_their_own():
    read = _read(chapters=[], runs=[], batches=[Batch(id=f"B{n}", title="One", parts=[]) for n in (1, 2)])
    one, two = _of(read).batches
    assert one.key != two.key and [b.key for b in _of(read).batches] == [one.key, two.key]


# ------------------------------------------------------------------ the scene
def test_a_scene_comes_with_its_code_and_its_call_paths():
    path = Stack(id="S1", side="after", goes_on=False, frames=[Frame(name="main", path="m.c", line=3)])
    s = _of(_read(), [_drawn("B1", stacks=[path])]).batches[0].scene
    assert s.scene.name == "One" and s.stacks == [path] and (s.key, s.by) == ("scene-B1", "")
    assert _of(_read(), [_drawn("B1")]).batches[0].scene.stacks == []                          # none known: none is made up
    used = _of(_read(), [_drawn("B1")], scenes={"scene-B1": SceneMark(state="used", user="owner")})
    assert used.batches[0].scene.by == "owner"


def test_what_a_scene_asks_and_the_scene_of_a_point_are_the_creators():
    scenes = [_drawn("B1"), _drawn("B1", "point-1"), _drawn("B2", "point-9")]
    asked = scenes[0].scene.confirm
    mine, his = (_of(_read(), scenes, role).batches for role in ("creator", "reviewer"))
    assert asked and mine[0].scene.scene.confirm == asked and his[0].scene.scene.confirm == []
    assert mine[0].points[0].scene.key == "scene-B1point-1" and his[1].scene is None
    assert scenes[0].scene.confirm == asked
    skip = {"confirm"}
    assert mine[0].scene.scene.model_dump(exclude=skip) == his[0].scene.scene.model_dump(exclude=skip)


# ------------------------------------------------------------------ a reviewer's bytes
# the kinds of text that only the creator may see: each stands somewhere in what `_tainted` gives
PLANTED = ("point", "known", "connection", "effect", "place", "dispute", "also", "to_check", "unknown", "untested", "dropped",
           "left_out", "rewritten", "taken_out", "reason", "question", "note", "confirm", "scene note", "none_because",
           "instead", "touch", "against")


def _bad(kind):
    return f"{MARKER} {kind} it leaks"


def _tainted(read):
    """The read with the marker in every text that only its creator may see, and scenes with it."""
    for ch in read.chapters:
        point = {f: _bad("point") for f in ("title", "what", "hit", "ask")}
        ch.points = [Point(key=f"{MARKER}-{k}", kind=k, **point, checks=[f"{MARKER}|{k}"], known=[_bad("known")])
                     for k in ("fix", "check", "reason", "note")]
        for i, c in enumerate(ch.connections):             # the first has no check: it stands by itself
            c.verdict, c.text, c.checks = "side_effect", _bad("connection" if i else "effect"), [_bad("connection")] * bool(i)
        for p in ch.places:
            p.checks, p.shape = [_bad("place")], _bad("place")
        ch.disputes = [Dispute(quote="uart: refuse", text=_bad("dispute"), cites=["C1"])]
        ch.also += [Also(check=_bad("also"), kind="caller", text=_bad("also"), path="a.c", line=3, label=_bad("also"))]
        ch.to_check, ch.unknown = [Said(text=_bad("to_check"))], [Said(text=_bad("unknown"), checks=[_bad("unknown")])]
        ch.untested = [Also(check=_bad("untested"), kind="untested", text=_bad("untested"), path="a.c", line=1)]
        ch.dropped, ch.left_out, ch.rewritten = [_bad("dropped")], [_bad("left_out")], [_bad("rewritten")]
        ch.taken_out = [TakenOut(of="issue", text=_bad("taken_out"), why=_bad("taken_out"), instead=_bad("instead"))]
        ch.touches = [Touch(text=t, point=k) for t in (_bad("touch"), ch.solution.what if ch.solution else "")
                      for k in (f"{MARKER}-fix", _bad("touch"))]
        ch.why = [Reason(cl=read.batches[0].cls[0].cl, kind="trigger", text=_bad("reason"), quote="A client saw it.",
                         source="description", parts=["P1"])]
    read.chapters.append(read.chapters[0].model_copy(update={"batch": "B99"}))
    bad = _bad("note")
    read.notes = [bad, f"chapter B1: left out of the answer: {bad}", f"points: {bad}; the first answer stands"]
    read.reasons = [ClReasons(cl=c.cl, questions=[Ask(text=_bad("question"), about="trigger")], parts=["P1"])
                    for c in read.batches[0].cls]
    scene = Scene.model_validate(idea("One", ("confirm", [_bad("confirm")])))
    note = [_bad("scene note")]
    scenes = [_drawn("B1", notes=note).model_copy(update={"scene": scene, "against": [_bad("against"), f"{MARKER}-fix"]}),
              _drawn("B1", f"{MARKER}-fix", notes=note),
              ChapterScene(batch="B2", key="k", none_because=_bad("none_because"), notes=note)]
    every = read.model_dump_json() + "".join(s.model_dump_json() for s in scenes)
    assert [k for k in PLANTED if _bad(k) not in every] == []
    return read, scenes


def _people():
    bad = f"{MARKER} it leaks"
    return {"points": {f"{MARKER}-fix": PointMark(state="fine", user=MARKER, text=bad)}, "marked": {f"{MARKER}|check"},
            "unjudged": [UnjudgedRow(at="unjudged-1", finding=MARKER, text=bad, path="driver/uart.c", line=1, checks=[bad],
                                     state="open")]}


@pytest.mark.parametrize("which", ["demo", "by hand"])
def test_nothing_of_the_creators_is_in_a_reviewers_answer(demo, which):
    read, scenes = _tainted(demo.read if which == "demo" else _read())
    his = _of(read, scenes, "reviewer", **_people())
    assert MARKER not in his.model_dump_json() and all((b.points, b.more) == (None, None) for b in his.batches)
    # beside a text that is the creator's
    assert [q.text for q in his.batches[0].issue.quotes] == ["A client saw it."]
    mine = _of(read, scenes, "creator", **_people()).model_dump_json()
    shown = {*PLANTED} - {"place", "dispute", "dropped", "rewritten", "reason", "question", "scene note", "none_because", "note",
                         "touch", "against"}                # of these the words that stand, not what they are kept by
    assert [k for k in shown if _bad(k) not in mine] == []


def test_the_fields_a_reviewer_gets_are_known(demo):
    """A field that is new stands here only once somebody has thought of what a reviewer may see."""
    def fields(x):
        if isinstance(x, dict):
            return set().union(x, *map(fields, x.values()))
        return set().union(*map(fields, x)) if isinstance(x, list) else set()
    v = _of(demo.read, [_drawn("B1")])
    v.files = {}
    known = set("""role headline systems passes batches files stray notes does src dst n title short changelists reached issue
        solution reviewed_by points more cl part elsewhere author_text hunks also rows mark marks from how changed folds first last
        what hit quotes by about inferred lines side says""".split())
    scene = set("""key scene stacks by tag name pitch layout code before now confirm kind slots cells counts panel id col row path
        old new things steps label look at ends shown text takes source moves runs values thing after do to actor excerpt line stack
        value""".split())
    looks = {"plain", "main", "new", "good", "bad", "waiting", "faded"}
    assert fields(json.loads(v.model_dump_json(by_alias=True))) <= known | scene | looks


def test_the_notes_are_the_reviews_own_state_for_a_reviewer():
    read = _read()
    mine, his = (_of(read, role=role, notes=["It is being written."]).notes for role in ("creator", "reviewer"))
    assert his == ["It is being written."] and mine == [*his, "Batch 2 could not be explained."]


# ------------------------------------------------------------------ the creator's
@pytest.mark.parametrize("answer", [read_answer, _unexplained])
def test_every_open_check_stands_once_in_a_point_or_among_the_places(open_, answer):  # noqa: F811
    svc = open_(answer)
    read = built(svc)
    every = {k["key"] for k in svc.store.get_blob(1, "reading")["checks"] if k["kind"] != "cleared"}
    found = [k for b in _of(read, role="creator").batches for k in _checks(b)]
    assert len(found) == len(set(found)) and set(found) == every


def test_a_check_of_two_points_stands_with_the_first_and_one_of_a_verdict_among_the_places():
    read = _read()
    ch = read.chapters[0]
    ch.points = [Point(key=f"p{i}", kind=k, title="T", what="W", checks=["k1", f"own{i}"])
                 for i, k in enumerate(("note", "check", "fix"))]
    ch.connections[1].checks = ["caller|b.c|flush|send"]
    [first, _] = _of(read, role="creator").batches
    assert [(p.key, p.checks) for p in first.points] == [("p2", ["k1", "own2"]), ("p1", ["own1"]), ("p0", ["own0"])]
    got = _checks(first)
    assert len(got) == len(set(got)) and {"k1", "k2", "k7", "k8", "caller|b.c|flush|send"} <= set(got)
    [row] = [r for a in first.more.rows for r in a.rows if r.check == "caller|b.c|flush|send"]
    assert (row.path, row.line) == ("b.c", 22) and "`flush`" in row.text and "It sends one byte." not in row.text


def test_the_points_stand_by_kind_and_then_as_the_model_ranked_them():
    read = _read()
    kinds = ["note", "check", "fix", "reason", "check", "fix"]
    read.chapters[0].points = [Point(key=f"p{i}", kind=k, title="T", what="W", known=["Nothing calls it."])
                               for i, k in enumerate(kinds)]
    points = _of(read, role="creator").batches[0].points
    assert [p.key for p in points] == ["p2", "p5", "p1", "p4", "p3", "p0"] and points[0].known == ["Nothing calls it."]


def test_a_point_says_what_became_of_it():
    marks = {"point-1": PointMark(state="fixing", user="owner", text="Next week", again=False)}
    [p] = _of(_read(), role="creator", points=marks).batches[0].points
    assert (p.state, p.by, p.said, p.again) == ("fixing", "owner", "Next week", False)
    [p] = _of(_read(), role="creator", points={"point-1": PointMark(state="fixing", user="owner", again=True)}).batches[0].points
    assert (p.state, p.again) == ("open", True)
    [p] = _of(_read(), role="creator").batches[0].points
    assert (p.state, p.by, p.said, p.again) == ("open", "", "", False)
    [p] = _of(_read(), role="creator", marked={"k9"}).batches[0].points                       # settled in Explore
    assert p.state == "fine"


def test_a_point_names_its_lines(demo):
    first = _of(demo.read, role="creator").batches[0]
    [p] = [p for p in first.points if p.kind == "check"]
    assert [(x.path, x.says) for x in p.lines] == [("driver/uart.c", "`*err += 1` when `len > 64`"),
                                                   ("app/main.c", "`main`: result returned")]
    read = _read()
    read.chapters[0].points[0].cites = []
    [p] = _of(read, role="creator", checks={"k9": read.chapters[0].also[0]}).batches[0].points
    assert [(x.path, x.line) for x in p.lines] == [("far.c", 3)]                              # else those of its checks


def _long(read, rows, *points, behind=()):
    """The first batch with this code in a.c, every line of it changed, and these points."""
    ch, read.batches[0].files = read.chapters[0], ["a.c", "z.c"]
    ch.snippets[0] = _snip("C1", "a.c", 1, rows, range(1, len(rows) + 1), label="send")
    ch.behind = list(behind)
    ch.points = list(points)
    return [[(x.path, x.side, x.line, x.says) for x in p.lines] for p in _of(read, role="creator").batches[0].points]


def _about(title, what="W", hit="", ask="", cites=("C1",), **more):
    return Point(key=f"point-{title}", kind="check", title=title, what=what, hit=hit, ask=ask, cites=list(cites), **more)


def test_the_first_line_of_a_point_is_the_one_it_is_about_not_the_first_it_cites():
    rows = ["int send(int n)", "{", "    size_t left = n;", "    left -= skip;", "    return left;", "}"]
    head = _snip("H1", "far.h", 9, ["#define LIMIT 64"])
    drop = _snip("H2", "z.c", 40, ["void drop(void)", "{", "    left = 0;", "}"], label="drop")
    waits = _about("`drop` waits no longer", "It keeps `LIMIT`.", cites=["H1", "C1", "H2"])
    [got] = _long(_read(), rows, waits, behind=[head, drop])
    assert got[0][:3] == ("z.c", "after", 40) and {x[0] for x in got} == {"far.h", "a.c", "z.c"}       # the rest stay
    [got] = _long(_read(), rows, _about("`LIMIT` wraps", "`skip` may be more than `left`.", cites=["H1", "C1"]), behind=[head])
    assert got[0][:3] == ("a.c", "after", 4)                                  # the page has the batch's own code


def test_what_a_point_asks_moves_it_only_when_nothing_else_names_its_line():
    rows = ["int copy(void)", "{", "    if (!right)", "        return -1;", "    if (!input->name)", "        return 0;", "}"]
    ask = "Should it fail, as it does for `right`?"
    [got] = _long(_read(), rows, _about("The check is on the input", "It tests `input`.", ask=ask))
    assert got[0][2] == 5
    [got] = _long(_read(), rows, _about("One is unsafe", ask=ask))
    assert got[0][2] == 3


def test_no_two_lines_of_a_point_have_the_same_words():
    rows = ["int send(int n)", "{", "    a(n);", "    b(n);", "}"]
    parts = [_snip("H1", "far.c", n, [f"    x = {n};"], label="reset, writes `x`") for n in (9, 20, 31)]
    other = _snip("C9", "a.c", 4, ["    b(n);"], [4], label="send")
    bare = [_snip("C7", "one.cmake", 3, ["set(ONE 1)"]), _snip("C8", "one.cmake", 8, ["set(TWO 1)"])]
    about = _about("It is `x`", "`a` runs.", cites=["H1", "C1", "C9", "C7", "C8"])
    [got] = _long(_read(), rows, about, behind=[*parts, other, *bare])
    assert [x[0] for x in got].count("far.c") == 1                            # one fact is one link
    says = [x[3] for x in got]
    assert len(set(says)) == len(says) == 5 and all(says)
    assert {"`send`: `a(n);`", "`send`: `b(n);`", "`set(ONE 1)`", "`set(TWO 1)`"} <= set(says)


def _wrong(read, **more):
    ch = read.chapters[0]
    text = "`send` drops all beyond 64. " + "It says so nowhere. " * 14 + "The caller loses them."
    ch.disputes = [Dispute(quote="keeps every byte", text=text, cites=["C1"])]
    ch.points = [Point(key="point-m", kind="reason", title="The code doesn't do what the message says",
                       what="`send` drops all beyond 64.", ask="Is “keeps every byte” still right?", cites=["C1"], cl=7),
                 Point(key="point-r", kind="reason", title="Missing: what triggered it", what="No reason given.", ask="Why?", cl=7),
                 Point(key="point-c", kind="check", title="T", what="W")]
    return {p.key: p for p in _of(read, role="creator", **more).batches[0].points}


def test_a_message_that_the_code_contradicts_is_a_check_that_names_both():
    points = _wrong(_read())
    p = points["point-m"]
    assert (p.kind, p.cl, p.about, p.what) == ("check", 7, "", "The message says “keeps every byte”.")
    assert p.hit.startswith("`send` drops all beyond 64.") and p.hit.endswith("The caller loses them.")
    assert p.ask == "Is “keeps every byte” still right?" and p.lines
    assert (points["point-r"].kind, [*points]) == ("reason", ["point-m", "point-c", "point-r"])


def test_a_contradicted_message_whose_words_the_read_has_not_kept_says_what_the_point_has():
    read = _read()
    read.chapters[0].points = [Point(key="point-m", kind="reason", title="T", what="It drops them.",
                                     ask="Is “keeps every byte” still right?", cites=["C1"], cl=7)]
    [p] = _of(read, role="creator").batches[0].points
    assert (p.kind, p.what, p.hit) == ("check", "The message says “keeps every byte”.", "It drops them.")


def test_what_was_taken_out_stands_apart():
    read = _read()
    read.chapters[0].taken_out = [TakenOut(of="issue", text="It was slow.", why="It wasn't.")]
    more = _of(read, role="creator", marked={"k1", "gone"}).batches[0].more
    assert more.taken_out == read.chapters[0].taken_out and more.look == ["Check who reads the count."]
    assert [u.text for u in more.unknown] == ["Why the limit is 64.", "Nothing ties these changes to the rest."]
    assert more.marked == ["k1"]


def test_every_verdict_of_harm_is_in_a_point_has_a_check_or_stands_by_itself():
    read = _read()
    ch = read.chapters[0]
    ch.connections = [Connection(cause="E1", place="L3", verdict="side_effect", text="The program fails."),
                      Connection(cause="E2", place="L1", verdict="unclear", text="With a check.", checks=["own"]),
                      Connection(cause="E2", place="L2", verdict="side_effect", text="In a point."),
                      Connection(cause="E2", place="L4", verdict="unclear", text="Cited by a point."),
                      Connection(cause="E2", place="L5", verdict="copes", text="No harm."),
                      Connection(cause="E2", place="L99", verdict="unclear", text="Nobody knows where.")]
    ch.points = [Point(key="p", kind="check", title="T", what="W", places=["L2"], cites=["L4"])]
    marks = [k for of, said in chapter_keys(read, _Lines(read)) for k in own_keys(of, said) if k]
    [first, _] = _of(read, role="creator").batches
    assert [(e.label, e.path, e.line, e.verdict, e.text) for e in first.more.effects] == [
        ("main", "b.c", 31, "side_effect", "The program fails."),
        ("user", "b.c", 40, "unclear", "Cited by a point."),                 # no point says that it does harm there
        (NO_PLACE, "", None, "unclear", "Nobody knows where.")]
    keys = [e.key for e in first.more.effects]
    assert "own" in _checks(first) and len(marks) == 4 and set(keys) < set(marks) and all(k.startswith(OWN_MARK) for k in marks)
    assert first.more.marked == [] and _of(read, role="creator", marked=set(keys[:1])).batches[0].more.marked == keys[:1]
    assert "The program fails." not in _of(read).model_dump_json()


def test_a_mark_from_before_the_slides_still_finds_its_verdict():
    [e] = _of(_read(), role="creator").batches[0].more.effects
    assert e.key == "guided-place-43609632e574ea0b69b1"


def test_two_verdicts_that_say_the_same_are_settled_apart():
    read = _read()
    read.chapters[0].connections = [Connection(cause=c, place="L3", verdict="unclear", text="Hm.") for c in ("E1", "E2")]
    one, two = _of(read, role="creator").batches[0].more.effects
    assert one.key != two.key


def test_the_creator_is_told_what_the_model_was_not_shown():
    assert _of(_read(), role="creator").batches[0].more.left_out == ["12 more callers of `send`", "1 more excerpt"]


def test_a_finding_nobody_judged_stands_with_the_batch_it_is_nearest_to():
    def row(n, path, line=None):
        return UnjudgedRow(at=f"unjudged-{n}", finding=f"F{n}", text="It grows.", path=path, line=line, checks=[], state="open")
    rows = [row(1, "b.c", 14), row(2, "a.c", 99), row(3, "b.c"), row(4, "else.h"), row(5, "")]
    one, two = _of(_read(), role="creator", unjudged=rows).batches
    assert ([u.finding for u in one.more.unjudged], [u.finding for u in two.more.unjudged]) == (["F2"], ["F1", "F3", "F4", "F5"])


# ------------------------------------------------------------------ both
def test_who_reviewed_a_batch_is_told_to_all():
    key = _of(_read()).batches[0].key
    for role in ("creator", "reviewer"):
        v = _of(_read(), role=role, reviewed={key: ["bob", "dana"], "gone": ["eve"]})
        assert [b.reviewed_by for b in v.batches] == [["bob", "dana"], []]


def test_odd_batches_are_whole():
    """Only deleted files, a file without text, no changelist, a chapter that cites nothing it has."""
    gone = Run(path="old.c", side="before", first=1, last=2, cl=None, part="P1", rows=["int a;", "int b;"])
    ch = Chapter(batch="B1", kind="cleanup", solution=_topic("`send` is gone.", cites=["C9", "E9", "C1", "K1"]),
                 snippets=[_snip("C1", "old.c", 1, ["int a;", "int b;"], [1, 2], side="before")])
    read = _read(chapters=[ch], runs=[gone], systems=[], passes=[], notes=[],
                 batches=[Batch(id="B1", title="Old code goes", parts=["P1"], files=["logo.png", "old.c"], cls=[])])
    for role in ("reviewer", "creator"):
        [b] = _of(read, role=role).batches
        assert b.issue is None and [(x.path, x.side, x.line) for x in b.solution.lines] == [("old.c", "before", 1)]
        assert [(f.path, len(f.hunks)) for f in b.files] == [("logo.png", 0), ("old.c", 1)]
    assert SlidesView.model_validate_json(_of(read, role="creator").model_dump_json(by_alias=True))


def test_a_topic_marks_the_line_that_has_what_it_names():
    ch = Chapter(batch="B1", issue=_topic("`dropped` was never counted.", cites=["L1"]), places=[_place("L1", 13, 8, "send(n)")],
                 causes=[_cause("E2", 5, 8, "return -2;")],
                 solution=_topic("Over 64 it gives `-2`, and `errors` grows.", cites=["C1"]),
                 snippets=[_snip("C1", "a.c", 1, SEND, [3, 4, 5, 6], label="send")])
    read = _read(chapters=[ch], batches=[Batch(id="B1", title="One", parts=["P1"], files=["a.c"], cls=[BatchCl(cl=7)])])
    [b] = _of(read).batches
    assert [(x.side, x.line, x.says) for x in b.solution.lines] == [("after", 4, "`send`")]
    assert [(x.line, x.says) for x in b.issue.lines] == [(13, "`user`: result not used")]
