"""The report of a guided read: one file to read and to judge (spec 2026-12-24-guided-read §5.1, §5.3)."""
import re
import time
from html.parser import HTMLParser

import pytest

from codetortoise.guided.causes import Cause
from codetortoise.guided.model import (
    Also,
    Batch,
    BatchCl,
    Chapter,
    Connection,
    GuidedRead,
    More,
    Passes,
    Question,
    Said,
    Snippet,
    System,
)
from codetortoise.guided.parts import Run
from codetortoise.guided.places import Place
from codetortoise.guided.report import render
from codetortoise.guided.source import Expr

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


def _read(**kw):
    """Two batches: the first with two effects, three connected places and more; the second, others' part of CL 7."""
    first = Chapter(
        batch="B1", before=Said(text="`send` always returned 0.", cites=["C1"]),
        now=Said(text="Over 64 it sends nothing and returns `-2`.", cites=["E1"]),
        connections=[Connection(cause="E2", place="L1", verdict="copes", text="It drops the line."),
                     Connection(cause="E2", place="L2", verdict="ignores", text="It sends one byte."),
                     Connection(cause="E1", place="L3", verdict="side_effect", text="The program exits with an error.")],
        more=[More(places=["L4"], differs=True), More(places=["L5", "L6"], differs=False)],
        also=[Also(check="k1", kind="caller", text="`far` still passes an int.", path="far.c", line=3),
              Also(check="k2", kind="confirm", text="The counter may wrap.", path="a.c", line=None, label="Not judged")],
        questions=[Question(text="Should one long line fail the program?", checks=["k9"])],
        unknown=[Said(text="Why the limit is 64.", cites=["E1"]), Said(text="No test covers it.", checks=["k8"])],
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
    kw = {"version": 1, "model": "big", "headline": "Long writes now fail", "whole": "The rest is small.",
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
    ch = Chapter(batch="B1", now=Said(text="x"), causes=[cause], places=[place], snippets=list(snippets),
                 connections=[Connection(cause=cause.id, place=place.id, verdict="copes", text="Fine.")])
    return _read(chapters=[ch], batches=[Batch(id="B1", title="One", parts=["P1"], files=["a.c"])], systems=[], passes=[])


def _marked(el):
    return [m.text for m in el.all("mark")]


# ------------------------------------------------------------------ the opening
def test_the_opening_says_what_each_batch_is():
    page = render(_read(), "Review 4: uart")
    root = _tree(page)
    assert root.one("title").text == "Review 4: uart" and root.one("h1").text == "Long writes now fail"
    said = _flat(root.one("body").text)
    assert "The rest is small." in said and "Two changelists, in two batches" in said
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
              "No test covers it.", "CL 8 replaces x = 1; (CL 7) with x = 2;", "12 more callers of send", "1 more excerpt"):
        assert t in said, t
    assert [h.text for h in ch.all("h3")] == ["Connected code", "Also affected", "To settle", "Not known from the code",
                                              "All changes in this batch", "Your judgement"]
    order = ["always returned 0", "Over 64", "Copes.", "1 more, used", "Also affected", "To settle", "Not known", "All changes",
             "Your judgement"]
    assert [said.index(t) for t in order] == sorted(said.index(t) for t in order)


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
    fold = next(d for d in ch.all("details") if "more like this" in d.one("summary").text and "caller number" in d.text)
    assert "27 more like this" in fold.one("summary").text and all(f"caller number {i}" in ch.text for i in range(30))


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
    ch = Chapter(batch="B1", now=Said(text="x"),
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
    read = _read(headline=EVIL, whole=EVIL, notes=[EVIL], model=EVIL)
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
        for part in (ch.before, ch.now, *ch.connections, *ch.questions, *ch.also):
            if part is not None:
                part.text = f"`{EVIL}` {EVIL}"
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
        assert list(groups.values()) == [["Right", "Thin", "Wrong"], ["Yes", "No"]]
        assert "Does it teach something the diff doesn't?" in groups
        names = {i.at["name"] for i in box.all("input")}
        assert len(names) == 2 and all(str(n) in name for name in names)
        note = box.one("textarea")
        assert any(la.at.get("for") == note.at["id"] for la in box.all("label"))


def test_judgements_belong_to_the_review_and_the_read():
    def key(read, title="t"):
        return _tree(render(read, title)).one("body").at["data-key"]
    assert key(_read()) == key(_read(calls=0, tokens=(0, 0)))              # the same read, all its answers kept
    assert len({key(_read()), key(_read(), "u"), key(_read(headline="Other"))}) == 3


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
