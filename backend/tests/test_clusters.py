"""Clusters of a large change (spec 2026-10-03-large-change-boards §2), on synthetic impact graphs."""
from types import SimpleNamespace

from codetortoise.board import is_test_path
from codetortoise.clusters import cluster_change
from codetortoise.detectors.base import Finding
from codetortoise.impact import Edge, ImpactModel, Node


class G:
    """A tiny impact graph: functions by file, changed or not, with call and field edges."""

    def __init__(self):
        self.im = ImpactModel()
        self.flows = []

    def fn(self, label, file, changed=True, layer=None, line=None):
        nid = f"N{len(self.im.nodes) + 1}"
        self.im.nodes[nid] = Node(id=nid, key=f"c:{label}", label=label, file=f"/ws/{file}", layer=layer,
                                  line=line or len(self.im.nodes) + 1, status="changed" if changed else "unchanged")
        if changed:
            self.im.changed.append(nid)
        return nid

    def field(self, label):
        nid = f"N{len(self.im.nodes) + 1}"
        self.im.nodes[nid] = Node(id=nid, key=f"field:{label}", label=label, kind="field")
        return nid

    def edge(self, src, dst, kind="call", status="unchanged"):
        self.im.edges.append(Edge(id=f"E{len(self.im.edges) + 1}", src=src, dst=dst, kind=kind, status=status))

    def flow(self, cause, *path, severity="medium", findings=()):
        f = SimpleNamespace(id=f"FL{len(self.flows) + 1}", path=[*path, cause] if cause not in path else list(path),
                            cause=cause, severity=severity, findings=list(findings))
        self.flows.append(f)
        return f

    def run(self, findings=(), **kw):
        kw.setdefault("min_changed", 1)
        return cluster_change(self.im, self.flows, list(findings), is_test=self.is_test, **kw)

    def is_test(self, nid):
        return is_test_path(self.im.nodes[nid].file[len("/ws/"):]) if self.im.nodes[nid].file else False


def members(res):
    return sorted(sorted(c.members) for c in res.clusters)


def test_changed_code_joins_by_calls_and_shared_fields_but_not_by_a_common_helper():
    g = G()
    log = g.fn("log", "util/log.c", changed=False)
    a, b = g.fn("uart_send", "drv/uart.c"), g.fn("uart_write", "drv/uart.c")
    c, d = g.fn("logger_flush", "svc/logger.c"), g.fn("logger_put", "svc/logger.c")
    buf = g.field("Logger::buf")
    g.edge(a, b)
    g.edge(c, buf, "writes", "added")
    g.edge(d, buf, "reads", "removed")
    for n in (a, b, c, d):
        g.edge(n, log)                                       # everyone calls the logger: no join
    assert members(g.run()) == sorted([sorted([a, b]), sorted([c, d])])


def test_only_field_accesses_the_change_added_or_removed_join_code_and_are_required():
    g = G()
    a, b = g.fn("uart_send", "drv/uart.c"), g.fn("logger_put", "svc/logger.c")
    cfg, buf = g.field("Uart::cfg"), g.field("Logger::buf")
    g.edge(a, cfg, "reads")
    g.edge(b, cfg, "reads")                                  # both read it, as they did before the change
    g.edge(a, buf, "writes", "added")
    res = g.run()
    assert members(res) == sorted([[a], [b]])
    send = next(c for c in res.clusters if a in c.members)
    assert buf in send.required and cfg not in send.required


def test_changed_test_code_is_its_own_cluster():
    g = G()
    a = g.fn("uart_send", "drv/uart.c")
    t = g.fn("test_uart_send", "tests/test_uart.c")
    g.edge(t, a)
    res = g.run()
    assert members(res) == sorted([[a], [t]])
    assert next(c for c in res.clusters if t in c.members).test is True


def test_a_cluster_over_the_budget_splits_by_directory_then_packs_a_file():
    g = G()
    chain = [g.fn(f"d{i}", "drv/a.c") for i in range(20)] + [g.fn(f"s{i}", "svc/b.c") for i in range(20)]
    for x, y in zip(chain, chain[1:], strict=False):
        g.edge(x, y)                                          # one connected group of 40
    res = g.run()
    assert [len(c.members) for c in sorted(res.clusters, key=lambda c: c.name)] == [20, 20]
    one = G()
    fns = [one.fn(f"f{i}", "drv/a.c", line=i + 1) for i in range(40)]
    for x, y in zip(fns, fns[1:], strict=False):
        one.edge(x, y)
    packed = one.run()
    assert sorted(len(c.members) for c in packed.clusters) == [10, 30]
    assert all(len(c.required) <= 30 for c in packed.clusters)


def test_files_share_a_board_while_they_fit():
    g = G()
    fns = [g.fn(f"{f}{i}", f"drv/{f}.c") for f in "abc" for i in range(12)]
    for x, y in zip(fns, fns[1:], strict=False):
        g.edge(x, y)                                          # one group of 36 in three files of 12
    assert sorted(len(c.members) for c in g.run().clusters) == [12, 24]


def test_one_function_with_too_many_flows_is_split_into_flow_groups():
    g = G()
    f = g.fn("uart_send", "drv/uart.c")
    for i in range(20):
        g.flow(f, g.fn(f"caller{i}", "app/x.c", changed=False), g.fn(f"top{i}", "app/y.c", changed=False))
    res = g.run()
    parts = sorted(res.clusters, key=lambda c: c.part)
    assert [c.part for c in parts] == [(1, 2), (2, 2)]
    assert [len(c.required) <= 30 for c in parts] == [True, True]
    assert sorted(fid for c in parts for fid in c.flows) == sorted(fl.id for fl in g.flows)   # each flow once
    assert parts[0].members == [f] and parts[1].members == [] and res.home[f] == parts[0].id
    assert parts[0].name.endswith("uart_send (1 of 2)") and parts[1].name.endswith("uart_send (2 of 2)")


def test_small_clusters_merge_into_the_nearest_directory_but_not_across_top_directories():
    g = G()
    it = [g.fn(f"t{i}", "tests/iter/t.c") for i in range(4)]
    src = [g.fn(f"s{i}", "src/a.c") for i in range(4)]
    for chain in (it, src):
        for x, y in zip(chain, chain[1:], strict=False):
            g.edge(x, y)
    p, q = g.fn("pack_t", "tests/pack/p.c"), g.fn("graph_t", "tests/graph/g.c")
    z = g.fn("fuzz", "fuzzers/f.c")
    assert members(g.run(min_changed=3)) == sorted([sorted([*it, p, q]), sorted(src), [z]])


def test_small_clusters_merge_within_a_directory_first():
    g = G()
    a, b, c = g.fn("a", "drv/x.c"), g.fn("b", "drv/x.c"), g.fn("c", "drv/y.c")
    z = g.fn("z", "svc/z.c")
    g.edge(b, c)
    res = g.run(min_changed=3)
    assert members(res) == sorted([sorted([a, b, c]), [z]])


def test_too_many_clusters_merge_and_say_how_many():
    g = G()
    for i in range(5):
        g.fn(f"f{i}", f"d{i}/x.c")
    res = g.run(max_clusters=3)
    assert len(res.clusters) == 3 and res.merged_over_limit == 2
    assert sorted(m for c in res.clusters for m in c.members) == sorted(g.im.changed)


def test_names_order_ids_and_placement():
    g = G()
    a, b = g.fn("uart_send", "drv/uart/uart.c", layer=1), g.fn("uart_init", "drv/uart/uart.c", layer=1)
    c = g.fn("logger_flush", "svc/logger/log.c", layer=2)
    d = g.fn("regs_write", "drv/uart/regs.c", layer=0)
    g.edge(a, b)
    g.edge(a, d)
    f1 = Finding(id="F1", kind="contract", severity="high", title="t", nodes=[c], evidence=[], summary="s")
    f2 = Finding(id="F2", kind="contract", severity="medium", title="t", nodes=[a], evidence=[], summary="s")
    res = g.run(findings=[f2, f1])
    assert [(c_.id, c_.name, c_.risk) for c_ in res.clusters] == [("C1", "svc/logger", "high"), ("C2", "drv/uart", "medium")]
    uart = res.clusters[1]
    assert uart.level == 1 and uart.also == [0] and uart.findings == ["F2"]
    assert res.home[a] == "C2" and res.home[c] == "C1"


def test_two_clusters_in_one_directory_are_told_apart_by_their_main_function():
    g = G()
    a, b = g.fn("uart_send", "drv/uart.c"), g.fn("uart_tx", "drv/uart.c")
    c, d = g.fn("uart_init", "drv/uart.c"), g.fn("uart_cfg", "drv/uart.c")
    g.edge(a, b)
    g.edge(c, d)
    names = sorted(c_.name for c_ in g.run(min_changed=1).clusters)
    assert names[0].startswith("drv · ") and names[1].startswith("drv · ") and names[0] != names[1]


def test_a_cluster_spanning_top_directories_is_named_by_them():
    g = G()
    a, b = g.fn("rt_write", "deps/reftable/basics.c"), g.fn("refdb_write", "src/libgit2/refdb.c")
    g.edge(b, a)
    assert [c.name for c in g.run().clusters] == ["deps/reftable + src/libgit2"]


def test_unchanged_nodes_live_on_a_board_that_shows_them_preferring_their_directory():
    g = G()
    a = g.fn("uart_send", "drv/uart.c")
    s_ = g.fn("logger_put", "svc/logger.c")
    t = g.fn("stats_add", "svc/stats.c")
    land = g.fn("logger_flush", "svc/logger.c", changed=False)
    only = g.fn("dma_kick", "svc/dma.c", changed=False)
    g.flow(a, land)
    g.flow(t, land)
    g.flow(a, only)
    res = g.run()
    by_member = {m: c.id for c in res.clusters for m in c.members}
    assert res.home[land] == by_member[t] != by_member[s_]  # both boards show it: the one in its directory (svc)
    assert res.home[only] == by_member[a]                    # only drv's board shows it: it lives there, not a visitor



def test_parts_in_different_directories_never_share_a_board():
    g = G()
    fns = [g.fn(f"a{i}", "app/x.c") for i in range(12)] + [g.fn(f"d{i}", "drv/y.c") for i in range(12)]
    fns += [g.fn(f"s{i}", "svc/z.c") for i in range(12)]
    for x, y in zip(fns, fns[1:], strict=False):
        g.edge(x, y)                                          # 36 in three top directories: three boards
    assert sorted(c.name for c in g.run().clusters) == ["app", "drv", "svc"]


def test_one_function_touching_too_many_fields_is_one_cluster_not_a_part():
    g = G()
    f = g.fn("pcre_compile2", "deps/pcre.c")
    for i in range(40):
        g.edge(f, g.field(f"compile_data::f{i}"), "writes", "added")
    g.flow(f, g.fn("caller", "src/regexp.c", changed=False))
    (c,) = g.run().clusters
    assert c.part is None and c.members == [f] and c.name == "deps" and len(c.flows) == 1


def test_the_cluster_limit_holds_when_functions_are_split_by_their_flows():
    g = G()
    fns = [g.fn(f"f{i}", f"d{i}/x.c") for i in range(40)]
    for i, f in enumerate(fns):                               # each needs two boards for its 20 flows: 80 parts
        for j in range(20):
            g.flow(f, g.fn(f"c{i}_{j}", f"d{i}/c.c", changed=False), g.fn(f"t{i}_{j}", f"d{i}/t.c", changed=False))
    res = g.run(max_clusters=60)
    assert len(res.clusters) <= 60 and res.merged_over_limit > 0
    assert sorted(fid for c in res.clusters for fid in c.flows) == sorted(fl.id for fl in g.flows)
    assert sorted(m for c in res.clusters for m in c.members) == sorted(fns)


def test_past_the_cluster_limit_tests_merge_with_tests_first():
    g = G()
    t1, f1 = g.fn("test_uart", "drv/test_uart.c"), g.fn("uart_send", "drv/uart.c")
    f2, t2 = g.fn("svc_run", "svc/x.c"), g.fn("test_lib", "lib/test_lib.c")
    res = g.run(max_clusters=3)
    assert members(res) == sorted([sorted([t1, t2]), [f1], [f2]])
    assert next(c for c in res.clusters if t1 in c.members).test


def test_a_cluster_merged_past_the_limit_with_code_is_not_a_test_cluster():
    g = G()
    f1, t1 = g.fn("uart_send", "drv/uart.c"), g.fn("test_uart", "drv/test_uart.c")
    (c,) = g.run(max_clusters=1).clusters
    assert sorted(c.members) == sorted([f1, t1]) and not c.test


def test_a_shared_sink_joins_no_code_and_no_board_requires_it():
    from codetortoise.impact import SinkInfo
    g = G()
    a, b = g.fn("uart_send", "drv/uart.c"), g.fn("logger_put", "svc/logger.c")
    buf = g.field("log_t::buf")
    g.edge(a, buf, "writes", "added")
    g.edge(b, buf, "writes", "added")
    assert members(g.run()) == [sorted([a, b])]
    g.im.sinks = {buf: SinkInfo(field=buf, label="log_t::buf", users=300, why="threshold")}
    res = g.run()
    assert members(res) == sorted([[a], [b]])
    assert all(buf not in c.required for c in res.clusters)


def test_a_shared_sink_finding_stays_on_its_cluster_but_never_sets_its_risk():
    from codetortoise.detectors.base import Finding
    g = G()
    a = g.fn("uart_send", "drv/uart.c")
    sunk = Finding(id="F1", kind="field_mutation", severity="low", title="t", summary="s", nodes=[a], sink=True)
    (c,) = g.run([sunk]).clusters
    assert c.findings == ["F1"] and c.risk is None


def test_where_a_node_of_several_parts_lives_does_not_follow_the_risk():
    """Its home is on the board that a reviewer gets, who isn't told which part is the riskier (spec 2026-12-27 §4)."""
    homes = []
    for risky in (0, 1):
        g = G()
        fns = [g.fn("uart_send", "drv/uart.c"), g.fn("logger_put", "svc/logger.c")]
        land = g.fn("report", "app/main.c", changed=False)
        for f in fns:
            g.flow(f, land)
        res = g.run([Finding(id="F1", kind="contract", severity="high", title="x", nodes=[fns[risky]], summary="")])
        assert next(c for c in res.clusters if fns[risky] in c.members).id == "C1"
        homes.append(next(c.name for c in res.clusters if c.id == res.home[land]))
    assert homes[0] == homes[1]


def _hub(order, severities, more=()):
    """A function with six courses, five nodes to a board. `order`: the courses, the riskiest first; `severities`: theirs, each
    with a finding of its own; `more`: findings that no course shows."""
    g = G()
    hub = g.fn("hub", "a/hub.c")
    via = [(g.fn(f"top{i}", f"b/t{i}.c", changed=False), g.fn(f"mid{i}", f"b/m{i}.c", changed=False)) for i in range(6)]
    found = [Finding(id=f"F{n}", kind="contract", severity=s, title=f"t{n}", nodes=[hub], summary="")
             for n, s in enumerate(severities, 1)] + [
        Finding(id=f"G{n}", kind="contract", severity=s, title="g", nodes=[hub], summary="") for n, s in enumerate(more, 1)]
    course = {}
    for n, (i, s) in enumerate(zip(order, severities, strict=True), 1):
        course[g.flow(hub, *via[i], severity=s, findings=[f"F{n}"]).id] = i
    res = g.run(found, max_nodes=5)
    return res, hub, course, [f.id for f in found]


FALLING = ("high", "medium", "low", "low", "info", "info")


def test_the_creators_parts_of_a_function_are_numbered_by_the_risk_of_their_own_flows():
    told = []
    for order in ([3, 0, 1, 2, 4, 5], [5, 4, 3, 2, 1, 0], [0, 1, 2, 3, 4, 5]):
        res, hub, course, found = _hub(order, FALLING)
        assert [(c.id, c.part, c.name) for c in res.clusters] == [
            (f"C{i}", (i, 3), f"a · hub ({i} of 3)") for i in (1, 2, 3)]
        first = res.clusters[0]
        assert first.flows[0] == "FL1" and first.risk == "high" and "F1" in first.findings
        rank = ["high", "medium", "low", "info"]
        for c in res.clusters:                                       # each has the risk and the findings of its own flows
            assert c.risk == FALLING[int(c.flows[0][2:]) - 1] and c.findings == ["F" + f[2:] for f in c.flows]
        assert [rank.index(c.risk) for c in res.clusters] == sorted(rank.index(c.risk) for c in res.clusters)
        assert sorted(i for c in res.clusters for i in c.findings) == sorted(found)
        assert sorted(f for c in res.clusters for f in c.flows) == sorted(course)
        told.append({c.told: (sorted(course[f] for f in c.flows), sorted(c.required), c.members) for c in res.clusters})
        assert res.home[hub] == next(c.id for c in res.clusters if c.members)
    assert told[0] == told[1] == told[2] and {*told[0]} == {f"a · hub ({i} of 3)" for i in (1, 2, 3)}


def test_a_finding_of_several_parts_is_listed_once_and_one_without_a_flow_is_not_lost():
    """What a function does may be one finding with a flow to every caller: each part that shows one has its risk."""
    g = G()
    hub = g.fn("hub", "a/hub.c")
    for i in (5, 4, 3, 2, 1, 0):
        g.flow(hub, g.fn(f"top{i}", f"b/t{i}.c", changed=False), g.fn(f"mid{i}", f"b/m{i}.c", changed=False),
               severity="high", findings=["F1"])
    f = [Finding(id=i, kind="contract", severity=s, title=i, nodes=[hub], summary="", sink=i == "F3")
         for i, s in (("F1", "high"), ("F2", "low"), ("F3", "high"))]
    res = g.run(f, max_nodes=5)
    assert [c.risk for c in res.clusters] == ["high"] * 3 and res.clusters[0].flows[0] == "FL1"
    assert [c.findings for c in res.clusters] == [["F1", "F2", "F3"], [], []]
    res, *_ = _hub([3, 0, 1, 2, 4, 5], ["low"] * 6, more=["high"])            # graver than all that its flows show
    assert [c.risk for c in res.clusters] == ["high", "low", "low"] and "G1" in res.clusters[0].findings


def test_parts_of_a_function_stand_in_their_order_past_nine():
    g = G()
    hub = g.fn("hub", "a/hub.c")
    for i in range(12):
        g.flow(hub, *(g.fn(f"n{i}_{k}", f"b/{i}.c", changed=False) for k in range(2 if i else 1)))
    parts = [c.part for c in g.run(max_nodes=3).clusters]
    assert parts == [(i, 12) for i in range(1, 13)]
