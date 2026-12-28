"""The call paths that lead to a function (spec 2026-12-27-issue-then-solution §6): read from each version's calls, never
guessed."""
import re
import time
from types import SimpleNamespace

import pytest
from guided_workspace import _on_disk
from test_guided_chapters import _demo, split  # noqa: F401  (a fixture)
from test_guided_parts import _change, _parsed

from codetortoise.facts.model import CallEdge, Facts, Function, TuInfo
from codetortoise.gates import Sources
from codetortoise.guided.stacks import FactSet, Frame, stacks_for, stacks_to
from codetortoise.index.symbols import SymbolIndex
from codetortoise.llm.scene_prompt import files_of


def key(x, name, side="after"):
    """The key of the one function of that name."""
    [k] = {f.usr for fx in getattr(x.c, side) for f in fx.functions if f.qualname == name}
    return k


def told(stacks):
    """Each path in a line: "main 11 > logger_write 13 > uart_send"."""
    return ["… " * s.goes_on + " > ".join(f"{f.name}{f' {f.line}' if f.line else ''}" for f in s.frames) for s in stacks]


@pytest.fixture(scope="module")
def shop(demo, fx, tmp_path_factory):
    index = SymbolIndex(tmp_path_factory.mktemp("stacks") / "s.db")
    index.build(fx.root)
    return SimpleNamespace(facts=FactSet(demo.x, index), src=demo.src, x=demo.x)


def ws(tmp_path, base, *cls):
    """A small git workspace parsed by clang, with an index of its files as they stand on disk: those of the base."""
    s = _change(tmp_path, base, *cls)
    index = SymbolIndex(tmp_path / "stacks.db")
    index.build(tmp_path / "ws")
    return SimpleNamespace(x=s.x, src=Sources(s.x, _on_disk), index=index, facts=FactSet(s.x, index))


def paths(s, name, side="after", **kw):
    return told(stacks_to(s.facts, s.src, [key(s.x, name, side)], side, **kw))


def lines_hold_calls(s, stacks):
    """Every frame's line names the next frame's function in that side's text."""
    root = s.x.c.root.rstrip("/") + "/"
    for stack in stacks:
        for a, b in zip(stack.frames, stack.frames[1:], strict=False):
            if a.path and b.path:
                row = s.src.text(root + a.path, stack.side).split("\n")[a.line - 1]
                assert re.search(rf"\b{b.name.split('::')[-1]}\s*\(", row), (stack, row)


# ------------------------------------------------------------------ the demo changelists
def test_the_shortest_path_from_an_entry_to_the_function_on_both_sides(shop):
    for side, at in (("before", (12, 21)), ("after", (13, 22))):
        got = stacks_to(shop.facts, shop.src, [key(shop.x, "uart_send", side)], side)
        assert told(got) == [f"main 11 > logger_write {at[0]} > uart_send", f"main 12 > logger_flush {at[1]} > uart_send"]
        assert [s.id for s in got] == ["S1", "S2"] and {s.side for s in got} == {side} and not any(s.included_by for s in got)
        assert [f.path for f in got[0].frames] == ["app/main.c", "service/logger.c", "driver/uart.c"]
        assert got[0].frames[-1] == Frame(name="uart_send", path="driver/uart.c", line=None)
        lines_hold_calls(shop, got)


def test_a_function_that_nothing_is_known_to_call_is_one_frame(shop):
    for name in ("main", "logger_level", "svc::Engine::step"):
        [s] = stacks_to(shop.facts, shop.src, [key(shop.x, name)], "after")
        assert ([f.name for f in s.frames], s.frames[0].line, s.goes_on) == ([name], None, False)


def test_a_method_s_call_is_known_by_what_it_calls(shop):
    assert paths(shop, "svc::Engine::base") == ["svc::Engine::step 23 > svc::Engine::base"]


def test_a_header_s_line_names_a_source_file_that_includes_it_and_a_build_file_s_has_no_path(shop):
    root = shop.x.c.root.rstrip("/")
    shown = {"include/hal/regs.h": ({12, 13}, {13}), "Makefile": ({1}, {1}), "notes.txt": (set(), {4})}
    got = stacks_for(shop.facts, shop.src, shown)
    assert [(s.id, s.side, s.frames) for s in got] == [
        ("S1", "after", [Frame(name="", path="include/hal/regs.h", line=None)]),
        ("S2", "before", [Frame(name="", path="include/hal/regs.h", line=None)])]
    for s in got:
        assert s.included_by == "hal/regs.c" and '#include "hal/regs.h"' in shop.src.text(f"{root}/{s.included_by}", s.side)


def test_a_chapter_s_lines_get_the_paths_to_their_functions(split, demo, shop):  # noqa: F811
    f = _demo(split, demo)
    got = stacks_for(shop.facts, shop.src, files_of(f).given)
    assert [s.id for s in got] == [f"S{n}" for n in range(1, len(got) + 1)]
    ends = {(s.side, s.frames[-1].name) for s in got}
    assert {("before", "uart_send"), ("after", "uart_send"), ("after", "logger_write"), ("after", "uart_errors")} <= ends
    assert ("after", "hal_read") not in ends                                  # none of its lines is shown
    lines_hold_calls(shop, got)


def test_the_batch_s_functions_come_first_each_with_one_path_before_a_second(shop):
    """For a list may be cut."""
    shown = {"app/main.c": (set(), {9, 11}), "driver/uart.c": ({5, 15}, {5, 20}), "service/logger.c": ({12}, {13})}
    first = {"service/logger.c": ({12}, {13}), "driver/uart.c": ({15}, {20})}
    got = stacks_for(shop.facts, shop.src, shown, first=first)
    ends = [(s.side, s.frames[-1].name) for s in got]
    once = [("after", "uart_send"), ("after", "logger_write"), ("before", "uart_send"), ("before", "logger_write")]
    assert sorted(ends[:4]) == sorted(once) and ends[4:6] == [("after", "uart_send"), ("before", "uart_send")]
    assert len(got) > 6 and [s.id for s in got] == [f"S{n}" for n in range(1, len(got) + 1)]
    assert sorted(ends) == sorted((s.side, s.frames[-1].name) for s in stacks_for(shop.facts, shop.src, shown))


# ------------------------------------------------------------------ small workspaces
SEND = {"send.h": "int send(int n);\n", "send.c": '#include "send.h"\nint send(int n)\n{\n    return n;\n}\n'}
EDIT = {"send.c": '#include "send.h"\nint send(int n)\n{\n    return n + 1;\n}\n'}
USE = '#include "send.h"\n'


def test_an_old_path_has_the_old_calls_and_a_gone_function_its_own(tmp_path):
    base = {**SEND, "a.c": USE + "static int push(int n)\n{\n    return send(n);\n}\nint main(void)\n{\n    return push(1);\n}\n"}
    s = ws(tmp_path, base, {**EDIT, "a.c": USE + "static int ship(int n)\n{\n    n++;\n    return send(n);\n}\n"
                                                 "int main(void)\n{\n    return ship(1);\n}\n"})
    assert paths(s, "send", "before") == ["main 8 > push 4 > send"] and paths(s, "send") == ["main 9 > ship 5 > send"]
    assert paths(s, "push", "before") == ["main 8 > push"]


def test_the_old_calls_are_known_also_where_the_file_wasn_t_parsed(tmp_path):
    base = {**SEND, "a.c": USE + "int main(void)\n{\n    return send(1);\n}\n"}
    s = ws(tmp_path, base, {**EDIT, "a.c": "\n\n" + USE + "int main(void)\n{\n    return send(1);\n}\n"})
    s.x.c.before[:] = [fx for fx in s.x.c.before if not fx.tu.file.endswith("a.c")]
    s.facts = FactSet(s.x, s.index)
    assert paths(s, "send", "before") == ["main 4 > send"] and paths(s, "send") == ["main 6 > send"]


def test_an_unchanged_caller_that_no_version_parsed_is_read_by_its_text(tmp_path):
    s = ws(tmp_path, {**SEND, "a.c": USE + "int main(void)\n{\n    return send(1);\n}\n"}, EDIT)
    for side in ("before", "after"):
        all_ = getattr(s.x.c, side)
        all_[:] = [fx for fx in all_ if not fx.tu.file.endswith("a.c")]
    s.facts = FactSet(s.x, s.index)
    assert paths(s, "send", "before") == paths(s, "send") == ["main 4 > send"]


def test_the_search_goes_on_where_it_stopped_at_the_last_hop(tmp_path):
    files = {f"f{n}.c": f"int f{n - 1}(int n);\nint f{n}(int n)\n{{\n    return f{n - 1}(n);\n}}\n" for n in range(2, 6)}
    base = {**SEND, **files, "f1.c": USE + "int f1(int n)\n{\n    return send(n);\n}\n",
            "main.c": "int f5(int n);\nint main(void)\n{\n    return f5(1);\n}\n"}
    s = ws(tmp_path, base, EDIT)
    assert paths(s, "send") == ["… f2 4 > f1 4 > send"]                      # two hops, as `caller_hops` says
    s.x.c.cfg.caller_hops = 9
    s.facts = FactSet(s.x, s.index)
    assert paths(s, "send") == ["main 4 > f5 4 > f4 4 > f3 4 > f2 4 > f1 4 > send"]


def test_a_call_through_a_pointer_leads_nowhere(tmp_path):
    base = {**SEND, "a.c": USE + "struct ops { int (*send)(int); };\nstatic struct ops o = { send };\n"
                                 "int go(struct ops *p)\n{\n    return p->send(1) + o.send(2);\n}\n"}
    s = ws(tmp_path, base, EDIT)
    assert paths(s, "send") == ["send"]
    for side in ("before", "after"):                                          # nor where only the text is read
        all_ = getattr(s.x.c, side)
        all_[:] = [fx for fx in all_ if not fx.tu.file.endswith("a.c")]
    s.facts = FactSet(s.x, s.index)
    assert [p.removeprefix("… ") for p in paths(s, "send")] == ["send"]


def test_a_name_that_something_else_has_too_is_no_call(tmp_path):
    """A parameter of the same name; a static function of the same name; two functions of it."""
    base = {**SEND, "a.c": USE + "int a(int (*send)(int))\n{\n    return send(1);\n}\n",
            "b.c": "static int send(int n)\n{\n    return n;\n}\nint b(void)\n{\n    return send(1);\n}\n"}
    s = _parsed_from(tmp_path, base, EDIT)
    assert paths(s, "send") == ["send"]


OTHER = "int send(int n)\n{\n    return -n;\n}\n"                 # another function of the name, as of another program


def test_a_call_that_may_mean_another_function_is_left_out_and_the_path_says_so(tmp_path):
    base = {**SEND, "other.c": OTHER, "a.c": USE + "int a(void)\n{\n    return send(1);\n}\n"}
    s = _parsed_from(tmp_path, base, EDIT)
    assert paths(s, "send") == paths(s, "send", "before") == ["… send"]


def test_two_parsed_functions_of_one_key_are_not_told_apart(tmp_path):
    base = {**SEND, "other.c": OTHER, "a.c": USE + "int a(void)\n{\n    return send(1);\n}\n"}
    s = ws(tmp_path, base, {**EDIT, "other.c": OTHER.replace("-n", "-n - 1")})
    assert set(paths(s, "send")) == {"… send"}


def test_a_parsed_call_too_may_mean_a_function_that_only_the_index_knows(tmp_path):
    base = {**SEND, "other.c": OTHER, "a.c": USE + "int a(void)\n{\n    return send(1);\n}\n"}
    s = ws(tmp_path, base, EDIT)
    for side in ("before", "after"):
        all_ = getattr(s.x.c, side)
        all_[:] = [fx for fx in all_ if not fx.tu.file.endswith("other.c")]
        assert any(e.callee_name == "send" and not e.callee.startswith("name:") for fx in all_ for e in fx.calls)
    s.facts = FactSet(s.x, s.index)
    assert paths(s, "send") == ["… send"]


def test_a_static_function_or_a_test_s_of_the_same_name_leaves_a_parsed_call_as_it_is(tmp_path):
    base = {**SEND, "other.c": "static " + OTHER, "a.c": USE + "int a(void)\n{\n    return send(1);\n}\n",
            "tests/fake.c": OTHER}
    assert paths(ws(tmp_path, base, EDIT), "send") == ["a 4 > send"]


def _parsed_from(tmp_path, base, *cls):
    """The same with nothing parsed but the changed files, and those by tree-sitter alone."""
    root = tmp_path / "ws"
    root.mkdir()
    s = ws_text(root, base, *cls)
    index = SymbolIndex(tmp_path / "stacks.db")
    index.build(root)
    return SimpleNamespace(x=s.x, src=Sources(s.x, _on_disk), index=index, facts=FactSet(s.x, index))


def ws_text(root, base, *cls):
    for path, text in base.items():
        (root / path).write_text(text)
    s = _parsed({p: t for p, t in base.items() if any(p in c for c in cls)}, *cls)
    place = str(root)

    def moved(text):
        return text.replace("/w/", f"{place}/")
    for fx in (*s.x.c.before, *s.x.c.after):
        fx.tu.file = moved(fx.tu.file)
        for f in fx.functions:
            f.file, f.usr = moved(f.file), moved(f.usr)
        for e in fx.calls:
            e.file, e.caller = moved(e.file), moved(e.caller)
    for f in s.x.c.cs.files:
        f.local = moved(f.local)
    s.x.c.root = place
    s.x.texts = {f.local: f for f in s.x.c.cs.files}
    return s


def test_calls_known_by_name_alone_are_followed_where_only_one_can_be_meant(tmp_path):
    base = {**SEND, "a.c": USE + "int a(void)\n{\n    return send(1);\n}\n"}
    s = _parsed_from(tmp_path, base, EDIT)
    assert paths(s, "send") == paths(s, "send", "before") == ["a 4 > send"]


def test_tests_are_no_callers(tmp_path):
    base = {**SEND, "tests/test_send.c": '#include "../send.h"\nint main(void)\n{\n    return send(1);\n}\n',
            "a.c": USE + "int a(void)\n{\n    return send(1);\n}\n"}
    assert paths(ws(tmp_path, base, EDIT), "send") == ["a 4 > send"]


def test_recursion_ends(tmp_path):
    base = {"a.c": "int odd(int n);\nint even(int n)\n{\n    return n ? odd(n - 1) : 1;\n}\nint odd(int n)\n{\n"
                   "    return n ? even(n - 1) : 0;\n}\nint self(int n)\n{\n    return n ? self(n - 1) : 0;\n}\n"
                   "int leaf(int n)\n{\n    return n;\n}\nint round(int n)\n{\n    leaf(n);\n    return round(n);\n}\n"}
    s = ws(tmp_path, base, {"a.c": base["a.c"].replace("return n;", "return n + 1;")})
    assert paths(s, "self") == ["self"]
    assert paths(s, "leaf") == ["round 20 > leaf"]
    assert paths(s, "even") == ["odd 8 > even"] and paths(s, "odd") == ["even 4 > odd"]           # only each other call them
    more = {"b.c": "int even(int n);\nint main(void)\n{\n    return even(4);\n}\n"}
    (tmp_path / "more").mkdir()
    s = ws(tmp_path / "more", {**base, **more}, {"a.c": base["a.c"].replace("return n;", "return n + 1;"),
                                                 "b.c": more["b.c"].replace("4)", "6)")})
    assert paths(s, "even") == ["main 4 > even"] and paths(s, "odd") == ["main 4 > even 4 > odd"]


def chain(n, more=""):
    """f1 is called by f2, that by f3, and so on up to main."""
    rows = ["int f1(int n)\n{\n    return n;\n}\n"]
    rows += [f"int f{k}(int n)\n{{\n    return f{k - 1}(n);\n}}\n" for k in range(2, n)]
    return "".join(rows) + f"int main(void)\n{{\n    return f{n - 1}(1);\n}}\n" + more


@pytest.mark.parametrize(("frames", "want"), [
    (8, ["main", "f7", "f6", "f5", "f4", "f3", "f2", "f1"]), (9, ["main", "f8", "f7", "2 more", "f4", "f3", "f2", "f1"]),
    (10, ["main", "f9", "f8", "3 more", "f4", "f3", "f2", "f1"])])
def test_the_middle_of_a_long_path_is_folded(tmp_path, frames, want):
    text = chain(frames)
    s = ws(tmp_path, {"a.c": text}, {"a.c": text.replace("return n;", "return n + 1;")})
    [got] = stacks_to(s.facts, s.src, [key(s.x, "f1")], "after")
    assert [f.name for f in got.frames] == want and len(got.frames) <= 8
    assert all((f.path, f.line) == ("", None) for f in got.frames if "more" in f.name)
    lines_hold_calls(s, [got])


def test_an_entry_point_starts_a_path_though_something_calls_it(tmp_path):
    base = {**SEND, "a.c": USE + "void rx_isr(void)\n{\n    send(1);\n}\nint main(void)\n{\n    rx_isr();\n    return 0;\n}\n"}
    assert paths(ws(tmp_path, base, EDIT), "send") == ["rx_isr 4 > send"]


def test_three_paths_at_most_the_shortest_first_each_by_another_caller(tmp_path):
    rows = "".join(f"int c{n}(void)\n{{\n    return send({n});\n}}\n" for n in range(5))
    base = {**SEND, "a.c": USE + rows + "int main(void)\n{\n    return c0() + c1();\n}\n"}
    s = ws(tmp_path, base, EDIT)
    assert paths(s, "send") == ["c2 12 > send", "c3 16 > send", "c4 20 > send"]
    assert paths(s, "send", most=1) == ["c2 12 > send"]
    assert len(paths(s, "send", most=9)) == 5


def test_an_inline_function_of_a_header_has_a_path_and_a_file_that_includes_it(tmp_path):
    head = "static inline int twice(int n)\n{\n    return n * 2;\n}\n"
    base = {"twice.h": head, "a.c": '#include "twice.h"\nint main(void)\n{\n    return twice(1);\n}\n'}
    s = ws(tmp_path, base, {"twice.h": head.replace("* 2", "+ n")})
    [got] = stacks_to(s.facts, s.src, [key(s.x, "twice")], "after")
    assert (told([got]), got.included_by) == (["main 4 > twice"], "a.c")


def test_an_include_that_the_change_takes_away_counts_for_the_old_side_only(tmp_path):
    base = {"a.h": "#define LIMIT 1\n", "a.c": '#include "a.h"\nint main(void)\n{\n    return LIMIT;\n}\n'}
    s = ws(tmp_path, base, {"a.h": "#define LIMIT 2\n", "a.c": "int main(void)\n{\n    return 2;\n}\n"})
    got = stacks_for(s.facts, s.src, {"a.h": ({1}, {1})})
    assert {g.side: g.included_by for g in got} == {"before": "a.c", "after": ""}


def test_large_code_is_searched_fast():
    """Forty thousand functions, each called by ten others, in one tangle."""
    n = 40_000
    fns = [Function(usr=f"u{i}", qualname=f"g{i}", name=f"g{i}", signature="", return_type="int", file="/w/a.c",
                    start_line=2 * i + 1, end_line=2 * i + 2) for i in range(n)]
    calls = [CallEdge(caller=f"u{(i * k + 1) % n}", callee=f"u{i}", callee_name=f"g{i}", file="/w/a.c",
                      line=2 * ((i * k + 1) % n) + 1) for i in range(n) for k in range(1, 11)]
    fx = Facts(tu=TuInfo(file="/w/a.c", variant="after"), functions=fns, calls=calls)
    x = _parsed({"b.c": "int b(void)\n{\n    return 1;\n}\n"}, {"b.c": "int b(void)\n{\n    return 2;\n}\n"}).x
    x.c.after.append(fx)
    facts = FactSet(x)
    start = time.monotonic()
    got = stacks_to(facts, Sources(x), [f"u{i}" for i in range(60)], "after")
    assert time.monotonic() - start < 10 and len(got) >= 60
    assert all(len(s.frames) <= 8 for s in got)
