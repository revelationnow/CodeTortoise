"""The review as slides (spec 2026-12-27-issue-then-solution §3 to §5): what a reviewer gets, and what its creator alone does."""
import json
import re

import pytest
from scripted_llm import READ_SHORTS, READ_TITLES, read_answer, read_step
from test_guided_build import _read as built
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_report import SEND, _cause, _place, _read, _snip, _topic
from test_scene_ideas import idea

from codetortoise.guided.model import Batch, BatchCl, Chapter, ClReasons, Point, Reason, Said, TakenOut
from codetortoise.guided.parts import Run
from codetortoise.guided.scenes import ChapterScene
from codetortoise.guided.shapes import UnjudgedRow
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
    assert (t.quote, t.by, t.inferred) == ("A client saw it.", "CL 7", False)
    t = _why(_read(), _reason(by="dana", quote="We saw it."))
    assert (t.quote, t.by, t.inferred) == ("We saw it.", "dana", False)
    t = _why(_read(), _reason(kind="noticed"), _reason(8, "problem", quote="It broke."),
             _reason(8, quote="It is old.", source="code"))
    assert (t.quote, t.by) == ("It broke.", "CL 8")
    assert _of(_read()).batches[0].solution.quote == ""


def test_what_is_read_from_the_code_says_so_only_when_no_description_gives_a_reason():
    t = _why(_read(), _reason(source="code"))
    assert (t.quote, t.by, t.inferred) == ("", "", True)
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
def _tainted(read):
    """The read with the marker in every text that only its creator may see, and scenes with it."""
    bad = f"{MARKER} it leaks"
    for ch in read.chapters:
        ch.points = [Point(key=f"{MARKER}-{k}", kind=k, title=bad, what=bad, hit=bad, ask=bad, checks=[f"{MARKER}|{k}"],
                           known=[bad]) for k in ("fix", "check", "reason", "note")]
        for c in ch.connections:
            c.text, c.checks = bad, [bad]
        for p in ch.places:
            p.checks, p.shape = [bad], bad
        ch.disputes = [d.model_copy(update={"text": bad, "quote": bad}) for d in ch.disputes]
        ch.also += [a.model_copy(update={"text": bad, "check": bad, "label": bad}) for a in ch.also]
        ch.to_check, ch.unknown = [Said(text=bad)], [Said(text=bad, checks=[bad])]
        ch.untested = [a.model_copy(update={"text": bad, "check": bad}) for a in ch.untested]
        ch.dropped, ch.left_out, ch.rewritten = [bad], [bad], [bad]
        ch.taken_out = [TakenOut(of="issue", text=bad, why=bad)]
        for r in ch.why:
            r.text = bad
    read.chapters.append(read.chapters[0].model_copy(update={"batch": "B99"}))
    read.notes = [bad, f"chapter B1: left out of the answer: {bad}", f"points: {bad}; the first answer stands"]
    read.reasons = [c.model_copy(update={"questions": [q.model_copy(update={"text": bad}) for q in c.questions]})
                    for c in read.reasons]
    scene = Scene.model_validate(idea("One", ("confirm", [bad])))
    scenes = [_drawn("B1", notes=[bad]).model_copy(update={"scene": scene}), _drawn("B1", f"{MARKER}-fix", notes=[bad]),
              ChapterScene(batch="B2", key="k", none_because=bad, notes=[bad])]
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
    assert MARKER in _of(read, scenes, "creator", **_people()).model_dump_json()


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
        what hit quote inferred lines side says""".split())
    scene = set("""key scene stacks by name pitch layout code before now confirm kind slots cells counts panel id col row path old
        new things steps label look at ends shown text takes source moves runs values thing after do to actor excerpt line stack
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


def test_what_was_taken_out_stands_apart():
    read = _read()
    read.chapters[0].taken_out = [TakenOut(of="issue", text="It was slow.", why="It wasn't.")]
    more = _of(read, role="creator", marked={"k1", "gone"}).batches[0].more
    assert more.taken_out == read.chapters[0].taken_out and more.look == ["Check who reads the count."]
    assert [u.text for u in more.unknown] == ["Why the limit is 64.", "Nothing ties these changes to the rest."]
    assert more.marked == ["k1"]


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
