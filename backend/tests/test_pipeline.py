import subprocess
import sys

import pytest
from helpers import make_services

from codetortoise.config import AnalysisConfig
from codetortoise.facts.model import Facts, Function, TuInfo
from codetortoise.health import run_health
from codetortoise.impact import build_impact
from codetortoise.paths import canon
from codetortoise.pipeline import collect_snippets, run_review
from codetortoise.tu_select import TuSelection
from codetortoise.vcs.gitfixture import GitFixtureSource
from codetortoise.vcs.model import ChangeSet, ClMeta, FileChange
from codetortoise.vcs.p4runner import P4Error


def stages(svc, rid):
    return {s["name"]: s["status"] for s in svc.store.list_stages(rid)}


def test_full_review_without_llm_or_swarm(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    assert stages(svc, rid) == {"ingest": "ok", "swarm_read": "degraded", "diffmap": "ok", "tu_select": "ok",
                                "layers": "ok", "facts": "ok", "impact": "ok", "detectors": "ok", "pieces": "ok",
                                "stories": "ok", "review": "ok", "verdicts": "ok", "board": "ok", "llm": "degraded",
                                "reading": "ok", "design": "ok", "finalize": "ok"}
    msgs = {s["name"]: s["message"] for s in svc.store.list_stages(rid)}
    assert msgs["pieces"].endswith("target(s): compile_commands")
    assert msgs["stories"].endswith("by the rules (no strong model configured)")
    assert msgs["review"] == "no strong model: 6 finding(s) left to the detectors and the AI's side-effect pass"
    assert msgs["reading"] == "1 thread(s), 0 connection(s) shown, 5 check(s); fixed thread text (no strong model)"
    assert msgs["design"] == "3 component(s), 3 walk-through(s), 1 condition(s)"
    design = svc.store.get_blob(rid, "reading_design")
    assert [w["title"] for w in design["walks"]] == ["From `main` through `hal_write`", "When `len > 64`",
                                                     "When `len > 64` is false"]
    reading = svc.store.get_blob(rid, "reading")
    assert [t["stories"] for t in reading["threads"]] == [["S2", "S1"]] and reading["headline"]["rules_only"]
    assert svc.store.get_blob(rid, "story_reading:S1")["thread"] == "T1"
    ss = svc.store.get_blob(rid, "stories")
    assert all(s["targets"] == ["compile_commands"] and s["pieces"] for s in ss["stories"])
    review = svc.store.get_review(rid)
    assert review["status"] == "degraded" and review["risk"] == "high"
    assert len(svc.store.list_findings(rid)) == 6
    sb = svc.store.get_blob(rid, "storyboard")
    assert [c["name"] for c in sb["chapters"]][:3] == ["L0: cpp, include/hal", "L1: hal", "L2: driver"]
    assert [c["cl"] for c in svc.store.list_cls(rid)] == [101, 102]
    assert svc.store.list_cls(rid)[0]["description"].startswith("uart:")
    board = svc.store.get_blob(rid, "board")
    # the state flow stays, neutral: its side effect hasn't been judged a hazard (no AI here)
    assert [(f["tag"], f["severity"]) for f in board["flows"]] == [("contract", "medium"), ("contract", "medium"),
                                                                   ("state", "info")]
    assert "not assessed" in next(s["message"] for s in svc.store.list_stages(rid) if s["name"] == "verdicts")
    assert all(n["path"].startswith("//fixture/") for n in board["nodes"] if n["kind"] == "function")
    assert board["about"]["intent_source"] == "template"
    assert all(n["files"] for n in board["nodes"]) and all(f["files"] for f in board["flows"])   # tags stored (spec §14.3)
    findings = {f.id: f for f in svc.store.list_findings(rid)}
    assert all(f.files for f in findings.values() if f.kind != "header_fanout")
    # header fan-out evidence lists layers by name, which come from directory names: unknown
    assert all(f.files is None for f in findings.values() if f.kind == "header_fanout")
    # F6: the field Uart::errors is declared in uart.h; other accessors are named in its evidence
    assert findings["F6"].files == ["//fixture/driver/uart.c", "//fixture/driver/uart.h"]
    # F3: "callers must be re-checked: uart_init, uart_send" names functions in uart.c
    assert findings["F3"].files == ["//fixture/driver/uart.c", "//fixture/hal/regs.c"]
    assert [w["files"] for w in board["about"]["why"]] == [findings[w["finding"]].files for w in board["about"]["why"]]


def test_ingest_failure_skips_dependent_stages(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [999])
    run_review(rid, svc)
    st = stages(svc, rid)
    assert st["ingest"] == "failed" and st["diffmap"] == "skipped" and st["detectors"] == "skipped"
    assert "CL 999 not found" in svc.store.list_stages(rid)[0]["message"]
    assert svc.store.get_review(rid)["status"] == "failed"


class OnlyDocs:
    def load(self, cls):
        return ChangeSet(cls=[ClMeta(cl=1, status="pending")],
                         files=[FileChange(depot="//d/README.md", local="/nowhere/README.md", action="edit",
                                           before="a", after="b")])


def test_change_without_c_code_completes(fx, tmp_path):
    svc = make_services(fx, tmp_path, source=OnlyDocs())
    rid = svc.store.create_review("t", "owner", [1])
    run_review(rid, svc)
    st = stages(svc, rid)
    assert st["impact"] == "ok" and st["detectors"] == "ok"
    assert svc.store.list_findings(rid) == []
    assert svc.store.get_blob(rid, "storyboard")["risk"] == "low"
    assert st["board"] == "ok" and svc.store.get_blob(rid, "board")["flows"] == []


def test_health_ready_on_fixture_and_gates_on_empty_compile_db(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rep = run_health(svc)
    assert rep.ready and rep.libclang.startswith("clang version")
    assert {c.name: c.ok for c in rep.checks}["llm endpoint"] is False  # warning only
    svc.cdb.entries.clear()
    assert run_health(svc).ready is False


def test_a_health_look_reports_the_library_it_prepared_though_another_look_chooses_again(fx, tmp_path, monkeypatch):
    """Two Health page looks at once: one's again() can have the default library chosen again between the other's
    prepare() and its report (review of branch deferred-minors-2, deferred minor); the look reports what it
    prepared."""
    svc = make_services(fx, tmp_path)
    tc = svc.toolchain
    real = tc.prepare

    def raced():
        got = real()
        tc.libclang = None                       # another look's again(): chosen and described again when next used
        return got
    monkeypatch.setattr(tc, "prepare", raced)
    rep = run_health(svc)
    assert {c.name: c.ok for c in rep.checks}["libclang"] and rep.libclang.startswith("clang version")


class FakeClientRunner:
    def __init__(self, root, alt=()):
        self.root, self.alt = root, alt

    def run(self, command, *args):
        assert command == "client"
        rec = {"Root": self.root}
        rec.update({f"AltRoots{i}": a for i, a in enumerate(self.alt)})
        return [rec]


def test_health_p4_client_root_compared_canonically(fx, tmp_path):
    link = tmp_path / "ws-link"
    link.symlink_to(fx.root)
    svc = make_services(fx, tmp_path)
    svc.cfg.workspace.vcs = "p4"
    svc.cfg.workspace.client = "ws"
    svc.cfg.workspace.root = link
    svc.p4 = FakeClientRunner(str(fx.root.resolve()) + "/")
    assert {c.name: c.ok for c in run_health(svc).checks}["p4 client"] is True
    svc.p4 = FakeClientRunner("/somewhere/else", alt=[str(link)])
    assert {c.name: c.ok for c in run_health(svc).checks}["p4 client"] is True
    svc.p4 = FakeClientRunner("/somewhere/else")
    assert {c.name: c.ok for c in run_health(svc).checks}["p4 client"] is False


def test_stripped_flags_are_learned_for_the_workspace(fx, tmp_path):
    from codetortoise.toolchain.compile_db import CompileDb, CompileEntry
    svc = make_services(fx, tmp_path)
    svc.cdb.entries[:] = [CompileEntry(e.file, e.directory, e.args + ("-mcpu=vendorcore",)) for e in svc.cdb.entries]
    svc.cdb.__init__(list(svc.cdb.entries))
    rid = svc.store.create_review("t", "owner", [101])
    run_review(rid, svc)
    assert "-mcpu=vendorcore" in svc.toolchain.strip
    facts_msg = next(s["message"] for s in svc.store.list_stages(rid) if s["name"] == "facts")
    assert "-mcpu=vendorcore" in facts_msg
    assert "-mcpu=vendorcore" in run_health(svc).strip_flags
    again = make_services(fx, tmp_path)  # persisted per workspace
    assert "-mcpu=vendorcore" in again.toolchain.strip
    assert isinstance(again.cdb, CompileDb)


def test_malformed_llm_reply_still_stores_storyboard(fx, tmp_path):
    import httpx

    from codetortoise.llm.client import LlmClient
    llm = LlmClient("http://llm/v1", "k", "m", sleep=lambda s: None,
                    transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"choices": None})))
    svc = make_services(fx, tmp_path, llm=llm)
    rid = svc.store.create_review("t", "owner", [101])
    run_review(rid, svc)
    assert stages(svc, rid)["llm"] == "degraded"
    sb = svc.store.get_blob(rid, "storyboard")
    # the side effect the AI couldn't judge stays neutral: the contract change sets the risk
    assert sb is not None and sb["risk"] == "medium" and "unexpected LLM response" in sb["llm_error"]
    assert stages(svc, rid)["verdicts"] == "degraded"


def test_llm_text_stored_by_a_review_records_its_prompt_files(fx, tmp_path):
    import json

    import httpx

    from codetortoise.llm.client import LlmClient
    cites = [f"N{i}" for i in range(1, 40)] + [f"F{i}" for i in range(1, 10)]

    def reply(req):
        user = json.loads(req.content)["messages"][1]["content"]
        out = ({"verdicts": []} if "Judge each side effect" in user else
               {"explanation": "e"} if "Explain the risk" in user else
               {"narrative": "n", "cites": cites} if "narrative for this architectural layer" in user else
               {"what": "w", "title": "t", "cites": cites} if "Describe this call flow" in user else
               {"summary": "s", "risk": "high", "cites": cites})
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(out)}}]})
    llm = LlmClient("http://llm/v1", "k", "m", sleep=lambda s: None, transport=httpx.MockTransport(reply))
    svc = make_services(fx, tmp_path, llm=llm)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    board = svc.store.get_blob(rid, "board")
    # the summary prompt includes the header fan-out findings, whose layer lists are unknown: so is the intent
    assert board["about"]["intent_source"] == "llm" and board["about"]["intent_files"] is None
    llm_flows = [f for f in board["flows"] if f["what_source"] == "llm"]
    assert llm_flows and all(f["what_files"] and set(f["files"]) <= set(f["what_files"]) for f in llm_flows)
    # the up-front pass: the summary, the top 3 flows, the top behaviour stories (the fixture has 2) and the high
    # findings; the rest are explained on demand (spec 2026-10-03 §3, 2026-10-04 §4, review workspace §4.4)
    found = svc.store.list_findings(rid)
    assert len(llm_flows) == 3 and any(f.severity == "high" for f in found)
    assert all((f.explanation is not None) == (f.severity == "high") for f in found)
    usage = svc.ledger.usage(rid)
    assert usage["by_purpose"] == {"verdict": 1, "flow": 3, "story": 2, "finding": 2, "summary": 1,
                                   "story_account": 2}, usage["by_purpose"]          # an account per behaviour story
    assert usage["by_person"] == {"pipeline": 11}                      # the fixture's 3 high findings, under the cap of 5


def test_the_llm_stage_reports_text_dropped_for_breaking_the_style(fx, tmp_path):
    import json

    import httpx

    from codetortoise.llm.client import LlmClient
    cites = [f"N{i}" for i in range(1, 40)] + [f"F{i}" for i in range(1, 10)]

    def reply(req):
        user = json.loads(req.content)["messages"][1]["content"]
        out = ({"explanation": "It is fine."} if "Explain the risk" in user else
               {"narrative": "n", "cites": cites} if "narrative for this architectural layer" in user else
               {"what": "Please simply look!", "cites": cites} if "Describe this call flow" in user else
               {"summary": "s", "risk": "high", "cites": cites})
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(out)}}]})
    svc = make_services(fx, tmp_path, llm=LlmClient("http://llm/v1", "k", "m", sleep=lambda s: None,
                                                    transport=httpx.MockTransport(reply)))
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    llm = next(s for s in svc.store.list_stages(rid) if s["name"] == "llm")
    assert llm["status"] == "ok" and llm["message"] == "3 AI output(s) broke the house style and were dropped"
    assert all(f["what_source"] == "template" for f in svc.store.get_blob(rid, "board")["flows"])

class WarningSource:
    def __init__(self, inner):
        self.inner = inner

    def load(self, cls):
        cs = self.inner.load(cls)
        cs.warnings.append("//fixture/x.c: not in client view (not analysed)")
        return cs


def test_ingest_warnings_degrade_but_continue(fx, tmp_path, fx_source):
    svc = make_services(fx, tmp_path, source=WarningSource(fx_source))
    rid = svc.store.create_review("t", "owner", [101])
    run_review(rid, svc)
    st = stages(svc, rid)
    assert st["ingest"] == "degraded" and st["impact"] == "ok"
    assert "not in client view" in svc.store.list_stages(rid)[0]["message"]
    assert svc.store.get_review(rid)["status"] == "degraded"


def test_index_is_built_with_compile_db_include_dirs(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    seen = {}
    real_build = svc.index.build

    def spy(root, workers=0, include_dirs=None, **kw):
        seen["include_dirs"], seen["seeds"] = include_dirs, kw.get("seeds")
        return real_build(root, workers=workers, include_dirs=include_dirs, **kw)

    svc.index.build = spy
    rid = svc.store.create_review("t", "owner", [101])
    run_review(rid, svc)
    root = str(fx.root.resolve())
    assert seen["include_dirs"] == [f"{root}/include", root]
    assert seen["seeds"] and all(f.startswith(root) for f in seen["seeds"])          # compile-DB scope by default


def test_facts_stage_parses_field_follow_up_tus(fx, tmp_path, monkeypatch):
    from codetortoise import pipeline
    svc = make_services(fx, tmp_path)
    svc.cfg.analysis.caller_hops = 0  # initial selection: driver/uart.c only
    logger = str((fx.root / "service/logger.c").resolve())
    seen = {}

    def fake_follow_up(changed, after, index, cdb, sel, cfg):
        seen["changed"] = sorted(changed)
        seen["after_files"] = [f.tu.file.split("/")[-1] for f in after]
        return [logger]

    monkeypatch.setattr(pipeline, "field_follow_up", fake_follow_up)
    rid = svc.store.create_review("t", "owner", [101])
    run_review(rid, svc)
    assert seen["after_files"] == ["uart.c"] and seen["changed"] == ["c:@F@uart_send"]      # what attribution found
    sel = svc.store.get_blob(rid, "selection")
    assert logger in sel["selected"] and sel["hops"][logger] == 1
    parsed = {f["tu"]["file"].split("/")[-1] for f in svc.store.get_blob(rid, "facts_before")}
    assert parsed == {"uart.c", "logger.c"}
    msg = next(s["message"] for s in svc.store.list_stages(rid) if s["name"] == "facts")
    assert "1 follow-up TU(s)" in msg


def test_layer_cache_is_invalidated_by_algorithm_version(fx, tmp_path, monkeypatch):
    from codetortoise import layers as layers_mod
    from codetortoise.layers import LayerModel
    svc = make_services(fx, tmp_path)
    svc.build_index()
    first = svc.layers.get()
    stale = LayerModel(root=first.root, generation=first.generation, layers=[], module_level={"x": 0})
    svc.store.kv_put(svc.layers._key(), stale)
    monkeypatch.setattr(layers_mod, "ALGORITHM_VERSION", layers_mod.ALGORITHM_VERSION + 1)
    fresh = make_services(fx, tmp_path)
    assert fresh.layers.get().module_level != {"x": 0}


class NoWhere(GitFixtureSource):
    def depots_for(self, locals_):
        raise P4Error("p4 where: connect failed")


def test_board_without_depot_paths_for_context_nodes_is_degraded(fx, tmp_path):
    svc = make_services(fx, tmp_path, source=NoWhere(fx.root))
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    st = {s["name"]: s for s in svc.store.list_stages(rid)}
    assert st["board"]["status"] == "degraded" and "connect failed" in st["board"]["message"]
    board = svc.store.get_blob(rid, "board")
    paths = {n["label"]: n["path"] for n in board["nodes"]}
    assert paths["uart_send"] == "//fixture/driver/uart.c" and paths["main"] is None
    assert len(board["flows"]) == 3
    # the files Perforce could not name are unknown, never guessed (spec §14.3)
    tags = {n["label"]: n["files"] for n in board["nodes"]}
    assert tags["uart_send"] == ["//fixture/driver/uart.c"] and tags["main"] is None
    assert all(f["files"] is None for f in board["flows"])                    # every flow starts at main
    f4 = next(f for f in svc.store.list_findings(rid) if f.id == "F4")      # evidence in service/logger.c
    assert f4.files is None
    assert st["board"]["message"].count("connect failed") == 1              # one lookup, not one per caller



class NoLogger(GitFixtureSource):
    """Perforce answers for every file but service/logger.c."""
    def depots_for(self, locals_):
        return {p: d for p, d in super().depots_for(locals_).items() if not p.endswith("service/logger.c")}


def test_one_failed_lookup_leaves_that_files_items_unknown_not_guessed_from_callers(fx, tmp_path):
    svc = make_services(fx, tmp_path, source=NoLogger(fx.root))
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    board = svc.store.get_blob(rid, "board")
    tags = {n["label"]: n["files"] for n in board["nodes"]}
    assert tags["logger_write"] is None and tags["logger_flush"] is None and tags["main"] == ["//fixture/app/main.c"]
    assert all(i["files"] is None for i in board["impacts"] if i["node"] in ("N3", "N5"))
    flows = {f["id"]: f["files"] for f in board["flows"]}
    assert flows["FL1"] is None and flows["FL2"] is not None and flows["FL3"] is None   # FL2 avoids logger.c

def test_depot_resolver_asks_the_source_only_about_workspace_files():
    from codetortoise.pipeline import depot_resolver
    asked = []

    class Src:
        def depots_for(self, locals_):
            asked.append(list(locals_))
            return {p: "//d" + p[3:] for p in locals_}
    cs = ChangeSet(cls=[ClMeta(cl=1, status="pending")],
                   files=[FileChange(depot="//d/a.c", local="/ws/a.c", action="edit", before="", after="")])
    notes: list[str] = []
    resolve = depot_resolver(Src(), cs, "/ws", notes)
    got = resolve(["/ws/a.c", "/ws/b/c.h", "/usr/include/stdio.h", "/wsx/d.c"])
    assert got == {"/ws/a.c": "//d/a.c", "/ws/b/c.h": "//d/b/c.h"}
    assert asked == [["/ws/b/c.h"]] and notes == []
    assert resolve(["/ws/b/c.h", "/ws/e.c"]) == {"/ws/b/c.h": "//d/b/c.h", "/ws/e.c": "//d/e.c"}
    assert asked == [["/ws/b/c.h"], ["/ws/e.c"]]                       # each workspace file is asked about once


def test_depot_resolver_failure_keeps_changed_files_and_notes_why():
    from codetortoise.pipeline import depot_resolver

    class Src:
        def depots_for(self, locals_):
            raise P4Error("p4 where: connect failed")
    cs = ChangeSet(cls=[ClMeta(cl=1, status="pending")],
                   files=[FileChange(depot="//d/a.c", local="/ws/a.c", action="edit", before="", after="")])
    notes: list[str] = []
    assert depot_resolver(Src(), cs, "/ws", notes)(["/ws/a.c", "/ws/b.c"]) == {"/ws/a.c": "//d/a.c"}
    assert notes == ["depot paths unavailable for context nodes: P4Error: p4 where: connect failed"]


def test_an_endpoint_without_a_scheme_or_with_a_bare_name_is_still_judged():
    from codetortoise.health import remote_host
    assert remote_host("api.example.com/v1") == "api.example.com"
    assert remote_host("127.0.0.1:1234/v1") is None and remote_host("192.168.1.20:8080") is None
    assert remote_host("http://gpubox:8080/v1") == "gpubox"


def test_health_says_a_bare_name_may_be_on_this_network(fx, tmp_path):
    from codetortoise.config import StrongLlmConfig
    from codetortoise.services import make_strong
    svc = make_services(fx, tmp_path)
    svc.cfg.llm.strong = StrongLlmConfig(base_url="http://gpubox:8080/v1", model="big")
    svc.strong = make_strong(svc.cfg)
    svc.strong.ping = lambda: False
    check = {c.name: c for c in run_health(svc).checks}["strong model endpoint"]
    assert check.detail.endswith("; code from reviewed changes is sent to gpubox (a bare name: check whether it is on "
                                 "this network)")


def test_health_checks_the_strong_model_and_says_where_code_is_sent(fx, tmp_path):
    from codetortoise.config import StrongLlmConfig
    from codetortoise.services import make_strong
    for url, remote in (("https://api.example.com/v1", True), ("http://127.0.0.1:1234/v1", False),
                        ("http://192.168.1.20:8080/v1", False), ("http://localhost:1/v1", False)):
        svc = make_services(fx, tmp_path)
        svc.cfg.llm.strong = StrongLlmConfig(base_url=url, model="big")
        svc.strong = make_strong(svc.cfg)
        svc.strong.ping = lambda: False                     # no network in tests
        check = {c.name: c for c in run_health(svc).checks}["strong model endpoint"]
        assert check.hard is False and check.detail.startswith(f"{url} (big)")
        assert check.detail.endswith("; code from reviewed changes is sent to api.example.com") == remote
    svc = make_services(fx, tmp_path)
    assert {c.name: c for c in run_health(svc).checks}["strong model endpoint"].detail == "not configured (stories by rules)"


def _strong(svc, answer, model="big"):
    from scripted_llm import ScriptedLlm

    from codetortoise.config import StrongLlmConfig
    svc.cfg.llm.strong = StrongLlmConfig(base_url="http://127.0.0.1:9/v1", model=model)
    svc.strong = ScriptedLlm(answer, model)
    return svc.strong


def _one_story_per_cl(system, user):
    """Every piece of a CL in one story (the pieces' cards name their CL); every finding reviewed as no hazard, citing
    the first node its prompt shows."""
    import re

    from scripted_llm import design_answer, intro_answer
    if "CHECKS BY CAUSE (id" in user:
        return design_answer(user)
    if "THREAD DETAILS (id" in user:
        return intro_answer(user)
    if "QUESTION:" in user:
        node = re.search(r"\bN\d+\b", user.split("FINDINGS:", 1)[1])[0]
        return {"action": "answer", "verdicts": [{"finding": f, "verdict": "no_hazard", "reason": "Nothing reads it.",
                                                  "cites": [node]} for f in re.findall(r"^(F\d+) \[", user, re.M)]}
    if "STORIES (key | title" in user:
        return {"related": [], "merge": []}
    if "THREADS (id" in user:
        rows = re.findall(r"^(T\d+) \|.*?\| (S\d+)", user, re.M)
        first = dict(re.findall(r"^(T\d+) \|.*\n  files \(changed functions\): (\S+) \(", user, re.M))

        def pick(t):
            f = first.get(t)
            return {"files": [f], "modules": [f.rsplit("/", 1)[0] + "/"] if "/" in f else []} if f else {}
        return {"threads": [{"id": t, "name": "UART driver changes", "purpose": "This changes the UART driver.",
                             "cites": [sid], **pick(t)} for t, sid in rows],
                "whole": "The change reworks the UART driver. Its callers see new results.", "whole_cites": ["T1"],
                "connections": []}
    by_cl: dict[str, list[str]] = {}
    for pid, cl in re.findall(r"^(P\d+)  .*? · CL (\d+)", user, re.M):
        by_cl.setdefault(cl, []).append(pid)
    return {"action": "answer", "stories": [
        {"key": f"cl{cl}", "title": f"Changes of CL {cl}", "purpose": "This changes the UART driver.",
         "pieces": [{"id": p, "reason": "starts_purpose" if i == 0 else "same_feature"} for i, p in enumerate(ids)]}
        for cl, ids in sorted(by_cl.items())]}


def test_the_strong_model_forms_the_stories_and_a_rerun_of_the_same_change_reuses_them(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    llm = _strong(svc, _one_story_per_cl)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    msg = next(s for s in svc.store.list_stages(rid) if s["name"] == "stories")
    assert msg["status"] == "ok" and msg["message"].startswith("2 stories formed by big, ")
    assert msg["message"].endswith("piece(s) placed, 0 unsorted")
    ss = svc.store.get_blob(rid, "stories")["stories"]
    assert {s["title"] for s in ss if s["source"] == "tier1"} == {"Changes of CL 101", "Changes of CL 102"}
    brief = svc.store.get_brief(rid)
    assert brief["model"] == "big" and brief["complete"] and brief["overview"].startswith("CHANGE: 2 CLs")
    calls = len(llm.prompts)
    run_review(rid, svc)                                            # unchanged: the brief is reused
    assert len(llm.prompts) == calls
    assert "reused" in next(s["message"] for s in svc.store.list_stages(rid) if s["name"] == "stories")
    run_review(rid, svc, fresh=True)                                # the owner asked for fresh stories
    assert len(llm.prompts) == calls * 2


def test_the_upfront_ai_pass_starts_each_finding_s_prompt_from_the_brief(fx, tmp_path):
    from scripted_llm import ScriptedLlm

    from codetortoise.llm.brief_context import HEAD
    weak = ScriptedLlm(lambda s, u: {})
    svc = make_services(fx, tmp_path, llm=weak)

    def hazard(system, user):
        out = _one_story_per_cl(system, user)
        for v in out.get("verdicts", []):
            v["verdict"] = "hazard"
        return out
    _strong(svc, hazard)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    explained = [p for p in weak.prompts if "Explain the risk of this finding" in p]
    assert explained and all(p.startswith(HEAD) and "VERDICT (strong model): hazard" in p for p in explained)


def test_a_strong_model_that_fails_leaves_the_rules_stories_and_says_so(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    _strong(svc, lambda s, u: RuntimeError("the endpoint is down"))
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    st = next(s for s in svc.store.list_stages(rid) if s["name"] == "stories")
    assert st["status"] == "degraded"
    assert ("chunk 1: big: RuntimeError: the endpoint is down; fresh try: RuntimeError: the endpoint is down; the rules "
            "grouped its pieces") in st["message"]
    assert {s["source"] for s in svc.store.get_blob(rid, "stories")["stories"]} == {"rules"}
    assert svc.store.get_brief(rid)["complete"] is False


def test_the_strong_model_reviews_each_story_s_findings_and_tier_2_leaves_them_alone(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    llm = _strong(svc, _one_story_per_cl)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    msgs = {s["name"]: (s["status"], s["message"]) for s in svc.store.list_stages(rid)}
    assert msgs["review"] == ("ok", "6 finding(s) judged by big: 0 hazard(s), 0 to confirm, 6 no hazard")
    assert msgs["verdicts"] == ("ok", "all 2 side effect(s) judged by the strong model")
    findings = svc.store.list_findings(rid)
    assert {(f.severity, f.verdict, f.verdict_source) for f in findings} == {("info", "no_hazard", "tier1")}
    assert all(f.verdict_cites for f in findings)
    brief = svc.store.get_brief(rid)
    assert len(brief["verdicts"]) == 6 and "drv" not in brief["facts"] and len(brief["facts"]) == 6
    calls = len(llm.prompts)
    run_review(rid, svc)                                            # the brief brings its verdicts: no call at all
    assert len(llm.prompts) == calls and len(svc.store.get_brief(rid)["verdicts"]) == 6


def test_the_strong_model_names_the_threads_once_and_a_rerun_reuses_the_text(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    llm = _strong(svc, _one_story_per_cl)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    reading = svc.store.get_blob(rid, "reading")
    assert {t["name"] for t in reading["threads"]} == {"UART driver changes"} and reading["whole_source"] == "llm"
    t1 = reading["threads"][0]
    assert t1["files_source"] == "llm" and len(t1["files"]) == 1
    msg = next(s["message"] for s in svc.store.list_stages(rid) if s["name"] == "reading")
    assert msg.endswith("thread text by big; introduction by big")
    asked = sum("THREADS (id" in p for p in llm.prompts)
    run_review(rid, svc)
    assert sum("THREADS (id" in p for p in llm.prompts) == asked == 1
    assert svc.store.get_blob(rid, "reading")["whole_source"] == "llm"
    assert svc.store.get_blob(rid, "reading")["threads"][0]["files"] == t1["files"]      # the cached pick


def test_a_connection_the_strong_model_rewords_is_marked_and_a_rerun_from_the_cache_marks_it_too(fx, tmp_path):
    def reworded(system, user):
        out = _one_story_per_cl(system, user)
        if "THREADS (id" in user and "THREAD DETAILS (id" not in user:
            out["connections"] = [{"a": "T1", "b": "T2", "text": "both start from `main`"}]
        return out
    svc = make_services(fx, tmp_path)
    llm = _strong(svc, reworded)
    rid = svc.store.create_review("t", "owner", [101, 102, 103, 104])
    run_review(rid, svc)

    def conns():
        return [(k["text"], k["text_source"], k["fixed"]) for k in svc.store.get_blob(rid, "reading")["connections"]]
    assert conns() == [("both start from `main`", "llm", "both run inside `main`")]
    asked = sum("THREADS (id" in p for p in llm.prompts)
    run_review(rid, svc)
    assert sum("THREADS (id" in p for p in llm.prompts) == asked == 1                  # the second run read the cache…
    assert conns() == [("both start from `main`", "llm", "both run inside `main`")]     # …and still knows whose words they are


def test_a_four_cl_review_reads_as_three_connected_threads(fx, tmp_path):
    """CLs 103–104 add a logger level across two CLs (one thread meeting the UART thread in `main`) and an engine
    change tied to the rest only by CL 104 (spec 2026-10-07-review-reading §13)."""
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101, 102, 103, 104])
    run_review(rid, svc)
    r = svc.store.get_blob(rid, "reading")
    titles = {s["id"]: s["title"] for s in svc.store.get_blob(rid, "stories")["stories"]}
    assert [[titles[s] for s in t["stories"]] for t in r["threads"]] == [
        ["`hal_write`'s signature changed; `uart_init` calls it",
         "`uart_send` can now return -2; `logger_flush` ignores it (1 more effect)"],
        ["Other changes in `service` (`logger_init`)", "Other changes in `service` (`logger_level`)"],
        ["Other changes in `cpp`"]]
    assert [t["cls"] for t in r["threads"]] == [[101, 102], [103, 104], [104]]
    assert [(k["a"], k["b"], k["kind"], k["text"]) for k in r["connections"] if k["shown"]] == [
        ("T1", "T2", "caller", "both run inside `main`"), ("T2", "T3", "bundled", "nothing besides arriving in CL 104")]
    assert [(k["kind"], k["thread"]) for k in r["checks"]] == [
        ("confirm", "T1"), ("confirm", "T1"), ("caller", "T1"), ("result", "T1"), ("reader", "T1"), ("ask", "T3")]
    assert r["whole"] == "A and B: both run inside `main`; B and C: nothing besides arriving in CL 104."     # no "3 threads"
    assert "`service/logger.h` header change → 2 files rebuild" in [b["text"] for b in r["build_impact"]]


def test_a_rerun_that_builds_no_reading_leaves_none_behind(fx, tmp_path, monkeypatch):
    from codetortoise import pipeline
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    assert svc.store.get_blob(rid, "reading") and svc.store.blob_keys(rid, "story_reading:")
    assert svc.store.get_blob(rid, "reading_design")

    def boom(*a, **k):
        raise RuntimeError("broken")
    monkeypatch.setattr(pipeline, "build_stories", boom)                       # the stories fail: nothing to read
    run_review(rid, svc)
    assert svc.store.get_blob(rid, "reading") is None and svc.store.blob_keys(rid, "story_reading:") == []
    assert svc.store.get_blob(rid, "reading_design") is None
    monkeypatch.undo()
    run_review(rid, svc)
    assert svc.store.get_blob(rid, "reading")
    monkeypatch.setattr(pipeline, "build_boards", boom)                        # the board fails: reading is skipped
    run_review(rid, svc)
    assert stages(svc, rid)["reading"] == "skipped"
    assert svc.store.get_blob(rid, "reading") is None and svc.store.blob_keys(rid, "story_reading:") == []
    assert svc.store.get_blob(rid, "reading_design") is None


def test_a_later_cl_rewriting_an_earlier_ones_line_is_a_rewrite_and_each_story_reads_only_the_cls_in_its_code(fx, tmp_path):
    """CL 105 rewrites the line CL 103 added in `logger_init`; CL 104 adds `logger_level` (phase 2 §4)."""
    svc = make_services(fx, tmp_path)
    logger = "//fixture/service/logger.c"
    rid = svc.store.create_review("t", "owner", [103, 104, 105])
    run_review(rid, svc)
    r = svc.store.get_blob(rid, "reading")
    rewrite = {"by": 105, "of": 103, "file": logger, "function": "logger_init", "lines": 1, "line": 7}
    assert r["rewrites"] == [rewrite] and r["gaps"] == []
    assert list(svc.store.get_blob(rid, "lines")) == [logger]                     # only files several CLs edit
    titles = {s["title"]: s["id"] for s in svc.store.get_blob(rid, "stories")["stories"]}
    init = svc.store.get_blob(rid, f"story_reading:{titles['Other changes in `service` (`logger_init`)']}")
    level = svc.store.get_blob(rid, f"story_reading:{titles['Other changes in `service` (`logger_level`)']}")
    assert (init["cl_order"], init["rewrites"], init["where"][0]["cls"]) == ([103, 105], [rewrite], [103, 105])
    assert (level["cl_order"], level["rewrites"]) == ([104], [])
    rid = svc.store.create_review("t", "owner", [103, 105])                       # CL 104 is outside this review
    run_review(rid, svc)
    assert svc.store.get_blob(rid, "reading")["gaps"] == [{"file": logger, "after_cl": 103, "before_cl": 105,
                                                              "same_base": False}]   # CL 104 came between: not one base


def test_a_review_run_prunes_requests_older_than_the_retention(fx, tmp_path):
    from datetime import UTC, datetime, timedelta

    from codetortoise.llm import request_log
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101, 102])
    call = svc.ledger.reserve(rid, None, "flow", "x", "m")
    old = (datetime.now(UTC) - timedelta(days=30)).isoformat(timespec="seconds")
    request_log.write(svc.store, call, rid, [{"seq": 1, "sent_at": old, "elapsed_ms": 1, "url": "/v1/chat/completions",
                                              "model": "m", "status": 200, "error": None, "stop_reason": "stop",
                                              "truncated": False, "repair": False, "max_output_tokens": None,
                                              "prompt_tokens": 1, "completion_tokens": 1, "request": {}, "response": "{}"}])
    run_review(rid, svc)
    assert request_log.rows(svc.store, rid) == []


def test_shared_sinks_from_the_yaml_and_the_owners_marks_quiet_a_review(fx, tmp_path, monkeypatch):
    from helpers import make_config

    from codetortoise import pipeline
    from codetortoise.services import build_services

    seen = []
    real = pipeline.prepare_facts
    monkeypatch.setattr(pipeline, "prepare_facts", lambda x, fs, *a, **k: (seen.extend(fs), real(x, fs, *a, **k))[1])
    svc = build_services(make_config(fx, tmp_path, analysis={"module_min_files": 1, "workers": 1,
                                                             "sink_fields": ["Stats::*"]}))
    svc.store.kv_put("sink_marks", ["Uart::errors"])
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    sinks = {(s["label"], s["why"]) for s in svc.store.get_blob(rid, "impact")["sinks"].values()}
    assert {("Stats::tx", "listed"), ("Uart::errors", "marked")} <= sinks
    sunk = {f.title for f in svc.store.list_findings(rid) if f.sink}
    assert {"uart_send now writes Stats::tx through a local alias",
            "uart_send now writes Uart::errors through a local alias"} <= sunk
    assert seen and not any(f.sink for f in seen)             # the strong model's facts never cover a sink
    reading = svc.store.get_blob(rid, "reading")
    assert not [k for k in reading["checks"] if k["kind"] == "reader"]
    assert {"Stats::tx", "Uart::errors"} <= {h["label"] for h in reading["sinks"]}
    assert [f["tag"] for f in svc.store.get_blob(rid, "board")["flows"]] == ["contract", "contract"]   # no state flow
    import re
    told = {f["id"] for f in svc.store.get_blob(rid, "story_findings") if f.get("sink")}
    cards = " ".join(p["card"] for p in svc.store.get_blob(rid, "pieces")["pieces"])
    assert told and not any(re.search(rf"\b{i} \(", cards) for i in told)      # tier 1 never sees a sink
    quiet = {f.id for f in svc.store.list_findings(rid) if f.sink}
    stories = svc.store.get_blob(rid, "stories")["stories"]
    assert any(set(st["findings"]) & quiet for st in stories)                       # listed under its story...
    assert all(st["counts"]["findings"] == len(set(st["findings"]) - quiet) for st in stories)   # ...never counted


def test_the_strong_model_introduces_the_review_once_a_rerun_reuses_it_and_a_fresh_run_asks_again(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    llm = _strong(svc, _one_story_per_cl)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    r = svc.store.get_blob(rid, "reading")
    assert r["whole_source"] == r["route_source"] == "llm"
    assert {t["intro_source"] for t in r["threads"]} == {"llm"}
    assert [s["thread"] for s in r["route"]] == [t["id"] for t in r["threads"]]
    asked = lambda: sum("THREAD DETAILS (id" in p for p in llm.prompts)     # noqa: E731
    assert asked() == 1
    first = llm.prompts.index(next(p for p in llm.prompts if "THREAD DETAILS (id" in p))
    assert any("THREADS (id" in p for p in llm.prompts[:first])            # after the thread text
    run_review(rid, svc)
    assert asked() == 1 and svc.store.get_blob(rid, "reading")["route_source"] == "llm"
    run_review(rid, svc, fresh=True)
    assert asked() == 2


def test_an_introduction_that_fails_its_checks_keeps_the_rules_text_and_says_so(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    _strong(svc, lambda s, u: {} if "THREAD DETAILS (id" in u else _one_story_per_cl(s, u))
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    st = next(s for s in svc.store.list_stages(rid) if s["name"] == "reading")
    assert st["status"] == "degraded"
    assert "; introduction by big; introduction: the whole, " in st["message"]
    assert st["message"].endswith("thread(s) and the route kept the fixed text")
    r = svc.store.get_blob(rid, "reading")
    assert r["route_source"] == "template" and r["route"] and r["whole_source"] == "llm"     # the threads call's whole
    assert all(t["intro"].startswith(f"{len(t['stories'])} stor") for t in r["threads"])
    assert svc.store.get_blob(rid, "intro_text") is None


def test_without_a_strong_model_the_reading_has_the_rules_introduction(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    r = svc.store.get_blob(rid, "reading")
    assert [s["thread"] for s in r["route"]] == [t["id"] for t in r["threads"]] and r["route_source"] == "template"
    assert all("Starts with “" in t["intro"] and t["intro_source"] == "template" for t in r["threads"])
    assert all(t["files"] and t["files_source"] == "template" for t in r["threads"])


def _weak(svc, answer, model="small"):
    from scripted_llm import ScriptedLlm
    svc.llm = ScriptedLlm(answer, model)
    return svc.llm


def _account_answer(system, user):
    """A passing account for any account prompt (spec 2026-10-12 §1); every other weak-model call fails, so its stage
    keeps its fixed text."""
    import re
    if "Write a reviewer's account" not in user:
        return RuntimeError("not scripted")
    cites = re.search(r"^CITE FROM: (.*)$", user, re.M)[1].split(", ")[:1]
    flows = re.findall(r"^FLOW (FL\d+) \| ", user, re.M)
    return {"sections": [
        {"kind": "purpose", "cites": cites, "text": "This story changes what uart_send reports. You see it in its callers."},
        *({"kind": "flow", "flow": f, "cites": cites,
           "text": "The caller reaches uart_send on this path. The new result changes what it gets back."} for f in flows),
        {"kind": "effects", "cites": cites, "text": "Code that reads the result now sees a new value. Check the readers you own."}]}


def _behaviour(svc, rid):
    return [s for s in svc.store.get_blob(rid, "stories")["stories"] if s["kind"] == "behaviour" and not s["collapsed"]]


def test_the_weak_model_writes_each_behaviour_storys_account_once_and_a_fresh_run_asks_again(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    llm = _weak(svc, _account_answer)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    stories = _behaviour(svc, rid)
    assert stories
    for s in stories:
        acc = svc.store.get_blob(rid, f"story_reading:{s['id']}")["account"]
        assert acc[0]["heading"] == "What it is for" and acc[-1]["heading"] == "What it means for the rest"
        assert all(p["kind"] == "flow" for p in acc[1:-1])
    st = next(s for s in svc.store.list_stages(rid) if s["name"] == "reading")
    assert f"; {len(stories)} story account(s)" in st["message"]
    asked = lambda: sum("Write a reviewer's account" in p for p in llm.prompts)     # noqa: E731
    assert asked() == len(stories)
    run_review(rid, svc)
    assert asked() == len(stories)
    assert svc.store.get_blob(rid, f"story_reading:{stories[0]['id']}")["account"]     # reused, not lost
    run_review(rid, svc, fresh=True)
    assert asked() == 2 * len(stories)


def test_without_a_weak_model_no_story_has_an_account_and_the_stage_says_nothing_of_them(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    assert all(not svc.store.get_blob(rid, f"story_reading:{s['id']}")["account"] for s in _behaviour(svc, rid))
    st = next(s for s in svc.store.list_stages(rid) if s["name"] == "reading")
    assert "account" not in st["message"]


def test_when_every_account_call_fails_the_reading_is_degraded_and_says_why(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    _weak(svc, lambda s, u: RuntimeError("the endpoint is down"))
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    st = next(s for s in svc.store.list_stages(rid) if s["name"] == "reading")
    assert st["status"] == "degraded"
    assert "story account(s) not written: RuntimeError: the endpoint is down" in st["message"]
    assert svc.store.get_blob(rid, "reading") is not None                     # the reading itself still stands


def test_when_no_account_survives_and_some_calls_failed_the_reading_is_degraded(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    seen = []

    def answer(system, user):
        if "Write a reviewer's account" not in user:
            return RuntimeError("not scripted")
        seen.append(user)
        return RuntimeError("timed out") if len(seen) == 1 else {"sections": []}    # the rest answer, but say nothing
    _weak(svc, answer)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    assert len(seen) > 1
    st = next(s for s in svc.store.list_stages(rid) if s["name"] == "reading")
    assert st["status"] == "degraded" and "; 0 story account(s)" in st["message"]
    assert "1 story account(s) not written: RuntimeError: timed out" in st["message"]


def test_changed_sources_over_the_tu_budget_are_read_by_tree_sitter_and_the_stage_says_so(fx, tmp_path):
    from helpers import make_config

    from codetortoise.services import build_services
    svc = build_services(make_config(fx, tmp_path, analysis={"module_min_files": 1, "workers": 1, "tu_budget": 1}))
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    st = stages(svc, rid)
    assert st["tu_select"] == "degraded" and st["facts"] == "degraded" and st["impact"] == "ok"
    msg = next(s["message"] for s in svc.store.list_stages(rid) if s["name"] == "tu_select")
    assert "1 changed source file(s) over the TU budget, read by tree-sitter only: //fixture/" in msg
    # clang parses the selected file before and after; tree-sitter reads the other in both variants
    facts_msg = next(s["message"] for s in svc.store.list_stages(rid) if s["name"] == "facts")
    assert facts_msg == "4 parse(s): 2 precise, 2 tree-sitter fallback; most common problem (2): over the TU budget"
    im = svc.store.get_blob(rid, "impact")
    assert sorted(im["nodes"][n]["label"] for n in im["changed"]) == ["hal_write", "uart_send"]


class WithDelta(GitFixtureSource):
    """The fixture's CLs, and `service/delta.c` with one function, `delta`, which the same change adds or deletes."""
    def __init__(self, repo, action):
        super().__init__(repo)
        self.action = action

    def load(self, cls):
        cs = super().load(cls)
        text = "int delta(int x)\n{\n    return x + 1;\n}\n"
        adds = self.action == "add"
        cs.files.append(FileChange(depot="//fixture/service/delta.c", local=canon(str(self.repo / "service/delta.c")),
                                   action=self.action, before="" if adds else text, after=text if adds else ""))
        return cs


@pytest.mark.parametrize("action", ["add", "delete"])
def test_a_new_or_deleted_source_over_the_tu_budget_is_parsed_by_clang_so_the_stage_does_not_degrade(fx, tmp_path, action):
    from helpers import make_config

    from codetortoise.services import build_services
    svc = build_services(make_config(fx, tmp_path, analysis={"module_min_files": 1, "workers": 1, "tu_budget": 1}),
                         source=WithDelta(fx.root, action))
    rid = svc.store.create_review("t", "owner", [101])
    run_review(rid, svc)
    sel = svc.store.get_blob(rid, "selection")
    assert [p.split("/")[-1] for p in sel["selected"]] == ["uart.c"]      # delta.c sorts after it: the file past the budget
    assert stages(svc, rid)["tu_select"] == "ok" and sel["ts_only"] == []   # build_requests parses it whatever the budget
    im = svc.store.get_blob(rid, "impact")
    assert sorted(im["nodes"][n]["label"] for n in im["changed"]) == ["delta", "uart_send"]


@pytest.mark.parametrize("action", ["add", "delete"])
def test_only_the_over_budget_edit_is_read_by_tree_sitter_beside_a_new_or_deleted_source(fx, tmp_path, action):
    from helpers import make_config

    from codetortoise.services import build_services
    svc = build_services(make_config(fx, tmp_path, analysis={"module_min_files": 1, "workers": 1, "tu_budget": 1}),
                         source=WithDelta(fx.root, action))
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    msgs = {s["name"]: s["message"] for s in svc.store.list_stages(rid)}
    assert msgs["tu_select"].endswith("read by tree-sitter only: //fixture/driver/uart.c")      # delta.c is not named too
    # clang parses regs.c and delta.c; tree-sitter reads uart.c before and after, and delta.c is not read a second time
    assert msgs["facts"] == "5 parse(s): 3 precise, 2 tree-sitter fallback; most common problem (2): over the TU budget"
    im = svc.store.get_blob(rid, "impact")
    assert sorted(im["nodes"][n]["label"] for n in im["changed"]) == ["delta", "hal_write", "uart_send"]


class IfdefEdit:
    """One edit, inside a function an #ifdef this configuration never takes holds."""
    def __init__(self, path):
        self.path = path

    def load(self, cls):
        before = "int alpha(void) { return 1; }\n#ifdef NEVER_SET\nint beta(void) { return 2; }\n#endif\n"
        return ChangeSet(cls=[ClMeta(cl=1, status="pending")],
                         files=[FileChange(depot="//fixture/driver/uart.c", local=self.path, action="edit",
                                           before=before, after=before.replace("return 2;", "return 3;"))])


def test_a_changed_function_no_parse_covers_degrades_the_impact_stage_and_is_named(fx, tmp_path):
    svc = make_services(fx, tmp_path, source=IfdefEdit(str((fx.root / "driver" / "uart.c").resolve())))
    rid = svc.store.create_review("t", "owner", [1])
    run_review(rid, svc)
    assert stages(svc, rid)["impact"] == "degraded"
    msg = next(s["message"] for s in svc.store.list_stages(rid) if s["name"] == "impact")
    assert "1 changed function(s) in no parse" in msg and msg.endswith(": beta")


class SplitEdit:
    """A change whose old version tree-sitter cannot read one function of (an #ifdef splits its braces)."""
    def __init__(self, path):
        self.path = path

    def load(self, cls):
        from test_cparse import HEAD, SPLIT, tail
        return ChangeSet(cls=[ClMeta(cl=1, status="pending")],
                         files=[FileChange(depot="//fixture/driver/uart.c", local=self.path, action="edit",
                                           before=HEAD + SPLIT + tail(6),
                                           after=HEAD + SPLIT.replace("v++;", "v += 2;") + tail(5))])


def test_the_diffmap_stage_says_which_files_it_flattened_and_names_functions_it_may_have_misread(fx, tmp_path, monkeypatch):
    from codetortoise import cparse, diffmap
    path = str((fx.root / "driver" / "uart.c").resolve())
    svc = make_services(fx, tmp_path, source=SplitEdit(path))
    rid = svc.store.create_review("t", "owner", [1])
    run_review(rid, svc)
    msg = next(s["message"] for s in svc.store.list_stages(rid) if s["name"] == "diffmap")
    assert stages(svc, rid)["diffmap"] == "ok"
    assert msg.endswith("; 1 file(s) read with one branch of each #if to find their functions")
    monkeypatch.setattr(diffmap, "parse_source", lambda path, text, flatten="never": cparse.parse_source(path, text))
    rid = svc.store.create_review("t", "owner", [1])
    run_review(rid, svc)
    msg = next(s["message"] for s in svc.store.list_stages(rid) if s["name"] == "diffmap")
    assert stages(svc, rid)["diffmap"] == "degraded"
    assert msg.endswith("; 1 function(s) the parser may have misread, shown as added or removed: alpha")


def test_the_design_stage_can_be_turned_off_and_a_failed_one_leaves_the_reading_and_no_design(fx, tmp_path, monkeypatch):
    from codetortoise import pipeline
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    assert svc.store.get_blob(rid, "reading_design")["walks"]

    def boom(*a, **k):
        raise RuntimeError("broken")
    monkeypatch.setattr(pipeline, "build_design", boom)
    run_review(rid, svc)
    st = {s["name"]: s for s in svc.store.list_stages(rid)}
    assert (st["design"]["status"], st["design"]["message"]) == ("failed", "RuntimeError: broken")
    assert svc.store.get_blob(rid, "reading") and svc.store.get_blob(rid, "reading_design") is None
    monkeypatch.undo()
    svc.cfg.analysis.design = False
    run_review(rid, svc)
    st = {s["name"]: s for s in svc.store.list_stages(rid)}
    assert (st["design"]["status"], st["design"]["message"]) == ("ok", "off (analysis.design: false)")
    assert svc.store.get_blob(rid, "reading_design") is None and svc.store.get_review(rid)["status"] == "degraded"


def test_the_strong_model_writes_the_design_text_once_and_a_rerun_reuses_it(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    llm = _strong(svc, _one_story_per_cl)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    st = {s["name"]: s for s in svc.store.list_stages(rid)}
    assert st["design"]["status"] == "ok" and st["design"]["message"].endswith("; design text by big")
    d = svc.store.get_blob(rid, "reading_design")
    assert d["verdict"] == "The change holds together. Settle whether its callers handle the new results."
    assert d["sources"]["verdict"] == "llm" and [c["text"] for c in d["concerns"]] == ["Callers handle the new results"]
    assert d["walks"] and all(w["title_source"] == "llm" and w["title"].startswith("Case ") for w in d["walks"])
    asked = sum("CHECKS BY CAUSE (id" in p for p in llm.prompts)
    run_review(rid, svc)                                            # unchanged: the kept text, no call
    assert sum("CHECKS BY CAUSE (id" in p for p in llm.prompts) == asked == 1
    again = svc.store.get_blob(rid, "reading_design")
    assert (again["verdict"], again["walks"], again["sources"]) == (d["verdict"], d["walks"], d["sources"])
    run_review(rid, svc, fresh=True)                                # the owner asked for fresh text
    assert sum("CHECKS BY CAUSE (id" in p for p in llm.prompts) == 2


def test_a_re_run_whose_prompt_changed_asks_the_strong_model_again(fx, tmp_path):
    """Phase 2 minor 9: the design text is kept under its prompt. A re-run on a prompt that changed asks the model again
    and keeps the new answer under the new prompt."""
    from codetortoise.pipeline import run_design
    svc = make_services(fx, tmp_path)
    llm = _strong(svc, _one_story_per_cl)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)

    def asked() -> list[str]:
        return [p for p in llm.prompts if "CHECKS BY CAUSE (id" in p]
    assert len(asked()) == 1
    ss = svc.store.get_blob(rid, "stories")
    ss["stories"][0]["title"] += ", told again"                    # the prompt names each story by its title
    svc.store.put_blob(rid, "stories", ss)
    run_design(rid, svc)
    assert len(asked()) == 2 and ", told again" in asked()[-1]
    run_design(rid, svc)                                            # the same prompt now: the kept text, no call
    assert len(asked()) == 2


def test_a_design_call_that_fails_leaves_the_rules_design_and_says_so(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    _strong(svc, lambda s, u: RuntimeError("down") if "CHECKS BY CAUSE (id" in u else _one_story_per_cl(s, u))
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    st = {s["name"]: s for s in svc.store.list_stages(rid)}
    assert st["design"]["status"] == "degraded"
    assert st["design"]["message"].endswith("; fixed design text; design: big: RuntimeError: down; fresh try: "
                                            "RuntimeError: down; the fixed text stays")
    d = svc.store.get_blob(rid, "reading_design")
    assert (d["verdict"], d["concerns"], d["ownership"], d["sources"]) == ("", [], [], {})
    assert d["walks"] and all(w["title_source"] == "template" and not w["lead"] for w in d["walks"])
    assert svc.store.get_blob(rid, "design_text") is None


def test_design_text_code_that_breaks_keeps_the_rules_design(fx, tmp_path, monkeypatch):
    from codetortoise import pipeline
    svc = make_services(fx, tmp_path)
    _strong(svc, _one_story_per_cl)

    def boom(*args, **kwargs):
        raise RuntimeError("broken")
    monkeypatch.setattr(pipeline, "write_design", boom)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    st = {s["name"]: s for s in svc.store.list_stages(rid)}
    assert st["design"]["status"] == "degraded" and st["design"]["message"].endswith("; design text: RuntimeError: broken")
    d = svc.store.get_blob(rid, "reading_design")
    assert d["walks"] and d["sources"] == {} and all(w["title_source"] == "template" for w in d["walks"])


def _context(svc, rid, **part):
    from codetortoise.design_context import BLOB, DesignContext
    svc.store.put_blob(rid, BLOB, DesignContext(**part).model_dump())


def test_the_design_context_reaches_the_introduction_and_the_design_and_no_other_prompt(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    llm = _strong(svc, _one_story_per_cl)
    rid = svc.store.create_review("t", "owner", [101, 102])
    _context(svc, rid, notes="The UART must never drop a byte.")
    run_review(rid, svc)
    read = [p for p in llm.prompts if "The UART must never drop a byte." in p]
    assert len(read) == 2 and "THREAD DETAILS (id" in read[0] and "CHECKS BY CAUSE (id" in read[1]
    d = svc.store.get_blob(rid, "reading_design")
    assert d["context_hash"] and d["concerns"]


def test_a_design_re_run_with_an_unchanged_context_builds_the_same_design(fx, tmp_path):
    from codetortoise.pipeline import run_design
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101, 102, 103, 104, 105])
    run_review(rid, svc)
    before = {s["name"]: (s["status"], s["message"]) for s in svc.store.list_stages(rid)}
    d = svc.store.get_blob(rid, "reading_design")
    run_design(rid, svc)
    assert svc.store.get_blob(rid, "reading_design") == d
    after = {s["name"]: (s["status"], s["message"]) for s in svc.store.list_stages(rid)}
    assert after == before and svc.store.get_review(rid)["status"] == "degraded"   # no LLM: the llm stage degrades


def test_saving_a_context_re_runs_the_design_stage_alone_and_the_review_keeps_its_stories(fx, tmp_path):
    from codetortoise.design_context import HandCondition, HandConditions
    from codetortoise.pipeline import run_design
    svc = make_services(fx, tmp_path)
    llm = _strong(svc, _one_story_per_cl)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    stories, stages, status = svc.store.get_blob(rid, "stories"), svc.store.list_stages(rid), svc.store.get_review(rid)["status"]
    asked = len(llm.prompts)
    _context(svc, rid, notes="Never drop a byte.",
             conditions=HandConditions(add=[HandCondition(test="reg == REG_CTRL", function="hal_write"),
                                            HandCondition(test="x == 1")]))
    run_design(rid, svc)
    new = llm.prompts[asked:]
    assert [("THREAD DETAILS (id" in p, "CHECKS BY CAUSE (id" in p) for p in new] == [(True, False), (False, True)]
    assert all("Never drop a byte." in p for p in new)
    d = svc.store.get_blob(rid, "reading_design")
    assert [(g["test"], g["source"]) for g in d["gates"]][:2] == [("reg == REG_CTRL", "context"), ("len > 64", "code")]
    assert d["context_notes"] == ["the condition `x == 1` is not in the changed functions"]
    st = {s["name"]: s for s in svc.store.list_stages(rid)}
    assert st["design"]["status"] == "ok"
    assert st["design"]["message"].endswith("; design text by big; introduction by big; design context: the condition "
                                            "`x == 1` is not in the changed functions")
    assert [s for s in svc.store.list_stages(rid) if s["name"] != "design"] == [s for s in stages if s["name"] != "design"]
    assert svc.store.get_blob(rid, "stories") == stories and svc.store.get_review(rid)["status"] == status


def test_a_design_re_run_without_a_reading_says_so_and_leaves_the_status(fx, tmp_path):
    from codetortoise.pipeline import run_design
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101])
    svc.store.reset_stages(rid, ["design"])
    svc.store.set_review_status(rid, "failed")
    run_design(rid, svc)
    assert [(s["status"], s["message"]) for s in svc.store.list_stages(rid)] == [("ok", "no reading to describe")]
    assert svc.store.get_review(rid)["status"] == "failed"


def test_the_queue_marks_a_design_re_run_pending_and_counts_it_as_busy(fx, tmp_path):
    from codetortoise.pipeline import JobRunner
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101])
    svc.store.reset_stages(rid, ["design"])
    runner = JobRunner(svc)                          # not started: the job waits in the queue
    runner.submit_design(rid)
    assert runner.busy() is not None
    assert [(s["status"], s["message"]) for s in svc.store.list_stages(rid)] == [("pending", "queued: the design context changed")]


def test_a_review_run_before_the_design_stage_existed_gets_its_row_when_a_context_is_saved(fx, tmp_path):
    """Reviews run before this stage existed have no design row: saving a context gives them one, which reads pending,
    then ok, and the review stays done (final review I2)."""
    from codetortoise.pipeline import STAGES, JobRunner, run_design
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101])
    svc.store.reset_stages(rid, [s for s in STAGES if s != "design"])     # as a run before the design stage left them
    for name in STAGES:
        svc.store.set_stage(rid, name, "ok")
    svc.store.set_review_status(rid, "done", "low")
    JobRunner(svc).submit_design(rid)                                    # not started: the job waits in the queue
    assert {s["name"]: s["status"] for s in svc.store.list_stages(rid)}["design"] == "pending"
    svc.store.reset_stages(rid, [s for s in STAGES if s != "design"])
    for name in STAGES:
        svc.store.set_stage(rid, name, "ok")
    run_design(rid, svc)                                                 # as the test runner runs it, unqueued
    st = {s["name"]: (s["status"], s["message"]) for s in svc.store.list_stages(rid)}
    assert st["design"] == ("ok", "no reading to describe") and svc.store.get_review(rid)["status"] == "done"


def test_a_stage_run_again_settles_a_finished_review_between_done_and_degraded(fx, tmp_path):
    from codetortoise.pipeline import STAGES, _settle
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101])
    svc.store.reset_stages(rid, STAGES)
    for name in STAGES:
        svc.store.set_stage(rid, name, "ok")
    svc.store.set_review_status(rid, "degraded", "high")
    _settle(svc.store, rid)
    assert (svc.store.get_review(rid)["status"], svc.store.get_review(rid)["risk"]) == ("done", "high")
    svc.store.set_stage(rid, "design", "degraded", "design text: the strong model failed")
    _settle(svc.store, rid)
    assert svc.store.get_review(rid)["status"] == "degraded"
    svc.store.set_review_status(rid, "running")                  # a full run under way settles its own status
    svc.store.set_stage(rid, "design", "ok")
    _settle(svc.store, rid)
    assert svc.store.get_review(rid)["status"] == "running"


def test_a_design_re_run_the_model_fails_keeps_the_rules_design_and_says_so(fx, tmp_path):
    from codetortoise.llm.client import LlmError
    from codetortoise.pipeline import run_design
    svc = make_services(fx, tmp_path)
    llm = _strong(svc, _one_story_per_cl)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    _context(svc, rid, notes="Never drop a byte.")
    llm.answer = lambda system, user: LlmError("the model is down")
    run_design(rid, svc)
    st = {s["name"]: s for s in svc.store.list_stages(rid)}
    assert st["design"]["status"] == "degraded" and "the model is down" in st["design"]["message"]
    d = svc.store.get_blob(rid, "reading_design")
    assert d["walks"] and d["verdict"] == "" and d["context_hash"]          # the rules' design, read with the context
    assert svc.store.get_review(rid)["status"] == "degraded"


def test_a_design_re_run_that_breaks_leaves_no_design_as_a_run_that_breaks_does(fx, tmp_path, monkeypatch):
    from codetortoise import pipeline
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    assert svc.store.get_blob(rid, "reading_design")

    def boom(c):
        raise RuntimeError("broken")
    monkeypatch.setattr(pipeline, "analyse", boom)
    pipeline.run_design(rid, svc)
    st = {s["name"]: s for s in svc.store.list_stages(rid)}
    assert (st["design"]["status"], st["design"]["message"]) == ("failed", "RuntimeError: broken")
    assert svc.store.get_blob(rid, "reading_design") is None and svc.store.get_review(rid)["status"] == "degraded"


def test_a_pinned_part_outlives_a_design_re_run_that_writes_the_rest_again(fx, tmp_path):
    from codetortoise import boardstore
    from codetortoise.design import ReadingDesign
    from codetortoise.design_pins import BLOB, load_pins, pin_of, story_titles
    from codetortoise.pipeline import run_design

    def answer(system, user):
        out = _one_story_per_cl(system, user)
        if "CHECKS BY CAUSE (id" in user and "DESIGN CONTEXT (from" in user:
            out = {**out, "verdict": "The change holds against its context. Settle whether its callers handle the new "
                                     "results.",
                   "ownership": [{**out["ownership"][0], "text": "The driver owns the new checks, as the context asks."}]}
        return out
    svc = make_services(fx, tmp_path)
    _strong(svc, answer)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    d = ReadingDesign.model_validate(svc.store.get_blob(rid, "reading_design"))
    svc.store.put_blob(rid, BLOB, [pin_of(d, "verdict", story_titles(boardstore.stories(svc.store, rid)))])
    _context(svc, rid, notes="Never drop a byte.")
    run_design(rid, svc)
    again = svc.store.get_blob(rid, "reading_design")
    assert (again["verdict"], again["sources"]["verdict"]) == (d.verdict, "pinned")
    assert again["ownership"][0]["text"] == "The driver owns the new checks, as the context asks."
    assert again["sources"]["ownership"] == "llm" and len(load_pins(svc.store, rid)) == 1


def test_a_pin_that_no_longer_fits_is_dropped_and_the_design_stage_says_so(fx, tmp_path):
    from codetortoise.design import ReadingDesign
    from codetortoise.design_pins import BLOB, load_pins, pin_of
    from codetortoise.pipeline import run_design
    svc = make_services(fx, tmp_path)
    _strong(svc, _one_story_per_cl)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    d = ReadingDesign.model_validate(svc.store.get_blob(rid, "reading_design"))
    svc.store.put_blob(rid, BLOB, [pin_of(d, "concerns", {})])     # pinned under titles its stories no longer have
    run_design(rid, svc)
    st = {s["name"]: s for s in svc.store.list_stages(rid)}["design"]
    assert st["status"] == "ok"
    assert st["message"].endswith("; the pinned concerns no longer fit the change and were unpinned")
    assert load_pins(svc.store, rid) == [] and svc.store.get_blob(rid, "reading_design")["sources"]["concerns"] == "llm"


def test_a_re_run_s_failed_introduction_shows_the_fixed_text(fx, tmp_path):
    """Phase 3 minor 7: a re-run asks the introduction from its fixed text, so when the call fails the reading shows the
    text the stage says stays (the whole as the thread text left it), not the last answer, written without this
    context."""
    from codetortoise.pipeline import run_design
    svc = make_services(fx, tmp_path)
    llm = _strong(svc, _one_story_per_cl)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    r = svc.store.get_blob(rid, "reading")
    assert {t["intro_source"] for t in r["threads"]} == {"llm"} and r["route_source"] == "llm"
    told = svc.store.get_blob(rid, "thread_text")
    llm.answer = lambda s, u: RuntimeError("down") if "THREAD DETAILS (id" in u else _one_story_per_cl(s, u)
    _context(svc, rid, notes="Never drop a byte.")
    run_design(rid, svc)
    r = svc.store.get_blob(rid, "reading")
    assert {t["intro_source"] for t in r["threads"]} == {"template"} and r["route_source"] == "template"
    assert (r["whole"], r["whole_source"]) == (told["whole"], told["whole_source"])
    st = {s["name"]: s for s in svc.store.list_stages(rid)}["design"]
    assert st["status"] == "degraded" and "introduction: " in st["message"] and "the fixed text stays" in st["message"]


def test_with_the_design_off_saving_a_context_asks_the_introduction_again(fx, tmp_path):
    """Phase 3 minor 6: the context reaches the introduction too, so a design turned off still has it asked again."""
    from codetortoise.pipeline import run_design
    svc = make_services(fx, tmp_path)
    llm = _strong(svc, _one_story_per_cl)
    svc.cfg.analysis.design = False
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc)
    asked = len(llm.prompts)
    _context(svc, rid, notes="Never drop a byte.")
    run_design(rid, svc)
    new = llm.prompts[asked:]
    assert len(new) == 1 and "THREAD DETAILS (id" in new[0] and "Never drop a byte." in new[0]
    st = {s["name"]: s for s in svc.store.list_stages(rid)}["design"]
    assert (st["status"], st["message"]) == ("ok", "off (analysis.design: false); introduction by big")
    assert svc.store.get_blob(rid, "reading_design") is None


def test_a_design_re_run_with_another_waiting_leaves_the_stage_pending(fx, tmp_path):
    """Phase 3 minor 3: a context saved twice queues two re-runs; the first to finish leaves the stage pending, so the
    page waits on for the second, and the review's status is left as it is until the second settles it."""
    from codetortoise.pipeline import JobRunner
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101])
    run_review(rid, svc)
    before = {s["name"]: (s["status"], s["message"]) for s in svc.store.list_stages(rid)}
    status = svc.store.get_review(rid)["status"]
    runner = JobRunner(svc)                          # not started: the queue's jobs are run here, one by one
    runner.submit_design(rid)
    runner.submit_design(rid)
    runner._run(*runner._q.get())
    st = {s["name"]: (s["status"], s["message"]) for s in svc.store.list_stages(rid)}
    assert st["design"] == ("pending", "queued: the design context changed")
    assert svc.store.get_review(rid)["status"] == status
    runner._run(*runner._q.get())
    assert {s["name"]: (s["status"], s["message"]) for s in svc.store.list_stages(rid)} == before
    assert runner.busy() is None


def test_excerpts_start_at_their_function():
    before = """int gone(int a)
{
    a += 1;
    a += 2;
    return a;
}

int stays(int a)
{
    return a;
}
"""
    after = """/* one */
/* two */
/* three */
/* four */
/* five */
int stays(int a)
{
    return a + 1;
}
"""

    def facts(variant, *spans):
        return Facts(tu=TuInfo(file="/ws/a.c", variant=variant), functions=[
            Function(usr=f"c:@F@{name}", qualname=name, name=name, signature=f"int {name}(int)", return_type="int",
                     file="/ws/a.c", start_line=start, end_line=end) for name, start, end in spans])

    old, new = [facts("before", ("gone", 1, 6), ("stays", 8, 11))], [facts("after", ("stays", 6, 9))]
    cs = ChangeSet(cls=[], files=[FileChange(depot="//d/a.c", local="/ws/a.c", action="edit", before=before, after=after)])
    im = build_impact(old, new, cs, TuSelection(selected=["/ws/a.c"]), None, None, AnalysisConfig())
    got = {im.nodes[nid].label: text.splitlines() for nid, text in collect_snippets(im, cs, old, new).items()}
    assert "int stays(int a)" in got["stays"][0]          # line 6 after the change, 8 before it
    assert got["gone"] == ["    1 int gone(int a)", "    2 {", "    3     a += 1;", "    4     a += 2;",
                           "    5     return a;", "    6 }"]


def test_the_pipeline_loads_nothing_of_the_guided_read_but_the_names_it_keeps_it_under():
    """`guided/build.py` imports the pipeline, and a server that starts has no use for the rest."""
    code = "import sys, codetortoise.pipeline; print([m for m in sys.modules if m.startswith('codetortoise.guided.')])"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "['codetortoise.guided.blobs']"
