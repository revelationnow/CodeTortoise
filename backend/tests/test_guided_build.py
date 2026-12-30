"""The whole guided read of a finished review: batches, chapters, opening (spec 2026-12-24-guided-read §5.1, §7)."""
import gc
import json
import os
import re
import shutil
import subprocess
import sys
import time
import weakref
from collections import Counter
from types import SimpleNamespace

import pytest
from guided_workspace import _on_disk
from helpers import make_services
from scripted_llm import READ_SHORTS, READ_TITLES, ScriptedLlm, read_answer, read_step
from test_guided_chapters import told
from test_guided_parts import _change

from codetortoise.cli import main
from codetortoise.gates import Sources, _Spans
from codetortoise.guided import build, lookup
from codetortoise.guided.build import ReadFailed, build_read, dry_run, gathered, summary
from codetortoise.guided.facts import ChapterFacts
from codetortoise.guided.model import Batch, Chapter, Dispute, GuidedRead, Point, Said, Topic
from codetortoise.guided.parts import Part
from codetortoise.guided.places import MOST_REACHED, count_users, find_causes, find_places
from codetortoise.llm.client import LlmError, LlmUnreachable
from codetortoise.llm.opening import Block, Joint, OpeningFacts, prompt
from codetortoise.pipeline import run_review
from codetortoise.stories import StorySet

ENGINE = READ_TITLES[-1]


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


def lacking(svc, *lacks):
    """The read there is, as if no model had answered for these, or for anything: they are asked for again."""
    read = svc.store.get_blob(1, "guided_read")
    lacks = lacks or ("reasons", "batches", *(b["id"] for b in read["batches"]), "opening")
    svc.store.put_blob(1, "guided_read", read | {"lacks": [*lacks]})


def _replies(svc):
    """What is kept: key -> the reply and which call gave it."""
    return {k: svc.store.get_blob(1, k) for k in svc.store.blob_keys(1, "guided_answer:")}


def _steps(llm, start=0):
    return [read_step(p) for p in llm.prompts[start:]]


def _same(a, b):
    skip = {"calls", "tokens"}
    return a.model_dump(exclude=skip) == b.model_dump(exclude=skip)


# ------------------------------------------------------------------ the demo
def test_the_demo_read_is_whole_and_stored(open_):
    svc = open_()
    read = _read(svc)
    assert sorted(_steps(svc.big)) == sorted(["reasons", "check", "batches", *READ_TITLES, "points", "opening"])
    assert GuidedRead.model_validate(svc.store.get_blob(1, "guided_read")) == read
    assert [b.title for b in read.batches] == READ_TITLES
    assert [c.batch for c in read.chapters] == [b.id for b in read.batches] == ["B1", "B2", "B3", "B4"]
    assert {c.source for c in read.chapters} == {"model"} and not any(c.dropped for c in read.chapters)
    assert (read.notes, read.model, read.version) == ([], "big", build.VERSION)
    assert (read.calls, read.tokens) == (9, (900, 90)) and svc.ledger.read_used(1) == 9
    assert read.headline == "Sending over 64 bytes to the UART now fails, and the failure is counted"
    assert [b.short for b in read.batches] == READ_SHORTS
    assert [c.kind for c in read.chapters] == ["changed", "new", "changed", "fix"]
    assert all(c.issue and c.solution for c in read.chapters)
    assert [p.kind for p in read.chapters[0].points] == ["check", *["reason"] * (len(read.chapters[0].points) - 1)]
    assert all(p.kind == "reason" for c in read.chapters[1:] for p in c.points)
    assert [(s.name, s.batches) for s in read.systems] == [
        ("app", []), ("service", ["B2"]), ("driver", ["B1", "B3"]), ("hal", ["B3"])]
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


def test_reach_counts_every_function_that_uses_the_change(fx, tmp_path):
    """Those naming a changed struct or macro too, however many are listed, and in files no parse of the review holds."""
    users = "".join(f"int m{i}(void)\n{{\n    return MOST;\n}}\n" for i in range(9))
    ws = _change(tmp_path, {"a.h": "#define MOST 64\nstruct S { int n; };\n",
                            "b.c": '#include "a.h"\nint n(struct S *s)\n{\n    return s->n;\n}\nint k = MOST;\n' + users,
                            "t.inc": "1, 2\n", "far.c": '#include "a.h"\nint far(void)\n{\n    return MOST;\n}\n'},
                 {"a.h": "#define MOST 32\nstruct S { int n; int more; };\n"}).c
    fx2 = SimpleNamespace(root=ws.root, compile_commands=tmp_path / "compile_commands.json")
    svc = make_services(fx2, tmp_path / "data")
    svc.cfg.analysis.tu_budget = 1
    rid = svc.store.create_review("m", "owner", [11])
    run_review(rid, svc)
    change = build.gathered(svc, rid)
    [reach] = change.reach.values()
    assert len(change.x.c.after) == 1 and [n for n in reach if n.endswith(".c:far") or n.endswith(".c:m0")]
    assert len(reach) == 11                                # n, m0 to m8 and far; the variable is in no function
    [batch] = build.by_story(change.parts, change.ss, change.runs, change.reach, change.uses, {})
    assert batch.reach == 11 and len([p for p in change.facts(batch).places if p.kind == "use"]) <= 2 * 5
    assert [os.path.basename(f) for f in change.files] == ["a.h", "b.c", "far.c", "t.inc"]


def test_counting_users_keeps_no_tree_and_stops_at_200(tmp_path, monkeypatch):
    """A type of a much used header may be named in thousands of files."""
    alive, most, read = weakref.WeakSet(), [], []

    class Watched(lookup._Code):
        def __init__(self, src, path, *more):
            super().__init__(src, path, *more)
            gc.collect()
            alive.add(self)
            most.append(len(alive))
            read.append(os.path.basename(path))
    many = {f"m{k}.{'cpp' if k % 2 else 'c'}": '#include "a.h"\n' + "".join(
        f"int u{k}_{i}(struct S *s)\n{{\n    return sizeof(struct S) + {i};\n}}\n" for i in range(60)) for k in range(6)}
    s = _change(tmp_path, {"a.h": "struct S { int n; };\n", "b.c": '#include "a.h"\nint n;\n', **many},
                {"a.h": "struct S { int n; int more; };\n"})
    paths = [str(p) for p in sorted((tmp_path / "ws").glob("*.c*"))]
    src = Sources(s.x, _on_disk)
    causes = find_causes(s.x, src, [], s.x.c.dm.types)
    monkeypatch.setattr(lookup, "_Code", Watched)
    held = set(src._trees)
    few = count_users(s.x, src, causes, {"one", "two"}, lambda h: paths[:3], _on_disk)
    assert len(few) == 2 + 2 * 60 and {"one", "two"} < few and set(src._trees) == held
    gc.collect()
    assert not alive and max(most) <= 2                    # a file's, and that of a header its types are looked up in
    read.clear()
    assert len(count_users(s.x, src, causes, set(), lambda h: paths, _on_disk)) == MOST_REACHED == 200
    assert "m3.cpp" in read and "m4.c" not in read         # the rest isn't even parsed
    read.clear()
    full = {str(i) for i in range(200)}
    assert count_users(s.x, src, causes, full, lambda h: paths, _on_disk) == full and read == []


def test_files_that_only_name_a_type_are_not_kept(tmp_path):
    many = {f"m{k:02}.c": f'#include "a.h"\n/* no struct S */\nint n{k};\n' for k in range(30)}
    s = _change(tmp_path, {"a.h": "struct S { int n; };\n", "b.c": '#include "a.h"\nint n;\n', **many,
                           "z.c": '#include "a.h"\nint z(struct S *s)\n{\n    return sizeof(struct S);\n}\n'},
                {"a.h": "struct S { int n; int more; };\n"})
    paths = [str(p) for p in sorted((tmp_path / "ws").glob("*.c"))]
    src = Sources(s.x, _on_disk)
    causes = find_causes(s.x, src, [], s.x.c.dm.types)
    held = set(src._trees)
    places = find_places(s.x, src, causes, [], lambda h: paths, _on_disk)
    assert [p.label for p in places] == ["z"] * len(places) and places
    assert len(set(src._trees) - held) <= 2


def test_what_no_part_changes_is_looked_up_once(open_, monkeypatch):
    """A real review has thousands of parsed files and dozens of parts: what is indexed of the files is shared."""
    svc, built = open_(), Counter()
    for owner, name in ((lookup.Look, "__init__"), (_Spans, "__init__"), (lookup, "_definitions")):
        def count(*args, real=getattr(owner, name), what=(owner.__name__, name), **kw):
            built[what] += 1
            return real(*args, **kw)
        monkeypatch.setattr(owner, name, count)
    c = build.gathered(svc, 1)
    batches = build.by_story(c.parts, c.ss, c.runs, c.reach, c.uses, c.cls_text)
    assert len(c.parts) == 8 and len([c.facts(b) for b in batches]) > 3
    assert built == {("Look", "__init__"): 1, ("_Spans", "__init__"): 1, (lookup.__name__, "_definitions"): 2}


def test_a_shared_lookup_forgets_what_it_passed_through(demo):
    """Nothing of a dropped tree stays: a node of it is no node of the tree parsed next."""
    look = lookup.Look(demo.x, Sources(demo.x, demo.read_text))
    f = next(f for f in demo.x.fa.values() if f.name == "uart_errors")
    with look.passing():
        assert look._leaving(look.code(f.file), f, look.definition(f, "after"))
    assert not look._code and not look._def and not look._leaves and not look.src._trees


def test_a_reach_of_200_is_told_as_200_or_more():
    part = [Part(id=f"P{i}", kind="file", files=["a.h"], cls=[], names=[]) for i in (1, 2)]
    reach = {"P1": {f"a{i}" for i in range(150)}, "P2": {f"b{i}" for i in range(150)}}
    [b] = build.by_story(part, StorySet(summary=""), [], reach, set(), {})
    assert b.reach == 200
    for n, said in ((1, "1 function that"), (199, "199 functions that"), (200, "200 or more functions that")):
        told = [Chapter(batch=b.id, solution=Topic(title="It writes", what="It writes.", cites=["C1"]))]
        batch = b.model_copy(update={"reach": n})
        assert f"reaches {said}" in prompt(OpeningFacts([batch], told, [], [], ChapterFacts(batch=batch)), 40000).text


# ------------------------------------------------------------------ after the chapters
def test_a_reason_is_asked_for_once_a_read(open_):
    """Every batch still says that no reason is given."""
    svc = open_()
    read = _read(svc)
    asked = [(p.cl, p.ask) for c in read.chapters for p in c.points if p.kind == "reason"]
    parts = Counter(c.cl for b in read.batches for c in b.cls)
    assert len(asked) == len(set(asked)) == len(parts) and max(parts.values()) > 1
    assert all(any(g.text for g in build.gaps(b, read.reasons)) for b in read.batches)


def test_a_refused_title_of_a_batch_is_nowhere_in_the_read(open_):
    def answer(system, user):
        out = read_answer(system, user)
        if read_step(user) == "points":
            bad = [i for i, text in re.findall(r"^(S\d+) \| title \| (.*)$", user, re.M) if text == ENGINE]
            for v in out["sentences"]:
                v["right"] = v["id"] not in bad
        return out
    svc = open_(answer)
    read = _read(svc)
    assert ENGINE not in GuidedRead.model_validate(svc.store.get_blob(1, "guided_read")).batches[3].title
    assert read.batches[3].title.startswith("Changes to ") and len({b.short for b in read.batches}) == 4
    assert read.chapters[3].taken_out and ENGINE not in next(p for p in svc.big.prompts if read_step(p) == "opening")


# ------------------------------------------------------------------ reuse
def test_a_second_run_asks_nothing(open_):
    svc = open_()
    first = _read(svc)
    second = _read(svc)
    assert len(svc.big.prompts) == 9 and _same(first, second)
    assert (second.calls, second.tokens) == (0, (0, 0))


def test_a_second_run_repeats_the_notes_of_kept_answers(open_):
    def answer(system, user):
        out = read_answer(system, user)
        if read_step(user) == READ_TITLES[3]:
            out["unknown"] = [{"text": "Why `zebra`?", "cites": ["C1"]}]
        return out
    svc = open_(answer)
    first = _read(svc)
    assert len(svc.big.prompts) == 10 and any("B4" in n and "zebra" in n for n in first.notes)
    assert _same(first, _read(svc)) and len(svc.big.prompts) == 10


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
            out["solution"]["what"] = "Each step adds 5."
        return out
    svc = open_(answer)
    old = _read(svc)
    _stepping(svc, 5)
    _run_again(svc)
    new = _read(svc)
    assert sorted(_steps(svc.big, 9)) == sorted(["reasons", "batches", READ_TITLES[3], "points", "opening"])
    assert new.chapters[:3] == old.chapters[:3] and new.chapters[3].snippets != old.chapters[3].snippets
    assert (new.calls, new.tokens) == (5, (500, 50))


def test_a_kept_chapter_takes_the_number_its_batch_has_now(open_):
    merged = "Long writes are refused, and the struct grows"

    def answer(system, user):
        if read_step(user) == "batches" and regroup:
            a = read_answer(system, user)["batches"]
            both = [i for b in a if b["title"] in READ_TITLES[:2] for i in b["items"]]
            return {"batches": [b for b in a if b["title"] not in READ_TITLES[:2]] + [{"title": merged, "items": both}]}
        if read_step(user) == merged:
            return {"kind": "changed", "issue": told("They passed.", ["C1"]),
                    "solution": told("Writes over 64 bytes fail.", ["C1"])}
        out = read_answer(system, user)
        if read_step(user) == READ_TITLES[3]:
            out["unknown"] = [{"text": "Why `zebra`?", "cites": ["C1"]}]
        return out
    regroup = False
    svc = open_(answer)
    old = _read(svc)
    regroup = True
    svc.store.replace_blobs(1, [k for k, v in _replies(svc).items() if v["purpose"] == "read_batches"], [], {})
    n = len(svc.big.prompts)
    lacking(svc, "batches")
    new = _read(svc)
    assert _steps(svc.big, n) == ["batches", merged, "points", "opening"]
    assert [c.batch for c in new.chapters] == ["B1", "B2", "B3"]
    assert new.chapters[2].model_copy(update={"batch": "B4"}) == old.chapters[3]
    assert [n for n in new.notes if "zebra" in n] == [n.replace("B4", "B3") for n in old.notes if "zebra" in n] != []


def _with_text(svc, change):
    """The same changelists, but each file's text after them goes through `change(path, text)`."""
    load = svc.source.load

    def other(cls):
        cs = load(cls)
        for f in cs.files:
            for t in (f, f.per_cl[-1]) if f.per_cl else (f,):
                t.after = change(f.local, t.after)
        return cs
    svc.source.load = other


def _run_again(svc):
    svc.strong = None                                      # the analysis itself asks no model
    run_review(1, svc)
    svc.strong = svc.big


def test_an_unrelated_new_function_asks_nothing_for_the_other_batches(open_):
    """Every node of the change gets another number: no prompt says so, and no other batch is touched."""
    svc = open_()
    old = _read(svc)
    _with_text(svc, lambda path, text: "static int aaa(int n)\n{\n    return n + 1;\n}\n" + text
               if path.endswith("engine.cpp") else text)
    _run_again(svc)
    new = _read(svc)
    assert len(new.runs) > len(old.runs)
    assert sorted(_steps(svc.big, 9)) == sorted(["reasons", "batches", ENGINE, "points", "opening"])


def test_a_kept_opening_is_held_to_the_facts_of_today(open_, fx):
    """Its prompt is the same: the chapters say what they said. That a new file calls `uart_send` makes it wrong."""
    claim = "Nobody else calls `uart_send`."

    def answer(system, user):
        out = read_answer(system, user)
        if read_step(user) == "opening":
            out["systems"][2]["text"] = claim
        return out
    svc = open_(answer)
    kept = _read(svc).systems[2].does
    assert kept == claim.replace("else", "else outside tests")
    n, later = len(svc.big.prompts), fx.root / "app/later.c"
    try:
        later.write_text('#include "../driver/uart.h"\nvoid later(void)\n{\n    uart_send(0, 0, 65);\n}\n')
        lacking(svc, "opening")
        read = _read(svc)
    finally:
        later.unlink()
    assert read.systems[2].does == kept[:-1] + ", in the code this review has read." and _steps(svc.big, n).count("opening") == 1
    assert "These entries of it have problems" in svc.big.prompts[-1]     # the first reply was there, its retry is real


def test_only_the_replies_of_the_model_asked_first_are_used_again(open_):
    svc = open_(_failing(ENGINE))
    small = svc.llm = Counting(read_answer, "small")
    assert {c.source for c in _read(svc).chapters} == {"model"} and _steps(small) == [ENGINE]
    svc.big.answer = read_answer
    n = len(svc.big.prompts)
    lacking(svc, f"B{READ_TITLES.index(ENGINE) + 1}")
    _read(svc)
    assert _steps(svc.big, n) == [ENGINE] and len(small.prompts) == 1
    svc.strong = None
    read = _read(svc)
    assert read.model == "small" and sorted(_steps(small, 1)) == sorted(
        {"reasons", "check", *READ_TITLES, "opening"} - {ENGINE})     # the batches stay (R76); it says the same, which was judged


def test_a_first_reply_is_kept_when_its_retry_is_stopped(open_):
    def answer(system, user):
        out = read_answer(system, user)
        if read_step(user) == READ_TITLES[0]:
            if "Your previous answer was" in user and stop:
                raise KeyboardInterrupt
            if "Your previous answer was" not in user:
                out["solution"]["what"] = "The `zebra` call fails."
        return out
    stop, svc = True, None
    svc = open_(answer)
    with pytest.raises(KeyboardInterrupt):
        _read(svc)
    assert [c["outcome"] for c in svc.ledger.usage(1)["calls"]] == ["ok"] * 4 + ["failed"]
    stop, n = False, len(svc.big.prompts)
    read = _read(svc)
    assert "Your previous answer was" in svc.big.prompts[n] and _steps(svc.big, n).count(READ_TITLES[0]) == 1
    assert read.calls == 6 and read.chapters[0].solution.what.startswith("A write longer than 64 bytes")


def test_a_reply_put_right_by_its_retry_is_used_again_with_it(open_):
    svc = open_(lambda s, u: {} if read_step(u) == ENGINE and "Your previous answer was" not in u else read_answer(s, u))
    first = _read(svc)
    n = len(svc.big.prompts)
    assert {c.source for c in first.chapters} == {"model"} and _same(_read(svc), first) and len(svc.big.prompts) == n


def _slip(case):
    """A model whose first answer is true but for its style, and whose second, asked for that, gives nothing right."""
    step = {"chapter": ENGINE, "opening": "opening", "batches": "batches"}[case]

    def answer(system, user):
        user = re.sub(r"(THE BATCH: .*)!$", r"\1", user, flags=re.M)      # the title kept with its slip
        out = read_answer(system, user)
        if read_step(user) != step:
            return out
        again = "Your previous answer was" in user
        if case == "chapter":
            out["solution"]["what"] = "Each step simply adds 3."
            return {"solution": told("It calls `zebra`.", ["C1"])} if again else out
        if case == "opening":
            out["headline"]["text"] = "Sending more than 64 bytes to the UART now fails, and the driver counts each of the failures"
            return {"headline": {"text": "The `zebra` call fails", "cites": ["B1"]}} if again else out
        out["batches"][0]["title"] += "!"
        return {"batches": []} if again else out
    return answer


@pytest.mark.parametrize("case", ["chapter", "opening", "batches"])
def test_a_retry_that_gave_nothing_right_is_not_paid_for_twice(open_, case):
    svc = open_(_slip(case))
    first = _read(svc)
    assert first.calls == 10 and {c.source for c in first.chapters} == {"model"}
    for _ in range(2):
        again = _read(svc)
        assert again.calls == 0 and _same(again, first)
    assert len(svc.big.prompts) == 10


def test_a_retry_that_failed_is_asked_for_again(open_):
    def answer(system, user):
        out = _slip("chapter")(system, user)
        return LlmError("no answer") if "Your previous answer was" in user else out
    svc = open_(answer)
    first = _read(svc)
    assert first.calls == 10
    for n in (11, 12):
        with pytest.raises(ReadFailed, match="no answer"):                       # there is nothing new to store
            _read(svc)
        assert len(svc.big.prompts) == n and svc.store.get_blob(1, "guided_read") == json.loads(first.model_dump_json())


def test_a_rerun_asks_only_for_the_verdicts_that_are_missing(open_):
    checks, silent = [], [True]

    def answer(system, user):
        out = read_answer(system, user)
        if read_step(user) == "check":
            checks.append(user)
            if len(checks) > 1 and silent[0]:
                return LlmError("no answer")
            if len(checks) == 1:
                out["questions"] = out["questions"][1:]
        return out
    svc = open_(answer)
    assert _read(svc).calls == 10
    silent[0] = False
    assert _read(svc).calls == 1 and checks[2] == checks[1]
    assert _read(svc).calls == 0


def test_a_kept_reply_that_no_longer_reads_is_asked_for_again(open_):
    svc = open_()
    first = _read(svc)
    for key in _replies(svc):
        svc.store.put_blob(1, key, {"reply": 7})
    svc.store.put_blob(1, "guided_answers", {"old": {}})
    lacking(svc)
    assert _same(_read(svc), first) and len(svc.big.prompts) == 17     # a text that was judged stays judged


def test_fresh_asks_again_and_replaces_what_was_kept(open_):
    svc = open_()
    _read(svc)
    before = _replies(svc)

    def other(system, user):
        out = read_answer(system, user)
        if read_step(user) == READ_TITLES[2]:
            out["solution"]["what"] = "`Uart` gains `flags`."
        return out
    svc.big.answer = other
    read = _read(svc, fresh=True)
    assert len(svc.big.prompts) == 18 and read.chapters[2].solution.what == "`Uart` gains `flags`."
    after = _replies(svc)
    assert after != before and set(before) - set(after) == set()
    assert _same(_read(svc), read) and len(svc.big.prompts) == 18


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
    assert len(svc.big.prompts) == 5 + 5 and {c.source for c in read.chapters} == {"model"}      # its fourth is asked again


# ------------------------------------------------------------------ why the changes exist
WHY = "A customer reported that long writes hang the logger."


def _described(svc, **texts):
    """The same changelists, some with another description: cl101="…"."""
    load = svc.source.load

    def other(cls):
        cs = load(cls)
        for m in cs.cls:
            m.description = texts.get(f"cl{m.cl}", m.description)
        return cs
    svc.source.load = other
    _run_again(svc)


def test_a_chapter_opens_with_why_its_changes_were_made(open_):
    svc = open_()
    _described(svc, cl101=f"uart: count tx stats\n\n{WHY}")
    read = _read(svc)
    assert [c.cl for c in read.reasons] == [101, 102, 103, 104, 105] and read.reasons[0].questions == []
    for b, ch in zip(read.batches, read.chapters, strict=True):
        there = 101 in [c.cl for c in b.cls]
        assert [(r.cl, r.text, r.quote) for r in ch.why] == [(101, WHY, WHY)] * there
    assert all(c.questions[0].about == "trigger" for c in read.reasons[1:])
    asked = {read_step(p): p for p in svc.big.prompts}
    assert f"R1 | What triggered it | CL 101's description | {WHY}" in asked[READ_TITLES[0]]
    assert "\nNobody says why." in asked[ENGINE]
    assert "Nobody says why. Tell" not in asked[READ_TITLES[0]]
    assert "CL 101  why: in its description: what triggered it" in summary(read)
    assert any(row.startswith("CL 102  why: no reason found; would ask: ") for row in summary(read))


def test_when_nobody_could_look_no_reason_is_said_to_be_missing(open_):
    svc = open_(_failing("reasons"))
    read = _read(svc)
    assert read.reasons == [] and {c.source for c in read.chapters} == {"model"} and not any(c.why for c in read.chapters)
    [note] = read.notes
    assert note.startswith("reasons: ") and "no answer" in note and "nobody looked why" in note
    svc.big.answer = read_answer                           # it is asked for again next time
    assert len(_read(svc).reasons) == 5


def test_a_chapter_without_an_explanation_still_opens_with_why(open_):
    svc = open_(_failing(*READ_TITLES))
    _described(svc, cl101=WHY)
    read = _read(svc)
    assert [(c.source, len(c.why)) for c in read.chapters][0] == ("none", 1)


def test_reasons_nobody_could_check_are_not_shown(open_):
    svc = open_(_failing("check"))
    _described(svc, cl101=WHY)
    read = _read(svc)
    assert read.reasons == [] and not any(c.why for c in read.chapters) and {c.source for c in read.chapters} == {"model"}
    [note] = read.notes
    assert "no answer" in note and "couldn't be checked" in note


def test_the_opening_is_told_no_reason_and_code_shows_them(open_):
    svc = open_()
    _described(svc, cl101=WHY)
    read = _read(svc)
    asked = next(p for p in svc.big.prompts if read_step(p) == "opening")
    assert WHY not in asked and "Leave out why the change was made" in asked
    rows = summary(read)
    at = next(i for i, r in enumerate(rows) if r.startswith("B1  "))
    assert rows[at + 1] == f"    Why: {WHY}" and sum("Why: " in r for r in rows) == 1


# ------------------------------------------------------------------ the second look at what was written
def _judged(change):
    """The demo's model, whose second look at what was written is changed by `change(verdicts by their text, answer)`."""
    def answer(system, user):
        out = read_answer(system, user)
        if read_step(user) == "points":
            ids = {text: i for i, text in re.findall(r"^([SP]\d+) \| (?:title \| )?(.*)$", user, re.M)}
            by = {v["id"]: v for v in (*out["sentences"], *out["points"])}
            change(lambda text: by[next(i for t, i in ids.items() if text in t)])
        return out
    return answer


def test_what_was_written_is_looked_at_once_before_the_opening_is(open_):
    svc = open_(_judged(lambda on: on("Shorter writes go out").update(right=False, why="Nothing shows it.")))
    read = _read(svc)
    assert _steps(svc.big)[-2:] == ["points", "opening"] and _steps(svc.big).count("points") == 1
    assert read.chapters[0].solution.hit == "" and read.chapters[0].lost == ["solution"]
    assert "Shorter writes go out" in svc.big.prompts[-2] and "Shorter writes go out" not in svc.big.prompts[-1]
    [note] = read.notes
    assert "Shorter writes go out" in note and "Nothing shows it." in note
    asked = svc.big.prompts[-2]
    assert re.findall(r"^BATCH (B\d)", asked, re.M) == ["B1", "B2", "B3", "B4"] and "every caller of `uart_send`" in asked
    assert svc.ledger.usage(1)["by_purpose"]["check_points"] == 1


def test_a_point_that_is_not_so_is_not_in_the_read_and_its_check_is(open_):
    svc = open_(_judged(lambda on: on("One long line").update(right=False, why="No.")))
    ch = _read(svc).chapters[0]
    assert {p.kind for p in ch.points} == {"reason"} and any(a.label == "Not judged" for a in ch.also)


def test_when_the_second_look_fails_nothing_is_to_fix(open_):
    def answer(system, user):
        out = _failing("points")(system, user)
        if read_step(user) == READ_TITLES[0]:
            out["points"][0]["kind"] = "fix"
        return out
    svc = open_(answer)
    read = _read(svc)
    assert read.chapters[0].points[0].kind == "check" and read.chapters[0].solution.hit and read.systems
    assert any(n.startswith("second look: ") and "no answer" in n for n in read.notes)
    svc.big.answer = lambda s, u: read_answer(s, u) if read_step(u) == "points" else answer(s, u)
    assert _read(svc).chapters[0].points[0].kind == "fix"  # it is asked for again next time


# ------------------------------------------------------------------ what fails
def _failing(*steps):
    return lambda system, user: LlmError("no answer") if read_step(user) in steps else read_answer(system, user)


def test_one_failing_chapter_leaves_the_others(open_):
    svc = open_(_failing(READ_TITLES[2]))
    read = _read(svc)
    assert [c.source for c in read.chapters] == ["model", "model", "none", "model"]
    assert read.chapters[2].snippets and [n for n in read.notes if n.startswith("chapter B3: ") and "no answer" in n]
    assert (read.calls, read.tokens) == (10, (1000, 100))   # its fresh try is spent too
    looked = svc.big.prompts[-2].split("\n\nWRITTEN OF BATCH B3, to be judged:")[1].split("\nBATCH B4")[0]
    assert re.findall(r"^[SP]\d+ \| (.*?) \|", looked, re.M) == ["title", "short name"]    # a page shows no more of it
    opening = svc.big.prompts[-1]
    [row] = [r for r in opening.splitlines() if READ_TITLES[2] in r]
    assert "driver/uart.h" in row and "flags" not in opening and "hal_write takes" not in opening      # title and files only
    svc.big.answer = read_answer                           # the failure isn't kept: it is tried again next time
    n = len(svc.big.prompts)
    again = _read(svc)
    assert _steps(svc.big, n) == [READ_TITLES[2], "points", "opening"] and {c.source for c in again.chapters} == {"model"}


def test_a_chapter_with_nothing_right_is_asked_again_next_time(open_):
    svc = open_(lambda s, u: {} if read_step(u) == READ_TITLES[3] else read_answer(s, u))
    assert _read(svc).chapters[3].source == "none"
    n = len(svc.big.prompts)
    _read(svc)
    assert set(_steps(svc.big, n)) == {READ_TITLES[3]}


def test_a_spent_budget_leaves_the_smallest_batches_plain(open_):
    svc = open_(read_per_review=5)
    read = _read(svc)
    assert len(svc.big.prompts) == 5 and read.calls == 5
    by = sorted(read.batches, key=lambda b: -b.reach)
    plain = {c.batch for c in read.chapters if c.source == "none"}
    assert plain == {b.id for b in by[2:]}
    assert (read.headline, read.systems, read.passes) == (READ_TITLES[0], [], [])
    assert any("5 AI calls for the explanation" in n and all(b in n for b in plain) for n in read.notes)
    refused = [c for c in svc.ledger.usage(1)["calls"] if c["outcome"] == "refused"]
    assert len(refused) == 1                               # no further call is even tried
    svc.cfg.llm.budget.read_per_review = 40               # what was answered is there when the budget is raised
    assert _steps(svc.big, 5) == [] and _read(svc).calls == 4


def test_the_budgets_note_names_only_what_it_stopped(open_):
    svc = open_(_failing(READ_TITLES[0]), read_per_review=6)       # the reasons, their check, the batches, two tries, one chapter
    read = _read(svc)
    look, note = [n for n in read.notes if "budget" in n]
    assert look.startswith("second look: AI budget: ")
    assert note.endswith("; no explanation for B3, B4, the opening") and [n for n in read.notes if n.startswith("chapter B1: ")]


def test_whoever_waits_is_told_why_a_step_was_not_asked(open_):
    def told(svc):
        said = []
        build_read(svc, 1, say=said.append)
        return [line for line in said if not line.endswith(" …")]
    svc = open_(read_per_review=5)                        # the reasons, the batches and two chapters
    why = "AI budget: this run of the review has used its 5 AI calls for the explanation (llm.budget.read_per_review)"
    assert told(svc) == [f"{n}: not asked: {why}" for n in ("chapter B3", "chapter B4", "points", "opening")]
    svc.cfg.llm.budget.read_per_review = 4                # what is kept needs no budget
    assert told(svc) == [*(f"{n}: nothing was asked" for n in ("reasons", "batches", "chapter B1", "chapter B2")),
                         *(f"{n}: not asked: {why.replace(' 5 ', ' 4 ')}"
                           for n in ("chapter B3", "chapter B4", "points", "opening"))]


def _unreachable(*steps):
    return lambda system, user: LlmUnreachable("down") if read_step(user) in steps else read_answer(system, user)


def test_a_strong_model_that_cannot_be_reached_is_not_tried_again(open_):
    svc = open_(_unreachable(*READ_TITLES, "opening"))
    svc.llm = Counting(read_answer, "small")
    read = _read(svc)
    assert _steps(svc.big) == ["reasons", "check", "batches", READ_TITLES[0]] and len(svc.llm.prompts) == 6
    assert {c.source for c in read.chapters} == {"model"} and read.systems


def test_a_retry_that_cannot_reach_the_model_says_so_for_the_rest_too(open_):
    def answer(system, user):
        if "Your previous answer was" in user:
            return LlmUnreachable("down")
        out = read_answer(system, user)
        if read_step(user) == READ_TITLES[0]:
            out["unknown"].append({"text": "Why `zebra`?", "cites": ["C1"]})
        return out
    svc = open_(answer)
    svc.llm = Counting(read_answer, "small")
    _read(svc)
    assert _steps(svc.big) == ["reasons", "check", "batches", *READ_TITLES[:1] * 2] and len(svc.llm.prompts) == 5


@pytest.mark.parametrize("weak", [False, True])
def test_an_only_model_that_cannot_be_reached_stops_the_read(open_, weak):
    svc = open_(_unreachable(READ_TITLES[0]), weak=weak)
    read = _read(svc)
    assert _steps(svc.big) == ["reasons", "check", "batches", READ_TITLES[0]] and {c.source for c in read.chapters} == {"none"}
    assert f"{svc.big.model} can't be reached; no explanation for B2, B3, B4, the opening" in read.notes
    svc.big.answer = read_answer
    assert {c.source for c in _read(svc).chapters} == {"model"}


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
    assert (read.headline, read.systems) == (READ_TITLES[0], []) and read.notes
    n = len(svc.big.prompts)
    with pytest.raises(ReadFailed):
        _read(svc)
    assert set(_steps(svc.big, n)) == {"opening"}


def test_failed_batching_stores_nothing(open_):
    svc = open_(_failing("batches"))
    with pytest.raises(ReadFailed, match="no answer"):
        _read(svc)
    assert svc.store.get_blob(1, "guided_read") is None and set(_steps(svc.big)) == {"reasons", "check", "batches"}


def test_a_new_run_of_the_review_drops_the_old_read(open_):
    svc = open_()
    _read(svc)
    kept = _replies(svc)
    svc.strong = None
    for mode in ("full", "changes"):
        svc.store.put_blob(1, "guided_read", {"old": True})
        run_review(1, svc, mode=mode)
        assert svc.store.get_blob(1, "guided_read") is None
        assert _replies(svc) == kept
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
    assert svc.store.get_blob(1, "guided_read") is None and _replies(svc)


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


def test_a_second_read_waits_for_the_first(open_):
    def answer(system, user):
        if read_step(user) == "batches":
            with pytest.raises(ReadFailed, match="already being made"):
                _read(open_(copy=False))
        return read_answer(system, user)
    svc = open_(answer)
    assert _read(svc).calls == 9 and _read(svc).calls == 0


def test_a_read_that_died_blocks_no_later_one(open_, reviewed, tmp_path):
    svc = open_()
    code = ("import os, sys; from codetortoise.store import Store; from codetortoise.running import alone\n"
            "with alone(Store(sys.argv[1]), 1) as mine:\n    print(mine, flush=True); os.kill(os.getpid(), 9)")
    done = subprocess.run([sys.executable, "-c", code, str(svc.store.path)], capture_output=True, text=True)
    assert (done.stdout, done.returncode) == ("True\n", -9)
    assert _read(svc).calls == 9
    assert sorted(p.name for p in svc.store.path.parent.glob("*.lock")) == []


def test_the_cost_is_that_of_its_own_calls(open_):
    def answer(system, user):
        if read_step(user) == "opening":
            svc.ledger.call(Counting(read_answer), 1, None, "read_opening", "another's", lambda c: None)
        return read_answer(system, user)
    svc = None
    svc = open_(answer)
    read = _read(svc)
    assert (read.calls, read.tokens, svc.ledger.read_used(1)) == (9, (900, 90), 10)


def test_a_review_whose_last_run_broke_off_has_nothing_to_read(open_):
    svc = open_()
    svc.store.set_stage(1, "pieces", "failed", "x")        # an older run's are still stored
    with pytest.raises(ReadFailed, match="run it again"):
        _read(svc)
    svc.store.set_stage(1, "pieces", "degraded", "x")
    assert _read(svc).batches
    for side in ("facts_before", "facts_after"):
        was = svc.store.get_blob(1, side)
        svc.store.replace_blobs(1, [side], [], {})
        with pytest.raises(ReadFailed, match="run it again"):
            _read(svc)
        svc.store.put_blob(1, side, was)


def test_nothing_stored_or_printed_uses_our_own_words(open_, command, capsys):
    svc = open_(_failing(READ_TITLES[1]), read_per_review=6)
    assert command(svc, "1", "--dry-run") == command(svc, "1") == 0
    said = capsys.readouterr().out + "\n".join(svc.store.get_blob(1, "guided_read")["notes"])
    assert "AI budget" in said and not re.search(r"\bstor(y|ies)\b|tier.?1|\bthreads?\b", said, re.I)


def test_the_weak_model_alone_writes_it_all(open_):
    svc = open_(weak=True)
    assert svc.strong is None and svc.cfg.llm.strong is None
    read = _read(svc)
    assert (read.model, read.calls, read.notes) == ("small", 9, []) and {c.source for c in read.chapters} == {"model"}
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
    assert len(read.systems) == 4 and read.passes


def test_a_picture_of_fewer_than_three_systems_is_asked_for_once_more(open_):
    read, svc = _opening(open_, systems=lambda s: s[:2])
    assert _steps(svc.big).count("opening") == 2 and len(read.systems) == 2


@pytest.mark.parametrize("text", [
    "The `zebra` call now fails", "Writes over 65 bytes now fail", "The story of long writes", "B1 refuses long writes",
    "Nobody checks the result of `uart_send`", "Nothing calls the logger", ""])
def test_a_headline_that_fails_gives_way_to_the_first_batchs_title(open_, text):
    read, svc = _opening(open_, headline={"text": text, "cites": ["B1"]})
    assert read.headline == READ_TITLES[0] and read.systems
    assert _steps(svc.big).count("opening") == 2


def test_a_headline_past_14_words_is_asked_for_once_more(open_):
    long = "Sending more than 64 bytes to the UART now fails, and the driver counts each of the failures"
    read, svc = _opening(open_, headline={"text": long + ".", "cites": ["B1"]})
    assert _steps(svc.big).count("opening") == 2 and "14 words" in svc.big.prompts[-1]
    assert read.headline == long                           # true, only long


@pytest.mark.parametrize("text, kept", [
    ("Every caller of `uart_send` checks the result.", None),                    # `logger_flush` doesn't
    ("Nobody calls `uart_send`.", None), ("`logger_flush` checks the result.", None), ("`uart_send` returned `-2` before.", None),
    ("Nobody checks `len`.", "Nobody outside tests checks `len`, in the code this review has read."),
    ("Nobody else calls `uart_send`.", "Nobody else outside tests calls `uart_send`."),
    ("It takes 4 batches.", "It takes 4 batches."), ("It takes 6 batches.", None)])
def test_what_a_component_does_is_held_to_the_chapters_rules(open_, text, kept):
    def answer(system, user):
        out = read_answer(system, user)
        if read_step(user) == READ_TITLES[0]:
            out["solution"]["what"] = out["solution"]["what"].replace("sends nothing at all", "is refused by its `len`")
        if read_step(user) == "opening":
            out["systems"][2]["text"] = text
        return out
    read = _read(open_(answer))
    assert [s.does for s in read.systems if s.name == "driver"] == ([kept] if kept else []), read.notes
    assert kept or any("system 3" in n for n in read.notes)


def test_an_opening_of_which_nothing_is_left_says_so(open_):
    read, _ = _opening(open_, headline=None, systems=[], passes=[])
    assert read.headline == READ_TITLES[0] and any(n.startswith("opening: ") for n in read.notes)


def test_the_opening_is_given_no_open_check(open_):
    svc = open_()
    _read(svc)
    [text] = [p for p in svc.big.prompts if read_step(p) == "opening"]
    assert "new return value" not in text and "Not judged" not in text


def test_the_opening_is_told_nothing_that_only_the_creator_sees():
    """Reviewers read it too: findings, questions and contradicted messages stay out of its prompt."""
    b, said = Batch(id="B1", title="One", parts=["P1"], files=["a.c"]), Said(text="Hidden.")
    ch = Chapter(batch="B1", source="model", issue=Topic(title="Lost lines", what="It lost lines.", hit="Users saw gaps."),
                 solution=Topic(title="All kept", what="It keeps them."), to_check=[said], unknown=[said],
                 points=[Point(key="p", kind="fix", title="Hidden", what="Hidden.", hit="", cites=[], checks=[], places=[])],
                 disputes=[Dispute(quote="Hidden", text="Hidden.", cites=["C1"])])
    text = prompt(OpeningFacts([b], [ch], [], [], ChapterFacts(batch=b)), 40000).text
    assert "  issue: Lost lines. It lost lines. Users saw gaps.\n  solution: All kept. It keeps them.\n" in text
    assert "Hidden" not in text


def test_the_openings_prompt_stays_within_its_limit():
    batches = [Batch(id=f"B{i}", title=f"Batch number {i} " + "x" * 400, parts=[f"P{i}"], files=[f"d{i}/f{k}.c" for k in range(50)])
               for i in range(1, 13)]
    said = Topic(title="It writes", what="It writes. " * 400, cites=["C1"])
    texts = [Chapter(batch=b.id, issue=said, solution=said) for b in batches]
    blocks = [Block(f"M{i}", f"dir{i}", "low", batches[i - 1].files, [f"fn_{i}_{k}" for k in range(90)], [f"B{i}"])
              for i in range(1, 13)]
    joints = [Joint(f"W{i}", f"M{i}", f"M{i + 1}", [f"`fn_{i}_{k}` calls `g{k}`" for k in range(40)]) for i in range(1, 12)]
    f = OpeningFacts(batches, texts, blocks, joints, ChapterFacts(batch=batches[0]))
    for limit in (9000, 14000, 40000, 153600, 400000):
        asked = prompt(f, limit)
        assert len(asked.text) <= limit
        assert all(f"\nB{i} | Batch number {i} " in asked.text for i in range(1, 13))
    assert asked.text.count(said.what.strip()) == 12 * 2           # the last limit has room for every text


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
    svc = open_(_failing(READ_TITLES[2]))
    assert command(svc, "1") == 0
    out = capsys.readouterr().out
    assert "B2  The logger gets a level  (CL 103, CL 104 part, CL 105)" in out
    assert "whole" in next(r for r in out.splitlines() if r.startswith("B1  "))
    assert "no explanation" in next(r for r in out.splitlines() if r.startswith("B3  "))
    assert "chapter B3: " in out and "10 calls" in out and "1000 tokens in, 100 out" in out


def test_a_chapter_that_lost_something_says_so(open_):
    svc = open_()
    read = _read(svc)
    read.chapters[0].dropped = ["connection 1: x", "connection 2: y"]
    assert "2 parts dropped" in next(r for r in summary(read) if r.startswith("B1  "))


def test_a_dry_run_sends_nothing(open_, command, capsys):
    svc = open_()
    assert command(svc, "1", "--dry-run") == 0
    out = capsys.readouterr().out
    assert svc.big.prompts == [] and svc.store.get_blob(1, "guided_read") is None and svc.ledger.read_used(1) == 0
    assert "P1  CL 101  driver/uart.c: uart_send" in out
    assert "the prompt on the reasons has" in out and out.index("reasons has") < out.index("batching prompt")
    calls, batches = re.search(r"(\d+) calls, of 40 that .*read_per_review\); the (\d+) chapter prompts", out).groups()
    assert int(calls) == int(batches) + 5
    assert int(re.search(r"the one that checks them about (\d+), the opening's", out)[1]) > 10000
    assert "batching prompt" in out and "estimate" in out and "tokens" in out
    sent = int(re.search(r"about (\d+) input tokens", out)[1])
    assert "an estimate at 2.2 characters a token" in out and sent * 2.2 > int(re.search(r"chapter prompts have (\d+)", out)[1])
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


def test_a_stopped_command_says_what_is_kept(open_, command, capsys):
    def answer(system, user):
        if read_step(user) not in ("reasons", "check", "batches"):
            raise KeyboardInterrupt
        return read_answer(system, user)
    svc = open_(answer)
    assert command(svc, "1") == 130
    assert "answers so far are kept" in capsys.readouterr().err
    assert len(_replies(svc)) == 3 and {c["outcome"] for c in svc.ledger.usage(1)["calls"]} == {"ok", "failed"}


def test_the_command_writes_the_report(open_, command, capsys, tmp_path):
    svc = open_()
    out = tmp_path / "out" / "read.html"
    out.parent.mkdir()
    out.write_text("old")
    assert command(svc, "1", "--out", str(out)) == 0
    page = out.read_text(encoding="utf-8")
    assert page.startswith("<!doctype html>") and all(t in page for t in READ_TITLES) and "demo" in page
    assert str(out) in capsys.readouterr().out
    out.unlink()
    assert command(svc, "1", "--out", str(out)) == 0       # the stored read's: nothing is asked again
    assert len(svc.big.prompts) == 9 and all(t in out.read_text(encoding="utf-8") for t in READ_TITLES)
    assert [p.name for p in out.parent.iterdir()] == ["read.html"]


def test_a_report_that_cannot_be_written_is_told_before_anything_is_asked(open_, command, capsys, tmp_path):
    svc = open_()
    shut = tmp_path / "shut"
    shut.mkdir()
    shut.chmod(0o555)
    if os.geteuid() == 0:
        pytest.skip("root can write everywhere")
    for args in (("--out", str(tmp_path / "none" / "read.html")), ("--out", str(tmp_path)), ("--dry-run", "--out", "x.html"),
                 ("--out", ""), ("--out", str(shut / "read.html"))):
        assert command(svc, "1", *args) == 1, args
        assert "guided-read: " in capsys.readouterr().err
    assert svc.big.prompts == [] and list(shut.iterdir()) == []


def test_only_the_reports_own_failure_is_called_that(open_, command, tmp_path, monkeypatch):
    def broken(*a, **kw):
        raise OSError("the disk is gone")
    monkeypatch.setattr(build, "build_read", broken)
    with pytest.raises(OSError, match="the disk is gone"):
        command(open_(), "1", "--out", str(tmp_path / "read.html"))


def test_a_report_broken_off_leaves_the_old_one(open_, command, capsys, tmp_path, monkeypatch):
    svc = open_()
    out = tmp_path / "read.html"
    out.write_text("old")

    def full(*a):
        raise OSError("no space left")
    monkeypatch.setattr("os.replace", full)
    assert command(svc, "1", "--out", str(out)) == 1
    err = capsys.readouterr().err
    assert "no space left" in err and "kept" in err and out.read_text() == "old"
    assert [p.name for p in tmp_path.glob("*read.html*")] == ["read.html"]


def test_the_facts_have_the_calls_that_lead_to_the_code_shown(open_):
    """For the animated scenes. The search is made ready once for all batches."""
    c = gathered(open_(), 1)
    b = next(b for b in _read(open_(copy=False)).batches if "driver/uart.c" in b.files)
    assert c.facts(b).stacks == []                         # nobody has asked for them
    f = c.facts(b, paths=True)
    told = {(s.side, *(x.name for x in s.frames)) for s in f.stacks}
    assert {("before", "main", "logger_write", "uart_send"), ("after", "main", "logger_flush", "uart_send")} <= told
    assert c.calls is c.calls and c.calls.index is c.index
    code = {(s.path, s.side) for s in f.code}
    assert (f.stacks[0].frames[-1].path, f.stacks[0].side) in code
    assert ChapterFacts.model_validate_json(f.model_dump_json()).stacks == f.stacks


def test_a_path_search_that_breaks_costs_only_the_paths(open_, monkeypatch, caplog):
    monkeypatch.setattr(build, "stacks_for", lambda *a, **k: 1 / 0)
    read = _read(open_(scenes_per_review=48))
    assert all(ch.source == "model" for ch in read.chapters) and "ZeroDivisionError" in caplog.text


@pytest.mark.parametrize(("budget", "looked"), [(48, True), (3, False), (0, False)])
def test_the_paths_are_looked_for_only_when_scenes_are_drawn(open_, monkeypatch, budget, looked):
    asked = []
    monkeypatch.setattr(build, "stacks_for", lambda *a, **k: asked.append(1) or [])
    _read(open_(scenes_per_review=budget))
    assert bool(asked) is looked
