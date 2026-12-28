"""Which chapters of a guided read get animated scenes, and what is kept of them (spec 2026-12-25-animated-scenes §7)."""
import re

import pytest
from scripted_llm import ScriptedLlm
from test_scene_ideas import ACTOR, SAYS, again, idea, lift, three
from test_scene_judge import says

from codetortoise.config import LlmBudget
from codetortoise.guided import scenes as made
from codetortoise.guided.model import Batch, Chapter, GuidedRead, Topic
from codetortoise.guided.scenes import ChapterScene, make_scenes
from codetortoise.llm.client import LlmError
from codetortoise.llm.ledger import Ledger
from codetortoise.llm.replies import Asker
from codetortoise.llm.scene_ideas import files_of
from codetortoise.scenes.check import rows
from codetortoise.store import Store

NONE = {"none_because": "It changes a name.", "scenes": []}


def _read(reach: dict[str, int], plain=()):
    batches = [Batch(id=b, title=f"Change {b}", parts=["P1"], reach=n) for b, n in reach.items()]
    chapters = [Chapter(batch=b, solution=Topic(title="Nearest first", what="It takes the nearest."),
                        source="none" if b in plain else "model") for b in reach]
    read = GuidedRead(version=1, model="big", headline="It stops on its way", batches=batches, chapters=chapters, runs=[])
    return read, {b.id: lift().model_copy(update={"batch": b}) for b in batches}


def _model(by_batch: dict):
    """Answers by batch: a list of replies to its calls in turn; for others, one right scene that the second look confirms."""
    left = {b: iter(a) for b, a in by_batch.items()}

    def answer(system, user):
        b = re.search(r"Change (B\d+)", user).group(1)
        one = next(left[b]) if b in left else says() if "1.B1 | " in user else three(idea(f"Lift {b}"))
        return one(user) if callable(one) else one
    llm = ScriptedLlm(answer)
    llm.asked = lambda: [re.search(r"Change (B\d+)", p).group(1) for p in llm.prompts]
    return llm


@pytest.fixture
def asker(tmp_path):
    store = Store(tmp_path / "t.db")
    rid = store.create_review("t", "owner", [1])

    def make(llm, **budget):
        return Asker(llm, Ledger(store, LlmBudget(**{"scenes_per_review": 12, **budget})), rid, store=store)
    return make


def test_the_widest_reach_is_drawn_first_until_three_chapters_have_a_scene(asker):
    read, facts = _read({"B1": 1, "B2": 9, "B3": 5, "B4": 7, "B5": 3, "B6": 2}, plain=["B4"])
    llm = _model({"B3": [NONE]})
    out = make_scenes(asker(llm), read, facts)
    assert [c.batch for c in out] == ["B2", "B3", "B5", "B6"]                 # B4 has no text to draw, and B1 comes too late
    assert llm.asked() == ["B2", "B2", "B3", "B5", "B5", "B6", "B6"]
    assert [(len(c.scenes), c.none_because) for c in out] == [(1, ""), (0, "It changes a name."), (1, ""), (1, "")]


def test_the_rows_are_those_the_scene_is_checked_against(asker):
    read, facts = _read({"B1": 1})
    [c] = make_scenes(asker(_model({"B1": [three(idea("One"), idea("Two"), best=1), says()]})), read, facts)
    assert [s.name for s in c.scenes] == ["One", "Two"] and c.best == 1 and c.notes == []
    assert c.rows == [rows(s, files_of(facts["B1"])) for s in c.scenes] and all(c.rows)
    assert ChapterScene.model_validate_json(c.model_dump_json()) == c


def test_a_refused_drawing_is_told_and_not_kept(asker):
    read, facts = _read({"B1": 1})
    [c] = make_scenes(asker(_model({"B1": [three(idea("One", ACTOR)), again((0, idea("One", ACTOR)))]})), read, facts)
    assert (c.scenes, c.rows, c.none_because) == ([], [], "")
    assert any('"One" is left out' in n and SAYS in n for n in c.notes)


def test_no_chapter_starts_with_fewer_than_four_calls_left(asker):
    read, facts = _read({"B1": 9, "B2": 5, "B3": 1})
    llm = _model({})
    out = make_scenes(asker(llm, scenes_per_review=6), read, facts)           # two calls each: 6, 4, then 2 are left
    assert llm.asked() == ["B1", "B1", "B2", "B2"] and [len(c.scenes) for c in out] == [1, 1, 0]
    assert out[2].notes == ["scenes of B3: this review has fewer than 4 of its 6 AI calls for scenes left"]


def test_what_is_kept_is_used_again_when_the_allowance_is_spent(asker):
    read, facts = _read({"B1": 9, "B2": 5})
    llm = _model({"B1": [three(idea("One")), says()], "B2": [NONE]})
    first = make_scenes(asker(llm, scenes_per_review=6), read, facts)
    assert make_scenes(asker(llm, scenes_per_review=4), read, facts) == first and len(llm.prompts) == 3


def test_a_call_that_fails_costs_only_its_chapter(asker):
    read, facts = _read({"B1": 9, "B2": 5})
    out = make_scenes(asker(_model({"B1": [LlmError("no answer")]})), read, facts)
    assert [len(c.scenes) for c in out] == [0, 1] and "no answer" in out[0].notes[0]


def test_a_chapter_that_breaks_the_work_costs_only_itself(asker, monkeypatch):
    read, facts = _read({"B1": 9, "B2": 5})
    real = made.checked_ideas
    monkeypatch.setattr(made, "checked_ideas",
                        lambda a, f, c, stills: 1 / 0 if c.batch == "B1" else real(a, f, c, stills))
    out = make_scenes(asker(_model({})), read, facts)
    assert [len(c.scenes) for c in out] == [0, 1] and "ZeroDivisionError" in out[0].notes[0]


def test_whoever_stops_the_work_stops_it_before_the_next_chapter(asker):
    read, facts = _read({"B1": 9, "B2": 5})
    llm, steps = _model({}), []

    def step():
        steps.append(1)
        if len(steps) == 2:
            raise KeyError("overtaken")
    with pytest.raises(KeyError):
        make_scenes(asker(llm), read, facts, step)
    assert llm.asked() == ["B1", "B1"]
