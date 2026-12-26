"""A guided read is made after each full run, with a state that outlives the server (spec 2026-12-24-guided-read §3, §7)."""
import re
import threading
import time

import pytest
from fastapi.testclient import TestClient
from helpers import make_app, make_services
from scripted_llm import READ_TITLES, ScriptedLlm, read_answer, read_step
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)

from codetortoise.guided import making
from codetortoise.guided import scenes as scenes_of
from codetortoise.guided.making import State, after_restart, start, state_of
from codetortoise.llm import batches, chapter_prompt, opening, reason_check, reasons, scene_judge, scene_prompt
from codetortoise.llm.client import LlmError
from codetortoise.llm.scene_ideas import Ideas
from codetortoise.pipeline import AiPool, JobRunner, run_review
from codetortoise.scenes.model import Scene

READS = {m.SYSTEM for m in (reasons, reason_check, batches, chapter_prompt, opening)}
DRAWS = {scene_prompt.SYSTEM, scene_prompt.SYSTEM_AGAIN, scene_judge.SYSTEM}
NONE = {"none_because": "It changes a name.", "scenes": []}
WAITING, MAKING = State(state="waiting"), State(state="making")
READY = State(state="ready", scenes="ready")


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
    monkeypatch.setattr(scenes_of, "checked_ideas", lambda asker, facts, chapter, stills: Ideas(
        [scene] if not batches_with_one or chapter.batch in batches_with_one else [], 0, "", []))


# ------------------------------------------------------------------ the state
def test_the_state_follows_a_run(fx, tmp_path):
    seen = []

    def answer(system, user):
        seen.append(state_of(svc, 1))
        return answered(system, user)
    svc = make_services(fx, tmp_path, strong=ScriptedLlm(answer))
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
    assert told == [WAITING, MAKING, State(state="ready", scenes="making")]
    assert state_of(svc, 1) == State(state="ready") and len(svc.store.get_blob(1, "guided_read")["batches"]) == 4
    assert [(c["none_because"], c["scenes"]) for c in svc.store.get_blob(1, "guided_scenes")] == [("It changes a name.", [])] * 4
    assert svc.store.get_review(1)["status"] == "degraded" and runner.busy() is None


def test_scenes_are_ready_when_a_chapter_has_one(open_, monkeypatch):  # noqa: F811
    svc = open_(answered)
    _drawn(monkeypatch)
    assert start(Inline(svc), 1, "owner")
    assert state_of(svc, 1) == READY
    assert [len(c["scenes"]) for c in svc.store.get_blob(1, "guided_scenes")] == [1, 1, 1]


@pytest.mark.parametrize("why", ["no model", "a changes run", "the setting"])
def test_a_review_that_gets_no_read_is_off(open_, why):  # noqa: F811
    svc = open_(None if why == "no model" else answered)
    if why == "a changes run":
        svc.store.put_blob(1, "guided_read", {})           # even while an older read stands
        svc.store.put_blob(1, "mode", "changes")
    svc.cfg.analysis.guided_read = why != "the setting"
    assert state_of(svc, 1) == State(state="off")
    svc.store.set_review_status(1, "running")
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
    svc.store.set_review_status(1, "running")
    assert state_of(svc, 1) == WAITING


def test_a_read_made_by_the_command_line_is_ready(open_):  # noqa: F811
    svc = open_(answered)
    making.make_read(svc, 1, say=lambda said: None)
    assert state_of(svc, 1) == State(state="ready")


def test_a_grouping_that_fails_is_told(open_):  # noqa: F811
    svc = open_(lambda s, u: LlmError("no answer") if read_step(u) == "batches" else answered(s, u))
    status = svc.store.get_review(1)["status"]
    start(Inline(svc), 1, "owner")
    got = state_of(svc, 1)
    assert got.state == "failed" and "could not be grouped into batches" in got.why and "no answer" in got.why
    assert svc.store.get_review(1)["status"] == status and svc.store.get_blob(1, "guided_read") is None


def test_the_state_is_in_the_store_not_in_the_jobs(open_):  # noqa: F811
    svc = open_(answered)
    start(Inline(svc), 1, "owner")
    again = open_(answered, copy=False)                    # another server on the same folder
    assert state_of(again, 1) == state_of(svc, 1) == State(state="ready")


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
    assert state_of(svc, 1) == MAKING
    held.go.set()
    _idle(runner)
    runner.stop()
    assert runner.join(10)


@pytest.mark.parametrize("at", ["batches", "opening", "scenes"])
def test_a_run_that_ends_meanwhile_leads_to_a_second_read(open_, at):  # noqa: F811
    """The older read is never stored, nor are its scenes, whatever it was at."""
    held = Held(at=lambda s, u: s in DRAWS if at == "scenes" else s in READS and read_step(u) == at)
    svc = open_(held)
    runner = JobRunner(svc, AiPool(4))
    start(runner, 1, "owner")
    assert held.reached.wait(60)
    stored = []
    real = svc.store.replace_blobs

    def watched(rid, keys, prefixes, puts, check=None):
        real(rid, keys, prefixes, puts, check)
        stored.extend(k for k in puts if k in ("guided_read", "guided_scenes"))
    svc.store.replace_blobs = watched
    _run(runner)
    assert state_of(svc, 1) == MAKING and not svc.store.has_blob(1, "guided_read")
    assert len(runner.ai_jobs[1]) == 1 and stored == []     # the job that was overtaken goes on with the new one
    held.go.set()
    _idle(runner)
    assert state_of(svc, 1) == State(state="ready") and stored == ["guided_read", "guided_scenes"]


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
    svc = open_(answered)
    _drawn(monkeypatch)
    start(Inline(svc), 1, "owner")
    assert svc.store.blob_keys(1, "guided_s") == ["guided_scenes", "guided_state"]
    run_review(1, svc)                                     # by the command line: nothing follows it
    assert not svc.store.blob_keys(1, "guided_s") and not svc.store.has_blob(1, "guided_read")
    assert state_of(svc, 1) == State(state="old")


def test_a_restart_ends_what_was_waiting_or_being_made(open_, monkeypatch):  # noqa: F811
    svc = open_(answered)
    lost = State(state="failed", why="interrupted by a restart")
    for state in ("making", "waiting"):
        svc.store.put_blob(1, "guided_state", {"state": state, "key": "k"})
        assert after_restart(svc.store) == 1 and state_of(svc, 1) == lost and after_restart(svc.store) == 0
    _drawn(monkeypatch)
    assert start(Inline(svc), 1, "owner") and state_of(svc, 1) == READY and after_restart(svc.store) == 0
    svc.store.put_blob(1, "guided_state", {"state": "making", "key": "k"})    # a second try: the first read still stands
    assert after_restart(svc.store) == 1 and state_of(svc, 1) == READY.model_copy(update={"why": lost.why})
    svc.store.put_blob(1, "guided_state", {"state": "ready", "scenes": "making", "key": "k"})
    assert after_restart(svc.store) == 1
    assert state_of(svc, 1) == State(state="ready", why="the animated scenes: interrupted by a restart")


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
        assert state_of(svc, 1) == State(state="failed", why="ZeroDivisionError: division by zero")


def test_a_run_that_failed_has_nothing_to_explain(open_, monkeypatch):  # noqa: F811
    svc = open_(answered)
    monkeypatch.setattr("codetortoise.pipeline.run_review", lambda rid, svc, **kw: svc.store.set_review_status(rid, "failed"))
    _run(Inline(svc))
    assert state_of(svc, 1) == State(state="failed", why="the review's run failed") and svc.big.prompts == []


def test_a_run_with_another_waiting_leaves_the_read_to_that_one(open_):  # noqa: F811
    svc = open_(answered)
    runner = Inline(svc)
    runner.submit_review(1)
    making.after_run(runner, 1)
    assert state_of(svc, 1) == WAITING and svc.big.prompts == []


def test_a_job_that_cannot_be_queued_is_told(open_):  # noqa: F811
    svc = open_(answered)
    runner = JobRunner(svc)
    runner.pool.executor.shutdown()
    making.after_run(runner, 1)
    assert state_of(svc, 1).state == "failed" and "couldn't be started" in state_of(svc, 1).why and not runner.pool.reads


# ------------------------------------------------------------------ the scenes
def test_a_scene_call_that_fails_leaves_the_read_ready(open_):  # noqa: F811
    svc = open_(lambda s, u: LlmError("no answer") if s in DRAWS else answered(s, u))
    start(Inline(svc), 1, "owner")
    assert state_of(svc, 1) == State(state="ready")
    assert all("no answer" in c["notes"][0] for c in svc.store.get_blob(1, "guided_scenes"))


def test_scenes_that_break_leave_the_read_ready(open_, monkeypatch):  # noqa: F811
    svc = open_(answered)
    monkeypatch.setattr(making, "make_scenes", lambda *a: 1 / 0)
    start(Inline(svc), 1, "owner")
    assert state_of(svc, 1) == State(state="ready", why="the animated scenes: ZeroDivisionError: division by zero")


@pytest.mark.parametrize("why", ["only the weak model", "no allowance", "no chapter"])
def test_no_scene_is_asked_for(open_, why):  # noqa: F811
    asked = []

    def answer(system, user):
        asked.append(system)
        return LlmError("no answer") if why == "no chapter" and read_step(user) in READ_TITLES else answered(system, user)
    svc = open_(answer, weak=why == "only the weak model", **({"scenes_per_review": 0} if why == "no allowance" else {}))
    start(Inline(svc), 1, "owner")
    assert state_of(svc, 1) == State(state="ready") and not DRAWS & set(asked) and not svc.store.has_blob(1, "guided_scenes")


def test_scenes_are_kept_only_with_the_read_they_were_made_for(open_, monkeypatch):  # noqa: F811
    """Another read may come from the command line, while they are drawn or after."""
    svc = open_(answered)
    _drawn(monkeypatch)
    start(Inline(svc), 1, "owner")
    making.make_read(svc, 1, say=lambda said: None)
    assert not svc.store.has_blob(1, "guided_scenes") and state_of(svc, 1) == State(state="ready")
    real = making.make_scenes

    def meanwhile(asker, read, facts, step):
        svc.store.put_blob(1, "guided_read", read.model_copy(update={"headline": "Another"}))
        return real(asker, read, facts, step)
    monkeypatch.setattr(making, "make_scenes", meanwhile)
    start(Inline(svc), 1, "owner")
    assert not svc.store.has_blob(1, "guided_scenes") and state_of(svc, 1) == State(state="ready")


def test_scenes_have_calls_of_their_own(open_):  # noqa: F811
    svc = open_(answered, tier1_per_review=8)
    start(Inline(svc), 1, "owner")
    u = svc.ledger.usage(1)
    assert (u["used"], u["tier1"], u["scenes"]) == (0, {"used": 8, "budget": 8}, {"used": 4, "budget": 12})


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
    assert told() == {"state": "old", "why": "", "scenes": "none"}
    assert bob.post("/api/reviews/1/guided").status_code == 403 and svc.big.prompts == []
    r = owner.post("/api/reviews/1/guided")
    assert r.status_code == 202 and r.json() == told() == {"state": "ready", "why": "", "scenes": "none"}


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
