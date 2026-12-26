"""The guided read's report, pinned: the whole page of each read below stands in `tests/guided_pins/`. A change that means to
alter the page renews them, and says so in its commit:

    PIN=1 python -m pytest tests/test_guided_pins.py"""
import os
import re
from pathlib import Path

import pytest
from test_guided_build import _read as built
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_report import (
    ASK_7,
    ASK_8,
    FOUND,
    HANG,
    LOST_IT,
    SEND,
    _cause,
    _evil,
    _explained,
    _place,
    _read,
    _snip,
    _unconnected_read,
    _with,
)

from codetortoise.guided.model import (
    Also,
    Batch,
    BatchCl,
    Chapter,
    ClReasons,
    Connection,
    Dispute,
    Question,
    Said,
)
from codetortoise.guided.parts import Run
from codetortoise.guided.report import render
from codetortoise.guided.report_page import SCRIPT, STYLE

PINS = Path(__file__).parent / "guided_pins"


def _reasons():
    read = _explained([HANG, FOUND, LOST_IT], [ClReasons(cl=7, reasons=[HANG, FOUND]), ClReasons(cl=8, questions=[ASK_8])])
    read.batches[0].cls[0].author_text = "one\r\ntwo\nthree\nfour"
    return read


def _none_given():
    return _explained([LOST_IT], [ClReasons(cl=7, questions=[ASK_7]), ClReasons(cl=8, reasons=[LOST_IT], questions=[ASK_8, ASK_7])])


def _unsure():
    return _explained([], [ClReasons(cl=7, unsure=True, questions=[ASK_7]), ClReasons(cl=8)])


def _disputed():
    read = _explained([HANG], [])
    ch = read.chapters[0]
    ch.disputes = [Dispute(quote="keeps `it`", text="`reply` sets it to 0.", cites=["H1"]),
                   Dispute(quote="is one line", text="It is three.", cites=["C1", "L2"])]
    ch.behind = [_snip("H1", "far/z.c", 40, ["    b->tag = 0;"], label="reply"), _snip("H1", "far/z.c", 90, ["}"])]
    return read


def _cut():
    read = _read(whole_cut=True)
    ch = read.chapters[0]
    ch.lost, ch.before, ch.connections[0].cut = ["before", "now"], None, True
    return read


def _many():
    """Folds: checks alike, functions without a test, more questions than are shown."""
    read = _read(batches=[_read().batches[0].model_copy(update={"reach": 200, "files": [f"{c}.c" for c in "abcdef"]})])
    ch = read.chapters[0]
    ch.also = [Also(check=f"k{i}", kind="caller", text=f"caller number {i}", path="z.c", line=i) for i in range(30)]
    ch.untested = [Also(check=f"t{i}", kind="untested", text=f"`fn_{i}`", path="a.c", line=i) for i in range(9)]
    ch.questions = [Question(text="One?", checks=["result|x.c|flush|send", "result|y.c|flush|send"])]
    read.reasons = [ClReasons(cl=c, questions=[ASK_7.model_copy(update={"text": f"Why {c}, {i}?"}) for i in range(2)])
                    for c in (7, 8)]
    return read


def _long():
    rows = ["/* a", " * b */", "int f(int a,", "      int b)", "{", *(f"    a{i}();" for i in range(60)), "    return -2;", "}"]
    return _with(_cause("E1", 66, 4, "return -2;"), _place("L1", 5, 0, "f()"),
                 _snip("C1", "a.c", 1, rows, range(20, 67), label="f"), _snip("L1", "b.c", 4, ["", "f();", ""]))


def _not_there():
    """A cause and a place whose code isn't what the read says, and a place that isn't listed."""
    read = _with(_cause("E1", 99, 4, "return -2;", conditional=True), _place("L1", 9, 5, "send(n)"), _snip("L1", "b.c", 9, [" x;"]))
    read.chapters[0].connections += [Connection(cause="E1", place="L9", verdict="unclear", text="Who knows."),
                                     Connection(cause="E9", place="L1", verdict="unclear", text="Nor here.")]
    return read


def _removed():
    return _with(_cause("E1", 1, 0, "int gone(void)", kind="removed"), _place("L1", 9, 4, "gone()"),
                 _snip("C1", "a.c", 1, ["int gone(void)", "{", "}"], [1, 2, 3], side="before", label="gone"),
                 _snip("L1", "b.c", 9, ["    gone();"]))


def _through():
    """Folded places that meet different effects, one through another place, one whose arguments rule both out."""
    read = _read()
    ch = read.chapters[0]
    ch.causes[0].node, ch.causes[0].field = "N2", "N3"
    ch.places[2].about, ch.places[2].kind = "N3", "reads"
    ch.places[3].about, ch.places[3].via = "N9", "L3"
    ch.places[4].unreachable = ["E1", "E2"]
    ch.causes += [_cause(f"E{i}", 7, 4, "return 0;") for i in range(3, 8)]
    return read


def _wide():
    """Two effects on one expression, beside characters of two UTF-16 units."""
    row = '    log("😀é𝒳"); use(send(n), "😀");'
    ch = Chapter(batch="B1", now=Said(text="x"),
                 causes=[_cause("E1", 1, 0, "return n++;"), _cause("E2", 1, 7, "n++", kind="writes")],
                 places=[_place("L1", 9, len('    log("😀é𝒳"); use('.encode("utf-16-le")) // 2, "send(n)")],
                 snippets=[_snip("C1", "a.c", 1, ["return n++;"], [1]), _snip("L1", "b.c", 9, [row])],
                 connections=[Connection(cause=c, place="L1", verdict="copes", text="y") for c in ("E1", "E2")])
    return _read(chapters=[ch], batches=_read().batches[:1])


def _stray():
    """What belongs to no batch, and a chapter of one that isn't listed."""
    read = _read()
    read.runs.append(Run(path="z.c", side="after", first=1, last=1, cl=9, part="P404", rows=["stray_line();"]))
    read.chapters[0].more[0].places.append("L77")
    read.chapters[0].places.append(_place("L8", 80, 4, "send(8)", label="forgotten"))
    read.chapters.append(_read().chapters[0].model_copy(update={"batch": "B404", "left_out": ["9 more callers"]}))
    return read


def _only(side):
    """One batch of one file that is all new, or all gone, and no chapter."""
    return _read(chapters=[], systems=[], passes=[], notes=[], runs=[
        Run(path="a.c", side=side, first=1, last=len(SEND), cl=7, part="P1", rows=SEND)],
        batches=[Batch(id="B1", title="One file", parts=["P1"], files=["a.c"], cls=[BatchCl(cl=7)])])


READS = {
    "plain": _read, "evil": _evil, "reasons": _reasons, "none_given": _none_given, "unsure": _unsure, "disputed": _disputed,
    "cut": _cut, "many": _many, "long": _long, "not_there": _not_there, "removed": _removed, "through": _through, "wide": _wide,
    "stray": _stray, "unconnected": lambda: _unconnected_read(5), "added": lambda: _only("after"),
    "deleted": lambda: _only("before")}


def _pinned(name, page):
    """The page as it is stored: its own style sheet and script, and their hashes, are no part of the read."""
    page = re.sub(r"'sha256-[^']*'", "'sha256'", page.replace(STYLE, "").replace(SCRIPT, ""))
    file = PINS / f"{name}.html"
    if os.environ.get("PIN"):
        PINS.mkdir(exist_ok=True)
        file.write_bytes(page.encode())
    assert page.encode() == file.read_bytes()


@pytest.mark.parametrize("name", READS)
def test_the_report_is_as_it_was(name):
    _pinned(name, render(READS[name](), "Review 4: uart"))


def test_the_demos_report_is_as_it_was(open_):  # noqa: F811
    _pinned("demo", render(built(open_()), "Review 1: demo"))
