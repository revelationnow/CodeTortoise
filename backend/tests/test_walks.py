"""Walk-throughs (spec 2026-11-02 §4, §18.2–§18.4): the demo's four, step by step."""
import pytest

from codetortoise.design import WalkStep
from codetortoise.gates import build_gates
from codetortoise.walks import build_walks, fold


def _walks(demo, **kw):
    _, branches = build_gates(demo.x, demo.ss, demo.r, demo.src, demo.lines)
    return build_walks(demo.x, demo.ss, demo.det, demo.r, demo.per, demo.src, branches, demo.lines, **kw)


def _rows(x, w):
    return [(s.kind, x.label(s.src), x.label(s.dst), s.label, s.status, s.ref, s.story, s.flow, s.flow_n) for s in w.steps]


def test_the_demo_has_four_walk_throughs_listed_by_condition_then_causes(demo):
    assert [(w.id, w.title, w.thread, w.connection, w.condition, w.case, w.stories) for w in _walks(demo)] == [
        ("W1", "From `main` through `hal_write`", "T1", None, None, None, ["S2"]),
        ("W2", "When `len > 64`", "T1", None, "G1", True, ["S1"]),
        ("W3", "When `len > 64` is false", "T1", None, "G1", False, ["S1", "S2"]),
        ("W4", "From `main` through `logger_init`", "T2", None, None, None, ["S5", "S3"])]


def test_w2_takes_the_new_branch_from_a_caller_that_can_meet_it_and_reaches_the_reader(demo):
    """`logger_flush` sends one byte, so `len > 64` is never true from it; its check stays on the story."""
    x, w = demo.x, _walks(demo)[1]
    assert _rows(x, w) == [
        ("call", "main", "logger_write", 'logger_write(&g_log, "hello", 5)', "same", "path", "S1", "FL3", 2),
        ("call", "logger_write", "uart_send", "uart_send(lg->uart, msg, len)", "same", "path", "S1", "FL3", 2),
        ("self", "uart_send", "uart_send", "len > 64", "new", "change", "S1", None, None),
        ("write", "uart_send", "Uart::errors", "*err += 1", "new", "change", "S1", None, None),
        ("return", "uart_send", "logger_write", "-2", "new", "change", "S1", None, None),
        ("return", "logger_write", "main", "", "same", "code", None, None, None),
        ("call", "main", "uart_errors", "uart_errors(&g_uart)", "same", "code", None, None, None),
        ("read", "Uart::errors", "uart_errors", "u->errors", "same", "flow", "S1", "FL3", 2),
        ("return", "uart_errors", "main", "u->errors", "same", "code", None, None, None)]
    cause = {k.key: k.cause for k in demo.r.checks}
    assert (w.steps[4].keys, w.steps[4].cause) == ([], None)
    assert (w.steps[7].keys, w.steps[7].cause) == (["reader|driver/uart.c|uart_errors|uart_send"],
                                                   cause["reader|driver/uart.c|uart_errors|uart_send"])
    assert [x.label(n) for n in w.parts] == ["main", "logger_write", "uart_send", "uart_errors"]
    assert (w.steps[2].path, w.steps[2].line, w.steps[2].cl) == ("driver/uart.c", 16, 101)


def test_with_no_condition_the_path_is_the_story_s_first_flow_and_crosses_into_the_logger_s_thread(demo):
    """The walk through `logger_flush` still says what it did: flow 1's check on its return, which lands in Thread B."""
    from codetortoise.walks import _Walker
    x = demo.x
    w = _Walker(x, demo.ss, demo.det, demo.r, demo.per, demo.src, [], demo.lines, 2)
    F = next(n for n in x.changed if x.label(n) == "uart_send")
    walk = w.walk("S1", F, None, None).walk
    assert [x.label(n) for n in walk.parts[:3]] == ["main", "logger_flush", "uart_send"]
    back = next(s for s in walk.steps if s.kind == "return" and s.src == F)
    assert back.keys == ["result|service/logger.c|logger_flush|uart_send"]
    assert (walk.thread, walk.connection) == ("T1", ("T1", "T2"))


def test_w3_is_the_false_side_through_the_loop_into_hal_write(demo):
    x, w = demo.x, _walks(demo)[2]
    assert [r[:7] for r in _rows(x, w)] == [
        ("call", "main", "logger_flush", "logger_flush(&g_log)", "same", "path", "S1"),
        ("call", "logger_flush", "uart_send", 'uart_send(lg->uart, "\\n", 1)', "same", "path", "S1"),
        ("self", "uart_send", "uart_send", "!(len > 64)", "new", "change", "S1"),
        ("call", "uart_send", "hal_write", "hal_write(u->regs, REG_STATUS, buf[i])", "same", "code", None),
        ("self", "hal_write", "hal_write", "int hal_write(struct Regs *r, unsigned reg, int value)", "changed", "change",
         "S2"),
        ("return", "hal_write", "uart_send", "0", "same", "code", None),
        ("write", "uart_send", "Stats::tx", "st->tx++", "new", "change", "S1"),
        ("return", "uart_send", "logger_flush", "0", "same", "code", None),
        ("return", "logger_flush", "main", "", "same", "code", None)]
    assert [s.loop for s in w.steps] == [None, None, None] + ["for (i = 0; i < len; i++)"] * 4 + [None, None]


def test_w1_follows_the_signature_change_to_the_caller_that_was_not_updated(demo):
    x, w = demo.x, _walks(demo)[0]
    assert _rows(x, w) == [
        ("call", "main", "uart_init", "uart_init(&g_uart, &g_regs, 115200)", "same", "path", "S2", "FL2", 1),
        ("call", "uart_init", "hal_write", "hal_write(regs, REG_CTRL, baud)", "same", "flow", "S2", "FL2", 1),
        ("self", "hal_write", "hal_write", "int hal_write(struct Regs *r, unsigned reg, int value)", "changed", "change",
         "S2", None, None),
        ("return", "hal_write", "uart_init", "0", "same", "code", None, None, None),
        ("return", "uart_init", "main", "hal_write(regs, REG_CTRL, baud)", "same", "code", None, None, None)]
    assert w.steps[1].keys == ["caller|driver/uart.c|uart_init|hal_write"]


def test_w4_writes_the_level_and_the_new_reader_in_another_story_reads_it(demo):
    x, w = demo.x, _walks(demo)[3]
    assert _rows(x, w) == [
        ("call", "main", "logger_init", "logger_init(&g_log, &g_uart)", "same", "path", "S5", None, None),
        ("write", "logger_init", "Logger::level", "lg->level = 2", "new", "change", "S5", None, None),
        ("return", "logger_init", "main", "0", "same", "code", None, None, None),
        ("read", "Logger::level", "logger_level", "lg->level", "new", "change", "S3", None, None)]
    assert [x.label(n) for n in w.parts] == ["main", "logger_init", "logger_level"]


def test_every_steps_story_flow_and_keys_exist_and_max_walks_holds(demo):
    keys = {k.key: k for k in demo.r.checks}
    stories = {s.id for s in demo.ss.stories}
    flows = {f.id for s in demo.ss.stories for f in demo.det[s.id].board.flows if f.id in s.flows}
    for w in _walks(demo):
        for s in w.steps:
            assert s.story is None or s.story in stories
            assert s.flow is None or s.flow in flows
            assert all(k in keys for k in s.keys)
            assert s.cause is None or s.cause in {keys[k].cause for k in s.keys}
    assert [w.id for w in _walks(demo, max_walks=2)] == ["W1", "W2"]


def test_unchanged_calls_more_than_walk_depth_from_the_change_fold_into_one_step():
    def call(a, b, ref="path"):
        return WalkStep(kind="call", src=a, dst=b, label=f"{b}()", status="same", ref=ref)
    steps = [call("N1", "N2"), call("N2", "N3"), call("N3", "N4"), call("N4", "N5"), call("N5", "N6"),
             WalkStep(kind="self", src="N6", dst="N6", label="x > 1", status="new", ref="change")]
    assert [(s.kind, s.src, s.dst, s.label, s.folded) for s in fold(steps, {"N6"}, 2)] == [
        ("fold", "N1", "N4", "… 3 calls", 3), ("call", "N4", "N5", "N5()", 0), ("call", "N5", "N6", "N6()", 0),
        ("self", "N6", "N6", "x > 1", 0)]
    assert len(fold(steps, {"N6"}, 4)) == 6                      # one far call alone never folds
    flowed = [call("N1", "N2", "flow")] + steps[1:]
    assert [s.kind for s in fold(flowed, {"N6"}, 2)] == ["call", "call", "call", "call", "call", "self"]


def _sides(fns, calls, lines, of, shape=None):
    """Each side's walk-through of function `of` in a small world, before any ranking: (kind, from, to, line) a step.
    `lines` puts each call, in `calls` order, on its line of the after text; `shape` reshapes the world first."""
    from test_stories import _world

    from codetortoise.board import analyse
    from codetortoise.gates import Sources
    from codetortoise.reading import build_reading
    from codetortoise.stories import build_stories
    from codetortoise.walks import _Walker
    c = _world(fns, calls=calls)
    for i, ln in enumerate(lines):
        c.after[0].calls[i].line = ln
    c = shape(c) if shape is not None else c
    an = analyse(c)
    ss, det = build_stories(c, analysis=an)
    r, per = build_reading(ss, c, details=det, analysis=an)
    x, src = an.x, Sources(an.x)
    _, branches = build_gates(x, ss, r, src)
    w = _Walker(x, ss, det, r, per, src, branches, None, 2)
    F = next(n for n in x.changed if x.label(n) == of)
    sid = next(s.id for s in ss.stories if F in s.nodes)
    gate = w.gate_of.get(F)
    return {case: [(s.kind, x.label(s.src), x.label(s.dst), s.line) for s in w.walk(sid, F, gate, case).walk.steps]
            for case in ((True, False) if gate is not None else (None,))}


def _changed(name, rel="drv/c.c"):
    return (name, rel, ["y = 1;"], ["y = 2;"])


MAIN = ("main", "app/m.c", ["send();"], ["send();"])


def test_a_void_function_s_early_guard_return_does_not_end_its_walk_through():
    flush = ("flush", "drv/f.c", ["if (!u)", "\treturn;", "a();"], ["if (!u)", "\treturn;", "a();", "b();", "c();"])
    sides = _sides([flush, ("a", "drv/f.c", ["x = 1;"], ["x = 1;"]), _changed("b"), _changed("c"),
                    ("main", "app/m.c", ["flush();"], ["flush();"])],
                   [("flush", "a"), ("flush", "b"), ("flush", "c"), ("main", "flush")], [5, 6, 7, 3], "flush")
    assert sides == {None: [("call", "main", "flush", 3), ("call", "flush", "b", 6), ("return", "b", "flush", None),
                            ("call", "flush", "c", 7), ("return", "c", "flush", None), ("return", "flush", "main", None)]}


def test_a_new_condition_after_an_early_guard_return_still_splits_the_walk_through():
    send = ("send", "drv/s.c", ["if (!u)", "\treturn;", "go();"],
            ["if (!u)", "\treturn;", "if (len > 64) {", "\tdrop();", "\treturn;", "}", "go();"])
    sides = _sides([send, _changed("go"), _changed("drop"), MAIN], [("send", "go"), ("send", "drop"), ("main", "send")],
                   [9, 6, 3], "send")
    assert sides[True] == [("call", "main", "send", 3), ("self", "send", "send", 5), ("call", "send", "drop", 6),
                           ("return", "drop", "send", None), ("return", "send", "main", 7)]
    assert sides[False] == [("call", "main", "send", 3), ("self", "send", "send", 5), ("call", "send", "go", 9),
                            ("return", "go", "send", None), ("return", "send", "main", None)]


def test_a_walk_through_in_a_tree_sitter_file_takes_the_calls_it_knows_by_name():
    """Final review, carried: tree-sitter names a call's callee only by name; found as the impact model finds it, a
    walk-through of a file tree-sitter parsed takes the steps a clang parse gives."""
    from test_stories import _by_name
    send = ("send", "drv/s.c", ["if (!u)", "\treturn;", "go();"],
            ["if (!u)", "\treturn;", "if (len > 64) {", "\tdrop();", "\treturn;", "}", "go();"])
    world = ([send, _changed("go"), _changed("drop"), MAIN], [("send", "go"), ("send", "drop"), ("main", "send")],
             [9, 6, 3], "send")
    clang = _sides(*world)
    assert ("call", "send", "drop", 6) in clang[True]
    assert _sides(*world, shape=lambda c: _by_name(c, {"send", "go", "drop", "main"})) == clang


def test_a_new_block_with_no_return_runs_on_to_the_function_s_end_on_both_sides():
    send = ("send", "drv/s.c", ["if (!u)", "\treturn;", "go();"],
            ["if (!u)", "\treturn;", "if (len > 64) {", "\tdrop();", "}", "go();"])
    sides = _sides([send, _changed("go"), _changed("drop"), MAIN], [("send", "go"), ("send", "drop"), ("main", "send")],
                   [8, 6, 3], "send")
    assert sides[True] == [("call", "main", "send", 3), ("self", "send", "send", 5), ("call", "send", "drop", 6),
                           ("return", "drop", "send", None), ("call", "send", "go", 8), ("return", "go", "send", None),
                           ("return", "send", "main", None)]
    assert sides[False] == [("call", "main", "send", 3), ("self", "send", "send", 5), ("call", "send", "go", 8),
                            ("return", "go", "send", None), ("return", "send", "main", None)]


def test_fixed_titles_that_repeat_name_their_function():
    from codetortoise.design import Walk
    from codetortoise.walks import _Cand, _keep

    def cand(title, gate, fn, path, story):
        w = Walk(id="", title=title, condition=gate, case=True if gate else None, parts=[], stories=[story], steps=[])
        return _Cand(w, {"c1"}, {story}, gate or f"{story}:{fn}", 0, fn, path)
    walks = _keep([cand("When `ret < 0`", "G1", "f", "drv/a.c", "S1"), cand("When `ret < 0`", "G2", "g", "drv/b.c", "S2"),
                   cand("When `ret < 0`", "G3", "g", "drv/c.c", "S3"), cand("In `h`", None, "h", "drv/d.c", "S4"),
                   cand("In `h`", None, "h", "drv/e.c", "S5"), cand("When `n == 0`", "G4", "k", "drv/k.c", "S6")], 10)
    assert [w.title for w in walks] == [
        "When `ret < 0` in `f`", "When `ret < 0` in `g` (drv/b.c)", "When `ret < 0` in `g` (drv/c.c)", "When `n == 0`",
        "In `h` (drv/d.c)", "In `h` (drv/e.c)"]


def test_the_true_side_of_an_else_if_runs_no_other_arm_of_its_chain():
    pick = ("pick", "drv/p.c", ["if (ready(m)) {", "\ta();", "} else {", "\tc();", "}"],
            ["if (ready(m)) {", "\ta();", "} else if (m == 2) {", "\tb();", "} else {", "\tc();", "}"])
    calls = [("pick", "ready"), ("pick", "a"), ("pick", "b"), ("pick", "c"), ("main", "pick")]
    sides = _sides([pick, _changed("ready"), _changed("a"), _changed("b"), _changed("c"),
                    ("main", "app/m.c", ["pick();"], ["pick();"])], calls, [3, 4, 6, 8, 3], "pick")
    assert [s for s in sides[True] if s[0] == "call"] == [            # the first arm's test runs, its body doesn't
        ("call", "main", "pick", 3), ("call", "pick", "ready", 3), ("call", "pick", "b", 6)]


def test_a_condition_inside_an_else_block_runs_no_arm_of_the_if_around_it():
    """Final review, carried: an if inside a plain else { } block: neither side of it runs the arm before the else,
    though the outer test runs on both."""
    pick = ("pick", "drv/p.c", ["if (ready(m)) {", "\ta();", "} else {", "\tc();", "}"],
            ["if (ready(m)) {", "\ta();", "} else {", "\tif (m == 2) {", "\t\tb();", "\t}", "\tc();", "}"])
    calls = [("pick", "ready"), ("pick", "a"), ("pick", "b"), ("pick", "c"), ("main", "pick")]
    sides = _sides([pick, _changed("ready"), _changed("a"), _changed("b"), _changed("c"),
                    ("main", "app/m.c", ["pick();"], ["pick();"])], calls, [3, 4, 7, 9, 3], "pick")
    assert [s for s in sides[True] if s[0] == "call"] == [
        ("call", "main", "pick", 3), ("call", "pick", "ready", 3), ("call", "pick", "b", 7), ("call", "pick", "c", 9)]
    assert [s for s in sides[False] if s[0] == "call"] == [
        ("call", "main", "pick", 3), ("call", "pick", "ready", 3), ("call", "pick", "c", 9)]


def test_the_false_side_of_an_else_if_runs_no_earlier_arm():
    """Final review, carried: an else-if's false side runs the tests before it, not their arms."""
    pick = ("pick", "drv/p.c", ["if (ready(m)) {", "\ta();", "} else {", "\tc();", "}"],
            ["if (ready(m)) {", "\ta();", "} else if (m == 2) {", "\tb();", "} else {", "\tc();", "}"])
    calls = [("pick", "ready"), ("pick", "a"), ("pick", "b"), ("pick", "c"), ("main", "pick")]
    sides = _sides([pick, _changed("ready"), _changed("a"), _changed("b"), _changed("c"),
                    ("main", "app/m.c", ["pick();"], ["pick();"])], calls, [3, 4, 6, 8, 3], "pick")
    assert [s for s in sides[False] if s[0] == "call"] == [
        ("call", "main", "pick", 3), ("call", "pick", "ready", 3), ("call", "pick", "c", 8)]


def test_nested_conditions_run_only_the_arms_on_their_path():
    """A condition in a loop in an else-if's arm: each side runs the tests on its path and the loop's own calls, and no
    other arm of either if around it."""
    def scan(inner):
        return ["if (idle(m)) {", "\ta();", "} else if (busy(m)) {", "\tfor (i = 0; i < n; i++) {", "\t\tstep();",
                *inner, "\t}", "} else {", "\tc();", "}", "d();"]
    calls = [("scan", "idle"), ("scan", "a"), ("scan", "busy"), ("scan", "step"), ("scan", "b"), ("scan", "c"),
             ("scan", "d"), ("main", "scan")]
    sides = _sides([("scan", "drv/s.c", scan([]), scan(["\t\tif (i == 2) {", "\t\t\tb();", "\t\t}"])),
                    *(_changed(n) for n in ("idle", "a", "busy", "step", "b", "c", "d")),
                    ("main", "app/m.c", ["scan();"], ["scan();"])], calls, [3, 4, 5, 7, 9, 13, 15, 3], "scan")
    path = [("call", "main", "scan", 3), ("call", "scan", "idle", 3), ("call", "scan", "busy", 5),
            ("call", "scan", "step", 7)]
    assert [s for s in sides[True] if s[0] == "call"] == [*path, ("call", "scan", "b", 9), ("call", "scan", "d", 15)]
    assert [s for s in sides[False] if s[0] == "call"] == [*path, ("call", "scan", "d", 15)]


def _on(before, after, names, lines):
    """`on`'s sides when its change adds `if (n > 3) { b(); }`: `names` are the functions it calls, each changed, on
    `lines` of its after text; main calls it on line 3."""
    return _sides([("on", "drv/s.c", before, after), *(_changed(n) for n in names),
                   ("main", "app/m.c", ["on();"], ["on();"])],
                  [*(("on", n) for n in names), ("main", "on")], [*lines, 3], "on")


def _calls(side):
    return [s for s in side if s[0] == "call"]


def test_a_condition_inside_a_case_runs_no_other_case_of_its_switch():
    """Round 2 final review M5: the switch jumps over the cases before the condition's case, and its break skips those
    after; neither side runs them. A block round the case's statements reads the same."""
    head, tail = ["switch (m) {", "case 1:", "\ta();", "\tbreak;"], ["case 3:", "\td();", "\tbreak;", "}"]
    plain = _on(head + ["case 2:", "\tc();", "\tbreak;"] + tail,
                head + ["case 2:", "\tif (n > 3) {", "\t\tb();", "\t}", "\tc();", "\tbreak;"] + tail,
                ("a", "b", "c", "d"), [5, 9, 11, 14])
    braced = _on(head + ["case 2: {", "\tc();", "\tbreak;", "}"] + tail,
                 head + ["case 2: {", "\tif (n > 3) {", "\t\tb();", "\t}", "\tc();", "\tbreak;", "}"] + tail,
                 ("a", "b", "c", "d"), [5, 9, 11, 15])
    for sides in (plain, braced):
        assert _calls(sides[True]) == [("call", "main", "on", 3), ("call", "on", "b", 9), ("call", "on", "c", 11)]
        assert _calls(sides[False]) == [("call", "main", "on", 3), ("call", "on", "c", 11)]


def test_a_case_that_falls_into_the_condition_s_case_or_out_of_it_still_runs():
    """Round 2 final review M5, its guard: a case with no break before the condition's case falls into it, and the
    condition's case with no break falls into the next; both run on both sides."""
    sides = _on(["switch (m) {", "case 1:", "\ta();", "case 2:", "\tc();", "case 3:", "\td();", "\tbreak;", "}"],
                ["switch (m) {", "case 1:", "\ta();", "case 2:", "\tif (n > 3) {", "\t\tb();", "\t}", "\tc();",
                 "case 3:", "\td();", "\tbreak;", "}"],
                ("a", "b", "c", "d"), [5, 8, 10, 12])
    assert _calls(sides[True]) == [("call", "main", "on", 3), ("call", "on", "a", 5), ("call", "on", "b", 8),
                                   ("call", "on", "c", 10), ("call", "on", "d", 12)]
    assert _calls(sides[False]) == [("call", "main", "on", 3), ("call", "on", "a", 5), ("call", "on", "c", 10),
                                    ("call", "on", "d", 12)]


def test_a_condition_in_a_nested_switch_s_case_runs_only_its_own_case_s_path():
    """Round 3 Review Focus 2: the inner case returns, so nothing after it runs: not the inner switch's other case, not
    the outer case's rest, not the outer switch's other cases (a default among them)."""
    after = ["switch (m) {",          # 3
             "default:",              # 4
             "\ta();",                # 5
             "\tbreak;",              # 6
             "case 2:",               # 7
             "\tswitch (k) {",        # 8
             "\tcase 7:",             # 9
             "\t\tif (n > 3) {",      # 10
             "\t\t\tb();",            # 11
             "\t\t}",                 # 12
             "\t\treturn 1;",         # 13
             "\tcase 8:",             # 14
             "\t\tc();",              # 15
             "\t}",                   # 16
             "\te();",                # 17
             "\tbreak;",              # 18
             "case 3:",               # 19
             "\td();",                # 20
             "\tbreak;",              # 21
             "}"]                     # 22
    before = [r for r in after if r not in ("\t\tif (n > 3) {", "\t\t\tb();", "\t\t}")]
    sides = _on(before, after, ("a", "b", "c", "d", "e"), [5, 11, 15, 20, 17])
    assert _calls(sides[True]) == [("call", "main", "on", 3), ("call", "on", "b", 11)]
    assert _calls(sides[False]) == [("call", "main", "on", 3)]


def test_a_case_that_leaves_by_a_jump_skips_what_the_jump_skips():
    """Round 3 Review Focus 3: in a loop, a case before the condition's that leaves by continue is shut, and the
    condition's case leaves by goto: the lines up to its label run on neither side; the label's lines run."""
    after = ["for (i = 0; i < n; i++) {",   # 3
             "\tswitch (m) {",               # 4
             "\tcase 1:",                    # 5
             "\t\ta();",                     # 6
             "\t\tcontinue;",                # 7
             "\tcase 2:",                    # 8
             "\t\tif (n > 3) {",             # 9
             "\t\t\tb();",                   # 10
             "\t\t}",                        # 11
             "\t\tgoto out;",                # 12
             "\t}",                          # 13
             "\tc();",                       # 14
             "}",                            # 15
             "d();",                         # 16
             "out:",                         # 17
             "e();"]                         # 18
    before = [r for r in after if r not in ("\t\tif (n > 3) {", "\t\t\tb();", "\t\t}")]
    sides = _on(before, after, ("a", "b", "c", "d", "e"), [6, 10, 14, 16, 18])
    assert _calls(sides[True]) == [("call", "main", "on", 3), ("call", "on", "b", 10), ("call", "on", "e", 18)]
    assert _calls(sides[False]) == [("call", "main", "on", 3), ("call", "on", "e", 18)]


def test_a_condition_in_a_case_in_an_if_s_arm_shuts_the_other_cases_and_the_else():
    """Round 3 Review Focus 3: a switch in an if's then arm: its other case and the if's else run on neither side; the
    if's test and what follows the if run on both."""
    after = ["if (ready(m)) {",       # 3
             "\tswitch (m) {",        # 4
             "\tcase 1:",             # 5
             "\t\ta();",              # 6
             "\t\tbreak;",            # 7
             "\tcase 2:",             # 8
             "\t\tif (n > 3) {",      # 9
             "\t\t\tb();",            # 10
             "\t\t}",                 # 11
             "\t\tbreak;",            # 12
             "\t}",                   # 13
             "} else {",              # 14
             "\tc();",                # 15
             "}",                     # 16
             "d();"]                  # 17
    before = [r for r in after if r not in ("\t\tif (n > 3) {", "\t\t\tb();", "\t\t}")]
    sides = _on(before, after, ("ready", "a", "b", "c", "d"), [3, 6, 10, 15, 17])
    path = [("call", "main", "on", 3), ("call", "on", "ready", 3)]
    assert _calls(sides[True]) == [*path, ("call", "on", "b", 10), ("call", "on", "d", 17)]
    assert _calls(sides[False]) == [*path, ("call", "on", "d", 17)]


def test_a_case_that_jumps_back_runs_the_label_s_lines_and_what_follows_the_switch():
    """Round 3 final review M1: a case that left by a goto to a label before it shut the rest of the function on both
    sides, and the label's own lines. Jumping back, the code from the label on runs again: a shared tail in an earlier
    case, and what follows the switch, run on both sides; of the cases before, only the lines before the label stay
    shut. A label before the switch (`goto again`) leaves nothing of it shut."""
    tail = ["switch (m) {",           # 3
            "case 1:",                # 4
            "\ta();",                 # 5
            "common:",                # 6
            "\tfinish();",            # 7
            "\tbreak;",               # 8
            "case 2:",                # 9
            "\tif (n > 3) {",         # 10
            "\t\tb();",               # 11
            "\t}",                    # 12
            "\tgoto common;",         # 13
            "}",                      # 14
            "d();"]                   # 15
    sides = _on([r for r in tail if r not in ("\tif (n > 3) {", "\t\tb();", "\t}")], tail,
                ("a", "b", "finish", "d"), [5, 11, 7, 15])
    path = [("call", "main", "on", 3), ("call", "on", "finish", 7)]
    assert _calls(sides[True]) == [*path, ("call", "on", "b", 11), ("call", "on", "d", 15)]
    assert _calls(sides[False]) == [*path, ("call", "on", "d", 15)]
    again = ["again:",                # 3
             "switch (m) {",          # 4
             "case 1:",               # 5
             "\tif (n > 3) {",        # 6
             "\t\tb();",              # 7
             "\t}",                   # 8
             "\tm = 2;",              # 9
             "\tgoto again;",         # 10
             "case 2:",               # 11
             "\tc();",                # 12
             "\tbreak;",              # 13
             "}",                     # 14
             "d();"]                  # 15
    sides = _on([r for r in again if r not in ("\tif (n > 3) {", "\t\tb();", "\t}")], again,
                ("b", "c", "d"), [7, 12, 15])
    assert _calls(sides[True]) == [("call", "main", "on", 3), ("call", "on", "b", 7), ("call", "on", "c", 12),
                                   ("call", "on", "d", 15)]
    assert _calls(sides[False]) == [("call", "main", "on", 3), ("call", "on", "c", 12), ("call", "on", "d", 15)]


def test_a_later_else_if_on_the_closing_brace_s_line_runs_on_neither_side():
    """Final review M4: in K&R layout the then arm's closing brace shares its line with `} else if (busy(m)) {`; a
    condition in the then arm runs neither that test nor its arm."""
    pick = ("pick", "drv/p.c", ["if (idle(m)) {", "\ta();", "} else if (busy(m)) {", "\tc();", "}"],
            ["if (idle(m)) {", "\ta();", "\tif (m == 2) {", "\t\tb();", "\t}", "} else if (busy(m)) {", "\tc();",
             "}"])
    calls = [("pick", "idle"), ("pick", "a"), ("pick", "b"), ("pick", "busy"), ("pick", "c"), ("main", "pick")]
    sides = _sides([pick, _changed("idle"), _changed("a"), _changed("b"), _changed("busy"), _changed("c"),
                    ("main", "app/m.c", ["pick();"], ["pick();"])], calls, [3, 4, 6, 8, 9, 3], "pick")
    path = [("call", "main", "pick", 3), ("call", "pick", "idle", 3), ("call", "pick", "a", 4)]
    assert [s for s in sides[True] if s[0] == "call"] == [*path, ("call", "pick", "b", 6)]
    assert [s for s in sides[False] if s[0] == "call"] == path

def test_the_true_side_of_a_case_runs_the_arms_after_it_only_when_it_falls_through():
    def on(after):
        return ("on", "drv/s.c", ["switch (m) {", "case 1:", "\ta();", "\tbreak;", "case 3:", "\tc();", "\tbreak;", "}"],
                ["switch (m) {", "case 1:", "\ta();", "\tbreak;", *after, "case 3:", "\tc();", "\tbreak;", "}"])
    rest = [_changed("a"), _changed("b"), _changed("c"), ("main", "app/m.c", ["on();"], ["on();"])]
    calls = [("on", "a"), ("on", "b"), ("on", "c"), ("main", "on")]
    breaks = _sides([on(["case 2:", "\tb();", "\tbreak;"]), *rest], calls, [5, 8, 11, 3], "on")
    assert [s for s in breaks[True] if s[0] == "call"] == [("call", "main", "on", 3), ("call", "on", "b", 8)]
    falls = _sides([on(["case 2:", "\tb();"]), *rest], calls, [5, 8, 10, 3], "on")
    assert [s for s in falls[True] if s[0] == "call"] == [
        ("call", "main", "on", 3), ("call", "on", "b", 8), ("call", "on", "c", 10)]


def test_the_true_side_of_a_case_under_an_ifdef_runs_no_other_arm_of_its_switch():
    """Final review minor 4: a case the preprocessor wraps sits in the #ifdef, not in the switch's body; its switch is
    still the one around it."""
    on = ("on", "drv/s.c", ["switch (m) {", "case 1:", "\ta();", "\tbreak;", "case 3:", "\tc();", "\tbreak;", "}"],
          ["switch (m) {", "case 1:", "\ta();", "\tbreak;", "#ifdef FAST", "case 2:", "\tb();", "\tbreak;", "#endif",
           "case 3:", "\tc();", "\tbreak;", "}"])
    rest = [_changed("a"), _changed("b"), _changed("c"), ("main", "app/m.c", ["on();"], ["on();"])]
    sides = _sides([on, *rest], [("on", "a"), ("on", "b"), ("on", "c"), ("main", "on")], [5, 9, 12, 3], "on")
    assert [s for s in sides[True] if s[0] == "call"] == [("call", "main", "on", 3), ("call", "on", "b", 9)]


def test_a_block_that_jumps_away_skips_the_lines_up_to_where_it_lands():
    goto = ("send", "drv/s.c", ["go();", "done();"], ["if (len > 64)", "\tgoto out;", "go();", "out:", "done();"])
    sides = _sides([goto, _changed("go"), _changed("done"), MAIN], [("send", "go"), ("send", "done"), ("main", "send")],
                   [5, 7, 3], "send")
    assert sides[True] == [("call", "main", "send", 3), ("self", "send", "send", 3), ("call", "send", "done", 7),
                           ("return", "done", "send", None), ("return", "send", "main", None)]
    assert sides[False] == [("call", "main", "send", 3), ("self", "send", "send", 3), ("call", "send", "go", 5),
                            ("return", "go", "send", None), ("call", "send", "done", 7), ("return", "done", "send", None),
                            ("return", "send", "main", None)]
    loop = ("send", "drv/s.c", ["for (i = 0; i < n; i++) {", "\tgo();", "}", "done();"],
            ["for (i = 0; i < n; i++) {", "\tif (len > 64)", "\t\tcontinue;", "\tgo();", "}", "done();"])
    sides = _sides([loop, _changed("go"), _changed("done"), MAIN], [("send", "go"), ("send", "done"), ("main", "send")],
                   [6, 8, 3], "send")
    assert sides[True] == [("call", "main", "send", 3), ("self", "send", "send", 4), ("call", "send", "done", 8),
                           ("return", "done", "send", None), ("return", "send", "main", None)]


def test_a_walk_through_over_its_cap_folds_its_middle_and_keeps_its_condition_its_flows_and_its_way_back():
    from codetortoise.walks import shrink

    def st(kind, a, b, ref="code", status="same"):
        return WalkStep(kind=kind, src=a, dst=b, label="", status=status, ref=ref)
    middle = [s for k in range(4, 34) for s in (st("call", "N3", f"N{k}", "change", "new"), st("return", f"N{k}", "N3"))]
    steps = [st("call", "N1", "N2", "path"), st("call", "N2", "N3", "path"), st("self", "N3", "N3", "change", "new"),
             *middle, st("return", "N3", "N2", "flow", "new"), st("call", "N2", "N9"), st("read", "N8", "N9", "flow"),
             st("return", "N9", "N2"), st("return", "N2", "N1")]
    out = shrink(steps, 40, "N3")
    assert len(steps) == 68 and len(out) == 40
    assert out[:34] == steps[:34] and out[35:] == steps[63:]
    assert (out[34].kind, out[34].src, out[34].dst, out[34].label, out[34].folded, out[34].status) == (
        "fold", "N19", "N3", "… 29 steps", 29, "changed")
    assert shrink(steps, 80, "N3") == steps
    reads = [st("read", "N8", f"N{k}", "flow") for k in range(10, 60)]          # nothing to fold: the end is counted
    out = shrink(reads, 40, "N3")
    assert len(out) == 40 and out[:39] == reads[:39]
    assert (out[39].kind, out[39].src, out[39].dst, out[39].label, out[39].folded) == ("fold", "N8", "N59", "… 11 more steps", 11)


def test_a_function_with_many_changed_calls_shrinks_to_the_cap_and_still_returns_to_its_caller():
    from codetortoise.walks import MAX_STEPS
    big = ("big", "drv/b.c", ["x = 0;"], ["x = 0;", *(f"c{k}();" for k in range(1, 26))])
    sides = _sides([big, *(_changed(f"c{k}") for k in range(1, 26)), ("main", "app/m.c", ["big();"], ["big();"])],
                   [*(("big", f"c{k}") for k in range(1, 26)), ("main", "big")], [*range(4, 29), 3], "big")
    steps = sides[None]
    assert len(steps) == MAX_STEPS == 40
    assert steps[:3] == [("call", "main", "big", 3), ("call", "big", "c1", 4), ("return", "c1", "big", None)]
    assert [s[0] for s in steps].count("fold") == 1 and steps[38][0] == "fold"
    assert steps[-1] == ("return", "big", "main", None)


def _callers(after, calls, params="int len", rel="drv/s.c"):
    """The function each side's walk-through of `send` is called from, None for `send` alone, when its change makes its
    body `after` in file `rel`. `calls`: each caller of `send`, in the order main calls them, and its call as written."""
    before = [r for r in after if not r.startswith("if (") and r not in ("\tdrop();", "}")]
    main = [f"{name}();" for name, _ in calls]

    def shape(c):
        for f in c.cs.files:
            f.before, f.after = (t.replace("send(void)", f"send({params})") for t in (f.before, f.after))
        return c
    sides = _sides([("send", rel, before, after), _changed("drop"), *((n, "svc/l.c", [t], [t]) for n, t in calls),
                    ("main", "app/m.c", main, main)],
                   [("send", "drop"), *((n, "send") for n, _ in calls), *(("main", n) for n, _ in calls)],
                   [3 + after.index("\tdrop();"), *(3 + 4 * i for i in range(len(calls))), *range(3, 3 + len(calls))],
                   "send", shape)
    return {case: next((a for k, a, b, _ in steps if k == "call" and b == "send"), None) for case, steps in sides.items()}


BRANCH = ["if (len > 64) {", "\tdrop();", "}"]


def test_a_walk_through_skips_a_caller_whose_literal_argument_rules_its_branch_out():
    assert _callers(BRANCH, [("flush", "send(1);"), ("write", "send(n);")]) == {True: "write", False: "flush"}
    assert _callers(BRANCH, [("flush", "send(100);"), ("write", "send(n);")]) == {True: "flush", False: "write"}
    assert _callers(BRANCH, [("flush", "send(1);")]) == {True: None, False: "flush"}      # no caller left: `send` alone


def test_a_literal_past_the_labels_length_still_rules_a_caller_out():
    long = f"send({'a' * 80}, 1);"
    assert _callers(BRANCH, [("flush", long), ("write", "send(b, n);")], "char *b, int len") == {True: "write", False: "flush"}


def test_a_parameter_assigned_before_the_test_decides_nothing():
    calls = [("flush", "send(1);"), ("write", "send(n);")]
    for row in ("len += 100;", "len++;", "grow(&len);"):
        assert _callers([row, *BRANCH], calls) == {True: "flush", False: "flush"}, row
    for row in ("x = len;", "x += 100;", "y = b & len;"):            # read, not assigned
        assert _callers([row, *BRANCH], calls) == {True: "write", False: "flush"}, row


def test_a_parameter_assigned_after_the_test_counts_only_when_a_loop_brings_it_back():
    calls = [("flush", "send(1);"), ("write", "send(n);")]
    assert _callers([*BRANCH, "len += 100;"], calls) == {True: "write", False: "flush"}
    assert _callers(["for (;;) {", *BRANCH, "len += 100;", "} "], calls) == {True: "flush", False: "flush"}


def _decides(after, literal="1", params="int len", rel="drv/s.c"):
    """Whether `send(literal)` rules one side of `send`'s condition out."""
    got = _callers(after, [("flush", f"send({literal});"), ("write", "send(n);")], params, rel)
    assert got in ({True: "flush", False: "flush"}, {True: "write", False: "flush"}, {True: "flush", False: "write"})
    return got[True] != got[False]


def _if(test):
    return [f"if ({test}) {{", "\tdrop();", "}"]


@pytest.mark.parametrize("params, test, literal", [
    ("unsigned len", "len > 64", "-1"), ("size_t len", "len > 64", "-1"), ("uint32_t len", "len > 64", "-1"),
    ("int len", "len == 0xFFFFFFFF", "-1"), ("unsigned len", "len < 0", "-1"),               # the review's, probed
    ("uint8_t len", "len > 64", "256"), ("bool len", "len == 2", "2"), ("uint8_t len", "len != 256", "0"),
    ("int8_t len", "len > 64", "200"), ("char len", "len > 64", "-1"), ("char len", "len > 64", "200"),
    ("int len", "len > 64", "40000"), ("unsigned short len", "len > 64", "65536"), ("int len", "len > -40000", "1"),
    ("long long len", "len > 64", "0x80000000"),                                           # past every type's sure range
    ("u32 len", "len > 64", "1"), ("enum mode len", "len > 64", "1"), ("int *len", "len == 0", "1"),
    ("int len[]", "len == 0", "1"), ("int UNUSED len", "len > 64", "1")])
def test_a_literal_the_parameter_s_type_may_change_decides_nothing(params, test, literal):
    assert not _decides(_if(test), literal, params)


@pytest.mark.parametrize("params", ["T len", "const int &len", "int &&len", "std::vector<int> len", "bool len", "Mode len"])
def test_a_c_plus_plus_type_that_is_no_known_integer_decides_nothing(params):
    assert not _decides(_if("len > 64"), "1", params, "drv/s.cpp")


@pytest.mark.parametrize("params, literal", [
    *((t + " len", "-1") for t in ("int", "long", "long long", "short", "int16_t", "int32_t", "int64_t", "const int",
                                   "signed", "long int", "int const")),
    *((t + " len", "1") for t in ("unsigned", "unsigned int", "size_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t", "char",
                                  "int8_t", "unsigned char", "unsigned long long", "register unsigned long")),
    ("uint8_t len", "255"), ("uint16_t len", "65535"), ("long len", "0x7FFFFFFF")])
def test_a_literal_the_parameter_s_type_keeps_still_decides(params, literal):
    assert _decides(_if("len > 64"), literal, params)


def test_a_std_type_reads_as_its_plain_name():
    assert _decides(_if("len > 64"), "1", "std::size_t len", "drv/s.cpp")


@pytest.mark.parametrize("rel", ["drv/s.c", "drv/s.cpp"])
def test_a_goto_back_to_a_label_before_the_test_counts_as_a_loop(rel):
    assert not _decides(["again:", *BRANCH, "len += 100;", "goto again;"], rel=rel)
    assert not _decides(["retry:", *_if("len > 3"), "len++;", "goto retry;"], "0", rel=rel)
    assert _decides(["again:", *BRANCH, "x += 100;", "goto again;"], rel=rel)
    assert _decides([*BRANCH, "goto out;", "out:", "len += 100;"], rel=rel)                  # forward: never back here


@pytest.mark.parametrize("rel, row", [
    *((rel, row) for rel in ("drv/s.c", "drv/s.cpp") for row in (
        "GROW(len);", "p = &len;", "(len) = 100;", "len += 100;", "--len;", "int len; READ(len);", "int len = 100;",
        "x = c ? len : 0;", "GROW len;")),
    *(("drv/s.cpp", row) for row in (
        "std::swap(len, n);", "in >> len;", "in >> x >> len;", "ar & len;", "int &r = len; r = 100;", "auto &&r = len;",
        "int &r(len);", "int &r{len};", "for (int len : xs) use(xs);", "auto f = [&len] { g(); };", "auto [len, y] = pair;"))])
def test_a_mention_of_the_parameter_that_is_no_plain_read_decides_nothing(rel, row):
    assert not _decides([row, *BRANCH], rel=rel)


@pytest.mark.parametrize("rel", ["drv/s.c", "drv/s.cpp"])
@pytest.mark.parametrize("row", ["x = len + 1;", "x = -len;", "ok = len < 9 && !len;", "x = buf[len];", "int x = len;",
                                 "x += (len);", "u->len = 3;", "x = u->len;", "// GROW(len)", 'log("len");',
                                 "y = b & len;"])
def test_a_plain_read_of_the_parameter_leaves_the_literal_deciding(rel, row):
    assert _decides([row, *BRANCH], rel=rel)
    assert _decides(["for (;;) {", *BRANCH, row, "} "], rel=rel)


def test_a_returned_parameter_is_a_plain_read():
    assert _decides(["while (busy()) {", *BRANCH, "return len;", "} "])


def test_a_condition_s_own_initializer_counts_as_before_its_test():
    assert not _decides(_if("int len = f(); len > 64"), rel="drv/s.cpp")
    assert _decides(_if("int x = f(); len > 64"), rel="drv/s.cpp")


def test_a_macro_loop_the_parser_can_t_read_counts_as_a_loop():
    assert not _decides(["list_for_each(p, head) {", *BRANCH, "len += 100;", "} "])


@pytest.mark.parametrize("rel, header", [
    *(("drv/s.cpp", h) for h in ("list_for_each(p, head) {", "Q_FOREACH(const X &x, xs) {", "BOOST_FOREACH(int x, xs) {",
                                 "foreach (int x, xs) {", "try {")),
    *((rel, h) for rel in ("drv/s.c", "drv/s.cpp") for h in ("for_each_online_cpu(cpu) {", "WITH_LOCK(m) {"))])
def test_a_block_under_a_macro_s_header_may_run_again(rel, header):
    """tree-sitter reads `NAME(a) { … }` as a function of its own, with no error and no loop."""
    end = "} catch (...) {} " if header == "try {" else "} "
    assert not _decides([header, *BRANCH, "len += 100;", end], rel=rel)
    assert _decides([header, *BRANCH, "x += 100;", end], rel=rel)


def test_a_block_under_a_bare_macro_decides_nothing_when_the_parameter_is_written_after():
    assert not _decides(["FOREVER {", *BRANCH, "len += 100;", "} "])      # C++ finds no condition in it at all


def test_a_test_in_a_lambda_runs_when_the_lambda_is_called():
    assert not _decides(["auto f = [&] {", *BRANCH, "}; ", "len = 100;", "f();"], rel="drv/s.cpp")


@pytest.mark.parametrize("rel", ["drv/s.c", "drv/s.cpp"])
def test_any_later_mention_of_an_earlier_label_may_jump_back(rel):
    assert not _decides(["again:", *BRANCH, "len += 100;", "RETRY(again);"], rel=rel)
    assert _decides(["again:", *BRANCH, "len += 100;", "RETRY(other);"], rel=rel)


@pytest.mark.parametrize("rel", ["drv/s.c", "drv/s.cpp"])
@pytest.mark.parametrize("around", [
    ["{"], [" if (x) {"], [" if (x)", "\ty();", "else {"], ["switch (x) {", "case 1:"], ["switch (x) {", "case 1: {", "} "],
    ["out:"], ["#if FAST", "#endif"], ["#ifdef FAST", "y();", "#else", "#endif"]])
def test_a_test_in_a_block_that_runs_once_in_place_is_not_taken_to_come_back(rel, around):
    ends = [r for r in around if r in ("} ", "#endif")] + ["} "] * (sum(r.count("{") for r in around) - around.count("} "))
    heads = [r for r in around if r not in ("} ", "#endif")]
    assert _decides([*heads, *BRANCH, "len += 100;", *ends], rel=rel)


def test_a_case_is_decided_by_what_its_switch_reads():
    def on(*rows):
        return [*rows, "switch (len) {", "case 1:", "\tbreak;", "case 9:", "\tdrop();", "\tbreak;", "} "]
    before = on()[:3] + ["} "]

    def shape(c):
        for f in c.cs.files:
            f.before, f.after = (t.replace("send(void)", "send(int len)") for t in (f.before, f.after))
        return c

    def sides(after):
        got = _sides([("send", "drv/s.c", before, after), _changed("drop"), ("flush", "svc/l.c", ["send(1);"], ["send(1);"]),
                      ("write", "svc/l.c", ["send(n);"], ["send(n);"]),
                      ("main", "app/m.c", ["flush();", "write();"], ["flush();", "write();"])],
                     [("send", "drop"), ("flush", "send"), ("write", "send"), ("main", "flush"), ("main", "write")],
                     [3 + after.index("\tdrop();"), 3, 7, 3, 4], "send", shape)
        return {case: next(a for k, a, b, _ in steps if k == "call" and b == "send") for case, steps in got.items()}
    assert sides(on()) == {True: "write", False: "flush"}
    assert sides(on("len++;")) == {True: "flush", False: "flush"}
