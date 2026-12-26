"""How a review reads (spec 2026-10-07-review-reading §4–§8): story links, threads, connections, reading order."""
from test_stories import W, _edit, _in_cls, _same, _world

from codetortoise.board import analyse
from codetortoise.diffmap import TypeChange
from codetortoise.pieces import Piece, PieceSet
from codetortoise.reading import (
    Check,
    Connection,
    Reading,
    RouteStep,
    StoryReading,
    Thread,
    WhereDecl,
    WhereFile,
    WhereFn,
    build_checks,
    build_impact,
    build_reading,
    build_threads,
    call_paths,
    connections,
    contract_rows,
    coverage,
    fixed_intro,
    fixed_introduction,
    fixed_route,
    fixed_whole,
    headline,
    module_of,
    pick_files,
    story_links,
    thread_files,
    where,
    with_marks,
)
from codetortoise.stories import Story, StorySet
from codetortoise.vcs.model import FileChange


def _set(*groups, kinds=None, cls=None):
    """Stories S1… holding the given node ids; `kinds` and `cls` by story id."""
    stories = [Story(id=f"S{i}", kind=(kinds or {}).get(f"S{i}", "other"), title=f"story {i}", summary=f"does {i}",
                     nodes=list(g), cls=(cls or {}).get(f"S{i}", [1])) for i, g in enumerate(groups, 1)]
    return StorySet(summary="", stories=stories, node_story={n: s.id for s in stories for n in s.nodes})


def _x(c):
    return analyse(c).x


# ---- §4.1 story links
def test_a_call_into_another_storys_changed_function_is_a_strong_link_from_the_story_that_defines_it():
    c = _world([_edit("send", "drv/uart.c"), _edit("write", "svc/log.c")], calls=[("write", "send")])
    (lk,) = story_links(_set(["N1"], ["N2"]), _x(c))
    assert (lk.a, lk.b, lk.strength, lk.kind, lk.defines) == ("S1", "S2", "strong", "calls", "S1")
    assert lk.text == "calls `send`, changed in S1" and lk.facts == ["N2", "N1"]


def test_reading_or_writing_a_field_another_story_now_writes_is_a_data_link():
    c = _world([_edit("config", "drv/uart.c"), _edit("report", "svc/log.c")],
               fields=[("config", "Uart", "errors", "write", "added"), ("report", "Uart", "errors", "read", "unchanged")])
    (lk,) = story_links(_set(["N1"], ["N2"]), _x(c))
    assert (lk.kind, lk.strength, lk.defines) == ("data", "strong", "S1")
    assert lk.text == "reads `Uart::errors`, which S1 now writes" and lk.facts == ["N1", "N3", "N2"]


def test_a_call_beats_data_and_the_story_with_more_calls_into_it_defines():
    c = _world([_edit("a", "x/a.c"), _edit("b", "y/b.c"), _edit("b2", "y/c.c")],
               calls=[("a", "b"), ("b", "a"), ("b2", "a")],
               fields=[("a", "R", "v", "write", "added"), ("b", "R", "v", "read", "unchanged")])
    (lk,) = story_links(_set(["N1"], ["N2", "N3"]), _x(c))
    assert (lk.kind, lk.defines) == ("calls", "S1")
    assert lk.text == "calls `a`, changed in S1" and lk.facts == ["N2", "N1", "N3"]


def test_stories_sharing_only_a_file_or_a_cl_are_weakly_linked_without_direction():
    c = _world([_edit("p", "src/a.c"), _edit("q", "src/a.c"), _edit("r", "lib/r.c")])
    links = story_links(_set(["N1"], ["N2"], ["N3"]), _x(c))
    got = {(lk.a, lk.b): (lk.strength, lk.kind, lk.defines, lk.text, lk.facts) for lk in links}
    assert got == {("S1", "S2"): ("weak", "file", None, "both edit `src/a.c`", ["src/a.c"]),
                   ("S1", "S3"): ("weak", "cl", None, "both arrive in CL 1", ["CL 1"]),
                   ("S2", "S3"): ("weak", "cl", None, "both arrive in CL 1", ["CL 1"])}


def test_only_a_storys_own_changed_code_links_it_not_the_unchanged_code_its_flows_pass_through():
    c = _world([_edit("send", "drv/uart.c"), _edit("init", "drv/init.c"), _edit("main", "app/main.c")],
               calls=[("main", "send")])
    ss = _set(["N1"], ["N2"])
    ss.node_story["N3"] = "S2"                       # `main` is on a flow of S2
    (lk,) = story_links(ss, _x(c))
    assert lk.kind == "cl"


def test_a_removed_call_is_not_a_link():
    c = _world([_edit("send", "drv/uart.c"), _edit("write", "svc/log.c")], calls=[("write", "send")])
    c.impact.edges[0].status = "removed"
    ss = _set(["N1"], ["N2"], cls={"S1": [1], "S2": [2]})
    assert story_links(ss, _x(c)) == []


# ---- §4.2 threads, §4.4 order within a thread
def _chain():
    """S1 `send` is called by S2 `write`, which writes Log::n that S3 `flush` reads; S4 is apart; S5 is tests."""
    c = _world([_edit("send", "drv/uart.c"), _edit("write", "svc/log.c"), _edit("flush", "svc/flush.c"),
                _edit("lonely", "app/x.c"), _edit("test_send", "tests/t.c")],
               calls=[("write", "send"), ("test_send", "send")],
               fields=[("write", "Log", "n", "write", "added"), ("flush", "Log", "n", "read", "unchanged")])
    return c, _set(["N3"], ["N2"], ["N1"], ["N4"], ["N5"], kinds={"S5": "tests"})


def test_strongly_linked_stories_form_a_thread_in_defines_before_uses_order_with_reasons():
    c, ss = _chain()
    threads, reasons = build_threads(ss, story_links(ss, _x(c)), _x(c))
    assert [(t.id, t.stories) for t in threads] == [("T1", ["S3", "S2", "S1"]), ("T2", ["S4"])]
    assert reasons == {"S2": "← calls 1", "S1": "← uses 2"}


def test_tests_stories_never_join_a_thread():
    c, ss = _chain()
    threads, _ = build_threads(ss, story_links(ss, _x(c)), _x(c))
    assert all("S5" not in t.stories for t in threads)


def test_threads_are_ordered_by_open_hazards_then_open_checks_then_size():
    c, ss = _chain()
    links, x = story_links(ss, _x(c)), _x(c)
    threads, _ = build_threads(ss, links, x, open_counts={"S4": (1, 1)})
    assert [t.stories for t in threads] == [["S4"], ["S3", "S2", "S1"]]
    threads, _ = build_threads(ss, links, x, open_counts={"S4": (0, 2), "S1": (0, 1)})
    assert [t.stories for t in threads] == [["S4"], ["S3", "S2", "S1"]]


def test_a_thread_gets_a_fixed_name_from_its_defining_storys_main_function_and_folder():
    c, ss = _chain()
    threads, _ = build_threads(ss, story_links(ss, _x(c)), _x(c))
    t = threads[0]
    assert (t.name, t.purpose, t.text_source, t.cls) == ("`send` in drv", "does 3", "template", [1])
    assert threads[1].name == "`lonely` in app"


def test_a_cycle_of_definitions_still_orders_every_story_and_prefers_the_link_a_story_uses():
    c = _world([_edit("a", "x/a.c"), _edit("b", "y/b.c"), _edit("c", "z/c.c")], calls=[("a", "b"), ("b", "c"), ("c", "a")])
    ss = _set(["N1"], ["N2"], ["N3"])
    threads, reasons = build_threads(ss, story_links(ss, _x(c)), _x(c))
    assert [t.stories for t in threads] == [["S1", "S3", "S2"]]
    assert reasons == {"S3": "← calls 1", "S2": "← calls 2"}


def test_a_story_whose_only_links_are_to_later_stories_points_forward():
    c = _world([_edit("a", "x/a.c"), _edit("b", "y/b.c"), _edit("c", "z/c.c")], calls=[("c", "a"), ("c", "b")])
    ss = _set(["N1"], ["N2"], ["N3"])
    _, reasons = build_threads(ss, story_links(ss, _x(c)), _x(c))
    assert reasons == {"S2": "→ called by 3", "S3": "← calls 1"}


def test_cl_links_name_each_shared_changelist():
    c = _world([_edit("p", "src/a.c"), _edit("q", "lib/b.c")])
    (lk,) = story_links(_set(["N1"], ["N2"], cls={"S1": [11, 12], "S2": [11, 12]}), _x(c))
    assert lk.text == "both arrive in CL 11 and CL 12" and lk.facts == ["CL 11", "CL 12"]


# ---- §4.3 thread connections
def _threads(*groups):
    """One thread per group of story ids."""
    return [Thread(id=f"T{i}", name=f"t{i}", purpose="", stories=list(g)) for i, g in enumerate(groups, 1)]


def _conn(conns, a, b):
    return next(k for k in conns if {k.a, k.b} == {a, b})


def test_threads_whose_changes_share_a_caller_within_three_hops_meet_there_preferring_an_entry_point():
    c = _world([_edit("send", "drv/uart.c"), _edit("init", "drv/init.c"), _same("helper", "app/h.c"),
                _same("main", "app/main.c")],
               calls=[("helper", "send"), ("helper", "init"), ("main", "helper")])
    ss = _set(["N1"], ["N2"], cls={"S1": [1], "S2": [2]})
    k = _conn(connections(_threads(["S1"], ["S2"]), ss, _x(c)), "T1", "T2")
    assert (k.kind, k.text, k.facts, k.shown) == ("caller", "both run inside `main`", ["N4", "N1", "N2"], True)
    c.cfg.entrypoint_patterns = []
    k = _conn(connections(_threads(["S1"], ["S2"]), ss, _x(c)), "T1", "T2")
    assert k.text == "both run inside `helper`"


def test_a_caller_four_hops_away_is_not_shared():
    c = _world([_edit("send", "drv/uart.c"), _edit("init", "drv/init.c"), _same("a", "x/a.c"), _same("b", "x/b.c"),
                _same("cc", "x/c.c"), _same("main", "app/main.c")],
               calls=[("a", "send"), ("b", "a"), ("cc", "b"), ("main", "cc"), ("main", "init")])
    ss = _set(["N1"], ["N2"], cls={"S1": [1], "S2": [2]})
    k = _conn(connections(_threads(["S1"], ["S2"]), ss, _x(c)), "T1", "T2")
    assert k.kind != "caller"
    c.impact.edges.append(c.impact.edges[0].model_copy(update={"id": "E9", "src": "N6", "dst": "N3"}))   # main → a too
    k = _conn(connections(_threads(["S1"], ["S2"]), ss, _x(c)), "T1", "T2")
    assert (k.kind, k.facts) == ("caller", ["N6", "N1", "N2"])


def test_threads_using_one_struct_share_vocabulary():
    c = _world([_edit("cfg", "drv/a.c"), _edit("rep", "svc/b.c")],
               fields=[("cfg", "Uart", "baud", "write", "unchanged"), ("rep", "Uart", "errors", "read", "unchanged")])
    ss = _set(["N1"], ["N2"], cls={"S1": [1], "S2": [2]})
    k = _conn(connections(_threads(["S1"], ["S2"]), ss, _x(c)), "T1", "T2")
    assert (k.kind, k.text, k.facts) == ("vocabulary", "both use `struct Uart`", ["N3", "N4"])


def test_threads_using_a_changed_macro_or_including_a_changed_header_share_vocabulary():
    from codetortoise.diffmap import TypeChange
    from codetortoise.vcs.model import FileChange
    c = _world([("cfg", "drv/a.c", ["a = 0;"], ["a = UART_MAX;"]), ("rep", "svc/b.c", ["b = 0;"], ["b = UART_MAX + 1;"])])
    c.dm.types.append(TypeChange(file="/w/drv/uart.h", depot="//d/w/drv/uart.h", name="UART_MAX", kind="macro_changed"))
    ss = _set(["N1"], ["N2"], cls={"S1": [1], "S2": [2]})
    k = _conn(connections(_threads(["S1"], ["S2"]), ss, _x(c)), "T1", "T2")
    assert (k.kind, k.text, k.facts) == ("vocabulary", "both use `UART_MAX`", ["drv/uart.h"])
    c = _world([_edit("cfg", "drv/a.c"), _edit("rep", "svc/b.c")])
    for f in c.cs.files:
        f.after = '#include "uart.h"\n' + f.after
    c.cs.files.append(FileChange(depot="//d/w/drv/uart.h", local="/w/drv/uart.h", action="edit", before="\n",
                                 after="#define UART_MAX 4\n"))
    k = _conn(connections(_threads(["S1"], ["S2"]), ss, _x(c)), "T1", "T2")
    assert (k.kind, k.text, k.facts) == ("vocabulary", "both include `drv/uart.h`", ["drv/uart.h"])


def test_threads_built_only_for_one_target_of_several_or_under_one_condition_share_it():
    c = _world([_edit("a", "x/a.c"), _edit("b", "y/b.c"), _edit("h", "z/h.c")])
    ss = _set(["N1"], ["N2"], ["N3"], cls={"S1": [1], "S2": [2], "S3": [3]})
    for s, t in zip(ss.stories, (["fw"], ["fw"], ["host"]), strict=True):
        s.targets = t
    conns = connections(_threads(["S1"], ["S2"], ["S3"]), ss, _x(c))
    assert (_conn(conns, "T1", "T2").kind, _conn(conns, "T1", "T2").text) == ("condition", "both build only for `fw`")
    c = _world([_edit("a", "x/a.c"), _edit("b", "y/b.c")])
    for f in c.cs.files:
        f.after = "#ifdef CONFIG_WIN\n" + f.after + "#endif\n"
    ss = _set(["N1"], ["N2"], cls={"S1": [1], "S2": [2]})
    k = _conn(connections(_threads(["S1"], ["S2"]), ss, _x(c)), "T1", "T2")
    assert (k.kind, k.text, k.facts) == ("condition", "both sit under `#if defined(CONFIG_WIN)`", ["x/a.c", "y/b.c"])


def test_threads_alone_in_a_folder_share_the_place_and_otherwise_only_their_bundle():
    c = _world([_edit("a", "src/util/win32/a.c"), _edit("b", "src/util/win32/b.c"), _edit("c", "src/util/c.c"),
                _edit("d", "lib/d.c")])
    _in_cls(c, {"src/util/win32/a.c": 11, "src/util/win32/b.c": 11, "src/util/c.c": 11, "lib/d.c": 12})
    c.cs.cls[1].user = c.cs.cls[0].user = "ana"
    ss = _set(["N1"], ["N2"], ["N3"], ["N4"], cls={"S1": [11], "S2": [11], "S3": [11], "S4": [12]})
    conns = connections(_threads(["S1"], ["S2"], ["S3"], ["S4"]), ss, _x(c))
    assert (_conn(conns, "T1", "T2").kind, _conn(conns, "T1", "T2").text) == ("place", "both live under `src/util/win32`")
    assert _conn(conns, "T1", "T3").text == "nothing besides arriving in CL 11"      # src/util holds T2's files too
    assert (_conn(conns, "T1", "T4").kind, _conn(conns, "T1", "T4").text) == ("bundled", "nothing besides their author ana")
    c.cs.cls[1].user = "bo"
    conns = connections(_threads(["S1"], ["S2"], ["S3"], ["S4"]), ss, _x(c))
    assert _conn(conns, "T1", "T4").text == "nothing besides arriving in this review"
    ss.stories[3].cls = [11, 12]
    conns = connections(_threads(["S1"], ["S2"], ["S3"], ["S4"]), ss, _x(c))
    assert _conn(conns, "T1", "T4").text == "nothing besides arriving in CL 11"


def test_a_lone_threads_arc_goes_to_a_thread_sharing_its_cl_when_folders_tie():
    c = _world([_edit("a", "p/a.c"), _edit("b", "q/b.c"), _edit("c", "r/c.c")])
    ss = _set(["N1"], ["N2"], ["N3"], cls={"S1": [1], "S2": [2], "S3": [2]})
    conns = connections(_threads(["S1"], ["S2"], ["S3"]), ss, _x(c))
    assert sorted((k.a, k.b) for k in conns if k.shown) == [("T1", "T2"), ("T2", "T3")]


def test_only_pairs_not_already_joined_by_as_strong_a_connection_are_shown_and_a_lone_thread_gets_one_bundled_arc():
    c = _world([_edit("a", "src/a.c"), _edit("b", "src/k/b.c"), _edit("c", "src/k/c.c"), _edit("d", "src/k/d/d.c"),
                _same("main", "app/main.c")],
               calls=[("main", "a"), ("main", "b"), ("main", "c")])
    ss = _set(["N1"], ["N2"], ["N3"], ["N4"], cls={"S1": [1], "S2": [2], "S3": [3], "S4": [4]})
    conns = connections(_threads(["S1"], ["S2"], ["S3"], ["S4"]), ss, _x(c))
    shown = sorted((k.a, k.b, k.kind) for k in conns if k.shown)
    assert shown == [("T1", "T2", "caller"), ("T1", "T3", "caller"), ("T2", "T4", "bundled")]
    assert len(conns) == 6


# ---- §8.1 contract rows
def _sig(c, name, before=None, after=None, returns=None, names=None):
    """Give `name` a signature (before / after side) and, after, return values."""
    for fx, sig in ((c.before[0], before), (c.after[0], after)):
        f = next(f for f in fx.functions if f.name == name)
        if sig:
            f.signature = sig
    if returns:
        b, a = returns
        next(f for f in c.before[0].functions if f.name == name).returns = b
        fa = next(f for f in c.after[0].functions if f.name == name)
        fa.returns, fa.return_names = a, names or {}


def test_a_signature_row_marks_the_part_that_differs():
    c = _world([_edit("send", "drv/uart.c")])
    _sig(c, "send", "int send(int len)", "int send(unsigned len)")
    (row,) = contract_rows(_set(["N1"]).stories[0], _x(c))
    assert (row.kind, row.node, row.before, row.after, row.mark) == ("signature", "N1", "int send(int len)",
                                                                     "int send(unsigned len)", [9, 17])
    assert row.text == "`send`: `int` → `unsigned`"
    _sig(c, "send", "int send(int, int)", "int send(int, unsigned int)")
    assert contract_rows(_set(["N1"]).stories[0], _x(c))[0].text == "`send`: gained `unsigned`"


def test_the_same_signature_edit_in_two_functions_is_one_repeated_row():
    c = _world([_edit("a", "x/a.c"), _edit("b", "x/b.c"), _edit("solo", "x/c.c")])
    _sig(c, "a", "void a(int x)", "void a(int x, const opts *o)")
    _sig(c, "b", "void b(char *s)", "void b(char *s, const opts *o)")
    _sig(c, "solo", "void solo(void)", "int solo(void)")
    rows = contract_rows(_set(["N1", "N2", "N3"]).stories[0], _x(c))
    assert [(r.kind, r.text, r.nodes) for r in rows] == [
        ("repeated", "2 signatures gained `const opts *o`", ["N1", "N2"]),
        ("signature", "`solo`: `void` → `int`", ["N3"])]


def test_return_values_fields_and_body_only_changes_each_get_a_row():
    c = _world([_edit("send", "drv/uart.c"), _edit("config", "drv/cfg.c"), _edit("p", "x/p.c"), _edit("q", "x/q.c")],
               fields=[("config", "Uart", "errors", "write", "added")])
    _sig(c, "send", returns=(["0"], ["0", "-2"]), names={"-2": "UART_EBUSY"})
    c.impact.edges.append(c.impact.edges[0].model_copy(update={"id": "E9", "status": "removed", "dst": "N6"}))
    c.impact.nodes["N6"] = c.impact.nodes["N5"].model_copy(update={"id": "N6", "key": "field:c:@S@Uart@FI@old",
                                                                    "label": "Uart::old"})
    rows = contract_rows(_set(["N1", "N2", "N3", "N4"]).stories[0], _x(c))
    assert [(r.kind, r.text, r.added, r.removed, r.nodes) for r in rows] == [
        ("returns", "`send` can now return UART_EBUSY (-2)", ["UART_EBUSY (-2)"], [], ["N1"]),
        ("fields", "`config` now writes `Uart::errors`; no longer writes `Uart::old`", ["Uart::errors"], ["Uart::old"],
         ["N2"]),
        ("body", "2 functions changed only inside the body", [], [], ["N3", "N4"])]


def test_a_mechanical_story_is_one_repeated_row_and_added_or_removed_functions_say_so():
    from test_stories import _mech

    from codetortoise.stories import build_stories
    c = _world([_mech("free_a", "src/a.c"), _mech("free_b", "src/b.c", var="b"), ("fresh", "src/n.c", None, ["x = 1;"])])
    ss, _ = build_stories(c)
    m = next(s for s in ss.stories if s.kind == "mechanical")
    assert [(r.kind, r.text, r.nodes) for r in contract_rows(m, _x(c))] == [
        ("repeated", "`git_vector_free` → `git_vector_dispose` at 2 sites", ["N1", "N2"])]
    (row,) = contract_rows(_set(["N3"]).stories[0], _x(c))
    assert (row.kind, row.text, row.before, row.after) == ("signature", "`fresh` added", "", "void fresh(void)")


# ---- §6.1 where
def test_where_lists_each_file_and_its_functions_with_edit_size_and_cl():
    c = _world([_edit("a", "drv/uart.c"), ("b", "drv/uart.c", ["x;"], ["y;", "z;"]), _edit("c", "svc/log.c")])
    _in_cls(c, {"drv/uart.c": 11, "svc/log.c": 12})
    got = where(_set(["N1", "N2", "N3"]).stories[0], _x(c))
    assert [(f.path, f.depot, [(fn.label, fn.add, fn.rem, fn.cl, fn.line) for fn in f.functions]) for f in got] == [
        ("drv/uart.c", "//d/w/drv/uart.c", [("a", 1, 0, 11, 1), ("b", 2, 1, 11, 6)]),
        ("svc/log.c", "//d/w/svc/log.c", [("c", 1, 0, 12, 1)])]


# ---- a story of declarations only (§6.1, §8.1)
def _declarations(c):
    """inc/w.h's changed LIMIT and Widget, one declarations piece P1 holding them."""
    h = f"{W}/inc/w.h"
    c.cs.files.append(FileChange(depot="//d" + h, local=h, action="edit", before="struct Widget { int a; int b; };\n",
                                 after="#define LIMIT 8\n\nstruct Widget { int a; int c; };\n"))
    c.dm.types += [TypeChange(file=h, depot="//d" + h, name="Widget", kind="type_changed", line=3,
                              before="struct Widget { int a; int b; }", after="struct Widget { int a; int c; }",
                              fields_added=["c"], fields_removed=["b"]),
                   TypeChange(file=h, depot="//d" + h, name="LIMIT", kind="macro_added", line=1, after="#define LIMIT 8")]
    return PieceSet(pieces=[Piece(id="P1", kind="declarations", targets=["unknown"], files=[h], names=["LIMIT", "Widget"])])


def test_a_story_of_declarations_only_shows_them_under_before_after_and_where():
    c = _world([_edit("alpha", "src/a.c")])
    ps = _declarations(c)
    story = Story(id="S1", kind="other", title="t", summary="s", nodes=[], pieces=["P1"], cls=[1])
    x = _x(c)
    assert [(r.kind, r.text, r.before, r.after, r.added, r.removed) for r in contract_rows(story, x, ps)] == [
        ("declaration", "`LIMIT` macro added", "", "#define LIMIT 8", [], []),
        ("declaration", "`Widget` now has `c`; no longer has `b`", "struct Widget { int a; int b; }",
         "struct Widget { int a; int c; }", ["c"], ["b"])]
    (wf,) = where(story, x, ps)
    assert (wf.path, wf.depot, wf.functions, [(d.name, d.line) for d in wf.decls]) == (
        "inc/w.h", "//d/w/inc/w.h", [], [("LIMIT", 1), ("Widget", 3)])


def test_a_declaration_row_says_what_happened_shows_short_texts_only_and_a_story_lists_only_its_own_pieces():
    c = _world([_edit("alpha", "src/a.c")])
    h, o = f"{W}/inc/w.h", f"{W}/inc/other.h"
    big = "struct Widget { " + "int a; " * 50 + "}"                      # 366 characters
    c.dm.types += [TypeChange(file=h, depot="//d" + h, name="Widget", kind="type_changed", line=5, before=big, after=big + " ;"),
                   TypeChange(file=h, depot="//d" + h, name="alpha", kind="decl_removed", line=4, before="int alpha(void);"),
                   TypeChange(file=h, depot="//d" + h, name="Mode", kind="type_added", line=3, after="enum Mode { MODE_A }"),
                   TypeChange(file=h, depot="//d" + h, name="LIMIT", kind="macro_changed", line=1,
                              before="#define LIMIT 4", after="#define LIMIT 8"),
                   TypeChange(file=o, depot="//d" + o, name="OPT_A", kind="macro_added", line=1, after="#define OPT_A 1")]
    ps = PieceSet(pieces=[Piece(id="P1", kind="declarations", targets=["unknown"], files=[h],
                                names=["Widget", "alpha", "Mode", "LIMIT"]),
                          Piece(id="P2", kind="declarations", targets=["unknown"], files=[o], names=["OPT_A"])])
    story = Story(id="S1", kind="other", title="t", summary="s", nodes=[], pieces=["P1"], cls=[1])
    rows = contract_rows(story, _x(c), ps)
    assert [(r.text, r.before, r.after, r.mark) for r in rows] == [
        ("`LIMIT` macro changed", "#define LIMIT 4", "#define LIMIT 8", [14, 15]),          # by line: 1, 3, 4, 5
        ("`Mode` added", "", "enum Mode { MODE_A }", []),
        ("`alpha` declaration removed", "int alpha(void);", "", []),
        ("`Widget` changed", "", "", [])]                                                   # too long: the sentence only
    (wf,) = where(story, _x(c), ps)
    assert (wf.path, [(d.name, d.line) for d in wf.decls]) == ("inc/w.h", [("LIMIT", 1), ("Mode", 3), ("alpha", 4), ("Widget", 5)])


def test_a_declaration_row_names_at_most_five_fields_per_side_counts_the_rest_and_still_lists_them_all():
    c = _world([_edit("alpha", "src/a.c")])
    h = f"{W}/inc/w.h"
    now, gone = [f"MODE_{i}" for i in range(2000)], [f"OPT_{i}" for i in range(6)]
    c.dm.types += [TypeChange(file=h, depot="//d" + h, name="Mode", kind="type_changed", line=1,
                              fields_added=now, fields_removed=gone),
                   TypeChange(file=h, depot="//d" + h, name="Widget", kind="type_changed", line=9,
                              fields_added=now[:5], fields_removed=gone[:1])]
    ps = PieceSet(pieces=[Piece(id="P1", kind="declarations", targets=["unknown"], files=[h], names=["Mode", "Widget"])])
    story = Story(id="S1", kind="other", title="t", summary="s", nodes=[], pieces=["P1"], cls=[1])
    mode, widget = contract_rows(story, _x(c), ps)
    assert mode.text == ("`Mode` now has `MODE_0`, `MODE_1`, `MODE_2`, `MODE_3`, `MODE_4` and 1,995 more; "
                         "no longer has `OPT_0`, `OPT_1`, `OPT_2`, `OPT_3`, `OPT_4` and 1 more")
    assert (mode.added, mode.removed) == (now, gone)
    assert widget.text == "`Widget` now has `MODE_0`, `MODE_1`, `MODE_2`, `MODE_3`, `MODE_4`; no longer has `OPT_0`"


def test_a_changed_declaration_with_one_text_missing_shows_neither_rather_than_half_a_pair():
    c = _world([_edit("alpha", "src/a.c")])
    h = f"{W}/inc/w.h"
    c.dm.types += [TypeChange(file=h, depot="//d" + h, name="Widget", kind="type_changed", line=1,
                              after="struct Widget { int a; }"),            # its old text was over the cap
                   TypeChange(file=h, depot="//d" + h, name="Mode", kind="type_added", line=2, after="enum Mode { MODE_A }")]
    ps = PieceSet(pieces=[Piece(id="P1", kind="declarations", targets=["unknown"], files=[h], names=["Widget", "Mode"])])
    story = Story(id="S1", kind="other", title="t", summary="s", nodes=[], pieces=["P1"], cls=[1])
    assert [(r.text, r.before, r.after) for r in contract_rows(story, _x(c), ps)] == [
        ("`Widget` changed", "", ""), ("`Mode` added", "", "enum Mode { MODE_A }")]


def test_a_story_with_functions_keeps_declaration_pieces_out_of_before_after_and_where():
    c = _world([_edit("alpha", "src/a.c")])
    ps = _declarations(c)
    story = Story(id="S1", kind="other", title="t", summary="s", nodes=["N1"], pieces=["P1"], cls=[1])
    x = _x(c)
    assert all(r.kind != "declaration" for r in contract_rows(story, x, ps))
    assert [(f.path, f.decls) for f in where(story, x, ps)] == [("src/a.c", [])]


def test_a_header_two_cls_edit_has_both_in_its_where_file_and_its_rewrite_goes_to_the_story_holding_it():
    from codetortoise.vcs.model import ClMeta, PerClText
    c = _world([_edit("alpha", "src/a.c")])
    _in_cls(c, {"src/a.c": 101})
    h = f"{W}/inc/w.h"
    base = "struct Widget { int a; };\n"
    mid = "#define LIMIT 8\nstruct Widget { int a; int b; };\n"                    # CL 101
    end = "#define LIMIT 8\nstruct Widget { int a; int c; };\n"                    # CL 102 rewrites CL 101's struct line
    c.cs.files.append(FileChange(depot="//d" + h, local=h, action="edit", before=base, after=end,
                                 per_cl=[PerClText(cl=101, before=base, after=mid), PerClText(cl=102, before=mid, after=end)]))
    c.cs.cls.append(ClMeta(cl=102, status="pending"))
    c.dm.types += [TypeChange(file=h, depot="//d" + h, name="LIMIT", kind="macro_added", line=1, after="#define LIMIT 8"),
                   TypeChange(file=h, depot="//d" + h, name="Widget", kind="type_changed", line=2,
                              before="struct Widget { int a; }", after="struct Widget { int a; int c; }", fields_added=["c"])]
    ps = PieceSet(pieces=[Piece(id="P1", kind="declarations", targets=["unknown"], cl=101, files=[h], names=["LIMIT"]),
                          Piece(id="P2", kind="declarations", targets=["unknown"], cl=102, files=[h], names=["Widget"])])
    ss = StorySet(summary="", node_story={"N1": "S1"}, stories=[
        Story(id="S1", kind="other", title="t", summary="s", nodes=["N1"], cls=[101]),
        Story(id="S2", kind="other", title="t", summary="s", nodes=[], pieces=["P1", "P2"], cls=[101, 102])])
    _, per = build_reading(ss, c, pieces=ps)
    (wf,) = per["S2"].where
    assert (wf.path, wf.cls, [d.name for d in wf.decls]) == ("inc/w.h", [101, 102], ["LIMIT", "Widget"])
    assert per["S2"].cl_order == [101, 102]
    assert [(r.by, r.of, r.function, r.file) for r in per["S2"].rewrites] == [(102, 101, None, "//d" + h)]
    assert per["S1"].rewrites == []


def test_blobs_stored_before_this_change_still_load():
    from codetortoise.diffmap import DiffMap
    from codetortoise.tu_select import TuSelection
    dm = DiffMap.model_validate({"functions": [{"file": "/w/a.c", "depot": "//d/a.c", "qualname": "a", "name": "a",
                                                "kind": "added"}],
                                 "types": [{"file": "/w/a.h", "depot": "//d/a.h", "name": "W", "kind": "type_changed"}],
                                 "changed_files": ["/w/a.c"]})
    assert dm.flattened == [] and not dm.functions[0].misread
    assert (dm.types[0].line, dm.types[0].before, dm.types[0].after, dm.types[0].fields_added) == (None, "", "", [])
    assert TuSelection.model_validate({"selected": ["/w/a.c"]}).ts_only == []
    assert WhereFile.model_validate({"path": "a.c", "functions": []}).decls == []


# ---- §8.2 call paths
def test_every_caller_chain_up_to_an_entry_point_is_a_call_path_long_ones_folded_flows_first():
    from codetortoise.board import Flow
    c = _world([_edit("send", "drv/uart.c"), _same("low", "a/l.c"), _same("mid", "a/m.c"), _same("app", "a/a.c"),
                _same("main", "a/main.c"), _same("other", "b/o.c")],
               calls=[("low", "send"), ("mid", "low"), ("app", "mid"), ("main", "app"), ("other", "send")])
    _sig(c, "send", "int send(int len)", "int send(unsigned len)")
    fl = Flow(id="FL1", path=["N6", "N1"], tag="contract", lands="N6", severity="medium", text="", what="",
              effect="Arguments other passes to send are converted.", check="")
    story = _set(["N1"]).stories[0]
    story.flows = ["FL1"]
    paths = call_paths(story, _x(c), [fl])
    assert [(p.steps, p.kind, p.entry, p.hidden, p.text, p.flow) for p in paths] == [
        (["N6", "N1"], "contract", None, [], "Arguments other passes to send are converted.", "FL1"),
        (["N5", "N4", "N3", "N2", "N1"], "call", "N5", ["N4", "N3"], "calls `send`, whose signature changed", None)]
    assert paths[1].labels == ["main", "app", "mid", "low", "send"]


def test_call_paths_are_not_capped():
    fns = [_edit("send", "drv/uart.c")] + [_same(f"c{i}", f"k/c{i}.c") for i in range(30)]
    c = _world(fns, calls=[(f"c{i}", "send") for i in range(30)])
    paths = call_paths(_set(["N1"]).stories[0], _x(c), [])
    assert len(paths) == 30 and paths[0].text == "calls `send`, whose body changed"



def test_callers_that_share_a_caller_each_get_a_path_through_them():
    fns = [_edit("send", "drv/uart.c"), _same("main", "app/main.c")] + [_same(f"c{i}", f"k/c{i}.c") for i in (1, 2, 3)]
    c = _world(fns, calls=[(f"c{i}", "send") for i in (1, 2, 3)] + [("main", f"c{i}") for i in (1, 2, 3)])
    paths = call_paths(_set(["N1"]).stories[0], _x(c), [])
    assert [p.labels for p in paths] == [["main", "c1", "send"], ["main", "c2", "send"], ["main", "c3", "send"]]


def test_a_caller_whose_own_caller_was_reached_another_way_still_climbs_to_it():
    fns = [_edit("send", "drv/uart.c"), _same("main", "app/main.c"), _same("init", "drv/init.c"),
           _same("put", "drv/put.c"), _same("flush", "svc/flush.c")]
    c = _world(fns, calls=[("init", "send"), ("main", "init"), ("put", "send"), ("flush", "put"), ("main", "flush")])
    paths = call_paths(_set(["N1"]).stories[0], _x(c), [])
    assert [p.labels for p in paths] == [["main", "init", "send"], ["main", "flush", "put", "send"]]

# ---- §7 To check
def _f(fid, kind="contract", severity="medium", nodes=("N1",), verdict=None, reason=None, source=None, title=None):
    from codetortoise.detectors.base import Finding
    return Finding(id=fid, kind=kind, severity=severity, title=title or f"{kind} {fid}", summary="s", nodes=list(nodes),
                   verdict=verdict, verdict_reason=reason, verdict_source=source)


def _checks(c, ss, threads=None, conns=(), **kw):
    threads = threads or [Thread(id="T1", name="t", purpose="", stories=[s.id for s in ss.stories])]
    return build_checks(ss, threads, list(conns), _x(c), **kw)


def _rows(checks):
    return [(k.kind, k.story, k.path, k.line, k.function, k.text) for k in checks]


def test_hazards_and_confirms_come_from_verdicts_and_no_hazard_findings_are_set_aside():
    c = _world([_edit("send", "drv/uart.c")])
    ss = _set(["N1"])
    ss.finding_story = {"F1": "S1", "F2": "S1", "F3": "S1"}
    c.findings = [_f("F1", verdict="hazard", reason="drops data", source="tier1"),
                  _f("F2", verdict="needs_review", reason="check the lock", source="tier1"),
                  _f("F3", verdict="no_hazard", reason="fine", source="tier1")]
    open_, cleared = _checks(c, ss)
    assert _rows(open_) == [("hazard", "S1", "drv/uart.c", 1, "send", "drops data"),
                            ("confirm", "S1", "drv/uart.c", 1, "send", "check the lock")]
    assert [(k.kind, k.text, k.finding) for k in cleared] == [("cleared", "fine", "F3")]
    assert open_[0].key == "hazard|drv/uart.c|send|send|contract:contract F1" and open_[0].thread == "T1"


def test_without_verdicts_high_and_medium_findings_are_confirm_rows_except_header_fan_out():
    c = _world([_edit("send", "drv/uart.c")])
    ss = _set(["N1"])
    ss.finding_story = {"F1": "S1", "F2": "S1", "F3": "S1"}
    c.findings = [_f("F1", severity="high", title="send: signature changed"), _f("F2", severity="low"),
                  _f("F3", kind="header_fanout", severity="high")]
    open_, _ = _checks(c, ss)
    assert _rows(open_) == [("confirm", "S1", "drv/uart.c", 1, "send", "send: signature changed")]


def test_a_check_reads_its_finding_tidied():
    c = _world([_edit("send", "drv/uart.c")])
    ss = _set(["N1"])
    ss.finding_story = {"F1": "S1"}
    c.findings = [_f("F1", severity="medium", title="send: new return value(s) -2")]
    open_, _ = _checks(c, ss)
    assert [k.text for k in open_] == ["send: new return value -2"]


def test_a_finding_without_a_function_is_a_check_that_names_no_changed_function():
    c = _world([_edit("send", "drv/uart.c")])
    ss = _set(["N1"])
    ss.finding_story = {"F1": "S1", "F2": "S1"}
    c.findings = [_f("F1", nodes=("N1",), verdict="hazard", reason="drops data", source="tier1"),
                  _f("F2", nodes=(), verdict="needs_review", reason="check the build", source="tier1")]
    open_, _ = _checks(c, ss)
    assert [(k.kind, k.related) for k in open_] == [("hazard", "N1"), ("confirm", None)]
    assert open_[1].model_dump()["related"] is None


def _caller_world(**kw):
    """`send` (S1) changed its signature; `log` and `flush` call it, `log` is changed too (S2)."""
    c = _world([_edit("send", "drv/uart.c"), _edit("log", "svc/log.c"), _same("flush", "svc/flush.c")],
               calls=[("log", "send"), ("flush", "send")])
    _sig(c, "send", "int send(int len)", "int send(unsigned len)", **kw)
    return c, _set(["N1"], ["N2"])


def test_an_unchanged_caller_of_a_changed_signature_is_a_caller_not_updated_with_its_source_line():
    c, ss = _caller_world()
    open_, _ = _checks(c, ss)
    assert _rows(open_) == [("caller", "S1", "svc/flush.c", 3, "flush",
                             "`flush` calls `send` and was not updated for its new signature")]
    assert open_[0].source_line == "b = 0;" and open_[0].node == "N3"
    assert open_[0].key == "caller|svc/flush.c|flush|send"


def test_a_call_site_built_only_for_another_target_or_outside_every_compile_database_says_so():
    c, ss = _caller_world()
    targets = {"/w/drv/uart.c": ["fw"], "/w/svc/log.c": ["fw"], "/w/svc/flush.c": ["host"]}
    open_, _ = _checks(c, ss, targets=targets)
    assert [(k.kind, k.text) for k in open_] == [("target", "`flush` calls `send` but is built only for `host`")]
    del targets["/w/svc/flush.c"]
    open_, _ = _checks(c, ss, targets=targets)
    assert [(k.kind, k.text) for k in open_] == [
        ("unanalysed", "`flush` calls `send` from a file outside every compile database")]


def test_a_caller_ignoring_or_comparing_only_old_values_of_a_new_return_value_is_result_handled_the_old_way():
    c = _world([_edit("send", "drv/uart.c"), _same("a", "x/a.c"), _same("b", "x/b.c"), _same("ok", "x/c.c")],
               calls=[("a", "send"), ("b", "send"), ("ok", "send")])
    _sig(c, "send", returns=(["0"], ["0", "-2"]))
    calls = {e.caller: e for e in c.after[0].calls}
    calls["c:@F@a"].result_used = False
    calls["c:@F@b"].compared = ["==0"]
    calls["c:@F@ok"].compared = ["!=0"]
    open_, _ = _checks(c, _set(["N1"]))
    assert [(k.kind, k.function, k.text) for k in open_] == [
        ("result", "a", "`a` ignores the result of `send`, which can now return -2"),
        ("result", "b", "`b` compares the result of `send` only with 0; it can now return -2")]


def test_an_unchanged_reader_of_a_field_the_change_now_writes_is_listed_at_its_access():
    c = _world([_edit("config", "drv/cfg.c"), _same("report", "svc/rep.c"), _edit("dump", "svc/dump.c")],
               fields=[("config", "Uart", "errors", "write", "added"), ("report", "Uart", "errors", "read", "unchanged"),
                       ("dump", "Uart", "errors", "read", "unchanged")])
    open_, _ = _checks(c, _set(["N1"], ["N3"]))
    assert _rows(open_) == [("reader", "S1", "svc/rep.c", 3, "report", "`report` reads `Uart::errors`, which `config` now writes")]
    assert open_[0].key == "reader|svc/rep.c|report|config"


def test_a_changed_function_no_test_calls_or_mentions_is_no_test_touched_only_when_the_workspace_has_tests():
    c = _world([_edit("send", "drv/uart.c"), _edit("init", "drv/init.c"), _edit("recv", "drv/recv.c"),
                ("test_it", "tests/t.c", ["x;"], ["init_hw(); recv(1);"])])
    ss = _set(["N1"], ["N2"], ["N3"], ["N4"], kinds={"S4": "tests"})
    assert [k.kind for k in _checks(c, ss)[0]] == []
    open_, _ = _checks(c, ss, has_tests=True, test_callers=lambda name: {"/w/tests/u.c"} if name == "init" else set())
    assert [(k.kind, k.function, k.text) for k in open_] == [("untested", "send", "No test calls `send`")]


def test_a_deleted_function_needs_no_test():
    """One that the parser only missed in the new version is still there (R13)."""
    c = _world([_edit("send", "drv/uart.c"), ("gone", "drv/uart.c", ["x;"], None), ("lost", "drv/uart.c", ["x;"], None)])
    next(f for f in c.dm.functions if f.name == "lost").misread = True
    open_, _ = _checks(c, _set(["N1", "N2", "N3"]), has_tests=True)
    assert sorted((k.kind, k.function) for k in open_) == [("untested", "lost"), ("untested", "send")]


def test_capped_fan_in_is_a_not_analysed_row():
    c = _world([_edit("send", "drv/uart.c")])
    c.impact.capped = {"send": 90}
    (k,), _ = _checks(c, _set(["N1"]))
    assert (k.kind, k.story, k.text) == ("unanalysed", "S1", "90 callers of `send` found by name were not checked")


def test_a_thread_connected_only_by_its_bundle_raises_ask_the_author_on_the_thread():
    c = _world([_edit("a", "x/a.c"), _edit("b", "y/b.c")])
    ss = _set(["N1"], ["N2"])
    threads = [Thread(id="T1", name="a", purpose="", stories=["S1"]), Thread(id="T2", name="b", purpose="", stories=["S2"])]
    conns = [Connection(a="T1", b="T2", kind="bundled", text="nothing besides arriving in CL 1", shown=True)]
    open_, _ = _checks(c, ss, threads=threads, conns=conns)
    assert [(k.kind, k.story, k.thread, k.text) for k in open_] == [
        ("ask", None, "T2", "Ask the author how this thread relates to the rest of the change: nothing besides arriving "
                            "in CL 1")]
    assert open_[0].key == "ask|||b"
    assert open_[0].model_dump()["related"] is None                           # no changed function behind it: sent, as null


def test_two_kinds_at_one_place_stay_two_rows_each_knowing_what_raised_it():
    c, ss = _caller_world(returns=(["0"], ["0", "-2"]))
    next(e for e in c.after[0].calls if e.caller == "c:@F@flush").result_used = False
    open_, _ = _checks(c, ss)
    assert [(k.kind, k.function) for k in open_] == [("caller", "flush"), ("result", "flush")]
    assert [(k.related, k.cause_subject) for k in open_] == [("N1", ""), ("N1", "-2")]
    dump = open_[0].model_dump()
    assert "also" not in dump and "cause_subject" not in dump and dump["related"] == "N1"   # sent: it ties a flow to its places


def test_each_kind_records_the_subject_that_makes_two_rows_one_cause():
    c = _world([_edit("config", "drv/cfg.c"), _same("report", "svc/rep.c")],
               fields=[("config", "Uart", "errors", "write", "added"), ("report", "Uart", "errors", "read", "unchanged")])
    ss = _set(["N1"])
    ss.finding_story = {"F1": "S1"}
    c.findings = [_f("F1", verdict="hazard", reason="drops data", source="tier1")]
    open_, _ = _checks(c, ss)
    assert {(k.kind, k.related, k.cause_subject) for k in open_} == {
        ("hazard", "N1", "contract:contract F1"), ("reader", "N1", "Uart::errors")}


def test_every_check_has_its_own_key_so_a_mark_on_one_call_site_or_finding_never_marks_another():
    c, ss = _caller_world()
    e = next(e for e in c.after[0].calls if e.caller == "c:@F@flush")
    c.after[0].calls.append(e.model_copy(update={"line": e.line + 1}))          # `flush` calls `send` twice
    ss.finding_story = {"F1": "S1", "F2": "S1"}
    c.findings = [_f("F1", verdict="hazard", reason="drops data", source="tier1", title="drops"),
                  _f("F2", verdict="hazard", reason="drops data", source="tier1", title="loses")]
    open_, _ = _checks(c, ss)
    keys = [k.key for k in open_]
    assert len(set(keys)) == len(keys) == 4
    first, second = (k for k in open_ if k.kind == "caller")
    assert (first.key, second.key) == ("caller|svc/flush.c|flush|send", "caller|svc/flush.c|flush|send#2")
    reading, _ = build_reading(ss, c)
    view = with_marks(reading, {first.key: {"user": "ana", "source_line": first.source_line}}, c.findings)
    assert view["marks"][first.key]["changed"] is False
    hz = next(k for k in reading.checks if k.kind == "hazard")
    view = with_marks(reading, {hz.key: {"user": "ana", "source_line": hz.source_line}}, c.findings)
    assert view["headline"]["text"] == "1 hazard"                              # the other hazard stays open


def test_a_header_included_only_by_files_of_another_target_is_a_check_across_the_change():
    from codetortoise.vcs.model import FileChange
    c = _world([_edit("send", "drv/uart.c")])
    c.cs.files.append(FileChange(depot="//d/w/drv/uart.h", local="/w/drv/uart.h", action="edit", before="\n",
                                 after="#define X 1\n"))
    targets = {"/w/drv/uart.c": ["fw"], "/w/drv/uart.h": ["fw"], "/w/host/a.c": ["host"], "/w/host/b.c": ["host"]}
    open_, _ = _checks(c, _set(["N1"]), targets=targets, includers=lambda h: {"/w/host/a.c", "/w/host/b.c", "/w/drv/uart.c"})
    assert _rows(open_) == [("target", None, "host/a.c", None, None, "`drv/uart.h` is included by 2 files built only for `host`")]
    assert open_[0].model_dump()["related"] is None                           # a header is no changed function: sent, as null


# ---- §5.4 headline, §5.2 build impact and coverage
def _k(kind, key, finding=None):
    return Check(key=key, kind=kind, text="t", finding=finding)


def test_the_headline_says_what_to_act_on_open_hazards_then_confirms_then_none():
    tier1 = [_f("F1", verdict="hazard", source="tier1")]
    rows = [_k("hazard", "h1"), _k("hazard", "h2"), _k("confirm", "c1"), _k("caller", "x")]
    assert headline(rows, set(), tier1).model_dump() == {"text": "2 hazards", "tone": "hazard", "rules_only": False}
    assert headline(rows, {"h1"}, tier1).text == "1 hazard"
    assert headline(rows, {"h1", "h2"}, tier1).model_dump() == {"text": "1 to confirm", "tone": "confirm",
                                                                "rules_only": False}
    assert headline(rows, {"h1", "h2", "c1"}, tier1).model_dump() == {"text": "No hazards found", "tone": "none",
                                                                      "rules_only": False}


def test_rules_only_the_headline_is_the_top_severity_of_open_findings_never_build_impact():
    fs = [_f("F1", severity="high"), _f("F2", severity="medium"), _f("F3", kind="header_fanout", severity="high"),
          _f("F4", severity="low")]
    rows = [_k("confirm", "a", "F1"), _k("confirm", "b", "F2")]
    assert headline(rows, set(), fs).model_dump() == {"text": "High risk", "tone": "hazard", "rules_only": True}
    assert headline(rows, {"a"}, fs).model_dump() == {"text": "Medium risk", "tone": "confirm", "rules_only": True}
    assert headline(rows, {"a", "b"}, fs).model_dump() == {"text": "Low risk", "tone": "none", "rules_only": True}
    assert headline([], set(), []).text == "No risks found"


def test_header_fan_out_findings_become_build_impact_rows():
    from codetortoise.detectors.base import Evidence
    from codetortoise.diffmap import TypeChange
    from codetortoise.impact import FanOut
    c = _world([_edit("send", "drv/uart.c")])
    c.dm.types.append(TypeChange(file="/w/inc/common.h", depot="//d/w/inc/common.h", name="LIMIT", kind="macro_changed"))
    c.impact.fanout = [FanOut(header="/w/inc/common.h", total_tus=713)]
    f = _f("F1", kind="header_fanout", severity="high", nodes=())
    f.evidence = [Evidence(text="macro changed: LIMIT", file="/w/inc/common.h")]
    c.findings = [f]
    (b,) = build_impact(_x(c))
    assert (b.header, b.text, b.files, b.finding, b.note) == ("inc/common.h", "`inc/common.h` macro change → 713 files "
                                                              "rebuild", 713, "F1", "")
    f.verdict = "no_hazard"
    assert build_impact(_x(c))[0].note == "No behaviour change found."


def test_coverage_names_parse_problems_caps_files_outside_compile_databases_drift_and_missing_tests():
    from codetortoise.vcs.model import DriftItem
    c = _world([_edit("send", "drv/uart.c")])
    c.after[0].tu.confidence, c.after[0].tu.supplemented = "degraded", 7
    c.impact.capped, c.impact.capped_fields = {"send": 140}, {"Log::buf": 1, "Stats::tx": 75}
    c.cs.drift = [DriftItem(depot="//d/w/drv/uart.c", local="/w/drv/uart.c", expected="#3", actual="#4")]
    assert coverage(_x(c), has_tests=False, outside=2) == [
        "1 file parsed with errors; tree-sitter added 7 calls or field accesses",
        "140 callers of `send` found by name were not checked (more than 50)",
        "1 function using `Log::buf` found by name was not checked (more than 50 references)",
        "75 functions using `Stats::tx` found by name were not checked (more than 50 references)",
        "2 files with callers are outside every compile database",
        "1 file in the workspace differs from the CL base",
        "No test code found in the workspace"]
    c.after[0].tu.confidence, c.after[0].tu.extractor, c.after[0].tu.supplemented = "degraded", "treesitter", 0
    c.impact.capped, c.impact.capped_fields, c.cs.drift = {}, {}, []
    assert coverage(_x(c), has_tests=True) == ["1 file read by tree-sitter only"]



def test_a_caller_in_a_file_the_build_targets_resolve_as_unknown_counts_as_outside_every_compile_database():
    c, ss = _caller_world()
    targets = {"/w/drv/uart.c": ["fw"], "/w/svc/log.c": ["fw"], "/w/svc/flush.c": ["unknown"]}
    reading, _ = build_reading(ss, c, targets=targets, has_tests=True)
    assert reading.coverage == ["1 file with callers is outside every compile database"]
    targets["/w/svc/flush.c"] = ["host"]
    reading, _ = build_reading(ss, c, targets=targets, has_tests=True)
    assert reading.coverage == []

# ---- the whole reading
def test_the_reading_puts_threads_in_order_with_checks_counted_and_each_story_its_tiles():
    c, ss = _chain()
    c.findings = [_f("F1", nodes=("N4",), verdict="hazard", reason="loses it", source="tier1")]
    ss.finding_story = {"F1": "S4"}
    reading, per = build_reading(ss, c)
    assert [(t.id, t.stories, t.open_checks) for t in reading.threads] == [("T1", ["S4"], 1),
                                                                          ("T2", ["S3", "S2", "S1"], 1)]
    assert reading.order == ["S4", "S3", "S2", "S1", "S5"]
    assert reading.reasons == {"S2": "← calls 1", "S1": "← uses 2"}
    assert reading.headline.text == "1 hazard" and not reading.rules_only
    assert [(k.kind, k.thread) for k in reading.checks] == [("hazard", "T1"), ("ask", "T2")]
    assert reading.tests.model_dump() == {"stories": ["S5"], "functions": 1, "covers": ["T2"], "untested": ["T1"]}
    assert per["S2"].place_text == "Uses what story 1 adds; story 3 builds on this."
    assert per["S3"].place_text == "Story 2 builds on this." and per["S4"].place_text == ""
    assert [k.kind for k in per["S4"].checks] == ["hazard"] and per["S1"].where[0].path == "svc/flush.c"
    assert reading.whole_source == "template"


def test_each_check_names_the_depot_file_the_side_panel_opens():
    c, ss = _caller_world()
    reading, per = build_reading(ss, c)
    assert [(k.kind, k.path, k.depot) for k in reading.checks] == [("caller", "svc/flush.c", f"//d{W}/svc/flush.c")]
    assert per["S1"].checks[0].depot == f"//d{W}/svc/flush.c"

def test_ask_the_author_does_not_move_a_thread_up_the_reading_order():
    c, ss = _chain()
    reading, _ = build_reading(ss, c)
    assert [t.stories for t in reading.threads] == [["S3", "S2", "S1"], ["S4"]]
    assert [(k.kind, k.thread) for k in reading.checks] == [("ask", "T2")]


def test_the_fixture_reads_as_threads_with_checks(fx, analysed, fx_source):
    from test_board import _ctx

    from codetortoise.paths import canon
    from codetortoise.stories import build_stories
    bctx = _ctx(analysed, fx_source)
    bctx.root = canon(str(fx.root))
    ss, det = build_stories(bctx)
    reading, per = build_reading(ss, bctx, details=det)
    assert sorted(s for t in reading.threads for s in t.stories) == sorted(s.id for s in ss.stories)
    assert set(per) == {s.id for s in ss.stories}
    assert all(not k.path.startswith("/") for k in reading.checks)
    assert all(k.depot.startswith("//") for k in reading.checks if k.path)
    assert {k.kind for k in reading.checks} >= {"confirm"}


def test_a_storys_rewrites_are_in_its_own_functions_not_a_same_named_one_in_another_file(monkeypatch):
    """Phase 2 §4.4: two files each with a static `init`; only the story's own file's rewrite is its."""
    from types import SimpleNamespace

    import codetortoise.reading as rd
    from codetortoise.sequence import Rewrite
    monkeypatch.setattr(rd, "_story_fns", lambda s, x: ["N2"])
    monkeypatch.setattr(rd, "_qual", lambda x, n: "init")
    x = SimpleNamespace(local=lambda n: {"N2": "/w/b.c"}[n])
    rows = [Rewrite(by=103, of=101, file="//d/a.c", function="init", lines=2, line=4),
            Rewrite(by=103, of=101, file="//d/b.c", function="init", lines=1, line=9),
            Rewrite(by=103, of=101, file="//d/b.c", function=None, lines=1, line=None)]
    story = Story(id="S1", kind="other", title="t", summary="s", nodes=["N2"])
    assert rd._story_rewrites(story, x, rows, {"//d/a.c": "/w/a.c", "//d/b.c": "/w/b.c"}) == rows[1:]


def test_a_cl_that_only_deleted_an_earlier_cls_lines_in_a_function_is_one_of_its_cls(monkeypatch):
    """Review M2: CL 101 adds two lines to f, CL 102 deletes one; f's CLs are 101 and 102."""
    from types import SimpleNamespace as NS

    from test_sequence import _file

    import codetortoise.reading as rd
    from codetortoise.sequence import walk
    fl = walk(_file(["f() {", "}"], ["f() {", "a;", "b;", "}"], ["f() {", "a;", "}"]))
    monkeypatch.setattr(rd, "node_cl", lambda x, n: 101)
    x = NS(texts={"/w/f.c": NS(depot="//d/f.c")}, local=lambda n: "/w/f.c", im=NS(nodes={"N1": NS(key="k")}),
           fa={"k": NS(start_line=1, end_line=3)}, fb={"k": NS(start_line=1, end_line=2)})
    assert rd._cls_of(x, "N1", {"//d/f.c": fl}) == [101, 102]


# ---- shared sinks (spec 2026-10-09-shared-sinks §4–§5)
def _sink(c, label, why="threshold", users=300):
    from codetortoise.impact import SinkInfo
    nid = next(n.id for n in c.impact.nodes.values() if n.label == label)
    c.impact.sinks = {nid: SinkInfo(field=nid, label=label, users=users, why=why)}
    return nid


def _logged():
    return _world([_edit("config", "drv/cfg.c"), _same("report", "svc/rep.c"), _edit("dump", "svc/dump.c")],
                  fields=[("config", "Log", "buf", "write", "added"), ("report", "Log", "buf", "read", "unchanged"),
                          ("dump", "Log", "buf", "read", "unchanged")])


def test_a_reader_row_names_its_field_and_a_shared_sink_has_no_reader_rows():
    c, ss = _logged(), _set(["N1"], ["N3"])
    (row,) = _checks(c, ss)[0]
    assert (row.kind, row.field) == ("reader", "Log::buf")
    _sink(c, "Log::buf")
    assert _checks(c, ss)[0] == []


def _named(c, *fns):
    """Make the given functions' edges into the written field matches by name only."""
    ids = {n.id for n in c.impact.nodes.values() if n.label in fns}
    for e in c.impact.edges:
        if e.src in ids and e.kind in ("reads", "writes"):
            e.confidence = "heuristic"


def test_readers_matched_by_name_only_are_one_coverage_line_not_checks():
    """Spec 2026-10-10-union-fields §4.2."""
    c = _world([_edit("config", "drv/cfg.c"), _same("report", "svc/rep.c"), _same("peek", "svc/peek.c"),
                _same("poke", "svc/poke.c"), _edit("dump", "svc/dump.c")],
               fields=[("config", "Uart", "errors", "write", "added"), ("report", "Uart", "errors", "read", "unchanged"),
                       ("peek", "Uart", "errors", "read", "added"), ("poke", "Uart", "errors", "read", "added"),
                       ("poke", "Uart", "errors", "write", "added")])
    _named(c, "peek", "poke")
    open_, _ = _checks(c, _set(["N1"], ["N5"]))
    assert [(k.kind, k.function) for k in open_] == [("reader", "report")]
    assert coverage(_x(c), has_tests=True) == ["2 functions use a field named `errors`, matched by name only — not checked"]
    c.impact.edges.append(c.impact.edges[-1].model_copy(update={"id": "E99", "kind": "reads", "confidence": "precise"}))
    open_, _ = _checks(c, _set(["N1"], ["N5"]))                 # a precise read as well: a reader check, not a name match
    assert sorted(k.function for k in open_) == ["poke", "report"]
    assert coverage(_x(c), has_tests=True) == ["1 function uses a field named `errors`, matched by name only — not checked"]


def test_two_written_fields_sharing_a_label_add_up_their_name_only_users():
    """Deferred minor (union-fields review): the second field's count replaced the first's."""
    from codetortoise.impact import Edge, Node
    c = _world([_edit("config", "drv/cfg.c"), _same("peek", "svc/peek.c"), _same("poke", "svc/poke.c")],
               fields=[("config", "Uart", "errors", "write", "added"), ("peek", "Uart", "errors", "read", "added")])
    _named(c, "peek")
    by = {n.label: n.id for n in c.impact.nodes.values()}
    c.impact.nodes["N99"] = Node(id="N99", key="field:c:@S@Uart2@FI@errors", kind="field", label="Uart::errors")
    c.impact.edges += [Edge(id="E98", src=by["config"], dst="N99", kind="writes", status="added"),
                       Edge(id="E99", src=by["poke"], dst="N99", kind="reads", status="added", confidence="heuristic")]
    assert coverage(_x(c), has_tests=True) == ["2 functions use a field named `errors`, matched by name only — not checked"]


def test_a_function_that_writes_a_field_and_reads_it_only_by_name_is_counted():
    """Deferred minor: a precise write plus a name-only read made it neither a reader check nor a name-only user."""
    c = _world([_edit("config", "drv/cfg.c"), _same("peek", "svc/peek.c")],
               fields=[("config", "Uart", "errors", "write", "added"), ("peek", "Uart", "errors", "write", "unchanged"),
                       ("peek", "Uart", "errors", "read", "added")])
    peek = next(n.id for n in c.impact.nodes.values() if n.label == "peek")
    for e in c.impact.edges:
        if e.src == peek and e.kind == "reads":
            e.confidence = "heuristic"
    open_, _ = _checks(c, _set(["N1"]))
    assert [k for k in open_ if k.kind == "reader"] == []
    assert coverage(_x(c), has_tests=True) == ["1 function uses a field named `errors`, matched by name only — not checked"]


def test_a_shared_sinks_name_matches_add_no_coverage_line():
    c = _world([_edit("config", "drv/cfg.c"), _same("peek", "svc/peek.c")],
               fields=[("config", "Log", "buf", "write", "added"), ("peek", "Log", "buf", "read", "added")])
    _named(c, "peek")
    _sink(c, "Log::buf")
    assert coverage(_x(c), has_tests=True) == []


def test_a_shared_sink_makes_no_data_link():
    c, ss = _logged(), _set(["N1"], ["N3"])
    assert [lk.kind for lk in story_links(ss, _x(c))] == ["data"]
    _sink(c, "Log::buf")
    assert all(lk.kind != "data" for lk in story_links(ss, _x(c)))


def test_the_reading_lists_each_shared_sink_the_change_writes_with_its_writers():
    c, ss = _logged(), _set(["N1"], ["N3"])
    reading, _ = build_reading(ss, c)
    assert reading.sinks == []
    _sink(c, "Log::buf", why="listed", users=2)
    reading, _ = build_reading(ss, c)
    assert [(h.label, h.users, h.why, h.writers) for h in reading.sinks] == [("Log::buf", 2, "listed", ["N1"])]


def test_a_shared_sink_the_change_only_reads_is_not_listed():
    c = _world([_edit("report", "svc/rep.c"), _same("config", "drv/cfg.c")],
               fields=[("report", "Log", "buf", "read", "added"), ("config", "Log", "buf", "write", "unchanged")])
    _sink(c, "Log::buf")
    reading, _ = build_reading(_set(["N1"]), c)
    assert reading.sinks == []


def test_threads_sharing_only_a_shared_sinks_struct_share_no_vocabulary():
    c = _world([_edit("a_put", "x/a.c"), _edit("b_put", "y/b.c")],
               fields=[("a_put", "Log", "buf", "write", "added"), ("b_put", "Log", "buf", "write", "added")])
    ss = _set(["N1"], ["N2"])
    threads = [Thread(id="T1", name="a", purpose="", stories=["S1"]), Thread(id="T2", name="b", purpose="", stories=["S2"])]
    assert any(k.kind == "vocabulary" for k in connections(threads, ss, _x(c)))
    _sink(c, "Log::buf")
    assert not any(k.kind == "vocabulary" for k in connections(threads, ss, _x(c)))


def test_a_sink_finding_is_no_check_and_never_raises_the_headline():
    c = _world([_edit("send", "drv/uart.c")])
    ss = _set(["N1"])
    sunk = _f("F1", kind="field_mutation", severity="low")
    sunk.sink = True
    c.findings = [sunk]
    rows, cleared = _checks(c, ss)
    assert rows == [] and cleared == []
    assert headline([], set(), [sunk]).text == "No risks found"


def test_a_headline_stored_before_sinks_still_reads():
    from codetortoise.reading import headline_from
    facts = {"checks": [], "cleared": [], "findings": [["F1", "contract", "medium", None]]}
    assert headline_from(facts, {}).text == "Medium risk"


def test_a_story_contract_never_names_a_shared_sink():
    c = _world([_edit("config", "drv/cfg.c"), _edit("p", "x/p.c")],
               fields=[("config", "Log", "buf", "write", "added"), ("p", "Log", "buf", "write", "added")])
    _sink(c, "Log::buf")
    rows = contract_rows(_set(["N1", "N2"]).stories[0], _x(c))
    assert [(r.kind, r.nodes) for r in rows] == [("body", ["N1", "N2"])]


def test_a_callees_change_never_names_a_shared_sink():
    from codetortoise.reading import _change_text
    c = _world([_edit("config", "drv/cfg.c")], fields=[("config", "Log", "buf", "write", "added")])
    assert _change_text(_x(c), "N1") == "which now writes `Log::buf`"
    _sink(c, "Log::buf")
    assert _change_text(_x(c), "N1") == "whose body changed"


# ---- the review's introduction (spec 2026-10-09-review-introduction §3)
def _ck(kind, thread="T1", n=0):
    return Check(key=f"{kind}|{thread}|{n}", kind=kind, thread=thread, text="t")


def test_a_threads_key_files_are_its_most_changed_files_and_its_modules_their_directories():
    files = [(f"d{i % 3}/f{i}.c", 10 - i) for i in range(10)] + [("main.c", 1)]
    top, modules = pick_files(files)
    assert top == [f"d{i % 3}/f{i}.c" for i in range(8)]
    assert modules == ["d0/", "d1/", "d2/"]                         # d0 and d1 hold 3 of the top 8 each, d2 two
    assert pick_files([("main.c", 2)]) == (["main.c"], [])           # a root file has no module
    assert module_of("a/b/c.c") == "a/b/" and module_of("c.c") == ""


def test_modules_are_capped_at_four_most_files_first_then_by_path():
    files = [("e/1.c", 5), ("e/2.c", 5), ("a/1.c", 4), ("b/1.c", 3), ("c/1.c", 2), ("d/1.c", 1)]
    assert pick_files(files)[1] == ["e/", "a/", "b/", "c/"]


def test_thread_files_count_each_changed_function_once_most_first_then_by_path():
    t = Thread(id="T1", name="n", purpose="p", stories=["S1", "S2"])
    per = {"S1": StoryReading(story="S1", where=[WhereFile(path="b/x.c", functions=[WhereFn(node="N1", label="f")]),
                                                 WhereFile(path="a/y.c", functions=[WhereFn(node="N2", label="g")])]),
           "S2": StoryReading(story="S2", where=[WhereFile(path="b/x.c", functions=[WhereFn(node="N1", label="f"),
                                                                                    WhereFn(node="N3", label="h")])])}
    assert thread_files([t], per) == {"T1": [("b/x.c", 2), ("a/y.c", 1)]}


def test_thread_files_hold_a_declarations_only_storys_header_with_no_functions_after_the_files_that_have_some():
    t = Thread(id="T1", name="n", purpose="p", stories=["S1", "S2"])
    per = {"S1": StoryReading(story="S1", where=[WhereFile(path="b/x.c", functions=[WhereFn(node="N1", label="f")])]),
           "S2": StoryReading(story="S2", where=[WhereFile(path="a/w.h", decls=[WhereDecl(name="Widget", line=3)])])}
    assert thread_files([t], per) == {"T1": [("b/x.c", 1), ("a/w.h", 0)]}


def test_a_threads_fixed_intro_says_where_what_is_open_and_where_it_starts():
    t = Thread(id="T1", name="n", purpose="p", stories=["S2", "S1", "S3"], cls=[101],
               modules=["driver/", "service/"])
    titles = {"S1": "b", "S2": "`uart_send` can now return -2", "S3": "c"}
    checks = [_ck("hazard"), _ck("caller", n=1), _ck("confirm", n=2), _ck("confirm", "T2"), _ck("result", "T2", 3)]
    assert fixed_intro(t, checks, titles) == (       # T2's checks are not T1's
        "3 stories in `driver/` and `service/` across CL 101. Checks open: Hazard, Caller not updated. "
        "Starts with “`uart_send` can now return -2”.")


def test_a_fixed_intro_caps_directories_and_says_nothing_is_open():
    t = Thread(id="T1", name="n", purpose="p", stories=["S1"], cls=[1, 2], modules=["a/", "b/", "c/", "d/"])
    assert fixed_intro(t, [], {"S1": "s"}) == (
        "1 story in `a/`, `b/`, `c/` and 1 more across CL 1 and CL 2. Nothing is open. Starts with “s”.")


def _open_sentence(*kinds):
    """The sentence of a one-story thread's fixed intro that says what is open, for one check of each given kind."""
    t = Thread(id="T1", name="n", purpose="p", stories=["S1"])
    text = fixed_intro(t, [_ck(k, n=i) for i, k in enumerate(kinds)], {"S1": "s"})
    return text.removeprefix("1 story. ").removesuffix(" Starts with “s”.")


def test_a_fixed_intro_names_the_kinds_open_without_a_count_and_leaves_confirm_out():
    """Owner decision 2026-10-26: the overview's Open column carries the number, with Confirm hidden."""
    assert _open_sentence("hazard", "caller", "confirm") == "Checks open: Hazard, Caller not updated."
    assert _open_sentence("confirm") == _open_sentence() == "Nothing is open."
    assert _open_sentence("confirm", "confirm", "ask") == "Checks open: Ask the author."
    assert _open_sentence("reader", "hazard") == "Checks open: Hazard, Unchanged reader."             # in the checks' order


def test_a_fixed_intro_names_each_kind_once_whatever_the_number_of_its_checks():
    t = Thread(id="T1", name="n", purpose="p", stories=["S1"])
    checks = [_ck("caller", n=i) for i in range(4)] + [_ck("result", n=4)]
    assert fixed_intro(t, checks, {"S1": "s"}) == (
        "1 story. Checks open: Caller not updated, Result handled the old way. Starts with “s”.")


def test_a_fixed_intro_names_three_kinds_then_how_many_more_not_counting_confirm():
    assert _open_sentence("hazard", "caller", "result") == "Checks open: Hazard, Caller not updated, Result handled the old way."
    assert _open_sentence("hazard", "caller", "result", "reader", "target") == (
        "Checks open: Hazard, Caller not updated, Result handled the old way and 2 more.")
    assert _open_sentence("hazard", "confirm", "caller", "result", "reader") == (          # Confirm is not one of the 2
        "Checks open: Hazard, Caller not updated, Result handled the old way and 1 more.")


def test_a_fixed_intro_without_modules_or_cls_leaves_those_parts_out():
    t = Thread(id="T1", name="n", purpose="p", stories=["S1"])
    assert fixed_intro(t, [_ck("ask")], {"S1": "s"}) == "1 story. Checks open: Ask the author. Starts with “s”."


def _joined(a, b, text, shown=True):
    return Connection(a=a, b=b, kind="caller", text=text, shown=shown)


def test_the_fixed_lead_is_the_shown_connections_alone_because_the_heading_counts_the_threads():
    ts = _threads(["S1"], ["S2"], ["S3"])
    conns = [_joined("T1", "T2", "both run inside `main`"), _joined("T1", "T3", "both use `struct Uart`", shown=False),
             _joined("T2", "T3", "nothing besides arriving in CL 104")]
    assert fixed_whole(ts, conns) == "A and B: both run inside `main`; B and C: nothing besides arriving in CL 104."
    assert fixed_whole(ts, conns[:1]) == "A and B: both run inside `main`."
    assert fixed_whole(ts, [conns[1]]) == fixed_whole(ts, []) == ""              # no pair shown: nothing to add


def test_the_fixed_lead_keeps_the_rules_words_when_the_strong_model_reworded_a_connection():
    """The model's wording shows in its own section line, marked as its; the rules' lead is the rules' words alone."""
    ts = _threads(["S1"], ["S2"])
    k = _joined("T1", "T2", "both start up from `main`")
    k.fixed, k.text_source = "both run inside `main`", "llm"
    assert fixed_whole(ts, [k]) == "A and B: both run inside `main`."
    r = Reading(whole="A and B: both start up from `main`.", threads=ts, connections=[k])     # stored before this was kept apart
    assert with_marks(r, {}, [])["whole"] == "A and B: both run inside `main`."
    assert with_marks(r, {}, [])["connections"][0] | {"facts": []} == {            # the browser gets the source beside the text
        "a": "T1", "b": "T2", "kind": "caller", "text": "both start up from `main`", "facts": [], "shown": True,
        "text_source": "llm", "fixed": "both run inside `main`"}
    assert Connection(a="T1", b="T2", kind="caller", text="t").model_dump()["text_source"] == "template"   # a stored one has none


def test_the_fixed_lead_is_empty_for_one_thread_and_still_says_so_for_none():
    assert fixed_whole(_threads(["S1"]), []) == ""                                # its section names it
    assert fixed_whole([], []) == "No changed code to read."


def test_a_template_lead_is_rebuilt_when_the_reading_is_served_and_the_strong_models_lead_stays():
    r = Reading(whole="2 threads: A and B: both run inside `main`.", threads=_threads(["S1"], ["S2"]),
                connections=[_joined("T1", "T2", "both run inside `main`")])     # stored when the lead still counted
    assert with_marks(r, {}, [])["whole"] == "A and B: both run inside `main`."
    assert with_marks(r, {}, [], _set(["N1"], ["N2"]))["whole"] == "A and B: both run inside `main`."
    assert r.whole == "2 threads: A and B: both run inside `main`."               # what is stored is left as it was
    r.connections[0].shown = False
    assert with_marks(r, {}, [])["whole"] == ""
    r.whole, r.whole_source = "The change reworks the driver.", "llm"
    assert with_marks(r, {}, [])["whole"] == "The change reworks the driver."


def test_the_fixed_route_keeps_the_threads_order_moves_skim_threads_last_and_says_why():
    threads = [Thread(id="T1", name="a", purpose="p", stories=["S1"], open_checks=3),
               Thread(id="T2", name="b", purpose="p", stories=["S2", "S3"]),
               Thread(id="T3", name="c", purpose="p", stories=["S4"], open_checks=1),
               Thread(id="T4", name="d", purpose="p", stories=["S5"], open_checks=1),
               Thread(id="T5", name="e", purpose="p", stories=["S6"])]
    checks = [_ck("hazard"), _ck("confirm", n=1), _ck("caller", n=2), _ck("confirm", "T3"), _ck("hazard", "T4")]
    kinds = {"S1": "behaviour", "S2": "mechanical", "S3": "mechanical", "S4": "mechanical", "S5": "other", "S6": "other"}
    assert [(s.thread, s.reason, s.skim) for s in fixed_route(threads, checks, kinds)] == [
        ("T1", "1 hazard and 2 other checks open.", False), ("T3", "1 check open.", False),
        ("T4", "1 hazard open.", False), ("T5", "Nothing is open.", False),
        ("T2", "Only repeated edits and tests; skim it.", True)]


def test_fixed_introduction_keeps_what_the_strong_model_wrote_and_handles_no_threads():
    ss = _set(["N1"])
    r = Reading(threads=[Thread(id="T1", name="n", purpose="p", stories=["S1"], intro="Mine.", intro_source="llm")],
                route=[RouteStep(thread="T1", reason="Mine.")], route_source="llm")
    fixed_introduction(r, ss)
    assert (r.threads[0].intro, r.route[0].reason) == ("Mine.", "Mine.")
    empty = Reading()
    fixed_introduction(empty, ss)
    assert empty.route == [] and empty.route_source == "template"


def test_build_reading_gives_each_thread_its_key_files_modules_intro_and_a_route():
    c, ss = _chain()
    reading, _ = build_reading(ss, c)
    t1 = next(t for t in reading.threads if "S3" in t.stories)
    assert (t1.files, t1.modules, t1.files_source) == (["drv/uart.c", "svc/flush.c", "svc/log.c"], ["svc/", "drv/"],
                                                       "template")
    assert t1.intro.startswith("3 stories in `svc/` and `drv/` across CL 1. ") and t1.intro.endswith("Starts with “story 3”.")
    assert [s.thread for s in reading.route] == [t.id for t in reading.threads] and reading.route_source == "template"


def test_a_reading_stored_before_the_introduction_loads_with_its_defaults():
    r = Reading.model_validate({"whole": "w", "threads": [{"id": "T1", "name": "n", "purpose": "p", "stories": ["S1"]}]})
    t = r.threads[0]
    assert (t.intro, t.intro_source, t.files, t.modules, t.files_source) == ("", "template", [], [], "template")
    assert (r.route, r.route_source) == ([], "template")


def test_marked_checks_leave_the_fixed_intro_and_route_and_text_the_strong_model_wrote_stays():
    ss = _set(["N1"], ["N2"], kinds={"S2": "mechanical"})
    r = Reading(threads=[Thread(id="T1", name="a", purpose="p", stories=["S1"], open_checks=1),
                         Thread(id="T2", name="b", purpose="p", stories=["S2"], open_checks=1)],
                checks=[_ck("caller"), _ck("hazard", "T2")])
    fixed_introduction(r, ss)
    assert [t.intro for t in r.threads] == ["1 story. Checks open: Caller not updated. Starts with “story 1”.",
                                            "1 story. Checks open: Hazard. Starts with “story 2”."]
    assert [(s.thread, s.reason, s.skim) for s in r.route] == [("T1", "1 check open.", False), ("T2", "1 hazard open.", False)]
    marks = {r.checks[1].key: {"user": "ana", "source_line": ""}}
    view = with_marks(r, marks, [], ss)
    assert [t["intro"] for t in view["threads"]] == ["1 story. Checks open: Caller not updated. Starts with “story 1”.",
                                                     "1 story. Nothing is open. Starts with “story 2”."]
    assert [(s["thread"], s["reason"], s["skim"]) for s in view["route"]] == [
        ("T1", "1 check open.", False), ("T2", "Only repeated edits and tests; skim it.", True)]
    r.threads[1].intro, r.threads[1].intro_source = "Mine.", "llm"
    r.route, r.route_source = [RouteStep(thread="T2", reason="Mine."), RouteStep(thread="T1", reason="Too.")], "llm"
    view = with_marks(r, marks, [], ss)
    assert view["threads"][1]["intro"] == "Mine." and [s["reason"] for s in view["route"]] == ["Mine.", "Too."]
