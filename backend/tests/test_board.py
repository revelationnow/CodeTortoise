import dataclasses

import pytest

from codetortoise.board import (
    BoardContext,
    _common_dir,
    _crossings,
    _tree_prefix,
    analyse,
    barycentre_layout,
    build_board,
    build_boards,
)
from codetortoise.config import AnalysisConfig
from codetortoise.detectors.base import DetectorContext, run_detectors
from codetortoise.diffmap import DiffMap
from codetortoise.facts.model import CallEdge, Facts, FieldAccess, Function, TuInfo
from codetortoise.impact import BlastItem, Edge, ImpactModel, Node
from codetortoise.vcs.model import ChangeSet, ClMeta, FileChange


def _ctx(a, fx_source, **cfg):
    findings = run_detectors(DetectorContext(a.before, a.after, a.dm, a.impact, a.cfg))
    return BoardContext(a.cs, a.dm, a.before, a.after, a.impact, findings, a.layers,
                        a.cfg.model_copy(update=cfg), fx_source.depots_for)


@pytest.fixture(scope="module")
def board(analysed, fx_source):
    return build_board(_ctx(analysed, fx_source))


def _labels(board, ids):
    by = {n.id: n.label for n in board.nodes}
    return [by[i] for i in ids]


def test_fixture_board_has_the_three_prototype_flows(board):
    got = [(f.tag, _labels(board, f.path)) for f in board.flows]
    # the state flow is a side effect not judged a hazard (no AI here): it stays, neutral, after the contract flows
    assert got == [
        ("contract", ["main", "logger_flush", "uart_send"]),
        ("contract", ["main", "uart_init", "hal_write"]),
        ("state", ["main", "logger_write", "uart_send", "Uart::errors", "uart_errors"]),
    ]
    ignored, sig, state = board.flows
    assert [f.id for f in board.flows] == ["FL1", "FL2", "FL3"]
    assert state.severity == "info" and state.fx_at is None
    assert ignored.text == "main → logger_flush → uart_send ⟶ -2 ignored"
    assert _labels(board, [ignored.fx_at]) == ["logger_flush"] and ignored.findings
    assert sig.text.endswith("⟶ signature changed")
    assert "uart_errors" in state.effect and "Uart::errors" in state.check
    assert [f.title for f in board.flows] == ["logger_flush ignores -2", "uart_init calls hal_write (signature changed)",
                                              "uart_errors sees a new writer of Uart::errors"]


def test_fixture_board_annotates_where_the_effects_land(board):
    got = {(i.path.rsplit("/", 2)[-2] + "/" + i.path.rsplit("/", 1)[-1], i.line, i.severity, i.channel)
           for i in board.impacts}
    assert {
        ("service/logger.c", 21, "warn", "contract"),     # logger_flush ignores the result
        ("service/logger.c", 12, "ok", "contract"),       # logger_write checks != 0
        ("driver/uart.c", 29, "info", "state"),           # uart_errors reads Uart::errors (a side effect: neutral)
        ("driver/uart.h", 15, "info", "state"),           # the field declaration
        ("driver/uart.c", 17, "info", "state"),           # uart_send writes errors through `err`
        ("driver/uart.c", 18, "warn", "contract"),        # uart_send's new return -2
        ("driver/uart.c", 8, "warn", "signature"),        # uart_init calls hal_write
    } <= got
    (decl,) = [i for i in board.impacts if i.line == 15 and i.path.endswith("uart.h")]
    assert decl.text == "new writer: uart_send · readers: uart_errors · other writers: uart_init"
    (tx,) = [i for i in board.impacts if i.path.endswith("uart.h") and i.line == 7]
    assert tx.severity == "info"                          # nobody else uses Stats::tx
    assert all(i.path.startswith("//fixture/") for i in board.impacts)


def test_co_writers_are_annotated_but_are_not_landings(board):
    (w,) = [i for i in board.impacts if i.path.endswith("uart.c") and i.line == 7]
    assert w.text.startswith("writes Uart::errors") and w.severity == "info" and not w.landing
    landed = {_labels(board, [f.lands])[0] for f in board.flows}
    assert landed == {"uart_errors", "logger_flush", "uart_init"}


def test_board_nodes_carry_change_ranges_layers_and_warn_counts(board):
    by = {n.label: n for n in board.nodes}
    send = by["uart_send"]
    assert send.change.kind == "modified" and send.change.add > 0
    assert send.path == "//fixture/driver/uart.c" and send.range[0] <= 17 <= send.range[1]
    assert by["hal_write"].change.kind == "signature"
    assert by["uart_errors"].change is None and by["uart_errors"].warn == 0      # its side effect is neutral
    assert by["Uart::errors"].kind == "field" and by["Uart::errors"].range == [15, 15]
    assert by["Uart::errors"].layer == by["uart_send"].layer
    names = {l.level: l.name for l in board.layers}
    assert names[by["main"].layer] == "app" and names[by["hal_write"].layer] == "hal"
    assert [l.level for l in board.layers] == sorted(names, reverse=True)
    ids = {n.id for n in board.nodes}
    assert all(e.src in ids and e.dst in ids for e in board.edges)


def test_board_node_cap_keeps_changed_and_flow_nodes_first(analysed, fx_source):
    b = build_board(_ctx(analysed, fx_source, board_max_nodes=6))
    assert len(b.nodes) == 6 and b.hidden_nodes > 0
    labels = {n.label for n in b.nodes}
    assert {"uart_send", "hal_write"} <= labels
    assert all(i.node in {n.id for n in b.nodes} for i in b.impacts)


def test_about_groups_changed_files_by_directory(board):
    tree = {d.dir: [(f.name, f.cls) for f in d.files] for d in board.about.tree}
    assert tree == {"driver": [("uart.c", [101]), ("uart.h", [102])], "hal": [("regs.c", [102])],
                    "include/hal": [("regs.h", [102])]}
    assert [c.cl for c in board.about.cls] == [101, 102]
    assert board.about.intent.startswith("2 function(s) changed in 4 file(s).")
    assert board.about.why and board.about.intent_source == "template"


def test_tree_prefix_keeps_the_deepest_common_directory_visible():
    assert _tree_prefix(["//d/lib/src/a.c", "//d/lib/src/b.h"]) == "//d/lib"
    assert _tree_prefix(["//fixture/driver/uart.c", "//fixture/include/hal/regs.h"]) == "//fixture"


def test_common_dir_keeps_the_depot_prefix():
    assert _common_dir(["//depot/a/x.c", "//depot/a/b/y.c"]) == "//depot/a"
    assert _common_dir(["//depot/a/x.c"]) == "//depot/a"
    assert _common_dir(["//d1/x.c", "//d2/y.c"]) == "/"
    assert _common_dir([]) == ""


def test_barycentre_layout_untangles_crossed_layers():
    layer_of = {"a": 1, "b": 1, "c": 0, "d": 0}
    edges = [("a", "d"), ("b", "c")]                      # initial order a,b / c,d crosses
    xs = barycentre_layout(layer_of, edges)
    order = {lv: sorted([n for n in layer_of if layer_of[n] == lv], key=xs.get) for lv in (0, 1)}
    assert _crossings(order, edges, layer_of) == 0
    assert sorted(xs[n] for n in ("a", "b")) == [-110.0, 110.0]


def test_board_without_findings_has_no_flows(analysed, fx_source):
    c = _ctx(analysed, fx_source)
    c.findings = []
    b = build_board(c)
    assert b.flows == [] or all(f.findings == [] for f in b.flows)
    assert any(n.change for n in b.nodes)


# ---- synthetic facts: shapes seen on real code (libgit2 lab) that the uart fixture does not have
def _fn(usr, name, file, start, end, returns=("0",), lines=None):
    return Function(usr=usr, qualname=name, name=name, signature=f"int {name}(void)", return_type="int", file=file,
                    start_line=start, end_line=end, returns=list(returns), return_lines=lines or {})


def _acc(fn, mode, file, line, w="/w"):
    return FieldAccess(fn=fn, field="c:@S@R@FI@v", field_name="v", record="R", record_file=f"{w}/r.h", decl_line=3,
                       path="r->v", root_kind="param", mode=mode, via=["p"] if fn == "c:@F@set" else [], file=file, line=line)


def _synthetic(callers=("test_set",), test_ignores=False, w="/w"):
    """set() newly writes R::v through alias p and can now return -1; peek() reads and bumps R::v on one line and
    ignores set()'s result; set's only other caller is a test. `w` is the workspace root."""
    set_b = _fn("c:@F@set", "set", f"{w}/a.c", 1, 9)
    set_a = _fn("c:@F@set", "set", f"{w}/a.c", 1, 9, ("0", "-1"), {"-1": 6})
    peek = _fn("c:@F@peek", "peek", f"{w}/b.c", 20, 24)
    fns = {"test_set": _fn("c:@F@test_set", "test_set", f"{w}/tests/t.c", 1, 4),
           "api": _fn("c:@F@api", "api", f"{w}/api.c", 1, 4)}
    calls = [CallEdge(caller=f"c:@F@{c}", callee="c:@F@set", callee_name="set", file=fns[c].file, line=2,
                      result_used=not (test_ignores and c == "test_set")) for c in callers]
    calls.append(CallEdge(caller="c:@F@peek", callee="c:@F@set", callee_name="set", file=f"{w}/b.c", line=22,
                          result_used=False))
    after = [Facts(tu=TuInfo(file=f"{w}/a.c", variant="after"), functions=[set_a, peek, *(fns[c] for c in callers)],
                   calls=calls, fields=[_acc("c:@F@set", "write", f"{w}/a.c", 5, w), _acc("c:@F@peek", "read", f"{w}/b.c", 21, w),
                                        _acc("c:@F@peek", "write", f"{w}/b.c", 21, w)])]
    before = [Facts(tu=TuInfo(file=f"{w}/a.c", variant="before"), functions=[set_b, peek])]
    nodes = {"N1": Node(id="N1", key="c:@F@set", label="set", file=f"{w}/a.c", line=1, status="changed", layer=1),
             "N2": Node(id="N2", key="field:c:@S@R@FI@v", kind="field", label="R::v", layer=1),
             "N3": Node(id="N3", key="c:@F@peek", label="peek", file=f"{w}/b.c", line=20, layer=1),
             "N4": Node(id="N4", key="c:@F@test_set", label="test_set", file=f"{w}/tests/t.c", line=1, layer=2),
             "N5": Node(id="N5", key="c:@F@api", label="api", file=f"{w}/api.c", line=1, layer=2)}
    edges = [Edge(id="E1", src="N1", dst="N2", kind="writes"), Edge(id="E2", src="N3", dst="N2", kind="reads"),
             Edge(id="E3", src="N3", dst="N1", kind="call")]
    edges += [Edge(id=f"E{4 + i}", src={"test_set": "N4", "api": "N5"}[c], dst="N1", kind="call") for i, c in enumerate(callers)]
    im = ImpactModel(nodes=nodes, edges=edges, changed=["N1"],
                     blast=[BlastItem(node="N4", hop=1, score=1.0, via="call", path=["N1", "N4"])])
    cs = ChangeSet(cls=[ClMeta(cl=1, status="pending")],
                   files=[FileChange(depot="//d/lib/src/a.c", local=f"{w}/a.c", action="edit", before="x\n", after="y\n")])
    asked = []

    def depots_for(locals_):
        asked.append(list(locals_))
        return {p: "//d/lib" + p[len(w):] for p in locals_}
    ctx = BoardContext(cs, DiffMap(), before, after, im, [], None, AnalysisConfig(), depots_for, root=w)
    return ctx, asked


def test_a_line_that_reads_and_writes_a_field_gets_one_annotation():
    b = build_board(_synthetic()[0])
    (imp,) = [i for i in b.impacts if i.node == "N3" and i.channel == "state"]
    assert imp.line == 21 and imp.landing
    assert imp.text == "reads and writes R::v — now also written by set (line 5)"


def test_tests_are_neither_flow_entries_nor_blast_nodes():
    b = build_board(_synthetic()[0])
    labels = {n.id: n.label for n in b.nodes}
    state, contract = sorted(b.flows, key=lambda f: f.tag, reverse=True)
    assert [labels[n] for n in state.path] == ["set", "R::v", "peek"]
    assert state.what.startswith("set now writes R::v. peek uses that field")    # no layer name (spec §14.3)
    assert [labels[n] for n in contract.path] == ["peek", "set"]
    assert contract.what.startswith("peek calls set and ignores the result.")
    assert "test_set" not in labels.values()


def test_flows_start_at_a_real_caller_when_there_is_one():
    b = build_board(_synthetic(callers=("test_set", "api"))[0])
    labels = {n.id: n.label for n in b.nodes}
    (state,) = [f for f in b.flows if f.tag == "state"]
    assert [labels[n] for n in state.path] == ["api", "set", "R::v", "peek"]


def test_depot_paths_are_resolved_once_for_what_the_board_shows():
    ctx, asked = _synthetic()
    b = build_board(ctx)
    assert len(asked) == 1
    assert set(asked[0]) <= {"/w/a.c", "/w/b.c", "/w/r.h"}
    assert {n.label: n.path for n in b.nodes}["peek"] == "//d/lib/b.c"
    assert {(i.path, i.line) for i in b.impacts} >= {("//d/lib/b.c", 21), ("//d/lib/r.h", 3), ("//d/lib/a.c", 6)}


def test_test_callers_are_never_landings():
    b = build_board(_synthetic(test_ignores=True)[0])
    assert all("N4" not in f.path for f in b.flows)
    assert [f.tag for f in b.flows].count("contract") == 1          # peek only


def test_test_code_is_recognised_relative_to_the_workspace():
    b = build_board(_synthetic(callers=("test_set", "api"), w="/srv/test/ws")[0])
    labels = {n.id: n.label for n in b.nodes}
    (state,) = [f for f in b.flows if f.tag == "state"]
    assert [labels[n] for n in state.path] == ["api", "set", "R::v", "peek"]
    assert "test_set" not in labels.values()


@pytest.mark.parametrize("rel,test", [("tests/a.c", True), ("src/test/a.c", True), ("unittests/x.cc", True),
                                      ("fuzz/f.c", True), ("src/test_uart.c", True), ("src/uart_test.cc", True),
                                      ("src/uart_unittest.cpp", True), ("src/uart.c", False), ("src/attest.c", False),
                                      ("src/contest/x.c", False), ("src/testing_utils.h", False)])
def test_test_path_patterns(rel, test):
    from codetortoise.board import is_test_path
    assert is_test_path(rel) is test


def test_about_lists_workspace_drift():
    from codetortoise.vcs.model import DriftItem
    ctx, _ = _synthetic()
    ctx.cs.drift = [DriftItem(depot="//d/lib/src/a.c", local="/w/a.c", expected="#3", actual="#4")]
    drift = build_board(ctx).about.drift
    assert [(d.text, d.files) for d in drift] == [("//d/lib/src/a.c (base #3, workspace #4)", ["//d/lib/src/a.c"])]
    assert build_board(_synthetic()[0]).about.drift == []



def test_drift_is_a_warning_only_when_the_workspace_is_behind_or_missing_the_file():
    from codetortoise.board import AboutDrift
    from codetortoise.vcs.model import DriftItem
    ctx, _ = _synthetic()
    ctx.cs.drift = [DriftItem(depot="//d/a.c", local="/w/a.c", expected="#3", actual="#4"),      # newer: expected
                    DriftItem(depot="//d/b.c", local="/w/b.c", expected="#7", actual="#5"),      # older: may lack things
                    DriftItem(depot="//d/c.c", local="/w/c.c", expected="#2", actual="not synced")]
    assert [(d.kind, d.severity) for d in build_board(ctx).about.drift] == [
        ("ahead", "info"), ("behind", "warn"), ("missing", "warn")]
    old = AboutDrift.model_validate("//d/a.c (base #3, workspace #4)")                          # stored before kinds
    assert (old.kind, old.severity) == ("unknown", "warn")


def test_flow_titles_for_every_kind():
    from codetortoise.board import flow_title
    assert flow_title("state", "peek", "set", field="R::v") == "peek sees a new writer of R::v"
    assert flow_title("ignored", "check_safecrlf", "output_eol", values="-1") == "check_safecrlf ignores -1"
    assert flow_title("unhandled", "check_safecrlf", "output_eol", values="-1") == "check_safecrlf doesn't handle -1"
    assert flow_title("signature", "uart_init", "hal_write") == "uart_init calls hal_write (signature changed)"


def test_flows_stored_without_a_title_get_one_from_their_text():
    from codetortoise.board import Flow
    common = dict(id="FL1", tag="contract", lands="N3", severity="medium", what="w", effect="e", check="c")
    assert Flow(path=["N1", "N3"], text="main → logger_flush → uart_send ⟶ -2 ignored", **common).title == "-2 ignored"
    assert Flow(path=["N1", "N3"], text="main → uart_send → Uart::errors → uart_errors", **common).title == \
        "affects uart_errors"


def test_fields_whose_access_did_not_change_fill_spare_room_but_never_split_the_review():
    ctx, _ = _synthetic()
    for i in range(40):                                       # set() also reads 40 fields, as it did before the change
        nid = f"N{10 + i}"
        ctx.impact.nodes[nid] = Node(id=nid, key=f"field:c:@S@R@FI@f{i}", kind="field", label=f"R::f{i}", layer=1)
        ctx.impact.edges.append(Edge(id=f"E{100 + i}", src="N1", dst=nid, kind="reads"))
    bs = build_boards(ctx)
    assert bs.overview is None and len(bs.board.nodes) <= 30
    assert any(n.label.startswith("R::f") for n in bs.board.nodes)


def test_a_board_leaves_out_fields_past_the_budget_but_never_changed_code_or_flows():
    ctx, _ = _synthetic()
    for i in range(40):                                       # set() newly writes 40 more fields
        nid = f"N{10 + i}"
        ctx.impact.nodes[nid] = Node(id=nid, key=f"field:c:@S@R@FI@f{i}", kind="field", label=f"R::f{i}", layer=1)
        ctx.impact.edges.append(Edge(id=f"E{100 + i}", src="N1", dst=nid, kind="writes", status="added"))
    bs = build_boards(ctx)
    boards = [bs.board] if bs.board else list(bs.clusters.values())
    assert all(len(b.nodes) <= 30 for b in boards)
    (b,) = boards
    flow_nodes = {n for f in b.flows for n in f.path}
    assert "N1" in {n.id for n in b.nodes} and flow_nodes <= {n.id for n in b.nodes} and b.hidden_nodes >= 11


def test_a_split_review_that_fails_to_render_falls_back_to_one_board(monkeypatch):
    import codetortoise.board as board_mod
    ctx, _ = _synthetic(callers=("test_set", "api"))
    ctx.cfg = ctx.cfg.model_copy(update={"board_max_nodes": 2})
    assert build_boards(ctx).overview is not None                  # without the fault, this review is split

    def boom(*a, **k):
        raise RuntimeError("overview broke")
    monkeypatch.setattr(board_mod, "_overview", boom)
    bs = build_boards(ctx)
    assert bs.overview is None and bs.board is not None and bs.board.nodes
    assert bs.note == "shown as one board (clustering failed: RuntimeError: overview broke)"
    assert bs.board.partial
    roomy = dataclasses.replace(ctx, cfg=ctx.cfg.model_copy(update={"board_max_nodes": 60}))
    assert not build_board(roomy).partial
    a = analyse(ctx)
    kept = {tuple(f.path) for f in bs.board.flows}
    a.flows.reverse()                                              # as if the risks were the other way round
    assert {tuple(f.path) for f in build_board(ctx, a).flows} == kept


def test_a_board_requires_the_fields_its_own_changed_code_altered_not_a_visitors():
    from codetortoise.board import Flow, _Ctx, _required
    ctx, _ = _synthetic()
    ctx.impact.changed.append("N3")                       # peek changed too, and newly writes R::w; it visits set's board
    ctx.impact.nodes["N9"] = Node(id="N9", key="field:c:@S@R@FI@w", kind="field", label="R::w", layer=1)
    ctx.impact.edges.append(Edge(id="E9", src="N3", dst="N9", kind="writes", status="added"))
    ctx.impact.edges[0] = ctx.impact.edges[0].model_copy(update={"status": "added"})   # set newly writes R::v
    flow = Flow(id="FL1", path=["N3", "N1"], tag="contract", lands="N3", severity="medium", text="t", what="w",
                effect="e", check="c", cause="N1")
    req = _required(_Ctx(ctx), ["N1"], [flow])
    assert req == ["N1", "N3", "N2"]                      # set, the visitor on its flow, set's own altered field


def _sunk(why="threshold", users=40):
    from codetortoise.impact import SinkInfo
    ctx, _ = _synthetic()
    ctx.impact.sinks = {"N2": SinkInfo(field="N2", label="R::v", users=users, why=why)}
    return ctx


def test_a_write_to_a_shared_sink_is_one_quiet_note_on_the_writer_and_no_flow():
    b = build_board(_sunk())
    state = [i for i in b.impacts if i.channel == "state"]
    assert [(i.node, i.line, i.severity, i.sink, i.landing, i.text) for i in state] == [
        ("N1", 5, "info", True, False,
         "writes R::v through alias `p` — a shared sink (40 functions); its users are not checked")]
    assert [f.tag for f in b.flows] == ["contract"]
    assert "N2" not in {n.id for n in b.nodes}


def test_a_field_declarations_note_names_the_field_for_the_owners_mark():
    b = build_board(_synthetic()[0])
    (decl,) = [i for i in b.impacts if i.node == "N2"]
    assert decl.field == "R::v" and not decl.sink
    assert all(i.field is None for i in b.impacts if i.node != "N2")


def test_a_state_flow_runs_through_the_field_its_landing_reads_never_a_shared_sink():
    ctx = _sunk()                                         # R::v is a sink; set also newly writes R::w, which peek reads
    w = lambda fn, mode, line: _acc(fn, mode, "/w/a.c" if fn == "c:@F@set" else "/w/b.c", line).model_copy(  # noqa: E731
        update={"field": "c:@S@R@FI@w", "field_name": "w", "path": "r->w"})
    ctx.after[0].fields += [w("c:@F@set", "write", 6), w("c:@F@peek", "read", 23)]
    ctx.impact.nodes["N9"] = Node(id="N9", key="field:c:@S@R@FI@w", kind="field", label="R::w", layer=1)
    ctx.impact.edges += [Edge(id="E9", src="N1", dst="N9", kind="writes"), Edge(id="E10", src="N3", dst="N9", kind="reads")]
    b = build_board(ctx)
    (state,) = [f for f in b.flows if f.tag == "state"]
    assert "N2" not in state.path and state.path[-2:] == ["N9", "N3"]
    assert "R::v" not in state.what and "N2" not in {n.id for n in b.nodes}


def test_the_overview_map_neither_links_parts_by_a_shared_sink_nor_counts_its_finding():
    from codetortoise.detectors.base import Finding
    from codetortoise.impact import SinkInfo
    ctx, _ = _synthetic(callers=("test_set", "api"))
    ctx.impact.sinks = {"N2": SinkInfo(field="N2", label="R::v", users=40, why="threshold")}
    ctx.cfg = ctx.cfg.model_copy(update={"board_max_nodes": 1})     # one part per changed function
    ctx.impact.changed.append("N3")                                        # peek, which reads R::v, is its own part
    ctx.impact.edges[0] = ctx.impact.edges[0].model_copy(update={"status": "added"})
    ctx.findings = [Finding(id="F1", kind="field_mutation", severity="info", title="set now writes R::v", summary="s",
                            nodes=["N1"], sink=True)]
    ov = build_boards(ctx).overview
    assert ov is not None and len(ov.clusters) == 2
    assert all(lk.fields == 0 for lk in ov.links) and ov.totals["findings"] == 0
    (mine,) = [cl for cl in ov.clusters if "N1" in cl.nodes]
    assert mine.findings == 0 and mine.finding_ids == ["F1"]


def test_a_sink_note_links_its_own_fields_finding_not_one_whose_name_starts_the_same():
    from codetortoise.detectors.base import Finding
    ctx = _sunk()
    sunk = lambda fid, title: Finding(id=fid, kind="field_mutation", severity="info", title=title,  # noqa: E731
                                      summary="s", nodes=["N1"], sink=True)
    ctx.findings = [sunk("F1", "set now writes R::vv"), sunk("F2", "set now writes R::v through a local alias")]
    (note,) = [i for i in build_board(ctx).impacts if i.channel == "state"]
    assert note.finding == "F2"


def test_the_about_line_counts_the_functions_the_impact_model_changed_not_the_diff_maps_guesses():
    from test_stories import _edit, _world

    from codetortoise.board import build_about
    from codetortoise.diffmap import FunctionChange
    c = _world([_edit("alpha", "src/a.c"), _edit("beta", "src/b.c")])
    c.dm.functions.append(FunctionChange(file="/w/src/a.c", depot="//d/w/src/a.c", qualname="ghost", name="ghost",
                                         kind="added", after_lines=(1, 9)))
    assert build_about(c).intent.startswith("2 function(s) changed in 2 file(s).")


def test_a_node_the_diff_map_thought_added_but_present_in_both_versions_is_modified():
    from codetortoise.board import _change_kind
    from codetortoise.diffmap import FunctionChange
    ch = FunctionChange(file="/w/a.c", depot="//d/a.c", qualname="alpha", name="alpha", kind="added", after_lines=(1, 9))
    assert _change_kind("changed", ch) == "modified"
    assert _change_kind("changed", ch.model_copy(update={"kind": "signature_changed"})) == "signature"
    assert _change_kind("added", None) == "added" and _change_kind("removed", ch) == "removed"


def _gains(ts: bool):
    """hal_write gains a return value (-2) and a new signature; old_user calls it and drops the result. With `ts`,
    old_user was parsed by tree-sitter, which knows the call only by name and not how its result is handled."""
    from test_stories import _by_name, _edit, _same, _world
    c = _world([_edit("hal_write", "hal/regs.c"), _same("old_user", "drv/old.c")], calls=[("old_user", "hal_write")])
    b = next(f for f in c.before[0].functions if f.name == "hal_write")
    a = next(f for f in c.after[0].functions if f.name == "hal_write")
    b.returns, a.returns, a.return_lines = ["0"], ["0", "-2"], {"0": a.start_line + 2, "-2": a.start_line + 3}
    a.signature = "int hal_write(int n)"
    call = c.after[0].calls[0]
    for e in c.impact.edges:                        # as build_impact draws them: at the call's file and line
        e.file, e.line = call.file, call.line
    if not ts:
        call.result_used = False
        return c
    return _by_name(c, {"old_user"})                 # the call keeps CallEdge's defaults: result used, compared with nothing


def test_a_call_known_by_name_makes_no_claim_about_how_its_result_is_handled():
    """Final review I1: tree-sitter never parses how a call handles its result, so a caller it parsed is told that much,
    not that it uses the result without checking it; and its one call site gets one signature mark, not a second
    "(name match)" one."""
    from codetortoise.board import _Ctx, build_impacts

    def marks(c):
        x = _Ctx(c)
        return sorted((i.line, i.severity, i.channel, i.text) for i in build_impacts(x) if x.label(i.node) == "old_user")

    sig = "calls hal_write, whose signature changed: `void hal_write(void)` → `int hal_write(int n)`"
    assert marks(_gains(ts=False)) == [(3, "warn", "contract", "result ignored — hal_write can now return -2"),
                                       (3, "warn", "signature", sig)]
    assert marks(_gains(ts=True)) == [
        (3, "info", "contract", "how it handles the result was not parsed (name match) — hal_write can now return -2"),
        (3, "warn", "signature", sig)]


def test_a_clang_caller_of_a_function_tree_sitter_parsed_is_marked_for_its_new_signature():
    """Round 3 Review Focus 5: a clang call now reaches a definition tree-sitter parsed, so its caller gets the
    signature mark a clang callee's caller gets."""
    from test_stories import _by_name, _edit, _same, _world

    from codetortoise.board import _Ctx, build_impacts
    c = _world([_edit("hal_write", "hal/regs.c"), _same("old_user", "drv/old.c")], calls=[("old_user", "hal_write")])
    next(f for f in c.after[0].functions if f.name == "hal_write").signature = "int hal_write(int n)"
    x = _Ctx(_by_name(c, {"hal_write"}))
    assert [(i.severity, i.channel, i.text) for i in build_impacts(x) if x.label(i.node) == "old_user"] == [
        ("warn", "signature", "calls hal_write, whose signature changed: `void hal_write(void)` → `int hal_write(int n)`")]


def test_every_part_of_a_function_counts_it_and_shows_it_as_its_own(monkeypatch):
    """A function with too many courses for one board is shown on several. Each is about it: none may say "0 files", or show the
    function as a visitor from another of its parts."""
    import codetortoise.board as board_mod
    from codetortoise.board import Flow
    ctx, _ = _synthetic()
    ctx.cfg = ctx.cfg.model_copy(update={"board_max_nodes": 5})
    flows = []
    for i in range(6):
        way = [f"N{20 + i}", f"N{30 + i}"]
        for n in way:
            ctx.impact.nodes[n] = Node(id=n, key=f"fn:c:@F@{n}", kind="function", label=n, layer=2)
        flows.append(Flow(id=f"FL{i + 1}", path=["N1", *way], tag="contract", lands=way[-1], severity="medium", text="t", what="w",
                          effect="e", check="c", cause="N1"))
    monkeypatch.setattr(board_mod, "build_flows", lambda x, impacts: flows)
    bs = build_boards(ctx)
    assert len(bs.overview.clusters) > 1 and sum("N1" in c.nodes for c in bs.overview.clusters) == 1
    assert [(len(c.files), c.changed) for c in bs.overview.clusters] == [(1, 1)] * len(bs.overview.clusters)
    assert [n.home for b in bs.clusters.values() for n in b.nodes if n.id == "N1"] == [None] * len(bs.clusters)
    assert bs.overview.totals["changed"] == 1
