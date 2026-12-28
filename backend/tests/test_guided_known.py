"""What code, not a model, sees to in the creator's points: a reason is asked for once a review, and two facts stand with a point
(spec 2026-12-27-issue-then-solution §5)."""
import pytest
from guided_workspace import CALLER, LONG, USER, _on_disk
from test_guided_chapters import _check, _point, _with, split, uart  # noqa: F401
from test_guided_parts import _change

from codetortoise.gates import Sources
from codetortoise.guided.facts import ChapterFacts, gather, known_of
from codetortoise.guided.gaps import Gap, ask_once, gaps
from codetortoise.guided.model import Ask, Batch, BatchCl, Chapter, ClReasons, Point, Snippet
from codetortoise.guided.parts import Run
from codetortoise.guided.places import complete
from codetortoise.index.symbols import iter_source_files
from codetortoise.llm.chapters import plain_chapter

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


def test_a_cleanup_asks_only_when_nobody_else_would():
    found = [ClReasons(cl=7, questions=[WHY])]
    assert _asked([{7: 9}, {7: 2}, {7: 3}], found, ["cleanup", "fix", "changed"]) == [[], [], [(7, WHY.text)]]
    assert _asked([{7: 2}, {7: 9}], found, ["cleanup", "cleanup"]) == [[], [(7, WHY.text)]]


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


# ------------------------------------------------------------------ nothing calls it
def _uncalled(tmp_path, base, change):
    """What the facts of a batch that holds the whole change say nothing calls."""
    s = _change(tmp_path, base, change)
    x, src, files = s.x, Sources(s.x, _on_disk), iter_source_files(tmp_path / "ws")
    nodes = [n for n in x.changed if x.im.nodes[n].kind == "function"]
    known = {n for n in nodes if complete(x, n, src, files)}
    batch = Batch(id="B1", title="t", parts=["P1"], files=[])
    return gather(x, src, batch, [], [], [], ([], []), known, {}, files=files).uncalled


OWN = "int send(int n)\n{\n    return %s;\n}\n"


@pytest.mark.parametrize("more, found", [
    ({}, {"send": False}), ({"b.c": "int send(int n);\nvoid b(void)\n{\n    send(1);\n}\n"}, {}),
    ({"tests/b.c": "int send(int n);\nvoid b(void)\n{\n    send(1);\n}\n"}, {"send": True}),        # true: tests call it
    ({"b.c": "int send(int n);\nint (*op)(int) = send;\n"}, {}),                                  # its address is taken
    ({"send.h": "int send(int n);\n"}, {}),                                                       # public
    ({"other.h": "/* what `sender` is for */\nint sender;\n"}, {"send": False})])
def test_what_nothing_calls_is_known_when_every_caller_is(tmp_path, more, found):
    assert _uncalled(tmp_path, {"s.c": OWN % "0", **more}, {"s.c": OWN % "n"}) == found


@pytest.mark.parametrize("head", ["int main(int n)", "int tick_isr(int n)", "__attribute__((constructor)) int send(int n)",
                                  "[[gnu::used]] int send(int n)", "__attribute__((used))\nint send(int n)"])
def test_an_entry_point_is_not_called_by_nothing(tmp_path, head):
    body = head + "\n{\n    return %s;\n}\n"
    assert _uncalled(tmp_path, {"s.c": body % "0"}, {"s.c": body % "n"}) == {}


def test_a_static_function_and_one_that_only_calls_itself(tmp_path):
    text = "static int send(int n)\n{\n    return n > %s ? send(n - 1) : 0;\n}\n"
    assert _uncalled(tmp_path, {"s.c": text % "0", "x.h": "int send;\n"}, {"s.c": text % "1"}) == {"send": False}


def test_nothing_is_said_when_the_callers_are_not_all_known(tmp_path):
    assert _uncalled(tmp_path, {**CALLER, "c.c": USER + "#define S(n) send(n)\n"}, LONG) == {}


NOTHING = "Nothing in the code read calls `uart_send`."
UNTOUCHED = "This change doesn't touch these lines."


def _known(u, uncalled=None, touched=None, **point):
    f = u.f.model_copy(update={"uncalled": uncalled or {}, "touched": u.f.touched if touched is None else touched})
    u = type(u)(**{**vars(u), "f": f})
    return _check(u, _with(u, points=[_point(u, **point)]))[0].points[0].known


def test_a_point_says_that_nothing_calls_its_function(uart):  # noqa: F811
    at = {"cites": ["C2"], "checks": [], "places": []}
    assert _known(uart, **at) == []
    assert _known(uart, {"uart_send": False}, **at) == [NOTHING]
    assert _known(uart, {"uart_send": True}, **at) == [NOTHING[:-1] + " outside tests."]
    assert _known(uart, {"uart_send": False}, cites=[uart.counted], checks=[]) == [NOTHING]      # `main` isn't changed
    assert _known(uart, {"other": False}, **at) == []


def test_a_point_on_a_called_function_too_says_nothing_of_callers(uart):  # noqa: F811
    two = uart.f.model_copy(deep=True)
    next(s for s in two.code if s.id == "C2").label = "uart_send, uart_open"
    u = type(uart)(**{**vars(uart), "f": two})
    assert _known(u, {"uart_send": False}, cites=["C2"], checks=[], places=[]) == []
    assert _known(u, {"uart_send": False, "uart_open": False}, cites=["C2"], checks=[], places=[]) == [
        NOTHING, "Nothing in the code read calls `uart_open`."]


# ------------------------------------------------------------------ the change doesn't touch these lines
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


def test_a_point_s_checks_count_as_its_lines(uart):  # noqa: F811
    place, k = uart.f.place(uart.at["main"]), next(c for c in uart.f.offered if c.kind == "confirm")
    only = {"cites": [place.id], "places": [], "checks": [uart.k["confirm"]]}
    assert k.line and (_known(uart, **only) == []) == any(a <= k.line <= b for a, b in uart.f.touched.get(k.path, ()))
    assert _known(uart, touched={k.path: [(k.line, k.line)]}, **only) == []
    assert _known(uart, touched={}, **only) == [UNTOUCHED]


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
