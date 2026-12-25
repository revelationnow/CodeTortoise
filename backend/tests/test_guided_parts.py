"""Every changed line of a review belongs to one part of the change (spec 2026-12-24-guided-read §5.2)."""
import json
import random
import subprocess
from types import SimpleNamespace

import pytest
from conftest import _analyse

from codetortoise import linediff
from codetortoise.board import BoardContext, analyse
from codetortoise.config import AnalysisConfig
from codetortoise.detectors.base import DetectorContext, run_detectors
from codetortoise.diffmap import map_changes
from codetortoise.facts.clang_extractor import TuRequest
from codetortoise.facts.treesitter_extractor import extract_tu_treesitter
from codetortoise.fixture import FixtureWorkspace
from codetortoise.fixture_large import build_large_fixture
from codetortoise.guided.parts import split_change
from codetortoise.impact import build_impact
from codetortoise.paths import canon
from codetortoise.pieces import Piece, PieceSet, build_pieces
from codetortoise.reading import rel_path
from codetortoise.stories import StorySet, build_stories
from codetortoise.tu_select import TuSelection
from codetortoise.vcs.gitfixture import GitFixtureSource
from codetortoise.vcs.model import ChangeSet, ClMeta, FileChange, PerClText, stack


def _read(fx, tmp):
    """The CLs of a git workspace analysed as `demo` is, and the change split into parts."""
    src = GitFixtureSource(fx.root)
    a = _analyse(fx, src, tmp, fx.cls)
    findings = run_detectors(DetectorContext(a.before, a.after, a.dm, a.impact, a.cfg))
    c = BoardContext(a.cs, a.dm, a.before, a.after, a.impact, findings, a.layers, a.cfg, src.depots_for,
                     root=canon(str(fx.root)))
    an = analyse(c)
    return _split(c, an)


def _split(c, an):
    ps = build_pieces(c, an, {})
    ss, _ = build_stories(c, analysis=an, pieces=ps)
    parts, runs = split_change(an.x, ps, ss)
    return SimpleNamespace(c=c, x=an.x, ps=ps, ss=ss, parts=parts, runs=runs)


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
    sources = {p for files in (base, *cls) for p in files if p.endswith((".c", ".cpp"))}
    cc = tmp / "compile_commands.json"
    cc.write_text(json.dumps([{"directory": str(root), "file": str(root / p),
                               "arguments": ["clang", "-xc" if p.endswith(".c") else "-xc++",
                                             "-I.", "-c", str(root / p)]} for p in sorted(sources)]))
    return _read(FixtureWorkspace(root=root, compile_commands=cc, cls=[11 + i for i in range(len(cls))]), tmp)


def _parsed(base, *cls):
    """The same change without git or clang: every file is read by tree-sitter alone."""
    now, per_cl = dict(base), []
    for i, files in enumerate(cls):
        changed = []
        for path, text in files.items():
            old = now.get(path)
            changed.append(FileChange(depot=f"//d/{path}", local=f"/w/{path}", before=old or "", after=text or "",
                                      action="add" if old is None else "delete" if text is None else "edit"))
            now[path] = text
        per_cl.append((ClMeta(cl=11 + i, status="pending"), changed))
    cs = ChangeSet(cls=[m for m, _ in per_cl], files=stack(per_cl))

    def facts(side):
        texts = {f.local: getattr(f, side) for f in cs.files if f.local.endswith((".c", ".h"))}
        return [extract_tu_treesitter(TuRequest(file=p, args=[], variant=side, unsaved=texts)) for p in texts]
    before, after, dm, cfg = facts("before"), facts("after"), map_changes(cs), AnalysisConfig()
    im = build_impact(before, after, cs, TuSelection(), None, None, cfg)
    c = BoardContext(cs, dm, before, after, im, [], None, cfg, lambda ps: {p: "//d" + p[2:] for p in ps}, root="/w")
    return _split(c, analyse(c))


@pytest.fixture(scope="module")
def demo_split(demo):
    return _split(demo.c, demo.a)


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
                out |= {(path, "before", i + 1) for i in range(i1, i2)}
                out |= {(path, "after", j + 1) for j in range(j1, j2)}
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
    assert set(texts) <= {f for p in s.parts for f in p.files}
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


TWO = ("int one(void)\n{{\n\treturn {one};\n}}\n\n\n#define STEP {step}\n\n\n\n\n"
       "int two(void)\n{{\n\treturn {two};\n}}\n")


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
    assert got["/* doubles */"] == (["B"], 12)              # outside functions: not the function below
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


def test_a_line_in_place_of_a_removed_function_goes_with_it_when_no_changed_function_is_left(tmp_path):
    fn = "int {0}(void)\n{{\n\treturn {1};\n}}\n"
    gap = "\n" * 6
    note = "/* gone went to the library */\n\nint keep;\n"
    base = {"r.c": fn.format("far", 0) + gap + fn.format("gone", 0) + "\nint keep;\n"}
    s = _parsed(base, {"r.c": fn.format("far", 0) + gap + note})
    _check(s)
    assert _owners(s, "r.c")["/* gone went to the library */"] == (["gone"], 11)
    s = _parsed(base, {"r.c": fn.format("far", 1) + gap + note})    # `far` changed, and stands on the comment's side
    _check(s)
    assert _owners(s, "r.c")["/* gone went to the library */"] == (["far"], 11)


def test_a_comment_follows_the_replacement_with_its_words_not_the_first_new_comment():
    s = _parsed({"m.c": "/* old two doc */\nint two(void)\n{\n\treturn 1;\n}\n"},
                {"m.c": "/* fresh doc */\nint fresh(int k)\n{\n\treturn k * 9;\n}\n\n"
                        "/* new two doc */\nint two(void)\n{\n\treturn 2;\n}\n"})
    _check(s)
    assert _owners(s, "m.c", "before")["/* old two doc */"][0] == ["two"]
    assert _owners(s, "m.c")["/* new two doc */"][0] == ["two"]
    assert "fresh" in _owners(s, "m.c")["/* fresh doc */"][0]


def test_a_reworded_comment_has_one_owner_when_its_nearest_function_differs_on_each_side():
    # one edit: on the before side the comment touches `one`, on the after side `fresh` has come between them
    fn = "int {0}(void)\n{{\n\treturn {1};\n}}\n"
    s = _parsed({"m.c": fn.format("one", 1) + "/* the reset rule */\n\n\nint keep;\n"},
                {"m.c": fn.format("one", 2) + "int fresh(int k)\n{\n\tk += 9;\n\treturn k;\n}\n"
                        "/* the new reset rule */\n\n\nint keep;\n"})
    _check(s)
    assert _owners(s, "m.c")["/* the new reset rule */"] == (["fresh"], 11)
    assert _owners(s, "m.c", "before")["/* the reset rule */"] == (["fresh"], 11)


def test_a_removed_comment_touching_a_removed_function_goes_with_it_not_with_an_unlike_replacement():
    s = _parsed({"m.c": "int a(void)\n{\n\treturn 1;\n}\n/* b doc */\n"
                        "int b(int k)\n{\n\treturn k * 9;\n}\nint keep;\n"},
                {"m.c": "/* both gone */\nint keep;\n"})
    _check(s)
    assert _owners(s, "m.c", "before")["/* b doc */"] == (["b"], 11)


def _cls(s, path="t.txt"):
    return [(r.side, r.rows, r.cl) for r in s.runs if r.path == path]


def test_a_changelist_that_only_changes_line_endings_is_not_named_for_the_lines_of_another():
    base = {"t.txt": "a\nb\nc\n"}
    s = _parsed(base, {"t.txt": "a\r\nb\r\nc\r\n"}, {"t.txt": "a\r\nc\r\n"})
    _check(s)
    assert _cls(s) == [("before", ["b"], 12)]
    s = _parsed({"t.txt": "a\nc\n"}, {"t.txt": "a\nb\nc\n"}, {"t.txt": "a\r\nb\r\nc\r\n"})
    _check(s)
    assert _cls(s) == [("after", ["b"], 11)]


def test_lines_after_a_lone_carriage_return_and_at_an_unfinished_end_keep_their_changelists():
    s = _parsed({"t.txt": "a\rb\rc"}, {"t.txt": "a1\rb\rc"}, {"t.txt": "a1\rb2\rc\n\n\n"},
                {"t.txt": "a1\rb2\rc\n\n\nend"})
    _check(s)
    assert _cls(s) == [("before", ["a"], 11), ("before", ["b"], 12), ("after", ["a1"], 11), ("after", ["b2"], 12),
                       ("after", ["", ""], 12), ("after", ["end"], 13)]


def test_a_file_with_no_changed_line_is_in_the_part_of_the_changed_function_it_held(tmp_path):
    # conf.h moves `helper` from b.c to a.c, where it is edited; b.c itself only gets new line endings
    b = '#include "conf.h"\n#if OLD\nint helper(void)\n{\n\treturn 1;\n}\n#endif\n'
    a = '#include "conf.h"\n#if !OLD\nint helper(void)\n{\n\treturn %d;\n}\n#endif\n'
    s = _change(tmp_path, {"conf.h": "#define OLD 1\n", "a.c": a % 1, "b.c": b},
                {"conf.h": "#define OLD 0\n", "a.c": a % 2, "b.c": b.replace("\n", "\r\n")})
    assert not [r for r in s.runs if r.path == "b.c"]
    _check(s)
    assert [p.files for p in s.parts if p.names == ["helper"]] == [["a.c", "b.c"]]


def test_random_changes_are_covered_and_every_named_changelist_changed_the_line():
    rng = random.Random(8)
    word = [f"w{i}" for i in range(30)]

    def line():
        one, two = rng.choice(word), rng.choice(word)
        return rng.choice(["", "", f"/* {one} {two} */", f"#define {one} {rng.randrange(9)}"])

    def fn():
        body = [f"\tv += {rng.randrange(99)};" for _ in range(rng.randrange(3))]
        return [f"int f{rng.randrange(8)}(int v)", "{", *body, "}"]

    def edited(rows):
        rows = list(rows)
        for _ in range(rng.randrange(1, 4)):
            at = rng.randrange(len(rows) + 1)
            rows[at:at + rng.randrange(4)] = rng.choice([[], [line()], [line(), line()], fn()])
        return rows

    def text(rows):
        end = rng.choice(["\n", "\n", "\r\n", "\r"])
        return end.join(rows) + rng.choice([end, end, "", end * 2])
    for _ in range(120):
        rows = {p: sum(((fn() if rng.random() < .6 else [line()]) for _ in range(6)), [])
                for p in ("a.c", "h.h", "n.txt")}
        base, cls = {p: text(r) for p, r in rows.items()}, []
        for _ in range(rng.randrange(1, 4)):
            rows |= {p: edited(rows[p]) for p in rows if rng.random() < .8}
            cls.append({p: text(r) for p, r in rows.items()})
        s = _parsed(base, *cls)
        _check(s)
        files = {rel_path(s.x, f.local): f for f in s.c.cs.files}
        for r in s.runs:
            if r.cl is None:
                continue
            (step,) = [p for p in files[r.path].per_cl if p.cl == r.cl]
            old, new = linediff.lines(step.before), linediff.lines(step.after)
            touched = {row for tag, i1, i2, j1, j2 in linediff.opcodes(step.before, step.after) if tag != "equal"
                       for row in (old[i1:i2] if r.side == "before" else new[j1:j2])}
            assert set(r.rows) <= touched


def test_a_long_file_of_many_functions_is_split_quickly():
    import time
    fns = 2000
    x = SimpleNamespace(
        c=SimpleNamespace(root="/w", cs=ChangeSet(cls=[ClMeta(cl=11, status="pending")], files=[FileChange(
            depot="//d/a.c", local="/w/a.c", action="add", before="", after="x;\n" * (fns * 20),
            per_cl=[PerClText(cl=11, before="", after="x;\n" * (fns * 20))])])),
        fb={}, fa={f"k{i}": SimpleNamespace(file="/w/a.c", start_line=i * 20 + 5, end_line=i * 20 + 20)
                   for i in range(fns)},
        im=SimpleNamespace(nodes={f"N{i}": SimpleNamespace(key=f"k{i}") for i in range(fns)}), label=str)
    ps = PieceSet(pieces=[Piece(id="P1", kind="new", targets=[], cl=11, nodes=list(x.im.nodes), files=["/w/a.c"])],
                  node_piece={n: "P1" for n in x.im.nodes})
    t = time.perf_counter()
    _, runs = split_change(x, ps, StorySet(summary=""))
    assert [(r.first, r.last) for r in runs] == [(1, fns * 20)]
    assert time.perf_counter() - t < 2                      # scanning every function for every line took 9 s


def test_a_lone_carriage_return_in_a_file_one_changelist_edits_leaves_its_changelist_known(tmp_path):
    s = _change(tmp_path, {"n.txt": "a\rb\n"}, {"n.txt": "a\rc\n"})
    _check(s)
    assert [(r.side, r.first, r.cl) for r in s.runs] == [("before", 2, 11), ("after", 2, 11)]


def test_files_with_no_local_path_are_parts_of_their_own_under_their_depot_paths(demo):
    # p4 gives a file the client doesn't map an empty local path
    extra = [FileChange(depot=f"//depot/{n}.txt", local="", action="edit", before="a\n", after=f"{n}\n",
                        per_cl=[PerClText(cl=cl, before="a\n", after=f"{n}\n")]) for n, cl in (("p", 101), ("q", 102))]
    c = BoardContext(**{**vars(demo.c), "cs": demo.c.cs.model_copy(update={"files": demo.c.cs.files + extra})})
    s = _split(c, analyse(c))
    _check(s)
    assert [(p.id, p.files, p.cls) for p in s.parts if p.kind == "file"] == [("X1", ["//depot/p.txt"], [101]),
                                                                             ("X2", ["//depot/q.txt"], [102])]
