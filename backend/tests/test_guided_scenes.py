"""Which batches and points of a guided read get an animated scene, and what is kept of each (spec
2026-12-27-issue-then-solution §5 and §6)."""
import re

import pytest
from scripted_llm import ScriptedLlm
from test_scene_ideas import ACTOR, PATHS, POINT, SAYS, again, drew, idea, lift
from test_scene_judge import redone, says

from codetortoise.config import LlmBudget
from codetortoise.guided import scenes as made
from codetortoise.guided.model import Batch, Chapter, GuidedRead, Snippet, Topic, point_key
from codetortoise.guided.scenes import ChapterScene, draw, make_scenes, redraw, stored_scenes
from codetortoise.llm.client import LlmError
from codetortoise.llm.ledger import CALLS_FROM, Ledger
from codetortoise.llm.replies import Asker
from codetortoise.llm.scene_prompt import files_of
from codetortoise.scenes.check import rows
from codetortoise.store import Store

NONE = drew(None, "It changes a name.")
CODE = Snippet(id="C2", path="lift.c", side="after", first=21, rows=["    next = nearest_ahead(calls, floor);"], cls=[None])


def _read(reach: dict[str, int], plain=(), kinds=None, points=None):
    batches = [Batch(id=b, title=f"Change {b}", parts=["P1"], reach=n) for b, n in reach.items()]
    chapters = [Chapter(batch=b, kind=(kinds or {}).get(b, "fix"), issue=Topic(title="Oldest first", what="It takes the oldest."),
                        solution=Topic(title="Nearest first", what="It takes the nearest."), snippets=[CODE],
                        points=(points or {}).get(b, []), source="none" if b in plain else "model") for b in reach]
    read = GuidedRead(version=1, model="big", headline="It stops on its way", batches=batches, chapters=chapters, runs=[])
    return read, {b.id: lift().model_copy(update={"batch": b}) for b in batches}


def _model(by_batch: dict):
    """Answers by batch: a list of replies to its calls in turn; for others, a right scene that the second look confirms."""
    left = {b: iter(a) for b, a in by_batch.items()}

    def answer(system, user):
        b = re.search(r"Change (B\d+)", user).group(1)
        one = next(left[b]) if b in left else says() if "THE SCENE TO CHECK:" in user else drew(idea(f"Lift {b}"))
        return one(user) if callable(one) else one
    llm = ScriptedLlm(answer)
    llm.asked = lambda: [re.search(r"Change (B\d+)", p).group(1) + "." * ("WHAT STILL GOES WRONG" in p) for p in llm.prompts]
    return llm


@pytest.fixture
def asker(tmp_path):
    store = Store(tmp_path / "t.db")
    rid = store.create_review("t", "owner", [1])

    def make(llm, **budget):
        return Asker(llm, Ledger(store, LlmBudget(**{"scenes_per_review": 48, **budget})), rid, store=store)
    return make


def _point(**more):
    return POINT.model_copy(update=more)


# ------------------------------------------------------------------ which get one
def test_each_batch_that_repairs_adds_or_changes_gets_one_the_widest_reach_first(asker):
    read, facts = _read({"B1": 1, "B2": 9, "B3": 5, "B4": 7, "B5": 3, "B6": 2}, plain=["B4"],
                        kinds={"B1": "new", "B3": "changed", "B5": "cleanup"})
    llm = _model({"B3": [NONE]})
    out = make_scenes(asker(llm), read, facts)
    assert [c.batch for c in out] == ["B2", "B3", "B6", "B1"]                  # B4 has no text to draw, and B5 only cleans up
    assert llm.asked() == ["B2", "B2", "B3", "B6", "B6", "B1", "B1"]
    assert not any(c.missing for c in out)
    assert [(c.scene is not None, c.none_because) for c in out] == [(True, ""), (False, "It changes a name."), (True, ""),
                                                                    (True, "")]


def test_points_to_fix_come_after_all_batches(asker):
    points = {"B1": [_point(key="a"), _point(key="b", kind="check"), _point(key="c", kind="reason"), _point(key="d", kind="note"),
                     _point(key="e")], "B2": [_point(key="f")], "B3": [_point(key="g")]}
    read, facts = _read({"B1": 1, "B2": 9, "B3": 5}, points=points, kinds={"B3": "cleanup"}, plain=[])
    llm = _model({})
    out = make_scenes(asker(llm), read, facts)
    assert [(c.batch, c.point) for c in out] == [("B2", ""), ("B1", ""), ("B2", "f"), ("B3", "g"), ("B1", "a"), ("B1", "e")]
    assert llm.asked() == ["B2", "B2", "B1", "B1", "B2.", "B2.", "B3.", "B3.", "B1.", "B1.", "B1.", "B1."][:len(llm.prompts)]
    assert all(c.scene for c in out)


def test_none_starts_with_fewer_than_four_calls_left(asker):
    read, facts = _read({"B1": 9, "B2": 5, "B3": 1}, points={"B1": [_point()]})
    llm = _model({})
    out = make_scenes(asker(llm, scenes_per_review=6), read, facts)            # two calls each: 6, 4, then 2 are left
    assert llm.asked() == ["B1", "B1", "B2", "B2"]
    assert [(c.batch, c.point, bool(c.scene)) for c in out] == [("B1", "", True), ("B2", "", True), ("B3", "", False),
                                                                ("B1", "point-1", False)]
    assert [c.missing for c in out] == ["", "", "calls", "calls"]
    for c in out[2:]:
        assert c.none_because == "This run of the review has fewer than 4 of its 6 AI calls for scenes left."


def test_a_scene_costs_four_calls_at_most_and_the_next_run_has_its_own(asker):
    read, facts = _read({"B1": 9})
    work = [drew(idea("One")), says(["B2"]), again(redone("1st")), says(["B2"])]
    a = asker(_model({"B1": work}), scenes_per_review=4)
    [c] = make_scenes(a, read, facts)
    assert c.scene is None and c.none_because == c.missing == "" and len(a.first.prompts) == 4 and a.ledger.scenes_left(a.rid) == 0
    a.ledger.store.start_run(a.rid, ["ingest"], [], {CALLS_FROM: a.ledger.store.last_call()})
    assert a.ledger.scenes_left(a.rid) == 4


def test_what_is_kept_is_used_again_when_the_allowance_is_spent(asker):
    read, facts = _read({"B1": 9, "B2": 5})
    llm = _model({"B1": [drew(idea("One")), says()], "B2": [NONE]})
    first = make_scenes(asker(llm, scenes_per_review=6), read, facts)
    assert make_scenes(asker(llm, scenes_per_review=4), read, facts) == first and len(llm.prompts) == 3
    assert [bool(c.scene) for c in first] == [True, False] and first[1].none_because == "It changes a name."


def test_a_repair_whose_issue_was_dropped_gets_none_and_costs_no_call(asker):
    """It needs a Before, and nobody can say what that has to come to. A point of it has a text of its own."""
    read, facts = _read({"B1": 9, "B2": 5}, kinds={"B2": "changed"}, points={"B1": [_point()]})
    read.chapters[0].issue = read.chapters[1].issue = None
    llm = _model({})
    out = make_scenes(asker(llm), read, facts)
    assert out[0].scene is None and out[0].key and out[0].none_because == \
        "What was wrong before could not be confirmed, so there is nothing for Before to show."
    assert [(c.batch, c.point, bool(c.scene)) for c in out[1:]] == [("B2", "", True), ("B1", "point-1", True)]
    assert llm.asked() == ["B2", "B2", "B1.", "B1."]


def test_a_batch_without_a_text_to_show_costs_no_call(asker):
    read, facts = _read({"B1": 9})
    read.chapters[0].issue = read.chapters[0].solution = None
    llm = _model({})
    [c] = make_scenes(asker(llm), read, facts)
    assert c.scene is None and c.none_because == "No text of this change could be confirmed, so there is nothing to show."
    assert llm.prompts == []


# ------------------------------------------------------------------ what is kept
def test_a_scene_is_kept_with_its_rows_and_the_paths_it_names(asker):
    read, facts = _read({"B1": 1})
    known = facts["B1"].model_copy(update={"stacks": [s for s in PATHS if s.id != "S4"]})
    facts = {"B1": known}
    scene = idea("One")
    for act, path in (("before", "S1"), ("now", "S2")):
        for r in (r for s in scene[act]["steps"] for r in s.get("runs", [])):
            r |= {"stack": path} if r["line"] else {}
    [c] = make_scenes(asker(_model({"B1": [drew(scene), says()]})), read, facts)
    assert c.notes == [] and c.scene.name == "One" and c.point == ""
    assert c.rows == rows(c.scene, files_of(known)) and c.rows
    assert c.stacks == PATHS[:2]                                              # S3 was offered, and no line names it
    assert ChapterScene.model_validate_json(c.model_dump_json()) == c
    assert stored_scenes([c.model_dump(mode="json"), {"batch": "B2", "scenes": []}, "odd"], 1) == [c]


def test_a_scene_is_known_by_its_topic_and_the_lines_it_rests_on(asker):
    read, facts = _read({"B1": 1}, points={"B1": [_point()]})
    one, point = make_scenes(asker(_model({})), read, facts)
    other = draw(asker(_model({"B1": [drew(redone("Other words")), says()]}), scenes_per_review=60), facts["B1"].model_copy(
        update={"context": "another prompt"}), read.chapters[0])
    assert other.scene != one.scene and one.key == other.key != point.key       # the same lines, whatever is drawn of them
    less = ("code.0", {"path": "lift.c", "old": [20, 24], "new": [20, 24]})
    none = [drew(idea("One", less)), says()]
    cut = draw(asker(_model({"B1": none})), facts["B1"].model_copy(update={"context": "a third"}), read.chapters[0])
    assert cut.scene and cut.key != one.key


def test_what_has_no_scene_has_a_key_too(asker):
    read, facts = _read({"B1": 1}, points={"B1": [_point()]})
    out = make_scenes(asker(_model({"B1": [NONE, NONE]})), read, facts)
    assert all(c.key for c in out) and out[0].key != out[1].key


def test_a_refused_drawing_is_told_and_not_kept(asker):
    read, facts = _read({"B1": 1})
    [c] = make_scenes(asker(_model({"B1": [drew(idea("One", ACTOR)), again(idea("One", ACTOR))]})), read, facts)
    assert (c.scene, c.rows, c.stacks, c.none_because) == (None, [], [], "")
    assert any('"One" is left out' in n and SAYS in n for n in c.notes)


# ------------------------------------------------------------------ what goes wrong, and who stops it
def test_a_call_that_fails_costs_only_its_batch(asker):
    read, facts = _read({"B1": 9, "B2": 5})
    out = make_scenes(asker(_model({"B1": [LlmError("no answer")]})), read, facts)
    assert [bool(c.scene) for c in out] == [False, True] and "no answer" in out[0].notes[0]


def test_a_batch_that_breaks_the_work_costs_only_itself(asker, monkeypatch):
    read, facts = _read({"B1": 9, "B2": 5})
    real = made.checked
    monkeypatch.setattr(made, "checked", lambda a, about, **k: 1 / 0 if about.chapter.batch == "B1" else real(a, about, **k))
    out = make_scenes(asker(_model({})), read, facts)
    assert [bool(c.scene) for c in out] == [False, True] and "ZeroDivisionError" in out[0].notes[0]


def test_whoever_stops_the_work_stops_it_before_the_next_scene(asker):
    read, facts = _read({"B1": 9, "B2": 5})
    llm, steps = _model({}), []

    def step():
        steps.append(1)
        if len(steps) == 2:
            raise KeyError("overtaken")
    with pytest.raises(KeyError):
        make_scenes(asker(llm), read, facts, step)
    assert llm.asked() == ["B1", "B1"]


# ------------------------------------------------------------------ drawn again
def test_a_scene_is_drawn_again_as_its_creator_wishes(asker):
    read, facts = _read({"B1": 1})
    [first] = make_scenes(asker(_model({})), read, facts)
    llm = _model({"B1": [again(redone("Slower")), says()]})
    new = redraw(asker(llm), facts["B1"], read.chapters[0], first, "Slower, please.")
    assert new.scene.name == "Slower" and "\n> Slower, please.\n" in llm.prompts[0]
    assert (new.batch, new.point, new.key) == (first.batch, "", first.key) and new.rows == first.rows


def test_a_point_s_scene_is_drawn_again_for_the_point(asker):
    read, facts = _read({"B1": 1}, points={"B1": [_point()]})
    chapter = read.chapters[0]
    [p] = chapter.points
    p.key = point_key(chapter, p)
    first = draw(asker(_model({})), facts["B1"], chapter, p)
    llm = _model({"B1": [again(redone("Slower")), says()]})
    new = redraw(asker(llm), facts["B1"], chapter, first, "Slower.")
    assert (new.point, new.key, bool(new.scene)) == (p.key, first.key, True) and "WHAT STILL GOES WRONG" in llm.prompts[0]
    gone = redraw(asker(llm), facts["B1"], chapter.model_copy(update={"points": []}), first, "Slower.")
    assert gone.scene is None and len(llm.prompts) == 2 and "point is gone" in gone.notes[0]


def test_a_wish_that_can_t_be_had_leaves_no_scene_and_says_why(asker):
    read, facts = _read({"B1": 1})
    [first] = make_scenes(asker(_model({})), read, facts)
    new = redraw(asker(_model({"B1": [again(None, "The code forbids it.")]})), facts["B1"], read.chapters[0], first, "Fly.")
    assert new.scene is None and new.rows == [] and "The code forbids it." in new.notes[0] and new.key == first.key
    spent = redraw(asker(_model({}), scenes_per_review=6), facts["B1"], read.chapters[0], first, "Slower.")
    assert spent.scene is None and spent.none_because.startswith("This run of the review has fewer than 4 of its 6")
    assert "no scene to draw again" in redraw(asker(_model({})), facts["B1"], read.chapters[0], new, "Slower.").notes[0]
