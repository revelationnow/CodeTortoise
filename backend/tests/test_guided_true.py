"""The text that reviewers read, held against the points (spec 2026-12-27-issue-then-solution §6): a sentence that a point
contradicts, or that claims more of a set than the code bears out, gives way to one that is true and tells of no finding. What
can't be put right stands when it is true, and the change's creator sees it at the point; what isn't so goes."""
import random
import re

import pytest
from scripted_llm import ScriptedLlm, agreed
from test_guided_chapters import _point, split, uart, words  # noqa: F401
from test_guided_points import FALSE, _chapter, _look, _rows, _saying

from codetortoise.guided.model import Dispute, First, Said, Topic
from codetortoise.llm.chapter_answer import RESTS, said_in
from codetortoise.llm.client import LlmError, LlmUnreachable
from codetortoise.llm.instead import hints
from codetortoise.llm.points import look_again
from codetortoise.llm.replies import Asker

ROWS = ("A write over 64 bytes returns `-2`.", "A refused write does no harm.", "All writes add to `tx`.")
HARM, ALL = ROWS[1:]
TRUE = "A refused write adds 1 to `errors`."
SHORT = "A write of up to 64 bytes adds to `tx`."
POINT = "One long line fails the whole program"


def _made(u, *rows, points=None, slot="solution", **kw):
    """A chapter whose solution says just this, or ROWS, and its facts."""
    ch, f = _chapter(u, points=[_point(u, **kw)] if points is None else points)
    rows = rows or ROWS
    setattr(ch, slot, Topic(title="Long writes are refused", what=" ".join(rows[:2]), hit=" ".join(rows[2:]), cites=["C2", "E2"]))
    return ch, f


def _instead(*entries, judge=agreed):
    """A look that says this too of the sentences with these words: (words, the points, what is to stand instead, its cites)."""
    def answer(user):
        out = judge(user)
        rows = _rows(user)
        out["against"] = [{"id": rows.get(start) or next(i for t, i in rows.items() if start in t), "points": points,
                           "instead": text, "cites": cites} for start, points, text, cites in entries]
        return out
    return answer


def _touches(ch):
    """What the creator is shown at each point: its title -> the sentences."""
    title = {p.key: p.title for p in ch.points}
    out = {}
    for t in ch.touches:
        out.setdefault(title[t.point], []).append(t.text)
    return out


# ------------------------------------------------------------------ what stands instead
def test_a_sentence_that_a_point_contradicts_gives_way_to_a_true_one(uart):  # noqa: F811
    ch, f = _made(uart)
    r = _look([(ch, f)], _instead((HARM, ["P1"], TRUE, ["E1"])))
    assert (ch.solution.what, ch.solution.hit) == (f"{ROWS[0]} {TRUE}", ALL)
    assert ch.solution.cites == ["C2", "E2", "E1"] and ch.lost == [] and ch.solution.title == "Long writes are refused"
    assert _touches(ch) == {POINT: [TRUE]}
    [out] = ch.taken_out
    assert (out.of, out.text, out.instead) == ("solution", HARM, TRUE)
    assert len(r.prompts) == 1 and any("gave way" in n and HARM in n for n in r.notes)


def test_a_false_all_gives_way_and_a_true_one_stays(uart):  # noqa: F811
    ch, f = _made(uart, points=[])
    _look([(ch, f)], _instead((ALL, [], SHORT, ["E3"])))
    assert words(ch.solution) == f"{ROWS[0]} {HARM} {SHORT}" and ch.touches == []
    ch, f = _made(uart, points=[])
    r = _look([(ch, f)], _instead())
    assert words(ch.solution) == " ".join(ROWS) and (ch.taken_out, ch.touches, r.notes) == ([], [], [])


def test_a_sentence_that_isnt_so_is_put_right_and_what_leans_on_it_stays(uart):  # noqa: F811
    rows = ("All writes add to `tx`.", "They go out byte by byte.", "Nothing else changes.")
    ch, f = _made(uart, *rows, points=[])
    judge = _saying(All_writes=FALSE, They_go={"alone": False})
    _look([(ch, f)], _instead((ALL, [], SHORT, ["E3"]), judge=judge))
    assert words(ch.solution) == " ".join([SHORT, *rows[1:]]) and ch.lost == []
    [out] = ch.taken_out
    assert (out.text, out.why, out.instead) == (ALL, "Line 18 says otherwise.", SHORT)


def test_a_title_gives_way_to_another(uart):  # noqa: F811
    for new, title in (("Writes over 64 bytes are refused", "Writes over 64 bytes are refused"),
                       ("Writes over 64 bytes are refused.", "Writes over 64 bytes are refused"),
                       ("Writes over 64 bytes are refused " + "and refused " * 4, "Long writes are refused"),
                       ("Are writes over 64 bytes refused?", "Long writes are refused")):
        ch, f = _made(uart)
        _look([(ch, f)], _instead(("Long writes are refused", ["P1"], new, ["E2"])))
        assert ch.solution.title == title and _touches(ch) == {POINT: [title]}


BAD = {                               # what a look gives, its cites, and what code has against it
    "it says what the point says": ("One long line makes the exit status nonzero.", ["E1"], "exit, lin, mak, nonzero"),
    "it hints at a problem": ("A refused write adds 1 to `errors`, but nothing resets that.", ["E1"], '"but" hints'),
    "it says what is missing": ("A refused write adds 1 to `errors` without a check.", ["E1"], '"without" hints'),
    "it judges": ("A refused write wrongly adds 1 to `errors`.", ["E1"], '"wrongly" hints'),
    "it asks": ("Does a refused write add 1 to `errors`?", ["E1"], "isn't 1 sentence"),
    "it is too long": ("A refused write adds 1 to `errors`" + " and to `errors`" * 14 + ".", ["E1"], "too long"),
    "it is two sentences": (f"{TRUE} It returns `-2`.", ["E1"], "isn't 1 sentence"),
    "it cites nothing": (TRUE, [], "cites nothing"),
    "it cites what isn't there": (TRUE, ["E9"], "cites nothing"),
    "it cites an open check": (TRUE, ["E1", "K1"], "cites nothing"),
    "it names what isn't shown": ("A refused write adds 1 to `uart_total`.", ["E1"], "names `uart_total`"),
    "it says all again": ("Every caller checks it.", ["E1"], '"Every caller"'),
    "it is the same": (HARM, ["E1"], "stands there already"),
    "it stands there already": (ROWS[0], ["E1"], "stands there already"),
    "it is empty": ("", [], "nothing to put in its place"),
}


@pytest.mark.parametrize("why", BAD)
def test_what_does_not_pass_is_left_out_and_a_true_sentence_stands_at_its_point(uart, why):  # noqa: F811
    ch, f = _made(uart)
    text, cites, told = BAD[why]
    r = _look([(ch, f)], _instead((HARM, ["P1"], text, cites)))
    assert words(ch.solution) == " ".join(ROWS) and ch.lost == [] and ch.solution.cites == ["C2", "E2"]
    assert _touches(ch) == {POINT: [HARM]} and ch.taken_out == ch.dropped == []
    [note] = r.notes
    assert note.startswith("chapter B1: the solution stands, though a point goes against it: ") and told in note


@pytest.mark.parametrize("why", BAD)
def test_what_isnt_so_never_stands_also_at_a_point(uart, why):  # noqa: F811
    ch, f = _made(uart)
    text, cites, _ = BAD[why]
    _look([(ch, f)], _instead((HARM, ["P1"], text, cites), judge=_saying(refused_write_does=FALSE)))
    assert words(ch.solution) == f"{ROWS[0]} {ALL}" and ch.lost == ["solution"] and ch.touches == []
    [out] = ch.taken_out
    assert (out.of, out.text, out.why, out.instead) == ("solution", HARM, "Line 18 says otherwise.", "")


def test_a_text_of_which_nothing_is_so_goes_whole(uart):  # noqa: F811
    ch, f = _made(uart, HARM)
    _look([(ch, f)], _instead((HARM, ["P1"], "", []), judge=_saying(refused_write_does=FALSE)))
    assert ch.solution is None and ch.lost == ["solution"] and ch.touches == []


def test_the_sentence_itself_gives_way_not_the_first_words_like_it(uart):  # noqa: F811
    rows = ("For a long write, `uart_send` returns `-2`.", "`uart_send` returns `-2`.")
    ch, f = _made(uart, *rows)
    _look([(ch, f)], _instead((rows[1], ["P1"], TRUE, ["E1"])))
    assert ch.solution.what == f"{rows[0]} {TRUE}" and _touches(ch) == {POINT: [TRUE]}


@pytest.mark.parametrize("both", [False, True])
def test_a_sentence_that_stands_there_twice_gives_way_once(uart, both):  # noqa: F811
    for rows, left in (((HARM, HARM, ALL), (TRUE, ALL)), ((HARM, ALL, HARM), (TRUE, ALL))):
        ch, f = _made(uart, *rows)

        def judge(user):
            out = agreed(user)
            ids = [m[1] for m in re.finditer(rf"^(S\d+) \| {re.escape(HARM)}$", user, re.M)]
            assert len(ids) == 2
            out["against"] = [{"id": i, "points": ["P1"], "instead": TRUE, "cites": ["E1"]} for i in ids[:1 + both]]
            return out
        _look([(ch, f)], judge)
        assert words(ch.solution) == " ".join(left) and _touches(ch) == {POINT: [TRUE]}
        assert [(t.text, t.instead) for t in ch.taken_out] == [(HARM, TRUE)] and ch.lost == []


def _of_the(n, what, judge=agreed):
    """A look that says this of the n-th of the sentences that are HARM: an entry under "against", or else a verdict."""
    def answer(user):
        out = judge(user)
        i = [m[1] for m in re.finditer(rf"^(S\d+) \| {re.escape(HARM)}$", user, re.M)][n]
        out["against"] = [{"id": i, **what}] if "points" in what else []
        next(v for v in out["sentences"] if v["id"] == i).update(what if "right" in what else {})
        return out
    return answer


def test_what_stands_instead_takes_the_first_place_of_a_sentence_that_stands_there_twice(uart):  # noqa: F811
    ch, f = _made(uart, HARM, "It returns `-2`.", HARM)
    ch.solution.what, ch.solution.hit = HARM, f"It returns `-2`. {HARM}"
    _look([(ch, f)], _of_the(1, {"points": ["P1"], "instead": TRUE, "cites": ["E1"]}))
    assert (ch.solution.what, ch.solution.hit) == (TRUE, "It returns `-2`.") and _touches(ch) == {POINT: [TRUE]}


def test_the_points_of_both_have_the_sentence(uart):  # noqa: F811
    for text, left in ((TRUE, TRUE), ("", HARM)):
        ch, f = _made(uart, HARM, ALL, HARM, points=[_point(uart), _point(uart, title="A second one", what="It ends.")])

        def judge(user, text=text):
            ids = [m[1] for m in re.finditer(rf"^(S\d+) \| {re.escape(HARM)}$", user, re.M)]
            return agreed(user) | {"against": [{"id": i, "points": [p], "instead": text, "cites": ["E1"]}
                                               for i, p in zip(ids, ("P1", "P2"), strict=True)]}
        r = _look([(ch, f)], judge)
        assert _touches(ch) == {POINT: [left], "A second one": [left]} and len(r.notes) == 1


@pytest.mark.parametrize("n", [0, 1])
def test_what_isnt_so_goes_wherever_it_stands(uart, n):  # noqa: F811
    ch, f = _made(uart, HARM, ALL, HARM)
    _look([(ch, f)], _of_the(n, FALSE))
    assert words(ch.solution) == ALL


@pytest.mark.parametrize("points", [["P9"], ["P 1"], "P9", ["S2"], [7]])
def test_a_point_that_nobody_knows_makes_it_no_claim_about_a_set(uart, points):  # noqa: F811
    ch, f = _made(uart)
    r = _look([(ch, f)], _instead((ALL, points, SHORT, ["E3"])))
    assert words(ch.solution) == " ".join(ROWS) and (ch.touches, ch.taken_out, r.notes) == ([], [], [])


@pytest.mark.parametrize("points", [[], None, "", "none"])
def test_no_point_named_is_a_claim_about_a_set(uart, points):  # noqa: F811
    ch, f = _made(uart)
    _look([(ch, f)], _instead((ALL, points, SHORT, ["E3"])))
    assert SHORT in words(ch.solution)


def test_of_two_that_are_said_of_one_sentence_the_one_that_passes_stands_at_every_point(uart):  # noqa: F811
    good = (HARM, ["P1"], TRUE, ["E1"])
    for first in ((HARM, [], "", []), (HARM, ["P2"], BAD["it judges"][0], ["E1"]), (HARM, ["P9"], SHORT, ["E3"])):
        for both in ((first, good), (good, first)):
            ch, f = _made(uart, points=[_point(uart), _point(uart, title="A second one", what="`main` returns `errors`.")])
            _look([(ch, f)], _instead(*both))
            assert words(ch.solution) == f"{ROWS[0]} {TRUE} {ALL}"
            assert _touches(ch) == {POINT: [TRUE], **({"A second one": [TRUE]} if first[1] == ["P2"] else {})}


@pytest.mark.parametrize("slot", ["to_check", "unknown", "disputes"])
def test_what_else_is_told_to_the_creator_alone_isnt_said_either(uart, slot):  # noqa: F811
    ch, f = _made(uart)
    said = "A refused write jams the queue."
    setattr(ch, slot, [Dispute(quote="No harm.", text=said, cites=["E1"]) if slot == "disputes" else Said(text=said, cites=["E1"])])
    r = _look([(ch, f)], _instead((HARM, ["P1"], "A refused write jams `errors`.", ["E1"])))
    assert words(ch.solution) == " ".join(ROWS) and any("jam" in n for n in r.notes)


@pytest.mark.parametrize("text", [
    "A refused write is silently dropped.", "A refused write adds 1 to `errors` and ignores the result.",
    "A refused write goes unnoticed.", "A refused write leaves a stale `tx`.", "A refused write is discarded.",
    "The return value is unused and unchecked."])
def test_a_word_that_tells_of_a_gap_is_a_hint_unless_the_text_or_the_code_has_it(text):
    assert "hints" in hints(text, HARM, "int tx;") and hints(text, f"{text} It is.", "int tx;") == ""
    names = "int silent; bool ignore_all; int is_unnoticed; int staleCount; void discard(void); int unused, unchecked;"
    assert hints(text, HARM, names) == ""
    assert "hints" in hints(f"{text[:-1]}, but late.", HARM, f"{names} // but not")       # that is no name


def test_without_a_point_what_isnt_so_goes_as_before(uart):  # noqa: F811
    ch, f = _made(uart, points=[])
    _look([(ch, f)], _instead((ALL, [], "", []), judge=_saying(All_writes=FALSE)))
    assert words(ch.solution) == " ".join(ROWS[:2]) and ch.lost == ["solution"]


def test_what_nobody_said_goes_even_at_a_point(uart):  # noqa: F811
    """Reviewers would believe that somebody complained."""
    ch, f = _made(uart)
    _look([(ch, f)], _instead((HARM, ["P1"], "", []), judge=_saying(refused_write_does={"invented": True})))
    assert words(ch.solution) == f"{ROWS[0]} {ALL}" and ch.touches == []


def test_a_point_that_isnt_so_changes_nothing(uart):  # noqa: F811
    ch, f = _made(uart)
    _look([(ch, f)], _instead((HARM, ["P1"], TRUE, ["E1"]), judge=_saying(One_long_line=FALSE)))
    assert words(ch.solution) == " ".join(ROWS) and ch.touches == []


def test_nor_does_one_that_its_creator_calls_fine(uart):  # noqa: F811
    ch, f = _made(uart)
    _look([(ch, f)], _instead((HARM, ["P1"], TRUE, ["E1"])), fine={ch.points[0].key})
    assert words(ch.solution) == " ".join(ROWS) and ch.touches == []


def test_the_words_of_the_code_and_of_the_text_tell_nobody_anything(uart):  # noqa: F811
    """The point has them too, but whoever reads the change reads them anyway."""
    for text, stands in ((TRUE, True), ("A refused write adds to `errors`, which `main` returns.", False)):         # its very words
        ch, f = _made(uart, what="A refused write adds to `errors`, which `main` returns.")
        _look([(ch, f)], _instead((HARM, ["P1"], text, ["E1", "L1"])))
        assert (text in words(ch.solution)) == stands


def test_a_field_keeps_its_limits(uart):  # noqa: F811
    first = "A write over 64 bytes returns `-2` " + "and `-2` " * 14 + "at once."
    ch, f = _made(uart, first, HARM, ALL)
    long = "A refused write adds 1 to `errors` before it returns `-2` to `logger_write`."
    assert len(f"{first} {long}") > 220 >= len(f"{first} {HARM}")
    _look([(ch, f)], _instead((HARM, ["P1"], long, ["E1", "L3"])))
    assert ch.solution.what == f"{first} {HARM}" and _touches(ch) == {POINT: [HARM]}


def test_whose_word_it_is_still_stands_under_it(uart):  # noqa: F811
    ch, f = _made(uart)
    ch.solution.hit = f"{ALL} {RESTS}"
    _look([(ch, f)], _instead((ALL, ["P1"], SHORT, ["E3"])))
    assert ch.solution.hit == f"{SHORT} {RESTS}"


def test_an_issue_is_put_right_by_the_old_code(uart):  # noqa: F811
    for cites, now in ((["C1"], "`uart_send` returned 0 after it sent the bytes."), (["C2"], "All writes looked fine.")):
        ch, f = _made(uart, "All writes looked fine.", slot="issue")
        ch.issue.cites = ["C1"]
        _look([(ch, f)], _instead(("All writes looked", ["P1"], "`uart_send` returned 0 after it sent the bytes.", cites)))
        assert ch.issue.what == now and _touches(ch) == {POINT: [now]}


# ------------------------------------------------------------------ a look that fails, or that forgets one
def _no(user):
    return LlmError("no answer")


def test_when_the_look_fails_the_text_stands_and_its_nearest_sentence_is_at_the_point(uart):  # noqa: F811
    ch, f = _made(uart, "A write over 64 bytes adds 1 to `errors`.", "It returns `-2`.", what="`main` returns `errors`.")
    was = ch.solution.model_copy()
    _look([(ch, f)], _no)
    assert ch.solution == was and ch.looked == "" and _touches(ch) == {POINT: ["A write over 64 bytes adds 1 to `errors`."]}


def test_a_point_that_names_no_code_goes_by_what_it_rests_on(uart):  # noqa: F811
    said = {"what": "The program ends with an error.", "title": "It ends", "hit": "", "ask": "Should it?"}
    for rows, found in ((("It returns `-2`.", "It adds 1 to `errors`."), {"It ends": ["It adds 1 to `errors`."]}),
                        (("It returns `-2`.", "Nothing is sent."), {})):
        ch, f = _made(uart, *rows, **said)
        _look([(ch, f)], _no)
        assert _touches(ch) == found


def test_a_look_that_fails_keeps_what_the_one_before_put_there(uart):  # noqa: F811
    old, f = _made(uart)
    _look([(old, f)], _instead((HARM, ["P1"], TRUE, ["E1"])))
    ch, f = _made(uart)                                    # the model writes the same once more
    _look([(ch, f)], _no, before={"B1": old})
    assert words(ch.solution) == words(old.solution) and "E1" in ch.solution.cites and _touches(ch) == {POINT: [TRUE]}
    assert ch.taken_out[0].instead == TRUE and ch.lost == []
    old, f = _made(uart)
    _look([(old, f)], _instead((HARM, ["P1"], "", [])))
    ch, f = _made(uart)
    _look([(ch, f)], _no, before={"B1": old})
    assert words(ch.solution) == " ".join(ROWS) and _touches(ch)[POINT] == [HARM]


# ------------------------------------------------------------------ a text that the creator had written again
def test_what_stood_instead_and_has_no_room_any_more_takes_the_sentence_out(uart):  # noqa: F811
    old, f = _made(uart)
    _look([(old, f)], _instead((HARM, ["P1"], TRUE, ["E1"])))
    first = f"A long write returns `-2`{' and sends no byte' * 9}."
    ch, f = _made(uart, first, HARM, ALL)
    assert len(f"{first} {HARM}") <= 220 < len(f"{first} {TRUE}")
    r = _look([(ch, f)], _no, before={"B1": old})
    assert words(ch.solution) == f"{first} {ALL}" and ch.lost == ["solution"]
    [out] = ch.taken_out
    assert (out.of, out.text, out.instead) == ("solution", HARM, "") and "room" in out.why
    assert not any("stands as it was" in n for n in r.notes)


def test_the_creators_own_text_only_has_its_sentence_at_the_point(uart):  # noqa: F811
    old, f = _made(uart)
    mine = old.solution.model_copy(update={"what": "A write over 64 bytes adds 1 to `errors`.", "hit": ""})
    old.first, old.solution = First(issue=old.issue, solution=old.solution), mine
    ch, f = _made(uart, what="`main` returns `errors`.")
    _look([(ch, f)], _instead((HARM, ["P1"], TRUE, ["E1"])), before={"B1": old})
    assert old.solution == mine and _touches(ch)[POINT] == [TRUE, mine.what]


def _again(u, judge, *rows, points=True):
    ch, f = _made(u, *rows)
    llm = ScriptedLlm(lambda system, user: judge(user))
    out = look_again(Asker(llm, None, None), ch.solution, "solution", f, points=ch.points if points else [])
    return out, llm.prompts, ch


def test_a_text_written_again_is_told_of_the_points_and_is_never_refused_for_one(uart):  # noqa: F811
    (why, touches), prompts, ch = _again(uart, _instead((HARM, ["P1"], "", [])))
    assert why is None and [(t.text, t.point) for t in touches] == [(HARM, ch.points[0].key)]
    assert len(prompts) == 1 and f"P1 | title | {POINT}" in prompts[0] and '0 under "points"' not in prompts[0]
    (why, touches), prompts, _ = _again(uart, agreed, points=False)
    assert (why, touches) == (None, []) and POINT not in prompts[0] and '"against"' not in prompts[0]


def test_nothing_is_said_of_a_text_that_no_look_was_had_at(uart):  # noqa: F811
    (why, touches), _, _ = _again(uart, lambda user: LlmUnreachable("no route"))
    assert (why, touches) == ("none", [])


# ------------------------------------------------------------------ what is asked
def test_the_look_is_asked_for_it_in_the_same_call(uart):  # noqa: F811
    r = _look([_made(uart)])
    [text] = r.prompts
    asks = " ".join(text.split("\nBATCH B1")[0].split())
    for said in ('"against"', '"those", "all", "every", "only" or "no longer"', "no judgement", "no question", "60 characters",
                 "25 words", "none of the words of a P", '"instead" is ""'):
        assert said in asks, said
    assert asks.index('"against"') < asks.index("WHAT THE FACTS MEAN")


def test_a_sentence_asked_about_again_comes_with_the_points(uart):  # noqa: F811
    def judge(user, n=[]):  # noqa: B006
        out = _instead((HARM, ["P1"], TRUE, ["E1"]))(user) if n else agreed(user)
        if not n:
            out["sentences"] = [v for v in out["sentences"] if v["id"] != _rows(user)[HARM]]
        n.append(1)
        return out
    ch, f = _made(uart)
    r = _look([(ch, f)], judge)
    assert len(r.prompts) == 2 and f'P1, judged already: "{POINT}' in r.prompts[1]
    assert TRUE in words(ch.solution) and _touches(ch) == {POINT: [TRUE]}


# ------------------------------------------------------------------ whatever is said
def test_whatever_is_said_no_text_grows_too_long_or_tells_of_a_point(uart):  # noqa: F811
    rng = random.Random(11)
    said = [TRUE, SHORT, HARM, "", "One long line fails.", "The exit status is nonzero.", "It returns `-2`. It adds 1.", "x" * 230,
            "A write " + "and `tx` " * 30 + "end.", "Does it?", "It never returns 0.", 7, None]
    kept = 0
    for _ in range(300):
        ch, f = _made(uart, *rng.sample(ROWS, 3))
        was = {slot: said_in(getattr(ch, slot)) for slot in ("issue", "solution")}

        false: set[str] = set()

        def judge(user, rng=rng, false=false):
            out = agreed(user)
            for v in (*out["sentences"], *out["points"]):
                v.update({k: rng.choice([True, True, True, False, None]) for k in ("right", "invented", "alone", "proven")
                          if k in v})
            rows = {i: text for text, i in _rows(user).items()}
            false |= {rows[v["id"]] for v in out["sentences"] if v["right"] is False}
            ids = [*_rows(user).values(), "S99", None]
            out["against"] = [{"id": rng.choice(ids), "points": rng.choice([["P1"], [], ["P9"], "P1", None, ["S2"]]),
                               "instead": rng.choice(said), "cites": rng.choice([["E1"], ["E3"], ["K1"], [], "E1", None])}
                              for _ in range(rng.randrange(5))]
            return out
        _look([(ch, f)], judge)
        for slot, before in was.items():
            t, now = getattr(ch, slot), said_in(getattr(ch, slot))
            assert t is None or len(t.title) <= 60 and max(len(t.what), len(t.hit)) <= 220
            new = [s for s in now if s not in before and s != f.batch.title and s + "." not in before]
            assert all(s in (TRUE, SHORT, HARM, *(x.removesuffix(".") for x in (TRUE, SHORT, HARM))) for s in new), new
            kept += len(new)
            assert not false.intersection(set(now) - {TRUE, SHORT, HARM}), now
        assert {t.point for t in ch.touches} <= {p.key for p in ch.points}
        assert all(t.text in [*said_in(ch.issue), *said_in(ch.solution)] for t in ch.touches)
    assert kept > 10                                       # else nothing was tried
