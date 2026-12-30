"""What the creator answers counts without the model (spec 2026-12-27-issue-then-solution; ruling R68): it stands under its
batch for everybody at once, told with its question, and can be changed or taken back."""
import sqlite3

import pytest
from helpers import put_seen
from scripted_llm import read_step
from test_guided_build import _described, open_, reviewed  # noqa: F401  (fixtures)
from test_guided_keeping import ANSWER, CL, FIRST, R, Stops, _open, _reads, _slides, _state, _view, again, explained  # noqa: F401
from test_guided_keeping import model as demo
from test_points import ENGINE, LOGGER, _asking, _asks, _demo, _served
from test_points import FIRST as DISPUTE

from codetortoise import points
from codetortoise.guided.blobs import BLOB
from codetortoise.guided.making import start
from codetortoise.guided.slides import sign_of
from codetortoise.llm.client import LlmUnreachable
from codetortoise.store import Store

MESSAGE = "The code doesn't do what the message says"


def _quotes(b):
    return [(q["text"], q["by"], q["question"]) for q in (b["issue"] or {"quotes": []})["quotes"] if q["by"]]


def _away(svc):
    svc.store.replace_blobs(1, [], ["guided_answer:"], {})
    svc.big.answer = lambda system, user: LlmUnreachable("no route")


def _shown(svc, title):
    """What each of its questions is told as above an answer."""
    return {p["ask"]: p["shown"] for p in _slides(svc)[title]["points"] if p["shown"]}


def _reasons(svc, title):
    """The creator's points on reasons in a batch: what each asks -> its state."""
    return {p["ask"]: p["state"] for p in _slides(svc)[title]["points"] if (p["kind"] == "reason" or p["cl"])}


def _put(svc, cl, text, **more):
    r = put_seen(svc.owner, f"{R}/reasons/{cl}", {"text": text, **more})
    assert r.status_code == 202, r.text
    return r.json()


def _back(svc, cl, status=202, who="owner", **which):
    r = getattr(svc, who).delete(f"{R}/reasons/{cl}", params=which)
    assert r.status_code == status, r.text


@pytest.mark.parametrize("who", ["owner", "bob"])
def test_an_answer_stands_for_everybody_while_the_model_is_away(again, who):  # noqa: F811
    svc = again(Stops(0))
    was, raw, before = _slides(svc, who)[FIRST], svc.store._raw(1, BLOB), _reads(svc, who)
    asked = [*_reasons(svc, FIRST)]
    shown = _shown(svc, FIRST)[asked[0]]
    _put(svc, CL, ANSWER)
    now = _slides(svc, who)[FIRST]
    assert [q[:2] for q in _quotes(now)] == [(ANSWER, "owner")] and _quotes(now)[0][2] == shown
    assert _reasons(svc, FIRST) == {asked[0]: "answered"} and _state(svc)["kept"]
    assert _reads(svc, who) == before and svc.store._raw(1, BLOB) == raw         # and nothing else is another
    assert now["key"] == was["key"]                        # so what people marked and said there stays


@pytest.mark.parametrize("retold", [False, True])
def test_another_batch_goes_on_saying_that_it_was_read_from_the_code(again, retold):  # noqa: F811
    """104 is of two batches, and is asked about in one. The other says so as long as its text was written without the answer."""
    svc = again(Stops(0))
    was = _slides(svc, "bob")[ENGINE]["issue"]
    assert was["inferred"]
    _put(svc, 104, "Users asked.")
    now = _slides(svc, "bob")
    assert [q[0] for q in _quotes(now[LOGGER])] == ["Users asked."] and not now[LOGGER]["issue"]["inferred"]
    assert now[ENGINE]["issue"] == was
    if retold:                                             # another text, which may rest on the answer
        def model(system, user):
            out = Stops(None)(system, user)
            if read_step(user) == ENGINE:
                out["issue"]["title"] = "It went two steps at a time"
            return out
        svc.big.answer = model
        assert svc.owner.post(R + "/guided").status_code == 202
        now = _slides(svc, "bob")[ENGINE]["issue"]
        assert now["title"] == "It went two steps at a time" and not now["inferred"] and _quotes({"issue": now}) == []
        _away(svc)
        _back(svc, 104, kind="trigger")                    # and still may, until it is written again
        assert not _slides(svc, "bob")[ENGINE]["issue"]["inferred"]


def test_a_batch_whose_answer_is_taken_back_says_again_that_it_was_read_from_the_code(again):  # noqa: F811
    """Also in a read from before it was kept what an issue rests on."""
    svc = again()
    assert _slides(svc)[ENGINE]["issue"]["inferred"]
    _put(svc, 104, "Users asked.")
    read = svc.store.get_blob(1, BLOB)
    assert all("knew" in ch for ch in read["chapters"])
    for ch in read["chapters"]:
        del ch["knew"]
    svc.store.put_blob(1, BLOB, read)
    was = _slides(svc)[ENGINE]["issue"]
    _back(svc, 104, kind="trigger")
    now = _slides(svc)[ENGINE]["issue"]
    assert (now["title"], now["what"], now["hit"]) == (was["title"], was["what"], was["hit"]) and now["inferred"]


@pytest.mark.parametrize("away", [True, False])
def test_an_answer_is_changed_and_taken_back_after_its_point_is_gone(again, away):  # noqa: F811
    svc = again()
    [ask] = _reasons(svc, FIRST)
    shown = _shown(svc, FIRST)[ask]
    before = {who: _quotes(_slides(svc, who)[FIRST]) for who in ("owner", "bob")}
    _put(svc, CL, ANSWER)
    assert _reasons(svc, FIRST) == {ask: "answered"}       # it isn't asked any more, and can be changed where it was
    assert ask not in str(svc.store.get_blob(1, BLOB)["chapters"][0]["points"])
    if away:
        _away(svc)
    _put(svc, CL, "Two boards stopped.", about="trigger")
    for who in ("owner", "bob"):
        assert _quotes(_slides(svc, who)[FIRST]) == [("Two boards stopped.", "owner", shown)]
    _back(svc, CL, kind="trigger")
    assert {who: _quotes(_slides(svc, who)[FIRST]) for who in before} == before == {"owner": [], "bob": []}
    assert _reasons(svc, FIRST) == {ask: "open"} and svc.store.reasons_given(1) == []
    _back(svc, CL, 404, kind="trigger")
    key = next(p["key"] for p in _slides(svc)[FIRST]["points"] if (p["kind"] == "reason" or p["cl"]))
    assert _put(svc, CL, "Three boards.", point=key)["kind"] == "trigger"            # and it can be answered again
    assert _quotes(_slides(svc, "bob")[FIRST]) == [("Three boards.", "owner", shown)]


@pytest.mark.parametrize("away", [True, False])
def test_so_is_one_about_the_words_of_a_message(open_, away):  # noqa: F811
    svc = _served(open_(_demo({LOGGER: {"disputes": [DISPUTE]}})))
    key, was = _asks(svc, LOGGER)[MESSAGE, True], len(_asks(svc, LOGGER))
    _put(svc, 103, "It counted from 1.", point=key)
    if away:
        _away(svc)
    asked = f"Is “{DISPUTE['quote']}” still right?"
    assert _quotes(_slides(svc, "bob")[LOGGER]) == [("It counted from 1.", "owner", asked)]
    assert DISPUTE["text"] not in svc.bob.get(R + "/slides").text         # nothing of what the AI says of it
    assert (MESSAGE, True) not in _asks(svc, LOGGER)
    _put(svc, 103, "Nearly.", message=DISPUTE["quote"])
    assert _quotes(_slides(svc, "bob")[LOGGER]) == [("Nearly.", "owner", asked)]
    _back(svc, 103, 404, point="point-" + "0" * 20)
    _back(svc, 103, **({"point": key} if away else {"kind": "", "about": DISPUTE["quote"]}))
    assert _quotes(_slides(svc, "bob")[LOGGER]) == [] and len(_asks(svc, LOGGER)) == was
    assert _asks(svc, LOGGER)[MESSAGE, True] == key
    _put(svc, 103, "Nearly.", message=DISPUTE["quote"])    # as Undo has it
    assert _quotes(_slides(svc, "bob")[LOGGER]) == [("Nearly.", "owner", asked)]
    _back(svc, 103, kind="", about=DISPUTE["quote"])
    r = svc.owner.put(f"{R}/points/{key}", json={"state": "fine"})                   # it can be settled like any other
    assert r.status_code == 200
    assert svc.owner.put(f"{R}/reasons/103", json={"text": "x", "message": "never asked"}).status_code == 422


def test_one_about_words_that_a_description_no_longer_says_stands_nowhere(open_):  # noqa: F811
    """What is told of its point agrees with that, and the answer is kept for when the description says them again."""
    svc = _served(open_(_demo({LOGGER: {"disputes": [DISPUTE]}})))
    _put(svc, 103, "Nearly.", point=_asks(svc, LOGGER)[MESSAGE, True])
    [p] = [p for p in _slides(svc)[LOGGER]["points"] if p["title"] == MESSAGE]
    assert (p["state"], p["said"], [q[0] for q in _quotes(_slides(svc)[LOGGER])]) == ("answered", "Nearly.", ["Nearly."])
    _away(svc)
    _described(svc, cl103="logger: say more")
    start(svc.runner, 1, "owner")
    now = _slides(svc)[LOGGER]
    assert [(p["state"], p["said"]) for p in now["points"] if p["title"] == MESSAGE] == [("open", "")]
    assert _quotes(now) == [] and svc.store.reasons_given(1)[0]["text"] == "Nearly."


def test_each_answer_has_its_own_question(open_):  # noqa: F811
    svc = _served(open_(_asking(cl103=["noticed"])))
    points = {p["ask"]: p["key"] for p in _slides(svc)[LOGGER]["points"] if (p["kind"] == "reason" or p["cl"]) and p["cl"] == 103}
    assert len(points) == 2
    for ask, key in points.items():
        _put(svc, 103, f"To {ask}", point=key)
    shown = _shown(svc, LOGGER)
    assert {q[0]: q[2] for q in _quotes(_slides(svc, "bob")[LOGGER])} == {f"To {ask}": shown[ask] for ask in points}
    _back(svc, 103, kind="noticed")
    [left] = _quotes(_slides(svc, "bob")[LOGGER])
    assert left[0].removeprefix("To ") in points and shown[left[0].removeprefix("To ")] == left[2]


@pytest.mark.parametrize("ask, shown", [
    ("Who saw it first?", "Who saw it first?"), ("Who found that the counter may overflow?", "Who noticed it?"),
    ("Did nobody check the old value?", "Who noticed it?")])
def test_a_question_that_hints_at_something_is_told_in_fixed_words(open_, ask, shown):  # noqa: F811
    """Reviewers read it above the answer. What its creator is asked stays, with what stands there instead."""
    write = _asking(cl103=["noticed"])

    def answer(system, user):
        out = write(system, user)
        for q in [q for e in out.get("changelists", []) for q in e["questions"] if q["about"] == "noticed"] if isinstance(
                out, dict) and read_step(user) == "reasons" else ():
            q["text"] = ask
        return out
    svc = _served(open_(answer))
    [p] = [p for p in _slides(svc)[LOGGER]["points"] if p["cl"] == 103 and p["ask"] == ask]
    assert p["shown"] == shown
    _put(svc, 103, "A tester.", point=p["key"])
    for who in ("bob", "owner"):
        assert _quotes(_slides(svc, who)[LOGGER]) == [("A tester.", "owner", shown)]
    assert "overflow" not in str(_slides(svc, "bob")[LOGGER]["issue"])


def test_only_its_creator_takes_an_answer_back(again):  # noqa: F811
    svc = again()
    _put(svc, CL, ANSWER)
    _back(svc, CL, 403, "bob", kind="trigger")
    assert len(svc.store.reasons_given(1)) == 1


def test_a_database_whose_answers_have_no_question_gets_them(tmp_path):
    path = tmp_path / "old.db"
    store = Store(path)
    store.give_reason(1, "owner", "Because.", 7, "noticed")
    store._db.close()
    db = sqlite3.connect(path)
    db.execute("ALTER TABLE reasons_given DROP COLUMN question")
    db.commit()
    db.close()
    store = Store(path)
    [g] = store.reasons_given(1)
    assert (g["text"], g["question"]) == ("Because.", "")
    was = store.stamps(1).get("answers")
    store.give_reason(1, "owner", "Because!", 7, "noticed")
    assert store.stamps(1)["answers"] != was
    store._db.close()


def _still(svc):
    """Where its creator is told that an issue rests on a reason that they took back: in the notes, and at the text."""
    rows = svc.owner.get(R + "/scenes").json()["texts"]
    return [n for n in _view(svc)["notes"] if "took back" in n], [(t["batch"], t["topic"]) for t in rows if t["taken_back"]]


@pytest.mark.parametrize("why", ["away", "spent"])
def test_a_reason_taken_back_that_the_issue_still_rests_on_is_told_to_its_creator(again, why):  # noqa: F811
    svc = again()
    before = _reads(svc, "bob")
    _put(svc, CL, ANSWER)
    told = _reads(svc, "bob")
    assert told != before and _still(svc) == ([], [])      # the issue is another with the reason, which is still given
    svc.store.replace_blobs(1, [], ["guided_answer:"], {})
    if why == "away":
        svc.big.answer = lambda system, user: LlmUnreachable("no route")
    else:
        svc.cfg.llm.budget.read_per_review = 1
    _back(svc, CL, kind="trigger")
    assert _reads(svc, "bob") == told                      # which stays, since no other can be written
    assert _still(svc) == (["Batch 1: its issue was written with a reason that you took back. Reviewers still read that text. Try "
                            "again, or run the review again, to have it written without it."], [("B1", "issue")])
    assert "took back" not in svc.bob.get(R + "/slides").text
    _put(svc, CL, ANSWER, about="trigger")                 # as Undo has it
    assert _still(svc) == ([], [])
    _back(svc, CL, kind="trigger")
    assert _still(svc)[1] == [("B1", "issue")]
    svc.big.answer, svc.cfg.llm.budget.read_per_review = Stops(None), 60
    assert svc.owner.post(R + "/guided").status_code == 202
    assert _reads(svc, "bob")[FIRST, "issue"] == before[FIRST, "issue"] and _still(svc) == ([], [])


def _quoting(system, user):
    """The demo's model, whose issue on the logger says what its creators answered."""
    out = demo(system, user)
    if read_step(user) == LOGGER and (said := [w for w in SAID if w in user]):
        out["issue"]["what"] = " ".join(said)
    return out


SAID = ("The contract asked for it.", "Field units logged too much.", "The build was red.", "Support saw it first.")
NOTE = [("B2", "issue")]


def _cls(svc):
    return next([c["cl"] for c in b["cls"]] for b in svc.store.get_blob(1, BLOB)["batches"] if b["id"] == "B2")


def _two_reasons(again):  # noqa: F811
    """The logger's issue, written with an answer on each of two of its changelists; and nobody writes any more."""
    svc = again(_quoting)
    one, two = _cls(svc)[:2]
    _put(svc, one, SAID[0])
    _put(svc, two, SAID[1])
    assert _slides(svc, "bob")[LOGGER]["issue"]["what"] == " ".join(SAID[:2]) and _still(svc)[1] == []
    _away(svc)
    return svc, one, two


def test_a_reason_taken_back_is_told_though_another_answer_stands_in_the_batch(again):  # noqa: F811
    svc, one, two = _two_reasons(again)
    _back(svc, one, kind="trigger")
    assert SAID[0] in _slides(svc, "bob")[LOGGER]["issue"]["what"]
    assert _still(svc)[1] == NOTE and len(_still(svc)[0]) == 1 and "took back" not in svc.bob.get(R + "/slides").text
    _put(svc, one, SAID[0], about="trigger")               # as Undo has it
    assert _still(svc) == ([], [])
    _back(svc, one, kind="trigger")
    _put(svc, one, SAID[2], about="trigger")               # another reason, which the text doesn't have
    assert _still(svc)[1] == NOTE
    _back(svc, one, kind="trigger")
    assert start(svc.runner, 1, "owner") and _still(svc)[1] == NOTE        # nothing could be written, once more
    svc.big.answer = _quoting
    assert svc.owner.post(R + "/guided").status_code == 202
    assert _slides(svc, "bob")[LOGGER]["issue"]["what"] == SAID[1] and _still(svc) == ([], [])


def test_of_an_issue_edited_by_hand_the_note_says_what_can_be_done(again):  # noqa: F811
    """No run replaces it, so "run the review again" is no way."""
    svc, one, _ = _two_reasons(again)
    row = next(t for t in svc.owner.get(R + "/scenes").json()["texts"] if (t["batch"], t["topic"]) == NOTE[0])
    edit = {"title": "By hand", "text": "Nobody could tell.", "tag": row["tag"]}
    assert svc.owner.put(f"{R}/texts/B2/issue/words", json=edit).status_code == 200
    _back(svc, one, kind="trigger")
    assert _still(svc) == (["Batch 2: its issue was written with a reason that you took back. Reviewers still read that text, "
                            "which you edited. Edit it once more, or show the new text if one waits."], NOTE)


def test_an_answer_that_the_text_was_not_written_with_can_be_taken_back_without_a_word(again):  # noqa: F811
    svc, one, _ = _two_reasons(again)
    _put(svc, one, SAID[3], about="noticed")
    _back(svc, one, kind="noticed")
    assert _still(svc) == ([], [])


def test_who_noticed_is_told_too_when_it_is_taken_back(again):  # noqa: F811
    svc = again(_quoting)
    one = _cls(svc)[0]
    _put(svc, one, SAID[3], about="noticed")
    assert _slides(svc, "bob")[LOGGER]["issue"]["what"] == SAID[3]
    _away(svc)
    _back(svc, one, kind="noticed")
    assert _still(svc)[1] == NOTE


def test_a_read_from_before_its_reasons_were_kept_tells_it_too(again):  # noqa: F811
    svc, one, _ = _two_reasons(again)
    read = svc.store.get_blob(1, BLOB)
    for ch in read["chapters"]:
        ch.pop("rests"), ch.pop("rests_again")
    svc.store.put_blob(1, BLOB, read)
    assert _still(svc) == ([], [])
    _back(svc, one, kind="trigger")
    assert _still(svc)[1] == NOTE


def test_an_answer_whose_point_is_gone_with_nothing_to_add_kept_there_can_be_changed(again):  # noqa: F811
    """What was decided at the point stays when a batch couldn't be explained, and the read asks nothing there any more."""
    svc = again(Stops(0))
    key = next(p["key"] for p in _slides(svc)[FIRST]["points"] if p["kind"] == "reason")
    assert svc.owner.put(f"{R}/points/{key}", json={"state": "fine"}).status_code == 200
    svc.store.give_reason(1, "owner", "Because.", CL, "trigger", "", [key], [], "")
    read = svc.store.get_blob(1, BLOB)
    for ch in read["chapters"]:
        for slot in ("points", "answered"):
            ch[slot] = [p for p in ch[slot] if p["key"] != key]
    svc.store.put_blob(1, BLOB, read)
    tries, give = [], svc.store.give_reason

    def counted(*a, **k):
        tries.append(1)
        assert len(tries) < 5, "it is tried for ever"
        return give(*a, **k)
    svc.store.give_reason = counted
    was = sign_of("answered", "owner", "Because.")
    assert points.answer(svc.store, 1, CL, None, "owner", "Another.", False, was=was)["text"] == "Another."
    assert len(tries) == 1


def test_a_reason_that_was_corrected_is_told_too_when_it_is_taken_back(again):  # noqa: F811
    """The correction changes no word of the issue, which rests on the answer as before."""
    said = "The contract asked for it."

    def same(system, user):
        out = demo(system, user)
        if read_step(user) == LOGGER and "contract asked" in user:
            out["issue"]["what"] = said
        return out
    svc = again(same)
    one = _cls(svc)[0]
    _put(svc, one, "The contract asked fro it.")
    _put(svc, one, said, about="trigger")
    assert _slides(svc, "bob")[LOGGER]["issue"]["what"] == said and _still(svc)[1] == []
    _away(svc)
    _back(svc, one, kind="trigger")
    assert _slides(svc, "bob")[LOGGER]["issue"]["what"] == said and _still(svc)[1] == NOTE
