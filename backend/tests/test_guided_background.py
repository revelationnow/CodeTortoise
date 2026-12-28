"""Code behind a change (spec 2026-12-24-guided-read §5.3): what a person's text names and whatever uses the same fields, by the
same rules for a stored review and for a bare clone; and what a chapter may say that rests on an author's words."""
from collections import defaultdict

import pytest
from scripted_llm import ScriptedLlm
from test_guided_chapters import _facts, told, words
from test_guided_parts import _change
from test_scene_trial import Repo

from codetortoise.gates import Sources
from codetortoise.guided import background as bg
from codetortoise.guided.lookup import Look
from codetortoise.guided.model import Chapter
from codetortoise.index.symbols import SymbolIndex, iter_source_files
from codetortoise.llm.chapter_prompt import prompt
from codetortoise.llm.chapters import Answer, check_answer, write_chapter
from codetortoise.llm.replies import Asker
from codetortoise.pipeline import _read_text
from codetortoise.reading import Reading

HEAD = "struct buf {\n    int tag;\n    int len;\n};\nint reply(struct buf *b);\nint give(struct buf *b);\n"
ECHO = ('#include "buf.h"\nint reply(struct buf *b)\n{\n    if (b->len < 8)\n        return -1;\n'
        "    b->tag = 0; /* it is used again */\n    return give(b);\n}\n")
PORT = '#include "net/buf.h"\nint give(struct buf *b)\n{\n%s    return b->len;\n}\n'
BASE = {"net/buf.h": HEAD, "net/echo.c": ECHO, "port/port.c": PORT % ""}
FIX = {"port/port.c": PORT % "    b->tag = 0;\n"}
CLAIM = "port: clear the tag\n\nA buffer that `reply()` hands back keeps the\ntag of the port it came in on, so it is never sent.\n"


def _server(tmp, base, change, text, context=""):
    """As the build of a read gathers them, from the analysis and the index."""
    odd = {p: b for p, b in base.items() if isinstance(b, bytes)}
    s = _change(tmp, base | {p: b.decode("latin-1") for p, b in odd.items()}, change)
    for p, b in odd.items():
        (tmp / "ws" / p).write_bytes(b)
    files = iter_source_files(tmp / "ws")
    index = SymbolIndex(tmp / "symbols.db")
    index.build(tmp / "ws")
    src = Sources(s.x, _read_text)
    facts = _facts(s, src, [p.id for p in s.parts], Reading(), [], context, {m.cl: text for m in s.c.cs.cls}, files)
    changed = defaultdict(set)
    for r in s.runs:
        changed[(r.path, r.side)].update(range(r.first, r.last + 1))
    out = bg.with_background(facts, bg.Analysed(s.x, Look(s.x, src, files), index, files, changed))
    index.close()
    return out


def _lab(tmp, base, change, text, context=""):
    """As the trial of scenes gathers them, from a clone alone."""
    r = Repo(tmp / "repo")
    for files, said in ((base, "base"), (change, text)):
        for path, body in files.items():
            f = r.folder / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(body if isinstance(body, bytes) else body.encode())
        r.commit(said)
    return r.facts()


BOTH = pytest.mark.parametrize("gather", [_server, _lab], ids=["review", "clone"])


def _rows(f):
    return [(s.path, n, row) for s in f.behind for n, row in enumerate(s.rows, s.first)]


def _labels(f):
    return {s.path: s.label for s in f.behind}


# ------------------------------------------------------------------ what is found
@BOTH
def test_the_line_that_answers_an_authors_claim_is_given(tmp_path, gather):
    f = gather(tmp_path, BASE, FIX, CLAIM)
    assert ("net/echo.c", 6, "    b->tag = 0; /* it is used again */") in _rows(f)
    assert f.behind[0].id == "H1" and f.behind[0].label.startswith("reply, named by the author; writes `tag`")
    assert ("(by name)" in f.behind[0].label) == (gather is _lab)              # only the analysis knows which field it is
    asked = prompt(f)
    assert "BACKGROUND CODE (H)" in asked.text and "    6   |     b->tag = 0; /* it is used again */" in asked.text
    assert "H1" in asked.ids and "it is used again" in asked.own
    assert not any(s.path == "port/port.c" for s in f.behind) and f.texts["net/echo.c"][1][5] == ECHO.split("\n")[5]


@BOTH
def test_no_authors_text_still_finds_who_uses_the_field(tmp_path, gather):
    f = gather(tmp_path, BASE, FIX, "x")
    assert [s.path for s in f.behind] == ["net/echo.c"] and "named by" not in f.behind[0].label


def test_a_field_that_the_analysis_couldn_t_tell_is_looked_for_by_name(tmp_path):
    """A header that isn't found leaves the changed line's field unknown, and that of other files known."""
    f = _server(tmp_path, BASE | {"port/port.c": BASE["port/port.c"].replace("net/buf.h", "buf.h")},
                {"port/port.c": FIX["port/port.c"].replace("net/buf.h", "buf.h")}, CLAIM)
    assert _labels(f)["net/echo.c"] == "reply, named by the author; writes `tag` (by name)"


@BOTH
def test_a_field_read_in_forty_places_is_counted_not_listed(tmp_path, gather):
    many = '#include "buf.h"\n' + "".join(f"int r{i}(struct buf *b)\n{{\n    return b->tag + {i};\n}}\n" for i in range(40))
    f = gather(tmp_path, {**BASE, "net/many.c": many}, FIX, CLAIM)
    assert f.behind[0].path == "net/echo.c" and len({s.id for s in f.behind}) == 1 + bg.READS
    assert f"{40 - bg.READS} more places that read `tag`" in f.behind_left
    assert f"{40 - bg.READS} more places that read `tag`" in prompt(f).text


@BOTH
def test_a_field_of_that_name_in_another_struct_is_left_out(tmp_path, gather):
    other = "struct page {\n    int tag;\n};\nvoid mark(struct page *p)\n{\n    p->tag = 1;\n}\n"
    f = gather(tmp_path, {**BASE, "web/page.c": other}, FIX, CLAIM)
    assert "web/page.c" not in _labels(f)


@BOTH
def test_a_global_is_followed_like_a_field(tmp_path, gather):
    base = {"a/lim.h": "extern int limit;\n",
            "a/lim.c": '#include "a/lim.h"\nint limit = 8;\nvoid grow(void)\n{\n    limit *= 2;\n}\n',
            "b/use.c": '#include "a/lim.h"\nint over(int n)\n{\n    int left = 1;\n    return n > 8;\n}\n'}
    f = gather(tmp_path, base, {"b/use.c": base["b/use.c"].replace("n > 8", "n > limit + left")}, "x")
    assert "    limit *= 2;" in [row for *_, row in _rows(f)] and not any("`left`" in s.label for s in f.behind)


@BOTH
def test_a_name_that_is_no_function_adds_nothing(tmp_path, gather):
    f = gather(tmp_path, BASE, FIX, CLAIM.replace("reply()", "nowhere()"))
    assert "nowhere" not in " ".join(_labels(f).values()) and [s.path for s in f.behind] == ["net/echo.c"]


@BOTH
def test_a_named_macro_is_given(tmp_path, gather):
    macro = HEAD + "#define KEEP_TAG(b) \\\n    ((b)->tag)\n"
    f = gather(tmp_path, {**BASE, "net/buf.h": macro}, FIX, "port: x\n\nUses KEEP_TAG.")
    assert "    ((b)->tag)" in [row for *_, row in _rows(f)] and "KEEP_TAG, named by the author" in _labels(f)["net/buf.h"]


@BOTH
def test_a_big_function_is_cut_round_the_use(tmp_path, gather):
    pad = "".join(f"    b->len += {i};\n" for i in range(90))
    f = gather(tmp_path, {**BASE, "net/echo.c": ECHO.replace("    b->tag", pad + "    b->tag")}, FIX, CLAIM)
    mine = [s for s in f.behind if s.path == "net/echo.c"]
    assert len(mine) > 1 and {s.id for s in mine} == {"H1"} and sum(len(s.rows) for s in mine) <= bg.MOST
    assert mine[0].rows[0] == "int reply(struct buf *b)" and any("it is used again" in r for s in mine for r in s.rows)
    text = prompt(f).text
    assert text.count("H1 | ") == 1 and "       …\n" in text


@BOTH
@pytest.mark.parametrize("raw", [ECHO.replace("\n", "\r\n").encode(), ECHO.replace("used", "used \xe9").encode("latin-1")],
                         ids=["windows", "latin-1"])
def test_other_line_ends_and_bytes_do_no_harm(tmp_path, gather, raw):
    f = gather(tmp_path, {**BASE, "net/echo.c": raw}, FIX, CLAIM)
    [(line, row)] = [(n, row) for p, n, row in _rows(f) if p == "net/echo.c" and "tag" in row]
    assert line == 6 and row.startswith("    b->tag = 0; /* it is") and "\r" not in row


@BOTH
@pytest.mark.parametrize("line", ["    b->tag = 0;\n", "    int x = 1;\n"], ids=["the field", "another line"])
def test_the_rest_of_a_named_function_that_changes_is_searched_too(tmp_path, gather, line):
    """The change shows only an excerpt of it, and what answers the claim stands 400 lines further down."""
    pad = "".join(f"    b->len += {i};\n" for i in range(400))
    port = '#include "net/buf.h"\nint give(struct buf *b)\n{\n%s' + f"{pad}    b->tag = 7;\n{pad}    return b->len;\n}}\n"
    f = gather(tmp_path, {**BASE, "port/port.c": port % ""}, {"port/port.c": port % line},
               "port: x\n\n`give()` keeps the tag it was given.")
    assert "    b->tag = 7;" in [row for path, _, row in _rows(f) if path == "port/port.c"]
    assert "more of give, which changes, named by the author; writes `tag`" in _labels(f)["port/port.c"]
    held = {(s.path, n) for s in f.code if s.side == "after" for n in range(s.first, s.first + len(s.rows))}
    assert not held & {(path, n) for path, n, _ in _rows(f)}                  # nothing is given twice


def test_the_rest_of_a_named_function_that_shows_nothing_is_told(tmp_path):
    pad = "".join(f"    n += {i};\n" for i in range(400))
    port = "int give(int n)\n{\n%s" + pad + "    return n;\n}\n"
    f = _lab(tmp_path, {**BASE, "port/port.c": port % ""}, {"port/port.c": port % "    n = 1;\n"}, "port: x\n\n`give()` waits.")
    assert "the rest of `give`, which a text names" in f.behind_left


# ------------------------------------------------------------------ names that many things have
def _wide(n=12, of="held()->tag"):
    return {f"far/m{i:02}.c": f'#include "net/buf.h"\nint q{i}(void)\n{{\n    return {of};\n}}\n' for i in range(n)}


def test_a_name_in_many_files_is_followed_only_where_it_is_likely_the_same(tmp_path):
    near = {"port/by.c": '#include "net/buf.h"\nint by(void)\n{\n    return held()->tag;\n}\n'}
    f = _lab(tmp_path, BASE | _wide() | near, FIX, "port: x")
    assert [s.path for s in f.behind] == ["net/echo.c", "port/by.c"]          # a buf by its type, and the change's own folder
    assert "12 places that use a `tag`, a name in too many files to tell whose it is" in f.behind_left
    crowd = {p.replace("far/", "port/"): t for p, t in _wide().items()}       # a folder with all of a project's files
    f = _lab(tmp_path / "crowd", BASE | crowd, FIX, "port: x")
    assert [s.path for s in f.behind] == ["net/echo.c"]
    few = _lab(tmp_path / "few", BASE | _wide(2) | near, FIX, "port: x")
    assert {"far/m00.c", "far/m01.c"} <= set(_labels(few))


@pytest.mark.parametrize("lines", [("tag", "odd"), ("odd", "tag")])
def test_the_rarer_name_comes_first(tmp_path, lines):
    head = HEAD.replace("int len;", "int len;\n    int odd;")
    more = {"net/odd.c": '#include "buf.h"\nvoid odd(struct buf *b)\n{\n    b->odd = 1;\n}\n'}
    f = _lab(tmp_path, BASE | {"net/buf.h": head} | _wide(9) | more,
             {"port/port.c": PORT % "".join(f"    b->{n} = 0;\n" for n in lines)}, "port: x")
    assert [s.path for s in f.behind][:2] == ["net/odd.c", "net/echo.c"]


@BOTH
def test_examples_and_documentation_come_after_real_code(tmp_path, gather):
    shown = '#include "net/buf.h"\nint show%d(struct buf *b)\n{\n    b->tag = 1;\n    return 0;\n}\n'
    reads = '#include "net/buf.h"\nint peek(struct buf *b)\n{\n    return b->tag;\n}\n'
    f = gather(tmp_path, {**BASE, "doc/a.c": shown % 1, "examples/b.c": shown % 2, "zed/peek.c": reads}, FIX, "port: x")
    paths = [s.path for s in f.behind]                                        # a review has the reader as a place already
    assert [*paths[:1], *paths[-2:]] == ["net/echo.c", "doc/a.c", "examples/b.c"]
    assert paths[1:-2] == ["zed/peek.c"] * (gather is _lab)


def test_a_variable_of_that_name_is_no_field(tmp_path):
    local = "int count(int n)\n{\n    int tag = n;\n    tag += 1;\n    return tag;\n}\n"
    assert "net/count.c" not in _labels(_lab(tmp_path, {**BASE, "net/count.c": local}, FIX, "port: x"))


def test_what_is_left_out_counts_right_and_tells_who_writes_first(tmp_path):
    other = "struct page {\n    int tag;\n};\nvoid mark(struct page *p)\n{\n    p->tag = 1;\n    p->tag += 1;\n}\n"
    f = _lab(tmp_path, {**BASE, "net/page.c": other}, FIX, CLAIM)
    assert "1 place that uses a `tag` of another type" in f.behind_left
    many = "".join(f"void w{i}(struct buf *b)\n{{\n    b->tag = {i};\n}}\n" for i in range(9))
    f = _lab(tmp_path / "many", {**BASE, "net/page.c": other, "net/w.c": '#include "buf.h"\n' + many}, FIX, CLAIM)
    assert f.behind_left[0] == "4 more places that write `tag`" and len(f.behind_left) == 2


def test_the_prompt_says_how_many_notes_it_has_no_room_for(tag):
    f = tag.model_copy(update={"behind_left": [f"{i} more places that read `f{i}`" for i in range(2, 13)]})
    text = prompt(f).text
    assert "9 more places that read `f9`; and 3 more notes of this kind" in text and "`f10`" not in text
    assert "\nLEFT OUT: 2 more" in text and "LEFT OUT FOR LENGTH" not in text


def test_what_the_owner_names_is_given_too(tmp_path):
    f = _server(tmp_path, {**BASE, "net/x.c": "int spare(void)\n{\n    return 0;\n}\n"}, FIX, "x", "Look at spare() too.")
    assert _labels(f)["net/x.c"] == "spare, named by the review's owner"


def test_names_are_told_from_words():
    text = "The driver calls icmp_in(), Queue::pop and `drop`; a sendAll too. It keeps a buffer (see below)."
    assert bg.names_in_text(text) == ["icmp_in", "Queue::pop", "drop", "sendAll"]


# ------------------------------------------------------------------ the prompt's room
def test_what_stands_round_the_code_goes_first_then_what_is_behind_it_and_the_code_last(tmp_path):
    users = "".join(f"int use{i}(struct buf *b)\n{{\n" + f"    b->len += {i};\n" * 30 + "    return give(b);\n}\n"
                    for i in range(4))
    f = _lab(tmp_path, BASE | {"port/port.c": BASE["port/port.c"] + users},
             {"port/port.c": FIX["port/port.c"] + users}, CLAIM)
    size = len(prompt(f).text)
    shown = [prompt(f, n) for n in range(size, size - 4500, -300)]
    rest = ["the unchanged functions round them" not in a.text for a in shown]
    back = ["H1" in a.ids for a in shown]
    assert f.around and rest[0] and back[0] and not rest[-1] and not back[-1] and sum(back) > sum(rest)
    assert back == sorted(back, reverse=True) and all("+ |     b->tag = 0;" in a.text for a in shown)
    gone = shown[back.index(False)].text
    assert "1 more function behind the change" in gone and "BACKGROUND CODE (H), which" not in gone


# ------------------------------------------------------------------ what a chapter says of it
QUOTE = "keeps the tag of the port it came in on"
NOT_SO = {"quote": QUOTE, "text": "`reply` sets `tag` to 0 before it hands the buffer on.", "cites": ["H1"]}
ISSUE = told("`give` left `tag` alone.", ["C1"], "The tag stayed")
SOLUTION = told("`give` sets `tag` to 0 first.", ["C1"], "The tag is cleared")


@pytest.fixture(scope="module")
def tag(tmp_path_factory):
    return _lab(tmp_path_factory.mktemp("tag"), BASE, FIX, CLAIM)


def _wrong(f, **parts):
    answer = Answer.model_validate({"kind": "fix", "issue": ISSUE, "solution": SOLUTION, **parts})
    return [(p.part, p.reason) for p in check_answer(answer, f, prompt(f))[1]]


def test_a_claim_told_as_a_fact_is_refused(tag):
    said = told("A buffer from `reply` kept its tag.", ["D1", "C1"])
    assert ["issue"] == [p for p, r in _wrong(tag, issue=said) if "tells it as a fact" in r]


@pytest.mark.parametrize("who", [
    "The author says that", "The change's message says that", "The commit message says that", "The changelist says",
    "CL 1 says that", "The creator says that", "The change's owner explains that", "The description claims that",
    "According to the message,", "By the description,", "The author also says that", "The authors say that",
    "A comment in the change says that", "The changelist says `reply` works so:", "The message gives a reason:",
    "As the author wrote,"])
def test_a_claim_told_as_someones_is_fine(tag, who):
    assert _wrong(tag, issue=told(f"{who} a buffer from `reply` kept its tag.", ["D1", "C1"])) == []


@pytest.mark.parametrize("text", [
    "The buffer from `reply` kept its tag. The function has no description.", "The owner of the buffer kept its tag.",
    "The message kept its tag.", "The description says nothing of it. The buffer kept its tag.",
    "The author doesn't say why. The buffer kept its tag.", "The owner calls `reply`, which kept the tag."])
def test_a_word_for_a_person_is_no_attribution(tag, text):
    assert any("tells it as a fact" in r for _, r in _wrong(tag, issue=told(text, ["D1", "C1"])))


RESTS = "This rests partly on what the change's author says."


def test_a_claim_still_told_as_a_fact_is_kept_and_code_says_whose_it_is(tag):
    said = told("A buffer from `reply` kept its tag.", ["D1", "C1"])
    llm = ScriptedLlm(lambda *_: {"kind": "fix", "issue": said, "solution": SOLUTION | {"cites": ["C1", "D1"]}})
    ch, notes = write_chapter(Asker(llm), tag)
    assert len(llm.prompts) == 2 and "tells it as a fact" in llm.prompts[1]
    assert words(ch.issue) == f"{said['what']} {RESTS}" and words(ch.solution) == f"{SOLUTION['what']} {RESTS}"
    assert (ch.dropped, ch.lost, notes, ch.source) == ([], [], [], "model")
    right = told("The author says that a buffer from `reply` kept its tag.", ["D1", "C1"])
    replies = iter([{"kind": "fix", "issue": said, "solution": SOLUTION}, {"issue": right}])
    ch, _ = write_chapter(Asker(ScriptedLlm(lambda *_: next(replies))), tag)
    assert words(ch.issue) == right["what"]


def test_a_text_that_is_cut_still_says_whose_claim_it_is(tag):
    said = told("A buffer from `reply` kept its tag. Nobody calls `give`.", ["D1", "C1"])
    ch, _ = write_chapter(Asker(ScriptedLlm(lambda *_: {"kind": "fix", "issue": said, "solution": SOLUTION})), tag)
    assert ch.issue is None or words(ch.issue).endswith(RESTS)


def test_a_dispute_is_asked_with_its_code(tag):
    llm = ScriptedLlm(lambda *_: {"kind": "fix", "issue": ISSUE, "solution": SOLUTION, "disputes": [NOT_SO]})
    ch, notes = write_chapter(Asker(llm), tag)
    assert (len(llm.prompts), notes, ch.dropped) == (1, [], [])
    assert [d.asks() for d in ch.disputes] == [
        f"The change's message says “{QUOTE}”. `reply` sets `tag` to 0 before it hands the buffer on. Is the message still right?"]
    assert [s.path for s in ch.behind] == ["net/echo.c"]
    assert Chapter.model_validate_json(ch.model_dump_json()) == ch


@pytest.mark.parametrize("change, reason", [
    ({"quote": "keeps the colour of the port"}, "isn't in an author's description"), ({"quote": ""}, "isn't in an author's"),
    ({"quote": "the port"}, "too short"), ({"cites": []}, "cites no code"), ({"cites": ["D1"]}, "cites no code"),
    ({"text": "It sets `len` to 0.", "quote": "so it is never sent", "cites": ["C1"]}, ""),
    ({"text": "The buffer's tag is set to 0 before it is handed on."}, "names nothing"),            # no name written as code
    ({"text": "`reply()` clears it first."}, ""),                             # quote and sentence needn't share a name
    ({"text": "`tag` is 0 by then.", "quote": "A buffer that `reply()` hands back"}, ""),
    ({"text": "`give()` gets it with 0.", "quote": "A buffer that `reply()` hands back", "cites": ["H1", "C2"]}, ""),
    ({"text": "The tag is reset first.", "quote": "A buffer that reply() hands back keeps the tag"}, ""),
    ({"text": "`give` returns `len`.", "cites": ["C1"]}, ""),
    ({"text": "`tag` is 0 by then.", "quote": "A buffer that `reply()` hands back keeps the tag", "cites": ["C1"]},
     "names nothing"),
    ({"text": "`reply` clears it.", "quote": "A buffer that `reply()` hands back", "cites": ["C1"]}, "names nothing"),
    ({"text": "That is not so.", "quote": "so it is never sent"}, "names nothing"),
    ({"text": "It then calls `nowhere`."}, "nowhere")])
def test_a_dispute_needs_the_authors_words_and_the_code(tag, change, reason):
    found = [r for p, r in _wrong(tag, disputes=[NOT_SO | change]) if p.startswith("dispute")]
    assert any(reason in r for r in found) if reason else found == []


def test_a_failing_dispute_costs_no_chapter(tag):
    answer = {"kind": "fix", "issue": ISSUE, "solution": SOLUTION, "disputes": [NOT_SO | {"quote": "keeps the colour of the port"}]}
    ch, _ = write_chapter(Asker(ScriptedLlm(lambda *_: answer)), tag)
    assert words(ch.solution) == SOLUTION["what"] and ch.source == "model" and ch.disputes == [] and ch.behind == []
    assert len(ch.dropped) == 1 and ch.dropped[0].startswith("dispute 1: ")


def test_a_third_dispute_is_one_too_many(tag):
    three = [NOT_SO, NOT_SO | {"quote": "so it is never sent"}, NOT_SO | {"quote": "clear the tag"}]
    answer = {"kind": "fix", "issue": ISSUE, "solution": SOLUTION, "disputes": three}
    ch, _ = write_chapter(Asker(ScriptedLlm(lambda *_: answer)), tag)
    assert [d.quote for d in ch.disputes] == [d["quote"] for d in three[:2]] and ch.dropped == ["dispute 3: past the first 2"]
    twice = _wrong(tag, disputes=[NOT_SO, NOT_SO])
    assert twice == [("dispute 2", "quotes the same words as another dispute")]


def test_a_chapter_from_before_loads():
    old = Chapter(batch="B1", source="model").model_dump(exclude={"disputes", "behind"})
    assert (Chapter.model_validate(old).disputes, Chapter.model_validate(old).behind) == ([], [])
