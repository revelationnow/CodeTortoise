"""The animations that couldn't be made: which they are, why, and having only those drawn (spec
2026-12-27-issue-then-solution §5)."""
import pytest
from scripted_llm import READ_TITLES, read_step, scene_answer
from test_guided_build import open_, reviewed  # noqa: F401  (fixtures)
from test_guided_making import DRAWS, Held, _idle, _login, answered
from test_scene_marks import _do, _no, _ok, _served, _told

from codetortoise.guided import making
from codetortoise.guided.blobs import BLOB, STATE
from codetortoise.guided.blobs import SCENES as STORED
from codetortoise.guided.making import after_restart, start, state_of
from codetortoise.llm.client import LlmError, LlmRefused, LlmUnreachable
from codetortoise.pipeline import JobRunner

R = "/api/reviews/1"
WAY = R + "/missing-scenes"
SECRET = "Words of the service on account 4711"


class Away:
    """The demo's model, whose service answers `n` calls for animations and then none, until `back`."""

    def __init__(self, error, n=0):
        self.error, self.n, self.asked = error, n, 0

    def __call__(self, system, user):
        if system not in DRAWS:
            said = answered(system, user)                  # its point is one to fix, which gets an animation too
            for p in said.get("points") or [] if isinstance(said, dict) and read_step(user) == READ_TITLES[0] else []:
                p["kind"] = "fix"
            return said
        self.asked += 1
        return scene_answer(user) if self.error is None or self.asked <= self.n else self.error


def _open(open_, error, n=0, **more):  # noqa: F811
    svc = _served(open_(Away(error, n), scenes_per_review=48, **more))
    svc.away = svc.big.answer
    return svc


def _missing(svc, who="owner"):
    return getattr(svc, who).get(R).json()["guided"]["missing"]


def _slides(svc):
    return svc.owner.get(R + "/slides").json()["batches"]


@pytest.mark.parametrize("error, why, asked", [
    (LlmUnreachable("down"), "The AI couldn't be reached.", 1),
    (LlmUnreachable("LLM HTTP 529", "overloaded"), "The AI was overloaded: try again later.", 1),
    (LlmUnreachable("LLM HTTP 429", "busy"), "The AI got too many requests: try again later.", 1),
    (LlmRefused(401, SECRET), "The AI's key wasn't accepted: ask whoever runs this server.", 1),
    (LlmRefused(402, SECRET), "The AI account has no credit left: ask whoever runs this server.", 1),
    (LlmError(SECRET), "The AI gave no answer that can be used.", None)])
def test_the_creator_is_told_which_are_missing_and_has_them_drawn(open_, error, why, asked):  # noqa: F811
    svc = _open(open_, error)
    got = _missing(svc)
    assert (got["why"], got["can"], got["drawing"]) == (why, True, False) and SECRET not in svc.owner.get(R).text
    assert {p["slide"] for p in got["at"] if not p["point"]} == {b["key"] for b in _slides(svc)}
    assert any(p["point"] for p in got["at"])
    assert asked is None or svc.away.asked == asked        # one that lasts isn't met by each of them
    assert "missing" not in svc.bob.get(R).json()["guided"]
    svc.away.error = None
    assert svc.owner.post(WAY).status_code == 202
    assert _missing(svc) is None and state_of(svc, 1).scenes == "ready"
    assert _slides(svc)[0]["scene"] and svc.store.get_blob(1, BLOB)
    _no(svc.owner.post(WAY), "No animation is missing any more.")


def test_what_is_there_stays_and_is_not_asked_for_again(open_):  # noqa: F811
    svc = _open(open_, LlmUnreachable("down"), 2)          # drawn and checked
    before = _slides(svc)[0]["scene"]
    assert before and _slides(svc)[0]["key"] not in [p["slide"] for p in _missing(svc)["at"] if not p["point"]]
    _ok(_do(svc, "use"))
    n, read, svc.away.error = len(svc.big.prompts), svc.store.get_blob(1, BLOB), None
    lacks = len(_missing(svc)["at"])
    assert svc.owner.post(WAY).status_code == 202
    new = svc.big.prompts[n:]
    assert len([p for p in new if "THE SCENE TO CHECK:" not in p]) == lacks and svc.store.get_blob(1, BLOB) == read
    assert _slides(svc)[0]["scene"] == before | {"by": "owner"}


def test_one_that_the_model_declined_or_that_was_wrong_is_not_missing(open_, monkeypatch):  # noqa: F811
    svc = _open(open_, None)
    assert _missing(svc) is None and [bool(b["scene"]) for b in _slides(svc)] == [True, False, False, False]
    _ok(_do(svc, "remove"))
    assert _missing(svc) is None
    _no(svc.owner.post(WAY), "No animation is missing any more.")


@pytest.mark.parametrize("off", ["the allowance", "the setting"])
def test_none_can_be_drawn_where_none_are_or_the_run_has_used_its_calls(open_, off):  # noqa: F811
    svc = _open(open_, LlmError("no answer"))
    n = svc.ledger.usage(1)["scenes"]["used"]
    svc.cfg.llm.budget.scenes_per_review = n + 3 if off == "the allowance" else 0
    why = {"the allowance": "This run of the review has used its AI calls for animations.",
           "the setting": "No animations are drawn here now."}[off]
    assert (_missing(svc)["why"], _missing(svc)["can"]) == (why, False)
    _no(svc.owner.post(WAY), why)


def test_those_that_a_restart_lost_are_missing(open_):  # noqa: F811
    svc = _open(open_, None)
    for why in ("", "some of it couldn't be written: batch 4: no answer"):
        svc.store.replace_blobs(1, [STORED], [], {STATE: {"state": "ready", "scenes": "making", "key": "k", "why": why}})
        assert after_restart(svc.store) == 1
        assert _missing(svc)["why"] == "The server was started again meanwhile." and len(_missing(svc)["at"]) > 1
        assert svc.owner.post(WAY).status_code == 202
        assert _missing(svc) is None and _slides(svc)[0]["scene"] and state_of(svc, 1).why == why


def test_scenes_that_broke_off_are_missing_also_after_a_try_that_fails(open_, monkeypatch):  # noqa: F811
    svc = _open(open_, None)
    svc.store.replace_blobs(1, [STORED], [], {STATE: {"state": "ready", "scenes": "making", "key": "k"}})
    after_restart(svc.store)
    real = making._make_missing
    monkeypatch.setattr(making, "_make_missing", lambda *a: 1 / 0)
    assert svc.owner.post(WAY).status_code == 202
    got = _missing(svc)
    assert got["can"] and len(got["at"]) > 1 and state_of(svc, 1).scenes == "none"
    monkeypatch.setattr(making, "_make_missing", real)
    assert svc.owner.post(WAY).status_code == 202 and _missing(svc) is None


def test_a_point_that_its_creator_has_drawn_meanwhile_is_not_drawn_twice(open_):  # noqa: F811
    svc = _open(open_, LlmUnreachable("down"))
    svc.away.error = None
    key = next(p["point"] for p in _missing(svc)["at"] if p["point"])
    _ok(svc.owner.post(f"{R}/points/{key}/scene"))
    assert _told(svc)[key]["ready"] and key not in [p["point"] for p in _missing(svc)["at"]]
    assert svc.owner.post(WAY).status_code == 202
    assert _told(svc)[key]["ready"] and _missing(svc) is None


def test_they_are_drawn_once_at_a_time_and_another_run_takes_over(open_):  # noqa: F811
    svc = _open(open_, LlmUnreachable("down"))
    svc.away.error = None
    svc.big.answer = held = Held(svc.away, at=lambda system, user: system in DRAWS)
    svc.runner = runner = JobRunner(svc)
    from helpers import make_app
    owner = _login(make_app(svc, runner), "owner")
    assert owner.post(WAY).status_code == 202 and held.reached.wait(60)
    assert _missing(svc)["drawing"] and not _missing(svc)["can"] and owner.get(R + "/making").json() is None
    assert svc.bob.get(R).json()["guided"]["scenes"] == "making"
    _no(owner.post(WAY), "The animations are being drawn. Wait until that is done.")
    assert start(runner, 1, "owner", anew=True)            # a new explanation is asked for
    held.go.set()
    _idle(runner)
    assert _missing(svc) is None and state_of(svc, 1).scenes == "ready"


def test_the_first_animations_are_on_their_way_while_they_are_drawn(open_):  # noqa: F811
    svc = _open(open_, None)
    late = {b["key"] for b in _slides(svc)}
    svc.store.replace_blobs(1, [STORED], [], {STATE: {"state": "ready", "scenes": "making", "key": "k"}})
    got = _missing(svc)
    assert (got["first"], got["drawing"], got["can"], got["why"]) == (True, True, False, "")
    assert {p["slide"] for p in got["at"]} == late and any(p["point"] for p in got["at"])
    assert "missing" not in svc.bob.get(R).json()["guided"]
    after_restart(svc.store)
    assert _missing(svc)["first"] is False
    assert svc.owner.post(WAY).status_code == 202 and _missing(svc) is None


def test_one_that_the_model_declines_when_it_is_asked_again_says_so(open_):  # noqa: F811
    svc = _open(open_, LlmUnreachable("down"), 2)
    assert not any(r["why"] for r in _told(svc).values())
    svc.away.error = None
    assert svc.owner.post(WAY).status_code == 202
    first, *others = _slides(svc)
    said = {r["slide"]: r["why"] for r in svc.owner.get(R + "/scenes").json()["scenes"] if not r["point"]}
    assert said == {first["key"]: "", **{b["key"]: "The AI found nothing here that an animation would show." for b in others}}


def test_a_place_that_got_its_drawing_drops_the_request_that_failed_there(open_):  # noqa: F811
    svc = _open(open_, LlmUnreachable("down"))
    key = next(p["point"] for p in _missing(svc)["at"] if p["point"])
    _ok(svc.owner.post(f"{R}/points/{key}/scene"))         # it is still away
    assert _told(svc)[key]["why"] == "The AI can't be reached."
    svc.away.error = None
    assert svc.owner.post(WAY).status_code == 202
    assert (_told(svc)[key]["why"], bool(_told(svc)[key]["tag"]), svc.store.scene_requests(1)) == ("", True, {})


def test_nobody_else_can_have_them_drawn(open_):  # noqa: F811
    svc = _open(open_, LlmUnreachable("down"))
    _no(svc.bob.post(WAY), "Only the review's creator sees this.", 403)
    svc.store.set_review_status(1, "running")
    _no(svc.owner.post(WAY), "the review is being re-run")
