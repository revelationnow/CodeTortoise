"""Every changed line of a review belongs to one part of the change (spec 2026-12-24-guided-read §5.2)."""
import json
import subprocess
from types import SimpleNamespace

import pytest
from conftest import _analyse

from codetortoise import linediff
from codetortoise.board import BoardContext, analyse
from codetortoise.detectors.base import DetectorContext, run_detectors
from codetortoise.fixture import FixtureWorkspace
from codetortoise.fixture_large import build_large_fixture
from codetortoise.guided.parts import split_change
from codetortoise.paths import canon
from codetortoise.pieces import build_pieces
from codetortoise.reading import rel_path
from codetortoise.sequence import file_lines
from codetortoise.stories import build_stories
from codetortoise.vcs.gitfixture import GitFixtureSource
from codetortoise.vcs.model import FileChange, PerClText


def _read(fx, tmp):
    """The CLs of a git workspace analysed as `demo` is, and the change split into parts."""
    src = GitFixtureSource(fx.root)
    a = _analyse(fx, src, tmp, fx.cls)
    findings = run_detectors(DetectorContext(a.before, a.after, a.dm, a.impact, a.cfg))
    c = BoardContext(a.cs, a.dm, a.before, a.after, a.impact, findings, a.layers, a.cfg, src.depots_for,
                     root=canon(str(fx.root)))
    an = analyse(c)
    return _split(c, an, file_lines(a.cs))


def _split(c, an, lines):
    ps = build_pieces(c, an, {})
    ss, _ = build_stories(c, analysis=an, pieces=ps)
    parts, runs = split_change(an.x, ps, ss, lines)
    return SimpleNamespace(c=c, x=an.x, ps=ps, ss=ss, lines=lines, parts=parts, runs=runs)


def _change(tmp, base, *cls):
    """A git workspace whose base holds `base` (path -> text) and whose CLs 11, 12, … each write the given files (None
    deletes one), analysed and split."""
    root = tmp / "ws"
    root.mkdir()

    def git(*args):
        subprocess.run(["git", "-C", str(root), "-c", "user.email=f@example.com", "-c", "user.name=f",
                        "-c", "core.autocrlf=false", *args], check=True, capture_output=True)

    def commit(files, subject):
        for path, text in files.items():
            f = root / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.unlink(missing_ok=True) if text is None else f.write_bytes(text.encode())
        git("add", "-A")
        git("commit", "-q", "-m", subject)
    git("init", "-q")
    commit(base, "base")
    for i, files in enumerate(cls):
        commit(files, f"CL {11 + i}: step {i}")
    git("checkout", "-q", f"HEAD~{len(cls)}")
    sources = {p for files in (base, *cls) for p in files if p.endswith(".c")}
    cc = tmp / "compile_commands.json"
    cc.write_text(json.dumps([{"directory": str(root), "file": str(root / p),
                               "arguments": ["clang", "-xc", "-I.", "-c", str(root / p)]} for p in sorted(sources)]))
    return _read(FixtureWorkspace(root=root, compile_commands=cc, cls=[11 + i for i in range(len(cls))]), tmp)


@pytest.fixture(scope="module")
def demo_split(demo):
    return _split(demo.c, demo.a, demo.lines)


@pytest.fixture(scope="module")
def large(tmp_path_factory):
    d = tmp_path_factory.mktemp("large_parts")
    return _read(build_large_fixture(d), d)


def changed_lines(cs, x):
    """{(path, side, line)}: every row of every file's diff that is not equal."""
    out = set()
    for f in cs.files:
        path = rel_path(x, f.local) or f.depot
        for tag, i1, i2, j1, j2 in linediff.opcodes(f.before, f.after):
            if tag != "equal":
                out |= {(path, "before", i + 1) for i in range(i1, i2)} | {(path, "after", j + 1) for j in range(j1, j2)}
    return out


def covered(runs):
    """The same triples from runs, as a list, so repeats show."""
    return [(r.path, r.side, n) for r in runs for n in range(r.first, r.last + 1)]


def _check(s):
    """What holds for every change: one owner a line, known parts, and rows that are the lines' own text."""
    assert sorted(covered(s.runs)) == sorted(changed_lines(s.c.cs, s.x))
    by_id = {p.id: p for p in s.parts}
    assert len(by_id) == len(s.parts)
    texts = {(rel_path(s.x, f.local) or f.depot): f for f in s.c.cs.files}
    for r in s.runs:
        assert r.path in by_id[r.part].files and (r.cl is None or r.cl in by_id[r.part].cls)
        assert r.rows == linediff.lines(getattr(texts[r.path], r.side))[r.first - 1:r.last]


def _names(s, pid):
    return next(p.names for p in s.parts if p.id == pid)


def _owners(s, path, side="after"):
    """Row text -> (the names of its part, its changelist)."""
    return {row: (_names(s, r.part), r.cl) for r in s.runs if r.path == path and r.side == side for row in r.rows}


def test_every_changed_line_of_the_demo_has_exactly_one_owner(demo_split):
    assert demo_split.runs
    _check(demo_split)


def test_every_changed_line_of_the_large_fixture_has_exactly_one_owner(large):
    assert large.runs
    _check(large)


def test_the_demos_parts_are_its_pieces_with_the_story_holding_each(demo_split):
    s = demo_split
    assert [(p.id, p.kind) for p in s.parts] == [(p.id, p.kind) for p in s.ps.pieces]       # every file has a piece
    assert all(p.id in next(st for st in s.ss.stories if st.id == p.story).pieces for p in s.parts)
    assert all(p.names for p in s.parts) and not any(f.startswith("/") for p in s.parts for f in p.files)


def test_each_run_names_the_changelist_that_wrote_or_removed_it(demo_split):
    rows = [(r.side, r.cl) for r in demo_split.runs for row in r.rows if row.strip() == "lg->level = 2;"]
    assert rows == [("after", 105)]                         # CL 103 set it to 1 first
    (part,) = [p for p in demo_split.parts if "logger_init" in p.names]
    assert 105 in part.cls


def test_a_readme_and_an_empty_file_are_each_their_own_part(tmp_path):
    s = _change(tmp_path, {"a.c": "int a(void)\n{\n\treturn 0;\n}\n", "README.md": "one\n"},
                {"a.c": "int a(void)\n{\n\treturn 1;\n}\n", "README.md": "one\ntwo\n", "empty.c": ""})
    _check(s)
    assert [(p.id, p.files, p.names) for p in s.parts if p.kind == "file"] == [("X1", ["README.md"], []),
                                                                                ("X2", ["empty.c"], [])]
    assert [p.cls for p in s.parts if p.kind == "file"] == [[11], [11]]
    assert not [r for r in s.runs if r.path == "empty.c"]


TWO = ("int one(void)\n{{\n\treturn {one};\n}}\n\n\n#define STEP {step}\n\n\n\n\nint two(void)\n{{\n\treturn {two};\n}}\n")


def test_a_macro_edit_between_two_functions_goes_with_the_nearest_one_of_its_changelist(tmp_path):
    # the macro stands nearer to `one`, which CL 11 changes; CL 12 changes the macro and `two`
    s = _change(tmp_path, {"m.c": TWO.format(one=1, step=1, two=1)}, {"m.c": TWO.format(one=5, step=1, two=1)},
                {"m.c": TWO.format(one=5, step=2, two=6)})
    _check(s)
    assert _owners(s, "m.c")["#define STEP 2"] == (["two"], 12)
    assert _owners(s, "m.c", "before")["#define STEP 1"] == (["two"], 12)


def test_a_macro_no_function_of_its_changelist_is_near_goes_with_the_nearest_of_any(tmp_path):
    s = _change(tmp_path, {"m.c": TWO.format(one=1, step=1, two=1)}, {"m.c": TWO.format(one=5, step=1, two=6)},
                {"m.c": TWO.format(one=5, step=2, two=6)})
    _check(s)
    assert _owners(s, "m.c")["#define STEP 2"] == (["one"], 12)
    (one,) = [p for p in s.parts if p.names == ["one"]]
    assert one.cls == [11, 12]                              # its own changelist and the macro's


def _between(tmp, before, after):
    """`one` and `two`, both edited by CL 11, which also replaces the lines `before` between them with `after`."""
    text = "int one(void)\n{{\n\treturn {0};\n}}\n{1}int two(int v)\n{{\n{2}\treturn v;\n}}\n"
    s = _change(tmp, {"m.c": text.format(1, before, "")}, {"m.c": text.format(2, after, "\tv += 7;\n")})
    _check(s)
    return s


def test_a_comment_of_several_lines_between_two_functions_goes_whole_to_the_nearest_one(tmp_path):
    s = _between(tmp_path, "\n\n\n", "\n/* a\n * b\n * c\n * d */\n\n\n")
    got = _owners(s, "m.c")
    assert [got[r] for r in ("/* a", " * b", " * c", " * d */")] == [(["one"], 11)] * 4


def test_a_comment_as_near_to_both_functions_goes_whole_to_the_one_it_introduces(tmp_path):
    s = _between(tmp_path, "\n\n", "\n/* a\n * b\n * c */\n\n")
    got = _owners(s, "m.c")
    assert [got[r] for r in ("/* a", " * b", " * c */")] == [(["two"], 11)] * 3


def test_a_comment_goes_where_its_replacement_goes_when_the_edit_also_adds_a_function(tmp_path):
    # one edit puts `fresh` and a new comment in place of the old one; `fresh` isn't on the before side to measure to
    s = _between(tmp_path, "/* old */\n", "int fresh(void)\n{\n\treturn 3;\n}\n/* new */\n")
    assert _owners(s, "m.c")["/* new */"] == _owners(s, "m.c", "before")["/* old */"] == (["two"], 11)


def test_a_headers_lines_go_with_the_declarations_of_their_changelist_and_its_functions_keep_theirs(tmp_path):
    h = "#define A {a}\n#define B {b}\n{note}static inline int twice(int v)\n{{\n\treturn {v};\n}}\n"
    c = '#include "h.h"\nint use(void)\n{\n\treturn twice(A) + B;\n}\n'
    s = _change(tmp_path, {"h.h": h.format(a=1, b=1, note="", v="v + v"), "u.c": c},
                {"h.h": h.format(a=2, b=1, note="", v="v + v")},
                {"h.h": h.format(a=2, b=2, note="/* doubles */\n", v="2 * v")})
    _check(s)
    got = _owners(s, "h.h")
    assert got["#define A 2"] == (["A"], 11) and got["#define B 2"] == (["B"], 12)
    assert got["/* doubles */"] == (["B"], 12)              # outside functions: the declarations, not the function below
    assert got["\treturn 2 * v;"] == (["twice"], 12)
    # consecutive lines of two changelists are two runs
    assert [(r.first, r.last, r.cl) for r in s.runs if r.path == "h.h" and r.side == "after"] == [
        (1, 1, 11), (2, 3, 12), (6, 6, 12)]


def test_a_deleted_file_an_added_file_and_one_changed_outside_functions_are_covered(tmp_path):
    fn = "int {0}(void)\n{{\n\treturn 0;\n}}\n"
    s = _change(tmp_path, {"gone.c": "/* old */\n" + fn.format("gone"), "note.c": "/* a */\n" + fn.format("kept"),
                           "old.txt": "x\ny\n"},
                {"gone.c": None, "new.c": "/* new */\n" + fn.format("fresh"), "note.c": "/* b */\n" + fn.format("kept"),
                 "old.txt": None})
    _check(s)
    owner = {(r.path, r.side): (_names(s, r.part), r.first, r.last, r.cl) for r in s.runs}
    assert owner == {("gone.c", "before"): (["gone"], 1, 5, 11), ("new.c", "after"): (["fresh"], 1, 5, 11),
                     ("note.c", "before"): ([], 1, 1, 11), ("note.c", "after"): ([], 1, 1, 11),
                     ("old.txt", "before"): ([], 1, 2, 11)}
    assert [(p.id, p.files) for p in s.parts if p.kind == "file"] == [("X1", ["note.c"]), ("X2", ["old.txt"])]


def test_a_line_above_a_removed_function_goes_with_it_from_the_after_side_too(tmp_path):
    fn = "int {0}(void)\n{{\n\treturn {1};\n}}\n"
    gap = "\n" * 6
    s = _change(tmp_path, {"r.c": fn.format("far", 0) + gap + fn.format("gone", 0) + "\nint keep;\n"},
                {"r.c": fn.format("far", 1) + gap + "/* gone went to the library */\n\nint keep;\n"})
    _check(s)
    assert _owners(s, "r.c")["/* gone went to the library */"] == (["gone"], 11)


def test_a_line_the_two_line_counts_number_differently_never_names_a_wrong_changelist(tmp_path):
    # a lone carriage return breaks a line for clang, not for the walk of a file's changelists
    text = "/* {0} */\r/* {1} */\nint one(void)\n{{\n\treturn {2};\n}}\n"
    s = _change(tmp_path, {"cr.c": text.format("a", "b", 0)}, {"cr.c": text.format("a2", "b", 0)},
                {"cr.c": text.format("a2", "b2", 7)})
    _check(s)
    got = {row: cl for row, (_, cl) in _owners(s, "cr.c").items()}
    assert got == {"/* a2 */": None, "/* b2 */": None, "\treturn 7;": 12}   # the lines below are not shifted
    assert _owners(s, "cr.c", "before")["\treturn 0;"][1] == 12


def test_a_lone_carriage_return_in_a_file_one_changelist_edits_leaves_its_changelist_known(tmp_path):
    s = _change(tmp_path, {"n.txt": "a\rb\n"}, {"n.txt": "a\rc\n"})
    _check(s)
    assert [(r.side, r.first, r.cl) for r in s.runs] == [("before", 2, 11), ("after", 2, 11)]


def test_files_with_no_local_path_are_parts_of_their_own_under_their_depot_paths(demo):
    # p4 gives a file the client doesn't map an empty local path
    extra = [FileChange(depot=f"//depot/{n}.txt", local="", action="edit", before="a\n", after=f"{n}\n",
                        per_cl=[PerClText(cl=cl, before="a\n", after=f"{n}\n")]) for n, cl in (("p", 101), ("q", 102))]
    c = BoardContext(**{**vars(demo.c), "cs": demo.c.cs.model_copy(update={"files": demo.c.cs.files + extra})})
    s = _split(c, analyse(c), demo.lines)
    _check(s)
    assert [(p.id, p.files, p.cls) for p in s.parts if p.kind == "file"] == [("X1", ["//depot/p.txt"], [101]),
                                                                             ("X2", ["//depot/q.txt"], [102])]
