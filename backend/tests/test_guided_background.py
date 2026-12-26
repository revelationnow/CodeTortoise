"""Code behind a change (spec 2026-12-24-guided-read §5.3): what a person's text names and whatever uses the same fields, by the
same rules for a stored review and for a bare clone; and what a chapter may say that rests on an author's words."""
from collections import defaultdict

import pytest
from scripted_llm import ScriptedLlm
from test_guided_chapters import _facts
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
BEFORE = {"text": "`give` left `tag` alone.", "cites": ["C1"]}
NOW = {"text": "`give` sets `tag` to 0 first.", "cites": ["C1"]}


@pytest.fixture(scope="module")
def tag(tmp_path_factory):
    return _lab(tmp_path_factory.mktemp("tag"), BASE, FIX, CLAIM)


def _wrong(f, **parts):
    answer = Answer.model_validate({"before": BEFORE, "now": NOW, **parts})
    return [(p.part, p.reason) for p in check_answer(answer, f, prompt(f))[1]]


def test_a_claim_told_as_a_fact_is_refused(tag):
    said = {"text": "A buffer from `reply` kept its tag.", "cites": ["D1", "C1"]}
    assert ["before"] == [p for p, r in _wrong(tag, before=said) if "tells it as a fact" in r]
    said["text"] = "The author says that a buffer from `reply` kept its tag."
    assert not _wrong(tag, before=said)


def test_a_dispute_is_asked_with_its_code(tag):
    llm = ScriptedLlm(lambda *_: {"before": BEFORE, "now": NOW, "disputes": [NOT_SO]})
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
    ({"text": "That is not so.", "quote": "so it is never sent"}, "names nothing"),
    ({"text": "It then calls `nowhere`."}, "nowhere")])
def test_a_dispute_needs_the_authors_words_and_the_code(tag, change, reason):
    found = [r for p, r in _wrong(tag, disputes=[NOT_SO | change]) if p.startswith("dispute")]
    assert any(reason in r for r in found) if reason else not any("names nothing" in r or "cites no" in r for r in found)


def test_a_failing_dispute_costs_no_chapter(tag):
    answer = {"before": BEFORE, "now": NOW, "disputes": [NOT_SO | {"quote": "keeps the colour of the port"}]}
    ch, _ = write_chapter(Asker(ScriptedLlm(lambda *_: answer)), tag)
    assert ch.now.text == NOW["text"] and ch.source == "model" and ch.disputes == [] and ch.behind == []
    assert len(ch.dropped) == 1 and ch.dropped[0].startswith("dispute 1: ")


def test_a_third_dispute_is_one_too_many(tag):
    three = [NOT_SO, NOT_SO | {"quote": "so it is never sent"}, NOT_SO | {"quote": "clear the tag"}]
    ch, _ = write_chapter(Asker(ScriptedLlm(lambda *_: {"before": BEFORE, "now": NOW, "disputes": three})), tag)
    assert [d.quote for d in ch.disputes] == [d["quote"] for d in three[:2]] and ch.dropped == ["dispute 3: past the first 2"]
    twice = _wrong(tag, disputes=[NOT_SO, NOT_SO])
    assert twice == [("dispute 2", "quotes the same words as another dispute")]


def test_a_chapter_from_before_loads():
    old = Chapter(batch="B1", source="model").model_dump(exclude={"disputes", "behind"})
    assert (Chapter.model_validate(old).disputes, Chapter.model_validate(old).behind) == ([], [])
