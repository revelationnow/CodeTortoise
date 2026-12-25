"""Where a change comes from (spec 2026-12-24-guided-read §5.3)."""
import pytest
from guided_workspace import CALLER, LONG, LONG_BODY, SEND, USER, _complete, _find, _twins, _ws

from codetortoise.guided import places as pl


def test_a_changed_signature_and_a_body_are_causes_and_a_changed_literal_is_a_body(demo):
    causes, _ = _find(demo.x, demo.src, ["hal_write", "svc::Engine::step"])
    assert {(c.kind, c.at.text) for c in causes} == {
        ("signature", "int hal_write(struct Regs *r, unsigned reg, int value)"), ("body", "r.n += 3;")}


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


def test_when_the_change_edits_both_only_a_changed_line_is_given(tmp_path):
    base = {"a/u.c": _twins("static ", ""), "b/u.c": _twins("static ", "")}
    s = _ws(tmp_path, ["send"], base, {p: _twins("static ", LONG_BODY) for p in base})
    assert [(c.kind, c.at.line, c.at.text) for c in s.causes] == [("body", 3, "if (n > 64)")] and s.places == []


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
