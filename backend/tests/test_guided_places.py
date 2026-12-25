"""The exact places a change reaches (spec 2026-12-24-guided-read §5.3, §7)."""
from types import SimpleNamespace

import pytest
from guided_workspace import CALLER, CLASS, LONG, LONG_BODY, SEND, USER, _complete, _exact, _find, _on_disk, _twins, _ws
from test_guided_parts import _change, _parsed, _read

from codetortoise.fixture_large import build_large_fixture
from codetortoise.gates import Sources
from codetortoise.guided import places as pl
from codetortoise.index.symbols import iter_source_files
from codetortoise.reading import Check


@pytest.fixture(scope="module")
def uart(demo):
    causes, found = _find(demo.x, demo.src, ["uart_send"], demo.r.checks, read_text=demo.read_text)
    return SimpleNamespace(causes=causes, places=found, p={p.label: p for p in found})


def test_the_uart_batch_reaches_all_three_functions(uart):
    got = {(p.label, p.kind, p.handling, p.via is not None) for p in uart.places}
    assert got == {("logger_write", "call", "compared with !=0", False), ("logger_flush", "call", "ignored", False),
                   ("uart_errors", "reads", "returned", False), ("main", "call", "returned", True)}
    assert uart.p["main"].via == uart.p["uart_errors"].id


def test_the_uart_batchs_causes_say_the_condition_they_sit_under(uart, demo):
    assert [(c.kind, c.at.text, c.when, demo.x.label(c.field) if c.field else None) for c in uart.causes] == [
        ("writes", "*err += 1", "len > 64", "Uart::errors"), ("returns", "return -2", "len > 64", None),
        ("writes", "st->tx++", "i < len", "Stats::tx")]
    assert [(c.new_value, c.conditional) for c in uart.causes] == [(False, False), (True, False), (False, True)]


def test_a_literal_length_rules_out_the_long_write_causes(uart):
    flush = uart.p["logger_flush"]
    assert flush.args == ["lg->uart", '"\\n"', "1"]
    assert {c.at.text for c in uart.causes if c.id in flush.unreachable} == {"return -2", "*err += 1"}
    assert uart.p["logger_write"].unreachable == []


def test_an_expression_is_exact(uart, demo):
    at = uart.p["logger_write"].at
    row = demo.src.rows(next(p for p in demo.x.texts if p.endswith(at.path)))[at.line - 1]
    assert row[at.col:at.end_col] == at.text == "uart_send(lg->uart, msg, len)"


def test_a_place_carries_the_open_checks_about_this_change(uart):
    assert uart.p["uart_errors"].checks == ["reader|driver/uart.c|uart_errors|uart_send"]
    assert uart.p["logger_flush"].checks == ["result|service/logger.c|logger_flush|uart_send"]
    assert uart.p["logger_write"].checks == uart.p["main"].checks == []


def test_columns_count_as_the_browser_does(tmp_path):
    s = _ws(tmp_path, ["send"], {**SEND, "b.c": USER + 'void b(void)\n{\n    /* é 😀 */ send(1);\n}\n'}, LONG)
    at = s.p["b"].at
    assert (at.line, at.col, at.end_col, at.text) == (4, 15, 22, "send(1)")


def test_a_call_over_two_lines_keeps_its_end(tmp_path):
    s = _ws(tmp_path, ["send"], {**SEND, "b.c": USER + "int b(int n)\n{\n    return send(\n        n);\n}\n"}, LONG)
    at = s.p["b"].at
    assert (at.line, at.col, at.end_line, at.end_col, at.text) == (4, 11, 5, 10, "send(\n        n)")
    assert (s.p["b"].handling, s.p["b"].args) == ("returned", ["n"])


def test_a_lone_carriage_return_ends_a_line_before_a_call(tmp_path):
    s = _ws(tmp_path, ["send"], {**SEND, "b.c": USER + "void b(int n)\n{\n    n++;\r  send(1);\r\n}\n"}, LONG)
    at = s.p["b"].at
    assert (at.line, at.col, at.text) == (5, 2, "send(1)")


def test_a_call_a_macro_makes_gives_its_whole_line_and_rules_nothing_out(tmp_path):
    base = {**SEND, "b.c": USER + "#define SEND1() send(1)\nvoid b(void)\n{\n    SEND1();\n}\nvoid c(void)\n{\n    send(1);\n}\n"}
    s = _ws(tmp_path, ["send"], base, LONG)
    p = s.p["b"]
    assert (p.at.line, p.at.text, p.args, p.unreachable) == (5, "SEND1();", [], [])


def test_two_calls_on_a_line_keep_their_own_handling_and_rule_nothing_out(tmp_path):
    s = _ws(tmp_path, ["send"], {**SEND, "b.c": USER + "void b(void)\n{\n    if (send(1) != 0) send(100);\n}\n"}, LONG)
    assert {(p.at.text, p.handling, tuple(p.unreachable)) for p in s.places} == {
        ("send(1)", "compared with !=0", ()), ("send(100)", "ignored", ())}


def test_every_cause_and_place_of_a_large_change_is_exact(tmp_path):
    s = _read(build_large_fixture(tmp_path), tmp_path)
    src = Sources(s.x, _on_disk)
    causes = pl.find_causes(s.x, src, s.x.changed, s.x.c.dm.types)
    assert {c.node for c in causes} >= {n for n in s.x.changed if s.x.im.nodes[n].kind == "function"}
    _exact(s.x, src, causes, pl.find_places(s.x, src, causes, [], None, _on_disk))


@pytest.mark.parametrize("row, handling", [
    ("int r = send(1); (void)r;", "stored"), ("use(send(1));", "used"), ("(void)send(1);", "ignored"),
    ("if (64 < send(1)) use(0);", "compared with >64"), ("if (send(1)) use(0);", "used"),
    ("for (send(1); 0; ) use(0);", "ignored"), ("int r; r = (use(0), send(1)); (void)r;", "stored"),
    ("int r = ({ use(0); send(1); }); (void)r;", "unknown"),
    ("int r = use(send(1)); (void)r;", "used")])           # the line stores use's value, not send's
def test_handling_is_what_the_code_does_with_the_value(tmp_path, row, handling):
    s = _ws(tmp_path, ["send"], {**SEND, "b.c": USER + f"int use(int);\nvoid b(void)\n{{\n    {row}\n}}\n"}, LONG)
    assert s.p["b"].handling == handling


def test_a_value_passed_to_another_call_in_a_return_is_not_returned(tmp_path):
    base = {**SEND, "b.c": USER + "int use(int);\nint b(void)\n{\n    return use(send(1));\n}\nvoid c(void)\n{\n    b();\n}\n"}
    s = _ws(tmp_path, ["send"], base, LONG)
    assert (s.p["b"].handling, "c" in s.p) == ("used", False)


def test_there_is_no_third_hop(tmp_path):
    base = {**SEND, "b.c": USER + "int b(int n)\n{\n    return send(n);\n}\nint c(void)\n{\n    return b(100);\n}\n"
                                  "int d(void)\n{\n    return c();\n}\n"}
    s = _ws(tmp_path, ["send"], base, LONG)
    assert set(s.p) == {"b", "c"} and s.p["c"].via == s.p["b"].id


def test_hop_two_rules_nothing_out_since_its_value_may_come_by_another_call(tmp_path):
    base = {**SEND, "b.c": USER + "int b(int n)\n{\n    if (n)\n        return send(1);\n    return send(n);\n}\n"
                                  "int c(void)\n{\n    return b(3);\n}\n"}
    s = _ws(tmp_path, ["send"], base, LONG)
    assert s.p["c"].via and s.p["c"].unreachable == []


def test_a_returned_value_the_change_can_not_alter_has_no_hop_two(tmp_path):
    base = {**SEND, "b.c": USER + "int b(void)\n{\n    return send(1);\n}\nint c(void)\n{\n    return b();\n}\n"}
    s = _ws(tmp_path, ["send"], base, LONG)
    assert set(s.p) == {"b"} and s.p["b"].unreachable == [s.c["return -2"].id]


@pytest.mark.parametrize("after, kinds, hop", [
    ({"a/dev.c": "    return 7;\n"}, ["returns"], True),
    ({"a/dev.c": "    n++;\n    return 0;\n"}, ["body"], True),
    ({"a/dev.c": "    d->count = 1;\n    return 0;\n"}, ["writes"], False),
    ({"a/dev.c": "    d->count = 1;\n    return n;\n"}, ["writes", "body"], True),     # a changed return beside a write
    ({"a/dev.c": "    return 0;\n", "sig": "long n"}, ["signature"], False)])
def test_hop_two_follows_only_a_value_that_can_have_changed(tmp_path, after, kinds, hop):
    text = '#include "dev.h"\nint f(struct dev *d, %s)\n{\n%s}\n'
    head = "struct dev { int errors; int count; };\nint f(struct dev *d, %s);\n"
    sig = after.pop("sig", "int n")
    user = '#include "a/dev.h"\nint b(struct dev *d)\n{\n    return f(d, 1);\n}\nint c(struct dev *d)\n{\n    return b(d);\n}\n'
    s = _ws(tmp_path, ["f"], {"a/dev.h": head % "int n", "a/dev.c": text % ("int n", "    return 0;\n"), "u.c": user},
            {"a/dev.c": text % (sig, after["a/dev.c"]), **({"a/dev.h": head % sig} if sig != "int n" else {})})
    assert [c.kind for c in s.causes] == kinds
    assert ("c" in s.p) is hop


def test_a_removed_functions_value_has_no_hop_two(tmp_path):
    base = {**SEND, "b.c": USER + "int b(void)\n{\n    return send(1);\n}\nint c(void)\n{\n    return b();\n}\n"}
    assert set(_ws(tmp_path, ["send"], base, {"a/send.c": '#include "send.h"\n'}).p) == {"b"}


def _ruled(tmp_path, body, arg="1"):
    after = {"a/send.c": f"#include \"send.h\"\nint send(int n)\n{{\n{body}\n    return 0;\n}}\n"}
    s = _ws(tmp_path, ["send"], {**SEND, "b.c": USER + f"void b(void)\n{{\n    send({arg});\n}}\n"}, after)
    c = s.c["return -2"]
    return c.when, c.id in s.p["b"].unreachable


@pytest.mark.parametrize("body, arg, when, ruled", [
    ("    if (n > 64)\n        return -2;", "1", "n > 64", True),
    ("    if (n > 64)\n        return -2;", "65", "n > 64", False),
    ("    n += 64;\n    if (n > 64)\n        return -2;", "1", "n > 64", False),        # written before the test
    ("    if (n <= 64)\n        n++;\n    else\n        return -2;", "1", "!(n <= 64)", True),
    ("    if (n != 0) {\n        if (n > 64)\n            return -2;\n    }", "1", "n != 0 && n > 64", True),
    ("    if (n == 3)\n        goto bad;\n    if (n > 64) {\nbad:\n        return -2;\n    }", "3", "", False),
    ("    switch (n) {\n    case 1:\n        n = 0;\n    case 2:\n        return -2;\n    }", "1", "", False),
    ("    switch (n) {\n    case 2:\n        return -2;\n    }", "1", "n == 2", True)])
def test_only_a_condition_the_cause_must_pass_rules_it_out(tmp_path, body, arg, when, ruled):
    assert _ruled(tmp_path, body, arg) == (when, ruled)


def test_a_call_known_by_name_only_has_unknown_handling_and_rules_nothing_out():
    base = {"send.c": "int send(int n)\n{\n    u->errors = 0;\n    return 0;\n}\n",
            "b.c": "int b(void)\n{\n    return send(1);\n}\n"}
    s = _parsed(base, {"send.c": "int send(int n)\n{\n    if (n > 64)\n        u->bad = 1;\n    u->errors = 0;\n    return 0;\n}\n",
                       "b.c": base["b.c"] + "int c(void)\n{\n    return b() + u->bad;\n}\n"})
    causes, found = _find(s.x, Sources(s.x), ["send"])
    assert [(c.kind, c.at.text, c.when) for c in causes] == [("writes", "u->bad = 1", "n > 64")]
    assert [(p.label, p.kind, p.handling, p.args, p.unreachable) for p in found] == [("b", "call", "unknown", ["1"], [])]


DEV = "struct dev { int errors; int count; int *p; };\n"


def test_a_removed_function_still_called_is_a_place(tmp_path):
    base = {**SEND, "b.c": USER + "void b(void)\n{\n    send(1);\n}\n"}
    s = _ws(tmp_path, ["send"], base, {"a/send.c": '#include "send.h"\n'})
    assert [(c.kind, c.at.line, c.at.text) for c in s.causes] == [("removed", 2, "int send(int n)")]
    assert [(p.label, p.at.text, p.changed) for p in s.places] == [("b", "send(1)", False)]


def test_a_shared_sink_and_test_code_give_no_place(tmp_path):
    from codetortoise.impact import SinkInfo
    text = "#include \"a/dev.h\"\nvoid f(struct dev *d)\n{\n%s}\n"
    user = '#include "a/dev.h"\nint %s(struct dev *d)\n{\n    f(d);\n    return d->errors;\n}\n'
    base = {"a/dev.h": DEV + "void f(struct dev *d);\n", "f.c": text % "", "r.c": user % "r", "tests/t.c": user % "t"}
    s = _ws(tmp_path, ["f"], base, {"f.c": text % "    d->errors = 1;\n"})
    assert {(p.label, p.kind) for p in s.places} == {("r", "call"), ("r", "reads")}
    field = s.causes[0].field
    s.x.im.sinks[field] = SinkInfo(field=field, label="dev::errors", users=99, why="marked")
    causes, found = _find(s.x, s.src, ["f"])
    assert [c.kind for c in causes] == ["body"] and [(p.label, p.kind) for p in found] == [("r", "call")]


def test_a_changed_macro_is_used_where_code_names_it_at_most_five_times(tmp_path):
    use = '#include "a/m.h"\n// LIMIT\nint lim[LIMIT];\nint u(void)\n{\n    puts("LIMIT");\n' + "    LIMIT;\n" * 6 + "}\n"
    s = _change(tmp_path, {"a/m.h": "#define LIMIT 4\n#define GONE 1\n", "u.c": use, "tests/t.c": use, "v.c": "int v = GONE;\n"},
                {"a/m.h": "#define LIMIT 8\n"})
    root = str(tmp_path / "ws")
    src = Sources(s.x, _on_disk)
    causes = pl.find_causes(s.x, src, [], s.x.c.dm.types)
    assert [(c.kind, c.node, c.at.text) for c in causes] == [
        ("removed", "a/m.h#GONE", "#define GONE 1"), ("declaration", "a/m.h#LIMIT", "#define LIMIT 8")]
    found = pl.find_places(s.x, src, causes, [], lambda h: {f"{root}/u.c", f"{root}/tests/t.c", f"{root}/v.c"}, _on_disk)
    assert [(p.label, p.at.line) for p in found if p.about == "a/m.h#LIMIT"] == [
        ("u.c", 3), ("u", 7), ("u", 8), ("u", 9), ("u", 10)]
    assert [(p.label, p.at.text) for p in found if p.about == "a/m.h#GONE"] == [("v.c", "GONE")]


def test_a_changed_functions_name_used_for_something_else_is_no_use(tmp_path):
    use = ('#include "a/s.h"\nstruct ops { int (*send)(int); };\nint (*op)(int) = send;\nint a(struct ops *o)\n{\n'
           "    return o->send(1);\n}\nint b(int send)\n{\n    return send;\n}\nint c(void)\n{\n    return op == send;\n}\n")
    s = _change(tmp_path, {"a/s.h": "int send(int n);\n", "u.c": use}, {"a/s.h": "int send(int count);\n"})
    src = Sources(s.x, _on_disk)
    found = pl.find_places(s.x, src, pl.find_causes(s.x, src, [], s.x.c.dm.types), [],
                           lambda h: {str(tmp_path / "ws" / "u.c")}, _on_disk)
    assert [(p.label, p.at.line) for p in found] == [("u.c", 3), ("c", 14)]


def test_places_unlike_each_other_come_first(tmp_path):
    rows = "".join(f"void c{i}(void)\n{{\n    send(n{i});\n}}\n" for i in range(3))
    base = {**SEND, "b.c": USER + "extern int n0, n1, n2;\n" + rows + "int z(void)\n{\n    return send(n0);\n}\n"}
    s = _ws(tmp_path, ["send"], base, LONG)
    assert [p.label for p in s.places] == ["c0", "z", "c1", "c2"]


def test_a_methods_own_field_is_read_by_its_plain_name(tmp_path):
    text = "#include \"d.hpp\"\nint Dev::send(int n) { return 0; }\nvoid Dev::set(int n)\n{\n%s}\n" \
           "int use(Dev &d)\n{\n    return d.get();\n}\n"
    s = _ws(tmp_path, ["Dev::set"], {"d.hpp": CLASS, "d.cpp": text % ""},
            {"d.hpp": CLASS + "// two\n", "d.cpp": text % "    level = n;\n"})
    assert [(c.kind, c.at.text) for c in s.causes] == [("writes", "level = n")]
    assert {(p.label, p.kind, p.at.text, p.handling) for p in s.places} == {
        ("Dev::get", "reads", "level", "returned"), ("use", "call", "d.get()", "returned")}


def test_a_call_in_an_ifs_initializer_or_test_is_not_ignored(tmp_path):
    call = USER + "int b(int n)\n{\n    if (int r = 1; send(n))\n        return r;\n    return 0;\n}\n"
    base = {"a/send.h": "int send(int n);\n", "a/send.cpp": SEND["a/send.c"], "b.cpp": call}
    s = _ws(tmp_path, ["send"], base, {"a/send.cpp": LONG["a/send.c"]})
    assert s.p["b"].handling in ("used", "unknown")


def test_a_check_goes_to_the_call_it_names(tmp_path):
    base = {**SEND, "b.c": USER + "void b(int n)\n{\n    send(n);\n    send(n);\n}\n"}
    s = _change(tmp_path, base, LONG)
    b, send = (next(n for n in s.x.im.nodes if s.x.label(n) == name) for name in ("b", "send"))
    checks = [Check(key=f"k{ln}", kind="result", path="b.c", line=ln, node=b, related=send, text="") for ln in (4, 5)]
    _, found = _find(s.x, Sources(s.x, _on_disk), ["send"], checks)
    assert [(p.at.line, p.checks) for p in found] == [(4, ["k4"]), (5, ["k5"])]


def test_statics_of_two_files_of_one_name_are_two_functions(tmp_path):
    a, b = "int a(void)\n{\n    return send(1);\n}\n", "int b(void)\n{\n    return send(100);\n}\n"
    base = {"a/u.c": _twins("static ", "", a), "b/u.c": _twins("static ", "    n++;\n", b)}
    s = _ws(tmp_path, ["send"], base, {"a/u.c": _twins("static ", LONG_BODY, a), "b/u.c": base["b/u.c"] + "int z;\n"})
    assert [(c.kind, c.at.path, c.at.text) for c in s.causes] == [("returns", "a/u.c", "return -2")]
    assert [(p.label, p.unreachable) for p in s.places] == [("a", [])]
    assert not _complete(s)


def test_a_function_two_programs_define_keeps_to_the_file_the_change_edits(tmp_path):
    a, b = "int a(void)\n{\n    return send(1);\n}\n", "int b(void)\n{\n    return send(100);\n}\n"
    base = {"a/x.c": _twins("", "", a), "b/y.c": _twins("", "", b)}
    s = _ws(tmp_path, ["send"], base, {"a/x.c": _twins("", LONG_BODY, a), "b/y.c": base["b/y.c"] + "int z;\n"})
    assert [(c.kind, c.at.path) for c in s.causes] == [("returns", "a/x.c")]
    assert [p.label for p in s.places] == ["a"] and not _complete(s)


def test_two_files_own_structs_of_one_name_do_not_share_their_fields(tmp_path):
    own = "struct dev { int errors; };\n"
    f = own + "int f(struct dev *d)\n{\n%s    return 0;\n}\n"
    g = "\n" + own + "int g(struct dev *d)\n{\n    return d->errors;\n}\n"
    s = _ws(tmp_path, ["f"], {"a.c": f % "", "b.c": g}, {"a.c": f % "    d->errors = 1;\n", "b.c": g + "int z;\n"})
    assert [c.kind for c in s.causes] == ["writes"] and s.places == []


@pytest.mark.parametrize("macro, row, ruled", [
    ("#define BUF_SZ 16", "char b[BUF_SZ]; b[0] = 0;", True), ("#define EBAD 22", "if (!n) return -EBAD;", True),
    ("#define LOW 1\n#define MASK (LOW & 3)", "other = MASK;", True), ("#define TWICE(x) ((x) + (x))", "other = TWICE(2);", True),
    ("#define SETN n = 100", "SETN;", False), ("#define GROW (n += 100)", "GROW;", False), ("#define UP n++", "UP;", False),
    ("#define VIA fix(&n)", "VIA;", False), ("#define AT (&n)", "*AT = 100;", False),
    ("#define SETN n = 100\n#define ALSO SETN", "ALSO;", False), ("#define ALIAS n", "ALIAS = 100;", False),
    ("#define ALIAS (n)", "ALIAS++;", False), ("#define SAME(x) x", "SAME(n) = 100;", False),
    ("#define LOW 1\n#define ALSO LOW", "other = ALSO;", True)])
def test_only_a_macro_that_may_write_keeps_a_cause_from_being_ruled_out(tmp_path, macro, row, ruled):
    text = f"{macro}\nint other;\nvoid fix(int *);\nint send(int n)\n{{\n    {row}\n%s    return 0;\n}}\n"
    s = _ws(tmp_path, ["send"], {**CALLER, "a/send.c": text % ""}, {"a/send.c": text % LONG_BODY})
    assert s.p["b"].unreachable == ([s.c["return -2"].id] if ruled else [])


def test_a_macro_before_the_test_may_change_what_it_tests(tmp_path):
    head = "int send(int n);\n#define SETN n = 100\n#define GROW() n += 100\n"
    for i, row in enumerate(("SETN;", "GROW();")):
        (tmp_path / str(i)).mkdir()
        s = _ws(tmp_path / str(i), ["send"], {**CALLER, "a/send.h": head},
                {"a/send.c": '#include "send.h"\n' + _twins("", f"    {row}\n" + LONG_BODY)})
        assert s.p["b"].unreachable == []


@pytest.mark.parametrize("row, read", [
    ("fill(&d->errors);", False), ("return &d->errors;", False), ("int *q = &d->errors;", False), ("fill(&(d->errors));", False),
    ("FILL(d->errors);", False), ("int k = sizeof(d->errors);", False), ("int k = d->errors;", True),
    ("fill(d->cells);", False), ("int *q = d->cells;", False), ("int k = d->cells[1];", True), ("sum(d->cells);", True)])
def test_taking_a_fields_address_is_no_read(tmp_path, row, read):
    text = ("struct dev { int errors; int cells[4]; };\nvoid fill(int *);\nint sum(const int *);\n#define FILL(x) fill(&(x))\n"
            "void f(struct dev *d)\n{\n%s}\nint *g(struct dev *d)\n{\n    " + row + "\n    return 0;\n}\n")
    s = _ws(tmp_path, ["f"], {"d.c": text % ""}, {"d.c": text % "    d->errors = 1;\n    d->cells[0] = 1;\n"})
    assert [p.kind for p in s.places] == (["reads"] if read else [])


@pytest.mark.parametrize("row, handling", [
    ("if (LESS(0, send(1))) other = 1;", "unknown"), ("if (POS()) other = 1;", "unknown"),
    ("if (SAME(0, send(1))) other = 1;", "compared with ==0"), ("if (send(1) == CODE(3)) other = 1;", "compared with ==3"),
    ("if (send(1) == THREE) other = 1;", "compared with THREE (==3)")])
def test_a_comparison_a_macro_makes_is_not_read_the_wrong_way(tmp_path, row, handling):
    macros = ("#define LESS(a, b) ((a) < (b))\n#define SAME(a, b) ((a) == (b))\n#define POS() (0 < send(1))\n"
              "#define CODE(x) (x)\n#define THREE 3\nint other;\n")
    user = f"void b(void)\n{{\n    {row}\n}}\nvoid c(void)\n{{\n    send(1);\n}}\n"
    s = _ws(tmp_path, ["send"], {**SEND, "b.c": USER + macros + user}, LONG)
    assert s.p["b"].handling == handling


@pytest.mark.parametrize("row, handling, hop", [
    ("static_cast<void>(send(100));", "ignored", False), ("return static_cast<int>(send(100));", "returned", True),
    ("return int(send(100));", "returned", True)])
def test_a_named_cast_passes_the_value_on(tmp_path, row, handling, hop):
    base = {"a/send.h": SEND["a/send.h"], "a/send.cpp": SEND["a/send.c"],
            "b.cpp": USER + f"int b()\n{{\n    {row}\n    return 0;\n}}\nint c()\n{{\n    return b();\n}}\n"}
    s = _ws(tmp_path, ["send"], base, {"a/send.cpp": LONG["a/send.c"]})
    assert (s.p["b"].handling, "c" in s.p) == (handling, hop)


def test_a_macro_of_the_functions_own_name_hides_its_arguments(tmp_path):
    base = {**SEND, "b.c": USER + "#define send(n) send((n) + 100)\nvoid b(void)\n{\n    send(1);\n}\n"}
    s = _ws(tmp_path, ["send"], base, LONG)
    assert (s.p["b"].args, s.p["b"].unreachable) == ([], [])


def test_a_call_only_measured_is_no_place(tmp_path):
    s = _ws(tmp_path, ["send"], {**SEND, "b.c": USER + "int b(void)\n{\n    return sizeof(send(1));\n}\n"}, LONG)
    assert s.places == []


def test_two_functions_one_macro_line_calls_are_two_places(tmp_path):
    base = {"s.c": "int e(int n)\n{\n    return 0;\n}\nint f(int n)\n{\n    return 0;\n}\n#define BOTH() (e(1), f(1))\n"
                   "void b(void)\n{\n    BOTH();\n}\n"}
    s = _ws(tmp_path, ["e", "f"], base, {"s.c": base["s.c"].replace("return 0", "return 5")})
    assert [(p.label, p.at.text) for p in s.places] == [("b", "BOTH();")] * 2 and len({p.about for p in s.places}) == 2


def _uses(tmp_path, before, after, user, more=(), files=False):
    s = _change(tmp_path, {"a.hpp": before, "u.cpp": '#include "a.hpp"\n' + user, **dict(more)}, {"a.hpp": after})
    src = Sources(s.x, _on_disk)
    causes = pl.find_causes(s.x, src, [], s.x.c.dm.types)
    return causes, [p.label for p in pl.find_places(s.x, src, causes, [], lambda h: {str(tmp_path / "ws" / "u.cpp")}, _on_disk,
                                                         iter_source_files(tmp_path / "ws") if files else ())]


def test_a_type_of_another_scope_is_no_use(tmp_path):
    text = "namespace a { struct Cfg {\n int x;\n%s}; }\nnamespace b { struct Cfg {\n int x;\n}; }\n"
    user = "int g(b::Cfg &c) { return c.x; }\nint h(a::Cfg &c) { return c.x; }\nusing namespace b;\nint i(Cfg &c) { return c.x; }\n"
    assert _uses(tmp_path, text % "", text % " int y;\n", user)[1] == ["h"]


CFG = "struct Cfg {\n int x;\n%s};\n"
A_CFG, B_CFG = "namespace a { " + CFG + "}\n", "namespace b { " + CFG % "" + "}\n"
B_G = "namespace b { int g(Cfg &c) { return c.x; } }\n"


@pytest.mark.parametrize("before, after, more, user, used", [
    (A_CFG % "", A_CFG % " int y;\n", {"o.hpp": B_CFG}, '#include "o.hpp"\n' + B_G + "int h(a::Cfg &c) { return c.x; }\n", ["h"]),
    (CFG % "", CFG % " int y;\n", {"o.hpp": B_CFG}, '#include "o.hpp"\n' + B_G, []),
    (CFG % "", CFG % " int y;\n", {"o.hpp": '#include "in/p.hpp"\n', "in/p.hpp": B_CFG}, '#include "o.hpp"\n' + B_G, []),
    (CFG % "", CFG % " int y;\n", {"o.hpp": "namespace b { using Cfg = int; }\n"},
     '#include "o.hpp"\nnamespace b { int g(Cfg c) { return c; } }\n', []),
    (CFG % "", CFG % " int y;\n", {"o.hpp": "namespace b { struct Cfg; int k(Cfg *); }\n"},
     '#include "o.hpp"\nnamespace b { int g(Cfg *c) { return k(c); } }\n', []),
    (CFG % "", CFG % " int y;\n", {}, '#include "gone.hpp"\n#include <fmt/format.h>\nint g(Cfg &c) { return c.x; }\n', ["g"]),
    (CFG % "", CFG % " int y;\n", {"o.hpp": "struct Cfg;\n"},
     '#include <vector>\n#include "o.hpp"\nint g(Cfg &c) { return c.x; }\n', ["g"]),
    ("int send(int n);\n", "int send(int n, int k = 0);\n", {"o.hpp": "int send(double d);\n"},
     '#include "o.hpp"\nint g() { return send(1.5); }\n', []),
    ("int send(int n);\n", "int send(int n, int k = 0);\n", {}, "int g() { return send(1); }\n", ["g"])])
def test_a_second_declaration_in_any_header_in_reach_leaves_a_plain_name_out(tmp_path, before, after, more, user, used):
    assert _uses(tmp_path, before, after, user, more)[1] == used


def test_an_include_is_found_by_the_end_of_its_path(tmp_path):
    for files, used in ((False, ["b::g"]), (True, [])):       # not found, it is passed over
        (tmp_path / str(files)).mkdir()
        got = _uses(tmp_path / str(files), CFG % "", CFG % " int y;\n", '#include "in/o.hpp"\n' + B_G,
                    {"lib/in/o.hpp": B_CFG}, files=files)
        assert got[1] == used


def test_a_use_the_build_leaves_out_is_no_use(tmp_path):
    user = "#if 0\nint g(Cfg &c) { return c.x; }\n#endif\nint h(Cfg &c) { return c.x; }\n"
    assert _uses(tmp_path, CFG % "", CFG % " int y;\n", user)[1] == ["h"]


def test_an_overloads_use_is_not_guessed(tmp_path):
    text = "int send(int n%s);\nint send(double d);\n"
    assert _uses(tmp_path, text % "", text % ", int k = 0", "int g() { return send(1.5); }\n")[1] == []


def test_a_comment_in_a_declaration_changes_nothing(tmp_path):
    text = "struct Cfg {\n int x; %s\n};\n"
    assert _uses(tmp_path, text % "", text % "// why", "int g(Cfg &c) { return c.x; }\n") == ([], [])


def test_a_function_that_comes_back_to_itself_rules_nothing_out(tmp_path):
    body = "    if (n == 0)\n        return again();\n" + LONG_BODY
    more = "int again(void)\n{\n    return send(100);\n}\n"
    s = _ws(tmp_path, ["send"], {**CALLER, "a/send.h": "int send(int n);\nint again(void);\n",
                                 "a/send.c": SEND["a/send.c"] + more},
            {"a/send.c": '#include "send.h"\n' + _twins("", body, more)})
    assert all(p.unreachable == [] for p in s.places) and {"b", "again"} <= set(s.p)


@pytest.mark.parametrize("body, read", [
    ("    struct dev t;\n    t.errors = 0;\n    return t.errors;\n", False),
    ("    struct dev t = {0};\n    return t.errors;\n", False),
    ("    struct dev t;\n    f(&t);\n    return t.errors;\n", True),
    ("    struct dev t = *d;\n    return t.errors;\n", True)])
def test_a_functions_own_struct_is_read_only_when_another_may_have_set_it(tmp_path, body, read):
    text = "struct dev { int errors; };\nvoid f(struct dev *d)\n{\n%s}\nint g(struct dev *d)\n{\n" + body + "}\n"
    s = _ws(tmp_path, ["f"], {"d.c": text % ""}, {"d.c": text % "    d->errors = 1;\n"})
    assert ("reads" in {p.kind for p in s.places}) is read


REFS = ("struct dev { int errors; int cells[4]; const int *at; };\nvoid see(const int &x);\n"
        "template <class T> void t_see(const T &x) { (void)x; }\n\nstruct S { S(int &x); S(int x, int y); };\n"
        "struct T { int *p; void put(int &x); };\n"
        "void fill(int &x);\nvoid look(int x);\nvoid mix(int &x);\nvoid mix(double x);\nextern int other;\n")


@pytest.mark.parametrize("row, handling", [
    ("int &r = d->errors;", None), ("const auto &r = d->errors;", "unknown"), ("int const &r{d->errors};", "unknown"),
    ("see(d->errors);", "unknown"), ("t_see(d->errors);", "unknown"), ("auto &&r = d->errors;", None),
    ("const int *&r = d->at;", None), ("const int *const &r = d->at;", "unknown"), ("int &r{d->errors};", None),
    ("int &r = (n ? d->errors : other);", None), ("int &r = static_cast<int &>(d->errors);", None),
    ("fill(d->errors);", None), ("T t; t.put(d->errors);", None), ("for (int &c : d->cells) c++;", None),
    ("unseen(d->errors);", "unknown"), ("S s(d->errors);", "unknown"), ("S s{d->errors};", "unknown"),
    ("mix(d->errors);", "unknown"), ("auto l = [&r = d->errors] { return r; };", None),
    ("look(d->errors);", "used"), ("int k = d->errors;", "stored"), ("int k = static_cast<int>(d->errors);", "stored"),
    ("if (d->errors > 5) n++;", "compared with >5")])
def test_a_reference_bound_to_a_field_is_no_read(tmp_path, row, handling):
    text = REFS + "void f(struct dev *d)\n{\n%s}\nvoid g(struct dev *d, int n)\n{\n    " + row + "\n}\n"
    s = _ws(tmp_path, ["f"], {"d.cpp": text % ""}, {"d.cpp": text % "    d->errors = 1;\n    d->cells[0] = 1;\n    d->at = 0;\n"})
    assert [p.handling for p in s.places] == ([] if handling is None else [handling])


@pytest.mark.parametrize("head, hop", [("int &g(struct dev *d)", False), ("auto g(struct dev *d) -> int &", False),
                                       ("const int &g(struct dev *d)", None), ("auto g(struct dev *d) -> const int &", None),
                                       ("int g(struct dev *d)", True)])
def test_a_field_returned_by_reference_is_no_read(tmp_path, head, hop):
    text = (REFS + "void f(struct dev *d)\n{\n%s}\n" + head + "\n{\n    return d->errors;\n}\n"
            "int k(struct dev *d)\n{\n    return g(d);\n}\n")
    s = _ws(tmp_path, ["f"], {"d.cpp": text % ""}, {"d.cpp": text % "    d->errors = 1;\n"})
    assert [(p.label, p.handling) for p in s.places] == (
        [("g", "unknown")] if hop is None else [("g", "returned"), ("k", "returned")] if hop else [])
