"""The whole guided read of a finished review: batches, chapters, opening (spec 2026-12-24-guided-read §5.1, §7)."""
import os
import shutil
import time
from types import SimpleNamespace

import pytest
from helpers import make_services
from scripted_llm import READ_TITLES, ScriptedLlm, read_answer, read_step
from test_guided_parts import _change

from codetortoise.cli import main
from codetortoise.guided import build
from codetortoise.guided.build import ReadFailed, build_read, dry_run, summary
from codetortoise.guided.facts import ChapterFacts
from codetortoise.guided.model import Batch, Chapter, GuidedRead, Said
from codetortoise.llm.client import LlmError
from codetortoise.llm.opening import Block, Joint, OpeningFacts, prompt
from codetortoise.pipeline import run_review


@pytest.fixture(scope="module")
def reviewed(fx, tmp_path_factory):
    """The data folder of a server that analysed the demo's five changelists without a model."""
    d = tmp_path_factory.mktemp("reviewed")
    svc = make_services(fx, d)
    rid = svc.store.create_review("demo", "owner", [101, 102, 103, 104, 105])
    run_review(rid, svc)
    assert rid == 1 and svc.store.get_review(rid)["status"] in ("done", "degraded")
    return d


@pytest.fixture
def open_(fx, reviewed, tmp_path):
    """A server of its own on a copy of that folder: `open_(answer, …)` -> its bundle, with the model at `.big`."""
    def make(answer=read_answer, weak=False, copy=True, **kw):
        d = tmp_path / "data"
        if copy:
            shutil.copytree(reviewed, d)
        llm = Counting(answer, "small" if weak else "big") if answer is not None else None
        svc = make_services(fx, d, **({"llm": llm} if weak else {"strong": llm}))
        for k, v in kw.items():
            setattr(svc.cfg.llm.budget, k, v)
        svc.big = llm
        return svc
    return make


class Counting(ScriptedLlm):
    """Each call uses 100 tokens and answers with 10."""

    def take_usage(self):
        return (100, 10)


def _read(svc, **kw):
    return build_read(svc, 1, say=lambda line: None, **kw)


def _steps(llm, start=0):
    return [read_step(p) for p in llm.prompts[start:]]


def _same(a, b):
    skip = {"calls", "tokens"}
    return a.model_dump(exclude=skip) == b.model_dump(exclude=skip)


# ------------------------------------------------------------------ the demo
def test_the_demo_read_is_whole_and_stored(open_):
    svc = open_()
    read = _read(svc)
    assert sorted(_steps(svc.big)) == sorted(["batches", *READ_TITLES, "opening"])
    assert GuidedRead.model_validate(svc.store.get_blob(1, "guided_read")) == read
    assert [b.title for b in read.batches] == READ_TITLES
    assert [c.batch for c in read.chapters] == [b.id for b in read.batches] == ["B1", "B2", "B3", "B4"]
    assert {c.source for c in read.chapters} == {"model"} and not any(c.dropped for c in read.chapters)
    assert (read.notes, read.model, read.version) == ([], "big", build.VERSION)
    assert (read.calls, read.tokens) == (6, (600, 60)) and svc.ledger.tier1_used(1) == 6
    assert read.headline == "Sending over 64 bytes to the UART now fails, and the failure is counted"
    assert read.whole.startswith("The first batch changes behavior")
    assert [(s.name, s.batches) for s in read.systems] == [
        ("app", []), ("service", ["B3"]), ("driver", ["B1", "B2"]), ("hal", ["B2"])]
    assert [(p.src, p.dst, p.text) for p in read.passes] == [
        ("app", "service", "sets it up"), ("service", "driver", "sends bytes"), ("driver", "hal", "sets a register")]
    assert read.runs and {r.part for r in read.runs} == {p for b in read.batches for p in b.parts}


def test_chapters_are_asked_for_the_widest_reach_first(open_):
    svc = open_()
    read = _read(svc)
    reach = {b.title: b.reach for b in read.batches}
    asked = [reach[t] for t in _steps(svc.big) if t in reach]
    assert asked == sorted(asked, reverse=True) and asked[0] > asked[-1]


def test_a_chapter_rests_on_the_whole_workspace(open_):
    """That every caller is listed is known only when every file was looked at."""
    svc = open_()
    _read(svc)
    first = next(p for p in svc.big.prompts if read_step(p) == READ_TITLES[0])
    assert "every caller of `uart_send` outside tests is listed" in first and "\n> uart: count tx stats" in first


def test_what_depends_on_what_is_read_from_changed_lines_only(open_):
    """P1 calls `hal_write` on a line it doesn't change: that is no reason to read about registers first."""
    svc = open_()
    change = build.gathered(svc, 1)
    name = {p.id: (p.names or p.files)[0] for p in change.parts}
    assert {(name[a], name[b]) for a, b in change.uses} == {("logger_level", "logger_init")}


def test_reach_counts_who_runs_or_reads_the_change_and_who_names_its_macros(fx, tmp_path):
    """Who names a changed struct is only a sample, and mostly runs as before."""
    ws = _change(tmp_path, {"a.h": "#define MOST 64\nstruct S { int n; };\n",
                            "b.c": '#include "a.h"\nint most(void)\n{\n    return MOST;\n}\nint n(struct S *s)\n{\n'
                                   "    return s->n;\n}\n", "t.inc": "1, 2\n"},
                 {"a.h": "#define MOST 32\nstruct S { int n; int more; };\n"}).c
    fx2 = SimpleNamespace(root=ws.root, compile_commands=tmp_path / "compile_commands.json")
    svc = make_services(fx2, tmp_path / "data")
    rid = svc.store.create_review("m", "owner", [11])
    run_review(rid, svc)
    change = build.gathered(svc, rid)
    assert [sorted(change.x.label(n) for n in reach) for reach in change.reach.values()] == [["most"]]
    assert [os.path.basename(f) for f in change.files] == ["a.h", "b.c", "t.inc"]


# ------------------------------------------------------------------ reuse
def test_a_second_run_asks_nothing(open_):
    svc = open_()
    first = _read(svc)
    second = _read(svc)
    assert len(svc.big.prompts) == 6 and _same(first, second)
    assert (second.calls, second.tokens) == (0, (0, 0))


def test_a_second_run_repeats_the_notes_of_kept_answers(open_):
    def answer(system, user):
        out = read_answer(system, user)
        if read_step(user) == READ_TITLES[3]:
            out["unknown"] = [{"text": "Why `zebra`?", "cites": ["C1"]}]
        return out
    svc = open_(answer)
    first = _read(svc)
    assert len(svc.big.prompts) == 7 and any("B4" in n and "zebra" in n for n in first.notes)
    assert _same(first, _read(svc)) and len(svc.big.prompts) == 7


def _stepping(svc, by):
    """The same changelists, but the engine steps by another number."""
    load = svc.source.load

    def other(cls):
        cs = load(cls)
        for f in cs.files:
            for t in (f, *f.per_cl):
                t.after, t.before = (s.replace("r.n += 3", f"r.n += {by}") for s in (t.after, t.before))
        return cs
    svc.source.load = other


def test_a_changed_batch_is_the_only_one_asked_again(open_):
    def answer(system, user):
        out = read_answer(system, user)
        if read_step(user) == READ_TITLES[3] and "r.n += 5" in user:
            out["now"]["text"] = "Each step adds 5."
        return out
    svc = open_(answer)
    old = _read(svc)
    _stepping(svc, 5)
    svc.strong = None
    run_review(1, svc)
    svc.strong = svc.big
    new = _read(svc)
    assert sorted(_steps(svc.big, 6)) == sorted(["batches", READ_TITLES[3], "opening"])
    assert new.chapters[:3] == old.chapters[:3] and new.chapters[3].snippets != old.chapters[3].snippets
    assert (new.calls, new.tokens) == (3, (300, 30))


def test_a_kept_chapter_takes_the_number_its_batch_has_now(open_):
    merged = "Long writes are refused, and the struct grows"

    def answer(system, user):
        if read_step(user) == "batches" and regroup:
            a = read_answer(system, user)["batches"]
            both = [i for b in a if b["title"] in READ_TITLES[:2] for i in b["items"]]
            return {"batches": [b for b in a if b["title"] not in READ_TITLES[:2]] + [{"title": merged, "items": both}]}
        if read_step(user) == merged:
            return {"now": {"text": "Writes over 64 bytes fail.", "cites": ["C1"]},
                    "before": {"text": "They passed.", "cites": ["C1"]}}
        out = read_answer(system, user)
        if read_step(user) == READ_TITLES[3]:
            out["unknown"] = [{"text": "Why `zebra`?", "cites": ["C1"]}]
        return out
    regroup = False
    svc = open_(answer)
    old = _read(svc)
    regroup = True
    kept = svc.store.get_blob(1, build.ANSWERS)
    svc.store.put_blob(1, build.ANSWERS, {k: v for k, v in kept.items() if v["step"] != "batches"})
    n = len(svc.big.prompts)
    new = _read(svc)
    assert _steps(svc.big, n) == ["batches", merged, "opening"]
    assert [c.batch for c in new.chapters] == ["B1", "B2", "B3"]
    assert new.chapters[2].model_copy(update={"batch": "B4"}) == old.chapters[3]
    assert [n for n in new.notes if "zebra" in n] == [n.replace("B4", "B3") for n in old.notes if "zebra" in n] != []


def test_a_chapter_is_kept_for_its_facts_not_its_prompt_alone(open_):
    svc = open_()
    change = build.gathered(svc, 1)
    batch = _read(svc).batches[0]
    facts = change.facts(batch)
    key = build.chapter_key("big", "the prompt", facts)
    assert build.chapter_key("big", "the prompt", facts.model_copy(update={"batch": batch.model_copy(update={"id": "B7"})})) == key
    moved = facts.model_copy(deep=True)
    moved.causes[0].at.col += 4
    others = [build.chapter_key("big", "the prompt", moved), build.chapter_key("small", "the prompt", facts),
              build.chapter_key("big", "a prompt", facts)]
    assert len({key, *others}) == 4


def test_fresh_asks_again_and_replaces_what_was_kept(open_):
    svc = open_()
    _read(svc)
    before = svc.store.get_blob(1, build.ANSWERS)

    def other(system, user):
        out = read_answer(system, user)
        if read_step(user) == READ_TITLES[1]:
            out["now"]["text"] = "`Uart` gains `flags`."
        return out
    svc.big.answer = other
    read = _read(svc, fresh=True)
    assert len(svc.big.prompts) == 12 and read.chapters[1].now.text == "`Uart` gains `flags`."
    after = svc.store.get_blob(1, build.ANSWERS)
    assert after != before and set(before) - set(after) == set()
    assert _same(_read(svc), read) and len(svc.big.prompts) == 12


def test_stopping_half_way_loses_no_answer(open_):
    def answer(system, user):
        if stop and len(svc.big.prompts) == 4:
            raise KeyboardInterrupt
        return read_answer(system, user)
    stop, svc = True, None
    svc = open_(answer)
    with pytest.raises(KeyboardInterrupt):
        _read(svc)
    assert svc.store.get_blob(1, "guided_read") is None
    stop = False
    read = _read(svc)
    assert len(svc.big.prompts) == 4 + 3 and {c.source for c in read.chapters} == {"model"}      # its fourth is asked again


# ------------------------------------------------------------------ what fails
def _failing(*steps):
    return lambda system, user: LlmError("no answer") if read_step(user) in steps else read_answer(system, user)


def test_one_failing_chapter_leaves_the_others(open_):
    svc = open_(_failing(READ_TITLES[1]))
    read = _read(svc)
    assert [c.source for c in read.chapters] == ["model", "none", "model", "model"]
    assert read.chapters[1].snippets and [n for n in read.notes if n.startswith("chapter B2: ") and "no answer" in n]
    assert (read.calls, read.tokens) == (7, (700, 70))     # its fresh try is spent too
    opening = svc.big.prompts[-1]
    [row] = [r for r in opening.splitlines() if READ_TITLES[1] in r]
    assert "driver/uart.h" in row and "flags" not in opening and "hal_write takes" not in opening      # title and files only
    svc.big.answer = read_answer                           # the failure isn't kept: it is tried again next time
    n = len(svc.big.prompts)
    again = _read(svc)
    assert _steps(svc.big, n) == [READ_TITLES[1], "opening"] and {c.source for c in again.chapters} == {"model"}


def test_a_chapter_with_nothing_right_is_asked_again_next_time(open_):
    svc = open_(lambda s, u: {} if read_step(u) == READ_TITLES[3] else read_answer(s, u))
    assert _read(svc).chapters[3].source == "none"
    n = len(svc.big.prompts)
    _read(svc)
    assert set(_steps(svc.big, n)) == {READ_TITLES[3]}


def test_a_spent_budget_leaves_the_smallest_batches_plain(open_):
    svc = open_(tier1_per_review=3)
    read = _read(svc)
    assert len(svc.big.prompts) == 3 and read.calls == 3
    by = sorted(read.batches, key=lambda b: -b.reach)
    plain = {c.batch for c in read.chapters if c.source == "none"}
    assert plain == {b.id for b in by[2:]}
    assert (read.headline, read.whole, read.systems, read.passes) == (READ_TITLES[0], "", [], [])
    assert any("tier-1 AI calls" in n and all(b in n for b in plain) for n in read.notes)
    refused = [c for c in svc.ledger.usage(1)["calls"] if c["outcome"] == "refused"]
    assert len(refused) == 1                               # no further call is even tried
    svc.cfg.llm.budget.tier1_per_review = 40               # what was answered is there when the budget is raised
    assert _steps(svc.big, 3) == [] and _read(svc).calls == 3


def test_an_opening_can_rest_on_titles_alone(open_):
    def answer(system, user):
        out = _failing(*READ_TITLES)(system, user)
        if read_step(user) == "opening":
            out["headline"]["text"] = "Long writes now fail"
        return out
    svc = open_(answer)
    read = _read(svc)
    assert {c.source for c in read.chapters} == {"none"} and read.headline == "Long writes now fail" and read.systems


def test_a_failed_opening_leaves_the_first_batchs_title(open_):
    svc = open_(_failing("opening"))
    read = _read(svc)
    assert (read.headline, read.whole, read.systems) == (READ_TITLES[0], "", []) and read.notes
    n = len(svc.big.prompts)
    _read(svc)
    assert set(_steps(svc.big, n)) == {"opening"}


def test_failed_batching_stores_nothing(open_):
    svc = open_(_failing("batches"))
    with pytest.raises(ReadFailed, match="no answer"):
        _read(svc)
    assert svc.store.get_blob(1, "guided_read") is None and set(_steps(svc.big)) == {"batches"}


def test_a_new_run_of_the_review_drops_the_old_read(open_):
    svc = open_()
    _read(svc)
    kept = svc.store.get_blob(1, build.ANSWERS)
    svc.strong = None
    for mode in ("full", "changes"):
        svc.store.put_blob(1, "guided_read", {"old": True})
        run_review(1, svc, mode=mode)
        assert svc.store.get_blob(1, "guided_read") is None
        assert svc.store.get_blob(1, build.ANSWERS) == kept
    svc.store.put_blob(1, "guided_read", {"old": True})    # even one that fails at once
    svc.source.load = lambda cls: 1 / 0
    run_review(1, svc)
    assert svc.store.get_blob(1, "guided_read") is None


def test_a_review_run_again_meanwhile_gets_no_read_of_its_old_facts(open_):
    def answer(system, user):
        if read_step(user) == "opening":
            svc.store.set_review_status(1, "running")
        return read_answer(system, user)
    svc = None
    svc = open_(answer)
    with pytest.raises(ReadFailed, match="running"):
        _read(svc)
    assert svc.store.get_blob(1, "guided_read") is None and svc.store.get_blob(1, build.ANSWERS)


def test_a_run_that_came_and_went_meanwhile_is_noticed_too(open_):
    def answer(system, user):
        if read_step(user) == "opening":
            svc.store._exec("UPDATE stages SET started_at='2030-01-01T00:00:00+00:00' WHERE name='facts'")
        return read_answer(system, user)
    svc = None
    svc = open_(answer)
    with pytest.raises(ReadFailed, match="run again"):
        _read(svc)
    assert svc.store.get_blob(1, "guided_read") is None


def test_the_weak_model_alone_writes_it_all(open_):
    svc = open_(weak=True)
    assert svc.strong is None and svc.cfg.llm.strong is None
    read = _read(svc)
    assert (read.model, read.calls, read.notes) == ("small", 6, []) and {c.source for c in read.chapters} == {"model"}
    assert read.systems and read.passes


# ------------------------------------------------------------------ the opening
def _opening(open_, **parts):
    """The read whose opening is the scripted one with some parts replaced; each call is made from the prompt's ids."""
    def answer(system, user):
        out = read_answer(system, user)
        if read_step(user) == "opening":
            for k, v in parts.items():
                out[k] = v(out[k]) if callable(v) else v
        return out
    svc = open_(answer)
    return _read(svc), svc


def test_passes_between_unjoined_components_are_dropped(open_):
    read, svc = _opening(open_, passes=lambda ps: [*ps, {"src": ps[0]["src"], "dst": ps[2]["dst"], "text": "sends bytes"}])
    assert [(p.src, p.dst) for p in read.passes] == [("app", "service"), ("service", "driver"), ("driver", "hal")]
    assert _steps(svc.big).count("opening") == 2 and any(n.startswith("opening: ") and "pass 4" in n for n in read.notes)


def test_a_pass_needs_both_its_ends_in_the_picture(open_):
    read, _ = _opening(open_, systems=lambda s: s[:3])
    assert [s.name for s in read.systems] == ["app", "service", "driver"]
    assert [(p.src, p.dst) for p in read.passes] == [("app", "service"), ("service", "driver")]


def test_a_component_never_listed_is_dropped_alone(open_):
    read, _ = _opening(open_, systems=lambda s: [*s, {"component": "M99", "text": "Keeps the time."}])
    assert len(read.systems) == 4 and read.whole and read.passes


def test_a_picture_of_fewer_than_three_systems_is_asked_for_once_more(open_):
    read, svc = _opening(open_, systems=lambda s: s[:2])
    assert _steps(svc.big).count("opening") == 2 and len(read.systems) == 2


@pytest.mark.parametrize("text", [
    "The `zebra` call now fails", "Writes over 65 bytes now fail", "The story of long writes", "B1 refuses long writes",
    "Nobody checks the result of `uart_send`", "Nothing calls the logger", ""])
def test_a_headline_that_fails_gives_way_to_the_first_batchs_title(open_, text):
    read, svc = _opening(open_, headline={"text": text, "cites": ["B1"]})
    assert read.headline == READ_TITLES[0] and read.whole and read.systems
    assert _steps(svc.big).count("opening") == 2


def test_a_headline_past_14_words_is_asked_for_once_more(open_):
    long = "Sending more than 64 bytes to the UART now fails, and the driver counts each of the failures"
    read, svc = _opening(open_, headline={"text": long + ".", "cites": ["B1"]})
    assert _steps(svc.big).count("opening") == 2 and "14 words" in svc.big.prompts[-1]
    assert read.headline == long                           # true, only long


@pytest.mark.parametrize("text, kept", [
    ("Long writes now fail. Every caller of `uart_send` checks the result.", None),       # logger_flush doesn't
    ("Long writes now fail. Nobody calls `uart_send`.", None),
    ("Long writes now fail. `logger_flush` checks the result.", None),
    ("Long writes now fail. `uart_send` returned `-2` before.", None),
    ("Long writes now fail. Nobody checks `len`.", "Long writes now fail. Nobody checks `len`, in the parsed code."),
    ("Long writes now fail. Nobody else calls `uart_send`.", "Long writes now fail. Nobody else calls `uart_send`."),
    ("5 changelists come in 4 batches. The first refuses long writes.",
     "5 changelists come in 4 batches. The first refuses long writes."),
    ("6 changelists come in 4 batches. The first refuses long writes.", None)])
def test_the_paragraph_is_held_to_the_chapters_rules(open_, text, kept):
    def answer(system, user):
        out = read_answer(system, user)
        if read_step(user) == READ_TITLES[0]:
            out["now"]["text"] = out["now"]["text"].replace("sends nothing at all", "is refused by its `len`")
        if read_step(user) == "opening":
            out["whole"] = {"text": text, "cites": ["B1"]}
        return out
    read = _read(open_(answer))
    assert read.whole == (kept or "") and read.systems
    assert kept or any("whole" in n for n in read.notes)


def test_the_opening_is_given_no_open_check(open_):
    svc = open_()
    _read(svc)
    [text] = [p for p in svc.big.prompts if read_step(p) == "opening"]
    assert "new return value" not in text and "Not judged" not in text


def test_the_openings_prompt_stays_within_its_limit():
    batches = [Batch(id=f"B{i}", title=f"Batch number {i} " + "x" * 400, parts=[f"P{i}"], files=[f"d{i}/f{k}.c" for k in range(50)])
               for i in range(1, 13)]
    said = Said(text="It writes. " * 400, cites=["C1"])
    told = [Chapter(batch=b.id, before=said, now=said, unknown=[said] * 3) for b in batches]
    blocks = [Block(f"M{i}", f"dir{i}", "low", batches[i - 1].files, [f"fn_{i}_{k}" for k in range(90)], [f"B{i}"])
              for i in range(1, 13)]
    joints = [Joint(f"W{i}", f"M{i}", f"M{i + 1}", [f"`fn_{i}_{k}` calls `g{k}`" for k in range(40)]) for i in range(1, 12)]
    f = OpeningFacts(batches, told, blocks, joints, ChapterFacts(batch=batches[0]))
    for limit in (9000, 14000, 40000, 153600, 400000):
        asked = prompt(f, limit)
        assert len(asked.text) <= limit
        assert all(f"\nB{i} | Batch number {i} " in asked.text for i in range(1, 13))
    assert asked.text.count(said.text) == 12 * 5           # the last limit has room for every text


# ------------------------------------------------------------------ what it was read from
def test_a_file_changed_since_the_run_is_named(open_, fx):
    svc = open_()
    path = fx.root / "app/main.c"
    was = path.stat()
    try:
        os.utime(path, (time.time() + 60,) * 2)
        read = _read(svc)
    finally:
        os.utime(path, ns=(was.st_atime_ns, was.st_mtime_ns))
    [note] = read.notes
    assert "app/main.c" in note and "since" in note and "uart.c" not in note


def test_a_changed_file_is_read_as_the_run_stored_it(open_, fx):
    svc = open_()
    path = fx.root / "driver/uart.c"
    text = path.read_text()
    try:
        path.write_text("int zebra;\n")
        read = _read(svc)
    finally:
        path.write_text(text)
    assert read.notes == [] and "zebra" not in read.model_dump_json() and read.chapters[0].connections


# ------------------------------------------------------------------ the command
@pytest.fixture
def command(monkeypatch):
    def run(svc, *args):
        monkeypatch.setattr("codetortoise.cli._workspace", lambda a, review=None: SimpleNamespace(svc=svc))
        return main(["guided-read", "--config", "x.yaml", *args])
    return run


def test_the_command_prints_what_came_out(open_, command, capsys):
    svc = open_(_failing(READ_TITLES[1]))
    assert command(svc, "1") == 0
    out = capsys.readouterr().out
    assert "B3  The logger gets a level  (CL 103, CL 104 part, CL 105)" in out
    assert "whole" in next(r for r in out.splitlines() if r.startswith("B1  "))
    assert "no explanation" in next(r for r in out.splitlines() if r.startswith("B2  "))
    assert "chapter B2: " in out and "7 calls" in out and "700 tokens in, 70 out" in out


def test_a_chapter_that_lost_something_says_so(open_):
    svc = open_()
    read = _read(svc)
    read.chapters[0].dropped = ["connection 1: x", "connection 2: y"]
    assert "2 parts dropped" in next(r for r in summary(read) if r.startswith("B1  "))


def test_a_dry_run_sends_nothing(open_, command, capsys):
    svc = open_()
    assert command(svc, "1", "--dry-run") == 0
    out = capsys.readouterr().out
    assert svc.big.prompts == [] and svc.store.get_blob(1, "guided_read") is None and svc.ledger.tier1_used(1) == 0
    assert "P1  CL 101  driver/uart.c: uart_send" in out
    assert "batching prompt" in out and "estimate" in out and "tokens" in out
    none = open_(None, copy=False)                         # no model is needed to look
    assert dry_run(none, 1, say=lambda line: None) is None


def test_the_command_says_why_it_cannot(open_, command, capsys):
    svc = open_(None)
    assert command(svc, "1") == 1
    assert "no model is configured" in capsys.readouterr().err
    svc.strong = ScriptedLlm(read_answer)
    assert command(svc, "99") == 1
    assert "no review 99" in capsys.readouterr().err
    svc.store.set_review_status(1, "running")
    assert command(svc, "1") == 1
    assert "running" in capsys.readouterr().err
    svc.store.set_review_status(1, "done")
    svc.strong = ScriptedLlm(_failing("batches"))
    assert command(svc, "1") == 1
    assert "no answer" in capsys.readouterr().err
    run_review(1, svc, mode="changes")
    for args in ((), ("--dry-run",)):
        assert command(svc, "1", *args) == 1
        assert "analysis" in capsys.readouterr().err
