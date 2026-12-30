"""Who calls a function that the slides show (guided/callers.py): facts of the code, never said to be all there are where something
says otherwise."""
import subprocess
import threading

import pytest
from fastapi.testclient import TestClient
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_served import server  # noqa: F401  (a fixture)
from test_guided_stacks import EDIT, SEND, USE, shop, ws  # noqa: F401  (a fixture)

from codetortoise.guided import callers as module
from codetortoise.guided.blobs import BLOB, CALLERS
from codetortoise.guided.callers import Callers, callers, callers_of
from codetortoise.index.symbols import BUILDING

URL = "/api/reviews/1/callers"


def one(found: Callers, name, side="after"):
    [f] = [f for f in found.functions if f.name == name and f.side == side]
    return f


def names(frames):
    return [f"{f.name} {f.line}" for f in frames]


def of_send(s, **lines):
    return one(callers_of(s.facts, s.src, {"send.c": ({4}, {4}), **lines}), "send")


# ------------------------------------------------------------------ the calls
def test_a_function_has_the_callers_that_are_known_in_each_version(shop):  # noqa: F811
    found = callers_of(shop.facts, shop.src, {"driver/uart.c": ({15}, {17}), "app/main.c": (set(), {11})})
    assert names(one(found, "uart_send").callers) == ["logger_write 13", "logger_flush 22"]
    assert names(one(found, "uart_send", "before").callers) == ["logger_write 12", "logger_flush 21"]
    f = one(found, "uart_send")
    assert (f.path, f.first <= 17 <= f.last, f.more, f.entry, f.way, f.goes_on) == ("driver/uart.c", True, 0, "", [], True)
    main = one(found, "main")
    assert (main.entry, main.callers, main.others, main.goes_on) == ("main", [], False, False)
    assert not any(f.name == "uart_errors" for f in found.functions)         # none of its lines is shown
    more = callers_of(shop.facts, shop.src, {"driver/uart.c": ({15}, {17})}, ["driver/uart.c"])
    assert any(f.name == "uart_errors" for f in more.functions)              # a reader can open the rest of a changed file


@pytest.mark.parametrize("indexed", ["old", "new"])
def test_the_callers_in_the_old_code_are_those_that_it_had(tmp_path, indexed):
    """Not those of the new code told as old ones: calls that the change removes, adds or leaves alone, in files that it changes
    or not, whichever version the index has."""
    def fn(name, call="0"):
        return f"int {name}(int n)\n{{\n    return {call};\n}}\n"
    calls = "send(n)"
    base = {**SEND, "a.c": USE + fn("dropped", calls) + fn("added") + fn("kept", calls), "b.c": USE + fn("apart", calls),
            "gone.c": USE + fn("removed", calls)}
    s = ws(tmp_path, base, {**EDIT, "a.c": USE + "\n" + fn("dropped") + fn("added", calls) + fn("kept", calls), "gone.c": None})
    if indexed == "new":
        subprocess.run(["git", "-C", str(tmp_path / "ws"), "checkout", "-q", "-"], check=True)
        s.index.build(tmp_path / "ws")
    found = callers_of(s.facts, s.src, {"send.c": ({4}, {4})})
    assert names(one(found, "send", "before").callers) == ["dropped 4", "kept 12", "apart 4", "removed 4"]
    assert names(one(found, "send").callers) == ["added 9", "kept 13", "apart 4"]


def test_the_way_goes_up_as_long_as_one_call_is_known(tmp_path):
    base = {**SEND, "a.c": USE + "static int push(int n)\n{\n    return send(n);\n}\nint main(void)\n{\n    return push(1);\n}\n"}
    f = of_send(ws(tmp_path, base, EDIT))
    assert (names(f.way), f.goes_on, f.others) == (["main 8", "push 4"], False, False)


def test_a_way_that_forks_says_that_it_goes_on(tmp_path):
    base = {**SEND, "a.c": USE + "static int push(int n)\n{\n    return send(n);\n}\nint a(void)\n{\n    return push(1);\n}\n"
                                 "int b(void)\n{\n    return push(2);\n}\n"}
    f = of_send(ws(tmp_path, base, EDIT))
    assert (names(f.way), f.goes_on) == (["push 4"], True)


def test_functions_that_call_each_other_end_the_way(tmp_path):
    base = {**SEND, "a.c": USE + "int b(int n);\nint a(int n)\n{\n    return b(n) + send(n);\n}\n"
                                 "int b(int n)\n{\n    return a(n);\n}\n"}
    f = of_send(ws(tmp_path, base, EDIT))
    assert names(f.way) == ["b 9", "a 5"] and f.goes_on


@pytest.mark.parametrize("use", ["static struct ops o = { send };\nint go(void)\n{\n    return send(1);\n}\n",
                                 "int go(struct ops *p)\n{\n    p->send = send;\n    return send(1);\n}\n"])
def test_a_function_whose_address_is_taken_may_have_other_callers(tmp_path, use):
    f = of_send(ws(tmp_path, {**SEND, "a.c": USE + "struct ops { int (*send)(int); };\n" + use}, EDIT))
    assert f.others and f.way == [] and f.goes_on and [c.name for c in f.callers] == ["go"]


@pytest.mark.parametrize("code, unseen", [
    ("static int idle(void)\n{\n    return 1;\n}\n", False),                                     # whatever uses it is in its file
    ("int idle(void)\n{\n    return 1;\n}\n", True),                                             # another file may take its address
    ("static int idle(void)\n{\n    return 1;\n}\nint (*hook)(void) = idle;\n", True)])
def test_a_function_says_whether_a_call_through_a_pointer_can_be_missing(tmp_path, code, unseen):
    s = ws(tmp_path, {"idle.c": code}, {"idle.c": code.replace("return 1", "return 2")})
    f = one(callers_of(s.facts, s.src, {"idle.c": ({3}, {3})}), "idle")
    assert (f.callers, f.pointer) == ([], unseen)
    assert one(callers_of(s.facts, s.src, {"idle.c": ({3}, {3})}, whole=False), "idle").pointer


def test_the_file_of_a_function_that_is_shown_is_looked_through_first_for_its_address(tmp_path, monkeypatch):
    monkeypatch.setattr("codetortoise.guided.callers.TEXTS", 1)
    code = "static int idle(void)\n{\n    return 1;\n}\nstruct ops o = { idle };\n"
    s = ws(tmp_path, {"a.c": "int a(void)\n{\n    return 1;\n}\n", "z.c": code}, {"a.c": "int a(void)\n{\n    return 2;\n}\n"})
    f = one(callers_of(s.facts, s.src, {"z.c": ({3}, {3})}), "idle")
    assert f.others and f.pointer


def test_a_name_in_a_comment_or_a_string_takes_no_address(tmp_path):
    main = 'int main(void)\n{\n    /* send, then */ // send\n    puts("send");\n    return send(1);\n}\n'
    f = of_send(ws(tmp_path, {**SEND, "a.c": USE + main}, EDIT))
    assert not f.others and names(f.way) == ["main 6"]


def test_a_callback_or_an_interrupt_handler_is_no_start_of_the_program(tmp_path):
    """Its name says that something outside calls it, which doesn't hide who else does."""
    base = {**SEND, "a.c": USE + "void done_callback(void)\n{\n    send(1);\n}\nvoid tick_isr(void)\n{\n    done_callback();\n}\n"}
    s = ws(tmp_path, base, EDIT)
    found = callers_of(s.facts, s.src, {"send.c": ({4}, {4}), "a.c": ({5, 9}, {5, 9})})
    f, done, tick = one(found, "send"), one(found, "done_callback"), one(found, "tick_isr")
    assert (names(f.way), f.goes_on) == (["tick_isr 8", "done_callback 4"], True)       # past the one, and on from the other
    assert (done.entry, names(done.callers), done.others) == ("name", ["tick_isr 8"], True)
    assert (tick.entry, tick.callers, tick.others, tick.goes_on) == ("name", [], True, True)


@pytest.mark.parametrize("last, cut", [("f8", True), ("g", False)])
def test_a_way_says_when_it_was_followed_no_further(tmp_path, last, cut):
    calls = [("f1", "send"), *((f"f{i}", f"f{i - 1}") for i in range(2, 8)), (last, "f7" if cut else "f6")]
    code = "".join(f"int {a}(int n)\n{{\n    return {b}(n);\n}}\n" for a, b in calls)
    f = of_send(ws(tmp_path, {**SEND, "a.c": USE + code}, EDIT))
    assert ([c.name for c in f.way], f.goes_on, f.cut) == (["f6", "f5", "f4", "f3", "f2", "f1"], True, cut)


def test_a_way_that_begins_in_main_is_whole_behind_a_callback(tmp_path):
    base = {**SEND, "a.c": USE + "void done_callback(void)\n{\n    send(1);\n}\nint main(void)\n{\n    done_callback();\n}\n"}
    f = of_send(ws(tmp_path, base, EDIT))
    assert (names(f.way), f.goes_on) == (["main 8", "done_callback 4"], False)


def test_a_method_called_main_is_not_where_the_program_starts(tmp_path):
    base = {"a.cpp": "struct App { int main(); };\nint App::main()\n{\n    return 1;\n}\n"}
    s = ws(tmp_path, base, {"a.cpp": base["a.cpp"].replace("return 1", "return 2")})
    assert one(callers_of(s.facts, s.src, {"a.cpp": ({4}, {4})}), "App::main").entry == ""


def test_a_caller_has_the_first_of_its_lines_and_how_many_there_are(tmp_path):
    main = "int main(void)\n{\n    send(1);\n    if (send(2))\n        send(3);\n    return 0;\n}\n"
    f = of_send(ws(tmp_path, {**SEND, "a.c": USE + main}, EDIT))
    assert [(c.name, c.line, c.lines) for c in f.callers] == [("main", 4, 3)] == [(c.name, c.line, c.lines) for c in f.way]


def test_a_call_from_a_test_is_left_out(tmp_path):
    f = of_send(ws(tmp_path, {**SEND, "tests/test_a.c": USE + "int check(void)\n{\n    return send(1);\n}\n"}, EDIT))
    assert (f.callers, f.more, f.way) == ([], 0, [])                          # so the page says "outside tests"


def test_an_index_that_is_not_whole_leaves_others_open(tmp_path):
    base = {**SEND, "a.c": USE + "int main(void)\n{\n    return send(1);\n}\n"}
    s = ws(tmp_path, base, EDIT)
    f = one(callers_of(s.facts, s.src, {"send.c": ({4}, {4})}, whole=False), "send")
    assert (names(f.callers), f.others, f.way, f.goes_on) == (["main 4"], True, [], True)


def test_many_callers_are_counted(tmp_path):
    base = {**SEND, "a.c": USE + "".join(f"int f{n}(void)\n{{\n    return send({n});\n}}\n" for n in range(20))}
    f = of_send(ws(tmp_path, base, EDIT))
    assert (len(f.callers), f.more) == (module.NAMED, 20 - module.NAMED)


def test_a_function_that_is_called_on_a_line_that_is_shown_has_its_callers_too(tmp_path):
    """Its name stands there, so a reader may ask who else calls it."""
    base = {**SEND, "low.c": "int low(int n)\n{\n    return n;\n}\n",
            "a.c": "int low(int n);\nint puts(const char *s);\nint one(void)\n{\n    puts(\"x\");\n    return low(1);\n}\n"
                   "int two(void)\n{\n    return low(2);\n}\n"}
    s = ws(tmp_path, base, EDIT)
    found = callers_of(s.facts, s.src, {"a.c": (set(), {5, 6})})
    assert names(one(found, "low").callers) == ["one 6", "two 10"] and one(found, "low").path == "low.c"
    assert [f.name for f in found.functions if f.side == "after"] == ["one", "low"]              # not `puts`, which nobody has here
    assert not any(f.name == "low" for f in callers_of(s.facts, s.src, {"a.c": (set(), {5})}).functions)


def test_a_header_names_a_file_that_includes_it_and_a_build_file_has_no_functions(shop):  # noqa: F811
    found = callers_of(shop.facts, shop.src, {"include/hal/regs.h": (set(), {13}), "Makefile": ({1}, {1})})
    assert found.functions == [] and found.included == {"include/hal/regs.h": "hal/regs.c"}


# ------------------------------------------------------------------ kept with the review
def test_they_are_found_once_for_a_read(server, monkeypatch):  # noqa: F811
    n = []
    real = module._found
    monkeypatch.setattr(module, "_found", lambda *a: n.append(1) or real(*a))
    server.store.replace_blobs(1, [CALLERS], [], {})
    got = callers(server, 1)
    assert got.functions and callers(server, 1) == got and len(n) == 1
    server.store.put_blob(1, BLOB, server.read.model_copy(update={"headline": "Another"}))
    assert callers(server, 1) == got and len(n) == 2


def test_what_can_t_be_found_is_none_for_a_while(server, monkeypatch):  # noqa: F811
    server.store.replace_blobs(1, [CALLERS], [], {})
    n = []
    with monkeypatch.context() as m:
        m.setattr(module, "_found", lambda *a: n.append(1) or 1 / 0)
        assert callers(server, 1) == callers(server, 1) == Callers() and len(n) == 1      # not tried again at every look
    assert server.store.get_blob(1, CALLERS) is None                          # and never kept with the review
    assert callers(server, 1) == Callers()
    monkeypatch.setattr(module, "AGAIN", 0)
    assert callers(server, 1).functions


def test_an_answer_that_is_there_waits_for_nobody(server):  # noqa: F811
    got = callers(server, 1)
    out = []
    with module._finding:                                                     # another review's are being found
        t = threading.Thread(target=lambda: out.append(callers(server, 1)), daemon=True)
        t.start()
        t.join(5)
        assert out == [got]


def test_they_are_found_again_with_another_index(server, monkeypatch):  # noqa: F811
    n = []
    real = module._found
    monkeypatch.setattr(module, "_found", lambda *a: n.append(1) or real(*a))
    server.store.replace_blobs(1, [CALLERS], [], {})
    server.build_index()
    got = callers(server, 1)
    assert not one(got, "uart_send").others
    server.index.set_stamp(BUILDING + "x")                                    # a build began, or one never ended
    half = callers(server, 1)
    assert half.functions and all(f.others or f.entry == "main" for f in half.functions) and len(n) == 2
    server.build_index()
    assert callers(server, 1) == got == callers(server, 1) and len(n) == 3


def test_everybody_in_the_review_gets_the_same(server):  # noqa: F811
    mine, his = server.owner.get(URL), server.bob.get(URL)
    assert mine.status_code == 200 and mine.content == his.content and mine.json()["functions"]
    assert server.bob.get(URL, headers={"If-None-Match": his.headers["etag"]}).status_code == 304
    assert TestClient(server.app).get(URL).status_code == 401
    server.store.replace_blobs(1, [BLOB], [], {})
    assert server.bob.get(URL).status_code == 404
