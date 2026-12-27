"""What a first-time reader of a guided read got stuck on, and what a review of the page found (spec 2026-12-24-guided-read §5.3,
§5.4, §5.6): lines a question is about, rows and questions that aren't alike, words that say nothing."""
import time

import pytest
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_real_change import _fan_out, _readers, _seen
from test_guided_reasons import HANG, _answer, _find
from test_guided_report import _place, _read, _snip, _why
from test_guided_settling import _posted, server  # noqa: F401  (a fixture)
from test_guided_view import _of

from codetortoise.guided.model import ASKED, Also, Ask, Batch, BatchCl, Chapter, ClReasons, Connection, Dispute, More, Question

# ------------------------------------------------------------------ the line a question is about (R39)
FREE = ["void job_free(job *j)", "{", "    if (!j)", "        return;", "    tree_free(j->tree);",
        "    index_free(j->base_index);", "}"]
COPY = ["int job_new(job **out, const opts *o)", "{", "    if (!o) {", "        defaults(j);", "    }",
        "    j->dir = strdup(o->dir);", "    CHECK(o->dir);", "}"]


def _asking(text, cites, connections=()):
    read = _read()
    ch = read.chapters[0]
    ch.snippets += [_snip("C2", "job.c", 100, COPY, [102, 103, 105, 106], label="job_new"),
                    _snip("C3", "job.c", 200, FREE, [204, 205], label="job_free")]
    ch.connections += connections
    ch.questions = [Question(text=text, checks=[], cites=cites)]
    got = _of(read).chapters[0].questions[0].cites
    return got and (got.path, got.side, got.line)


def test_a_question_goes_on_the_changed_line_that_has_what_it_names():
    assert _asking("Should a job release the `base_index` that the caller passed in?", ["C2", "C3"]) == ("job.c", "after", 205)
    assert _asking("Should `job_new` fail when copying `dir` fails?", ["C2"]) == ("job.c", "after", 105)
    assert _asking("Is `opts.dir` or `tree` kept by `job_free`?", ["C2", "C3"]) == ("job.c", "after", 204)       # the rarer name


def test_a_question_that_names_nothing_goes_where_its_side_effect_is():
    wrong = Connection(cause="E9", place="L9", verdict="side_effect", text="If copying `dir` fails, the wrong pointer is tested.",
                       cites=["C2", "H1"])
    assert _asking("Should a failed copy stop the job?", ["C2", "H1"], [wrong]) == ("job.c", "after", 105)
    assert _asking("Should `job_new` stop?", ["C2", "L2"]) == ("b.c", "after", 22)        # a place, before a whole function
    assert _asking("Right?", ["C1"]) == ("a.c", "after", 4)                               # what the side effect there comes from


# ------------------------------------------------------------------ the functions of a file (R41)
def test_the_read_says_which_lines_the_known_functions_of_a_changed_file_have(server):  # noqa: F811
    at = {f["name"]: f for f in _seen(server)["files"]["driver/uart.c"]["functions"]}
    text = server.owner.get("/api/reviews/1/file", params={"path": "//fixture/driver/uart.c"}).json()["after"].split("\n")
    send = at["uart_send"]
    assert send["side"] == "after" and "uart_send(" in "".join(text[send["first"] - 1:send["first"] + 1])
    assert text[send["last"] - 1].startswith("}")
    assert _seen(server)["files"]["app/main.c"]["functions"] == []                        # no changelist touches it


# ------------------------------------------------------------------ a question to a second author
def test_a_second_author_is_asked_what_the_first_was_asked_above():
    cls = [BatchCl(cl=11, part=True, author_text="t"), BatchCl(cl=12, author_text="u")]
    read = _read(batches=[Batch(id="B1", title="a", parts=["P1"], files=["a.c"], cls=cls[:1]),
                          Batch(id="B2", title="b", parts=["P2", "P3"], files=["a.c"], cls=cls)],
                 chapters=[Chapter(batch="B1"), Chapter(batch="B2")],
                 reasons=[ClReasons(cl=11, parts=["P1", "P2"], questions=[Ask(text=ASKED, about="trigger")]),
                          ClReasons(cl=12, parts=["P3"], questions=[Ask(text=ASKED, about="trigger")])])
    one, two = (ch.why.open for ch in _of(read).chapters)
    assert [a.text for g in one for a in g.asked] == [ASKED]
    assert [a.text for g in two for a in g.asked] == [ASKED] and [n for g in two for n in g.asked_in] == [1]


# ------------------------------------------------------------------ rows that aren't alike
def _also(*texts, kind="result"):
    read = _read()
    read.chapters[0].also = [Also(check=f"k{i}", kind=kind, text=t, path="z.c", line=i) for i, t in enumerate(texts)]
    v = _of(read)
    return v.chapters[0].also, [r.text for r in v.checklist if r.kind == "also"]


def test_a_row_with_another_handling_is_no_part_of_the_line_and_is_seen():
    odd = "`boot` compares the result of `send` only with `0`; it can now return `-2`"
    some = [f"`f{i}` ignores the result of `log`, which can now return `-1`" for i in range(5)]
    groups, listed = _also(*some, odd)
    line = "5 places ignore the result of `log`, which can now return `-1`."
    assert sorted(listed) == sorted([line, odd])
    seen = [r.text for g in groups for r in g.rows[:g.shown]]
    assert odd in seen
    [alike] = [g for g in groups if g.text]
    assert odd not in [r.text for r in alike.rows] and len({r.at for g in groups for r in g.rows}) == 6


def test_few_rows_that_are_not_alike_all_stand_in_sight_the_odd_one_first():
    odd = "`boot` compares the result of `send` only with `0`; it can now return `-2`"
    some = [f"`f{i}` ignores the result of `log`, which can now return `-1`" for i in range(4)]
    [group], listed = _also(*some, odd)
    assert ([r.text for r in group.rows], group.shown, group.text) == ([odd, *some], 5, "") and len(listed) == 5
    [group], _ = _also(*(f"`f{i}` compares the result of `send` only with `{i}`; it can now return `-2`" for i in range(6)))
    assert group.shown == 6
    [group], _ = _also(*(f"`f{i}` compares the result of `send` only with `{i % 10}`; it can now return `-2`" for i in range(12)))
    assert group.shown == 8 and [r.text[2] for r in group.rows[:8]] == list("23456789") and group.text == ""


def test_a_line_for_many_functions_names_two_and_counts_the_rest():
    _, listed = _also(*(f"`f{i}` calls `g{i}` and was not updated for its new signature" for i in range(6)), kind="caller")
    assert listed == ["6 places call `g0`, `g1` and 4 more functions and weren't updated for their new signatures."]
    _, listed = _also(*(f"`f{i}` ignores the result of `g{i % 3}`, which can now return `-{i}`" for i in range(6)))
    assert listed == ["6 places ignore the results of `g0`, `g1` and 1 more function."]
    _, listed = _also(*(f"`f{i}` compares the result of `g` only with `0`; it can now return `-2`" for i in range(5)))
    assert listed == ["5 places compare the result of `g` only with `0`; it can now return `-2`."]


def test_readers_that_may_read_another_object_are_one_line_with_a_fold():
    read = _read()
    read.chapters[0].also = _readers(5)
    [group] = _of(read).chapters[0].also
    assert group.text.endswith("some may read another object's.") and group.shown == 0


# ------------------------------------------------------------------ words
@pytest.mark.parametrize("notes", [
    ["3 places that use `args`", "5 places that use `arg`"], ["1 use of `buses`", "2 uses of `buse`"]])
def test_code_in_a_note_keeps_its_letters(notes):
    read = _read()
    read.chapters[0].left_out = notes
    assert _of(read).chapters[0].left_out == notes


SAID = "Gate the flag on shared builds, leaving shared and executable builds unchanged."


def _claimed(quote, text):
    read = _read()
    read.batches[0].cls[0].author_text = text
    read.chapters[0].disputes = [Dispute(quote=quote, text="They change.")]
    read.chapters[0].why = [_why("trigger", "", quote)]
    v = _of(read)
    return v.chapters[0].why.disputes[0].quote, v.chapters[0].why.reasons[0].quote, v.batches[0].why


def test_a_claim_is_quoted_with_its_whole_sentence_unless_that_is_long():
    text = f"build: flags\n\nIt was slow. {SAID.replace('leaving', 'leaving' + chr(10))} Nothing else.\n"
    said, reason, line = _claimed("and executable builds unchanged.", text)
    assert (said, reason, line) == (SAID.removesuffix("."), SAID, f"Why (CL 7): “{SAID}”")
    assert _claimed("the limit applies here", "x: y\n\nSee e.g. the limit applies here.")[0] == "See e.g. the limit applies here"
    long = "The build " + "is slow and " * 20 + "keeps executable builds unchanged."
    said, reason, line = _claimed("keeps executable builds unchanged.", f"x: y\n\n{long}")
    assert said == "... keeps executable builds unchanged" and line == "Why (CL 7): “... keeps executable builds unchanged.”"
    assert _claimed(long, f"x: y\n\n{long}")[0] == long.removesuffix(".")
    assert _claimed("nobody wrote this", "x: y")[0] == "nobody wrote this"


@pytest.mark.parametrize("some", [". ", "e.g. ", "so. ", "(a. ", "J. ", "1. ", ".", "`a. ", "” a. "])
def test_an_odd_description_holds_nothing_up(some):
    start = time.monotonic()
    said, *_ = _claimed("the limit applies", "x: y\n\n" + "so " + some * 6400 + "and the limit applies")
    assert said.endswith("the limit applies") and time.monotonic() - start < 1            # was 2 to 17 s


def test_the_places_left_say_how_they_are_unlike_those_above():
    def title(*others):
        read = _read()
        ch = read.chapters[0]
        ch.more = [m for m in ch.more if not m.differs]
        ch.places += [_place(f"L{i}", 70 + i, 0, "x()").model_copy(update={"about": about}) for i, about in enumerate(others, 10)]
        ch.more.insert(0, More(differs=True, places=[f"L{i}" for i in range(10, 10 + len(others))]))
        return _of(read).chapters[0].groups[1].title
    assert title("N1") == "1 more place, which uses the same changed code in another way"
    assert title("N1", "N1") == "2 more places, which use the same changed code in another way"
    assert title("N7") == "1 more place, reached by another change in this batch"
    assert title("N7", "N8", "N8") == "3 more places, reached by other changes in this batch"
    assert title("N7", "N1", "N1") == ("3 more places: 1 reached by another change in this batch, "
                                       "2 that use the same changed code in another way")


@pytest.mark.parametrize(("title", "said"), [
    ("old.h: 1 change(s) reach 645 TU(s)", "old.h: 1 change reaches 645 files that include it"),
    ("old.h: 2 change(s) reach 1 TU(s)", "old.h: 2 changes reach 1 file that includes it")])
def test_how_far_a_header_reaches_is_told_in_files(server, title, said):  # noqa: F811
    server.store.put_findings(1, [f for f in server.store.list_findings(1) if f.kind != "header_fanout"] + [_fan_out(title=title)])
    [row] = _seen(server)["unjudged"]
    assert row["text"] == said and f"- Not judged: {said} (include/old.h)" in _posted(server)
    assert next(f.title for f in server.store.list_findings(1) if f.id == "F90") == title


# ------------------------------------------------------------------ the reasons step (R38)
def test_a_reason_that_is_only_long_is_not_asked_for_again():
    long = {**HANG, "text": "A customer reported that version 1.9.1 hangs " + "when a line is longer than 64 bytes " * 4 + "."}
    found, notes, llm = _find(_answer(cl10={"reasons": [long]}))
    assert found[10].reasons[0].text == long["text"] and len(llm.asked) == 1 and notes == []
    wrong = {**HANG, "text": "A customer simply reported that version 1.9.1 hangs."}
    _, _, llm = _find(_answer(cl10={"reasons": [long, wrong]}))
    assert len(llm.asked) == 2 and "30 words" in llm.asked[1] and "simply" in llm.asked[1]
