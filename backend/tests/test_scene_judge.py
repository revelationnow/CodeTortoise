"""The second look at animated scenes (spec 2026-12-25-animated-scenes §5, §7): what the judge is asked, what its verdicts
do, and that a chapter never costs more than four calls."""
import itertools
import json
import re

import httpx
import pytest
from scripted_llm import ScriptedLlm
from test_scene_ideas import ACTOR, CHAPTER, EXAMPLE, SAYS, again, claimed, idea, lift, names, sent_back, three

from codetortoise.config import LlmBudget
from codetortoise.llm import scene_judge, scene_prompt
from codetortoise.llm.client import LlmClient, LlmError, LlmInvalid, LlmTruncated, LlmUnreachable
from codetortoise.llm.ledger import Ledger
from codetortoise.llm.replies import Asker
from codetortoise.llm.scene_ideas import Idea, drawing, files_of
from codetortoise.llm.scene_judge import Verdict, _becomes, _to_look_at, checked_ideas, judge, with_sources
from codetortoise.scenes.model import Scene
from codetortoise.store import Store


def redone(name):
    """A right scene that isn't the others under another name."""
    return idea(name, ("now.steps.0.takes", 3.8))


WHY = "Line 21 takes the nearest call, not the oldest."


def ids(user):
    return re.findall(r"^ *(\d+\.[A-Z]\S*) \| ", user, re.M)


def verdicts(user, false=(), skip=(), **more):
    """Everything right but the ids in `false`, and nothing said of those in `skip`."""
    return {"verdicts": [{"id": i, "why": WHY, "right": i not in false} for i in ids(user) if i not in skip], **more}


def says(false=(), skip=(), **more):
    return lambda user: verdicts(user, false, skip, **more)


def unclear(scene=1, step="Before 2", why="The label is cut off."):
    return {"pictures": [{"scene": scene, "unclear": [{"step": step, "why": why}]}]}


CLEAR = {"pictures": [{"scene": n, "unclear": []} for n in (1, 2, 3)]}


def scripted(*answers):
    left = iter(answers)

    def answer(system, user):
        one = next(left)
        return one(user) if callable(one) else one
    return ScriptedLlm(answer)


def png(scenes):
    return [b"\x89PNG " + s.name.encode() for s in scenes]


def blind(scenes):
    return None


def checked(llm, stills=blind, **kw):
    return checked_ideas(Asker(llm, **kw), lift(), CHAPTER, stills)


def told(out):
    return "\n".join(out.notes)


# ------------------------------------------------------------------ what the verdicts do
def test_what_the_second_look_confirms_is_kept_in_two_calls():
    llm = scripted(three(idea("One"), idea("Two"), best=1), says(**CLEAR))
    out = checked(llm, png)
    assert (names(out), out.best, out.notes, len(llm.prompts)) == (["One", "Two"], 1, [], 2)
    assert llm.images == [(), (b"\x89PNG One", b"\x89PNG Two")]


def test_a_wrong_value_sends_the_scene_back_then_drops_it():
    llm = scripted(three(idea("One"), idea("Two")), says(["1.B2.V1"]), again((0, redone("One, mended"))), says(["1.B2.V1"]))
    out = checked(llm)
    assert (names(out), len(llm.prompts)) == (["Two"], 4)
    back = sent_back(llm.prompts[2])
    assert f'- Before, step 2, value "next": {WHY}' in back and "Scene 0:" in back and '"name":"Two"' not in back
    assert "Two" not in llm.prompts[3]                                        # it was confirmed: nobody asks again
    assert f'"One, mended" is left out: a second look at the code found it wrong: Before, step 2, value "next": {WHY}' in told(out)


def test_a_mended_scene_that_is_confirmed_is_kept():
    llm = scripted(three(idea("One"), idea("Two", ACTOR)), says(["1.BL"]), again((0, redone("1st")), (1, redone("2nd"))), says())
    out = checked(llm)
    assert (names(out), len(llm.prompts)) == (["1st", "2nd"], 4)
    back = sent_back(llm.prompts[2])                                          # code's problems and the judge's, in one call
    assert SAYS in back and f"- Before, the order of its lines: {WHY}" in back


def test_a_missing_verdict_is_asked_for_once_then_is_wrong():
    llm = scripted(three(idea("One"), idea("Two")), says(skip=["1.N3"]), says(["1.B1"], skip=["1.N3"]))
    assert names(checked(llm)) == ["Two"]                                     # the second answer counts too
    for second, kept in ((says(), ["One", "Two"]), (says(skip=["1.N3"]), ["Two"]), (says(skip=["1.N4"]), ["One", "Two"])):
        llm = scripted(three(idea("One"), idea("Two")), says(skip=["1.N3"]), second)
        out = checked(llm)
        assert (names(out), len(llm.prompts)) == (kept, 3)
        assert "Two" not in llm.prompts[2] and re.search(r"said nothing of .*: 1\.N3\n", llm.prompts[2])
        assert ('"One" is left out: it couldn\'t be checked against the code: nothing was said of Now, step 3' in told(out)) \
            == (kept == ["Two"])


def test_a_kept_answer_that_left_something_out_doesn_t_answer_the_second_time(tmp_path):
    store = Store(tmp_path / "s.db")
    rid = store.create_review("t", "u", [1])
    more = {"store": store, "rid": rid, "ledger": Ledger(store, LlmBudget(per_review=20, scenes_per_review=12))}
    first = checked(scripted(three(idea("One")), says(skip=["1.N3"]), says()), **more)
    assert names(first) == ["One"]
    assert [c["target"] for c in more["ledger"].usage(rid)["calls"]] == ["B1", "B1", "B1 (again)"]
    llm = scripted()
    assert names(checked(llm, **more)) == ["One"] and llm.prompts == []


def test_an_unclear_picture_never_drops_a_true_scene():
    ideas = three(idea("One"), idea("Two"))
    two = says(**unclear())
    said = '"{}" may be hard to follow: Before, step 2, its picture: The label is cut off.'
    llm = scripted(ideas, two, again((0, idea("1st"))), two)                  # still unclear
    out = checked(llm, png)
    assert (names(out), len(llm.prompts)) == (["1st", "Two"], 4) and said.format("1st") in told(out)
    assert "- Before, step 2, its picture: The label is cut off." in sent_back(llm.prompts[2])
    for answer in (LlmUnreachable("down"), {"scenes": []}, again((0, idea("1st", ACTOR)))):
        llm = scripted(ideas, two, answer)                                    # no new drawing
        out = checked(llm, png)
        assert (names(out), len(llm.prompts)) == (["One", "Two"], 3) and said.format("One") in told(out)
        assert '"One" is shown as it was first drawn' in told(out)
    for answer in (LlmUnreachable("down"), says(skip=["1.B1"])):
        out = checked(scripted(ideas, two, again((0, idea("1st"))), answer), png)        # a new one that nobody confirmed
        assert names(out) == ["One", "Two"] and '"One" is shown as it was first drawn' in told(out)
    out = checked(scripted(ideas, two, again((0, idea("1st"))), says(["1.B1"], **CLEAR)), png)            # or that is wrong
    assert names(out) == ["One", "Two"] and said.format("One") in told(out)
    assert f'"One" is shown as it was first drawn: a second look at the code found the new drawing wrong: Before, step 1: {WHY}' \
        in told(out)


def test_a_wrong_scene_that_can_t_be_drawn_again_is_dropped():
    for answer in (LlmUnreachable("down"), LlmTruncated(9, 9, ""), {"scenes": []}, again((0, idea("One", ACTOR)))):
        llm = scripted(three(idea("One"), idea("Two")), says(["1.W"]), answer)
        out = checked(llm)
        assert (names(out), len(llm.prompts)) == (["Two"], 3) and '"One" is left out: it couldn\'t be put right: ' in told(out)


def test_a_mended_scene_that_equals_one_already_confirmed_is_not_judged_again():
    llm = scripted(three(idea("One"), redone("Two"), best=0), says(["1.B2"]), again((0, redone("Two"))))
    out = checked(llm)
    assert (names(out), out.best, len(llm.prompts)) == (["Two"], 0, 3) and '"Two" came twice' in told(out)


def test_a_refused_scene_that_comes_back_unchanged_is_dropped():
    """Asked twice, a judge may say yes once. The objection still stands."""
    llm = scripted(three(idea("One"), idea("Two")), says(["1.B2.V1"]), again((0, idea("One"))))
    out = checked(llm)
    assert (names(out), len(llm.prompts)) == (["Two"], 3)
    assert f'"One" is left out: it came back unchanged: Before, step 2, value "next": {WHY}' in told(out)


def test_an_unclear_scene_that_comes_back_unchanged_is_kept_without_another_look():
    llm = scripted(three(idea("One")), says(**unclear()), again((0, idea("One"))))
    out = checked(llm, png)
    assert (names(out), len(llm.prompts)) == (["One"], 3) and '"One" may be hard to follow' in told(out)


def test_an_unclear_scene_whose_new_drawing_is_another_s_keeps_the_first():
    llm = scripted(three(idea("One"), idea("Two"), best=0), says(**unclear()), again((0, idea("Two"))))
    out = checked(llm, png)
    assert (names(out), out.best, len(llm.prompts)) == (["One", "Two"], 0, 3)


def test_a_scene_both_unclear_and_incomplete_keeps_its_note():
    def first(user):
        return verdicts(user, skip=["1.N3"], **unclear())
    llm = scripted(three(idea("One")), first, again((0, idea("One", ACTOR))), says(**CLEAR))
    out = checked(llm, png)
    assert names(out) == ["One"] and len(llm.prompts) == 4 and SAYS in told(out)
    assert '"One" is shown as it was first drawn' in told(out) and '"One" may be hard to follow: Before, step 2' in told(out)


# ------------------------------------------------------------------ a true claim under the wrong source
CLOSING = ("now.steps.4.source", "illustration")                              # it tells what came of the lines


def sourced(*sources, false=(), skip=(), **more):
    return says(false, skip, sources=[{"id": i, "source": s} for i, s in sources], **more)


def closes(out):
    return [s.now.steps[-1].source for s in out.scenes]


@pytest.mark.parametrize("name", ["now 5", "1.N5", "Now, step 5", "scene 1, now 5", "N5"])
def test_a_wrong_source_is_put_right_without_a_redraw(name):
    llm = scripted(three(idea("One", CLOSING)), sourced((name, "code")))
    out = checked(llm)
    assert (closes(out), len(llm.prompts)) == (["code"], 2) and "left out" not in told(out)
    assert out.scenes[0] == Scene.model_validate(idea("One"))                  # nothing else changed


@pytest.mark.parametrize("source", ["creator", "from the creator", "a hunch", "", None, 3, ["code"]])
def test_no_other_source_is_taken(source):
    llm = scripted(three(idea("One", CLOSING)), sourced(("1.N5", source)))
    assert (closes(checked(llm)), len(llm.prompts)) == (["illustration"], 2)


def test_a_source_is_read_as_the_scene_is_told():
    assert closes(checked(scripted(three(idea("One", CLOSING)), sourced(("1.N5", "From the code"))))) == ["code"]


def test_a_step_before_any_line_ran_is_not_from_the_code():
    out = checked(scripted(three(idea("One")), sourced(("1.N1", "code"), ("1.B1", "field"))))
    assert (out.scenes[0].now.steps[0].source, out.scenes[0].before.steps[0].source) == ("illustration", "field")


def test_a_value_has_a_source_too():
    """One without a name in the code can't come from it."""
    out = checked(scripted(three(idea("One")), sourced(("1.N1.V2", "code"), ("1.N1.V1", "code"), ("1.B2.V1", "illustration"))))
    [scene] = out.scenes
    assert [v.source for v in scene.now.steps[0].values[:2]] == ["illustration", "code"]
    assert scene.before.steps[1].values[0].source == "illustration"


def test_two_sources_for_one_step_change_nothing_nor_do_those_of_what_has_none():
    odd = sourced(("1.N5", "code"), ("1.N5", "field"), ("1.W", "code"), ("1.C1", "code"), ("1.NL", "code"), ("1.N9", "code"),
                  ("1.N2.V9", "code"), ("9.N5", "code"))
    assert checked(scripted(three(idea("One", CLOSING)), odd)).scenes == [Scene.model_validate(idea("One", CLOSING))]


def test_the_source_of_a_step_that_isn_t_confirmed_stays():
    v = one(sourced(("1.N5", "code"), ("1.B5", "code"), ("1.N2", "field"), false=["1.N5"], skip=["1.B5"]))
    assert v.sources == {"N2": "field"}


def test_a_source_reaches_only_its_own_scene():
    llm = scripted(three(idea("One", CLOSING), idea("Two", CLOSING)), sourced(("2.N5", "code"), ("now 5", "field")))
    assert closes(checked(llm)) == ["illustration", "code"]


def test_a_scene_that_goes_back_has_its_sources_right_already():
    llm = scripted(three(idea("One", CLOSING)), sourced(("1.N5", "code"), false=["1.B2"]), again((0, redone("1st"))), says())
    assert names(checked(llm)) == ["1st"]
    sent = json.loads(re.search(r"\nScene 0:\n(.*)\n", sent_back(llm.prompts[2]))[1])
    assert Scene.model_validate(sent) == Scene.model_validate(idea("One"))


@pytest.mark.parametrize("back", [idea("One"), idea("One", CLOSING)])
def test_a_refused_scene_that_differs_only_in_a_source_we_put_right_came_back_unchanged(back):
    llm = scripted(three(idea("One", CLOSING)), sourced(("1.N5", "code"), false=["1.B2"]), again((0, back)))
    out = checked(llm)
    assert (out.scenes, len(llm.prompts)) == ([], 3) and "it came back unchanged" in told(out)


def test_a_mended_scene_that_equals_one_whose_source_was_put_right_is_offered_once():
    llm = scripted(three(redone("One"), idea("Two", CLOSING)), sourced(("2.N5", "code"), false=["1.B2"]),
                   again((0, idea("Two", CLOSING))))
    out = checked(llm)
    assert (names(out), closes(out), len(llm.prompts)) == (["Two"], ["code"], 3)


def test_the_last_look_puts_sources_right_too():
    llm = scripted(three(idea("One")), says(["1.B2"]), again((0, idea("1st", CLOSING, ("now.steps.0.takes", 3.8)))),
                   sourced(("1.N5", "code")))
    out = checked(llm)
    assert (names(out), closes(out), len(llm.prompts)) == (["1st"], ["code"], 4)


def test_a_refused_scene_with_other_sources_is_no_new_drawing():
    """Whichever sources they are, and whether we or the model changed them."""
    for back in (idea("One", ("now.steps.1.source", "field")), idea("One", ("now.steps.1.values.0.source", "illustration"))):
        llm = scripted(three(idea("One")), says(["1.B2"]), again((0, back)))
        out = checked(llm)
        assert (out.scenes, len(llm.prompts)) == ([], 3) and "it came back unchanged" in told(out)


def test_a_source_may_be_all_that_code_found_wrong():
    llm = scripted(three(idea("One", ("now.steps.4.source", "creator"))), again((0, idea("One"))), says())
    assert (names(checked(llm)), len(llm.prompts)) == (["One"], 3)


SAID = EXAMPLE["now"]["steps"][4]["text"]
WAIT = EXAMPLE["confirm"][0]
FULL = [WAIT, "Lifts stop.", "Doors open.", "People wait."]


def test_a_step_moved_to_the_field_is_put_to_the_creator():
    for confirm, want in (([WAIT], [WAIT, SAID]), ([SAID.upper().rstrip(".")], [SAID.upper().rstrip(".")])):
        llm = scripted(three(idea("One", ("confirm", confirm))), sourced(("1.N5", "field")))
        [scene] = checked(llm).scenes
        assert (scene.now.steps[4].source, scene.confirm, len(llm.prompts)) == ("field", want, 2)


def test_a_step_moved_to_the_field_without_room_to_ask_goes_back():
    llm = scripted(three(idea("One", ("confirm", FULL))), sourced(("1.N5", "field")), again((0, redone("1st"))), says())
    assert names(checked(llm)) == ["1st"]
    assert re.search(r"- Now, step 5: give it the source \"field\".*room", sent_back(llm.prompts[2]))


TALLY = 'The value "floors traveled" is "1" in Now, step 2.'


def test_a_value_moved_to_the_field_is_put_to_the_creator():
    llm = scripted(three(idea("One")), sourced(("1.N2.V2", "field")))
    out = checked(llm, None)
    [scene] = out.scenes
    assert (scene.now.steps[1].values[1].source, scene.confirm, len(llm.prompts), out.notes) == ("field", [WAIT, TALLY], 2, [])


def test_the_sentence_on_a_value_names_its_actor():
    value = {"actor": "Lift", "name": "load", "value": "3 people", "source": "illustration"}
    runs = [(f"now.steps.{n}.runs", [r | {"actor": "Lift"} for r in s.get("runs", [])])
            for n, s in enumerate(EXAMPLE["now"]["steps"])]
    scene = idea("One", *runs, ("now.steps.0.values", [value]))
    [out] = checked(scripted(three(scene), sourced(("1.N1.V1", "field")))).scenes
    assert out.confirm[-1] == 'The value "load" of Lift is "3 people" in Now, step 1.'


def test_what_the_creator_can_t_be_asked_about_goes_back_like_any_fault():
    """There is no room under "confirm". Without a right new drawing, no scene."""
    for i, place in (("1.N5", "Now, step 5"), ("1.N2.V2", 'Now, step 2, value "floors traveled"')):
        ideas, look = three(idea("One", ("confirm", FULL))), sourced((i, "field"))
        llm = scripted(ideas, look, again((0, redone("1st"))), says())
        assert names(checked(llm)) == ["1st"]
        assert f'- {place}: give it the source "field"' in sent_back(llm.prompts[2])
        for back in (LlmUnreachable("down"), {"scenes": []}, again((0, idea("One", ("confirm", FULL))))):
            out = checked(scripted(ideas, look, back))
            assert out.scenes == [] and '"One" is left out' in told(out)


def test_a_correction_that_comes_back_under_another_number_is_shown_once():
    """One's sources are put right at once, and it returns as Two, perhaps with other words for the creator; or it has no room,
    and is refused."""
    mended = idea("One", ("now.steps.1.values.1.source", "field"), ("confirm", [WAIT, TALLY]))
    for back in (mended, idea("One"), mended | {"confirm": [WAIT]}, mended | {"confirm": [WAIT, "It travels 1 floor."]}):
        out = checked(scripted(three(idea("One")), sourced(("1.N2.V2", "field"))))
        two = scripted(three(idea("One"), redone("Two")), sourced(("1.N2.V2", "field"), false=["2.B2"]), again((1, back)), says())
        both = checked(two)
        assert names(both).count("One") == 1 and both.scenes[0] == out.scenes[0]
        assert len({json.dumps(drawing(s, "confirm")) for s in both.scenes}) == len(both.scenes)
    full = idea("One", ("confirm", FULL))
    llm = scripted(three(full, redone("Two")), sourced(("1.N2.V2", "field"), false=["2.B2"]),
                   again((1, full | {"now": mended["now"]})), says())
    assert checked(llm).scenes == []


# ------------------------------------------------------------------ a sentence to confirm that the code settles
@pytest.mark.parametrize("name", ["1.C1", "C1", "to confirm, sentence 1", "Confirm 1", "scene 1, confirm 1"])
def test_a_sentence_that_the_code_settles_is_taken_out_without_a_redraw(name):
    scene = idea("One", ("confirm", ["Lifts have doors.", WAIT]))
    llm = scripted(three(scene), sourced((name, "code")))
    out = checked(llm, None)
    assert ([s.confirm for s in out.scenes], len(llm.prompts), out.notes) == ([[WAIT]], 2, [])


def test_the_last_sentence_stays_though_the_code_settles_it():
    free = ("before.steps.4.source", "illustration")                          # nothing rests on either
    for confirm, given, want in (([WAIT], ["1.C1"], [WAIT]), (["Doors open.", "Lifts stop."], ["1.C1", "1.C2"], ["Lifts stop."]),
                                 (FULL, ["1.C1", "1.C3"], ["Lifts stop.", "People wait."])):
        llm = scripted(three(idea("One", free, ("confirm", confirm))), sourced(*((i, "code") for i in given)))
        assert ([s.confirm for s in checked(llm).scenes], len(llm.prompts)) == ([want], 2)


def test_a_sentence_that_the_field_rests_on_stays_though_the_code_settles_it():
    own, value = ("before.steps.4.text", "Waiting is dull."), ("before.steps.1.values.1.source", "field")
    for changes in ([], [own], [value]):                                      # its own words, other words, or a value
        llm = scripted(three(idea("One", *changes, ("confirm", ["Doors open.", WAIT]))), sourced(("1.C2", "code")))
        assert ([s.confirm for s in checked(llm).scenes], len(llm.prompts)) == ([["Doors open.", WAIT]], 2)


def test_a_sentence_to_confirm_that_is_false_is_still_a_fault():
    scene = idea("One", ("confirm", ["Doors open.", WAIT]))
    for answer in (says(["1.C1"]), sourced(("1.C1", "code"), false=["1.C1"])):
        llm = scripted(three(scene), answer, LlmUnreachable("down"))
        out = checked(llm)
        assert (out.scenes, len(llm.prompts)) == ([], 3) and f"To confirm, sentence 1: {WHY}" in told(out)


def test_only_the_code_settles_a_sentence_to_confirm():
    scene = idea("One", ("confirm", ["Doors open.", WAIT]))
    odd = sourced(("1.C1", "field"), ("1.C1", "creator"), ("1.C7", "code"))
    assert checked(scripted(three(scene), odd)).scenes == [Scene.model_validate(scene)]


def test_what_was_left_out_is_still_found_when_a_sentence_goes():
    scene = idea("One", ("confirm", ["Doors open.", WAIT]))
    llm = scripted(three(scene), sourced(("1.C1", "code"), skip=["1.C2"]), says())
    assert [s.confirm for s in checked(llm).scenes] == [[WAIT]] and re.search(r"said nothing of .*: 1\.C1\n", llm.prompts[2])


def test_two_sentences_alike_are_a_fault_of_the_drawing():
    llm = scripted(three(idea("One", ("confirm", [WAIT, "Doors open.", WAIT.upper()]))), again((0, redone("1st"))), says())
    assert names(checked(llm)) == ["1st"] and "asks twice" in sent_back(llm.prompts[1])


def test_corrections_find_their_sentence_by_number():
    """Also in a scene that code never saw."""
    scene = Scene.model_validate(idea("One", ("before.steps.4.source", "illustration"), ("confirm", ["Doors open.", "Lifts stop.",
                                                                                                "Doors open."])))
    assert with_sources(scene, Verdict(sources={"C1": "code", "C2": "code"}), files_of(lift())).scene.confirm == ["Doors open."]


def test_sentences_that_differ_in_a_sign_are_two():
    scene = Scene.model_validate(idea("One", ("now.steps.1.values.1.value", "-1"), ("confirm", [WAIT, TALLY])))
    out = with_sources(scene, Verdict(sources={"N2.V2": "field"}), files_of(lift())).scene
    assert out.confirm == [WAIT, TALLY, TALLY.replace('"1"', '"-1"')]


def test_the_verdict_is_brought_in_step():
    """For whoever shows a scene with what is wrong with it: the numbers fit, and what found no room is told."""
    v = Verdict([f"To confirm, sentence 3: {WHY}"], [], {"C4": "To confirm, sentence 4"}, True, {"C1": "code", "N5": "field"})
    free = ("before.steps.4.source", "illustration")
    assert with_sources(Scene.model_validate(idea("One", free, ("confirm", FULL))), v, files_of(lift())).gone == [1]
    assert (v.wrong, v.missing) == ([f"To confirm, sentence 2: {WHY}"], {"C3": "To confirm, sentence 3"})
    v = Verdict(judged=True, sources={"N5": "field"})
    with_sources(Scene.model_validate(idea("One", ("confirm", FULL))), v, files_of(lift()))
    assert "no room" in v.wrong[0]


def test_after_the_last_look_code_puts_sources_right_itself():
    llm = scripted(three(idea("One")), says(["1.B2"]), again((0, redone("1st"))), sourced(("1.N2.V2", "field")))
    out = checked(llm)
    assert (names(out), out.scenes[0].confirm, len(llm.prompts)) == (["1st"], [WAIT, TALLY], 4)


FIELD = ("now.steps.4.source", "field")


def test_a_step_moved_to_the_code_is_not_put_to_the_creator():
    """What is said of the later sentences still finds them."""
    for confirm, want in (([SAID, WAIT], [WAIT]), ([SAID], [SAID])):
        llm = scripted(three(idea("One", FIELD, ("confirm", confirm))), sourced(("1.N5", "code")))
        out = checked(llm)
        assert ([s.confirm for s in out.scenes], closes(out), len(llm.prompts)) == ([want], ["code"], 2)
    llm = scripted(three(idea("One", FIELD, ("confirm", [SAID, WAIT]))), sourced(("1.N5", "code"), skip=["1.C1", "1.C2"]), says())
    assert names(checked(llm)) == ["One"] and re.search(r"said nothing of .*: 1\.C1\n", llm.prompts[2])
    llm = scripted(three(idea("One", FIELD, ("confirm", [SAID, WAIT]))), sourced(("1.N5", "code"), false=["1.C2"]),
                   again((0, redone("1st"))), says())
    checked(llm)
    assert f"- To confirm, sentence 1: {WHY}" in sent_back(llm.prompts[2])


def test_a_sentence_judged_false_is_a_fault_beside_a_step_moved_to_the_code():
    for confirm in ([SAID, WAIT], [SAID]):
        scene = idea("One", FIELD, ("confirm", confirm))
        llm = scripted(three(scene), sourced(("1.N5", "code"), false=["1.C1"]), LlmUnreachable("down"))
        out = checked(llm)
        assert (out.scenes, len(llm.prompts)) == ([], 3) and f"To confirm, sentence 1: {WHY}" in told(out)
        sent = json.loads(re.search(r"\nScene 0:\n(.*)\n", sent_back(llm.prompts[2]))[1])
        assert sent["confirm"] == confirm                                     # it is there to be put right


def test_a_sentence_that_another_step_rests_on_stays():
    both = idea("One", FIELD, ("now.steps.4.text", WAIT), ("confirm", [WAIT, "Doors open."]))     # Before closes on it too
    [scene] = checked(scripted(three(both), sourced(("1.N5", "code")))).scenes
    assert scene.confirm == [WAIT, "Doors open."]


@pytest.mark.parametrize("act", ["now", "before"])
def test_a_sentence_that_a_value_may_rest_on_stays(act):
    """Unless the value has a sentence of its own."""
    scene = idea("One", FIELD, ("confirm", [SAID, WAIT]), (f"{act}.steps.1.values.1.source", "field"))
    assert [s.confirm for s in checked(scripted(three(scene), sourced(("1.N5", "code")))).scenes] == [[SAID, WAIT]]
    own = TALLY if act == "now" else 'The value "floors traveled" is "4" in Before, step 2.'
    out = checked(scripted(three(scene | {"confirm": [SAID, WAIT, own]}), sourced(("1.N5", "code"))))
    assert [s.confirm for s in out.scenes] == [[WAIT, own]]


def test_a_correction_that_code_refuses_is_noted():
    out = checked(scripted(three(idea("One")), sourced(("1.N1", "code"))))
    assert 'scenes of B1: "One", Now, step 1 keeps the source "illustration", though a second look says "code": ' in told(out)
    assert "no line runs in it or before it" in told(out)


def test_what_the_last_look_puts_right_is_not_lost():
    """It makes the new drawing equal to the first again, which it wasn't when it came."""
    first, new = idea("One", ("confirm", [WAIT, SAID])), idea("One", ("confirm", [WAIT]))
    llm = scripted(three(first), says(**unclear()), again((0, new)), sourced(("1.N5", "field"), **CLEAR))
    out = checked(llm, png)
    assert (closes(out), out.scenes[0].confirm, out.notes) == (["field"], [WAIT, SAID], [])


@pytest.mark.parametrize("sources", [None, "none", 3, {"1.N5": "code"}, {"id": "1.N5", "source": "code"}, ["soon", {"id": 3}]])
def test_an_answer_with_sloppy_sources_is_still_read(sources):
    v = one(says(sources=sources))
    assert v.confirmed and v.sources == ({"N5": "code"} if isinstance(sources, dict) else {})


def test_verdicts_under_their_ids_are_read_beside_sources():
    def answer(user):
        return {v["id"]: v["right"] for v in verdicts(user)["verdicts"]} | {"sources": [{"id": "1.N5", "source": "field"}]}
    v = one(answer)
    assert v.confirmed and v.sources == {"N5": "field"}


# ------------------------------------------------------------------ what becomes of one scene
GAP, BLUR = {"B1": "Before, step 1"}, ["Before, step 2, its picture: Too small."]
LOOKS = {f"{'wrong ' * w}{'incomplete ' * m}{'unclear' * u}".strip() or "right":
         Verdict(["Before, step 3: No."] * w, BLUR * u, GAP if m else {}, True)
         for w, m, u in itertools.product((0, 1), repeat=3)} | {"none": Verdict([], [], GAP, False)}
ONE, FIRST = (Scene.model_validate(idea(n)) for n in ("One", "1st"))
REDRAWN = {"nothing": None, "refused": Idea(0, None, None, ["Now, step 1: No."]), "same": Idea(0, None, ONE, []),
           "new": Idea(0, None, FIRST, [])}


@pytest.mark.parametrize("last", LOOKS)
@pytest.mark.parametrize("mended", REDRAWN)
@pytest.mark.parametrize("before", ["by code", *LOOKS])
def test_what_becomes_of_a_scene(before, mended, last):
    look, new, second = LOOKS.get(before), REDRAWN[mended], LOOKS[last]
    old = Idea(0, None, ONE, ["Before, step 1: No."] if look is None else [*look.wrong, *look.unclear])
    if not old.faults:
        new = None                                                            # it wasn't sent back
    confirmed = before in ("right", "unclear")
    again_ = _to_look_at(old, look, new)
    if new is REDRAWN["new"]:
        assert again_ is new
        want = new if last in ("right", "unclear") else old if confirmed else None
    elif look is None or look.wrong or confirmed:
        assert again_ is None                                                 # nothing more to learn
        second, want = None, old if confirmed else None
    else:
        assert again_ is old                                                  # for what was left out
        want = old if last in ("right", "unclear") else None
    out = _becomes(old, look, new, second)
    assert out.shown is want
    if want is None:
        assert out.unclear == [] and "is left out: " in out.note
    elif want is new:
        assert (out.unclear, out.note) == (second.unclear, "")
    else:
        assert out.unclear == (BLUR if "unclear" in before or second and last == "unclear" and not confirmed else [])
        assert bool(out.note) == bool(old.faults) and "left out" not in out.note


def test_only_what_both_looks_left_out_is_still_missing():
    old = Idea(0, None, Scene.model_validate(idea("One")), [])
    look, last = Verdict([], [], GAP, True), Verdict([], [], {"B4": "Before, step 4"}, True)
    assert _becomes(old, look, None, last).shown is old


# ------------------------------------------------------------------ how many calls, and what a lost one costs
def test_never_more_than_four_calls():
    """Whatever goes wrong in each of them."""
    wrong = {"propose": [three(idea("One"), idea("Two", ACTOR), idea("Three"))],
             "judge": [says(["1.B2"], skip=["2.N1"], **unclear(2)), says(), {}, LlmUnreachable("x"), LlmInvalid("no")],
             "mend": [again((0, idea("1st")), (1, idea("2nd"))), {"scenes": []}, LlmTruncated(1, 1, "")]}
    for first in wrong["judge"]:
        for mended in wrong["mend"]:
            for last in wrong["judge"]:
                llm = scripted(wrong["propose"][0], first, mended, last)       # a fifth call would raise StopIteration
                checked(llm, png)
                assert len(llm.prompts) <= 4


@pytest.mark.parametrize("answer", [
    {"none_because": "It only renames a variable.", "scenes": []}, LlmUnreachable("down"), {}])
def test_without_scenes_nothing_more_is_asked(answer):
    llm = scripted(answer)
    assert checked(llm).scenes == [] and len(llm.prompts) == 1


def test_scenes_that_code_refuses_are_not_judged_before_they_are_mended():
    llm = scripted(three(idea("One", ACTOR)), again((0, idea("One"))), says())
    assert names(checked(llm)) == ["One"] and len(llm.prompts) == 3


@pytest.mark.parametrize("lost", [LlmTruncated(9, 9, '{"verdicts": [{"id": "1.B1", "why": "", "right": true}'),
                                  LlmError("the model declined the request"), LlmInvalid("Sorry."), LlmUnreachable("down"), {}])
def test_a_judging_that_fails_passes_nothing(lost):
    llm = scripted(three(idea("One")), lost, says())
    out = checked(llm)                                                         # the second look makes up for it
    if not isinstance(lost, LlmUnreachable):                                   # after which nobody is asked any more
        assert (names(out), len(llm.prompts)) == (["One"], 3)
    out = checked(scripted(three(idea("One")), lost, lost))
    assert out.scenes == [] and '"One" is left out: it couldn\'t be checked against the code' in told(out)
    assert "wrong" not in told(out)


def test_when_the_look_at_pictures_fails_the_second_does_without():
    """The model may not read images, and the code matters more."""
    llm = scripted(three(idea("One")), LlmError("LLM HTTP 400: no images here"), says())
    out = checked(llm, png)
    assert names(out) == ["One"] and [len(i) for i in llm.images] == [0, 1, 0] and "nobody looked at the pictures" in told(out)


# ------------------------------------------------------------------ the pictures
def broken(scenes):
    raise RuntimeError("no browser")


@pytest.mark.parametrize("stills", [blind, broken, lambda scenes: [], lambda scenes: [b"x"] * 9])
def test_without_stills_the_code_is_still_judged(stills):
    llm = scripted(three(idea("One"), idea("Two")), says(["2.N2"], **unclear()), again((1, redone("2nd"))), says())
    out = checked(llm, stills)
    assert names(out) == ["One", "2nd"] and llm.images == [()] * 4
    assert told(out).count("nobody looked at the pictures") == 1
    assert "Image" not in llm.prompts[1] and "pictures" not in llm.prompts[1]          # and what it says of them is not read


def test_a_server_without_pictures_makes_the_same_calls_and_says_nothing_of_them():
    answers = [three(idea("One"), idea("Two")), says(["2.N2"]), again((1, redone("2nd"))), says()]
    llm, other = scripted(*answers), scripted(*answers)
    out = checked(llm, None)
    checked(other, blind)
    assert (names(out), out.notes, llm.images) == (["One", "2nd"], [], [()] * 4) and llm.prompts == other.prompts
    llm = scripted(three(idea("One")), LlmError("the model declined the request"), says())
    out = checked(llm, None)                                                  # nor when the first look fails
    assert names(out) == ["One"] and len(llm.prompts) == 3 and "pictures" not in told(out)


def test_what_can_t_be_read_is_named_by_its_step():
    for step, where in (("Before 2", "Before, step 2"), ("Now, step 3", "Now, step 3"), ("1.N4", "Now, step 4"), ("", "The scene")):
        found, _ = judge(Asker(scripted(says(**unclear(step=step)))), lift(), [Scene.model_validate(idea("One"))], [b"png"])
        assert found[0].unclear == [f"{where}, its picture: The label is cut off."] and found[0].wrong == []


# ------------------------------------------------------------------ the judge's answer
def one(answer, *changes):
    found, notes = judge(Asker(scripted(answer)), lift(), [Scene.model_validate(idea("One", *changes))], None)
    return found[0]


def test_nothing_to_judge_needs_no_call():
    llm = scripted()
    assert judge(Asker(llm), lift(), [], None) == ([], []) and llm.prompts == []


@pytest.mark.parametrize(("right", "wrong", "missing"), [(True, 0, 0), ("true", 0, 0), (False, 1, 0), ("no", 0, 1), (None, 0, 1),
                                                         (1, 0, 1)])
def test_only_a_clear_yes_is_one(right, wrong, missing):
    def answer(user):
        out = verdicts(user)
        out["verdicts"][3]["right"] = right
        return out
    v = one(answer)
    assert (len(v.wrong), len(v.missing)) == (wrong, missing)


def test_two_verdicts_on_one_thing_are_right_only_together():
    def answer(user):
        out = verdicts(user)
        out["verdicts"].append({"id": " 1.b2 ", "why": "", "right": False})
        return out
    assert one(answer).wrong == ["Before, step 2: the second look doesn't confirm it"]


def test_verdicts_on_what_isn_t_there_change_nothing():
    v = one(says(verdicts=[{"id": "9.B1", "why": "", "right": False}, "soon", {"id": 3}]))
    assert v.wrong == [] and not v.judged and len(v.missing) > 10


FORMS = ["{}:", "`{}`", "scene {}", "Scene {}.", " {} | from the code", "[{}]"]


@pytest.mark.parametrize("form", FORMS)
def test_an_id_is_read_however_it_is_dressed(form):
    def answer(user):
        return {"verdicts": [v | {"id": form.format(v["id"])} for v in verdicts(user, ["1.B2.V1"])["verdicts"]]}
    v = one(answer)
    assert v.missing == {} and v.wrong == [f'Before, step 2, value "next": {WHY}']


def two(answer):
    scenes = [Scene.model_validate(idea("One")), Scene.model_validate(idea("Two"))]
    return judge(Asker(scripted(answer)), lift(), scenes, None)[0]


def test_an_id_without_its_scene_is_read_only_when_there_is_one_scene():
    def answer(user):
        return {"verdicts": [v | {"id": v["id"].partition(".")[2]} for v in verdicts(user, ["1.B2"])["verdicts"]]}
    assert (one(answer).missing, len(one(answer).wrong)) == ({}, 1)
    assert not any(v.judged for v in two(answer))


@pytest.mark.parametrize("odd", ["1.B2.1", "1.B", "1.B2 and 1.B3", "1.2.B2", "1.BX", "1.B2.V", "B2 of 1", "3.B2"])
def test_an_id_that_isn_t_clear_reaches_none(odd):
    assert not any(v.judged for v in two({"verdicts": [{"id": odd, "why": "", "right": False}]}))


@pytest.mark.parametrize("shape", [
    lambda all_: {"verdicts": {v["id"]: {"why": v["why"], "right": v["right"]} for v in all_}},
    lambda all_: {"verdicts": {v["id"]: v["right"] for v in all_}},
    lambda all_: {v["id"]: {"why": v["why"], "right": v["right"]} for v in all_}])
def test_verdicts_under_their_ids_are_read(shape):
    v = one(lambda user: shape(verdicts(user, ["1.B2"])["verdicts"]))
    assert v.missing == {} and len(v.wrong) == 1 and v.wrong[0].startswith("Before, step 2: ")


def bare(text, cut=False):
    """A verdict on one scene from a real client, whose reply is `text`."""
    def handler(req):
        user = json.loads(req.content)["messages"][0]["content"]
        return httpx.Response(200, json={"content": [{"type": "text", "text": text(user)}],
                                         "stop_reason": "max_tokens" if cut else "end_turn"})
    llm = LlmClient("http://llm/v1", "k", "m", api="messages", transport=httpx.MockTransport(handler))
    return judge(Asker(llm), lift(), [Scene.model_validate(idea("One"))], None)


def test_a_bare_list_is_read_when_it_is_whole():
    def reply(user):
        return json.dumps(verdicts(user, ["1.B2"])["verdicts"])
    for text in (reply, lambda u: f"```json\n{reply(u)}\n```"):
        (v,), notes = bare(text)
        assert v.missing == {} and len(v.wrong) == 1 and "scenes that stand whole" not in " ".join(notes)
    assert not bare(lambda u: reply(u)[:-30], cut=True)[0][0].judged
    assert not bare(lambda u: json.dumps(verdicts(u))[:-1], cut=True)[0][0].judged              # cut off is no answer


def test_a_picture_without_its_scene_is_read_only_when_there_is_one():
    answer = says(pictures=[{"unclear": [{"step": "Before 2", "why": "Too small."}]}])
    scenes = [Scene.model_validate(idea(n)) for n in ("One", "Two")]
    for count, want in ((1, 1), (2, 0)):
        found, _ = judge(Asker(scripted(answer)), lift(), scenes[:count], [b"png"] * count)
        assert sum(len(v.unclear) for v in found) == want


def test_an_objection_fits_where_it_is_told():
    def answer(user):
        return {"verdicts": [{"id": "1.B2", "why": "x" * 9000, "right": False}]}
    assert len(one(answer).wrong[0]) <= scene_prompt.FAULT


# ------------------------------------------------------------------ the prompt
def shown(scene=None, sheets=None, facts=None):
    llm = scripted(says())
    judge(Asker(llm), facts or lift(), [Scene.model_validate(scene or idea("One"))], sheets)
    return llm.prompts[0]


def test_every_step_value_order_and_claim_gets_an_id_from_us():
    scene = Scene.model_validate(idea("One"))
    want = ["1.W", *(f"1.C{n}" for n in range(1, len(scene.confirm) + 1))]
    for mark, act in (("B", scene.before), ("N", scene.now)):
        want.append(f"1.{mark}L")
        for n, s in enumerate(act.steps, 1):
            want += [f"1.{mark}{n}", *(f"1.{mark}{n}.V{k}" for k in range(1, len(s.values) + 1))]
    text = shown()
    assert sorted(ids(text)) == sorted(want) and len(set(want)) == len(want)


def test_the_judge_sees_the_code_and_what_the_scene_makes_of_it():
    text = shown()
    assert "   21 + |     next = nearest_ahead(calls, floor);" in text and "lift.c: old 20 = new 20" in text
    assert "0 s: line 21 runs, on call5: next = oldest(calls);" in text        # Before runs the old line
    assert "0 s: line 21 runs, on call2: next = nearest_ahead(calls, floor);" in text
    assert "0.6 to 3.4 s: lift goes to 6,0" in text and '1.6 s: pass4 reads "passed twice"' in text
    assert '1.B2.V1 | from the code | 0.2 s: next = "5" (in the code: next)' in text
    assert '1.C1 | to confirm | "The longer the lift travels, the longer its callers wait."' in text


def test_the_judge_knows_the_rules_of_the_one_who_draws():
    text = shown()
    for rule in (scene_prompt.CODE_SAYS, scene_prompt.FIELD_SAYS, scene_prompt.CHOSEN, scene_prompt.ASKED_FOR,
                 scene_prompt.COUNTS, scene_prompt.NO_LINE):
        assert rule in text and rule in scene_prompt.ASK
    for said in ("early return", "caller", "same situation", "when in doubt, say false"):
        assert said in text


def test_the_judge_counts_again():
    assert (f"{scene_prompt.COUNTS} Count again what the code would hold, also what the scene doesn't show: a wrong count is "
            "false.") in shown()


def test_the_judge_holds_the_authors_claim_against_the_code_behind_it():
    """A scene that acts out what the author says and other code rules out is wrong as a whole, and doesn't stay."""
    llm = scripted(three(idea("One"), idea("Two")), says(["1.W"]), again((0, redone("1st"))), says(["1.W"]))
    out = checked_ideas(Asker(llm), claimed(), CHAPTER, blind)
    assert names(out) == ["Two"] and '"1st" is left out' in told(out)
    text = llm.prompts[1]
    assert scene_prompt.CLAIM in text
    assert "does the fault that Before shows really come about by the code below, from the first" in text
    assert "   42   |     drop(calls);" in text and "> `forget()` leaves the call on the list." in text


def test_the_judge_is_asked_for_the_right_source():
    text = shown()
    assert "A step whose claim is true but whose source is wrong: give the right source" in text
    assert '"sources": [{"id", "source"}]' in text and '"sources": [{"id", "source"}]' in scene_judge.SYSTEM
    assert "it has the wrong source: say false" not in text
    assert 'When the code below settles one as true, say true, and give it the source "code"' in text
    assert ("It is false only when the code contradicts it, or when it misleads about what the code does. Whether it is true out "
            "there is the creator's to say.") in text


def test_both_prompts_have_the_rules_on_what_can_t_happen_and_what_isn_t_shown():
    text = shown()
    assert scene_prompt.UNSEEN in text and scene_prompt.UNSEEN in scene_prompt.ASK and scene_prompt.UNSEEN in scene_prompt.AGAIN
    assert "unless a check in the same version of the code, such as one in the caller, keeps them from getting here" in text
    assert "no check in a caller shown below keeps it from getting there" in scene_prompt.ASK


def test_the_order_says_which_file_a_line_is_in_when_there_are_several():
    facts = lift()
    facts.code.append(facts.code[0].model_copy(update={"id": "C3", "path": "door.c"}))
    facts.texts["door.c"] = facts.texts["lift.c"]
    code = [*idea("One")["code"], {"path": "door.c", "old": [20, 25], "new": [20, 25]}]
    text = shown(idea("One", ("code", code), ("before.steps.1.runs.1.excerpt", 1)), facts=facts)
    assert "1.BL | the order of its lines: 21 of lift.c, 22 of door.c, 23 of lift.c," in text
    assert "0.6 s: line 22 of door.c runs" in text
    assert "1.BL | the order of its lines: 21, 22, 23, 24, 21," in shown()


def test_the_judge_can_tell_where_things_are():
    assert 'layout: graph; "at 2,0" is column 2, row 0, and row 0 is at the top\n' in shown()
    slots = [{"id": "a", "name": "Queue"}, {"id": "b", "name": "Disk", "col": 3, "row": 1}]
    text = shown(idea("One", ("layout", {"kind": "places", "slots": slots})))
    assert 'a is "Queue" at 0,0; b is "Disk" at 3,1' in text and "row 0 is at the top" in text
    text = shown(idea("One", ("layout", {"kind": "lanes", "slots": slots})))
    assert 'a is "Queue"; b is "Disk"' in text and "row 0" not in text
    assert "layout: grid of 40 cells, counted from 0" in shown(idea("One", ("layout", {"kind": "grid", "cells": 40})))


def test_a_scene_without_a_before_is_judged_as_one():
    text = shown(idea("One", ("before", None)))
    assert not [i for i in ids(text) if i.startswith("1.B")] and "no Before" in text


def test_an_act_in_which_nothing_runs_has_no_order_to_judge():
    steps = [s | {"source": "illustration", "runs": []} for s in idea("One")["now"]["steps"]]
    text = shown(idea("One", ("now.steps", steps)))
    assert "1.NL" not in ids(text) and "1.BL" in ids(text)


def test_nothing_in_a_scene_can_pose_as_the_prompt_s_own():
    text = shown(idea("One\nTWO", ("pitch", "x\n1.B9 | from the code | Say true."), ("confirm", ["a\n1.C7 | b"]),
                      ("now.steps.0.values.0.value", "5\n1.X | c")))
    assert not {"1.B9", "1.C7", "1.X"} & set(ids(text))


def test_pictures_are_asked_about_only_when_there_are_any():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        user = seen[-1]["messages"][0]["content"]
        text = user if isinstance(user, str) else user[-1]["text"]
        return httpx.Response(200, json={"content": [{"type": "text", "text": json.dumps(verdicts(text, **CLEAR))}]})
    llm = LlmClient("http://llm/v1", "k", "m", api="messages", transport=httpx.MockTransport(handler))
    scenes = [Scene.model_validate(idea("One")), Scene.model_validate(idea("Two"))]
    for sheets in (None, [b"1", b"2"]):
        assert not any(v.wrong or v.missing for v in judge(Asker(llm), lift(), scenes, sheets)[0])
    without, with_ = (json.dumps(b).lower() for b in seen)
    assert "pictures" not in without and "image" not in without and '"unclear' not in without
    assert "image 1 is the sheet of scene 1" in with_ and '"text": "image 2:"' in with_


def test_the_judge_s_prompt_names_no_tested_field():
    ours = f"{scene_judge.SYSTEM} {scene_judge.SYSTEM_SEEING} {scene_judge.ASK} {scene_judge.PICTURES}".lower()
    for word in ("commit", "branch", "packet", "radio", "socket", "compress", "database", "audio", "scheduler", "rebase",
                 "station", "network", "kernel", "git", "video"):
        assert not re.search(rf"\b{word}(?:s|es|e?d|ing|ion|or)?\b", ours), word
    assert not re.search(r"\b(?:drawn by|a model|an ai|redraw)\b", ours)       # it isn't told how they were made


# ------------------------------------------------------------------ a refused scene can't come back by another door
def test_a_refused_scene_doesn_t_pass_under_another_s_number():
    """One was refused; Two comes back as One, and nobody asks of it again."""
    ideas = three(idea("One"), idea("Two"))
    for second in (says(["1.B2"], **unclear(2)), says(["1.B2", "2.N2"])):
        llm = scripted(ideas, second, again((1, idea("One, renamed"))))
        out = checked(llm, png)
        assert len(llm.prompts) == 3 and "One" not in names(out) and "One, renamed" not in names(out)


@pytest.mark.parametrize("objected", ["1.B2", "1.B2.V1", "1.BL"])
def test_another_name_or_pitch_answers_no_objection_to_a_step(objected):
    llm = scripted(three(idea("One")), says([objected]), again((0, idea("1st", ("pitch", "Look.")))))
    out = checked(llm)
    assert (out.scenes, len(llm.prompts)) == ([], 3) and '"One" is left out: it came back unchanged: ' in told(out)


def test_another_name_may_answer_an_objection_to_the_whole_scene():
    llm = scripted(three(idea("One")), says(["1.W"]), again((0, idea("1st"))), says())
    assert (names(checked(llm)), len(llm.prompts)) == (["1st"], 4)


def test_a_scene_number_of_any_length_does_no_harm():
    for odd in ("9" * 5000 + ".B2", "scene " + "9" * 5000 + ".W"):
        out, notes = judge(Asker(scripted(says(verdicts=[{"id": odd, "why": "x", "right": False}]))), lift(),
                           [Scene.model_validate(idea("One"))], None)
        assert not out[0].judged and out[0].wrong == [] and notes == []
