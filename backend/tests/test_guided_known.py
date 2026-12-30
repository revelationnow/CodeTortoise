"""What code, not a model, sees to in the creator's points: a reason is asked for once a review, and a fact stands with a point
(spec 2026-12-27-issue-then-solution §5)."""
import pytest
from guided_workspace import _on_disk
from test_guided_chapters import _check, _point, _with, split, uart  # noqa: F401
from test_guided_parts import _change

from codetortoise.gates import Sources
from codetortoise.guided.answers import unsaid
from codetortoise.guided.facts import ChapterFacts, gather, known_of
from codetortoise.guided.gaps import Gap, ask_once, gaps
from codetortoise.guided.model import Ask, Batch, BatchCl, Chapter, ClReasons, Point, Snippet, Topic
from codetortoise.guided.parts import Run
from codetortoise.llm.chapters import plain_chapter
from codetortoise.reading import Check, build_checks

WHY, WHO = Ask(text="Why now?", about="trigger"), Ask(text="Who saw it?", about="noticed")


# ------------------------------------------------------------------ a reason is asked for once
def _asked(lines, reasons, kinds=()):
    """What each batch asks. `lines`: for each batch, how many changed lines each of its changelists has there."""
    batches = [Batch(id=f"B{n}", title="t", parts=[f"P{n}"], cls=[BatchCl(cl=cl, part=True) for cl in some])
               for n, some in enumerate(lines, 1)]
    runs = [Run(path=f"{cl}.c", side="after", first=1, last=k, cl=cl, part=f"P{n}", rows=["x"] * k)
            for n, some in enumerate(lines, 1) for cl, k in some.items() if k]
    chapters = [plain_chapter(ChapterFacts(batch=b, gaps=gaps(b, reasons))) for b in batches]
    for ch, kind in zip(chapters, kinds, strict=False):
        ch.kind = kind
    ask_once(batches, chapters, runs)
    return [[(p.cl, p.ask) for p in ch.points] for ch in chapters]


def test_a_changelist_in_three_batches_is_asked_where_most_of_its_lines_are():
    found = [ClReasons(cl=7, questions=[WHY, WHO])]
    both = [(7, WHY.text), (7, WHO.text)]
    assert _asked([{7: 2}, {7: 9}, {7: 3}], found) == [[], both, []]
    assert _asked([{7: 2}, {7: 5}, {7: 5}], found) == [[], both, []]          # of equals the first in reading order
    assert _asked([{7: 0}, {7: 0}], found) == [both, []]                      # files without lines


def test_two_changelists_keep_their_own_questions_also_in_the_same_words():
    found = [ClReasons(cl=7, questions=[WHY]), ClReasons(cl=8, questions=[WHY])]
    assert _asked([{7: 3, 8: 1}], found) == [[(7, WHY.text), (8, WHY.text)]]
    assert _asked([{7: 3, 8: 1}, {8: 4}, {7: 2}], found) == [[(7, WHY.text)], [(8, WHY.text)], []]


def test_what_code_asks_is_asked_of_each_changelist_once():
    ask = "What made you change this?"
    assert _asked([{7: 3, 8: 1}, {8: 4}], [ClReasons(cl=7), ClReasons(cl=8)]) == [[(7, ask)], [(8, ask)]]
    assert _asked([{7: 3, 8: 1}], [ClReasons(cl=7, plain=True), ClReasons(cl=8)]) == [[(8, ask)]]


def test_in_a_shared_batch_each_silent_changelist_is_asked():
    ask = "What made you change this?"
    assert _asked([{7: 3, 8: 1}], [ClReasons(cl=7, questions=[WHY]), ClReasons(cl=8)]) == [[(7, WHY.text), (8, ask)]]
    assert _asked([{7: 3, 8: 1}], [ClReasons(cl=7, questions=[WHY]), ClReasons(cl=8, plain=True)]) == [[(7, WHY.text)]]


def test_a_cleanup_asks_only_when_nobody_else_would():
    found = [ClReasons(cl=7, questions=[WHY])]
    assert _asked([{7: 9}, {7: 2}, {7: 3}], found, ["cleanup", "fix", "changed"]) == [[], [], [(7, WHY.text)]]
    assert _asked([{7: 2}, {7: 9}], found, ["cleanup", "cleanup"]) == [[], [(7, WHY.text)]]


def _worded(ask, *told, kinds=()):
    """The batch that is asked `ask`, on a changelist with 9 lines in the first and fewer in each after it. `told`: what each
    batch's issue says."""
    batches = [Batch(id=f"B{n}", title="t", parts=[f"P{n}"], cls=[BatchCl(cl=7)]) for n, _ in enumerate(told, 1)]
    runs = [Run(path="a.c", side="after", first=1, last=10 - n, cl=7, part=f"P{n}", rows=["x"] * (10 - n))
            for n, _ in enumerate(told, 1)]
    chapters = [Chapter(batch=b.id, issue=Topic(title="t", what=text, hit=""),
                        points=[Point(key="", kind="reason", title="Missing: what triggered it", what="", ask=ask, cl=7)])
                for b, text in zip(batches, told, strict=True)]
    for ch, kind in zip(chapters, kinds, strict=False):
        ch.kind = kind
    ask_once(batches, chapters, runs)
    [n] = [n for n, ch in enumerate(chapters, 1) if ch.points]
    return n


def test_a_question_is_asked_in_the_batch_that_tells_of_what_it_asks():
    ask = "Which log lines showed that the parser dropped `next_token`?"
    assert _worded(ask, "The driver lost bytes.", "The parser lost what `next_token` gave.") == 2
    assert _worded(ask, "The driver lost bytes.", "The parser was slow.") == 1             # one word more may be chance
    assert _worded(ask, "The parser read `next_token` late.", "The parser lost what `next_token` gave.") == 1  # both do
    assert _worded("What made you change this?", "The driver lost bytes.", "You made a change to this.") == 1
    assert _worded(ask, "The driver lost bytes.", "The parser lost what `next_token` gave.", kinds=["fix", "cleanup"]) == 1


@pytest.mark.parametrize(("title", "what", "told"), [
    ("Missing: what triggered it", "Not said: what triggered it, or who noticed.",
     "The description doesn't say what triggered it."),
    ("Missing: who noticed", "Not said: what triggered it, or who noticed.", "The description doesn't say who noticed."),
    ("Missing: what triggered it", "Not said: who noticed.", "The description doesn't answer this."),
    ("CL 7, missing: what triggered it", "CL 7, not said: what triggered the rest of it, or who noticed.",
     "The description says what triggered a part of it, and not the rest."),
    ("Missing: who noticed", "Not said: who noticed the rest of it.",
     "The description says who noticed a part of it, and not the rest."),
    ("Missing: what triggered it", "No reason given.", "No reason given."),
    ("Missing: who noticed", "No reason given.", "The description doesn't say who noticed."),
    ("Missing: how it came about", "CL 7: no reason given.", "The description doesn't answer this."),
    ("Missing: what triggered it", "CL 7's description may give a reason, but it couldn't be confirmed.",
     "CL 7's description may give a reason, but it couldn't be confirmed."),
])
def test_a_point_names_the_same_missing_thing_in_its_title_and_under_it(title, what, told):
    assert unsaid(Point(key="", kind="reason", title=title, what=what, cl=7)) == told


def test_a_batch_that_explains_itself_leaves_the_question_to_the_next():
    batches = [Batch(id=f"B{n}", title="t", parts=[f"P{n}"], cls=[BatchCl(cl=7)]) for n in (1, 2, 3)]
    runs = [Run(path="a.c", side="after", first=1, last=k, cl=7, part=f"P{n}", rows=["x"] * k) for n, k in ((1, 9), (2, 2), (3, 4))]
    rows = [Gap("No reason given.", [], [], 7, plain=n == 1) for n in (1, 2, 3)]
    chapters = [plain_chapter(ChapterFacts(batch=b, gaps=[g])) for b, g in zip(batches, rows, strict=True)]
    ask_once(batches, chapters, runs)
    assert [len(ch.points) for ch in chapters] == [0, 0, 1]


def test_only_the_asking_is_once():
    """A contradicted message and the model's points stay, and a batch still says that no reason is given."""
    b = [Batch(id=f"B{n}", title="t", parts=[f"P{n}"], cls=[BatchCl(cl=7)]) for n in (1, 2)]
    said = [Point(key="", kind="check", title="x", what="y"),
            Point(key="", kind="reason", title="x", what="y", ask="Is “it” still right?", cites=["C1"], cl=7)]
    asks = Point(key="", kind="reason", title="Missing: what triggered it", what="No reason given.", ask="Why now?", cl=7)
    chapters = [Chapter(batch=f"B{n}", points=[*(p.model_copy() for p in said), asks.model_copy()]) for n in (1, 2)]
    ask_once(b, chapters, [Run(path="a.c", side="after", first=1, last=2, cl=7, part="P2", rows=["x"] * 2)])
    assert [[p.ask for p in ch.points] for ch in chapters] == [["", said[1].ask], ["", said[1].ask, "Why now?"]]
    assert [gaps(x, [ClReasons(cl=7, questions=[WHY])])[0].text for x in b] == ["No reason given."] * 2


# ------------------------------------------------------------------ the change doesn't touch these lines
UNTOUCHED = "This change doesn't touch these lines."


def _known(u, touched=None, **point):
    u = type(u)(**{**vars(u), "f": u.f.model_copy(update={"touched": u.f.touched if touched is None else touched})})
    return _check(u, _with(u, points=[_point(u, **point)]))[0].points[0].known


def test_a_point_on_lines_that_nobody_changed_says_so(uart):  # noqa: F811
    place = uart.f.place(uart.at["main"])
    only = {"cites": [place.id], "checks": [], "places": [place.id]}
    assert uart.f.touched["driver/uart.c"] and place.at.path not in uart.f.touched
    assert _known(uart, **only) == [UNTOUCHED]
    line = place.at.line
    assert _known(uart, touched={place.at.path: [(line, line)]}, **only) == []             # another batch changes it
    assert _known(uart, touched={place.at.path: [(line + 1, line + 9)]}, **only) == [UNTOUCHED]
    for cites in ([uart.counted], ["C1"], ["C2"], [place.id, "C2"]):
        assert _known(uart, cites=cites, checks=[], places=[]) == []


CHECKED = Check(key="caller|b.c|b|send", kind="caller", path="b.c", line=11, text="`b` calls `send`")


def _of_check(k, touched, places=()):
    f = ChapterFacts(batch=Batch(id="B1", title="t", parts=["P1"]), offered=[k], places=list(places), touched=touched)
    return known_of(Point(key="", kind="check", title="x", what="y", checks=[k.key]), f)


def test_a_call_that_a_check_is_about_counts_as_a_line():
    assert _of_check(CHECKED, {}) == [UNTOUCHED] and _of_check(CHECKED, {"b.c": [(11, 11)]}) == []


@pytest.mark.parametrize("other", [{"kind": "hazard", "finding": "f1"}, {"kind": "confirm", "finding": "f1"}, {"line": None},
                                   {"kind": "reader"}, {"kind": "unanalysed"}])
def test_nothing_is_said_of_a_check_whose_line_may_be_an_old_one(other):
    assert _of_check(CHECKED.model_copy(update=other), {}) == []


def test_a_reader_s_line_is_known_to_be_new_where_a_place_has_it(uart):  # noqa: F811
    place = uart.f.place(uart.at["main"])
    k = CHECKED.model_copy(update={"kind": "reader", "path": place.at.path, "line": place.at.line})
    assert _of_check(k, {}, [place]) == [UNTOUCHED] and _of_check(k.model_copy(update={"line": 1}), {}, [place]) == []


def test_a_deleted_function_s_unchecked_callers_are_not_on_an_untouched_line(tmp_path):
    """`gone` started at line 13 of the old code. A check on callers that were only counted stands there."""
    gone = "int gone(int n)\n{\n    return n;\n}\n"
    was = "".join(f"/* {k} */\n" for k in range(12)) + gone + "\nint kept(int n)\n{\n    return n + 1;\n}\n"
    s = _change(tmp_path, {"s.c": was}, {"s.c": "/* a */\n/* b */\n/* c */\n" + was.replace(gone, "")})
    s.x.im.capped["gone"] = 50
    [k] = [k for k in build_checks(s.ss, [], [], s.x)[0] if k.kind == "unanalysed"]
    assert (k.path, k.line, k.text) == ("s.c", 13, "50 callers of `gone` found by name were not checked")
    batch = Batch(id="B1", title="t", parts=[p.id for p in s.parts])
    facts = gather(s.x, Sources(s.x, _on_disk), batch, s.runs, [], [], ([k], []), set(), {})
    assert not any(a <= 13 <= b for a, b in facts.touched["s.c"])
    assert known_of(Point(key="", kind="check", title="x", what="y", checks=[k.key]), facts) == []


def test_a_deleted_line_is_not_called_untouched(tmp_path):
    """`p->busy = 0;` was line 11 of the old code. In the new code, where 3 lines came in at the top, line 11 is another's."""
    was = ("struct port {\n    int busy;\n    int n;\n};\n\nvoid done(struct port *p, int n)\n{\n    if (n < 0)\n        n = 0;\n"
           "    p->n = n;\n    p->busy = 0;\n}\n")
    now = "/* one */\n/* two */\n/* three */\n" + was.replace("    p->busy = 0;\n", "")
    s = _change(tmp_path, {"s.c": was}, {"s.c": now})
    [f] = [f for f in s.c.findings if "no longer writes" in f.title]
    f.verdict = "hazard"
    [k] = [k for k in build_checks(s.ss, [], [], s.x)[0] if k.finding == f.id]
    batch = Batch(id="B1", title="t", parts=[p.id for p in s.parts])
    facts = gather(s.x, Sources(s.x, _on_disk), batch, s.runs, [], [], ([k], []), set(), {})
    assert (k.path, k.line) == ("s.c", 11) and not any(a <= 11 <= b for a, b in facts.touched["s.c"])
    assert known_of(Point(key="", kind="check", title="x", what="y", checks=[k.key]), facts) == []


def test_code_behind_the_change_that_another_batch_cut_into_is_touched(uart):  # noqa: F811
    helper = Snippet(id="H1", path="driver/help.c", side="after", first=3, rows=["int spare(void)", "{", "    return 7;", "}"],
                     cls=[None] * 4, label="spare")
    f = uart.f.model_copy(update={"behind": [helper]})
    p = Point(key="", kind="check", title="x", what="y", cites=["H1"])
    assert known_of(p, f) == [UNTOUCHED]
    assert known_of(p, f.model_copy(update={"touched": {"driver/help.c": [(5, 5)]}})) == []
    assert known_of(p.model_copy(update={"cites": ["D1"]}), f) == known_of(p.model_copy(update={"cites": []}), f) == []


def test_an_old_kept_read_has_no_known_facts():
    old = Chapter.model_validate({"batch": "B1", "points": [{"key": "k", "kind": "check", "title": "t", "what": "w"}]})
    assert old.points[0].known == [] and old.taken_out == []
