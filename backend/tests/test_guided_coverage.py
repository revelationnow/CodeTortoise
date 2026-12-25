"""Whether every caller of a changed function is known (spec 2026-12-24-guided-read §7)."""
import pytest
from guided_workspace import CALLER, CLASS, LONG, LONG_BODY, _complete, _twins, _ws

from codetortoise.guided import places as pl
from codetortoise.index.symbols import iter_source_files


def test_every_caller_of_the_demos_functions_is_known(demo):
    files = iter_source_files(demo.c.root)
    by = {demo.x.label(n): n for n in demo.x.im.nodes}
    assert pl.complete(demo.x, by["uart_send"], demo.src, files)
    assert pl.complete(demo.x, by["svc::Engine::step"], demo.src, files)
    assert not pl.complete(demo.x, by["uart_send"], demo.src, [])            # the workspace's files aren't known
    assert not pl.complete(demo.x, by["uart_errors"], demo.src, files)       # unchanged: its callers weren't looked for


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


@pytest.mark.parametrize("name", ["far.c", "far.inc"])
@pytest.mark.parametrize("text, whole", [
    ("int x;\n", True), ("", True), ("int resend(void);\n", True), ("void o(void) { send(2); }\n", False),
    ("int (*op)(int) = send;\n", False), ("#define CALL(x) se##x(700)\n", False)])
def test_a_file_nobody_parsed_matters_only_when_it_may_name_the_function(tmp_path, name, text, whole):
    s = _ws(tmp_path, ["send"], CALLER, LONG)
    far = tmp_path / "ws" / name
    far.write_text(text)
    assert _complete(s, files=[*s.files, str(far)]) is whole
    s.src._text.clear()
    far.unlink()                                           # it can't be read: who knows what it holds
    assert not _complete(s, files=[*s.files, str(far)])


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
    assert _complete(s) is whole                           # the .inc between them is parsed by no one, and names nothing
