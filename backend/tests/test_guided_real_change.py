"""What the guided read's page got wrong on a real change, on small reads of the same shape (spec 2026-12-24-guided-read §5.1, §5.3,
§5.4): side effects without a check, a finding nobody judged, many rows alike, a changed line that is blank now."""
import pytest
from test_guided_build import _read as built
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_report import (
    HANG,
    _cause,
    _chapter,
    _flat,
    _place,
    _read,
    _snip,
    _why,
    _with,
)
from test_guided_settling import _posted, _wide_headers_seen, server  # noqa: F401  (a fixture)
from test_guided_view import _marked, _of, _places

from codetortoise.detectors.base import Evidence, Finding
from codetortoise.guided import build
from codetortoise.guided.blobs import BLOB
from codetortoise.guided.build import ReadFailed
from codetortoise.guided.build import summary as told_by_build
from codetortoise.guided.model import Also, Ask, Batch, BatchCl, Chapter, ClReasons, Dispute, GuidedRead
from codetortoise.guided.parts import Run
from codetortoise.guided.report import render
from codetortoise.pipeline import run_review

MARKS = "/api/reviews/1/checks/marks"


def _seen(server):  # noqa: F811
    return server.owner.get("/api/reviews/1/guided").json()


# ------------------------------------------------------------------ a side effect without a check (R34)
def test_a_side_effect_without_a_check_has_a_mark_of_its_own():
    read = _read()
    wrong = next(p for p in _places(_of(read).chapters[0]) if p.verdict == "side_effect")
    [key] = wrong.checks
    assert key.startswith("guided-place-")
    assert [p.checks for p in _places(_of(read).chapters[0]) if p.verdict != "side_effect"] == [[]] * 5
    [row] = [r for r in _of(read).checklist if r.kind == "place"]
    assert (row.at, row.checks, row.verdict) == (wrong.at, [key], "side_effect")
    read.chapters[0].connections[2].verdict = "unclear"
    [other] = next(p for p in _places(_of(read).chapters[0]) if p.verdict == "unclear").checks
    assert other != key
    read = _read()
    read.chapters[0].connections.append(read.chapters[0].connections[2].model_copy())
    two = [p.checks[0] for p in _places(_of(read).chapters[0]) if p.checks]
    assert len(set(two)) == 2                              # two that say the same are two rows
    assert _of(_read()).chapters[0].model_dump() == _of(_read()).chapters[0].model_dump()
    read = _read()
    read.chapters[0].connections[2].text = "The program goes on."
    assert key not in str(_of(read).model_dump())


def _bare(server):  # noqa: F811
    """The demo's read with the checks of its side effects taken away, as a real one has them; their keys."""
    read = built(server)
    for c in (c for ch in read.chapters for c in ch.connections if c.verdict == "side_effect"):
        c.checks = []
    server.store.put_blob(1, BLOB, read)
    return [k for r in _seen(server)["checklist"] if r["kind"] == "place" for k in r["checks"]]


def test_nothing_is_said_to_be_settled_while_a_side_effect_without_a_check_is_open(server):  # noqa: F811
    """R24 on a read whose side effects hold no check. Explore doesn't list these places, so its count is no part of this."""
    own = _bare(server)
    every = [k for r in _seen(server)["checklist"] for k in r["checks"]]
    assert len(own) == 1 and own[0].startswith("guided-place-") and _wide_headers_seen(server)
    assert server.owner.post(MARKS, json={"keys": [k for k in every if k not in own]}).status_code == 200
    said = _posted(server)
    assert "Nothing is left open" not in said and said.count("\n- ") == 1
    assert "- Side effect: A refused write now makes the program exit with an error. (app/main.c, line 13)" in said
    assert server.bob.post(MARKS, json={"keys": own}).status_code == 200
    assert "Nothing is left open." in _posted(server)
    assert server.owner.get(MARKS).json()[own[0]]["user"] == "bob"
    assert own[0] not in server.owner.get("/api/reviews/1/reading").json()["marks"]
    assert server.owner.post("/api/reviews/1/checks/unmarks", json={"keys": own}).status_code == 200
    assert "- Side effect: " in _posted(server)


def test_a_places_own_mark_is_taken_only_while_the_read_offers_it_and_lasts_while_it_says_the_same(server):  # noqa: F811
    [own] = _bare(server)
    for key in ("guided-place-" + "0" * 20, own + "0"):
        assert server.owner.post(MARKS, json={"keys": [key]}).status_code == 404
    server.owner.post(MARKS, json={"keys": [own]})
    read = GuidedRead.model_validate(server.store.get_blob(1, BLOB))

    def stored():
        server.store.put_blob(1, BLOB, read)
        build._drop_marks(server.store, 1)                 # as a read that was made anew is
    run_review(1, server)
    assert own in server.store.list_marks(1)
    stored()
    assert own in server.owner.get(MARKS).json()
    for c in (c for ch in read.chapters for c in ch.connections if c.verdict == "side_effect"):
        c.text = "The program now exits with an error."
    stored()
    assert own not in server.owner.get(MARKS).json() and own not in server.store.list_marks(1)
    assert "- Side effect: The program now exits" in _posted(server)


def test_marks_of_places_that_no_stored_read_names_go_when_one_is_stored(server):  # noqa: F811
    """M6: they stayed for good. A mark of a check is the run's to drop."""
    [own] = _bare(server)
    gone, check = "guided-place-" + "0" * 20, server.store.get_blob(1, "reading")["checks"][0]["key"]
    for key in (own, gone, check):
        server.store.set_mark(1, key, "bob", "")
    with pytest.raises(ReadFailed):                        # none is stored: what is there stays, with its marks
        server.strong = None
        built(server)
    assert set(server.store.list_marks(1)) == {own, gone, check}
    build._drop_marks(server.store, 1)
    assert set(server.store.list_marks(1)) == {own, check}
    server.strong = server.big
    built(server)                                          # its places all have checks
    assert set(server.store.list_marks(1)) == {check}


# ------------------------------------------------------------------ a finding no model has judged
def _fan_out(**kw):
    return Finding(**{"id": "F90", "kind": "header_fanout", "severity": "high", "summary": "s",
                      "title": "old.h: 1 change(s) reach 645 files",
                      "evidence": [Evidence(kind="diff", text="x", file="include/old.h")], **kw})


def test_a_high_finding_nobody_judged_is_listed_at_the_end(server):  # noqa: F811
    found = [f for f in server.store.list_findings(1) if f.kind != "header_fanout"]
    server.store.put_findings(1, found)
    assert _seen(server)["unjudged"] == [] and any(f.verdict is None and f.severity != "low" for f in found)    # in its chapters
    quiet = [_fan_out(id="F91", severity="low"), _fan_out(id="F92", sink=True), _fan_out(id="F93", verdict="no_hazard")]
    server.store.put_findings(1, [*found, _fan_out(), *quiet])
    v = _seen(server)
    [row] = v["unjudged"]
    assert [row[k] for k in ("at", "finding", "path", "checks", "state")] == ["unjudged-1", "F90", "include/old.h", [], "open"]
    [listed] = [r for r in v["checklist"] if r["kind"] == "unjudged"]
    assert (listed["n"], listed["at"], listed["checks"]) == (0, "unjudged-1", [])
    assert "- Not judged: old.h: 1 change reaches 645 files (include/old.h)" in _posted(server)
    assert server.owner.patch("/api/reviews/1/findings/F90", json={"state": "ack"}).status_code == 200
    assert _seen(server)["unjudged"][0]["state"] == "ack" and "Not judged" not in _posted(server)


def test_a_finding_nobody_judged_whose_check_no_chapter_holds_is_settled_by_it(server):  # noqa: F811
    _wide_headers_seen(server)
    check = next(k for k in server.store.get_blob(1, "reading")["checks"] if k["kind"] == "confirm")
    read = built(server)
    for ch in read.chapters:
        ch.also = [a for a in ch.also if a.check != check["key"]]
        for x in (*ch.connections, *ch.questions, *ch.unknown):
            x.checks = [k for k in x.checks if k != check["key"]]
    server.store.put_blob(1, BLOB, read)
    v = _seen(server)
    [row] = [u for u in v["unjudged"] if u["checks"]]
    assert row["checks"] == [check["key"]] and row["finding"] == check["finding"]
    assert "- Not judged: " in _posted(server)
    server.owner.post(MARKS, json={"keys": row["checks"]})
    assert "- Not judged: " not in _posted(server)


# ------------------------------------------------------------------ rows alike (R35)
def _readers(n, writer="opts_copy", field="copy_options::label"):
    return [Also(check=f"reader|f{i}.c|use_{i}|{writer}", kind="reader", path=f"f{i}.c", line=i + 1,
                 text=f"`use_{i}` reads `{field}`, which `{writer}` now writes") for i in range(n)]


def test_rows_that_say_the_same_of_one_function_are_one_line_at_the_end():
    read = _read()
    read.chapters[0].also[1:1] = _readers(29)
    v = _of(read)
    [_, group, _] = v.chapters[0].also
    said = "29 places read fields of `copy_options` that `opts_copy` now writes; some may read another object's."
    assert (group.label, group.at, group.text, len(group.rows)) == ("Unchanged reader", "also-group-2", said, 29)
    rows = [r for r in v.checklist if r.kind == "also"]
    assert [(r.at, r.text, len(r.checks), r.path) for r in rows] == [
        ("also-1", "`far` still passes an int.", 1, "far.c"), ("also-group-2", said, 29, ""),
        ("also-31", "The counter may wrap.", 1, "a.c")]


@pytest.mark.parametrize(("kind", "text", "said"), [
    ("caller", "`f{i}` calls `send` and was not updated for its new signature",
     "5 places call `send` and weren't updated for its new signature."),
    ("result", "`f{i}` ignores the result of `send`, which can now return `-2`",
     "5 places ignore the result of `send`, which can now return `-2`."),
    ("target", "`f{i}` calls `send` but is built only for `tool`", "5 places call `send` and are built only for other targets."),
    ("unanalysed", "`f{i}` calls `send` from a file outside every compile database",
     "5 places call `send` from files outside every compile database."),
    ("hazard", "`f{i}` may lose a byte", ""), ("caller", "caller number {i}", "")])
def test_rows_alike_are_told_by_what_they_have_in_common_or_one_by_one(kind, text, said):
    read = _read()
    read.chapters[0].also = [Also(check=f"k{i}", kind=kind, text=text.format(i=i), path="z.c", line=i) for i in range(5)]
    v = _of(read)
    assert v.chapters[0].also[0].text == said and len([r for r in v.checklist if r.kind == "also"]) == (1 if said else 5)


def test_a_few_rows_stay_rows_and_writers_are_all_named():
    read = _read()
    read.chapters[0].also = _readers(4)
    assert _of(read).chapters[0].also[0].text == "" and len([r for r in _of(read).checklist if r.kind == "also"]) == 4
    read.chapters[0].also = _readers(3) + _readers(3, "opts_init", "clone_options::label")
    assert _of(read).chapters[0].also[0].text == \
        "6 places read fields that `opts_copy` and `opts_init` now write; some may read another object's."


def test_a_row_says_only_that_the_field_is_the_same_not_the_object():
    """T16: a reader of the field may have an object of its own."""
    read = _read()
    read.chapters[0].also = [*_readers(1), *_readers(1, field="counter")]
    first, second = (r.text for r in _of(read).chapters[0].also[0].rows)
    assert first == "`use_0` reads `copy_options::label`, a field that `opts_copy` now writes; it may read another object's."
    assert second == "`use_0` reads `counter`, which `opts_copy` now writes"
    assert "it may read another object's" in _flat(_chapter(render(read, "t")).text)


def test_the_text_for_swarm_has_one_line_for_rows_alike_and_says_how_many_are_done(server):  # noqa: F811
    read = built(server)
    checks = [k["key"] for k in server.store.get_blob(1, "reading")["checks"]][:5]
    ch = read.chapters[2]
    ch.also = [a.model_copy(update={"check": k}) for a, k in zip(_readers(5), checks, strict=True)]
    server.store.put_blob(1, BLOB, read)
    line = "- 5 places read fields of `copy_options` that `opts_copy` now writes; some may read another object's."
    assert f"{line}\n" in _posted(server)
    server.owner.post(MARKS, json={"keys": checks[:2]})
    assert f"{line} (2 of 5 checked)\n" in _posted(server)
    server.owner.post(MARKS, json={"keys": checks})
    assert line not in _posted(server)


# ------------------------------------------------------------------ whose reason a batch shows
def _two(why, first=1, second=5):
    """A batch of CL 7, which changes `first` lines of it, and CL 8, which changes `second`."""
    read = _read(runs=[Run(path="a.c", side="after", first=1, last=first, cl=7, part="P1", rows=["x"] * first),
                       Run(path="a.c", side="after", first=20, last=19 + second, cl=8, part="P1", rows=["y"] * second)])
    read.chapters[0].why = why
    return read


def test_a_batch_shows_the_reason_of_the_changelist_that_wrote_most_of_it():
    other, mine = _why("trigger", "The old folder is gone."), _why("problem", "Static builds failed.", cl=8)
    v = _of(_two([other, mine]))
    assert v.batches[0].why == "Why: Static builds failed." and [r.cl for r in v.chapters[0].why.reasons] == [8, 7]
    assert "    Why: Static builds failed." in told_by_build(_two([other, mine]))
    v = _of(_two([other, mine], first=9))
    assert v.batches[0].why == "Why: The old folder is gone." and [r.cl for r in v.chapters[0].why.reasons] == [7, 8]
    assert _of(_two([other])).batches[0].why == "Why (CL 7): The old folder is gone."


def test_reasons_of_one_kind_stay_together():
    why = [_why("trigger", "a"), _why("problem", "b"), _why("trigger", "c", cl=8), _why("problem", "d", "q", "code", 8)]
    assert [r.text for r in _of(_two(why)).chapters[0].why.reasons] == ["c", "a", "b", "d"]


# ------------------------------------------------------------------ a change whose line is blank now
def test_a_change_that_only_removed_lines_is_shown_and_joined():
    rows = ["int load(void)", "{", "", "    return 0;", "}"]
    read = _with(_cause("E1", 3, 0, "", kind="body"), _place("L1", 9, 4, "load()"),
                 _snip("C1", "a.c", 1, rows, label="load"), _snip("L1", "b.c", 9, ["    load();"]))
    read.runs = [Run(path="a.c", side="before", first=3, last=4, cl=7, part="P1", rows=["    old();", "    older();"])]
    [group] = _of(read).chapters[0].groups
    [code] = group.code
    assert code.label == "load" and code.missing == [] and _marked(code.rows) == [("old();", 1)]
    assert [r.text for r in code.rows if r.mark == "del"] == ["    old();", "    older();"]
    assert _marked(group.sets[0].places[0].rows) == [("load()", 1)]
    read.runs = []                                         # nothing changed there: the place is told, as before
    assert _of(read).chapters[0].groups[0].code[0].missing[0].text == "a.c, line 3"


# ------------------------------------------------------------------ what a chapter was written without (R36)
def test_what_was_left_out_is_said_once_and_with_the_right_article():
    read = _read()
    read.chapters[0].left_out = ["45 more files that name a `ptr`", "20 places that use a `error` of another type",
                                 "45 more files that name a `ptr`", "46 places that use a `error` of another type",
                                 "1 place that uses a `error` of another type", "3 places that use a `unlink`, a name",
                                 "3 places that use a `uint`", "and 4 more notes of this kind"]
    v = _of(read).chapters[0]
    assert v.left_out == ["45 more files that name a `ptr`", "46 or more places that use an `error` of another type",
                          "3 places that use an `unlink`, a name", "3 places that use a `uint`", "and 4 more notes of this kind"]
    ch = _chapter(render(read, "t"))
    fold = next(d for d in ch.all("details") if "What was left out" in d.one("summary").text)
    assert "Written without seeing everything." in _flat(ch.text) and "45 more files" in fold.text


# ------------------------------------------------------------------ the same question
ASKED_11 = [Ask(text="Who saw it first?", about="noticed"), Ask(text="Why now?", about="trigger")]


def _thrice():
    """Three batches of CL 7, whose creator would be asked the same in each."""
    cls, hang = [BatchCl(cl=7, part=True, author_text="t")], HANG.model_copy(update={"parts": ["P1", "P2", "P3"]})
    return _read(batches=[Batch(id=f"B{i}", title=f"t{i}", parts=[f"P{i}"], files=["a.c"], cls=cls) for i in (1, 2, 3)],
                 chapters=[Chapter(batch=f"B{i}", why=[hang]) for i in (1, 2, 3)],
                 reasons=[ClReasons(cl=7, parts=hang.parts, reasons=[hang], questions=ASKED_11)])


def test_the_same_question_to_an_author_is_asked_once():
    v = _of(_thrice())
    [one], [two], [three] = (ch.why.open for ch in v.chapters)
    assert ([a.text for a in one.asked], one.asked_in) == (["Who saw it first?", "Why now?"], [])
    assert (two.asked, two.asked_in, three.asked, three.asked_in) == ([], [1], [], [1])
    assert _flat(render(_thrice(), "t")).count("The creator would be asked: Who saw it first?") == 3      # the report as it was


def test_the_same_words_to_another_author_are_asked_again():
    read = _thrice()
    read.batches[1].cls = [BatchCl(cl=8, author_text="u")]
    read.reasons.append(ClReasons(cl=8, parts=["P2"], questions=ASKED_11))
    v = _of(read)
    assert [a.text for a in v.chapters[1].why.open[0].asked] == [a.text for a in ASKED_11]
    assert v.chapters[2].why.open[0].asked_in == [1]


# ------------------------------------------------------------------ quotes
@pytest.mark.parametrize(("quote", "shown"), [
    ("Two more lines are kept.", "Two more lines are kept"), ("It is one line", "It is one line"),
    ("first point", "first point"), ("nobody wrote this", "nobody wrote this"),
    ("kept across a wrapped line", "They are kept across a wrapped line and so on..."),
    ("and so on...", "They are kept across a wrapped line and so on...")])
def test_a_quote_ends_with_one_full_stop_and_is_a_whole_sentence(quote, shown):
    read = _read()
    read.batches[0].cls[0].author_text = "uart: fix the length\n\nIt is one line. Two more lines are kept. They are kept\n" \
                                         "across a wrapped line and so on...\n\n- first point\n"
    read.chapters[0].disputes = [Dispute(quote=quote, text="It is three.")]
    read.chapters[0].why = [_why("trigger", "", quote if quote.endswith("..") else quote.removesuffix("."))]
    v = _of(read).chapters[0].why
    assert v.disputes[0].quote == shown and v.reasons[0].quote.removesuffix(".") == shown.removesuffix(".")
    assert f"says “{shown}”." in _flat(_chapter(render(read, "t")).text)


# ------------------------------------------------------------------ what a batch reaches
def test_a_batch_that_reaches_unchanged_code_is_not_said_to_reach_none():
    read = _read()
    read.batches[0].reach = 0
    assert _of(read).batches[0].reach == "Reaches code that it leaves unchanged"
    for p in read.chapters[0].places:
        p.changed = True
    assert _of(read).batches[0].reach == "No unchanged function was found that uses it"


# ------------------------------------------------------------------ a long comment
@pytest.mark.parametrize("above", [["/*", *[f" * row {i}" for i in range(24)], " */"], [*[f" * row {i}" for i in range(25)], " */"],
                                   [f"// row {i}" for i in range(26)]])
def test_a_long_comment_round_a_line_of_code_folds(above):
    read = _with(_cause("E1", 1, 0, "f(1);"), _place("L1", 36, 0, "f();"), _snip("C1", "a.c", 1, ["f(1);"], [1]),
                 _snip("L1", "b.c", 10, [*above, "f();", "g();"]))
    [place] = _places(_of(read).chapters[0])
    [fold] = place.folds
    assert (fold.first, fold.last, fold.text) == (0, 23, "23 more lines")
    assert "23 more lines" in _flat(_chapter(render(read, "t")).text)
    read.chapters[0].snippets[1].rows[:26] = [f"g({i});" for i in range(26)]
    assert _places(_of(read).chapters[0])[0].folds == []


# ------------------------------------------------------------------ the opening's rows
def test_a_batchs_row_has_the_first_sentence_of_its_side_effect():
    read = _read()
    read.chapters[0].connections[2].text = "`main.c` exits with an error. The caller never sees it. Nothing is logged."
    v = _of(read)
    assert v.batches[0].risk.text == "`main.c` exits with an error."
    assert "Nothing is logged." in next(p.text for p in _places(v.chapters[0]) if p.verdict == "side_effect")
