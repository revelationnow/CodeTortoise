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
        ("writes", "st->tx++", "", "Stats::tx")]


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


def test_hop_two_takes_what_its_first_hop_rules_out_and_there_is_no_third(tmp_path):
    base = {**SEND, "b.c": USER + "int b(void)\n{\n    return send(1);\n}\nint c(void)\n{\n    return b();\n}\n"
                                  "int d(void)\n{\n    return c();\n}\n"}
    s = _ws(tmp_path, ["send"], base, LONG)
    assert set(s.p) == {"b", "c"} and s.p["c"].via == s.p["b"].id
    assert s.p["c"].unreachable == s.p["b"].unreachable == [s.c["return -2"].id]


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
    assert _complete(_ws(tmp_path / "1", ["send"], {"s.c": text % ("0", "")}, {"s.c": text % ("n", "")}), files=[])
    taken = "int (*op)(int) = send;\n"
    assert not _complete(_ws(tmp_path / "2", ["send"], {"s.c": text % ("0", taken)}, {"s.c": text % ("n", taken)}), files=[])
