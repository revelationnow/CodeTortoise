"""Who calls a function that the slides show (guided/callers.py): facts of the code, never said to be all there are where something
says otherwise."""
import pytest
from fastapi.testclient import TestClient
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_served import server  # noqa: F401  (a fixture)
from test_guided_stacks import EDIT, SEND, USE, shop, ws  # noqa: F401  (a fixture)

from codetortoise.guided import callers as module
from codetortoise.guided.blobs import BLOB, CALLERS
from codetortoise.guided.callers import Callers, callers, callers_of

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
    assert (f.path, f.first <= 17 <= f.last, f.more, f.entry, f.way, f.goes_on) == ("driver/uart.c", True, 0, False, [], True)
    main = one(found, "main")
    assert (main.entry, main.callers, main.others, main.goes_on) == (True, [], False, False)
    assert not any(f.name == "uart_errors" for f in found.functions)         # none of its lines is shown
    more = callers_of(shop.facts, shop.src, {"driver/uart.c": ({15}, {17})}, ["driver/uart.c"])
    assert any(f.name == "uart_errors" for f in more.functions)              # a reader can open the rest of a changed file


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


def test_a_name_in_a_comment_or_a_string_takes_no_address(tmp_path):
    main = 'int main(void)\n{\n    /* send, then */ // send\n    puts("send");\n    return send(1);\n}\n'
    f = of_send(ws(tmp_path, {**SEND, "a.c": USE + main}, EDIT))
    assert not f.others and names(f.way) == ["main 6"]


def test_many_callers_are_counted(tmp_path):
    base = {**SEND, "a.c": USE + "".join(f"int f{n}(void)\n{{\n    return send({n});\n}}\n" for n in range(20))}
    f = of_send(ws(tmp_path, base, EDIT))
    assert (len(f.callers), f.more) == (module.NAMED, 20 - module.NAMED)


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


def test_what_can_t_be_found_is_none_and_harms_nothing(server, monkeypatch):  # noqa: F811
    server.store.replace_blobs(1, [CALLERS], [], {})
    monkeypatch.setattr(module, "stored_analysis", lambda *a: 1 / 0)
    assert callers(server, 1) == Callers()


def test_everybody_in_the_review_gets_the_same(server):  # noqa: F811
    mine, his = server.owner.get(URL), server.bob.get(URL)
    assert mine.status_code == 200 and mine.content == his.content and mine.json()["functions"]
    assert server.bob.get(URL, headers={"If-None-Match": his.headers["etag"]}).status_code == 304
    assert TestClient(server.app).get(URL).status_code == 401
    server.store.replace_blobs(1, [BLOB], [], {})
    assert server.bob.get(URL).status_code == 404
