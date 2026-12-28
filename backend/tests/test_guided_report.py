"""The report of a guided read: one file to read and to judge (spec 2026-12-24-guided-read §5.1, §5.3)."""
import re
import time
from html.parser import HTMLParser

import pytest

from codetortoise.guided.build import summary
from codetortoise.guided.causes import Cause
from codetortoise.guided.gaps import Gap, gaps
from codetortoise.guided.model import (
    Also,
    Ask,
    Batch,
    BatchCl,
    Chapter,
    ClReasons,
    Connection,
    Dispute,
    GuidedRead,
    More,
    Passes,
    Point,
    Reason,
    Said,
    Snippet,
    System,
    Topic,
)
from codetortoise.guided.parts import Run
from codetortoise.guided.places import Place
from codetortoise.guided.report import _also, render
from codetortoise.guided.shapes import AlsoRows, CheckRow, CodeRow
from codetortoise.guided.source import Expr
from codetortoise.guided.view import _kept, view

EVIL = '<script>alert("x")</script><img src=x onerror=alert(1)>'
VOID = {"meta", "input", "br", "link", "img", "hr"}


# ------------------------------------------------------------------ the page as a tree
class El:
    def __init__(self, tag, attrs):
        self.tag, self.at, self.kids = tag, dict(attrs), []

    def all(self, tag=None, cls=None):
        for k in self.kids:
            if isinstance(k, El):
                if tag in (None, k.tag) and (cls is None or cls in (k.at.get("class") or "").split()):
                    yield k
                yield from k.all(tag, cls)

    def one(self, tag=None, cls=None):
        return next(self.all(tag, cls))

    @property
    def text(self):
        return "".join(k if isinstance(k, str) else k.text for k in self.kids)


class _Tree(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.root = El("root", [])
        self.open = [self.root]
        self.feed(page)
        self.close()
        assert self.open == [self.root], "a tag is left open"

    def handle_starttag(self, tag, attrs):
        el = El(tag, attrs)
        self.open[-1].kids.append(el)
        if tag not in VOID:
            self.open.append(el)

    def handle_endtag(self, tag):
        assert self.open.pop().tag == tag

    def handle_data(self, data):
        self.open[-1].kids.append(data)


def _tree(page):
    return _Tree(page).root


def _flat(text):
    return " ".join(text.split())


def _chapter(page, n=1):
    return next(s for s in _tree(page).all("section") if s.at.get("id") == f"batch-{n}")


def _outside_the_last(page):
    """What is read of the page, but for its last section, on how it was made."""
    root = _tree(page)
    last = next(d for d in root.all("details") if d.at.get("id") == "made")
    body = root.one("body")
    code = [c for c in body.all("div", "code")] + [c for c in body.all("script")]
    hidden = {id(last), *map(id, code)}

    def text(el):
        return "".join(k if isinstance(k, str) else "" if id(k) in hidden else text(k) for k in el.kids)
    return text(body)


# ------------------------------------------------------------------ reads
def _expr(path, line, col, text, end_line=None, end_col=None):
    units = len(text.split("\n")[-1].encode("utf-16-le")) // 2
    return Expr(path=path, line=line, col=col, end_line=end_line or line,
                end_col=end_col if end_col is not None else col + units, text=text)


def _cause(i, line, col, text, path="a.c", kind="returns", **kw):
    return Cause(id=i, node="N1", kind=kind, at=_expr(path, line, col, text), **kw)


def _place(i, line, col, text, path="b.c", label="user", **kw):
    kw = {"handling": "ignored", "changed": False, "shape": "s", **kw}
    return Place(id=i, node="N9", label=label, about="N1", kind="call", at=_expr(path, line, col, text), **kw)


def _snip(i, path, first, rows, changed=(), others=(), side="after", label=""):
    return Snippet(id=i, path=path, side=side, first=first, rows=rows, cls=[None] * len(rows), changed=list(changed),
                   others=list(others), label=label)


SEND = ["int send(int n)", "{", "    if (n > 64) {", "        errors += 1;", "        return -2;", "    }", "    return 0;", "}"]


def _topic(what, hit="", title="A title", cites=()):
    return Topic(title=title, what=what, hit=hit, cites=list(cites))


def _asks(text, checks=(), cites=(), kind="check"):
    """A point that asks this."""
    return Point(key="point-1", kind=kind, title="A point", what="It fails.", hit="", ask=text, cites=list(cites),
                 checks=list(checks),
                 places=[])


def _read(**kw):
    """Two batches: the first with two effects, three connected places and more; the second, others' part of CL 7."""
    first = Chapter(
        batch="B1", issue=_topic("`send` always returned 0.", title="Every write passed", cites=["C1"]),
        solution=_topic("Over 64 it sends nothing.", "The caller gets `-2`.", "Long writes are refused", ["E1"]),
        connections=[Connection(cause="E2", place="L1", verdict="copes", text="It drops the line."),
                     Connection(cause="E2", place="L2", verdict="ignores", text="It sends one byte."),
                     Connection(cause="E1", place="L3", verdict="side_effect", text="The program exits with an error.")],
        more=[More(places=["L4"], differs=True), More(places=["L5", "L6"], differs=False)],
        also=[Also(check="k1", kind="caller", text="`far` still passes an int.", path="far.c", line=3),
              Also(check="k2", kind="confirm", text="The counter may wrap.", path="a.c", line=None, label="Not judged")],
        points=[_asks("Should one long line fail the program?", ["k9"])],
        unknown=[Said(text="Why the limit is 64.", cites=["E1"]),
                 Said(text="Nothing ties these changes to the rest.", checks=["k8"])],
        to_check=[Said(text="Check who reads the count.", cites=["E1"])],
        untested=[Also(check="k7", kind="untested", text="`send`", path="a.c", line=1)],
        rewritten=["CL 8 replaces `x = 1;` (CL 7) with `x = 2;`"], left_out=["12 more callers of `send`", "1 more excerpt"],
        causes=[_cause("E1", 4, 8, "errors += 1", kind="writes", when="n > 64"), _cause("E2", 5, 8, "return -2;", when="n > 64")],
        places=[_place("L1", 13, 8, "send(n)", label="writer"), _place("L2", 22, 4, "send(1)", label="flush"),
                _place("L3", 31, 11, "errors", label="main"), _place("L4", 40, 4, "x = send(4)", handling="stored"),
                _place("L5", 50, 4, "send(5)"), _place("L6", 60, 4, "send(6)", label="last")],
        snippets=[_snip("C1", "a.c", 1, SEND, [3, 4, 5, 6], label="send"),
                  _snip("L1", "b.c", 12, ["{", "    if (send(n) != 0) {", "        dropped++;"], others=[14]),
                  _snip("L2", "b.c", 21, ["{", "    send(1);", "}"]), _snip("L3", "b.c", 30, ["{", "    return errors;", "}"]),
                  _snip("L4", "b.c", 40, ["    x = send(4);"]), _snip("L5", "b.c", 50, ["    send(5);"]),
                  _snip("L6", "b.c", 60, ["    send(6);"])],
        dropped=["connection 4: it cites L9, which isn't listed"])
    kw = {"version": 1, "model": "big", "headline": "Long writes now fail",
          "systems": [System(name="app", does="Logs a line.", batches=[]),
                      System(name="driver", does="Sends bytes.", batches=["B1"]),
                      System(name="hal", does="Sets registers.", batches=["B1", "B2"])],
          "passes": [Passes(src="app", dst="driver", text="writes a line"), Passes(src="hal", dst="app", text="reports back")],
          "batches": [Batch(id="B1", title="Long writes are refused", parts=["P1"], files=["a.c"], reach=3,
                            cls=[BatchCl(cl=7, part=True, author_text="uart: refuse"), BatchCl(cl=8, author_text="uart: two")]),
                      Batch(id="B2", title="Other changes", parts=["P2", "X1"], files=["b.c", "logo.png"], other=True,
                            cls=[BatchCl(cl=7, part=True, author_text="uart: refuse")])],
          "chapters": [first, Chapter(batch="B2", source="none")],
          "runs": [Run(path="a.c", side="before", first=3, last=3, cl=7, part="P1", rows=["    old_first();"]),
                   Run(path="a.c", side="after", first=3, last=6, cl=8, part="P1", rows=SEND[2:6]),
                   Run(path="b.c", side="after", first=14, last=14, cl=7, part="P2", rows=["        dropped++;"])],
          "notes": ["chapter B2: big: no answer; it has no explanation"], "calls": 6, "tokens": (12345, 678), **kw}
    return GuidedRead(**kw)


def _with(cause, place, *snippets):
    """A read whose one connection joins a cause and a place."""
    ch = Chapter(batch="B1", solution=_topic("x"), causes=[cause], places=[place], snippets=list(snippets),
                 connections=[Connection(cause=cause.id, place=place.id, verdict="copes", text="Fine.")])
    return _read(chapters=[ch], batches=[Batch(id="B1", title="One", parts=["P1"], files=["a.c"])], systems=[], passes=[], runs=[])


def _marked(el):
    return [m.text for m in el.all("mark")]


# ------------------------------------------------------------------ the opening
def test_the_opening_says_what_each_batch_is():
    page = render(_read(), "Review 4: uart")
    root = _tree(page)
    assert root.one("title").text == "Review 4: uart" and root.one("h1").text == "Long writes now fail"
    said = _flat(root.one("body").text)
    assert "Two changelists, in two batches" in said
    rows = [_flat(r.text) for r in root.one("ol", "batches").all("li")]
    assert len(rows) == 2 and all(t in rows[0] for t in ("Long writes are refused", "CL 7", "uart: refuse", "a.c", "3 functions"))
    assert "also in batch 2" in rows[0] and "CL 8 (" not in rows[0] and "also in batch 1" in rows[1]
    assert [a.at["href"] for a in root.one("ol", "batches").all("a")] == ["#batch-1", "#batch-2"]


def test_a_changelist_in_many_batches_names_only_their_number():
    batches = [Batch(id=f"B{i}", title="One", parts=[f"P{i}"], cls=[BatchCl(cl=7, part=True)]) for i in range(1, 7)]
    rows = list(_tree(render(_read(batches=batches), "t")).one("ol", "batches").all("li"))
    assert all("CL 7 (also in 5 other batches)" in r.text for r in rows)


def test_the_picture_shows_every_system_and_pass_once():
    page = render(_read(), "t")
    pic = _tree(page).one(cls="picture")
    said = _flat(pic.text)
    for t in ("app", "Logs a line.", "driver", "Sends bytes.", "hal", "writes a line", "reports back"):
        assert said.count(t) >= 1
    assert said.count("writes a line") == said.count("reports back") == 1
    assert [a.at["href"] for a in pic.all("a")] == ["#batch-1", "#batch-1", "#batch-2"]
    assert not list(_tree(render(_read(systems=[], passes=[]), "t")).all(cls="systems"))


def test_a_reach_past_counting_is_told_as_such():
    b = Batch(id="B1", title="One", parts=["P1"], files=["a.c"], reach=200)
    assert "200 or more functions" in _flat(_tree(render(_read(batches=[b]), "t")).one("ol", "batches").text)


# ------------------------------------------------------------------ a chapter
def test_a_chapter_holds_all_of_its_read():
    ch = _chapter(render(_read(), "t"))
    said = _flat(ch.text)
    for t in ("send always returned 0.", "Over 64 it sends nothing", "Copes. It drops the line.", "Ignores it. It sends one byte.",
              "Side effect. The program exits with an error.", "far still passes an int.", "far.c, line 3",
              "The counter may wrap.", "Not judged", "Should one long line fail the program?", "Why the limit is 64.",
              "Nothing ties these changes to the rest.", "Check who reads the count.",
              "No test calls send directly.",
              "CL 8 replaces x = 1; (CL 7) with x = 2;", "12 more callers of send", "1 more excerpt"):
        assert t in said, t
    assert [h.text for h in ch.all("h3")] == ["Connected code", "Also affected", "To settle", "Worth checking", "Not known",
                                              "All changes in this batch", "Your judgement"]
    order = ["always returned 0", "Over 64", "Copes.", "1 more, used", "Also affected", "To settle", "Worth checking",
             "Not known", "All changes", "Your judgement"]
    assert [said.index(t) for t in order] == sorted(said.index(t) for t in order)


# ------------------------------------------------------------------ why the change exists
def _why(kind, text, quote="its exact words", source="description", cl=7):
    return Reason(cl=cl, kind=kind, text=text, quote=quote, source=source, parts=["P1"])


HANG = _why("trigger", "A customer reported a hang.")
FOUND = _why("noticed", "A customer noticed it.", "a customer noticed the hang")
LOST_IT = _why("problem", "The end of the line was lost.", "lines vanished", "code", 8)
ASK_7, ASK_8 = Ask(text="What made you refuse them now?", about="trigger"), Ask(text="Who asked for `two`?", about="noticed")


def _explained(why, found):
    read = _read(reasons=found)
    read.chapters[0].why = why
    return read


def test_a_chapter_opens_with_why_its_change_exists():
    read = _explained([HANG, FOUND, LOST_IT], [ClReasons(cl=7, reasons=[HANG, FOUND]), ClReasons(cl=8, questions=[ASK_8])])
    ch = _chapter(render(read, "t"))
    said = _flat(ch.text)
    order = ["the author wrote", "Why this change exists", "What triggered it", "A customer reported a hang.", "“its exact words”",
             "CL 7's description", "Who noticed", "“a customer noticed the hang”", "Inferred from the code",
             "What went wrong before", "The end of the line was lost.", "“lines vanished”", "The issue:", "The solution:"]
    order.insert(order.index("Inferred from the code"), "CL 8: no reason given.The creator would be asked: Who asked for two?")
    at = [said.index(t) for t in order]
    assert at == sorted(at) and "No reason given." not in said and "CL 7: " not in said and said.count("would be asked") == 1
    assert _flat(next(ch.all("h3")).text) == "Why this change exists"
    only = _flat(_chapter(render(_explained([HANG], read.reasons), "t")).text)
    assert not any(t in only for t in ("Who noticed", "What went wrong before", "Inferred from the code"))


def test_a_change_nobody_explained_says_so_and_what_would_be_asked():
    found = [ClReasons(cl=7, questions=[ASK_7]), ClReasons(cl=8, reasons=[LOST_IT], questions=[ASK_8, ASK_7])]
    said = _flat(_chapter(render(_explained([LOST_IT], found), "t")).text)
    assert said.index("No reason given.") < said.index("Inferred from the code") < said.index("The issue:")
    assert "The creator would be asked: What made you refuse them now?" in said and said.count(ASK_7.text) == 1
    said = _flat(_chapter(render(_explained([FOUND], found), "t")).text)      # who noticed says nothing of what was wrong
    assert "Who noticed" in said and "No reason given." in said
    plain = [ClReasons(cl=7, plain=True), ClReasons(cl=8, plain=True)]
    said = _flat(_chapter(render(_explained([], plain), "t")).text)
    assert "No reason given." in said and "would be asked" not in said


def _left(*found, one=False):
    """The chapter's rows on what its descriptions leave open, with the reasons that are about its parts."""
    read = _explained([r for c in found for r in c.reasons if "P1" in r.parts], list(found))
    if one:
        read.batches[0].cls = read.batches[0].cls[:1]
    said = _flat(_chapter(render(read, "t")).text)
    lines = summary(read)
    lines = lines[:next(i for i, r in enumerate(lines) if r.startswith("B2 "))]
    rows = [r for r in lines if "ot said" in r or "reason given" in r or "reason only" in r]
    return said[:said.index("The issue:")], rows


def test_a_chapter_says_what_its_description_leaves_open():
    open_ = "Not said: what triggered it, or who noticed."
    bug, origin = _why("problem", "It lost lines."), _why("origin", "An old change left it out.")
    said, rows = _left(ClReasons(cl=7, reasons=[origin, bug], questions=[ASK_7]), one=True)
    assert said.index("How it came about") < said.index("What went wrong before") < said.index(open_)
    assert f"{open_}The creator would be asked: {ASK_7.text}" in said and rows == [f"    {open_}"]
    assert "Not said: who noticed." in _left(ClReasons(cl=7, reasons=[HANG]), one=True)[0]
    assert "Not said: what triggered it." in _left(ClReasons(cl=7, reasons=[bug, FOUND]), one=True)[0]
    said, rows = _left(ClReasons(cl=7, reasons=[bug], plain=True), one=True)
    assert "ot said" not in said and rows == []
    said, rows = _left(ClReasons(cl=7, reasons=[HANG, FOUND], questions=[ASK_7]), one=True)
    assert "ot said" not in said and ASK_7.text in said and rows == []        # what is still asked is always shown
    for c in ({"unsure": True}, {"told_by_owner": True}):
        said, rows = _left(ClReasons(cl=7, reasons=[bug], questions=[ASK_7], **c), one=True)
        assert "ot said" not in said and ASK_7.text in said and rows == []


def _rows(c, *more, parts=("P1", "P2")):
    b = Batch(id="B1", title="t", parts=list(parts), cls=[BatchCl(cl=7), *(BatchCl(cl=m) for m in more)])
    return [g.text for g in gaps(b, [c])]


def _about(r, *parts, **kw):
    return r.model_copy(update={"parts": list(parts), **kw})


def test_a_passage_that_says_who_leaves_no_question_of_who_noticed():
    who = {"names_who": True}
    assert _rows(ClReasons(cl=7, parts=["P1", "P2"], reasons=[_about(HANG, "P1", "P2", **who)])) == []
    assert _rows(ClReasons(cl=7, parts=["P1", "P2"], reasons=[
        _about(HANG, "P1", "P2"), _about(LOST_IT, "P1", cl=7, source="description", **who)])) == []
    told = ["Not said: who noticed."]                       # by a comment, or about another chapter's part
    assert _rows(ClReasons(cl=7, parts=["P1", "P2"], reasons=[_about(HANG, "P1", "P2"), _about(LOST_IT, "P1", **who)])) == told
    assert _rows(ClReasons(cl=7, parts=["P1", "P2", "P9"], reasons=[
        _about(HANG, "P1", "P2"), _about(FOUND, "P9", **who)])) == told


def test_a_trigger_for_a_part_leaves_the_rest_open():
    one = ClReasons(cl=7, parts=["P1", "P2"], reasons=[_about(HANG, "P1")])
    assert _rows(one) == ["Not said: what triggered the rest of it, or who noticed."]
    both = one.model_copy(update={"reasons": [_about(HANG, "P1"), _about(HANG, "P2", quote="another")]})
    assert _rows(both) == ["Not said: who noticed."]
    others = one.model_copy(update={"parts": ["P1", "P9"]})  # P2 is another changelist's, P9 another chapter's
    assert _rows(others) == ["Not said: who noticed."]


def test_only_what_is_true_of_every_changelist_is_said_of_all():
    elsewhere = _about(HANG, "P9")
    b = Batch(id="B1", title="t", parts=["P1"], cls=[BatchCl(cl=7), BatchCl(cl=8)])
    for odd in ({"reasons": [elsewhere]}, {"unsure": True}, {"told_by_owner": True}):
        c = ClReasons(cl=7, parts=["P1", "P9"], plain=True, **odd)
        assert [g.text for g in gaps(b, [c, ClReasons(cl=8)])] == ["CL 8: no reason given."]
        assert _rows(c) == []
    unsure = ClReasons(cl=7, parts=["P1", "P9"], reasons=[elsewhere], unsure=True)       # what was lost may be about P1
    assert _rows(unsure) == ["The description may give a reason, but it couldn't be confirmed."]


def test_a_changelist_that_was_looked_at_keeps_its_row_beside_one_that_was_not():
    b = Batch(id="B1", title="t", parts=["P1"], cls=[BatchCl(cl=7), BatchCl(cl=8)])
    assert gaps(b, [ClReasons(cl=7, questions=[ASK_7])]) == [Gap("CL 7: no reason given.", [ASK_7], [7])]
    assert gaps(b, []) == []


def test_each_changelist_of_a_chapter_is_named_with_what_it_leaves_open():
    bug, elsewhere = _why("problem", "It lost lines."), HANG.model_copy(update={"cl": 8, "parts": ["P9"]})
    said, rows = _left(ClReasons(cl=7, reasons=[bug], questions=[ASK_7]),
                       ClReasons(cl=8, reasons=[elsewhere], questions=[ASK_8]))
    first = "CL 7, not said: what triggered it, or who noticed."
    second = "CL 8's description gives a reason only for other changes in it."
    assert said.index(first) < said.index(ASK_7.text) < said.index(second) < said.index("Who asked for two?")
    assert rows == [f"    {first}", f"    {second}"]
    assert "CL 8: no reason given." in _left(ClReasons(cl=7, reasons=[bug]), ClReasons(cl=8))[0]
    assert _left(ClReasons(cl=7, reasons=[bug]), ClReasons(cl=8, plain=True))[1] == [f"    {first}"]
    assert _left(ClReasons(cl=7, reasons=[bug]))[1] == [f"    {first}"]           # nobody looked at it
    assert _left(ClReasons(cl=7), ClReasons(cl=8))[1] == ["    No reason given."]


def test_a_reason_of_other_parts_only_is_told_as_that():
    found = [ClReasons(cl=7, reasons=[HANG.model_copy(update={"parts": ["P9"]})], questions=[ASK_7]), ClReasons(cl=8)]
    said = _flat(_chapter(render(_explained([], found), "t")).text)
    assert "CL 7's description gives a reason only for other changes in it." in said and "No reason given." not in said
    found = [ClReasons(cl=7, reasons=[FOUND, LOST_IT]), ClReasons(cl=8)]      # neither says why, in somebody's words
    assert "No reason given." in _flat(_chapter(render(_explained([], found), "t")).text)


@pytest.mark.parametrize("why, line", [
    ([HANG, LOST_IT], "Why: A customer reported a hang."), ([FOUND, _why("problem", "It lost lines.")], "Why: It lost lines."),
    ([_why("trigger", "", "a hang came up"), _why("problem", "It lost lines.")], "Why: It lost lines."),
    ([_why("trigger", "", "a hang came up"), _why("problem", "", "lost")], "Why: “a hang came up”"),
    ([LOST_IT], "Why, inferred from the code (CL 8): The end of the line was lost."),
    ([_why("problem", "It lost lines."), _why("trigger", "A comment.", source="code")], "Why: It lost lines."),
    ([_why("origin", "An old change left it out."), _why("problem", "It lost lines.")], "Why: It lost lines."),
    ([_why("origin", "An old change left it out.")], "Why: An old change left it out."),
    ([FOUND], ""), ([], "")])
def test_a_batch_in_the_list_says_why(why, line):
    read = _explained(why, [])
    read.runs = []                                         # of two changelists that change as much, the first goes first
    row, other = _tree(render(read, "t")).one("ol", "batches").all("li")
    assert line in _flat(row.text) and ("Why" in row.text) == bool(line) and "Why" not in other.text


def test_a_reason_that_the_owner_gives_is_not_missing():
    found = [ClReasons(cl=7, told_by_owner=True), ClReasons(cl=8, told_by_owner=True)]
    said = _flat(_chapter(render(_explained([], found), "t")).text)
    assert not any(t in said for t in ("Why this change exists", "No reason given", "couldn't be confirmed"))
    found[1] = ClReasons(cl=8, unsure=True)
    said = _flat(_chapter(render(_explained([], found), "t")).text)
    assert "couldn't be confirmed" in said and "No reason given" not in said


def test_words_that_the_code_contradicts_are_asked_of_the_author():
    read = _explained([HANG], [])
    h = _snip("H1", "far/z.c", 40, ["    b->tag = 0;"], label="reply, named by the author")
    ch = read.chapters[0]
    ch.disputes = [Dispute(quote=f"keeps `it` {EVIL}", text="`reply` sets it to 0.", cites=["H1"])]
    ch.behind = [h, _snip("H2", "far/y.c", 7, ["other();"])]
    page = render(read, "t")
    said = _flat(_chapter(page).text)
    at = [said.index(t) for t in ("Why this change exists", "The change's message says “keeps `it` <script>", "reply sets it to 0.",
                                  "Is the message still right?", "far/z.c, line 40", "b->tag = 0;", "The issue:")]
    assert at == sorted(at) and EVIL not in page and "other();" not in said
    ch.disputes = []
    assert "Is the message still right?" not in render(read, "t")


def test_a_look_that_missed_something_does_not_say_that_no_reason_is_given():
    found = [ClReasons(cl=7, unsure=True, questions=[ASK_7]), ClReasons(cl=8)]
    root = _tree(render(_explained([], found), "t"))
    said = _flat(_chapter(render(_explained([], found), "t")).text)
    assert "CL 7's description may give a reason, but it couldn't be confirmed." in said and "No reason given." not in said
    assert "CL 8: no reason given." in said
    assert "couldn't be confirmed." in _flat(root.one("section", "creator").text)
    found = [ClReasons(cl=7, reasons=[HANG], unsure=True)]
    assert "couldn't be confirmed" not in _flat(_chapter(render(_explained([HANG], found), "t")).text)


def test_a_passage_without_a_text_speaks_for_itself():
    ch = _chapter(render(_explained([_why("trigger", "")], [ClReasons(cl=7), ClReasons(cl=8)]), "t"))
    row = ch.one("ul", "reasons")
    assert "What triggered it“its exact words”" in _flat(row.text) and not list(row.all("p", "ai"))


def test_a_reason_nobody_looked_for_is_not_said_to_be_missing():
    said = _flat(_chapter(render(_explained([], []), "t")).text)
    assert "No reason given." not in said and "Why this change exists" not in said


def test_what_the_creator_would_be_asked_stands_after_the_opening():
    found = [ClReasons(cl=7, reasons=[HANG, FOUND]), ClReasons(cl=8, reasons=[LOST_IT], questions=[ASK_8]),
             ClReasons(cl=9, plain=True)]
    root = _tree(render(_explained([HANG], found), "t"))
    sec = root.one("section", "creator")
    said = _flat(sec.text)
    assert said.startswith("What the creator would be asked while the review is being builtThis screen isn't built yet.")
    rows = [_flat(li.text) for li in sec.all("li") if li.at.get("class") == "cl"]
    assert len(rows) == 3 and rows[0].startswith("CL 7") and rows[0].endswith("Nothing to ask.")
    assert "what triggered it, who noticed" in rows[0] and "Who asked for two?" in rows[1] and "Inferred from the code" in rows[1]
    assert "explains itself" in rows[2] and "Nothing to ask." in rows[2]
    page = _flat(root.one("main").text)
    assert page.index("How this code works") < page.index("This screen isn't built yet") < page.index("1. Long writes are refused")
    assert not list(_tree(render(_read(), "t")).all("section", "creator"))
    left = _flat(_tree(render(_explained([], found[:1]), "t")).one("section", "creator").text)
    assert "CL 8Not looked at." in left


def test_reasons_and_questions_are_shown_as_data():
    bad = _why("trigger", EVIL, EVIL)
    found = [ClReasons(cl=7, reasons=[bad], questions=[Ask(text=EVIL, about="noticed")]), ClReasons(cl=8)]
    read = _explained([bad, _why("problem", EVIL, EVIL, "code")], found)
    assert f"Why (CL 7): {EVIL}" in _tree(render(read, "t")).one("ol", "batches").text
    root = _tree(render(read, "t"))
    assert len(list(root.all("script"))) == 1 and not list(root.all("img")) and _chapter(render(read, "t")).text.count(EVIL) == 5


def test_a_judgement_lasts_until_the_reasons_change():
    was = _keys(_read())
    assert _keys(_explained([], [ClReasons(cl=7)])) == was      # those kept before there were reasons still count
    assert _keys(_explained([HANG], [ClReasons(cl=7)]))[0] != was[0]


@pytest.mark.parametrize("text, folds", [
    ("one\ntwo\nthree", False), ("one\ntwo\nthree\nfour", True), ("word " * 90, True), ("one\n\nthree\n\nfive", True)])
def test_a_long_description_folds_after_three_lines(text, folds):
    read = _read()
    read.batches[0].cls[0].author_text = text
    top = _chapter(render(read, "t"))
    found = list(top.all("details", "words"))
    assert len(found) == folds
    if folds:
        assert _flat(text) in _flat(found[0].text) and "four" not in _flat(top.one("p", "author").text)
        assert "three" in top.one("p", "author").text or "word" in text
    else:
        assert _flat(text) in _flat(top.one("p", "author").text)


def test_functions_without_a_test_take_one_line():
    read = _read()
    read.chapters[0].untested = [Also(check=f"k{i}", kind="untested", text=f"`fn_{i}`", path="a.c", line=i) for i in range(33)]
    ch = _chapter(render(read, "t"))
    said = _flat(ch.text)
    assert said.count("No test calls") == 1 and "No test calls these directly: fn_0, fn_1, fn_2 and 30 more." in said
    [fold] = [d for d in ch.all("details") if "The other 30" in d.text]
    assert all(f"fn_{i}" in fold.text for i in range(3, 33)) and "fn_2," not in fold.text


def test_a_long_comment_above_a_function_leaves_its_name_in_sight():
    rows = ["/*", *(f" * word {i}" for i in range(12)), " */", *SEND, *(f"    x{i};" for i in range(20))]
    lines = [CodeRow(old=None, new=i, text=r, mark="add" if r == SEND[4] else "") for i, r in enumerate(rows, 1)]
    kept = _kept(lines)
    assert 14 in kept and 1 not in kept and 13 not in kept


def test_an_unclear_place_says_unclear():
    read = _read()
    read.chapters[0].connections[0].verdict = "unclear"
    assert "Unclear. It drops the line." in _flat(_chapter(render(read, "t")).text)


def test_a_cause_and_the_places_it_reaches_have_one_number():
    ch = _chapter(render(_read(), "t"))
    left = ch.one(cls="from-code")
    assert _marked(left) == ["errors += 1", "return -2;"]
    assert [b.text for b in left.all("b", "k")] == ["2", "1"]          # numbered as the connections first name them
    cards = list(ch.all("article"))
    assert [_marked(c) for c in cards] == [["send(n)"], ["send(1)"], ["errors"]]
    assert [{b.text for b in c.all("b", "k")} for c in cards] == [{"1"}, {"1"}, {"2"}]
    assert "return -2;" in cards[0].one(cls="why").text and "n > 64" in cards[0].one(cls="why").text


def test_places_not_opened_are_folded_those_that_differ_first():
    ch = _chapter(render(_read(), "t"))
    folds = [d for d in ch.all("details", "more")]
    assert [_flat(d.one("summary").text) for d in folds] == ["1 more, used differently", "2 more like this"]
    assert "x = send(4)" in folds[0].text and "send(5)" in folds[1].text and "last" in folds[1].text
    assert not any("open" in d.at for d in _tree(render(_read(), "t")).all("details"))


def test_many_alike_checks_are_folded():
    read = _read()
    read.chapters[0].also = [Also(check=f"k{i}", kind="caller", text=f"caller number {i}", path="z.c", line=i) for i in range(30)]
    ch = _chapter(render(read, "t"))
    fold = next(d for d in ch.all("details") if "more places" in d.one("summary").text and "caller number" in d.text)
    assert "27 more places" in fold.one("summary").text and all(f"caller number {i}" in ch.text for i in range(30))


def test_a_removed_line_stands_where_it_was():
    left = _chapter(render(_read(), "t")).one(cls="from-code")
    rows = [r.text for r in left.all("div", "l")]
    assert [r.split()[-1] for r in rows[2:4]] == ["old_first();", "{"] and "old_first" in rows[2] and "−" in rows[2]


def test_a_changed_first_line_stands_under_its_old_one_and_nothing_above_is_shown():
    read = _read()
    read.runs = [Run(path="a.c", side="before", first=1, last=2, cl=7, part="P1", rows=["old_top;", "old_top2;"]),
                 Run(path="a.c", side="before", first=9, last=9, cl=7, part="P1", rows=["int send(short n)"]),
                 Run(path="a.c", side="after", first=7, last=7, cl=7, part="P1", rows=SEND[:1])]
    s = read.chapters[0].snippets[0]
    s.first, s.changed = 7, [7]                            # lines 3 to 8 of the old file stay, as 1 to 6
    for c in read.chapters[0].causes:                      # as far down as the function
        c.at.line, c.at.end_line = c.at.line + 6, c.at.end_line + 6
    left = _chapter(render(read, "t")).one(cls="from-code")
    rows = [r.text for r in left.all("div", "l")]
    assert "int send(short n)" in rows[0] and "int send(int n)" in rows[1] and "old_top" not in left.text


def test_a_long_function_folds_the_lines_far_from_the_change():
    rows = ["int f(void)", "{", *(f"    a{i}();" for i in range(60)), "    return -2;", "}"]
    page = render(_with(_cause("E1", 63, 4, "return -2;"), _place("L1", 5, 0, "f()"), _snip("C1", "a.c", 1, rows, [63]),
                        _snip("L1", "b.c", 5, ["f();"])), "t")
    left = _chapter(page).one(cls="from-code")
    gap = left.one("details", "gap")
    assert "a30();" in gap.text and "a59();" not in gap.text and "return -2;" not in gap.text
    assert all(f"a{i}();" in left.text for i in range(60)) and _marked(left) == ["return -2;"]


def test_a_batch_without_explanation_shows_its_changes():
    ch = _chapter(render(_read(), "t"), 2)
    said = _flat(ch.text)
    assert "This batch has no explanation" in said and "dropped++;" in said and "logo.png" in said
    assert "This batch has no explanation" not in _chapter(render(_read(), "t"), 1).text


def test_all_changes_name_their_changelists_and_where_the_files_other_ones_are():
    read = _read()
    read.runs.append(Run(path="a.c", side="after", first=20, last=20, cl=None, part="P2", rows=["late();"]))
    page = render(read, "t")
    one, two = (_chapter(page, n).one("details", "changes") for n in (1, 2))
    said = _flat(one.text)
    assert "old_first();" in said and "CL 7" in said and "CL 8" in said and "late();" not in said
    assert "+4" in one.one("summary").text and "−1" in one.one("summary").text
    assert [a.at["href"] for a in one.all("a")] == ["#batch-2"]
    assert "late();" in two.text and "changelist not known" in two.text


# ------------------------------------------------------------------ exact expressions
def test_utf16_columns_highlight_the_exact_expression():
    row = '    log("😀é𝒳"); use(send(n), "😀");'
    col = len('    log("😀é𝒳"); use('.encode("utf-16-le")) // 2
    page = render(_with(_cause("E1", 1, 4, "go()"), _place("L1", 9, col, "send(n)"), _snip("C1", "a.c", 1, ["    go();"], [1]),
                        _snip("L1", "b.c", 9, [row])), "t")
    assert _marked(_chapter(page).one("article")) == ["send(n)"] and "😀é𝒳" in page


def test_an_expression_over_several_lines_is_highlighted_line_by_line():
    at = Expr(path="b.c", line=9, col=8, end_line=11, end_col=10, text="send(a,\n        b,\n        c)")
    rows = ["    x = send(a,", "        b,", "        c);"]
    place = _place("L1", 9, 8, "x").model_copy(update={"at": at})
    code = _snip("C1", "a.c", 1, ["    go();"], [1])
    whole = _chapter(render(_with(_cause("E1", 1, 4, "go()"), place, code, _snip("L1", "b.c", 9, rows)), "t"))
    assert _marked(whole.one("article")) == ["send(a,", "b,", "c)"]
    cut = _chapter(render(_with(_cause("E1", 1, 4, "go()"), place, code, _snip("L1", "b.c", 9, rows[:2])), "t"))
    assert _marked(cut.one("article")) == ["send(a,", "b,"]


@pytest.mark.parametrize("at", [
    _expr("b.c", 9, 5, "send(n)"), _expr("b.c", 9, 400, "send(n)"), _expr("b.c", 900, 4, "send(n)"), _expr("b.c", 0, 0, ""),
    _expr("c.c", 9, 4, "send(n)"), _expr("b.c", 9, 4, "send(n)", end_line=12), _expr("b.c", 9, 4, "send(n)", end_col=0),
    _expr("b.c", 9, 19, "x")],
    ids=["shifted", "past the row", "outside", "nothing", "another file", "too many lines", "backwards", "half a character"])
def test_what_cannot_be_found_is_not_highlighted_but_told(at):
    place = _place("L1", 9, 4, "x").model_copy(update={"at": at})
    page = render(_with(_cause("E1", 1, 4, "go()"), place, _snip("C1", "a.c", 1, ["    go();"], [1]),
                        _snip("L1", "b.c", 9, ["    send(n); /* 😀x */"])), "t")
    card = _chapter(page).one("article")
    assert _marked(card) == [] and "Fine." in card.text and (at.text in card.one(cls="lost").text or not at.text)


def test_a_cause_whose_code_is_not_shown_is_told_in_words():
    page = render(_with(_cause("E1", 99, 4, "return -2;"), _place("L1", 9, 4, "send(n)"),
                        _snip("L1", "b.c", 9, ["    send(n);"])), "t")
    left = _chapter(page).one(cls="from-code")
    assert "return -2;" in left.text and "a.c, line 99" in left.text and _marked(_chapter(page).one("article")) == ["send(n)"]


def test_two_effects_on_one_expression_keep_both_numbers():
    ch = Chapter(batch="B1", solution=_topic("x"),
                 causes=[_cause("E1", 1, 0, "return n++;"), _cause("E2", 1, 7, "n++", kind="writes")],
                 places=[_place("L1", 9, 0, "f()"), _place("L2", 9, 0, "f()")],
                 snippets=[_snip("C1", "a.c", 1, ["return n++;"], [1]), _snip("L1", "b.c", 9, ["f();"]),
                           _snip("L2", "b.c", 9, ["f();"])],
                 connections=[Connection(cause=c, place=p, verdict="copes", text="y") for c, p in (("E1", "L1"), ("E2", "L2"))])
    left = _chapter(render(_read(chapters=[ch], batches=_read().batches[:1]), "t")).one(cls="from-code")
    assert "".join(_marked(left)) == "return n++;" and [b.text for b in left.all("b", "k")] == ["1", "2"]


def test_a_removed_function_is_shown_as_it_was():
    page = render(_with(_cause("E1", 1, 0, "int gone(void)", kind="removed"), _place("L1", 9, 4, "gone()"),
                        _snip("C1", "a.c", 1, ["int gone(void)", "{", "}"], [1, 2, 3], side="before", label="gone"),
                        _snip("L1", "b.c", 9, ["    gone();"])), "t")
    left = _chapter(page).one(cls="from-code")
    assert _marked(left) == ["int gone(void)"] and "before the change" in left.text and left.text.count("−") == 3


# ------------------------------------------------------------------ text is data
def _evil():
    read = _read(headline=EVIL, notes=[EVIL], model=EVIL)
    for s in read.systems:
        s.name = s.does = EVIL
    for p in read.passes:
        p.src = p.dst = p.text = EVIL
    for b in read.batches:
        b.title, b.files = EVIL, [EVIL]
        for c in b.cls:
            c.author_text = EVIL
    for ch in read.chapters:
        ch.rewritten = ch.left_out = ch.dropped = [f"`{EVIL}`"]
        ch.unknown = [Said(text=f"`{EVIL}` {EVIL}")]
        for q in ch.points:
            q.ask = f"`{EVIL}` {EVIL}"
            q.checks = [f"result|{EVIL}|{EVIL}|x"]
        for part in (*ch.connections, *ch.also):
            part.text = f"`{EVIL}` {EVIL}"
        for t in filter(None, (ch.issue, ch.solution)):
            t.title = t.what = t.hit = f"`{EVIL}` {EVIL}"
        for a in ch.also:
            a.path = a.label = EVIL
        for c in ch.causes:
            c.at.text = c.when = c.at.path = EVIL
        for p in ch.places:
            p.label = p.at.path = p.at.text = p.handling = EVIL
        for s in ch.snippets:
            s.path = s.label = EVIL
            s.rows = [EVIL] * len(s.rows)
    for r in read.runs:
        r.path, r.rows = EVIL, [EVIL] * len(r.rows)
    return read


def test_nothing_of_the_read_becomes_markup():
    page = render(_evil(), EVIL)
    root = _tree(page)
    assert not list(root.all("img")) and page.count("<script") == 1 and "alert(1)&gt;" in page
    allowed = {"class", "id", "href", "type", "name", "value", "lang", "charset", "content", "http-equiv", "data-key", "hidden",
               "aria-label", "aria-labelledby", "aria-live", "for", "rows", "readonly", "tabindex", "role"}
    assert {a for el in root.all() for a in el.at} <= allowed
    assert all(a.at["href"].startswith("#") for a in root.all("a"))


def test_hidden_characters_of_the_code_are_shown():
    read = _read()
    read.chapters[0].snippets[0].rows[6] = "    return 0; /*\u202e } \u2066 \x00 \ud800 */"
    page = render(read, "t")
    page.encode("utf-8")
    assert "\u202e" not in page and "\x00" not in page and "U+202E" in page and "U+D800" in page


def test_the_page_asks_nothing_of_a_network():
    page = render(_read(), "t")
    assert "http://" not in page and "https://" not in page and "url(" not in page and "@import" not in page
    policy = next(m.at["content"] for m in _tree(page).all("meta") if m.at.get("http-equiv") == "Content-Security-Policy")
    assert policy.startswith("default-src 'none'") and "script-src 'sha256-" in policy and "style-src 'sha256-" in policy
    assert not re.search(r'\sstyle="', page)


def test_the_page_speaks_in_plain_words():
    said = _outside_the_last(render(_read(), "t"))
    assert not re.search(r"\b(threads?|stor(y|ies)|pieces?|flows?|parts?)\b", said, re.I)
    assert not re.search(r"\b[BELKPCAX]\d+\b", said)
    assert not re.search(r"\bAI\b", said)


LOST = "Something was left out here because it couldn't be confirmed."


def test_a_passage_that_lost_something_says_so_where_it_stands():
    assert LOST not in render(_read(), "t")
    read = _read()
    ch = read.chapters[0]
    ch.lost, ch.connections[0].cut = ["solution"], True
    root = _tree(render(read, "t"))
    said = _flat(root.text)
    assert said.count(LOST) == 2
    chapter = _flat(_chapter(render(read, "t")).text)
    assert f"The caller gets -2.{LOST}" in chapter and f"Copes. It drops the line.{LOST}" in chapter
    assert not any(LOST in _flat(e.text) for e in root.all(cls="ai"))      # code says it, not a model
    ch.lost = ["issue", "solution"]
    ch.issue = None
    chapter = _flat(_chapter(render(read, "t")).text)
    assert chapter.index(f"The issue. {LOST}") < chapter.index("Over 64") and _keys(read)[0] != _keys(_read())[0]
    alone = _read(chapters=[Chapter(batch="B1", source="none", lost=["solution"])])
    assert f"The solution. {LOST}" in _flat(_chapter(render(alone, "t")).text)


def test_the_last_section_tells_what_was_dropped_and_what_it_cost():
    last = next(d for d in _tree(render(_read(), "t")).all("details") if d.at.get("id") == "made")
    said = _flat(last.text)
    assert "it cites L9, which isn't listed" in said and "chapter B2: big: no answer" in said
    assert "6 calls" in said and "12,345" in said and "678" in said


# ------------------------------------------------------------------ judging
def test_each_chapter_can_be_judged():
    page = render(_read(), "t")
    for n in (1, 2):
        box = _chapter(page, n).one(cls="judge")
        groups = {f.one("legend").text: [i.at["value"] for i in f.all("input")] for f in box.all("fieldset")}
        assert list(groups.values()) == [["Right", "Thin", "Wrong"], ["Yes", "No"], ["Yes", "Partly", "No"]]
        assert "Is it clear why this change was made?" in groups
        assert "Does it teach something the diff doesn't?" in groups
        names = {i.at["name"] for i in box.all("input")}
        assert len(names) == 3 and all(str(n) in name for name in names)
        note = box.one("textarea")
        assert any(la.at.get("for") == note.at["id"] for la in box.all("label"))


def _keys(read, title="t"):
    return [j.at["data-key"] for j in _tree(render(read, title)).all("div", "judge")]


def test_a_judgement_is_kept_for_as_long_as_its_chapter_says_the_same():
    was = _keys(_read())
    assert len(set(was)) == 2 and all(k not in was for k in _keys(_read(), "u"))
    assert _keys(_read(calls=0, tokens=(0, 0), notes=["new"], headline="Other")) == was
    read = _read()
    read.chapters[0].solution.what = "Another sentence."
    assert _keys(read)[0] != was[0] and _keys(read)[1] == was[1]
    read = _read()
    read.chapters[0].snippets[0].rows[1] = "{ // new"
    assert _keys(read)[0] != was[0]


def test_a_chapter_that_only_moved_keeps_its_judgement():
    """Another batch before it, new node ids, and lines added above its code."""
    was = _keys(_read())
    read = _read()
    ch = read.chapters[0]
    for e in (*ch.causes, *ch.places):
        e.node, e.at.line, e.at.end_line = "N77", e.at.line + 5, e.at.end_line + 5
    for p in ch.places:
        p.about = p.shape = "N77"
    for sn in ch.snippets:
        sn.first, sn.changed, sn.others = sn.first + 5, [n + 5 for n in sn.changed], [n + 5 for n in sn.others]
    ch.batch, read.batches[0].id = "B9", "B9"
    read.batches.reverse()
    assert _keys(read) == was[::-1]


def test_chapters_that_say_the_same_have_keys_of_their_own():
    b = [Batch(id=f"B{i}", title="Same", parts=[]) for i in range(3)]
    assert len(set(_keys(_read(batches=b, chapters=[])))) == 3


def test_headings_are_in_order_and_ids_are_unique():
    root = _tree(render(_read(), "t"))
    levels = [int(e.tag[1]) for e in root.all() if re.fullmatch(r"h\d", e.tag)]
    assert levels[0] == 1 and levels.count(1) == 1 and all(b <= a + 1 for a, b in zip(levels, levels[1:], strict=False))
    ids = [e.at["id"] for e in root.all() if "id" in e.at]
    assert len(ids) == len(set(ids)) and {a.at["href"][1:] for a in root.all("a")} <= set(ids)


def test_a_big_review_renders_quickly():
    read = _read()
    batches = [read.batches[0].model_copy(update={"id": f"B{i}", "parts": [f"P{i}"]}) for i in range(12)]
    chapters = [read.chapters[0].model_copy(update={"batch": b.id}) for b in batches]
    runs = [Run(path="a.c", side="after", first=i * 100 + 1, last=i * 100 + 50, cl=7, part=f"P{i % 12}",
                rows=[f"    line_{k}(a, b);" for k in range(50)]) for i in range(120)]
    start = time.monotonic()
    page = render(_read(batches=batches, chapters=chapters, runs=runs), "t")
    assert time.monotonic() - start < 3 and page.count("line_49(") == 120 and len(page) < 2_000_000


# ------------------------------------------------------------------ folded places and the change they meet
def _groups(el):
    return list(el.all("div", "group"))


def _nums(el):
    return [b.text for b in el.all("b", "k")]


def test_a_folded_place_says_which_change_it_meets_in_its_colour():
    read = _read()
    ch = read.chapters[0]
    ch.causes[0].field, ch.causes[1].node = "N3", "N1"
    ch.causes[0].node = "N2"
    ch.places[4].about, ch.places[4].at.text = "N3", "send(5)"
    fold = [d for d in _chapter(render(read, "t")).all("details", "more")][1]
    groups = _groups(fold)
    assert len(groups) == 2
    assert "from errors += 1 when n > 64" in _flat(groups[0].one(cls="why").text) and "send(5)" in groups[0].text
    assert "from return -2; when n > 64" in _flat(groups[1].one(cls="why").text) and "send(6)" in groups[1].text
    assert set(_nums(groups[0])) == {"2"} and set(_nums(groups[1])) == {"1"}
    assert groups[0].one("mark").at["class"] == "k2" and groups[1].one("mark").at["class"] == "k1"


def test_a_folded_place_that_meets_an_effect_without_a_number_has_a_neutral_colour():
    read = _read()
    ch = read.chapters[0]
    ch.causes.append(_cause("E3", 7, 4, "return 0;").model_copy(update={"node": "N5"}))
    ch.places[3].about = "N5"
    group = _groups(_chapter(render(read, "t")))[0]
    assert "from return 0;" in _flat(group.one(cls="why").text) and _nums(group) == [] and group.one("mark").at["class"] == "k0"


def test_a_folded_place_nothing_is_known_of_claims_nothing():
    read = _read()
    read.chapters[0].places[3].about = "N404"
    group = _groups(_chapter(render(read, "t")))[0]
    assert not list(group.all(cls="why")) and _nums(group) == [] and group.one("mark").at["class"] == "k0"


def test_a_value_that_comes_through_another_place_names_its_change():
    read = _read()
    ch = read.chapters[0]
    ch.causes[0].node, ch.causes[0].field = "N2", "N3"
    ch.places[2].about, ch.places[2].kind = "N3", "reads"
    ch.places[3].about, ch.places[3].via = "N9", "L3"
    assert "from errors += 1" in _flat(_groups(_chapter(render(read, "t")))[0].one(cls="why").text)


def test_a_write_does_not_come_through_a_returned_result():
    read = _read()
    ch = read.chapters[0]
    ch.places[3].about, ch.places[3].via = "N9", "L1"      # what `writer` returns
    said = _flat(_groups(_chapter(render(read, "t")))[0].one(cls="why").text)
    assert "return -2;" in said and "errors += 1" not in said


def test_an_effect_the_arguments_rule_out_is_not_said_to_arrive():
    read = _read()
    read.chapters[0].places[3].unreachable = ["E1", "E2"]
    group = _groups(_chapter(render(read, "t")))[0]
    said = _flat(group.one(cls="why").text)
    assert "its arguments rule out" in said and "from" not in said and group.one("mark").at["class"] == "k0"


def test_two_places_of_one_function_show_how_they_differ():
    read = _read()
    ch = read.chapters[0]
    for p, how in zip(ch.places[4:], ("compared with !=0", "ignored"), strict=True):
        p.label, p.handling = "same", how
    heads = [_flat(h.text) for h in [d for d in _chapter(render(read, "t")).all("details", "more")][1].all("header")]
    assert "line 50" in heads[0] and "result compared with !=0" in heads[0]
    assert "line 60" in heads[1] and "result not used" in heads[1]


def _unconnected_read(n):
    """A chapter with no open connection: `n` places meet its first effect, one its second."""
    places = [_place(f"L{i}", i, 0, f"send({i})", label=f"user{i}") for i in range(1, n + 1)]
    places.append(_place("L99", 99, 0, "errors", label="reader").model_copy(update={"about": "N3", "kind": "reads"}))
    ch = Chapter(batch="B1", solution=_topic("x"), places=places, more=[More(places=[p.id for p in places], differs=True)],
                 causes=[_cause("E1", 5, 8, "return -2;"), _cause("E2", 4, 8, "errors += 1").model_copy(
                     update={"node": "N2", "field": "N3", "kind": "writes"})],
                 snippets=[_snip("C1", "a.c", 1, SEND, [3, 4, 5, 6], label="send"),
                           *(_snip(p.id, "b.c", p.at.line, [p.at.text + ";"]) for p in places)])
    return _read(chapters=[ch], batches=_read().batches[:1])


def _unconnected(n):
    return _chapter(render(_unconnected_read(n), "t"))


def _open(el):
    """What is read without opening a fold."""
    return "".join(k if isinstance(k, str) else "" if k.tag == "details" else _open(k) for k in el.kids)


def test_without_an_open_connection_the_changed_code_and_its_first_places_are_open():
    ch = _unconnected(5)
    seen = _open(ch)
    assert seen.index("return -2;") < seen.index("user1") and "user3" in seen and "user4" not in seen and "reader" not in seen
    left = ch.one(cls="from-code")
    assert _marked(left) == ["return -2;"] and _nums(left) == ["1"]
    folds = [_flat(d.one("summary").text) for d in ch.all("details", "fold")]
    assert folds == ["2 more like this", "1 place that meets errors += 1"]
    assert "user4" in ch.text and "reader" in ch.text
    assert "more like this" not in _unconnected(3).text


def test_open_checks_that_are_not_alike_are_not_said_to_be():
    ch = view(_read(), []).chapters[0]
    row = {"check": "k", "path": "z.c", "line": 1}
    rows = [CheckRow(**row, text=f"`f{i}` does its own thing") for i in range(12)]
    for text, told in (("", "4 more places"), ("They all do the same", "4 more like this")):
        ch.also = [AlsoRows(label="To check", rows=rows, shown=8, text=text)]
        assert told in _also(ch) and _also(ch).count("more like this") == ("like" in told)


# ------------------------------------------------------------------ long functions
def _long(n):
    rows = ["int f(int a,", "      int b)", "{", *(f"    a{i}();" for i in range(n)), "    return -2;", "}"]
    page = render(_with(_cause("E1", n + 4, 4, "return -2;"), _place("L1", 5, 0, "f()"),
                        _snip("C1", "a.c", 1, rows, range(1, n + 6), label="f"), _snip("L1", "b.c", 5, ["f();"])), "t")
    return _chapter(page).one(cls="from-code")


def test_a_long_new_function_shows_its_head_and_what_matters():
    left = _long(400)
    seen = _open(left)
    assert all(t in seen for t in ("int f(int a,", "int b)", "{", "return -2;", "a399();")) and "a200();" not in seen
    assert _flat(left.one("details", "gap").one("summary").text) == "397 more changed lines" and "a200();" in left.text
    assert len(list(left.all("div", "l"))) == 405 and seen.count("();") == 3


def test_a_fold_of_mixed_lines_says_how_many_changed():
    rows = ["int f(void)", "{", *(f"    a{i}();" for i in range(60)), "    return -2;", "}"]
    page = render(_with(_cause("E1", 63, 4, "return -2;"), _place("L1", 5, 0, "f()"),
                        _snip("C1", "a.c", 1, rows, range(10, 40)), _snip("L1", "b.c", 5, ["f();"])), "t")
    assert _flat(_chapter(page).one("details", "gap").one("summary").text) == "57 more lines, 30 of them changed"


# ------------------------------------------------------------------ nothing goes missing
def test_what_belongs_nowhere_is_shown_at_the_end():
    read = _read()
    read.runs.append(Run(path="z.c", side="after", first=1, last=1, cl=9, part="P404", rows=["stray_line();"]))
    read.chapters[0].more[0].places.append("L77")
    read.chapters[0].places.append(_place("L8", 80, 4, "send(8)", label="forgotten"))
    read.chapters.append(Chapter(batch="B404", solution=_topic("A lost sentence."), connections=[
        Connection(cause="E1", place="L1", verdict="copes", text="A lost connection.")], left_out=["9 more callers"]))
    root = _tree(render(read, "t"))
    end = next(e for e in root.all("section") if e.at.get("id") == "rest")
    for t in ("stray_line();", "z.c", "forgotten", "send(8)", "A lost sentence.", "A lost connection.", "9 more callers",
              "1 place named for batch 1", "Places of batch 1 that it doesn't show"):
        assert t in _flat(end.text), t
    lone = next(g for g in _groups(end) if "forgotten" in g.text)
    assert _nums(lone) == [] and "from return -2;" in _flat(lone.text)
    assert not any(e.at.get("id") == "rest" for e in _tree(render(_read(), "t")).all("section"))
    assert not re.search(r"\b[BELKPCAX]\d+\b", _outside_the_last(render(read, "t")))


# ------------------------------------------------------------------ small things
def test_line_ends_of_an_authors_text_do_not_show():
    read = _read()
    read.batches[0].cls[0].author_text = "uart: refuse\r\nBecause.\r\n"
    page = render(read, "t")
    assert "U+000D" not in page and "“uart: refuse”" in page and "Because." in page


def test_an_effect_under_unknown_conditions_says_so():
    read = _read()
    for c in read.chapters[0].causes:
        c.when, c.conditional = "", True
    card = _chapter(render(read, "t")).one("article")
    assert "return -2; under some conditions" in _flat(card.one(cls="why").text)


def test_without_scripts_the_page_says_how_to_answer():
    root = _tree(render(_read(), "t"))
    said = [n.text for n in root.all("noscript")]
    assert said == ["Open this file in a browser to keep and copy your answers."]


def test_backticks_in_a_title_are_code():
    read = _read()
    read.batches[0].title = read.batches[1].title = "`send` refuses"
    root = _tree(render(read, "t"))
    assert "`" not in root.one("body").text and "send" in [c.text for c in _chapter(render(read, "t")).one("h2").all("code")]


def test_a_question_says_what_it_is_about():
    read = _read()
    ch = read.chapters[0]
    ch.points = [_asks("One?", ["result|service/logger.c|logger_flush|uart_send", "result|x.c|logger_flush|y",
                                "result|service/logger.c|logger_flush|other"]),
                 _asks("Two?", ["target|a.h||", "k9", "result|b.c|operator||uart_send"])]
    one, two = _chapter(render(read, "t")).one(cls="ask").all("li")
    assert "about logger_flush, service/logger.c; logger_flush, x.c" in _flat(one.text) and "logger_flush" in one.one("code").text
    assert _flat(two.text) == "Two?"


def test_of_many_effects_a_place_meets_the_numbered_ones_are_named_first():
    read = _read()
    ch = read.chapters[0]
    ch.causes = [_cause(f"E{i}", 7, 4, "return 0;") for i in range(3, 8)] + ch.causes
    group = _groups(_chapter(render(read, "t")))[0]
    why = _flat(group.one(cls="why").text)
    assert why.startswith("1 from return -2;") and "2 from errors += 1" in why and why.endswith("and 4 more")
    assert _nums(group.one(cls="snip")) == ["1", "2"]


def test_the_first_topic_of_something_new_is_the_need():
    read = _read()
    said = _flat(_chapter(render(read, "t")).text)
    assert "The issue: Every write passed" in said and "The solution: Long writes are refused" in said and "The need" not in said
    was, read.chapters[0].kind = _keys(read), "new"
    said = _flat(_chapter(render(read, "t")).text)
    assert "The need: Every write passed" in said and "The issue" not in said and _keys(read)[0] != was[0]


def test_only_a_point_for_the_creator_to_decide_is_a_question():
    read = _read()
    read.chapters[0].points = [_asks("Right?", kind="fix"), _asks("Known?", kind="note"), _asks("Why?", kind="reason"),
                               _asks("", ["k9"], kind="note")]
    asked = _chapter(render(read, "t")).one(cls="ask").all("li")
    assert [_flat(li.text) for li in asked] == ["Right?", "A point"]             # a note that holds an open check, by its title
