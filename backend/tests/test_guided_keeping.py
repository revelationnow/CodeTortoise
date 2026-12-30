"""A new explanation never has less than the one it replaces (spec 2026-12-27-issue-then-solution; ruling R67): what could not be
written anew stays as it was, whenever the model stops."""
import re
import shutil
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from helpers import make_app, make_services, put_seen
from scripted_llm import READ_TITLES, read_step, scene_answer
from test_guided_build import Counting, _run_again, _with_text, reviewed  # noqa: F401  (a fixture)
from test_guided_making import DRAWS, Inline, _login
from test_points import _two

from codetortoise import points
from codetortoise.guided.blobs import ASKED, BLOB, SCENES
from codetortoise.guided.build import build_read
from codetortoise.guided.making import after_restart, start, state_of
from codetortoise.guided.rewriting import act
from codetortoise.llm.client import LlmRefused, LlmUnreachable

R = "/api/reviews/1"
FIRST, LOGGER, STRUCT, ENGINE = READ_TITLES
POINT = "One long line fails the whole program"
ANSWER = "A customer's log stopped.\nWe saw it on two boards."
CL = 101                              # of the first batch, whose issue is told otherwise once this reason is known


def model(system, user):
    """The demo's read with one point to fix, and an animation of the first batch and of that point."""
    return scene_answer(user) if system in DRAWS else _two("fix")(system, user)


class Stops:
    """The model answers `n` calls, and from then on fails as `why` says."""

    def __init__(self, n, why=LlmUnreachable("no route"), answer=model):
        self.left, self.why, self.answer, self.answered = n, why, answer, []

    def __call__(self, system, user):
        if self.left is not None and self.left <= 0:
            return self.why
        if self.left is not None:
            self.left -= 1
        self.answered.append((system, user))
        return self.answer(system, user)


def _open(fx, folder, answer=model, **limits):
    svc = make_services(fx, folder, strong=Counting(answer, "big"))
    for k, v in ({"scenes_per_review": 48, "read_per_review": 60} | limits).items():
        setattr(svc.cfg.llm.budget, k, v)
    svc.big, svc.runner = svc.strong, Inline(svc)
    svc.app = make_app(svc, svc.runner)
    svc.owner, svc.bob = _login(svc.app, "owner"), _login(svc.app, "bob")
    return svc


@pytest.fixture(scope="module")
def explained(fx, reviewed, tmp_path_factory):  # noqa: F811
    """The data folder of a review that is explained, and worked on by its creator and a reviewer."""
    d = tmp_path_factory.mktemp("explained") / "data"
    shutil.copytree(reviewed, d)
    svc = _open(fx, d)
    assert start(svc.runner, 1, "owner") and svc.store.share(1)
    first, logger = _slides(svc)[FIRST], _slides(svc)[LOGGER]
    ok = [svc.owner.put(f"{R}/points/{_points(first)[POINT]['key']}", json={"state": "fixing"}),
          svc.owner.put(f"{R}/scenes/{first['scene']['key']}", json={"do": "use"}),
          svc.owner.post(f"{R}/texts/B1/solution/rewrite", json={"wish": "Say it shorter.", "tag": first["solution"]["tag"]}),
          svc.owner.post(f"{R}/texts/B2/issue/rewrite", json={"wish": "No level at all", "tag": logger["issue"]["tag"]})]
    ready = {(t["batch"], t["topic"]): t["ready"] for t in svc.owner.get(R + "/scenes").json()["texts"]}
    ok += [svc.owner.put(f"{R}/texts/{b}/{t}", json={"do": "show", "tag": ready[b, t]})
           for b, t in (("B1", "solution"), ("B2", "issue"))]
    assert [r.status_code for r in ok] == [200, 200, 202, 202, 200, 200]
    return d


@pytest.fixture
def again(fx, explained, tmp_path):
    """`again(answer)`: a server of its own on a copy of that folder."""
    made = []

    def make(answer=model, **limits):
        d = tmp_path / f"data{len(made)}"
        shutil.copytree(explained, d)
        made.append(_open(fx, d, answer, **limits))
        return made[-1]
    return make


def _view(svc, who="owner"):
    r = getattr(svc, who).get(R + "/slides")
    assert r.status_code == 200, r.text
    return r.json()


def _slides(svc, who="owner"):
    return {b["title"]: b for b in _view(svc, who)["batches"]}


def _points(b):
    return {p["title"]: p for p in b["points"] if p["kind"] != "reason"}


def _text(t):
    return t and (t["title"], t["what"], t["hit"])


def _reads(svc, who):
    """All that somebody can read: by where it stands -> what stands there."""
    v = _view(svc, who)
    out = {"headline": v["headline"], "systems": str(v["systems"]), "passes": str(v["passes"])}
    for b in v["batches"]:
        for topic in ("issue", "solution"):
            if b[topic]:
                out[b["title"], topic] = _text(b[topic])
        if b["scene"]:
            out[b["title"], "scene"] = b["scene"]["scene"]["name"]
            out[b["title"], "confirmed"] = b["scene"]["by"]
        for title, p in _points(b).items() if who == "owner" else ():
            out[b["title"], title] = p["key"], p["kind"], p["state"], p["what"], p["ask"]
            if p["scene"]:
                out[b["title"], title, "scene"] = p["scene"]["scene"]["name"]
    return out


def _answer(svc, text=ANSWER, cl=CL):
    r = put_seen(svc.owner, f"{R}/reasons/{cl}", {"text": text})
    assert r.status_code == 202 and r.json()["queued"]


@pytest.fixture(scope="module")
def whole(fx, explained, tmp_path_factory):
    """What the same answer leads to while the model answers all: how many calls, and what both read before and after."""
    d = tmp_path_factory.mktemp("whole") / "data"
    shutil.copytree(explained, d)
    svc = _open(fx, d, Stops(None))
    was = {who: _reads(svc, who) for who in ("owner", "bob")}
    _answer(svc)
    now = {who: _reads(svc, who) for who in was}
    return SimpleNamespace(calls=len(svc.big.answer.answered), was=was, now=now)


MOST = 5                              # calls of the explanation that follows the answer; the first test holds it to that


def test_the_explanation_that_follows_an_answer_takes_so_many_calls(whole):
    assert whole.calls == MOST


@contextmanager
def _edited(fx, svc, text="// a new first line\n"):
    """A file outside the change that calls into it is edited in the workspace, and the review isn't run again."""
    read = svc.store.get_blob(1, BLOB)
    changed = {r["path"] for r in read["runs"]}
    [path] = {p["at"]["path"] for c in read["chapters"] for p in c["places"]} - changed
    f = Path(fx.root) / path
    was = f.read_text()
    f.write_text(text + was)
    try:
        yield
    finally:
        f.write_text(was)


@pytest.mark.parametrize("older", [False, True])
@pytest.mark.parametrize("edited", [False, True])
@pytest.mark.parametrize("n", range(MOST + 1))
def test_nothing_is_lost_wherever_the_model_stops(fx, again, whole, n, edited, older):
    """`older`: the read is of the version before, which didn't note what a second look has judged. `edited`: a calling file outside
    the change isn't what it was when the review ran."""
    svc = again(Stops(n))
    with _edited(fx, svc) if edited else nullcontext():
        _nothing_lost(svc, whole, older)
    if edited:                                             # whom nothing was answered for isn't asked for again
        assert {read_step(u) for _, u in svc.big.answer.answered} <= {FIRST, "points", "opening", ""}


def _nothing_lost(svc, whole, older):
    if older:
        raw = svc.store.get_blob(1, BLOB)
        svc.store.put_blob(1, BLOB, raw | {"chapters": [{k: v for k, v in c.items() if k != "looked"} for c in raw["chapters"]]})
    _answer(svc)
    for who in ("owner", "bob"):
        _whole(svc, who, whole.was[who], whole.now[who])


def _whole(svc, who, was, new):
    """Nothing that somebody could read is missing, and all of it is as it was or as the new explanation has it."""
    now = _reads(svc, who)
    assert was.keys() <= now.keys(), f"{who} lost {was.keys() - now.keys()}"
    assert not {k: v for k, v in now.items() if v not in (was.get(k), new.get(k, was.get(k)))}


def _raw(svc):
    s = svc.store
    return [s._raw(1, k) for k in (BLOB, SCENES, ASKED)], s.point_marks(1), s.scene_marks(1), s.text_marks(1)


def _state(svc):
    return svc.owner.get(R).json()["guided"]


def test_what_nothing_could_be_written_of_stays_byte_for_byte(again):
    svc = again(Stops(0))
    was = _raw(svc)
    _answer(svc)
    assert _raw(svc) == was
    s = _state(svc)
    assert (s["state"], s["read"], s["kept"], s["why"]) == ("ready", True, True, "the AI couldn't be reached")


def test_the_state_says_for_which_batches_the_new_text_is_missing(again):
    """Two batches get another reason; the model answers for the first alone."""
    svc = again(lambda s, u: LlmUnreachable("no route") if read_step(u) == LOGGER else model(s, u))
    svc.store.give_reason(1, "owner", "The log was too loud.", 103, "trigger", "", [], [])
    was = {who: _reads(svc, who) for who in ("owner", "bob")}
    _answer(svc)
    s = _state(svc)
    assert not s["kept"] and s["why"].startswith(
        "some of it couldn't be written: the AI couldn't be reached. Batch 2 keeps the explanation it had")
    assert _slides(svc)[FIRST]["issue"]["hit"].endswith("nothing at all.")
    for who, before in was.items():
        assert before.keys() <= _reads(svc, who).keys()
    n = len(svc.big.prompts)
    svc.big.answer = model
    assert svc.owner.post(R + "/guided").status_code == 202                      # Try again
    steps = [read_step(u) for u in svc.big.prompts[n:]]
    assert _state(svc)["why"] == "" and FIRST not in [x for x in steps[:1]] and steps[0] == LOGGER
    assert "reasons" not in steps and ENGINE not in steps and STRUCT not in steps
    n = len(svc.big.prompts)
    assert svc.owner.post(R + "/guided").status_code == 202 and len(svc.big.prompts) == n


@pytest.mark.parametrize("n", range(MOST + 1))
def test_trying_again_ends_with_everything_new_and_asks_nothing_twice(again, whole, n):
    svc = again(Stops(n))
    _answer(svc)
    svc.big.answer.left = None
    assert svc.owner.post(R + "/guided").status_code == 202
    for who in ("owner", "bob"):
        assert _reads(svc, who) == whole.now[who]
    assert _state(svc)["why"] == ""
    asked = [u for _, u in svc.big.answer.answered]
    assert len(asked) == len({*asked}) == whole.calls


def test_nothing_is_lost_when_the_allowance_is_used_up(again, whole):
    used = 9                                               # by the first explanation
    for more in range(4):
        svc = again(Stops(None), read_per_review=used + more)
        assert svc.ledger.read_used(1) == used
        _answer(svc)
        for who in ("owner", "bob"):
            _whole(svc, who, whole.was[who], whole.now[who])
        if more < 3:
            assert "this run of the review has used its AI calls; run the review again for more" in _state(svc)["why"]


def test_nothing_is_lost_when_the_server_stops_in_the_middle(again, whole):
    class Stopped(BaseException):
        pass

    def dies(system, user):
        raise Stopped
    svc = again(dies)
    was = _raw(svc)
    with pytest.raises(Stopped):
        svc.owner.put(f"{R}/reasons/{CL}", json={"text": ANSWER})
    after_restart(svc.store)
    assert _raw(svc) == was and state_of(svc, 1).kept
    svc.runner.pool.reads.clear()
    svc.big.answer = model
    assert svc.owner.post(R + "/guided").status_code == 202
    assert _reads(svc, "owner") == whole.now["owner"]


def test_two_answers_from_two_tabs_lose_nothing(again, whole):
    """The second comes while the model writes for the first, and then nobody answers any more."""
    svc = again(None)
    left = [1]

    def answer(system, user):
        if left[0]:
            left[0] = 0
            points.answer(svc.store, 1, 103, None, "owner", "The log was too loud.", False)          # as the route does
            assert start(svc.runner, 1, "owner", anew=True)
            return model(system, user)
        return LlmUnreachable("no route")
    svc.big.answer = answer
    _answer(svc)
    for who in ("owner", "bob"):
        assert whole.was[who].keys() <= _reads(svc, who).keys()
    svc.big.answer = model
    assert svc.owner.post(R + "/guided").status_code == 202
    assert {g["cl"] for g in svc.store.reasons_given(1)} == {101, 103} and _state(svc)["why"] == ""


def test_a_look_that_cannot_be_had_leaves_what_the_last_one_said(again):
    """The text is written anew, and nobody checks it: what was found to be so, or not to be, still is."""
    def answer(system, user):
        out = model(system, user)
        if read_step(user) == FIRST:                       # one more point, which nobody looked at
            out["points"].append({**out["points"][0], "title": "The count goes up", "cites": ["C2"], "places": [],
                                  "checks": []})
        return LlmRefused(429, "slow down") if read_step(user) == "points" else out
    svc = again(answer)
    _answer(svc)
    mine = _points(_slides(svc)[FIRST])
    assert (mine[POINT]["kind"], mine[POINT]["state"]) == ("fix", "fixing")
    assert mine["The count goes up"]["kind"] == "check"
    assert "nobody checked the new texts" in _state(svc)["why"].lower()


def test_what_a_look_took_out_stays_out_when_there_is_none(fx, reviewed, tmp_path):  # noqa: F811
    shutil.copytree(reviewed, tmp_path / "data")
    wrong = "Callers could check the result, but it told them nothing."

    def looks(system, user):
        out = model(system, user)
        if read_step(user) == "points":
            for i, text in re.findall(r"^(S\d+) \| (.*)$", user, re.M):
                if text == wrong:
                    next(v for v in out["sentences"] if v["id"] == i).update(right=False, why="No caller looks at it.")
        return out
    svc = _open(fx, tmp_path / "data", looks)
    assert start(svc.runner, 1, "owner") and _slides(svc)[FIRST]["issue"]["hit"] == ""

    def same(system, user):                                # the new text has the old sentence again
        out = scene_answer(user) if system in DRAWS else _two("fix", lambda user: True)(system, user)
        if read_step(user) == FIRST:
            out["issue"]["hit"] = wrong
        return LlmUnreachable("no route") if read_step(user) == "points" else out
    svc.big.answer = same
    _answer(svc)
    assert _slides(svc)[FIRST]["issue"]["hit"] == ""


def test_what_the_creator_did_while_nothing_could_be_written_stands(again):
    """They take a rewrite back while the model is asked in vain for another batch."""
    svc = again(None)

    def answer(system, user):
        if read_step(user) == FIRST and system not in DRAWS:
            t = _slides(svc)[LOGGER]
            row = next(r for r in svc.owner.get(R + "/scenes").json()["texts"] if (r["batch"], r["topic"]) == ("B2", "issue"))
            act(svc.store, 1, "B2", "issue", "undo", t["issue"]["tag"], row["step"])
        return model(system, user)
    svc.big.answer = answer
    _answer(svc)
    assert _slides(svc)[LOGGER]["issue"]["title"] == "No log level"
    assert _slides(svc)[FIRST]["issue"]["hit"].endswith("nothing at all.")


def test_after_a_new_run_the_batches_on_the_same_code_keep_what_they_had(again, whole):
    svc = again(Stops(None))
    svc.store.give_reason(1, "owner", ANSWER, CL, "trigger", "", [], [])         # so that the first is asked for again too
    was = _reads(svc, "bob")
    _with_text(svc, lambda path, text: text + "\nstatic int aaa(int n)\n{\n    return n + 1;\n}\n"
               if path.endswith("engine.cpp") else text)

    def answer(system, user):
        return model(system, user) if read_step(user) in ("reasons", "check", "batches") else LlmUnreachable("no route")
    svc.big.answer = answer
    _run_again(svc)
    assert start(svc.runner, 1, "owner")
    now = _reads(svc, "bob")
    gone = {k for k in was if k not in now}
    assert gone and {k[0] for k in gone} == {ENGINE}
    assert all(now[k] == v for k, v in was.items() if k[0] in (FIRST, LOGGER, STRUCT))
    assert _points(_slides(svc)[FIRST])[POINT]["kind"] == "fix"
    assert "Batch 1 keeps the explanation it had, batch 4 has no explanation and " in _state(svc)["why"]


def test_an_answer_of_the_second_model_is_used_again_when_nobody_answers(fx, reviewed, tmp_path):  # noqa: F811
    shutil.copytree(reviewed, tmp_path / "data")
    svc = _open(fx, tmp_path / "data", lambda s, u: LlmUnreachable("no route"))
    svc.llm = Counting(model, "small")
    assert start(svc.runner, 1, "owner")
    n = len(svc.llm.prompts)
    assert n and start(svc.runner, 1, "owner") and len(svc.llm.prompts) == n


# ------------------------------------------------------------------ the batches (rulings R71, R72)
def _forget(svc):
    """No reply is kept, as after an upgrade or with other code."""
    svc.store.replace_blobs(1, [], ["guided_answer:"], {})


def _still_there(was):
    """What they read after a new run on the same code: what the creator would fix is open again."""
    return {who: {k: tuple("open" if x == "fixing" else x for x in v) if isinstance(v, tuple) else v for k, v in some.items()}
            for who, some in was.items()}


def _steps(svc):
    return [read_step(u) for _, u in svc.big.answer.answered]


def test_on_the_same_run_an_answer_never_cuts_the_batches_anew(fx, again):
    svc = again(Stops(None))
    _forget(svc)
    was = svc.store.get_blob(1, BLOB)["batches"]
    svc.store.put_blob(1, "design_context", {"notes": "Now it is for something else."})
    with _edited(fx, svc):
        _answer(svc)
    assert not {"reasons", "check", "batches", LOGGER, STRUCT, ENGINE} & {*_steps(svc)} and FIRST in _steps(svc)
    assert svc.store.get_blob(1, BLOB)["batches"] == was


def test_a_new_run_whose_grouping_fails_keeps_the_batches_and_all_that_stands_in_them(again):
    svc = again(Stops(0))
    was = _still_there({who: _reads(svc, who) for who in ("owner", "bob")})
    _forget(svc)
    for _ in range(2):                                     # also when it is run once more
        _run_again(svc)
        assert start(svc.runner, 1, "owner")
        for who in was:
            assert _reads(svc, who) == was[who]
        why = _state(svc)["why"]
        assert why == ("some of it couldn't be written: the AI couldn't be reached. Batches 1, 2, 3 and 4 keep the "
                       "explanations they had, the changes are in the batches that they were in before and nobody looked again "
                       "why they were made.")
    svc.big.answer.left = None
    assert svc.owner.post(R + "/guided").status_code == 202                      # Try again asks for what is missing
    assert "batches" in _steps(svc) and _state(svc)["why"] == ""
    assert _reads(svc, "bob").keys() >= was["bob"].keys()
    n = len(svc.big.answer.answered)
    _answer(svc)
    assert "batches" not in _steps(svc)[n:]


def test_a_new_run_with_other_code_and_no_grouping_keeps_what_is_on_the_same_code_alone(again):
    svc = again(Stops(0))
    was = _still_there({who: _reads(svc, who) for who in ("owner", "bob")})
    _forget(svc)
    _with_text(svc, lambda path, text: text + "\nstatic int aaa(int n)\n{\n    return n + 1;\n}\n"
               if path.endswith("engine.cpp") else text)
    _run_again(svc)
    assert start(svc.runner, 1, "owner")
    for who, before in was.items():
        now = _reads(svc, who)
        assert all(now[k] == v for k, v in before.items() if k[0] in (FIRST, LOGGER, STRUCT))
        assert not any(k[0] == ENGINE for k in now)        # neither the name of the batch nor its texts are on this code
    read = svc.store.get_blob(1, BLOB)
    assert {r["part"] for r in read["runs"]} <= {p for b in read["batches"] for p in b["parts"]}
    assert "Batches 1, 2 and 3 keep the explanations they had" in _state(svc)["why"] and "no explanation" in _state(svc)["why"]


def test_a_new_run_on_other_code_alone_has_no_explanation_without_the_model(again):
    svc = again(Stops(0))
    _forget(svc)
    _with_text(svc, lambda path, text: "".join(f"{x} // {n}\n" for n, x in enumerate(text.split("\n"))))
    _run_again(svc)
    start(svc.runner, 1, "owner")
    assert svc.owner.get(R + "/slides").status_code == 404 and "could not be put in batches" in _state(svc)["why"]


def test_a_batch_that_stays_after_a_new_run_keeps_its_quoted_reasons(again):
    """The call for the reasons fails, and only the batches are answered (I1)."""
    svc = again(Stops(None))
    _forget(svc)
    quote = svc.store.list_cls(1)[0]["description"].split("\n")[0].strip()

    def answer(system, user):
        out = model(system, user)
        for e in out["changelists"] if read_step(user) == "reasons" else ():
            if e["cl"] == CL:
                e.update(questions=[], reasons=[
                    {"kind": "trigger", "text": quote, "quote": quote, "source": "description", "parts": []}])
        return out
    svc.big.answer = answer
    build_read(svc, 1, fresh=True)

    def quotes(who):
        return {t: [(q["text"], q["by"]) for q in b["issue"]["quotes"]] for t, b in _slides(svc, who).items() if b["issue"]}
    was = {who: quotes(who) for who in ("owner", "bob")}
    assert (quote, "") in was["bob"][FIRST]
    asks = [p["ask"] for b in _slides(svc).values() for p in b["points"] if p["kind"] == "reason"]
    for steps in (("batches",), ()):
        _forget(svc)
        svc.big.answer = lambda s, u, steps=steps: answer(s, u) if read_step(u) in steps else LlmUnreachable("no route")
        _run_again(svc)
        assert start(svc.runner, 1, "owner")
        assert {who: quotes(who) for who in was} == was
        assert [p["ask"] for b in _slides(svc).values() for p in b["points"] if p["kind"] == "reason"] == asks
