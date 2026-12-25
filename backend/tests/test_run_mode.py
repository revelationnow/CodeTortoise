"""A run without AI reads the changes and stops (spec 2026-12-24-guided-read)."""
import pytest
from helpers import make_config, make_services
from scripted_llm import ScriptedLlm

from codetortoise.design_context import BLOB as CONTEXT_BLOB
from codetortoise.design_pins import BLOB as PINS
from codetortoise.llm import ondemand, tortoise
from codetortoise.llm.brief_context import brief_context
from codetortoise.pipeline import CHANGES_STAGES, STAGES, JobRunner, end_design_reruns, run_design, run_mode, run_review
from codetortoise.services import build_services
from codetortoise.swarm import SwarmError


def _review(svc, cls=(101, 102)) -> int:
    return svc.store.create_review("t", "owner", list(cls))


def _stages(svc, rid) -> dict:
    return {s["name"]: (s["status"], s["message"]) for s in svc.store.list_stages(rid)}


def _plain(fx, tmp_path, **kw):
    """The bundle of a server whose config says nothing of runs without AI."""
    return build_services(make_config(fx, tmp_path, analysis={"module_min_files": 1, "workers": 1}), **kw)


def _model():
    return ScriptedLlm(lambda system, user: {})


def test_a_changes_run_reads_the_changes_only(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rid = _review(svc)
    run_review(rid, svc, mode="changes")
    assert [s["name"] for s in svc.store.list_stages(rid)] == ["ingest", "swarm_read", "finalize"] == CHANGES_STAGES
    assert svc.store.get_review(rid)["status"] == "done"          # no Swarm configured is not a fault here
    assert {s for s, _ in _stages(svc, rid).values()} == {"ok"}
    assert svc.store.get_blob(rid, "mode") == "changes" and not svc.store.list_findings(rid)
    assert svc.index.generation() == 0                            # nothing was indexed or parsed for it


def test_a_changes_run_drops_an_earlier_analysis_and_keeps_what_people_wrote(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rid = _review(svc)
    svc.store.put_blob(rid, CONTEXT_BLOB, {"notes": "why"})
    run_review(rid, svc)
    assert svc.store.get_review(rid)["risk"] and svc.store.list_findings(rid)
    svc.store.add_comment(rid, "bob", "hm", "story", {"id": "S1"})
    svc.store.set_mark(rid, "k1", "bob", "x = 1;")
    svc.store.set_tick(rid, "bob", "story", "S1")
    run_review(rid, svc, mode="changes")
    left = {k.split(":")[0] for k in svc.store.blob_keys(rid, "")}
    assert left == {"mode", "changeset", "changed_files", "changed_file", CONTEXT_BLOB}
    r = svc.store.get_review(rid)
    assert not r["risk"] and not svc.store.list_findings(rid) and len(svc.store.list_comments(rid)) == 1
    assert list(svc.store.list_marks(rid)) == ["k1"]
    assert svc.store.list_ticks(rid, "bob")["stories"] == []      # a re-run starts every reader over, as before
    assert [s["name"] for s in svc.store.list_stages(rid)] == CHANGES_STAGES


def test_a_changes_run_keeps_design_pins(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rid = _review(svc, [101])
    pins = [{"part": "verdict", "words": "kept"}]
    svc.store.put_blob(rid, PINS, pins)
    run_review(rid, svc, mode="changes")
    assert svc.store.get_blob(rid, PINS) == pins


def test_a_full_run_after_a_changes_run_has_every_stage(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rid = _review(svc)
    run_review(rid, svc, mode="changes")
    run_review(rid, svc)
    assert [s["name"] for s in svc.store.list_stages(rid)] == STAGES
    assert svc.store.get_blob(rid, "mode") == "full" and svc.store.list_findings(rid)


@pytest.mark.parametrize("without_ai,weak,strong,mode", [
    ("changes", False, False, "changes"), ("changes", True, False, "full"), ("changes", False, True, "full"),
    ("full", False, False, "full")])
def test_run_mode_is_full_with_a_model_or_the_setting(fx, tmp_path, without_ai, weak, strong, mode):
    svc = _plain(fx, tmp_path, llm=_model() if weak else None, strong=_model() if strong else None)
    svc.cfg.analysis.without_ai = without_ai
    assert run_mode(svc) == mode


@pytest.mark.parametrize("without_ai", ["changes", "full"])
def test_the_queue_says_the_mode_as_it_queues_and_runs_in_it(fx, tmp_path, monkeypatch, without_ai):
    svc = _plain(fx, tmp_path)
    svc.cfg.analysis.without_ai = without_ai
    rid = _review(svc, [101])
    ran = []
    monkeypatch.setattr("codetortoise.pipeline.run_review", lambda rid, svc, **kw: ran.append((rid, kw)))
    runner = JobRunner(svc)                          # not started: the job waits in the queue
    runner.submit_review(rid, fresh=True)
    assert svc.store.get_blob(rid, "mode") == without_ai and svc.store.get_review(rid)["status"] == "queued"
    runner._run(*runner._q.get_nowait())
    assert ran == [(rid, {"fresh": True, "mode": without_ai})]


def test_a_failed_ingest_fails_the_review_and_deletes_nothing(fx, tmp_path, monkeypatch):
    svc = make_services(fx, tmp_path)
    rid = _review(svc)
    run_review(rid, svc)
    svc.store.put_blob(rid, "file_summaries", {"//a": {"summary": "s"}})
    before = {k: svc.store.get_blob(rid, k) for k in svc.store.blob_keys(rid, "")}
    svc.store.set_tick(rid, "bob", "story", "S1")
    found, risk = svc.store.list_findings(rid), svc.store.get_review(rid)["risk"]

    def load(cls):
        raise RuntimeError("no such changelist")
    monkeypatch.setattr(svc.source, "load", load)
    run_review(rid, svc, mode="changes")
    st = _stages(svc, rid)
    assert st["ingest"] == ("failed", "RuntimeError: no such changelist") and st["swarm_read"][0] == "skipped"
    r = svc.store.get_review(rid)
    assert (r["status"], r["risk"]) == ("failed", risk) and svc.store.list_findings(rid) == found
    assert {k: svc.store.get_blob(rid, k) for k in svc.store.blob_keys(rid, "")} == before | {"mode": "changes"}
    assert svc.store.list_ticks(rid, "bob")["stories"] == ["S1"]


def _states(svc, rid) -> dict:
    return {(f.kind, f.title): f.state for f in svc.store.list_findings(rid)}


def test_finding_states_come_back_with_the_next_full_run_and_only_once(fx, tmp_path, monkeypatch):
    svc = make_services(fx, tmp_path)
    rid = _review(svc)
    run_review(rid, svc)
    acked, dismissed = list(_states(svc, rid))[:2]
    ids = {(f.kind, f.title): f.id for f in svc.store.list_findings(rid)}
    svc.store.set_finding_state(rid, ids[acked], "ack")
    svc.store.set_finding_state(rid, ids[dismissed], "dismissed")
    decided = _states(svc, rid)
    run_review(rid, svc, mode="changes")
    run_review(rid, svc, mode="changes")
    assert not svc.store.list_findings(rid)

    def load(cls):
        raise RuntimeError("no such changelist")
    with monkeypatch.context() as m:                 # a full run that never reaches the findings keeps them waiting
        m.setattr(svc.source, "load", load)
        run_review(rid, svc)
    run_review(rid, svc)
    assert _states(svc, rid) == decided
    fid = next(f.id for f in svc.store.list_findings(rid) if (f.kind, f.title) == acked)
    svc.store.set_finding_state(rid, fid, "open")
    run_review(rid, svc)
    assert _states(svc, rid) == decided | {acked: "open"}
    run_review(rid, svc, mode="changes")
    run_review(rid, svc)
    assert _states(svc, rid) == decided | {acked: "open"}       # the newer decision, not the first one kept


def test_a_changes_run_keeps_the_design_wording_readers_chose(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rid = _review(svc, [101])
    chosen = {"key": "k", "parts": {"verdict": {"by": "bob", "instruction": "shorter"}}}
    svc.store.put_blob(rid, "design_chosen", chosen)
    run_review(rid, svc, mode="changes")
    assert svc.store.get_blob(rid, "design_chosen") == chosen


def test_an_ingest_warning_degrades_a_changes_review(fx, tmp_path, monkeypatch):
    svc = make_services(fx, tmp_path)
    rid = _review(svc)
    svc.store.put_blob(rid, "impact", {})                       # an earlier analysis goes all the same
    cs = svc.source.load([101, 102])
    cs.warnings.append("big.bin: binary, not shown")
    monkeypatch.setattr(svc.source, "load", lambda cls: cs)
    run_review(rid, svc, mode="changes")
    assert svc.store.get_review(rid)["status"] == "degraded" and not svc.store.has_blob(rid, "impact")
    assert _stages(svc, rid)["ingest"][0] == "degraded" and "big.bin" in _stages(svc, rid)["ingest"][1]


def test_a_swarm_that_errors_is_said_on_its_stage_and_the_review_is_done(fx, tmp_path):
    class Down:
        def get_review_for_change(self, cl):
            raise SwarmError(f"HTTP 500 for {cl}")
    svc = make_services(fx, tmp_path)
    svc.swarm_override = Down
    rid = _review(svc)
    run_review(rid, svc, mode="changes")
    assert _stages(svc, rid)["swarm_read"] == ("degraded", "HTTP 500 for 101; HTTP 500 for 102")
    assert svc.store.get_review(rid)["status"] == "done"


def test_a_design_re_run_leaves_a_changes_review_alone(fx, tmp_path):
    """Saving a design context asks for one; the context waits for the review's next full run."""
    svc = make_services(fx, tmp_path)
    rid = _review(svc, [101])
    run_review(rid, svc, mode="changes")
    before = svc.store.list_stages(rid)
    runner = JobRunner(svc)                          # not started: a queued job would wait
    runner.submit_design(rid)
    assert runner.busy() is None and runner._q.empty()
    run_design(rid, svc)
    assert end_design_reruns(svc.store) == 0
    assert svc.store.list_stages(rid) == before and svc.store.get_review(rid)["status"] == "done"
    assert not svc.store.has_blob(rid, "reading_design")


def test_ai_configured_later_explains_nothing_on_a_changes_review(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rid = _review(svc)
    run_review(rid, svc)
    run_review(rid, svc, mode="changes")
    svc.llm = _model()
    path = svc.store.get_blob(rid, "changed_files")[0]["depot"]
    for kind, target in (("file", path), ("flow", "FL1"), ("finding", "F1"), ("story", "S1")):
        with pytest.raises(ondemand.NotFound, match="re-run it"):
            ondemand.check_target(svc, rid, kind, target)
    with pytest.raises(ondemand.NotFound):
        ondemand.check_part(svc, rid, "verdict")
    assert svc.store.get_brief(rid) and brief_context(svc.store, rid, overview=True) == ""   # the dropped run's


def test_a_question_on_a_changes_review_is_answered_from_its_files(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rid = _review(svc)
    run_review(rid, svc, mode="changes")
    path = next(f["depot"] for f in svc.store.get_blob(rid, "changed_files") if f["depot"].endswith("driver/uart.c"))
    svc.llm = ScriptedLlm(lambda system, user: {"action": "answer", "text": "The function returns -2.", "cites": [path]})
    q = svc.store.add_comment(rid, "bob", "@tortoise why?", "line", {"path": path, "line": 5})
    reply = svc.store.add_comment(rid, tortoise.AUTHOR, "…", "line", {"path": path, "line": 5}, q["id"])
    tortoise.answer(svc, rid, "bob", q, reply["id"])
    assert svc.store.get_comment(reply["id"])["body"] == "The function returns -2."
    assert [s["name"] for s in svc.store.list_stages(rid)] == CHANGES_STAGES
