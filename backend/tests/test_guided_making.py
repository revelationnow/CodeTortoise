"""A guided read is made after each full run, with a state that outlives the server (spec 2026-12-24-guided-read §3, §7)."""
import re
import sqlite3
import threading
import time
from unittest.mock import ANY

import pytest
from fastapi.testclient import TestClient
from helpers import make_app, make_services
from scripted_llm import READ_TITLES, ScriptedLlm, read_answer, read_step
from test_guided_build import lacking, open_, reviewed  # noqa: F401  (fixtures)

from codetortoise.guided import making
from codetortoise.guided import scenes as scenes_of
from codetortoise.guided.making import PARTLY, State, after_restart, start, state_of
from codetortoise.llm import batches, chapter_prompt, opening, points, reason_check, reasons, rewrite, scene_judge, scene_prompt
from codetortoise.llm.client import LlmError, LlmUnreachable
from codetortoise.llm.scene_judge import Drawn
from codetortoise.pipeline import CHANGES_STAGES, STAGES, AiPool, JobRunner, RunsAlready, run_review
from codetortoise.running import alone
from codetortoise.scenes.model import Scene

READS = {m.SYSTEM for m in (reasons, reason_check, batches, chapter_prompt, points, opening)} | {rewrite.SYSTEM, points.SYSTEM_ONE}
DRAWS = {scene_prompt.SYSTEM, scene_prompt.SYSTEM_AGAIN, scene_judge.SYSTEM}
SCENES = {"scenes_per_review": 12}                       # there are none unless the owner sets a number
NONE = {"none_because": "It changes a name.", "scene": None}
WAITING, MAKING = State(state="waiting"), State(state="making")
MADE = State(state="ready", read=True)
READY = State(state="ready", scenes="ready", read=True)


def answered(system, user):
    """The demo's read and no scene; whatever else a run asks fails, and falls back on the rules."""
    if system in DRAWS:
        return NONE
    return read_answer(system, user) if system in READS else LlmError("no answer")


class Inline(JobRunner):
    def _dispatch_ai(self, job, fn):
        self._run_ai(job, fn)


class Held:
    """A model that waits, at the first prompt `at` is true of, until it is let go."""

    def __init__(self, answer=answered, at=lambda system, user: True):
        self.at, self.answer, self.reached, self.go, self.used = at, answer, threading.Event(), threading.Event(), False

    def __call__(self, system, user):
        if not self.used and self.at(system, user):
            self.used = True
            self.reached.set()
            assert self.go.wait(60)
        return self.answer(system, user)


def _until(true, seconds=60):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never came"
        time.sleep(0.01)


def _run(runner, rid=1):
    """One run of the review, as the queue does it."""
    runner.submit_review(rid)
    runner._run(*runner._q.get_nowait())


def _idle(runner):
    _until(lambda: not runner.pool.reads)


def _drawn(monkeypatch, *batches_with_one):
    """Each chapter gets a scene, or those named."""
    from test_scene_ideas import idea
    scene = Scene.model_validate(idea("Lift"))
    monkeypatch.setattr(scenes_of, "checked", lambda asker, about: Drawn(
        scene if not batches_with_one or about.chapter.batch in batches_with_one else None))


# ------------------------------------------------------------------ the state
def test_the_state_follows_a_run(fx, tmp_path):
    seen = []

    def answer(system, user):
        seen.append(state_of(svc, 1))
        return answered(system, user)
    svc = make_services(fx, tmp_path, strong=ScriptedLlm(answer))
    svc.cfg.llm.budget.scenes_per_review = 12
    svc.store.create_review("t", "owner", [101, 102, 103, 104, 105])
    runner, stage = Inline(svc), svc.store.set_stage

    def watched(*args):
        seen.append(state_of(svc, 1))
        stage(*args)
    svc.store.set_stage = watched
    runner.submit_review(1)
    assert state_of(svc, 1) == WAITING
    runner._run(*runner._q.get_nowait())
    told = [s for n, s in enumerate(seen) if n == 0 or s != seen[n - 1]]
    assert told == [WAITING, MAKING, State(state="ready", scenes="making", read=True)]
    assert state_of(svc, 1) == MADE and len(svc.store.get_blob(1, "guided_read")["batches"]) == 4
    assert [(c["none_because"], c["scene"]) for c in svc.store.get_blob(1, "guided_scenes") if not c["point"]] \
        == [("It changes a name.", None)] * 4
    assert svc.store.get_review(1)["status"] == "degraded" and runner.busy() is None


def test_scenes_are_ready_when_a_chapter_has_one(open_, monkeypatch):  # noqa: F811
    svc = open_(answered, **SCENES)
    _drawn(monkeypatch)
    assert start(Inline(svc), 1, "owner")
    assert state_of(svc, 1) == READY
    assert all(c["scene"] for c in svc.store.get_blob(1, "guided_scenes"))


@pytest.mark.parametrize("why", ["no model", "a changes run", "the setting"])
def test_a_review_that_gets_no_read_is_off(open_, why):  # noqa: F811
    svc = open_(None if why == "no model" else answered)
    if why == "a changes run":
        svc.store.put_blob(1, "guided_read", {})           # even while an older read stands
        svc.store.put_blob(1, "mode", "changes")
    svc.cfg.analysis.guided_read = why != "the setting"
    for status in ("done", "running"):
        svc.store.set_review_status(1, status)
        assert state_of(svc, 1) == State(state="off")
    svc.store.put_blob(1, "guided_state", {"state": "failed", "why": "no answer"})           # from before it was turned off
    assert state_of(svc, 1) == State(state="off")


def test_a_run_without_a_read_starts_none(open_, monkeypatch):  # noqa: F811
    svc = open_(answered)
    svc.cfg.analysis.guided_read = False
    monkeypatch.setattr("codetortoise.pipeline.run_review", lambda rid, svc, **kw: svc.store.set_review_status(rid, "done"))
    runner = Inline(svc)
    _run(runner)
    assert runner.ai_jobs == {} and svc.store.get_blob(1, "guided_state") is None


def test_a_review_last_run_before_this_is_old(open_):  # noqa: F811
    svc = open_(answered)
    assert state_of(svc, 1) == State(state="old")
    svc.store.set_review_status(1, "running")              # a run that nobody said a read follows, as the command line's
    assert state_of(svc, 1) == State(state="old")


def test_a_read_made_by_the_command_line_is_ready(open_):  # noqa: F811
    svc = open_(answered)
    making.make_read(svc, 1, say=lambda said: None)
    assert state_of(svc, 1) == MADE


def test_a_grouping_that_fails_is_told(open_):  # noqa: F811
    svc = open_(lambda s, u: LlmError("no answer") if read_step(u) == "batches" else answered(s, u))
    status = svc.store.get_review(1)["status"]
    start(Inline(svc), 1, "owner")
    got = state_of(svc, 1)
    assert got.state == "failed" and "could not be put in batches" in got.why and "no answer" in got.why
    assert svc.store.get_review(1)["status"] == status and svc.store.get_blob(1, "guided_read") is None


def test_the_state_is_in_the_store_not_in_the_jobs(open_):  # noqa: F811
    svc = open_(answered)
    start(Inline(svc), 1, "owner")
    again = open_(answered, copy=False)                    # another server on the same folder
    assert state_of(again, 1) == state_of(svc, 1) == MADE


# ------------------------------------------------------------------ the job
def test_two_starts_at_once_make_one_read(open_):  # noqa: F811
    held = Held()
    svc = open_(held)
    runner, got = JobRunner(svc, AiPool(4)), []
    both = threading.Barrier(2)

    def ask():
        both.wait()
        got.append(start(runner, 1, "owner"))
    threads = [threading.Thread(target=ask) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(got) == [False, True] and held.reached.wait(60) and state_of(svc, 1) == MAKING
    held.go.set()
    _idle(runner)
    assert len(runner.ai_jobs[1]) == 1 and [read_step(p) for p in svc.big.prompts].count("batches") == 1
    assert start(runner, 1, "owner")                       # one that is made is no hindrance
    _idle(runner)


def test_another_review_is_not_held_up(open_, monkeypatch):  # noqa: F811
    held = Held()
    svc = open_(held)
    ran = []
    monkeypatch.setattr("codetortoise.pipeline.run_review", lambda rid, svc, **kw: (svc.store.set_review_status(rid, "done"),
                                                                                              ran.append(rid)))
    runner = JobRunner(svc)
    runner.start()
    runner.submit_review(1)
    assert held.reached.wait(60) and runner.busy() is None
    svc.cfg.analysis.guided_read = False
    runner.submit_review(svc.store.create_review("other", "owner", [101]))
    _until(lambda: len(ran) == 2)
    svc.cfg.analysis.guided_read = True
    assert state_of(svc, 1) == MAKING
    held.go.set()
    _idle(runner)
    runner.stop()
    assert runner.join(10)


@pytest.mark.parametrize("at", ["batches", "opening", "scenes"])
def test_a_run_that_ends_meanwhile_leads_to_a_second_read(open_, at):  # noqa: F811
    """The older read is never stored, nor are its scenes, whatever it was at."""
    held = Held(at=lambda s, u: s in DRAWS if at == "scenes" else s in READS and read_step(u) == at)
    svc = open_(held, **SCENES)
    runner = JobRunner(svc, AiPool(4))
    start(runner, 1, "owner")
    assert held.reached.wait(60)
    stored = []
    change = svc.store.change_scenes

    def changed(rid, blob, *args, **kw):                   # both are stored by it, the read first
        change(rid, blob, *args, **kw)
        stored.append(next(k for k in ("guided_scenes", "guided_read") if svc.store.has_blob(rid, k)))
    svc.store.change_scenes = changed
    _run(runner)
    assert state_of(svc, 1) == MAKING and not svc.store.has_blob(1, "guided_read")
    assert len(runner.ai_jobs[1]) == 1 and stored == []     # the job that was overtaken goes on with the new one
    held.go.set()
    _idle(runner)
    assert state_of(svc, 1) == MADE and stored == ["guided_read", "guided_scenes"]


def test_a_read_overtaken_by_a_run_that_is_still_going_stops(open_):  # noqa: F811
    held = Held()
    svc = open_(held)
    runner = JobRunner(svc, AiPool(4))
    start(runner, 1, "owner")
    assert held.reached.wait(60)
    runner.submit_review(1)
    held.go.set()
    _idle(runner)
    assert [read_step(p) for p in svc.big.prompts] == ["reasons", "check"] and state_of(svc, 1) == WAITING     # one step


def test_a_run_drops_the_read_its_scenes_and_its_state(open_, monkeypatch):  # noqa: F811
    svc = open_(answered, **SCENES)
    _drawn(monkeypatch)
    start(Inline(svc), 1, "owner")
    assert svc.store.blob_keys(1, "guided_s") == ["guided_scenes", "guided_state"]
    run_review(1, svc)                                     # by the command line: nothing follows it
    assert not svc.store.blob_keys(1, "guided_s") and not svc.store.has_blob(1, "guided_read")
    assert state_of(svc, 1) == State(state="old")


def test_a_restart_ends_what_was_waiting_or_being_made(open_, monkeypatch):  # noqa: F811
    svc = open_(answered, **SCENES)
    lost = State(state="failed", why="interrupted by a restart")
    for state in ("making", "waiting"):
        svc.store.put_blob(1, "guided_state", {"state": state, "key": "k"})
        assert after_restart(svc.store) == 1 and state_of(svc, 1) == lost and after_restart(svc.store) == 0
    _drawn(monkeypatch)
    assert start(Inline(svc), 1, "owner") and state_of(svc, 1) == READY and after_restart(svc.store) == 0
    svc.store.put_blob(1, "guided_state", {"state": "making", "key": "k"})    # a second try: the first read still stands
    assert after_restart(svc.store) == 1 and state_of(svc, 1) == READY.model_copy(update={"why": lost.why, "kept": True})
    svc.store.replace_blobs(1, ["guided_scenes"], [], {"guided_state": {"state": "ready", "scenes": "making", "key": "k"}})
    assert after_restart(svc.store) == 1
    assert state_of(svc, 1) == MADE.model_copy(update={"why": "the animated scenes: interrupted by a restart"})


def test_a_server_that_starts_ends_them(open_):  # noqa: F811
    svc = open_(answered)
    svc.store.put_blob(1, "guided_state", {"state": "making", "key": "k"})
    make_app(svc, Inline(svc))
    assert state_of(svc, 1).why == "interrupted by a restart"


@pytest.mark.parametrize("broken", ["the read", "every state", "the last states"])
def test_nothing_that_breaks_touches_the_review(open_, monkeypatch, broken):  # noqa: F811
    svc = open_(answered)
    monkeypatch.setattr("codetortoise.pipeline.run_review", lambda rid, svc, **kw: svc.store.set_review_status(rid, "done"))
    if broken == "the read":
        monkeypatch.setattr(making, "make_read", lambda *a, **kw: 1 / 0)
    else:
        for name in ("put_blob", "replace_blobs") if broken == "every state" else ("replace_blobs",):
            def fails(rid, *args, real=getattr(svc.store, name), **kw):
                if any("guided_state" in a for a in args if isinstance(a, dict | str)):
                    raise OSError("the disk is full")
                return real(rid, *args, **kw)
            monkeypatch.setattr(svc.store, name, fails)
    runner = Inline(svc)
    _run(runner)
    assert svc.store.get_review(1)["status"] == "done" and runner.busy() is None and not runner.pool.reads
    if broken == "the read":
        assert state_of(svc, 1) == State(state="failed", why="something went wrong on the server; try again")


def test_a_run_that_failed_has_nothing_to_explain(open_, monkeypatch):  # noqa: F811
    svc = open_(answered)
    monkeypatch.setattr("codetortoise.pipeline.run_review", lambda rid, svc, **kw: svc.store.set_review_status(rid, "failed"))
    _run(Inline(svc))
    assert state_of(svc, 1) == State(state="failed", why="the review's run failed; run the review again") and svc.big.prompts == []


def test_a_run_with_another_waiting_leaves_the_read_to_that_one(open_):  # noqa: F811
    svc = open_(answered)
    runner, stage = JobRunner(svc), svc.store.set_stage
    owner = _login(make_app(svc, runner), "owner")

    def again(rid, name, status, *more):
        stage(rid, name, status, *more)
        if name == "board" and status == "running" and runner._q.empty():
            runner.submit_review(1)
    svc.store.set_stage = again
    runner.submit_review(1)
    runner._run(*runner._q.get_nowait())
    assert svc.store.get_review(1)["status"] == "degraded" and not runner.ai_jobs and state_of(svc, 1) == WAITING
    assert owner.post("/api/reviews/1/guided").status_code == 409 and svc.big.prompts == []
    svc.store.set_stage = stage
    runner._run(*runner._q.get_nowait())
    _idle(runner)
    assert state_of(svc, 1) == MADE and len(runner.ai_jobs[1]) == 1


def test_a_job_that_cannot_be_queued_is_told(open_):  # noqa: F811
    svc = open_(answered)
    runner = JobRunner(svc)
    runner.pool.executor.shutdown()
    making.after_run(runner, 1)
    assert state_of(svc, 1).state == "failed" and "couldn't be started" in state_of(svc, 1).why and not runner.pool.reads
    [job] = runner.ai_jobs[1]
    assert job["status"] == "failed" and "shutdown" in job["error"]


def test_a_retry_keeps_the_read_and_its_scenes_until_the_next(open_, monkeypatch):  # noqa: F811
    svc = open_(answered, **SCENES)
    _drawn(monkeypatch)
    start(Inline(svc), 1, "owner")
    svc.big.answer = held = Held()
    runner = JobRunner(svc)
    for key in svc.store.blob_keys(1, "guided_answer:"):                           # so that it is asked anew
        svc.store.put_blob(1, key, {"reply": 7})
    lacking(svc)
    start(runner, 1, "owner")
    assert held.reached.wait(60)
    assert state_of(svc, 1) == State(state="making", scenes="ready", read=True)
    assert svc.store.has_blob(1, "guided_read") and svc.store.has_blob(1, "guided_scenes")
    held.answer = lambda s, u: LlmError("no answer")
    held.go.set()
    _idle(runner)
    got = state_of(svc, 1)
    assert (got.state, got.scenes, got.read) == ("ready", "ready", True) and "no answer" in got.why


def test_a_queued_re_run_keeps_the_read_until_it_starts(open_, monkeypatch):  # noqa: F811
    svc = open_(answered, **SCENES)
    _drawn(monkeypatch)
    runner = Inline(svc)
    start(runner, 1, "owner")
    runner.submit_review(1)
    assert state_of(svc, 1) == State(state="waiting", scenes="ready", read=True)


# ------------------------------------------------------------------ a run that stops or breaks
class Killed(BaseException):
    """The server ends here."""


def _killed_at(svc, name):
    stage = svc.store.set_stage

    def killed(rid, which, status, *more):
        if which == name:
            raise Killed
        stage(rid, which, status, *more)
    svc.store.set_stage = killed
    return lambda: setattr(svc.store, "set_stage", stage)


def _restarted(svc):
    """The same data under a new server: its queue is empty."""
    runner = JobRunner(svc)
    owner = _login(make_app(svc, runner), "owner")
    return runner, owner, lambda: owner.get("/api/reviews/1").json()


LOST = "the review's run was interrupted by a restart; run the review again"


@pytest.mark.parametrize("when", ["queued", "running", "between"])
@pytest.mark.parametrize("said", [True, False])
def test_a_run_that_a_restart_stopped_can_be_run_again(open_, when, said):  # noqa: F811
    svc = open_(answered)
    first = JobRunner(svc)
    first.submit_review(1)
    if when != "queued":
        alive = _killed_at(svc, "facts")
        with pytest.raises(Killed):
            first._run(*first._q.get_nowait())
        alive()
        if when == "running":
            svc.store.set_stage(1, "facts", "running")
    if not said:                                           # stopped before there were states, or it couldn't be stored
        svc.store.replace_blobs(1, ["guided_state"], [], {})
    runner, owner, seen = _restarted(svc)
    got = seen()
    stages = {s["name"]: (s["status"], s["message"]) for s in got["stages"]}
    assert got["guided"] == {"state": "failed", "why": LOST, "scenes": "none", "read": False, "kept": False, "missing": None}
    assert not {"pending", "running"} & {status for status, _ in stages.values()}
    if when == "queued":                                   # what the run before made is all there
        assert got["review"]["status"] == "degraded" and stages["finalize"][0] == "degraded"
        assert "restarted" in stages["finalize"][1] and stages["facts"][0] == "ok"
    else:
        assert got["review"]["status"] == "failed" and stages["facts"][0] == "failed" and "restarted" in stages["facts"][1]
        assert stages["finalize"][0] == "skipped" and stages["diffmap"][0] == "ok"
    assert owner.post("/api/reviews/1/rerun").status_code == 200
    runner._run(*runner._q.get_nowait())
    _idle(runner)
    assert seen()["guided"] == MADE.model_dump() | {"missing": None} and seen()["review"]["status"] == "degraded"


def test_a_first_run_lost_with_the_queue_is_told(fx, tmp_path):
    svc = make_services(fx, tmp_path, strong=ScriptedLlm(answered))
    svc.store.create_review("t", "owner", [101])
    JobRunner(svc).submit_review(1)
    got = _restarted(svc)[2]()
    assert got["review"]["status"] == "failed" and got["guided"]["why"] == LOST
    assert (got["stages"][0]["name"], got["stages"][0]["status"]) == ("ingest", "failed")


def test_a_lost_re_run_leaves_the_review_the_mode_of_what_it_has(open_):  # noqa: F811
    svc = open_(answered)
    svc.store.put_blob(1, "mode", "changes")               # queued as such, once the model was taken away
    svc.store.set_review_status(1, "queued")
    assert _restarted(svc)[2]()["mode"] == "full"


@pytest.mark.parametrize("at", ["facts", "board"])
def test_a_review_cut_off_twice_is_not_taken_for_whole(open_, at):  # noqa: F811
    """What it holds is of two runs: the last one's facts, and the reading of the one before."""
    svc = open_(answered)
    first = JobRunner(svc)
    first.submit_review(1)
    alive = _killed_at(svc, at)
    with pytest.raises(Killed):
        first._run(*first._q.get_nowait())
    alive()
    for _ in range(2):                                     # Re-run is pressed, and its queue is lost, and again
        _, owner, seen = _restarted(svc)
        assert seen()["review"]["status"] == "failed"
        assert owner.post("/api/reviews/1/rerun").status_code == 200
    runner, owner, seen = _restarted(svc)
    got = seen()
    stages = {s["name"]: (s["status"], s["message"]) for s in got["stages"]}
    assert svc.store.has_blob(1, "reading") and got["review"]["status"] == "failed"
    assert stages["finalize"][0] == "failed" and "restarted" in stages["finalize"][1] and stages[at][0] == "failed"
    r = owner.post("/api/reviews/1/guided")
    assert r.status_code == 409 and "run the review again" in r.json()["detail"]
    assert svc.big.prompts == [] and not runner.ai_jobs
    assert (seen()["guided"]["state"], seen()["guided"]["read"]) == ("failed", False)
    assert owner.post("/api/reviews/1/rerun").status_code == 200
    runner._run(*runner._q.get_nowait())
    _idle(runner)
    assert seen()["guided"] == MADE.model_dump() | {"missing": None} and seen()["review"]["status"] == "degraded"


def test_a_run_that_breaks_twice_is_not_taken_for_whole(open_, monkeypatch):  # noqa: F811
    """The second time before it touched the stages."""
    svc = open_(answered)
    runner, stage = JobRunner(svc), svc.store.set_stage

    def full(*args):
        raise OSError("the disk is full")
    with monkeypatch.context() as m:
        m.setattr(svc.store, "set_stage", lambda rid, name, status, *more: full() if (name, status) == ("board", "running")
                  else stage(rid, name, status, *more))
        _run(runner)
    assert svc.store.get_review(1)["status"] == "failed"
    with monkeypatch.context() as m:
        m.setattr(svc.store, "start_run", full)
        _run(runner)
    stages = {s["name"]: (s["status"], s["message"]) for s in svc.store.list_stages(1)}
    assert svc.store.get_review(1)["status"] == "failed"
    assert stages["finalize"] == ("failed", "the run broke off: OSError: the disk is full")
    assert state_of(svc, 1).state == "failed" and svc.big.prompts == []


ENDS = {"ok": "whole", "degraded": "whole", "failed": "cut", "skipped": "cut", "pending": "cut", "running": "cut", None: "cut"}


@pytest.mark.parametrize("status", ["queued", "running"])
@pytest.mark.parametrize("names", [STAGES, CHANGES_STAGES], ids=["full", "changes"])
@pytest.mark.parametrize("ingest", ["ok", "degraded", "failed"])
@pytest.mark.parametrize("last", list(ENDS))
def test_only_a_run_that_ended_is_whole(tmp_path_factory, fx, last, ingest, names, status):
    """Whatever the last stage and the review's status say when the server is gone."""
    svc = make_services(fx, tmp_path_factory.mktemp("s"))
    svc.store.create_review("t", "owner", [101])
    asked = "full" if names is CHANGES_STAGES else "changes"                  # the lost run was to be of the other mode
    svc.store.put_blob(1, "mode", asked)
    svc.store.reset_stages(1, [n for n in names if n != "finalize" or last])
    for n in names[:-1]:
        svc.store.set_stage(1, n, ingest if n == "ingest" else "ok")
    if last:
        svc.store.set_stage(1, "finalize", last)
    svc.store.set_review_status(1, status)
    make_app(svc, JobRunner(svc))
    stages = {s["name"]: (s["status"], s["message"]) for s in svc.store.list_stages(1)}
    whole = ENDS[last] == "whole"
    assert svc.store.get_review(1)["status"] == ("degraded" if whole and ingest != "failed" else "failed")
    assert stages["finalize"][0] == ("degraded" if whole else "failed") and "restarted" in stages["finalize"][1]
    assert svc.store.review_mode(1) == ("full" if names is STAGES else "changes")
    before = svc.store.get_review(1)["status"]
    svc.store.set_review_status(1, "queued")               # and lost once more: nothing changes
    make_app(svc, JobRunner(svc))
    assert svc.store.get_review(1)["status"] == before


def test_a_run_whose_last_stage_fails_does_not_stay_running(open_, monkeypatch):  # noqa: F811
    svc = open_(answered)
    runner, real = JobRunner(svc), svc.store.set_review_status

    def fails(rid, status, *more):
        if status == "degraded":
            raise OSError("the disk is full")
        real(rid, status, *more)
    monkeypatch.setattr(svc.store, "set_review_status", fails)
    _run(runner)
    assert svc.store.get_review(1)["status"] == "failed" and state_of(svc, 1).state == "failed" and svc.big.prompts == []


@pytest.mark.parametrize("breaks", ["clear_ticks", "set_review_status"])
def test_a_run_that_breaks_at_its_start_leaves_no_older_read(open_, monkeypatch, breaks):  # noqa: F811
    svc = open_(answered, **SCENES)
    _drawn(monkeypatch)
    runner = JobRunner(svc)
    start(runner, 1, "owner")
    _idle(runner)
    assert state_of(svc, 1) == READY
    real = getattr(svc.store, breaks)

    def broken(rid, *args):
        if breaks != "set_review_status" or args[0] == "running":
            raise OSError("the disk is full")
        return real(rid, *args)
    monkeypatch.setattr(svc.store, breaks, broken)
    _run(runner)
    got = state_of(svc, 1)
    assert (got.state, got.read) == ("failed", False) and got.why == "the review's run broke off; run the review again"
    assert not svc.store.has_blob(1, "guided_read") and not svc.store.has_blob(1, "guided_scenes")


def test_the_servers_run_waits_for_one_of_the_command_line(open_, monkeypatch):  # noqa: F811
    monkeypatch.setattr("codetortoise.pipeline.RUN_AGAIN", 0.05)
    svc = open_(answered)
    runner, before = JobRunner(svc), svc.store.list_stages(1)
    with alone(svc.store, 1, "run") as mine:
        assert mine
        with pytest.raises(RunsAlready):
            run_review(1, svc)
        runner.submit_review(1)
        t = threading.Thread(target=lambda: runner._run(*runner._q.get_nowait()))
        t.start()
        time.sleep(0.4)
        assert svc.store.list_stages(1) == before and t.is_alive()
    t.join(60)
    _idle(runner)
    assert not t.is_alive() and state_of(svc, 1) == MADE and svc.store.list_stages(1) != before


def test_a_run_that_cannot_even_start_takes_nothing_away(open_, monkeypatch):  # noqa: F811
    """The drop of the last run's read and the reset of its stages are one: a `same_run` that asks in between can't take the new
    run for the old one, and a start that fails leaves the read with the run that it explains."""
    svc = open_(answered)
    runner = JobRunner(svc)
    start(runner, 1, "owner")
    _idle(runner)
    was, stages = svc.store.get_blob(1, "guided_read"), svc.store.list_stages(1)
    monkeypatch.setattr("codetortoise.pipeline.STAGES", ["ingest", "ingest"])         # the last statement of the start fails
    with pytest.raises(sqlite3.IntegrityError):
        run_review(1, svc)
    assert was and svc.store.get_blob(1, "guided_read") == was and svc.store.list_stages(1) == stages
    _run(runner)
    got = state_of(svc, 1)
    assert got.state == "ready" and got.why == "the review's run broke off; run the review again"


def test_a_review_whose_run_failed_is_to_be_run_again_first(open_):  # noqa: F811
    svc = open_(answered)
    runner = JobRunner(svc)
    owner = _login(make_app(svc, runner), "owner")
    svc.source.load = lambda cls: 1 / 0
    _run(runner)
    assert svc.store.get_review(1)["status"] == "failed"
    r = owner.post("/api/reviews/1/guided")
    assert r.status_code == 409 and "run the review again" in r.json()["detail"] and not runner.ai_jobs


def test_a_run_of_the_command_line_is_left_alone(open_):  # noqa: F811
    """It promises no read, and a server that starts beside it doesn't end it."""
    svc, seen = open_(answered), []
    stage = svc.store.set_stage

    def watched(rid, name, status, *more):
        stage(rid, name, status, *more)
        if name == "facts" and status == "running":
            make_app(svc, Inline(svc))
            seen.append((svc.store.get_review(1)["status"], {s["name"]: s["status"] for s in svc.store.list_stages(1)}["facts"]))
        seen.append(state_of(svc, 1))
    svc.store.set_stage = watched
    run_review(1, svc)
    assert ("running", "running") in seen and [s for s in seen if isinstance(s, State) and s != State(state="old")] == []


@pytest.mark.parametrize("breaks", ["run_review", "start_run", "set_stage", "clear_ticks"])
def test_a_run_that_breaks_leaves_nothing_waiting(open_, monkeypatch, breaks):  # noqa: F811
    svc = open_(answered)

    def broken(*args, **kw):
        if breaks != "set_stage" or args[1] == "facts" and not broken.once:
            broken.once = True
            raise OSError("the disk is full")
        return real(*args, **kw)
    broken.once = False
    real = svc.store.set_stage
    with monkeypatch.context() as m:
        m.setattr("codetortoise.pipeline.run_review", broken) if breaks == "run_review" else m.setattr(svc.store, breaks, broken)
        runner = JobRunner(svc)
        owner = _login(make_app(svc, runner), "owner")
        assert owner.post("/api/reviews/1/rerun").status_code == 200
        runner._run(*runner._q.get_nowait())
    got = owner.get("/api/reviews/1").json()
    assert got["guided"]["state"] == "failed" and got["guided"]["why"].endswith("run the review again") and runner.busy() is None
    assert got["review"]["status"] == ("degraded" if breaks in ("run_review", "start_run") else "failed")
    assert any("the disk is full" in s["message"] for s in got["stages"])
    assert not {"pending", "running"} & {s["status"] for s in got["stages"]}
    assert owner.post("/api/reviews/1/rerun").status_code == 200
    runner._run(*runner._q.get_nowait())
    _idle(runner)
    assert state_of(svc, 1) == MADE


# ------------------------------------------------------------------ the scenes
def test_a_scene_call_that_fails_leaves_the_read_ready(open_):  # noqa: F811
    svc = open_(lambda s, u: LlmError("no answer") if s in DRAWS else answered(s, u), **SCENES)
    start(Inline(svc), 1, "owner")
    assert state_of(svc, 1) == MADE
    assert all("no answer" in c["notes"][0] for c in svc.store.get_blob(1, "guided_scenes"))


def test_scenes_that_break_leave_the_read_ready(open_, monkeypatch):  # noqa: F811
    svc = open_(answered, **SCENES)
    monkeypatch.setattr(making, "make_scenes", lambda *a: 1 / 0)
    start(Inline(svc), 1, "owner")
    assert state_of(svc, 1) == MADE.model_copy(update={"why": "the animated scenes: ZeroDivisionError: division by zero"})


def test_a_batch_that_could_not_be_explained_tells_the_owner_why(open_):  # noqa: F811
    svc = open_(lambda s, u: LlmError("no answer") if read_step(u) == READ_TITLES[3] else answered(s, u), **SCENES)
    start(Inline(svc), 1, "owner")
    got = state_of(svc, 1)
    assert (got.state, got.read, got.scenes) == ("ready", True, "none")
    assert got.why == "some of it couldn't be written: the AI gave no answer that can be used. Batch 4 has no explanation."
    start(Inline(svc), 1, "owner")
    assert state_of(svc, 1) == got                         # it failed once more


@pytest.mark.parametrize("why", ["only the weak model", "no allowance", "the default", "no chapter"])
def test_no_scene_is_asked_for(open_, why):  # noqa: F811
    asked = []

    def answer(system, user):
        asked.append(system)
        return LlmError("no answer") if why == "no chapter" and read_step(user) in READ_TITLES else answered(system, user)
    budget = {"no allowance": {"scenes_per_review": 0}, "the default": {}}.get(why, SCENES)
    svc = open_(answer, weak=why == "only the weak model", **budget)
    start(Inline(svc), 1, "owner")
    got = state_of(svc, 1)
    assert got.model_copy(update={"why": ""}) == MADE and bool(got.why) == (why == "no chapter")
    assert not DRAWS & set(asked) and not svc.store.has_blob(1, "guided_scenes")
    assert READS & set(asked) and svc.ledger.usage(1)["scenes"]["used"] == 0


def test_scenes_are_kept_only_with_the_read_they_were_made_for(open_, monkeypatch):  # noqa: F811
    """Another read may come from the command line, while they are drawn or after."""
    svc = open_(answered, **SCENES)
    _drawn(monkeypatch)
    start(Inline(svc), 1, "owner")
    making.make_read(svc, 1, say=lambda said: None)
    assert state_of(svc, 1) == READY                       # the same text keeps what was drawn for it
    svc.store.replace_blobs(1, ["guided_scenes"], [], {})
    real = making.make_scenes

    def meanwhile(asker, read, *rest):
        svc.store.put_blob(1, "guided_read", read.model_copy(update={"headline": "Another"}))
        return real(asker, read, *rest)
    monkeypatch.setattr(making, "make_scenes", meanwhile)
    start(Inline(svc), 1, "owner")
    assert not svc.store.has_blob(1, "guided_scenes")
    assert state_of(svc, 1) == MADE.model_copy(update={"why": "the animated scenes: another read was stored meanwhile"})


def test_scenes_that_cannot_be_stored_say_so(open_, monkeypatch):  # noqa: F811
    svc = open_(answered, **SCENES)
    _drawn(monkeypatch)

    change = svc.store.change_scenes

    def fails(rid, *args, **kw):
        if svc.store.has_blob(rid, "guided_read"):         # the read was stored by it before
            raise OSError("the disk is full")
        return change(rid, *args, **kw)
    svc.store.change_scenes = fails
    start(Inline(svc), 1, "owner")
    assert state_of(svc, 1) == MADE.model_copy(update={"why": "the animated scenes couldn't be stored; the server's log says why"})


def test_scenes_have_calls_of_their_own(open_):  # noqa: F811
    svc = open_(answered, read_per_review=9, **SCENES)
    start(Inline(svc), 1, "owner")
    u = svc.ledger.usage(1)
    assert (u["used"], u["tier1"]["used"]) == (0, 0)
    assert (u["read"], u["scenes"]) == ({"used": 9, "budget": 9}, {"used": 4, "budget": 12})


def test_each_run_of_the_review_can_pay_for_a_read(open_):  # noqa: F811
    """I2: the second or third run of a normal review lost its read, and then its analysis."""
    def forget():                                          # as when each run finds other changes: no reply is of use again
        svc.store.replace_blobs(1, ["guided_read"], ["guided_answer:"], {})
    svc = open_(answered, read_per_review=9, tier1_per_review=1)
    runner = JobRunner(svc)
    for n in (1, 2, 3):
        _run(runner)
        _idle(runner)
        assert state_of(svc, 1) == MADE and svc.store.get_blob(1, "guided_read")["calls"] == 9, n
        assert svc.ledger.usage(1)["read"] == {"used": 9, "budget": 9}
        forget()
    start(runner, 1, "owner")                              # trying again within the run has none left
    _idle(runner)
    assert "has used its AI calls" in state_of(svc, 1).why and svc.ledger.usage(1)["tier1"]["used"] == 0


# ------------------------------------------------------------------ the routes
def _login(app, user):
    c = TestClient(app)
    assert c.post("/api/login", json={"user": user, "password": "x"}).status_code == 200
    return c


def test_the_page_is_told_the_state_and_the_owner_can_start_one(open_):  # noqa: F811
    svc = open_(answered)
    app = make_app(svc, Inline(svc))
    owner, bob = _login(app, "owner"), _login(app, "bob")

    def told():
        return bob.get("/api/reviews/1").json()["guided"]
    assert told() == {"state": "old", "why": "", "scenes": "none", "read": False, "kept": False}
    assert bob.post("/api/reviews/1/guided").status_code == 403 and svc.big.prompts == []
    r = owner.post("/api/reviews/1/guided")
    assert r.status_code == 202
    assert r.json() == told() == {"state": "ready", "why": "", "scenes": "none", "read": True, "kept": False}


@pytest.mark.parametrize("state, why, read, kept", [
    ("failed", "big-model: unreachable", False, False),
    ("ready", "big-model: unreachable", True, True),                       # another try failed; the read of before stays
    ("ready", f"{PARTLY}: unreachable. Batch 4 has no explanation.", True, False),
    ("ready", "the animated scenes: big-model: unreachable", True, False)])
def test_why_something_could_not_be_written_is_told_to_the_owner_alone(open_, state, why, read, kept):  # noqa: F811
    svc = open_(answered)
    app = make_app(svc, Inline(svc))
    owner, guest = _login(app, "owner"), _login(app, "bob")
    if read:
        assert owner.post("/api/reviews/1/guided").status_code == 202
    svc.store.put_blob(1, "guided_state", {"state": state, "why": why, "key": "k"})
    told = {"state": state, "why": why, "scenes": "none", "read": read, "kept": kept}
    missing = None if not why.startswith("the animated scenes") else \
        {"at": ANY, "why": "No animations are drawn here now.", "can": False, "drawing": False, "first": False}
    r = guest.get("/api/reviews/1")
    assert "unreachable" not in r.text
    assert r.json()["guided"] == told | {"why": ""}
    assert owner.get("/api/reviews/1").json()["guided"] == told | {"missing": missing}
    assert "unreachable" not in guest.get("/api/reviews/1/slides").text


def test_a_try_that_fails_at_once_tells_the_owner_who_asked_why(open_):  # noqa: F811
    svc = open_(lambda system, user: LlmUnreachable("big-model"))
    app = make_app(svc, Inline(svc))
    owner, guest = _login(app, "owner"), _login(app, "bob")
    assert "the AI couldn't be reached" in owner.post("/api/reviews/1/guided").json()["why"]
    r = guest.post("/api/reviews/1/guided")
    assert r.status_code == 403 and "reached" not in r.text
    assert guest.get("/api/reviews/1").json()["guided"]["why"] == ""


def test_one_is_refused_while_one_is_made_or_the_review_runs(open_):  # noqa: F811
    held = Held()
    svc = open_(held)
    runner = JobRunner(svc)
    owner = _login(make_app(svc, runner), "owner")
    for status in ("queued", "running"):
        svc.store.set_review_status(1, status)
        r = owner.post("/api/reviews/1/guided")
        assert r.status_code == 409 and re.search("re-run", r.json()["detail"])
    svc.store.set_review_status(1, "done")
    assert owner.post("/api/reviews/1/guided").json()["state"] == "making"
    assert held.reached.wait(60)
    r = owner.post("/api/reviews/1/guided")
    assert r.status_code == 409 and "being written" in r.json()["detail"]
    held.go.set()
    _idle(runner)


@pytest.mark.parametrize("why", ["no model", "a changes run", "the setting"])
def test_none_can_be_started_where_there_are_none(open_, why):  # noqa: F811
    svc = open_(None if why == "no model" else answered)
    if why == "a changes run":
        svc.store.put_blob(1, "mode", "changes")
    svc.cfg.analysis.guided_read = why != "the setting"
    owner = _login(make_app(svc, Inline(svc)), "owner")
    assert owner.post("/api/reviews/1/guided").status_code == 409 and state_of(svc, 1) == State(state="off")
