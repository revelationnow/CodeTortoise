"""Animated scenes for a chapter, from a model (spec 2026-12-25-animated-scenes §4, §5, §7): up to three ideas, and one more
drawing of those that are wrong.

A chapter may cost four calls at most, so nothing here asks in secret: `propose`, `mend` and `redraw` say how many calls they
make, and a reply that is cut off or no JSON isn't asked for again; the scenes that stand whole in it are kept. Each scene is
read alone, so a broken one costs no other. What goes wrong is told in notes and never raised: a review is whole without a
scene."""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, Field, ValidationError

from codetortoise.guided.facts import ChapterFacts
from codetortoise.guided.model import Chapter
from codetortoise.llm.batches import LIMIT
from codetortoise.llm.chapter_answer import Text, statements
from codetortoise.llm.chapter_prompt import flat
from codetortoise.llm.ledger import Refused
from codetortoise.llm.replies import Asker, Call
from codetortoise.llm.scene_prompt import FAULT, IDEAS, SYSTEM, SYSTEM_AGAIN, files_of, prompt, prompt_again
from codetortoise.llm.tiers import failure_text
from codetortoise.scenes.check import Files, problems
from codetortoise.scenes.model import Scene

__all__ = ["Idea", "Ideas", "Proposal", "files_of", "mend", "propose", "redraw", "suggest"]

PURPOSE = "draw_scenes"               # in the ledger
TOLD = 12                             # things that make a scene no scene, told to the model


@dataclass
class Idea:
    """One scene as a model gave it. `number` stays the same however often it is drawn again."""
    number: int                       # its place in the first answer, from 0
    raw: Any                          # its JSON, whatever it is
    scene: Scene | None               # None: it is no scene
    faults: list[str]                 # what has to change: code's problems, and a judge's objections; []: it can be shown
    changed: str = ""                 # in the model's words, when it was drawn again
    earlier: list[str] = field(default_factory=list)       # objections to the drawing before this one
    repeats: str = ""                 # drawn again as a scene that was refused: how to say so
    was: list[Scene] = field(default_factory=list)         # as it came, and after each correction of its sources but the last
    # whether another source alone may put it right: code refused it, or the judge objected to nothing but a source
    by_source: bool = True
    # the scene with its sources put right by code, when the judge objected to nothing else: for when no new drawing comes
    fallback: Scene | None = None

    @property
    def name(self) -> str:
        name = self.scene.name if self.scene else self.raw.get("name") if isinstance(self.raw, dict) else None
        return flat(name, 80) if isinstance(name, str) and name.strip() else f"scene {self.number + 1}"

    @property
    def forms(self) -> list[Scene]:
        """The scene as it came, first, and as it was put right since: a drawing that equals any is this one."""
        return [s for s in (*self.was, self.scene) if s]


def drawing(scene: Scene, *but: str) -> dict:
    """What a scene shows and says, without who vouches for it: another source makes it no other drawing. `but`: fields that
    don't count either."""
    out = scene.model_dump(exclude={*but})
    for act in filter(None, (out["before"], out["now"])):
        for s in act["steps"]:
            del s["source"]
            for v in s["values"]:
                del v["source"]
    return out


@dataclass
class Ideas:
    """What the creator is shown."""
    scenes: list[Scene]
    best: int                         # which of `scenes` is suggested, from 0
    none_because: str                 # why the model gave none; "" when it gave some, also if none could be kept
    notes: list[str]


@dataclass
class Proposal:
    """A model's first answer."""
    ideas: list[Idea] = field(default_factory=list)
    best: int = 0                     # the number of the idea it thinks best
    none_because: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def right(self) -> list[Idea]:
        return [i for i in self.ideas if not i.faults]

    @property
    def faulty(self) -> list[Idea]:
        return [i for i in self.ideas if i.faults]

    def keep(self, ideas: Sequence[Idea], notes: Sequence[str] = ()) -> Ideas:
        """The answer with only these ideas left, drawn again or not, in the order they were given. The first of them is
        suggested when the best one is gone."""
        kept = sorted((i for i in ideas if i.scene), key=lambda i: i.number)
        best = next((n for n, i in enumerate(kept) if i.number == self.best), 0)
        return Ideas([i.scene for i in kept], best, self.none_because, [*self.notes, *notes])


# ------------------------------------------------------------------ the answers
def whole_number(v: Any) -> int | None:
    """2, "2" and 2.0; None for anything else."""
    if isinstance(v, str) and re.fullmatch(r"\s*[0-9]{1,3}\s*", v) or isinstance(v, float) and v.is_integer():
        return int(v)
    return v if type(v) is int else None


class _Answer(BaseModel):             # a wrong type in any of these costs that value, not the answer
    none_because: Text = ""
    best: Annotated[int, BeforeValidator(lambda v: whole_number(v) or 0)] = 0
    scenes: Annotated[list[Any], BeforeValidator(lambda v: v if isinstance(v, list) else [v] if isinstance(v, dict) else [])] = \
        Field(default_factory=list)


class _Redrawn(BaseModel):
    scenes: Annotated[list[Any] | None, BeforeValidator(lambda v: None if v is None else statements(v))] = None     # None: not said


_LIST = re.compile(r'"scenes"\s*:\s*\[')


def _saved[A: BaseModel](schema: type[A]) -> Callable[[str], A | None]:
    """Reads what stands whole in a reply that was cut off or is no JSON; None when no scene does."""
    def save(text: str) -> A | None:
        start = _LIST.search(text)
        if not start:
            return None
        found = [*_whole(text, start.end())]
        if not found:
            return None
        best = re.search(r'"best"\s*:\s*"?(\d{1,3})\b', text[:start.start()])
        # the best one is meant by its place among all, the broken ones too
        place = next((n for n, (at, _) in enumerate(found) if best and at == int(best[1])), 0)
        return schema.model_validate({"best": place, "scenes": [scene for _, scene in found]})
    return save


def _whole(text: str, at: int) -> Iterator[tuple[int, dict]]:
    """The scenes that can be read from here on, each with its place among all. One that can't is passed over, up to the next
    that can; what is passed over holds as many as it has pitches."""
    read, place, begin = json.JSONDecoder(), 0, at
    while (at := text.find("{", at)) >= 0:
        try:
            value, end = read.raw_decode(text, at)
        except (ValueError, RecursionError):
            at += 1
            continue
        if "scene" in value or {"layout", "now"} <= value.keys():
            place += len(re.findall(r'"pitch"\s*:', text[begin:at]))
            yield place, json.loads(json.dumps(value, ensure_ascii=False).encode("utf-8", "replace"))    # half a character: "?"
            place, begin = place + 1, end
        at = end


def _unwrapped(entry: Any) -> tuple[int | None, str, Any]:
    """The number, what changed, and the scene of an entry, whether the scene stands under "scene" or beside the others."""
    if not isinstance(entry, dict):
        return None, "", entry
    changed = entry.get("changed")
    scene = entry["scene"] if "scene" in entry else {k: v for k, v in entry.items() if k not in ("scene_number", "changed")}
    return whole_number(entry.get("scene_number")), flat(changed) if isinstance(changed, str) else "", scene


def _read(number: int, raw: Any, files: Files, changed: str = "") -> Idea:
    try:
        scene = Scene.model_validate(raw)
    except ValidationError as e:
        return Idea(number, raw, None, [*_no_scene(e)], changed)
    except RecursionError:
        return Idea(number, None, None, ["it is nested too deep to be a scene."], changed)
    return Idea(number, raw, scene, problems(scene, files), changed)


def _no_scene(e: ValidationError) -> Iterator[str]:
    """What makes it no scene, in the words of the format: "now.steps.0.takes: Input should be greater than 0 (it is 0)"."""
    errors = e.errors(include_url=False)
    for one in errors[:TOLD]:
        where = ".".join(map(str, one["loc"])) or "the scene"
        what = one["input"]
        yield f"{where}: {one['msg']}" + (f" (it is {flat(str(what), 60)})" if isinstance(what, str | int | float) else "")
    if len(errors) > TOLD:
        yield f"and {len(errors) - TOLD} more like these."


# ------------------------------------------------------------------ the calls
def ask_once[A: BaseModel](asker: Asker, call: Call[A], text: str,
                          save: Callable[[str], A | None],
                          used: str = "only the scenes that stand whole in it are used") -> tuple[A | None, list[str]]:
    """The answer to one call, None when there is none, and notes. `save` as in `Asker.once`; `used` tells
    what that means. The asker remembers a call that brought nothing usable (`unanswered`)."""
    asker.unanswered.append(call.name)
    try:
        answer, cut = asker.once(call, text, save)
        if call.usable(answer):
            asker.unanswered.remove(call.name)
        return answer, [f"{call.name}: {cut}; {used}"] if cut else []
    except Refused as e:
        return None, [f"{call.name}: {asker.stopped or e.reason}"]
    except Exception as e:  # a chapter is whole without a scene
        return None, [f"{call.name}: {failure_text(e)}"]


def propose(asker: Asker, facts: ChapterFacts, chapter: Chapter, limit: int = LIMIT) -> Proposal:
    """A model's scenes for a chapter, each with what code finds wrong with it. One call, whatever comes back. Never
    raises."""
    files = files_of(facts)
    call = Call(PURPOSE, facts.batch.id, f"scenes of {facts.batch.id}", "drew scenes", SYSTEM, _Answer,
                usable=lambda a: bool(a.scenes or a.none_because))
    answer, notes = ask_once(asker, call, prompt(facts, files, chapter, limit), _saved(_Answer))
    if answer is None:
        return Proposal(notes=notes)
    ideas, best = [], answer.best
    for n, entry in enumerate(answer.scenes):
        new = _read(n, _unwrapped(entry)[2], files)
        twin = next((i for i in ideas if i.raw == new.raw or i.scene and i.scene == new.scene), None)
        if twin is None:
            ideas.append(new)
            continue
        notes.append(f'{call.name}: "{twin.name}" came twice, and is used once')
        if best == n:
            best = twin.number
    if len(ideas) > IDEAS:
        notes.append(f"{call.name}: only the first {IDEAS} of {len(ideas)} are used")
        ideas = ideas[:IDEAS]
    if not ideas and not answer.none_because:
        notes.append(f"{call.name}: the answer has none, and doesn't say why")
    return Proposal(ideas, best, "" if ideas else answer.none_because, notes)


def mend(asker: Asker, facts: ChapterFacts, faulty: Sequence[Idea], limit: int = LIMIT) -> tuple[list[Idea], list[str]]:
    """Those of the ideas that came back right, by what code can check, and notes on the others. All are asked for in one call,
    each with its `faults`. Never raises. For a use without the second look, as `suggest` is."""
    return _again(asker, facts, faulty, "", limit) if faulty else ([], [])


def _again(asker: Asker, facts: ChapterFacts, ideas: Sequence[Idea], wish: str, limit: int) -> tuple[list[Idea], list[str]]:
    out, notes = drawn_again(asker, facts, ideas, wish, limit)
    back = {i.number: i for i in out}
    for old in ideas:
        new = back.get(old.number)
        if new is None or new.faults:
            why = "; ".join(flat(f, FAULT) for f in (new.faults if new else [*old.faults, *old.earlier]))
            notes.append(f'scenes of {facts.batch.id}: "{old.name}" couldn\'t be put right' + (f": {why}" if why else ""))
    return [i for i in out if not i.faults], notes


def drawn_again(asker: Asker, facts: ChapterFacts, ideas: Sequence[Idea], wish: str = "",
                limit: int = LIMIT) -> tuple[list[Idea], list[str]]:
    """What one call makes of the ideas, each under its number and with what code finds wrong with it, and notes on the call.
    Never raises."""
    files = files_of(facts)
    call = Call(PURPOSE, f"{facts.batch.id} ({'wish' if wish else 'again'})", f"scenes of {facts.batch.id}, drawn again",
                "drew scenes again", SYSTEM_AGAIN, _Redrawn, usable=lambda a: a.scenes is not None)
    text = prompt_again(facts, files, [(i.number, i.raw, i.faults, i.earlier) for i in ideas], wish, limit)
    answer, notes = ask_once(asker, call, text, _saved(_Redrawn))
    numbers = [i.number for i in ideas]
    out: dict[int, Idea] = {}
    entries = answer.scenes or [] if answer else []
    for n, entry in enumerate(entries):
        number, changed, raw = _unwrapped(entry)
        if number is None:                                 # it was forgotten: then their order tells
            number = numbers[n] if len(entries) == len(numbers) else None
        if number in numbers and number not in out:
            out[number] = _read(number, raw, files, changed)
    return [out[n] for n in sorted(out)], notes


def without_twins(first: Proposal, right: Sequence[Idea], mended: Sequence[Idea], name: str) -> tuple[list[Idea], list[str]]:
    """The mended ideas that are neither one of the `right` ones nor another mended one, and a note on each that is. When the
    best one goes for that, its twin is the best."""
    out: list[Idea] = []
    notes = []
    for idea in mended:
        twin = next((i for i in (*right, *out) if drawing(idea.scene) in map(drawing, i.forms)), None)
        if twin is None:
            out.append(idea)
            continue
        notes.append(f'{name}: "{twin.name}" came twice, and is used once')
        if first.best == idea.number:
            first.best = twin.number
    return out, notes


def suggest(asker: Asker, facts: ChapterFacts, chapter: Chapter, limit: int = LIMIT) -> Ideas:
    """The scenes for a chapter that code finds nothing wrong with. Two calls at most. Never raises.
    Nothing calls it yet: it is for the reviews' scenes to come (spec 2026-12-25-animated-scenes §9, step 4)."""
    first = propose(asker, facts, chapter, limit)
    mended, notes = mend(asker, facts, first.faulty, limit)
    mended, twins = without_twins(first, first.right, mended, f"scenes of {facts.batch.id}")
    return first.keep([*first.right, *mended], [*notes, *twins])


def redraw(asker: Asker, facts: ChapterFacts, scene: Scene, wish: str = "",
           objections: Sequence[str] = ()) -> tuple[Scene | None, str, list[str]]:
    """The scene drawn again as its creator wishes, or without what a judge objects to; what changed, in a sentence; and notes.
    None when it can't be had, or came back as it was. One call, and a second when code finds something wrong with what came
    back. Never raises."""
    old = Idea(0, scene.model_dump(mode="json", exclude_defaults=True), scene, list(objections))
    out, notes = drawn_again(asker, facts, [old], wish)
    if out and out[0].faults:
        changed = out[0].changed
        out[0].earlier = list(objections)
        out, more = _again(asker, facts, out, wish, LIMIT)
        notes += more
        if out:                                            # the second only tells what it put right in the first
            out[0].changed = changed or out[0].changed
    elif not out and not notes:
        notes.append(f'scenes of {facts.batch.id}: "{old.name}" didn\'t come back')
    if out and out[0].scene == scene:
        return None, "", [*notes, f'scenes of {facts.batch.id}: "{old.name}" came back unchanged']
    return (out[0].scene, out[0].changed, notes) if out else (None, "", notes)
