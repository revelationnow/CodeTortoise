"""Where a change comes from and the exact places it reaches (spec 2026-12-24-guided-read §5.3, §7)."""
from types import SimpleNamespace

import pytest
from test_guided_parts import _change, _parsed, _read

from codetortoise.fixture_large import build_large_fixture
from codetortoise.gates import Sources
from codetortoise.guided import places as pl
from codetortoise.index.symbols import iter_source_files
from codetortoise.reading import Check, rel_path


def _utf16(row, a, b):
    return row.encode("utf-16-le")[a * 2:b * 2].decode("utf-16-le")


def _find(x, src, names, checks=(), headers=(), includers=None, read_text=None):
    """The causes and places of the functions `names` and of the declarations changed in `headers`."""
    nodes = [n for n in x.changed if x.label(n) in names]
    assert len(nodes) == len(names)
    decls = [t for t in x.c.dm.types if rel_path(x, t.file) in headers]
    causes = pl.find_causes(x, src, nodes, decls)
    found = pl.find_places(x, src, causes, list(checks), includers, read_text)
    _exact(x, src, causes, found)
    return causes, found


def _exact(x, src, causes, found):
    """Every expression is the text its place in the file holds, and the ids count up."""
    for e in [c.at for c in causes if c.kind != "removed"] + [p.at for p in found]:
        rows = src.rows(next(p for p in {*x.texts, *(c.file for c in x.calls_after), *(a.file for a in x.fields_after)}
                             if rel_path(x, p) == e.path))
        part = rows[e.line - 1:e.end_line]
        got = [_utf16(r, e.col if i == 0 else 0, e.end_col if i == len(part) - 1 else 1 << 20) for i, r in enumerate(part)]
        assert "\n".join(got) == e.text
    assert [c.id for c in causes] == [f"E{i}" for i in range(1, len(causes) + 1)]
    assert [p.id for p in found] == [f"L{i}" for i in range(1, len(found) + 1)]


def _on_disk(path):
    try:
        with open(path, newline="") as f:
            return f.read()
    except OSError:
        return None


def _ws(tmp_path, names, base, *cls, **kw):
    """The same for a small git workspace parsed by clang."""
    s = _change(tmp_path, base, *cls)
    src = Sources(s.x, _on_disk)
    causes, found = _find(s.x, src, names, read_text=_on_disk, **kw)
    return SimpleNamespace(x=s.x, src=src, causes=causes, places=found, files=iter_source_files(tmp_path / "ws"),
                           c={c.at.text: c for c in causes}, p={p.label: p for p in found})


@pytest.fixture(scope="module")
def uart(demo):
    causes, found = _find(demo.x, demo.src, ["uart_send"], demo.r.checks, read_text=demo.read_text)
    return SimpleNamespace(causes=causes, places=found, p={p.label: p for p in found})


# ------------------------------------------------------------------ the demo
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


def test_a_changed_signature_and_a_body_are_causes_and_a_changed_literal_is_a_body(demo):
    causes, _ = _find(demo.x, demo.src, ["hal_write", "svc::Engine::step"])
    assert {(c.kind, c.at.text) for c in causes} == {
        ("signature", "int hal_write(struct Regs *r, unsigned reg, int value)"), ("body", "r.n += 3;")}


# ------------------------------------------------------------------ exact expressions
SEND = {"a/send.h": "int send(int n);\n", "a/send.c": "#include \"send.h\"\nint send(int n)\n{\n    return 0;\n}\n"}
LONG = {"a/send.c": "#include \"send.h\"\nint send(int n)\n{\n    if (n > 64)\n        return -2;\n    return 0;\n}\n"}
USER = '#include "a/send.h"\n'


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


# ------------------------------------------------------------------ handling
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


# ------------------------------------------------------------------ what literal arguments rule out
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


# ------------------------------------------------------------------ causes
DEV = "struct dev { int errors; int count; int *p; };\n"


def _dev(tmp_path, before, after, more=""):
    text = "struct dev { int errors; int count; int *p; };\nvoid fill(int *);\nvoid f(struct dev *d, int n)\n{\n%s}\n" + more
    return _ws(tmp_path, ["f"], {"d.c": text % before}, {"d.c": text % after})


def test_a_write_moved_or_reworded_is_not_a_write_the_change_adds(tmp_path):
    s = _dev(tmp_path, "    d->errors = 1;\n    d->count = 5;\n    n++;\n", "    n++;\n    d->errors = 1;\n    d->count = 6;\n")
    assert [c.kind for c in s.causes] == ["body"]


def test_a_second_write_of_a_field_under_a_new_condition_is_added(tmp_path):
    s = _dev(tmp_path, "    d->errors++;\n", "    d->errors++;\n    if (n > 3)\n        d->errors++;\n")
    assert [(c.kind, c.at.line, c.when) for c in s.causes] == [("writes", 7, "n > 3")]


def test_a_write_whose_field_is_a_guess_or_whose_object_is_local_is_no_cause(tmp_path):
    s = _dev(tmp_path, "    n++;\n",
             "    int *q = &d->errors;\n    *q = 1;\n    q = &d->count;\n    struct dev t;\n"
             "    t.errors = 1;\n    fill(&d->count);\n    n++;\n")
    assert [c.kind for c in s.causes] == ["body"]


def test_a_new_value_only_a_lambda_returns_is_not_the_functions(tmp_path):
    text = "int f(int n)\n{\n%s    return 0;\n}\n"
    s = _ws(tmp_path, ["f"], {"f.cpp": text % ""}, {"f.cpp": text % "    auto g = [](int k) { return -2; };\n    g(n);\n"})
    assert [c.kind for c in s.causes] == ["body"]


def test_a_function_new_in_the_change_has_no_new_return_values(tmp_path):
    s = _ws(tmp_path, ["b"], SEND, {"b.c": USER + "int b(void)\n{\n    return send(1);\n}\n"})
    assert [(c.kind, c.at.text) for c in s.causes] == [("body", "int b(void)")]


def test_a_removed_function_still_called_is_a_place(tmp_path):
    base = {**SEND, "b.c": USER + "void b(void)\n{\n    send(1);\n}\n"}
    s = _ws(tmp_path, ["send"], base, {"a/send.c": '#include "send.h"\n'})
    assert [(c.kind, c.at.line, c.at.text) for c in s.causes] == [("removed", 2, "int send(int n)")]
    assert [(p.label, p.at.text, p.changed) for p in s.places] == [("b", "send(1)", False)]


# ------------------------------------------------------------------ what gives no place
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


CLASS = "struct Dev {\n    int level;\n    virtual int send(int n);\n    int get() { return level; }\n    void set(int n);\n};\n"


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


# ------------------------------------------------------------------ coverage
def test_every_caller_of_the_demos_functions_is_known(demo):
    files = iter_source_files(demo.c.root)
    by = {demo.x.label(n): n for n in demo.x.im.nodes}
    assert pl.complete(demo.x, by["uart_send"], demo.src, files)
    assert pl.complete(demo.x, by["svc::Engine::step"], demo.src, files)
    assert not pl.complete(demo.x, by["uart_send"], demo.src, [])            # the workspace's files aren't known
    assert not pl.complete(demo.x, by["uart_errors"], demo.src, files)       # unchanged: its callers weren't looked for


def _complete(s, name="send", files=None):
    return pl.complete(s.x, next(n for n in s.x.changed if s.x.label(n) == name), s.src, s.files if files is None else files)


CALLER = {**SEND, "b.c": USER + "void b(void)\n{\n    send(1);\n}\n"}


def test_a_function_with_unparsed_callers_is_not_complete(tmp_path):
    from codetortoise.impact import Edge, Node
    s = _ws(tmp_path, ["send"], CALLER, LONG)
    nid = s.causes[0].node
    assert _complete(s)
    s.x.im.capped["send"] = 51
    assert not _complete(s)
    s.x.im.capped.clear()
    s.x.im.nodes["N99"] = Node(id="N99", key="ts:/far.c#far", label="far", file="/far.c", confidence="heuristic")
    s.x.im.edges.append(Edge(id="E99", src="N99", dst=nid, kind="call", confidence="heuristic"))
    x = type(s.x)(s.x.c)
    assert x.outside_callers(nid) and not pl.complete(x, nid, s.src, s.files)


def test_a_file_that_was_not_parsed_whole_leaves_callers_unknown(tmp_path):
    s = _ws(tmp_path, ["send"], CALLER, LONG)
    tu = next(fx.tu for fx in s.x.c.after if fx.tu.file.endswith("b.c"))
    for word in ("degraded", "failed"):
        tu.confidence = word
        assert not _complete(s)
    tu.confidence = "precise"
    assert _complete(s)
    (tmp_path / "ws" / "far.c").write_text("int x;\n")
    assert not _complete(s, files=iter_source_files(tmp_path / "ws"))


@pytest.mark.parametrize("more", ["int (*op)(int) = send;\n", "#define S(n) send(n)\n",
                                  "#ifdef OTHER\nvoid o(void) { send(2); }\n#endif\n"])
def test_a_mention_that_is_no_known_call_leaves_callers_unknown(tmp_path, more):
    assert not _complete(_ws(tmp_path, ["send"], {**CALLER, "b.c": CALLER["b.c"] + more}, LONG))


def test_a_name_in_a_comment_or_message_is_no_caller(tmp_path):
    assert _complete(_ws(tmp_path, ["send"], {**CALLER, "b.c": CALLER["b.c"] + '// send\nconst char *m = "send failed";\n'}, LONG))


def test_a_virtual_functions_callers_are_never_all_known(tmp_path):
    text = '#include "d.hpp"\nint Dev::send(int n)\n{\n    return %s;\n}\n'
    s = _ws(tmp_path, ["Dev::send"], {"d.hpp": CLASS, "d.cpp": text % "0"}, {"d.cpp": text % "n"})
    assert not _complete(s, "Dev::send")


def test_a_static_function_needs_only_its_own_file(tmp_path):
    text = "static int send(int n)\n{\n    return %s;\n}\nvoid b(void)\n{\n    send(1);\n}\n%s"
    (tmp_path / "1").mkdir()
    (tmp_path / "2").mkdir()
    assert _complete(_ws(tmp_path / "1", ["send"], {"s.c": text % ("0", "")}, {"s.c": text % ("n", "")}))
    taken = "int (*op)(int) = send;\n"
    assert not _complete(_ws(tmp_path / "2", ["send"], {"s.c": text % ("0", taken)}, {"s.c": text % ("n", taken)}))


# ------------------------------------------------------------------ one key for several functions
def _twins(kind, body, more=""):
    return f"{kind}int send(int n)\n{{\n{body}    return 0;\n}}\n{more}"


LONG_BODY = "    if (n > 64)\n        return -2;\n"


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


def test_when_the_change_edits_both_only_a_changed_line_is_given(tmp_path):
    base = {"a/u.c": _twins("static ", ""), "b/u.c": _twins("static ", "")}
    s = _ws(tmp_path, ["send"], base, {p: _twins("static ", LONG_BODY) for p in base})
    assert [(c.kind, c.at.line, c.at.text) for c in s.causes] == [("body", 3, "if (n > 64)")] and s.places == []


def test_two_files_own_structs_of_one_name_do_not_share_their_fields(tmp_path):
    own = "struct dev { int errors; };\n"
    f = own + "int f(struct dev *d)\n{\n%s    return 0;\n}\n"
    g = "\n" + own + "int g(struct dev *d)\n{\n    return d->errors;\n}\n"
    s = _ws(tmp_path, ["f"], {"a.c": f % "", "b.c": g}, {"a.c": f % "    d->errors = 1;\n", "b.c": g + "int z;\n"})
    assert [c.kind for c in s.causes] == ["writes"] and s.places == []


# ------------------------------------------------------------------ what decides whether a cause runs
def test_a_condition_the_build_leaves_out_is_not_stated(tmp_path):
    body = "#ifdef FOO\n    if (n > 64)\n#else\n    if (n > 0)\n#endif\n        return -2;\n"
    s = _ws(tmp_path, ["send"], {**CALLER}, {"a/send.c": '#include "send.h"\n' + _twins("", body)})
    assert [(c.kind, c.when, c.conditional) for c in s.causes] == [("returns", "", True)]
    assert s.p["b"].unreachable == [] and not _complete(s)


TRY = "#define TRY(e) ({ int r_ = (e); if (r_ < 0) return; r_; })\n"


@pytest.mark.parametrize("body, when, conditional", [
    ("    d->errors = 1;\n", "", False),
    ("    while (n > 64)\n        d->errors = 1;\n", "n > 64", False),
    ("    for (int i = 0; i < n; i++)\n        d->errors = 1;\n", "i < n", False),
    ("    do {\n        d->errors = 1;\n    } while (n--);\n", "", False),
    ("    n > 3 && (d->errors = 1);\n", "n > 3", False),
    ("    n > 3 || (d->errors = 1);\n", "!(n > 3)", False),
    ("    n > 4 ? (d->errors = 1) : 0;\n", "n > 4", False),
    ("    if (n <= 64)\n        return;\n    d->errors = 1;\n", "", True),
    ("    if (n <= 64)\n        return;\n    else\n        d->errors = 1;\n", "!(n <= 64)", False),
    ("    if (n == 3)\n        goto out;\n    d->errors = 1;\nout:\n    n++;\n", "", True),
    ("    switch (n) {\n    case 1:\n        n++;\n    case 2:\n        d->errors = 1;\n    }\n", "", True),
    ("    switch (n) {\n    case 1:\n        return;\n    case 2:\n        d->errors = 1;\n    }\n", "n == 2", False),
    ("    switch (n) {\n    case 1:\n        break;\n    default:\n        d->errors = 1;\n    }\n", "", True),
    ("    while (n--) {\n        if (n == 3)\n            continue;\n        d->errors = 1;\n    }\n", "n--", True),
    ("    while (n--)\n        if (n == 3)\n            break;\n    d->errors = 1;\n", "", False),
    ("#define NEED(x) if (!(x)) return\n    NEED(n);\n    d->errors = 1;\n", "", True),
    ("#define SET(x) if (n) x = 1\n    SET(d->errors);\n", "", True),
    (TRY + "    int v = TRY(n);\n    d->errors = v;\n", "", True),
    ("#define OUT (n ? leave() : 0)\n    int v = OUT;\n    d->errors = v;\n", "", True),
    (TRY + "#define ALSO(e) TRY(e)\n    int v = ALSO(n);\n    d->errors = v;\n", "", True),
    ("    assert(n);\n    d->errors = 1;\n", "", True),
    ("#define TWICE(x) ((x) + (x))\n    int v = TWICE(n);\n    d->errors = v;\n", "", False),
    ("#define ADD(x) do { n += (x); } while (0)\n    ADD(2);\n    d->errors = 1;\n", "", False),
    (TRY + "    d->errors = 1;\n    n = TRY(n);\n", "", False),
    ("    if (n > 0\n#ifdef FOO\n        && n > 64\n#endif\n        )\n        d->errors = 1;\n", "", True)])
def test_a_cause_says_what_decides_whether_it_runs(tmp_path, body, when, conditional):
    text = ("#include <assert.h>\nstruct dev { int errors; int count; int *p; };\nint leave(void);\n"
            "void f(struct dev *d, int n)\n{\n%s}\n")
    s = _ws(tmp_path, ["f"], {"d.c": text % ""}, {"d.c": text % body})
    assert [(c.kind, c.when, c.conditional) for c in s.causes if c.kind == "writes"] == [("writes", when, conditional)]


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


G = "int g(struct dev *d)\n{\n    return f(d, 1);\n}\nint h(struct dev *d)\n{\n    return g(d);\n}\n"
FIRST = "#ifdef FOO\n    if (n > 64)\n        %s;\n#else\n    if (n > 0)\n        %s;\n#endif\n"


@pytest.mark.parametrize("body, causes, hop", [
    (FIRST % (("return -2",) * 2), [("returns", 9, "n > 0", False)], True),
    (FIRST % (("d->errors = 1",) * 2), [("writes", 9, "n > 0", False)], False),
    ("#if 0\n    return -2;\n#endif\n    if (n > 0)\n        return -2;\n", [("returns", 8, "n > 0", False)], True),
    ("#ifdef FOO\n    if (n > 0)\n        return -2;\n#elif defined(BAR)\n    return -2;\n#elif !defined(BAZ)\n"
     "    if (n > 0)\n        return -2;\n#else\n    return -2;\n#endif\n", [("returns", 11, "n > 0", False)], True),
    ("#ifndef FOO\n#if defined(BAR) && BAR > 1\n    return -2;\n#else\n    if (n > 0)\n        return -2;\n#endif\n#else\n"
     "    return -2;\n#endif\n", [("returns", 9, "n > 0", False)], True),
    ("#ifdef FOO\n    return n;\n#endif\n", [("body", 5, "", True)], False),
    ("#ifdef FOO\n    return -2;\n#endif\n", [], False),              # clang would have reported it
    ("#ifdef FOO\n    if (n > 64)\n        return -2;\n#endif\n", [], False),
    ("#ifdef FOO\n    if (n > 64)\n        return -2;\n#else\n    n = 3;\n#endif\n", [("body", 8, "", False)], True),
    ("#ifdef FOO\n    return 0;\n#endif\n    d->errors = 1;\n", [("writes", 7, "", False)], False),
    ("#ifdef FOO\n    n++;\n#endif\n    d->errors = 1;\n", [("writes", 7, "", False)], False),
    ("#ifdef FOO\n    if (n > 1)\n        return 0;\n#else\n    d->count = 1;\n#endif\n    d->errors = 1;\n",
     [("writes", 8, "", False), ("writes", 10, "", False)], False),
    ("#if 0\n    return n;\n#endif\n", [], False)])
def test_code_the_build_leaves_out_gives_no_fact(tmp_path, body, causes, hop):
    text = "struct dev { int errors; int count; };\nint f(struct dev *d, int n)\n{\n%s    return 0;\n}\n" + G
    s = _ws(tmp_path, ["f"], {"d.c": text % ""}, {"d.c": text % body})
    assert [(c.kind, c.at.line, c.when, c.conditional) for c in s.causes] == causes
    assert ("h" in s.p) is hop


def test_a_headers_branch_may_be_left_out_for_another_file(tmp_path):
    head = "struct dev { int errors; };\nstatic inline void f(struct dev *d)\n{\n%s}\n"
    user = '#include "h.h"\nvoid %s(struct dev *d)\n{\n    f(d);\n}\n'
    base = {"h.h": head % "", "a.c": "#define FOO\n" + user % "a", "b.c": user % "b"}
    s = _ws(tmp_path, ["f"], base, {"h.h": head % "#ifdef FOO\n    d->errors = 1;\n#endif\n"})
    assert [(c.kind, c.when, c.conditional) for c in s.causes] == [("writes", "", True)]


@pytest.mark.parametrize("before, conditional", [
    ("#if 0\n    if (n)\n        return;\n#endif\n", False), ("#ifdef FOO\n    if (n)\n        return;\n#endif\n", True),
    ("#ifdef FOO\n    if (n)\n        return;\n#else\n    d->count = 1;\n#endif\n", False),
    ("    /*\n#if 0\n    */\n    if (n)\n        return;\n    /*\n#endif\n    */\n", True)])
def test_a_jump_the_build_leaves_out_keeps_nothing_from_running(tmp_path, before, conditional):
    text = "struct dev { int errors; int count; };\nvoid f(struct dev *d, int n)\n{\n" + before + "%s}\n"
    s = _ws(tmp_path, ["f"], {"d.c": text % ""}, {"d.c": text % "    d->errors = 1;\n"})
    assert [(c.kind, c.conditional) for c in s.causes] == [("writes", conditional)]


def test_a_macro_before_the_test_may_change_what_it_tests(tmp_path):
    head = "int send(int n);\n#define SETN n = 100\n#define GROW() n += 100\n"
    for i, row in enumerate(("SETN;", "GROW();")):
        (tmp_path / str(i)).mkdir()
        s = _ws(tmp_path / str(i), ["send"], {**CALLER, "a/send.h": head},
                {"a/send.c": '#include "send.h"\n' + _twins("", f"    {row}\n" + LONG_BODY)})
        assert s.p["b"].unreachable == []


# ------------------------------------------------------------------ writes, reads and returns that only look like it
@pytest.mark.parametrize("body, found", [
    ("    int *q = &d->errors;\n    *q = 1;\n", True),
    ("    int *q = &d->errors;\n    fill(q);\n    *q = 1;\n", True),
    ("    int *q = &d->errors;\n    q = &other;\n    *q = 1;\n", False),
    ("    int *q = &other;\n    if (n)\n        q = &d->errors;\n    *q = 1;\n", False),
    ("    int *q = &d->errors;\n    q++;\n    *q = 1;\n", False),
    ("    int *q = &d->errors;\n    move(&q);\n    *q = 1;\n", False),
    ("    int *q = &d->errors;\n    MOVE(q);\n    *q = 1;\n", False),
    ("    int *errors = &d->errors;\n    errors = &other;\n    *errors = 1;\n", False),
    ("    int *q = &d->errors;\n    q[0] = 1;\n", True),
    ("    int *q = &d->errors;\n    (*q)++;\n", True),
    ("    int *q = &d->errors;\n    q[1] = 1;\n", False),
    ("    int *q = &d->errors;\n    q[n] = 1;\n", False),
    ("    int *q = &d->errors;\n    *(q + 1) = 1;\n", False),
    ("    int *q = &d->errors;\n    PUT(q[1]);\n", False),
    ("    (&d->errors)[1] = 1;\n", False),
    ("    int *q = d->cells;\n    q[1] = 1;\n", True),
    ("    int *q = &d->cells[0];\n    q[n] = 1;\n", True)])
def test_a_write_through_a_pointer_counts_only_when_it_can_lead_nowhere_else(tmp_path, body, found):
    text = ("struct dev { int errors; int cells[4]; };\nint other;\nvoid fill(int *);\nvoid move(int **);\n"
            "#define MOVE(p) p = &other\n#define PUT(x) x = 1\n"
            "void f(struct dev *d, int n)\n{\n%s}\n")
    s = _ws(tmp_path, ["f"], {"d.c": text % ""}, {"d.c": text % body})
    assert [c.kind for c in s.causes] == (["writes"] if found else ["body"])


@pytest.mark.parametrize("row, read", [
    ("fill(&d->errors);", False), ("return &d->errors;", False), ("int *q = &d->errors;", False), ("fill(&(d->errors));", False),
    ("FILL(d->errors);", False), ("int k = sizeof(d->errors);", False), ("int k = d->errors;", True),
    ("fill(d->cells);", False), ("int *q = d->cells;", False), ("int k = d->cells[1];", True), ("sum(d->cells);", True)])
def test_taking_a_fields_address_is_no_read(tmp_path, row, read):
    text = ("struct dev { int errors; int cells[4]; };\nvoid fill(int *);\nint sum(const int *);\n#define FILL(x) fill(&(x))\n"
            "void f(struct dev *d)\n{\n%s}\nint *g(struct dev *d)\n{\n    " + row + "\n    return 0;\n}\n")
    s = _ws(tmp_path, ["f"], {"d.c": text % ""}, {"d.c": text % "    d->errors = 1;\n    d->cells[0] = 1;\n"})
    assert [p.kind for p in s.places] == (["reads"] if read else [])


INNER = "int inner(int n)\n{\n    if (n > 64)\n        return -2;\n    return 0;\n}\nvoid fill(int *);\nenum { BAD = -2 };\n"
TRIES = "#define FAIL(c, v) do { if (c) return v; } while (0)\n#define TWICE(x) ((x) + (x))\n"


@pytest.mark.parametrize("before, new", [
    ("    int r = 0;\n    if (n > 64)\n        r = -2;\n    return r;\n", False),
    ("    return n > 64 ? -2 : 0;\n", False),
    ("    return inner(n);\n", False),                       # its callee may return it
    ("    int r;\n    fill(&r);\n    return r;\n", False),
    ("    int r = -0x2;\n    return r;\n", False),
    ("    FAIL(n < 0, n);\n    return 0;\n", False),          # a macro may return anything
    ("    assert(n);\n    return 0;\n", False),              # one whose definition isn't found
    ("    MAYBE(n);\n    return 0;\n", True),
    ("#ifdef FOO\n    return n;\n#endif\n    return 0;\n", False),
    ("#if 0\n    return n;\n#endif\n    return 0;\n", True),
    ("    n = TWICE(n);\n    return 0;\n", True),
    ("    if (n == 1)\n        return 0x7;\n    return 0;\n", True),
    ("    return 0;\n", True)])
def test_a_return_is_of_a_new_value_only_when_every_old_one_is_known(tmp_path, before, new):
    text = '#include "send.h"\n#include <assert.h>\n' + INNER + TRIES + "#define MAYBE(n)\nint send(int n)\n{\n%s}\n"
    s = _ws(tmp_path, ["send"], {**CALLER, "a/send.c": text % before}, {"a/send.c": text % (LONG_BODY + before)})
    assert [(c.kind, c.new_value) for c in s.causes if c.at.text == "return -2"] == [("returns", new)]


@pytest.mark.parametrize("kind, old, now, new", [
    ("int", "0x10", "16", None), ("unsigned", "0xffffffff", "-1", False), ("unsigned char", "255", "-1", False),
    ("_Bool", "1", "2", False), ("int", "255", "-1", True)])
def test_values_are_compared_not_their_spelling(tmp_path, kind, old, now, new):
    text = f"{kind} f(int n)\n{{\n    if (n)\n        return %s;\n    return 0;\n}}\n"
    s = _ws(tmp_path, ["f"], {"d.c": text % old}, {"d.c": text % now})
    assert [c.new_value for c in s.causes if c.kind == "returns"] == ([] if new is None else [new])


def test_a_return_taken_away_is_a_change_beside_a_new_one(tmp_path):
    text = '#include "send.h"\nint send(int n)\n{\n%s    return 0;\n}\n'
    was = "    if (n < 0)\n        return -1;\n    if (n > 9)\n        return -3;\n"
    s = _ws(tmp_path, ["send"], {**CALLER, "a/send.c": text % was}, {"a/send.c": text % LONG_BODY})
    assert {c.kind for c in s.causes} == {"returns", "body"}


def test_the_same_signature_in_words_is_no_changed_signature(tmp_path):
    s = _ws(tmp_path, ["send"], CALLER, LONG)
    nid = s.causes[0].node
    s.x.fb[s.x.im.nodes[nid].key].signature = "int send(size_t)"          # as a parse missing a header has it
    assert [c.kind for c in pl.find_causes(s.x, s.src, [nid], [])] == ["returns"]


# ------------------------------------------------------------------ handling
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


# ------------------------------------------------------------------ uses of a type or function by its last name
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


# ------------------------------------------------------------------ callers complete can't see
@pytest.mark.parametrize("static", [True, False])
def test_an_included_file_that_is_not_known_leaves_callers_unknown(tmp_path, static):
    base = {"s.c": _twins("static " if static else "", "", '#include "t.inc"\n'),
            "t.inc": "int z(void)\n{\n    return send(7);\n}\n"}
    s = _ws(tmp_path, ["send"], base, {"s.c": _twins("static " if static else "", LONG_BODY, '#include "t.inc"\n')})
    assert not _complete(s)


def test_a_name_a_header_takes_the_address_of_leaves_a_statics_callers_unknown(tmp_path):
    more = '#include "t.h"\n'
    s = _ws(tmp_path, ["send"], {"s.c": _twins("static ", "", more), "t.h": "int (*op)(int) = send;\n"},
            {"s.c": _twins("static ", LONG_BODY, more)})
    assert not _complete(s)


@pytest.mark.parametrize("paste, whole", [("se##x", False), ("(x) /* ## */", True)])
def test_a_macro_that_pastes_names_leaves_callers_unknown(tmp_path, paste, whole):
    more = f"#define OP(x) {paste}\n" + ("int (*tab[])(int) = { OP(nd) };\n" if not whole else "")
    assert _complete(_ws(tmp_path, ["send"], {**CALLER, "b.c": CALLER["b.c"] + more}, LONG)) is whole


# ------------------------------------------------------------------ found looking for more of the same
def test_a_function_that_comes_back_to_itself_rules_nothing_out(tmp_path):
    body = "    if (n == 0)\n        return again();\n" + LONG_BODY
    more = "int again(void)\n{\n    return send(100);\n}\n"
    s = _ws(tmp_path, ["send"], {**CALLER, "a/send.h": "int send(int n);\nint again(void);\n",
                                 "a/send.c": SEND["a/send.c"] + more},
            {"a/send.c": '#include "send.h"\n' + _twins("", body, more)})
    assert all(p.unreachable == [] for p in s.places) and {"b", "again"} <= set(s.p)


@pytest.mark.parametrize("before", ["    while (1)\n        n++;\n", "    for (;;) {\n        switch (n) {\n        case 1:\n"
                                    "            break;\n        }\n    }\n", "    if (n)\n        dev_panic();\n"])
def test_what_may_never_be_got_past_leaves_a_cause_conditional(tmp_path, before):
    text = "struct dev { int errors; };\nvoid dev_panic(void);\nvoid f(struct dev *d, int n)\n{\n%s%s}\n"
    s = _ws(tmp_path, ["f"], {"d.c": text % (before, "")}, {"d.c": text % (before, "    d->errors = 1;\n")})
    assert [(c.kind, c.when, c.conditional) for c in s.causes] == [("writes", "", True)]


def test_a_macro_in_a_stated_condition_is_stated(tmp_path):
    body = "#define LONG(n) ((n) > 64)\n    if (LONG(n))\n        return -2;\n"
    s = _ws(tmp_path, ["send"], CALLER, {"a/send.c": '#include "send.h"\n' + _twins("", body)})
    assert [(c.when, c.conditional) for c in s.causes] == [("LONG(n)", False)]


def test_a_comment_in_a_function_changes_nothing_it_does(tmp_path):
    s = _ws(tmp_path, ["send"], CALLER, {"a/send.c": SEND["a/send.c"].replace("return 0;", "/* fine */\n    return 0;  // ok")})
    assert (s.causes, s.places) == ([], [])


@pytest.mark.parametrize("body, read", [
    ("    struct dev t;\n    t.errors = 0;\n    return t.errors;\n", False),
    ("    struct dev t = {0};\n    return t.errors;\n", False),
    ("    struct dev t;\n    f(&t);\n    return t.errors;\n", True),
    ("    struct dev t = *d;\n    return t.errors;\n", True)])
def test_a_functions_own_struct_is_read_only_when_another_may_have_set_it(tmp_path, body, read):
    text = "struct dev { int errors; };\nvoid f(struct dev *d)\n{\n%s}\nint g(struct dev *d)\n{\n" + body + "}\n"
    s = _ws(tmp_path, ["f"], {"d.c": text % ""}, {"d.c": text % "    d->errors = 1;\n"})
    assert ("reads" in {p.kind for p in s.places}) is read


@pytest.mark.parametrize("more, whole", [
    ("int (*tab[])(int) = { send };\nint z(void)\n{\n    return tab[0](700);\n}\n", False),
    ("#define CALL(x) se##x(700)\nint z(void)\n{\n    return CALL(nd);\n}\n", False),
    ("int z(void)\n{\n    return send(700);\n}\n", True)])
@pytest.mark.parametrize("by", ["s.c", "mid.inc"])
def test_a_file_that_includes_a_statics_file_may_use_it_too(tmp_path, more, whole, by):
    own = "int q(void)\n{\n    return send(3);\n}\n"
    base = {"s.c": _twins("static ", "", own), "t.c": f'#include "{by}"\n' + more}
    if by != "s.c":
        base["mid.inc"] = '#include "s.c"\n'
    s = _ws(tmp_path, ["send"], base, {"s.c": _twins("static ", LONG_BODY, own)})
    assert _complete(s) is (whole and by == "s.c")          # a .inc is never parsed by itself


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


@pytest.mark.parametrize("kind, said, built", [
    ("char", "-2", True), ("long", "0x7", True), ("float", "3", True), ("_Bool", "1", True), ("int *", "0", True),
    ("unsigned", "7u", True), ("int", "'a'", True), ("int", "7L", True)])
def test_a_constant_return_the_build_compiles_is_never_taken_for_left_out(tmp_path, kind, said, built):
    text = "#define FOO\n" + kind + " f(int n)\n{\n%s    return n ? 0 : 0;\n}\n"
    s = _ws(tmp_path, ["f"], {"d.c": text % ""}, {"d.c": text % f"#ifdef FOO\n    if (n)\n        return {said};\n#endif\n"})
    assert s.causes


STATUS = "struct Status { int v; Status(int x) : v(x) {} };\ntypedef Status st_t;\n"


@pytest.mark.parametrize("kind, old, said", [("Status", "Status(n)", "3"), ("st_t", "st_t(n)", "3")])
@pytest.mark.parametrize("other, causes", [
    ("", [("body", 7), ("writes", 9)]), ("#else\n    n = 5;\n", [("body", 7), ("writes", 11)])])
def test_a_constant_made_into_a_class_does_not_say_its_branch_is_not_built(tmp_path, kind, old, said, other, causes):
    text = ("#define ON\nstruct dev { int errors; };\n" + STATUS.replace("\n", " ", 1) +
            f"{kind} f(struct dev *d, int n) {{\n%s    return {old};\n}}\n")
    s = _ws(tmp_path, ["f"], {"d.cpp": text % ""},
            {"d.cpp": text % f"#ifdef ON\n    if (n > 64)\n        return {said};\n{other}#endif\n    d->errors = 1;\n"})
    assert [(c.kind, c.at.line, c.conditional) for c in s.causes] == [(k, line, True) for k, line in causes]


@pytest.mark.parametrize("path, kind, built", [
    ("d.cpp", "int", False), ("d.cpp", "const char *", False), ("d.cpp", "unsigned long", False), ("d.cpp", "int32_t", False),
    ("d.cpp", "std::size_t", False), ("d.cpp", "err_t", None), ("d.c", "err_t", False)])
def test_a_constant_not_reported_says_so_only_where_no_class_can_take_it(tmp_path, path, kind, built):
    text = "typedef int err_t;\ntypedef int int32_t;\n" + kind + " f(int n)\n{\n%s    return n ? 0 : f(0);\n}\n"
    if kind.startswith("std"):
        text = "namespace std { typedef unsigned long size_t; }\n" + text
    s = _ws(tmp_path, ["f"], {path: text % ""}, {path: text % "#ifdef FOO\n    if (n)\n        return 0;\n#endif\n"})
    assert [(c.kind, c.conditional) for c in s.causes] == ([] if built is False else [("body", True)])
