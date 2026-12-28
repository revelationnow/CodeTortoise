"""The guided read as data for a page (spec 2026-12-24-guided-read §5.1, §5.3), shared with its report."""
import re

import pytest
from fastapi.testclient import TestClient
from helpers import make_app
from scripted_llm import READ_TITLES, read_answer, read_step
from test_guided_build import _read as built
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_making import Inline
from test_guided_pins import READS, _disputed, _only, _stray, _unsure
from test_guided_report import ASK_7, EVIL, HANG, LOST_IT, _asks, _evil, _explained, _expr, _place, _read, _snip, _unconnected_read
from test_scene_ideas import idea

from codetortoise import linediff
from codetortoise.guided.blobs import BLOB, SCENES, STATE
from codetortoise.guided.drawing import troubles
from codetortoise.guided.making import after_restart, state_of
from codetortoise.guided.model import Batch, BatchCl, Chapter, ClReasons, GuidedRead, More
from codetortoise.guided.parts import Run
from codetortoise.guided.scenes import ChapterScene
from codetortoise.guided.shapes import ReadView
from codetortoise.guided.slides import People, slides
from codetortoise.guided.view import NO_REASON, view
from codetortoise.llm.client import LlmError
from codetortoise.scenes.model import Scene

HELD = {"check", "checks", "key"}      # fields of keys, which are for the program and not for the reader


def _of(read, scenes=()):
    return view(read, list(scenes))


def _marked(rows):
    """The highlighted text and its number, cut as a browser cuts a string: by UTF-16 units."""
    return [(r.text.encode("utf-16-le")[m.from_ * 2:m.to * 2].decode("utf-16-le"), m.n) for r in rows for m in r.marks]


def _places(ch):
    return [p for g in ch.groups for s in g.sets for p in s.places]


def _blocks(ch):
    """Every block of code in a chapter."""
    return [*(c for g in ch.groups for c in g.code), *_places(ch), *(c for d in ch.why.disputes for c in d.code)]


def _texts(x, under=""):
    """Every string of the data that a reader may see, with the field it stands in; code apart."""
    if isinstance(x, str):
        yield under, x
    elif isinstance(x, dict):
        for k, v in x.items():
            named = k == "title" and "changelists" in x         # by a model or an author; a fold's title is ours
            if k not in HELD | {"rows", "scene"} and not named or k == "rows" and v and "mark" not in v[0]:
                yield from _texts(v, k)
    elif isinstance(x, list):
        for v in x:
            yield from _texts(v, under)


@pytest.fixture
def demo(open_):  # noqa: F811
    svc = open_()
    svc.read = built(svc)
    svc.view = _of(svc.read)
    return svc


# ------------------------------------------------------------------ the demo's changelists 101 to 105
def test_the_batches_stand_in_order_with_their_rows(demo):
    v = demo.view
    assert (v.headline, v.count) == (demo.read.headline, "Five changelists, in four batches")
    assert [(b.n, b.title) for b in v.batches] == list(enumerate(READ_TITLES, 1))
    first, second, *_, last = v.batches
    assert [(c.cl, c.part, c.elsewhere) for c in first.changelists] == [(101, False, [])]
    assert [(c.cl, c.part, c.elsewhere) for c in second.changelists] == [(103, False, []), (104, True, [4]), (105, False, [])]
    assert [(c.cl, c.part, c.elsewhere) for c in last.changelists] == [(104, True, [2])]
    assert first.changelists[0].author_text == "uart: count tx stats and report overflow"
    assert first.files == ["driver/uart.c"] and second.files == ["service/logger.c", "service/logger.h"]
    assert first.reach == "Reaches 4 functions that it leaves unchanged"
    assert [(c.n, c.key, c.title) for c in v.chapters] == [(b.n, b.key, b.title) for b in v.batches]
    assert [(s.name, s.batches) for s in v.systems] == [("app", []), ("service", [2]), ("driver", [1, 3]), ("hal", [3])]


def test_the_first_batch_marks_an_effect_and_where_it_arrives_with_one_number(demo):
    ch = demo.view.chapters[0]
    one, unlike = ch.groups
    [code], [open_places] = one.code, one.sets
    assert (one.title, code.label, code.path, code.cls) == ("", "uart_send", "driver/uart.c", [101])
    assert _marked(code.rows) == [("*err += 1", 2), ("return -2", 1)]
    assert [(p.label, p.verdict, p.effect.n, _marked(p.rows)) for p in open_places.places] == [
        ("logger_write", "copes", 1, [("uart_send(lg->uart, msg, len)", 1)]),
        ("logger_flush", "ignores", 1, [('uart_send(lg->uart, "\\n", 1)', 1)]),
        ("main", "side_effect", 2, [("uart_errors(&g_uart)", 2)])]
    assert open_places.places[0].effect.text == "`return -2` when `len > 64`" and open_places.places[2].via == "uart_errors"
    assert open_places.places[1].others == [2] and {r.mark for r in open_places.places[1].rows} == {"", "other"}
    assert (unlike.title, unlike.code) == ("1 more place, which uses the same changed code in another way", [])
    assert [(p.label, p.how, p.verdict) for p in unlike.sets[0].places] == [("uart_errors", "reads it", None)]


def _unexplained(system, user):
    """No chapter gets an answer."""
    return LlmError("no answer") if read_step(user) in READ_TITLES else read_answer(system, user)


@pytest.mark.parametrize("answer", [read_answer, _unexplained])
def test_every_open_check_is_shown_and_no_confirm_check(open_, answer):  # noqa: F811
    svc = open_(answer)
    checks = [k for k in svc.store.get_blob(1, "reading")["checks"] if k["kind"] != "cleared"]
    unjudged = next(k for k in checks if k["kind"] == "confirm")
    found = svc.store.list_findings(1)
    twin = next(f for f in found if f.id == unjudged["finding"]).model_copy(update={"id": "F99", "verdict": "needs_review"})
    svc.store.put_findings(1, [*found, twin])
    reading = svc.store.get_blob(1, "reading")
    reading["checks"].append({**unjudged, "key": "confirm|judged", "finding": "F99"})        # a model judged this one Confirm
    gone = {**unjudged, "kind": "untested", "finding": None, "node": "N404", "function": "gone"}      # as stored before R13
    impact = svc.store.get_blob(1, "impact")
    impact["nodes"]["N404"] = {"id": "N404", "key": "c:@F@gone", "label": "gone", "status": "removed"}
    svc.store.put_blob(1, "impact", impact)
    tests = [gone | {"key": f"untested|driver/uart.c|{name}|{name}", "text": f"No test calls `{name}`", "node": node}
             for name, node in (("gone", "N404"), ("uart_send", unjudged["node"]))]
    reading["checks"] += tests
    checks += tests
    svc.store.put_blob(1, "reading", reading)
    v = _of(built(svc))
    of_places = {k for ch in v.chapters for p in _places(ch) for k in p.checks}
    of_questions = {k for ch in v.chapters for q in ch.questions for k in q.checks}
    alone = [r.check for ch in v.chapters for a in ch.also for r in a.rows]
    alone += [k for ch in v.chapters for u in ch.unknown for k in u.checks]
    alone += [r.check for ch in v.chapters if ch.untested for r in ch.untested.rows]
    assert v.chapters[0].untested.text == "No test calls these directly: `gone`, `uart_send`."
    assert len(alone) == len(set(alone)) and not set(alone) & (of_places | of_questions)
    assert {*alone, *of_places, *of_questions} == {k["key"] for k in checks} and "confirm|judged" not in v.model_dump_json()
    assert bool(of_places) == bool(of_questions) == (answer is read_answer)
    assert any(a.label == "Not judged" for ch in v.chapters for a in ch.also)
    _plain(v)


def test_every_changed_line_is_in_one_chapters_changes(demo):
    shown = []
    for ch in demo.view.chapters:
        assert ch.added == sum(r.mark == "add" for f in ch.changes for h in f.hunks for r in h.rows)
        assert ch.removed == sum(r.mark == "del" for f in ch.changes for h in f.hunks for r in h.rows)
        shown += [(f.path, r.mark, r.old or r.new, r.text, r.cl, h.cl) for f in ch.changes for h in f.hunks for r in h.rows]
    assert sorted(shown) == sorted((r.path, "add" if r.side == "after" else "del", r.first + i, t, r.cl, r.cl)
                                   for r in demo.read.runs for i, t in enumerate(r.rows))
    assert demo.view.stray == [] and [f.also for f in demo.view.chapters[1].changes] == [[], []]


def test_each_line_of_code_has_its_numbers_in_both_files(demo):
    files = demo.store.get_blob(1, "changeset")["files"]
    seen = 0
    for ch in demo.view.chapters:
        for b in _blocks(ch):
            f = next((f for f in files if f["local"].endswith("/" + b.path)), None)
            for r in b.rows:
                assert (r.old is None, r.new is None) == (r.mark in ("add", "other"), r.mark == "del")
                if f is None:
                    assert r.old == r.new
                    continue
                for n, side in ((r.old, "before"), (r.new, "after")):
                    assert n is None or linediff.lines(f[side])[n - 1] == r.text
                seen += r.mark == "" and r.old != r.new
    assert seen


def test_the_view_of_the_demo_goes_over_the_wire_and_back(demo):
    raw = demo.view.model_dump_json(by_alias=True)
    assert ReadView.model_validate_json(raw) == demo.view and '"from":' in raw and "from_" not in raw


# ------------------------------------------------------------------ the edges
def test_one_batch_with_nothing_around_it_has_nothing_empty():
    for side, mark in (("after", "add"), ("before", "del")):
        v = _of(_only(side))
        [b], [ch] = v.batches, v.chapters
        assert v.count == "One changelist, in one batch" and b.changelists[0].elsewhere == []
        assert (ch.source, ch.groups, ch.also, ch.questions, ch.unknown, ch.untested) == ("none", [], [], [], [], None)
        assert (ch.issue, ch.solution, ch.scene) == (None, None, None) and (v.systems, v.passes, v.stray) == ([], [], [])
        [f] = ch.changes
        assert [h.cl for h in f.hunks] == [7] and {r.mark for r in f.hunks[0].rows} == {mark}
        assert (ch.added, ch.removed) == ((8, 0) if side == "after" else (0, 8))


def test_a_deleted_file_is_shown_as_it_was():
    read = _only("before")
    read.chapters = [Chapter(batch="B1", snippets=[_snip("C1", "a.c", 1, read.runs[0].rows, range(1, 9), side="before")],
                             causes=READS["removed"]().chapters[0].causes, places=[_place("L1", 9, 4, "gone()")],
                             connections=READS["removed"]().chapters[0].connections)]
    read.chapters[0].causes[0].at = _expr("a.c", 1, 0, "int send(int n)")
    code = _of(read).chapters[0].groups[0].code[0]
    assert code.side == "before" and [(r.old, r.new) for r in code.rows] == [(n, None) for n in range(1, 9)]


def test_a_batch_whose_reason_nobody_gives_says_so():
    none = [ClReasons(cl=7, questions=[ASK_7]), ClReasons(cl=8, reasons=[LOST_IT])]
    v = _of(_explained([], none))
    assert v.batches[0].why == "" and v.why == "No changelist says why it was made."       # said once, for all
    assert [g.text for g in v.chapters[0].why.open] == [NO_REASON]
    assert _of(_explained([HANG], none)).batches[0].why == "Why (CL 7): A customer reported a hang."


def test_a_batch_whose_reason_is_not_known_to_be_missing_does_not_say_so():
    said = _of(_unsure()).batches[0].why
    assert said == "CL 7's description may give a reason, but it couldn't be confirmed. CL 8: no reason given."
    assert _of(_explained([], [])).batches[0].why == ""     # nobody looked
    by_owner = [ClReasons(cl=c, told_by_owner=True) for c in (7, 8)]
    assert _of(_explained([], by_owner)).batches[0].why == ""


def test_the_reasons_come_with_their_quotes_and_what_is_not_said():
    why = _of(READS["reasons"]()).chapters[0].why
    assert [(r.told, r.text, r.quote, r.cl, r.source) for r in why.reasons] == [
        ("What triggered it", "A customer reported a hang.", "its exact words", 7, "description"),
        ("Who noticed", "A customer noticed it.", "a customer noticed the hang", 7, "description"),
        ("What went wrong before", "The end of the line was lost.", "lines vanished", 8, "code")]
    assert [(g.text, [q.text for q in g.asked]) for g in why.open] == [("CL 8: no reason given.", ["Who asked for `two`?"])]


def test_words_the_code_contradicts_come_as_a_question_with_the_code():
    one, two = _of(_disputed()).chapters[0].why.disputes
    assert (one.quote, one.text, one.asks) == ("keeps `it`", "`reply` sets it to 0.", "Is the message still right?")
    assert [(c.path, c.line, [r.text for r in c.rows]) for c in one.code] == [
        ("far/z.c", 40, ["    b->tag = 0;"]), ("far/z.c", 90, ["}"])]
    assert [c.path for c in two.code] == ["a.c", "b.c"]


def test_highlights_are_counted_as_a_browser_counts():
    ch = _of(READS["wide"]()).chapters[0]
    [place, _] = _places(ch)
    assert _marked(place.rows) == [("send(n)", 1)] and place.missing == ""
    assert _marked(ch.groups[0].code[0].rows) == [("return n++;", 1), ("n++", 2)]


def test_what_is_not_found_in_the_code_is_told_and_not_marked():
    ch = _of(READS["not_there"]()).chapters[0]
    code = ch.groups[0].code[0]
    assert code.rows == [] and [(e.n, e.text) for e in code.missing] == [(1, "`return -2;` in a.c, line 99")]
    first, gone, _ = _places(ch)
    assert _marked(first.rows) == [] and first.missing == "`send(n)` in b.c, line 9"
    assert (gone.label, gone.path, gone.rows) == ("A place not shown", "", [])


def test_a_long_function_says_what_can_be_folded():
    [code] = _of(READS["long"]()).chapters[0].groups[0].code
    assert [(f.first, f.last, f.text) for f in code.folds] == [(5, 62, "57 more lines, 43 of them changed")]
    assert _marked(code.rows) == [("return -2;", 1)]


def test_places_without_a_connection_stand_beside_the_effects_they_meet():
    first, other = _of(_unconnected_read(5)).chapters[0].groups
    [five] = first.sets
    assert (first.title, five.shown, len(five.places)) == ("", 0, 5)      # nobody said a word about them: none is open
    assert five.folded == "5 places use it; nothing was said about them" and _marked(first.code[0].rows) == [("return -2;", 1)]
    assert [(e.n, e.text) for e in five.meets] == [(1, "`return -2;`")]
    assert other.title == "1 place that uses `errors += 1`" and _marked(other.code[0].rows) == [("errors += 1", 2)]


def test_places_nothing_was_said_about_fold_by_what_they_use_with_an_unlike_one_first():
    read = _unconnected_read(5)
    ch = read.chapters[0]
    ch.more = [More(differs=False, places=["L1", "L2", "L4", "L5"]), More(differs=True, places=["L3"])]
    first, *rest = _of(read).chapters[0].groups
    assert [p.label for p in first.sets[0].places] == ["user3", "user1", "user2", "user4", "user5"] and len(first.sets) == 1
    assert all(p.verdict is None for g in (first, *rest) for s in g.sets for p in s.places)
    ch.more = [More(differs=False, places=["L1"])]
    assert _of(read).chapters[0].groups[0].sets[0].folded == "1 place uses it; nothing was said about it"
    ch.causes = []                                         # what they use isn't known: the changed code is shown all the same
    [only] = _of(read).chapters[0].groups
    assert only.sets[0].folded == "1 place may use the change; nothing was said about it"
    assert [c.label for c in only.code] == ["send"] and _marked(only.code[0].rows) == []


def test_places_left_by_a_model_are_told_in_plain_words():
    titles = [g.title for g in _of(_read()).chapters[0].groups]
    assert titles == ["", "1 more place, which uses the same changed code in another way", "2 more like this"]
    titles = [g.title for g in view(_read(), [], report=True).chapters[0].groups]
    assert titles == ["", "1 more, used differently", "2 more like this"]


# ------------------------------------------------------------------ the opening's rows
def test_a_batchs_row_says_its_first_side_effect(demo):
    first, *others = demo.view.batches
    assert (first.risk.kind, first.risk.text, first.risk.more) == (
        "side_effect", "A refused write now makes the program exit with an error.", 0)
    [there] = [p for p in _places(demo.view.chapters[0]) if p.at == first.risk.at]
    assert there.label == "main" and [b.risk for b in others] == [None, None, None]
    read = _read()
    for c in read.chapters[0].connections:
        c.verdict = "side_effect"
    risk = _of(read).batches[0].risk
    assert (risk.text, risk.more) == ("It drops the line.", 2)


def test_a_batch_without_a_side_effect_says_how_many_questions_there_are():
    read = _read()
    ch = read.chapters[0]
    ch.connections = [c for c in ch.connections if c.verdict != "side_effect"]
    v = _of(read)
    risk, [q] = v.batches[0].risk, v.chapters[0].questions
    assert (risk.kind, risk.text, risk.more, risk.at) == ("question", "1 question to settle", 0, q.at)
    ch.points.append(_asks("And two?"))
    v = _of(read)
    assert v.batches[0].risk.text == "2 questions to settle"
    assert [q.at for q in v.chapters[0].questions] == ["question-1", "question-2"]
    ch.points = []
    assert _of(read).batches[0].risk is None


def test_only_a_batch_without_a_reason_says_so_where_another_has_one():
    none = ClReasons(cl=7, questions=[ASK_7]), ClReasons(cl=8)
    read = _explained([HANG], list(none))
    read.chapters[1].why = []
    v = _of(read)
    assert (v.why, [b.why for b in v.batches]) == ("", ["Why (CL 7): A customer reported a hang.", NO_REASON])
    v = _of(_unsure())                                     # it may give one: nobody can say that none does
    assert v.why == "" and "couldn't be confirmed" in v.batches[0].why
    assert _of(_explained([], [])).why == ""               # nobody looked


def test_nothing_of_the_read_goes_missing():
    v = _of(_stray())
    assert [(f.path, [r.text for h in f.hunks for r in h.rows]) for f in v.stray] == [("z.c", ["stray_line();"])]
    assert [c.left_out for c in v.unlisted] == [["9 more callers"]] and v.chapters[0].gone == 1
    assert [p.label for s in v.chapters[0].loose for p in s.places] == ["forgotten"]


@pytest.mark.parametrize("name", [n for n in READS if n != "evil"])
def test_no_text_holds_an_id_or_a_word_only_we_use(name):
    _plain(_of(READS[name]()))


def test_the_demos_texts_hold_no_id(demo):
    _plain(demo.view)


def _plain(v):
    for field, text in _texts(v.model_dump()):
        assert not re.search(r"\b[A-Z]\d+\b", text), (field, text)
        assert not re.search(r"\b(threads?|stor(y|ies)|pieces?|flows?|parts?)\b", text, re.I), (field, text)


@pytest.mark.parametrize("note, told", [
    ("chapter B2: big: no answer; it has no explanation", "Batch 2 could not be explained."),
    ("chapter B9: unreachable; it has no explanation", "A batch that isn't listed could not be explained."),
    ("chapter B1: H100 driver timeout on B2; it has no explanation", "Batch 1 could not be explained."),
    ("opening: fake: unreachable; small: bad JSON; the first batch's title stands for the headline",
     "The opening could not be written; the first batch's title stands for the headline."),
    ("reasons: big can't be reached; nobody looked why the changes were made", "Nobody looked why the changes were made."),
    ("reasons: big: x; what was found couldn't be checked, so none of it is shown",
     "The reasons that were found couldn't be checked, so none of them is shown."),
    ("chapter B1: asked again: unreachable; the first answer's valid parts stand",
     "Batch 1 was not written anew; what was right in the first answer stands."),
    ("batches: AI budget: none left; the first answer stands", "The batches were not made anew; the first answer stands."),
    ("opening: big: unreachable; small wrote the opening", "The opening was written by another model than the first."),
    ("chapter B1: big: unreachable; small explained the batch on a fresh try",
     "Batch 1 was explained by another model than the first."),
    ("AI budget: 3 of 3 used; no explanation for B1, B2, the opening",
     "Nothing more could be asked, so there is no explanation for batch 1, batch 2, the opening."),
    ("chapter B1: left out of the answer: connection 4: it cites L9, which isn't listed",
     "batch 1: some of the answer was left out"),
    ("batches: problems in the answer used: P3 is in no batch", "batches: some of the answer had problems"),
    ('reasons: CL 7, trigger, left out: "fixes B2 stepping": R4 says nothing of it',
     'reasons: CL 7, trigger, left out: "fixes B2 stepping"'),
    ("these files may have changed: src/B1.c, B2.h", "these files may have changed: src/B1.c, B2.h")])
def test_a_note_is_told_without_ids_or_the_servers_words(note, told):
    v = _of(_read(notes=[note]))
    assert v.notes == [told]


LOOKED = [f'chapter B1: {what}: "it leaks {k}": Line 18 says "otherwise".' for k, what in enumerate([
    "the batch's title gave way to another", "a point is left out", "the issue lost a sentence", "a point is to check, not to fix",
    "what isn't known stays as it was", "what isn't known stays as it was", "a point's question gave way to another"])]


@pytest.mark.parametrize("notes, told", [
    (LOOKED, ["batch 1: a second look replaced 2 texts", "batch 1: a second look took out 2 texts",
              "batch 1: a second look found no proof for 1 text", "batch 1: a second look said nothing of 2 texts"]),
    ([LOOKED[1], "opening: x: 1 answer", LOOKED[2].replace("B1", "B2"), LOOKED[2]],
     ["batch 1: a second look took out 2 texts", "opening: x: 1 answer", "batch 2: a second look took out 1 text"]),
    (["second look: big: it leaks; nobody checked the issues, solutions and points"],
     ["Nobody checked the issues, solutions and points."]),
    (["second look at B1, B2: big: it leaks; nobody checked the issues, solutions and points"],
     ["Nobody checked the issues, solutions and points of batch 1, batch 2."]),
    (["second look at B2: asked again: it leaks; the first answer's verdicts stand"],
     ["The second look at batch 2 was not finished; what it said first stands."]),
    (["reasons: asked again: it leaks; the first answer's verdicts stand"],
     ["The check of the reasons was not finished; what it said first stands."]),
    (["second look: big: it leaks; small checked what was written"],
     ["The second look was made by another model than the first."])])
def test_a_note_on_the_second_look_says_what_happened_and_to_how_many_texts(notes, told):
    """The texts and what the look says of them are in `taken_out` and `dropped`, which no reviewer gets."""
    read = _read(notes=notes)
    assert _of(read).notes == told == slides(read, [], "creator", People()).notes


def test_what_a_server_said_is_for_the_owner():
    read = _read(notes=["chapter B2: big: no answer; it has no explanation", "opening: big: unreachable; small wrote the opening",
                        "reasons: CL 7: 2 of 9 reasons are left out, to keep the list short"])
    assert troubles(read) == ["batch 2: big: no answer; it has no explanation"]


def test_text_stays_text():
    v = _of(_evil())
    assert v.headline == EVIL and v.chapters[0].title == EVIL


# ------------------------------------------------------------------ the key
def _keys(read, scenes=()):
    return [c.key for c in _of(read, scenes).chapters]


def _scene(batch, name="One", **more):
    return ChapterScene(batch=batch, key=f"scene-{batch}", scene=Scene.model_validate(idea(name)),
                        rows=[{"excerpt": 0, "old": None, "new": 1, "text": "x"}], **more)


def test_a_chapter_is_found_again_in_a_read_made_anew():
    was = _keys(_read())
    read = _read(headline="Other", notes=["x"], calls=9)
    for ch, b, name in zip(read.chapters, read.batches, ("B7", "B8"), strict=True):
        ch.batch = b.id = name
        b.parts = [p + "9" for p in b.parts]
    for r in read.runs:
        r.part, r.first, r.last = r.part + "9", r.first + 5, r.last + 5
    read.batches.reverse()
    ch = read.chapters[0]
    for e in (*ch.causes, *ch.places):
        e.node, e.at.line, e.at.end_line = "N77", e.at.line + 5, e.at.end_line + 5
    for s in ch.snippets:
        s.first, s.changed, s.others = s.first + 5, [n + 5 for n in s.changed], [n + 5 for n in s.others]
    assert _keys(read, [_scene("B7")]) == was[::-1] and len(set(was)) == 2
    read.chapters[0].solution.what = "Something else."
    assert _keys(read)[1] != was[0]


# ------------------------------------------------------------------ scenes
def test_a_chapter_has_its_scene():
    v = _of(_read(), [ChapterScene(batch="B2", key="k", none_because="It changes a name."), _scene("B1", "Two")])
    one, two = v.chapters
    assert one.scene.scene.name == "Two" and [r.text for r in one.scene.rows] == ["x"] and one.none_because == ""
    assert two.scene is None and two.none_because == "It changes a name."
    assert all(c.scene is None and c.none_because == "" for c in _of(_read()).chapters)


def test_a_scene_for_a_point_is_served_to_nobody():
    """It tells what its creator has to repair."""
    point = _scene("B1", "What still goes wrong", point="point-1")
    none = ChapterScene(batch="B2", point="point-2", key="k", none_because="It never happens.")
    for scenes in ([point, none], [_scene("B1"), point, none], [point, none, _scene("B1")]):
        v = _of(_read(), scenes)
        assert "still goes wrong" not in v.model_dump_json() and "never happens" not in v.model_dump_json()
        assert bool(v.chapters[0].scene) == (len(scenes) == 3)


# ------------------------------------------------------------------ the route
def test_the_read_is_served_whenever_there_is_one(open_):  # noqa: F811
    svc = open_()
    c = TestClient(make_app(svc, Inline(svc)))
    assert c.get("/api/reviews/1/guided").status_code == 401
    assert c.post("/api/login", json={"user": "reader", "password": "x"}).status_code == 200
    assert c.get("/api/reviews/1/guided").status_code == 404 and c.get("/api/reviews/99/guided").status_code == 404
    read = built(svc)
    assert GuidedRead.model_validate(svc.store.get_blob(1, BLOB)) == read
    got = c.get("/api/reviews/1/guided")
    assert got.status_code == 200
    served = got.json()                                    # what the route adds to it is in test_guided_settling
    served["checklist"] = [r for r in served["checklist"] if r["kind"] != "unjudged"]
    assert {**served, "files": {}, "unjudged": []} == _of(read).model_dump(mode="json", by_alias=True)
    svc.store.put_blob(1, STATE, {"state": "making", "key": "k"})             # a retry keeps the read there is
    assert c.get("/api/reviews/1/guided").json() == got.json()
    svc.store.put_blob(1, SCENES, [_scene("B1")])
    assert c.get("/api/reviews/1/guided").json()["chapters"][0]["scene"]["scene"]["name"] == "One"
    svc.store.put_blob(1, "mode", "changes")
    assert c.get("/api/reviews/1/guided").status_code == 404


def _client(svc, user="reader"):
    c = TestClient(make_app(svc, Inline(svc)))
    assert c.post("/api/login", json={"user": user, "password": "x"}).status_code == 200
    return c


def test_a_scene_that_cannot_be_read_costs_only_itself(open_, caplog):  # noqa: F811
    svc = open_()
    built(svc)
    good = _scene("B2").model_dump(mode="json")
    unknown, short = _scene("B1").model_dump(mode="json"), _scene("B3").model_dump(mode="json")
    unknown["scene"]["layout"]["kind"] = "spiral"
    del short["key"]
    svc.store.put_blob(1, SCENES, [unknown, good, short, None])
    got = _client(svc).get("/api/reviews/1/guided")
    assert got.status_code == 200
    assert [ch["scene"] and ch["scene"]["scene"]["name"] for ch in got.json()["chapters"]] == [None, "One", None, None]
    assert sum("stored scene" in r.getMessage() and "review 1" in r.getMessage() for r in caplog.records) == 3
    assert _client(svc, "owner").post("/api/reviews/1/guided").status_code == 202              # nor does it stand in a retry's way


@pytest.mark.parametrize("broken", [{"version": 99}, {"version": 0}, {"batches": "none"}])
@pytest.mark.parametrize("state", ["ready", "failed", None])
def test_a_read_this_code_cannot_show_is_an_old_one(open_, broken, state):  # noqa: F811
    svc = open_()
    raw = built(svc).model_dump(mode="json")
    if state:
        svc.store.put_blob(1, STATE, {"state": state, "why": "no answer" if state == "failed" else "", "scenes": "ready"})
    c = _client(svc, "owner")
    assert c.get("/api/reviews/1").json()["guided"]["read"] is True
    svc.store.put_blob(1, BLOB, raw | broken)
    told = c.get("/api/reviews/1").json()["guided"]
    assert (told["read"], told["scenes"], told["state"]) == (False, "none", "failed" if state == "failed" else "old")
    got = c.get("/api/reviews/1/guided")
    assert got.status_code == 404 and got.json()["detail"] == "this review has no explanation that can be shown"
    assert c.post("/api/reviews/1/guided").status_code == 202
    assert c.get("/api/reviews/1/guided").status_code == 200 and c.get("/api/reviews/1").json()["guided"]["read"] is True


def test_a_retry_that_fails_over_an_old_read_says_why(open_):  # noqa: F811
    svc = open_()
    raw = built(svc).model_dump(mode="json")
    svc.store.put_blob(1, BLOB, raw | {"version": 99})
    after_restart(svc.store, [1])
    s = state_of(svc, 1)
    assert (s.state, s.read) == ("failed", False) and "interrupted by a restart" in s.why


def test_a_batch_of_many_changelists_names_the_batches_of_the_rest():
    batches = [Batch(id=f"B{i}", title="One", parts=[f"P{i}"], cls=[BatchCl(cl=7, part=True)]) for i in range(1, 4)]
    runs = [Run(path="a.c", side="after", first=i, last=i, cl=7, part=f"P{i}", rows=["x"]) for i in range(1, 4)]
    v = _of(_read(batches=batches, chapters=[], runs=runs))
    assert [b.changelists[0].elsewhere for b in v.batches] == [[2, 3], [1, 3], [1, 2]]
    assert [c.changes[0].also for c in v.chapters] == [[2, 3], [1, 3], [1, 2]]
