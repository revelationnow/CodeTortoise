def by_label(im):
    return {n.label: n for n in im.nodes.values()}


def test_changed_nodes_and_layers(analysed):
    im = analysed.impact
    nodes = by_label(im)
    assert sorted(im.nodes[n].label for n in im.changed) == ["hal_write", "uart_send"]
    assert nodes["uart_send"].status == "changed" and nodes["uart_send"].layer == 2
    assert nodes["main"].layer == 4 and nodes["Stats::tx"].kind == "field"


def test_new_data_edges_are_added(analysed):
    im = analysed.impact
    nodes = by_label(im)
    edges = {(im.nodes[e.src].label, e.kind, im.nodes[e.dst].label): e for e in im.edges}
    assert edges[("uart_send", "writes", "Stats::tx")].status == "added"
    assert edges[("uart_send", "writes", "Uart::errors")].status == "added"
    assert edges[("logger_flush", "call", "uart_send")].status == "unchanged"
    assert ("logger_write", "writes", "Logger::uart") not in edges  # passing lg->uart on is not a field write
    flow = next(f for f in im.flows if f.root == nodes["uart_send"].id)
    assert [im.nodes[n].label for n in flow.nodes] == ["uart_send", "hal_write", "logger_flush", "logger_write", "main"]


def test_blast_radius_call_and_data(analysed):
    im = analysed.impact
    blast = {im.nodes[b.node].label: b for b in im.blast}
    assert blast["logger_flush"].hop == 1 and blast["logger_flush"].via == "call"
    assert blast["uart_errors"].via == "data"  # reads Uart::errors, newly written by uart_send
    assert blast["main"].hop == 2
    assert blast["uart_init"].score > blast["logger_flush"].score  # main is an entry point two layers up
    assert [im.nodes[p].label for p in blast["main"].path] == ["main", "uart_init", "hal_write"]


def test_header_fanout_counts_tus_by_layer(analysed):
    im = analysed.impact
    fan = {f.header.split("/")[-1]: f for f in im.fanout}
    assert fan["uart.h"].total_tus == 3
    assert fan["uart.h"].by_layer == {"L2: driver": 1, "L3: service": 1, "L4: app": 1}


def test_heuristic_fan_in_is_capped(analysed, fx):
    from codetortoise.config import AnalysisConfig
    from codetortoise.impact import build_impact
    from codetortoise.index.symbols import SymbolIndex
    from codetortoise.tu_select import TuSelection

    a = analysed
    uart = [p for p in a.sel.selected if p.endswith("driver/uart.c")]
    only_uart = TuSelection(selected=uart)
    before = [f for f in a.before if f.tu.file in uart]
    after = [f for f in a.after if f.tu.file in uart]
    idx = SymbolIndex(fx.root.parent / "cap.db")
    idx.build(fx.root)
    open_im = build_impact(before, after, a.cs, only_uart, idx, a.layers, AnalysisConfig(module_min_files=1))
    labels = {n.label for n in open_im.nodes.values() if n.confidence == "heuristic"}
    assert {"logger_write", "logger_flush"} <= labels
    capped = build_impact(before, after, a.cs, only_uart, idx, a.layers,
                          AnalysisConfig(module_min_files=1, heuristic_fanin_cap=1))
    assert "logger_flush" not in {n.label for n in capped.nodes.values()}
    assert capped.capped == {"uart_send": 2}


def _fn(usr, name, file, line, **kw):
    from codetortoise.facts.model import Function
    return Function(usr=usr, qualname=name, name=name, signature="", return_type="", file=file, start_line=line,
                    end_line=line + 5, **kw)


def _call(caller, name, file, line):
    from codetortoise.facts.model import CallEdge
    return CallEdge(caller=caller, callee=f"name:{name}", callee_name=name, file=file, line=line, confidence="heuristic")


def test_calls_known_only_by_name_reach_the_function_of_that_name():
    from codetortoise.config import AnalysisConfig
    from codetortoise.facts.model import Facts, FieldAccess, TuInfo
    from codetortoise.impact import build_impact
    from codetortoise.tu_select import TuSelection
    from codetortoise.vcs.model import ChangeSet

    hal = Facts(tu=TuInfo(file="/w/hal.c", variant="after"),
                functions=[_fn("c:@F@hal_write", "hal_write", "/w/hal.c", 1),
                           _fn("c:hal.c@F@probe", "probe", "/w/hal.c", 10, is_static=True)])
    dsp = Facts(tu=TuInfo(file="/w/dsp.c", variant="after"),
                functions=[_fn("c:dsp.c@F@probe", "probe", "/w/dsp.c", 1, is_static=True)])
    drv = Facts(tu=TuInfo(file="/w/drv.c", variant="after", confidence="degraded"),
                functions=[_fn("c:@F@drv_run", "drv_run", "/w/drv.c", 1)],
                calls=[_call("c:@F@drv_run", "hal_write", "/w/drv.c", 2), _call("c:@F@drv_run", "probe", "/w/drv.c", 3)],
                fields=[FieldAccess(fn="c:@F@drv_run", field="name:size", field_name="size", record="", path="?.size",
                                    root_kind="unknown", mode="write", file="/w/drv.c", line=4, confidence="heuristic")])
    tool = Facts(tu=TuInfo(file="/w/tool.c", variant="after", extractor="treesitter", confidence="failed"),
                 functions=[_fn("ts:/w/tool.c#main", "main", "/w/tool.c", 1)],
                 calls=[_call("ts:/w/tool.c#main", "hal_write", "/w/tool.c", 2)])
    hal.calls.append(_call("c:@F@hal_write", "probe", "/w/hal.c", 3))
    im = build_impact([], [hal, dsp, drv, tool], ChangeSet(cls=[], files=[]),
                      TuSelection(selected=["/w/hal.c", "/w/dsp.c", "/w/drv.c", "/w/tool.c"]), None, None,
                      AnalysisConfig(module_min_files=1))
    edges = {(im.nodes[e.src].key, e.kind, im.nodes[e.dst].key): e.confidence for e in im.edges}
    assert edges[("c:@F@drv_run", "call", "c:@F@hal_write")] == "heuristic"
    assert edges[("ts:/w/tool.c#main", "call", "c:@F@hal_write")] == "heuristic"
    assert edges[("c:@F@hal_write", "call", "c:hal.c@F@probe")] == "heuristic"        # a static of its own file
    assert edges[("c:@F@drv_run", "call", "name:probe")] == "heuristic"              # two files' statics: unresolved
    assert edges[("c:@F@drv_run", "writes", "field:name:size")] == "heuristic"
    assert not any(n.key == "name:hal_write" for n in im.nodes.values())


def _clang_call(callee, name, line):
    from codetortoise.facts.model import CallEdge
    return CallEdge(caller="c:@F@send", callee=callee, callee_name=name, file="/w/u.c", line=line)


def _mixed(calls, *ts_files):
    """The impact model of send (clang, /w/u.c) making `calls`, beside files tree-sitter parsed: (path, functions)."""
    from codetortoise.config import AnalysisConfig
    from codetortoise.facts.model import Facts, TuInfo
    from codetortoise.impact import build_impact
    from codetortoise.tu_select import TuSelection
    from codetortoise.vcs.model import ChangeSet
    u = Facts(tu=TuInfo(file="/w/u.c", variant="after"), functions=[_fn("c:@F@send", "send", "/w/u.c", 1)], calls=calls)
    ts = [Facts(tu=TuInfo(file=p, variant="after", extractor="treesitter", confidence="failed"), functions=fns)
          for p, fns in ts_files]
    return build_impact([], [u, *ts], ChangeSet(cls=[], files=[]), TuSelection(selected=["/w/u.c", *(p for p, _ in ts_files)]),
                        None, None, AnalysisConfig(module_min_files=1))


def test_a_clang_call_to_a_function_tree_sitter_parsed_reaches_its_definition():
    """Round 2 final review M6: clang names a callee by its USR; a function defined in a file clang could not parse is
    keyed ts:…, so the call drew a node of its own and never reached the definition. It reaches the one tree-sitter
    function of its qualified name now (by name, so heuristic); a USR no function has, such as a library's, keeps its
    node."""
    im = _mixed([_clang_call("c:@F@only", "only", 2), _clang_call("c:@F@memcpy", "memcpy", 3)],
                ("/w/v.c", [_fn("ts:/w/v.c#only", "only", "/w/v.c", 1)]))
    edges = {(im.nodes[e.src].key, im.nodes[e.dst].key): e.confidence for e in im.edges if e.kind == "call"}
    assert edges == {("c:@F@send", "ts:/w/v.c#only"): "heuristic", ("c:@F@send", "c:@F@memcpy"): "precise"}
    assert not any(n.key == "c:@F@only" for n in im.nodes.values())


def test_a_clang_call_reaches_no_tree_sitter_function_that_shares_only_part_of_its_name():
    """Round 3 Review Focus 4, a guard: a USR goes only to the one tree-sitter function of its whole qualified name — a
    method call `Cls::init` never reaches a free `init`, and `probe`, defined in two files, is reached by neither."""
    im = _mixed([_clang_call("c:@S@Cls@F@init#", "Cls::init", 2), _clang_call("c:@F@probe", "probe", 3)],
                ("/w/v.c", [_fn("ts:/w/v.c#init", "init", "/w/v.c", 1), _fn("ts:/w/v.c#probe", "probe", "/w/v.c", 10)]),
                ("/w/w.c", [_fn("ts:/w/w.c#probe", "probe", "/w/w.c", 1)]))
    edges = {(im.nodes[e.src].key, im.nodes[e.dst].key): e.confidence for e in im.edges if e.kind == "call"}
    assert edges == {("c:@F@send", "c:@S@Cls@F@init#"): "precise", ("c:@F@send", "c:@F@probe"): "precise"}


def test_a_clang_call_reaches_no_static_function_of_a_file_tree_sitter_parsed():
    """Round 3 final review I2: tree-sitter never said which functions were static, so a clang call to an external
    `init` that no parsed file defines reached the one tree-sitter `init`: another file's own static one, which C keeps
    from other files. Tree-sitter reads the storage class as clang does now: that call stays unresolved, and one to a
    function the file shares (`probe`) still reaches it."""
    from codetortoise.facts.clang_extractor import TuRequest
    from codetortoise.facts.treesitter_extractor import extract_tu_treesitter
    text = "static int init(void)\n{\n\treturn 0;\n}\n\nint probe(void)\n{\n\treturn 1;\n}\n"
    ts = extract_tu_treesitter(TuRequest(file="/w/v.c", args=[], variant="after", unsaved={"/w/v.c": text}))
    im = _mixed([_clang_call("c:@F@init", "init", 2), _clang_call("c:@F@probe", "probe", 3)], ("/w/v.c", ts.functions))
    edges = {(im.nodes[e.src].key, im.nodes[e.dst].key): e.confidence for e in im.edges if e.kind == "call"}
    assert edges == {("c:@F@send", "c:@F@init"): "precise", ("c:@F@send", "ts:/w/v.c#probe"): "heuristic"}


def test_the_impact_model_names_its_shared_sinks_and_the_blast_radius_skips_them(analysed):
    from codetortoise.config import AnalysisConfig
    from codetortoise.impact import build_impact

    a = analysed
    assert a.impact.sinks == {}                         # the fixture's fields have few users
    cfg = AnalysisConfig(module_min_files=1)
    plain = build_impact(a.before, a.after, a.cs, a.sel, None, a.layers, cfg)
    data = lambda im: {im.nodes[b.node].label for b in im.blast if b.via == "data"}    # noqa: E731
    assert "uart_errors" in data(plain)
    im = build_impact(a.before, a.after, a.cs, a.sel, None, a.layers, cfg, marked=["Uart::errors"])
    assert [(s.label, s.why) for s in im.sinks.values()] == [("Uart::errors", "marked")]
    assert "uart_errors" not in data(im)


def test_an_impact_model_stored_before_sinks_loads_without_them():
    from codetortoise.impact import ImpactModel
    assert ImpactModel.model_validate({"nodes": {}, "edges": []}).sinks == {}


def test_name_matches_over_the_cap_count_each_function_once(analysed):
    from codetortoise.config import AnalysisConfig
    from codetortoise.impact import build_impact
    from codetortoise.index.symbols import MemberRow

    class Index:                                # 60 references to a written field's name, from 3 functions
        def callers_of(self, name):
            return []

        def member_refs(self, name):
            return [MemberRow(fn=f"f{i % 3}", path=f"/x/{i % 3}.c", line=i, is_write=False) for i in range(60)]

        def transitive_includers(self, path):
            return {f"/x/{i}.c" for i in range(3)}

    a = analysed
    im = build_impact(a.before, a.after, a.cs, a.sel, Index(), a.layers, AnalysisConfig(module_min_files=1))
    assert im.capped_fields["Uart::errors"] == 3 and "Uart::errors" not in im.capped    # callers' names stay apart


SPLIT_C = """int first(void) { return 1; }
int alpha(int v)
{
#ifdef OPT_A
  if (v == 1) { return 2; }
  else
  {
#endif
    v++;
    return 0;
#ifdef OPT_A
  }
#endif
}
""" + "".join(f"int g{i}(int v) {{ if (v) {{ return v + {i}; }} return {i}; }}\n" for i in range(6))


def test_an_edit_inside_a_function_whose_braces_an_ifdef_splits_marks_that_function_and_no_other(tmp_path):
    from codetortoise.config import AnalysisConfig
    from codetortoise.facts.clang_extractor import TuRequest, extract_tu
    from codetortoise.impact import build_impact
    from codetortoise.tu_select import TuSelection
    from codetortoise.vcs.model import ChangeSet, ClMeta, FileChange

    c = tmp_path / "a.c"
    c.write_text(SPLIT_C)
    p = str(c.resolve())
    after = SPLIT_C.replace("v++;", "v += 2;")
    cs = ChangeSet(cls=[ClMeta(cl=1, status="pending")],
                   files=[FileChange(depot="//d/a.c", local=p, action="edit", before=SPLIT_C, after=after)])
    before_f = [extract_tu(TuRequest(file=p, args=["-xc"], variant="before", unsaved={p: SPLIT_C}))]
    after_f = [extract_tu(TuRequest(file=p, args=["-xc"], variant="after", unsaved={p: after}))]
    im = build_impact(before_f, after_f, cs, TuSelection(selected=[p]), None, None, AnalysisConfig(module_min_files=1))
    assert [(im.nodes[n].label, im.nodes[n].status) for n in im.changed] == [("alpha", "changed")]


def test_an_edit_in_a_file_no_parse_reached_marks_no_same_named_function_elsewhere():
    from codetortoise.config import AnalysisConfig
    from codetortoise.facts.model import Facts, TuInfo
    from codetortoise.impact import build_impact
    from codetortoise.tu_select import TuSelection
    from codetortoise.vcs.model import ChangeSet, ClMeta, FileChange

    beta = _fn("c:b.c@F@beta", "beta", "/w/b.c", 1, is_static=True)
    cs = ChangeSet(cls=[ClMeta(cl=1, status="pending")], files=[
        FileChange(depot="//d/a.c", local="/w/a.c", action="edit", before="int beta(void) { return 1; }\n",
                   after="int beta(void) { return 2; }\n")])
    im = build_impact([Facts(tu=TuInfo(file="/w/b.c", variant="before"), functions=[beta])],
                      [Facts(tu=TuInfo(file="/w/b.c", variant="after"), functions=[beta])], cs,
                      TuSelection(selected=["/w/b.c"]), None, None, AnalysisConfig(module_min_files=1))
    assert im.changed == []            # a.c's beta was never parsed, and b.c's beta is another function


def test_a_functions_line_is_the_after_sides(analysed):
    line = {n.label: n.line for n in analysed.impact.nodes.values()}
    assert line["uart_errors"] == 27          # 19 before the change: uart_send grew above it
    assert line["uart_send"] == 11
